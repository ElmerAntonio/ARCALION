"""Corrige bits alterados con las sumas de control que guardan los propios archivos.

Un CRC es lineal: cambiar un bit altera la suma en una cantidad que depende solo
de su distancia al final. Conociendo la diferencia se calcula qué bit cambió, sin
probarlos uno a uno. Si falla más de un bit, no hay solución única y no se toca.
"""
from __future__ import annotations

import math
import time
import zlib
from typing import Iterator

from .formats import b32, u16, u32
from .source import MB, Reader

POLY = 0xEDB88320


def _forward(value: int) -> int:
    return value >> 1 ^ (POLY if value & 1 else 0)


def _back(value: int) -> int:
    return ((value ^ POLY) << 1 | 1) & 0xFFFFFFFF if value & 0x80000000 else value << 1


def locate(difference: int, bits: int) -> int | None:
    """Posición del único bit alterado en un mensaje de ``bits`` bits, o None.

    Es un logaritmo discreto: se resuelve en unas √n operaciones (Shanks).
    """
    if not difference or bits <= 0:
        return None
    step = math.isqrt(bits) + 1
    small, value = {}, POLY
    for distance in range(step):
        small.setdefault(value, distance)
        value = _forward(value)
    # Retroceder ``step`` pasos es una operación lineal: basta una tabla.
    columns = []
    for bit in range(32):
        value = 1 << bit
        for _ in range(step):
            value = _back(value)
        columns.append(value)
    for jump in range(step + 1):
        near = small.get(difference)
        if near is not None:
            distance = jump * step + near
            return bits - 1 - distance if distance < bits else None
        value = 0
        for bit in range(32):
            if difference >> bit & 1:
                value ^= columns[bit]
        difference = value
    return None


class Patched:
    """Contenido con algunos bytes corregidos. El disco no se modifica."""

    def __init__(self, content, changes: dict[int, int], size: int | None = None):
        self.content, self.changes = content, changes
        self.size = content.size if size is None else size
        self.damaged = 0

    def chunks(self, step: int = MB) -> Iterator[bytes]:
        at = 0
        for block in self.content.chunks(step):
            inside = [n for n in self.changes if at <= n < at + len(block)]
            if inside:
                block = bytearray(block)
                for number in inside:
                    block[number - at] = self.changes[number]
                block = bytes(block)
            at += len(block)
            yield block
        self.damaged = self.content.damaged

    def spans(self) -> list[tuple[int, int]]:
        return self.content.spans()


