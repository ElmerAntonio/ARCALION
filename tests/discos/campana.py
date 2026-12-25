"""Campaña de simulación: discos reales al azar, con la respuesta correcta conocida.

Crea sistemas de archivos con sus herramientas, los llena, los fragmenta, borra,
sobrescribe, formatea o daña, y compara lo que recupera Arcalion con los
originales. Opcionalmente compara con PhotoRec y The Sleuth Kit.

Solo Linux, con permisos de administrador. Uso:
    python3 campana.py CARPETA_CON_ARCHIVOS CANTIDAD [--comparar]
"""
import hashlib
import json
import random
import shutil
import subprocess
import sys
import tempfile
import time
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from arcalion.recovery.scan import scan  # noqa: E402
from arcalion.recovery.source import Source  # noqa: E402

SYSTEMS = ("fat32", "exfat", "ntfs", "ext4")
CASES = ("borrado", "fragmentado", "sobrescrito", "formateado", "dañado")


def run(*command, check=True):
    return subprocess.run(command, check=check, capture_output=True)


def make(system, image):
    commands = {"fat32": ["mkfs.vfat", "-F", "32", "-s", "8"], "exfat": ["mkfs.exfat"], "ntfs": ["mkfs.ntfs", "-F", "-Q"],
                "ext4": ["mkfs.ext4", "-F", "-q", "-b", "4096"]}
    run(*commands[system], str(image))


class Mounted:
    def __init__(self, system, image, folder):
        self.system, self.image, self.folder, self.loop = system, image, folder, None

    def __enter__(self):
        if self.system in ("exfat", "fat32"):
            self.loop = run("losetup", "-f", "--show", str(self.image)).stdout.decode().strip()
        if self.system == "ntfs":
            run("ntfs-3g", str(self.image), str(self.folder))
        elif self.system == "exfat":
            run("mount.exfat-fuse", self.loop, str(self.folder))
        else:
            run("mount", "-o", "loop", str(self.image), str(self.folder))
        return self.folder

    def __exit__(self, *_):
        run("sync")
        for _ in range(20):
            if not run("umount", str(self.folder), check=False).returncode:
                break
            time.sleep(0.3)
        if self.loop:
            time.sleep(0.3)
            run("losetup", "-d", self.loop, check=False)


class Mtools:
    """FAT32 sin montarlo: algunos equipos no traen ese controlador."""

    def __init__(self, image):
        self.image = str(image)

    def write(self, name, data, scratch):
        scratch.write_bytes(data)
        run("mcopy", "-D", "o", "-i", self.image, str(scratch), f"::{name}", check=False)

    def delete(self, name):
        run("mdel", "-i", self.image, f"::{name}")


