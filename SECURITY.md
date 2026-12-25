# Seguridad

Arcalion lee datos que pueden estar dañados o preparados para atacar, y a menudo se ejecuta con permiso de administrador. Por eso los avisos de seguridad importan mucho.

## Cómo avisar

**No abras una incidencia pública.** Usa [Report a vulnerability](https://github.com/ElmerAntonio/ARCALION/security/advisories/new), que es privado. Si no aparece esa opción, abre una incidencia que solo diga que necesitas un contacto privado, sin detalles.

Incluye la versión, el sistema, qué ocurre y cómo repetirlo. No adjuntes datos personales ni imágenes de discos reales: basta un archivo creado para la prueba.

El proyecto lo mantiene una sola persona en su tiempo libre. No puede prometer un plazo, pero los avisos de seguridad van primero.

## Qué interesa especialmente

- Que Arcalion escriba en la unidad que recupera o sobrescriba un archivo.
- Que una imagen o un archivo manipulado ejecute código, escriba fuera del destino o agote la memoria.
- Que el expediente se pueda alterar sin que la verificación lo detecte. La guía explica el límite conocido: hay que anotar el sello fuera del equipo.

## Versiones con soporte

Solo la más reciente.

## Descargas

Descarga Arcalion únicamente desde este repositorio. Los paquetes no están firmados, así que Windows y macOS mostrarán un aviso.
