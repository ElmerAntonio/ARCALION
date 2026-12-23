# Arcalion

**Tus datos merecen volver.**

## Contexto

Arcalion es una aplicación de escritorio en español. El usuario quiere una experiencia muy intuitiva, con control sobre qué archivos conservar y pocas preguntas. El flujo previsto es elegir origen, seleccionar y guardar. El proyecto vive en esta carpeta de Documentos.

La primera versión trabaja con archivos y carpetas que el sistema operativo ya puede leer. No reconstruye particiones ni recupera contenido eliminado o físicamente ilegible. Comunica estos límites con claridad. No prometas compatibilidad universal ni recuperación garantizada.

## Estado actual

Versión 0.2.0. Python 3.10 o posterior y Tkinter, sin dependencias externas para ejecutar.

- arcalion/core.py: catálogo, avisos, copia verificada e informe CSV.
- arcalion/model.py: selección, filtros y recuentos por carpeta. No depende de Tkinter.
- arcalion/folders.py: carpeta Documentos real en cada sistema y apertura de carpetas.
- arcalion/ui.py: interfaz. Los hilos de trabajo nunca tocan Tkinter; se comunican por self.events y self.work.
- arcalion/__main__.py: punto de entrada.
- tests/: 58 pruebas de núcleo, modelo, carpetas e interfaz.
- README.md documenta el uso y los límites. VALIDACION.md recoge qué se probó en cada sistema.

## Decisiones que conviene mantener

- La lista solo crea filas de las carpetas desplegadas, en bloques de 500. No insertes todo el catálogo en el Treeview.
- Con un filtro activo, casillas y botones afectan solo a lo visible. Los textos deben decirlo.
- La copia usa un nombre .parcial y recibe el definitivo después de verificarse. En macOS y Linux se reserva antes el nombre, porque renombrar reemplaza sin avisar.
- Usa system_path en toda operación de archivos de core.py: permite rutas de más de 260 caracteres en Windows.
- Los archivos de OneDrive son puntos de reanálisis, pero no enlaces. No los excluyas (ver is_link).
- Un fallo en un archivo o en el informe no detiene los demás.

## Cómo trabajar

1. Lee el código y ejecuta python -m unittest discover -s tests -v antes de cambiarlo.
2. Haz cambios pequeños y verificables. Añade pruebas de regresión para los errores que encuentres.
3. Conserva los originales y evita sobrescribir archivos de destino. Usa carpetas temporales de prueba.
4. Actualiza README.md cuando cambie el comportamiento visible.
5. Al finalizar, resume cambios, pruebas, límites y tareas pendientes. No publiques nada en GitHub sin autorización del propietario.

## Próximas prioridades

1. Completar VALIDACION.md en Windows, macOS y Linux reales, con unidades USB y FAT o exFAT.
2. Adaptar nombres que el destino no admite, por ejemplo «12:30.jpg» de Linux o macOS a exFAT. Hoy se anotan como fallo.
3. Avisar antes de guardar cuando haya archivos que solo están en la nube y deban descargarse.
4. Valorar ordenar por tamaño o fecha, y una vista previa de imágenes.
5. Preparar un ejecutable por sistema para usar Arcalion sin instalar Python.
6. Elegir una licencia. Es decisión del propietario.

## Criterios de experiencia

- Español claro y mensajes breves.
- Selección individual, por carpeta y total.
- Guardado en una carpeta nueva por defecto.
- Confirmaciones solo cuando una decisión pueda afectar los archivos del usuario.
- Mostrar resultados reales y distinguir copia verificada, fallo y cancelación.
