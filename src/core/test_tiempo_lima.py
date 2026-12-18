"""Pruebas unitarias herméticas de zona horaria `America/Lima` (UTC-5)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfoNotFoundError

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
