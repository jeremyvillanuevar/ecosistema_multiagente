import pytest

from src.core.delegacion import (
    construir_comando,
    lanzar_agente_rol,
    resolver_modelo_rol,
)


def test_resolver_modelo_rol_registrado():
    # Rol genealogia declarado como gemini flash lite (prioridad mid)
    provider, model, prioridad = resolver_modelo_rol("rol-genealogia")
    assert provider == "openrouter"
    assert model == "google/gemini-3.5-flash-lite"
    assert prioridad == "mid"


def test_resolver_modelo_rol_arquitecto_es_max():
    provider, model, prioridad = resolver_modelo_rol("rol-arquitecto")
    assert provider == "openrouter"
    assert model == "anthropic/claude-sonnet-5.5"
    assert prioridad == "max"


def test_resolver_modelo_rol_desconocido_aplica_fallback_max():
    # Un rol no registrado nunca debe heredar un modelo debil
    provider, model, prioridad = resolver_modelo_rol("rol-inexistente")
    assert provider == "openrouter"
    assert model == "anthropic/claude-sonnet-5.5"
    assert prioridad == "max"


def test_construir_comando_fuerza_modelo_y_provider():
    cmd, provider, model, _prioridad = construir_comando("rol-genealogia", "tarea de prueba")
    assert "--provider" in cmd
    assert provider in cmd
    assert "--model" in cmd
    assert model in cmd
    # El system prompt (SKILL.md) debe ir embebido
    assert "--system" in cmd
    idx = cmd.index("--system")
    assert "Skill: Agente Genealogista" in cmd[idx + 1]


def test_construir_comando_modo_yolo_por_defecto():
    cmd, _provider, _model, _prioridad = construir_comando("rol-genealogia", "tarea")
    assert "-y" in cmd  # modo autonomo por defecto
    assert "--auto-approve" not in cmd


def test_construir_comando_modo_act_sin_yolo():
    cmd, _provider, _model, _prioridad = construir_comando("rol-genealogia", "tarea", yolo=False)
    assert "-y" not in cmd
    assert "--auto-approve" in cmd


def test_lanzar_agente_rol_dry_run_no_ejecuta():
    resultado = lanzar_agente_rol("rol-genealogia", "consulta", dry_run=True)
    assert resultado["dry_run"] is True
    assert resultado["model"] == "google/gemini-3.5-flash-lite"
    assert resultado["prioridad"] == "mid"
    # No debe devolver salida de proceso real
    assert "stdout" not in resultado


def test_rol_sin_skill_falla():
    with pytest.raises(FileNotFoundError):
        construir_comando("rol-que-no-existe", "tarea")
