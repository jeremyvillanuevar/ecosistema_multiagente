"""Pruebas unitarias herméticas de zona horaria `America/Lima` (UTC-5)."""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfoNotFoundError

import pytest

from src.core import backlog_revision, tiempo_lima
from src.systems.radar import etapa2_analista_openrouter, etapa4_compilador


def test_utc_madrugada_devuelve_fecha_del_dia_anterior_en_lima():
    # 2026-12-18 03:00:00 UTC = 2026-12-17 22:00:00 America/Lima (UTC-5)
    momento_utc = datetime(2026, 12, 18, 3, 0, 0, tzinfo=UTC)
    lima = tiempo_lima.ahora_lima(momento_utc)

    assert lima.utcoffset() == timedelta(hours=-5)
    assert lima.hour == 22
    assert tiempo_lima.hoy_lima_iso(momento_utc) == "2026-12-17"
    assert tiempo_lima.hoy_lima_dmy(momento_utc) == "17/12/2026"


def test_fallback_si_zoneinfo_no_encuentra_tzdata(monkeypatch):
    def _sin_tz(_nombre):
        raise ZoneInfoNotFoundError("no tzdata")

    monkeypatch.setattr(tiempo_lima, "ZoneInfo", _sin_tz)
    zona = tiempo_lima.resolver_zona_lima()
    momento_utc = datetime(2026, 12, 18, 3, 0, 0, tzinfo=UTC)
    convertido = momento_utc.astimezone(zona)
    assert convertido.strftime("%Y-%m-%d") == "2026-12-17"


def test_consumidores_usan_fecha_lima(monkeypatch, tmp_path):
    monkeypatch.setattr(etapa2_analista_openrouter, "hoy_lima_iso", lambda: "2026-12-17")
    monkeypatch.setattr(etapa2_analista_openrouter, "REPORT_DIR", tmp_path)
    reporte = etapa2_analista_openrouter.armar_reporte("Titulo", "https://ejemplo.test", True, "m", "Cuerpo")
    assert "fecha: 2026-12-17" in reporte
    ruta = etapa2_analista_openrouter.save_report("prueba", reporte)
    assert ruta.name == "2026-12-17_prueba.md"

    monkeypatch.setattr(etapa4_compilador, "hoy_lima_iso", lambda: "2026-12-17")
    monkeypatch.setattr(etapa4_compilador, "ESTADO_JSON", tmp_path / "estado.json")
    monkeypatch.setattr(etapa4_compilador, "PROPUESTAS_JSON", tmp_path / "propuestas.json")
    monkeypatch.setattr(etapa4_compilador, "PROPUESTAS_MD", tmp_path / "propuestas.md")
    monkeypatch.setattr(etapa4_compilador, "REPORT_DIR", tmp_path / "reportes")
    (tmp_path / "reportes").mkdir()
    tabla = tmp_path / "RADAR.md"
    tabla.write_text("# Radar\n| Tecnología | Categoría | Estado | Impacto | Notas |\n| :--- | :--- | :--- | :--- | :--- |\n", encoding="utf-8")
    monkeypatch.setattr(etapa4_compilador, "TABLA_MD", tabla)
    res_e4 = etapa4_compilador.resolver([], True, False)
    assert res_e4 == {"aplicadas": [], "descartadas": [], "errores": []}

    backlog = tmp_path / "BACKLOG.md"
    backlog.write_text("# BACKLOG\n| ID | Qué | Estado | Evidencia |\n| :--- | :--- | :--- | :--- |\n", encoding="utf-8")
    estado = tmp_path / "ESTADO.md"
    estado.write_text("# ESTADO\n", encoding="utf-8")
    (tmp_path / "docs" / "bitacora_cline").mkdir(parents=True)
    rep = backlog_revision.analizar_backlog(
        raiz=tmp_path,
        ruta_backlog=backlog,
        dir_bitacoras=tmp_path / "docs" / "bitacora_cline",
        ruta_estado=estado,
        dir_evals=tmp_path / "evals",
        ruta_ledger=tmp_path / "ledger.jsonl",
        ahora=datetime(2026, 12, 18, 3, 0, 0, tzinfo=UTC),
    )
    assert rep["fecha"] == "2026-12-17 22:00:00"


