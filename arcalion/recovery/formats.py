"""Reconoce archivos por su contenido, calcula dónde terminan y si están completos."""
from __future__ import annotations

import re
import struct
import zipfile
import zlib
from dataclasses import dataclass
from typing import Callable

from .source import MB, Reader

LIMIT = 4096 * MB           # ningún archivo buscado por contenido supera esto


def _number(layout: str) -> Callable[..., int]:
    unpack = struct.Struct(layout).unpack_from
    return lambda data, at=0: unpack(data, at)[0]


u16, u32, u64 = _number("<H"), _number("<I"), _number("<Q")
b16, b32, b64 = _number(">H"), _number(">I"), _number(">Q")


@dataclass(frozen=True)
class Found:
    extension: str
    size: int
    complete: bool = True


def _find(r: Reader, needle: bytes, start: int, limit: int) -> int:
    """Posición de unos bytes, o -1."""
    limit = min(limit, r.size)
    keep = len(needle) - 1
    while start < limit:
        data = r.read(start, MB)
        at = data.find(needle)
        if at >= 0:
            return start + at
        if len(data) <= keep:
            return -1
        start += len(data) - keep
    return -1


# Cada función devuelve None si el contenido no es de ese tipo.

_JPEG_MARK = re.compile(rb"\xff[^\x00\xd0-\xd7\xff]|\x00{2048}", re.DOTALL)
_JPEG_VALID = {0xC4, 0xCC, 0xDA, 0xDB, 0xDC, 0xDD, 0xFE, *range(0xE0, 0xF0)}
_JPEG_FRAME = {*range(0xC0, 0xD0)} - {0xC4, 0xC8, 0xCC}


def jpeg(r: Reader) -> Found | None:
    if r.read(0, 3) != b"\xff\xd8\xff":
        return None
    at, scans, framed = 2, 0, False
    while at < min(r.size, 256 * MB):
        mark = r.read(at, 4)
        if len(mark) < 2 or mark[0] != 0xFF:
            break
        kind = mark[1]
        if kind == 0xFF:
            at += 1
            continue
        if kind == 0xD9:
            return Found("jpg", at + 2) if scans else None
        if len(mark) < 4 or kind not in _JPEG_VALID and kind not in _JPEG_FRAME:
            break
        framed = framed or kind in _JPEG_FRAME
        length = b16(mark, 2)
        if length < 2:
            break
        at += 2 + length
        if kind == 0xDA:
            scans += 1
            while True:
                data = r.read(at, MB)
                match = _JPEG_MARK.search(data)
                if match:
                    at += match.start()
                    break
                if len(data) < MB:
                    return Found("jpg", at + len(data), False)
                at += len(data) - 2048
    return Found("jpg", min(at, r.size), False) if framed else None


def png(r: Reader) -> Found | None:
    if r.read(0, 8) != b"\x89PNG\r\n\x1a\n":
        return None
    at = 8
    while True:
        chunk = r.read(at, 8)
        if len(chunk) < 8 or not chunk[4:].isalpha():
            return Found("png", at, False)
        length = b32(chunk)
        if at + 12 + length > r.size or length > 512 * MB:
            return Found("png", at, False)
        data = r.read(at + 4, length + 8)
        if zlib.crc32(data[:-4]) != b32(data, len(data) - 4):
            return Found("png", at, False)
        at += 12 + length
        if chunk[4:] == b"IEND":
            return Found("png", at)


def gif(r: Reader) -> Found | None:
    start = r.read(0, 13)
    if start[:6] not in (b"GIF87a", b"GIF89a") or len(start) < 13:
        return None
    at = 13 + (3 << (start[10] & 7) + 1 if start[10] & 0x80 else 0)

    def blocks(at):
        while at < r.size:
            length = r.read(at, 1)[0]
            at += 1 + length
            if not length:
                return at
        return at

    while at < r.size:
        kind = r.read(at, 10)
        if kind[:1] == b";":
            return Found("gif", at + 1)
        if kind[:1] == b"!":
            at = blocks(at + 2)
        elif kind[:1] == b"," and len(kind) == 10:
            at = blocks(at + 11 + (3 << (kind[9] & 7) + 1 if kind[9] & 0x80 else 0))
        else:
            break
    return Found("gif", min(at, r.size), False)


