"""Pruebas hermeticas del espejo de costos de agentes en `finops_log` (C3, H-6).

Todas usan `tmp_path` y `monkeypatch.setenv("ECOSISTEMA_DB_FINOPS", ...)`: ni red, ni base real,
ni costos inventados. Fijan las garantias del modulo:

    1. la fila que se escribe es la correcta (`sistema='agentes'`, tokens y costo reales, Lima);
    2. idempotencia por `clave` (una fila por despacho, aunque el cierre se llame dos veces);
    3. sin costo no se escribe nada (y ni siquiera se crea el archivo);
    4. fail-soft con base inexistente: `None`, sin crear el archivo y sin lanzar;
    5. la guardia de `conftest.py` NO queda silenciada: la base real sigue lanzando
       `BaseDatosRealTocada` (y la prueba no la abre).
"""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import pytest

import conftest as _c
from src.core import finops_agentes
from src.core.finops_agentes import registrar_costo_despacho
from src.core.init_db import init_db

# 2026-12-15 10:30 en Lima (UTC-5) => 15:30 UTC.
AHORA = datetime(2026, 12, 15, 15, 30, tzinfo=UTC)


def _base_temporal(tmp_path, monkeypatch):
    """Base temporal con el esquema del ecosistema y el entorno apuntandola."""
    ruta = tmp_path / "ecosistema.db"
    monkeypatch.setenv("ECOSISTEMA_DB_FINOPS", str(ruta))
    init_db(ruta)
    return ruta


def _filas(ruta):
    """Filas de `finops_log` de la base temporal (lectura directa, sin pasar por el modulo)."""
    conexion = sqlite3.connect(ruta)
    try:
        return conexion.execute(
            "SELECT timestamp_lima, sistema, agente, modelo, tokens_in, tokens_out, costo_usd "
            "FROM finops_log ORDER BY id"
        ).fetchall()
    finally:
        conexion.close()


def _claves(ruta):
    """Claves registradas en el candado de idempotencia."""
    conexion = sqlite3.connect(ruta)
    try:
        return [fila[0] for fila in conexion.execute("SELECT clave FROM finops_claves")]
    finally:
        conexion.close()


def test_escribe_la_fila_correcta_en_la_base_temporal(tmp_path, monkeypatch):
    ruta = _base_temporal(tmp_path, monkeypatch)

    datos = registrar_costo_despacho(
        clave="clave-1",
        agente="programador",
        modelo="cohere/command-a",
        tokens_in=1200,
        tokens_out=340,
        costo_usd=0.0123,
        ahora=AHORA,
    )

    assert datos is not None
    filas = _filas(ruta)
    assert len(filas) == 1
    timestamp_lima, sistema, agente, modelo, tokens_in, tokens_out, costo = filas[0]
    assert sistema == "agentes"
    assert (agente, modelo) == ("programador", "cohere/command-a")
    assert (tokens_in, tokens_out) == (1200, 340)
    assert costo == pytest.approx(0.0123)
    assert timestamp_lima == "2026-12-15T10:30:00-05:00"
    assert timestamp_lima.endswith("-05:00")
    # El dict devuelto describe lo escrito (para que el cierre pueda trazar el espejo).
    assert datos["clave"] == "clave-1"
    assert datos["costo_usd"] == pytest.approx(0.0123)
    assert datos["timestamp_lima"] == timestamp_lima


def test_timestamp_lima_acepta_epoch_y_por_defecto(tmp_path, monkeypatch):
    """`ahora` admite epoch (ademas de `datetime`) y el reloj real sigue dando offset de Lima."""
    _base_temporal(tmp_path, monkeypatch)
    epoch = AHORA.timestamp()

    datos = registrar_costo_despacho("clave-epoch", "programador", "m", costo_usd=0.01, ahora=epoch)
    real = finops_agentes.timestamp_lima()

    assert datos["timestamp_lima"] == "2026-12-15T10:30:00-05:00"
    assert real.endswith("-05:00")


def test_es_idempotente_por_clave(tmp_path, monkeypatch):
    ruta = _base_temporal(tmp_path, monkeypatch)
    comun = {"agente": "programador", "modelo": "m", "costo_usd": 0.02, "ahora": AHORA}

    assert registrar_costo_despacho(clave="misma", **comun) is not None
    assert registrar_costo_despacho(clave="misma", **comun) is None  # ya estaba: no duplica
    assert registrar_costo_despacho(clave="otra", **comun) is not None

    filas = _filas(ruta)
    assert len(filas) == 2
    assert _claves(ruta) == ["misma", "otra"]


