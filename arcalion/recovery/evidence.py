"""Imágenes forenses: lectura del formato E01 y copia exacta de una unidad."""
from __future__ import annotations

import errno
import hashlib
import json
import os
import platform
import re
import struct
import zlib
from bisect import bisect_right
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from threading import Event
from typing import Callable

from .. import __version__
from ..core import explain, system_path
from .formats import u32, u64
from .source import MB, DeviceGone, Source

EWF = b"EVF\x09\x0d\x0a\xff\x00"


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Ewf(Source):
    """Imagen E01 (Expert Witness), el formato habitual en peritajes.

    Cada bloque lleva su propia suma de control. Un bloque alterado se trata
    como un sector ilegible, así que nunca se entrega como si fuera bueno.
    """

    def _open(self) -> None:
        self._files: list = []
        self.stored: dict[str, str] = {}        # huellas que declara la imagen
        self._chunks: list[tuple[int, int, int, bool]] = []     # archivo, posición, longitud, comprimido
        self.size = self.chunk = 0
        self._last: tuple[int, bytes] = (-1, b"")
        try:
            for path in _segments(self.path):
                self._files.append(open(path, "rb", buffering=0))
                self._sections(len(self._files) - 1)
            if not self.size or not self.chunk or not self._chunks:
                raise ValueError("La imagen E01 está incompleta")
        except (struct.error, IndexError) as exc:
            self._shut()
            raise ValueError("La imagen E01 está dañada") from exc
        except BaseException:
            self._shut()
            raise

    def _shut(self) -> None:
        for file in self._files:
            file.close()

    def _at(self, number: int, offset: int, length: int) -> bytes:
        file = self._files[number]
        file.seek(offset)
        parts = []
        while length > 0 and (part := file.read(length)):
            parts.append(part)
            length -= len(part)
        return b"".join(parts)

    def _sections(self, number: int) -> None:
        if self._at(number, 0, 8) != EWF:
            raise ValueError("Falta una parte de la imagen E01")
        at, seen, data_end = 13, set(), 0
        while at not in seen:
            seen.add(at)
            h = self._at(number, at, 76)
            if len(h) < 76 or zlib.adler32(h[:72]) != u32(h, 72):
                raise ValueError("La imagen E01 está dañada")
            kind, following, size = h[:16].rstrip(b"\0"), u64(h, 16), u64(h, 24)
            body = at + 76
            if kind in (b"volume", b"disk") and not self.size:
                v = self._at(number, body, 24)
                self.chunk, self.size = u32(v, 8) * u32(v, 12), u32(v, 12) * u64(v, 16)
                if not 512 <= self.chunk <= 128 * MB:
                    raise ValueError("La imagen E01 está dañada")
            elif kind == b"sectors":
                data_end = at + size
            elif kind == b"table":
                self._table(number, body, data_end or at)
            elif kind == b"hash":
                self.stored["MD5"] = self._at(number, body, 16).hex()
            elif kind == b"digest":
                raw = self._at(number, body, 36)
                self.stored["MD5"], self.stored["SHA-1"] = raw[:16].hex(), raw[16:36].hex()
            if kind in (b"done", b"next") or following <= at:
                break
            at = following

    def _table(self, number: int, body: int, data_end: int) -> None:
        h = self._at(number, body, 24)
        count, base = u32(h), u64(h, 8)
        if count > 1 << 24:
            raise ValueError("La imagen E01 está dañada")
        raw = self._at(number, body + 24, count * 4)
        entries = struct.unpack(f"<{len(raw) // 4}I", raw)
        starts = [base + (entry & 0x7FFFFFFF) for entry in entries]
        for index, entry in enumerate(entries):
            end = starts[index + 1] if index + 1 < len(starts) else data_end
            self._chunks.append((number, starts[index], max(0, end - starts[index]), bool(entry >> 31)))

    def _piece(self, index: int) -> bytes:
        if self._last[0] == index:
            return self._last[1]
        want = min(self.chunk, self.size - index * self.chunk)
        if index >= len(self._chunks):
            raise OSError(errno.EIO, "Falta un bloque de la imagen")
        number, at, length, packed = self._chunks[index]
        raw = self._at(number, at, length)
        if packed:
            try:
                data = zlib.decompress(raw)
            except zlib.error as exc:
                raise OSError(errno.EIO, "Bloque dañado en la imagen") from exc
        else:
            data = raw[:-4]
            if len(raw) < 4 or zlib.adler32(data) != u32(raw, len(raw) - 4):
                raise OSError(errno.EIO, "Bloque dañado en la imagen")
        if len(data) < want:
            raise OSError(errno.EIO, "Bloque incompleto en la imagen")
        self._last = (index, data[:want])
        return self._last[1]

    def _exact(self, offset: int, length: int) -> bytes:
        parts = []
        while length > 0:
            index, inside = divmod(offset, self.chunk)
            part = self._piece(index)[inside:inside + length]
            if not part:
                raise OSError(errno.EIO, "Lectura incompleta")
            parts.append(part)
            offset += len(part)
            length -= len(part)
        return b"".join(parts)


