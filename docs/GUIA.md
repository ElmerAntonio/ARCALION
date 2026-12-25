# Guía de uso de Arcalion

**Tus datos merecen volver.**

Arcalion es una aplicación de escritorio en español para recuperar archivos borrados, copiar con verificación los que todavía se pueden leer y documentar el trabajo con métodos forenses.

## Iniciar

Se necesita Python 3.10 o posterior con Tkinter.

- **Windows:** haz doble clic en `Arcalion.pyw`.
- **Cualquier sistema:** desde la carpeta del proyecto, ejecuta `python -m arcalion`. En algunos sistemas el comando es `python3`.

Si Tkinter no está instalado, instálalo mediante el gestor de paquetes de tu sistema operativo.

## Crear una aplicación independiente

Para crear un paquete que no requiera Python instalado en la computadora de destino:

    python -m pip install ".[build]"
    python build.py

Windows: `dist/Arcalion/Arcalion.exe`. macOS: `dist/Arcalion.app`. Linux: `dist/Arcalion/Arcalion`.
Compila en cada sistema operativo por separado: PyInstaller no genera paquetes de Windows, macOS y Linux desde un solo sistema. Copia siempre la carpeta completa, no solo el programa. En Linux, compila en la versión más antigua que quieras admitir.

Al terminar, `build.py` abre la aplicación unos segundos y la comprueba con una imagen de disco inventada: buscar, ver, guardar, crear el expediente y cerrar. No lee ninguna unidad del equipo. El detalle queda en `build/comprobacion.json`. Para repetirlo con un paquete ya hecho: `Arcalion.exe --comprobar resultado.json`.

En macOS y Linux, para leer una unidad directamente hay que abrir el programa con `sudo` desde la terminal. Arcalion muestra la orden exacta cuando hace falta.

El paquete de Windows no queda firmado por un editor; por eso Windows puede mostrar el aviso de editor desconocido. En macOS, la primera vez hay que autorizarlo en Ajustes del Sistema > Privacidad y seguridad. Ningún empaquetado puede garantizar que todos los antivirus lo acepten. Arcalion no intenta ocultarse ni desactivar protecciones.

## Dos modos

Se cambian arriba a la derecha.

- **Normal.** Recuperar y copiar, sin papeleo.
- **Forense.** Los mismos métodos de recuperación, con copia exacta, datos del caso, búsqueda de palabras, cadena de custodia e informe.

## Recuperar archivos borrados

1. **Deja de usar la unidad.** Cada archivo nuevo puede ocupar el espacio de uno borrado.
2. Elige el nivel y pulsa **Recuperar** (o **Analizar**, en modo Forense). Windows pedirá permiso de administrador, porque Arcalion lee el disco directamente. En macOS y Linux, abre la aplicación con `sudo`.
3. Revisa la lista. Ya viene marcado lo que tiene posibilidades. Los botones **Buena**, **Regular** y **Mala** filtran por estado, y pulsar el título de una columna ordena la lista. **Ver vista previa** ayuda a decidir.
4. Elige un destino **en otra unidad** y pulsa **Guardar**. Arcalion no permite guardar en la unidad que se recupera.
5. Si falta algo, el botón azul ofrece el nivel siguiente.

### Los tres niveles

| Nivel | Qué hace | Cuánto tarda |
|---|---|---|
| Rápido | Consulta registros del sistema de archivos y, en Windows, la papelera | De segundos a pocos minutos |
| Completo | Recorre toda la unidad y busca archivos por su contenido. También une fragmentos y corrige bits dañados, con tiempo limitado. Útil tras un formateo rápido | De minutos a varias horas |
| Exhaustivo | Además revisa desplazamientos bit a bit y dedica mucho más tiempo a unir y reparar | **Muchas horas, incluso días** |

Como orientación, el nivel exhaustivo puede tardar de media hora a 2 horas en una memoria de 32 GB, y de 16 a 48 horas en un disco de 1 TB. Arcalion muestra una estimación aproximada antes de pedir confirmación; la velocidad y el estado de la unidad pueden cambiarla. Se puede cancelar sin perder la lista de lo encontrado.

