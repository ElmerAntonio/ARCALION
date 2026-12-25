"""Vista previa local de fotos, textos y documentos. No depende de Tkinter.

Se ejecuta en un hilo aparte con datos que pueden estar dañados o ser hostiles.
Por eso no usa programas externos ni bibliotecas de imagen, y limita lo que lee
(LIMIT), lo que muestra y el tiempo (SECONDS). Nunca escribe en ningún sitio.
"""
from __future__ import annotations

import copy
import io
import math
import os
import re
import struct
import time
import zipfile
import zlib
from dataclasses import dataclass
from html import unescape
from itertools import accumulate
from threading import Event

from .core import explain, system_path

LIMIT = 24 * 1024 * 1024    # lo máximo que se lee de un archivo
SECONDS = 8                 # lo máximo que se dedica a una vista previa
PIXELS = 120_000_000        # una imagen mayor no se intenta
TEXT = 64 * 1024            # texto que se muestra
MEMBER = 2 * 1024 * 1024    # parte de un documento comprimido que se descomprime
CLOUD = 0x1000 | 0x40000 | 0x400000     # Windows: el contenido no está en este equipo
IMAGE, WORDS, BYTES, NOTHING = "imagen", "texto", "bytes", "nada"


@dataclass
class Preview:
    kind: str
    note: str = ""          # qué falta o por qué no se puede mostrar
    text: str = ""
    png: bytes = b""        # imagen lista para Tk, ya reducida
    width: int = 0          # tamaño original de la imagen
    height: int = 0


class Stopped(Exception):
    pass


class Clock:
    """Corta el trabajo si se cancela y avisa cuando se acaba el tiempo."""

    def __init__(self, stop: Event | None, seconds: float):
        self.stop, self.end = stop, time.monotonic() + seconds

    def late(self) -> bool:
        if self.stop is not None and self.stop.is_set():
            raise Stopped
        return time.monotonic() > self.end


def look(entry, box: tuple[int, int] = (320, 260), stop: Event | None = None, seconds: float = SECONDS) -> Preview | None:
    """Vista previa de un archivo del catálogo o hallado en un disco. None si se cancela."""
    clock = Clock(stop, seconds)
    try:
        if not entry.size:
            return Preview(NOTHING, "El archivo está vacío.")
        data = _load(entry, LIMIT, clock)
        return show(data, entry.size, box, clock)
    except Stopped:
        return None
    except _Away:
        return Preview(NOTHING, "Solo está en la nube. No se descarga para verlo.")
    except Exception as exc:        # datos dañados: cualquier fallo es solo una vista previa menos
        return Preview(NOTHING, f"No se pudo leer: {explain(exc)}" if isinstance(exc, OSError) else
                       "El contenido está dañado y no se puede mostrar.")


class _Away(Exception):
    pass


def _load(entry, limit: int, clock: Clock) -> bytes:
    """Solo el principio del archivo, hasta ``limit`` bytes."""
    parts, left = [], min(limit, entry.size)
    if getattr(entry, "recovered", False):
        # Una copia superficial: leer anota daños en el objeto, y el original se usa al guardar.
        for block in copy.copy(entry.content).chunks():
            clock.late()
            parts.append(block[:left])
            left -= len(parts[-1])
            if left <= 0:
                break
        return b"".join(parts)
    path = system_path(entry.path)
    if getattr(os.stat(path), "st_file_attributes", 0) & CLOUD:
        raise _Away
    with open(path, "rb") as stream:
        while left > 0:
            clock.late()
            block = stream.read(min(left, 1 << 20))
            if not block:
                break
            parts.append(block)
            left -= len(block)
    return b"".join(parts)


def show(data: bytes, size: int, box: tuple[int, int], clock: Clock) -> Preview:
    if not data.strip(b"\0"):
        return Preview(NOTHING, "Solo contiene ceros: su contenido ya no está." if len(data) == size else
                       "La parte revisada solo contiene ceros.")
    for start, reader in ((b"\xff\xd8\xff", _jpeg), (b"\x89PNG\r\n\x1a\n", _png), (b"GIF8", _gif), (b"BM", _bmp)):
        if data.startswith(start):
            picture = reader(data, box, clock)
            if picture:
                return picture
    if data.startswith(b"PK\3\4"):
        return _zip(data, size)
    if data.startswith(b"%PDF"):
        return Preview(NOTHING, "Documento PDF. Guárdalo para abrirlo.")
    text = _text(data[:TEXT])
    if text:
        return Preview(WORDS, "Se muestra solo el principio." if size > TEXT else "", text)
    return Preview(BYTES, "No hay vista previa para este formato. Estos son sus primeros bytes.", _dump(data[:256]))


