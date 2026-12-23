"""Catálogo y copia de archivos ordinarios accesibles al sistema."""
from __future__ import annotations

import csv
import errno
import hashlib
import io
import os
import re
import shutil
import stat
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from threading import Event
from typing import Callable, Iterable

CHUNK = 1024 * 1024
REPORT_NAME = "_informe_arcalion.csv"
VERIFIED, FAILED, CANCELLED = "Verificado", "Falló", "Cancelado"
DAMAGED = "Con daños"      # se guardó lo que quedaba de un archivo recuperado
TYPES = {
    "Fotos": {".jpg", ".jpeg", ".png", ".gif", ".heic", ".webp", ".bmp", ".tif", ".tiff"},
    "Videos": {".mp4", ".mov", ".avi", ".mkv", ".3gp", ".wmv", ".webm"},
    "Documentos": {".pdf", ".doc", ".docx", ".odt", ".txt", ".rtf", ".ppt", ".pptx", ".xls", ".xlsx", ".csv"},
    "Audio": {".mp3", ".wav", ".flac", ".m4a", ".ogg", ".wma", ".aac"},
}
BY_SUFFIX = {ext: name for name, exts in TYPES.items() for ext in exts}

# Tipos de aviso del catálogo.
FOLDER_ISSUE = "Carpeta sin leer"
FILE_ISSUE = "Archivo sin leer"
LINK_ISSUE = "Enlace omitido"
SPECIAL_ISSUE = "Elemento especial omitido"

# Bit de Windows que marca enlaces simbólicos y uniones. Otros puntos de
# reanálisis, como los archivos de OneDrive, son archivos normales.
NAME_SURROGATE = 0x20000000

_WINDOWS_MESSAGES = {
    21: "El dispositivo no está listo",
    23: "Error de lectura del dispositivo",
    32: "Otro programa está usando el archivo",
    33: "Otro programa está usando el archivo",
    39: "No hay espacio en el destino",
    112: "No hay espacio en el destino",
    1117: "Error de lectura del dispositivo",
}
_MESSAGES = {
    errno.EACCES: "Sin permiso de acceso",
    errno.EPERM: "Sin permiso de acceso",
    errno.ENOENT: "Ya no existe o no está disponible",
    errno.ENOSPC: "No hay espacio en el destino",
    errno.EIO: "Error de lectura o escritura del dispositivo",
    errno.ENAMETOOLONG: "El nombre o la ruta es demasiado largo",
    errno.EROFS: "El destino es de solo lectura",
    errno.EFBIG: "El destino no admite archivos tan grandes",
}
if hasattr(errno, "EDQUOT"):
    _MESSAGES[errno.EDQUOT] = "No hay espacio en el destino"


@dataclass(frozen=True)
class Entry:
    path: Path
    relative: Path
    size: int
    category: str
    recovered = False       # lo cambian los archivos leídos directamente del disco


@dataclass(frozen=True)
class Issue:
    """Elemento que no entró en el catálogo y su motivo."""
    kind: str
    path: str
    detail: str


@dataclass(frozen=True)
class Result:
    entry: Entry
    status: str
    detail: str = ""
    target: str = ""
    digest: str = ""


@dataclass
class SaveResult:
    destination: Path
    report: Path
    results: list[Result] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=lambda: {VERIFIED: 0, FAILED: 0, CANCELLED: 0})
    report_error: str = ""

    def __getitem__(self, status: str) -> int:
        return self.counts.get(status, 0)


def explain(exc: BaseException) -> str:
    """Traduce los errores habituales del sistema a un mensaje breve."""
    if isinstance(exc, OSError):
        message = _WINDOWS_MESSAGES.get(getattr(exc, "winerror", None)) or _MESSAGES.get(exc.errno)
        if message:
            return message
        return exc.strerror or str(exc) or type(exc).__name__
    return str(exc) or type(exc).__name__


def no_space(exc: OSError) -> bool:
    return exc.errno in (errno.ENOSPC, getattr(errno, "EDQUOT", errno.ENOSPC)) \
        or getattr(exc, "winerror", None) in (39, 112)


def extended(path: str) -> str:
    r"""Añade a una ruta absoluta de Windows el prefijo \\?\ que admite rutas largas."""
    if path.startswith("\\\\?\\"):
        return path
    if path.startswith("\\\\"):
        return "\\\\?\\UNC\\" + path[2:]
    return "\\\\?\\" + path


