"""Pruebas unitarias exhaustivas de `src.core.bolsas_motores` e integracion multi-bolsa.

Todo es hermetico y en `tmp_path`: nunca escribe en `logs/`, `shared/db/`,
`docs/archivo_despachos.md` ni en `src/core/config_bolsas_motores.json`.
"""

from __future__ import annotations

import json
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.core import (
    bolsas_motores,
    cierre,
    gate_modelos,
    ledger,
    memoria_consolidador,
    monitor,
    roles_repo,
    runner,
)
from src.core.delegacion import lanzar_agente_rol

_CONFIG_REAL = Path(__file__).resolve().parent / "config_bolsas_motores.json"


def _preparar_hooks_agy(raiz: Path) -> Path:
    """Preparacion minima de agy (hooks + reglas) para el pre-chequeo fail-closed (encargo D2)."""
    (raiz / ".clinerules").write_text("# Reglas de prueba\n", encoding="utf-8")
    reglas = raiz / ".cline" / "rules"
    reglas.mkdir(parents=True, exist_ok=True)
    for nombre in ("00-memoria.md", "flujo_autonomo.md"):
        (reglas / nombre).write_text(f"# {nombre}\n", encoding="utf-8")
    hooks = raiz / ".agents" / "hooks"
    hooks.mkdir(parents=True, exist_ok=True)
    for nombre in ("guard_agy.cmd", "contexto_agy.cmd"):
        (hooks / nombre).write_text("@echo off\n", encoding="utf-8")
    (raiz / ".agents" / "hooks.json").write_text(
        json.dumps(
            {
                "barrera-f2-agy": {
                    "PreToolUse": [
                        {
                            "matcher": "*",
                            "hooks": [
                                {"type": "command", "command": "hooks\\guard_agy.cmd", "timeout": 15}
                            ],
                        }
                    ]
                },
                "contexto-workspace-agy": {
                    "SessionStart": [
                        {"type": "command", "command": "hooks\\contexto_agy.cmd", "timeout": 20}
                    ]
                },
            }
        ),
        encoding="utf-8",
    )
    return raiz



def _aislar_entorno(tmp_path: Path, monkeypatch, *, politica: str | None = None) -> dict[str, Path]:
    """Aisla rutas de configuracion, breaker, ledger, logs y procedencia dentro de `tmp_path`."""
    if politica is None:
        monkeypatch.delenv(bolsas_motores.ENV_POLITICA_MOTOR, raising=False)
    else:
        monkeypatch.setenv(bolsas_motores.ENV_POLITICA_MOTOR, politica)
    monkeypatch.delenv(bolsas_motores.ENV_MOTIVO_OVERRIDE, raising=False)
    monkeypatch.delenv("ECOSISTEMA_DELEGATION_DEPTH", raising=False)

    cfg_path = tmp_path / "config_bolsas_motores.json"
    cfg_path.write_text(_CONFIG_REAL.read_text(encoding="utf-8"), encoding="utf-8")
    breaker_path = tmp_path / "agy_estado.json"
    ledger_path = tmp_path / "ledger.jsonl"
    logs_dir = tmp_path / "logs"
    prov_path = tmp_path / "model_provenance.jsonl"

    monkeypatch.setenv(bolsas_motores.ENV_CONFIG_BOLSAS, str(cfg_path))
    monkeypatch.setenv(bolsas_motores.ENV_AGY_ESTADO, str(breaker_path))
    monkeypatch.setenv("ECOSISTEMA_DELEGATION_LEDGER", str(ledger_path))
    monkeypatch.setenv("ECOSISTEMA_DELEGATION_LOGS_DIR", str(logs_dir))
    monkeypatch.setattr(gate_modelos, "_LOG_PROCEDENCIA", prov_path)
    monkeypatch.setattr(runner, "registrar_procedencia", gate_modelos.registrar_procedencia)
    monkeypatch.setattr(cierre, "registrar_procedencia", gate_modelos.registrar_procedencia)

    return {
        "config": cfg_path,
        "breaker": breaker_path,
        "ledger": ledger_path,
        "logs": logs_dir,
        "provenance": prov_path,
    }


def _payload_agy_usage(
    *,
    gemini_5h: float = 0.80,
    gemini_weekly: float = 0.75,
    claude_5h: float = 0.65,
    claude_weekly: float = 0.90,
    reset_gemini_5h: str = "2026-12-20T22:00:00Z",
    reset_gemini_weekly: str = "2026-12-27T00:00:00Z",
    reset_claude_5h: str = "2026-12-20T23:00:00Z",
    reset_claude_weekly: str = "2026-12-27T00:00:00Z",
    grupos_extra: list[dict] | None = None,
) -> dict:
    """Genera un JSON identico al de `agy usage --json`."""
    grupos = [
        {
            "name": "Gemini Models",
            "buckets": [
                {
                    "id": "gemini-weekly",
                    "window": "weekly",
                    "remaining_fraction": gemini_weekly,
                    "reset_time": reset_gemini_weekly,
                },
                {
                    "id": "gemini-5h",
                    "window": "5h",
                    "remaining_fraction": gemini_5h,
                    "reset_time": reset_gemini_5h,
                },
            ],
        },
        {
            "name": "Claude and GPT models",
            "buckets": [
                {
                    "id": "3p-weekly",
                    "window": "weekly",
                    "remaining_fraction": claude_weekly,
                    "reset_time": reset_claude_weekly,
                },
                {
                    "id": "3p-5h",
                    "window": "5h",
                    "remaining_fraction": claude_5h,
                    "reset_time": reset_claude_5h,
                },
            ],
        },
    ]
    if grupos_extra:
        grupos.extend(grupos_extra)
    return {"status": "SUCCESS", "command": {"data": {"groups": grupos}}}


def _cuotas_desde_payload(config: dict, payload: dict) -> dict:
    """Ejecuta `leer_cuotas_agy` sobre un payload falso sin tocar binarios reales."""
    return bolsas_motores.leer_cuotas_agy(
        config,
        agy_bin="agy-falso.exe",
        ejecutar=lambda *a, **k: SimpleNamespace(
            returncode=0, stdout=json.dumps(payload), stderr=""
        ),
    )


class _PopenFalso:
    """Proceso falso configurable para simular ejecucion sincrona en `runner`."""

    def __init__(self, *, returncode: int = 0, stdout: str = "", stderr: str = "", expira: bool = False):
        self.pid = 7777
        self._rc = returncode
        self._stdout = stdout
        self._stderr = stderr
        self._expira = expira
        self.returncode = None

    def escribir_salidas(self, fo, fe) -> None:
        if self._stdout:
            fo.write(self._stdout.encode("utf-8"))
            fo.flush()
        if self._stderr:
            fe.write(self._stderr.encode("utf-8"))
            fe.flush()

    def wait(self, timeout=None):
        if self._expira:
            raise subprocess.TimeoutExpired(cmd="fake", timeout=timeout)
        self.returncode = self._rc
        return self._rc

    def poll(self):
        """Como un `Popen` real: `None` mientras el hijo sigue vivo (`expira`)."""
        return None if self._expira else self._rc


# --- (a) Cascada sin tiers (legacy `orden_cascada`) y extensibilidad a 4+ bolsas ---


def test_cascada_tres_bolsas_y_caida_progresiva(tmp_path, monkeypatch):
    """Compatibilidad: sin `cascada_por_tier`, mantiene la cascada plana `orden_cascada`."""
    rutas = _aislar_entorno(tmp_path, monkeypatch)
    cfg = bolsas_motores.cargar_config(rutas["config"])
    cfg.pop("cascada_por_tier", None)
    bolsas_motores.guardar_config(cfg, rutas["config"])

    # 1) Todas con cuota -> agy-gemini (modelo_default ahora gemini-4-neon-medium)
    cuotas_ok = _cuotas_desde_payload(cfg, _payload_agy_usage())
    sel1 = bolsas_motores.resolver_motor_rol("programador", cuotas=cuotas_ok)
    assert sel1["bolsa_id"] == "agy-gemini"
    assert sel1["motor"] == "agy"
    assert sel1["provider"] == "agy"
    assert sel1["model"] == "gemini-4-neon-medium"
    assert sel1["tier"] == "mid"
    assert sel1["candidatas_restantes"] == ["agy-claude", "openrouter"]

    # 2) agy-gemini agotada -> cae a agy-claude
    cuotas_claude = _cuotas_desde_payload(cfg, _payload_agy_usage(gemini_5h=0.05))
    sel2 = bolsas_motores.resolver_motor_rol("programador", cuotas=cuotas_claude)
    assert sel2["bolsa_id"] == "agy-claude"
    assert sel2["motor"] == "agy"
    assert sel2["model"] == "claude-sonnet-5-5-low"
    assert sel2["candidatas_restantes"] == ["openrouter"]
    assert [d["bolsa_id"] for d in sel2["bolsas_descartadas"]] == ["agy-gemini"]

    # 3) agy-gemini y agy-claude agotadas -> cae a openrouter (SSOT)
    cuotas_or = _cuotas_desde_payload(cfg, _payload_agy_usage(gemini_5h=0.02, claude_weekly=0.04))
    sel3 = bolsas_motores.resolver_motor_rol("programador", cuotas=cuotas_or)
    assert sel3["bolsa_id"] == "openrouter"
    assert sel3["motor"] == "cline"
    assert sel3["provider"] == "openrouter"
    assert sel3["model"] == "@preset/ejecutor-cohere-fp8"
    assert sel3["candidatas_restantes"] == []
    assert [d["bolsa_id"] for d in sel3["bolsas_descartadas"]] == ["agy-gemini", "agy-claude"]


def test_allowlist_agy_gemini_incluye_neon_xhigh_y_defaults_alineados_a_tiers(tmp_path, monkeypatch):
    """`gemini-4-neon-xhigh` figura en la allowlist real y los defaults coinciden con los tiers."""
    cfg_real = json.loads(_CONFIG_REAL.read_text(encoding="utf-8"))
    bolsa_real = cfg_real["bolsas"]["agy-gemini"]
    assert "gemini-4-neon-xhigh" in bolsa_real["modelos_permitidos"]
    assert bolsa_real["modelo_default"] == "gemini-4-neon-medium"
    assert bolsa_real["modelos_por_rol"] == {
        "arquitecto-ecosistema": "gemini-4-neon-xhigh",
        "despachador": "gemini-4-neon-xhigh",
        "documentador": "gemini-4-neon-low",
        "control-costos": "gemini-4-neon-low",
        "consulta-genealogia": "gemini-4-neon-low",
    }

    rutas = _aislar_entorno(tmp_path, monkeypatch)
    cfg = bolsas_motores.cargar_config(rutas["config"])
    cuotas = _cuotas_desde_payload(cfg, _payload_agy_usage())

    sel = bolsas_motores.resolver_motor_rol(
        "arquitecto-ecosistema",
        bolsa_override="agy-gemini",
        modelo_override="gemini-4-neon-xhigh",
        politica_override="solo-bolsa",
        cuotas=cuotas,
    )
    assert sel["bolsa_id"] == "agy-gemini"
    assert sel["motor"] == "agy"
    assert sel["model"] == "gemini-4-neon-xhigh"
    assert sel["politica"] == "solo-bolsa"
    assert sel["candidatas_restantes"] == []

    with pytest.raises(ValueError, match="no esta permitido"):
        bolsas_motores.resolver_motor_rol(
            "arquitecto-ecosistema",
            bolsa_override="agy-gemini",
            modelo_override="gemini-inexistente-xhigh",
            politica_override="solo-bolsa",
            cuotas=cuotas,
        )


def test_extensibilidad_cuatro_o_mas_bolsas_solo_por_config(tmp_path, monkeypatch):
    rutas = _aislar_entorno(tmp_path, monkeypatch)
    cfg = bolsas_motores.cargar_config(rutas["config"])
    # 1) Sin cascada_por_tier: usa orden_cascada extensible a 4 bolsas
    cfg.pop("cascada_por_tier", None)
    cfg["orden_cascada"] = ["agy-gemini", "agy-extra", "agy-claude", "openrouter"]
    cfg["bolsas"]["agy-extra"] = {
        "motor": "agy",
        "habilitada": True,
        "grupo_cuota": "Extra Models",
        "bucket_ids": ["extra-5h", "extra-weekly"],
        "piso_reserva_fraccion": 0.15,
        "modelo_default": "extra-model-fast",
        "modelos_por_rol": {"documentador": "extra-model-doc"},
        "modelos_permitidos": ["extra-model-fast", "extra-model-doc"],
        "modo_permisos": "accept-edits",
    }
    bolsas_motores.guardar_config(cfg, rutas["config"])

    payload = _payload_agy_usage(
        gemini_5h=0.01,
        grupos_extra=[
            {
                "name": "Extra Models",
                "buckets": [
                    {"id": "extra-5h", "window": "5h", "remaining_fraction": 0.40, "reset_time": "2026-12-20T22:00:00Z"},
                    {"id": "extra-weekly", "window": "weekly", "remaining_fraction": 0.50, "reset_time": "2026-12-27T00:00:00Z"},
                ],
            }
        ],
    )
    cuotas = _cuotas_desde_payload(cfg, payload)
    sel = bolsas_motores.resolver_motor_rol("documentador", cuotas=cuotas)

    assert sel["bolsa_id"] == "agy-extra"
    assert sel["motor"] == "agy"
    assert sel["model"] == "extra-model-doc"
    assert sel["candidatas_restantes"] == ["agy-claude", "openrouter"]


def test_cuotas_error_binario_o_timeout_cae_a_openrouter_en_low_y_bloquea_mid_high(tmp_path, monkeypatch):
    """Paso 3: timeout en `agy usage` mantiene bolsas agy (`cuota_no_verificada`); otros errores
    de cuota caen a openrouter en `low` y bloquean `mid`/`high`; binario ausente escala."""
    rutas = _aislar_entorno(tmp_path, monkeypatch)
    cfg = bolsas_motores.cargar_config(rutas["config"])

    llamadas_to = {"n": 0}

    def timeout_exec(*a, **k):
        llamadas_to["n"] += 1
        raise subprocess.TimeoutExpired(cmd="agy", timeout=15)

    cuotas_to = bolsas_motores.leer_cuotas_agy(cfg, agy_bin="agy-falso.exe", ejecutar=timeout_exec)
    assert cuotas_to["ok"] is False
    assert cuotas_to["cuota_no_verificada"] is True
    assert llamadas_to["n"] == 2  # consulta inicial + 1 reintento automatico
    assert cuotas_to["buckets_por_bolsa"]["agy-gemini"]["disponible"] is True
    assert cuotas_to["buckets_por_bolsa"]["agy-gemini"]["cuota_no_verificada"] is True
    assert cuotas_to["buckets_por_bolsa"]["agy-gemini"]["motivo"] == bolsas_motores.MOTIVO_AGY_USAGE_TIMEOUT

    # Timeout en `agy usage` NO descarta bolsas agy en ningun tier
    for rol, tier_esp in (
        ("documentador", "low"),
        ("programador", "mid"),
        ("arquitecto-ecosistema", "high"),
    ):
        sel_to = bolsas_motores.resolver_motor_rol(rol, cuotas=cuotas_to)
        assert sel_to["bolsa_id"] == "agy-gemini"
        assert sel_to["tier"] == tier_esp
        assert sel_to["cuota_no_verificada"] is True
        assert sel_to["motivo_clasificado"] == bolsas_motores.MOTIVO_AGY_USAGE_TIMEOUT

    # Error de cuota no-auth/no-timeout (p. ej. servicio de cuotas sin datos) cae a openrouter en low
    cuotas_err = bolsas_motores.leer_cuotas_agy(
        cfg,
        agy_bin="agy-falso.exe",
        ejecutar=lambda *a, **k: SimpleNamespace(
            returncode=0, stdout=json.dumps({"status": "ERROR", "error": "usage_backend_unavailable"}), stderr=""
        ),
    )
    assert cuotas_err["ok"] is False
    sel_low = bolsas_motores.resolver_motor_rol("documentador", cuotas=cuotas_err)
    assert sel_low["bolsa_id"] == "openrouter"
    assert sel_low["tier"] == "low"

    # En tier mid y high (sin openrouter en cascada), falla cerrado
    with pytest.raises(bolsas_motores.BolsaNoDisponibleError):
        bolsas_motores.resolver_motor_rol("programador", cuotas=cuotas_err)
    with pytest.raises(bolsas_motores.BolsaNoDisponibleError):
        bolsas_motores.resolver_motor_rol("arquitecto-ecosistema", cuotas=cuotas_err)

    # Si openrouter tambien esta deshabilitada -> low tambien falla cerrado
    cfg["bolsas"]["openrouter"]["habilitada"] = False
    bolsas_motores.guardar_config(cfg, rutas["config"])
    with pytest.raises(bolsas_motores.BolsaNoDisponibleError):
        bolsas_motores.resolver_motor_rol("documentador", cuotas=cuotas_err)


# --- (b) Piso de reserva (5h y semanal) y modelos_por_rol ---


