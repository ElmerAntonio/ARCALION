"""Piezas compartidas por los lectores de sistemas de archivos."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from .formats import looks_right
from .source import Extents, Memory, Window, head

GOOD, FAIR, POOR = "Buena", "Regular", "Mala"
LOST = "Carpeta desconocida"


class NotThis(ValueError):
    """El contenido no corresponde a este sistema de archivos."""


class Cancelled(InterruptedError):
    pass


@dataclass
class Item:
    """Archivo encontrado en una unidad."""
    parts: tuple[str, ...]
    content: Extents | Memory
    deleted: bool
    quality: str = GOOD
    note: str = ""
    mtime: float | None = None
    times: dict[str, float | None] = field(default_factory=dict)    # otras fechas
    method: str = "Sistema de archivos"

    @property
    def size(self) -> int:
        return self.content.size


@dataclass
class Listing:
    items: list[Item] = field(default_factory=list)
    issues: list[tuple[str, str]] = field(default_factory=list)     # ubicación y motivo


class Clusters:
    """Mapa de espacio ocupado: un bit por bloque, el primero en el bit menor."""

    def __init__(self, bits: bytes, count: int):
        self.bits, self.count = bits, count

    def used(self, number: int) -> bool:
        return number >> 3 < len(self.bits) and bool(self.bits[number >> 3] >> (number & 7) & 1)

    def used_in(self, start: int, count: int) -> int:
        """Cuántos bloques de un tramo están ocupados."""
        end, total = start + count, 0
        while start < end and start & 7:
            total += self.used(start)
            start += 1
        while end > start and end & 7:
            end -= 1
            total += self.used(end)
        if start < end:
            total += int.from_bytes(self.bits[start >> 3:end >> 3], "little").bit_count()
        return total


def judge(item: Item, reused: int, blocks: int, sure: bool = True) -> None:
    """Estima la posibilidad de recuperar un archivo borrado."""
    if blocks and reused >= blocks:
        item.quality, item.note = POOR, "Otro archivo ocupó su espacio"
    elif reused:
        item.quality = POOR
        item.note = f"Otro archivo ocupó el {max(1, round(100 * reused / blocks))} % de su espacio"
    elif not sure:
        item.quality, item.note = FAIR, "Se supone que sus partes están seguidas"


def peek(item: Item) -> None:
    """Compara el inicio de un archivo borrado con lo que anuncia su extensión."""
    if item.quality == POOR or not item.size:
        return
    name = item.parts[-1]
    right = looks_right(name.rpartition(".")[2] if "." in name else "", head(item.content))
    if right is False:
        start = head(item.content)
        item.quality = POOR
        item.note = "Su contenido ya no está en el disco" if start.count(0) == len(start) \
            else "Su contenido no corresponde a su nombre"


def stamp(*values: int) -> float | None:
    try:
        return datetime(*values).timestamp()
    except (ValueError, OSError, OverflowError):
        return None


CREATED, ACCESSED, CHANGED, ERASED = "Creado", "Accedido", "Metadatos cambiados", "Borrado"


__all__ = ["ACCESSED", "CHANGED", "CREATED", "ERASED", "Cancelled", "Clusters", "Extents", "FAIR", "GOOD", "Item", "LOST", "Listing", "Memory", "NotThis",
           "POOR", "Window", "judge", "peek", "stamp"]
