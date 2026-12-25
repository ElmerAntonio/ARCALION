"""exFAT: tarjetas SDXC y memorias USB grandes."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Callable

from .common import ACCESSED, CREATED, FAIR, Clusters, Extents, Item, Listing, NotThis, Window, judge, stamp
from .formats import u16, u32, u64


def checksum(raw: bytes) -> int:
    value = 0
    for position, byte in enumerate(raw):
        if position not in (2, 3):
            value = ((value & 1) << 15 | value >> 1) + byte & 0xFFFF
    return value


def _date(t: int, zone: int) -> float | None:
    """Fecha de exFAT. Si guarda la diferencia con UTC, se respeta."""
    values = 1980 + (t >> 25), t >> 21 & 15, t >> 16 & 31, t >> 11 & 31, t >> 5 & 63, min(59, (t & 31) * 2)
    if not zone & 0x80:
        return stamp(*values)
    quarters = (zone & 0x7F) - (128 if zone & 0x40 else 0)
    try:
        return datetime(*values, tzinfo=timezone.utc).timestamp() - quarters * 900
    except ValueError:
        return None


class ExFat:
    name = "exFAT"

    def __init__(self, volume: Window):
        for sector in (0, 12):      # copia de seguridad en el sector 12
            b = volume.read(sector * 512, 512)
            if b[3:11] == b"EXFAT   " and b[510:] == b"\x55\xaa" and 9 <= b[108] <= 12 and b[109] <= 25:
                break
        else:
            raise NotThis
        sector = 1 << b[108]
        self.volume, self.cluster = volume, sector << b[109]
        self.size = u64(b, 72) * sector
        self.table_at, self.table_size = u32(b, 80) * sector, u32(b, 84) * sector
        self.data_at, self.count, self.root = u32(b, 88) * sector, u32(b, 92), u32(b, 96)
        self.count = min(self.count, (volume.size - self.data_at) // self.cluster)
        if not self.valid(self.root):
            raise NotThis

    def valid(self, cluster: int) -> bool:
        return 2 <= cluster < self.count + 2

    def at(self, cluster: int) -> int:
        return self.data_at + (cluster - 2) * self.cluster

    def chain(self, first: int, limit: int) -> list[int]:
        clusters, seen = [], set()
        while self.valid(first) and first not in seen and len(clusters) < limit:
            seen.add(first)
            clusters.append(first)
            raw = self.volume.read(self.table_at + first * 4, 4)
            first = u32(raw) if len(raw) == 4 else 0
        return clusters

    def _content(self, first: int, size: int, contiguous: bool, limit: int | None = None) -> Extents:
        blocks = -(-size // self.cluster)
        if contiguous:
            runs = [(self.at(first), min(blocks, self.count + 2 - first) * self.cluster)]
        else:
            runs = []
            for cluster in self.chain(first, blocks if limit is None else limit):
                start = self.at(cluster)
                if runs and sum(runs[-1]) == start:
                    runs[-1] = (runs[-1][0], runs[-1][1] + self.cluster)
                else:
                    runs.append((start, self.cluster))
        return Extents(self.volume, runs, size)

    def scan(self, tick: Callable[[int], None]) -> Listing:
        self.listing, self.tick, self.seen = Listing(), tick, {self.root}
        chain = self.chain(self.root, 65536)
        raw = b"".join(self.volume.read(self.at(c), self.cluster) for c in chain)
        bits = b""
        for at in range(0, len(raw), 32):
            if raw[at] == 0x81:
                first, size = u32(raw, at + 20), u64(raw, at + 24)
                bits = b"".join(self._content(first, min(size, self.count // 8 + 1), False).chunks())
        self.map = Clusters(bits, self.count)
        self._walk([(raw, (), False)])
        return self.listing

    def occupied(self, offset: int) -> bool:
        return self.map.used((offset - self.data_at) // self.cluster)

    def _used(self, start: int, count: int) -> int:
        return self.map.used_in(start - 2, count)

    def _walk(self, pending: list[tuple[bytes, tuple[str, ...], bool]]) -> None:
        while pending:
            raw, parts, lost = pending.pop()
            at = 0
            while at + 96 <= len(raw):
                if raw[at] | 0x80 != 0x85:
                    at += 32
                    continue
                count = raw[at + 1]
                group = bytearray(raw[at:at + 32 * (count + 1)])
                deleted = lost or raw[at] == 0x05
                for position in range(0, len(group), 32):
                    group[position] |= 0x80
                if not 2 <= count <= 18 or len(group) < 32 * (count + 1) or group[32] != 0xC0 \
                        or checksum(group) != u16(group, 2):
                    at += 32
                    continue
                at += len(group)
                name = b"".join(bytes(group[p + 2:p + 32]) for p in range(64, len(group), 32) if group[p] == 0xC1)
                name = name[:group[35] * 2].decode("utf-16le", "replace")
                self._entry(group, name, parts, deleted, pending)
            self.tick(len(self.listing.items))

    def _entry(self, group, name, parts, deleted, pending) -> None:
        contiguous = bool(group[33] & 2)
        valid, first, size = u64(group, 40), u32(group, 52), u64(group, 56)
        if not size or not self.valid(first) or size > self.count * self.cluster:
            return
        blocks = -(-size // self.cluster)
        if deleted and not contiguous and len(self.chain(first, blocks)) < blocks:
            contiguous, sure = True, False      # la cadena se perdió
        else:
            sure = True
        content = self._content(first, size, contiguous)
        if u16(group, 4) & 0x10:
            if first not in self.seen and size < 256 * 1024 * 1024:
                self.seen.add(first)
                pending.append((b"".join(content.chunks()), parts + (name,), deleted))
            return
        if valid < size:        # lo que falta por escribir se lee como ceros
            content.runs = _cut(content.runs, valid) + [(None, size - valid)]
        item = Item(parts + (name,), content, deleted, mtime=_date(u32(group, 12), group[23]),
                    times={CREATED: _date(u32(group, 8), group[22]), ACCESSED: _date(u32(group, 16), group[24])})
        if deleted:
            reused = sum(self._used((start - self.data_at) // self.cluster + 2, -(-length // self.cluster))
                         for start, length in content.runs if start is not None)
            judge(item, reused, blocks, sure)
        elif sum(length for _, length in content.runs) < size:
            item.quality, item.note = FAIR, "Falta parte de su ubicación en el disco"
        self.listing.items.append(item)

    def orphan(self, offset: int, block: bytes) -> int | None:
        if block[0] | 0x80 != 0x85 or block[32] | 0x80 != 0xC0 or block[64] | 0x80 != 0xC1 or not 2 <= block[1] <= 18:
            return None
        cluster = (offset - self.data_at) // self.cluster + 2
        return cluster if self.valid(cluster) and self.at(cluster) == offset else None

    def scan_orphans(self, clusters: list[int], tick: Callable[[int], None]) -> Listing:
        self.listing, self.tick = Listing(), tick
        blocks = {c: self.volume.read(self.at(c), self.cluster) for c in clusters if c not in self.seen}
        inner = {u32(raw, at + 52) for raw in blocks.values() for at in range(0, len(raw) - 95, 32)
                 if raw[at] | 0x80 == 0x85 and u16(raw, at + 4) & 0x10}
        number = 0
        for cluster in sorted(blocks, key=lambda c: (c in inner, c)):
            if cluster not in self.seen and not self._used(cluster, 1):
                self.seen.add(cluster)
                number += 1
                self._walk([(blocks[cluster], (f"Carpeta encontrada {number}",), True)])
        return self.listing


def _cut(runs, size):
    result = []
    for start, length in runs:
        if size <= 0:
            break
        result.append((start, min(length, size)))
        size -= length
    return result
