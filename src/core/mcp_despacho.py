"""Servidor MCP stdio local para despacho sincrono de roles y consulta de bolsas.

Protocolo JSON-RPC 2.0 (un mensaje JSON por linea en stdin/stdout, UTF-8).
`stdout` queda reservado exclusivamente para respuestas JSON-RPC: cualquier log o impresion
de los modulos internos se redirige a `stderr`, incluyendo los `StreamHandler` de `logging`.
"""

from __future__ import annotations

import argparse
import atexit
import contextlib
import json
import logging
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Self

from src.core.tiempo_lima import ahora_lima

_ROOT = Path(__file__).resolve().parents[2]
_NOMBRE_SERVIDOR = "ecosistema-despacho"
_VERSION_SERVIDOR = "1.0.0"
_VERSIONES_PROTOCOLO = ("2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25")
_VERSION_DEFECTO = "2025-06-18"
_TIMEOUT_MIN, _TIMEOUT_MAX, _TIMEOUT_DEFAULT = 1, 3300, 1500
_POLITICAS_VALIDAS = ("cascada", "solo-bolsa", "openrouter")
# Herramientas autoaprobadas en Cline: fuente unica de verdad (las 4 tools de despacho).
AUTO_APPROVE: tuple[str, ...] = (
    "estado_bolsas",
    "despachar_y_esperar",
    "despachar_async",
    "estado_despacho",
)
_MAX_RESPUESTA_CHARS, _MAX_MOTIVO_CHARS = 6000, 500
# Cola del archivo de evidencia que se lee si el resultado no trae `stdout` (el dictamen esta al final).
_MAX_LECTURA_SALIDA = 2_000_000
_MARCA_TRUNCADO = "…[truncado]"

# --- Despacho asincrono (despachar_async + estado_despacho) y candado de instancia unica ---
ENV_DIR_DESPACHOS_ASYNC = "ECOSISTEMA_MCP_DESPACHOS_ASYNC_DIR"
ENV_LOCK_MCP = "ECOSISTEMA_MCP_LOCK"
_DIR_ASYNC_DEFAULT = _ROOT / "logs" / "despachos_async"
_LOCK_DEFAULT = _ROOT / "logs" / "mcp_despacho.lock.json"
# Margen sobre `timeout_s` antes de matar el arbol: `delegacion` aplica el MISMO timeout al hijo y
# necesita unos segundos para cerrar (cierre, ledger, lock); matarlo justo en `timeout_s` perderia
# esa evidencia.
_MARGEN_TIMEOUT_ASYNC_S = 30
_RE_DISPATCH_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{5,63}$")
_MAX_TASK_ARGV = 24_000  # la linea de comandos de Windows admite 32767 caracteres
_MAX_LECTURA_LOG_ASYNC = 20_000_000
_ESTADOS_FINALES_ASYNC = ("completado", "fallido", "timeout")
CODIGO_INSTANCIA_DUPLICADA = "MCP-INSTANCIAS-MULTIPLES"
RC_INSTANCIA_DUPLICADA = 3
# Popen lanzados por ESTE proceso: `poll()` da el rc real sin depender del pid.
_PROCESOS_ASYNC: dict[str, subprocess.Popen] = {}

