"""Expediente forense: cadena de custodia, línea de tiempo e informe.

La cadena de custodia es una lista de acciones donde cada una incluye la huella
de la anterior. Cambiar, quitar o reordenar una sola rompe todas las siguientes.
Quien pueda reescribir el archivo entero podría recalcularlas; por eso el sello
final debe anotarse o firmarse fuera del equipo.
"""
from __future__ import annotations

import csv
import getpass
import hashlib
import html
import json
import os
import platform
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterable

from . import __version__
from .core import DAMAGED, FAILED, REPORT_NAME, VERIFIED, SaveResult, file_hash, system_path
from .recovery.evidence import Acquisition, now
from .recovery.scan import Scan

CUSTODY, REPORT, TIMELINE, SEAL = "custodia.jsonl", "informe.html", "linea_de_tiempo.csv", "sello.txt"
INVENTORY, WORDS = "inventario.csv", "palabras.csv"
LEVELS = ("Rápido: lo que describen los sistemas de archivos",
          "Completo: además, toda la unidad por contenido, con reparación y unión de fragmentos",
          "Exhaustivo: además, cada byte y cada bit, y más tiempo para reparar y unir")
METHODS = {
    "Sistema de archivos": "Se leyó su registro en la unidad: nombre, carpeta, fechas y ubicación.",
    "Contenido": "Se reconoció por el inicio y la estructura propios de su formato. No conserva nombre ni fechas.",
    "Texto": "Se reconoció porque solo contiene texto legible. Puede estar unido a otro o incompleto.",
    "Fragmentos": "Estaba partido. Se unieron los trozos cuyo contenido continúa de forma válida. En fotos JPEG no hay suma de "
                  "control que lo confirme: requiere revisión visual.",
    "Reparación de bits": "Tenía bits alterados. Se dedujo cuáles con las sumas de control del propio archivo. El archivo guardado "
                          "difiere en esos bits de lo que hay en la unidad.",
    "Bit a bit": "No empezaba en un sector, o sus bits estaban desplazados, invertidos o en otro orden."}
FIELDS = (("caso", "Número de caso"), ("evidencia", "Número de evidencia"), ("responsable", "Responsable"),
          ("institucion", "Institución"), ("notas", "Notas"))
START = "0" * 64
REPORT_ROWS = 2000