def system_path(path: Path | str) -> str:
    """Ruta lista para el sistema operativo, sin el límite de 260 caracteres en Windows."""
    text = str(path)
    if os.name != "nt":
        return text
    return extended(text if os.path.isabs(text) else os.path.abspath(text))


def category(path: Path) -> str:
    return BY_SUFFIX.get(path.suffix.lower(), "Otros")


def is_link(info: os.stat_result) -> bool:
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_reparse_tag", 0) & NAME_SURROGATE)


def catalog(root: Path, stop: Event | None = None,
            progress: Callable[[int], None] | None = None) -> tuple[list[Entry], list[Issue]]:
    """Enumera archivos visibles para el sistema sin seguir enlaces.

    Falla si no se puede abrir el origen. Los problemas en carpetas interiores
    se devuelven como avisos y no detienen la lectura.
    """
    root = Path(os.path.abspath(root))
    entries: list[Entry] = []
    issues: list[Issue] = []
    pending = [(root, Path())]
    while pending and not (stop and stop.is_set()):
        folder, relative = pending.pop()
        subfolders = []
        try:
            with os.scandir(system_path(folder)) as items:
                for item in items:
                    if stop and stop.is_set():
                        break
                    path = folder / item.name
                    try:
                        info = item.stat(follow_symlinks=False)
                    except OSError as exc:
                        issues.append(Issue(FILE_ISSUE, str(path), explain(exc)))
                        continue
                    if is_link(info):
                        issues.append(Issue(LINK_ISSUE, str(path), "Arcalion no sigue enlaces"))
                    elif stat.S_ISDIR(info.st_mode):
                        subfolders.append((path, relative / item.name))
                    elif stat.S_ISREG(info.st_mode):
                        entries.append(Entry(path, relative / item.name, info.st_size, category(path)))
                    else:
                        issues.append(Issue(SPECIAL_ISSUE, str(path), "No es un archivo ordinario"))
        except OSError as exc:
            if folder == root:
                raise
            issues.append(Issue(FOLDER_ISSUE, str(folder), explain(exc)))
        pending.extend(reversed(subfolders))
        if progress:
            progress(len(entries))
    return entries, issues


def file_hash(path: Path, stop: Event | None = None,
              advance: Callable[[int], None] | None = None) -> str:
    digest = hashlib.sha256()
    with open(system_path(path), "rb") as stream:
        while block := stream.read(CHUNK):
            if stop and stop.is_set():
                raise InterruptedError("Operación cancelada")
            digest.update(block)
            if advance:
                advance(len(block))
    return digest.hexdigest()


def existing(folder: Path) -> Path:
    """La carpeta indicada o, si aún no existe, la más cercana que la contiene."""
    folder = Path(os.path.abspath(folder))
    return next((item for item in (folder, *folder.parents) if item.is_dir()), folder)


def free_space(folder: Path) -> int | None:
    """Espacio disponible en la unidad de una carpeta, aunque aún no exista."""
    try:
        return shutil.disk_usage(existing(folder)).free
    except OSError:
        return None


def create_session(parent: Path) -> Path:
    parent = Path(os.path.abspath(parent))
    os.makedirs(system_path(parent), exist_ok=True)
    name = "Arcalion " + datetime.now().strftime("%Y-%m-%d %H-%M-%S")
    for number in range(10000):
        target = parent / (name if not number else f"{name} ({number})")
        try:
            os.mkdir(system_path(target))
            return target
        except FileExistsError:
            continue
    raise OSError("No se pudo crear una carpeta de destino nueva.")


def _discard(path: Path) -> None:
    try:
        os.unlink(system_path(path))
    except OSError:
        pass


def _create_new(candidates: Iterable[Path]) -> tuple[Path, io.FileIO]:
    """Crea el primer nombre libre. Nunca abre un archivo que ya exista."""
    for candidate in candidates:
        try:
            return candidate, open(system_path(candidate), "xb", buffering=0)
        except FileExistsError:
            continue
    raise OSError("Demasiadas versiones con el mismo nombre")


def _rename_new(partial: Path, candidates: Iterable[Path]) -> Path:
    """En Windows, renombrar falla si el nombre existe: no hace falta reservarlo."""
    for candidate in candidates:
        for attempt in range(6):
            try:
                os.rename(system_path(partial), system_path(candidate))
                return candidate
            except FileExistsError:
                break
            except PermissionError:
                # Un antivirus puede retener un instante el archivo recién creado.
                if attempt == 5:
                    raise
                time.sleep(0.1)
    raise OSError("Demasiadas versiones con el mismo nombre")


