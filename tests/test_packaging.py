"""Empaquetado: versión única, orden de compilación y entorno de la app independiente."""
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import arcalion
from arcalion import drives, folders

ROOT = Path(__file__).resolve().parent.parent


def load_build():
    spec = importlib.util.spec_from_file_location("arcalion_build", ROOT / "build.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class BuildTests(unittest.TestCase):
    def setUp(self):
        self.build = load_build()

    def test_one_version_everywhere(self):
        self.assertEqual(self.build.version(), arcalion.__version__)
        project = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        self.assertIn('dynamic = ["version"]', project)
        for name in ("CLAUDE.md", "VALIDACION.md"):
            self.assertTrue(arcalion.__version__ in (ROOT / name).read_text(encoding="utf-8"), f"{name} menciona otra versión")

    def test_command_for_each_system(self):
        for system, wanted in (("win32", "--version-file"), ("darwin", "--osx-bundle-identifier"), ("linux", "--noupx")):
            command = self.build.command(ROOT, system)
            self.assertIn(wanted, command)
            self.assertIn("--noupx", command)
            self.assertNotIn("--onefile", command)
            for option in ("--icon", "--add-data"):
                if option in command:
                    path = command[command.index(option) + 1]
                    self.assertTrue(Path(path.rpartition(self.build.os.pathsep)[0] or path).is_file(), path)

    def test_version_file_is_valid(self):
        names = {name: lambda *a, **k: (a, k) for name in (
            "VSVersionInfo", "FixedFileInfo", "StringFileInfo", "StringTable", "StringStruct", "VarFileInfo", "VarStruct")}
        _, parts = eval(self.build.version_file("1.2.3"), names)
        self.assertEqual(parts["ffi"][1]["filevers"], (1, 2, 3, 0))

    def test_failed_check_is_reported(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch("builtins.print"):
            report = Path(folder) / "r.json"
            self.assertFalse(self.build.check(Path(folder) / "no-existe", report))

            def answer(*_, **__):
                report.write_text(json.dumps({"bien": False, "aplicacion": "1", "python": "3", "sistema": "x", "pasos": [
                    {"paso": "a", "bien": False, "detalle": "b"}]}), encoding="utf-8")

            with mock.patch.object(self.build.subprocess, "run", side_effect=answer):
                self.assertFalse(self.build.check(Path(folder), report))


class FrozenTests(unittest.TestCase):
    def test_system_programs_use_their_own_libraries(self):
        env = {"LD_LIBRARY_PATH": "/app/_internal", "LD_LIBRARY_PATH_ORIG": "/usr/local/lib", "HOME": "/x"}
        with mock.patch.dict(folders.os.environ, env, clear=True):
            self.assertEqual(folders.outside_env(), env)
            with mock.patch.object(folders.sys, "frozen", True, create=True):
                self.assertEqual(folders.outside_env(), {"LD_LIBRARY_PATH": "/usr/local/lib", "HOME": "/x"})
                del folders.os.environ["LD_LIBRARY_PATH_ORIG"]
                self.assertEqual(folders.outside_env(), {"HOME": "/x"})
                with mock.patch.object(drives.subprocess, "run") as run:
                    drives._run("lsblk")
                self.assertNotIn("LD_LIBRARY_PATH", run.call_args[1]["env"])

    def test_terminal_command_names_the_real_program(self):
        self.assertTrue(drives.terminal_command().endswith("-m arcalion"))
        with mock.patch.object(drives.sys, "frozen", True, create=True), \
                mock.patch.object(drives.sys, "executable", "/Mis apps/Arcalion.app/Contents/MacOS/Arcalion"):
            self.assertEqual(drives.terminal_command(), "sudo '/Mis apps/Arcalion.app/Contents/MacOS/Arcalion'")


if __name__ == "__main__":
    unittest.main()
