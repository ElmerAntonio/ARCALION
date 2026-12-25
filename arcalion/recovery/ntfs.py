"""NTFS: discos internos y externos de Windows."""
from __future__ import annotations

import struct
from dataclasses import dataclass, field
from typing import Callable, Iterator

from .common import ACCESSED, CHANGED, CREATED, FAIR, LOST, POOR, Clusters, Extents, Item, Listing, Memory, NotThis, Window, judge
from .formats import u16, u32, u64
from .source import MB

EPOCH = 11644473600     # segundos entre 1601 y 1970


@dataclass
class Record:
    number: int
    used: bool
    folder: bool
    sequence: int
    base: int = 0
    links: int = 0
    names: list[tuple[int, int, int, str]] = field(default_factory=list)   # tipo, madre, secuencia, nombre
    mtime: float | None = None
    times: dict[str, float] = field(default_factory=dict)
    data: list[tuple[int, int, int, int, list]] = field(default_factory=list)  # VCN, tamaño, unidad, marcas, tramos
    resident: bytes | None = None


def lznt1(data: bytes, size: int) -> bytes:
    """Descomprime el formato que usa NTFS."""
    out, at = bytearray(), 0
    while at + 2 <= len(data) and len(out) < size:
        header = u16(data, at)
        if not header:
            break
        at += 2
        end = min(at + (header & 0xFFF) + 1, len(data))
        start = len(out)
        if not header & 0x8000:
            out += data[at:end]
            at = end
        else:
            while at < end:
                flags = data[at]
                at += 1
                for bit in range(8):
                    if at >= end:
                        break
                    if not flags >> bit & 1:
                        out.append(data[at])
                        at += 1
                        continue
                    if at + 2 > end:
                        raise ValueError("Datos comprimidos dañados")
                    token = u16(data, at)
                    at += 2
                    shift, position = 12, len(out) - start - 1
                    while position >= 16:
                        position >>= 1
                        shift -= 1
                    length, back = (token & (1 << shift) - 1) + 3, (token >> shift) + 1
                    if back > len(out) - start:
                        raise ValueError("Datos comprimidos dañados")
                    if back >= length:
                        out += out[-back:len(out) - back + length]
                    else:
                        out += (out[-back:] * (length // back + 1))[:length]
        if len(out) - start < 4096 and len(out) < size:
            out += bytes(4096 - (len(out) - start))
    return bytes(out[:size]).ljust(size, b"\0")


@dataclass
class Compressed:
    """Archivo comprimido por NTFS, guardado en unidades independientes."""
    reader: Window
    runs: list[tuple[int | None, int]]
    size: int
    unit: int
    damaged: int = 0

    def chunks(self, step: int = MB) -> Iterator[bytes]:
        self.damaged, left = 0, self.size
        pieces, room = [], self.unit
        for start, length in [*self.runs, (None, self.unit)]:
            position = 0
            while position < length and left > 0:
                count = min(room, length - position)
                pieces.append((None if start is None else start + position, count))
                position += count
                room -= count
                if room:
                    continue
                want = min(self.unit, left)
                yield self._unit(pieces, want)
                left -= want
                pieces, room = [], self.unit

    def _unit(self, pieces, want: int) -> bytes:
        stored = [(start, count) for start, count in pieces if start is not None]
        raw = b"".join(self.reader.read(start, count) for start, count in stored)
        self.damaged += sum(self.reader.unreadable(start, count) for start, count in stored)
        if not stored:
            return bytes(want)
        if len(stored) == len(pieces):      # unidad guardada sin comprimir
            return raw[:want].ljust(want, b"\0")
        try:
            return lznt1(raw, want)
        except (ValueError, IndexError):
            self.damaged += want
            return bytes(want)

    def spans(self) -> list[tuple[int, int]]:
        return Extents(self.reader, self.runs, self.size).spans()


def decode_runs(raw: bytes) -> list[tuple[int | None, int]]:
    """Tramos en bloques: posición y longitud."""
    runs, at, position = [], 0, 0
    while at < len(raw) and raw[at]:
        a, b = raw[at] & 15, raw[at] >> 4
        if at + 1 + a + b > len(raw) or not a or a > 8 or b > 8:
            break
        length = int.from_bytes(raw[at + 1:at + 1 + a], "little")
        if b:
            position += int.from_bytes(raw[at + 1 + a:at + 1 + a + b], "little", signed=True)
            if position < 0:
                break
        runs.append((position if b else None, length))
        at += 1 + a + b
    return runs


class Ntfs:
    name = "NTFS"

    def __init__(self, volume: Window):
        b = volume.read(0, 512)
        if not self._valid(b):      # la copia está en el último sector
            for at in (volume.size // 512 * 512 - 512, (volume.size // 4096 * 4096) - 512):
                b = volume.read(at, 512)
                if self._valid(b):
                    break
            else:
                raise NotThis
        sector = u16(b, 11)
        self.cluster = sector * (b[13] if b[13] <= 128 else 1 << 256 - b[13])
        self.size = u64(b, 40) * sector
        length = b[64]
        self.record = length * self.cluster if length < 128 else 1 << 256 - length
        if self.record not in (512, 1024, 2048, 4096) or not self.cluster or self.cluster > 2 * MB:
            raise NotThis
        self.volume, self.count = volume, min(self.size, volume.size) // self.cluster
        self.table: Extents | None = None
        for start in (u64(b, 48), u64(b, 56)):      # tabla principal y su copia parcial
            first = self.parse(volume.read(start * self.cluster, self.record), 0)
            if first and first.data:
                content = self._content(first)
                if isinstance(content, Extents) and content.size >= 16 * self.record:
                    content.size = min(content.size, volume.size)
                    self.table = content
                    break
        if self.table is None:
            raise NotThis

    @staticmethod
    def _valid(b: bytes) -> bool:
        return b[3:11] == b"NTFS    " and u16(b, 11) in (512, 1024, 2048, 4096) and b[13] > 0

    def parse(self, raw: bytes, number: int) -> Record | None:
        if raw[:4] != b"FILE" or len(raw) < self.record:
            return None
        data = bytearray(raw)
        fix, count = u16(raw, 4), u16(raw, 6)
        if not 40 <= fix < 512 or count != self.record // 512 + 1:
            return None
        for sector in range(1, count):
            if data[sector * 512 - 2:sector * 512] != raw[fix:fix + 2]:
                return None     # el registro quedó a medias
            data[sector * 512 - 2:sector * 512] = raw[fix + sector * 2:fix + sector * 2 + 2]
        raw = bytes(data)
        flags = u16(raw, 22)
        record = Record(number, bool(flags & 1), bool(flags & 2), u16(raw, 16), u64(raw, 32) & 0xFFFFFFFFFFFF, u16(raw, 18))
        at = u16(raw, 20)
        while at + 16 <= self.record:
            kind, length = u32(raw, at), u32(raw, at + 4)
            if kind == 0xFFFFFFFF or length < 16 or at + length > self.record:
                break
            attribute = raw[at:at + length]
            at += length
            try:
                self._attribute(record, kind, attribute)
            except (IndexError, ValueError, struct.error):
                continue
        return record

    @staticmethod
    def _attribute(record: Record, kind: int, a: bytes) -> None:
        value = a[u16(a, 20):u16(a, 20) + u32(a, 16)] if not a[8] else b""
        if kind == 0x10 and len(value) >= 32:
            record.mtime = u64(value, 8) / 10_000_000 - EPOCH
            record.times = {name: u64(value, at) / 10_000_000 - EPOCH
                            for name, at in ((CREATED, 0), (CHANGED, 16), (ACCESSED, 24))}
        elif kind == 0x30 and len(value) >= 66:
            parent = u64(value, 0)
            name = value[66:66 + value[64] * 2].decode("utf-16le", "replace")
            record.names.append((value[65], parent & 0xFFFFFFFFFFFF, parent >> 48, name))
        elif kind == 0x80 and not a[9]:     # se omiten los flujos con nombre
            if not a[8]:
                record.resident = value
            else:
                record.data.append((u64(a, 16), u64(a, 48) if not u64(a, 16) else 0, a[34], u16(a, 12),
                                    decode_runs(a[u16(a, 32):])))
                if not u64(a, 16) and u64(a, 56) < u64(a, 48):
                    record.data[-1] += (u64(a, 56),)

    def _content(self, record: Record) -> Extents | Compressed | Memory | None:
        if record.resident is not None:
            return Memory(record.resident)
        parts = sorted(record.data, key=lambda part: part[0])
        if not parts or parts[0][0]:
            return None
        size, unit, flags = parts[0][1:4]
        runs = [(None if start is None else start * self.cluster, length * self.cluster)
                for part in parts for start, length in part[4]]
        if any(start is not None and start > self.size for start, _ in runs):
            return None
        if flags & 1 and unit:
            return Compressed(self.volume, runs, size, self.cluster << unit)
        if len(parts[0]) > 5 and not flags:     # la parte no escrita vale cero
            from .exfat import _cut
            runs = _cut(runs, parts[0][5]) + [(None, size - parts[0][5])]
        return Extents(self.volume, runs, size)

    def records(self) -> Iterator[Record]:
        number, rest = 0, b""
        for chunk in self.table.chunks():
            chunk = rest + chunk
            whole = len(chunk) // self.record * self.record
            for at in range(0, whole, self.record):
                record = self.parse(chunk[at:at + self.record], number)
                if record:
                    yield record
                number += 1
            rest = chunk[whole:]

    def scan(self, tick: Callable[[int], None]) -> Listing:
        self.known: dict[int, Record] = {}
        for record in self.records():
            self.known[record.number] = record
            if not record.number % 2000:
                tick(len(self.known))
        bitmap = self.known.get(6)
        content = self._content(bitmap) if bitmap else None
        if content and content.size > self.count // 8 + 4096:
            content = None      # tamaño imposible: el registro está dañado
        self.map = Clusters(b"".join(content.chunks()) if content else b"", self.count)
        return self._assemble(self.known, tick)

    def occupied(self, offset: int) -> bool:
        return self.map.used(offset // self.cluster)

    def _assemble(self, known: dict[int, Record], tick, prefix: tuple[str, ...] = (), lost: bool = False) -> Listing:
        listing = Listing()
        for record in known.values():       # une los registros que ocupan varias entradas
            if record.base and (owner := known.get(record.base)) and owner is not record:
                owner.data += record.data
                owner.names += record.names
                if record.resident is not None and owner.resident is None and not owner.data:
                    owner.resident = record.resident
        paths: dict[tuple[int, int], tuple[str, ...]] = {}

        def name_of(record: Record):
            return max(record.names, key=lambda n: n[0] != 2)       # evita los nombres cortos de MS-DOS

        def path(number: int, sequence: int) -> tuple[str, ...]:
            trail, seen = [], set()
            key = (number, sequence)
            while key not in paths:
                number, sequence = key
                record = known.get(number)
                if number == 5 and not lost:
                    paths[key] = ()
                    break
                # Al borrar una carpeta, su secuencia aumenta en uno.
                if not record or not record.folder or not record.names or number in seen or not (
                        record.sequence == sequence or not record.used and record.sequence == sequence + 1 or lost):
                    paths[key] = () if lost and number == 5 else (LOST,)
                    break
                seen.add(number)
                name = name_of(record)
                trail.append((key, name[3]))
                key = (name[1], name[2])
            result = paths[key]
            for key, name in reversed(trail):
                result = paths[key] = result + (name,)
            return result

        for record in known.values():
            if record.folder or record.base or not record.names or record.number < 24 and not lost:
                continue
            content = self._content(record)
            deleted = lost or not record.used
            if content is None or deleted and not content.size:
                continue
            _, parent, sequence, name = name_of(record)
            if name.startswith("$") and (parent == 11 or lost):
                continue
            item = Item(prefix + path(parent, sequence) + (name,), content, deleted, mtime=record.mtime, times=record.times)
            flags = record.data[0][3] if record.data else 0
            covered = sum(length for _, length in getattr(content, "runs", ()))
            if flags & 0x4000:
                item.quality, item.note = POOR, "Está cifrado por Windows"
            elif deleted and not isinstance(content, Memory):
                runs = [(s // self.cluster, -(-n // self.cluster)) for s, n in content.runs if s is not None]
                if content.size and not runs:
                    item.quality, item.note = POOR, "Se perdió su ubicación en el disco"
                else:
                    judge(item, sum(self.map.used_in(*run) for run in runs), sum(n for _, n in runs))
            if covered < content.size and not isinstance(content, Memory) and item.quality != POOR:
                item.quality, item.note = FAIR, "Falta parte de su ubicación en el disco"
            listing.items.append(item)
        tick(len(listing.items))
        return listing

    # Registros de un formato anterior, fuera de la tabla actual

    def orphan(self, offset: int, block: bytes) -> tuple[int, int] | None:
        if block[:4] != b"FILE":
            return None
        if any(start <= offset < start + length for start, length in self.table.runs if start is not None):
            return None
        return (u32(block, 44), offset)

    def scan_orphans(self, found: list[tuple[int, int]], tick: Callable[[int], None]) -> Listing:
        known: dict[int, Record] = {}
        for number, offset in found:
            record = self.parse(self.volume.read(offset, self.record), number)
            if record and (number not in known or record.used):
                known[number] = record
        return self._assemble(known, tick, ("Formato anterior",), True)
