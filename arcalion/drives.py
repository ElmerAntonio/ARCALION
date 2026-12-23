"""Unidades conectadas, su permiso de lectura y dónde es seguro guardar."""
from __future__ import annotations

import json
import os
import plistlib
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from .core import existing


@dataclass(frozen=True)
class Drive:
    device: str             # ruta para leer directamente
    name: str
    size: int
    system: str = ""        # formato, si el sistema operativo lo reconoce
    mount: str = ""         # carpeta donde se ve su contenido
    removable: bool = False
    whole: bool = False     # disco completo, con todas sus particiones


def _run(*command: str) -> bytes:
    # LC_ALL fija el idioma de la respuesta.
    return subprocess.run(command, capture_output=True, timeout=20, check=True,
                          env={**os.environ, "LC_ALL": "C"}).stdout


def drives() -> list[Drive]:
    """Unidades disponibles. Las extraíbles van primero."""
    try:
        found = {"win32": _windows, "darwin": _mac}.get(sys.platform, _linux)()
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, AttributeError):
        found = []
    return sorted(found, key=lambda d: (d.whole, not d.removable, d.name.casefold()))


# Windows

def _kernel():
    import ctypes
    from ctypes import wintypes as w
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateFileW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, w.LPVOID, w.DWORD, w.DWORD, w.HANDLE]
    kernel.CreateFileW.restype = w.HANDLE
    kernel.CloseHandle.argtypes = [w.HANDLE]
    kernel.DeviceIoControl.argtypes = [w.HANDLE, w.DWORD, w.LPVOID, w.DWORD, w.LPVOID, w.DWORD, w.LPVOID, w.LPVOID]
    return kernel


def _query(device: str, code: int, size: int, data: bytes = b"") -> bytes:
    """Pregunta a un dispositivo de Windows sin pedir permiso de lectura."""
    import ctypes
    kernel = _kernel()
    handle = kernel.CreateFileW(device, 0, 3, None, 3, 0, None)
    if handle in (None, ctypes.c_void_p(-1).value):
        return b""
    try:
        out, returned = ctypes.create_string_buffer(size), ctypes.c_ulong()
        done = kernel.DeviceIoControl(handle, code, data or None, len(data), out, size, ctypes.byref(returned), None)
        return out.raw[:returned.value] if done else b""
    finally:
        kernel.CloseHandle(handle)


def _windows() -> list[Drive]:
    import ctypes
    kernel = _kernel()
    kernel.SetErrorMode(1)      # sin ventanas de «inserte un disco»
    found, letters = [], kernel.GetLogicalDrives()
    for number in range(26):
        if not letters >> number & 1:
            continue
        letter = chr(65 + number) + ":"
        kind = kernel.GetDriveTypeW(letter + "\\")
        if kind not in (2, 3, 5):       # extraíble, fija u óptica
            continue
        label, system = ctypes.create_unicode_buffer(261), ctypes.create_unicode_buffer(261)
        ready = kernel.GetVolumeInformationW(letter + "\\", label, 261, None, None, None, system, 261)
        size = ctypes.c_ulonglong()
        kernel.GetDiskFreeSpaceExW(letter + "\\", None, ctypes.byref(size), None)
        length = size.value or int.from_bytes(_query("\\\\.\\" + letter, 0x7405C, 8), "little")
        if not length and kind != 3:
            continue            # lector vacío
        name = label.value or {2: "Unidad extraíble", 5: "Disco óptico"}.get(kind, "Disco local")
        found.append(Drive("\\\\.\\" + letter, f"{name} ({letter})", length, system.value if ready else "",
                           letter + "\\" if ready else "", kind != 3))
    for number in range(32):
        device = f"\\\\.\\PhysicalDrive{number}"
        shape = _query(device, 0x700A0, 256)        # IOCTL_DISK_GET_DRIVE_GEOMETRY_EX
        if len(shape) < 32:
            continue
        about = _query(device, 0x2D1400, 1024, bytes(12))      # IOCTL_STORAGE_QUERY_PROPERTY
        model = ""
        if len(about) >= 36:
            start = int.from_bytes(about[16:20], "little")
            model = about[start:].split(b"\0")[0].decode("ascii", "ignore").strip() if start else ""
        found.append(Drive(device, model or f"Disco {number}", int.from_bytes(shape[24:32], "little"),
                           removable=len(about) > 10 and bool(about[10]), whole=True))
    return found


# Linux

