"""Imágenes forenses, cadena de custodia e informe."""
import csv
import errno
import hashlib
import json
import lzma
import shutil
import tempfile
import unittest
from pathlib import Path
from threading import Event

from arcalion import casefile
from arcalion.core import copy_selected, create_session, system_path
from arcalion.recovery.evidence import Ewf, Split, acquire, hash_source, known_hashes, open_source
from arcalion.recovery.formats import disguise
from arcalion.recovery.scan import scan
from arcalion.recovery.source import MB, Source

IMAGES = Path(__file__).parent / "discos"


def ignore(*_):
    pass


def raw(name):
    return lzma.decompress((IMAGES / f"{name}.img.xz").read_bytes())


class Failing(Source):
    """Unidad con sectores ilegibles o que se desconecta."""
    holes = ()
    code = errno.EIO

    def _exact(self, offset, length):
        self.log = getattr(self, "log", []) + [(offset, length)]
        if any(offset < end and offset + length > start for start, end in self.holes):
            raise OSError(self.code, "Error")
        return super()._exact(offset, length)


class Base(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: shutil.rmtree(system_path(self.root), ignore_errors=True))

    def disk(self, data, kind=Source, name="disco.img"):
        path = self.root / name
        path.write_bytes(data)
        source = kind(str(path))
        self.addCleanup(source.close)
        return source

    def folder(self):
        return create_session(self.root / "salida")