def bmp(r: Reader) -> Found | None:
    h = r.read(0, 34)
    if h[:2] != b"BM" or len(h) < 34 or u32(h, 6) or u32(h, 14) not in (12, 40, 52, 56, 108, 124):
        return None
    size, pixels = u32(h, 2), u32(h, 10)
    return Found("bmp", size, size <= r.size) if 26 <= pixels < size else None


def riff(r: Reader) -> Found | None:
    h = r.read(0, 12)
    kind = {b"WAVE": "wav", b"AVI ": "avi", b"WEBP": "webp"}.get(h[8:12])
    if h[:4] != b"RIFF" or not kind:
        return None
    at = 8 + u32(h, 4)
    while kind == "avi" and (more := r.read(at, 12))[:4] == b"RIFF" and more[8:] == b"AVIX":
        at += 8 + u32(more, 4)
    return Found(kind, at + (at & 1 if kind != "wav" else 0), at <= r.size)


_PDF_MORE = re.compile(rb"\s*(\d+ \d+ obj|xref|%)")


def pdf(r: Reader) -> Found | None:
    start = r.read(0, 1024)
    if start[:5] != b"%PDF-":
        return None
    linear = re.search(rb"/Linearized.{0,200}?/L\s+(\d+)", start, re.DOTALL)
    if linear and b"%%EOF" in r.read(int(linear[1]) - 16, 16):
        return Found("pdf", int(linear[1]))
    at = 0
    limit = min(r.size, 1024 * MB)
    while (end := _find(r, b"%%EOF", at, limit)) >= 0:
        at = end + 5
        tail = r.read(at, 64)
        if not _PDF_MORE.match(tail):   # sin actualizaciones añadidas al final
            at += 2 if tail[:2] == b"\r\n" else tail[:1] in (b"\n", b"\r")
            return Found("pdf", at)
    return Found("pdf", at or min(r.size, MB), False)


def _zip_kind(names: list[str], first: bytes) -> str:
    known = set(names)
    if "[Content_Types].xml" in known:
        for folder, kind in (("word/", "docx"), ("xl/", "xlsx"), ("ppt/", "pptx")):
            if any(name.startswith(folder) for name in names):
                return kind
    if "mimetype" in known:
        for mark, kind in ((b"opendocument.text", "odt"), (b"opendocument.spreadsheet", "ods"),
                           (b"opendocument.presentation", "odp"), (b"epub", "epub")):
            if mark in first:
                return kind
    if "AndroidManifest.xml" in known:
        return "apk"
    return "jar" if "META-INF/MANIFEST.MF" in known else "zip"


def zipped(r: Reader) -> Found | None:
    first = r.read(0, 256)
    if first[:4] != b"PK\3\4" or len(first) < 30 or not 0 < u16(first, 26) < 1024:
        return None
    at, limit = 0, min(r.size, LIMIT)
    while (end := _find(r, b"PK\5\6", at, limit)) >= 0:
        tail = r.read(end, 22)
        if len(tail) == 22:
            size, offset = u32(tail, 12), u32(tail, 16)
            zip64 = 0xFFFFFFFF in (size, offset)
            if zip64 or offset + size == end:
                names = []
                if not zip64:
                    table, position = r.read(offset, min(size, 4 * MB)), 0
                    while table[position:position + 4] == b"PK\1\2" and position + 46 <= len(table):
                        n, x, c = struct.unpack_from("<HHH", table, position + 28)
                        names.append(table[position + 46:position + 46 + n].decode("utf-8", "replace"))
                        position += 46 + n + x + c
                return Found(_zip_kind(names, first), end + 22 + u16(tail, 20))
        at = end + 4
    return Found("zip", min(r.size, 16 * MB), False)


_ATOMS = {b"ftyp", b"moov", b"mdat", b"free", b"skip", b"wide", b"moof", b"mfra", b"sidx", b"styp", b"meta",
          b"uuid", b"pnot", b"udta", b"PICT", b"prft", b"emsg", b"ssix"}
_BRANDS = {b"qt  ": "mov", b"M4A ": "m4a", b"M4B ": "m4a", b"heic": "heic", b"heix": "heic", b"mif1": "heic",
           b"msf1": "heic", b"avif": "avif", b"crx ": "cr3"}


