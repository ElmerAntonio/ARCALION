"""ext2, ext3 y ext4: discos de Linux.

Al borrar, ext4 vacía la ubicación del archivo. Suele quedar una copia reciente
en el diario del disco, y de ahí se recupera.
"""
from __future__ import annotations

import struct
from typing import Callable

from .common import ACCESSED, CHANGED, CREATED, ERASED, LOST, POOR, Clusters, Extents, Item, Listing, Memory, NotThis, Window, judge
from .formats import b16, b32, u16, u32
from .source import MB

ROOT, FILE, FOLDER = 2, 0x8000, 0x4000


class Ext:
    name = "ext4"

    def __init__(self, volume: Window):
        s = volume.read(1024, 1024)
        if not self._valid(s):
            # Hay copias al inicio de algunos grupos de bloques.
            for block in (1024, 2048, 4096):
                at = (block * 8 + (block == 1024)) * block
                s = volume.read(at, 1024)
                if self._valid(s) and 1024 << u32(s, 24) == block:
                    break
            else:
                raise NotThis
        self.volume = volume
        self.block = 1024 << u32(s, 24)
        self.count = u32(s, 4)
        self.first, self.per_group, self.inodes_per_group = u32(s, 20), u32(s, 32), u32(s, 40)
        self.inodes = u32(s, 0)
        self.inode_size = u16(s, 88) if u32(s, 76) else 128
        features, incompatible = u32(s, 92), u32(s, 96)
        self.name = "ext4" if incompatible & 0x40 else "ext3" if features & 4 else "ext2"
        wide = u16(s, 254) if incompatible & 0x80 else 32
        if incompatible & 0x80:
            self.count |= u32(s, 0x150) << 32
        self.size = self.count * self.block
        self.journal = u32(s, 224)
        groups = -(-(self.count - self.first) // self.per_group)
        limit = self.block * 8      # un bloque de mapa por grupo
        if groups <= 0 or not 0 < self.inodes_per_group <= limit or self.per_group > limit \
                or self.inode_size not in (128, 256, 512, 1024, 2048, 4096) or self.inode_size > self.block or wide not in (32, 64, 128):
            raise NotThis
        groups = min(groups, volume.size // (self.per_group * self.block) + 1)
        table_at = (self.first + 1) * self.block
        table = volume.read(table_at, groups * wide)
        if not any(table[:32]):     # tabla borrada: usa la copia del grupo 1
            table = volume.read(table_at + self.per_group * self.block, groups * wide)
        self.tables, self.bitmaps, self.empty = [], [], []
        for number in range(len(table) // wide):
            d = table[number * wide:(number + 1) * wide]
            high = wide >= 64
            self.bitmaps.append(u32(d, 0) | (u32(d, 32) << 32 if high else 0))
            self.tables.append(u32(d, 8) | (u32(d, 40) << 32 if high else 0))
            self.empty.append(u16(d, 18))

    @staticmethod
    def _valid(s: bytes) -> bool:
        return len(s) == 1024 and u16(s, 56) == 0xEF53 and u32(s, 24) <= 6 and u32(s, 32) > 0 and u32(s, 4) > 0

    def inode(self, number: int) -> bytes:
        group, index = divmod(number - 1, self.inodes_per_group)
        if not 0 <= group < len(self.tables):
            return b""
        return self.volume.read(self.tables[group] * self.block + index * self.inode_size, self.inode_size)

    @staticmethod
    def _size(i: bytes) -> int:
        return u32(i, 4) | u32(i, 108) << 32

    def occupied(self, offset: int) -> bool:
        return self.map.used(offset // self.block - self.first)

    def _times(self, i: bytes) -> dict[str, float]:
        times = {ACCESSED: float(u32(i, 8)), CHANGED: float(u32(i, 12))}
        if len(i) >= 148 and u16(i, 128) >= 20 and u32(i, 144):
            times[CREATED] = float(u32(i, 144))
        return times

    def _runs(self, i: bytes, old: dict[int, bytes] | None = None) -> list[tuple[int | None, int]]:
        """Tramos del archivo en bytes. ``old`` aporta bloques recuperados del diario."""
        size = self._size(i)
        blocks: list[tuple[int, int, int | None]] = []      # bloque lógico, cantidad, posición

        def load(number: int) -> bytes:
            return (old or {}).get(number) or self.volume.read(number * self.block, self.block)

        def tree(raw: bytes, depth: int) -> None:
            if len(raw) < 12 or u16(raw) != 0xF30A or depth > 5:
                return
            for at in range(12, min(12 + u16(raw, 2) * 12, len(raw) - 11), 12):
                if u16(raw, 6):
                    tree(load(u32(raw, at + 4) | u16(raw, at + 8) << 32), depth + 1)
                else:
                    length = u16(raw, at + 4)
                    start = u32(raw, at + 8) | u16(raw, at + 6) << 32
                    # Por encima de 32768 el tramo está reservado pero sin escribir.
                    blocks.append((u32(raw, at), length if length <= 32768 else length - 32768,
                                   start if length <= 32768 else None))

        if u32(i, 32) & 0x80000:
            tree(i[40:100], 0)
            blocks.sort(key=lambda run: run[0])
        else:
            needed, per = min(-(-size // self.block), self.count), self.block // 4

            def indirect(number: int, level: int, position: int) -> None:
                if position >= needed or not number:
                    return
                if not level:
                    blocks.append((position, 1, number))
                    return
                raw = load(number)
                for n, value in enumerate(struct.unpack(f"<{len(raw) // 4}I", raw)):
                    indirect(value, level - 1, position + n * per ** (level - 1))

            position = 0
            for n in range(12):
                indirect(u32(i, 40 + n * 4), 0, position)
                position += 1
            for level in (1, 2, 3):
                indirect(u32(i, 84 + level * 4), level, position)
                position += per ** level
        runs: list[tuple[int | None, int]] = []
        position = 0
        for logical, length, start in blocks:
            if start is not None and not 0 < start < self.count:
                continue
            if logical > position:
                runs.append((None, (logical - position) * self.block))
            at = None if start is None else start * self.block
            if runs and at is not None and runs[-1][0] is not None and sum(runs[-1]) == at:
                runs[-1] = (runs[-1][0], runs[-1][1] + length * self.block)
            else:
                runs.append((at, length * self.block))
            position = logical + length
        if position * self.block < size:
            runs.append((None, size - position * self.block))
        return runs

    def _content(self, i: bytes, old=None) -> Extents | Memory:
        size = self._size(i)
        if u32(i, 32) & 0x10000000 and size <= 60:
            return Memory(i[40:40 + size])
        return Extents(self.volume, self._runs(i, old), size)

    def _folder(self, i: bytes) -> bytes:
        content = self._content(i)
        if isinstance(content, Extents):
            content.size = min(content.size, 64 * MB)
        return b"".join(content.chunks())

    def _names(self, raw: bytes) -> list[tuple[int, str]]:
        """Entradas de una carpeta, incluidas las borradas que siguen en los huecos."""
        names, size = [], self.block
        for base in range(0, len(raw), size):
            at, end = base, min(base + size, len(raw))
            while at + 8 <= end:
                number, length, n, kind = struct.unpack_from("<IHBB", raw, at)
                if length < 8 or length % 4 or at + length > end:
                    break
                if number and n and kind <= 7:
                    names.append((number, raw[at + 8:at + 8 + n].decode("utf-8", "replace")))
                at += length
        return names

    def scan(self, tick: Callable[[int], None]) -> Listing:
        listing = Listing()
        bits = bytearray()
        width = self.per_group // 8
        for position in self.bitmaps:
            bits += self.volume.read(position * self.block, width).ljust(width, b"\0")
        self.map = Clusters(bytes(bits), self.count)
        present: set[int] = set()
        self._folders: dict[int, tuple[str, ...]] = {ROOT: ()}
        pending = [ROOT]
        while pending:
            folder = pending.pop()
            i = self.inode(folder)
            if len(i) < 128 or u16(i) & 0xF000 != FOLDER:
                if folder == ROOT:
                    listing.issues.append(("/", "La carpeta principal está dañada"))
                continue
            present.add(folder)
            for number, name in self._names(self._folder(i)):
                if name in (".", "..") or number in self._folders or folder == ROOT and name == "lost+found":
                    continue
                child = self.inode(number)
                if len(child) < 128 or not u16(child, 26):
                    continue
                if u16(child) & 0xF000 == FOLDER:
                    self._folders[number] = self._folders[folder] + (name,)
                    pending.append(number)
                elif u16(child) & 0xF000 == FILE:
                    present.add(number)
                    listing.items.append(Item(self._folders[folder] + (name,), self._content(child), False,
                                              mtime=float(u32(child, 16)), times=self._times(child)))
            tick(len(listing.items))
        self._deleted(listing, present)
        tick(len(listing.items))
        return listing

    def _logged(self) -> dict[int, list[bytes]]:
        """Versiones antiguas de cada bloque guardadas en el diario, de la más nueva a la más vieja."""
        i = self.inode(self.journal) if self.journal else b""
        if len(i) < 128:
            return {}
        content = self._content(i)
        if content.size > 2048 * 1024 * 1024:
            return {}
        blocks = [start + at for start, length in content.runs if start is not None and start + length <= self.volume.size
                  for at in range(0, length, self.block)]
        if not blocks:
            return {}
        top = self.volume.read(blocks[0], 1024)
        if b32(top) != 0xC03B3998:
            return {}
        flags = b32(top, 40) if b32(top, 4) == 4 else 0
        third, wide = bool(flags & 0x10), bool(flags & 2)
        width = 16 if third else 8 + 4 * wide + 2 * bool(flags & 8)
        versions: dict[int, list[tuple[int, int, bool]]] = {}
        for index in range(1, len(blocks)):
            raw = self.volume.read(blocks[index], 12)
            if len(raw) < 12 or b32(raw) != 0xC03B3998 or b32(raw, 4) != 1:
                continue
            raw = self.volume.read(blocks[index], self.block)
            sequence, at, target = b32(raw, 8), 12, index
            while at + width <= len(raw):
                number = b32(raw, at)
                mark = b32(raw, at + 4) if third else b16(raw, at + 6)
                if wide:
                    number |= b32(raw, at + 8) << 32
                at += width + (0 if mark & 2 else 16)
                target = target + 1 if target + 1 < len(blocks) else 1
                if number < self.count:
                    versions.setdefault(number, []).append((sequence, blocks[target], bool(mark & 1)))
                if mark & 8:
                    break
        result = {}
        for number, found in versions.items():
            result[number] = []
            for _, at, escaped in sorted(found, reverse=True)[:64]:
                raw = self.volume.read(at, self.block)
                result[number].append(b"\xc0\x3b\x39\x98" + raw[4:] if escaped else raw)
        return result

    def _deleted(self, listing: Listing, present: set[int]) -> None:
        logged = self._logged()
        latest = {number: versions[0] for number, versions in logged.items()}
        owners: dict[int, int] = {}     # bloque de carpeta -> su inodo
        per_block = self.block // self.inode_size
        span = -(-self.inodes_per_group // per_block)
        old: dict[int, list[bytes]] = {}
        for group, start in enumerate(self.tables):
            for number in range(start, start + span):
                for raw in logged.get(number, ()):
                    first = group * self.inodes_per_group + (number - start) * per_block + 1
                    for n in range(per_block):
                        i = raw[n * self.inode_size:(n + 1) * self.inode_size]
                        if u16(i) & 0xF000 in (FILE, FOLDER) and u16(i, 26) and not u32(i, 20) and self._size(i):
                            versions = old.setdefault(first + n, [])
                            if i not in versions:
                                versions.append(i)
        # Los inodos de ext2 conservan su ubicación aunque estén borrados.
        for group, start in enumerate(self.tables):
            table = self.volume.read(start * self.block, self.inodes_per_group * self.inode_size)
            for n in range(len(table) // self.inode_size):
                at = n * self.inode_size
                if u32(table, at + 20) and u16(table, at) & 0xF000 in (FILE, FOLDER):
                    i = table[at:at + self.inode_size]
                    if self._size(i) and any(i[40:100]):
                        old.setdefault(group * self.inodes_per_group + n + 1, []).append(i)

        def claim(number: int, i: bytes) -> list[int]:
            blocks, left = [], 64 * MB // self.block
            for start, length in self._runs(i, latest):
                if start is not None and left > 0:
                    first, count = start // self.block, min(length // self.block, left)
                    blocks += range(first, first + count)
                    left -= count
            for block in blocks:
                owners.setdefault(block, number)
            return blocks

        parents: dict[int, tuple[int, str]] = {}
        blocks: set[int] = set()
        for number in self._folders:
            i = self.inode(number)
            if len(i) >= 128:
                blocks.update(claim(number, i))
        for number, versions in old.items():
            for i in versions:
                if u16(i) & 0xF000 == FOLDER and self._size(i) < 64 * 1024 * 1024:
                    blocks.update(claim(number, i))
        for block in blocks:
            current = self.volume.read(block * self.block, self.block)
            for raw in [*logged.get(block, ()), current, *self._gaps(current)]:
                for number, name in self._names(raw):
                    if name not in (".", ".."):
                        parents.setdefault(number, (owners[block], name))

        def path(number: int) -> tuple[str, ...]:
            trail, seen = [], set()
            while number not in self._folders:
                if number not in parents or number in seen:
                    return (LOST, *reversed(trail))
                seen.add(number)
                number, name = parents[number]
                trail.append(name)
            return self._folders[number] + tuple(reversed(trail))

        for number, versions in old.items():
            if number in present or number < 11:
                continue
            files = [i for i in versions if u16(i) & 0xF000 == FILE]
            files.sort(key=lambda i: self._size(i) > 0 and any(i[52:64]), reverse=True)
            if not files:
                continue
            i = files[0]
            content = self._content(i, latest)
            parts = path(number)
            if number not in parents:
                parts = (LOST, f"archivo {number}")
            item = Item(parts, content, True, mtime=float(u32(i, 16)), times=self._times(i))
            now = self.inode(number)
            if len(now) >= 128 and u32(now, 20):
                item.times[ERASED] = float(u32(now, 20))
            if isinstance(content, Extents):
                runs = [(start // self.block - self.first, length // self.block)
                        for start, length in content.runs if start is not None]
                if not runs:
                    item.quality, item.note = POOR, "Se perdió su ubicación en el disco"
                else:
                    judge(item, sum(self.map.used_in(*run) for run in runs), sum(n for _, n in runs))
            listing.items.append(item)
        if self.name != "ext2" and not logged:
            listing.issues.append(("Archivos borrados", "El diario del disco está vacío o dañado"))

    def _gaps(self, raw: bytes) -> list[bytes]:
        """Entradas borradas que quedaron en el espacio sobrante de otras."""
        gaps, at = [], 0
        while at + 8 <= len(raw):
            _, length, n, _ = struct.unpack_from("<IHBB", raw, at)
            if length < 8 or length % 4 or at + length > len(raw):
                break
            real = 8 + n + 3 & ~3
            if length - real >= 12:
                inner = at + real
                while inner + 12 <= at + length:
                    number, size, m, kind = struct.unpack_from("<IHBB", raw, inner)
                    if number and m and kind in (1, 2) and size >= 8 + m and number <= self.inodes:
                        gaps.append(raw[inner:inner + 4] + struct.pack("<H", 8 + m + 3 & ~3) + raw[inner + 6:inner + (8 + m + 3 & ~3)])
                        inner += 8 + m + 3 & ~3
                    else:
                        inner += 4
            at += length
        return gaps

    def orphan(self, offset: int, block: bytes) -> None:
        return None
