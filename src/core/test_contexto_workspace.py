"""Pruebas OFFLINE del contexto de workspace y del pre-chequeo fail-closed de agy (encargo D2).

No ejecutan `agy`: prueban (1) el constructor unico de contexto
(`src/core/contexto_workspace.py`), (2) el adaptador del hook `SessionStart`
(`src/core/contexto_agy.py`) con payloads simulados y su envoltorio `.cmd`, y (3) el pre-chequeo
que impide lanzar agy sin hooks o sin reglas. La prueba real con agy headless la hace la raiz.
"""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from src.core import bolsas_motores, contexto_agy, contexto_workspace, redaccion

_RAIZ = Path(__file__).resolve().parents[2]
_ADAPTADOR = _RAIZ / "src" / "core" / "contexto_agy.py"
_ENVOLTORIO = _RAIZ / ".agents" / "hooks" / "contexto_agy.cmd"
_HOOKS_JSON = _RAIZ / ".agents" / "hooks.json"


# --------------------------------------------------------------------------- utilidades


def _escribir(raiz: Path, relativa: str, texto: str = "x\n") -> Path:
    destino = raiz / relativa
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(texto, encoding="utf-8")
    return destino


def _hooks_json(pre_tool_use: bool = True, session_start: bool = True) -> dict:
    """`hooks.json` con la FORMA que agy acepta: matcher/hooks en PreToolUse, handler directo en
    SessionStart."""
    datos: dict = {}
    if pre_tool_use:
        datos["barrera-f2-agy"] = {
            "PreToolUse": [
                {
                    "matcher": "*",
                    "hooks": [
                        {"type": "command", "command": "hooks\\guard_agy.cmd", "timeout": 15}
                    ],
                }
            ]
        }
    if session_start:
        datos["contexto-workspace-agy"] = {
            "SessionStart": [
                {"type": "command", "command": "hooks\\contexto_agy.cmd", "timeout": 20}
            ]
        }
    return datos


def _preparacion_completa(raiz: Path) -> Path:
    """Workspace minimo con reglas y ambos hooks: el pre-chequeo debe pasar."""
    _escribir(raiz, ".clinerules", "# Reglas raiz\n")
    _escribir(raiz, ".cline/rules/00-memoria.md", "# Memoria\n")
    _escribir(raiz, ".cline/rules/flujo_autonomo.md", "# Flujo\n")
    _escribir(raiz, ".agents/hooks/guard_agy.cmd", "@echo off\n")
    _escribir(raiz, ".agents/hooks/contexto_agy.cmd", "@echo off\n")
    _escribir(raiz, ".agents/hooks.json", json.dumps(_hooks_json()))
    return raiz


def _linea_distintiva(ruta: Path) -> str:
    """Primera linea sustantiva del archivo (para comprobar que el texto es el real)."""
    for linea in ruta.read_text(encoding="utf-8").splitlines():
        limpia = linea.strip()
        if len(limpia) > 40 and not limpia.startswith(("#", ">", "|", "-", "*")):
            return limpia
    raise AssertionError(f"sin linea distintiva en {ruta}")


def _correr_adaptador(tmp_path: Path, stdin_texto: str, *, rol: str | None = None):
    """Ejecuta el adaptador del hook como subproceso, con el log en `tmp_path`."""
    log = tmp_path / "contexto_agy.jsonl"
    env = dict(os.environ)
    env.pop(contexto_agy.ENV_ROL, None)
    if rol:
        env[contexto_agy.ENV_ROL] = rol
    env[contexto_agy.ENV_LOG] = str(log)
    proc = subprocess.run(
        [sys.executable, str(_ADAPTADOR)],
        input=stdin_texto,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        cwd=str(_RAIZ),
        check=False,
        timeout=120,
    )
    lineas = [linea for linea in proc.stdout.splitlines() if linea.strip()]
    assert proc.returncode == 0, proc.stderr
    assert len(lineas) == 1, f"stdout debe ser UNA sola linea JSON: {proc.stdout!r}"
    return json.loads(lineas[0]), log



# ------------------------------------------------------- 1. constructor unico de contexto


def test_rutas_de_reglas_en_orden_determinista():
    rutas = [r.relative_to(_RAIZ).as_posix() for r in contexto_workspace.rutas_reglas()]
    assert rutas[0] == ".clinerules"
    assert rutas[1:] == sorted(rutas[1:]), "las reglas por tema van en orden alfabetico"
    assert ".cline/rules/00-memoria.md" in rutas
    assert ".cline/rules/flujo_autonomo.md" in rutas
    assert contexto_workspace.rutas_reglas() == contexto_workspace.rutas_reglas()


