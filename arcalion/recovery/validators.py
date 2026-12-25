"""Validadores que leen un archivo por partes y avisan en cuanto deja de tener sentido.

Se pueden copiar en cualquier punto. Eso permite probar muchas continuaciones
posibles desde el mismo lugar, que es la base para reunir archivos fragmentados.
"""
from __future__ import annotations

import re
import zlib

from .formats import b16, b32, u16, u32

INFLATE_LIMIT = 64 * 1024 * 1024


class Inflate:
    """Cadena deflate con control del tamaño en memoria."""

    def __init__(self, window: int):
        self.engine, self.crc, self.length = zlib.decompressobj(window), 0, 0

    def copy(self) -> Inflate:
        other = Inflate.__new__(Inflate)
        other.engine, other.crc, other.length = self.engine.copy(), self.crc, self.length
        return other

    def feed(self, data: bytes, check=None) -> bool:
        """``check`` recibe la posición y el texto descomprimido, y puede rechazarlo."""
        try:
            while data:
                out = self.engine.decompress(data, INFLATE_LIMIT)
                if check and out and not check(self.length, out):
                    return False
                self.crc = zlib.crc32(out, self.crc)
                self.length += len(out)
                data = self.engine.unconsumed_tail
                if self.engine.eof:
                    break
        except zlib.error:
            return False
        return True


class Validator:
    """``feed`` devuelve falso si los datos no pueden continuar el archivo."""
    extension = ""
    memory = 24             # bloques que puede tardar en notarse un dato ajeno
    checked = True          # si trae sumas de control

    def __init__(self):
        self.buffer = b""
        self.size = 0           # bytes que ya se sabe que pertenecen al archivo
        self.finished = False
        self.rough = self.rows = 0      # diferencia acumulada entre filas de una imagen

    def copy(self):
        other = self.__class__.__new__(self.__class__)
        other.__dict__.update(self.__dict__)
        for name, value in self.__dict__.items():
            if isinstance(value, Inflate):
                setattr(other, name, value.copy())
        return other

    def feed(self, data: bytes) -> bool:
        self.buffer += data
        while not self.finished:
            step = self.step()
            if step is None:        # hacen falta más datos
                return True
            if step is False:
                return False
        return True

    def begin(self) -> None:
        """Empieza a medir la suavidad de una unión."""
        self.rough = self.rows = 0

    def take(self, count: int) -> bytes:
        data, self.buffer = self.buffer[:count], self.buffer[count:]
        self.size += len(data)
        return data

    def step(self) -> bool | None:
        raise NotImplementedError


class Png(Validator):
    """Cada bloque trae CRC-32 y la imagen es una sola cadena deflate."""
    extension = "png"

    def __init__(self):
        super().__init__()
        self.left, self.crc, self.kind = -1, 0, b""
        self.pixels = Inflate(15)
        self.stride = 0

    def _rows(self, at: int, out: bytes) -> bool:
        """Cada fila empieza con su tipo de filtro, un número del 0 al 4."""
        return not self.stride or all(value < 5 for value in out[-at % self.stride::self.stride])

    def step(self):
        if not self.size:
            if len(self.buffer) < 8:
                return None
            return self.take(8) == b"\x89PNG\r\n\x1a\n"
        if self.left < 0:
            if len(self.buffer) < 8:
                return None
            head = self.take(8)
            self.left, self.kind, self.crc = b32(head), head[4:], zlib.crc32(head[4:])
            return self.kind.isalpha() and self.left < 1 << 29 and (self.size > 16 or self.kind == b"IHDR")
        if self.left:
            if not self.buffer:
                return None
            if self.kind == b"IHDR":
                if len(self.buffer) < 13 or self.left != 13:
                    return None if self.left == 13 else False
                depth, color, interlaced = self.buffer[8], self.buffer[9], self.buffer[12]
                samples = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}.get(color)
                if not samples or depth not in (1, 2, 4, 8, 16):
                    return False
                self.stride = 0 if interlaced else 1 + (b32(self.buffer) * samples * depth + 7) // 8
            data = self.take(self.left)
            self.left -= len(data)
            self.crc = zlib.crc32(data, self.crc)
            return self.kind != b"IDAT" or self.pixels.feed(data, self._rows)
        if len(self.buffer) < 4:
            return None
        if b32(self.take(4)) != self.crc:
            return False
        self.left = -1
        if self.kind != b"IEND":
            return True
        self.finished = self.pixels.engine.eof
        return self.finished


