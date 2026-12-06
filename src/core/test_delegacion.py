import json
from pathlib import Path

import pytest

from src.core.delegacion import (
    DelegacionBloqueadaError,
    clave_idempotencia,
    construir_comando,
    entorno_hijo,
    lanzar_agente_rol,
    profundidad_actual,
    resolver_modelo_rol,
)


class _ProcFalso:
    """Proceso falso para probar el despacho sin lanzar cline-cli real."""

    returncode = 0
    stdout = ""
    stderr = ""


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


# --- Cortacircuito de delegacion (anti-"tormenta de spawns") ---


def test_guardrail_terminal_inyectado_en_system_prompt():
    cmd, _p, _m, _prio = construir_comando("rol-genealogia", "tarea")
    system = cmd[cmd.index("--system") + 1]
    assert "Skill: Agente Genealogista" in system  # el SKILL.md sigue presente
    assert "TERMINAL" in system
    assert "PROHIBIDO delegar" in system


def test_profundidad_actual_por_defecto_es_cero(monkeypatch):
    monkeypatch.delenv("ECOSISTEMA_DELEGATION_DEPTH", raising=False)
    assert profundidad_actual() == 0


def test_entorno_hijo_incrementa_profundidad(monkeypatch):
    monkeypatch.delenv("ECOSISTEMA_DELEGATION_DEPTH", raising=False)
    assert entorno_hijo(0)["ECOSISTEMA_DELEGATION_DEPTH"] == "1"
    assert entorno_hijo(1)["ECOSISTEMA_DELEGATION_DEPTH"] == "2"


def test_cortacircuito_permite_nivel_raiz(monkeypatch):
    monkeypatch.delenv("ECOSISTEMA_DELEGATION_DEPTH", raising=False)
    resultado = lanzar_agente_rol("rol-genealogia", "tarea raiz", dry_run=True)
    assert resultado["dry_run"] is True
    assert resultado["profundidad"] == 0


def test_cortacircuito_bloquea_reentrada(monkeypatch):
    # Un hijo (depth=1) NO puede volver a despachar (fail-closed).
    monkeypatch.setenv("ECOSISTEMA_DELEGATION_DEPTH", "1")
    with pytest.raises(DelegacionBloqueadaError):
        lanzar_agente_rol("rol-genealogia", "tarea anidada", dry_run=False)


def test_cortacircuito_dry_run_no_spawnea_en_profundidad(monkeypatch):
    # dry_run no genera proceso: se permite inspeccionar el comando aun en profundidad.
    monkeypatch.setenv("ECOSISTEMA_DELEGATION_DEPTH", "1")
    resultado = lanzar_agente_rol("rol-genealogia", "inspeccion", dry_run=True)
    assert resultado["profundidad"] == 1


def test_clinerules_apunta_a_la_via_forzada_y_prohibe_team_tools():
    reglas = (Path(__file__).resolve().parents[2] / ".clinerules").read_text(encoding="utf-8")
    assert "python -m src.core.delegacion" in reglas
    for linea in reglas.splitlines():
        if "team_run_task" in linea or "spawn_agent" in linea:
            assert "PROHIBIDO" in linea, f"Linea sin PROHIBIDO: {linea}"


# --- Idempotencia de despacho (anti-duplicados) ---


def test_clave_idempotencia_es_estable_y_discrimina():
    assert clave_idempotencia("rol-genealogia", "x") == clave_idempotencia("rol-genealogia", "x")
    assert clave_idempotencia("rol-genealogia", "x") != clave_idempotencia("rol-genealogia", "y")
    assert clave_idempotencia("rol-genealogia", "x") != clave_idempotencia("rol-otro", "x")


def test_idempotencia_omite_despacho_repetido(monkeypatch, tmp_path):
    panel = tmp_path / "ledger.jsonl"
    monkeypatch.setenv("ECOSISTEMA_DELEGATION_LEDGER", str(panel))
    monkeypatch.delenv("ECOSISTEMA_DELEGATION_DEPTH", raising=False)
    monkeypatch.setattr("src.core.delegacion.registrar_procedencia", lambda *a, **k: None)
    monkeypatch.setattr("src.core.delegacion.subprocess.run", lambda *a, **k: _ProcFalso())

    primero = lanzar_agente_rol("rol-genealogia", "consulta", dry_run=False)
    assert primero.get("omitido") is not True
    assert panel.exists()

    segundo = lanzar_agente_rol("rol-genealogia", "consulta", dry_run=False)
    assert segundo.get("omitido") is True
    assert segundo.get("motivo") == "idempotencia"


def test_idempotencia_no_aplica_en_dry_run(monkeypatch, tmp_path):
    panel = tmp_path / "ledger.jsonl"
    monkeypatch.setenv("ECOSISTEMA_DELEGATION_LEDGER", str(panel))
    monkeypatch.delenv("ECOSISTEMA_DELEGATION_DEPTH", raising=False)

    resultado = lanzar_agente_rol("rol-genealogia", "consulta", dry_run=True)
    assert resultado.get("omitido") is None
    assert not panel.exists()


def test_idempotencia_expira_por_ttl(monkeypatch, tmp_path):
    panel = tmp_path / "ledger.jsonl"
    monkeypatch.setenv("ECOSISTEMA_DELEGATION_LEDGER", str(panel))
    monkeypatch.delenv("ECOSISTEMA_DELEGATION_DEPTH", raising=False)
    # Entrada vieja (ts=0 => fuera de la ventana TTL)
    panel.write_text(
        json.dumps({"clave": clave_idempotencia("rol-genealogia", "consulta"), "ts": 0.0}) + "\n",
        encoding="utf-8",
    )
    monkeypatch.setattr("src.core.delegacion.registrar_procedencia", lambda *a, **k: None)
    monkeypatch.setattr("src.core.delegacion.subprocess.run", lambda *a, **k: _ProcFalso())

    resultado = lanzar_agente_rol("rol-genealogia", "consulta", dry_run=False)
    assert resultado.get("omitido") is not True  # TTL expirado => se vuelve a despachar
