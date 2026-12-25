"""Archivos partidos, bits alterados, búsqueda bit a bit, palabras y papelera."""
import hashlib
import io
import random
import struct
import tempfile
import unittest
import zipfile
import zlib
from pathlib import Path

from arcalion.recovery.common import FAIR, GOOD, POOR, Item
from arcalion.recovery.formats import check
from arcalion.recovery.fragments import assemble, assemble_all
from arcalion.recovery.repair import locate, repair
from arcalion.recovery.scan import BITS, DEEP, RECYCLED, Scanner, scan
from arcalion.recovery.source import Memory, Source
from arcalion.recovery.validators import Jpeg, Png, Zip
from arcalion.recovery.words import Words, looks_like_text, text_kind

BLOCK = 4096


def png(seed, width=220, height=160):
    chance = random.Random(seed)
    rows = b"".join(b"\0" + chance.randbytes(width * 3) for _ in range(height))
    data = zlib.compress(rows, 6)

    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))

    parts = [chunk(b"IDAT", data[at:at + 16384]) for at in range(0, len(data), 16384)]
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)) + b"".join(parts) \
        + chunk(b"IEND", b"")


def archive(seed):
    chance, stream = random.Random(seed), io.BytesIO()
    with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as target:
        for number in range(3):
            target.writestr(f"hoja{number}.xml", "".join(chance.choice("abcdefghij <>/") for _ in range(20000)))
    return stream.getvalue()


def photo():
    import lzma
    folder = Path(__file__).parent / "discos"
    raw = lzma.decompress((folder / "sin-formato.img.xz").read_bytes())
    wanted = next(line[:64] for line in (folder / "crudo.txt").read_text().splitlines() if line.endswith("foto.jpg"))
    for at in range(0, len(raw), 4096):
        if raw[at:at + 3] == b"\xff\xd8\xff":
            end = raw.find(b"\xff\xd9", at) + 2
            if hashlib.sha256(raw[at:end]).hexdigest() == wanted:
                return raw[at:end]
    raise AssertionError("Falta la foto de prueba")


def blocks(data, size=BLOCK):
    return [data[at:at + size].ljust(size, b"\0") for at in range(0, len(data), size)]


class Bytes:
    def __init__(self, data):
        self.data, self.size = data, len(data)

    def read(self, offset, length):
        return self.data[offset:offset + length]


def joined(disk, result):
    return b"".join(disk[start:start + length] for start, length in result.runs)


class DiskCase(unittest.TestCase):
    def scan(self, data, level=DEEP, **options):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "disco.img"
        path.write_bytes(data)
        source = Source(str(path))
        self.addCleanup(source.close)
        return scan(source, level, **options)

    def find(self, result, data):
        for entry in result.entries:
            if b"".join(entry.content.chunks()) == data:
                return entry
        self.fail(f"No se recuperó. Hallados: {[(str(e.relative), e.size, e.quality, e.note) for e in result.entries]}")


class ValidatorTests(unittest.TestCase):
    def test_accept_good_files_in_any_piece_size(self):
        for kind, data in ((Png, png(1)), (Zip, archive(1)), (Jpeg, photo())):
            for size in (1, 7, 512, 4096, 1 << 20):
                if size == 1 and len(data) > 20000:
                    continue
                with self.subTest(kind.__name__, size=size):
                    state = kind()
                    self.assertTrue(all(state.feed(data[at:at + size]) for at in range(0, len(data), size)))
                    self.assertEqual((state.finished, state.size), (True, len(data)))

    def test_reject_foreign_data(self):
        for kind, data in ((Png, png(1)), (Zip, archive(1)), (Jpeg, photo())):
            for seed in range(20):
                chance = random.Random(seed)
                at = chance.randrange(700, len(data) - 100)
                for foreign in (chance.randbytes(2048), b"texto ajeno " * 170, bytes(2048)):
                    state = kind()
                    good = state.feed(data[:at] + foreign + data[at:])
                    self.assertFalse(good and state.finished, (kind.__name__, seed))

    def test_a_missing_piece_is_never_complete(self):
        for kind, data in ((Png, png(1)), (Zip, archive(1)), (Jpeg, photo())):
            for at in range(1024, len(data) - 512, 1024):
                state = kind()
                good = state.feed(data[:at] + data[at + 512:])
                self.assertFalse(good and state.finished, (kind.__name__, at))