def _segments(path: str) -> list[str]:
    """Todas las partes de una imagen: .E01, .E02 … .E99, .EAA …"""
    base, extension = os.path.splitext(path)
    first, found = extension[1:2], [path]
    upper = first.isupper()
    names = [f"{n:02}" for n in range(2, 100)] + [chr(a) + chr(b) for a in range(65, 91) for b in range(65, 91)]
    if extension[2:] != "01":
        return found
    for name in names:
        part = f"{base}.{first}{name if upper else name.lower()}"
        if not os.path.exists(part):
            break
        found.append(part)
    return found


class Split(Source):
    """Imagen dividida en partes: .001, .002 …"""

    def _open(self) -> None:
        self._files, self._starts, self.size = [], [], 0
        base, number = self.path[:-3], int(self.path[-3:])
        try:
            while os.path.exists(part := f"{base}{number:03}"):
                file = open(part, "rb", buffering=0)
                self._files.append(file)
                self._starts.append(self.size)
                self.size += file.seek(0, os.SEEK_END)
                number += 1
        except BaseException:
            self._shut()
            raise

    def _shut(self) -> None:
        for file in self._files:
            file.close()

    def _exact(self, offset: int, length: int) -> bytes:
        parts = []
        while length > 0:
            index = bisect_right(self._starts, offset) - 1
            file = self._files[index]
            file.seek(offset - self._starts[index])
            part = file.read(length)
            if not part:
                raise OSError(errno.EIO, "Lectura incompleta")
            parts.append(part)
            offset += len(part)
            length -= len(part)
        return b"".join(parts)


def open_source(path: str) -> Source:
    """Abre una unidad o una imagen según su contenido."""
    if os.path.isfile(path):
        with open(path, "rb") as file:
            if file.read(8) == EWF:
                return Ewf(path)
        if path.endswith(".001"):
            return Split(path)
    return Source(path)


# Copia exacta

@dataclass
class Acquisition:
    """Datos de una imagen creada por Arcalion. Se guardan junto a ella."""
    image: Path
    device: str
    name: str
    serial: str
    size: int
    started: str = field(default_factory=now)
    finished: str = ""
    complete: bool = False
    hashes: dict[str, str] = field(default_factory=dict)
    source_hashes: dict[str, str] = field(default_factory=dict)
    verified: bool = False
    bad: list[tuple[int, int]] = field(default_factory=list)
    problem: str = ""

    @property
    def bad_bytes(self) -> int:
        return sum(end - start for start, end in self.bad)

    def record(self) -> dict:
        return {"programa": f"Arcalion {__version__}", "sistema": platform.platform(), "origen": self.device,
                "nombre": self.name, "serie": self.serial, "bytes": self.size, "imagen": self.image.name,
                "inicio": self.started, "fin": self.finished, "completa": self.complete,
                "huellas_de_la_imagen": self.hashes, "huellas_de_lo_leido": self.source_hashes,
                "verificada": self.verified, "tramos_ilegibles": self.bad, "problema": self.problem}


