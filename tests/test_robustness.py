"""Interrupciones, destinos sin espacio, nombres repetidos y avisos de lectura."""
import csv
import errno
import hashlib
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from unittest import mock

from arcalion import core
from arcalion.core import (CANCELLED, FAILED, FILE_ISSUE, FOLDER_ISSUE, LINK_ISSUE, REPORT_NAME, VERIFIED, Entry,
                           catalog, copy_entry, copy_selected, create_session, explain, extended)


def ignore(*_):
    pass


class Base(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: shutil.rmtree(core.system_path(self.root), ignore_errors=True))
        self.source = self.root / "origen"
        self.source.mkdir()
        self.dest = create_session(self.root / "destino")

    def write(self, name, data=b"datos"):
        path = self.source / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def entry(self, name):
        return next(e for e in catalog(self.source)[0] if e.relative == Path(name))

    def link(self, path, target):
        try:
            path.symlink_to(target, target_is_directory=target.is_dir())
        except (OSError, NotImplementedError):
            pass
        if not path.is_symlink():
            self.skipTest("Este sistema no permite crear enlaces simbólicos")

    def leftovers(self):
        return [p.name for p in self.dest.rglob("*") if p.name.endswith(".parcial")]

    def report(self):
        with (self.dest / REPORT_NAME).open(encoding="utf-8-sig", newline="") as stream:
            return list(csv.DictReader(stream))


class CatalogTests(Base):
    def test_unreadable_folder_is_reported_and_the_rest_is_kept(self):
        self.write("bien/a.txt")
        self.write("cerrada/b.txt")
        real = os.scandir

        def scandir(path):
            if str(path).endswith("cerrada"):
                raise PermissionError(errno.EACCES, "Permission denied", path)
            return real(path)

        with mock.patch.object(core.os, "scandir", scandir):
            entries, issues = catalog(self.source)
        self.assertEqual([e.relative for e in entries], [Path("bien/a.txt")])
        self.assertEqual([(i.kind, Path(i.path).name, i.detail) for i in issues],
                         [(FOLDER_ISSUE, "cerrada", "Sin permiso de acceso")])

    def test_unreadable_file_is_reported(self):
        self.write("a.txt")
        self.write("b.txt")
        real = os.scandir

        class Items:
            def __init__(self, path):
                self.inner = real(path)

            def __enter__(self):
                return self

            def __exit__(self, *_):
                self.inner.close()

            def __iter__(self):
                for item in self.inner:
                    if item.name == "a.txt":
                        yield SimpleNamespace(name="a.txt", stat=mock.Mock(side_effect=OSError(errno.EIO, "x")))
                    else:
                        yield item

        with mock.patch.object(core.os, "scandir", Items):
            entries, issues = catalog(self.source)
        self.assertEqual(len(entries), 1)
        self.assertEqual(issues[0].kind, FILE_ISSUE)

    def test_unavailable_source_is_an_error_and_not_an_empty_list(self):
        with self.assertRaises(OSError):
            catalog(self.root / "no existe")

    def test_links_are_omitted_and_reported(self):
        self.write("a.txt")
        self.link(self.source / "enlace", self.root)
        entries, issues = catalog(self.source)
        self.assertEqual(len(entries), 1)
        self.assertEqual([i.kind for i in issues], [LINK_ISSUE])

    def test_cloud_files_are_not_mistaken_for_links(self):
        regular = 0o100644
        self.assertFalse(core.is_link(SimpleNamespace(st_mode=regular, st_reparse_tag=0x9000001A)))  # OneDrive
        self.assertTrue(core.is_link(SimpleNamespace(st_mode=regular, st_reparse_tag=0xA0000003)))   # unión

    def test_cancelled_catalog_stops(self):
        for number in range(5):
            self.write(f"{number}/a.txt")
        stop = Event()
        entries, _ = catalog(self.source, stop, lambda found: stop.set() if found else None)
        self.assertEqual(len(entries), 1)