def test_el_contexto_lleva_el_texto_real_de_las_reglas():
    contexto = contexto_workspace.construir_contexto()
    for relativa in (".clinerules", ".cline/rules/00-memoria.md", ".cline/rules/flujo_autonomo.md"):
        ruta = _RAIZ / relativa
        assert f"## {relativa}" in contexto
        assert _linea_distintiva(ruta) in contexto, relativa


def test_el_texto_de_las_reglas_no_se_copia_al_codigo():
    """Una sola fuente: el texto vive en su archivo, no en el modulo que lo inyecta."""
    fuente = (_RAIZ / "src" / "core" / "contexto_workspace.py").read_text(encoding="utf-8")
    linea = _linea_distintiva(_RAIZ / ".cline" / "rules" / "flujo_autonomo.md")
    assert linea in contexto_workspace.construir_contexto()
    assert linea not in fuente


def test_regla_ausente_es_detectable(tmp_path):
    _escribir(tmp_path, ".clinerules", "# Reglas raiz\n")
    faltan = contexto_workspace.faltantes_reglas(tmp_path)
    assert ".clinerules" not in faltan
    assert ".cline/rules/*.md" in faltan
    with pytest.raises(contexto_workspace.ContextoWorkspaceError):
        contexto_workspace.construir_contexto(tmp_path)


def test_falta_un_archivo_concreto_y_se_nombra(tmp_path):
    _preparacion_completa(tmp_path)
    (tmp_path / ".cline" / "rules" / "00-memoria.md").unlink()
    faltan = contexto_workspace.faltantes_reglas(tmp_path)
    assert faltan == [".cline/rules/00-memoria.md"]
    with pytest.raises(contexto_workspace.ContextoWorkspaceError) as excinfo:
        contexto_workspace.leer_reglas(tmp_path)
    assert "00-memoria.md" in str(excinfo.value)


# ----------------------------------------------------------- 2. pre-chequeo fail-closed


def test_el_repo_real_pasa_el_prechequeo():
    assert contexto_workspace.faltantes_hooks_agy() == []
    assert contexto_workspace.faltantes_reglas() == []
    contexto_workspace.verificar_hooks_agy()


def test_sin_hooks_json_no_hay_preparacion(tmp_path):
    _escribir(tmp_path, ".clinerules", "# r\n")
    _escribir(tmp_path, ".cline/rules/00-memoria.md", "# m\n")
    assert contexto_workspace.faltantes_hooks_agy(tmp_path) == [".agents/hooks.json"]
    with pytest.raises(contexto_workspace.HooksAgyError) as excinfo:
        contexto_workspace.verificar_hooks_agy(tmp_path)
    assert ".agents/hooks.json" in str(excinfo.value)


def test_sin_session_start_declarado_no_hay_preparacion(tmp_path):
    _preparacion_completa(tmp_path)
    _escribir(tmp_path, ".agents/hooks.json", json.dumps(_hooks_json(session_start=False)))
    faltan = contexto_workspace.faltantes_hooks_agy(tmp_path)
    assert any("SessionStart" in item for item in faltan)
    with pytest.raises(contexto_workspace.HooksAgyError):
        contexto_workspace.verificar_hooks_agy(tmp_path)


def test_sin_pre_tool_use_declarado_no_hay_preparacion(tmp_path):
    _preparacion_completa(tmp_path)
    _escribir(tmp_path, ".agents/hooks.json", json.dumps(_hooks_json(pre_tool_use=False)))
    with pytest.raises(contexto_workspace.HooksAgyError) as excinfo:
        contexto_workspace.verificar_hooks_agy(tmp_path)
    assert "PreToolUse" in str(excinfo.value)


def test_sin_el_adaptador_session_start_no_hay_preparacion(tmp_path):
    _preparacion_completa(tmp_path)
    (tmp_path / ".agents" / "hooks" / "contexto_agy.cmd").unlink()
    assert ".agents/hooks/contexto_agy.cmd" in contexto_workspace.faltantes_hooks_agy(tmp_path)


def test_hook_que_apunta_a_un_archivo_inexistente_no_pasa(tmp_path):
    _preparacion_completa(tmp_path)
    datos = _hooks_json()
    datos["contexto-workspace-agy"]["SessionStart"][0]["command"] = "hooks\\nada.cmd"
    _escribir(tmp_path, ".agents/hooks.json", json.dumps(datos))
    faltan = contexto_workspace.faltantes_hooks_agy(tmp_path)
    assert any("inexistente" in item for item in faltan)