_SCHEMA_ARGS_DESPACHO: dict[str, Any] = {
    "type": "object",
    "properties": {
        "task": {"type": "string", "description": "Tarea o consulta a delegar."},
        "agent": {"type": "string", "description": "ID del rol (opcional; si se omite usa ruteo automatico)."},
        "timeout_s": {"type": "integer", "default": _TIMEOUT_DEFAULT, "minimum": _TIMEOUT_MIN, "maximum": _TIMEOUT_MAX},
        "bolsa": {"type": "string"},
        "modelo": {"type": "string"},
        "politica": {"type": "string", "enum": list(_POLITICAS_VALIDAS)},
        "motivo_override": {
            "type": "string",
            "description": "Motivo aprobado (>= 5 caracteres) requerido para overrides que arrancan en Cline/OpenRouter.",
        },
        "force": {"type": "boolean", "default": False},
    },
    "required": ["task"],
}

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
                "motivo_override": {
                    "type": "string",
                    "description": "Motivo aprobado (>= 5 caracteres) requerido para overrides que arrancan en Cline/OpenRouter.",
                },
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
    {
        "name": "despachar_async",
        "description": (
            "Lanza 'python -m src.core.delegacion' en SEGUNDO PLANO y vuelve AL INSTANTE con "
            "dispatch_id (mismos argumentos que despachar_y_esperar). Preferir para despachos "
            "largos; consultar el avance con estado_despacho (sin Start-Sleep)."
        ),
        "inputSchema": _SCHEMA_ARGS_DESPACHO,
    },
    {
        "name": "estado_despacho",
        "description": (
            "Estado de un despacho_async: en_curso | completado | fallido | timeout | desconocido. "
            "Al terminar devuelve respuesta, returncode, elapsed_s, log_path y traza_validacion."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {"dispatch_id": {"type": "string", "description": "ID devuelto por despachar_async."}},
            "required": ["dispatch_id"],
        },
    },
]
_TOOLS_VALIDAS = tuple(t["name"] for t in _TOOLS_SCHEMA)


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
    for campo in ("agent", "bolsa", "modelo", "motivo_override"):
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
    for campo in ("politica", "motivo_clasificado", "motivo_override", "intentos_motor"):
        val = resultado.get(campo) if resultado.get(campo) is not None else cierre.get(campo)
        if val is not None:
            resumen[campo] = val
    # Compuerta de validacion por nivel de la cascada (bolsas_motores.validar_resultado_bolsa).
    for campo in ("traza_validacion_cascada", "error_cascada"):
        if resultado.get(campo):
            resumen[campo] = resultado[campo]
    if not completado and isinstance(resultado.get("error_cascada"), dict) and resultado["error_cascada"].get("motivo"):
        resumen["motivo_fallo"] = redactar_fn(str(resultado["error_cascada"]["motivo"]))[:_MAX_MOTIVO_CHARS]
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
            forzar=params["force"], bolsa=params["bolsa"], modelo=params["modelo"],
            politica=params["politica"], motivo_override=params["motivo_override"],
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


# --- Utilidades de procesos (Windows y POSIX, sin dependencias: se usan tambien al arrancar) ---


def _pid_vivo(pid: Any) -> bool:
    """True si el pid existe y sigue activo (Win32: OpenProcess + GetExitCodeProcess; POSIX: kill 0)."""
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        try:
            codigo = wintypes.DWORD()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(codigo)):
                return False
            return codigo.value == 259  # STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def _creacion_proceso(pid: Any) -> float | None:
    """Epoch de creacion del proceso (Windows: GetProcessTimes; Linux: /proc). None si no se sabe.

    Distingue un pid REUTILIZADO por el sistema del proceso original: sin esto, un lock o un
    despacho obsoleto podria tomarse por vivo (o peor, matarse un proceso ajeno al vencer).
    """
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return None
    if pid <= 0:
        return None
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        handle = kernel32.OpenProcess(0x1000, False, pid)
        if not handle:
            return None
        try:
            tiempos = [wintypes.FILETIME() for _ in range(4)]
            if not kernel32.GetProcessTimes(handle, *(ctypes.byref(t) for t in tiempos)):
                return None
            ticks = (tiempos[0].dwHighDateTime << 32) | tiempos[0].dwLowDateTime
            return ticks / 10_000_000 - 11_644_473_600  # FILETIME (1601) -> epoch Unix
        finally:
            kernel32.CloseHandle(handle)
    try:
        campos = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8").rsplit(")", 1)[1].split()
        btime = next(
            int(linea.split()[1])
            for linea in Path("/proc/stat").read_text(encoding="utf-8").splitlines()
            if linea.startswith("btime")
        )
        return btime + int(campos[19]) / os.sysconf("SC_CLK_TCK")
    except (OSError, ValueError, IndexError, StopIteration, AttributeError):
        return None