class CopyTests(Base):
    def test_originals_are_untouched_and_dates_are_kept(self):
        path = self.write("foto.jpg", b"original")
        os.utime(path, (1_500_000_000, 1_500_000_000))
        copied = copy_entry(self.entry("foto.jpg"), self.dest, Event())
        self.assertEqual(path.read_bytes(), b"original")
        self.assertAlmostEqual(copied.stat().st_mtime, 1_500_000_000, delta=2)

    def test_empty_file(self):
        self.write("vacio.txt", b"")
        self.assertEqual(copy_entry(self.entry("vacio.txt"), self.dest, Event()).stat().st_size, 0)

    def test_repeated_names_get_consecutive_numbers(self):
        self.write("a.txt")
        entry = self.entry("a.txt")
        names = [copy_entry(entry, self.dest, Event()).name for _ in range(3)]
        self.assertEqual(names, ["a.txt", "a (1).txt", "a (2).txt"])

    def test_source_file_named_like_the_report(self):
        self.write(REPORT_NAME, b"informe anterior")
        result = copy_selected(catalog(self.source)[0], self.dest, Event(), ignore)
        self.assertEqual(result[VERIFIED], 1)
        self.assertEqual((self.dest / "_informe_arcalion (1).csv").read_bytes(), b"informe anterior")
        self.assertEqual(len(self.report()), 1)

    def test_long_paths(self):
        relative = Path(*["carpeta con un nombre bastante largo"] * 9, "archivo.txt")
        os.makedirs(core.system_path((self.source / relative).parent))
        with open(core.system_path(self.source / relative), "wb") as stream:
            stream.write(b"lejos")
        entries, issues = catalog(self.source)
        self.assertEqual(issues, [])
        result = copy_selected(entries, self.dest, Event(), ignore)
        self.assertEqual(result[VERIFIED], 1, result.results)
        with open(core.system_path(self.dest / relative), "rb") as stream:
            self.assertEqual(stream.read(), b"lejos")

    def test_interruption_keeps_verified_files_and_removes_the_partial_one(self):
        self.write("1.bin", b"a" * 10)
        self.write("2.bin", b"b" * (3 * core.CHUNK))
        self.write("3.bin", b"c" * 10)
        entries = sorted(catalog(self.source)[0], key=lambda e: e.relative)
        stop, done = Event(), 0

        def advance(count):
            nonlocal done
            done += count
            if done > core.CHUNK:       # a mitad del segundo archivo
                stop.set()

        result = copy_selected(entries, self.dest, stop, ignore, advance)
        self.assertEqual(result.counts, {VERIFIED: 1, FAILED: 0, CANCELLED: 2})
        self.assertEqual(sorted(p.name for p in self.dest.iterdir()), ["1.bin", REPORT_NAME])
        self.assertEqual([row["Estado"] for row in self.report()], [VERIFIED, CANCELLED, CANCELLED])

    def test_interruption_while_verifying(self):
        self.write("a.bin", b"a" * (2 * core.CHUNK))
        stop, done = Event(), 0

        def advance(count):
            nonlocal done
            done += count
            if done > 2 * core.CHUNK:
                stop.set()

        result = copy_selected(catalog(self.source)[0], self.dest, stop, ignore, advance)
        self.assertEqual(result[CANCELLED], 1)
        self.assertEqual([p.name for p in self.dest.iterdir()], [REPORT_NAME])

    def change_while_copying(self, times):
        path = self.write("registro.log", b"x" * (2 * core.CHUNK))
        entry = self.entry("registro.log")
        real, changes = core._write_all, 0

        def write_all(output, block):
            nonlocal changes
            real(output, block)
            if len(block) == core.CHUNK and changes < times:
                changes += 1
                with path.open("ab") as stream:
                    stream.write(b"nuevo")

        with mock.patch.object(core, "_write_all", write_all):
            return path, copy_selected([entry], self.dest, Event(), ignore)

    def test_file_that_changes_once_is_copied_again(self):
        path, result = self.change_while_copying(1)
        self.assertEqual(result[VERIFIED], 1)
        self.assertEqual((self.dest / path.name).read_bytes(), path.read_bytes())
        self.assertEqual(self.leftovers(), [])

    def test_file_that_keeps_changing_fails_clearly(self):
        path, result = self.change_while_copying(1000)
        self.assertEqual(result[FAILED], 1)
        self.assertEqual(result.results[0].detail, "El archivo cambió durante la copia")
        self.assertFalse((self.dest / path.name).exists())

    def test_damaged_copy_is_never_reported_as_verified(self):
        self.write("a.txt")
        with mock.patch.object(core, "file_hash", return_value="otro"):
            result = copy_selected(catalog(self.source)[0], self.dest, Event(), ignore)
        self.assertEqual(result.counts, {VERIFIED: 0, FAILED: 1, CANCELLED: 0})
        self.assertEqual([p.name for p in self.dest.iterdir()], [REPORT_NAME])

    def test_file_replaced_by_a_link_after_the_catalog(self):
        path = self.write("a.txt")
        entry = self.entry("a.txt")
        path.unlink()
        self.link(path, self.write("secreto.txt"))
        self.assertEqual(copy_selected([entry], self.dest, Event(), ignore)[FAILED], 1)

    def test_disconnected_destination_is_not_recreated(self):
        self.write("a.txt")
        shutil.rmtree(self.dest)
        with self.assertRaisesRegex(OSError, "ya no está disponible"):
            copy_entry(self.entry("a.txt"), self.dest, Event())
        self.assertFalse(self.dest.exists())

    def test_paths_outside_the_destination_are_rejected(self):
        path = self.write("a.txt")
        with self.assertRaises(ValueError):
            copy_entry(Entry(path, Path("../a.txt"), 5, "Otros"), self.dest, Event())

    def test_unexpected_error_does_not_stop_the_others(self):
        self.write("a.txt")
        self.write("b.txt")
        entries = sorted(catalog(self.source)[0], key=lambda e: e.relative)
        with mock.patch.object(core, "_copy", side_effect=[RuntimeError("raro"), (self.dest / "b.txt", "h", "")]):
            result = copy_selected(entries, self.dest, Event(), ignore)
        self.assertEqual((result[FAILED], result[VERIFIED]), (1, 1))


