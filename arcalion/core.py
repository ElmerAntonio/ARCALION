"""Catálogo y copia de archivos ordinarios accesibles al sistema."""
from __future__ import annotations

import csv
import hashlib
import os
import stat
from dataclasses import dataclass
from pathlib import Path
from threading import Event
from typing import Callable, Iterable

CHUNK = 1024 * 1024
TYPES = {
    "Fotos": {".jpg", ".jpeg", ".png", ".gif", ".heic", ".webp", ".bmp", ".tif", ".tiff"},
    "Videos": {".mp4", ".mov", ".avi", ".mkv", ".3gp", ".wmv", ".webm"},
    "Documentos": {".pdf", ".doc", ".docx", ".odt", ".txt", ".rtf", ".ppt", ".pptx", ".xls", ".xlsx", ".csv"},
    "Audio": {".mp3", ".wav", ".flac", ".m4a", ".ogg", ".wma", ".aac"},
}


@dataclass(frozen=True)
class Entry:
    path: Path
    relative: Path
    size: int
    category: str


def category(path: Path) -> str:
    return next((name for name, exts in TYPES.items() if path.suffix.lower() in exts), "Otros")


def linked(path: Path) -> bool:
    info = path.lstat()
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & 0x400)


def catalog(root: Path, stop: Event | None = None) -> tuple[list[Entry], list[str]]:
    """Enumera archivos visibles para el sistema sin seguir enlaces."""
    root = root.resolve(strict=True)
    entries: list[Entry] = []
    errors: list[str] = []

    def failed(exc: OSError) -> None:
        errors.append(str(exc))

    for directory, dirs, files in os.walk(root, followlinks=False, onerror=failed):
        if stop and stop.is_set():
            break
        parent = Path(directory)
        safe_dirs = []
        for name in dirs:
            try:
                if not linked(parent / name):
                    safe_dirs.append(name)
            except OSError as exc:
                failed(exc)
        dirs[:] = safe_dirs
        for name in files:
            if stop and stop.is_set():
                break
            path = parent / name
            try:
                info = path.lstat()
                if not linked(path) and stat.S_ISREG(info.st_mode):
                    entries.append(Entry(path, path.relative_to(root), info.st_size, category(path)))
            except OSError as exc:
                failed(exc)
    return entries, errors


def file_hash(path: Path, stop: Event | None = None) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while block := stream.read(CHUNK):
            if stop and stop.is_set():
                raise InterruptedError("Operación cancelada")
            digest.update(block)
    return digest.hexdigest()


def create_session(parent: Path) -> Path:
    from datetime import datetime
    parent.mkdir(parents=True, exist_ok=True)
    name = "Arcalion " + datetime.now().strftime("%Y-%m-%d %H-%M-%S")
    for number in range(10000):
        target = parent / (name if not number else f"{name} ({number})")
        try:
            target.mkdir()
            return target
        except FileExistsError:
            continue
    raise OSError("No se pudo crear una carpeta de destino nueva.")


def copy_entry(entry: Entry, destination: Path, stop: Event) -> Path:
    """Copia sin sobrescribir y comprueba el contenido de destino."""
    if entry.relative.is_absolute() or ".." in entry.relative.parts:
        raise ValueError("Ruta relativa inválida")
    target = destination / entry.relative
    target.parent.mkdir(parents=True, exist_ok=True)
    stem, suffix = target.stem, target.suffix
    created = None
    digest = hashlib.sha256()
    try:
        with entry.path.open("rb") as source:
            for number in range(10000):
                candidate = target if number == 0 else target.with_name(f"{stem} ({number}){suffix}")
                try:
                    output = candidate.open("xb")
                    created = candidate
                    break
                except FileExistsError:
                    continue
            else:
                raise OSError("Demasiadas versiones con el mismo nombre")
            with output:
                while block := source.read(CHUNK):
                    if stop.is_set():
                        raise InterruptedError("Operación cancelada")
                    output.write(block)
                    digest.update(block)
        if file_hash(created, stop) != digest.hexdigest():
            raise OSError("La copia no coincide con el origen")
        return created
    except BaseException:
        if created is not None:
            created.unlink(missing_ok=True)
        raise


def copy_selected(entries: Iterable[Entry], destination: Path, stop: Event,
                  progress: Callable[[int, str], None]) -> dict[str, int]:
    counts = {"Verificado": 0, "Falló": 0, "Cancelado": 0}
    report = destination / "_informe_arcalion.csv"
    with report.open("x", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["Origen", "Destino", "Estado", "Detalle"])
        for index, entry in enumerate(entries, 1):
            status, detail, target = "Verificado", "", ""
            if stop.is_set():
                status = "Cancelado"
            else:
                try:
                    target = str(copy_entry(entry, destination, stop))
                except InterruptedError as exc:
                    status, detail = "Cancelado", str(exc)
                except (OSError, ValueError) as exc:
                    status, detail = "Falló", str(exc)
            counts[status] += 1
            writer.writerow([str(entry.path), target, status, detail])
            stream.flush()
            progress(index, status)
    return counts