def test_iso_lima_y_mes_lima_en_borde_utc_fin_de_anio():
    # 2027-01-01 00:00:00 UTC = 2026-12-31 19:00:00 Lima
    utc_inicio_anio = datetime(2027, 1, 1, 0, 0, 0, 999999, tzinfo=UTC)
    assert tiempo_lima.iso_lima(utc_inicio_anio) == "2026-12-31T19:00:00-05:00"
    assert tiempo_lima.mes_lima(utc_inicio_anio) == "2026-12"

    # 2027-01-01 05:00:00 UTC = 2027-01-01 00:00:00 Lima
    utc_lima_anio_nuevo = datetime(2027, 1, 1, 5, 0, 0, tzinfo=UTC)
    assert tiempo_lima.iso_lima(utc_lima_anio_nuevo) == "2027-01-01T00:00:00-05:00"
    assert tiempo_lima.mes_lima(utc_lima_anio_nuevo) == "2027-01"

    # Reloj real por defecto siempre lleva offset -05:00 sin microsegundos
    actual = tiempo_lima.iso_lima()
    assert actual.endswith("-05:00")
    assert "." not in actual


def test_rango_mes_lima_cubre_cambio_de_mes_y_cambio_de_anio():
    dic_lima = datetime(2026, 12, 31, 23, 59, 59, tzinfo=tiempo_lima.ZONA_LIMA)
    assert tiempo_lima.rango_mes_lima(dic_lima) == (
        "2026-12-01T00:00:00-05:00",
        "2027-01-01T00:00:00-05:00",
    )

    # Mismo instante expresado en UTC (ya es enero en UTC, pero sigue siendo diciembre en Lima)
    assert tiempo_lima.rango_mes_lima(dic_lima.astimezone(UTC)) == (
        "2026-12-01T00:00:00-05:00",
        "2027-01-01T00:00:00-05:00",
    )

    nov_lima = datetime(2026, 11, 30, 22, 30, 0, tzinfo=tiempo_lima.ZONA_LIMA)
    assert tiempo_lima.rango_mes_lima(nov_lima) == (
        "2026-11-01T00:00:00-05:00",
        "2026-12-01T00:00:00-05:00",
    )


def test_parsear_acepta_iso_t_espacio_offset_z_y_naive():
    assert tiempo_lima.parsear("2026-12-31T22:00:00-05:00", si_naive=UTC) == datetime(
        2026, 12, 31, 22, 0, 0, tzinfo=tiempo_lima.ZONA_LIMA
    )
    assert tiempo_lima.parsear("2027-01-01 03:00:00+00:00", si_naive=tiempo_lima.ZONA_LIMA) == datetime(
        2026, 12, 31, 22, 0, 0, tzinfo=tiempo_lima.ZONA_LIMA
    )
    assert tiempo_lima.parsear("2027-01-01T03:00:00Z", si_naive=tiempo_lima.ZONA_LIMA) == datetime(
        2026, 12, 31, 22, 0, 0, tzinfo=tiempo_lima.ZONA_LIMA
    )
    assert tiempo_lima.parsear("2027-01-01 03:00:00", si_naive=UTC) == datetime(
        2026, 12, 31, 22, 0, 0, tzinfo=tiempo_lima.ZONA_LIMA
    )
    assert tiempo_lima.parsear("2026-12-31T22:00:00", si_naive=tiempo_lima.ZONA_LIMA) == datetime(
        2026, 12, 31, 22, 0, 0, tzinfo=tiempo_lima.ZONA_LIMA
    )
    with pytest.raises(ValueError):
        tiempo_lima.parsear("   ", si_naive=UTC)
    with pytest.raises(ValueError):
        tiempo_lima.parsear("fecha-invalida", si_naive=UTC)
    with pytest.raises(TypeError):
        tiempo_lima.parsear(12345, si_naive=UTC)  # type: ignore[arg-type]