def repair_png(r: Reader, most: int = 16) -> tuple[dict[int, int], int] | None:
    """Bytes que hay que cambiar para que todas las sumas coincidan, y tamaño total."""
    changes: dict[int, int] = {}
    at = 8
    if r.read(0, 8) != b"\x89PNG\r\n\x1a\n":
        return None
    while len(changes) <= most:
        head = r.read(at, 8)
        if len(head) < 8:
            return None
        length, found = b32(head), None
        good = head[4:].isalpha() and at + 12 + length <= r.size and length < 256 * MB
        if good:
            body = r.read(at + 4, length + 8)
            difference = zlib.crc32(body[:-4]) ^ b32(body, len(body) - 4)
            if not difference:
                found = {}
            elif difference.bit_count() == 1:       # el bit alterado está en la propia suma
                place = 31 - difference.bit_length() + 1
                found = {at + 8 + length + place // 8: body[len(body) - 4 + place // 8] ^ 0x80 >> place % 8}
            else:
                place = locate(difference, (length + 4) * 8)
                if place is not None:
                    found = {at + 4 + place // 8: body[place // 8] ^ 1 << place % 8}
        if found is None:       # quizá cambió la longitud, que la suma no protege
            for bit in range(32):
                other = length ^ 1 << bit
                if at + 12 + other > r.size or other > 64 * MB:
                    continue
                body = r.read(at + 4, other + 8)
                if zlib.crc32(body[:-4]) == b32(body, len(body) - 4) and body[:4].isalpha():
                    place = at + 3 - bit // 8
                    found, length = {place: head[place - at] ^ 1 << bit % 8}, other
                    break
        if found is None:
            return None
        changes.update(found)
        kind = bytes(changes.get(at + 4 + n, head[4 + n]) for n in range(4))
        at += 12 + length
        if kind == b"IEND":
            return changes, at
    return None


def repair_deflate(data: bytes, crc: int, length: int, seconds: float = 10) -> tuple[int, int] | None:
    """Encuentra el bit que hace válida una cadena comprimida. Devuelve posición y byte corregido.

    La suma protege el texto original y no el comprimido, así que aquí no sirve
    el cálculo directo: se prueba cada bit, desde el punto donde se nota el error.
    """
    engine, marks, gap = zlib.decompressobj(-15), [], 64
    crc_at, total, failed = 0, 0, len(data)
    for at in range(0, len(data), gap):
        marks.append((engine.copy(), crc_at, total))
        try:
            out = engine.decompress(data[at:at + gap])
        except zlib.error:
            failed = at + gap
            break
        crc_at, total = zlib.crc32(out, crc_at), total + len(out)
    deadline = time.monotonic() + seconds
    for mark in range(len(marks) - 1, -1, -1):
        engine, crc_at, total = marks[mark]
        start = mark * gap
        for place in range(min(start + gap, len(data), failed) - 1, start - 1, -1):
            if time.monotonic() > deadline:
                return None
            for bit in range(8):
                fixed = data[place] ^ 1 << bit
                trial = engine.copy()
                try:
                    # Casi todos los intentos fallan pronto: se avanza por partes.
                    out = trial.decompress(data[start:place] + bytes([fixed]) + data[place + 1:place + 257])
                    done, at = zlib.crc32(out, crc_at), place + 257
                    count = total + len(out)
                    while at < len(data) and not trial.eof and count <= length:
                        out = trial.decompress(data[at:at + 8192])
                        done, count, at = zlib.crc32(out, done), count + len(out), at + 8192
                except zlib.error:
                    continue
                if trial.eof and done == crc and count == length:
                    return place, fixed
    return None


def repair_zip(r: Reader, seconds: float = 20) -> tuple[dict[int, int], int] | None:
    """Corrige un bit en cada archivo interno dañado, si su índice está intacto."""
    if r.size > 64 * MB:
        return None
    data = r.read(0, r.size)
    end = data.rfind(b"PK\5\6")
    if end < 0 or end + 22 > len(data):
        return None
    at, stop = u32(data, end + 16), end
    changes: dict[int, int] = {}
    deadline = time.monotonic() + seconds
    while at + 46 <= stop and data[at:at + 4] == b"PK\1\2":
        method, crc, packed, length = u16(data, at + 10), u32(data, at + 16), u32(data, at + 20), u32(data, at + 24)
        head = u32(data, at + 42)
        at += 46 + u16(data, at + 28) + u16(data, at + 30) + u16(data, at + 32)
        if data[head:head + 4] != b"PK\3\4" or head + 30 > len(data):
            return None
        start = head + 30 + u16(data, head + 26) + u16(data, head + 28)
        body = data[start:start + packed]
        if len(body) < packed:
            return None
        if method == 0:
            difference = zlib.crc32(body) ^ crc
            if difference:
                place = locate(difference, packed * 8)
                if place is None:
                    return None
                changes[start + place // 8] = body[place // 8] ^ 1 << place % 8
        elif method == 8:
            try:
                out = zlib.decompress(body, -15)
                good = zlib.crc32(out) == crc
            except zlib.error:
                good = False
            if not good:
                found = repair_deflate(body, crc, length, max(0, deadline - time.monotonic()))
                if not found:
                    return None
                changes[start + found[0]] = found[1]
        else:
            return None
    return changes, end + 22 + u16(data, end + 20)


def repair(r: Reader, extension: str, seconds: float = 20) -> tuple[dict[int, int], int] | None:
    """Correcciones y tamaño del archivo, o None si no hay una solución única."""
    if extension == "png":
        return repair_png(r)
    return repair_zip(r, seconds) if extension in ("zip", "docx", "xlsx", "pptx", "odt", "ods", "odp", "epub", "jar") else None
