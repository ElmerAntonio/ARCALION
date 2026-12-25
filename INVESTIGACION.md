# Investigación: cómo se recuperan los datos

Qué métodos existen, en qué se diferencian y cuáles usa Arcalion. Consultado el 23 de diciembre de 2026.

La columna «Lectura» de las fuentes indica hasta dónde se leyó cada una. No es una revisión sistemática: se buscó hasta poder decidir qué programar. Los porcentajes ajenos describen los equipos de cada estudio, no el tuyo.

## Métodos antiguos y actuales

| Método | Desde | Cómo funciona | Qué logra | Dónde falla | En Arcalion |
|---|---|---|---|---|---|
| Leer el sistema de archivos | Herramientas clásicas | Lee los registros que quedan tras borrar | Nombre, carpeta, fechas y archivos fragmentados | Registros reutilizados o destruidos | Los tres niveles |
| Leer el diario | ext3 y ext4 | Recupera copias anteriores de los registros | Archivos que ext4 ya vació de su índice | El diario guarda poco tiempo | Los tres niveles |
| Buscar inicio y final | Años 90. Foremost, 2001 | Busca la marca inicial y la final de cada formato | Archivos sin registro | Mezcla datos ajenos y no une fragmentos | No se usa solo |
| Medir la estructura | PhotoRec, 2002 | Interpreta el formato para saber dónde acaba | Tamaño exacto | Supone que el archivo está seguido | Completo y Exhaustivo |
| Unir dos fragmentos | Garfinkel, 2007 | Prueba huecos y valida cada resultado | Archivos en dos partes | Coste alto con más partes | Superado por el siguiente |
| Unir varios fragmentos | SmartCarving, 2008 y 2009 | Localiza dónde se rompe y elige el trozo que mejor continúa | Varias partes, también desordenadas | Fotos muy parecidas entre sí | Completo y Exhaustivo |
| Validar durante la lectura | 2021 en adelante | Decodifica bloque a bloque y se detiene al romperse | Encuentra el corte con mucha precisión | Hay que programar cada formato | PNG, JPEG, ZIP y GZIP |
| Corregir bits | Teoría de códigos | Deduce el bit alterado con la suma de control | Repara un archivo ilegible por un bit | Dos bits en el mismo bloque no tienen solución única | PNG, ZIP, Word, Excel y similares |
| Buscar bit a bit | Peritaje | Prueba cada byte y cada desplazamiento | Datos fuera de lugar, invertidos o cruzados | Muy lento | Exhaustivo |
| Clasificar con redes neuronales | FiFTy, 2019 | Adivina el tipo de cada trozo | Orienta la búsqueda | Se equivoca, y exige dependencias grandes | No |
| Leer restos magnéticos | Hipótesis de 1996 | Busca huellas de lo sobrescrito | En la práctica, nada útil | Ver «Lo que no es posible» | No |

## Qué dicen los estudios

**Conviene combinar métodos.** Una comparación de 2026 con 40 imágenes de disco concluye que los registros y el contenido se complementan: cada vía encuentra cosas que la otra pierde [1]. También avisa de que hay que declarar cómo se decide que un archivo está «recuperado». Aquí la regla es estricta: el contenido debe ser idéntico, byte a byte.

**La fragmentación es poco común, pero afecta a lo importante.** Un estudio de 220 portátiles halló fragmentado el 4.4 % de los archivos que podían estarlo. En los archivos de correo de Outlook era el 35.8 % [2]. Casi la mitad de los fragmentados tenía partes en desorden, así que buscar solo hacia adelante no basta. Por eso Arcalion también busca hacia atrás.

**Una foto JPEG delata sus cortes.** Al decodificarla por partes, casi siempre se detecta el punto de rotura dentro de los 4 KB siguientes [3]. Pero JPEG no tiene suma de control: que una unión se decodifique no demuestra que sea la foto original. Por eso Arcalion la marca «Regular» y pide abrirla.

**La suma de control de PNG permite ir más lejos.** Scalpel3 la usa para comprobar uniones [4]. Arcalion hace lo mismo, y además la usa para corregir un bit.

## Lenguajes de programación

| Lenguaje | Ejemplos | A favor | En contra |
|---|---|---|---|
| C | Foremost, PhotoRec, Scalpel3, The Sleuth Kit | El más rápido | Un disco dañado puede provocar fallos de memoria |
| C++ | bulk_extractor | Muy rápido y con hilos | Los mismos riesgos y más difícil de mantener |
| Rust | Partes nuevas de herramientas forenses | Velocidad cercana a C, con memoria segura | Hay que compilar para cada sistema |
| Python | Volatility 3, Arcalion | Claro, portátil y sin fallos de memoria propios | Lento al procesar byte a byte |

**Decisión: seguir en Python.** Las operaciones pesadas (buscar patrones, sumas de control y descompresión) ya se ejecutan en C dentro de Python. En las pruebas, el nivel Completo procesó unos 320 MB por segundo, más de lo que entrega un disco mecánico o una memoria USB: ahí el límite es la unidad. El Exhaustivo procesó unos 14 MB por segundo. Si algún día hay que acelerarlo, el candidato es pasar solo `bits.py` y `validators.py` a Rust.

## Lo que no es posible

