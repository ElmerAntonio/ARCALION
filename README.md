# Arcalion

**Tus datos merecen volver.**

Arcalion es una aplicación de escritorio en español para recuperar archivos borrados y copiar, con verificación, los que todavía se pueden leer.

## Iniciar

Se necesita Python 3.10 o posterior con Tkinter.

- **Windows:** haz doble clic en `Arcalion.pyw`.
- **Cualquier sistema:** desde esta carpeta, ejecuta `python -m arcalion`. En algunos sistemas el comando es `python3`.

Si Tkinter no está instalado, instálalo mediante el gestor de paquetes de tu sistema operativo.

## Recuperar archivos borrados

1. **Deja de usar la unidad.** Cada archivo nuevo puede ocupar el espacio de uno borrado.
2. Pulsa **Recuperar borrados** junto a la unidad. Windows pedirá permiso de administrador, porque Arcalion lee el disco directamente. En macOS y Linux, abre la aplicación con `sudo`.
3. Revisa la lista. Ya viene marcado lo que tiene posibilidades.
4. Elige un destino **en otra unidad** y pulsa **Guardar**. Arcalion no permite guardar en la unidad que se recupera.
5. Si falta algo, usa **Búsqueda profunda**. Recorre todo el disco y encuentra también archivos de un formato anterior o que perdieron su nombre.

### Qué significa el estado

| Estado | Significado |
|---|---|
| Buena | Su espacio sigue libre y su contenido parece correcto |
| Regular | Se encontró, pero falta información sobre dónde estaban todas sus partes |
| Mala | Otro archivo ocupó su espacio, está dañado o su contenido ya no existe. No se marca por defecto |

Al guardar, cada archivo se comprueba otra vez. **Verificado** significa que la copia es idéntica a lo leído y que no se detectaron daños. **Con daños** significa que se guardó lo que quedaba, y puede no abrir bien. **Falló** significa que no se pudo guardar.

### Qué se puede recuperar

| Formato de la unidad | Archivos borrados | Tras un formateo rápido |
|---|---|---|
| NTFS (discos de Windows) | Cualquier archivo, con nombre y carpeta | Con nombre, en búsqueda profunda |
| exFAT (tarjetas SDXC, USB grandes) | Cualquier archivo, con nombre y carpeta | Con nombre, si estaba dentro de una carpeta |
| FAT12, FAT16, FAT32 (USB, cámaras) | Cualquier archivo. Los nombres cortos pierden la primera letra | Con nombre, si estaba dentro de una carpeta |
| ext3, ext4 (Linux) | Los borrados hace poco, con nombre | Por contenido |
| ext2, Btrfs, XFS, HFS+, APFS u otros | Por contenido, sin nombre | Por contenido |

También encuentra particiones cuya tabla se perdió, y discos con el sector de arranque destruido.

La búsqueda por contenido reconoce fotos (JPG, PNG, GIF, BMP, TIFF, WEBP, HEIC, CR2, CR3), videos (MP4, MOV, 3GP, AVI, MKV, WEBM, WMV), audio (MP3, WAV, M4A, OGG, FLAC, WMA), documentos (PDF, Word, Excel, PowerPoint, OpenDocument, RTF, EPUB) y otros (ZIP, RAR, 7Z, GZ, SQLite, APK). Los archivos de texto simple no tienen una marca que los identifique, así que solo se recuperan si el disco conserva su nombre.

### Cuándo no es posible

- **El espacio se volvió a usar.** El contenido anterior ya no existe.
- **Discos SSD.** Suelen vaciar los archivos borrados en segundos o minutos. Arcalion lo detecta y lo indica.
- **Discos cifrados.** BitLocker, LUKS y similares deben desbloquearse antes.
- **Formateo completo o borrado seguro.** Sobrescriben todo el disco.
- **Daño físico.** Arcalion salva lo que rodea a los sectores ilegibles e indica cuánto faltó. Si el disco hace ruidos o se desconecta, apágalo: insistir puede empeorarlo y conviene acudir a un laboratorio.
- **Archivos en muchos pedazos.** La búsqueda por contenido supone que cada archivo está seguido.

Ningún programa puede garantizar la recuperación. Arcalion indica qué pudo comprobar y qué no. Algunos daños, como un tramo alterado dentro de un video, no se detectan automáticamente: abre los archivos importantes.

## Copiar archivos que todavía se ven

Pulsa **Copiar archivos** junto a una unidad, o **Elegir una carpeta**. Todo empieza seleccionado. Pulsa una fila para marcarla o desmarcarla, y la flecha para ver el contenido de una carpeta. Con el teclado, usa las flechas y la barra espaciadora.

La búsqueda no distingue mayúsculas ni tildes. Con un filtro activo, las casillas y los botones afectan solo a los resultados visibles. Arcalion avisa si además hay archivos seleccionados que el filtro oculta, porque también se guardarán.

## Imágenes de disco

**Abrir imagen de disco** analiza una copia completa de un disco (.img, .dd, .raw, .iso). Es lo más seguro cuando el disco está fallando: se copia una sola vez y se trabaja sobre la copia. No se admiten imágenes comprimidas ni discos virtuales dinámicos.

## Cómo se guarda

- Se crea una carpeta nueva por defecto en Documentos, o en la ubicación que elijas.
- Cada copia se escribe con un nombre temporal, se vuelve a leer y se compara mediante SHA-256. Solo entonces recibe su nombre definitivo.
- Los nombres existentes se conservan: la copia nueva se llama, por ejemplo, «nota (1).txt».
- Se conserva la fecha de modificación.
- Los nombres que el destino no admite se adaptan: «12:30.jpg» pasa a «12_30.jpg».
- Si un archivo cambia mientras se copia, se intenta una vez más. Si vuelve a cambiar, se anota como fallo.
- Si el destino se llena, se siguen guardando los archivos que todavía caben.
- Al cancelar se conserva lo ya verificado y se elimina la copia incompleta.
- **Ver problemas** muestra los motivos y permite seleccionar solo esos archivos.

El archivo _informe_arcalion.csv registra origen, destino, estado, motivo, tamaño y suma SHA-256.

La verificación relee la copia a través del sistema operativo, que puede responder desde su memoria. Si el equipo se apaga durante una copia, puede quedar un archivo oculto terminado en .parcial, que se puede borrar. Los archivos de OneDrive que solo están en la nube se descargan al copiarlos.

## Pruebas

    python -m unittest discover -s tests -v

Incluyen discos virtuales creados con las herramientas reales de cada formato, con archivos borrados, formateados, ocupados o sin tabla de particiones. Todo ocurre en carpetas temporales y nunca se toca un disco real. Las pruebas de interfaz abren ventanas durante unos segundos. VALIDACION.md detalla los resultados.

## Estructura

- arcalion/core.py — Catálogo, copia verificada e informe.
- arcalion/recovery/ — Lectura directa de discos y recuperación.
- arcalion/drives.py — Unidades conectadas y seguridad del destino.
- arcalion/model.py — Selección y filtros, sin interfaz.
- arcalion/ui.py y theme.py — Interfaz de escritorio.
- arcalion/folders.py — Carpeta Documentos de cada sistema.
- tests/ — Pruebas automatizadas y discos virtuales.

Antes de publicar, el propietario debe elegir una licencia y revisar qué archivos desea compartir. No incluyas archivos personales en el repositorio.