def _publish(partial: Path, target: Path) -> Path:
    """Da a la copia comprobada su nombre definitivo, sin reemplazar nada ajeno."""
    names = (target if not n else target.with_name(f"{target.stem} ({n}){target.suffix}")
             for n in range(10000))
    if os.name == "nt":
        return _rename_new(partial, names)
    # En macOS y Linux, renombrar reemplaza sin avisar. Primero se reserva un
    # nombre libre con un archivo vacío propio, y la copia sustituye solo a ese.
    # A diferencia de los enlaces duros, sirve también en FAT y exFAT.
    final, placeholder = _create_new(names)
    placeholder.close()
    try:
        os.replace(partial, final)
    except BaseException:
        _discard(final)
        raise
    return final


class _Changed(OSError):
    pass


def _write_all(output: io.FileIO, block: bytes) -> None:
    view = memoryview(block)
    while view:
        view = view[output.write(view):]


def store(chunks: Iterable[bytes], target: Path, stop: Event, advance: Callable[[int], None] | None,
          finish: Callable[[Path], None]) -> tuple[Path, str]:
    """Escribe un archivo nuevo, comprueba lo escrito y le da su nombre definitivo.

    ``finish`` se llama con el archivo ya escrito y puede rechazarlo.
    """
    if stop.is_set():
        raise InterruptedError("Operación cancelada")
    partial = None
    digest = hashlib.sha256()
    try:
        partial, output = _create_new(target.with_name(f".arcalion-{n}.parcial") for n in range(10000))
        with output:
            for block in chunks:
                if stop.is_set():
                    raise InterruptedError("Operación cancelada")
                _write_all(output, block)
                digest.update(block)
                if advance:
                    advance(len(block))
            # Obliga al sistema a escribir ahora: así un disco lleno o
            # desconectado se detecta antes de dar la copia por buena.
            os.fsync(output.fileno())
        finish(partial)
        if file_hash(partial, stop, advance) != digest.hexdigest():
            raise OSError("La copia no coincide con el origen")
        return _publish(partial, target), digest.hexdigest()
    except BaseException:
        if partial is not None:
            _discard(partial)
        raise


def set_date(path: Path, access_ns: int, modified_ns: int) -> None:
    try:
        os.utime(system_path(path), ns=(access_ns, modified_ns))
    except (OSError, OverflowError, ValueError):
        pass    # Lo importante es el contenido; la fecha es secundaria.


