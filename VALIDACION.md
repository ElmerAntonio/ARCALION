# Validación por sistema

## Pruebas automatizadas

Resultados del 23 de diciembre de 2026, versión 0.3.0.

| Entorno | Resultado |
|---|---|
| Linux, Python 3.10, 3.12 y 3.14 con pantalla virtual | 100 pruebas, 2 omitidas por ser exclusivas de Windows |
| Python 3.12 para Windows sobre Wine 9 | 100 pruebas, 3 omitidas: 2 de enlaces simbólicos y 1 exclusiva de Linux |
| Windows real | Pendiente |
| macOS | Pendiente |

Wine imita Windows, pero no lo sustituye. No permite comprobar la lectura directa de unidades, el permiso de administrador, OneDrive, el antivirus ni las pantallas con escala.

## Discos virtuales

Cada disco se creó con las herramientas reales de su formato y contiene 9 archivos: 7 borrados y 2 conservados. Se compara el contenido exacto mediante SHA-256.

| Simulación | Contenido recuperado | Observaciones |
|---|---|---|
| Borrado en NTFS, exFAT, ext3 y ext4 | 9 de 9 | Con nombre y carpeta |
| Borrado en FAT12, FAT16 y FAT32 | 9 de 9 | Los nombres cortos pierden la primera letra |
| Borrado en ext2 | 9 de 9 | Búsqueda profunda, sin nombre |
| Formateo rápido de FAT32, exFAT y NTFS | 9 de 9 | Búsqueda profunda |
| Tres particiones, con y sin su tabla | 27 de 27 | |
| Arranque destruido en FAT32, exFAT y NTFS | 9 de 9 | |
| NTFS comprimido y fragmentado | 2 de 2 | |
| Espacio ocupado después de borrar | Solo lo que no se ocupó | Lo demás se marca como «Mala» |
| Disco sin formato reconocible, 34 tipos de archivo | 31 de 34 | TXT, CSV y HTML no tienen marca que los identifique |

Fuera de las pruebas automatizadas se comprobó en Linux:

- 275 discos con hasta 1,500 bytes alterados al azar: ninguno detuvo la búsqueda.
- ext4 de 400 MB: 34 de 34 archivos, también con el arranque destruido.
- Btrfs: 29 de 34, y XFS: 31 de 34, solo por contenido.
- NTFS de 2 GB con 20,000 archivos: 34 de 34. Búsqueda rápida en 0.5 s y profunda en 2.2 s, sin contar la lentitud de un disco real.
- Lectura de dispositivos de bloques y rechazo de un destino en la misma unidad.
- Copia a un disco lleno de verdad y lectura de una carpeta sin permiso.

HFS+ y APFS no se probaron.

## Comprobación manual

Usa una carpeta de prueba con copias, nunca tus únicos originales. Anota la fecha, el sistema y el resultado.

### En todos los sistemas

1. Ejecuta `python -m unittest discover -s tests -v`.
2. Ejecuta `python -m arcalion` y pulsa **Elegir una carpeta**. El texto debe verse nítido y sin recortes, también al reducir la ventana.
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
3. Pulsa **Recuperar borrados**. Deben aparecer con estado «Buena».
4. Intenta guardar en la misma memoria. Arcalion debe impedirlo.
5. Guarda en el disco del equipo y abre cada archivo.
6. Haz un formateo rápido y repite con **Búsqueda profunda**.
7. Desconecta la memoria durante una búsqueda. Debe aparecer un mensaje claro.

### Windows

- Haz doble clic en `Arcalion.pyw`. Al recuperar, debe pedir permiso de administrador, abrirse de nuevo y empezar solo.
- La ubicación inicial debe ser tu carpeta Documentos real, también si está en OneDrive o en otra unidad.
- Guarda un archivo que esté abierto en Word. Debe copiarse o mostrar un motivo claro.
- Elige C:\Windows\System32 como origen y consulta los avisos sin guardar nada.
- Prueba con la escala de pantalla al 150 %.

### macOS

- Al elegir Documentos o Escritorio, el sistema puede pedir permiso. Si lo rechazas, debe aparecer un error o un aviso, no una lista vacía sin explicación.
- Comprueba que las casillas ☑ ☐ ◩ se ven bien.

### Linux

- La ubicación inicial debe ser la que indique `xdg-user-dir DOCUMENTS`.
- Prueba con una unidad exFAT o FAT como destino.