def mp4(r: Reader) -> Found | None:
    h = r.read(0, 12)
    if h[4:8] not in (b"ftyp", b"moov", b"mdat", b"wide") or len(h) < 12:
        return None
    kind = "mov"
    if h[4:8] == b"ftyp":
        kind = _BRANDS.get(h[8:12]) or ("3gp" if h[8:10] == b"3g" else "mp4")
    at, seen = 0, set()
    while len(atom := r.read(at, 16)) >= 8 and atom[4:8] in _ATOMS:
        if atom[4:8] == b"ftyp" and at:
            break       # empieza otro archivo
        length = b32(atom)
        if length == 1 and len(atom) == 16:
            length = b64(atom, 8)
        if length < 8:
            break
        seen.add(atom[4:8])
        if at + length > r.size:
            return Found(kind, r.size, False)
        at += length
    if h[4:8] != b"ftyp" and not {b"moov", b"mdat"} <= seen:
        return None
    return Found(kind, at, bool(seen & {b"moov", b"meta", b"moof"}))


_BITRATES = {3: (0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320),
             2: (0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160)}


def _mp3_frame(h: bytes) -> int:
    if len(h) < 4 or h[0] != 0xFF or h[1] & 0xE6 != 0xE2:   # solo capa III
        return 0
    version, rate, frequency = h[1] >> 3 & 3, h[2] >> 4, h[2] >> 2 & 3
    if version == 1 or rate in (0, 15) or frequency == 3:
        return 0
    bitrate = _BITRATES[3 if version == 3 else 2][rate] * 1000
    sample = (44100, 48000, 32000)[frequency] >> {3: 0, 2: 1, 0: 2}[version]
    return (144 if version == 3 else 72) * bitrate // sample + (h[2] >> 1 & 1)


def mp3(r: Reader) -> Found | None:
    h, at = r.read(0, 10), 0
    if h[:3] == b"ID3" and len(h) == 10 and h[3] < 5:
        at = 10 + (h[6] << 21 | h[7] << 14 | h[8] << 7 | h[9])
    frames = 0
    while length := _mp3_frame(r.read(at, 4)):
        at += length
        frames += 1
    if frames < 8:
        return None
    if r.read(at, 3) == b"TAG":
        at += 128
    return Found("mp3", min(at, r.size), at <= r.size)


def ogg(r: Reader) -> Found | None:
    if r.read(0, 5) != b"OggS\0":
        return None
    at, last = 0, 0
    while len(page := r.read(at, 27)) == 27 and page[:4] == b"OggS":
        last = page[5]
        at += 27 + page[26] + sum(r.read(at + 27, page[26]))
    return Found("ogg", min(at, r.size), bool(last & 4) and at <= r.size)


def _crc_table(polynomial: int, bits: int) -> list[int]:
    table, top = [], 1 << bits - 1
    for value in range(256):
        value <<= bits - 8
        for _ in range(8):
            value = (value << 1 ^ (polynomial if value & top else 0)) & (1 << bits) - 1
        table.append(value)
    return table


_CRC8, _CRC16 = _crc_table(0x07, 8), _crc_table(0x8005, 16)


def _flac_frame(h: bytes) -> bool:
    """Comprueba la cabecera de un bloque de audio con su suma de control."""
    if len(h) < 6 or h[0] != 0xFF or h[1] & 0xFE != 0xF8 or not h[2] >> 4 or h[2] & 15 == 15 or h[3] & 1:
        return False
    lead = h[4]
    extra = 0 if lead < 0x80 else {6: 1, 14: 2, 30: 3, 62: 4, 126: 5}.get(lead >> (5 if lead < 0xE0 else 4 if lead < 0xF0
                                                                       else 3 if lead < 0xF8 else 2 if lead < 0xFC else 1), 6)
    end = 5 + extra + {6: 1, 7: 2}.get(h[2] >> 4, 0) + {12: 1, 13: 2, 14: 2}.get(h[2] & 15, 0)
    value = 0
    for byte in h[:end]:
        value = _CRC8[value ^ byte]
    return end < len(h) and value == h[end]