# ------------------------------------- 2b. FORMA de cada evento (agy descarta el archivo entero)


def test_la_forma_correcta_pasa_el_prechequeo(tmp_path):
    """PreToolUse con grupos matcher/hooks + SessionStart con handlers directos: valido."""
    _preparacion_completa(tmp_path)
    assert contexto_workspace.errores_forma_hooks_agy(tmp_path) == []
    assert contexto_workspace.faltantes_hooks_agy(tmp_path) == []
    contexto_workspace.verificar_hooks_agy(tmp_path)
    assert contexto_workspace._eventos_declarados(tmp_path) == {
        "PreToolUse": ["hooks\\guard_agy.cmd"],
        "SessionStart": ["hooks\\contexto_agy.cmd"],
    }


def test_session_start_con_envoltorio_matcher_es_invalido(tmp_path):
    """Forma que agy rechazo en la prueba real 1.6.7: `SessionStart[0]: command hook must specify
    'command'`. Debe reportarse como invalida, no como valida."""
    _preparacion_completa(tmp_path)
    datos = _hooks_json()
    datos["contexto-workspace-agy"]["SessionStart"] = [
        {
            "matcher": "*",
            "hooks": [{"type": "command", "command": "hooks\\contexto_agy.cmd", "timeout": 20}],
        }
    ]
    _escribir(tmp_path, ".agents/hooks.json", json.dumps(datos))
    errores = contexto_workspace.errores_forma_hooks_agy(tmp_path)
    assert len(errores) == 1
    assert "SessionStart[0]" in errores[0]
    assert "matcher" in errores[0]
    assert contexto_workspace._eventos_declarados(tmp_path).get("SessionStart") == []
    faltan = contexto_workspace.faltantes_hooks_agy(tmp_path)
    assert any("SessionStart" in item for item in faltan)
    with pytest.raises(contexto_workspace.HooksAgyError):
        contexto_workspace.verificar_hooks_agy(tmp_path)


def test_pre_tool_use_con_handler_directo_es_invalido(tmp_path):
    """PreToolUse/PostToolUse exigen el grupo `{"matcher", "hooks"}`."""
    _preparacion_completa(tmp_path)
    datos = _hooks_json()
    datos["barrera-f2-agy"]["PreToolUse"] = [
        {"type": "command", "command": "hooks\\guard_agy.cmd", "timeout": 15}
    ]
    _escribir(tmp_path, ".agents/hooks.json", json.dumps(datos))
    errores = contexto_workspace.errores_forma_hooks_agy(tmp_path)
    assert len(errores) == 1
    assert "PreToolUse[0]" in errores[0] and "matcher" in errores[0]
    with pytest.raises(contexto_workspace.HooksAgyError):
        contexto_workspace.verificar_hooks_agy(tmp_path)


def test_handler_sin_command_es_invalido(tmp_path):
    _preparacion_completa(tmp_path)
    datos = _hooks_json()
    datos["contexto-workspace-agy"]["SessionStart"] = [{"type": "command", "timeout": 20}]
    _escribir(tmp_path, ".agents/hooks.json", json.dumps(datos))
    errores = contexto_workspace.errores_forma_hooks_agy(tmp_path)
    assert any("command" in error for error in errores)
    with pytest.raises(contexto_workspace.HooksAgyError):
        contexto_workspace.verificar_hooks_agy(tmp_path)


def test_handler_sin_command_dentro_del_grupo_es_invalido(tmp_path):
    _preparacion_completa(tmp_path)
    datos = _hooks_json()
    datos["barrera-f2-agy"]["PreToolUse"][0]["hooks"] = [{"type": "command", "timeout": 15}]
    _escribir(tmp_path, ".agents/hooks.json", json.dumps(datos))
    errores = contexto_workspace.errores_forma_hooks_agy(tmp_path)
    assert any("hooks[0]" in error for error in errores)
    with pytest.raises(contexto_workspace.HooksAgyError):
        contexto_workspace.verificar_hooks_agy(tmp_path)


def test_evento_que_no_es_lista_es_invalido(tmp_path):
    _preparacion_completa(tmp_path)
    datos = _hooks_json()
    datos["contexto-workspace-agy"]["SessionStart"] = {"type": "command"}
    _escribir(tmp_path, ".agents/hooks.json", json.dumps(datos))
    assert any(
        "lista" in error for error in contexto_workspace.errores_forma_hooks_agy(tmp_path)
    )
    with pytest.raises(contexto_workspace.HooksAgyError):
        contexto_workspace.verificar_hooks_agy(tmp_path)