class NoSpaceTests(Base):
    def test_full_destination_still_saves_what_fits(self):
        self.write("1 grande.bin", b"g" * 5000)
        self.write("2 grande.bin", b"g" * 5000)
        self.write("3 pequeño.txt", b"p" * 10)
        entries = sorted(catalog(self.source)[0], key=lambda e: e.relative)
        real, attempts = core._write_all, []

        def write_all(output, block):
            if len(block) == 5000:
                attempts.append(1)
                output.write(block[:100])
                raise OSError(errno.ENOSPC, "No space left on device")
            real(output, block)

        with mock.patch.object(core, "_write_all", write_all), \
                mock.patch.object(core, "free_space", return_value=1000):
            result = copy_selected(entries, self.dest, Event(), ignore)
        self.assertEqual([r.status for r in result.results], [FAILED, FAILED, VERIFIED])
        self.assertEqual({r.detail for r in result.results[:2]}, {"No hay espacio en el destino"})
        self.assertEqual(len(attempts), 1, "El segundo archivo no cabe y no debe intentarse")
        self.assertEqual(sorted(p.name for p in self.dest.iterdir()), ["3 pequeño.txt", REPORT_NAME])

    def test_report_recovers_when_space_returns(self):
        path = self.dest / "informe.csv"
        report = core._Report(path)
        report.add(["uno"])

        def half(output, block):
            output.write(block[:2])
            raise OSError(errno.ENOSPC, "")

        with mock.patch.object(core, "_write_all", half):
            report.add(["dos"])
        self.assertEqual(report.error, "No hay espacio en el destino")
        report.add(["tres"])
        report.close()
        self.assertEqual(report.error, "")
        self.assertEqual(path.read_text(encoding="utf-8-sig").split(), ["uno", "dos", "tres"])

    def test_report_failure_does_not_lose_the_results(self):
        self.write("a.txt")
        with mock.patch.object(core._Report, "flush", lambda self: setattr(self, "error", "lleno")):
            result = copy_selected(catalog(self.source)[0], self.dest, Event(), ignore)
        self.assertEqual(result[VERIFIED], 1)
        self.assertEqual(result.report_error, "lleno")


class ReportTests(Base):
    def test_report_has_checksum(self):
        self.write("a.txt", b"hola")
        copy_selected(catalog(self.source)[0], self.dest, Event(), ignore)
        row = self.report()[0]
        self.assertEqual(row["SHA-256"], hashlib.sha256(b"hola").hexdigest())
        self.assertEqual(row["Bytes"], "4")

    @unittest.skipUnless(sys.platform.startswith("linux"), "Solo Linux admite nombres que no son UTF-8")
    def test_names_that_are_not_valid_text(self):
        with open(os.fsencode(self.source) + b"/ma\xf1ana.txt", "wb") as stream:
            stream.write(b"x")
        result = copy_selected(catalog(self.source)[0], self.dest, Event(), ignore)
        self.assertEqual(result[VERIFIED], 1)
        self.assertEqual(result.report_error, "")
        self.assertIn("udcf1ana.txt", self.report()[0]["Origen"])


class SystemTests(unittest.TestCase):
    def test_extended_windows_paths(self):
        self.assertEqual(extended("C:\\datos"), "\\\\?\\C:\\datos")
        self.assertEqual(extended("\\\\servidor\\fotos"), "\\\\?\\UNC\\servidor\\fotos")
        self.assertEqual(extended("\\\\?\\C:\\datos"), "\\\\?\\C:\\datos")

    def test_errors_are_explained_in_spanish(self):
        self.assertEqual(explain(PermissionError(errno.EACCES, "Permission denied")), "Sin permiso de acceso")
        in_use = OSError(errno.EACCES, "x")
        if os.name == "nt":
            in_use = OSError(errno.EACCES, "x", None, 32)
        else:
            in_use.winerror = 32
        self.assertEqual(explain(in_use), "Otro programa está usando el archivo")


if __name__ == "__main__":
    unittest.main()
