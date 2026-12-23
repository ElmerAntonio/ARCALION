import tempfile
import unittest
from pathlib import Path
from threading import Event

from arcalion.core import catalog, copy_entry, copy_selected, create_session


class CoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / "origen"
        (self.source / "fotos").mkdir(parents=True)
        (self.source / "fotos" / "imagen.jpg").write_bytes(b"imagen de prueba")
        (self.source / "nota.txt").write_text("Hola", encoding="utf-8")
        self.dest = create_session(self.root / "destino")

    def test_catalog_and_copy(self):
        entries, errors = catalog(self.source)
        self.assertEqual(errors, [])
        self.assertEqual(len(entries), 2)
        self.assertEqual({e.category for e in entries}, {"Fotos", "Documentos"})
        counts = copy_selected(entries, self.dest, Event(), lambda *_: None)
        self.assertEqual(counts["Verificado"], 2)
        self.assertEqual((self.dest / "fotos" / "imagen.jpg").read_bytes(), b"imagen de prueba")
        self.assertTrue((self.dest / "_informe_arcalion.csv").exists())

    def test_never_overwrites(self):
        entries, _ = catalog(self.source)
        entry = next(e for e in entries if e.relative.name == "nota.txt")
        (self.dest / "nota.txt").write_text("Anterior", encoding="utf-8")
        result = copy_entry(entry, self.dest, Event())
        self.assertEqual((self.dest / "nota.txt").read_text(encoding="utf-8"), "Anterior")
        self.assertEqual(result.name, "nota (1).txt")

    def test_cancel_does_not_leave_partial_copy(self):
        entries, _ = catalog(self.source)
        stop = Event()
        stop.set()
        with self.assertRaises(InterruptedError):
            copy_entry(entries[0], self.dest, stop)
        self.assertFalse((self.dest / entries[0].relative).exists())


if __name__ == "__main__":
    unittest.main()
