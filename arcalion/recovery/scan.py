"""Análisis de una unidad: particiones, sistemas de archivos y búsqueda por contenido."""
from __future__ import annotations

import struct
from bisect import bisect_right
from dataclasses import dataclass, field
from pathlib import Path
from threading import Event
from typing import Callable

from ..core import Entry, category, safe_name, set_date, store, system_path
from .common import FAIR, GOOD, POOR, Cancelled, Extents, Item, Listing, NotThis, peek
from .exfat import ExFat
from .ext import Ext
from .fat import Fat
from .formats import SIGNATURES, check, u16, u32, u64
from .ntfs import Ntfs
from .source import MB, DeviceGone, Source, Window

SYSTEMS = (Ntfs, ExFat, Ext, Fat)
DELETED, PRESENT, CARVED = "Borrados", "Disponibles", "Encontrados por contenido"
_ORDER = {GOOD: 0, FAIR: 1, POOR: 2}


@dataclass(frozen=True, eq=False)
class RecoveredEntry(Entry):
    """Archivo que se lee del disco sin pasar por el sistema operativo."""
    content: object = None
    deleted: bool = True
    quality: str = GOOD
    note: str = ""
    mtime: float | None = None
    recovered = True

    def save(self, target: Path, stop: Event, advance) -> tuple[Path, str, str]:
        """Guarda y verifica la copia. Avisa si el contenido llegó dañado."""
        problem, written = "", False

        def chunks():
            nonlocal written
            for block in self.content.chunks():
                written = written or block.count(0) != len(block)
                yield block

        def finish(partial: Path) -> None:
            nonlocal problem
            if self.size and self.deleted and not written:
                raise OSError("Su contenido ya no está en el disco")
            if self.content.damaged:
                problem = f"No se pudieron leer {self.content.damaged:,} bytes del disco"
            else:
                with Source(system_path(partial)) as copy:
                    problem = check(copy, self.relative.suffix)
            if not problem and self.quality == POOR:
                problem = self.note
            if self.mtime and self.mtime > 0:
                set_date(partial, round(self.mtime * 1e9), round(self.mtime * 1e9))

        return *store(chunks(), target, stop, advance, finish), problem


@dataclass
class Scan:
    entries: list[RecoveredEntry] = field(default_factory=list)
    issues: list[tuple[str, str]] = field(default_factory=list)
    systems: list[str] = field(default_factory=list)
    deep: bool = False
    complete: bool = True
    bad_bytes: int = 0


# Particiones

def partitions(source: Source) -> list[tuple[int, int]]:
    """Inicio y tamaño de las particiones declaradas en el disco."""
    first = source.read(0, 512)
    if len(first) < 512 or first[510:] != b"\x55\xaa":
        return _gpt(source)
    found = []
    for at in range(446, 510, 16):
        state, kind, start, count = first[at], first[at + 4], u32(first, at + 8), u32(first, at + 12)
        if state not in (0, 0x80):
            return _gpt(source)
        if kind == 0xEE:
            return _gpt(source)
        if kind in (5, 15, 0x85):
            found += _extended(source, start)
        elif kind and count:
            found.append((start * 512, count * 512))
    return [(start, size) for start, size in found if 0 < start < source.size]


def _extended(source: Source, base: int) -> list[tuple[int, int]]:
    found, current, seen = [], base, set()
    while current not in seen and len(seen) < 128:
        seen.add(current)
        raw = source.read(current * 512, 512)
        if raw[510:] != b"\x55\xaa":
            break
        if raw[450] and u32(raw, 458):
            found.append(((current + u32(raw, 454)) * 512, u32(raw, 458) * 512))
        if not raw[466]:
            break
        current = base + u32(raw, 470)
    return found


