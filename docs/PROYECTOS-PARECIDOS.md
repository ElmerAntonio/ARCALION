# Proyectos parecidos

Consultado el 25 de diciembre de 2026. Las estrellas de GitHub son una idea aproximada de su uso, no de su calidad. No se probaron todos: solo PhotoRec y The Sleuth Kit se compararon con Arcalion, en discos virtuales pequeños (ver [VALIDACION.md](../VALIDACION.md)).

| Proyecto | Licencia | En qué destaca |
|---|---|---|
| [TestDisk y PhotoRec](https://github.com/cgsecurity/testdisk) | GPL v2 | La referencia: repara particiones y reconoce más de 480 extensiones. Se usa desde la terminal |
| [Autopsy y The Sleuth Kit](https://github.com/sleuthkit/autopsy) | Apache 2.0 (Autopsy) | Plataforma completa de análisis forense |
| [RecoverPy](https://github.com/PabloLec/RecoverPy) (1,804 estrellas) | GPL v3 | Busca texto borrado o sobrescrito en Linux, desde la terminal |
| [Digler](https://github.com/ostafen/digler) (1,515 estrellas) | MIT | Búsqueda por contenido con complementos, en Go, con terminal y ventana |
| [OpenSuperClone](https://github.com/ISpillMyDrink/OpenSuperClone) (321 estrellas) | GPL v2 | Clonar discos con daños físicos |

## Cuándo conviene otra herramienta

- **Disco con daños físicos:** primero una copia con GNU ddrescue u OpenSuperClone, o un laboratorio.
- **Formato de archivo poco común:** PhotoRec reconoce muchos más.
- **Tabla de particiones rota que quieres reparar:** TestDisk. Arcalion solo lee, no repara discos.
- **Investigación formal:** Autopsy u otra herramienta que acepte el tribunal o el perito.

## Qué aprendió Arcalion de ellos

| Lo que hacen bien | Aquí |
|---|---|
| Explicar qué es y mostrarlo en la primera pantalla (RecoverPy, Digler) | Frase, captura y advertencia al inicio del README |
| Reconocer que el proyecto es joven (Digler) | Aviso de estado y VALIDACION.md |
| Mostrar si las pruebas pasan (RecoverPy) | Insignia y pruebas en Windows, macOS y Linux |
| Señalar trabajos concretos para colaborar y dar imágenes públicas de prueba (Digler) | Tabla «Dónde ayudar» y enlaces en CONTRIBUTING.md |
| Documentar problemas conocidos (Autopsy) | Límites en la guía y en VALIDACION.md |

El código de Arcalion no se copió de estos proyectos.