def test_hooks_json_del_repo_tiene_la_forma_que_agy_acepta():
    """Candado del archivo real: si vuelve el envoltorio matcher en SessionStart, esto falla."""
    assert contexto_workspace.errores_forma_hooks_agy() == []
    datos = json.loads(_HOOKS_JSON.read_text(encoding="utf-8"))
    for configuracion in datos.values():
        for evento, entradas in configuracion.items():
            for entrada in entradas:
                if evento in contexto_workspace.EVENTOS_CON_HANDLERS_DIRECTOS:
                    assert "command" in entrada and "hooks" not in entrada, evento
                if evento in contexto_workspace.EVENTOS_CON_MATCHER:
                    assert "matcher" in entrada and entrada["hooks"], evento


def test_sin_reglas_no_hay_preparacion_aunque_esten_los_hooks(tmp_path):
    _escribir(tmp_path, ".agents/hooks/guard_agy.cmd", "@echo off\n")
    _escribir(tmp_path, ".agents/hooks/contexto_agy.cmd", "@echo off\n")
    _escribir(tmp_path, ".agents/hooks.json", json.dumps(_hooks_json()))
    with pytest.raises(contexto_workspace.HooksAgyError) as excinfo:
        contexto_workspace.verificar_hooks_agy(tmp_path)
    assert ".clinerules" in str(excinfo.value)


def test_hooks_json_invalido_no_pasa(tmp_path):
    _preparacion_completa(tmp_path)
    _escribir(tmp_path, ".agents/hooks.json", "{roto")
    with pytest.raises(contexto_workspace.HooksAgyError):
        contexto_workspace.verificar_hooks_agy(tmp_path)


# ------------------------------------------- 3. preparar_ejecucion (despacho) y fail-closed


def _seleccion_agy() -> dict:
    return {
        "agent_id": "programador",
        "provider": "agy",
        "model": "gemini-helium-low",
        "prioridad": "mid",
        "motor": "agy",
        "bolsa_id": "agy-gemini",
        "modo_permisos": "auto",
        "settings_agy": {"permissions": {"allow": [], "deny": []}},
    }


def _preparar(seleccion: dict, *, dry_run: bool = True):
    return bolsas_motores.preparar_ejecucion(
        "programador",
        "tarea de prueba",
        seleccion,
        timeout=60,
        json_output=True,
        yolo=True,
        profundidad=0,
        proposito="diario",
        construir_cline_fn=lambda *a, **k: (["cline-cli"], "p", "m", "mid"),
        aplicar_proposito_fn=lambda cmd, _p: cmd,
        entorno_proposito_fn=lambda env, _p: env,
        sin_llave_fn=lambda env: env,
        dry_run=dry_run,
    )


def test_preparar_ejecucion_no_lanza_agy_sin_hooks(tmp_path, monkeypatch):
    monkeypatch.setattr(contexto_workspace, "RAIZ_REPO", tmp_path)
    with pytest.raises(contexto_workspace.HooksAgyError) as excinfo:
        _preparar(_seleccion_agy())
    assert "no se lanza" in str(excinfo.value)


def test_preparar_ejecucion_no_lanza_agy_sin_reglas(tmp_path, monkeypatch):
    _escribir(tmp_path, ".agents/hooks/guard_agy.cmd", "@echo off\n")
    _escribir(tmp_path, ".agents/hooks/contexto_agy.cmd", "@echo off\n")
    _escribir(tmp_path, ".agents/hooks.json", json.dumps(_hooks_json()))
    monkeypatch.setattr(contexto_workspace, "RAIZ_REPO", tmp_path)
    with pytest.raises(contexto_workspace.HooksAgyError):
        _preparar(_seleccion_agy())


def test_preparar_ejecucion_agy_inyecta_settings_y_rol():
    cmd, env, _vigilante = _preparar(_seleccion_agy())
    assert "--settings" in cmd and "--mode" in cmd
    settings = json.loads(cmd[cmd.index("--settings") + 1])
    assert "write_file(.env)" in settings["permissions"]["deny"]
    assert env["ECOSISTEMA_ROL_ACTUAL"] == "programador"


# --------------------------------------------------- 4. hook SessionStart (contexto a agy)


