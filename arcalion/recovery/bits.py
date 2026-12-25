"""Búsqueda bit a bit: el disco como una sola cadena de ceros y unos.

Encuentra archivos que no empiezan en un sector (dentro de otros archivos o de
volcados de memoria), con los bits desplazados, invertidos o con los bytes en
otro orden. Para no inventar resultados, solo acepta archivos completos.
"""
from __future__ import annotations

import re
import struct
from typing import Callable, Iterator

from .formats import Found, matcher
from .source import MB, Source

STEP = 4 * MB
MARGIN = 64
_INVERT = bytes(255 - value for value in range(256))
_REVERSE = bytes(int(f"{value:08b}"[::-1], 2) for value in range(256))
_START = re.compile(
    rb"\x89PNG\r\n\x1a\n|\xff\xd8\xff[\xc0\xdb\xe0-\xef\xfe]|%PDF-1\.|GIF8[79]a|PK\x03\x04[\x0a\x14\x2d]\x00"
    rb"|RIFF....(?:WAVE|AVI |WEBP)|\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1|7z\xbc\xaf\x27\x1c|Rar!\x1a\x07|SQLite format 3\x00"
    rb"|\x00\x00\x00.ftyp|OggS\x00\x02|fLaC[\x00\x80]\x00\x00\x22|\x1aE\xdf\xa3|\x1f\x8b\x08[\x00\x08]", re.DOTALL)
_KINDS = [("Está dentro de otros datos", "byte", 0),
          *((f"Sus bits están desplazados {n}", "shift", n) for n in range(1, 8)),
          ("Sus bits están invertidos", "invert", 0), ("Sus bytes están intercambiados de dos en dos", "swap", 0),
          ("Cada byte tiene sus bits al revés", "reverse", 0)]


class View:
    """El disco transformado, desde una posición."""

    def __init__(self, source: Source, kind: str, amount: int, base: int):
        self.source, self.kind, self.amount, self.base = source, kind, amount, base
        self.size = source.size - base - (1 if amount else 0)

    def read(self, offset: int, length: int) -> bytes:
        length = min(length, self.size - offset)
        if offset < 0 or length <= 0:
            return b""
        return transform(self.source, self.kind, self.amount, self.base + offset, length)

    def unreadable(self, offset: int, length: int) -> int:
        return self.source.unreadable(self.base + offset, length)


def transform(source: Source, kind: str, amount: int, start: int, length: int) -> bytes:
    if kind == "shift":
        data = source.read(start, length + 1)
        if len(data) < 2:
            return b""
        value = int.from_bytes(data, "big") >> 8 - amount & (1 << 8 * (len(data) - 1)) - 1
        return value.to_bytes(len(data) - 1, "big")
    if kind == "swap":
        first = start & 1
        data = source.read(start - first, length + first + 1)
        whole = bytearray(data[:len(data) // 2 * 2])
        whole[::2], whole[1::2] = whole[1::2], whole[::2]
        return bytes(whole[first:first + length])
    data = source.read(start, length)
    return data.translate(_INVERT) if kind == "invert" else data.translate(_REVERSE) if kind == "reverse" else data


class Transformed:
    """Contenido que se obtiene transformando el disco."""

    def __init__(self, view: View, size: int):
        self.view, self.size, self.damaged = view, size, 0

    def chunks(self, step: int = MB) -> Iterator[bytes]:
        self.damaged = 0
        for at in range(0, self.size, step):
            count = min(step, self.size - at)
            yield self.view.read(at, count)
            self.damaged += self.view.unreadable(at, count)

    def spans(self) -> list[tuple[int, int]]:
        return [(self.view.base, self.view.base + self.size)]


def search_bits(source: Source, known: Callable[[int], int],
                tick: Callable[[float, int], None]) -> Iterator[tuple[Found, Transformed, str]]:
    """Archivos completos en cualquier posición. ``known`` da el final del archivo que ocupa un lugar, o 0."""
    done = 0
    busy: dict[str, int] = {}
    for base in range(0, source.size, STEP):
        tick(base / source.size, done)
        raw = source.read(base, STEP)
        if raw.count(0) == len(raw):
            continue
        for how, kind, amount in _KINDS:
            data = transform(source, kind, amount, base, STEP + MARGIN)
            for match in _START.finditer(data):
                offset = base + match.start()
                if match.start() >= STEP or offset < busy.get(how, 0) or kind == "byte" and (not offset % 512 or known(offset)):
                    continue
                view = View(source, kind, amount, offset)
                measure = matcher(view.read(0, 32))
                try:
                    found = measure(view) if measure else None
                except (struct.error, IndexError, ValueError, OverflowError):
                    continue
                if found and found.complete and found.size >= 128:
                    busy[how] = offset + found.size
                    done += 1
                    yield found, Transformed(view, found.size), how