class Gzip(Validator):
    extension = "gz"

    def __init__(self):
        super().__init__()
        self.data = Inflate(31)

    def step(self):
        if not self.buffer:
            return None
        if not self.size and not self.buffer.startswith(b"\x1f"):
            return False
        data = self.take(len(self.buffer))
        if not self.data.feed(data):
            return False
        if self.data.engine.eof:
            self.size -= len(self.data.engine.unused_data)
            self.finished = True
        return True


_PRINTABLE = bytes([9, 10, 13, *range(32, 127), *range(128, 256)])
_TEXTUAL = (".xml", ".rels", ".txt", ".html", ".xhtml", ".htm", ".csv", ".json", ".css", ".opf", ".ncx")


class Zip(Validator):
    """Cada archivo interno trae CRC-32. El índice final confirma el conjunto."""
    extension = "zip"

    def __init__(self):
        super().__init__()
        self.state = "header"
        self.entry: tuple = ()
        self.data: Inflate | None = None
        self.crc = self.left = self.start = self.count = 0
        self.names: list[str] = []
        self.first = b""

    def _text(self, _: int, out: bytes) -> bool:
        """Los documentos de Office y de texto no contienen bytes de control."""
        return not out.translate(None, _PRINTABLE)

    def step(self):
        if self.state == "stored":
            if not self.left:
                self.state = "header"
                return self.crc == self.entry[0]
            if not self.buffer:
                return None
            data = self.take(self.left)
            self.left -= len(data)
            self.crc = zlib.crc32(data, self.crc)
            return True
        if self.state == "deflate":
            if not self.buffer:
                return None
            data = self.take(len(self.buffer))
            if not self.data.feed(data, self._text if self.names[-1].lower().endswith(_TEXTUAL) else None):
                return False
            if self.data.engine.eof:
                rest = self.data.engine.unused_data
                self.buffer, self.size = rest, self.size - len(rest)
                self.state = "descriptor" if self.entry[2] else "header"
                return self.entry[2] or self.data.crc == self.entry[0]
            return True
        if self.state == "descriptor":
            if len(self.buffer) < 16:
                return None
            at = 4 if self.buffer[:4] == b"PK\7\x08" else 0
            if u32(self.buffer, at) != self.data.crc:
                return False
            self.take(at + 12)
            self.state = "header"
            return True
        if len(self.buffer) < 4:
            return None
        mark = self.buffer[:4]
        if mark == b"PK\3\4":
            if len(self.buffer) < 30:
                return None
            method, crc, packed = u16(self.buffer, 8), u32(self.buffer, 14), u32(self.buffer, 18)
            length = 30 + u16(self.buffer, 26) + u16(self.buffer, 28)
            if method not in (0, 8) or not u16(self.buffer, 26):
                return False
            if len(self.buffer) < length:
                return None
            open_ended = bool(u16(self.buffer, 6) & 8)
            if self.start:
                return False        # un archivo no puede ir después del índice
            head = self.take(length)
            self.first = self.first or head[:256] + self.buffer[:128]
            self.entry = (crc, packed, open_ended)
            self.names = [*self.names, head[30:30 + u16(head, 26)].decode("utf-8", "replace")]
            if method:
                self.state, self.data = "deflate", Inflate(-15)
            elif open_ended and not packed:
                return False
            else:
                self.state, self.left, self.crc = "stored", packed, 0
            return True
        if mark == b"PK\1\2" and self.names:
            if len(self.buffer) < 46:
                return None
            length = 46 + u16(self.buffer, 28) + u16(self.buffer, 30) + u16(self.buffer, 32)
            if len(self.buffer) < length:
                return None
            self.start = self.start or self.size
            name = self.buffer[46:46 + u16(self.buffer, 28)].decode("utf-8", "replace")
            self.count += 1
            self.take(length)
            return self.count <= len(self.names) and name == self.names[self.count - 1]
        if mark == b"PK\5\6" and self.count:
            if len(self.buffer) < 22:
                return None
            good = u32(self.buffer, 16) == self.start and self.count == len(self.names)
            self.take(22 + u16(self.buffer, 20))
            self.finished = good
            return good
        return False


# JPEG

_TABLES: dict[bytes, list[int]] = {}