class FragmentTests(DiskCase):
    def test_pieces_in_any_order(self):
        for kind, data in ((Png, png(2)), (Zip, archive(2))):
            chance = random.Random(3)
            pieces = blocks(data)
            third = len(pieces) // 3
            a, b, c = pieces[:third], pieces[third:2 * third], pieces[2 * third:]
            noise = [chance.randbytes(BLOCK) for _ in range(9)]
            for name, order in (("seguido", [a, noise[:2], b, noise[2:5], c]), ("desorden", [c, noise[:3], a, noise[3:], b])):
                with self.subTest(kind.__name__, order=name):
                    disk = b"".join(noise[:1] + [block for part in order for block in part])
                    result = assemble(Bytes(disk), disk.index(a[0]), kind, BLOCK, lambda _: True)
                    self.assertIsNotNone(result)
                    self.assertEqual(joined(disk, result), data)
                    self.assertTrue(result.checked)

    def test_photo_is_joined_but_not_called_certain(self):
        data = photo()
        pieces = blocks(data, 512)
        chance = random.Random(1)
        disk = b"".join(pieces[:8] + [chance.randbytes(512) for _ in range(5)] + pieces[8:])
        result = assemble(Bytes(disk), 0, Jpeg, 512, lambda _: True)
        self.assertEqual(joined(disk, result), data)
        self.assertFalse(result.checked)

    def test_incomplete_file_is_not_invented(self):
        data = blocks(png(4))
        chance = random.Random(2)
        disk = b"".join(data[:4] + [chance.randbytes(BLOCK) for _ in range(12)] + data[6:])
        self.assertIsNone(assemble(Bytes(disk), 0, Png, BLOCK, lambda _: True, 3))

    def test_interleaved_files(self):
        first, second = png(5), png(6)
        a, b = blocks(first), blocks(second)
        disk = b"".join(a[:6] + b[:9] + a[6:15] + b[9:20] + a[15:] + b[20:])
        found = assemble_all(Bytes(disk), [(0, "png", BLOCK), (6 * BLOCK, "png", BLOCK)], lambda _: True, 60)
        self.assertEqual([joined(disk, found[0]), joined(disk, found[6 * BLOCK])], [first, second])

    def test_whole_search(self):
        data = png(7)
        pieces = blocks(data)
        chance = random.Random(8)
        result = self.scan(bytes(BLOCK) + b"".join(pieces[:5] + [chance.randbytes(BLOCK) for _ in range(4)] + pieces[5:]))
        entry = self.find(result, data)
        self.assertEqual((entry.method, entry.quality, entry.note), ("Fragmentos", GOOD, "Reunido de 2 fragmentos"))