def test_el_hook_session_start_inyecta_el_contexto_real(tmp_path):
    datos, log = _correr_adaptador(
        tmp_path, '{"hookEventName": "SessionStart", "source": "startup"}', rol="programador"
    )
    texto = datos["injectSteps"][0]["systemMessage"]["systemMessage"]
    assert "CONTEXTO DE WORKSPACE" in texto
    assert "## ROL ACTUAL" in texto and "programador" in texto
    for relativa in (".clinerules", ".cline/rules/00-memoria.md", ".cline/rules/flujo_autonomo.md"):
        assert _linea_distintiva(_RAIZ / relativa) in texto, relativa
    assert len(texto) <= contexto_agy.MAX_CARACTERES
    assert not log.exists(), "no debe registrarse ningun fallo"


def test_el_hook_session_start_sin_rol_no_inventa_rol(tmp_path):
    datos, _log = _correr_adaptador(tmp_path, "{}")
    texto = datos["injectSteps"][0]["systemMessage"]["systemMessage"]
    assert "## ROL ACTUAL" not in texto
    assert "CONTEXTO DE WORKSPACE" in texto


def test_un_rol_con_caracteres_raros_no_se_inyecta(tmp_path):
    datos, _log = _correr_adaptador(tmp_path, "{}", rol="programador; rm -rf /")
    texto = datos["injectSteps"][0]["systemMessage"]["systemMessage"]
    assert "## ROL ACTUAL" not in texto


def test_el_adaptador_pasa_el_contexto_por_la_redaccion(monkeypatch):
    capturado: dict[str, object] = {}

    def falso_redactar(texto, max_len=None):
        capturado["texto"] = texto
        capturado["max_len"] = max_len
        return "REDACTADO"

    monkeypatch.setattr(redaccion, "redactar_texto", falso_redactar)
    monkeypatch.delenv(contexto_agy.ENV_ROL, raising=False)
    assert contexto_agy.construir_system_message() == "REDACTADO"
    assert "CONTEXTO DE WORKSPACE" in str(capturado["texto"])
    assert capturado["max_len"] == contexto_agy.MAX_CARACTERES


def test_si_el_contexto_no_se_puede_construir_responde_vacio_y_registra(
    tmp_path, monkeypatch, capsys
):
    monkeypatch.setattr(contexto_workspace, "RAIZ_REPO", tmp_path)
    monkeypatch.setenv(contexto_agy.ENV_LOG, str(tmp_path / "fallos.jsonl"))
    monkeypatch.setattr(sys, "stdin", io.StringIO("{}"))
    assert contexto_agy.main() == 0
    salida = capsys.readouterr().out.strip()
    assert json.loads(salida) == {}, "fail-closed: nunca se inventa contexto"
    registro = json.loads((tmp_path / "fallos.jsonl").read_text(encoding="utf-8").strip())
    assert registro["evento"] == "SessionStart"
    assert "ContextoWorkspaceError" in registro["motivo"]


def test_el_envoltorio_cmd_del_session_start_responde_como_lo_invoca_agy(tmp_path):
    env = dict(os.environ)
    env.pop(contexto_agy.ENV_ROL, None)
    env[contexto_agy.ENV_LOG] = str(tmp_path / "fallos.jsonl")
    proc = subprocess.run(
        ["cmd", "/c", str(_ENVOLTORIO)],
        input="{}",
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        cwd=str(_HOOKS_JSON.parent),
        check=False,
        timeout=120,
    )
    assert proc.returncode == 0, proc.stderr
    lineas = [linea for linea in proc.stdout.splitlines() if linea.strip()]
    assert len(lineas) == 1
    datos = json.loads(lineas[0])
    assert "CONTEXTO DE WORKSPACE" in datos["injectSteps"][0]["systemMessage"]["systemMessage"]


def test_hooks_json_declara_los_dos_eventos_con_su_adaptador():
    eventos = contexto_workspace._eventos_declarados(_RAIZ)
    assert set(contexto_workspace.EVENTOS_AGY) <= set(eventos)
    for evento, adaptador in contexto_workspace.ADAPTADORES_AGY.items():
        assert adaptador.replace("/", "\\").endswith(eventos[evento][0]), evento
        assert (_RAIZ / adaptador).is_file(), adaptador


def test_registrar_fallo_escribe_timestamp_lima_con_offset(tmp_path, monkeypatch):
    from datetime import datetime, timedelta

    ruta_log = tmp_path / "contexto_fallos.jsonl"
    monkeypatch.setenv(contexto_agy.ENV_LOG, str(ruta_log))
    contexto_agy.registrar_fallo("error de prueba")

    registro = json.loads(ruta_log.read_text(encoding="utf-8").strip())
    assert registro["ts"].endswith("-05:00")
    assert datetime.fromisoformat(registro["ts"]).utcoffset() == timedelta(hours=-5)
