# Arcalion

**Tus datos merecen volver.**

Arcalion es una aplicación de escritorio en español para seleccionar, organizar y copiar archivos que el sistema operativo puede leer. Esta primera versión funciona con carpetas y unidades montadas.

## Iniciar

Se necesita Python 3.10 o posterior con Tkinter. Desde esta carpeta:

    python -m arcalion

En algunos sistemas el comando es python3. Si Tkinter no está instalado, instálalo mediante el gestor de paquetes de tu sistema operativo.

## Uso

1. Pulsa **Elegir origen** y selecciona una carpeta o unidad montada.
2. Revisa los archivos. Todo empieza seleccionado. Pulsa una fila para marcarla o desmarcarla, y la flecha para ver el contenido de una carpeta. Con el teclado, usa las flechas y la barra espaciadora.
3. Pulsa **Guardar**. El botón indica cuántos archivos se copiarán. Se crea una carpeta nueva en Documentos, o en la ubicación que elijas.

### Buscar y filtrar

La búsqueda no distingue mayúsculas ni tildes. Con un filtro activo, las casillas y los botones afectan solo a los resultados visibles. Arcalion avisa si además hay archivos seleccionados que el filtro oculta, porque también se guardarán.

### Avisos de lectura

Si una carpeta o un archivo no se puede leer, el resto continúa. **Ver avisos** muestra la ubicación y el motivo. Los enlaces simbólicos y las uniones de Windows no se siguen, y aparecen en esa lista.

### Cómo se guarda

- Cada copia se escribe con un nombre temporal, se vuelve a leer y se compara con el origen mediante SHA-256. Solo entonces recibe su nombre definitivo.
- Los nombres existentes se conservan: la copia nueva se llama, por ejemplo, «nota (1).txt».
- Se conserva la fecha de modificación.
- Si un archivo cambia mientras se copia, se intenta una vez más. Si vuelve a cambiar, se anota como fallo.
- Si el destino se llena, se siguen guardando los archivos que todavía caben.
- Al cancelar se conserva lo ya verificado y se elimina la copia incompleta.
- **Ver no guardados** muestra los fallos y cancelaciones, y permite seleccionar solo esos archivos para intentarlo de nuevo.

El archivo _informe_arcalion.csv registra origen, destino, estado (Verificado, Falló o Cancelado), motivo, tamaño y suma SHA-256.

## Alcance

Arcalion trabaja con archivos accesibles. No reconstruye particiones, no lee sectores directamente y no recupera archivos eliminados o contenidos que el sistema no puede mostrar. Tampoco repara dispositivos físicos.

La verificación relee la copia a través del sistema operativo, que puede responder desde su memoria. No sustituye una comprobación posterior del disco de destino. Si el equipo se apaga durante una copia, puede quedar un archivo oculto terminado en .parcial, que se puede borrar.

Los archivos de OneDrive u otros servicios que solo están en la nube se descargan al copiarlos.

Windows, macOS y Linux pueden usar la misma base de código si cuentan con Python y Tkinter. El estado de las pruebas en cada sistema y la lista de comprobación manual están en VALIDACION.md.

## Pruebas

    python -m unittest discover -s tests -v

Las pruebas usan carpetas temporales. Las de interfaz abren ventanas durante unos segundos y se omiten si no hay Tkinter o pantalla.

## Estructura

- arcalion/core.py — Catálogo, copia e informe.
- arcalion/model.py — Selección y filtros, sin interfaz.
- arcalion/folders.py — Carpeta Documentos de cada sistema.
- arcalion/ui.py — Interfaz de escritorio.
- arcalion/__main__.py — Punto de entrada.
- tests/ — Pruebas automatizadas.
- VALIDACION.md — Comprobación manual por sistema.

Antes de publicar, el propietario debe elegir una licencia y revisar qué archivos desea compartir. No incluyas archivos personales en el repositorio.
