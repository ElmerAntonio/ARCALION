# Instrucciones para asistentes de IA

Lee [CLAUDE.md](CLAUDE.md) y [CONTRIBUTING.md](CONTRIBUTING.md) antes de cambiar nada. Valen para cualquier asistente: Codex, Claude, Copilot, Gemini u otro.

Lo esencial:

1. Trabaja en una rama y abre un pull request. No escribas en `main`.
2. Un solo tema por pull request. Elige una [tarea abierta](https://github.com/ElmerAntonio/ARCALION/issues).
3. Ejecuta `python -m unittest discover -s tests` y añade una prueba que falle sin tu cambio.
4. No afirmes que una prueba pasó si no la ejecutaste. Indica qué asistente hizo el trabajo.
5. Nunca uses unidades reales ni datos personales para probar.
6. No publiques versiones ni cambies la licencia. Eso lo decide el propietario.