class AcquisitionTests(Base):
    def test_exact_copy(self):
        data = raw("fat12-borrados")
        result = acquire(self.disk(data), self.folder(), Event(), ignore)
        self.assertEqual(result.image.read_bytes(), data)
        self.assertTrue(result.complete and result.verified)
        self.assertEqual(result.hashes["SHA-256"], hashlib.sha256(data).hexdigest())
        self.assertEqual(result.hashes["MD5"], hashlib.md5(data).hexdigest())
        self.assertEqual(result.source_hashes, result.hashes)
        with Source(str(result.image)) as image:
            self.assertEqual(known_hashes(image), result.hashes)
            self.assertEqual(len(scan(image).entries), 9)

    def test_odd_sizes(self):
        for size in (1, 511, 4 * MB, 4 * MB + 1):
            with self.subTest(size):
                data = b"x" * size
                self.assertEqual(acquire(self.disk(data), self.folder(), Event(), ignore).image.read_bytes(), data)

    def test_bad_sectors_are_left_for_the_end(self):
        data = bytes(range(256)) * (12 * MB // 256)
        source = self.disk(data, Failing)
        source.holes = [(4 * MB + 8192, 4 * MB + 8704)]
        result = acquire(source, self.folder(), Event(), ignore)
        self.assertEqual(result.bad, [(4 * MB + 8192, 4 * MB + 12288)])
        self.assertEqual(result.source_hashes, {}, "No hay huella de una unidad que no se pudo leer completa")
        expected = bytearray(data)
        expected[4 * MB + 8192:4 * MB + 12288] = bytes(4096)
        self.assertEqual(result.image.read_bytes(), bytes(expected))
        # El último tramo sano se lee antes de insistir en el dañado.
        self.assertLess(source.log.index((8 * MB, 4 * MB)), min(i for i, (_, n) in enumerate(source.log) if n < MB))

    def test_disconnected_drive_keeps_what_was_copied(self):
        source = self.disk(b"z" * (12 * MB), Failing)
        source.holes, source.code = [(8 * MB, 9 * MB)], errno.ENODEV
        result = acquire(source, self.folder(), Event(), ignore)
        self.assertFalse(result.complete or result.verified)
        self.assertEqual((result.image.name, result.image.stat().st_size), ("imagen incompleta.dd", 8 * MB))

    def test_cancelled_copy_leaves_nothing(self):
        stop, folder = Event(), self.folder()
        with self.assertRaises(InterruptedError):
            acquire(self.disk(b"z" * (12 * MB)), folder, stop, lambda *_: stop.set())
        self.assertEqual(list(folder.iterdir()), [])


class ImageFormatTests(Base):
    def test_e01_made_by_another_program(self):
        # Creada con ewfacquire, de libewf.
        with open_source(str(IMAGES / "fat12-borrados.E01")) as image:
            self.assertIsInstance(image, Ewf)
            found = hash_source(image, Event(), ignore)
            self.assertEqual(found["SHA-256"], hashlib.sha256(raw("fat12-borrados")).hexdigest())
            self.assertEqual(known_hashes(image)["MD5"], found["MD5"])
            self.assertEqual(len(scan(image).entries), 9)

    def test_altered_e01_is_noticed(self):
        data = bytearray((IMAGES / "fat12-borrados.E01").read_bytes())
        data[len(data) // 2] ^= 0xFF
        path = self.root / "alterada.E01"
        path.write_bytes(data)
        with open_source(str(path)) as image:
            found = hash_source(image, Event(), ignore)
            self.assertTrue(image.bad)
            self.assertNotEqual(found["MD5"], known_hashes(image)["MD5"])

    def test_broken_e01_is_an_error(self):
        data = (IMAGES / "fat12-borrados.E01").read_bytes()
        for size in (8, 60, 200, 5000):
            path = self.root / f"{size}.E01"
            path.write_bytes(data[:size])
            with self.subTest(size), self.assertRaises((ValueError, OSError)):
                open_source(str(path))

    def test_split_image(self):
        data = raw("fat12-borrados")
        for number, start in enumerate(range(0, len(data), 1_500_000), 1):
            (self.root / f"disco.{number:03}").write_bytes(data[start:start + 1_500_000])
        with open_source(str(self.root / "disco.001")) as image:
            self.assertIsInstance(image, Split)
            self.assertEqual(image.read(0, image.size), data)


class CaseTests(Base):
    def recover(self, case=None):
        source = self.disk(raw("ntfs-borrados"))
        found = scan(source, True)
        outcome = copy_selected(found.entries, self.folder(), Event(), ignore)
        seal = casefile.close_recovery(outcome, found, case or {}, {"Origen": source.path}, [
            ("2026-01-01T00:00:00Z", "evidencia abierta", {"origen": source.path})])
        return outcome.destination, seal

    def test_intact_case(self):
        folder, seal = self.recover()
        check = casefile.verify(folder)
        self.assertEqual((check.problems, check.seal, check.files), ([], seal, 13))
        self.assertIn(seal, (folder / casefile.SEAL).read_text(encoding="utf-8"))

    def test_any_change_is_detected(self):
        def edit(name, change):
            def apply(folder):
                path = folder / name
                path.write_bytes(change(path.read_bytes()))
            return apply

        lines = casefile.CUSTODY
        changes = {
            "archivo recuperado": edit("Borrados/video.mp4", lambda d: d[:-1] + b"?"),
            "archivo eliminado": lambda folder: (folder / "Borrados/video.mp4").unlink(),
            "informe": edit(casefile.REPORT, lambda d: d.replace(b"Verificado", b"Dudoso", 1)),
            "línea de tiempo": edit(casefile.TIMELINE, lambda d: d.replace(b"2026", b"2025", 1)),
            "dato de la cadena": edit(lines, lambda d: d.replace(b"solo", b"SOLO", 1).replace(b"evidencia", b"Evidencia", 1)),
            "línea quitada": edit(lines, lambda d: b"".join(d.splitlines(True)[:3] + d.splitlines(True)[4:])),
            "líneas cambiadas de orden": edit(lines, lambda d: b"".join(
                [*d.splitlines(True)[:3], d.splitlines(True)[4], d.splitlines(True)[3], *d.splitlines(True)[5:]])),
            "final cortado": edit(lines, lambda d: b"".join(d.splitlines(True)[:-1])),
        }
        for name, change in changes.items():
            with self.subTest(name):
                folder, _ = self.recover()
                change(folder)
                self.assertTrue(casefile.verify(folder).problems)

    def test_rewritten_chain_has_another_seal(self):
        folder, seal = self.recover()
        path = folder / casefile.CUSTODY
        entries = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        entries[1]["datos"]["origen"] = "otra unidad"
        last = casefile.START
        for entry in entries:
            entry["anterior"] = last
            last = entry["huella"] = casefile._seal(entry)
        path.write_text("".join(json.dumps(e) + "\n" for e in entries), encoding="utf-8")
        check = casefile.verify(folder)
        self.assertEqual(check.problems, [])
        self.assertNotEqual(check.seal, seal, "Por eso el sello debe anotarse aparte")

    def test_chain_cannot_point_outside(self):
        folder = self.folder()
        (self.root / "ajeno.txt").write_text("x")
        custody = casefile.Custody(folder / casefile.CUSTODY)
        custody.add("archivo", {"ruta": "../../ajeno.txt", "sha256": hashlib.sha256(b"x").hexdigest()})
        custody.add("cierre", {})
        custody.close()
        self.assertEqual(casefile.verify(folder).problems[0][1], "Está fuera del expediente")

    def test_report_is_complete_and_safe(self):
        folder, _ = self.recover({"caso": "<script>alert(1)</script>", "responsable": "Ana Núñez"})
        text = (folder / casefile.REPORT).read_text(encoding="utf-8")
        self.assertNotIn("<script", text)
        for piece in ("Ana Núñez", "Completo", "Métodos empleados", "video.mp4", "bloqueador físico", hashlib.sha256(
                (folder / "Borrados/video.mp4").read_bytes()).hexdigest()):
            self.assertIn(piece, text)

    def test_timeline_is_ordered(self):
        folder, _ = self.recover()
        with (folder / casefile.TIMELINE).open(encoding="utf-8-sig", newline="") as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual(len(rows), 36)     # cuatro fechas de NTFS por cada uno de los nueve archivos
        self.assertEqual([r["Fecha UTC"] for r in rows], sorted(r["Fecha UTC"] for r in rows))
        self.assertEqual({r["Evento"] for r in rows}, {"Creado", "Modificado", "Accedido", "Metadatos cambiados"})

    def test_acquisition_case(self):
        result = acquire(self.disk(raw("fat12-borrados")), self.folder(), Event(), ignore, "Memoria", "ABC123")
        seal = casefile.close_acquisition(result, {}, {"Unidad": "Memoria"})
        self.assertEqual((casefile.verify(result.image.parent).problems, casefile.verify(result.image.parent).seal), ([], seal))
        with result.image.open("r+b") as image:
            image.write(b"?")
        self.assertEqual(casefile.verify(result.image.parent).problems, [("imagen.dd", "Su contenido cambió")])

    def test_deletion_date_on_ext4(self):
        erased = [e for e in scan(self.disk(raw("ext4-borrados"))).entries if e.deleted]
        self.assertTrue(all(e.times.get("Borrado", 0) >= e.mtime for e in erased))


class DisguiseTests(Base):
    def test_extension_against_content(self):
        jpg, pdf, zipped = b"\xff\xd8\xff\xe0" + bytes(20), b"%PDF-1.7" + bytes(20), b"PK\3\4" + bytes(20)
        for name, start, expected in (
                ("factura.pdf", jpg, "jpg"), ("foto.jpeg", jpg, ""), ("datos.dat", pdf, "pdf"), ("sin_extension", jpg, "jpg"),
                ("libro.xlsx", zipped, ""), ("foto.jpg", zipped, "zip"), ("proyecto.sb3", zipped, ""), ("nota.txt", b"hola", "")):
            self.assertEqual(disguise(name, start), expected, name)


if __name__ == "__main__":
    unittest.main()
