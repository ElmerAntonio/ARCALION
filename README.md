# Arcalion

**Tus datos merecen volver.** Aplicación libre y gratuita, en español, para recuperar archivos borrados de discos, memorias USB y tarjetas.

[![Pruebas](https://github.com/ElmerAntonio/ARCALION/actions/workflows/pruebas.yml/badge.svg)](https://github.com/ElmerAntonio/ARCALION/actions/workflows/pruebas.yml)
[![Licencia GPL v3](https://img.shields.io/badge/licencia-GPL%20v3-blue)](LICENSE)
![Python 3.10 o posterior](https://img.shields.io/badge/python-3.10%2B-blue)

[Read this in English](README.en.md)

![Pantalla de inicio de Arcalion, con los tres niveles de búsqueda y las unidades conectadas](docs/img/inicio.png)

> **¿Acabas de borrar algo?** Deja de usar esa unidad ahora mismo y no instales nada en ella. Cada archivo nuevo puede ocupar el lugar del que perdiste.

> **Proyecto joven (versión 0.6).** Sus pruebas pasan en Windows, macOS y Linux con discos virtuales, pero falta probarlo con unidades reales. No garantiza la recuperación. [Mira qué está probado y qué no](VALIDACION.md).

## Qué hace

- **Recupera archivos borrados** de NTFS, exFAT, FAT12, FAT16, FAT32, ext3 y ext4 con su nombre siempre que se conserva. En otros formatos busca por contenido.
- **Tres niveles de búsqueda:** Rápido (minutos), Completo (horas) y Exhaustivo (puede tardar días).
- **Vista previa** de fotos y textos antes de guardar.
- **Copias verificadas** con SHA-256. Nunca sobrescribe ni escribe en la unidad que recupera.
- **Dice la verdad sobre cada archivo:** buena, regular o mala, y por qué.
- **Modo Forense:** imagen exacta, cadena de custodia, línea de tiempo, búsqueda de palabras e informe.
- **Todo ocurre en tu equipo.** No envía datos, no pide cuenta y no necesita bibliotecas externas.

![Lista de archivos encontrados con el panel de vista previa](docs/img/vista-previa.png)

*Unidades y archivos de ejemplo.*

## Descargar

En [Releases](https://github.com/ElmerAntonio/ARCALION/releases) están los programas listos para usar, sin instalar Python. Guárdalos **en una unidad distinta** de la que quieres recuperar.

| Sistema | Archivo | Cómo abrirlo |
|---|---|---|
| Windows 10 y 11 | `Arcalion-Windows.zip` | Descomprime todo y abre `Arcalion.exe` |
| macOS con procesador Apple | `Arcalion-macOS.zip` | Descomprime y abre `Arcalion.app` |
| Ubuntu 22.04 o posterior | `Arcalion-Linux.tar.gz` | Descomprime y ejecuta `Arcalion/Arcalion` |

Los programas no están firmados, así que Windows y macOS mostrarán un aviso. `SHA256SUMS.txt` permite comprobar que la descarga llegó intacta.

## Usarlo desde el código

Necesitas [Python 3.10 o posterior](https://www.python.org/downloads/) con Tkinter. Descarga el proyecto **en una unidad distinta** de la que quieres recuperar:

```
git clone https://github.com/ElmerAntonio/ARCALION.git
cd ARCALION
python -m arcalion
```

Sin Git: pulsa **Code > Download ZIP** en esta página y descomprime. En Windows basta con hacer doble clic en `Arcalion.pyw`.

Para leer una unidad directamente se necesita permiso de administrador. Windows lo pide solo. En macOS y Linux usa `sudo python3 -m arcalion`.

La [guía completa](docs/GUIA.md) explica los niveles, los estados, el modo Forense y cómo crear un programa que no necesite Python.

## Cuándo no se puede

- El espacio ya se volvió a usar.
- Es un SSD que ya vació lo borrado, algo que puede ocurrir en segundos.
- La unidad está cifrada y no tienes la clave.
- El disco está dañado físicamente. Si hace ruidos o se desconecta, apágalo y acude a un laboratorio.

## Ayuda a mejorarlo

No hace falta programar:

- **Pruébalo** con una memoria USB sin nada importante. [Aquí están los pasos](docs/PROBAR.md) y dónde contar el resultado. Es lo que más falta hace, sobre todo en **macOS**.
- **Informa de un fallo** o [propón una idea](https://github.com/ElmerAntonio/ARCALION/issues/new/choose).
- **Programa:** hay trabajo concreto en [CONTRIBUTING.md](CONTRIBUTING.md).

## Documentación

| Documento | Contenido |
|---|---|
| [Guía de uso](docs/GUIA.md) | Cómo usar cada función |
| [Prueba Arcalion](docs/PROBAR.md) | Pasos para probarlo con una memoria USB, sin programar |
| [Validación](VALIDACION.md) | Qué se probó, dónde y con qué resultado |
| [Investigación](INVESTIGACION.md) | Métodos de recuperación, comparación y fuentes |
| [Proyectos parecidos](docs/PROYECTOS-PARECIDOS.md) | Otras herramientas libres y cuándo convienen |
| [Contribuir](CONTRIBUTING.md) | Cómo colaborar |
| [Cambios](CHANGELOG.md) | Historia de versiones |
| [Seguridad](SECURITY.md) | Cómo avisar de un problema de seguridad |
| [Mantenimiento](docs/MANTENIMIENTO.md) | Ajustes del repositorio, revisión de cambios y publicación |
| [Notas de desarrollo](CLAUDE.md) | Decisiones técnicas y prioridades |

## Uso responsable

Analiza solo unidades tuyas o para las que tengas autorización. Ningún organismo ha evaluado ni certificado Arcalion. Para usarlo en un proceso legal, consulta a un perito.

## Licencia

[GNU GPL, versión 3 o posterior](LICENSE). Puedes usarlo, estudiarlo, modificarlo y compartirlo. Si distribuyes una versión modificada, debe seguir siendo libre. Se ofrece sin garantía.

Creado por [ElmerAntonio](https://github.com/ElmerAntonio), en Panamá, con ayuda de herramientas de inteligencia artificial (Claude y Codex).
