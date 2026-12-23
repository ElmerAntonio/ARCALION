# Arcalion

**Tus datos merecen volver.**

## Contexto

Arcalion es una aplicación de escritorio en español. El usuario quiere una experiencia muy intuitiva, con control sobre qué archivos conservar y pocas preguntas. El flujo previsto es elegir origen, seleccionar y guardar. El proyecto vive en esta carpeta de Documentos.

Desde la versión 0.3.0 también recupera archivos borrados leyendo las unidades directamente. El objetivo es recuperar cualquier archivo que siga existiendo en el disco y avisar con claridad cuando no sea posible. No prometas recuperación garantizada.

## Estado actual

Versión 0.3.0. Python 3.10 o posterior y Tkinter, sin dependencias externas para ejecutar.

- arcalion/core.py: catálogo, copia verificada (store) e informe CSV.
- arcalion/recovery/source.py: lectura de discos en modo solo lectura, tolerante a sectores dañados.
- arcalion/recovery/fat.py, exfat.py, ntfs.py, ext.py: un lector por sistema de archivos.
- arcalion/recovery/formats.py: reconoce archivos por contenido, mide su tamaño y detecta daños.
- arcalion/recovery/scan.py: particiones, búsqueda rápida y profunda. Une los resultados.
- arcalion/drives.py: unidades de cada sistema, permiso de administrador y same_drive.
- arcalion/model.py: selección, filtros y recuentos por carpeta. No depende de Tkinter.
- arcalion/folders.py: carpeta Documentos real en cada sistema.
- arcalion/ui.py y theme.py: interfaz oscura. Los hilos de trabajo nunca tocan Tkinter; se comunican por self.events y self.work.
- tests/: 100 pruebas. tests/discos contiene los discos virtuales y crear.sh, que los genera.
- README.md documenta el uso y los límites. VALIDACION.md recoge qué se probó en cada sistema.

Se usa Git solo de forma local. No lo conectes a GitHub sin autorización del propietario.

## Decisiones que conviene mantener

- La lista solo crea filas de las carpetas desplegadas, en bloques de 500. No insertes todo el catálogo en el Treeview.
- Con un filtro activo, casillas y botones afectan solo a lo visible. Los textos deben decirlo.
- La copia usa un nombre .parcial y recibe el definitivo después de verificarse. En macOS y Linux se reserva antes el nombre, porque renombrar reemplaza sin avisar.
- Usa system_path en toda operación de archivos de core.py: permite rutas de más de 260 caracteres en Windows.
- Los archivos de OneDrive son puntos de reanálisis, pero no enlaces. No los excluyas (ver is_link).
- Nunca escribas en la unidad que se recupera. Source abre siempre en modo "rb" y safe_destination impide guardar en ella.
- Los datos de un disco dañado pueden tener cualquier valor. Limita todo tamaño, cantidad o bucle que dependa de ellos.
- Un archivo recuperado con contenido dudoso se guarda como «Con daños», nunca como «Verificado».
- Los colores están en theme.py: fondo negro azulado, verde para la acción principal y azul para la secundaria.
- Un fallo en un archivo o en el informe no detiene los demás.

## Cómo trabajar

1. Lee el código y ejecuta python -m unittest discover -s tests -v antes de cambiarlo.
2. Haz cambios pequeños y verificables. Añade pruebas de regresión para los errores que encuentres.
3. Conserva los originales y evita sobrescribir archivos de destino. Usa carpetas temporales de prueba.
4. Actualiza README.md cuando cambie el comportamiento visible.
5. Al finalizar, resume cambios, pruebas, límites y tareas pendientes. No publiques nada en GitHub sin autorización del propietario.

## Próximas prioridades

1. Completar VALIDACION.md en Windows, macOS y Linux reales, con memorias USB de prueba.
2. Preparar un ejecutable por sistema para usar Arcalion sin instalar Python.
3. Crear la imagen de un disco que falla desde la propia aplicación, para trabajar sobre la copia.
4. Guardar el resultado de una búsqueda profunda para no repetirla.
5. Leer nombres y carpetas en HFS+, APFS, Btrfs y XFS. Hoy solo se busca por contenido.
6. Vista previa de imágenes antes de guardar.
7. Avisar antes de copiar archivos que solo están en la nube.
8. Elegir una licencia. Es decisión del propietario.

## Criterios de experiencia

- Español claro y mensajes breves.
- Selección individual, por carpeta y total.
- Guardado en una carpeta nueva por defecto.
- Confirmaciones solo cuando una decisión pueda afectar los archivos del usuario.
- Mostrar resultados reales y distinguir copia verificada, con daños, fallo y cancelación.