def _proceso_coincide(pid: Any, creado_epoch: Any) -> bool:
    """El pid esta vivo Y es el mismo proceso (misma hora de creacion, tolerancia 2 s)."""
    if not _pid_vivo(pid):
        return False
    if not isinstance(creado_epoch, (int, float)) or isinstance(creado_epoch, bool):
        return True
    actual = _creacion_proceso(pid)
    return actual is None or abs(actual - float(creado_epoch)) <= 2.0


def _escribir_json_atomico(destino: Path, datos: dict[str, Any]) -> None:
    """Escritura atomica (temporal + `os.replace`), con reintentos breves por lectores en Windows."""
    destino.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".tmp_", suffix=".json", dir=destino.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(datos, ensure_ascii=False, indent=2) + "\n")
        for intento in range(5):
            try:
                os.replace(tmp, destino)
                break
            except PermissionError:
                if intento == 4:
                    raise
                time.sleep(0.05)
    finally:
        with contextlib.suppress(OSError):
            if os.path.exists(tmp):
                os.unlink(tmp)


# --- Candado de instancia unica del servidor MCP (MCP-INSTANCIAS-MULTIPLES) ---


class InstanciaDuplicadaError(RuntimeError):
    """Ya hay otra instancia viva del servidor MCP con el lock tomado."""

    def __init__(self, mensaje: str, info: dict[str, Any] | None = None) -> None:
        super().__init__(mensaje)
        self.info = dict(info or {})


def ruta_lock_mcp(ruta: Path | str | None = None) -> Path:
    """Ruta del lockfile: parametro > `ECOSISTEMA_MCP_LOCK` > `logs/mcp_despacho.lock.json`."""
    if ruta is not None:
        return Path(ruta)
    return Path(os.environ.get(ENV_LOCK_MCP) or _LOCK_DEFAULT)


