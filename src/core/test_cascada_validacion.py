"""Pruebas unitarias para la cascada multi-bolsa con compuerta de validacion tras cada nivel."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.core import bolsas_motores, runner

_RUTA_CONFIG = Path(__file__).resolve().parent / "config_bolsas_motores.json"

# Hermeticidad (27-dic-2026): `lanzar_agente_rol` consulta el CORTACIRCUITO de delegacion, que lee
# `ECOSISTEMA_DELEGATION_DEPTH` del entorno. Si la suite se ejecuta DENTRO de un despacho (un hijo
# a profundidad >= 1), la prueba se bloqueaba con `DelegacionBloqueadaError` y el resultado dependia
# de quien lanzara pytest, no del codigo. La prueba mide la CASCADA, no el cortacircuito: se aisla.
_ENV_PROFUNDIDAD = "ECOSISTEMA_DELEGATION_DEPTH"
_ENV_ROL = "ECOSISTEMA_ROL_ACTUAL"


@pytest.fixture(autouse=True)
def _sin_profundidad_de_despacho(monkeypatch):
    """La cascada se prueba como proceso RAIZ (profundidad 0), sin rol inyectado."""
    monkeypatch.delenv(_ENV_PROFUNDIDAD, raising=False)
    monkeypatch.delenv(_ENV_ROL, raising=False)


def _cfg_pasos_6() -> list[str]:
    return [
        "agy-gemini",
        "validacion_anterior",
        "agy-claude",
        "validacion_anterior",
        "openrouter",
        "validacion_anterior",
    ]


def _seleccion(bolsa_id: str, motor: str, restantes: list[str], model: str = "modelo-x") -> dict:
    return {
        "agent_id": "programador",
        "bolsa_id": bolsa_id,
        "motor": motor,
        "provider": motor,
        "model": model,
        "prioridad": 1,
        "politica": bolsas_motores.POLITICA_CASCADA,
        "validar_cada_paso": True,
        "candidatas_restantes": restantes,
    }


def _stdout_agy(response: str = "", *, status: str = "SUCCESS", denied_actions=None, error: str | None = None) -> str:
    payload: dict = {"status": status, "response": response}
    if denied_actions is not None:
        payload["denied_actions"] = denied_actions
    if error is not None:
        payload["error"] = error
    return json.dumps(payload, ensure_ascii=False)


def _stdout_cline_rr(text: str, *, finish_reason: str = "stop") -> str:
    return json.dumps({"type": "run_result", "text": text, "finishReason": finish_reason}, ensure_ascii=False)


def test_config_bolsas_tiene_pasos_cascada_exactos_y_compatibilidad():
    cfg = json.loads(_RUTA_CONFIG.read_text(encoding="utf-8"))
    assert cfg["orden_cascada"] == ["agy-gemini", "agy-claude", "openrouter"]
    assert cfg["pasos_cascada"] == _cfg_pasos_6()
    assert cfg["validar_cada_paso"] is True
    assert bolsas_motores.secuencia_cascada_validada(cfg) == _cfg_pasos_6()
    assert set(cfg["cascada_por_tier"]) == {"low", "mid", "high"}
    assert cfg["cascada_por_tier"]["low"] == [
        {"bolsa": "agy-gemini", "modelo": "gemini-4-neon-low"},
        {"bolsa": "agy-gemini", "modelo": "gemini-4-neon-medium"},
        {"bolsa": "openrouter", "modelo": None},
    ]
    assert cfg["cascada_por_tier"]["mid"] == [
        {"bolsa": "agy-gemini", "modelo": "gemini-4-neon-medium"},
        {"bolsa": "agy-gemini", "modelo": "gemini-4-neon-high"},
        {"bolsa": "agy-gemini", "modelo": "gemini-4-neon-xhigh"},
        {"bolsa": "agy-claude", "modelo": "claude-sonnet-5-5-low"},
    ]
    assert cfg["cascada_por_tier"]["high"] == [
        {"bolsa": "agy-gemini", "modelo": "gemini-4-neon-xhigh"},
        {"bolsa": "agy-claude", "modelo": "claude-sonnet-5-5-medium"},
        {"bolsa": "agy-claude", "modelo": "claude-opus-5-5-medium"},
    ]


def test_secuencia_cascada_validada_deriva_y_normaliza():
    # Sin pasos_cascada: deriva desde orden_cascada
    assert bolsas_motores.secuencia_cascada_validada({"orden_cascada": ["a", "b"]}) == [
        "a",
        "validacion_anterior",
        "b",
        "validacion_anterior",
    ]
    # Con pasos faltantes o duplicados: normaliza exactamente uno por bolsa
    assert bolsas_motores.secuencia_cascada_validada(
        {"orden_cascada": ["a", "b"], "pasos_cascada": ["a", "validacion_anterior", "validacion_anterior", "b"]}
    ) == ["a", "validacion_anterior", "b", "validacion_anterior"]
    # Si pasos_cascada no coincide con orden_cascada: prevalece orden_cascada
    assert bolsas_motores.secuencia_cascada_validada(
        {"orden_cascada": ["x", "y"], "pasos_cascada": ["z", "validacion_anterior"]}
    ) == ["x", "validacion_anterior", "y", "validacion_anterior"]


def test_validar_resultado_bolsa_casos_positivos_y_negativos():
    ok = bolsas_motores.validar_resultado_bolsa(
        "agy-gemini", 0, _stdout_agy("Respuesta sustantiva verificada."), ""
    )
    assert ok == {
        "ok": True,
        "bolsa": "agy-gemini",
        "motivo": "ok",
        "checks": {"exit_ok": True, "sin_error_motor": True, "salida_no_vacia": True},
    }

    # respuesta_texto explicita tiene prioridad
    ok_resp = bolsas_motores.validar_resultado_bolsa(
        "openrouter", 0, "", "", respuesta_texto="Dictamen valido."
    )
    assert ok_resp["ok"] is True

    # returncode != 0
    bad_rc = bolsas_motores.validar_resultado_bolsa("agy-gemini", 2, _stdout_agy("algo"), "")
    assert bad_rc["ok"] is False
    assert bad_rc["checks"]["exit_ok"] is False
    assert "returncode=2" in bad_rc["motivo"]

    # denied_actions en stdout JSON de agy
    bad_denied = bolsas_motores.validar_resultado_bolsa(
        "agy-gemini", 0, _stdout_agy("ok", denied_actions=[{"display_name": "run_command"}]), ""
    )
    assert bad_denied["ok"] is False
    assert bad_denied["checks"]["sin_error_motor"] is False
    assert "denied_actions" in bad_denied["motivo"]

    # acciones_denegadas_headless en stderr
    bad_headless = bolsas_motores.validar_resultado_bolsa(
        "agy-claude", 0, _stdout_agy("Respuesta presente"), "acciones_denegadas_headless"
    )
    assert bad_headless["ok"] is False
    assert bad_headless["checks"]["sin_error_motor"] is False

    # auth / cuota / rate-limit en stderr
    for msg in ("HTTP 429 rate limit exceeded", "quota exhausted", "unauthenticated: invalid api key"):
        bad_err = bolsas_motores.validar_resultado_bolsa("agy-gemini", 0, _stdout_agy("Respuesta"), msg)
        assert bad_err["ok"] is False
        assert bad_err["checks"]["sin_error_motor"] is False

    # denegaciones de seguridad en stderr (Permission denied, guard_agy, Nivel 2)
    for msg in (
        "Permission denied for command(rm). Matches user-configured deny rule.",
        "Barrera F2 agy (nivel_2): Nivel 2 (src/core/config_roles_modelos.json) exige aprobacion",
        "tool call denied by pre-tool hook: Barrera F2 agy (frontera_roles)",
    ):
        bad_seg = bolsas_motores.validar_resultado_bolsa("agy-gemini", 0, _stdout_agy("Respuesta"), msg)
        assert bad_seg["ok"] is False
        assert bad_seg["checks"]["sin_error_motor"] is False

    # salida vacia o stub de error
    for out in (_stdout_agy(""), _stdout_agy("   "), _stdout_agy("null"), _stdout_agy("Error: fallo")):
        bad_out = bolsas_motores.validar_resultado_bolsa("openrouter", 0, out, "")
        assert bad_out["ok"] is False
        assert bad_out["checks"]["salida_no_vacia"] is False


def test_cascada_gemini_pasa_validacion_detiene_inmediatamente():
    estado = bolsas_motores.iniciar_estado_fallback(None, None)
    estado["bolsas_intentadas"].add("agy-gemini")
    sel_g = _seleccion("agy-gemini", "agy", ["agy-claude", "openrouter"], "gemini-4-neon-xhigh")
    res_g = {"returncode": 0, "completado": True, "stdout": _stdout_agy("Listo desde Gemini."), "stderr": ""}

    final = bolsas_motores.avanzar_o_cerrar_fallback(sel_g, res_g, estado)
    assert final is not None
    assert final["bolsa_id"] == "agy-gemini"
    assert final["completado"] is True
    assert len(final["traza_validacion_cascada"]) == 1
    assert final["traza_validacion_cascada"][0]["ok"] is True
    assert final["traza_validacion_cascada"][0]["bolsa"] == "agy-gemini"
    assert "error_cascada" not in final


def test_cascada_gemini_falla_cae_a_claude_y_detiene(monkeypatch):
    monkeypatch.setattr(bolsas_motores, "bloquear_bolsa", lambda *a, **kw: {})
    invocaciones: list[str] = []

    def _correr_mock(bolsa_id: str) -> dict:
        invocaciones.append(bolsa_id)
        if bolsa_id == "agy-gemini":
            # Fallo de validacion (salida vacia, NO denegacion de seguridad)
            return {
                "returncode": 0,
                "completado": False,
                "stdout": _stdout_agy(""),
                "stderr": "",
            }
        return {
            "returncode": 0,
            "completado": True,
            "stdout": _stdout_agy("Listo desde Claude."),
            "stderr": "",
        }

    selecciones = {
        "agy-gemini": _seleccion("agy-gemini", "agy", ["agy-claude"], "gemini-4-neon-xhigh"),
        "agy-claude": _seleccion("agy-claude", "agy", [], "claude-opus-5-5-medium"),
    }
    estado = bolsas_motores.iniciar_estado_fallback(None, None)
    actual = "agy-gemini"
    final = None
    while final is None:
        estado["bolsas_intentadas"].add(actual)
        res = _correr_mock(actual)
        final = bolsas_motores.avanzar_o_cerrar_fallback(selecciones[actual], res, estado)
        actual = estado["bolsa_actual"]

    assert invocaciones == ["agy-gemini", "agy-claude"]
    assert final["bolsa_id"] == "agy-claude"
    assert final["completado"] is True
    assert final["fallback_desde"] == "agy-gemini"
    traza = final["traza_validacion_cascada"]
    assert [t["bolsa"] for t in traza] == ["agy-gemini", "agy-claude"]
    assert [t["ok"] for t in traza] == [False, True]
    assert "salida_vacia" in traza[0]["motivo"]


def test_cascada_gemini_y_claude_fallan_cae_a_openrouter_y_valida(monkeypatch):
    monkeypatch.setattr(bolsas_motores, "bloquear_bolsa", lambda *a, **kw: {})
    estado = bolsas_motores.iniciar_estado_fallback(None, None)
    pasos = [
        (
            _seleccion("agy-gemini", "agy", ["agy-claude", "openrouter"]),
            {"returncode": 0, "completado": True, "stdout": _stdout_agy(""), "stderr": ""},
        ),
        (
            _seleccion("agy-claude", "agy", ["openrouter"]),
            {"returncode": 1, "completado": False, "stdout": "", "stderr": "429 quota exceeded"},
        ),
        (
            _seleccion("openrouter", "cline", []),
            {"returncode": 0, "completado": True, "stdout": _stdout_cline_rr("OK desde OpenRouter."), "stderr": ""},
        ),
    ]
    final = None
    for sel, res in pasos:
        estado["bolsas_intentadas"].add(sel["bolsa_id"])
        final = bolsas_motores.avanzar_o_cerrar_fallback(sel, res, estado)
        if final is not None:
            break

    assert final is not None
    assert final["bolsa_id"] == "openrouter"
    assert final["completado"] is True
    assert final["fallback_desde"] == "agy-gemini -> agy-claude"
    assert "error_cascada" not in final
    traza = final["traza_validacion_cascada"]
    assert [(t["bolsa"], t["ok"]) for t in traza] == [
        ("agy-gemini", False),
        ("agy-claude", False),
        ("openrouter", True),
    ]


def test_cascada_los_tres_niveles_fallan_retorna_error_estructurado(monkeypatch):
    monkeypatch.setattr(bolsas_motores, "bloquear_bolsa", lambda *a, **kw: {})
    estado = bolsas_motores.iniciar_estado_fallback(None, None)
    pasos = [
        (
            _seleccion("agy-gemini", "agy", ["agy-claude", "openrouter"], "gemini-4-neon-low"),
            {"returncode": 0, "completado": False, "stdout": _stdout_agy("Error: stub"), "stderr": ""},
        ),
        (
            _seleccion("agy-claude", "agy", ["openrouter"], "claude-opus-5-5-medium"),
            {"returncode": 0, "completado": True, "stdout": _stdout_agy("   "), "stderr": ""},
        ),
        (
            _seleccion("openrouter", "cline", [], "@preset/ejecutor-cohere-fp8"),
            {"returncode": 0, "completado": True, "stdout": _stdout_cline_rr(""), "stderr": "429 rate limit"},
        ),
    ]
    final = None
    for idx, (sel, res) in enumerate(pasos):
        estado["bolsas_intentadas"].add(sel["bolsa_id"])
        final = bolsas_motores.avanzar_o_cerrar_fallback(sel, res, estado)
        if idx < 2:
            assert final is None

    assert final is not None
    assert final["completado"] is False
    assert final["estado"] == "fallido"
    err = final["error_cascada"]
    assert err["codigo"] == bolsas_motores.CODIGO_ERROR_CASCADA
    assert err["niveles_intentados"] == ["agy-gemini", "agy-claude", "openrouter"]
    assert len(err["fallos"]) == 3
    assert [f["bolsa"] for f in err["fallos"]] == ["agy-gemini", "agy-claude", "openrouter"]
    assert "salida_stub_de_error" in err["fallos"][0]["motivo"]
    assert "salida_vacia" in err["fallos"][1]["motivo"]
    assert "429" in err["fallos"][2]["motivo"]
    assert "agy-gemini" in err["motivo"] and "agy-claude" in err["motivo"] and "openrouter" in err["motivo"]


def test_lanzar_agente_rol_en_cascada_con_validacion_end_to_end(monkeypatch, tmp_path):
    """Recorre el bucle real de `runner.lanzar_agente_rol` con pasos `(bolsa_id, model)` simulados."""
    llamadas: list[tuple[str, str]] = []

    def _fake_resolver(
        agent_id,
        bolsa_override=None,
        modelo_override=None,
        politica_override=None,
        bolsas_excluidas=None,
        pasos_excluidos=None,
        **kw,
    ):
        excl_bolsas = set(bolsas_excluidas or ())
        excl_pasos = set(pasos_excluidos or ())
        orden = [
            ("agy-gemini", "gemini-4-neon-xhigh"),
            ("agy-claude", "claude-opus-5-5-medium"),
        ]
        pendientes = [p for p in orden if p[0] not in excl_bolsas and p not in excl_pasos]
        bolsa, model = pendientes[0]
        restantes = pendientes[1:]
        sel = _seleccion(bolsa, "agy", [b for b, _ in restantes], model=model)
        sel["pasos_restantes"] = [{"bolsa_id": b, "model": m} for b, m in restantes]
        return sel

    def _fake_preparar(agent_id, task, seleccion, **kw):
        return ["echo", seleccion["bolsa_id"], seleccion["model"]], {}, None

    def _fake_detach(agent_id, provider, model, prioridad, cmd, clave, panel, profundidad, espera, **kw):
        bolsa_id = kw["bolsa_id"]
        llamadas.append((bolsa_id, model))
        out = tmp_path / f"{bolsa_id}_{model}.out.json"
        if bolsa_id == "agy-gemini":
            stdout = _stdout_agy("")  # salida vacia (validacion), NO denegacion de seguridad
        else:
            stdout = _stdout_agy("OK desde Claude en runner.")
        out.write_text(stdout, encoding="utf-8")
        return {
            "agent_id": agent_id,
            "provider": provider,
            "model": model,
            "prioridad": prioridad,
            "detached": True,
            "completado": True,
            "returncode": 0,
            "salida": str(out),
            "stdout": stdout,
            "stderr": "",
        }

    monkeypatch.setattr(bolsas_motores, "resolver_motor_rol", _fake_resolver)
    monkeypatch.setattr(bolsas_motores, "preparar_ejecucion", _fake_preparar)
    monkeypatch.setattr(bolsas_motores, "registrar_procedencia_bolsa", lambda *a, **kw: None)
    monkeypatch.setattr(runner, "_despachar_en_segundo_plano", _fake_detach)
    monkeypatch.setattr(runner, "verificar_lock_workspace", lambda: None)

    res = runner.lanzar_agente_rol("arquitecto-ecosistema", "tarea de prueba cascada", detach=True, forzar=True)
    assert llamadas == [
        ("agy-gemini", "gemini-4-neon-xhigh"),
        ("agy-claude", "claude-opus-5-5-medium"),
    ]
    assert res["bolsa_id"] == "agy-claude"
    assert res["completado"] is True
    assert [(t["bolsa"], t["ok"]) for t in res["traza_validacion_cascada"]] == [
        ("agy-gemini", False),
        ("agy-claude", True),
    ]
    assert len(res["intentos_motor"]) == 2
    assert res["intentos_motor"][0]["intento"] == 1
    assert res["intentos_motor"][0]["bolsa_id"] == "agy-gemini"
    assert res["intentos_motor"][0]["motivo_clasificado"] == bolsas_motores.MOTIVO_CASCADA_DEFAULT
    assert res["intentos_motor"][1]["intento"] == 2
    assert res["intentos_motor"][1]["bolsa_id"] == "agy-claude"
    assert res["intentos_motor"][1]["motivo_clasificado"] == bolsas_motores.MOTIVO_FALLBACK_HEADLESS


@pytest.mark.parametrize(
    ("resultado_seg", "corte_esperado"),
    [
        (
            {
                "returncode": 1,
                "completado": False,
                "estado": "detenido_por_barrera",
                "stdout": "",
                "stderr": "",
                "cierre": {"estado": "detenido_por_barrera"},
            },
            "detenido_por_barrera",
        ),
        (
            {
                "returncode": 0,
                "completado": False,
                "estado": "procedencia_rechazada",
                "stdout": _stdout_agy("texto descartado"),
                "stderr": "",
                "cierre": {"estado": "procedencia_rechazada"},
            },
            "procedencia_rechazada",
        ),
        (
            {
                "returncode": 0,
                "completado": False,
                "stdout": _stdout_agy("", denied_actions=[{"action": "command", "display_name": "Bash"}]),
                "stderr": "",
            },
            "acciones_denegadas_headless",
        ),
        (
            {
                "returncode": 1,
                "completado": False,
                "stdout": _stdout_agy("", status="ERROR", error="Permission denied for write_file(.env)"),
                "stderr": "Permission denied for write_file(.env). Matches user-configured deny rule.",
            },
            "permission_denied",
        ),
        (
            {
                "returncode": 1,
                "completado": False,
                "stdout": "",
                "stderr": "Barrera F2 agy (nivel_2): Nivel 2 (src/core/config_roles_modelos.json) exige aprobacion de Jeremy",
            },
            "denegacion_nivel_2",
        ),
    ],
)
def test_cascada_validacion_denegacion_seguridad_corta_sin_caer_a_openrouter(
    resultado_seg, corte_esperado
):
    """Incluso con `openrouter` como siguiente paso (`low`), la seguridad corta de inmediato."""
    sel_low = {
        "agent_id": "documentador",
        "tier": "low",
        "bolsa_id": "agy-gemini",
        "grupo_cuota": "Gemini Models",
        "motor": "agy",
        "provider": "agy",
        "model": "gemini-4-neon-low",
        "prioridad": "mid",
        "politica": bolsas_motores.POLITICA_CASCADA,
        "validar_cada_paso": True,
        "candidatas_restantes": ["agy-gemini", "openrouter"],
        "pasos_restantes": [
            {"bolsa_id": "agy-gemini", "model": "gemini-4-neon-medium", "grupo_cuota": "Gemini Models"},
            {"bolsa_id": "openrouter", "model": "@preset/ejecutor-cohere-fp8", "grupo_cuota": None},
        ],
    }
    estado = bolsas_motores.iniciar_estado_fallback(None, None)
    final = bolsas_motores.avanzar_o_cerrar_fallback(sel_low, resultado_seg, estado)

    assert final is not None, f"Debe cortar de inmediato ante {corte_esperado}, sin siguiente intento"
    assert final["completado"] is False
    assert final["bolsa_id"] == "agy-gemini"
    assert "fallback_desde" not in final
    assert final["error_cascada"]["cascada_detenida_por"] == corte_esperado


def test_cascada_identidad_paso_permite_multiples_gemini_y_corta_en_cuota_grupo(monkeypatch):
    """Identidad `(bolsa_id, model)` permite `medium -> high -> xhigh`, pero 429 corta el grupo Gemini."""
    monkeypatch.setattr(bolsas_motores, "bloquear_bolsa", lambda *a, **kw: {})
    monkeypatch.setattr(bolsas_motores, "esta_bloqueada", lambda *a, **kw: (False, None))

    # 1) Fallos de validacion en mid avanzan medium -> high -> xhigh
    sel_m = {
        "agent_id": "programador",
        "tier": "mid",
        "bolsa_id": "agy-gemini",
        "grupo_cuota": "Gemini Models",
        "motor": "agy",
        "provider": "agy",
        "model": "gemini-4-neon-medium",
        "prioridad": "mid",
        "politica": bolsas_motores.POLITICA_CASCADA,
        "validar_cada_paso": True,
        "candidatas_restantes": ["agy-gemini", "agy-gemini"],
        "pasos_restantes": [
            {"bolsa_id": "agy-gemini", "model": "gemini-4-neon-high", "grupo_cuota": "Gemini Models"},
            {"bolsa_id": "agy-gemini", "model": "gemini-4-neon-xhigh", "grupo_cuota": "Gemini Models"},
        ],
    }
    sel_h = {
        **sel_m,
        "model": "gemini-4-neon-high",
        "candidatas_restantes": ["agy-gemini"],
        "pasos_restantes": [
            {"bolsa_id": "agy-gemini", "model": "gemini-4-neon-xhigh", "grupo_cuota": "Gemini Models"},
        ],
    }
    sel_x = {**sel_m, "model": "gemini-4-neon-xhigh", "candidatas_restantes": [], "pasos_restantes": []}

    estado = bolsas_motores.iniciar_estado_fallback(None, None)
    r1 = bolsas_motores.avanzar_o_cerrar_fallback(
        sel_m, {"returncode": 0, "completado": False, "stdout": _stdout_agy(""), "stderr": ""}, estado
    )
    assert r1 is None
    assert (estado["bolsa_actual"], estado["modelo_actual"]) == ("agy-gemini", "gemini-4-neon-high")

    r2 = bolsas_motores.avanzar_o_cerrar_fallback(
        sel_h, {"returncode": 0, "completado": False, "stdout": _stdout_agy("null"), "stderr": ""}, estado
    )
    assert r2 is None
    assert (estado["bolsa_actual"], estado["modelo_actual"]) == ("agy-gemini", "gemini-4-neon-xhigh")

    r3 = bolsas_motores.avanzar_o_cerrar_fallback(
        sel_x,
        {"returncode": 0, "completado": True, "stdout": _stdout_agy("Solucion validada."), "stderr": ""},
        estado,
    )
    assert r3 is not None
    assert r3["completado"] is True
    assert r3["model"] == "gemini-4-neon-xhigh"
    assert [t["model"] for t in r3["traza_validacion_cascada"]] == [
        "gemini-4-neon-medium",
        "gemini-4-neon-high",
        "gemini-4-neon-xhigh",
    ]

    # 2) Cuota agotada (429) en medium corta de inmediato todo el grupo Gemini Models (sin pasar a high/xhigh)
    estado_cuota = bolsas_motores.iniciar_estado_fallback(None, None)
    rc_cuota = bolsas_motores.avanzar_o_cerrar_fallback(
        sel_m,
        {"returncode": 1, "completado": False, "stdout": "", "stderr": "429 RESOURCE_EXHAUSTED"},
        estado_cuota,
    )
    assert rc_cuota is not None
    assert rc_cuota["completado"] is False
    assert rc_cuota["error_cascada"]["cascada_detenida_por"] == "cuota_grupo_agotada:Gemini Models"
    assert len(rc_cuota["traza_validacion_cascada"]) == 1


# --- Paso 3: pruebas unitarias de `clasificar_fallo_ejecucion` y politicas en cascada ---


def test_paso3_clasificar_fallo_ejecucion_cubre_las_7_categorias():
    sel_agy = {
        **_seleccion("agy-gemini", "agy", ["agy-gemini", "openrouter"], "gemini-4-neon-low"),
        "cuota_bolsa": {
            "disponible": True,
            "piso_reserva_fraccion": 0.10,
            "buckets": [{"id": "gemini-5h", "remaining_fraction": 0.75}],
        },
    }
    cuotas_agotadas = {
        "buckets_por_bolsa": {
            "agy-gemini": {
                "disponible": False,
                "piso_reserva_fraccion": 0.10,
                "buckets": [{"id": "gemini-5h", "remaining_fraction": 0.02}],
            }
        }
    }

    # 1) Seguridad, secretos, procedencia y topes -> detener_y_escalar, cambiar_motor=False
    for res_caso, motivo_esp in (
        ({"returncode": 1, "estado": "detenido_por_barrera", "stdout": "", "stderr": ""}, bolsas_motores.MOTIVO_CORTE_SEGURIDAD),
        ({"returncode": 1, "stdout": "", "stderr": "POSIBLE SECRETO encontrado"}, bolsas_motores.MOTIVO_CORTE_SECRETOS),
        ({"returncode": 0, "estado": "procedencia_rechazada", "stdout": "", "stderr": ""}, bolsas_motores.MOTIVO_CORTE_PROCEDENCIA),
        ({"returncode": -1, "detenido_por_tope": True, "stdout": "", "stderr": ""}, bolsas_motores.MOTIVO_CORTE_TOPE),
        ({"returncode": -1, "detenido_por_iteraciones": True, "stdout": "", "stderr": ""}, bolsas_motores.MOTIVO_CORTE_ITERACIONES),
        ({"returncode": -1, "detenido_por_tiempo": True, "stdout": "", "stderr": ""}, bolsas_motores.MOTIVO_CORTE_TIEMPO),
    ):
        cl = bolsas_motores.clasificar_fallo_ejecucion(res_caso, seleccion=sel_agy)
        assert cl["motivo_clasificado"] == motivo_esp
        assert cl["accion"] == "detener_y_escalar"
        assert cl["escalar"] is True
        assert cl["cambiar_motor"] is False

    # 2) Auth o binario ausente -> escalar_auth_o_binario
    for stderr_ab in ("agy_no_instalado", "FileNotFoundError: agy", "401 Unauthorized", "invalid_api_key", "not logged in", "authentication failed"):
        cl_ab = bolsas_motores.clasificar_fallo_ejecucion(
            {"returncode": 1, "completado": False, "stdout": "", "stderr": stderr_ab}, seleccion=sel_agy
        )
        assert cl_ab["motivo_clasificado"] == bolsas_motores.MOTIVO_ESCALAR_AUTH_O_BINARIO
        assert cl_ab["escalar"] is True
        assert cl_ab["cambiar_motor"] is False

    # 3) Red / 5xx y 429 puntual con cuota restante vs 429 con cuota agotada
    cl_5xx = bolsas_motores.clasificar_fallo_ejecucion(
        {"returncode": 1, "completado": False, "stdout": "", "stderr": "HTTP 502 Bad Gateway"},
        seleccion=sel_agy,
    )
    assert cl_5xx["motivo_clasificado"] == bolsas_motores.MOTIVO_REINTENTO_RED_5XX
    assert cl_5xx["accion"] == "reintentar_mismo_agy"
    assert cl_5xx["bloquear_breaker"] is False
    assert cl_5xx["excluir_grupo_cuota"] is False

    cl_429_ok = bolsas_motores.clasificar_fallo_ejecucion(
        {"returncode": 1, "completado": False, "stdout": "", "stderr": "HTTP 429 Too Many Requests"},
        seleccion=sel_agy,
    )
    assert cl_429_ok["motivo_clasificado"] == bolsas_motores.MOTIVO_REINTENTO_429_CON_CUOTA
    assert cl_429_ok["accion"] == "reintentar_mismo_agy"
    assert cl_429_ok["bloquear_breaker"] is False

    cl_429_ag = bolsas_motores.clasificar_fallo_ejecucion(
        {"returncode": 1, "completado": False, "stdout": "", "stderr": "HTTP 429 Too Many Requests"},
        seleccion=sel_agy,
        cuotas=cuotas_agotadas,
    )
    assert cl_429_ag["motivo_clasificado"] == bolsas_motores.MOTIVO_FALLBACK_CUOTA
    assert cl_429_ag["bloquear_breaker"] is True
    assert cl_429_ag["excluir_grupo_cuota"] is True

    # 4) Timeout: claro -> reintentar_timeout; ambiguo -> timeout_cambios_ambiguos
    cl_to_ok = bolsas_motores.clasificar_fallo_ejecucion(
        {"returncode": -1, "timeout": True, "stdout": "", "stderr": ""},
        seleccion=sel_agy,
        diff_info={"estado": "cambios_claros", "ambiguo": False, "archivos": ["src/core/a.py"]},
    )
    assert cl_to_ok["motivo_clasificado"] == bolsas_motores.MOTIVO_REINTENTO_TIMEOUT
    assert cl_to_ok["accion"] == "reintentar_timeout"

    cl_to_amb = bolsas_motores.clasificar_fallo_ejecucion(
        {"returncode": -1, "timeout": True, "stdout": "", "stderr": ""},
        seleccion=sel_agy,
        diff_info={"estado": "ambiguo", "ambiguo": True, "motivo": "conflictos_merge:src/a.py"},
    )
    assert cl_to_amb["motivo_clasificado"] == bolsas_motores.MOTIVO_TIMEOUT_CAMBIOS_AMBIGUOS
    assert cl_to_amb["accion"] == "detener_y_escalar"
    assert cl_to_amb["escalar"] is True

    # 5) Capacidad: completo -> conservar_resultado; incompleto -> reintentar_capacidad_gemini
    err_cap = "Barrera F2 agy (comando_no_permitido): comando 'ls' no permitido en agy (solo pytest, ruff check y git de lectura)"
    cl_cap_ok = bolsas_motores.clasificar_fallo_ejecucion(
        {"returncode": 0, "completado": True, "stdout": _stdout_agy("Reporte completo y valido."), "stderr": err_cap},
        seleccion=sel_agy,
    )
    assert cl_cap_ok["motivo_clasificado"] == bolsas_motores.MOTIVO_CAPACIDAD_CONSERVADO
    assert cl_cap_ok["accion"] == "conservar_resultado"

    cl_cap_inc = bolsas_motores.clasificar_fallo_ejecucion(
        {"returncode": 1, "completado": False, "stdout": _stdout_agy(""), "stderr": err_cap},
        seleccion=sel_agy,
    )
    assert cl_cap_inc["motivo_clasificado"] == bolsas_motores.MOTIVO_REINTENTO_CAPACIDAD_GEMINI
    assert cl_cap_inc["accion"] == "reintentar_capacidad_gemini"

    # 6) Salida vacia y parse error
    cl_pe = bolsas_motores.clasificar_fallo_ejecucion(
        {"returncode": 0, "completado": False, "stdout": '{"status": "SUCCESS", "usage": {"in', "stderr": ""},
        seleccion=sel_agy,
    )
    assert cl_pe["motivo_clasificado"] == bolsas_motores.MOTIVO_FALLBACK_PARSE_ERROR
    assert cl_pe["accion"] == "reintentar_otro_gemini"

    cl_sv = bolsas_motores.clasificar_fallo_ejecucion(
        {"returncode": 0, "completado": False, "stdout": _stdout_agy(""), "stderr": ""},
        seleccion=sel_agy,
    )
    assert cl_sv["motivo_clasificado"] == bolsas_motores.MOTIVO_FALLBACK_SALIDA_VACIA
    assert cl_sv["accion"] == "reintentar_otro_gemini"


def test_paso3_rescate_local_parsear_y_extraer_texto_salida():
    # JSON multilinea embebido entre lineas de ruido
    embebido = 'DEBUG boot\n{\n  "status": "SUCCESS",\n  "response": "Dictamen multilinea valido"\n}\nINFO fin'
    obj = bolsas_motores.parsear_salida_agy(embebido)
    assert isinstance(obj, dict)
    assert obj["response"] == "Dictamen multilinea valido"
    assert bolsas_motores.extraer_texto_salida(embebido) == "Dictamen multilinea valido"

    # JSON parcial truncado con campo response valido
    truncado = '{"status": "SUCCESS", "response": "Cambio aplicado\\nen runner.py", "usage": {"input_to'
    resc = bolsas_motores.rescatar_salida_local_agy(truncado)
    assert resc["rescatado_local"] is True
    assert resc["texto"] == "Cambio aplicado\nen runner.py"
    assert bolsas_motores.extraer_texto_salida(truncado) == "Cambio aplicado\nen runner.py"

    # Lineas no-JSON validas junto a JSON con response vacia
    mixto = 'Resumen util rescatado.\n{"status": "SUCCESS", "response": ""}'
    resc_mix = bolsas_motores.rescatar_salida_local_agy(mixto)
    assert resc_mix["rescatado_local"] is True
    assert resc_mix["texto"] == "Resumen util rescatado."

    # JSON corrupto sin texto -> parse_error=True y texto=None (no se acepta como texto plano)
    roto = '{"status": "SUCCESS", "usage": {"tokens": '
    resc_roto = bolsas_motores.rescatar_salida_local_agy(roto)
    assert resc_roto["parse_error"] is True
    assert resc_roto["texto"] is None
    assert bolsas_motores.extraer_texto_salida(roto) is None


def test_paso3_cascada_topes_detienen_inmediato_sin_cambiar_motor():
    sel_low = {
        "agent_id": "documentador",
        "tier": "low",
        "bolsa_id": "agy-gemini",
        "grupo_cuota": "Gemini Models",
        "motor": "agy",
        "provider": "agy",
        "model": "gemini-4-neon-low",
        "prioridad": "mid",
        "politica": bolsas_motores.POLITICA_CASCADA,
        "validar_cada_paso": True,
        "candidatas_restantes": ["agy-gemini", "openrouter"],
        "pasos_restantes": [
            {"bolsa_id": "agy-gemini", "model": "gemini-4-neon-medium", "grupo_cuota": "Gemini Models"},
            {"bolsa_id": "openrouter", "model": "@preset/ejecutor-cohere-fp8", "grupo_cuota": None},
        ],
    }
    for flag, estado_esp, motivo_esp in (
        ("detenido_por_tope", "detenido_por_tope", bolsas_motores.MOTIVO_CORTE_TOPE),
        ("detenido_por_iteraciones", "detenido_por_iteraciones", bolsas_motores.MOTIVO_CORTE_ITERACIONES),
        ("detenido_por_tiempo", "detenido_por_tiempo", bolsas_motores.MOTIVO_CORTE_TIEMPO),
    ):
        estado_fb = bolsas_motores.iniciar_estado_fallback(None, None)
        res = {
            "returncode": -1,
            "completado": False,
            "estado": estado_esp,
            flag: True,
            "stdout": "",
            "stderr": "",
        }
        final = bolsas_motores.avanzar_o_cerrar_fallback(sel_low, res, estado_fb)
        assert final is not None
        assert final["completado"] is False
        assert final["escalar"] is True
        assert final["bolsa_id"] == "agy-gemini"
        assert final["motivo_clasificado"] == motivo_esp
        assert final["error_cascada"]["cascada_detenida_por"] == estado_esp


def test_paso3_inspeccionar_diff_workspace_inyectable(tmp_path):
    from types import SimpleNamespace

    # 1) Sin cambios
    res_vacio = bolsas_motores.inspeccionar_diff_workspace(
        tmp_path,
        ejecutar=lambda cmd, **k: SimpleNamespace(returncode=0, stdout="", stderr=""),
    )
    assert res_vacio["ambiguo"] is False
    assert res_vacio["estado"] == "sin_cambios"

    # 2) Cambios parciales claros + diff --stat
    def exec_claro(cmd, **k):
        if "status" in cmd:
            return SimpleNamespace(returncode=0, stdout=" M src/core/runner.py\n", stderr="")
        return SimpleNamespace(returncode=0, stdout=" src/core/runner.py | 10 +++++-----\n", stderr="")

    res_claro = bolsas_motores.inspeccionar_diff_workspace(tmp_path, ejecutar=exec_claro)
    assert res_claro["ambiguo"] is False
    assert res_claro["estado"] == "cambios_claros"
    assert res_claro["archivos"] == ["src/core/runner.py"]
    assert "runner.py" in res_claro["resumen_diff"]

    # 3) Ambiguo por demasiados archivos o fuera de alcance
    muchos = "\n".join(f" M src/f{i}.py" for i in range(15)) + "\n"
    res_muchos = bolsas_motores.evaluar_diff_porcelain(muchos)
    assert res_muchos["ambiguo"] is True
    assert "demasiados_archivos" in res_muchos["motivo"]

    res_fuera = bolsas_motores.evaluar_diff_porcelain(
        " M src/core/runner.py\n M src/otro.py\n",
        rutas_permitidas=["src/core/runner.py"],
    )
    assert res_fuera["ambiguo"] is True
    assert "archivos_fuera_de_alcance" in res_fuera["motivo"]

    # 4) Ambiguo por MERGE_HEAD en .git
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "MERGE_HEAD").write_text("deadbeef\n", encoding="utf-8")
    res_merge = bolsas_motores.inspeccionar_diff_workspace(
        tmp_path,
        ejecutar=lambda cmd, **k: SimpleNamespace(returncode=0, stdout="", stderr=""),
    )
    assert res_merge["ambiguo"] is True
    assert res_merge["motivo"] == "estado_git_inconsistente"



