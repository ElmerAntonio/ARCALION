"""Selección y filtros del catálogo, sin depender de la interfaz.

Los recuentos se guardan por carpeta para que la interfaz solo tenga que
dibujar lo que está a la vista, aunque haya cientos de miles de archivos.
"""
from __future__ import annotations

import unicodedata
from typing import Callable, Iterable, Sequence

from .core import Entry

ALL_KINDS = "Todos"
NAME, SIZE, STATE = "nombre", "tamaño", "estado"
RANKS = {"Buena": 0, "Regular": 1, "Mala": 2}


def fold(text: str) -> str:
    """Normaliza para buscar sin distinguir mayúsculas ni tildes."""
    if text.isascii():
        return text.lower()
    plain = unicodedata.normalize("NFKD", text)
    return "".join(c for c in plain if not unicodedata.combining(c)).casefold()


class Folder:
    """Carpeta del catálogo. Los recuentos incluyen todas sus subcarpetas."""
    __slots__ = ("name", "parent", "folders", "files", "visible", "visible_size", "chosen")

    def __init__(self, name: str, parent: Folder | None):
        self.name = name
        self.parent = parent
        self.folders: list[Folder] = []
        self.files: list[int] = []
        self.visible = 0        # archivos que cumplen el filtro
        self.visible_size = 0
        self.chosen = 0         # de esos, cuántos están seleccionados


class Selection:
    """Estado de la selección. Un elemento es una carpeta o el índice de un archivo."""

    def __init__(self, entries: Sequence[Entry] = (), selected: Callable[[Entry], bool] | None = None):
        self.entries = entries
        self.root = Folder("", None)
        self._folders = [self.root]     # cada carpeta aparece después de su madre
        self._folder_of: list[Folder] = []
        by_path: dict[tuple[str, ...], Folder] = {(): self.root}
        for index, entry in enumerate(entries):
            parts = entry.relative.parts[:-1]
            folder = by_path.get(parts)
            if folder is None:
                folder = self.root
                for depth in range(1, len(parts) + 1):
                    child = by_path.get(parts[:depth])
                    if child is None:
                        child = Folder(parts[depth - 1], folder)
                        folder.folders.append(child)
                        by_path[parts[:depth]] = child
                        self._folders.append(child)
                    folder = child
            folder.files.append(index)
            self._folder_of.append(folder)
        self._search = [fold(str(entry.relative)) for entry in entries]
        names = [fold(entry.relative.name) for entry in entries]
        for folder in self._folders:
            folder.folders.sort(key=lambda child: fold(child.name))
            folder.files.sort(key=names.__getitem__)
        self._selected = bytearray(selected(entry) for entry in entries) if selected else bytearray(b"\x01") * len(entries)
        self.query, self.kind, self.quality = "", ALL_KINDS, ""
        self.order, self.backwards = NAME, False
        self.set_filter("", ALL_KINDS)

    # Filtro

    @property
    def filtered(self) -> bool:
        return bool(self.query or self.quality) or self.kind != ALL_KINDS

    def set_filter(self, query: str, kind: str, quality: str = "") -> None:
        self.query, self.kind, self.quality = fold(query.strip()), kind, quality
        count = len(self.entries)
        if self.query:
            wanted = self.query
            self._visible = bytearray(wanted in text for text in self._search)
        else:
            self._visible = bytearray(b"\x01") * count
        if kind != ALL_KINDS:
            for index, entry in enumerate(self.entries):
                if entry.category != kind:
                    self._visible[index] = 0
        if quality:
            for index, entry in enumerate(self.entries):
                if entry.quality != quality:
                    self._visible[index] = 0
        self._recount()

    def _recount(self) -> None:
        visible, selected, entries = self._visible, self._selected, self.entries
        self.selected_count = self.selected_size = 0
        for folder in reversed(self._folders):
            shown = size = chosen = 0
            for index in folder.files:
                if selected[index]:
                    self.selected_count += 1
                    self.selected_size += entries[index].size
                if visible[index]:
                    shown += 1
                    size += entries[index].size
                    chosen += selected[index]
            for child in folder.folders:
                shown += child.visible
                size += child.visible_size
                chosen += child.chosen
            folder.visible, folder.visible_size, folder.chosen = shown, size, chosen

    # Consulta

    @property
    def visible_count(self) -> int:
        return self.root.visible

    @property
    def hidden_selected(self) -> int:
        """Archivos seleccionados que el filtro no muestra."""
        return self.selected_count - self.root.chosen

    def children(self, folder: Folder) -> list[Folder | int]:
        """Contenido visible de una carpeta: primero carpetas, después archivos."""
        folders = [child for child in folder.folders if child.visible]
        files = [index for index in folder.files if self._visible[index]]
        if self.order == SIZE:
            folders.sort(key=lambda child: child.visible_size, reverse=self.backwards)
            files.sort(key=lambda index: self.entries[index].size, reverse=self.backwards)
        elif self.order == STATE:
            files.sort(key=lambda index: RANKS.get(getattr(self.entries[index], "quality", ""), 0), reverse=self.backwards)
        elif self.backwards:
            folders.reverse()
            files.reverse()
        return folders + files

    def sort(self, order: str) -> None:
        """Ordena por una columna. Repetirla invierte el orden; por tamaño, primero lo mayor."""
        self.backwards = not self.backwards if order == self.order else order == SIZE
        self.order = order

    def state(self, item: Folder | int) -> bool | None:
        """Verdadero, falso o None si la carpeta está seleccionada en parte."""
        if isinstance(item, Folder):
            if not item.chosen:
                return False
            return True if item.chosen == item.visible else None
        return bool(self._selected[item])

    def chosen(self) -> list[Entry]:
        return [entry for entry, mark in zip(self.entries, self._selected) if mark]

    # Cambios: carpetas y «todos» afectan solo a lo que muestra el filtro.

    def toggle(self, item: Folder | int) -> None:
        if isinstance(item, Folder):
            self._set_folder(item, self.state(item) is not True)
            return
        value = not self._selected[item]
        self._selected[item] = value
        step = 1 if value else -1
        self.selected_count += step
        self.selected_size += step * self.entries[item].size
        if self._visible[item]:
            folder: Folder | None = self._folder_of[item]
            while folder is not None:
                folder.chosen += step
                folder = folder.parent

    def set_visible(self, value: bool) -> None:
        self._set_folder(self.root, value)

    def _set_folder(self, folder: Folder, value: bool) -> None:
        pending = [folder]
        while pending:
            current = pending.pop()
            for index in current.files:
                if self._visible[index]:
                    self._selected[index] = value
            pending.extend(current.folders)
        self._recount()

    def select_only(self, entries: Iterable[Entry]) -> None:
        wanted = {id(entry) for entry in entries}
        self._selected = bytearray(id(entry) in wanted for entry in self.entries)
        self._recount()
