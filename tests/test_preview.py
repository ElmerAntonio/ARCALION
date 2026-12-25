"""Vista previa: formatos, datos dañados u hostiles, y límites."""
import io
import random
import struct
import tempfile
import threading
import time
import unittest
import zipfile
import zlib
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from arcalion import preview
from arcalion.core import Entry
from arcalion.recovery.source import Memory
from arcalion.selftest import sample
from imagenes import jpeg_block, read_png


def recovered(data):
    return SimpleNamespace(size=len(data), recovered=True, content=Memory(data))


def look(data, **options):
    return preview.look(recovered(data), **options)


def chunk(kind, body):
    return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))


def png(width, height, color, depth, rows, *extra):
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, depth, color, 0, 0, 0)) \
        + b"".join(extra) + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")


class PngTests(unittest.TestCase):
    def test_every_filter_gives_the_same_picture(self):
        chance, width, height, bpp = random.Random(1), 9, 10, 3
        plain = [bytes(chance.randrange(256) for _ in range(width * bpp)) for _ in range(height)]
        above, rows = bytes(width * bpp), b""
        for y, row in enumerate(plain):
            kind, coded = y % 5, bytearray()
            for i, value in enumerate(row):
                a, b, c = (row[i - bpp] if i >= bpp else 0), above[i], (above[i - bpp] if i >= bpp else 0)
                p = a + b - c
                near = min((abs(p - a), 0, a), (abs(p - b), 1, b), (abs(p - c), 2, c))[2]
                coded.append(value - (0, a, b, (a + b) // 2, near)[kind] & 255)
            rows += bytes([kind]) + coded
            above = row
        result = look(png(width, height, 2, 8, rows))
        self.assertEqual((result.kind, result.note), (preview.IMAGE, ""))
        self.assertEqual(read_png(result.png), plain)

    def test_palette_and_single_bit(self):
        palette = chunk(b"PLTE", bytes([10, 20, 30, 200, 100, 50]))
        result = look(png(4, 1, 3, 1, b"\0\x50", palette))
        self.assertEqual(read_png(result.png), [bytes([10, 20, 30, 200, 100, 50]) * 2])

    def test_cut_file_shows_what_is_left(self):
        data = sample()[1]["png"]
        result = look(data[:len(data) // 2])
        self.assertEqual(result.kind, preview.IMAGE)
        self.assertIn("dañada o incompleta", result.note)


class JpegTests(unittest.TestCase):
    def test_colour_and_gradient(self):
        # Un bloque de 8 × 8 gris con un degradado horizontal: solo cambia de izquierda a derecha.
        rows = read_png(look(jpeg_block(dc=0, ac=40)).png)
        line = rows[0][::3]
        self.assertEqual(len(set(rows)), 1)
        self.assertEqual(list(line), sorted(line, reverse=True))
        self.assertGreater(line[0], line[-1] + 20)

    def test_brightness(self):
        self.assertEqual({v for row in read_png(look(jpeg_block(dc=30, ac=0)).png) for v in row}, {128 + 30})

    def test_random_damage_never_breaks_it(self):
        photos = [jpeg_block(5, 9), sample()[1]["png"]]
        chance = random.Random(3)
        for data in photos:
            for _ in range(150):
                broken = bytearray(data)
                for _ in range(chance.randrange(1, 6)):
                    broken[chance.randrange(len(broken))] = chance.randrange(256)
                self.assertIsNotNone(look(bytes(broken[:chance.randrange(3, len(broken) + 1)]), seconds=5))


class OtherTests(unittest.TestCase):
    def test_texts(self):
        for data in ("Año, niñez\n".encode(), "Año, niñez\n".encode("cp1252"), "Año, niñez\n".encode("utf-16")):
            result = look(data)
            self.assertEqual((result.kind, result.text.strip()), (preview.WORDS, "Año, niñez"))

    def test_long_text_is_cut_even_inside_a_letter(self):
        data = ("ñ" * preview.TEXT).encode()
        for start in (b"", b"a"):
            result = look(start + data)
            self.assertLessEqual(len(result.text), preview.TEXT)
            self.assertNotIn("�", result.text)
            self.assertIn("principio", result.note)

    def test_document_and_archive(self):
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, "w") as archive:
            archive.writestr("word/document.xml", "<w:p><w:t>Hola &amp; adiós</w:t></w:p><w:p><w:t>Fin</w:t></w:p>")
        self.assertEqual(look(stream.getvalue()).text, "Hola & adiós\nFin")
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, "w") as archive:
            archive.writestr("uno.txt", "1")
        self.assertEqual(look(stream.getvalue()).text, "uno.txt")

    def test_unknown_and_empty(self):
        self.assertEqual(look(bytes(range(256)) * 4).kind, preview.BYTES)
        self.assertIn("ceros", look(bytes(5000)).note)
        self.assertIn("vacío", look(b"").note)

    def test_bmp(self):
        pixels = bytes([1, 2, 3, 4, 5, 6, 0, 0])
        data = b"BM" + struct.pack("<IIIIiiHHIIiiII", 62, 0, 54, 40, 2, 1, 1, 24, 0, 8, 0, 0, 0, 0) + pixels
        self.assertEqual(read_png(look(data).png), [bytes([3, 2, 1, 6, 5, 4])])

    def test_gif(self):
        data = b"GIF89a" + struct.pack("<HHBBB", 2, 1, 0x80, 0, 0) + bytes([9, 8, 7, 1, 2, 3]) \
            + b"," + struct.pack("<HHHHB", 0, 0, 2, 1, 0) + bytes([2, 2, 0x44, 0x0A, 0, 0x3B])
        self.assertEqual(read_png(look(data).png), [bytes([9, 8, 7, 1, 2, 3])])


class LimitTests(unittest.TestCase):
    def test_only_the_beginning_is_read(self):
        class Huge:
            size, asked = 1 << 50, 0

            def chunks(self, step=1 << 20):
                while True:
                    Huge.asked += step
                    yield b"abcdefgh" * (step // 8)

        entry = SimpleNamespace(size=Huge.size, recovered=True, content=Huge())
        self.assertEqual(preview.look(entry).kind, preview.WORDS)
        self.assertLessEqual(Huge.asked, preview.LIMIT + (1 << 20))

    def test_impossible_sizes_are_refused(self):
        for width, height in ((1 << 31 - 1, 1 << 31 - 1), (60000, 60000)):
            self.assertIn("demasiado grande", look(png(width, height, 2, 8, b"\0" * 99)).note)

    def test_compression_bombs(self):
        bomb = zlib.compress(bytes(300 << 20))
        data = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 8, 8, 8, 2, 0, 0, 0)) + chunk(b"IDAT", bomb)
        start = time.monotonic()
        self.assertEqual(look(data).kind, preview.IMAGE)
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("word/document.xml", b"a" * (200 << 20))
        self.assertLessEqual(len(look(stream.getvalue()).text), preview.TEXT)
        self.assertLess(time.monotonic() - start, 10)

    def test_time_and_cancellation(self):
        rows = b"".join(b"\4" + random.Random(y).randbytes(6000) for y in range(1500))
        start = time.monotonic()
        result = look(png(2000, 1500, 2, 8, rows), seconds=0.2)
        self.assertLess(time.monotonic() - start, 5)
        self.assertIn("imagen grande", result.note)
        stop = threading.Event()
        stop.set()
        self.assertIsNone(look(sample()[1]["png"], stop=stop))

    def test_files_on_disk_are_not_changed(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "nota.txt"
            path.write_bytes(b"hola")
            before = path.stat().st_mtime_ns
            entry = Entry(path, Path("nota.txt"), 4, "Documentos")
            self.assertEqual(preview.look(entry).text, "hola")
            self.assertEqual((path.read_bytes(), path.stat().st_mtime_ns), (b"hola", before))
            with mock.patch.object(preview.os, "stat", return_value=SimpleNamespace(st_file_attributes=0x400000)):
                self.assertIn("nube", preview.look(entry).note)
            path.unlink()
            self.assertIn("No se pudo leer", preview.look(entry).note)


if __name__ == "__main__":
    unittest.main()
