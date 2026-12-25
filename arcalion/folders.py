"""Carpetas del usuario y acciones del escritorio en cada sistema."""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path


def _windows_documents() -> Path | None:
    """Pregunta a Windows, que conoce las carpetas movidas a OneDrive u otra unidad."""
    import ctypes
    from uuid import UUID

    folder_id = (ctypes.c_ubyte * 16).from_buffer_copy(
        UUID("{FDD39AD0-238F-46AF-ADB4-6C85480369C7}").bytes_le)
    shell32, ole32 = ctypes.WinDLL("shell32"), ctypes.WinDLL("ole32")
    shell32.SHGetKnownFolderPath.argtypes = [
        ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
    shell32.SHGetKnownFolderPath.restype = ctypes.c_long
    ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]
    ole32.CoTaskMemFree.restype = None
    pointer = ctypes.c_void_p()
    try:
        if shell32.SHGetKnownFolderPath(ctypes.byref(folder_id), 0, None, ctypes.byref(pointer)) != 0:
            return None
        return Path(ctypes.wstring_at(pointer.value))
    finally:
        ole32.CoTaskMemFree(pointer)


def _xdg_documents(home: Path) -> Path | None:
    """Lee la carpeta configurada en Linux, que suele llamarse «Documentos»."""
    config = Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config") / "user-dirs.dirs"
    try:
        text = config.read_text(encoding="utf-8", errors="surrogateescape")
    except OSError:
        return None
    match = re.search(r'^\s*XDG_DOCUMENTS_DIR\s*=\s*"((?:[^"\\]|\\.)*)"', text, re.MULTILINE)
    if not match:
        return None
    value = re.sub(r"\\(.)", r"\1", match[1])
    if value == "$HOME" or value.startswith("$HOME/"):
        return home / value[6:]
    return Path(value) if value.startswith("/") else None


def documents(platform: str = sys.platform, home: Path | None = None) -> Path:
    """Carpeta Documentos real del usuario, o su carpeta personal si no existe."""
    home = home or Path.home()
    found = None
    try:
        if platform == "win32":
            found = _windows_documents()
        elif platform != "darwin":
            found = _xdg_documents(home)
    except (OSError, AttributeError, ValueError):
        found = None
    for folder in (found, home / "Documents"):
        if folder and folder.is_dir():
            return folder
    return home


def outside_env() -> dict[str, str]:
    """Entorno para abrir programas del sistema.

    En Linux, una aplicación empaquetada busca primero sus propias bibliotecas.
    Los programas del sistema deben usar las suyas, o pueden fallar al abrirse.
    """
    env = dict(os.environ)
    if getattr(sys, "frozen", False):
        for name in ("LD_LIBRARY_PATH", "LIBPATH"):
            original = env.pop(name + "_ORIG", None)
            env.pop(name, None)
            if original:
                env[name] = original
    return env


def open_folder(folder: Path) -> None:
    if sys.platform == "win32":
        os.startfile(folder)
    else:
        subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(folder)],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=outside_env())
