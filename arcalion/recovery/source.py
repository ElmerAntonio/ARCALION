"""Lectura directa de discos e imágenes, siempre en modo de solo lectura."""
from __future__ import annotations

import errno
import io
import os
import stat
import sys
import threading
from bisect import bisect_right
from collections import OrderedDict
from dataclasses import dataclass
from typing import Iterator, Protocol

MB = 1024 * 1024
BLOCK = 64 * 1024           # unidad de la memoria intermedia
RETRY = 4096                # detalle con el que se rodea un sector dañado
# Windows: dispositivo no listo, desconectado o retirado.
_GONE = {21, 55, 433, 1167, 1617}


class DeviceGone(OSError):
    """La unidad se desconectó. No tiene sentido seguir leyendo."""


class Reader(Protocol):
    size: int

    def read(self, offset: int, length: int) -> bytes: ...


class Source:
    """Unidad o imagen de disco. Los sectores ilegibles se devuelven como ceros y se anotan."""

    def __init__(self, path: str):
        self.path = str(path)
        self._open()
        self.bad: list[tuple[int, int]] = []    # tramos ilegibles: inicio y fin
        self._lock = threading.RLock()
        self._cache: OrderedDict[int, bytes] = OrderedDict()

    def _open(self) -> None:
        self._file = open(self.path, "rb", buffering=0)
        try:
            self.size = _device_size(self._file)
        except BaseException:
            self._file.close()
            raise

    def _shut(self) -> None:
        self._file.close()

    def close(self) -> None:
        with self._lock:
            self._shut()
            self._cache.clear()

    def attempt(self, offset: int, length: int) -> bytes | None:
        """Un solo intento de lectura, sin insistir. None si el tramo tiene errores."""
        with self._lock:
            try:
                return self._exact(offset, min(length, self.size - offset))
            except OSError as exc:
                self._gone(exc)
                return None

    @staticmethod
    def _gone(exc: OSError) -> None:
        if exc.errno in (errno.ENODEV, errno.ENXIO, errno.EBADF) or getattr(exc, "winerror", None) in _GONE:
            raise DeviceGone(exc.errno, "La unidad se desconectó") from exc

    def __enter__(self) -> Source:
        return self

    def __exit__(self, *_) -> None:
        self.close()

    def read(self, offset: int, length: int) -> bytes:
        """Lee un tramo. Solo devuelve menos bytes al llegar al final."""
        if offset < 0 or offset >= self.size or length <= 0:
            return b""
        length = min(length, self.size - offset)
        first = offset // BLOCK
        last = (offset + length - 1) // BLOCK
        with self._lock:
            if last - first >= 4:
                start = offset // RETRY * RETRY
                data = self._tolerant(start, -(-(offset + length - start) // RETRY) * RETRY)
                return data[offset - start:offset - start + length]
            data = b"".join(self._block(number) for number in range(first, last + 1))
        start = offset - first * BLOCK
        return data[start:start + length]

    def _block(self, number: int) -> bytes:
        data = self._cache.get(number)
        if data is None:
            data = self._tolerant(number * BLOCK, BLOCK)
            self._cache[number] = data
            if len(self._cache) > 512:
                self._cache.popitem(last=False)
        else:
            self._cache.move_to_end(number)
        return data

    def _tolerant(self, offset: int, length: int) -> bytes:
        length = min(length, self.size - offset)
        try:
            return self._exact(offset, length)
        except OSError as exc:
            self._gone(exc)
            if length <= RETRY:
                self._mark_bad(offset, offset + length)
                return bytes(length)
        # Se divide el tramo para salvar todo lo que rodea al sector dañado.
        step = max(RETRY, length // 8 // RETRY * RETRY)
        return b"".join(self._tolerant(position, min(step, offset + length - position))
                        for position in range(offset, offset + length, step))

    def _exact(self, offset: int, length: int) -> bytes:
        self._file.seek(offset)
        parts = []
        while length:
            part = self._file.read(length)
            if not part:
                raise OSError(errno.EIO, "Lectura incompleta")
            parts.append(part)
            length -= len(part)
        return parts[0] if len(parts) == 1 else b"".join(parts)

    def _mark_bad(self, start: int, end: int) -> None:
        position = bisect_right(self.bad, (start, end))
        if position and self.bad[position - 1][1] >= start:
            position -= 1
            self.bad[position] = (self.bad[position][0], max(end, self.bad[position][1]))
        else:
            self.bad.insert(position, (start, end))

    def unreadable(self, offset: int, length: int) -> int:
        """Bytes de un tramo ya leído que el disco no pudo entregar."""
        position = max(0, bisect_right(self.bad, (offset, self.size)) - 1)
        total = 0
        for start, end in self.bad[position:]:
            if start >= offset + length:
                break
            total += max(0, min(end, offset + length) - max(start, offset))
        return total


def _device_size(file: io.FileIO) -> int:
    if sys.platform == "win32" and file.name.startswith("\\\\.\\"):
        import ctypes
        import msvcrt
        size, returned = ctypes.c_longlong(), ctypes.c_ulong()
        handle = ctypes.c_void_p(msvcrt.get_osfhandle(file.fileno()))
        # IOCTL_DISK_GET_LENGTH_INFO
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        if not kernel.DeviceIoControl(handle, 0x7405C, None, 0, ctypes.byref(size), 8, ctypes.byref(returned), None):
            raise ctypes.WinError(ctypes.get_last_error())
        return size.value
    if sys.platform == "darwin" and not stat.S_ISREG(os.fstat(file.fileno()).st_mode):
        import fcntl
        import struct
        # DKIOCGETBLOCKSIZE y DKIOCGETBLOCKCOUNT
        block = struct.unpack("I", fcntl.ioctl(file.fileno(), 0x40046418, bytes(4)))[0]
        return block * struct.unpack("Q", fcntl.ioctl(file.fileno(), 0x40086419, bytes(8)))[0]
    return file.seek(0, os.SEEK_END)


class Window:
    """Parte de una unidad vista como si fuera completa, por ejemplo una partición."""

    def __init__(self, source: Reader, base: int, size: int):
        self.source, self.base = source, base
        self.size = max(0, min(size, source.size - base))

    def read(self, offset: int, length: int) -> bytes:
        if offset < 0 or offset >= self.size:
            return b""
        return self.source.read(self.base + offset, min(length, self.size - offset))

    def unreadable(self, offset: int, length: int) -> int:
        return self.source.unreadable(self.base + offset, length)


@dataclass
class Extents:
    """Contenido repartido en tramos del disco. Un inicio None equivale a ceros."""
    reader: Window
    runs: list[tuple[int | None, int]]
    size: int
    damaged: int = 0        # bytes que no se pudieron leer la última vez

    def chunks(self, step: int = MB) -> Iterator[bytes]:
        self.damaged = 0
        left = self.size
        for start, length in self.runs:
            position = 0
            while position < length and left:
                count = min(step, length - position, left)
                if start is None:
                    data = bytes(count)
                else:
                    data = self.reader.read(start + position, count)
                    self.damaged += self.reader.unreadable(start + position, count) + count - len(data)
                    data = data.ljust(count, b"\0")
                yield data
                position += count
                left -= count
        self.damaged += left    # la lista de tramos está incompleta

    def spans(self) -> list[tuple[int, int]]:
        """Tramos en posiciones absolutas de la unidad."""
        base = self.reader.base
        return [(base + start, base + start + length) for start, length in self.runs if start is not None]


@dataclass
class Memory:
    """Contenido pequeño que ya está en memoria."""
    data: bytes
    damaged: int = 0

    @property
    def size(self) -> int:
        return len(self.data)

    def chunks(self, step: int = MB) -> Iterator[bytes]:
        for start in range(0, len(self.data), step):
            yield self.data[start:start + step]

    def spans(self) -> list[tuple[int, int]]:
        return []


def head(content, length: int = 512) -> bytes:
    return next(content.chunks(length), b"")