# Texto

def _text(data: bytes) -> str:
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        text = data.decode("utf-16", "replace")
    else:
        if data.count(0) > len(data) // 50:
            return ""
        for encoding in ("utf-8-sig", "cp1252"):
            try:
                text = data.decode(encoding)
                break
            except UnicodeDecodeError as exc:
                if encoding == "utf-8-sig" and exc.start >= len(data) - 4:
                    text = data[:exc.start].decode(encoding)    # letra cortada al final
                    break
                text = data.decode("cp1252", "replace")
    if data.startswith(b"{\\rtf"):
        text = _rtf(text)
    odd = sum(not (c.isprintable() or c in "\r\n\t") for c in text)
    return _clean(text) if odd <= len(text) // 50 else ""


def _clean(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return "".join(c if c.isprintable() or c in "\n\t" else "�" for c in text)[:TEXT]


def _rtf(text: str) -> str:
    text = re.sub(r"\\'([0-9a-fA-F]{2})", lambda m: bytes([int(m[1], 16)]).decode("cp1252", "replace"), text)
    text = re.sub(r"\{\\(?:\*|fonttbl|colortbl|stylesheet|info)[^{}]*(?:\{[^{}]*\}[^{}]*)*\}", "", text)
    text = re.sub(r"\\(par|line)\b ?", "\n", text)
    return re.sub(r"\\[a-zA-Z]+-?\d* ?|[{}]", "", text).strip() or " "


def _dump(data: bytes) -> str:
    return "\n".join(f"{at:04x}  {data[at:at + 8].hex(' '):<23}  "
                     + "".join(chr(b) if 32 <= b < 127 else "·" for b in data[at:at + 8]) for at in range(0, len(data), 8))


# Documentos comprimidos

def _zip(data: bytes, size: int) -> Preview:
    if size > len(data):
        return Preview(NOTHING, "El archivo comprimido es demasiado grande para mostrarlo.")
    end = data.rfind(b"PK\5\6", max(0, len(data) - 66_000))
    if end < 0 or len(data) < end + 16:
        return Preview(NOTHING, "Al archivo le falta el final. Puede que no abra.")
    if int.from_bytes(data[end + 12:end + 16], "little") > MEMBER:
        return Preview(NOTHING, "Contiene demasiados elementos para mostrarlos.")
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        names = archive.namelist()
        inside = [name for name in ("word/document.xml", "content.xml", "xl/sharedStrings.xml") if name in names]
        inside = inside or sorted((n for n in names if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)), key=lambda n: (len(n), n))[:5]
        if inside:
            text = "\n".join(_document(archive, name) for name in inside).strip()
            if text:
                return Preview(WORDS, "Solo el texto, sin formato ni imágenes.", text[:TEXT])
        listing = "\n".join(_clean(name).replace("\n", " ") for name in names[:300])
    return Preview(WORDS, f"Archivo comprimido con {len(names):,} elementos:", listing)


def _document(archive: zipfile.ZipFile, name: str) -> str:
    with archive.open(name) as stream:
        xml = stream.read(MEMBER).decode("utf-8", "replace")
    xml = re.sub(r"</(?:w:p|text:p|text:h|a:p|si)>|<w:br/>", "\n", xml)
    xml = re.sub(r"<(?:w:tab|text:tab)/>|</(?:w:tc|table:table-cell)>", "\t", xml)
    return _clean(unescape(re.sub(r"<[^<>]*>", "", xml)))


# Imágenes

def _fit(width: int, height: int, box: tuple[int, int]) -> tuple[int, int]:
    ratio = min(1, box[0] / width, box[1] / height)
    return max(1, int(width * ratio)), max(1, int(height * ratio))


def _picture(rows: list[bytes], width: int, original: tuple[int, int], note: str = "") -> Preview:
    """Empaqueta filas RGB como PNG, que todas las versiones de Tk admiten."""
    def chunk(kind: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))

    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, len(rows), 8, 2, 0, 0, 0)) \
        + chunk(b"IDAT", zlib.compress(b"".join(b"\0" + row for row in rows), 1)) + chunk(b"IEND", b"")
    return Preview(IMAGE, note, png=png, width=original[0], height=original[1])