class CandadoInstanciaMCP:
    """Lockfile por PID con limpieza de PIDs obsoletos y liberacion al salir (atexit / `with`).

    La creacion es atomica (`O_CREAT | O_EXCL`): dos servidores que arrancan a la vez no pueden
    tomar ambos el lock. Un lock cuyo pid murio (o fue reutilizado por otro proceso, detectado por
    la hora de creacion) se considera obsoleto y se reemplaza.
    """

    _GRACIA_LOCK_ILEGIBLE_S = 5.0

    def __init__(self, ruta: Path | str | None = None, *, pid: int | None = None) -> None:
        self.ruta = ruta_lock_mcp(ruta)
        self.pid = os.getpid() if pid is None else int(pid)
        self.adquirido = False
        self._atexit_registrado = False

    def _leer(self) -> dict[str, Any] | None:
        try:
            datos = json.loads(self.ruta.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, UnicodeDecodeError):
            return None
        return datos if isinstance(datos, dict) else None

    def _titular_vivo(self, info: dict[str, Any]) -> bool:
        otro = info.get("pid")
        if isinstance(otro, bool) or not isinstance(otro, int) or otro == self.pid:
            return False
        return _proceso_coincide(otro, info.get("creado_epoch"))

    def adquirir(self) -> dict[str, Any]:
        """Toma el lock o lanza `InstanciaDuplicadaError` si otra instancia viva lo tiene."""
        self.ruta.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "pid": self.pid,
            "creado_epoch": _creacion_proceso(self.pid),
            "started_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "servidor": _NOMBRE_SERVIDOR,
            "version": _VERSION_SERVIDOR,
        }
        for _ in range(3):
            try:
                fd = os.open(str(self.ruta), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except FileExistsError:
                info = self._leer()
                if info is None:
                    # Ilegible: puede ser otra instancia escribiendolo en este instante.
                    with contextlib.suppress(OSError):
                        if time.time() - self.ruta.stat().st_mtime < self._GRACIA_LOCK_ILEGIBLE_S:
                            raise InstanciaDuplicadaError(
                                f"Lock {self.ruta} ilegible y reciente: otra instancia arrancando.", {}
                            ) from None
                elif self._titular_vivo(info):
                    raise InstanciaDuplicadaError(
                        f"Otra instancia de '{_NOMBRE_SERVIDOR}' esta viva (pid={info.get('pid')}) "
                        f"con el lock {self.ruta}.",
                        info,
                    )
                # Obsoleto (pid muerto/reutilizado, propio o ilegible antiguo): limpiar y reintentar.
                with contextlib.suppress(FileNotFoundError):
                    self.ruta.unlink()
                continue
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
            self.adquirido = True
            if not self._atexit_registrado:
                atexit.register(self.liberar)
                self._atexit_registrado = True
            return payload
        raise InstanciaDuplicadaError(f"No se pudo adquirir el lock {self.ruta} tras reintentos.", {})

    def liberar(self) -> None:
        """Borra el lock solo si sigue siendo de este pid (nunca el de otra instancia)."""
        if not self.adquirido:
            return
        info = self._leer()
        if info is not None and info.get("pid") == self.pid:
            with contextlib.suppress(OSError):
                self.ruta.unlink()
        self.adquirido = False

    def __enter__(self) -> Self:
        self.adquirir()
        return self

    def __exit__(self, *exc: object) -> None:
        self.liberar()


# --- despachar_async / estado_despacho ---


def _dir_despachos_async() -> Path:
    return Path(os.environ.get(ENV_DIR_DESPACHOS_ASYNC) or _DIR_ASYNC_DEFAULT)


def _nuevo_dispatch_id() -> str:
    return f"{ahora_lima().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:8]}"


def _comando_delegacion(agent: str, params: dict[str, Any]) -> list[str]:
    """`python -m src.core.delegacion` SINCRONO (el proceso vive lo que dura el despacho).

    Forma `--opcion=valor`: una tarea que empiece por `-` no se confunde con una opcion.
    """
    cmd = [
        sys.executable, "-m", "src.core.delegacion",
        f"--agent={agent}", f"--task={params['task']}", f"--timeout={int(params['timeout_s'])}",
    ]
    for opcion, campo in (
        ("--bolsa", "bolsa"),
        ("--modelo", "modelo"),
        ("--politica", "politica"),
        ("--motivo-override", "motivo_override"),
    ):
        if params.get(campo):
            cmd.append(f"{opcion}={params[campo]}")
    if params.get("force"):
        cmd.append("--force")
    return cmd


def _kwargs_segundo_plano() -> dict[str, Any]:
    """Hijo desacoplado de la consola/senales del servidor (sobrevive a un reinicio del MCP)."""
    if os.name == "nt":
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        return {"creationflags": flags}
    return {"start_new_session": True}


def _resolver_agente_async(params: dict[str, Any]) -> tuple[str | None, dict[str, Any] | None, bool, dict[str, Any] | None]:
    """`(agent, enrutamiento, aviso_fallback, pausa)`; misma regla de empate que el camino sincrono."""
    agent = params["agent"]
    if agent is not None:
        return agent, None, False, None
    from src.core.enrutador import METODO_FALLBACK, enrutar

    decision = enrutar(params["task"])
    if decision.requiere_validacion_usuario:
        from src.core.validacion_ruteo import SIGUIENTE_PASO_MCP, payload_pausa

        pausa = {"completado": False, "estado": "requiere_validacion_usuario"} | payload_pausa(
            decision, siguiente_paso=SIGUIENTE_PASO_MCP
        )
        return None, decision.a_dict(), False, pausa
    return decision.rol, decision.a_dict(), decision.metodo == METODO_FALLBACK, None


def _ejecutar_despachar_async(args: dict[str, Any]) -> dict[str, Any]:
    """Lanza el despacho en segundo plano y vuelve de inmediato con `dispatch_id`."""
    from src.core.qa_verificador import redactar_linea

    params, err = _validar_args_despachar(args)
    if err is None and params is not None and len(params["task"]) > _MAX_TASK_ARGV:
        err = f"Argumento invalido: 'task' supera {_MAX_TASK_ARGV} caracteres (usa delegacion --task-file)."
    if err is not None:
        return _resultado_tool({"estado": "error", "motivo_fallo": err}, is_error=True)
    assert params is not None

    proc: subprocess.Popen | None = None
    try:
        from src.core import bolsas_motores

        _es_ov, motivo_ov_saneado = bolsas_motores.validar_override_motor(
            bolsa_override=params["bolsa"],
            politica_override=params["politica"],
            motivo_override=params["motivo_override"],
            loguear_warning=False,
        )
        agent, decision_dict, aviso_fallback, pausa = _resolver_agente_async(params)
        if pausa is not None:
            return _resultado_tool(pausa, is_error=False)
        assert agent is not None
        dispatch_id = _nuevo_dispatch_id()
        carpeta = _dir_despachos_async() / dispatch_id
        carpeta.mkdir(parents=True, exist_ok=False)
        log_out, log_err = carpeta / "stdout.log", carpeta / "stderr.log"
        env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
        with open(log_out, "wb") as fo, open(log_err, "wb") as fe:
            proc = subprocess.Popen(
                _comando_delegacion(agent, params), stdout=fo, stderr=fe, stdin=subprocess.DEVNULL,
                cwd=str(_ROOT), env=env, **_kwargs_segundo_plano(),
            )
        inicio = time.time()
        meta = {
            "dispatch_id": dispatch_id, "pid": proc.pid, "pid_creado_epoch": _creacion_proceso(proc.pid),
            "agent": agent, "bolsa": params["bolsa"], "modelo": params["modelo"],
            "politica": params["politica"], "force": params["force"], "estado": "en_curso",
            "started_at": datetime.fromtimestamp(inicio, UTC).isoformat(timespec="seconds"),
            "started_epoch": inicio, "timeout_s": params["timeout_s"],
            "margen_timeout_s": _MARGEN_TIMEOUT_ASYNC_S,
            "log_stdout": str(log_out), "log_stderr": str(log_err),
        }
        if motivo_ov_saneado:
            meta["motivo_override"] = motivo_ov_saneado
        if decision_dict is not None:
            meta["enrutamiento"] = decision_dict
            meta["aviso_fallback"] = bool(aviso_fallback)
        _escribir_json_atomico(carpeta / "meta.json", meta)
    except Exception as exc:  # noqa: BLE001
        if proc is not None and proc.poll() is None:
            _terminar_arbol(proc.pid, proc)  # sin meta no habria forma de seguirlo: no dejar huerfanos
        return _resultado_tool(
            {"estado": "error", "agent_id": params.get("agent"), "motivo_fallo": redactar_linea(str(exc)) or type(exc).__name__},
            is_error=True,
        )
    _PROCESOS_ASYNC[dispatch_id] = proc
    resumen: dict[str, Any] = {
        "dispatch_id": dispatch_id, "pid": proc.pid, "agent": agent, "bolsa": params["bolsa"],
        "log_path": str(log_out), "estado": "en_curso",
    }
    if decision_dict is not None:
        resumen["enrutamiento"] = decision_dict
        if aviso_fallback:
            resumen["aviso_fallback"] = True
    return _resultado_tool(resumen, is_error=False)


def _terminar_arbol(pid: Any, proc: subprocess.Popen | None = None) -> int | None:
    """Termina el arbol del despacho (Windows: taskkill /T /F; POSIX: SIGTERM al grupo y luego
    SIGKILL). Devuelve el rc si se conoce."""
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return None
    if os.name == "nt":
        with contextlib.suppress(OSError):
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, check=False)
    else:
        with contextlib.suppress(OSError):
            os.killpg(os.getpgid(pid), signal.SIGTERM)
    if proc is None:
        return None
    try:
        return proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        with contextlib.suppress(OSError):
            proc.kill()
        with contextlib.suppress(subprocess.TimeoutExpired):
            return proc.wait(timeout=5)
    return proc.poll()


