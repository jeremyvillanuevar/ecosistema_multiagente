"""Frenos ejecutables en tiempo de ejecucion (tiempo, costo, iteraciones) y limites FinOps.

Responsabilidad unica: comprobar desde fuera del hijo si se supero el tope de costo, iteraciones o
tiempo (dejando marcadores idempotentes y deteniendo el arbol), lanzar el proceso vigilante
`presupuesto vigilar` y resolver/verificar los limites FinOps antes de lanzar un despacho.

Se extrajo de `monitor.py` y `runner.py` para mantener ambos modulos por debajo del limite de
500 lineas del despacho sin alterar comportamiento ni contratos de monkeypatch.
"""

from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

from src.core import presupuesto
from src.core.cortacircuito import entorno_hijo
from src.core.ledger import ruta_ledger
from src.core.logging_config import get_logger

logger = get_logger("Delegacion")

# Raiz del proyecto (este modulo esta en src/core/)
_ROOT = Path(__file__).resolve().parents[2]


def _supera_tope(ruta_salida, tope_usd, pid) -> bool:
    """True si el costo acumulado ya supera el tope (deja el marcador y detiene el arbol)."""
    if tope_usd is None:
        return False
    if presupuesto.ruta_marcador(ruta_salida).exists():
        return True
    costo = presupuesto.costo_acumulado(ruta_salida)
    if costo <= tope_usd:
        return False
    logger.warning(f"Tope de costo superado: US$ {costo:.6f} > US$ {tope_usd:.6f} (pid={pid})")
    presupuesto.detener_por_tope(
        ruta_salida, pid, costo, tope_usd, detener=presupuesto.detener_proceso
    )
    return True


def _supera_iteraciones(ruta_salida, maximo, pid) -> bool:
    """True si el arbol ya supero `maximo` iteraciones (deja el marcador y detiene el arbol)."""
    if not maximo:
        return False
    if presupuesto.ruta_marcador_iteraciones(ruta_salida).exists():
        return True
    iteraciones = presupuesto.iteraciones_acumuladas(ruta_salida)
    if iteraciones <= maximo:
        return False
    logger.warning(f"Limite de iteraciones superado: {iteraciones} > {maximo} (pid={pid})")
    presupuesto.detener_por_iteraciones(
        ruta_salida, pid, iteraciones, maximo, detener=presupuesto.detener_proceso
    )
    return True


def _supera_tiempo(ruta_salida, max_minutos, pid, inicio=None) -> bool:
    """True si el despacho ya supero `max_minutos` (deja el marcador de tiempo y detiene el arbol)."""
    if not max_minutos:
        return False
    if presupuesto.ruta_marcador_tiempo(ruta_salida).exists():
        return True
    minutos = presupuesto.minutos_desde_meta(ruta_salida)
    if inicio is not None:
        propios = (time.monotonic() - inicio) / 60.0
        minutos = propios if minutos is None else max(minutos, propios)
    if minutos is None or minutos <= float(max_minutos):
        return False
    logger.warning(
        f"Limite de tiempo superado: {minutos:.1f} min > {float(max_minutos):g} min (pid={pid})"
    )
    presupuesto.detener_por_tiempo(
        ruta_salida, pid, minutos, max_minutos, detener=presupuesto.detener_proceso
    )
    return True


def _marcador_freno_activo(ruta_salida) -> str | None:
    """Estado de corte si existe alguno de los tres marcadores (prioridad: tope -> iter -> tiempo)."""
    if presupuesto.ruta_marcador(ruta_salida).exists():
        return "detenido_por_tope"
    if presupuesto.ruta_marcador_iteraciones(ruta_salida).exists():
        return "detenido_por_iteraciones"
    if presupuesto.ruta_marcador_tiempo(ruta_salida).exists():
        return "detenido_por_tiempo"
    return None


def _lanzar_vigilante(
    ruta_salida, pid, tope_usd, profundidad, max_iteraciones=None, env=None, max_minutos=None
):
    """Lanza `python -m src.core.presupuesto vigilar` en segundo plano (muere con el hijo)."""
    cmd = [
        sys.executable, "-m", "src.core.presupuesto", "vigilar",
        "--salida", str(ruta_salida),
        "--pid", str(pid),
        "--tope", str(tope_usd),
        "--intervalo", str(presupuesto.intervalo_vigilancia()),
    ]
    if max_iteraciones:
        cmd += ["--max-iteraciones", str(int(max_iteraciones))]
    if max_minutos:
        cmd += ["--max-minutos", str(float(max_minutos))]

    try:
        return subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env=entorno_hijo(profundidad) if env is None else env,
            cwd=str(_ROOT),
        )
    except OSError as exc:  # el tope se sigue vigilando desde la espera del despacho
        logger.warning(f"No se pudo lanzar el vigilante de presupuesto: {exc}")
        return None


def resolver_limites_despacho(
    agent_id: str,
    *,
    dry_run: bool,
    flujo,
    tope_usd,
    tope_flujo_usd,
    max_iteraciones,
    max_minutos,
) -> tuple[dict, dict | None]:
    """Calcula los frenos efectivos del rol y verifica el saldo del flujo (fail-closed).

    Devuelve `(limites, bloqueo)`. Si `bloqueo` no es None, el flujo excedio su tope y el
    despacho debe abortarse sin lanzar el hijo.
    """
    tope_efectivo = presupuesto.tope_por_despacho(agent_id) if tope_usd is None else float(tope_usd)
    tope_flujo = presupuesto.tope_por_flujo() if tope_flujo_usd is None else float(tope_flujo_usd)
    limite_iter = (
        presupuesto.max_iteraciones(agent_id) if max_iteraciones is None else int(max_iteraciones)
    )
    if limite_iter <= 0:
        limite_iter = None
    limite_min = presupuesto.max_minutos(agent_id) if max_minutos is None else float(max_minutos)
    if limite_min <= 0:
        limite_min = None

    if not dry_run and flujo:
        try:
            saldo = presupuesto.verificar_presupuesto(flujo, tope_flujo, ruta_ledger())
        except presupuesto.PresupuestoSobrepasadoError as exc:
            logger.error(f"Despacho bloqueado por presupuesto: {exc}")
            bloqueo = {
                "agent_id": agent_id,
                "bloqueado_por_presupuesto": True,
                "flujo": flujo,
                "tope_usd": tope_flujo,
                "tope_flujo_usd": tope_flujo,
                "max_iteraciones": limite_iter,
                "max_minutos": limite_min,
                "motivo": str(exc),
                "completado": False,
            }
            return {}, bloqueo
        tope_efectivo = min(tope_efectivo, saldo)

    return {
        "tope_efectivo": tope_efectivo,
        "tope_flujo": tope_flujo,
        "limite_iter": limite_iter,
        "limite_min": limite_min,
    }, None
