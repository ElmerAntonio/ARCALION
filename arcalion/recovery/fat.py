"""FAT12, FAT16 y FAT32: memorias USB, tarjetas de cámaras y teléfonos."""
from __future__ import annotations

import sys
from array import array
from typing import Callable

from .common import ACCESSED, CREATED, FAIR, Extents, Item, Listing, NotThis, Window, judge, stamp
from .formats import looks_right, u16, u32


def _date(day: int, when: int) -> float | None:
    return stamp(1980 + (day >> 9), day >> 5 & 15, day & 31, when >> 11, when >> 5 & 63, min(59, (when & 31) * 2))


class Fat:
    name = "FAT"

    def __init__(self, volume: Window):
        for sector in (0, 6):       # FAT32 guarda una copia en el sector 6
            try:
                self._boot(volume, volume.read(sector * 512, 512))
                break
            except NotThis:
                if sector:
                    raise
        self.volume = volume

    def _boot(self, volume: Window, b: bytes) -> None:
        if len(b) < 512 or b[510:512] != b"\x55\xaa" or b[0] not in (0xEB, 0xE9) or b[3:11] in (b"NTFS    ", b"EXFAT   "):
            raise NotThis
        self.sector, spc, reserved, copies = u16(b, 11), b[13], u16(b, 14), b[16]
        self.entries = u16(b, 17)
        total = u16(b, 19) or u32(b, 32)
        length = u16(b, 22) or u32(b, 36)
        if self.sector not in (512, 1024, 2048, 4096) or not spc or spc & spc - 1 or not reserved \
                or copies not in (1, 2) or not length or not total:
            raise NotThis
        self.cluster = self.sector * spc
        self.table_at = reserved * self.sector
        self.table_size, self.copies = length * self.sector, copies
        self.root_at = self.table_at + copies * self.table_size
        self.data_at = self.root_at + -(-self.entries * 32 // self.sector) * self.sector
        self.count = (total * self.sector - self.data_at) // self.cluster
        self.bits = 12 if self.count < 4085 else 16 if self.count < 65525 else 32
        if not u16(b, 22):
            self.bits = 32
        # Un arranque dañado puede declarar más espacio del que hay.
        self.count = min(self.count, (volume.size - self.data_at) // self.cluster, length * self.sector * 8 // self.bits)
        if self.count < 1:
            raise NotThis
        self.name = f"FAT{self.bits}"
        self.size = total * self.sector
        self.root = u32(b, 44) if self.bits == 32 else 0

    def _load(self) -> None:
        needed = min(self.table_size, -(-(self.count + 2) * self.bits // 8))
        data = self.volume.read(self.table_at, needed)
        if self.copies == 2 and self.volume.unreadable(self.table_at, needed):
            second = self.volume.read(self.table_at + self.table_size, needed)
            if not self.volume.unreadable(self.table_at + self.table_size, needed):
                data = second
        if self.bits == 12:
            data += b"\0\0"
            self.table = array("H", (u16(data, n * 3 // 2) >> (4 if n & 1 else 0) & 0xFFF
                                     for n in range(min(self.count + 2, (len(data) - 2) * 2 // 3))))
        else:
            width = self.bits // 8
            self.table = array("H" if width == 2 else "I", data[:len(data) // width * width])
            if sys.byteorder == "big":
                self.table.byteswap()
        self.end = {12: 0xFF8, 16: 0xFFF8, 32: 0x0FFFFFF8}[self.bits]

    def next(self, cluster: int) -> int:
        return self.table[cluster] & 0x0FFFFFFF if 2 <= cluster < len(self.table) else 0

    def used(self, cluster: int) -> bool:
        return self.next(cluster) != 0

    def occupied(self, offset: int) -> bool:
        return self.used((offset - self.data_at) // self.cluster + 2)

    def at(self, cluster: int) -> int:
        return self.data_at + (cluster - 2) * self.cluster

    def valid(self, cluster: int) -> bool:
        return 2 <= cluster < self.count + 2

    def _runs(self, clusters: list[int]) -> list[tuple[int | None, int]]:
        runs: list[tuple[int | None, int]] = []
        for cluster in clusters:
            start = self.at(cluster)
            if runs and runs[-1][0] + runs[-1][1] == start:
                runs[-1] = (runs[-1][0], runs[-1][1] + self.cluster)
            else:
                runs.append((start, self.cluster))
        return runs

    def chain(self, first: int, limit: int) -> list[int]:
        clusters, seen = [], set()
        while self.valid(first) and first not in seen and len(clusters) < limit:
            seen.add(first)
            clusters.append(first)
            following = self.next(first)
            if following >= self.end:
                break
            first = following
        return clusters

    def scan(self, tick: Callable[[int], None]) -> Listing:
        self._load()
        self.listing, self.seen, self.tick = Listing(), set(), tick
        if self.bits == 32:
            raw = self._folder_data(self.root, False)
            self.seen.add(self.root)
        else:
            raw = self.volume.read(self.root_at, self.entries * 32)
        self._walk([(raw, (), False)])
        return self.listing

    def _folder_data(self, first: int, deleted: bool) -> bytes:
        if not deleted:
            return b"".join(self.volume.read(self.at(c), self.cluster) for c in self.chain(first, 65536))
        data = b""
        # La cadena de una carpeta borrada ya no existe: se siguen los bloques
        # contiguos mientras parezcan parte de ella.
        for cluster in range(first, min(first + 512, self.count + 2)):
            block = self.volume.read(self.at(cluster), self.cluster)
            if cluster > first and (block[:2] == b". " or not self._plausible(block)):
                break
            data += block
            if not block[-32]:
                break
        return data

    @staticmethod
    def _plausible(block: bytes) -> bool:
        for at in range(0, min(len(block), 512), 32):
            entry = block[at:at + 32]
            if not entry[0]:
                return at > 0
            if entry[11] & 0xC0 or entry[11] != 15 and any(c < 32 for c in entry[1:11]):
                return False
        return True

    def _walk(self, pending: list[tuple[bytes, tuple[str, ...], bool]]) -> None:
        while pending:
            raw, parts, lost = pending.pop()
            long: list[bytes] = []
            for at in range(0, len(raw) - 31, 32):
                entry = raw[at:at + 32]
                if not entry[0]:
                    break
                if entry[11] & 0x3F == 15:
                    if long and entry[13] != long[-1][13]:
                        long = []
                    long.append(entry)
                    continue
                name, long = self._name(entry, long), []
                if entry[11] & 0xC8 or name in (".", "..") or entry[:2] in (b". ", b".."):
                    continue
                deleted = lost or entry[0] == 0xE5
                first, size = u16(entry, 26), u32(entry, 28)
                if self.bits == 32:
                    first |= u16(entry, 20) << 16
                if any(c < 32 for c in entry[1:11]):
                    continue
                if entry[11] & 0x10:
                    if deleted:
                        first = self._deleted_folder(first)
                    if self.valid(first) and first not in self.seen:
                        self.seen.add(first)
                        pending.append((self._folder_data(first, deleted), parts + (name,), deleted))
                elif size:
                    self._file(entry, name, parts, first, size, deleted)
            self.tick(len(self.listing.items))

    def _deleted_folder(self, first: int) -> int:
        """Windows borra parte de la posición en FAT32. Se prueban las posibles."""
        for candidate in self._positions(first):
            if self.valid(candidate) and not self.used(candidate):
                start = self.volume.read(self.at(candidate), 64)
                if start[:11] == b".          " and start[32:43] == b"..         " and start[11] & 0x10 \
                        and u16(start, 26) == candidate & 0xFFFF:
                    return candidate
        return 0

    def _positions(self, first: int) -> range:
        if self.bits < 32 or first >> 16:
            return range(first, first + 1)
        return range(first, self.count + 2, 65536)

    def _file(self, entry: bytes, name: str, parts: tuple[str, ...], first: int, size: int, deleted: bool) -> None:
        blocks = -(-size // self.cluster)
        mtime = _date(u16(entry, 24), u16(entry, 22))
        times = {CREATED: _date(u16(entry, 16), u16(entry, 14)), ACCESSED: _date(u16(entry, 18), 0)}
        if not deleted:
            clusters = self.chain(first, blocks)
            item = Item(parts + (name,), Extents(self.volume, self._runs(clusters), size), False, mtime=mtime, times=times)
            if len(clusters) < blocks:
                item.quality, item.note = FAIR, "Falta parte de su ubicación en el disco"
            self.listing.items.append(item)
            return
        doubt = False
        if self.bits == 32 and not first >> 16 and self.count > 65536:
            extension = name.rpartition(".")[2]
            options = [c for c in self._positions(first) if self.valid(c) and not self.used(c)]
            matches = [c for c in options[:4096] if looks_right(extension, self.volume.read(self.at(c), 64))]
            doubt = len(matches) != 1 and len(options) > 1
            first = (matches or options or [first])[0]
        if not self.valid(first) or size > self.count * self.cluster:
            return
        clusters, reused, cluster = [], 0, first
        if self.used(first):
            clusters = list(range(first, min(first + blocks, self.count + 2)))
            reused = sum(map(self.used, clusters))
        else:
            # Al borrar, los bloques quedan libres. Los que siguen ocupados
            # pertenecían a otro archivo, así que se saltan.
            while len(clusters) < blocks and self.valid(cluster) and cluster - first < blocks + 65536:
                if not self.used(cluster):
                    clusters.append(cluster)
                cluster += 1
        jumped = bool(clusters) and (clusters[-1] - first >= blocks or len(clusters) < blocks)
        item = Item(parts + (name,), Extents(self.volume, self._runs(clusters), size), True, mtime=mtime, times=times)
        judge(item, reused, blocks, not jumped and not doubt)
        self.listing.items.append(item)

    @staticmethod
    def _name(entry: bytes, long: list[bytes]) -> str:
        if long:
            raw = b"".join(e[1:11] + e[14:26] + e[28:32] for e in reversed(long))
            text = raw.decode("utf-16le", "replace").split("\0")[0].rstrip("\uffff")
            if text:
                return text
        base = (b"_" if entry[0] == 0xE5 else b"\xe5" if entry[0] == 5 else entry[:1]) + entry[1:8]
        text = base.decode("cp850").rstrip()
        extension = entry[8:11].decode("cp850").rstrip()
        text = text.lower() if entry[12] & 8 else text
        extension = extension.lower() if entry[12] & 16 else extension
        return f"{text}.{extension}" if extension else text

    # Carpetas que quedaron sueltas tras un formateo rápido

    def orphan(self, offset: int, block: bytes) -> int | None:
        """Número de bloque si esa posición contiene una carpeta."""
        if block[:11] != b".          " or block[32:43] != b"..         " or not block[11] & 0x10:
            return None
        cluster = u16(block, 26) | (u16(block, 20) << 16 if self.bits == 32 else 0)
        return cluster if self.at(cluster) == offset else None

    def scan_orphans(self, clusters: list[int], tick: Callable[[int], None]) -> Listing:
        self.listing, self.tick = Listing(), tick
        inner = set()
        for cluster in clusters:
            raw = self._folder_data(cluster, True)
            for at in range(64, len(raw) - 31, 32):
                if raw[at + 11] & 0x3F == 0x10:
                    inner.add(u16(raw, at + 26) | (u16(raw, at + 20) << 16 if self.bits == 32 else 0))
        number = 0
        for cluster in sorted(clusters, key=lambda c: (c in inner, c)):     # primero las carpetas madre
            if cluster not in self.seen and not self.used(cluster):
                self.seen.add(cluster)
                number += 1
                self._walk([(self._folder_data(cluster, True), (f"Carpeta encontrada {number}",), True)])
        return self.listing