@pytest.mark.parametrize(
    ("gemini_5h", "gemini_weekly", "esperada"),
    [
        (0.099, 0.90, "agy-claude"),  # 5h bajo piso 0.10 -> high cae a agy-claude
        (0.90, 0.099, "agy-claude"),  # semanal bajo piso 0.10 -> high cae a agy-claude
        (0.10, 0.10, "agy-gemini"),   # exactamente en el piso sigue disponible
    ],
)
def test_piso_reserva_fraccion_5h_y_semanal(tmp_path, monkeypatch, gemini_5h, gemini_weekly, esperada):
    rutas = _aislar_entorno(tmp_path, monkeypatch)
    cfg = bolsas_motores.cargar_config(rutas["config"])
    cuotas = _cuotas_desde_payload(
        cfg, _payload_agy_usage(gemini_5h=gemini_5h, gemini_weekly=gemini_weekly)
    )
    sel = bolsas_motores.resolver_motor_rol("arquitecto-ecosistema", cuotas=cuotas)
    assert sel["bolsa_id"] == esperada


def test_modelos_por_rol_arquitecto_y_default_para_otros_roles(tmp_path, monkeypatch):
    rutas = _aislar_entorno(tmp_path, monkeypatch)
    cfg = bolsas_motores.cargar_config(rutas["config"])
    cuotas = _cuotas_desde_payload(cfg, _payload_agy_usage())

    sel_arq = bolsas_motores.resolver_motor_rol("arquitecto-ecosistema", cuotas=cuotas)
    assert sel_arq["bolsa_id"] == "agy-gemini"
    assert sel_arq["model"] == "gemini-4-neon-xhigh"
    assert sel_arq["tier"] == "high"

    sel_prog = bolsas_motores.resolver_motor_rol("rol-aula", cuotas=cuotas)
    assert sel_prog["agent_id"] == "programador"
    assert sel_prog["model"] == "gemini-4-neon-medium"
    assert sel_prog["tier"] == "mid"

    sel_doc = bolsas_motores.resolver_motor_rol("documentador", cuotas=cuotas)
    assert sel_doc["agent_id"] == "documentador"
    assert sel_doc["model"] == "gemini-4-neon-low"
    assert sel_doc["tier"] == "low"


# --- (c) Activacion, persistencia y expiracion del circuit breaker ---


def test_circuit_breaker_activacion_persistencia_y_expiracion(tmp_path, monkeypatch):
    rutas = _aislar_entorno(tmp_path, monkeypatch)
    cfg = bolsas_motores.cargar_config(rutas["config"])
    t0 = datetime(2026, 12, 20, 17, 0, 0, tzinfo=UTC)
    reset_5h = "2026-12-20T18:30:00Z"

    # Al inicio no existe el archivo
    assert bolsas_motores.cargar_estado_breaker(rutas["breaker"]) == {}
    assert not rutas["breaker"].exists()

    # persistir_breaker=False (simulacion/dry-run) NO escribe agy_estado.json
    cuotas_bajas = _cuotas_desde_payload(
        cfg, _payload_agy_usage(gemini_5h=0.05, reset_gemini_5h=reset_5h)
    )
    sel_sim = bolsas_motores.resolver_motor_rol(
        "arquitecto-ecosistema", cuotas=cuotas_bajas, ahora_utc=t0, persistir_breaker=False
    )
    assert sel_sim["bolsa_id"] == "agy-claude"
    assert sel_sim["model"] == "claude-sonnet-5-5-medium"
    assert not rutas["breaker"].exists()

    # persistir_breaker=True activa y persiste el bloqueo en agy_estado.json
    sel_real = bolsas_motores.resolver_motor_rol(
        "arquitecto-ecosistema", cuotas=cuotas_bajas, ahora_utc=t0, persistir_breaker=True
    )
    assert sel_real["bolsa_id"] == "agy-claude"
    assert rutas["breaker"].is_file()
    persistido = bolsas_motores.cargar_estado_breaker(rutas["breaker"])
    assert persistido["agy-gemini"]["bloqueada_hasta_utc"] == reset_5h
    assert "cuota_baja_piso" in persistido["agy-gemini"]["motivo"]

    # Incluso si las cuotas subieran, mientras no venza el breaker se descarta agy-gemini
    cuotas_altas = _cuotas_desde_payload(cfg, _payload_agy_usage(gemini_5h=0.95))
    sel_durante = bolsas_motores.resolver_motor_rol(
        "arquitecto-ecosistema", cuotas=cuotas_altas, ahora_utc=t0 + timedelta(minutes=30)
    )
    assert sel_durante["bolsa_id"] == "agy-claude"
    descartes_gemini = [
        d for d in sel_durante["bolsas_descartadas"] if d["bolsa_id"] == "agy-gemini"
    ]
    assert len(descartes_gemini) == 1
    motivo_cb = descartes_gemini[0]["motivo"]
    assert motivo_cb.startswith("circuit_breaker:")
    assert "(hasta 2026-12-20 13:30:00 (Lima))" in motivo_cb
    assert "18:30:00Z" not in motivo_cb
    # Y en tier mid el breaker activo en Gemini salta directo a agy-claude (claude-sonnet-5-5-low), sin rotar Gemini ni tocar OR
    sel_mid_brk = bolsas_motores.resolver_motor_rol(
        "programador", cuotas=cuotas_altas, ahora_utc=t0 + timedelta(minutes=30)
    )
    assert sel_mid_brk["bolsa_id"] == "agy-claude"
    assert sel_mid_brk["model"] == "claude-sonnet-5-5-low"
    # Si Claude tambien esta sin cuota, mid bloquea de inmediato (nunca OpenRouter)
    cuotas_sin_claude = _cuotas_desde_payload(cfg, _payload_agy_usage(gemini_5h=0.95, claude_5h=0.02))
    with pytest.raises(bolsas_motores.BolsaNoDisponibleError):
        bolsas_motores.resolver_motor_rol(
            "programador", cuotas=cuotas_sin_claude, ahora_utc=t0 + timedelta(minutes=30)
        )

    # Al pasar bloqueada_hasta_utc expira automaticamente y vuelve a agy-gemini
    t_expirado = datetime(2026, 12, 20, 18, 30, 1, tzinfo=UTC)
    bloqueada, _ = bolsas_motores.esta_bloqueada("agy-gemini", persistido, t_expirado)
    assert bloqueada is False
    sel_despues = bolsas_motores.resolver_motor_rol(
        "arquitecto-ecosistema", cuotas=cuotas_altas, ahora_utc=t_expirado
    )
    assert sel_despues["bolsa_id"] == "agy-gemini"
    assert sel_despues["model"] == "gemini-4-neon-xhigh"


# --- (d) Fallback automatico solo ante cuota/rate-limit/auth/binario ---


@pytest.mark.parametrize(
    ("rc", "stderr", "error_txt", "esperado"),
    [
        (1, "429 RESOURCE_EXHAUSTED: quota exceeded", "", True),
        (1, "", "Rate limit reached for model", True),
        (1, "User is not logged in; auth required", "", True),
        (127, "[Errno 2] No such file or directory: 'agy'", "", True),
        (1, "'agy' is not recognized as an internal or external command", "", True),
        (1, "AssertionError: 1 != 2", "", False),
        (1, "", "Task failed due to syntax error", False),
        (0, "429 warning", "", False),
    ],
)
def test_es_error_fallback_agy_clasifica_solo_errores_de_motor(rc, stderr, error_txt, esperado):
    es_fb, motivo = bolsas_motores.es_error_fallback_agy(rc, stderr, error_txt)
    assert es_fb is esperado
    if esperado:
        assert motivo.startswith("fallback_agy:")
    else:
        assert motivo == ""


def test_runner_fallback_cascada_agy_gemini_claude_openrouter(tmp_path, monkeypatch):
    """Compatibilidad: sin `cascada_por_tier`, recorre `agy-gemini -> agy-claude -> openrouter`."""
    rutas = _aislar_entorno(tmp_path, monkeypatch)
    cfg = bolsas_motores.cargar_config(rutas["config"])
    cfg.pop("cascada_por_tier", None)
    bolsas_motores.guardar_config(cfg, rutas["config"])
    cuotas = _cuotas_desde_payload(cfg, _payload_agy_usage())
    monkeypatch.setattr(bolsas_motores, "leer_cuotas_agy", lambda *a, **k: cuotas)

    comandos_lanzados: list[list[str]] = []

    def fake_popen(cmd, stdout=None, stderr=None, **kwargs):
        comandos_lanzados.append(list(cmd))
        n = len(comandos_lanzados)
        if n == 1:
            # 1) agy-gemini falla por cuota/429
            proc = _PopenFalso(returncode=1, stderr="HTTP 429 quota exhausted")
            proc.escribir_salidas(stdout, stderr)
            return proc
        if n == 2:
            # 2) agy-claude falla tambien por agotamiento real de cuota
            proc = _PopenFalso(returncode=1, stderr="HTTP 429 RESOURCE_EXHAUSTED: quota exceeded")
            proc.escribir_salidas(stdout, stderr)
            return proc
        # 3) openrouter (cline-cli) completa con procedencia valida
        modelo_ssot = "@preset/ejecutor-cohere-fp8"
        jsonl = (
            json.dumps({"type": "say", "say": "text", "text": "Completado"}) + "\n"
            + json.dumps(
                {
                    "type": "run_result",
                    "finishReason": "completed",
                    "model": {"id": modelo_ssot, "provider": "openrouter"},
                    "usage": {"inputTokens": 100, "outputTokens": 20, "totalCost": 0.0012},
                }
            )
            + "\n"
        )
        proc = _PopenFalso(returncode=0, stdout=jsonl)
        proc.escribir_salidas(stdout, stderr)
        return proc

    monkeypatch.setattr(runner.subprocess, "Popen", fake_popen)

    res = lanzar_agente_rol("programador", "corregir bug", detach=False, dry_run=False, forzar=True)

    assert len(comandos_lanzados) == 3
    assert res["completado"] is True
    assert res["motor"] == "openrouter"
    assert res["bolsa_id"] == "openrouter"
    assert res["fallback_desde"] == "agy-gemini -> agy-claude"
    assert res["costo_openrouter_usd"] == pytest.approx(0.0012)
    assert res["cierre"]["fallback_desde"] == "agy-gemini -> agy-claude"

    # El circuit breaker quedo persistido para las dos bolsas fallidas
    breaker = bolsas_motores.cargar_estado_breaker(rutas["breaker"])
    assert "agy-gemini" in breaker
    assert "agy-claude" in breaker


def test_runner_no_hace_fallback_ante_error_normal_ni_timeout(tmp_path, monkeypatch):
    rutas = _aislar_entorno(tmp_path, monkeypatch)
    cfg = bolsas_motores.cargar_config(rutas["config"])
    cuotas = _cuotas_desde_payload(cfg, _payload_agy_usage())
    monkeypatch.setattr(bolsas_motores, "leer_cuotas_agy", lambda *a, **k: cuotas)

    # Caso A: error normal de tarea en agy-gemini -> NO salta a agy-claude
    intentos: list[list[str]] = []

    def popen_error_tarea(cmd, stdout=None, stderr=None, **kwargs):
        intentos.append(list(cmd))
        proc = _PopenFalso(returncode=1, stderr="pytest failed: AssertionError")
        proc.escribir_salidas(stdout, stderr)
        return proc

    monkeypatch.setattr(runner.subprocess, "Popen", popen_error_tarea)
    res_err = lanzar_agente_rol("programador", "tarea normal", detach=False, forzar=True)
    assert len(intentos) == 1
    assert res_err["completado"] is False
    assert res_err["motor"] == "agy"
    assert res_err["bolsa_id"] == "agy-gemini"
    assert "fallback_desde" not in res_err
    assert bolsas_motores.cargar_estado_breaker(rutas["breaker"]) == {}

    # Caso B: timeout del hijo -> NO salta y NO activa breaker
    intentos_to: list[list[str]] = []

    def popen_timeout(cmd, stdout=None, stderr=None, **kwargs):
        intentos_to.append(list(cmd))
        return _PopenFalso(returncode=-1, expira=True)

    monkeypatch.setattr(runner.subprocess, "Popen", popen_timeout)
    monkeypatch.setattr(runner, "_esperar_hijo", lambda *a, **k: runner._SIGUE_CORRIENDO)
    monkeypatch.setattr(runner.presupuesto, "detener_proceso", lambda _pid: True)
    res_to = lanzar_agente_rol("programador", "tarea lenta", timeout=1, detach=False, forzar=True)
    assert len(intentos_to) == 1
    assert res_to["timeout"] is True
    assert res_to["estado"] == "detenido_por_timeout"
    assert res_to["motor"] == "agy"
    assert res_to["bolsa_id"] == "agy-gemini"
    assert bolsas_motores.cargar_estado_breaker(rutas["breaker"]) == {}


# --- (e) CLI de bolsas_motores ---


def test_cli_estado_json_y_simular(tmp_path, monkeypatch, capsys):
    rutas = _aislar_entorno(tmp_path, monkeypatch)
    cfg = bolsas_motores.cargar_config(rutas["config"])
    cuotas = _cuotas_desde_payload(cfg, _payload_agy_usage())

    rc = bolsas_motores.main(
        ["--estado"],
        ruta_config_path=rutas["config"],
        ruta_breaker_path=rutas["breaker"],
        cuotas_inyectadas=cuotas,
    )
    out = capsys.readouterr().out
    assert rc == 0
    assert "Estado multi-bolsa" in out
    assert "agy-gemini" in out
    assert "Lima" in out

    rc_json = bolsas_motores.main(
        ["--estado", "--json"],
        ruta_config_path=rutas["config"],
        ruta_breaker_path=rutas["breaker"],
        cuotas_inyectadas=cuotas,
    )
    datos = json.loads(capsys.readouterr().out)
    assert rc_json == 0
    assert datos["politica_activa"] == "cascada"
    assert datos["bolsas"]["agy-gemini"]["cuota_disponible"] is True

    rc_sim = bolsas_motores.main(
        ["--simular", "arquitecto-ecosistema", "--json"],
        ruta_config_path=rutas["config"],
        ruta_breaker_path=rutas["breaker"],
        cuotas_inyectadas=cuotas,
    )
    sim = json.loads(capsys.readouterr().out)
    assert rc_sim == 0
    assert sim["bolsa_id"] == "agy-gemini"
    assert sim["model"] == "gemini-4-neon-xhigh"
    assert sim["tier"] == "high"
    assert not rutas["breaker"].exists()


def test_cli_admin_modelos_orden_politica_habilitar_y_reset_breaker(tmp_path, monkeypatch, capsys):
    rutas = _aislar_entorno(tmp_path, monkeypatch)

    # --cambiar-modelo valida modelos_permitidos y permite override con --forzar
    rc_bad = bolsas_motores.main(
        ["--bolsa", "agy-gemini", "--cambiar-modelo", "modelo-no-listado"],
        ruta_config_path=rutas["config"],
        ruta_breaker_path=rutas["breaker"],
    )
    assert rc_bad == 2
    assert "no permitido" in capsys.readouterr().err

    rc_forzar = bolsas_motores.main(
        ["--bolsa", "agy-gemini", "--cambiar-modelo", "modelo-experimental", "--forzar"],
        ruta_config_path=rutas["config"],
        ruta_breaker_path=rutas["breaker"],
    )
    assert rc_forzar == 0
    capsys.readouterr()
    assert bolsas_motores.cargar_config(rutas["config"])["bolsas"]["agy-gemini"]["modelo_default"] == "modelo-experimental"

    # --cambiar-modelo por rol
    rc_rol = bolsas_motores.main(
        ["--bolsa", "agy-gemini", "--rol", "programador", "--cambiar-modelo", "gemini-helium-high"],
        ruta_config_path=rutas["config"],
        ruta_breaker_path=rutas["breaker"],
    )
    assert rc_rol == 0
    capsys.readouterr()
    assert (
        bolsas_motores.cargar_config(rutas["config"])["bolsas"]["agy-gemini"]["modelos_por_rol"]["programador"]
        == "gemini-helium-high"
    )

    # --cambiar-orden
    rc_ord = bolsas_motores.main(
        ["--cambiar-orden", "agy-claude,openrouter,agy-gemini"],
        ruta_config_path=rutas["config"],
        ruta_breaker_path=rutas["breaker"],
    )
    assert rc_ord == 0
    capsys.readouterr()
    assert bolsas_motores.cargar_config(rutas["config"])["orden_cascada"] == [
        "agy-claude",
        "openrouter",
        "agy-gemini",
    ]

    # --politica solo-bolsa y regreso a cascada
    rc_pol_bad = bolsas_motores.main(
        ["--politica", "solo-bolsa"],
        ruta_config_path=rutas["config"],
        ruta_breaker_path=rutas["breaker"],
    )
    assert rc_pol_bad == 2
    capsys.readouterr()

    rc_pol = bolsas_motores.main(
        ["--politica", "solo-bolsa", "--bolsa", "agy-claude"],
        ruta_config_path=rutas["config"],
        ruta_breaker_path=rutas["breaker"],
    )
    assert rc_pol == 0
    capsys.readouterr()
    cfg_pol = bolsas_motores.cargar_config(rutas["config"])
    assert cfg_pol["politica_activa"] == "solo-bolsa"
    assert cfg_pol["bolsa_forzada"] == "agy-claude"

    # --deshabilitar / --habilitar
    assert bolsas_motores.main(["--deshabilitar", "agy-gemini"], ruta_config_path=rutas["config"]) == 0
    assert bolsas_motores.cargar_config(rutas["config"])["bolsas"]["agy-gemini"]["habilitada"] is False
    assert bolsas_motores.main(["--habilitar", "agy-gemini"], ruta_config_path=rutas["config"]) == 0
    assert bolsas_motores.cargar_config(rutas["config"])["bolsas"]["agy-gemini"]["habilitada"] is True
    capsys.readouterr()

    # --reset-breaker individual y global
    bolsas_motores.bloquear_bolsa("agy-gemini", "cuota", cooldown_min=15, ruta=rutas["breaker"])
    bolsas_motores.bloquear_bolsa("agy-claude", "cuota", cooldown_min=15, ruta=rutas["breaker"])
    assert bolsas_motores.main(
        ["--reset-breaker", "agy-gemini"],
        ruta_config_path=rutas["config"],
        ruta_breaker_path=rutas["breaker"],
    ) == 0
    estado_parcial = bolsas_motores.cargar_estado_breaker(rutas["breaker"])
    assert "agy-gemini" not in estado_parcial
    assert "agy-claude" in estado_parcial

    assert bolsas_motores.main(
        ["--reset-breaker"],
        ruta_config_path=rutas["config"],
        ruta_breaker_path=rutas["breaker"],
    ) == 0
    assert bolsas_motores.cargar_estado_breaker(rutas["breaker"]) == {}


