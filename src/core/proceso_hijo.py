"""Piezas del proceso hijo del despacho: matar al perdedor del lock, su resultado y su meta.

Responsabilidad unica: lo que se hace CON el proceso que se acaba de lanzar, sin decidir nada
del despacho en si. Se extrajo de `runner` (encargo 26-dic-2026) para devolver `runner.py` por
debajo del limite de 500 lineas del repo, sin cambiar comportamiento: `runner` sigue importando
estos nombres y `delegacion` sigue viendolos a traves de la fachada.

No lee `.env`, no escribe en `logs/` por su cuenta (recibe la ruta de salida) y no lanza procesos.
"""

from __future__ import annotations

import json
import os
import subprocess
import time

from src.core import presupuesto
from src.core.eventos import _ruta_hermana
from src.core.ledger import clave_idempotencia, ruta_logs_delegacion
from src.core.logging_config import get_logger

logger = get_logger("Delegacion")


def opciones_popen_detached(fo, fe, env, cwd) -> dict:
    """Opciones de `subprocess.Popen` para hijos `--detach` que sobreviven al corte del shell."""
    opciones = {
        "stdout": fo,
        "stderr": fe,
        "stdin": subprocess.DEVNULL,
        "env": env,
        "cwd": str(cwd),
    }
    if os.name == "nt":
        opciones["creationflags"] = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(
            subprocess, "CREATE_NEW_PROCESS_GROUP", 0
        )
    return opciones


def _matar_hijo(proc, espera: float = 10.0) -> None:
    """Mata el arbol del hijo que PERDIO la carrera por el lock del workspace.

    Se lanza el proceso y solo despues se adquiere el lock (el pid no existe antes), asi que
    perder la carrera no puede dejar el hijo huerfano escribiendo en el workspace: se detiene
    su arbol (`presupuesto.detener_proceso`) y se espera a que muera.
    """
    presupuesto.detener_proceso(proc.pid)
    try:
        proc.wait(timeout=espera)
    except subprocess.TimeoutExpired:
        logger.error(f"El hijo perdedor (pid={proc.pid}) no murio {espera:g} s tras detenerlo")


def _resultado_concurrencia(agent_id, clave, provider=None, model=None, prioridad=None, exc=None):
    """Resultado del despacho abortado por concurrencia (lo traduce a rc 7 la CLI)."""
    lock = getattr(exc, "lock", {}) or {}
    motivo = getattr(exc, "motivo", None) or "Workspace bloqueado por concurrencia"
    logger.error(f"Despacho '{agent_id}' abortado por concurrencia: {motivo}")
    datos = {
        "completado": False,
        "bloqueado_por_concurrencia": True,
        "pid_activo": lock.get("pid"),
        "agent_id_activo": lock.get("agent_id"),
        "salida_activa": lock.get("salida"),
        "motivo": motivo,
    }
    if provider is not None:
        datos.update({"provider": provider, "model": model, "prioridad": prioridad})
    if clave is not None:
        datos["clave"] = clave
    return datos


def rutas_evidencia(clave, agent_id, cmd_tail):
    """Rutas `deleg_<tag>.out.json` / `.err.txt` en `logs/`, iguales para AMBOS caminos.

    El camino sincrono (el que usa el servidor MCP) escribia en un directorio temporal que
    borraba al salir: la evidencia del hijo se perdia y el resumen de la tool no podia dar
    `respuesta` ni `ruta_cierre` (27-dic-2026). Con el mismo nombre que el camino `--detach`,
    `--monitor "<salida>" --estado` y `cerrar_despacho` funcionan igual sobre el.
    Un reintento reutiliza el mismo tag: se borran los hermanos del cierre anterior.
    """
    base = ruta_logs_delegacion()
    base.mkdir(parents=True, exist_ok=True)
    tag = (clave or clave_idempotencia(agent_id, cmd_tail))[:12]
    out_path = base / f"deleg_{tag}.out.json"
    err_path = base / f"deleg_{tag}.err.txt"
    for hermano in ("cierre", "tope", "iteraciones", "tiempo", "cascada"):
        ruta = _ruta_hermana(out_path, hermano)
        if ruta is not None:
            ruta.unlink(missing_ok=True)
    return out_path, err_path


def _escribir_meta(
    out_path, *, agent_id, provider, model, clave, panel, pid, tope_usd, flujo, max_iteraciones,
    sesion=None, motor=None, bolsa_id=None, fallback_desde=None, max_minutos=None,
):
    """Escribe `deleg_<tag>.meta.json` junto a `out_path` para cerrar el ciclo.

    `ts` es el INICIO del despacho y `max_minutos` su freno primario: el vigilante y el cierre
    miden el tiempo desde ese `ts` (`presupuesto.minutos_desde_meta`), asi que sin meta no hay
    freno por tiempo (nunca se inventa el arranque).
    """
    meta = {
        "agent_id": agent_id,
        "provider": provider,
        "model": model,
        "clave": clave,
        "panel": str(panel),
        "pid": pid,
        "ts": time.time(),
        "tope_usd": tope_usd,
        "flujo": flujo,
        "max_iteraciones": max_iteraciones,
    }
    if max_minutos is not None:
        meta["max_minutos"] = float(max_minutos)
    if sesion is not None:
        meta["sesion"] = sesion
    if motor is not None:
        meta["motor"] = motor
    if bolsa_id is not None:
        meta["bolsa_id"] = bolsa_id
    if fallback_desde is not None:
        meta["fallback_desde"] = fallback_desde
    _ruta_hermana(out_path, "meta").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
