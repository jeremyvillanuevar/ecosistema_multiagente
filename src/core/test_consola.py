import sys

from src.core import consola
from src.core.consola import habilitar_utf8


def test_habilitar_utf8_es_seguro_sin_reconfigure():
    """No debe lanzar si el stream no soporta `reconfigure` (p.ej. stream ya envuelto)."""

    class _StreamSinReconfigure:
        pass

    originales = consola.sys.stdout, consola.sys.stderr
    consola.sys.stdout = _StreamSinReconfigure()
    consola.sys.stderr = _StreamSinReconfigure()
    try:
        habilitar_utf8()
    finally:
        consola.sys.stdout, consola.sys.stderr = originales


def test_habilitar_utf8_fija_codificacion_utf8():
    """Tras habilitarlo, los streams reales quedan en UTF-8 (o no exponen `reconfigure`)."""
    habilitar_utf8()
    for stream in (sys.stdout, sys.stderr):
        encoding = getattr(stream, "encoding", None)
        if encoding is not None:
            assert encoding.lower().replace("-", "") == "utf8"
