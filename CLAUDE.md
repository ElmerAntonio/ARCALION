# Arcalion

**Tus datos merecen volver.**

## Contexto

Arcalion es una aplicación de escritorio en español. El usuario quiere una experiencia muy intuitiva, con control sobre qué archivos conservar y pocas preguntas. El flujo previsto es elegir origen, seleccionar y guardar. El proyecto vive en esta carpeta de Documentos.

La primera versión trabaja con archivos y carpetas que el sistema operativo ya puede leer. No reconstruye particiones ni recupera contenido eliminado o físicamente ilegible. Comunica estos límites con claridad. No prometas compatibilidad universal ni recuperación garantizada.

## Estado actual

- Python 3.10 o posterior y Tkinter, sin dependencias externas para ejecutar.
- arcalion/core.py contiene el catálogo, la copia verificada y el informe CSV.
- arcalion/ui.py contiene la interfaz, los filtros y la selección.
- arcalion/__main__.py permite ejecutar la aplicación.
- tests/test_core.py contiene tres pruebas de catálogo, copia, cancelación y conservación de destinos.
- README.md documenta el uso y los límites. Se comprobó el arranque de la interfaz en Windows. La interfaz aún requiere pruebas en macOS y Linux.

## Cómo trabajar

1. Lee el código y ejecuta python -m unittest discover -s tests -v antes de cambiarlo.
2. Haz cambios pequeños y verificables. Añade pruebas de regresión para los errores que encuentres.
3. Conserva los originales y evita sobrescribir archivos de destino. Usa carpetas temporales de prueba.
4. Actualiza README.md cuando cambie el comportamiento visible.
5. Al finalizar, resume cambios, pruebas, límites y tareas pendientes. No publiques nada en GitHub sin autorización del propietario.

## Próximas prioridades

1. Revisar la experiencia con catálogos grandes. Evitar que la interfaz se bloquee al mostrar o filtrar miles de archivos.
2. Mejorar los avisos de lectura. Mostrar qué carpetas no se pudieron listar y permitir consultar los detalles sin interrumpir al usuario.
3. Revisar la selección cuando hay filtros. Hacer evidente si una acción afecta a los resultados visibles o a todo el catálogo.
4. Mejorar la cancelación y los informes. Probar interrupciones, destinos sin espacio, nombres repetidos y archivos que cambian durante la copia.
5. Revisar la carpeta predeterminada de Documentos en cada sistema, incluidas ubicaciones redirigidas.
6. Añadir pruebas automatizadas para los casos anteriores y documentar una validación manual en Windows, macOS y Linux.

## Criterios de experiencia

- Español claro y mensajes breves.
- Selección individual, por carpeta y total.
- Guardado en una carpeta nueva por defecto.
- Confirmaciones solo cuando una decisión pueda afectar los archivos del usuario.
- Mostrar resultados reales y distinguir copia verificada, fallo y cancelación.
