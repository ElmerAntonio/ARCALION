# Prueba Arcalion en tu equipo

Arcalion es gratuito y libre para que cualquiera pueda recuperar sus archivos. Para confiar en él hace falta saber cómo funciona con memorias USB reales, y ahí puedes ayudar. No necesitas programar.

[English summary below](#in-english).

## Qué necesitas

- Una memoria USB **sin nada importante**. Todo lo que tenga puede perderse.
- Una computadora con Windows 10 u 11, macOS con procesador Apple, o Ubuntu 22.04 o posterior, en la que tengas permiso de administrador.
- Unos diez archivos de prueba que no sean personales: fotos de paisajes, un PDF, un documento de Word, un video corto. Guarda también una copia en la computadora para comparar.

No uses la memoria de otra persona ni una que haya guardado documentos privados. Arcalion también puede encontrar archivos borrados hace tiempo.

## Primera prueba: archivos borrados

1. Descarga el programa de tu sistema desde [Releases](https://github.com/ElmerAntonio/ARCALION/releases), guárdalo **en la computadora, no en la memoria**, y descomprímelo entero.
2. Copia los archivos de prueba en la memoria. Expúlsala y vuelve a conectarla.
3. Borra cinco archivos de la memoria sin enviarlos a la papelera. En Windows y en Ubuntu, selecciónalos y pulsa Mayús + Supr. En macOS, pulsa Opción + Comando + Borrar. Expúlsala y vuelve a conectarla.
4. Abre Arcalion. El programa no está firmado y el sistema mostrará un aviso. Si tu antivirus lo bloquea, no lo desactives: cuéntalo en el resultado, porque también es útil.
5. Elige el nivel **Rápido**, busca tu memoria en la lista y pulsa **Recuperar**. Comprueba el nombre y el tamaño para no elegir otra unidad. Windows pedirá permiso de administrador; en macOS y Ubuntu, Arcalion muestra la orden que debes usar.
6. Anota cuántos de los cinco aparecen y con qué estado: Buena, Regular o Mala.
7. Guárdalos en una carpeta de la computadora. Ábrelos y compáralos con tus copias.
8. Repite la búsqueda con el nivel **Completo** y anota cuánto tarda.

No hace falta usar el nivel Exhaustivo: puede tardar muchas horas.

## Cuenta el resultado

Rellena el formulario [Resultado de una prueba](https://github.com/ElmerAntonio/ARCALION/issues/new?template=prueba.yml). Necesitas una cuenta gratuita de GitHub. **Si algo falló, cuéntalo igual**: es lo que más ayuda a mejorar.

El formulario es público. No escribas nombres, números de serie ni rutas de carpetas, y no subas los archivos recuperados. Si añades una captura, revisa que no muestre nada personal.

Los resultados se reúnen en [Pruebas con unidades reales](../VALIDACION.md#pruebas-con-unidades-reales), con un enlace al formulario de cada uno.

## Si quieres probar más

En [Comprobación manual](../VALIDACION.md#comprobación-manual) hay pruebas de formateo rápido, desconexión durante la búsqueda y modo Forense. Antes de formatear, comprueba dos veces que elegiste la memoria de prueba: formatear otra unidad borraría sus archivos.

## In English

Arcalion is free and open source, and it still needs testing on real USB drives. The interface is in Spanish.

1. Use a USB drive with **nothing important** on it, and about ten non-personal files. Keep a copy of them on your computer.
2. Download the build for your system from [Releases](https://github.com/ElmerAntonio/ARCALION/releases) to your computer, not to the USB drive.
3. Copy the files to the drive, eject it and reconnect it. Permanently delete five of them (not to the trash), then eject and reconnect again.
4. In Arcalion choose **Rápido** (quick), find the USB drive, check its name and size, and press **Recuperar** (recover). Save the files to your computer and compare them with your copies.
5. Repeat with **Completo** (full), then [report the result](https://github.com/ElmerAntonio/ARCALION/issues/new?template=prueba.yml), even if it failed. English is welcome.

Reports are public: leave out personal data, serial numbers and recovered files.