def _seal(entry: dict) -> str:
    body = {key: value for key, value in entry.items() if key != "huella"}
    return hashlib.sha256(json.dumps(body, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


class Custody:
    """Bitácora encadenada. Solo se añade; nunca se modifica lo escrito."""

    def __init__(self, path: Path):
        self.stream = open(system_path(path), "x", encoding="utf-8", newline="\n", errors="backslashreplace")
        self.last, self.number = START, 0

    def add(self, action: str, details: dict, when: str | None = None) -> None:
        self.number += 1
        # Pasar por JSON deja los datos igual que como se leerán al verificar.
        details = json.loads(json.dumps(details, ensure_ascii=True, default=str))
        entry = {"n": self.number, "fecha": when or now(), "accion": action, "datos": details, "anterior": self.last}
        self.last = entry["huella"] = _seal(entry)
        self.stream.write(json.dumps(entry, ensure_ascii=True) + "\n")

    def close(self) -> str:
        self.stream.flush()
        os.fsync(self.stream.fileno())
        self.stream.close()
        return self.last


def operator() -> dict:
    try:
        user = getpass.getuser()
    except (OSError, KeyError, ImportError):
        user = ""
    return {"programa": f"Arcalion {__version__}", "sistema": platform.platform(), "equipo": platform.node(), "usuario": user}


@dataclass
class Check:
    seal: str = ""
    files: int = 0
    problems: list[tuple[str, str]] = field(default_factory=list)      # qué y por qué


def verify(folder: Path, progress: Callable[[float], None] = lambda _: None, stop=None) -> Check:
    """Comprueba la cadena y la huella de cada archivo del expediente."""
    result, last, files = Check(), START, {}
    lines = Path(system_path(folder / CUSTODY)).read_text(encoding="utf-8").splitlines()
    for number, line in enumerate(lines, 1):
        try:
            entry = json.loads(line)
            good = entry["n"] == number and entry["anterior"] == last and entry["huella"] == _seal(entry)
        except (ValueError, KeyError, TypeError):
            good, entry = False, None
        if not good:
            result.problems.append((f"Cadena de custodia, línea {number}", "Fue alterada, o falta una anterior"))
            break
        last = entry["huella"]
        if entry["accion"] == "archivo":
            files[entry["datos"]["ruta"]] = entry["datos"]["sha256"]
    else:
        if not lines or json.loads(lines[-1])["accion"] != "cierre":
            result.problems.append(("Cadena de custodia", "No tiene cierre: está incompleta"))
        result.seal = last
    root = os.path.realpath(folder)
    for number, (name, expected) in enumerate(files.items(), 1):
        if stop and stop.is_set():
            raise InterruptedError("Operación cancelada")
        path = folder / name
        if not os.path.realpath(path).startswith(root + os.sep):
            result.problems.append((name, "Está fuera del expediente"))
            continue
        try:
            if file_hash(path, stop) != expected:
                result.problems.append((name, "Su contenido cambió"))
        except FileNotFoundError:
            result.problems.append((name, "Falta"))
        except OSError:
            result.problems.append((name, "No se pudo leer"))
        result.files += 1
        progress(number / len(files))
    return result


def moment(value: float | None) -> str:
    try:
        return datetime.fromtimestamp(value, timezone.utc).strftime("%Y-%m-%d %H:%M:%S") if value and value > 0 else ""
    except (OverflowError, OSError, ValueError):
        return ""


def write_timeline(path: Path, entries: Iterable) -> int:
    """Todas las fechas de todos los archivos, en orden."""
    rows = []
    for entry in entries:
        for event, value in (("Modificado", entry.mtime), *entry.times.items()):
            if when := moment(value):
                rows.append((when, event, entry.relative.as_posix(), "Borrado" if entry.deleted else "Disponible", entry.size))
    rows.sort()
    with open(system_path(path), "x", encoding="utf-8-sig", newline="", errors="backslashreplace") as stream:
        writer = csv.writer(stream)
        writer.writerow(["Fecha UTC", "Evento", "Archivo", "Situación", "Bytes"])
        writer.writerows(rows)
    return len(rows)


def write_inventory(path: Path, entries: Iterable) -> None:
    """Todo lo encontrado, se haya guardado o no, con su lugar exacto en la unidad."""
    with open(system_path(path), "x", encoding="utf-8-sig", newline="", errors="backslashreplace") as stream:
        writer = csv.writer(stream)
        writer.writerow(["Archivo", "Bytes", "Situación", "Estado", "Método", "Nota", "Contenido real", "Modificado UTC",
                         "Tramos en la unidad (inicio-fin, en bytes)"])
        for entry in entries:
            place = " ".join(f"{start}-{end}" for start, end in entry.content.spans()[:200])
            writer.writerow([entry.relative.as_posix(), entry.size, "En la papelera" if entry.recycled else
                             "Borrado" if entry.deleted else "Disponible", entry.quality, entry.method, entry.note,
                             entry.actual, moment(entry.mtime), place])


def write_words(path: Path, hits: Iterable) -> None:
    with open(system_path(path), "x", encoding="utf-8-sig", newline="", errors="backslashreplace") as stream:
        writer = csv.writer(stream)
        writer.writerow(["Palabra", "Posición en bytes", "Codificación", "Archivo", "Texto cercano"])
        for hit in hits:
            # El apóstrofo evita que una hoja de cálculo ejecute el texto como fórmula.
            text = "'" + hit.context if hit.context[:1] in "=+-@" else hit.context
            writer.writerow([hit.word, hit.offset, hit.encoding, hit.file or "Espacio libre", text])


# Informe

_STYLE = """
@page { size: letter; margin: 18mm 15mm }
body { font: 14px/1.5 system-ui, "Segoe UI", sans-serif; color: #15202b; max-width: 1000px; margin: 0 auto; padding: 24px }
h1 { font-size: 26px; margin: 0 } h2 { font-size: 18px; margin: 28px 0 8px; border-bottom: 2px solid #14805a; padding-bottom: 4px }
.lema { color: #14805a; margin: 0 0 16px } table { border-collapse: collapse; width: 100% }
th, td { text-align: left; vertical-align: top; padding: 5px 8px; border-bottom: 1px solid #d5dde5; overflow-wrap: anywhere }
th { background: #eef3f7 } .datos th { width: 230px } thead th, .lista td:nth-child(1), .lista td:nth-child(3) { white-space: nowrap }
.lista { font-size: 12px; margin-top: 12px } code { font: 12px ui-monospace, Consolas, monospace }
.mal { color: #a3231b; font-weight: 600 } .firma { margin-top: 56px; display: flex; gap: 48px }
.firma div { flex: 1; border-top: 1px solid #15202b; padding-top: 6px } tr { break-inside: avoid }
"""


def _pairs(rows: Iterable[tuple[str, object]]) -> str:
    return "<table class=datos>" + "".join(
        f"<tr><th>{html.escape(name)}</th><td>{html.escape(str(value))}</td></tr>" for name, value in rows if value not in ("", None)) + "</table>"


def _table(headings: Iterable[str], rows: Iterable[Iterable[object]], kind: str = "") -> str:
    return f"<table class='{kind}'><thead><tr>" + "".join(f"<th>{html.escape(h)}</th>" for h in headings) + "</tr></thead><tbody>" + "".join(
        "<tr>" + "".join(f"<td>{html.escape(str(cell))}</td>" for cell in row) + "</tr>" for row in rows) + "</tbody></table>"


def _report(case: dict, evidence: dict, sections: list[tuple[str, str]]) -> str:
    who = operator()
    first = _pairs([(label, case.get(key, "")) for key, label in FIELDS]) if any(case.values()) else \
        "<p>No se indicaron datos del caso.</p>"
    body = [("Caso", first), ("Evidencia", _pairs(evidence.items())), *sections,
            ("Equipo y programa", _pairs([("Programa", who["programa"]), ("Sistema", who["sistema"]),
                                          ("Equipo", who["equipo"]), ("Usuario", who["usuario"]), ("Informe creado (UTC)", now())]))]
    text = "".join(f"<h2>{html.escape(title)}</h2>{content}" for title, content in body)
    page = (f'<!doctype html><html lang="es"><head><meta charset="utf-8"><title>Informe de Arcalion</title><style>{_STYLE}</style></head>'
            f'<body><h1>Informe de análisis digital</h1><p class="lema">Arcalion · Tus datos merecen volver</p>{text}'
            '<div class="firma"><div>Responsable</div><div>Fecha y sello de custodia</div></div></body></html>')
    return page.encode("utf-8", "backslashreplace").decode("utf-8")


_LIMITS = """<ul>
<li>El origen se abrió solo para lectura. Esto no impide que el sistema operativo escriba en una unidad conectada:
en un peritaje se debe usar un bloqueador físico de escritura.</li>
<li>Las fechas proceden del sistema de archivos y pueden haber sido alteradas. FAT guarda la hora local sin indicar la zona:
se interpretó con la zona de este equipo.</li>
<li>«Verificado» significa que la copia es idéntica a lo leído y que no se detectaron daños en su formato.</li>
<li>Los archivos hallados por contenido no conservan nombre, carpeta ni fechas.</li>
<li>Que un archivo no aparezca no demuestra que nunca existió.</li></ul>"""


def _close(folder: Path, custody: Custody, names: Iterable[str]) -> str:
    for name in names:
        custody.add("archivo", {"ruta": name, "sha256": file_hash(folder / name), "tipo": "documento del expediente"})
    custody.add("cierre", {})
    seal = custody.close()
    with open(system_path(folder / SEAL), "x", encoding="utf-8") as stream:
        stream.write(f"Sello de custodia (SHA-256)\n\n{seal}\n\nAnótalo o fírmalo fuera de este equipo. Al verificar el expediente "
                     "con Arcalion debe aparecer el mismo sello.\n")
    return seal


def close_recovery(outcome: SaveResult, found: Scan, case: dict, evidence: dict, trail: list[tuple[str, str, dict]]) -> str:
    """Documenta una recuperación en su carpeta. Devuelve el sello."""
    folder = outcome.destination
    custody = Custody(folder / CUSTODY)
    try:
        custody.add("apertura", {"caso": case, **operator()}, trail[0][0] if trail else None)
        for when, action, details in trail:
            custody.add(action, details, when)
        events = write_timeline(folder / TIMELINE, found.entries)
        write_inventory(folder / INVENTORY, found.entries)
        documents = [REPORT, TIMELINE, INVENTORY, REPORT_NAME]
        if found.hits:
            write_words(folder / WORDS, found.hits)
            documents.append(WORDS)
        rows = []
        for result in outcome.results:
            name = Path(result.target).relative_to(folder).as_posix() if result.target else ""
            if name:
                custody.add("archivo", {"ruta": name, "sha256": result.digest, "bytes": result.entry.size,
                                        "origen": result.entry.relative.as_posix(), "estado": result.status, "metodo": result.entry.method,
                                        "detalle": result.detail})
            rows.append((result.status, name or result.entry.relative.as_posix(), f"{result.entry.size:,}",
                         moment(result.entry.mtime), result.digest, result.detail))
        disguised = [(e.relative.as_posix(), e.actual.upper(), "Borrado" if e.deleted else "Disponible")
                     for e in found.entries if e.actual]
        erased = [e for e in found.entries if e.deleted]
        sections = [("Análisis", _pairs([
            ("Nivel de búsqueda", LEVELS[found.level]),
            ("Búsqueda completa", "Sí" if found.complete else "No: se canceló"),
            ("Sistemas reconocidos", ", ".join(found.systems) or "Ninguno"),
            ("Archivos encontrados", f"{len(found.entries):,}"), ("De ellos, borrados", f"{len(erased):,}"),
            ("Fechas en la línea de tiempo", f"{events:,}"),
            ("Datos ilegibles en la unidad", f"{found.bad_bytes:,} bytes")])),
            ("Archivos guardados", _pairs([(name, f"{count:,}") for name, count in
                                           ((VERIFIED, outcome[VERIFIED]), (DAMAGED, outcome[DAMAGED]), (FAILED, outcome[FAILED]),
                                            ("Cancelado", outcome["Cancelado"]))])
             + (f"<p>Se muestran {REPORT_ROWS:,} de {len(rows):,}. {REPORT_NAME} contiene todos.</p>" if len(rows) > REPORT_ROWS else "")
             + _table(("Estado", "Archivo", "Bytes", "Modificado (UTC)", "SHA-256", "Detalle"), rows[:REPORT_ROWS], "lista"))]
        used = {method: sum(entry.method == method for entry in found.entries) for method in METHODS}
        sections.insert(1, ("Métodos empleados", _table(("Método", "Archivos", "En qué consiste"), (
            (method, f"{count:,}", METHODS[method]) for method, count in used.items() if count))))
        if found.hits:
            tally: dict[str, int] = {}
            for hit in found.hits:
                tally[hit.word] = tally.get(hit.word, 0) + 1
            sections.append(("Palabras buscadas", _table(("Palabra", "Apariciones"), (
                (word, f"{count:,}") for word, count in tally.items())) + f"<p>{WORDS} contiene el lugar y el texto de cada una.</p>"))
        if disguised:
            sections.append(("Archivos cuya extensión no corresponde a su contenido",
                             _table(("Archivo", "Contenido real", "Situación"), disguised[:REPORT_ROWS])))
        if found.issues:
            sections.append(("Avisos", _table(("Ubicación", "Motivo"), found.issues)))
        sections.append(("Alcance y límites", _LIMITS))
        with open(system_path(folder / REPORT), "x", encoding="utf-8") as stream:
            stream.write(_report(case, evidence, sections))
        return _close(folder, custody, documents)
    finally:
        custody.stream.close()


def close_acquisition(result: Acquisition, case: dict, evidence: dict) -> str:
    """Documenta la imagen de una unidad en su carpeta. Devuelve el sello."""
    folder = result.image.parent
    custody = Custody(folder / CUSTODY)
    try:
        custody.add("apertura", {"caso": case, **operator()}, result.started)
        custody.add("adquisición", result.record(), result.finished)
        custody.add("archivo", {"ruta": result.image.name, "sha256": result.hashes["SHA-256"], "bytes": result.size})
        state = "Completa y verificada" if result.verified and not result.bad else \
            "Completa, con tramos ilegibles rellenados con ceros" if result.verified else "Incompleta: " + result.problem
        sections = [("Imagen", _pairs([
            ("Archivo", result.image.name), ("Estado", state), ("Inicio (UTC)", result.started), ("Fin (UTC)", result.finished),
            *((f"{name} de la imagen", value) for name, value in result.hashes.items()),
            *((f"{name} de lo leído en la unidad", value) for name, value in result.source_hashes.items()),
            ("Datos ilegibles", f"{result.bad_bytes:,} bytes")]))]
        if result.bad:
            sections.append(("Tramos ilegibles", _table(("Desde el byte", "Hasta el byte", "Bytes"), (
                (f"{a:,}", f"{b:,}", f"{b - a:,}") for a, b in result.bad[:REPORT_ROWS]))))
        sections.append(("Alcance y límites", _LIMITS))
        with open(system_path(folder / REPORT), "x", encoding="utf-8") as stream:
            stream.write(_report(case, evidence, sections))
        return _close(folder, custody, [REPORT, result.image.name + ".json"])
    finally:
        custody.stream.close()


__all__ = ["Check", "Custody", "FIELDS", "close_acquisition", "close_recovery", "verify"]
