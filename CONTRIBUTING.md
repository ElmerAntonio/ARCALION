# Cómo contribuir

Gracias por querer ayudar. Se aceptan contribuciones en español o en inglés, de personas con cualquier nivel de experiencia.

## Sin programar

**Probar en un equipo real es lo que más falta hace.**

1. Usa una memoria USB que no contenga nada importante.
2. Sigue los pasos de «Comprobación manual» en [VALIDACION.md](VALIDACION.md).
3. Cuenta el resultado con el formulario [Resultado de una prueba](https://github.com/ElmerAntonio/ARCALION/issues/new?template=prueba.yml), también si todo salió bien.

**No subas imágenes de discos reales, archivos recuperados ni informes con datos personales.** Un número de serie, un nombre de archivo o una ruta también pueden identificar a alguien.

También ayuda corregir textos, mejorar la guía o proponer ideas.

## Con código

Antes de un cambio grande, abre una incidencia para comentarlo. Los arreglos pequeños pueden ir directamente.

1. Haz un *fork* y crea una rama.
2. Lee [CLAUDE.md](CLAUDE.md): son las notas de desarrollo, con las decisiones que conviene mantener y su motivo. Sirven igual para personas y para asistentes de IA.
3. Ejecuta las pruebas. No hay que instalar nada:

       python -m unittest discover -s tests

4. Añade una prueba que falle sin tu cambio y pase con él.
5. Actualiza la guía si cambia algo visible, y VALIDACION.md solo con lo que hayas ejecutado de verdad.
6. Abre un *pull request*. Las pruebas se ejecutan solas en Windows, macOS y Linux.

Puedes usar herramientas de IA. Indícalo, revisa el resultado y no afirmes que una prueba pasó si no la ejecutaste.

### Reglas que no se negocian

- Nunca se escribe en la unidad que se recupera ni se sobrescribe un archivo.
- Un resultado dudoso nunca se marca como «Buena» ni «Verificado».
- Todo lo que depende de datos del disco lleva límite de tamaño, memoria y tiempo: pueden estar dañados o ser hostiles.
- Sin dependencias externas para ejecutar.
- No se aceptan funciones para romper cifrados o contraseñas, esconder el programa o esquivar antivirus.
- No se promete recuperación garantizada ni se habla de certificaciones que no existen.

### Dónde ayudar

| Tema | Archivos | Dificultad |
|---|---|---|
| Reconocer un formato de archivo más | arcalion/recovery/formats.py | Baja |
| Vista previa de WEBP o TIFF | arcalion/preview.py | Media |
| Traducir la interfaz al inglés u otros idiomas | arcalion/ui.py | Media |
| Accesibilidad con lectores de pantalla | arcalion/theme.py | Media |
| Unir fragmentos de PDF, MP4 y JPEG progresivo | arcalion/recovery/validators.py | Alta |
| Guardar y continuar una búsqueda larga | arcalion/recovery/scan.py | Alta |
| Nombres y carpetas en APFS, HFS+, Btrfs o XFS | arcalion/recovery/ | Alta |

### Probar la recuperación

- `tests/discos/crear.sh` crea los discos virtuales de las pruebas.
- `tests/discos/campana.py` crea discos al azar en Linux y mide cuánto se recupera.
- Hay imágenes públicas para comparar herramientas, por ejemplo en [NIST CFReDS](https://www.cfreds.nist.gov/) y [Digital Corpora](https://digitalcorpora.org/). Arcalion todavía no se ha medido con ellas: sería una gran contribución.

## Licencia de las contribuciones

Al enviar un cambio aceptas que se publique bajo la [GPL, versión 3 o posterior](LICENSE), y confirmas que tienes derecho a hacerlo.
