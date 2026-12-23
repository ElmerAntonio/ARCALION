"""Recuperación en discos virtuales creados con las herramientas reales de cada formato.

``discos/crear.sh`` explica cómo se hicieron.
"""
import errno
import hashlib
import lzma
import os
import random
import shutil
import tempfile
import unittest
from pathlib import Path
from threading import Event
from unittest import mock

from arcalion.core import (DAMAGED, FAILED, REPORT_NAME, VERIFIED, copy_selected, create_session, safe_name, system_path)
from arcalion.recovery import formats
from arcalion.recovery.common import GOOD, POOR, Clusters
from arcalion.recovery.ntfs import decode_runs, lznt1
from arcalion.recovery.scan import CARVED, DELETED, RecoveredEntry, partitions, scan
from arcalion.recovery.source import DeviceGone, Extents, Memory, Source, Window

IMAGES = Path(__file__).parent / "discos"
KEPT = {"Vivos/actual.jpg", "Vivos/lista.txt"}


def digests(name):
    lines = (IMAGES / name).read_text(encoding="utf-8").splitlines()
    return {line[66:]: line[:64] for line in lines}


CONTENT = digests("contenido.txt")


def digest(entry):
    return hashlib.sha256(b"".join(entry.content.chunks())).hexdigest()


class Faulty(Source):
    """Disco con sectores que no se pueden leer."""
    holes = ()
    code = errno.EIO

    def _exact(self, offset, length):
        if any(offset < end and offset + length > start for start, end in self.holes):
            raise OSError(self.code, "Error de lectura")
        return super()._exact(offset, length)


class Base(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: shutil.rmtree(system_path(self.root), ignore_errors=True))

    def image(self, name, edits=(), kind=Source):
        data = bytearray(lzma.decompress((IMAGES / f"{name}.img.xz").read_bytes()))
        for offset, content in edits:
            data[offset:offset + len(content)] = content
        path = self.root / f"{name}-{len(os.listdir(self.root))}.img"
        path.write_bytes(data)
        source = kind(str(path))
        self.addCleanup(source.close)
        return source

    def assertRecovers(self, result, wanted=None, names=False):
        found = {}
        for entry in result.entries:
            found.setdefault(digest(entry), []).append(entry.relative.as_posix())
        for name, value in (wanted or CONTENT).items():
            self.assertIn(value, found, f"No se recuperó {name}")
            if names:
                self.assertTrue(any(path.endswith(name) for path in found[value]), f"{name} perdió su nombre: {found[value]}")


class DeletedTests(Base):
    def check(self, name, system, names=True, deep=False):
        source = self.image(name)
        before = Path(source.path).read_bytes()
        result = scan(source, deep)
        self.assertEqual(result.systems, [system])
        self.assertRecovers(result, names=names)
        for entry in result.entries:
            if entry.relative.parts[0] != CARVED:
                self.assertEqual(entry.deleted, not entry.relative.as_posix().endswith(tuple(KEPT)), entry.relative)
        self.assertEqual(Path(source.path).read_bytes(), before, "El disco analizado no debe cambiar")
        return result

    def test_ntfs(self):
        self.check("ntfs-borrados", "NTFS")

    def test_exfat(self):
        self.check("exfat-borrados", "exFAT")

    def test_ext4(self):
        self.check("ext4-borrados", "ext4")

    def test_ext3(self):
        self.check("ext3-borrados", "ext3")

    def test_ext2_by_content(self):
        self.check("ext2-borrados", "ext2", names=False, deep=True)

    def test_fat(self):
        # FAT destruye la primera letra de los nombres cortos.
        for bits in (12, 16, 32):
            with self.subTest(bits):
                result = self.check(f"fat{bits}-borrados", f"FAT{bits}", names=False)
                self.assertIn("Borrados/Fotos/Playa y niñez/foto con nombre largo.png",
                              [e.relative.as_posix() for e in result.entries])

    def test_ntfs_compressed_and_fragmented(self):
        self.assertRecovers(scan(self.image("ntfs-especial")), digests("especial.txt"), names=True)