def flac(r: Reader) -> Found | None:
    h = r.read(0, 42)
    if h[:4] != b"fLaC" or h[4] & 0x7F or len(h) < 42:
        return None
    biggest = int.from_bytes(h[15:18], "big") or 256 * 1024
    block, samples = b16(h, 10), int.from_bytes(h[21:26], "big") & 0xFFFFFFFFF
    at, final = 4, False
    while not final and len(meta := r.read(at, 4)) == 4:
        final = bool(meta[0] & 0x80)
        at += 4 + int.from_bytes(meta[1:], "big")
    if not _flac_frame(r.read(at, 24)):
        return Found("flac", min(at, r.size), False)
    frames = 1
    while True:
        data = r.read(at, biggest + 24)
        following = next((m.start() for m in re.finditer(rb"\xff[\xf8\xf9]", data)
                          if m.start() and _flac_frame(data[m.start():m.start() + 24])), 0)
        if not following:
            break
        at += following
        frames += 1
    # El último bloque termina donde su suma de control da cero.
    value, end, settled = 0, 0, False
    for position, byte in enumerate(data[:biggest], 1):
        value = (value << 8 & 0xFFFF) ^ _CRC16[value >> 8 ^ byte]
        # Los ceros que siguen no cambian la suma: se conserva el primero.
        if not value and not settled:
            end = position
        settled = not value
    return Found("flac", at + (end or len(data)), bool(end) and frames * block >= samples)


def rtf(r: Reader) -> Found | None:
    if r.read(0, 5) != b"{\\rtf":
        return None
    at = depth = 0
    limit = min(r.size, 64 * MB)
    while at < limit:
        data = r.read(at, MB)
        for match in re.finditer(rb"\\.|[{}\0]", data, re.DOTALL):
            mark = match[0]
            if mark == b"{":
                depth += 1
            elif mark == b"}":
                depth -= 1
                if not depth:
                    return Found("rtf", at + match.end())
            elif mark == b"\0":
                return Found("rtf", at + match.start(), False)
        at += len(data)
    return Found("rtf", limit, False)


