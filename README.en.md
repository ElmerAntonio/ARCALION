# Arcalion

**Your data deserves to come back.** Free, open-source desktop app to recover deleted files from disks, USB drives and memory cards.

[![Pruebas](https://github.com/ElmerAntonio/ARCALION/actions/workflows/pruebas.yml/badge.svg)](https://github.com/ElmerAntonio/ARCALION/actions/workflows/pruebas.yml)
[![Licencia GPL v3](https://img.shields.io/badge/licencia-GPL%20v3-blue)](LICENSE)
![Python 3.10 o posterior](https://img.shields.io/badge/python-3.10%2B-blue)

[Leer en español](README.md)

![Arcalion home screen with three search levels and the connected drives](docs/img/inicio.png)

> **Just deleted something?** Stop using that drive now and do not install anything on it. Every new file may overwrite the one you lost.

> **Early project (version 0.6).** Its tests pass on Windows, macOS and Linux with virtual disks, but it still needs testing on real drives. Recovery is never guaranteed. The interface is in Spanish only for now.

## Features

- **Undelete** on NTFS, exFAT, FAT12/16/32, ext3 and ext4, with original names when they survive. File carving on everything else.
- **Three levels:** Quick (minutes), Full (hours) and Exhaustive (may take days).
- **Preview** photos and text before saving.
- **Verified copies** with SHA-256. It never overwrites files or writes to the drive being recovered.
- **Honest status for every file:** good, fair or poor, and why.
- **Forensic mode:** disk imaging, chain of custody, timeline, keyword search and HTML report. Reads raw, split and E01 images.
- **Fully local.** No account, no uploads, no third-party runtime dependencies.

## Download

Ready-to-run builds for Windows, macOS (Apple silicon) and Linux are on the [Releases](https://github.com/ElmerAntonio/ARCALION/releases) page. Save them to a **different drive** from the one you want to recover. They are not code-signed, so Windows and macOS will show a warning.

## Run from source

You need Python 3.10+ with Tkinter. Download the project to a **different drive** from the one you want to recover:

```
git clone https://github.com/ElmerAntonio/ARCALION.git
cd ARCALION
python -m arcalion
```

Reading a drive directly needs administrator rights. Windows asks for them. On macOS and Linux run `sudo python3 -m arcalion`.

## Help wanted

- Test it with a USB drive that holds nothing important and [report the result](https://github.com/ElmerAntonio/ARCALION/issues/new?template=prueba.yml). macOS reports are especially useful. English is welcome.
- Translate the interface, add file formats or improve accessibility. See [CONTRIBUTING.md](CONTRIBUTING.md) (Spanish).

## Responsible use

Only analyse drives you own or are authorised to examine. Arcalion has not been evaluated or certified by any organisation.

## License

[GNU GPL v3 or later](LICENSE), without warranty.
