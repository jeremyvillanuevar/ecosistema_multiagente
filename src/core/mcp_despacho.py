"""Servidor MCP stdio local para despacho sincrono de roles y consulta de bolsas.

Protocolo JSON-RPC 2.0 (un mensaje JSON por linea en stdin/stdout, UTF-8).
`stdout` queda reservado exclusivamente para respuestas JSON-RPC: cualquier log o impresion
de los modulos internos se redirige a `stderr`, incluyendo los `StreamHandler` de `logging`.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import logging
import os
import shutil
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parents[2]
_NOMBRE_SERVIDOR = "ecosistema-despacho"
_VERSION_SERVIDOR = "1.0.0"
_VERSIONES_PROTOCOLO = ("2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25")
_VERSION_DEFECTO = "2025-06-18"
_TIMEOUT_MIN, _TIMEOUT_MAX, _TIMEOUT_DEFAULT = 1, 3300, 1500
_POLITICAS_VALIDAS = ("cascada", "solo-bolsa", "openrouter")
# Herramientas autoaprobadas en Cline: el despacho por MCP no debe pedir clic (aprobado por
# Jeremy el 27-dic-2026, hora Lima). Fuente unica: `despliegue_ambiente --check` la verifica.
AUTO_APPROVE: tuple[str, ...] = ("estado_bolsas", "despachar_y_esperar")
_MAX_RESPUESTA_CHARS, _MAX_MOTIVO_CHARS = 6000, 500
# Cola del archivo de evidencia que se lee si el resultado no trae `stdout` (el dictamen esta al final).
_MAX_LECTURA_SALIDA = 2_000_000
_MARCA_TRUNCADO = "…[truncado]"

_TOOLS_SCHEMA = [
    {
        "name": "despachar_y_esperar",
        "description": (
            "Despacha una tarea a un rol del Ecosistema y ESPERA su resultado en una sola "
            "llamada (la espera ocurre en Python, sin sondear --monitor); respeta SSOT de "
            "modelos, cascada multi-bolsa agy-gemini -> agy-claude -> openrouter, locks, "
            "idempotencia y topes FinOps. Usar en lugar de "
            "'python -m src.core.delegacion --detach' + --monitor."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "task": {"type": "string", "description": "Tarea o consulta a delegar."},
                "agent": {"type": "string", "description": "ID del rol (opcional; si se omite usa ruteo automatico)."},
                "timeout_s": {"type": "integer", "default": _TIMEOUT_DEFAULT, "minimum": _TIMEOUT_MIN, "maximum": _TIMEOUT_MAX},
                "bolsa": {"type": "string"},
                "modelo": {"type": "string"},
                "politica": {"type": "string", "enum": list(_POLITICAS_VALIDAS)},
                "force": {"type": "boolean", "default": False},
            },
            "required": ["task"],
        },
    },
    {
        "name": "estado_bolsas",
        "description": "Estado en vivo de las bolsas agy-gemini, agy-claude y openrouter, cuotas con hora de Lima y circuit breaker (solo lectura, US$0).",
        "inputSchema": {"type": "object", "properties": {}},
    },
]


def _configurar_stream_utf8(stream: Any, *, errors: str = "replace") -> None:
    reconfigure = getattr(stream, "reconfigure", None)
    if reconfigure is not None:
        with contextlib.suppress(ValueError, OSError):
            reconfigure(encoding="utf-8", errors=errors)


def _fileno_seguro(stream: Any) -> int | None:
    fn = getattr(stream, "fileno", None)
    if fn is None:
        return None
    with contextlib.suppress(OSError, ValueError):
        return int(fn())
    return None


def _es_stream_stdout(stream: Any, stdout_real: Any) -> bool:
    if stream is None:
        return False
    if stdout_real is not None and stream is stdout_real:
        return True
    if stdout_real is None and stream in (sys.stdout, sys.__stdout__):
        return True
    return (stdout_real is None or _fileno_seguro(stdout_real) == 1) and _fileno_seguro(stream) == 1


def _redirigir_stream_handlers(stdout_real: Any, stderr_dest: Any) -> list[tuple[logging.StreamHandler[Any], Any]]:
    """Reasigna `.stream` a `stderr_dest` en todo StreamHandler que apunte al stdout real."""
    loggers = [logging.getLogger()] + [
        obj for obj in logging.Logger.manager.loggerDict.values() if isinstance(obj, logging.Logger)
    ]
    modificados: list[tuple[logging.StreamHandler[Any], Any]] = []
    vistos: set[int] = set()
    for lg in loggers:
        for handler in lg.handlers:
            if id(handler) in vistos:
                continue
            vistos.add(id(handler))
            if not isinstance(handler, logging.FileHandler) and isinstance(handler, logging.StreamHandler) and _es_stream_stdout(handler.stream, stdout_real):
                modificados.append((handler, handler.stream))
                handler.setStream(stderr_dest)
    return modificados


def _restaurar_stream_handlers(modificados: list[tuple[logging.StreamHandler[Any], Any]]) -> None:
    for handler, previo in modificados:
        if not getattr(previo, "closed", False):
            with contextlib.suppress(OSError, ValueError):
                handler.setStream(previo)


def _escribir_respuesta(stdout_real: Any, payload: dict[str, Any]) -> None:
    linea = json.dumps(payload, ensure_ascii=False) + "\n"
    buffer = getattr(stdout_real, "buffer", None)
    if buffer is not None:
        buffer.write(linea.encode("utf-8"))
        buffer.flush()
    else:
        stdout_real.write(linea)
        stdout_real.flush()


def _error_rpc(req_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}


def _resultado_tool(resumen: dict[str, Any], *, is_error: bool) -> dict[str, Any]:
    return {
        "content": [{"type": "text", "text": json.dumps(resumen, ensure_ascii=False)}],
        "structuredContent": resumen,
        "isError": is_error,
    }


def _validar_args_despachar(args: dict[str, Any]) -> tuple[dict[str, Any] | None, str | None]:
    task = args.get("task")
    if not isinstance(task, str) or not task.strip():
        return None, "Argumento invalido: 'task' debe ser un string no vacio."
    limpios: dict[str, Any] = {"task": task}
    for campo in ("agent", "bolsa", "modelo"):
        val = args.get(campo)
        if val is not None and (not isinstance(val, str) or not val.strip()):
            return None, f"Argumento invalido: '{campo}' debe ser un string no vacio si se indica."
        limpios[campo] = val.strip() if isinstance(val, str) else None
    timeout_s = args.get("timeout_s", _TIMEOUT_DEFAULT)
    if isinstance(timeout_s, bool) or not isinstance(timeout_s, int) or not (_TIMEOUT_MIN <= timeout_s <= _TIMEOUT_MAX):
        return None, f"Argumento invalido: 'timeout_s' debe ser entero entre {_TIMEOUT_MIN} y {_TIMEOUT_MAX}."
    politica, force = args.get("politica"), args.get("force", False)
    if politica is not None and politica not in _POLITICAS_VALIDAS:
        return None, f"Argumento invalido: 'politica' debe ser una de {_POLITICAS_VALIDAS}."
    if not isinstance(force, bool):
        return None, "Argumento invalido: 'force' debe ser booleano."
    limpios.update({"timeout_s": timeout_s, "politica": politica, "force": force})
    return limpios, None


def _extraer_texto_stdout(stdout_str: str) -> str | None:
    """Extrae el texto final desde salida JSONL (`run_result.text` ultimo o `done.text`).

    Cubre ademas la salida de `agy`, que NO emite `run_result` ni `done`: emite eventos
    `content_start|content_update|content_end` con el texto acumulado por contenido
    (`accumulated`). Sin esto el resumen MCP devolvia `respuesta: null` en los despachos por
    `agy` (incidente db1dd563afde, 27-dic-2026) y se perdia el dictamen del hijo.
    """
    ultimo_rr = ultimo_done = unico_obj = None
    acumulados: dict[str, str] = {}
    sueltas: list[str] = []
    for linea in (stdout_str or "").splitlines():
        limpia = linea.strip()
        if not limpia:
            continue
        try:
            obj = json.loads(limpia)
        except json.JSONDecodeError:
            sueltas.append(limpia)  # salida de texto plano (herramientas que no dan JSONL)
            continue
        if not isinstance(obj, dict):
            sueltas.append(limpia)
            continue
        unico_obj = obj
        if obj.get("type") == "run_result":
            ultimo_rr = obj
        ev = obj.get("event")
        if isinstance(ev, dict):
            if ev.get("type") == "done":
                ultimo_done = ev
            elif ev.get("contentType") == "text" and isinstance(ev.get("accumulated"), str):
                acumulados[str(ev.get("agentId") or "")] = ev["accumulated"]
    texto = ultimo_rr.get("text") if isinstance(ultimo_rr, dict) else None
    if not texto and isinstance(ultimo_done, dict):
        texto = ultimo_done.get("text")
    if not texto and acumulados:
        texto = "\n\n".join(v for v in acumulados.values() if v.strip())
    if not texto and isinstance(unico_obj, dict) and isinstance(unico_obj.get("response"), str):
        texto = unico_obj.get("response")
    if not texto and sueltas:
        texto = "\n".join(sueltas)
    return str(texto).strip() if texto and str(texto).strip() else None


def _texto_de_salida(resultado: dict[str, Any]) -> str:
    """`stdout` del resultado o, si viene vacio, el archivo de evidencia (`salida`).

    El camino sincrono deja la evidencia en `logs/deleg_<tag>.out.json`; leerla aqui es la red
    de seguridad para no perder la respuesta del hijo cuando el dictamen llega por esa via.
    """
    texto = str(resultado.get("stdout") or "")
    if texto.strip():
        return texto
    salida = resultado.get("salida")
    if not salida:
        return ""
    try:
        return Path(salida).read_text(encoding="utf-8", errors="replace")[-_MAX_LECTURA_SALIDA:]
    except OSError:
        return ""


def _cierre_de_evidencia(resultado: dict[str, Any]) -> dict[str, Any]:
    """`cierre` del resultado o, si no vino, el `deleg_<tag>.cierre.json` ya escrito."""
    cierre = resultado.get("cierre")
    if isinstance(cierre, dict) and cierre:
        return cierre
    salida = resultado.get("salida")
    if not salida:
        return {}
    from src.core.eventos import _ruta_hermana

    ruta = _ruta_hermana(salida, "cierre")
    if ruta is None or not ruta.is_file():
        return {}
    try:
        datos = json.loads(ruta.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return datos if isinstance(datos, dict) else {}


def _formatear_respuesta(estado: str, cierre: dict[str, Any], stdout_str: str, redactar_fn: Any) -> str | None:
    if estado == "procedencia_rechazada":
        return None
    crudo = cierre.get("response")
    texto = crudo.strip() if isinstance(crudo, str) and crudo.strip() else _extraer_texto_stdout(stdout_str)
    if not texto:
        return None
    limpio = redactar_fn(texto)
    if len(limpio) > _MAX_RESPUESTA_CHARS:
        limpio = redactar_fn(limpio[: max(0, _MAX_RESPUESTA_CHARS - len(_MARCA_TRUNCADO))] + _MARCA_TRUNCADO)
    return limpio


def _resolver_ruta_cierre(resultado: dict[str, Any]) -> str | None:
    salida = resultado.get("salida")
    if not salida:
        return None
    from src.core.eventos import _ruta_hermana

    ruta = _ruta_hermana(salida, "cierre")
    return str(ruta) if ruta is not None and ruta.is_file() else None


def _armar_resumen_despacho(
    resultado: dict[str, Any], agent: str, duracion_s: float,
    decision_dict: dict[str, Any] | None, aviso_fallback: bool, redactar_fn: Any,
) -> dict[str, Any]:
    cierre = _cierre_de_evidencia(resultado)
    bloqueado = any(bool(resultado.get(k)) for k in ("omitido", "bloqueado_por_presupuesto", "bloqueado_por_concurrencia"))
    estado = str(resultado.get("estado") or cierre.get("estado") or ("completado" if bool(resultado.get("completado")) and not bloqueado else "fallido"))
    completado = bool(resultado.get("completado", False)) and not bloqueado and estado != "procedencia_rechazada"
    motor = resultado.get("motor") or cierre.get("motor")
    costo_or = next((v for v in (resultado.get("costo_openrouter_usd"), cierre.get("costo_openrouter_usd"), 0.0 if motor == "agy" else None, resultado.get("costo_usd"), cierre.get("totalCost")) if v is not None), None)
    motivo_fallo: str | None = None
    if not completado:
        stderr_limpio = redactar_fn(str(resultado.get("stderr") or "").strip())
        crudo = cierre.get("motivo_fallo") or resultado.get("motivo") or cierre.get("error") or (stderr_limpio[:_MAX_MOTIVO_CHARS] if stderr_limpio else None) or estado
        motivo_fallo = redactar_fn(str(crudo))[:_MAX_MOTIVO_CHARS]

    resumen: dict[str, Any] = {
        "completado": completado, "estado": estado,
        "agent_id": resultado.get("agent_id") or cierre.get("agent_id") or agent,
        "motor": motor, "bolsa_id": resultado.get("bolsa_id") or cierre.get("bolsa_id"),
        "model": resultado.get("model") or cierre.get("model"),
        "costo_openrouter_usd": costo_or, "duracion_s": duracion_s,
        "respuesta": _formatear_respuesta(estado, cierre, _texto_de_salida(resultado), redactar_fn),
        "ruta_cierre": _resolver_ruta_cierre(resultado),
        "fallback_desde": resultado.get("fallback_desde") or cierre.get("fallback_desde"),
        "motivo_fallo": motivo_fallo,
    }
    clave = resultado.get("clave") if resultado.get("clave") is not None else cierre.get("clave")
    if clave is not None:
        resumen["clave"] = clave
    if resultado.get("returncode") is not None:
        resumen["returncode"] = resultado["returncode"]
    for campo in ("omitido", "bloqueado_por_presupuesto", "bloqueado_por_concurrencia"):
        if campo in resultado:
            resumen[campo] = resultado[campo]
    if decision_dict is not None:
        resumen["enrutamiento"] = decision_dict
        if aviso_fallback:
            resumen["aviso_fallback"] = True
    return resumen


def _ejecutar_despachar_y_esperar(args: dict[str, Any]) -> dict[str, Any]:
    from src.core.qa_verificador import redactar_linea

    params, err = _validar_args_despachar(args)
    if err is not None:
        return _resultado_tool({"completado": False, "estado": "error", "motivo_fallo": err}, is_error=True)
    assert params is not None

    inicio, agent = time.monotonic(), params["agent"]
    decision_dict: dict[str, Any] | None = None
    aviso_fallback = False
    try:
        from src.core.runner import lanzar_agente_rol

        if agent is None:
            from src.core.enrutador import METODO_FALLBACK, enrutar

            decision = enrutar(params["task"])
            agent, decision_dict, aviso_fallback = decision.rol, decision.a_dict(), (decision.metodo == METODO_FALLBACK)
            # Empate sin margen (26-dic-2026): la misma pausa que en `delegacion --auto`, para
            # que la via preferida (MCP) no sea un atajo que evite la validacion del usuario.
            if decision.requiere_validacion_usuario:
                from src.core.validacion_ruteo import SIGUIENTE_PASO_MCP, payload_pausa

                return _resultado_tool(
                    {"completado": False, "estado": "requiere_validacion_usuario"}
                    | payload_pausa(decision, siguiente_paso=SIGUIENTE_PASO_MCP),
                    is_error=False,
                )
        resultado = lanzar_agente_rol(
            agent, params["task"], timeout=params["timeout_s"], json_output=True, detach=False,
            forzar=params["force"], bolsa=params["bolsa"], modelo=params["modelo"], politica=params["politica"],
        )
    except Exception as exc:  # noqa: BLE001
        res_err: dict[str, Any] = {
            "completado": False, "estado": "error", "agent_id": agent,
            "duracion_s": round(time.monotonic() - inicio, 1),
            "motivo_fallo": redactar_linea(str(exc)) or type(exc).__name__,
        }
        if decision_dict is not None:
            res_err["enrutamiento"] = decision_dict
            if aviso_fallback:
                res_err["aviso_fallback"] = True
        return _resultado_tool(res_err, is_error=True)

    resumen = _armar_resumen_despacho(
        resultado, agent, round(time.monotonic() - inicio, 1), decision_dict, aviso_fallback, redactar_linea
    )
    return _resultado_tool(resumen, is_error=not resumen["completado"])


def _ejecutar_estado_bolsas() -> dict[str, Any]:
    try:
        from src.core.bolsas_motores import obtener_estado_sistema
        return _resultado_tool(obtener_estado_sistema(), is_error=False)
    except Exception as exc:  # noqa: BLE001
        return _resultado_tool({"error": str(exc)}, is_error=True)


def procesar_mensaje(msg: Any, *, stdout_real: Any = None, stderr: Any = None) -> dict[str, Any] | None:
    """Procesa un objeto JSON-RPC 2.0; devuelve dict de respuesta o None si es notificacion."""
    if isinstance(msg, list):
        return _error_rpc(None, -32600, "Invalid Request: MCP no usa batches.")
    if not isinstance(msg, dict):
        return _error_rpc(None, -32600, "Invalid Request.")
    if "id" not in msg:
        return None
    req_id, method = msg.get("id"), msg.get("method")
    if not isinstance(method, str):
        return _error_rpc(req_id, -32600, "Invalid Request: 'method' invalido.")
    if method == "initialize":
        params = msg.get("params") if isinstance(msg.get("params"), dict) else {}
        ver = params.get("protocolVersion") if params.get("protocolVersion") in _VERSIONES_PROTOCOLO else _VERSION_DEFECTO
        return {"jsonrpc": "2.0", "id": req_id, "result": {"protocolVersion": ver, "capabilities": {"tools": {"listChanged": False}}, "serverInfo": {"name": _NOMBRE_SERVIDOR, "version": _VERSION_SERVIDOR}}}
    if method == "ping":
        return {"jsonrpc": "2.0", "id": req_id, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": _TOOLS_SCHEMA}}
    if method != "tools/call":
        return _error_rpc(req_id, -32601, f"Method not found: {method}")

    params = msg.get("params")
    if not isinstance(params, dict) or not isinstance(params.get("name"), str):
        return _error_rpc(req_id, -32602, "Invalid params: se requiere 'name'.")
    nombre = params["name"]
    if nombre not in ("despachar_y_esperar", "estado_bolsas"):
        return _error_rpc(req_id, -32602, f"Tool desconocida: {nombre}")
    args = {} if params.get("arguments") is None else params["arguments"]
    if not isinstance(args, dict):
        return {"jsonrpc": "2.0", "id": req_id, "result": _resultado_tool({"error": "Argumento invalido: 'arguments' debe ser objeto."}, is_error=True)}

    err_dest = sys.stderr if stderr is None else stderr
    modificados = _redirigir_stream_handlers(stdout_real, err_dest)
    try:
        with contextlib.redirect_stdout(err_dest), contextlib.redirect_stderr(err_dest):
            res = _ejecutar_despachar_y_esperar(args) if nombre == "despachar_y_esperar" else _ejecutar_estado_bolsas()
    finally:
        if stdout_real is None:
            _restaurar_stream_handlers(modificados)
    return {"jsonrpc": "2.0", "id": req_id, "result": res}


def ejecutar_servidor(stdin: Any = None, stdout_real: Any = None, stderr: Any = None) -> int:
    """Bucle principal MCP sobre stdio (JSON-RPC 2.0 por linea, EOF -> exit 0)."""
    in_stream = sys.stdin if stdin is None else stdin
    out_stream = sys.stdout if stdout_real is None else stdout_real
    err_stream = sys.stderr if stderr is None else stderr
    for s, e in ((in_stream, "replace"), (out_stream, "backslashreplace"), (err_stream, "backslashreplace")):
        _configurar_stream_utf8(s, errors=e)

    stdout_previo, sys.stdout = sys.stdout, err_stream
    modificados = _redirigir_stream_handlers(out_stream, err_stream)
    try:
        for linea in in_stream:
            if not linea.strip():
                continue
            try:
                msg = json.loads(linea)
            except json.JSONDecodeError as exc:
                _escribir_respuesta(out_stream, _error_rpc(None, -32700, f"Parse error: {exc}"))
                continue
            resp = procesar_mensaje(msg, stdout_real=out_stream, stderr=err_stream)
            if resp is not None:
                _escribir_respuesta(out_stream, resp)
    finally:
        sys.stdout = stdout_previo
        _restaurar_stream_handlers(modificados)
    return 0


def construir_entrada_cline() -> dict[str, Any]:
    """Genera el bloque `mcpServers` apuntando al `.venv` del repo."""
    venv_py = _ROOT / ".venv" / "Scripts" / "python.exe"
    comando = str(venv_py.resolve()) if venv_py.is_file() else str(Path(sys.executable).resolve())
    return {
        "mcpServers": {
            _NOMBRE_SERVIDOR: {
                "command": comando, "args": ["-m", "src.core.mcp_despacho"], "cwd": str(_ROOT.resolve()),
                "timeout": 1800, "disabled": False, "autoApprove": list(AUTO_APPROVE),
            }
        }
    }


def instalar_en_cline(ruta_config: Path | None = None) -> int:
    """Instala/actualiza `ecosistema-despacho` en `cline_mcp_settings.json` con backup y escritura atomica."""
    destino = Path(ruta_config) if ruta_config is not None else Path.home() / ".cline" / "data" / "settings" / "cline_mcp_settings.json"
    entrada = construir_entrada_cline()["mcpServers"][_NOMBRE_SERVIDOR]
    datos: dict[str, Any] = {}
    ruta_backup: Path | None = None
    if destino.exists():
        try:
            crudo = json.loads(destino.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            print(f"ERROR: no se pudo leer JSON valido en {destino}: {exc}", file=sys.stderr)
            return 2
        if not isinstance(crudo, dict) or ("mcpServers" in crudo and not isinstance(crudo["mcpServers"], dict)):
            print(f"ERROR: {destino} debe ser objeto JSON y 'mcpServers' un objeto.", file=sys.stderr)
            return 2
        datos = dict(crudo)
        ruta_backup = destino.with_name(f"{destino.name}.bak_{datetime.now().strftime('%Y%m%d_%H%M%S')}")
        shutil.copy2(destino, ruta_backup)

    datos["mcpServers"] = {**dict(datos.get("mcpServers") or {}), _NOMBRE_SERVIDOR: entrada}
    destino.parent.mkdir(parents=True, exist_ok=True)
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=destino.parent, prefix=".tmp_mcp_", suffix=".json", delete=False) as tf:
            tf.write(json.dumps(datos, ensure_ascii=False, indent=2) + "\n")
            tmp_path = Path(tf.name)
        os.replace(tmp_path, destino)
    finally:
        if tmp_path is not None and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)

    print(f"OK: servidor '{_NOMBRE_SERVIDOR}' configurado en {destino}")
    if ruta_backup is not None:
        print(f"Backup creado en: {ruta_backup}")
    return 0


def _main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Servidor MCP stdio de despacho asincrono/sincrono.")
    grupo = parser.add_mutually_exclusive_group()
    grupo.add_argument("--imprimir-config-cline", action="store_true", help="Imprime config JSON para Cline.")
    grupo.add_argument("--instalar-cline", action="store_true", help="Instala entrada en cline_mcp_settings.json.")
    parser.add_argument("--ruta-config", default=None, help="Ruta alternativa para --instalar-cline.")
    args = parser.parse_args(argv)
    if args.imprimir_config_cline:
        _configurar_stream_utf8(sys.stdout, errors="backslashreplace")
        print(json.dumps(construir_entrada_cline(), ensure_ascii=False, indent=2))
        return 0
    if args.instalar_cline:
        return instalar_en_cline(Path(args.ruta_config) if args.ruta_config else None)
    if args.ruta_config:
        parser.error("--ruta-config requiere --instalar-cline")
    return ejecutar_servidor()


if __name__ == "__main__":
    sys.exit(_main())