def _linux() -> list[Drive]:
    raw = json.loads(_run("lsblk", "-J", "-b", "-o", "PATH,SIZE,TYPE,FSTYPE,LABEL,MODEL,RM,HOTPLUG,MOUNTPOINT"))
    found = []

    def visit(node: dict, model: str, removable: bool) -> None:
        kind, size = node.get("type"), int(node.get("size") or 0)
        children = node.get("children") or []
        model = (node.get("model") or model or "").strip()
        removable = removable or str(node.get("rm")) in ("True", "1") or str(node.get("hotplug")) in ("True", "1")
        system = node.get("fstype") or ""
        mount = node.get("mountpoint") or ""
        if size and system != "swap" and mount != "[SWAP]" and not mount.startswith("/snap") \
                and not node["path"].startswith("/dev/zram"):
            whole = kind == "disk" and bool(children or not system and not mount)
            name = node.get("label") or (model if whole or kind == "disk" else "") or Path(node["path"]).name
            found.append(Drive(node["path"], name, size, system, mount if mount.startswith("/") else "", removable, whole))
        for child in children:
            visit(child, model, removable)

    for node in raw.get("blockdevices", []):
        visit(node, "", False)
    return found


# macOS

def _mac() -> list[Drive]:
    listing = plistlib.loads(_run("diskutil", "list", "-plist"))
    found = []
    for name in listing.get("AllDisks", []):
        info = plistlib.loads(_run("diskutil", "info", "-plist", name))
        size = info.get("TotalSize") or info.get("Size") or 0
        if not size or info.get("Content") in ("EFI", "Apple_APFS_ISC", "Apple_APFS_Recovery"):
            continue
        # rdisk evita la memoria intermedia y lee mucho más rápido.
        found.append(Drive(f"/dev/r{name}", info.get("VolumeName") or info.get("MediaName") or name, size,
                           info.get("FilesystemUserVisibleName") or info.get("FilesystemType") or "",
                           info.get("MountPoint") or "", bool(info.get("RemovableMediaOrExternalDevice")),
                           bool(info.get("WholeDisk"))))
    return found


# Seguridad

def _number(device: str) -> int | None:
    raw = _query(device, 0x2D1080, 12)      # IOCTL_STORAGE_GET_DEVICE_NUMBER
    return int.from_bytes(raw[4:8], "little") if len(raw) == 12 else None


def _linux_parents(device: str) -> set[str]:
    """La partición, el disco que la contiene y los que están debajo si está cifrada o en LVM."""
    names, pending = set(), [os.path.basename(os.path.realpath(device))]
    while pending:
        name = pending.pop()
        if name in names:
            continue
        names.add(name)
        node = os.path.realpath(f"/sys/class/block/{name}")
        if os.path.exists(node + "/partition"):
            pending.append(os.path.basename(os.path.dirname(node)))
        try:
            pending += os.listdir(node + "/slaves")
        except OSError:
            pass
    return names


def _mac_parents(device: str) -> set[str]:
    info = plistlib.loads(_run("diskutil", "info", "-plist", device))
    names = {info.get("DeviceIdentifier", ""), info.get("ParentWholeDisk", "")}
    for item in info.get("APFSPhysicalStores", []):
        store = item.get("APFSPhysicalStore", "")
        names |= {store, store[:store.rfind("s")] if store.count("s") > 1 else store}
    return names - {""}


def same_drive(device: str, folder: Path) -> bool | None:
    """Si guardar en una carpeta escribiría sobre la unidad que se analiza.

    Escribir ahí podría destruir lo que se quiere recuperar. Devuelve None
    cuando no se puede averiguar.
    """
    if os.path.isfile(device):
        return False            # una imagen de disco no se altera al guardar otros archivos
    folder = existing(folder)
    try:
        if sys.platform == "win32":
            import ctypes
            root = ctypes.create_unicode_buffer(1024)
            if not _kernel().GetVolumePathNameW(str(folder), root, 1024):
                return None
            if root.value.startswith("\\\\"):
                return False    # carpeta de red
            volume = "\\\\.\\" + root.value.rstrip("\\")
            if "PhysicalDrive" not in device:
                return volume.casefold() == device.casefold()
            number = _number(volume)
            return None if number is None else device.casefold() == f"\\\\.\\physicaldrive{number}"
        origin = _run("df", "-P", str(folder)).decode("utf-8", "replace").splitlines()[-1].split()[0]
        if not origin.startswith("/dev/"):
            return False if ":" in origin or origin == "tmpfs" else None
        if sys.platform == "darwin":
            return device.replace("/dev/r", "").replace("/dev/", "") in _mac_parents(origin)
        return os.path.basename(os.path.realpath(device)) in _linux_parents(origin)
    except (OSError, subprocess.SubprocessError, ValueError, IndexError, AttributeError):
        return None


# Permisos

def restart_as_admin(device: str) -> bool:
    """Abre Arcalion con permiso de administrador en Windows. Falso si la persona no acepta."""
    import ctypes
    program = str(Path(sys.executable).with_name("pythonw.exe"))
    if not os.path.exists(program):
        program = sys.executable
    result = ctypes.windll.shell32.ShellExecuteW(
        None, "runas", program, subprocess.list2cmdline(["-m", "arcalion", "--unidad", device]),
        str(Path(__file__).resolve().parent.parent), 1)
    return result > 32