class RepairTests(DiskCase):
    def test_changed_bit_is_located(self):
        for size in (1, 5, 1000, 300_000):
            data = bytearray(random.Random(size).randbytes(size))
            good = zlib.crc32(data)
            for bit in {0, size * 8 - 1, size * 4}:
                data[bit // 8] ^= 1 << bit % 8
                self.assertEqual(locate(zlib.crc32(data) ^ good, size * 8), bit)
                data[bit // 8] ^= 1 << bit % 8

    def test_two_changed_bits_are_not_guessed(self):
        data = bytearray(random.Random(1).randbytes(2000))
        good = zlib.crc32(data)
        data[10] ^= 1
        data[900] ^= 16
        self.assertIsNone(locate(zlib.crc32(data) ^ good, 16000))

    def test_every_part_of_a_png(self):
        data = png(9)
        for at in (20, 35, 60, 9000, 16384 + 45, len(data) - 2):
            for bit in (0, 7):
                broken = bytearray(data)
                broken[at] ^= 1 << bit
                with self.subTest(at=at, bit=bit):
                    changes, size = repair(Bytes(bytes(broken)), "png")
                    for place, value in changes.items():
                        broken[place] = value
                    self.assertEqual((bytes(broken), size), (data, len(data)))

    def test_compressed_document(self):
        data = archive(3)
        broken = bytearray(data)
        broken[3000] ^= 4
        changes, _ = repair(Bytes(bytes(broken)), "docx", 60)
        self.assertEqual(changes, {3000: data[3000]})

    def test_heavy_damage_is_not_repaired(self):
        broken = bytearray(png(9))
        broken[5000:5100] = bytes(100)
        self.assertIsNone(repair(Bytes(bytes(broken)), "png"))

    def test_whole_search_repairs_without_touching_the_drive(self):
        data = png(10)
        broken = bytearray(data)
        broken[7000] ^= 32
        disk = bytes(BLOCK) + bytes(broken) + bytes(BLOCK)
        entry = self.find(self.scan(disk), data)
        self.assertEqual((entry.method, entry.note), ("Reparación de bits", "Se corrigió un bit dañado"))


class BitTests(DiskCase):
    def test_hidden_files(self):
        data = png(11, 60, 40)
        number = int.from_bytes(data, "big")
        forms = {
            "a mitad de sector": b"relleno" + data,
            **{f"desplazado {n}": (number << 8 - n).to_bytes(len(data) + 1, "big") for n in (1, 4, 7)},
            "invertido": bytes(255 - value for value in data),
            "al revés": bytes(int(f"{value:08b}"[::-1], 2) for value in data),
            "bytes cruzados": b"".join(bytes(pair[::-1]) for pair in zip(data[::2], data[1::2])),
        }
        if len(data) % 2:
            forms["bytes cruzados"] += b"\0" + data[-1:]
        for name, hidden in forms.items():
            with self.subTest(name):
                disk = bytes(BLOCK) + hidden + bytes(BLOCK)
                self.assertFalse([e for e in self.scan(disk).entries if e.relative.suffix == ".png"])
                self.assertEqual(self.find(self.scan(disk, BITS), data).method, "Bit a bit")

    def test_noise_does_not_produce_files(self):
        self.assertEqual(self.scan(random.Random(5).randbytes(6 << 20), BITS).entries, [])


class WordTests(DiskCase):
    def test_encodings_case_and_accents(self):
        disk = bytearray(3 * BLOCK)
        for at, encoding in ((100, "utf-8"), (5000, "utf-16le"), (9000, "cp1252")):
            text = "la CONTRASEÑA de José".encode(encoding)
            disk[at:at + len(text)] = text
        hits = self.scan(bytes(disk), words=Words(["contrasena", "jose"])).hits
        self.assertEqual(sorted((hit.word, hit.encoding) for hit in hits), sorted(
            (word, name) for word in ("contrasena", "jose") for name in ("UTF-8", "UTF-16", "Windows-1252")))
        self.assertIn("CONTRASEÑA de José", hits[0].context)

    def test_word_across_two_reads(self):
        disk = bytearray(9 << 20)
        disk[(4 << 20) - 3:(4 << 20) + 5] = b"secretos"
        hits = self.scan(bytes(disk), words=Words(["secretos"])).hits
        self.assertEqual([hit.offset for hit in hits], [(4 << 20) - 3])

    def test_text_files(self):
        self.assertTrue(looks_like_text("Querida mamá: te escribo desde la escuela. Pronto iré.".encode()))
        self.assertFalse(looks_like_text(b"\xff\xfe\xfd" * 40))
        for kind, text in (("html", "<!DOCTYPE html><html></html>"), ("json", '{"a": 1}'), ("csv", "a,b\n1,2\n3,4\n5,6\n"),
                           ("txt", "Hola, amigo.\nAdiós, amiga.\nBien, gracias.\nChao, pues.\n")):
            self.assertEqual(text_kind(text.encode()), kind)
        text = "\n".join(f"Renglón {n} de una carta sin nombre" for n in range(60)).encode()
        entry = self.find(self.scan(bytes(BLOCK) + text + bytes(BLOCK)), text)
        self.assertEqual((entry.quality, entry.method), (FAIR, "Texto"))


class RecycleBinTests(DiskCase):
    def test_original_name_and_place(self):
        path = "C:\\Users\\Ana\\Fotos\\playa.jpg"
        stamp = int((1_700_000_000 + 11644473600) * 10_000_000)
        old = struct.pack("<QQQ", 1, 5, stamp) + path.encode("utf-16le").ljust(520, b"\0")
        new = struct.pack("<QQQI", 2, 5, stamp, len(path) + 1) + (path + "\0").encode("utf-16le")
        for mark in (old, new):
            with tempfile.TemporaryDirectory() as folder:
                image = Path(folder) / "x"
                image.write_bytes(bytes(4096))
                with Source(str(image)) as source:
                    scanner = Scanner(source)
                    place = ("$Recycle.Bin", "S-1-5-21")
                    scanner.items = [("NTFS", Item((*place, "$IABC.jpg"), Memory(mark), False)),
                                     ("NTFS", Item((*place, "$RABC.jpg"), Memory(b"fotos"), False))]
                    entry = next(e for e in scanner.finish().entries if e.recycled)
            self.assertEqual(entry.relative, Path(RECYCLED, "Users", "Ana", "Fotos", "playa.jpg"))
            self.assertAlmostEqual(entry.times["Borrado"], 1_700_000_000, delta=1)


class HonestyTests(DiskCase):
    def test_text_with_an_emptied_sector(self):
        text = b"Una linea de la carta.\n" * 200
        self.assertEqual(check(Bytes(text), ".txt"), "")
        self.assertTrue(check(Bytes(text[:1024] + bytes(512) + text[1536:]), ".txt"))
        self.assertEqual(check(Bytes("\ufeffHola".encode("utf-16le") + bytes(80)), ".txt"), "")

    def test_damaged_file_is_never_good(self):
        data = bytearray(png(12))
        data[6000:9000] = random.Random(1).randbytes(3000)
        for entry in self.scan(bytes(BLOCK) + bytes(data) + bytes(BLOCK), BITS).entries:
            self.assertEqual(entry.quality, POOR, entry.note)


if __name__ == "__main__":
    unittest.main()