def test_parsear_timestamp_finops_y_mes_finops_lima():
    # (a) Con offset o Z -> convertir a Lima
    assert tiempo_lima.mes_finops_lima("2026-12-31T22:00:00-05:00") == "2026-12"
    assert tiempo_lima.mes_finops_lima("2027-01-01T03:00:00Z") == "2026-12"
    assert tiempo_lima.mes_finops_lima("2027-01-01T05:00:00+00:00") == "2027-01"

    # (b) Naive con espacio (CURRENT_TIMESTAMP = UTC) -> interpretar como UTC
    dt_utc_espacio = tiempo_lima.parsear_timestamp_finops("2027-01-01 03:00:00", "radar", "analista")
    assert dt_utc_espacio == datetime(2026, 12, 31, 22, 0, 0, tzinfo=tiempo_lima.ZONA_LIMA)
    assert tiempo_lima.mes_finops_lima("2027-01-01 03:00:00", "radar", "analista") == "2026-12"
    assert tiempo_lima.mes_finops_lima("2027-01-01 05:00:00", "radar", "analista") == "2027-01"

    # (c) Naive con T (datetime.now().isoformat() local Lima) -> interpretar como Lima
    dt_local_t = tiempo_lima.parsear_timestamp_finops("2026-12-31T22:00:00.123456", "Genealogia", "AgenteTranscriptor")
    assert dt_local_t == datetime(2026, 12, 31, 22, 0, 0, 123456, tzinfo=tiempo_lima.ZONA_LIMA)
    assert tiempo_lima.mes_finops_lima("2026-12-31T22:00:00.123456") == "2026-12"

    # Invalidos o None -> None sin lanzar
    for invalido in (None, "", "   ", "no-es-fecha", "2026-99-99 00:00:00", 12345):
        assert tiempo_lima.parsear_timestamp_finops(invalido) is None
        assert tiempo_lima.mes_finops_lima(invalido) is None


def test_formatear_lima_y_registrar_funciones_sqlite():
    instante_utc = datetime(2027, 1, 1, 3, 15, 30, tzinfo=UTC)
    assert tiempo_lima.formatear_lima(instante_utc) == "2026-12-31 22:15:30 (Lima)"

    instante_naive = datetime(2026, 12, 31, 22, 15, 30)
    assert tiempo_lima.formatear_lima(instante_naive) == "2026-12-31 22:15:30 (Lima)"

    conn = sqlite3.connect(":memory:")
    try:
        tiempo_lima.registrar_funciones_sqlite(conn)
        conn.execute("CREATE TABLE t (ts TEXT, s TEXT, a TEXT)")
        conn.executemany(
            "INSERT INTO t VALUES (?, ?, ?)",
            [
                ("2026-12-31T22:00:00-05:00", "radar", "curador"),
                ("2027-01-01 03:00:00", "radar", "analista"),
                ("2026-12-31T23:59:59.500000", "Genealogia", "AgenteTranscriptor"),
                ("basura", "radar", "analista"),
                (None, "radar", "analista"),
            ],
        )
        filas = conn.execute("SELECT mes_finops_lima(ts, s, a) FROM t").fetchall()
        assert [f[0] for f in filas] == ["2026-12", "2026-12", "2026-12", None, None]
    finally:
        conn.close()


def test_modulos_reutilizan_zona_lima_central():
    from src.core import (
        archivo_despachos,
        aviso_procedencia,
        buzon_cola,
        finops_agentes,
        presupuesto,
    )
    from src.systems.radar import notificador_telegram

    assert archivo_despachos.ZONA_LIMA is tiempo_lima.ZONA_LIMA
    assert aviso_procedencia.ZONA_LIMA is tiempo_lima.ZONA_LIMA
    assert buzon_cola.ZONA_LIMA is tiempo_lima.ZONA_LIMA
    assert finops_agentes.ZONA_LIMA is tiempo_lima.ZONA_LIMA
    assert presupuesto._LIMA is tiempo_lima.ZONA_LIMA
    assert notificador_telegram.ZONA_LIMA is tiempo_lima.ZONA_LIMA
