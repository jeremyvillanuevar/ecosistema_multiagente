"""Tests del candado de gobernanza de modelos por rol (fail-closed).

Candado de regresion del incidente session_1796575531144_tdfnn: un subagente nacio con
un modelo distinto al declarado en su SKILL.md (rol-genealogia corrio en
deepseek/deepseek-v4.1-flash en vez de google/gemini-3.5-flash-lite).
"""

import json

import pytest

from src.core.gate_modelos import (
    ModeloNoAutorizadoError,
    exigir_procedencia,
    modelo_declarado,
    registrar_procedencia,
    verificar_procedencia,
)


def test_modelo_declarado_rol_registrado():
    provider, model, prioridad = modelo_declarado("rol-genealogia")
    assert provider == "openrouter"
    assert model == "deepseek/deepseek-v4.1-flash"
    assert prioridad == "mid"


def test_modelo_declarado_arquitecto_es_max():
    provider, model, prioridad = modelo_declarado("rol-arquitecto")
    assert provider == "openrouter"
    assert model == "deepseek/deepseek-v4.1-flash"
    assert prioridad == "max"


def test_modelo_declarado_rol_desconocido_es_none():
    assert modelo_declarado("rol-inexistente") is None


def test_verificar_procedencia_match():
    proc = verificar_procedencia("rol-genealogia", "deepseek/deepseek-v4.1-flash")
    assert proc.ok is True
    assert proc.veredicto == "MATCH"


def test_verificar_procedencia_mismatch():
    proc = verificar_procedencia("rol-genealogia", "google/gemini-3.5-flash-lite")
    assert proc.ok is False
    assert proc.veredicto == "MISMATCH"
    assert proc.modelo_declarado == "deepseek/deepseek-v4.1-flash"
    assert proc.modelo_real == "google/gemini-3.5-flash-lite"


def test_verificar_procedencia_rol_desconocido_bloquea():
    proc = verificar_procedencia("rol-fantasma", "cualquier/modelo")
    assert proc.ok is False
    assert proc.veredicto == "ROL_DESCONOCIDO"


def test_exigir_procedencia_fail_closed_lanza(tmp_path):
    with pytest.raises(ModeloNoAutorizadoError):
        exigir_procedencia(
            "rol-genealogia",
            "google/gemini-3.5-flash-lite",
            ruta_log=tmp_path / "prov.jsonl",
        )


def test_exigir_procedencia_ok_no_lanza(tmp_path):
    proc = exigir_procedencia(
        "rol-arquitecto",
        "deepseek/deepseek-v4.1-flash",
        ruta_log=tmp_path / "prov.jsonl",
    )
    assert proc.ok is True
    assert proc.veredicto == "MATCH"


def test_exigir_procedencia_registra_aunque_bloquee(tmp_path):
    destino = tmp_path / "prov.jsonl"
    with pytest.raises(ModeloNoAutorizadoError):
        exigir_procedencia("rol-genealogia", "google/gemini-3.5-flash-lite", ruta_log=destino)
    # El bloqueo debe quedar registrado (evidencia de auditoria)
    registro = json.loads(destino.read_text(encoding="utf-8").strip().splitlines()[0])
    assert registro["veredicto"] == "MISMATCH"
    assert registro["ok"] is False


def test_registrar_procedencia_escribe_jsonl(tmp_path):
    proc = verificar_procedencia("rol-genealogia", "deepseek/deepseek-v4.1-flash")
    destino = registrar_procedencia(proc, tmp_path / "prov.jsonl")
    lineas = destino.read_text(encoding="utf-8").strip().splitlines()
    assert len(lineas) == 1
    registro = json.loads(lineas[0])
    assert registro["rol"] == "rol-genealogia"
    assert registro["veredicto"] == "MATCH"