def _leer_log(ruta: Path) -> str:
    try:
        with open(ruta, "rb") as fh:
            tam = os.fstat(fh.fileno()).st_size
            if tam > _MAX_LECTURA_LOG_ASYNC:
                fh.seek(tam - _MAX_LECTURA_LOG_ASYNC)
            return fh.read().decode("utf-8", errors="replace")
    except OSError:
        return ""


def _parsear_resultado_delegacion(texto: str) -> dict[str, Any] | None:
    """Ultimo objeto JSON de nivel superior que cierra el stdout de `delegacion` (`indent=2`)."""
    limpio = (texto or "").strip()
    if not limpio:
        return None
    decoder = json.JSONDecoder()
    posiciones = [0] + [m.start() + 1 for m in re.finditer(r"\n\{", limpio)]
    for pos in reversed(posiciones):
        if limpio[pos : pos + 1] != "{":
            continue
        try:
            obj, fin = decoder.raw_decode(limpio, pos)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict) and not limpio[fin:].strip() and ("agent_id" in obj or "completado" in obj):
            return obj
    return None


def _buscar_traza_en_salida(texto: str) -> Any:
    for linea in reversed((texto or "").splitlines()):
        limpia = linea.strip()
        if "traza_validacion_cascada" not in limpia or not limpia.startswith("{"):
            continue
        with contextlib.suppress(json.JSONDecodeError):
            obj = json.loads(limpia)
            if isinstance(obj, dict) and obj.get("traza_validacion_cascada"):
                return obj["traza_validacion_cascada"]
    return None