@pytest.mark.parametrize("costo", [None, 0, 0.0, -0.5, "no-es-un-numero", True])
def test_sin_costo_valido_no_se_escribe_nada(tmp_path, monkeypatch, costo):
    ruta = tmp_path / "ecosistema.db"
    monkeypatch.setenv("ECOSISTEMA_DB_FINOPS", str(ruta))

    assert registrar_costo_despacho("clave", "programador", "m", costo_usd=costo) is None
    assert not ruta.exists(), "sin costo no se debe ni crear la base"


def test_base_inexistente_es_fail_soft_y_no_crea_el_archivo(tmp_path, monkeypatch):
    ruta = tmp_path / "no_existe" / "ecosistema.db"
    monkeypatch.setenv("ECOSISTEMA_DB_FINOPS", str(ruta))

    assert registrar_costo_despacho("clave", "programador", "m", costo_usd=0.05, ahora=AHORA) is None
    assert not ruta.exists()
    assert not ruta.parent.exists()


def test_la_base_real_sigue_protegida_por_la_guardia(monkeypatch):
    """El fail-soft NO puede silenciar `BaseDatosRealTocada` (la base real no se abre).

    Determinista con y sin la base real: en el CI `shared/db/ecosistema.db` no existe y el
    fail-soft de «base inexistente» saldria ANTES de conectar, de modo que la guardia de
    `conftest.py` nunca se activaria y la prueba pasaria por el motivo equivocado. Se fuerza
    que la comprobacion de existencia de ESA ruta devuelva verdadero (el archivo sigue sin
    abrirse: la guardia lanza en `sqlite3.connect`), asi el camino es el mismo en la laptop y
    en el CI.
    """
    monkeypatch.delenv("ECOSISTEMA_DB_FINOPS", raising=False)
    ruta_real = (_c.DIR_DB_REAL / "ecosistema.db").resolve()
    monkeypatch.setattr(finops_agentes.init_db, "DB_PATH", ruta_real)
    existia_antes = ruta_real.exists()

    existe_original = Path.exists

    def _existe_siempre(ruta):
        """`Path.exists` de la base real responde True aunque el archivo falte (caso CI)."""
        return True if Path(ruta).resolve() == ruta_real else existe_original(ruta)

    monkeypatch.setattr(Path, "exists", _existe_siempre)
    assert ruta_real.exists(), "la comprobacion de existencia debe devolver verdadero"
    assert existe_original(ruta_real) == existia_antes, "la prueba no debe crear la base real"

    with pytest.raises(_c.BaseDatosRealTocada):
        registrar_costo_despacho("clave-real", "programador", "m", costo_usd=0.05, ahora=AHORA)


def test_base_real_inexistente_es_fail_soft_en_ambos_entornos(monkeypatch):
    """Caso del CI reproducido en local: si la base real NO existe, el fail-soft sale sin crearla.

    En el CI `shared/db/ecosistema.db` no existe: `registrar_costo_despacho` debe devolver `None`
    por el fail-soft de «base inexistente» y no debe crear el archivo. La ausencia se simula con
    `Path.exists` solo para ESA ruta (el archivo real no se abre, no se crea ni se borra), asi la
    prueba es determinista en la laptop y en el CI.
    """
    monkeypatch.delenv("ECOSISTEMA_DB_FINOPS", raising=False)
    ruta_real = (_c.DIR_DB_REAL / "ecosistema.db").resolve()
    monkeypatch.setattr(finops_agentes.init_db, "DB_PATH", ruta_real)
    existe_original = Path.exists
    existia_antes = existe_original(ruta_real)

    def _no_existe_la_real(ruta):
        return False if Path(ruta).resolve() == ruta_real else existe_original(ruta)

    monkeypatch.setattr(Path, "exists", _no_existe_la_real)

    assert registrar_costo_despacho("clave-sin-base", "programador", "m", costo_usd=0.05, ahora=AHORA) is None
    assert existe_original(ruta_real) == existia_antes, "la prueba no debe crear ni borrar la base real"