def _partial(done: int, total: int, late: bool) -> str:
    if done >= total:
        return ""
    share = f"{max(1, 100 * done // total)} %"
    return f"Se muestra el {share}: es una imagen grande." if late else f"Solo se pudo leer el {share} de la imagen: está dañada o incompleta."


def _too_big(width: int, height: int) -> Preview:
    return Preview(NOTHING, f"La imagen mide {width:,} × {height:,}: es demasiado grande para mostrarla.")


BLANK = 40      # gris de lo que no se pudo leer


def _png(data: bytes, box, clock: Clock) -> Preview | None:
    if data[12:16] != b"IHDR" or len(data) < 33:
        return None
    width, height, depth, color, _, _, interlace = struct.unpack(">IIBBBBB", data[16:29])
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}.get(color)
    if not width or not height or not channels or depth not in (1, 2, 4, 8, 16) or depth < 8 and channels > 1:
        return None
    if width * height > PIXELS:
        return _too_big(width, height)
    if interlace:
        return Preview(NOTHING, f"Imagen PNG entrelazada de {width:,} × {height:,}. Guárdala para verla.")
    out_width, out_height = _fit(width, height, box)
    line, bpp = (width * channels * depth + 7) // 8, max(1, channels * depth // 8)
    columns = [x * width // out_width for x in range(out_width)]
    wanted = [y * height // out_height for y in range(out_height)]
    palette, rows = [(i, i, i) for i in range(256)], []
    if color == 0 and depth < 8:
        palette = [(i * 255 // ((1 << depth) - 1),) * 3 for i in range(1 << depth)]
    engine, pending, last = zlib.decompressobj(), bytearray(), bytes(line)
    y, at, late = 0, 8, False

    def sample(row: bytes) -> bytes:
        if channels == 1:
            if depth == 16:
                values = [row[2 * x] for x in columns]
            elif depth == 8:
                values = [row[x] for x in columns]
            else:
                values = [row[x * depth >> 3] >> 8 - depth - (x * depth & 7) & (1 << depth) - 1 for x in columns]
            return bytes(c for value in values for c in (palette[value] if value < len(palette) else (0, 0, 0)))
        step, wide = depth // 8, channels * depth // 8
        out = bytearray()
        for x in columns:
            p = x * wide
            rgb = (row[p],) * 3 if channels == 2 else (row[p], row[p + step], row[p + 2 * step])
            if channels in (2, 4):      # transparencia sobre un fondo claro
                alpha = row[p + (channels - 1) * step]
                if alpha < 255:
                    rgb = tuple((c * alpha + 225 * (255 - alpha)) // 255 for c in rgb)
            out += bytes(rgb)
        return bytes(out)

    try:
        while y < height and at + 8 <= len(data) and not late:
            length, kind = struct.unpack(">I4s", data[at:at + 8])
            body, at = data[at + 8:at + 8 + length], at + 12 + length
            if kind == b"PLTE" and color == 3:
                palette = [tuple(body[i:i + 3]) for i in range(0, len(body) - 2, 3)]
                continue
            elif kind == b"IEND":
                break
            elif kind != b"IDAT":
                continue
            while body and y < height and not late:
                pending += engine.decompress(body, 1 << 18)
                body = engine.unconsumed_tail
                used = 0
                while len(pending) - used > line and y < height:
                    last = _unfilter(pending[used], bytes(pending[used + 1:used + 1 + line]), last, bpp)
                    used += line + 1
                    while len(rows) < out_height and wanted[len(rows)] == y:
                        rows.append(sample(last))
                    y += 1
                    if not y & 15 and clock.late():
                        late = True
                        break
                del pending[:used]
                if engine.eof:
                    break
    except (zlib.error, ValueError, struct.error):
        pass
    if not rows:
        return None
    rows += [bytes([BLANK]) * (3 * out_width)] * (out_height - len(rows))
    return _picture(rows, out_width, (width, height), _partial(y, height, late))


def _unfilter(kind: int, row: bytes, above: bytes, bpp: int) -> bytes:
    if kind == 0:
        return row
    size = len(row)
    if kind == 1:
        out = bytearray(size)
        for c in range(bpp):
            out[c::bpp] = bytes(value & 255 for value in accumulate(row[c::bpp]))
        return bytes(out)
    if kind == 2:       # suma de bytes hecha con enteros grandes
        low = int.from_bytes(b"\x7f" * size, "little")
        a, b = int.from_bytes(row, "little"), int.from_bytes(above, "little")
        return ((a & low) + (b & low) ^ (a ^ b) & ~low & (1 << 8 * size) - 1).to_bytes(size, "little")
    if kind not in (3, 4):
        raise ValueError("Filtro desconocido")
    out = bytearray(size)
    for c in range(min(bpp, size)):
        left = corner = 0
        if kind == 3:
            for i in range(c, size, bpp):
                out[i] = left = row[i] + (left + above[i] >> 1) & 255
            continue
        for i in range(c, size, bpp):
            up = above[i]
            pa, pb, pc = abs(up - corner), abs(left - corner), abs(left + up - 2 * corner)
            out[i] = left = row[i] + (left if pa <= pb and pa <= pc else up if pb <= pc else corner) & 255
            corner = up
    return bytes(out)


def _bmp(data: bytes, box, clock: Clock) -> Preview | None:
    if len(data) < 54:
        return None
    offset, header, width, height, _, depth, packed = struct.unpack("<IIiiHHI", data[10:34])
    flipped, height = height > 0, abs(height)
    if header < 40 or width <= 0 or not height or depth not in (8, 24, 32) or packed not in (0, 3):
        return None
    if width * height > PIXELS:
        return _too_big(width, height)
    out_width, out_height = _fit(width, height, box)
    line, wide = (width * depth + 31) // 32 * 4, depth // 8
    table = data[14 + header:offset]
    rows, done = [], 0
    for y in range(out_height):
        real = y * height // out_height
        start = offset + (height - 1 - real if flipped else real) * line
        row = data[start:start + line]
        if len(row) < line or clock.late():
            rows.append(bytes([BLANK]) * (3 * out_width))
            continue
        done += 1
        out = bytearray()
        for x in range(out_width):
            p = x * width // out_width * wide
            pixel = table[4 * row[p]:4 * row[p] + 3].ljust(3, b"\0") if wide == 1 else row[p:p + 3]
            out += pixel[::-1]
        rows.append(bytes(out))
    return _picture(rows, out_width, (width, height), _partial(done, out_height, False)) if done else None


def _gif(data: bytes, box, clock: Clock) -> Preview | None:
    width, height, flags = struct.unpack("<HHB", data[6:11])
    at, table = 13, b""
    if flags & 128:
        size = 3 << (flags & 7) + 1
        table, at = data[at:at + size], at + size
    while data[at:at + 1] == b"!":          # extensiones
        at += 2
        while data[at:at + 1] not in (b"", b"\0"):
            at += data[at] + 1
        at += 1
    if data[at:at + 1] != b"," or not width or not height:
        return None
    width, height, flags = struct.unpack("<HHB", data[at + 5:at + 10])
    at += 10
    if not width or not height or width * height > PIXELS // 4:
        return _too_big(width, height) if width and height else None
    if flags & 128:
        size = 3 << (flags & 7) + 1
        table, at = data[at:at + size], at + size
    small, at, codes = data[at], at + 1, bytearray()
    while data[at:at + 1] not in (b"", b"\0"):
        codes += data[at + 1:at + 1 + data[at]]
        at += data[at] + 1
    if not 1 <= small <= 8:
        return None
    clear, total = 1 << small, width * height
    base = [bytes([n]) for n in range(clear)] + [b"", b""]
    words, bits, out, last, acc, have, late = base[:], small + 1, bytearray(), b"", 0, 0, False
    for number, byte in enumerate(codes):
        if not number & 4095 and clock.late():
            late = True
            break
        acc |= byte << have
        have += 8
        while have >= bits:
            code = acc & (1 << bits) - 1
            acc >>= bits
            have -= bits
            if code == clear:
                words, bits, last = base[:], small + 1, b""
                continue
            if code == clear + 1 or code > len(words) or code == len(words) and not last:
                have = -1
                break
            word = words[code] if code < len(words) else last + last[:1]
            out += word
            if last and len(words) < 4096:
                words.append(last + word[:1])
                if len(words) == 1 << bits and bits < 12:
                    bits += 1
            last = word
        if have < 0 or len(out) >= total:
            break
    order = list(range(height))
    if flags & 64:      # entrelazada
        order = [*range(0, height, 8), *range(4, height, 8), *range(2, height, 4), *range(1, height, 2)]
    place = {y: n for n, y in enumerate(order)}
    out_width, out_height = _fit(width, height, box)
    colors = [table[3 * n:3 * n + 3].ljust(3, b"\0") for n in range(256)]
    blank, rows = bytes([BLANK]) * 3, []
    for y in range(out_height):
        start = place[y * height // out_height] * width
        rows.append(b"".join(colors[out[p]] if (p := start + x * width // out_width) < len(out) else blank
                             for x in range(out_width)))
    return _picture(rows, out_width, (width, height), _partial(min(len(out), total), total, late)) if out else None


# JPEG: decodificación a tamaño reducido. Con solo los primeros coeficientes de
# cada bloque de 8 × 8 se obtiene la foto a 1/8, 1/4 o 1/2 de su tamaño.

_ZIGZAG = [(n - c, c) if n % 2 else (c, n - c) for n in range(15) for c in range(n + 1) if c < 8 and n - c < 8]
_CLIP = bytes(1024) + bytes(range(256)) + b"\xff" * 1024


def _table(counts: bytes, symbols: bytes) -> list[int]:
    """Tabla de 16 bits: longitud del código en el byte alto y símbolo en el bajo."""
    table, code, at = [0] * 65536, 0, 0
    for length in range(1, 17):
        for symbol in symbols[at:at + counts[length - 1]]:
            first, span = code << 16 - length, 1 << 16 - length
            if first + span > 65536:
                raise ValueError("Tabla dañada")
            table[first:first + span] = [length << 8 | symbol] * span
            code += 1
        at += counts[length - 1]
        code <<= 1
    return table


class _Plane:
    def __init__(self, number: int, h: int, v: int, quant: int):
        self.number, self.h, self.v, self.quant = number, h, v, quant
        self.done = 0       # bloques decodificados
        self.wide = self.high = self.across = self.down = 0
        self.data = bytearray()


def _jpeg(data: bytes, box, clock: Clock) -> Preview | None:
    quants, tables, planes = {}, {}, []
    width = height = interval = scale = 0
    turn, plain, progressive, late, at = 1, False, False, False, 2
    while at + 4 <= len(data):
        if data[at] != 0xFF:
            at = data.find(b"\xff", at)
            if at < 0:
                break
            continue
        kind = data[at + 1]
        if kind == 0xFF or kind == 0 or 0xD0 <= kind <= 0xD8:
            at += 1 if kind == 0xFF else 2
            continue
        if kind == 0xD9:
            break
        length = data[at + 2] << 8 | data[at + 3]
        body, at = data[at + 4:at + 2 + length], at + 2 + length
        if kind == 0xDB:
            while len(body) >= 65:
                wide = body[0] >> 4
                size = 128 if wide else 64
                quants[body[0] & 15] = list(struct.unpack(">64H" if wide else "64B", body[1:1 + size]))
                body = body[1 + size:]
        elif kind == 0xC4:
            while len(body) >= 17:
                count = sum(body[1:17])
                tables[body[0]] = _table(body[1:17], body[17:17 + count])
                body = body[17 + count:]
        elif kind == 0xDD:
            interval = body[0] << 8 | body[1]
        elif kind == 0xE1 and body.startswith(b"Exif\0\0"):
            turn = _orientation(body[6:])
        elif kind == 0xEE and body.startswith(b"Adobe") and len(body) >= 12:
            plain = body[11] == 0       # RGB sin transformar
        elif kind in (0xC0, 0xC1, 0xC2) and not planes:
            progressive = kind == 0xC2
            height, width, count = body[1] << 8 | body[2], body[3] << 8 | body[4], body[5]
            if body[0] != 8 or not width or not height or count not in (1, 3):
                return Preview(NOTHING, "Variante de JPEG poco común. Guárdala para verla.") if width else None
            if width * height > PIXELS:
                return _too_big(width, height)
            planes = [_Plane(body[6 + 3 * n], body[7 + 3 * n] >> 4, body[7 + 3 * n] & 15, body[8 + 3 * n]) for n in range(count)]
            if any(not 1 <= p.h <= 4 or not 1 <= p.v <= 4 for p in planes):
                return None
            need = 8 * max(min(box[0], width) / width, min(box[1], height) / height)
            scale = 1 if progressive or need <= 1 else 2 if need <= 2 else 4 if need <= 4 else 8
            top, side = max(p.h for p in planes), max(p.v for p in planes)
            for p in planes:
                p.across, p.down = -(-width // (8 * top)) * p.h, -(-height // (8 * side)) * p.v
                p.wide, p.high = p.across * scale, p.down * scale
                p.data = bytearray(b"\x80") * (p.wide * p.high)
        elif 0xC3 <= kind <= 0xCF and kind not in (0xC4, 0xC8, 0xCC):
            return Preview(NOTHING, "Variante de JPEG poco común. Guárdala para verla.")
        elif kind == 0xDA and planes:
            count = body[0]
            chosen = [(next(p for p in planes if p.number == body[1 + 2 * n]), body[2 + 2 * n]) for n in range(count)]
            first, shift = body[1 + 2 * count], body[3 + 2 * count]
            end = re.compile(rb"\xff[^\x00\xff\xd0-\xd7]").search(data, at)
            stop = end.start() if end else len(data)
            if first == 0 and not shift >> 4 and not chosen[0][0].done:
                late = _scan(data[at:stop], chosen, tables, quants, interval, scale, shift & 15, progressive,
                             (width, height), planes, clock)
            at = stop
            if late or all(p.done for p in planes):
                break
    if not planes or not planes[0].done:
        return None
    lead = planes[0]
    note = _partial(lead.done, lead.across * lead.down, late)
    return _paint(planes, width, height, scale, box, plain, turn, note)


def _scan(coded: bytes, chosen, tables, quants, interval: int, scale: int, shift: int, progressive: bool,
          size: tuple[int, int], planes, clock: Clock) -> bool:
    """Decodifica una pasada. Devuelve True si se acabó el tiempo."""
    top, side = max(p.h for p in planes), max(p.v for p in planes)
    single = len(chosen) == 1
    if single:      # una pasada con un solo componente omite los bloques de relleno
        p = chosen[0][0]
        across, down = -(-size[0] * p.h // (8 * top)), -(-size[1] * p.v // (8 * side))
    else:
        across, down = -(-size[0] // (8 * top)), -(-size[1] // (8 * side))
    parts = re.split(rb"\xff+[\xd0-\xd7]", coded) if interval else [coded]
    span, total, area = interval or across * down, across * down, scale * scale
    plan = []
    for p, choice in chosen:
        quant = quants.get(p.quant, [1] * 64)
        basis = []
        for k, (u, v) in enumerate(_ZIGZAG):
            if u >= scale or v >= scale:
                basis.append(None)
                continue
            weight = quant[k] / 4 * (math.sqrt(0.5) if not u else 1) * (math.sqrt(0.5) if not v else 1)
            basis.append([weight * math.cos((2 * x + 1) * u * math.pi / (2 * scale)) * math.cos((2 * y + 1) * v * math.pi / (2 * scale))
                          for y in range(scale) for x in range(scale)])
        cells = [(0, 0)] if single else [(x, y) for y in range(p.v) for x in range(p.h)]
        plan.append((p, tables[choice >> 4], None if progressive else tables[16 | choice & 15], basis, cells,
                     1 if single else p.h, 1 if single else p.v))
    for number, part in enumerate(parts):
        mcu, last = number * span, min(total, (number + 1) * span)
        if mcu >= total:
            break
        part = part.replace(b"\xff\0", b"\xff")
        limit, position, acc, have = len(part) + 8, 0, 0, 0
        before = [0] * len(plan)
        try:
            while mcu < last:
                if not mcu & 255 and clock.late():
                    return True
                if position > limit:
                    break
                my, mx = divmod(mcu, across)
                for index, (p, dc, ac, basis, cells, step, rise) in enumerate(plan):
                    for cx, cy in cells:
                        if have < 32:
                            acc = (acc & (1 << have) - 1) << 48 | int.from_bytes(part[position:position + 6].ljust(6, b"\0"), "big")
                            position += 6
                            have += 48
                        found = dc[acc >> have - 16 & 65535]
                        if not found:
                            raise ValueError
                        have -= found >> 8
                        bits = found & 15
                        if bits:
                            have -= bits
                            value = acc >> have & (1 << bits) - 1
                            before[index] += value if value >> bits - 1 else value - (1 << bits) + 1
                        level = 128 + (before[index] << shift) * basis[0][0]
                        block = [level] * area if area > 1 else None
                        k = 1
                        while ac and k < 64:
                            if have < 32:
                                acc = (acc & (1 << have) - 1) << 48 | int.from_bytes(part[position:position + 6].ljust(6, b"\0"), "big")
                                position += 6
                                have += 48
                            found = ac[acc >> have - 16 & 65535]
                            if not found:
                                raise ValueError
                            have -= found >> 8
                            bits = found & 15
                            if not bits:
                                if found & 255 != 0xF0:
                                    break
                                k += 16
                                continue
                            k += found >> 4 & 15
                            have -= bits
                            if k > 63:
                                raise ValueError
                            if block and basis[k]:
                                value = acc >> have & (1 << bits) - 1
                                if not value >> bits - 1:
                                    value -= (1 << bits) - 1
                                block = [a + value * b for a, b in zip(block, basis[k])]
                            k += 1
                        x, y = (mx * step + cx) * scale, (my * rise + cy) * scale
                        if block:
                            for line in range(scale):
                                start = (y + line) * p.wide + x
                                p.data[start:start + scale] = bytes(
                                    0 if c < 0 else 255 if c > 255 else int(c) for c in block[line * scale:(line + 1) * scale])
                        else:
                            p.data[y * p.wide + x] = 0 if level < 0 else 255 if level > 255 else int(level)
                        p.done += 1
                mcu += 1
        except (ValueError, IndexError, OverflowError):
            pass        # se conserva lo decodificado y se sigue en el próximo punto de reinicio
    if single:          # sus bloques de relleno no se guardan: la pasada está completa
        p = chosen[0][0]
        if p.done >= total:
            p.done = p.across * p.down
    return False


def _paint(planes, width, height, scale, box, plain, turn, note) -> Preview:
    swap = turn in (5, 6, 7, 8)
    out_width, out_height = _fit(width, height, box[::-1] if swap else box)
    top, side = max(p.h for p in planes), max(p.v for p in planes)
    maps = [([min(p.wide - 1, x * width // out_width * scale * p.h // (8 * top)) for x in range(out_width)],
             [min(p.high - 1, y * height // out_height * scale * p.v // (8 * side)) * p.wide for y in range(out_height)])
            for p in planes]
    clip, rows = _CLIP, []
    for y in range(out_height):
        lines = []
        for p, (xs, ys) in zip(planes, maps):
            row = p.data[ys[y]:ys[y] + p.wide]
            lines.append([row[x] for x in xs])
        if len(lines) == 1:
            rows.append(bytes(c for value in lines[0] for c in (value, value, value)))
        elif plain:
            rows.append(bytes(c for pixel in zip(*lines) for c in pixel))
        else:
            out = bytearray()
            for light, blue, red in zip(*lines):
                blue, red, light = blue - 128, red - 128, light + 1024
                out += bytes((clip[light + (91881 * red >> 16)], clip[light - (22554 * blue + 46802 * red >> 16)],
                              clip[light + (116130 * blue >> 16)]))
            rows.append(bytes(out))
    if turn > 1:
        rows = _turn(rows, turn)
    return _picture(rows, len(rows[0]) // 3, (height, width) if swap else (width, height), note)


def _turn(rows: list[bytes], turn: int) -> list[bytes]:
    """Aplica la orientación con la que la cámara guardó la foto."""
    pixels = [[row[x:x + 3] for x in range(0, len(row), 3)] for row in rows]
    if turn in (5, 6, 7, 8):
        pixels = [list(column) for column in zip(*pixels)]
    if turn in (2, 3, 6, 7):
        pixels = [row[::-1] for row in pixels]
    if turn in (3, 4, 7, 8):
        pixels.reverse()
    return [b"".join(row) for row in pixels]


def _orientation(exif: bytes) -> int:
    order = {b"II": "little", b"MM": "big"}.get(exif[:2])
    if not order:
        return 1
    start = int.from_bytes(exif[4:8], order)
    for n in range(min(64, int.from_bytes(exif[start:start + 2], order))):
        field = exif[start + 2 + 12 * n:start + 14 + 12 * n]
        if int.from_bytes(field[:2], order) == 0x112:
            value = int.from_bytes(field[8:10], order)
            return value if 1 <= value <= 8 else 1
    return 1