class _Hashes:
    def __init__(self):
        # MD5 se incluye porque muchas herramientas y juzgados aún lo piden.
        # La garantía de integridad es SHA-256.
        self.parts = {"SHA-256": hashlib.sha256(), "MD5": hashlib.md5(usedforsecurity=False)}

    def update(self, data: bytes) -> None:
        for part in self.parts.values():
            part.update(data)

    def result(self) -> dict[str, str]:
        return {name: part.hexdigest() for name, part in self.parts.items()}


def hash_source(source: Source, stop: Event, progress: Callable[[int], None]) -> dict[str, str]:
    hashes = _Hashes()
    for offset in range(0, source.size, 4 * MB):
        if stop.is_set():
            raise InterruptedError("Operación cancelada")
        hashes.update(source.read(offset, 4 * MB))
        progress(min(source.size, offset + 4 * MB))
    return hashes.result()


def acquire(source: Source, folder: Path, stop: Event, progress: Callable[[float, str], None],
            name: str = "", serial: str = "") -> Acquisition:
    """Copia una unidad completa, bit a bit, y comprueba la copia.

    Primero lee todo lo que responde bien. Solo después insiste en los tramos
    con errores: así un disco que falla entrega lo máximo antes de empeorar.
    Lo ilegible se rellena con ceros y se anota.
    """
    partial, image = folder / "imagen.dd.parcial", folder / "imagen.dd"
    result = Acquisition(image, source.path, name, serial, source.size)
    pending: list[int] = []
    hashes = _Hashes()
    step = 4 * MB
    try:
        with open(system_path(partial), "xb", buffering=0) as output:

            def write(offset: int, data: bytes) -> None:
                output.seek(offset)
                view = memoryview(data)
                while view:
                    view = view[output.write(view):]

            try:
                for offset in range(0, source.size, step):
                    if stop.is_set():
                        raise InterruptedError("Operación cancelada")
                    data = source.attempt(offset, step)
                    if data is None:
                        pending.append(offset)
                        data = bytes(min(step, source.size - offset))
                    write(offset, data)
                    hashes.update(data)
                    progress(0.6 * (offset + len(data)) / source.size, "Copiando la unidad")
                for number, offset in enumerate(pending):
                    if stop.is_set():
                        raise InterruptedError("Operación cancelada")
                    progress(0.6 + 0.1 * number / len(pending), "Insistiendo en los tramos dañados")
                    write(offset, source.read(offset, step))
                result.complete = True
            except DeviceGone as exc:
                # Lo que se alcanzó a copiar puede ser lo único que quede.
                result.problem = explain(exc)
            os.fsync(output.fileno())
        if result.complete and not pending:
            result.source_hashes = hashes.result()
        result.bad = list(source.bad)
        if not result.complete:
            image = result.image = folder / "imagen incompleta.dd"
        with Source(system_path(partial)) as copy:
            result.hashes = hash_source(copy, stop, lambda done: progress(
                0.7 + 0.3 * done / max(1, copy.size), "Comprobando la copia"))
            if copy.bad:
                raise OSError("La copia no se pudo leer completa en el destino")
        if result.source_hashes and result.source_hashes != result.hashes:
            raise OSError("La copia no coincide con la unidad")
        result.verified = result.complete
        os.rename(system_path(partial), system_path(image))
    except BaseException:
        try:
            os.unlink(system_path(partial))
        except OSError:
            pass
        raise
    result.finished = now()
    with open(system_path(folder / (image.name + ".json")), "x", encoding="utf-8") as stream:
        json.dump(result.record(), stream, ensure_ascii=False, indent=2)
    return result


def known_hashes(source: Source) -> dict[str, str]:
    """Huellas que acompañan a una imagen, sin volver a calcularlas."""
    if isinstance(source, Ewf):
        return dict(source.stored)
    try:
        with open(source.path + ".json", encoding="utf-8") as stream:
            found = json.load(stream).get("huellas_de_la_imagen", {})
        return {str(name): str(value) for name, value in found.items() if re.fullmatch(r"[0-9a-f]{32,64}", str(value))}
    except (OSError, ValueError, AttributeError):
        return {}