class DamagedDriveTests(Base):
    def test_quick_format(self):
        for name in ("fat32", "exfat", "ntfs"):
            with self.subTest(name):
                self.assertRecovers(scan(self.image(f"{name}-formateado"), True))

    def test_reused_space_is_never_presented_as_recoverable(self):
        real = set(CONTENT.values())
        for name in ("fat16", "exfat", "ntfs"):
            with self.subTest(name):
                lost = [e for e in scan(self.image(f"{name}-ocupado"), True).entries if e.deleted]
                self.assertTrue(any(e.quality == POOR for e in lost))
                for entry in lost:
                    if entry.quality == GOOD:
                        self.assertIn(digest(entry), real, entry.relative)

    def test_destroyed_boot_sector(self):
        for name, length in (("fat32", 512), ("exfat", 512), ("ntfs", 8192)):
            with self.subTest(name):
                self.assertRecovers(scan(self.image(f"{name}-borrados", [(0, bytes(length))])))

    def test_partitions(self):
        source = self.image("particiones-gpt")
        self.assertEqual(len(partitions(source)), 3)
        result = scan(source)
        self.assertEqual(result.systems, ["FAT16", "NTFS", "ext4"])
        self.assertRecovers(result, names=True)

    def test_lost_partition_table(self):
        source = self.image("particiones-perdidas")
        self.assertEqual(partitions(source), [])
        result = scan(source)
        self.assertEqual(result.systems, ["FAT16", "NTFS", "ext4"])
        self.assertRecovers(result, names=True)

    def test_unknown_format_is_searched_by_content(self):
        result = scan(self.image("sin-formato"))
        self.assertTrue(result.deep)
        # Los archivos de texto no tienen una marca que permita reconocerlos.
        wanted = {n: v for n, v in digests("crudo.txt").items() if not n.endswith((".txt", ".csv", ".html"))}
        self.assertEqual(len(wanted), 31)
        self.assertRecovers(result, wanted)
        extensions = {digest(e): e.relative.suffix for e in result.entries}
        for name, value in wanted.items():
            self.assertEqual(extensions[value].replace(".tif", ".tiff"), Path(name).suffix)

    def test_protected_drives_are_explained(self):
        for start, word in ((b"\xeb\x58\x90-FVE-FS-", "BitLocker"), (b"LUKS\xba\xbe", "LUKS"), (bytes(32) + b"NXSB", "APFS")):
            path = self.root / word
            path.write_bytes(start + bytes(100_000))
            with Source(str(path)) as source:
                self.assertIn(word, scan(source).issues[0][1])

    def test_altered_drives_do_not_break_the_search(self):
        for name in ("ntfs-borrados", "fat32-borrados", "exfat-borrados", "ext4-borrados", "particiones-gpt"):
            data = lzma.decompress((IMAGES / f"{name}.img.xz").read_bytes())
            alive = [at for at in range(0, len(data), 512) if any(data[at:at + 512])]
            for seed in range(3):
                with self.subTest(name, seed=seed):
                    chance = random.Random(seed)
                    edits = [(chance.choice(alive) + chance.randrange(512), bytes([chance.randrange(256)]))
                             for _ in range(300)]
                    for entry in scan(self.image(name, edits), True).entries:
                        self.assertLess(sum(map(len, entry.content.chunks())), 1 << 30)

    def test_cancel(self):
        stop = Event()
        stop.set()
        self.assertFalse(scan(self.image("ntfs-borrados"), True, stop).complete)


