import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from arcalion import folders


class DocumentsTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        clean = {k: v for k, v in os.environ.items() if k != "XDG_CONFIG_HOME"}
        patch = mock.patch.dict(os.environ, clean, clear=True)
        patch.start()
        self.addCleanup(patch.stop)

    def configure(self, line):
        (self.home / ".config").mkdir()
        (self.home / ".config" / "user-dirs.dirs").write_text(f"# comentario\n{line}\n", encoding="utf-8")

    def test_linux_uses_the_configured_folder(self):
        (self.home / "Documentos").mkdir()
        (self.home / "Documents").mkdir()
        self.configure('XDG_DOCUMENTS_DIR="$HOME/Documentos"')
        self.assertEqual(folders.documents("linux", self.home), self.home / "Documentos")

    def test_linux_ignores_a_configured_folder_that_is_missing(self):
        (self.home / "Documents").mkdir()
        self.configure('XDG_DOCUMENTS_DIR="$HOME/Otra"')
        self.assertEqual(folders.documents("linux", self.home), self.home / "Documents")

    def test_macos(self):
        (self.home / "Documents").mkdir()
        self.assertEqual(folders.documents("darwin", self.home), self.home / "Documents")

    def test_without_documents_uses_home(self):
        self.assertEqual(folders.documents("linux", self.home), self.home)

    def test_windows_redirected_folder(self):
        redirected = self.home / "OneDrive" / "Documentos"
        redirected.mkdir(parents=True)
        (self.home / "Documents").mkdir()
        with mock.patch.object(folders, "_windows_documents", return_value=redirected):
            self.assertEqual(folders.documents("win32", self.home), redirected)

    def test_windows_failure_falls_back(self):
        (self.home / "Documents").mkdir()
        with mock.patch.object(folders, "_windows_documents", side_effect=OSError):
            self.assertEqual(folders.documents("win32", self.home), self.home / "Documents")

    @unittest.skipUnless(sys.platform == "win32", "Consulta real a Windows")
    def test_windows_answers(self):
        self.assertTrue(folders._windows_documents().is_absolute())


if __name__ == "__main__":
    unittest.main()