# --- (f) Traduccion de salida JSON de agy a .cierre.json ---


def test_cierre_agy_traduce_json_a_cierre_con_trazabilidad_y_procedencia_valida(tmp_path, monkeypatch):
    rutas = _aislar_entorno(tmp_path, monkeypatch)
    out_path = rutas["logs"] / "deleg_agy123.out.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    meta_path = rutas["logs"] / "deleg_agy123.meta.json"
    cierre_path = rutas["logs"] / "deleg_agy123.cierre.json"

    out_path.write_text(
        json.dumps(
            {
                "status": "SUCCESS",
                "model": "gemini-helium-medium",
                "response": "Entrega cerrada correctamente",
                "num_turns": 3,
                "duration_seconds": 4.25,
                "usage": {"input_tokens": 1000, "cache_read_tokens": 600, "output_tokens": 150},
            }
        ),
        encoding="utf-8",
    )
    meta_path.write_text(
        json.dumps(
            {
                "agent_id": "arquitecto-ecosistema",
                "provider": "agy",
                "model": "gemini-helium-medium",
                "clave": "clave-agy-test-001",
                "panel": str(rutas["ledger"]),
                "pid": 9999,
                "motor": "agy",
                "bolsa_id": "agy-gemini",
                "fallback_desde": "agy-extra",
            }
        ),
        encoding="utf-8",
    )

    res_cierre = cierre.cerrar_despacho(out_path, returncode=0)

    assert res_cierre["estado"] == "completado"
    assert res_cierre["estado"] != "procedencia_rechazada"
    assert res_cierre["motor"] == "agy"
    assert res_cierre["bolsa_id"] == "agy-gemini"
    assert res_cierre["costo_usd"] == 0.0
    assert res_cierre["costo_openrouter_usd"] == 0.0
    assert res_cierre["fallback_desde"] == "agy-extra"
    assert res_cierre["procedencia"] == "MATCH"
    assert res_cierre["verificado"] is True
    assert res_cierre["inputTokens"] == 1000
    assert res_cierre["cacheReadTokens"] == 600
    assert res_cierre["outputTokens"] == 150
    assert res_cierre["iterations"] == 3
    assert res_cierre["durationMs"] == 4250
    assert res_cierre["tasaCache"] == pytest.approx(0.6)

    en_disco = json.loads(cierre_path.read_text(encoding="utf-8"))
    assert en_disco["motor"] == "agy"
    assert en_disco["bolsa_id"] == "agy-gemini"
    assert en_disco["costo_openrouter_usd"] == 0.0
    assert en_disco["fallback_desde"] == "agy-extra"

    # Idempotente en segunda llamada
    assert cierre.cerrar_despacho(out_path, returncode=0) == en_disco


# --- (g) --model explicito en memoria_consolidador.construir_comando_ejecutor('agy', ...) ---


def test_memoria_consolidador_construir_comando_agy_incluye_model_explicito(tmp_path, monkeypatch):
    rutas = _aislar_entorno(tmp_path, monkeypatch)
    _preparar_hooks_agy(tmp_path)
    cfg = bolsas_motores.cargar_config(rutas["config"])
    cfg["bolsas"]["agy-gemini"]["modelos_por_rol"]["documentador"] = "gemini-4-hydrogen-low"
    bolsas_motores.guardar_config(cfg, rutas["config"])

    cmd = memoria_consolidador.construir_comando_ejecutor(
        "agy",
        "Consolida cierre",
        raiz=tmp_path,
        agy_bin="agy-falso.exe",
        timeout_s=120,
    )

    assert cmd[0] == "agy-falso.exe"
    assert "--model" in cmd
    idx_modelo = cmd.index("--model")
    assert cmd[idx_modelo + 1] == "gemini-4-hydrogen-low"
    assert "--print-timeout" in cmd
    assert "-p" in cmd


# --- (h) Permisos headless auto, validacion estricta de cierre agy y fallback sin breaker ---


def test_cierre_agy_falla_con_denied_actions_y_no_bloquea_idempotencia(tmp_path, monkeypatch):
    rutas = _aislar_entorno(tmp_path, monkeypatch)
    out_path = rutas["logs"] / "deleg_agy_denied.out.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    cierre_path = rutas["logs"] / "deleg_agy_denied.cierre.json"
    clave = "clave-agy-denied-001"

    # Simula un registro previo "lanzado" en el ledger para verificar que "fallido" lo reemplaza como ultimo estado
    ledger.anotar_despacho(clave, rutas["ledger"], estado="lanzado")
    out_path.write_text(
        json.dumps(
            {
                "status": "SUCCESS",
                "model": "gemini-helium-low",
                "response": "",
                "denied_actions": [{"action": "command", "display_name": "Bash"}],
            }
        ),
        encoding="utf-8",
    )
    meta = {
        "agent_id": "consulta-genealogia",
        "provider": "agy",
        "model": "gemini-helium-low",
        "clave": clave,
        "panel": str(rutas["ledger"]),
        "pid": 4321,
        "motor": "agy",
        "bolsa_id": "agy-gemini",
    }

    cierre_obj, _metricas, _proc = bolsas_motores.construir_cierre_agy(out_path, meta, returncode=0)
    assert cierre_obj["estado"] != "completado"
    assert cierre_obj["estado"] == "fallido"
    assert cierre_obj["verificado"] is False
    assert cierre_obj["motivo_fallo"] == "acciones_denegadas_headless"
    assert "Bash" in cierre_obj["acciones_denegadas"]
    assert cierre_obj["denied_actions"] == [{"action": "command", "display_name": "Bash"}]
    assert cierre_obj["response"] == ""

    res_exec = bolsas_motores.ejecutar_cierre_agy(
        out_path,
        meta,
        cierre_path,
        returncode=0,
        registrar_fn=lambda _p: None,
        anotar_fn=ledger.anotar_despacho,
        finops_fn=lambda *_a: None,
        archivar_fn=lambda *_a: None,
        liberar_lock_fn=lambda **_k: None,
    )
    assert res_exec["estado"] == "fallido"
    lineas = [json.loads(line) for line in rutas["ledger"].read_text(encoding="utf-8").splitlines() if line.strip()]
    assert lineas[-1]["clave"] == clave
    assert lineas[-1]["estado"] == "fallido"
    assert lineas[-1]["motivo_fallo"] == "acciones_denegadas_headless"
    assert lineas[-1]["verificado"] is False
    assert ledger.despacho_reciente(clave, rutas["ledger"]) is False


def test_cierre_agy_falla_con_response_vacia_y_acepta_response_normal(tmp_path, monkeypatch):
    rutas = _aislar_entorno(tmp_path, monkeypatch)
    out_vacio = rutas["logs"] / "deleg_agy_vacio.out.json"
    out_vacio.parent.mkdir(parents=True, exist_ok=True)
    meta = {
        "agent_id": "programador",
        "provider": "agy",
        "model": "gemini-helium-low",
        "clave": "clave-agy-vacio-001",
        "panel": str(rutas["ledger"]),
        "pid": 1111,
        "motor": "agy",
        "bolsa_id": "agy-gemini",
    }

    out_vacio.write_text(
        json.dumps({"status": "SUCCESS", "model": "gemini-helium-low", "response": "   "}),
        encoding="utf-8",
    )
    cierre_vacio, _, _ = bolsas_motores.construir_cierre_agy(out_vacio, meta, returncode=0)
    assert cierre_vacio["estado"] == "fallido"
    assert cierre_vacio["estado"] != "completado"
    assert cierre_vacio["verificado"] is False
    assert cierre_vacio["motivo_fallo"] == "respuesta_vacia_agy"

    out_ok = rutas["logs"] / "deleg_agy_ok.out.json"
    out_ok.write_text(
        json.dumps({"status": "SUCCESS", "model": "gemini-helium-low", "response": "OK_CMD"}),
        encoding="utf-8",
    )
    cierre_ok, _, _ = bolsas_motores.construir_cierre_agy(out_ok, meta, returncode=0)
    assert cierre_ok["estado"] == "completado"
    assert cierre_ok["verificado"] is True
    assert cierre_ok["response"] == "OK_CMD"
    assert "motivo_fallo" not in cierre_ok


def test_comando_agy_usa_mode_auto_desde_config_real_sin_skip_permissions(tmp_path, monkeypatch):
    rutas = _aislar_entorno(tmp_path, monkeypatch)
    cfg_real = bolsas_motores.cargar_config(_CONFIG_REAL)
    assert cfg_real["bolsas"]["agy-gemini"]["modo_permisos"] == "auto"
    assert cfg_real["bolsas"]["agy-claude"]["modo_permisos"] == "auto"

    cuotas_gemini = _cuotas_desde_payload(cfg_real, _payload_agy_usage())
    sel_gemini = bolsas_motores.resolver_motor_rol("consulta-genealogia", cuotas=cuotas_gemini)
    cmd_gem, _env_g, _ = bolsas_motores.preparar_ejecucion(
        "consulta-genealogia",
        "consulta de prueba",
        sel_gemini,
        timeout=60,
        json_output=True,
        yolo=True,
        profundidad=0,
        proposito="diario",
        construir_cline_fn=roles_repo.construir_comando,
        aplicar_proposito_fn=lambda c, _p: c,
        entorno_proposito_fn=lambda e, _p: e,
        sin_llave_fn=lambda e: e,
        dry_run=True,
    )

    cuotas_claude = _cuotas_desde_payload(cfg_real, _payload_agy_usage(gemini_5h=0.01))
    # En tier 'high' (arquitecto-ecosistema) el primer Claude es claude-sonnet-5-5-medium
    sel_claude = bolsas_motores.resolver_motor_rol("arquitecto-ecosistema", cuotas=cuotas_claude)
    assert sel_claude["bolsa_id"] == "agy-claude"
    assert sel_claude["model"] == "claude-sonnet-5-5-medium"
    cmd_cla, _env_c, _ = bolsas_motores.preparar_ejecucion(
        "arquitecto-ecosistema",
        "consulta de prueba",
        sel_claude,
        timeout=60,
        json_output=True,
        yolo=True,
        profundidad=0,
        proposito="diario",
        construir_cline_fn=roles_repo.construir_comando,
        aplicar_proposito_fn=lambda c, _p: c,
        entorno_proposito_fn=lambda e, _p: e,
        sin_llave_fn=lambda e: e,
        dry_run=True,
    )

    cmd_default = roles_repo.construir_comando_agy("programador", "hola", "gemini-helium-low")

    for cmd in (cmd_gem, cmd_cla, cmd_default):
        assert "--mode" in cmd
        assert cmd[cmd.index("--mode") + 1] == "auto"
        assert "--dangerously-skip-permissions" not in cmd

    for cmd in (cmd_gem, cmd_cla):
        assert "--settings" in cmd
        settings_obj = json.loads(cmd[cmd.index("--settings") + 1])
        allow = settings_obj["permissions"]["allow"]
        deny = settings_obj["permissions"]["deny"]
        assert allow and deny
        assert "command(*)" not in allow
        assert any(r.startswith("command(regex:") for r in allow)

    # Confirma que limpiar rutas temporales no altero nada del repo
    assert rutas["config"].is_file()


def test_construir_comando_agy_settings_regex_y_rechaza_command_asterisco():
    import re

    cfg_real = json.loads(_CONFIG_REAL.read_text(encoding="utf-8"))
    permisos = cfg_real["permisos_headless_agy"]["permissions"]
    for lista in (permisos["allow"], permisos["deny"]):
        for regla in lista:
            if not regla.startswith("command(regex:"):
                continue
            assert regla.endswith(")")
            patron = regla[len("command(regex:") : -1]
            re.compile(patron)

    with pytest.raises(ValueError, match="prohibida"):
        roles_repo.construir_comando_agy(
            "programador",
            "hola",
            "gemini-helium-low",
            settings_json={"permissions": {"allow": ["command(*)"]}},
        )

    with pytest.raises(ValueError, match="prohibida"):
        roles_repo.construir_comando_agy(
            "programador",
            "hola",
            "gemini-helium-low",
            settings_json={"permissions": {"allow": ["command(--dangerously-skip-permissions)"]}},
        )


