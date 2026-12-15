"""Prueba guardiana de la base REAL (encargo 26, Bloque 1).

Cuatro pruebas hermeticas (sin red y sin despachos) que verifican que la guardia del
`conftest.py` de la raiz cumple su contrato: la base real no se puede abrir desde pytest y el
camino FinOps del grafo escribe en el temporal de la sesion.
"""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path

import pytest

import conftest as _c
from src.systems.genealogia import grafo_genealogia as g


def test_la_guardia_bloquea_la_base_real():
    """`sqlite3.connect` sobre la base real lanza `BaseDatosRealTocada` (texto y URI)."""
    with pytest.raises(_c.BaseDatosRealTocada):
        sqlite3.connect(_c.DIR_DB_REAL / "ecosistema.db")

    uri = "file:" + str((_c.DIR_DB_REAL / "ecosistema.db").as_posix()) + "?mode=ro"
    with pytest.raises(_c.BaseDatosRealTocada):
        sqlite3.connect(uri, uri=True)

    # El mensaje dice que hacer (usar tmp_path/monkeypatch), no solo que fallo.
    with pytest.raises(_c.BaseDatosRealTocada, match="tmp_path"):
        sqlite3.connect(_c.DIR_DB_REAL / "genealogia_checkpoints.db")


def test_las_rutas_de_prueba_apuntan_fuera_de_shared_db():
    """Las dos rutas que usa el grafo caen en el temporal de la sesion, nunca en `shared/db`."""
    temporal = Path(os.environ["ECOSISTEMA_DB_FINOPS"]).resolve().parent
    for ruta in (Path(g.ruta_db_finops()), Path(g.checkpoint_path)):
        assert _c.DIR_DB_REAL not in ruta.resolve().parents, f"{ruta} vive en shared/db"
        assert temporal in ruta.resolve().parents, f"{ruta} no esta en el temporal de pytest"


def test_registrar_costo_escribe_en_la_db_temporal():
    """`registrar_costo` inserta en la base resuelta por entorno (temporal), no en la real."""
    g.registrar_costo("Prueba", "AgentePrueba", "modelo-prueba", 1, 2, 0.01)

    conexion = sqlite3.connect(g.ruta_db_finops())
    try:
        filas = conexion.execute(
            "SELECT agente, modelo, tokens_in, tokens_out, costo_usd FROM finops_log "
            "WHERE agente = 'AgentePrueba'"
        ).fetchall()
    finally:
        conexion.close()

    assert len(filas) == 1
    agente, modelo, tokens_in, tokens_out, costo = filas[0]
    assert (agente, modelo) == ("AgentePrueba", "modelo-prueba")
    assert (tokens_in, tokens_out) == (1, 2)
    assert costo == pytest.approx(0.01)


def test_la_db_real_no_cambia_de_huella_al_escribir():
    """Escribir por el camino del grafo no altera (mtime, tamano) de la base real."""
    real = _c.DIR_DB_REAL / "ecosistema.db"
    antes = _c._huella(real)
    g.registrar_costo("Prueba", "AgenteHuella", "modelo-prueba", 1, 2, 0.01)
    despues = _c._huella(real)

    if antes is None:
        assert despues is None, "la escritura de prueba CREO la base real"
        return
    assert despues[:2] == antes[:2], "la escritura de prueba cambio mtime/tamano de la base real"
    assert despues == antes, "la escritura de prueba agrego filas a finops_log de la base real"