def _gpt(source: Source) -> list[tuple[int, int]]:
    for sector in (512, 4096):
        for at in (sector, source.size - sector):       # tabla principal y copia del final
            h = source.read(at, 92)
            if h[:8] != b"EFI PART":
                continue
            count, width = u32(h, 80), u32(h, 84)
            if not 128 <= width <= 1024 or count > 1024:
                continue
            table = source.read(u64(h, 72) * sector, count * width)
            found = []
            for position in range(0, len(table) - width + 1, width):
                if any(table[position:position + 16]):
                    start, end = u64(table, position + 32), u64(table, position + 40)
                    if 0 < start <= end and start * sector < source.size:
                        found.append((start * sector, (end - start + 1) * sector))
            if found:
                return found
    return []


def identify(source: Source, offset: int, size: int):
    volume = Window(source, offset, size)
    for system in SYSTEMS:
        try:
            return system(volume)
        except (NotThis, struct.error, IndexError, ZeroDivisionError):
            continue
    return None


def protected(source: Source, offset: int) -> str:
    start = source.read(offset, 1024)
    if start[3:11] == b"-FVE-FS-":
        return "Está protegida con BitLocker. Desbloquéala en Windows y elígela por su letra"
    if start[:6] == b"LUKS\xba\xbe":
        return "Está cifrada con LUKS. Desbloquéala antes de analizarla"
    if start[32:36] == b"NXSB":
        return "Usa APFS, de Apple. Solo se puede buscar por contenido, y si está cifrada no se podrá recuperar"
    if start[:4] == b"XFSB" or source.read(offset + 0x10040, 8) == b"_BHRfS_M" \
            or source.read(offset + 1024, 2) in (b"H+", b"HX"):
        return "Su formato solo permite buscar por contenido, sin nombres ni carpetas"
    return ""


# Búsqueda por contenido

class _Ranges:
    """Tramos ocupados por archivos ya encontrados."""

    def __init__(self, spans: list[tuple[int, int]]):
        self.starts, self.ends = [], []
        for start, end in sorted(spans):
            if self.ends and start <= self.ends[-1]:
                self.ends[-1] = max(self.ends[-1], end)
            else:
                self.starts.append(start)
                self.ends.append(end)

    def end(self, offset: int) -> int:
        """Final del tramo que contiene una posición, o 0."""
        index = bisect_right(self.starts, offset) - 1
        return self.ends[index] if index >= 0 and offset < self.ends[index] else 0


_BY_START: dict[bytes, list] = {}
for _magic, _at, _measure in SIGNATURES:
    if not _at:
        _BY_START.setdefault(_magic[:2], []).append((_magic, _at, _measure))
_ATOMS = [item for item in SIGNATURES if item[1] == 4]
_FIRST = bytes(255 if any(key[0] == value for key in _BY_START) else 0 for value in range(256))
_FIFTH = bytes(255 if any(item[0][0] == value for item in _ATOMS) else 0 for value in range(256))
_FOLDERS = bytes(255 if value in (0x46, 0x2E, 0x05, 0x85, 0xEB, 0xE9) else 0 for value in range(256))
_STEP = 4 * MB


def _marked(table: bytes, data: bytes) -> list[int]:
    """Sectores cuyo primer byte interesa. Evita recorrerlos uno a uno."""
    flags, at, found = data.translate(table), -1, []
    while (at := flags.find(b"\xff", at + 1)) >= 0:
        found.append(at)
    return found


