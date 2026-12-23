# Validación por sistema

## Pruebas automatizadas

Resultados del 23 de diciembre de 2026, versión 0.2.0.

| Entorno | Resultado |
|---|---|
| Linux, Python 3.10, 3.12 y 3.14 con pantalla virtual | 58 pruebas, 1 omitida por ser exclusiva de Windows |
| Python 3.12 para Windows sobre Wine 9 | 58 pruebas, 3 omitidas: 2 de enlaces simbólicos y 1 exclusiva de Linux |
| Windows real | Pendiente |
| macOS | Pendiente |

Wine imita Windows, pero no lo sustituye. No permite comprobar OneDrive, antivirus, pantallas con escala ni unidades USB.

También se comprobó en Linux, fuera de las pruebas automatizadas, una copia a un disco lleno de verdad y la lectura de una carpeta sin permiso.

## Comprobación manual

Usa una carpeta de prueba con copias, nunca tus únicos originales. Anota la fecha, el sistema y el resultado.

### En todos los sistemas

1. Ejecuta `python -m unittest discover -s tests -v`.
2. Ejecuta `python -m arcalion`. El texto debe verse nítido y sin recortes, también al reducir la ventana.
3. Elige una carpeta grande. La ventana debe responder mientras lee la lista.
4. Busca una palabra con tilde sin escribir la tilde. Debe aparecer.
5. Con el filtro activo, pulsa **Quitar resultados** y después **Limpiar filtro**. Lo que estaba oculto debe seguir seleccionado.
6. Guarda y abre la carpeta con **Abrir carpeta**. Abre varios archivos y el informe CSV.
7. Repite con un archivo grande y pulsa **Cancelar**. No debe quedar una copia incompleta.
8. Guarda en una memoria USB pequeña hasta llenarla. Deben guardarse los archivos que quepan y los demás aparecer como fallos.
9. Desconecta una memoria USB de prueba durante la copia. Los archivos restantes deben aparecer como fallos.

### Windows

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
