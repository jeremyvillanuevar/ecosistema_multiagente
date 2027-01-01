"""Pruebas de limites mensuales FinOps en America/Lima (UTC-5) para los tres formatos de timestamp.

Verifica con reloj inyectado (independiente de la zona del runner: UTC o Lima):
- `notificador_telegram.verificar_finops`
- `etapa2_analista_openrouter.get_cost_summary`
- Escrituras ISO Lima con `-05:00` del analista (`etapa2_analista_openrouter`) y del grafo
  (`grafo_genealogia.registrar_costo`).

Todas las pruebas usan bases temporales (`tmp_path`); nunca tocan `shared/db`.
"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import pytest

from src.core.init_db import crear_tablas
from src.core.tiempo_lima import ZONA_LIMA
from src.systems.genealogia import grafo_genealogia
from src.systems.radar import etapa2_analista_openrouter, notificador_telegram

# Filas de prueba en los tres formatos almacenados en `finops_log`:
# (a) Lima con offset `-05:00` (curador / cierre / purga)
# (b) UTC sin offset con espacio `AAAA-MM-DD HH:MM:SS` (`CURRENT_TIMESTAMP` del analista historico)
# (c) Hora local sin offset con `T` (`datetime.now().isoformat()` historico de genealogia/pruebas)
_FILAS_MEZCLADAS = [
    # --- Noviembre 2026 (suma esperada: 4.00 + 3.50 + 1.50 = 9.00) ---
    ("2026-11-30T22:00:00-05:00", "radar", "curador", "m1", 4.00),
    ("2026-12-01 03:00:00", "radar", "analista", "m2", 3.50),  # 2026-11-30 22:00 Lima
    ("2026-11-30T23:30:00.123456", "Genealogia", "AgenteTranscriptor", "m3", 1.50),
    # --- Diciembre 2026 (suma esperada: 1.00 + 1.50 + 1.25 + 2.00 + 0.75 + 1.50 = 8.00) ---
    ("2026-12-15T10:00:00-05:00", "radar", "curador", "m1", 1.00),
    ("2026-12-31T22:00:00-05:00", "agentes", "programador", "m1", 1.50),
    ("2026-12-15 15:00:00", "radar", "analista", "m2", 1.25),  # 2026-12-15 10:00 Lima
    ("2027-01-01 03:00:00", "radar", "analista", "m2", 2.00),  # 2026-12-31 22:00 Lima
    ("2026-12-15T10:00:00.111111", "Genealogia", "AgenteTranscriptor", "m3", 0.75),
    ("2026-12-31T22:00:00.654321", "Genealogia", "AgenteTranscriptor", "m3", 1.50),
    # --- Enero 2027 (suma esperada: 3.00 + 2.00 + 1.00 = 6.00) ---
    ("2027-01-01T00:00:00-05:00", "radar", "curador", "m1", 3.00),
    ("2027-01-01 05:00:00", "radar", "analista", "m2", 2.00),  # 2027-01-01 00:00 Lima
    ("2027-01-01T01:00:00.000000", "Genealogia", "AgenteTranscriptor", "m3", 1.00),
    # --- Mes futuro (marzo 2027): nunca debe sumarse en dic-2026 ni ene-2027 ---
    ("2027-03-15T12:00:00-05:00", "radar", "curador", "m1", 50.00),
    # --- Timestamp invalido: no rompe la consulta ni suma ---
    ("timestamp-corrupto", "radar", "analista", "m2", 99.00),
]

_CASOS_LIMITE = [
    pytest.param(
        datetime(2026, 12, 31, 18, 59, 59, tzinfo=ZONA_LIMA),
        8.00,
        True,
        id="dic31_185959_lima",
    ),
    pytest.param(
        datetime(2026, 12, 31, 19, 0, 0, tzinfo=ZONA_LIMA),
        8.00,
        True,
        id="dic31_190000_lima_utc_ya_es_enero",
    ),
    pytest.param(
        datetime(2026, 12, 31, 23, 59, 59, tzinfo=ZONA_LIMA),
        8.00,
        True,
        id="dic31_235959_lima",
    ),
    pytest.param(
        datetime(2027, 1, 1, 0, 0, 0, tzinfo=ZONA_LIMA),
        6.00,
        False,
        id="ene01_000000_lima",
    ),
    pytest.param(
        datetime(2026, 11, 30, 22, 30, 0, tzinfo=ZONA_LIMA),
        9.00,
        True,
        id="nov30_223000_lima_utc_ya_es_diciembre",
    ),
    pytest.param(
        datetime(2026, 12, 1, 0, 10, 0, tzinfo=ZONA_LIMA),
        8.00,
        True,
        id="dic01_001000_lima",
    ),
]


def _poblar_db_temporal(db_path: Path) -> None:
    with closing(sqlite3.connect(db_path)) as conn:
        crear_tablas(conn)
        conn.executemany(
            "INSERT INTO finops_log (timestamp_lima, sistema, agente, modelo, costo_usd) "
            "VALUES (?, ?, ?, ?, ?)",
            _FILAS_MEZCLADAS,
        )
        conn.commit()


@pytest.mark.parametrize("en_utc", [False, True], ids=["reloj_lima", "reloj_utc"])
@pytest.mark.parametrize(("instante_lima", "total_esperado", "debe_alertar"), _CASOS_LIMITE)
def test_consultas_mensuales_respetan_mes_lima_en_limites(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    instante_lima: datetime,
    total_esperado: float,
    debe_alertar: bool,
    en_utc: bool,
):
    db_path = tmp_path / "finops_limites.db"
    _poblar_db_temporal(db_path)

    reloj = instante_lima.astimezone(UTC) if en_utc else instante_lima

    # 1. Consulta del analista (`get_cost_summary`)
    with closing(sqlite3.connect(db_path)) as conn:
        total = etapa2_analista_openrouter.get_cost_summary(conn, ahora=reloj)
    assert total == pytest.approx(total_esperado)

    # 2. Consulta del notificador (`verificar_finops`) con umbral 7.0
    monkeypatch.setattr(notificador_telegram, "DB_PATH", db_path)
    monkeypatch.setenv("FINOPS_ALERT_USD", "7.0")
    with patch("src.systems.radar.notificador_telegram.enviar_mensaje_telegram") as mock_tg:
        notificador_telegram.verificar_finops(ahora=reloj)

    if debe_alertar:
        mock_tg.assert_called_once()
        mensaje = mock_tg.call_args[0][0]
        assert "ALERTA FINOPS" in mensaje
        assert f"${total_esperado:.2f}" in mensaje
    else:
        mock_tg.assert_not_called()


def test_get_cost_summary_excluye_mes_futuro(tmp_path: Path):
    db_path = tmp_path / "finops_futuro.db"
    with closing(sqlite3.connect(db_path)) as conn:
        crear_tablas(conn)
        conn.executemany(
            "INSERT INTO finops_log (timestamp_lima, sistema, agente, modelo, costo_usd) "
            "VALUES (?, ?, ?, ?, ?)",
            [
                ("2026-12-10T09:00:00-05:00", "radar", "analista", "m1", 2.50),
                ("2027-02-01T00:00:00-05:00", "radar", "analista", "m1", 100.00),
                ("2027-02-01 05:00:00", "radar", "analista", "m1", 50.00),
            ],
        )
        conn.commit()
        reloj = datetime(2026, 12, 31, 23, 0, 0, tzinfo=ZONA_LIMA)
        assert etapa2_analista_openrouter.get_cost_summary(conn, ahora=reloj) == pytest.approx(2.50)


def test_analista_escribe_timestamp_iso_lima_con_offset(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_path = tmp_path / "analista_write.db"
    with closing(sqlite3.connect(db_path)) as conn:
        crear_tablas(conn)
        etapa2_analista_openrouter.ensure_db_schema(conn)
        conn.execute(
            "INSERT INTO radar_vistos (url_hash, url, titulo, relevante, fecha_proceso, analizado, resumen) "
            "VALUES ('h1', 'https://ejemplo.test', 'Noticia', 1, '2026-12-31', 0, 'Contenido del feed')"
        )
        conn.commit()

    monkeypatch.setattr(etapa2_analista_openrouter, "DB_PATH", db_path)
    monkeypatch.setattr(etapa2_analista_openrouter, "REPORT_DIR", tmp_path / "reportes")
    monkeypatch.setattr(etapa2_analista_openrouter, "run_security_audit", lambda: None)
    monkeypatch.setenv("OPENROUTER_API_KEY", "clave-falsa-de-prueba")
    monkeypatch.setattr(
        etapa2_analista_openrouter.cliente_openrouter,
        "chat",
        lambda *_a, **_k: ("Informe breve", {"prompt_tokens": 10, "completion_tokens": 5, "cost": 0.001}, 0.001),
    )

    etapa2_analista_openrouter.process_radar()

    with closing(sqlite3.connect(db_path)) as conn:
        ts = conn.execute("SELECT timestamp_lima FROM finops_log").fetchone()[0]

    assert "T" in ts
    assert ts.endswith("-05:00")
    assert datetime.fromisoformat(ts).utcoffset() == timedelta(hours=-5)


def test_grafo_genealogia_registrar_costo_escribe_iso_lima_con_offset(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    db_path = tmp_path / "grafo_finops.db"
    monkeypatch.setenv("ECOSISTEMA_DB_FINOPS", str(db_path))

    grafo_genealogia.registrar_costo("Genealogia", "AgenteTranscriptor", "modelo-test", 100, 50, 0.02)

    with closing(sqlite3.connect(db_path)) as conn:
        ts = conn.execute("SELECT timestamp_lima FROM finops_log").fetchone()[0]

    assert "T" in ts
    assert ts.endswith("-05:00")
    assert datetime.fromisoformat(ts).utcoffset() == timedelta(hours=-5)
