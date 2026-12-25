"""Texto dentro de un disco: búsqueda de palabras y reconocimiento de archivos de texto."""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

MOST = 20_000           # apariciones que se guardan


@dataclass
class Hit:
    offset: int
    word: str
    encoding: str
    context: str
    file: str = ""      # vacío si está en espacio libre


class Words:
    """Palabras que se buscan sin distinguir mayúsculas ni tildes, en varias codificaciones."""

    def __init__(self, words: list[str]):
        self.words = [word for word in dict.fromkeys(" ".join(word.split()) for word in words) if len(word) > 1]
        self.found = 0
        self.patterns = []
        for encoding, name in (("utf-8", "UTF-8"), ("utf-16le", "UTF-16"), ("cp1252", "Windows-1252")):
            for word in self.words:
                if encoding == "cp1252" and word.isascii() and not any(len(self._forms(c)) > 2 for c in word):
                    continue
                letters = [sorted({form for c in self._forms(letter) if (form := self._encode(c, encoding))}) for letter in word]
                if all(letters):
                    self.patterns.append((word, name, encoding, re.compile(
                        b"".join(b"(?:" + b"|".join(map(re.escape, forms)) + b")" for forms in letters))))

    @staticmethod
    def _forms(letter: str) -> set[str]:
        """La letra en mayúscula, minúscula y con sus tildes habituales."""
        plain = unicodedata.normalize("NFD", letter)[0]
        family = {letter, plain} | {c for c in "áéíóúüàèìòùñç" if unicodedata.normalize("NFD", c)[0] == plain.lower()}
        return {case for c in family for case in (c.lower(), c.upper()) if len(case) == 1}

    @staticmethod
    def _encode(letter: str, encoding: str) -> bytes:
        try:
            return letter.encode(encoding)
        except UnicodeEncodeError:
            return b""

    def find(self, data: bytes, base: int, seen: int) -> list[Hit]:
        """Apariciones en un tramo. ``seen`` son los bytes iniciales ya revisados."""
        hits, places = [], set()
        for word, name, encoding, pattern in self.patterns:
            for match in pattern.finditer(data):
                if match.end() <= seen or (match.start(), word) in places:
                    continue
                if self.found >= MOST:
                    return hits
                places.add((match.start(), word))
                self.found += 1
                width = 2 if encoding == "utf-16le" else 1
                start = max(match.start() % width, match.start() - 40 * width)
                text = data[start:match.end() + 40 * width].decode(encoding, "replace")
                hits.append(Hit(base + match.start(), word, name, "".join(c if c.isprintable() else " " for c in text).strip()))
        return hits


def looks_like_text(data: bytes) -> bool:
    if len(data) < 32:
        return False
    try:
        text = data[:65000].decode("utf-8")
    except UnicodeDecodeError as exc:
        if exc.start < len(data[:65000]) - 4:
            text = data.decode("cp1252", "replace")
        else:
            text = data[:exc.start].decode("utf-8")
    common = sum(c.isalnum() or c in " \n\r\t.,;:-_/\"'()<>={}" for c in text)
    return common > 0.85 * len(text) and len(set(text)) > 8


def text_kind(data: bytes) -> str:
    start = data[:2048].lstrip(b"\xef\xbb\xbf \r\n\t").lower()
    if start.startswith((b"<!doctype html", b"<html")):
        return "html"
    if start.startswith(b"<?xml"):
        return "xml"
    if start.startswith((b"{", b"[")) and b'"' in start:
        return "json"
    lines = [line for line in data[:4096].splitlines()[:-1] if line][:12]
    for mark in (b",", b";", b"\t"):
        counts = {line.count(mark) for line in lines}
        if len(lines) > 2 and len(counts) == 1 and counts != {0} and data[:4096].count(mark + b" ") * 2 < data[:4096].count(mark):
            return "csv"
    return "txt"
