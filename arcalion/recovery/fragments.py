"""Reúne archivos partidos en fragmentos, también si están en desorden.

Combina tres ideas publicadas: validar el contenido a medida que se une
(Garfinkel, 2007), elegir cada unión por su continuidad y resolver varios
archivos a la vez (Pal y Memon, 2009), y localizar el corte de un JPEG con sus
códigos Huffman (van den Bos y van der Meer, 2021).
"""
from __future__ import annotations

import heapq
import time
from dataclasses import dataclass
from typing import Callable, Iterable, Iterator

from .formats import matcher
from .source import MB, Reader
from .validators import Validator, validator_for

REACH = 16 * MB         # distancia a la que se buscan fragmentos, en ambos sentidos
MOST = 24               # fragmentos como máximo
AHEAD = 4               # bloques que deben encajar para confiar en una unión
SHORTLIST = 48          # candidatos que pasan la criba de un bloque
PATHS = 400             # caminos en espera; cada uno ocupa unos 50 KB
BRANCHES = 6            # continuaciones que se exploran en cada corte


@dataclass
class Assembly:
    runs: list[tuple[int, int]]
    size: int
    checked: bool           # el formato tiene sumas de control que lo confirman


class _Stop(Exception):
    pass


class _Area:
    """Zona del disco cargada en memoria y sus bloques disponibles."""

    def __init__(self, source: Reader, offset: int, block: int, free: Callable[[int], bool]):
        self.block = block
        self.low = max(offset % block, offset - REACH // block * block)
        self.data = source.read(self.low, 2 * REACH + block)
        self.free = [at for at in range(self.low, self.low + len(self.data), block) if at != offset and free(at)
                     and self._useful(self.piece(at))]

    def piece(self, at: int) -> bytes:
        return self.data[at - self.low:at - self.low + self.block]

    @staticmethod
    def _useful(data: bytes) -> bool:
        return any(data) and not matcher(data[:32])

    def fits(self, state: Validator, at: int) -> bool:
        """Añade un bloque. Uno casi vacío solo puede ser el último."""
        data = self.piece(at)
        return bool(data) and state.feed(data) and (state.finished or len(set(data)) > 40)


def assemble(source: Reader, offset: int, kind: type[Validator], block: int, free: Callable[[int], bool],
             seconds: float = 20, stopped: Callable[[], bool] = lambda: False) -> Assembly | None:
    """Reconstruye el archivo que empieza en ``offset``, o devuelve None.

    ``free`` indica si un bloque puede pertenecer a un archivo perdido. Explora
    primero la explicación más simple: menos fragmentos y uniones más suaves.
    """
    area = _Area(source, offset, block, free)
    deadline = time.monotonic() + seconds

    def check() -> None:
        if time.monotonic() > deadline or stopped():
            raise _Stop

    # Cada camino: costo, desempate, tramos cerrados, bloque donde sigue y estado.
    paths: list[tuple[float, int, list[tuple[int, int]], int, Validator]] = [(0, 0, [], offset, kind())]
    number = 0
    try:
        while paths:
            cost, _, runs, start, state = heapq.heappop(paths)
            taken = {n for a, length in runs for n in range(a, a + length, block)}
            at, history = start, []
            while True:
                check()
                history = [*history[1 - kind.memory:], (at, state.copy())]
                if at in taken or not area.fits(state, at):
                    break
                at += block
                if state.finished:
                    return _result([*runs, (start, at - start)], state, kind)
            if len(runs) + 2 > MOST:
                continue
            # El corte suele estar en el bloque donde se nota el error. Solo se
            # retrocede si ahí no hay ninguna continuación convincente.
            for cut, before in reversed(history):
                if cut == start and runs or cut == offset:
                    continue
                head = [*runs, (start, cut - start)] if cut > start else runs
                options, sure = [], False
                for rank, (good, grade, late, place, trial) in enumerate(
                        sorted(_options(area, before, cut, head, check), key=lambda option: option[:4])[:BRANCHES]):
                    if trial:
                        return _result([*head, place], trial, kind)
                    sure = sure or good == -AHEAD and grade < 2
                    options.append((cost + 1 + 0.5 * grade + 0.15 * rank + 0.4 * (AHEAD + good), place[0]))
                for price, place in options:
                    number += 1
                    heapq.heappush(paths, (price, number, head, place, before.copy()))
                if len(paths) > PATHS:
                    paths = heapq.nsmallest(PATHS // 2, paths)      # una lista ordenada sirve de montículo
                if sure:
                    break
    except _Stop:
        pass
    return None


def _options(area: _Area, before: Validator, cut: int, head: list[tuple[int, int]], check) -> Iterator[tuple]:
    """Continuaciones posibles: bloques que encajan, suavidad, si es un punto intermedio, lugar y estado final."""
    block = area.block
    taken = {n for a, length in head for n in range(a, a + length, block)}
    usual = before.rough / before.rows if before.rows else 0
    fitting, first = set(), []
    for candidate in sorted(area.free, key=lambda c: (c < cut, abs(c - cut))):
        if candidate == cut or candidate in taken:
            continue
        check()
        trial = before.copy()
        trial.begin()
        if not area.fits(trial, candidate):
            continue
        # Un bloque que solo continúa a otro candidato rara vez es el inicio de un fragmento.
        late = candidate - block in fitting
        fitting.add(candidate)
        rough = trial.rough / trial.rows if trial.rows else 0
        first.append((late, max(rough, usual), len(first), candidate, trial))
    # Probar varios bloques cuesta más: solo se hace con los mejores de la criba.
    for late, _, order, candidate, trial in sorted(first, key=lambda item: item[:3])[:SHORTLIST]:
        check()
        good, place = 1, candidate + block
        while not trial.finished and good < AHEAD and place not in taken and area.fits(trial, place):
            good += 1
            place += block
        grade = _grade(trial, usual)
        if trial.finished:
            if grade < 3:
                yield -AHEAD - 1, grade, order, (candidate, place - candidate), trial
            continue
        yield -good, grade + late, order, (candidate, block), None


def _grade(trial: Validator, usual: float) -> int:
    """Calidad de una unión: 0 si es tan suave como el resto de la imagen, 3 si salta.

    Un fragmento ajeno desplaza las columnas o cambia el brillo de golpe.
    """
    if not trial.rows:
        return 0
    ratio = (trial.rough / trial.rows + 1) / (usual + 1)
    return 0 if ratio < 1.5 else 1 if ratio < 2.2 else 2 if ratio < 4 else 3


def _result(runs: list[tuple[int, int]], state: Validator, kind: type[Validator]) -> Assembly:
    size, trimmed = state.size, []
    for start, length in runs:
        if size <= 0:
            break
        if trimmed and sum(trimmed[-1]) == start:
            trimmed[-1] = (trimmed[-1][0], trimmed[-1][1] + min(length, size))
        else:
            trimmed.append((start, min(length, size)))
        size -= length
    return Assembly(trimmed, state.size, kind.checked)


def assemble_all(source: Reader, heads: Iterable[tuple[int, str, int]], free: Callable[[int], bool],
                 budget: float = 300, stopped: Callable[[], bool] = lambda: False,
                 progress: Callable[[float], None] = lambda _: None) -> dict[int, Assembly]:
    """Resuelve varios archivos. ``heads`` da la posición, el tipo y el tamaño de bloque.

    Empieza por los fáciles: sus bloques dejan de competir por los demás. Los
    formatos con suma de control van primero, porque no admiten confusión.
    """
    waiting = [(offset, kind, block) for offset, extension, block in heads if (kind := validator_for(extension))]
    waiting.sort(key=lambda item: not item[1].checked)
    total, used, found = len(waiting), set(), {}
    deadline = time.monotonic() + budget
    for seconds in (1.5, 6, 25):
        again = []
        for offset, kind, block in waiting:
            left = deadline - time.monotonic()
            if left <= 0 or stopped():
                return found
            result = assemble(source, offset, kind, block, lambda at: at not in used and free(at), min(seconds, left), stopped)
            if result:
                found[offset] = result
                used.update(n for start, length in result.runs for n in range(start, start + length, block))
            else:
                again.append((offset, kind, block))
            progress(len(found) / total)
        waiting = again
    return found