### Qué significa el estado

| Estado | Significado |
|---|---|
| Buena | Su espacio sigue libre y su contenido parece correcto |
| Regular | Se encontró, pero no se puede confirmar que esté completo. Ábrelo para comprobarlo |
| Mala | Otro archivo ocupó su espacio, está dañado o su contenido ya no existe. No se marca por defecto |

Al guardar, cada archivo se comprueba otra vez. **Verificado** significa que la copia es idéntica a lo leído y que no se detectaron daños. **Con daños** significa que se guardó lo que quedaba, y puede no abrir bien. **Falló** significa que no se pudo guardar.

### Vista previa

**Ver vista previa** abre un panel junto a la lista. Muestra el archivo elegido, qué significa su estado y un botón para guardarlo o no. Mientras está abierto, la casilla marca y el nombre solo muestra, así puedes mirar sin cambiar la selección.

- **Fotos:** JPG, PNG, GIF y BMP. Si una foto está cortada o dañada, se ve la parte que queda y se indica cuánto se pudo leer.
- **Textos y documentos:** TXT, CSV, HTML y otros textos; el texto de Word, Excel, PowerPoint y OpenDocument, sin formato; y la lista de contenido de un ZIP.
- **Otros formatos** (PDF, video, audio, HEIC, WEBP, TIFF): no hay vista previa. Se muestran sus primeros bytes o un aviso.

Todo ocurre en tu equipo, sin abrir otros programas ni crear archivos. Lee como máximo 24 MB por archivo y dedica hasta 8 segundos. No descarga los archivos que solo están en la nube.

### Qué se puede recuperar

| Formato de la unidad | Archivos borrados | Tras un formateo rápido |
|---|---|---|
| NTFS (discos de Windows) | Cualquier archivo, con nombre y carpeta | Con nombre, desde el nivel Completo |
| exFAT (tarjetas SDXC, USB grandes) | Cualquier archivo, con nombre y carpeta | Con nombre, si estaba dentro de una carpeta |
| FAT12, FAT16, FAT32 (USB, cámaras) | Cualquier archivo. Los nombres cortos pierden la primera letra | Con nombre, si estaba dentro de una carpeta |
| ext3, ext4 (Linux) | Los borrados hace poco, con nombre | Por contenido |
| ext2, Btrfs, XFS, HFS+, APFS u otros | Por contenido, sin nombre | Por contenido |

También encuentra particiones cuya tabla se perdió, y discos con el sector de arranque destruido.

La búsqueda por contenido reconoce fotos (JPG, PNG, GIF, BMP, TIFF, WEBP, HEIC, CR2, CR3), videos (MP4, MOV, 3GP, AVI, MKV, WEBM, WMV), audio (MP3, WAV, M4A, OGG, FLAC, WMA), documentos (PDF, Word, Excel, PowerPoint, OpenDocument, RTF, EPUB) y otros (ZIP, RAR, 7Z, GZ, SQLite, APK). Los textos (TXT, CSV, HTML, JSON y otros) se reconocen porque solo contienen texto legible, y se marcan «Regular».

### Cuándo no es posible

- **El espacio se volvió a usar.** El contenido anterior ya no existe.
- **Discos SSD.** Suelen vaciar los archivos borrados en segundos o minutos. Arcalion lo detecta y lo indica.
- **Discos cifrados.** BitLocker, LUKS y similares deben desbloquearse antes.
- **Formateo completo o borrado seguro.** Sobrescriben todo el disco.
- **Daño físico.** Arcalion salva lo que rodea a los sectores ilegibles e indica cuánto faltó. Si el disco hace ruidos o se desconecta, apágalo: insistir puede empeorarlo y conviene acudir a un laboratorio.
- **Archivos en muchos pedazos.** Si el disco perdió su registro, solo se unen fragmentos de PNG, JPEG, GZIP y formatos basados en ZIP, como Word y Excel, de hasta 64 MB. Los demás se recuperan si estaban seguidos.
- **Más de un bit alterado en el mismo bloque.** No hay una solución única y Arcalion no la inventa.

