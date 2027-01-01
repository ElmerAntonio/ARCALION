# Validación por sistema

## Pruebas automatizadas

Versión 0.6.0, 25 de diciembre de 2026, salvo donde se indica otra.

| Entorno | Resultado |
|---|---|
| Linux, Python 3.10, 3.12 y 3.14 con pantalla virtual | 181 pruebas, 2 omitidas por ser exclusivas de Windows |
| Python 3.12 para Windows sobre Wine 9 | 181 pruebas, 3 omitidas: 2 de enlaces simbólicos y 1 exclusiva de Linux |
| Windows 11 real, Python 3.13.6, versión 0.5.1 | 152 pruebas, 3 omitidas. Lo ejecutó Codex |
| Windows real, en los servidores de GitHub, Python 3.10 y 3.13 | 181 pruebas, 1 omitida por ser exclusiva de Linux |
| macOS real, en los servidores de GitHub, Python 3.10 y 3.13 | 181 pruebas, 3 omitidas por ser exclusivas de Windows o Linux |
| Linux, en los servidores de GitHub, Python 3.10 y 3.13 | 181 pruebas, 2 omitidas por ser exclusivas de Windows |
| Windows 11 del propietario, versión 0.6.0 | Pendiente |

Las pruebas se repiten solas con cada cambio: el [resultado más reciente](https://github.com/ElmerAntonio/ARCALION/actions/workflows/pruebas.yml) es público. Usan discos virtuales. No comprueban unidades reales ni la ventana de permiso de administrador.

Wine imita Windows, pero no lo sustituye. No permite comprobar la lectura directa de unidades, el permiso de administrador, OneDrive, el antivirus ni las pantallas con escala.

## Pruebas con unidades reales

Todavía no hay ningún resultado registrado con una memoria USB o un disco físico. Lo demás de este documento se hizo con discos virtuales. Para aportar el primero, sigue [Prueba Arcalion en tu equipo](docs/PROBAR.md).

| Sistema | NTFS | exFAT | FAT32 | ext4 |
|---|---|---|---|---|
| Windows 10 y 11 | Pendiente | Pendiente | Pendiente | No aplica |
| macOS con procesador Apple | Pendiente | Pendiente | Pendiente | No aplica |
| Linux | Pendiente | Pendiente | Pendiente | Pendiente |

Cada resultado se anota con su fecha, la versión, cuántos archivos se recuperaron y el enlace al formulario que lo cuenta, también si falló. Un solo resultado no demuestra que funcione en todos los equipos.

## Aplicación empaquetada

`build.py` abre el paquete recién creado y recorre 14 pasos con una imagen inventada: abrir, cambiar de modo, buscar, ver, guardar y verificar en los dos modos, expediente íntegro, programa correcto para pedir permiso, aviso del nivel exhaustivo y cierre. No lee unidades.

| Paquete | Resultado |
|---|---|
| Linux, Ubuntu 24.04, Python 3.12, PyInstaller 6.22.3, versión 0.6.0 | Creado. 14 de 14 pasos |
| Windows sobre Wine 9, Python 3.12, PyInstaller 6, versión 0.6.0 | Creado. 14 de 14 pasos |
| Windows 11 real, versión 0.5.1 (`dist/Arcalion/Arcalion.exe` del 25 de diciembre) | Creado por Codex. Se abrió con doble clic: ventana nítida, sin textos cortados, con las dos unidades del equipo en la lista. Se cerró con el botón Cerrar y el proceso terminó. No se inició ninguna búsqueda ni se pulsaron los modos. Es anterior a la versión 0.6.0 |
| Windows 11 real, versión 0.6.0 | Pendiente: ejecutar `python build.py` |
| Windows Server 2025 real, Python 3.13, versión 0.6.0, en GitHub | Creado. 14 de 14 pasos |
| macOS 26 real con procesador Apple, Python 3.13, versión 0.6.0, en GitHub | Creado. 14 de 14 pasos |
| Ubuntu 22.04, Python 3.13, versión 0.6.0, en GitHub | Creado. 14 de 14 pasos |
| macOS con procesador Intel | Pendiente. El paquete de GitHub es solo para procesadores Apple |
| Linux anterior a Ubuntu 22.04 | Pendiente |

Comprobar que se elige el programa correcto no equivale a probar la elevación: la ventana de permiso de Windows solo se puede revisar a mano. Tampoco se ha probado la reacción de ningún antivirus.

## Interfaz

Revisada con capturas en Linux a 1080 × 720, y a 1366 × 768 con escala del 150 %. Antes, en ese segundo caso, la ventana era más alta que la pantalla. No se ha probado con lectores de pantalla. En el Windows real se confirmó que los botones de Arcalion no aparecen en la información de accesibilidad del sistema: es un límite de Tk 8.6.

La vista previa se probó con fotos JPEG (normales, progresivas, en grises, giradas, cortadas y dañadas), PNG, GIF, BMP, textos, documentos, 300 archivos con bytes alterados al azar, medidas imposibles y archivos comprimidos que se expanden a cientos de megas. No admite JPEG en CMYK ni PNG entrelazado.

## Discos virtuales

Cada disco se creó con las herramientas reales de su formato y contiene 9 archivos: 7 borrados y 2 conservados. Se compara el contenido exacto mediante SHA-256.

| Simulación | Contenido recuperado | Observaciones |
|---|---|---|
| Borrado en NTFS, exFAT, ext3 y ext4 | 9 de 9 | Con nombre y carpeta |
| Borrado en FAT12, FAT16 y FAT32 | 9 de 9 | Los nombres cortos pierden la primera letra |
| Borrado en ext2 | 9 de 9 | Nivel Completo, sin nombre |
| Formateo rápido de FAT32, exFAT y NTFS | 9 de 9 | Nivel Completo |
| Tres particiones, con y sin su tabla | 27 de 27 | |
| Arranque destruido en FAT32, exFAT y NTFS | 9 de 9 | |
| NTFS comprimido y fragmentado | 2 de 2 | |
| Espacio ocupado después de borrar | Solo lo que no se ocupó | Lo demás se marca como «Mala» |
| Disco sin formato reconocible, 34 tipos de archivo | 34 de 34 | TXT, CSV y HTML se marcan «Regular» |

Las pruebas automatizadas incluyen además archivos partidos en dos y tres trozos, en desorden e intercalados; un bit alterado en distintas partes de un PNG y de un documento; archivos a mitad de sector, desplazados de 1 a 7 bits, invertidos o con bytes cruzados; palabras en tres codificaciones, y la papelera de Windows.

## Campaña de discos aleatorios

100 discos creados al azar en Linux con mkfs y montajes reales: 25 en cada uno de FAT32, exFAT, NTFS y ext4. De 1,000 archivos perdidos, 859 seguían en el disco. Los demás se habían sobrescrito y nadie puede recuperarlos. Un archivo cuenta como recuperado solo si es idéntico byte a byte.

| Situación (20 discos cada una) | Presentes | Arcalion Rápido | Arcalion Completo | PhotoRec | tsk_recover |
|---|---|---|---|---|---|
| Borrado | 180 | 180 | 180 | 164 | 135 |
| Fragmentado y borrado | 180 | 167 | 171 | 126 | 124 |
| Borrado y sobrescrito en parte | 124 | 88 | 124 | 104 | 68 |
| Formateo rápido | 210 | 0 | 210 | 189 | 0 |
| Con 60 sectores vaciados al azar | 165 | 165 | 165 | 146 | 122 |
| **Total** | **859** | **600** | **850 (99.0 %)** | **729** | **449** |

- **Los 9 que faltan** eran archivos fragmentados en exFAT. Al borrarlos se pierde el orden de sus partes, y su formato todavía no se puede reconstruir. El nivel Exhaustivo tampoco los recuperó.
- **Falsos «Buena»: 3**, todos en discos con sectores vaciados: un TXT, un WMV y un XLS a los que les faltaba un tramo. Desde entonces, el tramo vacío de un texto se detecta al guardarlo. En WMV y XLS sigue sin detectarse: esos formatos no lo permiten comprobar.
- **ext4 formateado:** mkfs vació la imagen por completo. No quedaba nada que encontrar.
- El nivel Exhaustivo se ejecutó en 20 de los 100 discos y recuperó lo mismo que el Completo. Su ventaja solo aparece con archivos desplazados o alterados, que esta campaña no incluye.

Los discos eran pequeños, hechos por el propio proyecto y con archivos de prueba conocidos. PhotoRec y tsk_recover se usaron con una sola configuración y resuelven problemas distintos. No se puede concluir que Arcalion sea mejor en discos reales. Para repetirla: `python tests/discos/campana.py carpeta_con_archivos 100 --comparar`.

Otras medidas:

| Medida | Resultado |
|---|---|
| Unir 5 archivos partidos en 2 trozos por disco | 29 de 30 |
| Unir 5 archivos partidos en 3 trozos por disco | 25 de 30 |
| Unir 5 fotos muy parecidas, en desorden | 16 de 30, y 3 uniones equivocadas. Por eso las fotos unidas quedan en «Regular» |
| Velocidad del nivel Completo | Unos 320 MB/s de proceso. Manda la velocidad de la unidad |
| Velocidad del nivel Exhaustivo | Unos 14 MB/s |

## Otras comprobaciones

Fuera de las pruebas automatizadas se comprobó en Linux:

- 275 discos con hasta 1,500 bytes alterados al azar: ninguno detuvo la búsqueda.
- ext4 de 400 MB: 34 de 34 archivos, también con el arranque destruido.
- Btrfs: 29 de 34, y XFS: 31 de 34, solo por contenido.
- NTFS de 2 GB con 20,000 archivos: 34 de 34. Con la versión 0.4.0, la búsqueda rápida tardó 0.5 s y la completa 2.2 s, sin contar la lentitud de un disco real.
- Lectura de dispositivos de bloques y rechazo de un destino en la misma unidad.
- Copia a un disco lleno de verdad y lectura de una carpeta sin permiso.

HFS+ y APFS no se probaron.

## Contraste con herramientas forenses

Comprobado en Linux sobre los mismos discos virtuales:

| Comparación | Resultado |
|---|---|
| Imagen de una unidad frente a GNU ddrescue | Idénticas byte a byte |
| Lectura de E01 creadas con ewfacquire (libewf), sin comprimir, comprimidas y en dos partes | Contenido y MD5 idénticos |
| Nombres y contenido de archivos borrados frente a The Sleuth Kit, en NTFS, FAT16, FAT32 y exFAT | Los mismos 7 de 7 |
| Lo mismo en ext3 y ext4 | Arcalion 7 de 7. The Sleuth Kit (fls y tsk_recover) 0 de 7, porque no consultan el diario |
| Fechas frente a The Sleuth Kit, en NTFS, FAT16, exFAT y ext4 | Todas coinciden |
| 400 imágenes E01 con bytes alterados al azar | Se abren con aviso o se rechazan, sin bloqueos |

Son simulaciones propias. No equivalen a una evaluación independiente.

## Comprobación manual

Usa una carpeta de prueba con copias, nunca tus únicos originales. Anota la fecha, el sistema y el resultado.

### En todos los sistemas

1. Ejecuta `python -m unittest discover -s tests -v`.
2. Ejecuta `python -m arcalion` y pulsa **Copiar una carpeta**. El texto debe verse nítido y sin recortes, también al reducir la ventana.
3. Elige una carpeta con muchos archivos. La ventana debe responder mientras lee la lista.
4. Busca una palabra con tilde sin escribir la tilde. Debe aparecer.
5. Con el filtro activo, pulsa **Quitar resultados** y después **Limpiar filtro**. Lo que estaba oculto debe seguir seleccionado.
6. Guarda y abre la carpeta con **Abrir carpeta**. Abre varios archivos y el informe CSV.
7. Repite con un archivo grande y pulsa **Cancelar**. No debe quedar una copia incompleta.
8. Guarda en una memoria USB pequeña hasta llenarla. Deben guardarse los archivos que quepan y los demás aparecer como fallos.
9. Desconecta una memoria USB de prueba durante la copia. Los archivos restantes deben aparecer como fallos.

### Recuperación, con una memoria USB que no contenga nada importante

1. Copia en ella fotos, documentos y un video. Expúlsala y vuelve a conectarla.
2. Borra algunos archivos, sin enviarlos a la papelera. Expúlsala y vuelve a conectarla.
3. Con el nivel Rápido, pulsa **Recuperar**. Deben aparecer con estado «Buena».
4. Intenta guardar en la misma memoria. Arcalion debe impedirlo.
5. Guarda en el disco del equipo y abre cada archivo.
6. Haz un formateo rápido y repite con el nivel **Completo**.
7. Desconecta la memoria durante una búsqueda. Debe aparecer un mensaje claro.
8. Elige **Exhaustivo**. Debe avisar del tiempo antes de empezar. Cancela a mitad: debe conservar lo encontrado.
9. Vuelve al inicio y cambia entre **Normal** y **Forense**.

### Trabajo forense, con la misma memoria USB de prueba

1. Cambia a **Forense**. Rellena **Datos del caso**, escribe una palabra a buscar y pulsa **Crear imagen**, con destino en otra unidad.
2. Abre `informe.html` y comprueba el número de serie de la memoria.
3. Pulsa **Buscar en la imagen**, guarda los archivos y anota el sello.
4. Pulsa **Verificar expediente** y elige `custodia.jsonl`. Debe estar íntegro y con el mismo sello.
5. Cambia una letra de `informe.html` y verifica otra vez. Debe avisar.
6. Desconecta la memoria mientras se crea una imagen. Debe conservar una imagen incompleta.

### Windows

- Ejecuta `python build.py`. Los 14 pasos deben aparecer como «bien».
- Abre `dist\Arcalion\Arcalion.exe` con doble clic. Comprueba el icono, que el texto se ve nítido y que se cierra.
- Haz doble clic en `Arcalion.pyw`. Al recuperar, debe pedir permiso de administrador, abrirse de nuevo y empezar solo.
- La ubicación inicial debe ser tu carpeta Documentos real, también si está en OneDrive o en otra unidad.
- Guarda un archivo que esté abierto en Word. Debe copiarse o mostrar un motivo claro.
- Elige C:\Windows\System32 como origen y consulta los avisos sin guardar nada.
- Prueba con la escala de pantalla al 150 %.

### macOS

- Ejecuta `python3 build.py`, abre `dist/Arcalion.app` y autorízala si el sistema la bloquea.
- Pulsa **Recuperar** sin permiso: debe mostrar la orden `sudo` con la ruta de la aplicación.
- Al elegir Documentos o Escritorio, el sistema puede pedir permiso. Si lo rechazas, debe aparecer un error o un aviso, no una lista vacía sin explicación.
- Comprueba que las casillas ☑ ☐ ◩ se ven bien.

### Linux

- La ubicación inicial debe ser la que indique `xdg-user-dir DOCUMENTS`.
- Prueba con una unidad exFAT o FAT como destino.
