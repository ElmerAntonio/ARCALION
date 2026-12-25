import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from arcalion import drives


class DriveTests(unittest.TestCase):
    def test_frozen_admin_restart_uses_the_bundled_executable(self):
        args = ["--unidad", "\\\\.\\E:", "normal", "0"]
        with mock.patch.object(drives.sys, "frozen", True, create=True), \
                mock.patch.object(drives.sys, "executable", r"C:\Arcalion\Arcalion.exe"):
            program, parameters = drives._admin_command(args)
        self.assertEqual(program, r"C:\Arcalion\Arcalion.exe")
        self.assertEqual(parameters, drives.subprocess.list2cmdline(args))

    def test_linux_listing(self):
        listing = {"blockdevices": [
            {"path": "/dev/sda", "size": 1000, "type": "disk", "model": "Disco", "rm": False, "children": [
                {"path": "/dev/sda1", "size": 900, "type": "part", "fstype": "ntfs", "label": "DATOS", "mountpoint": "/mnt"},
                {"path": "/dev/sda2", "size": 90, "type": "part", "fstype": "swap"}]},
            {"path": "/dev/sdb", "size": 500, "type": "disk", "fstype": "vfat", "label": "USB", "rm": True}]}
        with mock.patch.object(drives, "_run", return_value=json.dumps(listing).encode()):
            found = drives._linux()
        self.assertEqual([(d.name, d.whole, d.removable) for d in found],
                         [("Disco", True, False), ("DATOS", False, False), ("USB", False, True)])

    def test_failure_is_an_empty_list(self):
        name = {"win32": "_windows", "darwin": "_mac"}.get(sys.platform, "_linux")
        with mock.patch.object(drives, name, side_effect=OSError):
            self.assertEqual(drives.drives(), [])

    def test_saving_next_to_an_image_is_safe(self):
        with tempfile.TemporaryDirectory() as folder:
            image = Path(folder) / "disco.img"
            image.write_bytes(b"x")
            self.assertIs(drives.same_drive(str(image), Path(folder) / "nueva"), False)

    @unittest.skipUnless(sys.platform == "win32", "Solo Windows")
    def test_windows_letters(self):
        letter = os.path.abspath(os.sep)[:2]
        self.assertIs(drives.same_drive("\\\\.\\" + letter, Path(letter + "\\")), True)
        other = "Q:" if letter != "Q:" else "R:"
        self.assertIs(drives.same_drive("\\\\.\\" + other, Path(letter + "\\")), False)
        self.assertTrue(any(d.device.endswith(letter) for d in drives.drives()))


if __name__ == "__main__":
    unittest.main()
