"""Pruebas unitarias y end-to-end para el servidor MCP stdio `src/core/mcp_despacho.py`."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
from pathlib import Path

from src.core import bolsas_motores, enrutador, logging_config, mcp_despacho, runner
from src.core.cortacircuito import DelegacionBloqueadaError

_ROOT = Path(__file__).resolve().parents[2]


def _llamar_tool(name: str, arguments: dict | None = None, req_id: int = 1) -> dict:
    resp = mcp_despacho.procesar_mensaje(
        {
            "jsonrpc": "2.0",
            "id": req_id,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments if arguments is not None else {}},
        }
    )
    assert resp is not None
    return resp


def test_protocolo_basico_initialize_ping_notificaciones_y_errores():
    # initialize soporta versiones declaradas y cae a 2025-06-18 si no
    r_ok = mcp_despacho.procesar_mensaje(
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-11-25"}}
    )
    assert r_ok["result"]["protocolVersion"] == "2025-11-25"
    assert r_ok["result"]["serverInfo"]["name"] == "ecosistema-despacho"

    r_fb = mcp_despacho.procesar_mensaje(
        {"jsonrpc": "2.0", "id": 2, "method": "initialize", "params": {"protocolVersion": "1999-01-01"}}
    )
    assert r_fb["result"]["protocolVersion"] == "2025-06-18"

    # Notificaciones sin id no devuelven respuesta
    assert mcp_despacho.procesar_mensaje({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None
    assert mcp_despacho.procesar_mensaje({"jsonrpc": "2.0", "method": "notifications/cancelled"}) is None

    # ping y tools/list
    assert mcp_despacho.procesar_mensaje({"jsonrpc": "2.0", "id": 3, "method": "ping"}) == {
        "jsonrpc": "2.0",
        "id": 3,
        "result": {},
    }
    tools = mcp_despacho.procesar_mensaje({"jsonrpc": "2.0", "id": 4, "method": "tools/list"})["result"]["tools"]
    nombres = {t["name"] for t in tools}
    assert nombres == {"despachar_y_esperar", "estado_bolsas", "despachar_async", "estado_despacho"}

    # Batch -> -32600, metodo desconocido -> -32601, tool desconocida -> -32602
    assert mcp_despacho.procesar_mensaje([{"jsonrpc": "2.0", "id": 1, "method": "ping"}])["error"]["code"] == -32600
    assert mcp_despacho.procesar_mensaje({"jsonrpc": "2.0", "id": 5, "method": "foo/bar"})["error"]["code"] == -32601
    assert _llamar_tool("tool_inexistente", {}, req_id=6)["error"]["code"] == -32602


def test_servidor_loop_stdio_json_invalido_y_eof():
    entrada = io.StringIO("\n{mal json\n" + json.dumps({"jsonrpc": "2.0", "id": 9, "method": "ping"}) + "\n")
    salida = io.StringIO()
    errores = io.StringIO()

    rc = mcp_despacho.ejecutar_servidor(stdin=entrada, stdout_real=salida, stderr=errores)
    assert rc == 0
    lineas = salida.getvalue().splitlines()
    assert len(lineas) == 2
    assert json.loads(lineas[0])["error"]["code"] == -32700
    assert json.loads(lineas[1]) == {"jsonrpc": "2.0", "id": 9, "result": {}}


def test_servidor_redirige_stream_handler_preexistente(monkeypatch):
    import logging

    salida = io.StringIO()
    errores = io.StringIO()
    lg = logging.getLogger("TestPreexistenteMcp")
    handler = logging.StreamHandler(salida)
    lg.addHandler(handler)
    lg.setLevel(logging.INFO)
    lg.propagate = False

    def _fake_estado():
        print("print_suelto")
        lg.info("log_preexistente")
        return {"ok": True}

    monkeypatch.setattr(bolsas_motores, "obtener_estado_sistema", _fake_estado)
    try:
        req = json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 11,
                "method": "tools/call",
                "params": {"name": "estado_bolsas", "arguments": {}},
            }
        )
        rc = mcp_despacho.ejecutar_servidor(
            stdin=io.StringIO(req + "\n"), stdout_real=salida, stderr=errores
        )
        assert rc == 0
        lineas = salida.getvalue().splitlines()
        assert len(lineas) == 1
        resp = json.loads(lineas[0])
        assert resp["id"] == 11
        assert resp["result"]["isError"] is False
        assert "print_suelto" in errores.getvalue()
        assert "log_preexistente" in errores.getvalue()
    finally:
        lg.removeHandler(handler)


def test_estado_bolsas_mockeado(monkeypatch):
    estado_fake = {
        "consultado_lima": "2026-12-20 22:00:00 (Lima)",
        "politica_activa": "cascada",
        "bolsas": {"agy-gemini": {"motor": "agy", "cuota_disponible": True}},
    }
    monkeypatch.setattr(bolsas_motores, "obtener_estado_sistema", lambda: estado_fake)

    resp = _llamar_tool("estado_bolsas", {})
    res = resp["result"]
    assert res["isError"] is False
    datos = json.loads(res["content"][0]["text"])
    assert datos["politica_activa"] == "cascada"
    assert datos["bolsas"]["agy-gemini"]["cuota_disponible"] is True

    def _boom():
        raise RuntimeError("fallo agy usage")

    monkeypatch.setattr(bolsas_motores, "obtener_estado_sistema", _boom)
    res_err = _llamar_tool("estado_bolsas", {})["result"]
    assert res_err["isError"] is True
    assert "fallo agy usage" in res_err["content"][0]["text"]


def test_despachar_y_esperar_agent_explicito_y_ruido_no_sale_a_stdout(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("ECOSISTEMA_LOG_DIR", str(tmp_path))
    logger = logging_config.get_logger("TestMcpRuido")
    capturado_kwargs: dict = {}

    def _fake_lanzar(agent_id, task, **kwargs):
        capturado_kwargs["agent_id"] = agent_id
        capturado_kwargs["task"] = task
        capturado_kwargs.update(kwargs)
        print("ruido interno")
        logger.info("log ruido ecosistema")
        jsonl = "\n".join(
            [
                json.dumps({"type": "run_result", "text": "parcial"}),
                json.dumps({"type": "run_result", "text": "respuesta final con token=secret123"}),
            ]
        )
        return {
            "agent_id": agent_id,
            "motor": "agy",
            "bolsa_id": "agy-gemini",
            "model": "gemini-3-flash",
            "costo_openrouter_usd": 0.0,
            "completado": True,
            "returncode": 0,
            "clave": "abc123",
            "stdout": jsonl,
            "stderr": "",
            "cierre": {"estado": "completado"},
        }

    monkeypatch.setattr(runner, "lanzar_agente_rol", _fake_lanzar)

    resp = _llamar_tool(
        "despachar_y_esperar",
        {
            "task": "arregla el bug",
            "agent": "programador",
            "timeout_s": 900,
            "bolsa": "agy-gemini",
            "modelo": "gemini-3-flash",
            "politica": "cascada",
            "force": True,
        },
    )
    cap = capsys.readouterr()
    assert cap.out == ""
    assert "ruido interno" in cap.err
    assert "log ruido ecosistema" in cap.err

    assert capturado_kwargs["agent_id"] == "programador"
    assert capturado_kwargs["task"] == "arregla el bug"
    assert capturado_kwargs["detach"] is False
    assert capturado_kwargs["forzar"] is True
    assert capturado_kwargs["bolsa"] == "agy-gemini"
    assert capturado_kwargs["modelo"] == "gemini-3-flash"
    assert capturado_kwargs["politica"] == "cascada"
    assert capturado_kwargs["timeout"] == 900

    res = resp["result"]
    assert res["isError"] is False
    resumen = json.loads(res["content"][0]["text"])
    assert resumen["completado"] is True
    assert resumen["estado"] == "completado"
    assert resumen["motor"] == "agy"
    assert resumen["bolsa_id"] == "agy-gemini"
    assert resumen["costo_openrouter_usd"] == 0.0
    assert resumen["clave"] == "abc123"
    assert resumen["returncode"] == 0
    assert "secret123" not in resumen["respuesta"]
    assert "token=***" in resumen["respuesta"]


def test_despachar_y_esperar_ruteo_auto_y_fallback(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("ECOSISTEMA_LOG_DIR", str(tmp_path))
    logger = logging_config.get_logger("Delegacion")
    for h in logger.handlers:
        if type(h).__name__ == "StreamHandler":
            monkeypatch.setattr(h, "stream", sys.stdout)

    decision_fake = enrutador.Decision(
        rol="arquitecto-ecosistema",
        metodo=enrutador.METODO_FALLBACK,
        confianza=0.05,
        motivo="confianza baja; fail-closed a rol_fallback",
        ranking=[("arquitecto-ecosistema", 0.05)],
    )
    monkeypatch.setattr(enrutador, "enrutar", lambda consulta: decision_fake)

    capturado: dict = {}

    def _fake_lanzar(agent_id, task, **kwargs):
        capturado["agent_id"] = agent_id
        capturado.update(kwargs)
        print("ruido interno")
        logger.info("log delegado")
        return {
            "agent_id": agent_id,
            "motor": "agy",
            "bolsa_id": "agy-claude",
            "model": "claude-sonnet",
            "costo_openrouter_usd": 0.0,
            "completado": True,
            "returncode": 0,
            "cierre": {"estado": "completado", "response": "ok agy"},
            "stdout": "",
            "stderr": "",
        }

    monkeypatch.setattr(runner, "lanzar_agente_rol", _fake_lanzar)

    resp = _llamar_tool("despachar_y_esperar", {"task": "consulta ambigua"})
    cap = capsys.readouterr()
    assert cap.out == ""
    assert "ruido interno" in cap.err
    assert "log delegado" in cap.err

    assert capturado["agent_id"] == "arquitecto-ecosistema"
    assert capturado["detach"] is False
    assert capturado["timeout"] == 1500
    assert capturado["forzar"] is False

    res = resp["result"]
    assert res["isError"] is False
    resumen = json.loads(res["content"][0]["text"])
    assert resumen["respuesta"] == "ok agy"
    assert resumen["aviso_fallback"] is True
    assert resumen["enrutamiento"]["rol"] == "arquitecto-ecosistema"
    assert resumen["enrutamiento"]["metodo"] == "fallback"


def test_despachar_y_esperar_empate_pide_validacion_sin_lanzar(monkeypatch):
    """26-dic-2026: la via MCP no puede ser un atajo que evite la validacion del usuario."""
    decision_empate = enrutador.Decision(
        rol="arquitecto-ecosistema",
        metodo=enrutador.METODO_FALLBACK,
        confianza=0.2659,
        motivo="empate sin margen; fail-closed a rol_fallback",
        requiere_validacion_usuario=True,
        ranking=[("admin-genealogia", 0.2659), ("consulta-genealogia", 0.2592)],
    )
    monkeypatch.setattr(enrutador, "enrutar", lambda consulta: decision_empate)
    llamado = {"n": 0}

    def _fake_lanzar(*args, **kwargs):
        llamado["n"] += 1
        return {"completado": True, "returncode": 0}

    monkeypatch.setattr(runner, "lanzar_agente_rol", _fake_lanzar)

    res = _llamar_tool("despachar_y_esperar", {"task": "consulta genealogica ambigua"})["result"]
    assert llamado["n"] == 0, "un empate no debe lanzar ningun despacho"
    assert res["isError"] is False
    cuerpo = json.loads(res["content"][0]["text"])
    assert cuerpo["estado"] == "requiere_validacion_usuario"
    assert cuerpo["requiere_validacion_usuario"] is True
    assert cuerpo["despacho"] == "omitido_por_validacion"
    assert cuerpo["propuesta"] == "admin-genealogia"
    assert "consulta-genealogia" in cuerpo["pregunta"]


def test_despachar_y_esperar_fallos_excepciones_y_validacion(monkeypatch):
    # task faltante
    r_no_task = _llamar_tool("despachar_y_esperar", {})["result"]
    assert r_no_task["isError"] is True

    # timeout_s > 3300 y booleano
    r_timeout = _llamar_tool("despachar_y_esperar", {"task": "hola", "timeout_s": 3301})["result"]
    assert r_timeout["isError"] is True
    r_bool = _llamar_tool("despachar_y_esperar", {"task": "hola", "timeout_s": True})["result"]
    assert r_bool["isError"] is True

    # despacho fallido (completado False)
    monkeypatch.setattr(
        runner,
        "lanzar_agente_rol",
        lambda *a, **kw: {
            "agent_id": "programador",
            "completado": False,
            "returncode": 1,
            "stdout": "",
            "stderr": "error interno con key=abc999",
            "cierre": {"estado": "fallido", "motivo_fallo": "fallo_prueba"},
        },
    )
    r_fail = _llamar_tool("despachar_y_esperar", {"task": "hola", "agent": "programador"})["result"]
    assert r_fail["isError"] is True
    resumen_fail = json.loads(r_fail["content"][0]["text"])
    assert resumen_fail["completado"] is False
    assert resumen_fail["motivo_fallo"] == "fallo_prueba"

    # procedencia rechazada nunca entrega respuesta
    monkeypatch.setattr(
        runner,
        "lanzar_agente_rol",
        lambda *a, **kw: {
            "agent_id": "programador",
            "completado": False,
            "estado": "procedencia_rechazada",
            "stdout": json.dumps({"type": "run_result", "text": "texto prohibido"}),
            "stderr": "",
            "cierre": {"estado": "procedencia_rechazada", "response": "secreto"},
        },
    )
    r_proc = _llamar_tool("despachar_y_esperar", {"task": "hola", "agent": "programador"})["result"]
    assert r_proc["isError"] is True
    assert json.loads(r_proc["content"][0]["text"])["respuesta"] is None

    # excepcion en lanzar -> isError true sin propagar
    def _raise_blocked(*a, **kw):
        raise DelegacionBloqueadaError("profundidad excedida")

    monkeypatch.setattr(runner, "lanzar_agente_rol", _raise_blocked)
    r_exc = _llamar_tool("despachar_y_esperar", {"task": "hola", "agent": "programador"})["result"]
    assert r_exc["isError"] is True
    assert "profundidad excedida" in json.loads(r_exc["content"][0]["text"])["motivo_fallo"]


class _PopenEscribe:
    """Hijo simulado: escribe su salida en el handle recibido y termina (sin cline-cli real)."""

    def __init__(self, rc: int = 0, pid: int = 4242):
        self.pid = pid
        self.returncode = None
        self._rc = rc

    def wait(self, timeout=None):
        self.returncode = self._rc
        return self._rc

    def poll(self):
        return self._rc


def _popen_que_escribe(jsonl: bytes, rc: int = 0):
    def popen(cmd, **kwargs):
        handle = kwargs.get("stdout")
        if handle is not None and jsonl:
            handle.write(jsonl)
            handle.flush()
        return _PopenEscribe(rc=rc)

    return popen


def _jsonl_hijo(texto: str, modelo: str = "@preset/ejecutor-cohere-fp8") -> bytes:
    """Salida JSONL de un hijo `cline-cli`: `done` + `run_result` con modelo verificable."""
    done = {"type": "agent_event", "event": {"type": "done", "reason": "completed", "text": texto}}
    run_result = {
        "type": "run_result",
        "finishReason": "completed",
        "text": texto,
        "model": {"id": modelo, "provider": "openrouter"},
        "usage": {"inputTokens": 10, "outputTokens": 5, "totalCost": 0.0},
    }
    return (json.dumps(done) + "\n" + json.dumps(run_result) + "\n").encode("utf-8")


def _aislar_despacho(tmp_path, monkeypatch) -> None:
    """Ledger, logs de delegacion y procedencia en `tmp_path`: nada toca `logs/` real."""
    monkeypatch.setenv("ECOSISTEMA_DELEGATION_LEDGER", str(tmp_path / "ledger.jsonl"))
    monkeypatch.setenv("ECOSISTEMA_DELEGATION_LOGS_DIR", str(tmp_path))
    monkeypatch.delenv("ECOSISTEMA_DELEGATION_DEPTH", raising=False)
    monkeypatch.setattr("src.core.cierre.registrar_procedencia", lambda *a, **k: None)
    monkeypatch.setattr(runner, "registrar_procedencia", lambda *a, **k: None)
    monkeypatch.setattr(runner, "GRACIA_CIERRE_VENTANA", 0.05)


def test_extraer_texto_stdout_entiende_eventos_de_contenido_de_agy():
    """agy no emite `run_result`/`done`: el dictamen llega en `content_*` (`accumulated`)."""
    lineas = [
        {"type": "agent_event", "event": {"type": "content_start", "contentType": "reasoning", "accumulated": "pienso"}},
        {"type": "agent_event", "event": {"type": "content_start", "contentType": "text", "accumulated": "primer trozo", "agentId": "a1"}},
        {"type": "agent_event", "event": {"type": "content_end", "contentType": "text", "accumulated": "dictamen final del hijo", "agentId": "a1"}},
        {"type": "agent_event", "event": {"type": "usage", "outputTokens": 3059}},
    ]
    salida = "\n".join(json.dumps(linea) for linea in lineas)
    assert mcp_despacho._extraer_texto_stdout(salida) == "dictamen final del hijo"


def test_despacho_sincrono_deja_evidencia_en_logs_y_respuesta(tmp_path, monkeypatch):
    """(a) el camino sincrono escribe en `logs/`; (b) el resumen trae respuesta y ruta_cierre."""
    _aislar_despacho(tmp_path, monkeypatch)
    monkeypatch.setattr(runner.subprocess, "Popen", _popen_que_escribe(_jsonl_hijo("dictamen final del hijo")))

    res = _llamar_tool(
        "despachar_y_esperar",
        {
            "task": "revisa el diff",
            "agent": "programador",
            "politica": "openrouter",
            "motivo_override": "excepcion_prueba_unitaria",
        },
    )["result"]
    resumen = json.loads(res["content"][0]["text"])

    tag = resumen["clave"][:12]
    out = tmp_path / f"deleg_{tag}.out.json"
    cierre = tmp_path / f"deleg_{tag}.cierre.json"
    meta = tmp_path / f"deleg_{tag}.meta.json"
    # (a) evidencia auditable en el directorio de logs, con el mismo nombre que --detach
    assert out.is_file(), sorted(p.name for p in tmp_path.iterdir())
    assert cierre.is_file(), sorted(p.name for p in tmp_path.iterdir())
    assert meta.is_file()
    assert "dictamen final del hijo" in out.read_text(encoding="utf-8")
    # (b) el resumen de la tool no pierde ni la respuesta ni la ruta del cierre
    assert resumen["respuesta"] and "dictamen final del hijo" in resumen["respuesta"]
    assert resumen["ruta_cierre"] and Path(resumen["ruta_cierre"]).is_file()


def test_resumen_conserva_respuesta_y_cierre_cuando_no_completa(tmp_path, monkeypatch):
    """Aunque `completado` sea false, si el hijo cerro se devuelven `respuesta` y `ruta_cierre`."""
    _aislar_despacho(tmp_path, monkeypatch)
    monkeypatch.setattr(
        runner.subprocess, "Popen", _popen_que_escribe(_jsonl_hijo("analisis parcial del hijo"), rc=1)
    )

    res = _llamar_tool(
        "despachar_y_esperar",
        {
            "task": "revisa el diff",
            "agent": "programador",
            "politica": "openrouter",
            "motivo_override": "excepcion_prueba_unitaria",
        },
    )["result"]
    resumen = json.loads(res["content"][0]["text"])

    assert resumen["completado"] is False
    assert resumen["respuesta"] and "analisis parcial del hijo" in resumen["respuesta"]
    assert resumen["ruta_cierre"] and Path(resumen["ruta_cierre"]).is_file()


def test_mcp_schema_y_bloqueo_override_openrouter_sin_motivo(tmp_path, monkeypatch):
    _aislar_despacho(tmp_path, monkeypatch)
    monkeypatch.delenv(bolsas_motores.ENV_POLITICA_MOTOR, raising=False)
    monkeypatch.delenv(bolsas_motores.ENV_MOTIVO_OVERRIDE, raising=False)

    tools = mcp_despacho.procesar_mensaje({"jsonrpc": "2.0", "id": 100, "method": "tools/list"})["result"]["tools"]
    por_nombre = {t["name"]: t for t in tools}
    assert "motivo_override" in por_nombre["despachar_y_esperar"]["inputSchema"]["properties"]
    assert "motivo_override" in por_nombre["despachar_async"]["inputSchema"]["properties"]

    # despachar_y_esperar bloquea override a openrouter sin motivo_override
    r_sync_pol = _llamar_tool(
        "despachar_y_esperar",
        {"task": "prueba bloqueo mcp", "agent": "programador", "politica": "openrouter"},
    )["result"]
    assert r_sync_pol["isError"] is True
    sc_sync = r_sync_pol["structuredContent"]
    assert sc_sync["estado"] == "error"
    assert "Override bloqueado" in sc_sync["motivo_fallo"]

    r_sync_bolsa = _llamar_tool(
        "despachar_y_esperar",
        {"task": "prueba bloqueo bolsa", "agent": "programador", "bolsa": "openrouter"},
    )["result"]
    assert r_sync_bolsa["isError"] is True
    assert "Override bloqueado" in r_sync_bolsa["structuredContent"]["motivo_fallo"]

    # despachar_async tambien bloquea antes de lanzar subproceso
    r_async = _llamar_tool(
        "despachar_async",
        {"task": "prueba bloqueo async", "agent": "programador", "politica": "openrouter"},
    )["result"]
    assert r_async["isError"] is True
    assert "Override bloqueado" in r_async["structuredContent"]["motivo_fallo"]

    # _comando_delegacion incluye --motivo-override cuando se indica
    cmd = mcp_despacho._comando_delegacion(
        "programador",
        {
            "task": "hola",
            "timeout_s": 60,
            "bolsa": "openrouter",
            "modelo": None,
            "politica": "openrouter",
            "motivo_override": "excepcion_prueba_mcp",
            "force": False,
        },
    )
    assert "--motivo-override=excepcion_prueba_mcp" in cmd

    # Con motivo_override valido, despachar_y_esperar funciona y expone trazabilidad
    monkeypatch.setattr(runner.subprocess, "Popen", _popen_que_escribe(_jsonl_hijo("ok con excepcion")))
    r_ok = _llamar_tool(
        "despachar_y_esperar",
        {
            "task": "prueba permitida mcp",
            "agent": "programador",
            "politica": "openrouter",
            "motivo_override": "excepcion_prueba_mcp",
        },
    )["result"]
    assert r_ok["isError"] is False
    sc_ok = r_ok["structuredContent"]
    assert sc_ok["completado"] is True
    assert sc_ok["politica"] == "openrouter"
    assert sc_ok["motivo_clasificado"] == "override_excepcion"
    assert sc_ok["motivo_override"] == "excepcion_prueba_mcp"
    assert len(sc_ok["intentos_motor"]) == 1


def test_instalar_cline_nuevo_merge_backup_e_invalido(tmp_path, capsys):
    # 1) Archivo nuevo (crea carpetas)
    destino_nuevo = tmp_path / "sub" / "cline_mcp_settings.json"
    rc1 = mcp_despacho.instalar_en_cline(destino_nuevo)
    assert rc1 == 0
    assert destino_nuevo.is_file()
    capsys.readouterr()
    datos1 = json.loads(destino_nuevo.read_text(encoding="utf-8"))
    assert "ecosistema-despacho" in datos1["mcpServers"]
    assert datos1["mcpServers"]["ecosistema-despacho"]["timeout"] == 1800
    assert datos1["mcpServers"]["ecosistema-despacho"]["autoApprove"] == [
        "estado_bolsas",
        "despachar_y_esperar",
        "despachar_async",
        "estado_despacho",
    ]

    # 2) Merge sobre archivo existente conservando otras claves y otros servidores + backup
    destino_merge = tmp_path / "cline_mcp_settings.json"
    original = {
        "otraClave": {"x": 1},
        "mcpServers": {
            "otro-mcp": {"command": "node", "args": ["srv.js"]},
            "ecosistema-despacho": {"command": "viejo"},
        },
    }
    destino_merge.write_text(json.dumps(original), encoding="utf-8")
    rc2 = mcp_despacho.instalar_en_cline(destino_merge)
    assert rc2 == 0
    out_merge = capsys.readouterr().out
    assert "Backup creado" in out_merge
    backups = list(tmp_path.glob("cline_mcp_settings.json.bak_*"))
    assert len(backups) == 1
    assert json.loads(backups[0].read_text(encoding="utf-8")) == original

    merged = json.loads(destino_merge.read_text(encoding="utf-8"))
    assert merged["otraClave"] == {"x": 1}
    assert merged["mcpServers"]["otro-mcp"] == {"command": "node", "args": ["srv.js"]}
    assert merged["mcpServers"]["ecosistema-despacho"]["args"] == ["-m", "src.core.mcp_despacho"]

    # 3) JSON invalido o mcpServers no objeto -> no modifica archivo y sale != 0
    destino_bad = tmp_path / "bad.json"
    destino_bad.write_text("{no es json", encoding="utf-8")
    assert mcp_despacho.instalar_en_cline(destino_bad) != 0
    assert destino_bad.read_text(encoding="utf-8") == "{no es json"

    destino_bad_servers = tmp_path / "bad_servers.json"
    destino_bad_servers.write_text('{"mcpServers": []}', encoding="utf-8")
    assert mcp_despacho.instalar_en_cline(destino_bad_servers) != 0
    assert destino_bad_servers.read_text(encoding="utf-8") == '{"mcpServers": []}'


def test_imprimir_config_cline(capsys):
    rc = mcp_despacho._main(["--imprimir-config-cline"])
    assert rc == 0
    datos = json.loads(capsys.readouterr().out)
    srv = datos["mcpServers"]["ecosistema-despacho"]
    assert srv["args"] == ["-m", "src.core.mcp_despacho"]
    assert Path(srv["cwd"]) == _ROOT.resolve()
    assert srv["timeout"] == 1800
    assert srv["disabled"] is False
    assert srv["autoApprove"] == [
        "estado_bolsas",
        "despachar_y_esperar",
        "despachar_async",
        "estado_despacho",
    ]


def test_instalar_cline_fusiona_auto_approve_sin_perder_entradas_previas(tmp_path, capsys):
    destino = tmp_path / "cline_mcp_settings.json"
    original = {
        "mcpServers": {
            "ecosistema-despacho": {
                "command": "viejo",
                "autoApprove": ["mi_tool_custom", "estado_bolsas"],
            }
        }
    }
    destino.write_text(json.dumps(original), encoding="utf-8")
    assert mcp_despacho.instalar_en_cline(destino) == 0
    capsys.readouterr()
    datos = json.loads(destino.read_text(encoding="utf-8"))
    auto = datos["mcpServers"]["ecosistema-despacho"]["autoApprove"]
    assert auto == [
        "mi_tool_custom",
        "estado_bolsas",
        "despachar_y_esperar",
        "despachar_async",
        "estado_despacho",
    ]


def test_cerrar_despacho_async_conserva_enrutamiento_y_aviso_fallback(tmp_path):
    carpeta = tmp_path / "d1"
    carpeta.mkdir()
    log_out = carpeta / "stdout.log"
    log_err = carpeta / "stderr.log"
    payload = {
        "agent_id": "arquitecto-ecosistema",
        "completado": True,
        "returncode": 0,
        "stdout": "dictamen final",
    }
    log_out.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    log_err.write_text("", encoding="utf-8")
    decision = {"rol": "arquitecto-ecosistema", "metodo": "fallback", "puntaje": 0.1}
    meta = {
        "dispatch_id": "d1_test_01",
        "pid": 12345,
        "agent": "arquitecto-ecosistema",
        "bolsa": "openrouter",
        "log_stdout": str(log_out),
        "log_stderr": str(log_err),
        "enrutamiento": decision,
        "aviso_fallback": True,
    }
    final = mcp_despacho._cerrar_despacho_async(
        carpeta, meta, rc=0, elapsed_s=1.2, forzar_timeout=False
    )
    assert final["estado"] == "completado"
    assert final["enrutamiento"] == decision
    assert final["aviso_fallback"] is True


def test_e2e_subprocess_stdio(tmp_path):
    mensajes = [
        json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}}),
        json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
        json.dumps({"jsonrpc": "2.0", "id": 2, "method": "ping"}),
        json.dumps({"jsonrpc": "2.0", "id": 3, "method": "tools/list"}),
    ]
    env = {**os.environ, "ECOSISTEMA_LOG_DIR": str(tmp_path), mcp_despacho.ENV_LOCK_MCP: str(tmp_path / "mcp.lock.json")}
    proc = subprocess.run(
        [sys.executable, "-m", "src.core.mcp_despacho"],
        input="\n".join(mensajes) + "\n",
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=str(_ROOT),
        env=env,
        timeout=20,
        check=False,
    )
    assert proc.returncode == 0
    lineas = [ln for ln in proc.stdout.splitlines() if ln.strip()]
    # Solo 3 respuestas (notifications/initialized no produce respuesta)
    assert len(lineas) == 3
    respuestas = [json.loads(ln) for ln in lineas]
    for r in respuestas:
        assert r["jsonrpc"] == "2.0"
    assert [r["id"] for r in respuestas] == [1, 2, 3]
    assert respuestas[0]["result"]["serverInfo"]["name"] == "ecosistema-despacho"
    assert respuestas[1]["result"] == {}
    assert {t["name"] for t in respuestas[2]["result"]["tools"]} == {
        "despachar_y_esperar",
        "estado_bolsas",
        "despachar_async",
        "estado_despacho",
    }


def test_sellos_dispatch_id_y_backup_usan_hora_lima(tmp_path, monkeypatch, capsys):
    from datetime import UTC, datetime

    from src.core.tiempo_lima import ahora_lima

    # 2027-01-01 03:15:30 UTC = 2026-12-31 22:15:30 America/Lima
    fijo_lima = ahora_lima(datetime(2027, 1, 1, 3, 15, 30, tzinfo=UTC))
    monkeypatch.setattr(mcp_despacho, "ahora_lima", lambda: fijo_lima)

    dispatch_id = mcp_despacho._nuevo_dispatch_id()
    assert dispatch_id.startswith("20261231_221530_")

    destino = tmp_path / "cline_mcp_settings.json"
    destino.write_text('{"mcpServers": {}}', encoding="utf-8")
    assert mcp_despacho.instalar_en_cline(destino) == 0
    capsys.readouterr()
    assert (tmp_path / "cline_mcp_settings.json.bak_20261231_221530").is_file()