def _copy_once(entry: Entry, target: Path, stop: Event,
               advance: Callable[[int], None] | None) -> tuple[Path, str]:
    before = os.lstat(system_path(entry.path))
    if is_link(before) or not stat.S_ISREG(before.st_mode):
        raise ValueError("El origen ya no es un archivo ordinario")
    with open(system_path(entry.path), "rb", buffering=0) as source:
        opened = os.fstat(source.fileno())
        copied = 0

        def chunks():
            nonlocal copied
            while block := source.read(CHUNK):
                copied += len(block)
                yield block

        def finish(partial: Path) -> None:
            after = os.fstat(source.fileno())
            if copied != after.st_size or (opened.st_size, opened.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
                raise _Changed("El archivo cambió durante la copia")
            set_date(partial, after.st_atime_ns, after.st_mtime_ns)

        return store(chunks(), target, stop, advance, finish)


_FORBIDDEN = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED = re.compile(r"(?i)(con|prn|aux|nul|com\d|lpt\d)(\..*)?$")


def safe_name(name: str) -> str:
    """Nombre que admite cualquier sistema de destino."""
    name = _FORBIDDEN.sub("_", name.encode("utf-8", "replace").decode("utf-8")).rstrip(". ")
    if _RESERVED.match(name):
        name = "_" + name
    while len(name.encode("utf-8")) > 200:
        suffix = Path(name).suffix if len(Path(name).suffix) < 20 else ""
        name = name[:len(name) - len(suffix) - 1] + suffix
    return name or "_"


def _copy_to(entry: Entry, target: Path, stop: Event, advance) -> tuple[Path, str]:
    os.makedirs(system_path(target.parent), exist_ok=True)
    try:
        return _copy_once(entry, target, stop, advance)
    except _Changed:
        return _copy_once(entry, target, stop, advance)


def _copy(entry: Entry, destination: Path, stop: Event,
          advance: Callable[[int], None] | None = None) -> tuple[Path, str, str]:
    """Copia un archivo. Devuelve su ruta, su suma y una advertencia si llegó dañado."""
    if entry.relative.is_absolute() or ".." in entry.relative.parts:
        raise ValueError("Ruta relativa inválida")
    # Sin esta comprobación, al desconectar una unidad se recrearía su carpeta
    # en el disco del sistema.
    if not os.path.isdir(system_path(destination)):
        raise OSError("La carpeta de destino ya no está disponible")
    target = destination / entry.relative
    if entry.recovered:
        os.makedirs(system_path(target.parent), exist_ok=True)
        return entry.save(target, stop, advance)
    try:
        return *_copy_to(entry, target, stop, advance), ""
    except OSError as exc:
        # Linux y macOS permiten nombres como «12:30.jpg», que exFAT rechaza.
        adapted = destination.joinpath(*map(safe_name, entry.relative.parts))
        if exc.errno not in (errno.EINVAL, errno.EILSEQ) or adapted == target:
            raise
        return *_copy_to(entry, adapted, stop, advance), ""


def copy_entry(entry: Entry, destination: Path, stop: Event) -> Path:
    """Copia sin sobrescribir y comprueba el contenido de destino."""
    return _copy(entry, destination, stop)[0]


class _Report:
    """Informe CSV que sobrevive a un destino lleno.

    Las filas que no se pueden escribir quedan pendientes y se reintentan. Si
    una escritura queda a medias, el archivo vuelve a su último estado correcto.
    """
    BATCH = 256 * 1024

    def __init__(self, path: Path):
        self.stream = open(system_path(path), "xb", buffering=0)
        self.pending = bytearray(b"\xef\xbb\xbf")
        self.good = 0
        self.error = ""

    def add(self, row: Iterable[object], flush: bool = True) -> None:
        text = io.StringIO(newline="")
        csv.writer(text).writerow(row)
        # Linux admite nombres que no son texto válido: se anotan escapados.
        self.pending += text.getvalue().encode("utf-8", "backslashreplace")
        if flush or len(self.pending) > self.BATCH:
            self.flush()

    def flush(self) -> None:
        try:
            _write_all(self.stream, bytes(self.pending))
        except OSError as exc:
            self.error = explain(exc)
            try:
                self.stream.truncate(self.good)
                self.stream.seek(self.good)
            except OSError:
                pass
        else:
            self.good += len(self.pending)
            self.pending.clear()
            self.error = ""

    def close(self) -> None:
        if self.pending:
            self.flush()
        try:
            self.stream.close()
        except OSError as exc:
            self.error = explain(exc)


def copy_selected(entries: Iterable[Entry], destination: Path, stop: Event,
                  progress: Callable[[int, str], None],
                  advance: Callable[[int], None] | None = None) -> SaveResult:
    """Copia los archivos y anota cada resultado.

    ``progress`` recibe el número de archivo y su estado. ``advance`` recibe los
    bytes trabajados: cada archivo cuenta dos veces, al copiar y al comprobar.
    """
    path = destination / REPORT_NAME
    report = _Report(path)
    outcome = SaveResult(destination, path)
    full = False
    try:
        report.add(["Origen", "Destino", "Estado", "Detalle", "Bytes", "SHA-256"])
        for index, entry in enumerate(entries, 1):
            status, detail, target, digest = VERIFIED, "", "", ""
            if stop.is_set():
                status, detail = CANCELLED, "No se llegó a copiar"
            else:
                try:
                    # Con el disco lleno no se intenta lo que no cabe, pero sí
                    # los archivos más pequeños que todavía pueden salvarse.
                    if full and (free_space(destination) or 0) < entry.size:
                        raise OSError(errno.ENOSPC, "")
                    copied, digest, detail = _copy(entry, destination, stop, advance)
                    target = str(copied)
                    if detail:
                        status = DAMAGED
                except InterruptedError as exc:
                    status, detail = CANCELLED, str(exc)
                except Exception as exc:
                    # Un archivo problemático no debe impedir guardar los demás.
                    status, detail = FAILED, explain(exc)
                    full = full or (isinstance(exc, OSError) and no_space(exc))
            outcome.counts[status] = outcome[status] + 1
            outcome.results.append(Result(entry, status, detail, target, digest))
            report.add([entry.path, target, status, detail, entry.size, digest], flush=status != CANCELLED)
            progress(index, status)
    finally:
        report.close()
        outcome.report_error = report.error
    return outcome
