"""Prueba de la admision de una fuente impresa (encargo 26).

Antes este archivo era un SCRIPT a nivel de modulo: se ejecutaba al importar (durante la
coleccion de pytest), escribia en `src/systems/genealogia/evals/` e imprimia. Ahora es una
prueba real y hermética: el archivo vive en `tmp_path` y no deja efectos fuera de ahi.
"""

import hashlib

from src.systems.genealogia.grafo_genealogia import admision
from src.systems.genealogia.ontologia import CategoriaFuente

_TEXTO = (
    "ACTA DE NACIMIENTO: Juan Perez, nacido el 10 de octubre de 1955 en Lima, "
    "hijo de Luis Perez y Maria Gomez."
)


def test_admision_impreso(tmp_path):
    archivo = tmp_path / "EJEMPLO_impreso_1955.txt"
    archivo.write_text(_TEXTO, encoding="utf-8")

    resultado = admision({"input_file": str(archivo)})

    assert resultado["categoria"] == CategoriaFuente.IMPRESO
    sha = resultado["sha256"]
    assert len(sha) == 64
    assert all(caracter in "0123456789abcdef" for caracter in sha)
    assert sha == hashlib.sha256(_TEXTO.encode("utf-8")).hexdigest()
    assert _TEXTO in resultado["raw_text"]