- **Datos sobrescritos.** Un estudio con microscopio de fuerza magnética acertó un bit aislado con 87 % de probabilidad en un disco nuevo y 56 % en uno usado. Un kilobit completo tenía una probabilidad del orden de 10⁻⁶² [5]. Ningún programa puede leer eso: el disco solo entrega el dato nuevo.
- **SSD con TRIM.** El sistema avisa al disco de qué se borró, y este puede vaciarlo en segundos [6]. Después entrega ceros, aunque se use un bloqueador de escritura.
- **Cifrado sin clave.** El contenido es indistinguible del azar.
- **Daño físico.** Requiere un laboratorio.

## Empaquetado y sistemas

Consultado el 25 de diciembre de 2026.

| Hallazgo | Qué cambió en Arcalion |
|---|---|
| En Linux, el paquete altera `LD_LIBRARY_PATH` y los programas que abre la heredan [7] | `lsblk`, `df` y `xdg-open` reciben un entorno limpio |
| Desde PyInstaller 6.9, reabrir el mismo programa requiere avisar con `PYINSTALLER_RESET_ENVIRONMENT` [7] | Se avisa al pedir permiso de administrador. Se exige PyInstaller 6.9 o posterior |
| Sin consola en Windows no hay salida de errores [7] | Un fallo interno se muestra en un mensaje, en vez de pasar inadvertido |
| UPX se usa solo si está instalado, y puede romper bibliotecas [8] | Se desactiva: el resultado no depende del equipo |
| En Linux conviene compilar en la versión más antigua que se quiera admitir [8] | Se indica en docs/GUIA.md |
| En macOS se firma de forma local si no hay identidad [8]. Un programa sin notarizar exige autorizarlo a mano [9] | Se explica en docs/GUIA.md. No se intenta evitar el aviso |
| Tk 9.1 añade soporte para lectores de pantalla [10] | Pendiente: los Python probados aquí traen Tk 8.6 o 9.0 |

**Vista previa.** Tk solo abre PNG, GIF y PPM, no JPEG, y decodifica en el hilo de la ventana. Una biblioteca como Pillow añadiría una dependencia escrita en C que procesaría datos dañados o preparados para atacar. Por eso se escribió un decodificador propio en Python que lee solo los primeros coeficientes de cada bloque JPEG: basta para una imagen a 1/8, 1/4 o 1/2 de su tamaño. Frente a Pillow, la diferencia media fue de 2 a 5 niveles de 255 en las fotos de prueba. Una foto de 12 megapíxeles tardó cerca de 1 segundo, y un PNG del mismo tamaño, 6.5 segundos.

## Resultados propios

Ver «Campaña de discos aleatorios» en VALIDACION.md. Se midió con discos creados para esto. No es una evaluación independiente, ni permite afirmar que Arcalion supere a otras herramientas en discos reales.

## Fuentes

| N.º | Fuente | Lectura |
|---|---|---|
| 1 | [Comparación de herramientas de recuperación, arXiv 2612.13225](https://arxiv.org/abs/2612.13225) | Consultada mediante un resumen automático de la página |
| 2 | [Van der Meer, Jonker y Van den Bos, 2021. Fragmentación en 220 portátiles](https://www.cs.ou.nl/members/hugo/papers/dfrws-apac20.pdf) | Consultada mediante un resumen automático del PDF |
| 3 | [Validación de JPEG, DFRWS EU 2024](https://www.cs.ou.nl/members/hugo/papers/dfrws-eu24.pdf) | Consultada mediante un resumen automático del PDF |
| 4 | [Scalpel3, arXiv 2608.20363](https://arxiv.org/pdf/2608.20363) | Consultada en parte |
| 5 | Wright, Kleiman y Sundhar, 2008. *Overwriting Hard Drive Data* | Consultada mediante un resumen automático del PDF |
| 6 | King y Vidas, DFRWS 2011. *Empirical analysis of solid state disk data retention* | Solo resumen de buscador |
| 7 | [PyInstaller 6.22.3, problemas frecuentes](https://pyinstaller.org/en/stable/common-issues-and-pitfalls.html) | Consultada mediante un resumen automático de la página |
| 8 | [PyInstaller, uso](https://pyinstaller.org/en/stable/usage.html) | Consultada mediante un resumen automático de la página |
| 9 | [Apple, abrir aplicaciones de forma segura](https://support.apple.com/en-au/102445) | Solo resumen de buscador |
| 10 | [Tk 9.1, manual de accessible](https://dyn.manpages.debian.org/experimental/tk9.1-doc/accessible.3tk.en.html) | Solo resumen de buscador |
| | Garfinkel, 2007. *Carving contiguous and fragmented files with fast object validation* | Solo resumen de buscador |
| | Pal y Memon, 2009. *The evolution of file carving* | Solo resumen de buscador |
| | Dewald y Seufert, 2017. *AFEIC: Advanced forensic Ext4 inode carving* | Solo resumen de buscador |
| | [FiFTy, arXiv 1908.06148](https://arxiv.org/abs/1908.06148) | Solo resumen de buscador |
| | [bulk_extractor y lenguajes, arXiv 2208.01639](https://arxiv.org/abs/2208.01639) | Solo resumen de buscador |
| | Getreu y Maennel, 2019. Seguridad de memoria en herramientas forenses, JDFSL | Solo resumen de buscador |
| | Historia de Foremost, PhotoRec y Scalpel: Wikipedia y Forensics Wiki | Solo resumen de buscador |

No se leyó ningún artículo completo de principio a fin. Antes de citarlos en un peritaje o un trabajo académico, consulta los originales.