class FaultyDriveTests(Base):
    def test_bad_sectors_do_not_stop_the_search(self):
        for name in ("fat32-borrados", "ntfs-borrados", "ext4-borrados"):
            with self.subTest(name):
                source = self.image(name, kind=Faulty)
                chance = random.Random(5)
                source.holes = [(at, at + 512) for at in (chance.randrange(source.size // 512) * 512 for _ in range(40))]
                self.assertGreaterEqual(len(scan(source).entries), 5)

    def test_file_over_a_bad_sector_is_saved_with_a_warning(self):
        source = self.image("ntfs-borrados", kind=Faulty)
        entry = next(e for e in scan(source).entries if e.relative.name == "video.mp4")
        start = entry.content.spans()[0][0]
        source._cache.clear()
        source.holes = [(start + 8192, start + 8704)]
        result = copy_selected([entry], create_session(self.root / "salida"), Event(), lambda *_: None)
        self.assertEqual(result[DAMAGED], 1)
        self.assertIn("4,096 bytes", result.results[0].detail)
        self.assertEqual(Path(result.results[0].target).stat().st_size, entry.size)
        self.assertEqual(source.bad, [(start + 8192, start + 12288)])

    def test_disconnected_drive_stops(self):
        source = self.image("ntfs-borrados", kind=Faulty)
        source.holes, source.code = [(0, source.size)], errno.ENODEV
        with self.assertRaises(DeviceGone):
            scan(source)


class SaveTests(Base):
    def save(self, entries):
        return copy_selected(entries, create_session(self.root / "salida"), Event(), lambda *_: None)

    def entry(self, name, content, **options):
        return RecoveredEntry(Path(name), Path(name), content.size, "Otros", content, **options)

    def test_saved_files_are_exact_and_keep_their_date(self):
        entries = scan(self.image("ntfs-borrados")).entries
        result = self.save(entries)
        self.assertEqual(result.counts[VERIFIED], 9)
        for name, value in CONTENT.items():
            group = "Disponibles" if name in KEPT else DELETED
            path = result.destination / group / name
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), value)
            self.assertGreater(path.stat().st_mtime, 1_700_000_000)

    def test_incomplete_content_is_reported(self):
        result = self.save([self.entry("a.jpg", Memory(b"\xff\xd8\xff\xe0 cortado")), self.entry("b.docx", Memory(b"nada"))])
        self.assertEqual(result[DAMAGED], 2)

    def test_erased_content_fails(self):
        # Un disco SSD suele vaciar los archivos borrados.
        result = self.save([self.entry("a.jpg", Memory(bytes(5000)))])
        self.assertEqual(result[FAILED], 1)
        self.assertEqual(result.results[0].detail, "Su contenido ya no está en el disco")
        self.assertEqual([p.name for p in result.destination.iterdir()], [REPORT_NAME])

    def test_repeated_names_are_kept(self):
        result = self.save([self.entry("a.txt", Memory(b"uno")), self.entry("a.txt", Memory(b"dos"))])
        self.assertEqual({p.read_bytes() for p in result.destination.glob("a*.txt")}, {b"uno", b"dos"})

    def test_names_fit_any_system(self):
        for name, expected in (("a:b?.txt", "a_b_.txt"), ("CON.txt", "_CON.txt"), ("fin. ", "fin"), ("..", "_"),
                               ("año.txt", "año.txt")):
            self.assertEqual(safe_name(name), expected)
        self.assertLessEqual(len(safe_name("ñ" * 300 + ".jpg").encode()), 200)
        self.assertTrue(safe_name("ñ" * 300 + ".jpg").endswith(".jpg"))


class PieceTests(unittest.TestCase):
    def test_runs(self):
        self.assertEqual(decode_runs(bytes.fromhex("2110000111 20".replace(" ", "")) + b"\0")[0], (0x100, 0x10))
        self.assertEqual(decode_runs(b"\x11\x05\x0a\x11\x05\xfb\x01\x03\0"), [(10, 5), (5, 5), (None, 3)])

    def test_lznt1(self):
        # Tres letras y una referencia: retrocede 3 y copia 9.
        packed = b"\x05\xb0" + b"\x08abc" + (2 << 12 | 6).to_bytes(2, "little")
        self.assertEqual(lznt1(packed, 12), b"abcabcabcabc")
        self.assertEqual(lznt1(b"\x02\x30xyz", 5), b"xyz\0\0")      # bloque sin comprimir
        with self.assertRaises(ValueError):
            lznt1(b"\x03\xb0\x02a\x00\x90", 12)     # referencia anterior al inicio

    def test_used_clusters(self):
        clusters = Clusters(bytes([0b11110000, 0xFF, 0b1]), 24)
        for start in range(20):
            for count in range(24 - start):
                self.assertEqual(clusters.used_in(start, count), sum(clusters.used(start + n) for n in range(count)))

    def test_damaged_formats_are_noticed(self):
        self.assertEqual(formats.check(Memory2(b"cualquier cosa"), ".xyz"), "")
        self.assertTrue(formats.check(Memory2(b"cualquier cosa"), ".png"))

    def test_short_extents_report_what_is_missing(self):
        content = Extents(Window(Memory2(b"abcdef"), 0, 6), [(0, 3)], 5)
        self.assertEqual((b"".join(content.chunks()), content.damaged), (b"abc", 2))


class Memory2:
    def __init__(self, data):
        self.data, self.size = data, len(data)

    def read(self, offset, length):
        return self.data[offset:offset + length]

    def unreadable(self, *_):
        return 0


class AdaptedNameTests(Base):
    def test_ordinary_copy_adapts_names_the_destination_rejects(self):
        from arcalion import core
        path = self.root / "a.txt"
        path.write_bytes(b"x")
        entry = core.Entry(path, Path("12:30.txt"), 1, "Documentos")
        real, tried = core._copy_to, []

        def reject(entry, target, *rest):
            tried.append(target.name)
            if ":" in target.name:
                raise OSError(errno.EINVAL, "Invalid argument")
            return real(entry, target, *rest)

        with mock.patch.object(core, "_copy_to", reject):
            copied = core.copy_entry(entry, create_session(self.root / "salida"), Event())
        self.assertEqual((tried[0], copied.name), ("12:30.txt", "12_30.txt"))


if __name__ == "__main__":
    unittest.main()