def scenario(seed, system, case, pool, work):
    """Devuelve la imagen y las huellas de los archivos que se perdieron."""
    chance = random.Random(seed)
    image, folder = work / "disco.img", work / "montaje"
    folder.mkdir(exist_ok=True)
    with image.open("wb") as stream:
        stream.truncate(280 << 20 if system == "fat32" else 48 << 20)
    make(system, image)
    names = chance.sample(sorted(pool), 14)
    files = {f"archivo {n:02} {name}": pool[name] for n, name in enumerate(names)}
    lost = set(chance.sample(sorted(files), 9))
    if system == "fat32":
        disk, scratch = Mtools(image), work / "temporal"
        if case == "fragmentado":       # huecos de distintos tamaños que obligan a partir
            for n in range(60):
                disk.write(f"h{n}", chance.randbytes(chance.randint(1, 12) * 4096), scratch)
            for n in range(0, 60, 2):
                disk.delete(f"h{n}")
        for name, data in files.items():
            disk.write(name, data, scratch)
        if case != "formateado":
            for name in lost:
                disk.delete(name)
        if case == "sobrescrito":
            for n in range(3):
                disk.write(f"nuevo {n}", chance.randbytes(chance.randint(50, 400) * 1000), scratch)
    else:
        with Mounted(system, image, folder) as root:
            if case == "fragmentado":   # varios archivos creciendo a la vez, como en el uso real
                opened = {name: (root / name).open("wb") for name in files}
                done = dict.fromkeys(files, 0)
                while opened:
                    name = chance.choice(sorted(opened))
                    size = chance.randint(4, 40) * 4096
                    opened[name].write(files[name][done[name]:done[name] + size])
                    opened[name].flush()
                    run("sync", "-f", str(root / name), check=False)
                    done[name] += size
                    if done[name] >= len(files[name]):
                        opened.pop(name).close()
            else:
                for name, data in files.items():
                    (root / name).write_bytes(data)
            run("sync")
        if case != "formateado":
            with Mounted(system, image, folder) as root:
                for name in lost:
                    (root / name).unlink()
                run("sync")
                if case == "sobrescrito":
                    for n in range(3):
                        (root / f"nuevo {n}").write_bytes(chance.randbytes(chance.randint(50, 400) * 1000))
    if case == "formateado":
        lost = set(files)
        make(system, image)
    if case == "dañado":
        with image.open("r+b") as stream:
            for _ in range(60):
                stream.seek(chance.randrange(image.stat().st_size // 512) * 512)
                stream.write(bytes(512))
    raw = image.read_bytes()
    # Lo que ya no está en el disco no lo puede recuperar nadie: se cuenta aparte.
    alive = {name for name in lost if all(files[name][at:at + 4096].ljust(4096, b"\0") in raw or
                                          files[name][at:at + 4096] in raw for at in range(0, len(files[name]), 4096))}
    return image, files, lost, alive


def digest(data):
    return hashlib.sha256(data).hexdigest()


def main():
    pool = {path.name: path.read_bytes() for path in Path(sys.argv[1]).rglob("*") if path.is_file() and path.stat().st_size > 2000}
    count, compare = int(sys.argv[2]), "--comparar" in sys.argv
    table = defaultdict(lambda: defaultdict(int))
    false_good, wrong = [], 0
    for number in range(count):
        system, case = SYSTEMS[number % 4], CASES[number // 4 % 5]
        work = Path(tempfile.mkdtemp(prefix="campana"))
        try:
            image, files, lost, alive = scenario(number, system, case, pool, work)
            row = table[f"{case} · {system}"]
            row["perdidos"] += len(lost)
            row["presentes"] += len(alive)
            wanted, known = {digest(files[name]) for name in alive}, {digest(data) for data in files.values()}
            for level, label in ((0, "rápido"), (1, "completo"), (2, "exhaustivo")) if not number % 5 else ((0, "rápido"), (1, "completo")):
                with Source(str(image)) as source:
                    start = time.time()
                    found = {}
                    for entry in scan(source, level).entries:
                        found.setdefault(digest(b"".join(entry.content.chunks())), entry)
                    row[label + " s"] += time.time() - start
                row[label] += len(wanted & set(found))
                if level == 2:
                    row["presentes exhaustivo"] += len(alive)
                if level == 1:
                    for value, entry in found.items():
                        name = entry.relative.name
                        if entry.quality == "Buena" and value not in known and (entry.deleted and "nuevo" not in name
                                                                               and not name.lstrip("_").startswith("h")):
                            false_good.append((number, system, case, entry.relative.as_posix(), entry.size, entry.method))
            if compare:
                for tool in ("tsk", "photorec"):
                    out = work / tool
                    out.mkdir()
                    if tool == "tsk":
                        run("tsk_recover", str(image), str(out), check=False)
                    else:
                        run("photorec", "/d", str(out / "r"), "/cmd", str(image),
                            "partition_none,options,paranoid,fileopt,everything,enable,search", check=False)
                    row[tool] += len(wanted & {digest(p.read_bytes()) for p in out.rglob("*") if p.is_file()})
            print(number, system, case, {k: round(v, 1) for k, v in row.items()}, flush=True)
        except (subprocess.CalledProcessError, OSError) as exc:
            print(number, system, case, "NO SE PUDO SIMULAR", exc, flush=True)
            wrong += 1
        finally:
            shutil.rmtree(work, ignore_errors=True)
    print(json.dumps({"resultados": table, "falsos_buena": false_good, "sin_simular": wrong}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