def _huffman(raw: bytes) -> list[int] | None:
    """Tabla directa: para cada 16 bits, longitud del código y símbolo."""
    if raw in _TABLES:
        return _TABLES[raw]
    table, code, at = [0] * 65536, 0, 16
    for length in range(1, 17):
        for _ in range(raw[length - 1]):
            start, count = code << 16 - length, 1 << 16 - length
            if at >= len(raw) or start + count > 65536:
                return None
            table[start:start + count] = [length << 8 | raw[at]] * count
            code, at = code + 1, at + 1
        code <<= 1
    if len(_TABLES) > 64:
        _TABLES.clear()
    _TABLES[raw] = table
    return table


_HOLE = bytes(64)
_STOP = re.compile(rb"\xff[^\x00]", re.DOTALL)


class Jpeg(Validator):
    """Decodifica los códigos Huffman, sin reconstruir la imagen.

    Un dato ajeno produce pronto un código inexistente o más de 64 valores en
    un bloque. Al final, la cantidad de bloques debe ser exacta.
    """
    extension = "jpg"
    memory = 3
    checked = False

    def __init__(self):
        super().__init__()
        self.tables: dict[int, list[int]] = {}
        self.shape: tuple = ()
        self.plan: tuple = ()
        self.interval = self.total = self.done = self.since = self.restart = 0
        self.bits = b""         # datos ya sin bytes de relleno
        self.bit = 0
        self.scanning = False
        self.supported = True
        self.columns = self.level = 0
        self.span = 1 << 60             # bloques que se miden; en una unión, solo la primera fila
        self.above: list[int] = []      # brillo de los últimos bloques, para comparar filas

    def copy(self):
        other = super().copy()
        other.tables, other.above = dict(self.tables), list(self.above)
        return other

    def begin(self) -> None:
        super().begin()
        self.span = self.columns or self.span

    def step(self):
        return self._scan() if self.scanning else self._segment()

    def _segment(self):
        data = self.buffer
        if not self.size:
            if len(data) < 2:
                return None
            return self.take(2) == b"\xff\xd8"
        if len(data) < 4:
            return None
        if data[0] != 0xFF:
            return False
        kind = data[1]
        if kind == 0xFF:
            self.take(1)
            return True
        length = b16(data, 2)
        if length < 2 or not (0xC0 <= kind <= 0xFE) or 0xD0 <= kind <= 0xD9:
            return False
        if len(data) < length + 2:
            return None
        body = self.take(length + 2)[4:]
        if kind == 0xC4:
            while len(body) >= 17:
                count = 17 + sum(body[1:17])
                table = _huffman(body[1:count])
                if table is None or len(body) < count:
                    return False
                self.tables[body[0]] = table
                body = body[count:]
        elif kind in (0xC0, 0xC1):
            if len(body) < 6 or len(body) < 6 + body[5] * 3 or not 1 <= body[5] <= 4 or not b16(body, 3) or not b16(body, 1):
                return False
            parts = [(body[6 + n * 3], body[7 + n * 3] >> 4, body[7 + n * 3] & 15) for n in range(body[5])]
            if any(not 1 <= h <= 4 or not 1 <= v <= 4 for _, h, v in parts):
                return False
            self.shape = (b16(body, 3), b16(body, 1), parts)
        elif kind in range(0xC2, 0xD0) and kind != 0xCC:
            self.supported = False      # progresivo u otros: no se decodifica
            return False
        elif kind == 0xDD and len(body) >= 2:
            self.interval = b16(body)
        elif kind == 0xDA:
            return self._start(body)
        return True

    def _start(self, body: bytes) -> bool:
        if not self.shape or not body or len(body) < 1 + body[0] * 2:
            return False
        width, height, parts = self.shape
        if body[0] != len(parts):
            self.supported = False
            return False
        wanted = {body[1 + n * 2]: body[2 + n * 2] for n in range(body[0])}
        high, tall = max(h for _, h, _ in parts), max(v for _, _, v in parts)
        plan = []
        for name, h, v in parts:
            pair = wanted.get(name)
            if pair is None or pair >> 4 not in self.tables or 16 | pair & 15 not in self.tables:
                return False
            blocks = 1 if len(parts) == 1 else h * v
            plan += [(self.tables[pair >> 4], self.tables[16 | pair & 15])] * blocks
        if len(parts) == 1:
            high = tall = 1
        self.plan = tuple(plan)
        self.columns = -(-width // (8 * high))
        self.total = self.columns * -(-height // (8 * tall))
        self.scanning = True
        return True

    def _scan(self):
        match = _STOP.search(self.buffer)
        if match:
            piece = self.take(match.start())
        else:
            keep = 1 if self.buffer.endswith(b"\xff") else 0
            piece = self.take(len(self.buffer) - keep)
        if _HOLE in piece:
            return False        # un sector borrado se podría leer como imagen lisa
        if piece:
            self.bits += piece.replace(b"\xff\x00", b"\xff")
        if not self._decode():
            return False
        if not match:
            return None
        kind = self.buffer[1]
        if kind == 0xFF:
            self.take(1)
            return True
        # Antes de una marca solo pueden quedar unos bits de relleno a uno.
        rest = self.bits[self.bit >> 3:]
        if len(rest) > 1 or rest and (rest[0] | 0xFF << 8 - (self.bit & 7) & 0xFF) != 0xFF:
            return False
        self.bits, self.bit = b"", 0
        if kind == 0xD9:
            self.take(2)
            self.finished = self.done == self.total
            return self.finished
        if kind == 0xD0 + self.restart and self.interval and self.since == self.interval:
            self.take(2)
            self.restart, self.since, self.level = self.restart + 1 & 7, 0, 0
            return True
        return False

    def _decode(self) -> bool:
        data, plan = self.bits, self.plan
        size, place = len(data) * 8, self.bit
        limit = self.total - self.done
        if self.interval:
            limit = min(limit, self.interval - self.since)
        # Se carga de a 256 bytes: los enteros de Python admiten cualquier longitud.
        base = place >> 3
        window = int.from_bytes(data[base:base + 256], "big")
        width = len(data[base:base + 256]) * 8
        base *= 8
        done = rough = rows = 0
        valid = True
        level, above, columns, span = self.level, self.above, self.columns, self.span - self.rows
        while done < limit:
            at = place
            short = False
            change = None
            for dc, ac in plan:
                if at - base > 1536:
                    start = at >> 3
                    piece = data[start:start + 256]
                    window, width, base = int.from_bytes(piece, "big"), len(piece) * 8, start * 8
                left = width - (at - base) - 16
                code = dc[(window >> left if left >= 0 else window << -left) & 0xFFFF]
                if not code or code & 0xFF > 11:
                    short = at + 16 > size
                    valid = False
                    break
                if change is None:      # brillo medio del primer bloque
                    count = code & 0xFF
                    left += 16 - (code >> 8) - count
                    change = (window >> left if left >= 0 else window << -left) & (1 << count) - 1
                    if count and not change >> count - 1:
                        change -= (1 << count) - 1
                at += (code >> 8) + (code & 0xFF)
                k = 1
                while k < 64:
                    left = width - (at - base) - 16
                    if left < 0:
                        if at >= size:
                            short = True
                            break
                        start = at >> 3
                        if start * 8 > base:
                            piece = data[start:start + 256]
                            window, width, base = int.from_bytes(piece, "big"), len(piece) * 8, start * 8
                            left = width - (at - base) - 16
                    code = ac[(window >> left if left >= 0 else window << -left) & 0xFFFF]
                    if not code:
                        short = at + 16 > size
                        valid = False
                        break
                    symbol = code & 0xFF
                    at += (code >> 8) + (symbol & 15)
                    if symbol & 15:
                        k += (symbol >> 4) + 1
                    elif symbol == 0xF0:
                        k += 16
                    elif symbol:
                        short = at > size
                        valid = False
                        break
                    else:
                        break
                if k > 64:
                    short = at > size
                    valid = False
                if short or not valid or at > size:
                    break
            if short or at > size:      # el bloque quedó a medias: faltan datos
                valid = True
                break
            if not valid:
                break
            place = at
            done += 1
            level += change
            above.append(level)
            if rows < span and len(above) > columns:
                rough += abs(level - above[-1 - columns])
                rows += 1
        del above[:-columns - 1]
        self.level, self.rough, self.rows = level, self.rough + rough, self.rows + rows
        self.done += done
        self.since += done
        self.bits, self.bit = data[place >> 3:], place & 7
        if not valid:
            return False
        # Si ya están todos los bloques, no puede sobrar más que el relleno.
        return done < limit or len(self.bits) <= 1


def validator_for(extension: str) -> type[Validator] | None:
    if extension == "png":
        return Png
    if extension in ("jpg", "jpeg"):
        return Jpeg
    if extension == "gz":
        return Gzip
    return Zip if extension in ("zip", "docx", "xlsx", "pptx", "odt", "ods", "odp", "epub", "jar", "apk") else None
