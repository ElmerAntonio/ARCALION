"""Comprobación automática: ``Arcalion --comprobar resultado.json``.

Abre la ventana real, recorre las funciones principales con una imagen de disco
creada en el momento y se cierra sola. Sirve para revisar una aplicación recién
empaquetada. No enumera ni lee unidades del equipo, y solo escribe en una
carpeta temporal y en el archivo de resultado, que no puede existir antes.
"""
from __future__ import annotations

import hashlib
import json
import platform
import random
import struct
import sys
import tempfile
import time
import tkinter as tk
import traceback
import zlib
from pathlib import Path

from . import __version__, casefile, drives, ui
from .core import VERIFIED

PATIENCE = 60       # segundos como máximo para cada paso


def sample() -> tuple[bytes, dict[str, bytes]]:
    """Imagen de disco sin formato con una foto y un texto."""
    def chunk(kind: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))

    side, chance = 96, random.Random(7)
    rows = b"".join(b"\0" + bytes(c for x in range(side) for c in (x * 2, y * 2, chance.randrange(256))) for y in range(side))
    photo = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", side, side, 8, 2, 0, 0, 0)) \
        + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")
    text = "".join(f"Línea {n} de la carta de prueba, con niñez y corazón.\n" for n in range(80)).encode()
    disk = bytearray(1 << 20)
    disk[65536:65536 + len(photo)] = photo
    disk[262144:262144 + len(text)] = text
    return bytes(disk), {"png": photo, "txt": text}


def run(report: Path) -> int:
    """Devuelve 0 si todo funciona. Deja el detalle en ``report``."""
    steps: list[dict] = []
    about = {"aplicacion": __version__, "sistema": platform.platform(), "python": platform.python_version(),
             "empaquetada": bool(getattr(sys, "frozen", False)), "programa": sys.executable, "pasos": steps}
    saved = {name: getattr(ui, name) for name in ("drives", "restart_as_admin", "messagebox")}
    try:
        with open(report, "x", encoding="utf-8") as stream:
            with tempfile.TemporaryDirectory(prefix="arcalion-", ignore_cleanup_errors=True) as folder:
                try:
                    _walk(Path(folder), steps, about)
                except Exception:
                    steps.append({"paso": "error", "bien": False, "detalle": traceback.format_exc()})
            about["bien"] = bool(steps) and all(step["bien"] for step in steps)
            json.dump(about, stream, ensure_ascii=False, indent=1)
    except FileExistsError:
        return 2
    finally:
        for name, value in saved.items():
            setattr(ui, name, value)
    return 0 if about["bien"] else 1


class _Answers:
    """Sustituye los cuadros de mensaje, que dejarían la prueba esperando."""

    def __init__(self):
        self.asked: list[str] = []

    def __getattr__(self, name: str):
        def answer(title="", message="", **_):
            self.asked.append(f"{title}: {message}")
            return name.startswith("ask")
        return answer


def _walk(folder: Path, steps: list[dict], about: dict) -> None:
    disk, files = sample()
    image = folder / "prueba.img"
    image.write_bytes(disk)
    answers, restarts = _Answers(), []
    fake = ui.Drive(str(image), "Unidad simulada", len(disk), removable=True)
    ui.drives = lambda: [fake]      # nunca se consultan las unidades reales
    ui.messagebox = answers
    ui.restart_as_admin = lambda arguments: restarts.append(arguments) or False

    def note(name: str, good: bool, detail: object = "") -> None:
        steps.append({"paso": name, "bien": bool(good), "detalle": str(detail)})

    window = tk.Tk()
    about["tk"] = window.tk.call("info", "patchlevel")
    broken: list[str] = []
    window.report_callback_exception = lambda kind, error, trace: broken.append("".join(traceback.format_exception(kind, error, trace)))

    def wait(condition) -> bool:
        limit = time.monotonic() + PATIENCE
        while not condition():
            if time.monotonic() > limit:
                return False
            window.update()
            time.sleep(0.01)
        window.update()
        return True

    app = ui.App(window)
    app.parent = folder / "destino"
    note("La ventana se abre", wait(lambda: window.winfo_viewable() and app.found_drives),
         f"{window.winfo_width()}x{window.winfo_height()}, escala {app.scale:.2f}")
    note("El icono viaja con la aplicación", Path(ui.theme.__file__).with_name("icono.png").is_file())
    for mode in (ui.FORENSIC, ui.NORMAL):
        app.set_mode(mode)
        window.update()
    note("Cambia entre Normal y Forense", app.mode == ui.NORMAL)

    app.recover(fake, ui.DEEP)
    note("La búsqueda termina", wait(lambda: not app.busy), app.status.get())
    found = {b"".join(entry.content.chunks()): entry for entry in app.model.entries}
    note("Encuentra la foto y el texto", all(data in found for data in files.values()), sorted(e.relative.name for e in found.values()))

    app.toggle_view()
    app.current = next((n for n, entry in enumerate(app.model.entries) if entry.relative.suffix == ".png"), None)
    app.start_looking()
    note("La vista previa muestra la foto", wait(lambda: app.picture), app.side_note.cget("text"))

    for mode in (ui.NORMAL, ui.FORENSIC):
        app.mode = mode
        app.start_copy()
        ended = wait(lambda: not app.busy)
        outcome = app.outcome
        same = outcome and {hashlib.sha256(p.read_bytes()).hexdigest() for p in outcome.destination.rglob("*") if p.is_file()}
        note(f"Guarda y verifica en modo {mode}", ended and outcome and outcome.counts[VERIFIED] == len(app.model.chosen())
             and all(hashlib.sha256(data).hexdigest() in same for data in files.values()), app.status.get())
        case = outcome and (outcome.destination / casefile.CUSTODY)
        if mode == ui.FORENSIC:
            check = casefile.verify(outcome.destination)
            note("El expediente queda íntegro", case.exists() and not check.problems, check.problems)
        else:
            note("El modo Normal no crea expediente", not case.exists())

    app.go_home()
    app.on_permission(fake)
    if sys.platform == "win32":
        program, parameters = drives._admin_command(restarts[-1] if restarts else [])
        note("Pide permiso con el programa correcto", restarts and Path(program).is_file() and "--unidad" in parameters
             and (not about["empaquetada"] or Path(program) == Path(sys.executable)), f"{program} {parameters}")
    else:
        note("Indica cómo abrir con permiso", drives.terminal_command() in answers.asked[-1], drives.terminal_command())
    note("El nivel exhaustivo avisa antes", app.accept_wait(fake) and "Estimación" in answers.asked[-1])
    wait(lambda: app.found_drives)
    app.close()
    try:
        alive = window.winfo_exists()
    except tk.TclError:
        alive = False
    note("La ventana se cierra", not alive)
    note("Sin fallos internos", not broken, "\n".join(broken))
