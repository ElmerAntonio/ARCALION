"""Crea la aplicación independiente de Arcalion con PyInstaller y la comprueba.

PyInstaller solo genera paquetes para el sistema en el que se ejecuta. Hay que
repetir este paso en Windows, macOS y Linux.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def version(root: Path = ROOT) -> str:
    return re.search(r'__version__ = "([\d.]+)"', (root / "arcalion/__init__.py").read_text(encoding="utf-8"))[1]


def version_file(number: str) -> str:
    """Datos que Windows muestra en Propiedades > Detalles."""
    four = tuple((*map(int, number.split(".")), 0, 0, 0)[:4])
    texts = {"FileDescription": "Arcalion", "ProductName": "Arcalion", "FileVersion": number, "ProductVersion": number,
             "OriginalFilename": "Arcalion.exe", "Comments": "Tus datos merecen volver"}
    strings = ", ".join(f"StringStruct({name!r}, {value!r})" for name, value in texts.items())
    return (f"VSVersionInfo(ffi=FixedFileInfo(filevers={four}, prodvers={four}),\n"
            f" kids=[StringFileInfo([StringTable('0C0A04B0', [{strings}])]),\n"
            "  VarFileInfo([VarStruct('Translation', [0x0C0A, 1200])])])\n")


def command(root: Path = ROOT, platform: str = sys.platform) -> list[str]:
    """Una carpeta con todo lo necesario, sin consola.

    Sin UPX: comprime las bibliotecas a cambio de más incompatibilidades. Sin
    un solo archivo: tendría que descomprimirse en cada inicio.
    """
    extra = []
    if platform == "win32":
        extra = ["--icon", str(root / "recursos/arcalion.ico"), "--version-file", str(root / "build/version.txt")]
    elif platform == "darwin":
        extra = ["--icon", str(root / "recursos/arcalion.icns"), "--osx-bundle-identifier", "local.arcalion"]
    return [
        sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--onedir", "--windowed", "--noupx",
        "--name", "Arcalion", "--distpath", str(root / "dist"),
        "--workpath", str(root / "build" / "pyinstaller"), "--specpath", str(root / "build"),
        "--add-data", f"{root / 'arcalion/icono.png'}{os.pathsep}arcalion", *extra,
        str(root / "Arcalion.pyw"),
    ]


def program(root: Path = ROOT, platform: str = sys.platform) -> Path:
    """Dónde queda el programa que se abre."""
    return root / "dist" / {"win32": "Arcalion/Arcalion.exe",
                            "darwin": "Arcalion.app/Contents/MacOS/Arcalion"}.get(platform, "Arcalion/Arcalion")


def check(app: Path, report: Path) -> bool:
    """Abre la aplicación empaquetada con datos inventados. No lee ninguna unidad."""
    report.unlink(missing_ok=True)
    try:
        subprocess.run([str(app), "--comprobar", str(report)], timeout=600, check=False)
        found = json.loads(report.read_text(encoding="utf-8"))
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        print(f"No se pudo comprobar la aplicación: {exc}")
        return False
    for step in found["pasos"]:
        print(("  bien   " if step["bien"] else "  FALLA  ") + step["paso"] + ("" if step["bien"] else f"\n{step['detalle']}"))
    print(f"Arcalion {found['aplicacion']}, Python {found['python']}, Tk {found.get('tk', '?')}, {found['sistema']}")
    return bool(found.get("bien"))


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")     # una consola antigua no admite todas las letras
    (ROOT / "build").mkdir(exist_ok=True)
    (ROOT / "build/version.txt").write_text(version_file(version()), encoding="utf-8")
    done = subprocess.run(command(), cwd=ROOT, check=False).returncode
    if done:
        return done
    good = check(program(), ROOT / "build/comprobacion.json")
    print(f"{'Lista' if good else 'Creada, pero la comprobación falló'}: {program()}")
    return 0 if good else 1


if __name__ == "__main__":
    raise SystemExit(main())
