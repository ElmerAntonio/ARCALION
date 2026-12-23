# Arcalion

**Tus datos merecen volver.**

Arcalion es una aplicación de escritorio en español para seleccionar, organizar y copiar archivos que el sistema operativo puede leer. Esta primera versión funciona con carpetas y unidades montadas.

## Iniciar

Se necesita Python 3.10 o posterior con Tkinter. Desde esta carpeta:

    python -m arcalion

En algunos sistemas el comando es python3. Si Tkinter no está instalado, instálalo mediante el gestor de paquetes de tu sistema operativo.

## Uso

1. Pulsa **Elegir origen** y selecciona una carpeta o unidad montada.
2. Revisa los archivos. Puedes marcar carpetas, archivos individuales o seleccionar todo.
3. Pulsa **Guardar selección**. Se crea una carpeta nueva en Documentos, o en la ubicación que elijas.

Las copias se comprueban y los nombres existentes se conservan. El archivo _informe_arcalion.csv registra los resultados.

## Alcance

Arcalion trabaja con archivos accesibles. No reconstruye particiones, no lee sectores directamente y no recupera archivos eliminados o contenidos que el sistema no puede mostrar. Tampoco repara dispositivos físicos.

Windows, macOS y Linux pueden usar la misma base de código si cuentan con Python y Tkinter. Las pruebas automatizadas cubren la lógica de archivos. La interfaz necesita validación adicional en cada sistema.

## Pruebas

    python -m unittest discover -s tests -v

## Estructura

- arcalion/core.py — Catálogo, copia e informe.
- arcalion/ui.py — Interfaz de escritorio.
- arcalion/__main__.py — Punto de entrada.
- tests/test_core.py — Pruebas locales.

Antes de publicar, el propietario debe elegir una licencia y revisar qué archivos desea compartir. No incluyas archivos personales en el repositorio.