def ole(r: Reader) -> Found | None:
    h = r.read(0, 512)
    if h[:8] != b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" or len(h) < 512 or u16(h, 30) not in (9, 12):
        return None
    sector = 1 << u16(h, 30)
    table = [s for s in struct.unpack_from("<109I", h, 76) if s < 0xFFFFFFFA]
    following, guard = u32(h, 68), 0
    while following < 0xFFFFFFFA and guard < 4096:
        more = r.read((following + 1) * sector, sector)
        if len(more) < sector:
            break
        numbers = struct.unpack(f"<{sector // 4}I", more)
        table += [s for s in numbers[:-1] if s < 0xFFFFFFFA]
        following, guard = numbers[-1], guard + 1
    last, complete = 0, len(table) == u32(h, 44)
    for index, number in enumerate(table):
        block = r.read((number + 1) * sector, sector)
        if len(block) < sector:
            complete = False
            break
        for item, value in enumerate(struct.unpack(f"<{sector // 4}I", block)):
            if value != 0xFFFFFFFF:
                last = max(last, index * sector // 4 + item)
    size = (last + 2) * sector
    names = r.read((u32(h, 48) + 1) * sector, 4 * sector)
    if not names.startswith("Root Entry".encode("utf-16le")):
        complete = False
    kind = "doc"
    for mark, extension in (("Workbook", "xls"), ("Book", "xls"), ("PowerPoint", "ppt"), ("__nameid", "msg")):
        if mark.encode("utf-16le") in names:
            kind = extension
            break
    return Found(kind, size, complete and size <= r.size)


def tiff(r: Reader) -> Found | None:
    h = r.read(0, 12)
    if h[:4] not in (b"II*\0", b"MM\0*") or len(h) < 12:
        return None
    order = "<" if h[:1] == b"I" else ">"
    sizes = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 6: 1, 7: 1, 8: 2, 9: 4, 10: 8, 11: 4, 12: 8, 13: 4}
    pending, seen, end, images = [struct.unpack_from(order + "I", h, 4)[0]], set(), 8, 0
    while pending and len(seen) < 64:
        at = pending.pop()
        if not at or at in seen:
            continue
        seen.add(at)
        count = r.read(at, 2)
        if len(count) < 2 or not 0 < (count := struct.unpack(order + "H", count)[0]) < 1000:
            return Found("tif", end, False) if images else None
        table = r.read(at + 2, count * 12 + 4)
        if len(table) < count * 12 + 4:
            return Found("tif", end, False) if images else None
        end = max(end, at + 6 + count * 12)
        values = {}
        for number in range(count):
            tag, kind, amount = struct.unpack_from(order + "HHI", table, number * 12)
            width = sizes.get(kind, 0) * amount
            if width > 4:
                where = struct.unpack_from(order + "I", table, number * 12 + 8)[0]
                end = max(end, where + width)
                raw = r.read(where, min(width, 4 * MB))
            else:
                raw = table[number * 12 + 8:number * 12 + 12]
            if tag in (273, 279, 324, 325, 330, 513, 514, 34665) and kind in (3, 4, 13):
                unit = sizes[kind]
                raw = raw[:min(width, len(raw)) // unit * unit]
                values[tag] = struct.unpack(f"{order}{len(raw) // unit}{'H' if unit == 2 else 'I'}", raw)
        for starts, lengths in ((273, 279), (324, 325), (513, 514)):
            for start, length in zip(values.get(starts, ()), values.get(lengths, ())):
                end = max(end, start + length)
                images += 1
        pending += [*values.get(330, ()), *values.get(34665, ()),
                    struct.unpack_from(order + "I", table, count * 12)[0]]
    if not images:
        return None
    return Found("cr2" if h[8:10] == b"CR" else "tif", min(end, r.size), end <= r.size)


def _vint(data: bytes, at: int, keep: bool) -> tuple[int, int]:
    """Número de longitud variable de Matroska: valor y bytes ocupados."""
    if at >= len(data) or not data[at]:
        return 0, 0
    width = 9 - data[at].bit_length()
    raw = int.from_bytes(data[at:at + width], "big")
    return (raw if keep else raw & (1 << 7 * width) - 1), width


def matroska(r: Reader) -> Found | None:
    h = r.read(0, 128)
    if h[:4] != b"\x1aE\xdf\xa3":
        return None
    kind = "webm" if b"webm" in h else "mkv"
    length, width = _vint(h, 4, False)
    at = 4 + width + length
    segment = r.read(at, 16)
    if segment[:4] != b"\x18\x53\x80\x67":
        return None
    length, width = _vint(segment, 4, False)
    at += 4 + width
    if length != (1 << 7 * width) - 1:
        return Found(kind, min(at + length, r.size), at + length <= r.size)
    known = {0x114D9B74, 0x1549A966, 0x1654AE6B, 0x1F43B675, 0x1C53BB6B, 0x1254C367, 0x1043A770, 0x1941A469, 0xEC, 0xBF}
    while True:
        part = r.read(at, 16)
        name, first = _vint(part, 0, True)
        if name not in known:
            return Found(kind, at)
        length, width = _vint(part, first, False)
        if not width or length == (1 << 7 * width) - 1 or at + first + width + length > r.size:
            return Found(kind, at, False)
        at += first + width + length


def asf(r: Reader) -> Found | None:
    h = r.read(0, 4096)
    if h[:16] != bytes.fromhex("3026b2758e66cf11a6d900aa0062ce6c"):
        return None
    at = h.find(bytes.fromhex("a1dcab8c47a9cf118ee400c00c205365"))
    if at < 0 or at + 48 > len(h):
        return None
    size = u64(h, at + 40)
    video = bytes.fromhex("c0ef19bc4d5bcf11a8fd00805f5c442b") in h
    return Found("wmv" if video else "wma", min(size, r.size), size <= r.size) if 0 < size < LIMIT * 16 else None


def sqlite(r: Reader) -> Found | None:
    h = r.read(0, 100)
    if h[:16] != b"SQLite format 3\0" or len(h) < 100:
        return None
    size = (b16(h, 16) if b16(h, 16) != 1 else 65536) * b32(h, 28)
    return Found("sqlite", size, size <= r.size) if size else None


def seven_zip(r: Reader) -> Found | None:
    h = r.read(0, 32)
    if h[:6] != b"7z\xbc\xaf\x27\x1c" or len(h) < 32 or zlib.crc32(h[12:32]) != u32(h, 8):
        return None
    size = 32 + u64(h, 12) + u64(h, 20)
    if size > r.size:
        return Found("7z", r.size, False)
    length = u64(h, 20)
    good = length > 64 * MB or zlib.crc32(r.read(size - length, length)) == u32(h, 28)
    return Found("7z", size, good)


def rar(r: Reader) -> Found | None:
    h = r.read(0, 8)
    if h == b"Rar!\x1a\7\1\0":
        at = 8
        while at < r.size:
            block = r.read(at, 64)

            def number(p):
                value = shift = 0
                while p < len(block):
                    value |= (block[p] & 127) << shift
                    p += 1
                    if not block[p - 1] & 128:
                        break
                    shift += 7
                return value, p

            size, p = number(4)
            start = p
            if not size or size > 2 * MB or zlib.crc32(r.read(at + 4, p - 4 + size)) != u32(block):
                return Found("rar", at, False)
            kind, p = number(p)
            flags, p = number(p)
            if flags & 1:
                _, p = number(p)
            data = number(p)[0] if flags & 2 else 0
            at += start + size + data
            if kind == 5:
                return Found("rar", at, at <= r.size)
    elif h[:7] == b"Rar!\x1a\7\0":
        at = 7
        while len(block := r.read(at, 11)) >= 7 and 0x72 <= block[2] <= 0x7B:
            size = u16(block, 5)
            if size < 7:
                break
            at += size + (u32(block, 7) if u16(block, 3) & 0x8000 and len(block) == 11 else 0)
            if block[2] == 0x7B:
                return Found("rar", at, at <= r.size)
    else:
        return None
    return Found("rar", min(at, r.size), False)


def gzipped(r: Reader) -> Found | None:
    h = r.read(0, 10)
    if h[:3] != b"\x1f\x8b\x08" or len(h) < 10 or h[3] & 0xE0:
        return None
    engine, at = zlib.decompressobj(31), 0
    try:
        while data := r.read(at, MB):
            engine.decompress(data, 8 * MB)
            while engine.unconsumed_tail:
                engine.decompress(engine.unconsumed_tail, 8 * MB)
            at += len(data)
            if engine.eof:
                return Found("gz", at - len(engine.unused_data))
            if at > 1024 * MB:
                break
    except zlib.error:
        return Found("gz", at, False) if at else None
    return Found("gz", at, False)


# Bytes iniciales, posición y función que mide el archivo.
SIGNATURES: list[tuple[bytes, int, Callable[[Reader], Found | None]]] = [
    (b"\xff\xd8\xff", 0, jpeg), (b"\x89PNG", 0, png), (b"GIF8", 0, gif), (b"BM", 0, bmp), (b"RIFF", 0, riff),
    (b"%PDF-", 0, pdf), (b"PK\3\4", 0, zipped), (b"ftyp", 4, mp4), (b"moov", 4, mp4), (b"mdat", 4, mp4),
    (b"wide", 4, mp4), (b"ID3", 0, mp3), (b"\xff\xfb", 0, mp3), (b"\xff\xf3", 0, mp3), (b"\xff\xfa", 0, mp3),
    (b"OggS", 0, ogg), (b"fLaC", 0, flac), (b"{\\rtf", 0, rtf), (b"\xd0\xcf\x11\xe0", 0, ole),
    (b"II*\0", 0, tiff), (b"MM\0*", 0, tiff), (b"\x1aE\xdf\xa3", 0, matroska), (b"\x30\x26\xb2\x75", 0, asf),
    (b"SQLite format 3\0", 0, sqlite), (b"7z\xbc\xaf", 0, seven_zip), (b"Rar!", 0, rar), (b"\x1f\x8b\x08", 0, gzipped),
]

# Extensiones cuyo contenido debe empezar por una firma conocida.
KNOWN = {"jpg", "jpeg", "png", "gif", "bmp", "wav", "avi", "webp", "pdf", "zip", "docx", "xlsx", "pptx", "odt", "ods",
         "odp", "epub", "apk", "jar", "mp4", "mov", "m4a", "heic", "3gp", "cr3", "mp3", "ogg", "flac", "rtf", "doc",
         "xls", "ppt", "msg", "tif", "tiff", "cr2", "nef", "dng", "mkv", "webm", "wmv", "wma", "sqlite", "7z", "rar", "gz"}


def matcher(start: bytes) -> Callable[[Reader], Found | None] | None:
    return next((measure for magic, at, measure in SIGNATURES if start.startswith(magic, at)), None)


def looks_right(extension: str, start: bytes) -> bool | None:
    """Si el inicio corresponde a un archivo conocido. None si ese tipo no se puede juzgar."""
    if not start or start.count(0) == len(start):
        return False if start else None
    if extension.lower().lstrip(".") not in KNOWN:
        return None
    return matcher(start) is not None


# Extensiones normales de cada tipo de contenido.
_FAMILY = {jpeg: ("jpg", "jpeg", "jpe", "jfif", "mpo"), png: ("png", "apng"), gif: ("gif",), riff: ("wav", "avi", "webp"),
           pdf: ("pdf", "ai"), mp4: ("mp4", "mov", "m4a", "m4v", "m4b", "heic", "heif", "avif", "3gp", "3g2", "cr3", "qt", "insv"),
           rtf: ("rtf", "doc"), tiff: ("tif", "tiff", "cr2", "nef", "dng", "arw", "orf", "rw2", "pef", "srw"),
           matroska: ("mkv", "webm", "mka"), asf: ("wmv", "wma", "asf"), seven_zip: ("7z",), rar: ("rar", "cbr"),
           zipped: ("zip", "docx", "xlsx", "pptx", "odt", "ods", "odp", "epub", "apk", "jar"),
           ole: ("doc", "xls", "ppt", "msg")}
_GENERIC = (zipped, ole)    # contenedores que usan muchos programas con extensiones propias


def disguise(name: str, start: bytes) -> str:
    """Tipo real de un archivo cuya extensión anuncia otra cosa, o texto vacío."""
    extension = name.rpartition(".")[2].lower() if "." in name else ""
    measure = matcher(start)
    if measure not in _FAMILY or extension in _FAMILY[measure]:
        return ""
    if measure in _GENERIC and extension not in KNOWN | {"txt", "csv", "dat", "bin", "log", "dll", "exe"}:
        return ""
    return _FAMILY[measure][0]


TEXTS = {"txt", "csv", "html", "htm", "xml", "json", "md", "log", "ini", "rtf", "py", "js", "css", "sql", "srt"}


def check(r: Reader, extension: str) -> str:
    """Motivo por el que un archivo recuperado parece dañado, o texto vacío."""
    extension = extension.lower().lstrip(".")
    if extension in TEXTS and r.read(0, 2) not in (b"\xff\xfe", b"\xfe\xff"):
        # Un texto no lleva ceros: 64 seguidos son un tramo vaciado.
        if any(bytes(64) in r.read(at, MB + 64) for at in range(0, min(r.size, 64 * MB), MB)):
            return "Tiene tramos vacíos"
    if extension not in KNOWN or not r.size:
        return ""
    measure = matcher(r.read(0, 32))
    found = measure(r) if measure else None
    if not found:
        return f"El contenido no es de un .{extension}"
    if not found.complete or measure is mp3 and found.size < r.size - 4096:
        return "Está incompleto o dañado"
    if measure is zipped and r.size < 512 * MB:
        try:
            with zipfile.ZipFile(_Stream(r)) as archive:
                if archive.testzip():
                    return "Tiene partes dañadas"
        except (zipfile.BadZipFile, zlib.error, EOFError, ValueError):
            return "Tiene partes dañadas"
        except (RuntimeError, NotImplementedError):
            pass    # protegido con contraseña: no se puede comprobar
    return ""


class _Stream:
    """Adapta un lector a lo que espera zipfile."""

    def __init__(self, r: Reader):
        self.r, self.at = r, 0

    def seekable(self) -> bool:
        return True

    def tell(self) -> int:
        return self.at

    def seek(self, offset: int, whence: int = 0) -> int:
        self.at = offset + (0, self.at, self.r.size)[whence]
        return self.at

    def read(self, count: int = -1) -> bytes:
        data = self.r.read(self.at, self.r.size - self.at if count is None or count < 0 else count)
        self.at += len(data)
        return data
