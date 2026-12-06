"""Consola: fuerza UTF-8 en stdout/stderr para evitar UnicodeEncodeError en Windows (cp1252).

Motivacion (defecto observado en `delegacion.py --json`):
    `print(json.dumps(..., ensure_ascii=False))` con salida no-ASCII revienta en la consola
    cp1252 de Windows: `UnicodeEncodeError: 'charmap' codec can't encode character '\\ufffd'`.
    La causa NO es el modelo ni el circuito de despacho, sino la CODIFICACION de E/S del proceso.

Solucion (patron PEP 528/540): reconfigurar los streams a UTF-8 al arrancar el CLI. Es
idempotente y seguro bajo pipes/redirects (si un stream no expone `reconfigure`, se ignora).
"""

from __future__ import annotations

import sys


def habilitar_utf8() -> None:
    """Reconfigura stdout/stderr a UTF-8 con reemplazo de caracteres no representables.

    No lanza si el stream no soporta `reconfigure` (p.ej. captura de pytest o un stream ya
    envuelto): esos casos no necesitan la correccion.
    """
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="backslashreplace")
        except (ValueError, OSError):
            # Stream sin buffer subyacente o cerrado: no hay nada que reconfigurar.
            continue
