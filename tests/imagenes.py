"""Ayudas para las pruebas: lee los PNG de la vista previa y crea un JPEG mínimo."""
import struct
import zlib


def read_png(data):
    """Filas RGB de un PNG sin filtros, como los que crea preview.py."""
    width, height = struct.unpack(">II", data[16:24])
    start = data.index(b"IDAT") + 4
    size = struct.unpack(">I", data[start - 8:start - 4])[0]
    raw = zlib.decompress(data[start:start + size])
    line = 3 * width + 1
    return [raw[y * line + 1:(y + 1) * line] for y in range(height)]


def jpeg_block(dc, ac):
    """Foto gris de 8 × 8 con un brillo medio y un degradado horizontal."""
    def part(kind, body):
        return bytes([0xFF, kind]) + struct.pack(">H", len(body) + 2) + body

    def number(value):
        size = abs(value).bit_length()
        return size, format(value if value > 0 else value + (1 << size) - 1, f"0{size}b") if size else ""

    # Con 16 símbolos de 5 bits, el código de cada tamaño es el propio tamaño.
    codes = bytes([0, 0, 0, 0, 16] + [0] * 11) + bytes(range(16))
    size, bits = number(dc * 8)
    coded = format(size, "05b") + bits
    size, bits = number(ac * 4)
    coded += (format(size, "05b") + bits if size else "") + "00000"
    coded += "1" * (-len(coded) % 8)
    scan = bytes(int(coded[at:at + 8], 2) for at in range(0, len(coded), 8)).replace(b"\xff", b"\xff\0")
    return b"\xff\xd8" + part(0xDB, b"\0" + b"\1" * 64) + part(0xC0, struct.pack(">BHHB", 8, 8, 8, 1) + bytes([1, 0x11, 0])) \
        + part(0xC4, b"\0" + codes) + part(0xC4, b"\x10" + codes) + part(0xDA, bytes([1, 1, 0, 0, 63, 0])) + scan + b"\xff\xd9"