def test_construir_comando_agy_deny_dinamico_sin_mutar_ni_debilitar(tmp_path, monkeypatch):
    """`--settings` conserva los allow/deny previos y suma write_file(.env*) y SKILL.md del repo."""
    repo = tmp_path / "repo"
    (repo / "src" / "skills" / "programador").mkdir(parents=True)
    (repo / "src" / "core").mkdir(parents=True)
    (repo / "shared" / "db").mkdir(parents=True)
    (repo / "config").mkdir()
    for directorio in (".git", ".venv", "node_modules", "__pycache__"):
        (repo / directorio).mkdir()
        # Ruido: dentro de estos directorios NADA se descubre.
        (repo / directorio / ".env").write_text("", encoding="utf-8")
    for nombre in (".env", ".env.example", ".env.local", ".env.bak-20261229"):
        (repo / nombre).write_text("", encoding="utf-8")
    (repo / "config" / "produccion.env").write_text("", encoding="utf-8")
    (repo / "notas_env.md").write_text("", encoding="utf-8")
    (repo / "src" / "skills" / "programador" / "SKILL.md").write_text("", encoding="utf-8")
    (repo / "src" / "core" / "config_roles_modelos.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(roles_repo, "_ROOT", repo)

    settings = json.loads(_CONFIG_REAL.read_text(encoding="utf-8"))["permisos_headless_agy"]
    original = json.loads(json.dumps(settings))
    cmd = roles_repo.construir_comando_agy(
        "programador", "hola", "gemini-helium-low", settings_json=settings
    )
    crudo = cmd[cmd.index("--settings") + 1]
    enviado = json.loads(crudo)
    allow = enviado["permissions"]["allow"]
    deny = enviado["permissions"]["deny"]

    # 31-dic-2026 (hueco de fronteras): el allow generico `write_file(.)` YA NO se conserva. Se
    # sustituye por las rutas LITERALES de la frontera del rol (SSOT `escribe_en`) y por el deny de
    # `no_escribe_en`/`nivel_2_en`; las reglas de COMANDO si se conservan tal cual.
    assert "write_file(.)" not in allow
    assert "write_file(.)" not in original["permissions"]["allow"]  # tampoco en la config base
    for regla in original["permissions"]["allow"]:
        assert regla in allow
    for regla in original["permissions"]["deny"]:
        assert regla in deny
    # `src/**/*.py` -> allow del directorio `src` (con deny del resto de archivos existentes).
    assert "write_file(src)" in allow
    assert "write_file(docs/bitacora_cline)" in allow
    assert "write_file(src/core/config_roles_modelos.json)" in deny
    assert "write_file(docs/memoria)" in deny

    # Descubrimiento dinamico: .env*, SKILL.md y las rutas fijas, siempre relativas.
    esperadas = (
        ".env",
        ".env.example",
        ".env.local",
        ".env.bak-20261229",
        "config/produccion.env",
        "shared/db",
        "src/core/config_roles_modelos.json",
        "src/skills/programador/SKILL.md",
    )
    for ruta in esperadas:
        assert f"write_file({ruta})" in deny, ruta
    for prohibida in (
        "write_file(.git/.env)",
        "write_file(.venv/.env)",
        "write_file(node_modules/.env)",
        "write_file(__pycache__/.env)",
        "write_file(notas_env.md)",
    ):
        assert prohibida not in deny
    assert len(deny) == len(set(deny))  # sin duplicados
    assert settings == original  # no muta la configuracion original
    assert str(tmp_path) not in crudo  # solo rutas relativas

    # Nunca permisos peligrosos.
    reglas = allow + deny
    assert "command(*)" not in reglas
    assert "write_file(*)" not in reglas
    assert not any("--dangerously-skip-permissions" in regla for regla in reglas)

    # Soporta `settings` como string y agrega deny aunque el JSON no lo traiga.
    cmd_str = roles_repo.construir_comando_agy(
        "programador",
        "hola",
        "gemini-helium-low",
        settings_json=json.dumps({"permissions": {"allow": ["write_file(.)"]}}),
    )
    enviado_str = json.loads(cmd_str[cmd_str.index("--settings") + 1])
    assert "write_file(.env)" in enviado_str["permissions"]["deny"]
    assert "write_file(.env)" in roles_repo.reglas_write_file_protegidas(repo)


def test_evaluar_fallback_agy_salta_sin_bloquear_breaker_por_respuesta_vacia_y_corta_en_denied(
    tmp_path, monkeypatch
):
    """`respuesta_vacia_agy` salta sin breaker; `denied_actions` es seguridad y NUNCA salta."""
    rutas = _aislar_entorno(tmp_path, monkeypatch)
    seleccion = {
        "bolsa_id": "agy-gemini",
        "motor": "agy",
        "model": "gemini-4-neon-low",
        "politica": "cascada",
        "candidatas_restantes": ["agy-gemini", "openrouter"],
        "pasos_restantes": [
            {"bolsa_id": "agy-gemini", "model": "gemini-4-neon-medium", "grupo_cuota": "Gemini Models"},
            {"bolsa_id": "openrouter", "model": "@preset/ejecutor-cohere-fp8", "grupo_cuota": None},
        ],
    }

    # 1) Respuesta vacia: salta al siguiente paso sin activar circuit breaker
    res_vacia = {
        "returncode": 0,
        "completado": False,
        "stdout": json.dumps({"status": "SUCCESS", "response": "   "}),
        "stderr": "",
    }
    debe_saltar, saltadas, motivos = bolsas_motores.evaluar_fallback_tras_ejecucion(
        seleccion,
        res_vacia,
        bolsas_saltadas=[],
        motivos_saltos=[],
        politica="cascada",
        ruta_breaker=rutas["breaker"],
    )
    assert debe_saltar is True
    assert saltadas == ["agy-gemini"]
    assert motivos == ["fallback_agy:respuesta_vacia_agy"]
    assert bolsas_motores.cargar_estado_breaker(rutas["breaker"]) == {}
    assert not rutas["breaker"].exists()

    # 2) denied_actions: denegacion de seguridad -> NUNCA hace fallback ni bloquea breaker
    res_denied = {
        "returncode": 0,
        "completado": False,
        "stdout": json.dumps(
            {
                "status": "SUCCESS",
                "response": "",
                "denied_actions": [{"action": "command", "display_name": "Bash"}],
            }
        ),
        "stderr": "",
    }
    debe_denied, saltadas_d, motivos_d = bolsas_motores.evaluar_fallback_tras_ejecucion(
        seleccion,
        res_denied,
        bolsas_saltadas=[],
        motivos_saltos=[],
        politica="cascada",
        ruta_breaker=rutas["breaker"],
    )
    assert debe_denied is False
    assert saltadas_d == []
    assert motivos_d == []
    assert bolsas_motores.cargar_estado_breaker(rutas["breaker"]) == {}


def test_runner_fallback_respuesta_vacia_low_avanza_sin_bucle_ni_breaker(tmp_path, monkeypatch):
    """Tier low: respuesta vacia en 2 modelos Gemini avanza a OpenRouter sin breaker ni Claude."""
    rutas = _aislar_entorno(tmp_path, monkeypatch)
    cfg = bolsas_motores.cargar_config(rutas["config"])
    cuotas = _cuotas_desde_payload(cfg, _payload_agy_usage())
    monkeypatch.setattr(bolsas_motores, "leer_cuotas_agy", lambda *a, **k: cuotas)

    comandos_lanzados: list[list[str]] = []

    def fake_popen(cmd, stdout=None, stderr=None, **kwargs):
        comandos_lanzados.append(list(cmd))
        n = len(comandos_lanzados)
        if n == 1:
            proc = _PopenFalso(
                returncode=0,
                stdout=json.dumps(
                    {"status": "SUCCESS", "model": "gemini-4-neon-low", "response": ""}
                ),
            )
            proc.escribir_salidas(stdout, stderr)
            return proc
        if n == 2:
            proc = _PopenFalso(
                returncode=0,
                stdout=json.dumps(
                    {"status": "SUCCESS", "model": "gemini-4-neon-medium", "response": "  "}
                ),
            )
            proc.escribir_salidas(stdout, stderr)
            return proc
        modelo_ssot = "@preset/ejecutor-cohere-fp8"
        jsonl = (
            json.dumps({"type": "say", "say": "text", "text": "OK"}) + "\n"
            + json.dumps(
                {
                    "type": "run_result",
                    "finishReason": "completed",
                    "model": {"id": modelo_ssot, "provider": "openrouter"},
                    "usage": {"inputTokens": 50, "outputTokens": 10, "totalCost": 0.0005},
                }
            )
            + "\n"
        )
        proc = _PopenFalso(returncode=0, stdout=jsonl)
        proc.escribir_salidas(stdout, stderr)
        return proc

    monkeypatch.setattr(runner.subprocess, "Popen", fake_popen)

    res = lanzar_agente_rol(
        "documentador", "prueba respuesta vacia low", detach=False, dry_run=False, forzar=True
    )

    assert len(comandos_lanzados) == 3
    assert res["completado"] is True
    assert res["bolsa_id"] == "openrouter"
    assert [(i["bolsa_id"], i["model"]) for i in res["intentos_motor"]] == [
        ("agy-gemini", "gemini-4-neon-low"),
        ("agy-gemini", "gemini-4-neon-medium"),
        ("openrouter", "@preset/ejecutor-cohere-fp8"),
    ]
    assert bolsas_motores.cargar_estado_breaker(rutas["breaker"]) == {}


# --- (f) Carrera al vencer la ventana del `--detach` (27-dic-2026) ---


class _PopenFalsoQueCierraTrasLaVentana(_PopenFalso):
    """Hijo simulado que sigue vivo durante `--espera` y cierra JUSTO despues de la ventana.

    `wait()` siempre expira (como un hijo que aun corre) y `poll()` informa `None` hasta la
    tercera consulta: la primera es el re-chequeo de `monitor._esperar_hijo` al vencer la ventana
    y la segunda la de `monitor._esperar_cierre_en_gracia`. Reproduce, sin `agy` real, la carrera
    del 27-dic-2026 (el hijo cerro a los 18,5 s con `--espera 18`).
    """

    def __init__(self, *, returncode=0, stdout="", stderr="", consultas_antes_de_cerrar=3):
        super().__init__(returncode=returncode, stdout=stdout, stderr=stderr)
        self._consultas = 0
        self._consultas_antes_de_cerrar = consultas_antes_de_cerrar

    def wait(self, timeout=None):
        raise subprocess.TimeoutExpired(cmd="fake", timeout=timeout)

    def poll(self):
        self._consultas += 1
        if self._consultas >= self._consultas_antes_de_cerrar:
            self.returncode = self._rc
        return self.returncode


def test_cascada_continua_si_la_bolsa_falla_al_vencer_la_ventana(tmp_path, monkeypatch):
    """Regresion: hijo que falla JUSTO despues de `--detach --espera N`.

    Evidencia del defecto: `logs/desp_arq2.out.txt` (un solo `Spawn agy-gemini`, luego «sigue en
    segundo plano» y cierre `fallido` con costo 0) frente a `logs/desp_prog2.out.txt` (3 spawns
    hasta openrouter). Con `--detach --espera N`, si el hijo de la bolsa falla justo despues de
    vencer la espera, la cascada debe intentar la bolsa siguiente en vez de quedarse `fallido`.
    """
    rutas = _aislar_entorno(tmp_path, monkeypatch)
    cfg = bolsas_motores.cargar_config(rutas["config"])
    cuotas = _cuotas_desde_payload(cfg, _payload_agy_usage())
    monkeypatch.setattr(bolsas_motores, "leer_cuotas_agy", lambda *a, **k: cuotas)
    # Sin vigilante real: el despacho es simulado y el pid falso no debe tocarse.
    monkeypatch.setattr(runner, "_lanzar_vigilante", lambda *a, **k: None)

    comandos_lanzados: list[list[str]] = []

    def fake_popen(cmd, stdout=None, stderr=None, **kwargs):
        comandos_lanzados.append(list(cmd))
        if len(comandos_lanzados) == 1:
            # 1) agy-gemini falla por respuesta vacia (no seguridad) y CIERRA al vencer la ventana.
            proc = _PopenFalsoQueCierraTrasLaVentana(
                returncode=0,
                stdout=json.dumps(
                    {
                        "status": "SUCCESS",
                        "model": "gemini-4-neon-xhigh",
                        "response": "",
                    }
                ),
            )
        else:
            # 2) agy-claude (tier high: primer Claude = sonnet medium) responde bien: la cascada se detiene aqui.
            proc = _PopenFalsoQueCierraTrasLaVentana(
                returncode=0,
                stdout=json.dumps(
                    {
                        "status": "SUCCESS",
                        "model": "claude-sonnet-5-5-medium",
                        "response": "listo",
                    }
                ),
            )
        proc.escribir_salidas(stdout, stderr)
        return proc

    monkeypatch.setattr(runner.subprocess, "Popen", fake_popen)

    res = lanzar_agente_rol(
        "arquitecto-ecosistema",
        "carrera al vencer la ventana",
        detach=True,
        espera=0.3,
        dry_run=False,
        forzar=True,
    )

    # La bolsa siguiente SI se intento (antes: un unico spawn y resultado `fallido` con costo 0).
    assert len(comandos_lanzados) == 2
    assert res["bolsa_id"] == "agy-claude"
    assert res["model"] == "claude-sonnet-5-5-medium"
    assert res["fallback_desde"] == "agy-gemini"
    assert res["returncode"] == 0
    assert bolsas_motores.cargar_estado_breaker(rutas["breaker"]) == {}


def test_sin_cierre_en_la_gracia_el_despacho_sigue_en_segundo_plano(tmp_path, monkeypatch):
    """Contraprueba: si el hijo NO cierra ni en la gracia, no se salta de bolsa (lock)."""
    rutas = _aislar_entorno(tmp_path, monkeypatch)
    cfg = bolsas_motores.cargar_config(rutas["config"])
    cuotas = _cuotas_desde_payload(cfg, _payload_agy_usage())
    monkeypatch.setattr(bolsas_motores, "leer_cuotas_agy", lambda *a, **k: cuotas)
    monkeypatch.setattr(runner, "_lanzar_vigilante", lambda *a, **k: None)
    # `monitor._esperar_hijo` resuelve la gracia por el global del modulo: se parchea ahi.
    monkeypatch.setattr(monitor, "_esperar_cierre_en_gracia", lambda *a, **k: monitor._SIGUE_CORRIENDO)

    comandos_lanzados: list[list[str]] = []

    def fake_popen(cmd, stdout=None, stderr=None, **kwargs):
        comandos_lanzados.append(list(cmd))
        proc = _PopenFalsoQueCierraTrasLaVentana(returncode=0, consultas_antes_de_cerrar=10**6)
        proc.escribir_salidas(stdout, stderr)
        return proc

    monkeypatch.setattr(runner.subprocess, "Popen", fake_popen)

    res = lanzar_agente_rol(
        "programador", "hijo que no cierra", detach=True, espera=0.2, dry_run=False, forzar=True
    )

    assert len(comandos_lanzados) == 1
    assert res["detached"] is True
    assert res["completado"] is False
    assert res["bolsa_id"] == "agy-gemini"
    assert "returncode" not in res or res["returncode"] is None


# --- Paso 1: bloqueo de overrides a Cline/OpenRouter y registro por intento ---


def test_bloquea_overrides_que_arrancan_en_cline_sin_motivo_valido(tmp_path, monkeypatch):
    rutas = _aislar_entorno(tmp_path, monkeypatch)
    cfg = bolsas_motores.cargar_config(rutas["config"])
    cuotas = _cuotas_desde_payload(cfg, _payload_agy_usage())

    # 1) --politica openrouter sin motivo
    with pytest.raises(bolsas_motores.OverrideMotorBloqueadoError, match="ECOSISTEMA_MOTIVO_OVERRIDE"):
        bolsas_motores.resolver_motor_rol("programador", politica_override="openrouter", cuotas=cuotas)

    # 2) --bolsa openrouter con cascada sin motivo
    with pytest.raises(bolsas_motores.OverrideMotorBloqueadoError, match="--motivo-override"):
        bolsas_motores.resolver_motor_rol("programador", bolsa_override="openrouter", cuotas=cuotas)

    # 3) solo-bolsa + openrouter sin motivo
    with pytest.raises(bolsas_motores.OverrideMotorBloqueadoError):
        bolsas_motores.resolver_motor_rol(
            "programador", politica_override="solo-bolsa", bolsa_override="openrouter", cuotas=cuotas
        )

    # 4) config["bolsa_forzada"] = "openrouter" sin motivo
    cfg_forzada = json.loads(json.dumps(cfg))
    cfg_forzada["bolsa_forzada"] = "openrouter"
    with pytest.raises(bolsas_motores.OverrideMotorBloqueadoError):
        bolsas_motores.resolver_motor_rol("programador", config=cfg_forzada, cuotas=cuotas)

    # 5) config["politica_activa"] = "openrouter" sin motivo
    cfg_pol = json.loads(json.dumps(cfg))
    cfg_pol["politica_activa"] = "openrouter"
    with pytest.raises(bolsas_motores.OverrideMotorBloqueadoError):
        bolsas_motores.resolver_motor_rol("programador", config=cfg_pol, cuotas=cuotas)

    # 6) ECOSISTEMA_POLITICA_MOTOR=openrouter sin motivo
    monkeypatch.setenv(bolsas_motores.ENV_POLITICA_MOTOR, "openrouter")
    with pytest.raises(bolsas_motores.OverrideMotorBloqueadoError):
        bolsas_motores.resolver_motor_rol("programador", cuotas=cuotas)
    monkeypatch.delenv(bolsas_motores.ENV_POLITICA_MOTOR, raising=False)

    # 7) motivo_override vacio, solo espacios o demasiado corto (< 5 chars), incluso con env seteado
    monkeypatch.setenv(bolsas_motores.ENV_MOTIVO_OVERRIDE, "excepcion_env_valida")
    for invalido in ("", "     ", "abc", "1234"):
        with pytest.raises(bolsas_motores.OverrideMotorBloqueadoError):
            bolsas_motores.resolver_motor_rol(
                "programador",
                politica_override="openrouter",
                motivo_override=invalido,
                cuotas=cuotas,
            )


def test_permite_override_openrouter_con_motivo_y_loguea_warning(tmp_path, monkeypatch, caplog):
    rutas = _aislar_entorno(tmp_path, monkeypatch)
    cfg = bolsas_motores.cargar_config(rutas["config"])
    cuotas = _cuotas_desde_payload(cfg, _payload_agy_usage())

    with caplog.at_level("WARNING", logger="BolsasMotores"):
        sel = bolsas_motores.resolver_motor_rol(
            "programador",
            politica_override="openrouter",
            motivo_override="  aprobado_jeremy token=secreto999  ",
            cuotas=cuotas,
        )
    assert sel["bolsa_id"] == "openrouter"
    assert sel["politica"] == "openrouter"
    assert sel["motivo_clasificado"] == bolsas_motores.MOTIVO_OVERRIDE_EXCEPCION
    assert sel["motivo_override"] is not None
    assert "aprobado_jeremy" in sel["motivo_override"]
    assert "secreto999" not in sel["motivo_override"]
    assert "Override a motor Cline/OpenRouter autorizado" in caplog.text
    assert "secreto999" not in caplog.text

    # Tope 200 caracteres y soporte por variable de entorno ECOSISTEMA_MOTIVO_OVERRIDE
    motivo_largo = "x" * 260
    monkeypatch.setenv(bolsas_motores.ENV_MOTIVO_OVERRIDE, motivo_largo)
    sel_env = bolsas_motores.resolver_motor_rol(
        "programador", bolsa_override="openrouter", cuotas=cuotas
    )
    assert sel_env["bolsa_id"] == "openrouter"
    assert sel_env["motivo_clasificado"] == bolsas_motores.MOTIVO_OVERRIDE_EXCEPCION
    assert len(sel_env["motivo_override"]) == 200


def test_override_agy_sin_motivo_permitido_con_motivo_clasificado(tmp_path, monkeypatch):
    rutas = _aislar_entorno(tmp_path, monkeypatch)
    cfg = bolsas_motores.cargar_config(rutas["config"])
    cuotas = _cuotas_desde_payload(cfg, _payload_agy_usage())

    # Cascada default sin override
    sel_def = bolsas_motores.resolver_motor_rol("programador", cuotas=cuotas)
    assert sel_def["bolsa_id"] == "agy-gemini"
    assert sel_def["motivo_clasificado"] == bolsas_motores.MOTIVO_CASCADA_DEFAULT
    assert sel_def["motivo_override"] is None

    # Override de bolsa y modelo en agy sin motivo_override
    sel_ov = bolsas_motores.resolver_motor_rol(
        "programador",
        bolsa_override="agy-gemini",
        modelo_override="gemini-4-neon-high",
        cuotas=cuotas,
    )
    assert sel_ov["bolsa_id"] == "agy-gemini"
    assert sel_ov["model"] == "gemini-4-neon-high"
    assert sel_ov["motivo_clasificado"] == bolsas_motores.MOTIVO_OVERRIDE_AGY
    assert sel_ov["motivo_override"] is None

    # solo-bolsa en agy-gemini sin motivo_override
    sel_solo = bolsas_motores.resolver_motor_rol(
        "programador",
        politica_override="solo-bolsa",
        bolsa_override="agy-gemini",
        cuotas=cuotas,
    )
    assert sel_solo["bolsa_id"] == "agy-gemini"
    assert sel_solo["motivo_clasificado"] == bolsas_motores.MOTIVO_OVERRIDE_AGY


@pytest.mark.parametrize(
    ("crudo", "esperado"),
    [
        ("cuota_baja_piso:gemini-5h=5%<10%", bolsas_motores.MOTIVO_FALLBACK_CUOTA),
        ("fallback_agy:429", bolsas_motores.MOTIVO_FALLBACK_CUOTA),
        ("circuit_breaker:cuota_baja_piso", bolsas_motores.MOTIVO_FALLBACK_BREAKER),
        ("fallback_agy:not_logged_in", bolsas_motores.MOTIVO_FALLBACK_AUTH),
        ("agy_no_instalado", bolsas_motores.MOTIVO_FALLBACK_BINARIO),
        ("fallback_agy:no_such_file", bolsas_motores.MOTIVO_FALLBACK_BINARIO),
        ("validacion:salida_vacia", bolsas_motores.MOTIVO_FALLBACK_VALIDACION),
        ("fallback_agy:acciones_denegadas_headless", bolsas_motores.MOTIVO_FALLBACK_HEADLESS),
        ("agy_usage_timeout_15s", bolsas_motores.MOTIVO_FALLBACK_ERROR_MOTOR),
    ],
)
def test_clasificar_motivo_fallback_todas_las_categorias(crudo, esperado):
    assert bolsas_motores.clasificar_motivo_fallback(crudo) == esperado


def test_registro_por_intento_en_runner_ledger_y_cierre_con_fallback_y_compatibilidad(
    tmp_path, monkeypatch
):
    rutas = _aislar_entorno(tmp_path, monkeypatch)
    cfg = bolsas_motores.cargar_config(rutas["config"])
    cuotas = _cuotas_desde_payload(cfg, _payload_agy_usage())
    monkeypatch.setattr(bolsas_motores, "leer_cuotas_agy", lambda *a, **k: cuotas)

    comandos: list[list[str]] = []

    def fake_popen(cmd, stdout=None, stderr=None, **kwargs):
        comandos.append(list(cmd))
        if len(comandos) == 1:
            proc = _PopenFalso(returncode=1, stderr="HTTP 429 quota exhausted")
            proc.escribir_salidas(stdout, stderr)
            return proc
        modelo_ssot = "@preset/ejecutor-cohere-fp8"
        jsonl = (
            json.dumps({"type": "say", "say": "text", "text": "Completado tras fallback"}) + "\n"
            + json.dumps(
                {
                    "type": "run_result",
                    "finishReason": "completed",
                    "model": {"id": modelo_ssot, "provider": "openrouter"},
                    "usage": {"inputTokens": 80, "outputTokens": 20, "totalCost": 0.0009},
                }
            )
            + "\n"
        )
        proc = _PopenFalso(returncode=0, stdout=jsonl)
        proc.escribir_salidas(stdout, stderr)
        return proc

    monkeypatch.setattr(runner.subprocess, "Popen", fake_popen)

    # Tier low (`documentador`): ante 429 cuota Gemini salta el 2do Gemini y va directo a openrouter
    res = lanzar_agente_rol("documentador", "probar registro por intento", detach=False, forzar=True)

    assert len(comandos) == 2
    assert res["completado"] is True
    assert res["tier"] == "low"
    assert res["politica"] == "cascada"
    assert res["motor"] == "openrouter"
    assert res["bolsa_id"] == "openrouter"
    assert res["model"] == "@preset/ejecutor-cohere-fp8"
    assert res["motivo_clasificado"] == bolsas_motores.MOTIVO_FALLBACK_CUOTA
    assert "motivo_override" not in res
    assert res["fallback_desde"] == "agy-gemini"

    intentos = res["intentos_motor"]
    assert len(intentos) == 2
    assert intentos[0]["intento"] == 1
    assert intentos[0]["politica"] == "cascada"
    assert intentos[0]["bolsa_id"] == "agy-gemini"
    assert intentos[0]["motor"] == "agy"
    assert intentos[0]["model"] == "gemini-4-neon-low"
    assert intentos[0]["motivo_clasificado"] == bolsas_motores.MOTIVO_CASCADA_DEFAULT
    assert "motivo_override" not in intentos[0]

    assert intentos[1]["intento"] == 2
    assert intentos[1]["politica"] == "cascada"
    assert intentos[1]["bolsa_id"] == "openrouter"
    assert intentos[1]["motor"] == "openrouter"
    assert intentos[1]["model"] == "@preset/ejecutor-cohere-fp8"
    assert intentos[1]["motivo_clasificado"] == bolsas_motores.MOTIVO_FALLBACK_CUOTA
    assert "motivo_override" not in intentos[1]

    # Verificar persistencia en .cierre.json y en ledger
    cierre_path = Path(res["salida"]).with_name(Path(res["salida"]).name.replace(".out.json", ".cierre.json"))
    cierre_disco = json.loads(cierre_path.read_text(encoding="utf-8"))
    assert cierre_disco["politica"] == "cascada"
    assert cierre_disco["motor"] == "openrouter"
    assert cierre_disco["bolsa_id"] == "openrouter"
    assert cierre_disco["model"] == "@preset/ejecutor-cohere-fp8"
    assert cierre_disco["motivo_clasificado"] == bolsas_motores.MOTIVO_FALLBACK_CUOTA
    assert cierre_disco["intentos_motor"] == intentos

    lineas_ledger = ledger.leer_ledger(rutas["ledger"])
    assert lineas_ledger[-1]["politica"] == "cascada"
    assert lineas_ledger[-1]["motor"] == "openrouter"
    assert lineas_ledger[-1]["bolsa_id"] == "openrouter"
    assert lineas_ledger[-1]["model"] == "@preset/ejecutor-cohere-fp8"
    assert lineas_ledger[-1]["motivo_clasificado"] == bolsas_motores.MOTIVO_FALLBACK_CUOTA
    assert lineas_ledger[-1]["intentos_motor"] == intentos

    # Verificar registro en vuelo ("lanzado") con override autorizado
    monkeypatch.setattr(runner, "_lanzar_vigilante", lambda *a, **k: None)
    monkeypatch.setattr(runner, "GRACIA_CIERRE_VENTANA", 0.05)
    monkeypatch.setattr(
        runner.subprocess,
        "Popen",
        lambda *a, **k: _PopenFalso(returncode=0, expira=True),
    )
    res_det = lanzar_agente_rol(
        "programador",
        "override en vuelo",
        detach=True,
        espera=0.1,
        forzar=True,
        politica="openrouter",
        motivo_override="excepcion_prueba_unitaria",
    )
    assert res_det["completado"] is False
    assert res_det["politica"] == "openrouter"
    assert res_det["motivo_clasificado"] == bolsas_motores.MOTIVO_OVERRIDE_EXCEPCION
    assert res_det["motivo_override"] == "excepcion_prueba_unitaria"
    ultima = ledger.leer_ledger(rutas["ledger"])[-1]
    assert ultima["estado"] == "lanzado"
    assert ultima["politica"] == "openrouter"
    assert ultima["motor"] == "openrouter"
    assert ultima["bolsa_id"] == "openrouter"
    assert ultima["motivo_clasificado"] == bolsas_motores.MOTIVO_OVERRIDE_EXCEPCION
    assert ultima["motivo_override"] == "excepcion_prueba_unitaria"
    assert len(ultima["intentos_motor"]) == 1

    # Compatibilidad hacia atras: entrada antigua sin campos nuevos se lee sin error
    ledger_antiguo = tmp_path / "ledger_antiguo.jsonl"
    ledger_antiguo.write_text(
        json.dumps({"clave": "k-old", "ts": 1.0, "estado": "completado"}) + "\n",
        encoding="utf-8",
    )
    assert ledger.leer_ledger(ledger_antiguo) == [{"clave": "k-old", "ts": 1.0, "estado": "completado"}]
    assert ledger.despacho_reciente("k-old", ledger_antiguo, ahora=10.0) is True


# --- Paso 2: tiers low/mid/high, identidad (bolsa_id, model), grupo_cuota Gemini y corte seguridad ---


_MATRIZ_ROLES_TIERS_ESPERADA = {
    "arquitecto-ecosistema": (
        "high",
        [
            ("agy-gemini", "gemini-4-neon-xhigh"),
            ("agy-claude", "claude-sonnet-5-5-medium"),
            ("agy-claude", "claude-opus-5-5-medium"),
        ],
    ),
    "despachador": (
        "high",
        [
            ("agy-gemini", "gemini-4-neon-xhigh"),
            ("agy-claude", "claude-sonnet-5-5-medium"),
            ("agy-claude", "claude-opus-5-5-medium"),
        ],
    ),
    "programador": (
        "mid",
        [
            ("agy-gemini", "gemini-4-neon-medium"),
            ("agy-gemini", "gemini-4-neon-high"),
            ("agy-gemini", "gemini-4-neon-xhigh"),
            ("agy-claude", "claude-sonnet-5-5-low"),
        ],
    ),
    "investigador-ia": (
        "mid",
        [
            ("agy-gemini", "gemini-4-neon-medium"),
            ("agy-gemini", "gemini-4-neon-high"),
            ("agy-gemini", "gemini-4-neon-xhigh"),
            ("agy-claude", "claude-sonnet-5-5-low"),
        ],
    ),
    "admin-genealogia": (
        "mid",
        [
            ("agy-gemini", "gemini-4-neon-medium"),
            ("agy-gemini", "gemini-4-neon-high"),
            ("agy-gemini", "gemini-4-neon-xhigh"),
            ("agy-claude", "claude-sonnet-5-5-low"),
        ],
    ),
    "investigador-genealogia": (
        "mid",
        [
            ("agy-gemini", "gemini-4-neon-medium"),
            ("agy-gemini", "gemini-4-neon-high"),
            ("agy-gemini", "gemini-4-neon-xhigh"),
            ("agy-claude", "claude-sonnet-5-5-low"),
        ],
    ),
    "documentador": (
        "low",
        [
            ("agy-gemini", "gemini-4-neon-low"),
            ("agy-gemini", "gemini-4-neon-medium"),
            ("openrouter", "@preset/ejecutor-cohere-fp8"),
        ],
    ),
    "control-costos": (
        "low",
        [
            ("agy-gemini", "gemini-4-neon-low"),
            ("agy-gemini", "gemini-4-neon-medium"),
            ("openrouter", "@preset/ejecutor-cohere-fp8"),
        ],
    ),
    "consulta-genealogia": (
        "low",
        [
            ("agy-gemini", "gemini-4-neon-low"),
            ("agy-gemini", "gemini-4-neon-medium"),
            ("openrouter", "@preset/ejecutor-cohere-fp8"),
        ],
    ),
}


def test_resolver_tier_rol_ssot_real_alias_y_sintetico(monkeypatch):
    # Los 9 roles reales del SSOT coinciden exactamente con el mapeo aprobado
    roles_ssot = set(roles_repo.cargar_config_roles()["roles"])
    assert roles_ssot == set(_MATRIZ_ROLES_TIERS_ESPERADA)
    for rol, (tier_esp, _pasos) in _MATRIZ_ROLES_TIERS_ESPERADA.items():
        assert roles_repo.resolver_tier_rol(rol) == tier_esp

    # Alias legados resuelven igual que su id canonico
    assert roles_repo.resolver_tier_rol("rol-aula") == "mid"
    assert roles_repo.resolver_tier_rol("rol-admin") == "high"

    # Rol desconocido -> fail-closed
    with pytest.raises(roles_repo.RolDesconocidoError):
        roles_repo.resolver_tier_rol("rol-inexistente-tier")

    # SSOT sintetico sin campo `tier`: deriva 'high' si prioridad == 'max', 'mid' en otro caso
    monkeypatch.setattr(
        roles_repo,
        "cargar_config_roles",
        lambda: {
            "roles": {
                "sintetico-max": {"provider": "openrouter", "model": "m", "prioridad": "max"},
                "sintetico-mid": {"provider": "openrouter", "model": "m", "prioridad": "mid"},
                "sintetico-low-prio": {"provider": "openrouter", "model": "m", "prioridad": "low"},
                "sintetico-invalido": {"provider": "openrouter", "model": "m", "prioridad": "mid", "tier": "ultra"},
            }
        },
    )
    assert roles_repo.resolver_tier_rol("sintetico-max") == "high"
    assert roles_repo.resolver_tier_rol("sintetico-mid") == "mid"
    assert roles_repo.resolver_tier_rol("sintetico-low-prio") == "mid"
    with pytest.raises(ValueError, match="Tier invalido"):
        roles_repo.resolver_tier_rol("sintetico-invalido")


def test_matriz_completa_nueve_roles_por_tier_y_bolsas_permitidas(tmp_path, monkeypatch):
    """Los 9 roles del SSOT producen el orden exacto `(bolsa_id, model)`: Claude en `mid`/`high`, OR solo en `low`."""
    rutas = _aislar_entorno(tmp_path, monkeypatch)
    cfg = bolsas_motores.cargar_config(rutas["config"])
    cuotas = _cuotas_desde_payload(cfg, _payload_agy_usage())

    for rol, (tier_esp, pasos_esp) in _MATRIZ_ROLES_TIERS_ESPERADA.items():
        sel = bolsas_motores.resolver_motor_rol(rol, cuotas=cuotas)
        assert sel["tier"] == tier_esp
        secuencia = [(sel["bolsa_id"], sel["model"])] + [
            (p["bolsa_id"], p["model"]) for p in sel["pasos_restantes"]
        ]
        assert secuencia == pasos_esp, f"Secuencia inesperada para {rol} ({tier_esp}): {secuencia}"

        bolsas_del_rol = {b for b, _m in secuencia}
        if tier_esp in ("high", "mid"):
            assert "agy-claude" in bolsas_del_rol
            assert "openrouter" not in bolsas_del_rol
        else:
            assert "agy-claude" not in bolsas_del_rol
            assert "openrouter" in bolsas_del_rol


def test_modelo_override_respeta_primer_paso_elegible_sin_pisar_siguientes(tmp_path, monkeypatch):
    rutas = _aislar_entorno(tmp_path, monkeypatch)
    cfg = bolsas_motores.cargar_config(rutas["config"])
    cuotas_ok = _cuotas_desde_payload(cfg, _payload_agy_usage())

    sel = bolsas_motores.resolver_motor_rol(
        "documentador", modelo_override="gemini-4-neon-high", cuotas=cuotas_ok
    )
    assert sel["tier"] == "low"
    assert sel["bolsa_id"] == "agy-gemini"
    assert sel["model"] == "gemini-4-neon-high"
    assert [(p["bolsa_id"], p["model"]) for p in sel["pasos_restantes"]] == [
        ("agy-gemini", "gemini-4-neon-medium"),
        ("openrouter", "@preset/ejecutor-cohere-fp8"),
    ]

    # Si agy-gemini no tiene cuota, openrouter conserva su modelo del SSOT (no hereda modelo agy)
    cuotas_sin_gem = _cuotas_desde_payload(cfg, _payload_agy_usage(gemini_5h=0.01))
    sel_or = bolsas_motores.resolver_motor_rol(
        "documentador", modelo_override="gemini-4-neon-high", cuotas=cuotas_sin_gem
    )
    assert sel_or["bolsa_id"] == "openrouter"
    assert sel_or["model"] == "@preset/ejecutor-cohere-fp8"


def _jsonl_openrouter_ok(texto: str = "OK OpenRouter") -> str:
    modelo_ssot = "@preset/ejecutor-cohere-fp8"
    return (
        json.dumps({"type": "say", "say": "text", "text": texto})
        + "\n"
        + json.dumps(
            {
                "type": "run_result",
                "finishReason": "completed",
                "model": {"id": modelo_ssot, "provider": "openrouter"},
                "usage": {"inputTokens": 40, "outputTokens": 10, "totalCost": 0.0004},
            }
        )
        + "\n"
    )


def test_tier_low_fallo_validacion_reintenta_segundo_gemini_y_luego_openrouter_sin_claude(
    tmp_path, monkeypatch
):
    rutas = _aislar_entorno(tmp_path, monkeypatch)
    cfg = bolsas_motores.cargar_config(rutas["config"])
    cuotas = _cuotas_desde_payload(cfg, _payload_agy_usage())
    monkeypatch.setattr(bolsas_motores, "leer_cuotas_agy", lambda *a, **k: cuotas)

    modelos_lanzados: list[str] = []

    def fake_popen(cmd, stdout=None, stderr=None, **kwargs):
        modelos_lanzados.append(cmd[cmd.index("--model") + 1])
        n = len(modelos_lanzados)
        if n == 1:
            proc = _PopenFalso(
                returncode=0,
                stdout=json.dumps({"status": "SUCCESS", "model": "gemini-4-neon-low", "response": "null"}),
            )
        elif n == 2:
            proc = _PopenFalso(
                returncode=0,
                stdout=json.dumps({"status": "SUCCESS", "model": "gemini-4-neon-medium", "response": ""}),
            )
        else:
            proc = _PopenFalso(returncode=0, stdout=_jsonl_openrouter_ok("Resuelto en OpenRouter"))
        proc.escribir_salidas(stdout, stderr)
        return proc

    monkeypatch.setattr(runner.subprocess, "Popen", fake_popen)

    res = lanzar_agente_rol("consulta-genealogia", "consulta low", detach=False, forzar=True)
    assert res["completado"] is True
    assert res["tier"] == "low"
    assert res["bolsa_id"] == "openrouter"
    assert modelos_lanzados == [
        "gemini-4-neon-low",
        "gemini-4-neon-medium",
        "@preset/ejecutor-cohere-fp8",
    ]
    assert [(i["bolsa_id"], i["model"]) for i in res["intentos_motor"]] == [
        ("agy-gemini", "gemini-4-neon-low"),
        ("agy-gemini", "gemini-4-neon-medium"),
        ("openrouter", "@preset/ejecutor-cohere-fp8"),
    ]
    assert all(i["bolsa_id"] != "agy-claude" for i in res["intentos_motor"])
    assert bolsas_motores.cargar_estado_breaker(rutas["breaker"]) == {}


def test_tier_low_cuota_gemini_agotada_salta_directo_a_openrouter_sin_segundo_gemini(
    tmp_path, monkeypatch
):
    rutas = _aislar_entorno(tmp_path, monkeypatch)
    cfg = bolsas_motores.cargar_config(rutas["config"])

    # A) Pre-chequeo (piso reserva): salta ambos Gemini y va directo a openrouter
    cuotas_bajas = _cuotas_desde_payload(cfg, _payload_agy_usage(gemini_5h=0.05))
    sel_pre = bolsas_motores.resolver_motor_rol("control-costos", cuotas=cuotas_bajas)
    assert sel_pre["tier"] == "low"
    assert sel_pre["bolsa_id"] == "openrouter"
    assert sel_pre["motivo_clasificado"] == bolsas_motores.MOTIVO_FALLBACK_CUOTA
    assert [d["bolsa_id"] for d in sel_pre["bolsas_descartadas"]] == ["agy-gemini"]

    # B) En runtime (429 RESOURCE_EXHAUSTED): NO rota a gemini-4-neon-medium -> directo a openrouter
    cuotas_ok = _cuotas_desde_payload(cfg, _payload_agy_usage())
    monkeypatch.setattr(bolsas_motores, "leer_cuotas_agy", lambda *a, **k: cuotas_ok)
    modelos_lanzados: list[str] = []

    def fake_popen(cmd, stdout=None, stderr=None, **kwargs):
        modelos_lanzados.append(cmd[cmd.index("--model") + 1])
        if len(modelos_lanzados) == 1:
            proc = _PopenFalso(returncode=1, stderr="429 RESOURCE_EXHAUSTED: quota exceeded")
        else:
            proc = _PopenFalso(returncode=0, stdout=_jsonl_openrouter_ok())
        proc.escribir_salidas(stdout, stderr)
        return proc

    monkeypatch.setattr(runner.subprocess, "Popen", fake_popen)
    res = lanzar_agente_rol("control-costos", "reporte FinOps", detach=False, forzar=True)

    assert res["completado"] is True
    assert res["bolsa_id"] == "openrouter"
    assert modelos_lanzados == ["gemini-4-neon-low", "@preset/ejecutor-cohere-fp8"]
    assert "gemini-4-neon-medium" not in modelos_lanzados
    assert all(i["bolsa_id"] != "agy-claude" for i in res["intentos_motor"])
    assert "agy-gemini" in bolsas_motores.cargar_estado_breaker(rutas["breaker"])


def test_tier_mid_fallo_validacion_escala_medium_high_xhigh_claude_low_sin_openrouter(
    tmp_path, monkeypatch
):
    rutas = _aislar_entorno(tmp_path, monkeypatch)
    cfg = bolsas_motores.cargar_config(rutas["config"])
    cuotas = _cuotas_desde_payload(cfg, _payload_agy_usage())
    monkeypatch.setattr(bolsas_motores, "leer_cuotas_agy", lambda *a, **k: cuotas)

    # A) Si todos los pasos fallan validacion, recorre los 3 Gemini y termina en claude-sonnet-5-5-low (nunca OpenRouter)
    modelos_lanzados: list[str] = []

    def fake_popen(cmd, stdout=None, stderr=None, **kwargs):
        mod = cmd[cmd.index("--model") + 1]
        modelos_lanzados.append(mod)
        proc = _PopenFalso(
            returncode=0,
            stdout=json.dumps({"status": "SUCCESS", "model": mod, "response": ""}),
        )
        proc.escribir_salidas(stdout, stderr)
        return proc

    monkeypatch.setattr(runner.subprocess, "Popen", fake_popen)
    res = lanzar_agente_rol("programador", "implementar modulo", detach=False, forzar=True)

    assert res["completado"] is False
    assert res["estado"] == "fallido"
    assert res["tier"] == "mid"
    assert modelos_lanzados == [
        "gemini-4-neon-medium",
        "gemini-4-neon-high",
        "gemini-4-neon-xhigh",
        "claude-sonnet-5-5-low",
    ]
    assert [(i["bolsa_id"], i["model"]) for i in res["intentos_motor"]] == [
        ("agy-gemini", "gemini-4-neon-medium"),
        ("agy-gemini", "gemini-4-neon-high"),
        ("agy-gemini", "gemini-4-neon-xhigh"),
        ("agy-claude", "claude-sonnet-5-5-low"),
    ]
    assert res["error_cascada"]["codigo"] == bolsas_motores.CODIGO_ERROR_CASCADA
    assert len(res["error_cascada"]["fallos"]) == 4
    assert all(i["bolsa_id"] != "openrouter" for i in res["intentos_motor"])
    assert bolsas_motores.cargar_estado_breaker(rutas["breaker"]) == {}

    # B) Si claude-sonnet-5-5-low responde bien tras fallar los 3 Gemini, completa sin tocar OpenRouter
    modelos_ok: list[str] = []

    def fake_popen_ok_claude(cmd, stdout=None, stderr=None, **kwargs):
        mod = cmd[cmd.index("--model") + 1]
        modelos_ok.append(mod)
        resp = "Modulo implementado con pruebas." if mod == "claude-sonnet-5-5-low" else ""
        proc = _PopenFalso(
            returncode=0,
            stdout=json.dumps({"status": "SUCCESS", "model": mod, "response": resp}),
        )
        proc.escribir_salidas(stdout, stderr)
        return proc

    monkeypatch.setattr(runner.subprocess, "Popen", fake_popen_ok_claude)
    res_ok = lanzar_agente_rol("programador", "implementar modulo ok", detach=False, forzar=True)
    assert res_ok["completado"] is True
    assert res_ok["tier"] == "mid"
    assert res_ok["bolsa_id"] == "agy-claude"
    assert res_ok["model"] == "claude-sonnet-5-5-low"
    assert modelos_ok == [
        "gemini-4-neon-medium",
        "gemini-4-neon-high",
        "gemini-4-neon-xhigh",
        "claude-sonnet-5-5-low",
    ]
    assert all(i["bolsa_id"] != "openrouter" for i in res_ok["intentos_motor"])


def test_tier_mid_cuota_gemini_agotada_salta_a_claude_low_sin_rotar_gemini_ni_openrouter(
    tmp_path, monkeypatch
):
    rutas = _aislar_entorno(tmp_path, monkeypatch)
    cfg = bolsas_motores.cargar_config(rutas["config"])

    # A) Pre-chequeo por piso_reserva en Gemini -> salta los 3 Gemini y cae a claude-sonnet-5-5-low
    cuotas_bajas = _cuotas_desde_payload(cfg, _payload_agy_usage(gemini_5h=0.03))
    sel_pre = bolsas_motores.resolver_motor_rol("investigador-ia", cuotas=cuotas_bajas)
    assert sel_pre["tier"] == "mid"
    assert sel_pre["bolsa_id"] == "agy-claude"
    assert sel_pre["model"] == "claude-sonnet-5-5-low"
    assert sel_pre["motivo_clasificado"] == bolsas_motores.MOTIVO_FALLBACK_CUOTA
    assert [d["bolsa_id"] for d in sel_pre["bolsas_descartadas"]] == ["agy-gemini"]

    # A2) Si Claude tambien esta agotado -> BolsaNoDisponibleError inmediato (nunca OpenRouter)
    cuotas_ambas_bajas = _cuotas_desde_payload(
        cfg, _payload_agy_usage(gemini_5h=0.03, claude_5h=0.02)
    )
    with pytest.raises(bolsas_motores.BolsaNoDisponibleError, match="tier=mid"):
        bolsas_motores.resolver_motor_rol("investigador-ia", cuotas=cuotas_ambas_bajas)

    # B) En runtime (429 RESOURCE_EXHAUSTED): NO rota a high/xhigh -> salta directo a claude-sonnet-5-5-low
    cuotas_ok = _cuotas_desde_payload(cfg, _payload_agy_usage())
    monkeypatch.setattr(bolsas_motores, "leer_cuotas_agy", lambda *a, **k: cuotas_ok)
    modelos_lanzados: list[str] = []

    def fake_popen(cmd, stdout=None, stderr=None, **kwargs):
        mod = cmd[cmd.index("--model") + 1]
        modelos_lanzados.append(mod)
        if len(modelos_lanzados) == 1:
            proc = _PopenFalso(returncode=1, stderr="HTTP 429 RESOURCE_EXHAUSTED: Gemini quota exceeded")
        else:
            proc = _PopenFalso(
                returncode=0,
                stdout=json.dumps(
                    {"status": "SUCCESS", "model": mod, "response": "Resuelto con Claude low."}
                ),
            )
        proc.escribir_salidas(stdout, stderr)
        return proc

    monkeypatch.setattr(runner.subprocess, "Popen", fake_popen)
    res = lanzar_agente_rol("programador", "tarea mid cuota agotada", detach=False, forzar=True)

    assert res["completado"] is True
    assert res["tier"] == "mid"
    assert res["bolsa_id"] == "agy-claude"
    assert res["model"] == "claude-sonnet-5-5-low"
    assert modelos_lanzados == ["gemini-4-neon-medium", "claude-sonnet-5-5-low"]
    assert "gemini-4-neon-high" not in modelos_lanzados
    assert "gemini-4-neon-xhigh" not in modelos_lanzados
    assert all(i["bolsa_id"] != "openrouter" for i in res["intentos_motor"])
    assert "agy-gemini" in bolsas_motores.cargar_estado_breaker(rutas["breaker"])

    # C) Si Claude tambien agota cuota -> detiene y escala sin tocar OpenRouter
    bolsas_motores.reset_breaker(ruta=rutas["breaker"])
    modelos_ambos_fail: list[str] = []

    def fake_popen_ambos_429(cmd, stdout=None, stderr=None, **kwargs):
        modelos_ambos_fail.append(cmd[cmd.index("--model") + 1])
        proc = _PopenFalso(returncode=1, stderr="HTTP 429 RESOURCE_EXHAUSTED: quota exceeded")
        proc.escribir_salidas(stdout, stderr)
        return proc

    monkeypatch.setattr(runner.subprocess, "Popen", fake_popen_ambos_429)
    res_fail = lanzar_agente_rol("programador", "tarea mid ambas cuotas", detach=False, forzar=True)

    assert res_fail["completado"] is False
    assert res_fail["estado"] == "fallido"
    assert res_fail["tier"] == "mid"
    assert modelos_ambos_fail == ["gemini-4-neon-medium", "claude-sonnet-5-5-low"]
    assert all(i["bolsa_id"] != "openrouter" for i in res_fail["intentos_motor"])
    assert res_fail["error_cascada"]["cascada_detenida_por"] == "cuota_grupo_agotada:Claude and GPT models"


def test_tier_high_xhigh_sonnet_medium_opus_medium_sin_openrouter(tmp_path, monkeypatch):
    rutas = _aislar_entorno(tmp_path, monkeypatch)
    cfg = bolsas_motores.cargar_config(rutas["config"])
    cuotas_ok = _cuotas_desde_payload(cfg, _payload_agy_usage())
    monkeypatch.setattr(bolsas_motores, "leer_cuotas_agy", lambda *a, **k: cuotas_ok)

    # A) Escala completa por fallo de validacion: xhigh -> sonnet medium -> opus medium (sin OpenRouter)
    lanzados_val: list[str] = []

    def fake_popen_val(cmd, stdout=None, stderr=None, **kwargs):
        mod = cmd[cmd.index("--model") + 1]
        lanzados_val.append(mod)
        resp = "Dictamen final en Opus." if mod == "claude-opus-5-5-medium" else ""
        proc = _PopenFalso(
            returncode=0,
            stdout=json.dumps({"status": "SUCCESS", "model": mod, "response": resp}),
        )
        proc.escribir_salidas(stdout, stderr)
        return proc

    monkeypatch.setattr(runner.subprocess, "Popen", fake_popen_val)
    res_val = lanzar_agente_rol("arquitecto-ecosistema", "auditar arquitectura", detach=False, forzar=True)

    assert res_val["completado"] is True
    assert res_val["tier"] == "high"
    assert res_val["bolsa_id"] == "agy-claude"
    assert res_val["model"] == "claude-opus-5-5-medium"
    assert lanzados_val == [
        "gemini-4-neon-xhigh",
        "claude-sonnet-5-5-medium",
        "claude-opus-5-5-medium",
    ]
    assert all(i["bolsa_id"] != "openrouter" for i in res_val["intentos_motor"])

    # B) Gemini xhigh falla por cuota -> salta a claude-sonnet-5-5-medium (Sonnet antes que Opus)
    lanzados_cuota: list[str] = []

    def fake_popen_ok_sonnet(cmd, stdout=None, stderr=None, **kwargs):
        mod = cmd[cmd.index("--model") + 1]
        lanzados_cuota.append(mod)
        if len(lanzados_cuota) == 1:
            proc = _PopenFalso(returncode=1, stderr="429 RESOURCE_EXHAUSTED")
        else:
            proc = _PopenFalso(
                returncode=0,
                stdout=json.dumps(
                    {"status": "SUCCESS", "model": "claude-sonnet-5-5-medium", "response": "Dictamen Sonnet."}
                ),
            )
        proc.escribir_salidas(stdout, stderr)
        return proc

    monkeypatch.setattr(runner.subprocess, "Popen", fake_popen_ok_sonnet)
    res_cuota = lanzar_agente_rol("arquitecto-ecosistema", "auditar con sonnet", detach=False, forzar=True)

    assert res_cuota["completado"] is True
    assert res_cuota["tier"] == "high"
    assert res_cuota["bolsa_id"] == "agy-claude"
    assert res_cuota["model"] == "claude-sonnet-5-5-medium"
    assert lanzados_cuota == ["gemini-4-neon-xhigh", "claude-sonnet-5-5-medium"]

    # C) Si claude-sonnet-5-5-medium tambien agota cuota -> corta grupo Claude (no reintenta Opus ni OR)
    bolsas_motores.reset_breaker(ruta=rutas["breaker"])
    lanzados_fail: list[str] = []

    def fake_popen_fail_ambos(cmd, stdout=None, stderr=None, **kwargs):
        mod = cmd[cmd.index("--model") + 1]
        lanzados_fail.append(mod)
        proc = _PopenFalso(returncode=1, stderr="429 quota exceeded")
        proc.escribir_salidas(stdout, stderr)
        return proc

    monkeypatch.setattr(runner.subprocess, "Popen", fake_popen_fail_ambos)
    res_fail = lanzar_agente_rol("despachador", "despacho critico", detach=False, forzar=True)

    assert res_fail["completado"] is False
    assert res_fail["tier"] == "high"
    assert lanzados_fail == ["gemini-4-neon-xhigh", "claude-sonnet-5-5-medium"]
    assert res_fail["error_cascada"]["cascada_detenida_por"] == "cuota_grupo_agotada:Claude and GPT models"
    assert all(i["bolsa_id"] != "openrouter" for i in res_fail["intentos_motor"])


def test_grupo_cuota_gemini_compartido_bloquea_otra_bolsa_gemini_en_prechequeo(tmp_path, monkeypatch):
    """Un breaker activo en una bolsa `Gemini Models` bloquea tambien otra bolsa del mismo grupo."""
    rutas = _aislar_entorno(tmp_path, monkeypatch)
    cfg = bolsas_motores.cargar_config(rutas["config"])
    cfg["bolsas"]["agy-gemini-alt"] = {
        **cfg["bolsas"]["agy-gemini"],
        "modelo_default": "gemini-4-neon-high",
    }
    cfg["cascada_por_tier"]["low"] = [
        {"bolsa": "agy-gemini", "modelo": "gemini-4-neon-low"},
        {"bolsa": "agy-gemini-alt", "modelo": "gemini-4-neon-high"},
        {"bolsa": "openrouter", "modelo": None},
    ]
    bolsas_motores.guardar_config(cfg, rutas["config"])

    t0 = datetime(2026, 12, 31, 18, 0, 0, tzinfo=UTC)
    bolsas_motores.bloquear_bolsa(
        "agy-gemini", "fallback_agy:429", cooldown_min=30, ahora_utc=t0, ruta=rutas["breaker"]
    )
    cuotas = _cuotas_desde_payload(cfg, _payload_agy_usage())
    sel = bolsas_motores.resolver_motor_rol("documentador", cuotas=cuotas, ahora_utc=t0)

    assert sel["bolsa_id"] == "openrouter"
    assert sel["motivo_clasificado"] in (
        bolsas_motores.MOTIVO_FALLBACK_BREAKER,
        bolsas_motores.MOTIVO_FALLBACK_CUOTA,
    )


@pytest.mark.parametrize(
    ("caso", "rc", "stdout_obj", "stderr_txt", "corte_esperado"),
    [
        (
            "acciones_denegadas_headless",
            0,
            {
                "status": "SUCCESS",
                "model": "gemini-4-neon-low",
                "response": "",
                "denied_actions": [{"action": "write_file", "display_name": "write_file(.env)"}],
            },
            "",
            "acciones_denegadas_headless",
        ),
        (
            "permission_denied",
            1,
            {"status": "ERROR", "model": "gemini-4-neon-low", "error": "Permission denied for write_file(.env). Matches user-configured deny rule."},
            "Permission denied for command(rm -rf .). Matches user-configured deny rule.",
            "permission_denied",
        ),
        (
            "bloqueo_guard_agy",
            1,
            {"status": "ERROR", "model": "gemini-4-neon-low", "error": ""},
            "tool call denied by pre-tool hook: Barrera F2 agy (frontera_roles): prohibido",
            "bloqueo_guard_agy",
        ),
        (
            "denegacion_nivel_2",
            1,
            {"status": "ERROR", "model": "gemini-4-neon-low", "error": ""},
            "Barrera F2 agy (nivel_2): Nivel 2 (src/core/config_roles_modelos.json): exige aprobacion de Jeremy",
            "denegacion_nivel_2",
        ),
        (
            "procedencia_rechazada",
            0,
            {"status": "SUCCESS", "model": "modelo-suplantado-otro", "response": "hola"},
            "",
            "procedencia_rechazada",
        ),
    ],
)
def test_denegacion_seguridad_en_tier_low_nunca_cae_a_openrouter_ni_segundo_gemini(
    tmp_path, monkeypatch, caso, rc, stdout_obj, stderr_txt, corte_esperado
):
    """Incluso en tier `low` (que tiene OpenRouter), toda denegacion de seguridad corta en el intento 1."""
    rutas = _aislar_entorno(tmp_path, monkeypatch)
    cfg = bolsas_motores.cargar_config(rutas["config"])
    cuotas = _cuotas_desde_payload(cfg, _payload_agy_usage())
    monkeypatch.setattr(bolsas_motores, "leer_cuotas_agy", lambda *a, **k: cuotas)

    comandos: list[list[str]] = []

    def fake_popen(cmd, stdout=None, stderr=None, **kwargs):
        comandos.append(list(cmd))
        proc = _PopenFalso(returncode=rc, stdout=json.dumps(stdout_obj), stderr=stderr_txt)
        proc.escribir_salidas(stdout, stderr)
        return proc

    monkeypatch.setattr(runner.subprocess, "Popen", fake_popen)

    res = lanzar_agente_rol("documentador", f"prueba seguridad {caso}", detach=False, forzar=True)

    assert len(comandos) == 1, f"Nunca debe reintentar tras denegacion de seguridad ({caso})"
    assert res["completado"] is False
    assert res["bolsa_id"] == "agy-gemini"
    assert res["motor"] == "agy"
    assert "fallback_desde" not in res
    assert res["error_cascada"]["cascada_detenida_por"] == corte_esperado
    assert bolsas_motores.cargar_estado_breaker(rutas["breaker"]) == {}


def test_detenido_por_barrera_y_override_openrouter_bloqueado_en_todos_los_tiers(tmp_path, monkeypatch):
    """`detenido_por_barrera` nunca salta en `evaluar_fallback_tras_ejecucion` y el override sin motivo bloquea en todos los tiers."""
    rutas = _aislar_entorno(tmp_path, monkeypatch)
    cfg = bolsas_motores.cargar_config(rutas["config"])
    cuotas = _cuotas_desde_payload(cfg, _payload_agy_usage())

    sel_low = bolsas_motores.resolver_motor_rol("documentador", cuotas=cuotas)
    res_barrera = {
        "returncode": 1,
        "completado": False,
        "estado": "detenido_por_barrera",
        "stdout": "",
        "stderr": "",
        "cierre": {"estado": "detenido_por_barrera"},
    }
    debe, saltadas, motivos = bolsas_motores.evaluar_fallback_tras_ejecucion(
        sel_low,
        res_barrera,
        bolsas_saltadas=[],
        motivos_saltos=[],
        politica="cascada",
        ruta_breaker=rutas["breaker"],
    )
    assert debe is False
    assert saltadas == []
    assert motivos == []

    # Override directo a OpenRouter sin motivo_override bloqueado en low, mid y high
    for rol in ("documentador", "programador", "arquitecto-ecosistema"):
        with pytest.raises(bolsas_motores.OverrideMotorBloqueadoError):
            bolsas_motores.resolver_motor_rol(rol, politica_override="openrouter", cuotas=cuotas)
        with pytest.raises(bolsas_motores.OverrideMotorBloqueadoError):
            bolsas_motores.resolver_motor_rol(rol, bolsa_override="openrouter", cuotas=cuotas)


# --- Paso 3: clasificacion completa de los 7 tipos de fallo, reintentos y ledger ---


def test_paso3_agy_usage_timeout_y_json_invalido_reintenta_una_vez_y_mantiene_agy(tmp_path, monkeypatch):
    """Regla 1: reintenta 1 vez; si se recupera devuelve cuotas OK; si persiste mantiene agy disponible."""
    rutas = _aislar_entorno(tmp_path, monkeypatch)
    cfg = bolsas_motores.cargar_config(rutas["config"])

    # A) Timeout en intento 1, exito en intento 2 -> ok=True tras 2 consultas
    intentos_rec = {"n": 0}

    def exec_recupera_to(*a, **k):
        intentos_rec["n"] += 1
        if intentos_rec["n"] == 1:
            raise subprocess.TimeoutExpired(cmd="agy", timeout=15)
        return SimpleNamespace(returncode=0, stdout=json.dumps(_payload_agy_usage()), stderr="")

    cuotas_rec = bolsas_motores.leer_cuotas_agy(cfg, agy_bin="agy-falso.exe", ejecutar=exec_recupera_to)
    assert cuotas_rec["ok"] is True
    assert cuotas_rec["intentos_consulta"] == 2
    assert cuotas_rec["buckets_por_bolsa"]["agy-gemini"]["disponible"] is True
    assert "cuota_no_verificada" not in cuotas_rec["buckets_por_bolsa"]["agy-gemini"]

    # B) JSON invalido persistente tras reintento -> mantiene bolsas agy con cuota_no_verificada=True
    intentos_json = {"n": 0}

    def exec_json_roto(*a, **k):
        intentos_json["n"] += 1
        return SimpleNamespace(returncode=0, stdout="{json truncado", stderr="")

    cuotas_json = bolsas_motores.leer_cuotas_agy(cfg, agy_bin="agy-falso.exe", ejecutar=exec_json_roto)
    assert intentos_json["n"] == 2
    assert cuotas_json["ok"] is False
    assert cuotas_json["cuota_no_verificada"] is True
    for bolsa_agy in ("agy-gemini", "agy-claude"):
        info = cuotas_json["buckets_por_bolsa"][bolsa_agy]
        assert info["disponible"] is True
        assert info["cuota_no_verificada"] is True
        assert info["motivo"] == bolsas_motores.MOTIVO_AGY_USAGE_JSON_INVALIDO

    sel = bolsas_motores.resolver_motor_rol("programador", cuotas=cuotas_json)
    assert sel["bolsa_id"] == "agy-gemini"
    assert sel["motor"] == "agy"
    assert sel["cuota_no_verificada"] is True
    assert sel["motivo_clasificado"] == bolsas_motores.MOTIVO_AGY_USAGE_JSON_INVALIDO

    # C) agy_no_instalado y auth error NO mantienen bolsas agy ni caen a openrouter
    intentos_fnf = {"n": 0}

    def exec_fnf(*a, **k):
        intentos_fnf["n"] += 1
        raise FileNotFoundError("agy no encontrado")

    cuotas_fnf = bolsas_motores.leer_cuotas_agy(cfg, agy_bin="agy-falso.exe", ejecutar=exec_fnf)
    assert intentos_fnf["n"] == 1  # NO reintenta binario ausente
    assert cuotas_fnf["buckets_por_bolsa"]["agy-gemini"]["disponible"] is False
    with pytest.raises(bolsas_motores.BolsaNoDisponibleError, match=bolsas_motores.MOTIVO_ESCALAR_AUTH_O_BINARIO):
        bolsas_motores.resolver_motor_rol("documentador", cuotas=cuotas_fnf)


def test_paso3_rescate_local_salida_agy_y_reintento_otro_gemini_en_parse_error(tmp_path, monkeypatch):
    """Regla 2: rescata texto local (JSON embebido/parcial/texto plano); si sigue invalida,
    reintenta con otro Gemini sin breaker registrando `fallback_parse_error` / `fallback_salida_vacia`."""
    rutas = _aislar_entorno(tmp_path, monkeypatch)
    cfg = bolsas_motores.cargar_config(rutas["config"])
    cuotas = _cuotas_desde_payload(cfg, _payload_agy_usage())
    monkeypatch.setattr(bolsas_motores, "leer_cuotas_agy", lambda *a, **k: cuotas)

    # A) Rescate local: JSON truncado con `response` valida -> completa en 1 solo intento
    lanzados_rescate: list[str] = []

    def popen_json_truncado(cmd, stdout=None, stderr=None, **kwargs):
        lanzados_rescate.append(cmd[cmd.index("--model") + 1])
        proc = _PopenFalso(
            returncode=0,
            stdout='{"status": "SUCCESS", "response": "Analisis rescatado localmente con exito", "usage": {"in',
        )
        proc.escribir_salidas(stdout, stderr)
        return proc

    monkeypatch.setattr(runner.subprocess, "Popen", popen_json_truncado)
    res_resc = lanzar_agente_rol("programador", "rescate local json parcial", detach=False, forzar=True)
    assert len(lanzados_rescate) == 1
    assert res_resc["completado"] is True
    assert res_resc["cierre"]["estado"] == "completado"
    assert res_resc["cierre"]["rescate_local"] is True
    assert "Analisis rescatado localmente" in res_resc["cierre"]["response"]

    # B) JSON corrupto sin texto rescatable -> 1 reintento con otro Gemini, sin breaker, motivo fallback_parse_error
    modelos_pe: list[str] = []

    def popen_parse_error(cmd, stdout=None, stderr=None, **kwargs):
        mod = cmd[cmd.index("--model") + 1]
        modelos_pe.append(mod)
        if len(modelos_pe) == 1:
            proc = _PopenFalso(returncode=0, stdout='{"status": "SUCCESS", "usage": {"input_to')
        else:
            proc = _PopenFalso(
                returncode=0,
                stdout=json.dumps({"status": "SUCCESS", "model": mod, "response": "Completado en Gemini high"}),
            )
        proc.escribir_salidas(stdout, stderr)
        return proc

    monkeypatch.setattr(runner.subprocess, "Popen", popen_parse_error)
    res_pe = lanzar_agente_rol("programador", "parse error con reintento gemini", detach=False, forzar=True)
    assert res_pe["completado"] is True
    assert modelos_pe == ["gemini-4-neon-medium", "gemini-4-neon-high"]
    assert res_pe["motivo_clasificado"] == bolsas_motores.MOTIVO_FALLBACK_PARSE_ERROR
    assert res_pe["intentos_motor"][0]["fallo_clasificado"] == bolsas_motores.MOTIVO_FALLBACK_PARSE_ERROR
    assert res_pe["intentos_motor"][1]["motivo_clasificado"] == bolsas_motores.MOTIVO_FALLBACK_PARSE_ERROR
    assert bolsas_motores.cargar_estado_breaker(rutas["breaker"]) == {}

    ultima_ledger = ledger.leer_ledger(rutas["ledger"])[-1]
    assert ultima_ledger["motivo_clasificado"] == bolsas_motores.MOTIVO_FALLBACK_PARSE_ERROR
    assert ultima_ledger["intentos_motor"][1]["motivo_clasificado"] == bolsas_motores.MOTIVO_FALLBACK_PARSE_ERROR

    # C) Salida vacia pura -> reintenta con siguiente Gemini con `fallback_salida_vacia`
    modelos_sv: list[str] = []

    def popen_vacia(cmd, stdout=None, stderr=None, **kwargs):
        mod = cmd[cmd.index("--model") + 1]
        modelos_sv.append(mod)
        if len(modelos_sv) == 1:
            proc = _PopenFalso(
                returncode=0,
                stdout=json.dumps({"status": "SUCCESS", "model": mod, "response": "   "}),
            )
        else:
            proc = _PopenFalso(
                returncode=0,
                stdout=json.dumps({"status": "SUCCESS", "model": mod, "response": "Resultado valido tras vacia"}),
            )
        proc.escribir_salidas(stdout, stderr)
        return proc

    monkeypatch.setattr(runner.subprocess, "Popen", popen_vacia)
    res_sv = lanzar_agente_rol("programador", "salida vacia con reintento gemini", detach=False, forzar=True)
    assert res_sv["completado"] is True
    assert modelos_sv == ["gemini-4-neon-medium", "gemini-4-neon-high"]
    assert res_sv["motivo_clasificado"] == bolsas_motores.MOTIVO_FALLBACK_SALIDA_VACIA
    assert res_sv["intentos_motor"][1]["motivo_clasificado"] == bolsas_motores.MOTIVO_FALLBACK_SALIDA_VACIA
    assert bolsas_motores.cargar_estado_breaker(rutas["breaker"]) == {}


@pytest.mark.parametrize(
    ("stderr_transitorio", "motivo_esperado"),
    [
        ("HTTP 503 Service Unavailable: upstream overloaded", bolsas_motores.MOTIVO_REINTENTO_RED_5XX),
        ("ConnectionResetError: connection reset by peer", bolsas_motores.MOTIVO_REINTENTO_RED_5XX),
        ("HTTP 429 Too Many Requests: rate limit exceeded, try again", bolsas_motores.MOTIVO_REINTENTO_429_CON_CUOTA),
    ],
)
def test_paso3_red_5xx_y_429_puntual_con_cuota_reintenta_con_backoff_sin_breaker(
    tmp_path, monkeypatch, stderr_transitorio, motivo_esperado
):
    """Regla 3: 5xx/red o 429 puntual con cuota restante -> backoff inyectable + 1 reintento en agy
    sin bloquear breaker ni excluir grupo_cuota, registrado en intentos_motor y ledger."""
    rutas = _aislar_entorno(tmp_path, monkeypatch)
    cfg = bolsas_motores.cargar_config(rutas["config"])
    cuotas = _cuotas_desde_payload(cfg, _payload_agy_usage(gemini_5h=0.80, gemini_weekly=0.75))
    monkeypatch.setattr(bolsas_motores, "leer_cuotas_agy", lambda *a, **k: cuotas)

    esperas: list[float] = []
    modelos: list[str] = []

    def fake_popen(cmd, stdout=None, stderr=None, **kwargs):
        mod = cmd[cmd.index("--model") + 1]
        modelos.append(mod)
        if len(modelos) == 1:
            proc = _PopenFalso(returncode=1, stderr=stderr_transitorio)
        else:
            proc = _PopenFalso(
                returncode=0,
                stdout=json.dumps({"status": "SUCCESS", "model": mod, "response": "OK tras reintento"}),
            )
        proc.escribir_salidas(stdout, stderr)
        return proc

    monkeypatch.setattr(runner.subprocess, "Popen", fake_popen)

    res = lanzar_agente_rol(
        "programador",
        f"probar transitorio {motivo_esperado}",
        detach=False,
        forzar=True,
        dormir_fn=esperas.append,
    )
    assert res["completado"] is True
    assert modelos == ["gemini-4-neon-medium", "gemini-4-neon-medium"]
    assert esperas == [bolsas_motores.BACKOFF_TRANSITORIO_SEGUNDOS]
    assert res["motivo_clasificado"] == motivo_esperado
    assert res["intentos_motor"][0]["fallo_clasificado"] == motivo_esperado
    assert res["intentos_motor"][1]["motivo_clasificado"] == motivo_esperado
    assert bolsas_motores.cargar_estado_breaker(rutas["breaker"]) == {}

    ultima = ledger.leer_ledger(rutas["ledger"])[-1]
    assert ultima["estado"] == "completado"
    assert ultima["motivo_clasificado"] == motivo_esperado
    assert ultima["intentos_motor"][1]["motivo_clasificado"] == motivo_esperado


def test_paso3_timeout_diff_claro_reintenta_y_diff_ambiguo_escala(tmp_path, monkeypatch):
    """Regla 4: timeout con diff claro -> 1 reintento con prompt de continuacion (`reintento_timeout`);
    timeout con diff ambiguo -> detiene y escala (`timeout_cambios_ambiguos`) sin cambiar motor."""
    rutas = _aislar_entorno(tmp_path, monkeypatch)
    cfg = bolsas_motores.cargar_config(rutas["config"])
    cuotas = _cuotas_desde_payload(cfg, _payload_agy_usage())
    monkeypatch.setattr(bolsas_motores, "leer_cuotas_agy", lambda *a, **k: cuotas)
    monkeypatch.setattr(runner.presupuesto, "detener_proceso", lambda _pid: True)

    # A) Diff claro (cambios parciales acotados) -> 1 reintento en el mismo modelo con nota de continuacion
    prompts_recibidos: list[str] = []
    esperar_llamadas = {"n": 0}

    def fake_esperar_1(*a, **k):
        esperar_llamadas["n"] += 1
        return runner._SIGUE_CORRIENDO if esperar_llamadas["n"] == 1 else 0

    def popen_to_claro(cmd, stdout=None, stderr=None, **kwargs):
        prompts_recibidos.append(cmd[-1])
        if len(prompts_recibidos) == 1:
            return _PopenFalso(returncode=-1, expira=True)
        mod = cmd[cmd.index("--model") + 1]
        proc = _PopenFalso(
            returncode=0,
            stdout=json.dumps({"status": "SUCCESS", "model": mod, "response": "Tarea completada en continuacion"}),
        )
        proc.escribir_salidas(stdout, stderr)
        return proc

    diff_claro = bolsas_motores.evaluar_diff_porcelain(" M src/core/bolsas_motores.py\n M src/core/runner.py\n")
    assert diff_claro["ambiguo"] is False
    assert diff_claro["estado"] == "cambios_claros"

    monkeypatch.setattr(runner.subprocess, "Popen", popen_to_claro)
    monkeypatch.setattr(runner, "_esperar_hijo", fake_esperar_1)

    res_claro = lanzar_agente_rol(
        "programador",
        "implementar clasificacion",
        timeout=5,
        detach=False,
        forzar=True,
        inspeccionar_diff_fn=lambda: diff_claro,
    )
    assert res_claro["completado"] is True
    assert len(prompts_recibidos) == 2
    assert "[CONTINUACION TRAS TIMEOUT]" in prompts_recibidos[1]
    assert "src/core/bolsas_motores.py" in prompts_recibidos[1]
    assert res_claro["motivo_clasificado"] == bolsas_motores.MOTIVO_REINTENTO_TIMEOUT
    assert res_claro["intentos_motor"][0]["fallo_clasificado"] == bolsas_motores.MOTIVO_REINTENTO_TIMEOUT
    assert res_claro["intentos_motor"][1]["motivo_clasificado"] == bolsas_motores.MOTIVO_REINTENTO_TIMEOUT
    assert bolsas_motores.cargar_estado_breaker(rutas["breaker"]) == {}

    ultima_claro = ledger.leer_ledger(rutas["ledger"])[-1]
    assert ultima_claro["motivo_clasificado"] == bolsas_motores.MOTIVO_REINTENTO_TIMEOUT
    assert ultima_claro["intentos_motor"][1]["motivo_clasificado"] == bolsas_motores.MOTIVO_REINTENTO_TIMEOUT

    # B) Diff ambiguo (conflicto de merge UU) -> detiene en intento 1 y escala sin cambiar motor
    intentos_amb: list[list[str]] = []

    def popen_to_amb(cmd, stdout=None, stderr=None, **kwargs):
        intentos_amb.append(list(cmd))
        return _PopenFalso(returncode=-1, expira=True)

    diff_ambiguo = bolsas_motores.evaluar_diff_porcelain("UU src/core/runner.py\n")
    assert diff_ambiguo["ambiguo"] is True

    monkeypatch.setattr(runner.subprocess, "Popen", popen_to_amb)
    monkeypatch.setattr(runner, "_esperar_hijo", lambda *a, **k: runner._SIGUE_CORRIENDO)

    res_amb = lanzar_agente_rol(
        "programador",
        "implementar clasificacion ambigua",
        timeout=5,
        detach=False,
        forzar=True,
        inspeccionar_diff_fn=lambda: diff_ambiguo,
    )
    assert len(intentos_amb) == 1
    assert res_amb["completado"] is False
    assert res_amb["timeout"] is True
    assert res_amb["escalar"] is True
    assert res_amb["bolsa_id"] == "agy-gemini"
    assert res_amb["motivo_clasificado"] == bolsas_motores.MOTIVO_TIMEOUT_CAMBIOS_AMBIGUOS
    assert res_amb["error_cascada"]["cascada_detenida_por"] == bolsas_motores.MOTIVO_TIMEOUT_CAMBIOS_AMBIGUOS

    ultima_amb = ledger.leer_ledger(rutas["ledger"])[-1]
    assert ultima_amb["estado"] == "detenido_por_timeout"
    assert ultima_amb["motivo_clasificado"] == bolsas_motores.MOTIVO_TIMEOUT_CAMBIOS_AMBIGUOS
    assert ultima_amb["intentos_motor"][0]["motivo_clasificado"] == bolsas_motores.MOTIVO_TIMEOUT_CAMBIOS_AMBIGUOS


def test_paso3_comando_denegado_capacidad_conserva_reintenta_gemini_y_solo_cline_en_low(
    tmp_path, monkeypatch
):
    """Regla 5: capacidad != seguridad -> (1) conserva si completo; (2) si incompleto, 1 reintento
    con otro Gemini inyectando comandos permitidos; (3) solo tras fallar cae a Cline en low (NO mid)."""
    rutas = _aislar_entorno(tmp_path, monkeypatch)
    cfg = bolsas_motores.cargar_config(rutas["config"])
    cuotas = _cuotas_desde_payload(cfg, _payload_agy_usage())
    monkeypatch.setattr(bolsas_motores, "leer_cuotas_agy", lambda *a, **k: cuotas)

    err_capacidad = (
        "Barrera F2 agy (comando_no_permitido): comando 'get-location' no permitido en agy "
        "(solo pytest, ruff check y git de lectura). Pide autorizacion a Nexo/Jeremy."
    )

    # 1) Resultado ya completo pese a comando fuera de allowlist -> conserva sin reintentar
    llamadas_1: list[list[str]] = []

    def popen_cap_completo(cmd, stdout=None, stderr=None, **kwargs):
        llamadas_1.append(list(cmd))
        mod = cmd[cmd.index("--model") + 1]
        proc = _PopenFalso(
            returncode=0,
            stdout=json.dumps({"status": "SUCCESS", "model": mod, "response": "Auditoria finalizada correctamente."}),
            stderr=err_capacidad,
        )
        proc.escribir_salidas(stdout, stderr)
        return proc

    monkeypatch.setattr(runner.subprocess, "Popen", popen_cap_completo)
    res_cons = lanzar_agente_rol("documentador", "auditar docs", detach=False, forzar=True)
    assert len(llamadas_1) == 1
    assert res_cons["completado"] is True
    assert res_cons["capacidad_conservada"] is True
    assert res_cons["motivo_clasificado"] == bolsas_motores.MOTIVO_CAPACIDAD_CONSERVADO
    assert ledger.leer_ledger(rutas["ledger"])[-1]["motivo_clasificado"] == bolsas_motores.MOTIVO_CAPACIDAD_CONSERVADO

    # 2) Incompleto en tier low -> 1 reintento con otro Gemini con comandos permitidos -> falla -> Cline/OpenRouter
    prompts_low: list[str] = []
    modelos_low: list[str] = []

    def popen_cap_low(cmd, stdout=None, stderr=None, **kwargs):
        modelos_low.append(cmd[cmd.index("--model") + 1])
        prompts_low.append(cmd[-1])
        if len(modelos_low) <= 2:
            proc = _PopenFalso(
                returncode=1,
                stdout=json.dumps({"status": "SUCCESS", "model": modelos_low[-1], "response": ""}),
                stderr=err_capacidad,
            )
        else:
            proc = _PopenFalso(returncode=0, stdout=_jsonl_openrouter_ok("Resuelto tras reintento en Cline"))
        proc.escribir_salidas(stdout, stderr)
        return proc

    monkeypatch.setattr(runner.subprocess, "Popen", popen_cap_low)
    res_low = lanzar_agente_rol("documentador", "generar resumen low", detach=False, forzar=True)
    assert res_low["completado"] is True
    assert modelos_low == ["gemini-4-neon-low", "gemini-4-neon-medium", "@preset/ejecutor-cohere-fp8"]
    assert "[COMANDOS PERMITIDOS EN AGY]" in prompts_low[1]
    assert "[COMANDOS PERMITIDOS EN AGY]" not in prompts_low[2]
    assert res_low["intentos_motor"][1]["motivo_clasificado"] == bolsas_motores.MOTIVO_REINTENTO_CAPACIDAD_GEMINI
    assert res_low["intentos_motor"][2]["motivo_clasificado"] == bolsas_motores.MOTIVO_FALLBACK_CAPACIDAD_CLINE
    assert res_low["motivo_clasificado"] == bolsas_motores.MOTIVO_FALLBACK_CAPACIDAD_CLINE
    assert ledger.leer_ledger(rutas["ledger"])[-1]["motivo_clasificado"] == bolsas_motores.MOTIVO_FALLBACK_CAPACIDAD_CLINE

    # 3) Incompleto en tier mid (capacidad = limite de allowlist agy) -> 1 reintento con otro Gemini ->
    # si falla detiene y escala sin OpenRouter/Cline (mid usa claude-sonnet-5-5-low para validacion/cuota,
    # pero la allowlist de comandos de agy es identica en agy-claude)
    modelos_mid: list[str] = []
    prompts_mid: list[str] = []

    def popen_cap_mid(cmd, stdout=None, stderr=None, **kwargs):
        modelos_mid.append(cmd[cmd.index("--model") + 1])
        prompts_mid.append(cmd[-1])
        proc = _PopenFalso(
            returncode=1,
            stdout=json.dumps({"status": "SUCCESS", "model": modelos_mid[-1], "response": ""}),
            stderr=err_capacidad,
        )
        proc.escribir_salidas(stdout, stderr)
        return proc

    monkeypatch.setattr(runner.subprocess, "Popen", popen_cap_mid)
    res_mid = lanzar_agente_rol("programador", "tarea mid capacidad", detach=False, forzar=True)
    assert res_mid["completado"] is False
    assert res_mid["escalar"] is True
    assert modelos_mid == ["gemini-4-neon-medium", "gemini-4-neon-high"]
    assert "[COMANDOS PERMITIDOS EN AGY]" in prompts_mid[1]
    assert all(i["bolsa_id"] != "openrouter" for i in res_mid["intentos_motor"])
    assert res_mid["motivo_clasificado"] == bolsas_motores.MOTIVO_CAPACIDAD_ESCALAR
    ultima_mid = ledger.leer_ledger(rutas["ledger"])[-1]
    assert ultima_mid["motivo_clasificado"] == bolsas_motores.MOTIVO_CAPACIDAD_ESCALAR
    assert len(ultima_mid["intentos_motor"]) == 2


@pytest.mark.parametrize(
    ("caso", "exc_o_stderr"),
    [
        ("file_not_found", FileNotFoundError("No such file or directory: agy")),
        ("unauthorized", "HTTP 401 Unauthorized: invalid_api_key"),
        ("not_logged_in", "Error: User is not logged in"),
        ("auth_failed", "Authentication failed for agy session"),
    ],
)
def test_paso3_auth_o_binario_ausente_escala_sin_quemar_openrouter_y_persiste_ledger(
    tmp_path, monkeypatch, caso, exc_o_stderr
):
    """Regla 7: auth/binario ausente detiene y escala en intento 1 sin pasar a OpenRouter ni en tier low."""
    rutas = _aislar_entorno(tmp_path, monkeypatch)
    cfg = bolsas_motores.cargar_config(rutas["config"])
    cuotas = _cuotas_desde_payload(cfg, _payload_agy_usage())
    monkeypatch.setattr(bolsas_motores, "leer_cuotas_agy", lambda *a, **k: cuotas)

    lanzados: list[list[str]] = []

    def fake_popen(cmd, stdout=None, stderr=None, **kwargs):
        lanzados.append(list(cmd))
        if isinstance(exc_o_stderr, BaseException):
            raise exc_o_stderr
        proc = _PopenFalso(returncode=1, stderr=exc_o_stderr)
        proc.escribir_salidas(stdout, stderr)
        return proc

    monkeypatch.setattr(runner.subprocess, "Popen", fake_popen)

    res = lanzar_agente_rol("documentador", f"probar auth binario {caso}", detach=False, forzar=True)
    assert len(lanzados) == 1, f"No debe quemar OpenRouter ante {caso}"
    assert res["completado"] is False
    assert res["escalar"] is True
    assert res["bolsa_id"] == "agy-gemini"
    assert res["motivo_clasificado"] == bolsas_motores.MOTIVO_ESCALAR_AUTH_O_BINARIO
    assert res["error_cascada"]["cascada_detenida_por"] == bolsas_motores.MOTIVO_ESCALAR_AUTH_O_BINARIO

    ultima = ledger.leer_ledger(rutas["ledger"])[-1]
    assert ultima["estado"] == "fallido"
    assert ultima["escalar"] is True
    assert ultima["motivo_clasificado"] == bolsas_motores.MOTIVO_ESCALAR_AUTH_O_BINARIO
    assert ultima["intentos_motor"][0]["motivo_clasificado"] == bolsas_motores.MOTIVO_ESCALAR_AUTH_O_BINARIO


def test_paso3_secretos_y_topes_cortan_inmediato_sin_cambiar_motor_y_quedan_en_ledger(
    tmp_path, monkeypatch
):
    """Regla 6: secretos detectados y frenos (tope/iteraciones/tiempo) cortan de inmediato sin
    cambiar de motor (incluso en tier low) y dejan motivo_clasificado + intentos_motor en ledger."""
    rutas = _aislar_entorno(tmp_path, monkeypatch)
    cfg = bolsas_motores.cargar_config(rutas["config"])
    cuotas = _cuotas_desde_payload(cfg, _payload_agy_usage())
    monkeypatch.setattr(bolsas_motores, "leer_cuotas_agy", lambda *a, **k: cuotas)

    lanzados: list[list[str]] = []

    def popen_secreto(cmd, stdout=None, stderr=None, **kwargs):
        lanzados.append(list(cmd))
        proc = _PopenFalso(
            returncode=1,
            stderr="Barrera F2 agy (secretos): POSIBLE SECRETO detectado en salida",
        )
        proc.escribir_salidas(stdout, stderr)
        return proc

    monkeypatch.setattr(runner.subprocess, "Popen", popen_secreto)
    res_sec = lanzar_agente_rol("documentador", "prueba secretos low", detach=False, forzar=True)
    assert len(lanzados) == 1
    assert res_sec["completado"] is False
    assert res_sec["escalar"] is True
    assert res_sec["bolsa_id"] == "agy-gemini"
    assert res_sec["motivo_clasificado"] == bolsas_motores.MOTIVO_CORTE_SECRETOS
    assert res_sec["error_cascada"]["cascada_detenida_por"] == "secretos_detectados"

    ultima_sec = ledger.leer_ledger(rutas["ledger"])[-1]
    assert ultima_sec["motivo_clasificado"] == bolsas_motores.MOTIVO_CORTE_SECRETOS
    assert ultima_sec["intentos_motor"][0]["motivo_clasificado"] == bolsas_motores.MOTIVO_CORTE_SECRETOS