def _cerrar_despacho_async(
    carpeta: Path, meta: dict[str, Any], *, rc: int | None, elapsed_s: float,
    forzar_timeout: bool, motivo_timeout: str | None = None,
) -> dict[str, Any]:
    """Arma el resumen final, lo persiste en `meta.json` (idempotente) y suelta el registro."""
    from src.core.qa_verificador import redactar_linea

    log_out = Path(meta.get("log_stdout") or carpeta / "stdout.log")
    log_err = Path(meta.get("log_stderr") or carpeta / "stderr.log")
    texto_out, texto_err = _leer_log(log_out), _leer_log(log_err)
    agent = str(meta.get("agent") or "")
    resultado_deleg = _parsear_resultado_delegacion(texto_out)
    resumen: dict[str, Any] = {}
    enrutamiento_meta = meta.get("enrutamiento") if isinstance(meta.get("enrutamiento"), dict) else None
    aviso_fallback_meta = bool(meta.get("aviso_fallback"))
    if resultado_deleg is not None:
        resumen = _armar_resumen_despacho(
            resultado_deleg, agent, elapsed_s, enrutamiento_meta, aviso_fallback_meta, redactar_linea
        )
        respuesta = resumen.get("respuesta")
        traza = resultado_deleg.get("traza_validacion_cascada")
    else:
        # stdout crudo (p. ej. JSONL de agy): `_extraer_texto_stdout` nunca pierde el texto.
        respuesta = _formatear_respuesta("completado", {}, texto_out, redactar_linea)
        traza = _buscar_traza_en_salida(texto_out)
    returncode = rc if rc is not None else (resultado_deleg or {}).get("returncode")

    if forzar_timeout:
        estado = "timeout"
    elif resultado_deleg is not None:
        estado = "completado" if resumen.get("completado") and rc in (None, 0) else "fallido"
    else:
        estado = "completado" if respuesta and returncode in (None, 0) else "fallido"

    motivo_fallo: str | None = None
    if estado != "completado":
        cola_err = redactar_linea(texto_err.strip()[-_MAX_MOTIVO_CHARS:]) if texto_err.strip() else None
        motivo_fallo = (
            motivo_timeout if forzar_timeout else None
        ) or resumen.get("motivo_fallo") or cola_err or (
            f"returncode={returncode}" if returncode not in (None, 0) else "sin respuesta en stdout"
        )
        motivo_fallo = str(motivo_fallo)[:_MAX_MOTIVO_CHARS]

    final: dict[str, Any] = {
        **resumen,
        "dispatch_id": meta.get("dispatch_id"), "estado": estado, "completado": estado == "completado",
        "pid": meta.get("pid"), "agent": agent, "bolsa": meta.get("bolsa"),
        "elapsed_s": elapsed_s, "returncode": returncode, "respuesta": respuesta,
        "log_path": str(log_out), "log_stderr": str(log_err),
        "traza_validacion": traza, "motivo_fallo": motivo_fallo,
    }
    meta_final = {
        **meta, "estado": estado, "returncode": returncode, "elapsed_s": elapsed_s,
        "finished_at": datetime.now(UTC).isoformat(timespec="seconds"), "resultado": final,
    }
    with contextlib.suppress(OSError):
        _escribir_json_atomico(carpeta / "meta.json", meta_final)
    _PROCESOS_ASYNC.pop(str(meta.get("dispatch_id")), None)
    return final