Ningún programa puede garantizar la recuperación. Arcalion indica qué pudo comprobar y qué no. Algunos daños, como un tramo alterado dentro de un video, no se detectan automáticamente: abre los archivos importantes.

## Copiar archivos que todavía se ven

Pulsa **Copiar archivos** junto a una unidad, o **Copiar una carpeta**, en modo Normal. Todo empieza seleccionado. Pulsa una fila para marcarla o desmarcarla (con la vista previa abierta, pulsa la casilla), y la flecha para ver el contenido de una carpeta. Con el teclado, usa las flechas y la barra espaciadora.

La búsqueda no distingue mayúsculas ni tildes. Con un filtro activo, las casillas y los botones afectan solo a los resultados visibles. Arcalion avisa si además hay archivos seleccionados que el filtro oculta, porque también se guardarán.

## Trabajo forense

### Crear una imagen

**Crear imagen** copia la unidad completa, bit a bit, incluido el espacio libre donde quedan los archivos borrados. Es lo más seguro cuando un disco está fallando: se lee una sola vez y se trabaja sobre la copia.

- Primero copia todo lo que responde bien y después insiste en los tramos dañados.
- Calcula SHA-256 y MD5 de lo leído, vuelve a leer la copia y las compara.
- Rellena con ceros lo ilegible y anota su posición exacta.
- Si la unidad se desconecta, conserva lo copiado como «imagen incompleta.dd».

El destino necesita tanto espacio libre como el tamaño total de la unidad. FAT32 no admite archivos de más de 4 GB: usa un destino NTFS o exFAT.

### Abrir una imagen

**Abrir imagen de disco** admite copias exactas (.dd, .img, .raw, .iso), divididas (.001, .002…) y E01, el formato habitual en peritajes. Cada bloque de una imagen E01 se comprueba con su suma de control. No se admiten Ex01, AFF ni discos virtuales dinámicos.

### El expediente

En modo Forense, cada recuperación y cada imagen crean estos documentos, sin hacer preguntas:

| Archivo | Contenido |
|---|---|
| informe.html | Informe imprimible: caso, evidencia, método, archivos con su huella, avisos y límites |
| inventario.csv | Todo lo encontrado, guardado o no: estado, método y posición exacta en la unidad |
| palabras.csv | Dónde aparece cada palabra buscada, si se buscó alguna |
| linea_de_tiempo.csv | Fechas de creación, modificación, acceso y borrado de todos los archivos encontrados, en orden |
| custodia.jsonl | Cadena de custodia: cada acción incluye la huella de la anterior |
| sello.txt | Huella final del expediente |

**Datos del caso** permite añadir número de caso, evidencia, responsable e institución. También admite **palabras a buscar** en toda la unidad, incluido el espacio libre, sin distinguir mayúsculas ni tildes. No encuentra palabras dentro de archivos comprimidos, como Word o ZIP. Todo es opcional.

**Verificar expediente** detecta cualquier archivo cambiado o eliminado y cualquier línea alterada. **Anota el sello fuera del equipo**: quien pueda reescribir el expediente completo podría rehacer la cadena, pero no obtendría el mismo sello. También comprueba imágenes E01 y las creadas por Arcalion.

Los niveles Completo y Exhaustivo señalan además los archivos cuya extensión no corresponde a su contenido, por ejemplo una foto guardada como «factura.pdf».

### Alcance de estos métodos

«Grado militar» no es una certificación. El programa CFTT del NIST, en Estados Unidos, prueba herramientas forenses, y **Arcalion no ha sido evaluado por ningún organismo**. Para usarlo como prueba en un proceso legal:

- Conecta la evidencia con un bloqueador físico de escritura. Arcalion solo lee, pero el sistema operativo puede escribir en una unidad conectada.
- Contrasta los resultados con otra herramienta reconocida.
- Consulta los requisitos de tu país con un perito o un abogado.

Analiza solo unidades propias o para las que tengas autorización. Arcalion no rompe cifrados ni contraseñas.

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

## Más información

- [Qué se probó](../VALIDACION.md)
- [Cómo contribuir y ejecutar las pruebas](../CONTRIBUTING.md)
- [Métodos y fuentes](../INVESTIGACION.md)