class Scanner:
    def __init__(self, source: Source, stop: Event | None = None,
                 progress: Callable[[float, int, str], None] | None = None):
        self.source, self.stop = source, stop or Event()
        self.progress = progress or (lambda *_: None)
        self.volumes: list = []         # sistemas reconocidos, por posición
        self.items: list[tuple[str, Item]] = []
        self.result = Scan()

    def _check(self) -> None:
        if self.stop.is_set():
            raise Cancelled("Búsqueda cancelada")

    # Primera fase: lo que describen los propios sistemas de archivos

    def quick(self) -> None:
        self.progress(0, 0, "Reconociendo el formato")
        found = partitions(self.source)
        whole = identify(self.source, 0, self.source.size)
        if whole and (not found or not isinstance(whole, Fat)):
            found, systems = [(0, self.source.size)], [whole]
        else:
            systems = [identify(self.source, *part) for part in found]
        known = [system for system in systems if system]
        if not known:
            known = self._lost()
        for (start, _), system in zip(found, systems):
            reason = protected(self.source, start)
            if not system or "BitLocker" in reason:
                size = next(length for at, length in found if at == start)
                if reason or size >= 64 * MB:
                    self.result.issues.append((f"Partición en {start // MB:,} MB", reason or "Formato no reconocido"))
        if not found and not known and (reason := protected(self.source, 0)):
            self.result.issues.append((self.source.path, reason))
        for system in known:
            self._add(system)

    def _lost(self) -> list:
        """Busca particiones cuya tabla se borró, en las posiciones habituales."""
        found, offsets = [], [63 * 512, *range(MB, min(self.source.size, 2048 * MB), MB)]
        end = 0
        for offset in offsets:
            self._check()
            if offset < end:
                continue
            system = identify(self.source, offset, self.source.size - offset)
            if system and system.size <= self.source.size - offset + MB:
                found.append(system)
                end = offset + system.size
        return found

    def _add(self, system) -> None:
        system.volume.size = min(system.volume.size, system.size) if system.size else system.volume.size
        self.volumes.append(system)
        label = self._label(system)

        def tick(count: int) -> None:
            self._check()
            self.progress(0, len(self.items) + count, f"Leyendo {system.name}")

        try:
            listing = system.scan(tick)
        except DeviceGone:
            raise
        except (OSError, ValueError, IndexError, struct.error, MemoryError) as exc:
            if isinstance(exc, Cancelled):
                raise
            self.result.issues.append((label, "Su estructura está dañada. Usa la búsqueda profunda"))
            listing = getattr(system, "listing", Listing())
        for item in listing.items:
            if item.size > 16 * system.volume.size or isinstance(item.content, Extents) and item.size > system.volume.size \
                    and None not in dict(item.content.runs):
                item.content.size = min(item.size, system.volume.size)
                item.quality, item.note = POOR, "Declara un tamaño imposible"
            self.items.append((label, item))
        self.result.issues += [(f"{label}: {where}", why) for where, why in listing.issues]

    def _label(self, system) -> str:
        return f"{system.name} en {system.volume.base // MB:,} MB" if system.volume.base else system.name

    # Segunda fase: recorrer todo el disco

    def deep(self) -> None:
        self.result.deep = True
        used = _Ranges([span for _, item in self.items if item.quality != POOR for span in item.content.spans()])
        orphans: dict[int, list] = {}
        carved: list[tuple[int, object]] = []
        busy_until = 0
        size = self.source.size
        for base in range(0, size, _STEP):
            self._check()
            self.progress(base / size, len(self.items) + len(carved), "Búsqueda profunda")
            data = self.source.read(base, _STEP)
            if data.count(0) == len(data):
                continue
            for index in _marked(_FOLDERS, data[::512]):
                block = data[index * 512:index * 512 + 512]
                offset = base + index * 512
                if block[0] in (0xEB, 0xE9):
                    self._hidden_volume(offset, block)
                    continue
                system = self._volume_at(offset)
                if system and (mark := system.orphan(offset - system.volume.base, block)) is not None:
                    orphans.setdefault(self.volumes.index(system), []).append(mark)
            sectors = set(_marked(_FIRST, data[::512])) | set(_marked(_FIFTH, data[4::512]))
            for index in sorted(sectors):
                at, offset = index * 512, base + index * 512
                if offset < busy_until:
                    continue
                start = data[at:at + 16]
                measure = next((m for magic, _, m in _BY_START.get(start[:2], ()) if start.startswith(magic)), None) \
                    or next((m for magic, position, m in _ATOMS if start.startswith(magic, position)), None)
                if not measure:
                    continue
                if end := used.end(offset):
                    busy_until = end
                    continue
                window = Window(self.source, offset, size - offset)
                try:
                    found = measure(window)
                except (struct.error, IndexError, ValueError, OverflowError):
                    continue
                if found and found.size >= 64:
                    carved.append((offset, found))
                    if found.complete:
                        busy_until = offset + found.size
        for index, marks in orphans.items():
            system = self.volumes[index]
            try:
                listing = system.scan_orphans(marks, lambda _: self._check())
            except (ValueError, IndexError, struct.error):
                continue
            label = self._label(system)
            fresh = _Ranges([s for _, item in self.items for s in item.content.spans()[:1]])
            for item in listing.items:
                spans = item.content.spans()
                if not spans or fresh.end(spans[0][0]) == 0:
                    self.items.append((label, item))
        # Lo encontrado con nombre tiene preferencia sobre lo hallado por contenido.
        known = _Ranges([span for _, item in self.items if item.quality != POOR for span in item.content.spans()])
        numbers: dict[str, int] = {}
        for offset, found in carved:
            if known.end(offset):
                continue
            kind = found.extension
            numbers[kind] = numbers.get(kind, 0) + 1
            content = Extents(Window(self.source, 0, size), [(offset, found.size)], found.size)
            item = Item((category(Path("x." + kind)), f"{kind} {numbers[kind]:05}.{kind}"), content, True)
            if not found.complete:
                item.quality, item.note = POOR, "Está incompleto o tiene partes dañadas"
            self.items.append((CARVED, item))

    def _volume_at(self, offset: int):
        return next((v for v in self.volumes if v.volume.base <= offset < v.volume.base + v.volume.size), None)

    def _hidden_volume(self, offset: int, block: bytes) -> None:
        """Una partición borrada delata su inicio, o su copia de seguridad si es NTFS."""
        if self._volume_at(offset) or block[510:] != b"\x55\xaa":
            return
        candidates = [offset]
        if block[3:11] == b"NTFS    ":
            candidates.append(offset - u64(block, 40) * u16(block, 11))
        for start in candidates:
            if start < 0 or self._volume_at(start):
                continue
            system = identify(self.source, start, self.source.size - start)
            if system and system.size <= self.source.size - start + MB:
                self._add(system)
                return

    # Resultado

    def finish(self) -> Scan:
        result = self.result
        deleted = [item for _, item in self.items if item.deleted and item.quality != POOR]
        # Mirar el inicio de cada archivo borrado descarta los que ya no existen.
        # Se recorre en el orden del disco para que sea rápido.
        deleted.sort(key=lambda item: (item.content.spans() or [(0, 0)])[0][0])
        for number, item in enumerate(deleted[:50_000]):
            if not number % 200:
                if self.stop.is_set():
                    break
                self.progress(number / len(deleted), len(self.items), "Comprobando lo encontrado")
            peek(item)
        several = len({label for label, _ in self.items if label != CARVED}) > 1
        for label, item in self.items:
            parts = tuple(safe_name(part) for part in item.parts)
            group = CARVED if label == CARVED else DELETED if item.deleted else PRESENT
            relative = Path(*([group, label] if several and label != CARVED else [group]), *parts)
            result.entries.append(RecoveredEntry(
                Path(self.source.path) / Path(*parts), relative, item.size, category(relative), item.content,
                item.deleted, item.quality, item.note, item.mtime))
        result.systems = [system.name for system in self.volumes]
        result.bad_bytes = sum(end - start for start, end in self.source.bad)
        return result


def scan(source: Source, deep: bool = False, stop: Event | None = None,
         progress: Callable[[float, int, str], None] | None = None) -> Scan:
    """Busca archivos en una unidad. Si no reconoce su formato, busca por contenido."""
    scanner = Scanner(source, stop, progress)
    try:
        scanner.quick()
        if deep or not scanner.volumes:
            scanner.deep()
    except Cancelled:
        scanner.result.complete = False
    return scanner.finish()