def _ejecutar_estado_despacho(args: dict[str, Any]) -> dict[str, Any]:
    """Consulta (sin bloquear) un despacho async; termina el arbol si vencio su timeout."""
    dispatch_id = args.get("dispatch_id")
    if not isinstance(dispatch_id, str) or not _RE_DISPATCH_ID.match(dispatch_id.strip()):
        return _resultado_tool(
            {"dispatch_id": dispatch_id, "estado": "desconocido", "motivo_fallo": "dispatch_id invalido"},
            is_error=True,
        )
    dispatch_id = dispatch_id.strip()
    carpeta = _dir_despachos_async() / dispatch_id
    try:
        meta = json.loads((carpeta / "meta.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        meta = None
    if not isinstance(meta, dict):
        return _resultado_tool(
            {"dispatch_id": dispatch_id, "estado": "desconocido", "motivo_fallo": "dispatch_id inexistente"},
            is_error=True,
        )
    if meta.get("estado") in _ESTADOS_FINALES_ASYNC and isinstance(meta.get("resultado"), dict):
        return _resultado_tool(meta["resultado"], is_error=meta["estado"] != "completado")

    inicio = float(meta.get("started_epoch") or time.time())
    elapsed = round(max(0.0, time.time() - inicio), 1)
    pid = meta.get("pid")
    proc = _PROCESOS_ASYNC.get(dispatch_id)
    rc: int | None = None
    if proc is not None:
        rc = proc.poll()
        vivo = rc is None
    else:
        vivo = _proceso_coincide(pid, meta.get("pid_creado_epoch"))

    timeout_s = int(meta.get("timeout_s") or _TIMEOUT_DEFAULT)
    margen = float(meta.get("margen_timeout_s", _MARGEN_TIMEOUT_ASYNC_S))
    if vivo and elapsed > timeout_s + margen:
        rc = _terminar_arbol(pid, proc)
        motivo = f"supero timeout_s={timeout_s} (+{margen:g} s de margen): arbol del despacho terminado"
        final = _cerrar_despacho_async(carpeta, meta, rc=rc, elapsed_s=elapsed, forzar_timeout=True, motivo_timeout=motivo)
        return _resultado_tool(final, is_error=True)
    if vivo:
        return _resultado_tool(
            {
                "dispatch_id": dispatch_id, "estado": "en_curso", "pid": pid, "agent": meta.get("agent"),
                "bolsa": meta.get("bolsa"), "elapsed_s": elapsed, "timeout_s": timeout_s,
                "log_path": meta.get("log_stdout"),
            },
            is_error=False,
        )
    # Termino: la hora de fin aproximada es la ultima escritura de sus logs.
    fin = inicio
    for clave in ("log_stdout", "log_stderr"):
        with contextlib.suppress(OSError, TypeError):
            fin = max(fin, Path(meta[clave]).stat().st_mtime)
    elapsed_fin = round(max(0.0, min(fin, time.time()) - inicio), 1)
    final = _cerrar_despacho_async(carpeta, meta, rc=rc, elapsed_s=elapsed_fin, forzar_timeout=False)
    return _resultado_tool(final, is_error=final["estado"] != "completado")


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
    if nombre not in _TOOLS_VALIDAS:
        return _error_rpc(req_id, -32602, f"Tool desconocida: {nombre}")
    args = {} if params.get("arguments") is None else params["arguments"]
    if not isinstance(args, dict):
        return {"jsonrpc": "2.0", "id": req_id, "result": _resultado_tool({"error": "Argumento invalido: 'arguments' debe ser objeto."}, is_error=True)}

    err_dest = sys.stderr if stderr is None else stderr
    modificados = _redirigir_stream_handlers(stdout_real, err_dest)
    try:
        with contextlib.redirect_stdout(err_dest), contextlib.redirect_stderr(err_dest):
            if nombre == "despachar_y_esperar":
                res = _ejecutar_despachar_y_esperar(args)
            elif nombre == "despachar_async":
                res = _ejecutar_despachar_async(args)
            elif nombre == "estado_despacho":
                res = _ejecutar_estado_despacho(args)
            else:
                res = _ejecutar_estado_bolsas()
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
        ruta_backup = destino.with_name(f"{destino.name}.bak_{ahora_lima().strftime('%Y%m%d_%H%M%S')}")
        shutil.copy2(destino, ruta_backup)

    previos_servidores = dict(datos.get("mcpServers") or {})
    previo_actual = previos_servidores.get(_NOMBRE_SERVIDOR)
    previo_auto = previo_actual.get("autoApprove") if isinstance(previo_actual, dict) else []
    fusion_auto: list[str] = []
    for fuente in (previo_auto if isinstance(previo_auto, list) else [], AUTO_APPROVE):
        for item in fuente:
            if isinstance(item, str) and item not in fusion_auto:
                fusion_auto.append(item)
    entrada["autoApprove"] = fusion_auto
    datos["mcpServers"] = {**previos_servidores, _NOMBRE_SERVIDOR: entrada}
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
    parser.add_argument(
        "--lock-file", default=None,
        help=f"Lockfile de instancia unica (defecto: ${ENV_LOCK_MCP} o logs/mcp_despacho.lock.json).",
    )
    args = parser.parse_args(argv)
    if args.imprimir_config_cline:
        _configurar_stream_utf8(sys.stdout, errors="backslashreplace")
        print(json.dumps(construir_entrada_cline(), ensure_ascii=False, indent=2))
        return 0
    if args.instalar_cline:
        return instalar_en_cline(Path(args.ruta_config) if args.ruta_config else None)
    if args.ruta_config:
        parser.error("--ruta-config requiere --instalar-cline")
    return servir_con_candado(args.lock_file)


def servir_con_candado(ruta_lock: Path | str | None = None, *, stderr: Any = None) -> int:
    """Arranca el servidor solo si toma el candado de instancia unica (MCP-INSTANCIAS-MULTIPLES).

    Si otra instancia viva ya lo tiene: aviso JSON estructurado en `stderr` (stdout queda limpio
    para JSON-RPC), no toca el lock ajeno ni la evidencia y sale con `RC_INSTANCIA_DUPLICADA`.
    """
    err = sys.stderr if stderr is None else stderr
    candado = CandadoInstanciaMCP(ruta_lock)
    try:
        candado.adquirir()
    except (InstanciaDuplicadaError, OSError) as exc:
        info = exc.info if isinstance(exc, InstanciaDuplicadaError) else {}
        aviso = {
            "evento": "mcp_instancia_duplicada", "codigo": CODIGO_INSTANCIA_DUPLICADA,
            "servidor": _NOMBRE_SERVIDOR, "pid": os.getpid(), "pid_existente": info.get("pid"),
            "lock": str(candado.ruta), "detalle": str(exc),
            "ts": datetime.now(UTC).isoformat(timespec="seconds"),
        }
        _configurar_stream_utf8(err, errors="backslashreplace")
        print(json.dumps(aviso, ensure_ascii=False), file=err, flush=True)
        return RC_INSTANCIA_DUPLICADA
    try:
        return ejecutar_servidor()
    finally:
        candado.liberar()


if __name__ == "__main__":
    sys.exit(_main())
