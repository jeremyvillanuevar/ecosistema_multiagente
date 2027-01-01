"""Cierre de despachos detenidos por frenos ejecutables (tope, iteraciones o tiempo).

Responsabilidad unica: construir y persistir el cierre parcial accionable cuando un despacho fue
cortado desde fuera por `detenido_por_tope`, `detenido_por_iteraciones` o `detenido_por_tiempo`,
reutilizando la misma verificacion de procedencia por corte, resumen parcial, espejo en
`finops_log` y liberacion del lock del workspace.

Se extrajo de `cierre.py` para mantenerlo bajo el limite de 500 lineas; `cierre.py` reexporta los
nombres usados por la fachada `delegacion` y le pasa sus callbacks (`registrar_fn`, `finops_fn`,
`archivar_fn`) para que los monkeypatches sobre `src.core.cierre` sigan surtiendo efecto.
"""

from __future__ import annotations

import json
from pathlib import Path

from src.core import bolsas_motores, presupuesto
from src.core.eventos import (
    _extras_de_tope,
    buscar_modelo_despacho,
    buscar_run_result,
    extraer_metricas,
    extraer_resumen_parcial,
)
from src.core.gate_modelos import (
    procedencia_por_corte,
    registrar_procedencia,
    verificar_procedencia_evento,
)
from src.core.ledger import anotar_despacho, liberar_lock_workspace
from src.core.logging_config import get_logger

logger = get_logger("Delegacion")

_MOTIVOS_CORTE = {
    "detenido_por_tope": bolsas_motores.MOTIVO_CORTE_TOPE,
    "detenido_por_iteraciones": bolsas_motores.MOTIVO_CORTE_ITERACIONES,
    "detenido_por_tiempo": bolsas_motores.MOTIVO_CORTE_TIEMPO,
}


def _permite_texto_parcial(agent_id: str | None) -> bool:
    """True salvo para `consulta-genealogia` (nunca se copia texto del hijo)."""
    rol = str(agent_id or "").strip().lower()
    return rol not in ("consulta-genealogia", "rol-genealogista")


def _procedencia_del_cierre(ruta_salida, meta):
    """Procedencia del cierre de un despacho CORTADO (tope, iteraciones o tiempo).

    Si ninguna fuente trae el modelo (el hijo fue matado antes de emitir su `run_result`), el
    cierre queda `no_verificado_por_corte` con el `modelo_declarado` del SSOT y `modelo_cline`
    vacio: nunca MATCH y nunca el UNKNOWN generico de un despacho que si termino.
    """
    modelo_despacho = buscar_modelo_despacho(ruta_salida)
    if modelo_despacho is None:
        return procedencia_por_corte(meta["agent_id"])
    modelo_evento, origen = modelo_despacho
    return verificar_procedencia_evento(meta["agent_id"], modelo_evento, origen=origen)


def _finalizar_cierre_detenido(
    ruta_salida,
    meta,
    ruta_cierre,
    estado,
    cierre,
    metricas,
    *,
    finops_fn=None,
    archivar_fn=None,
):
    """Persiste el cierre detenido en el ledger, finops_log, `.cierre.json` y archivo de despachos."""
    anotar_despacho(
        meta["clave"], Path(meta["panel"]), estado=estado, extra={**cierre, "verificado": False}
    )
    if finops_fn is not None:
        finops_fn(cierre, metricas)
    ruta_cierre.write_text(json.dumps(cierre, ensure_ascii=False, indent=2), encoding="utf-8")
    if archivar_fn is not None:
        archivar_fn(cierre, ruta_salida)
    liberar_lock_workspace(clave=meta.get("clave"), pid=meta.get("pid"))
    return cierre


def _cierre_cortado_comun(
    ruta_salida,
    meta,
    estado,
    costo,
    num_iteraciones,
    *,
    registrar_fn=None,
    **campos_extra,
):
    """Construye el cierre comun para despachos cortados por tope, iteraciones o tiempo."""
    proc = _procedencia_del_cierre(ruta_salida, meta)
    (registrar_procedencia if registrar_fn is None else registrar_fn)(proc)
    metricas = extraer_metricas(buscar_run_result(ruta_salida))
    metricas["totalCost"] = round(float(costo), 9)
    parcial = extraer_resumen_parcial(
        ruta_salida,
        iteraciones=int(num_iteraciones),
        incluir_texto=_permite_texto_parcial(meta.get("agent_id")),
    )
    traza_corte = bolsas_motores.extraer_traza_motor(meta)
    if estado in _MOTIVOS_CORTE:
        traza_corte["motivo_clasificado"] = _MOTIVOS_CORTE[estado]
    cierre = {
        "estado": estado,
        "agent_id": meta["agent_id"],
        "clave": meta["clave"],
        **traza_corte,
        **_extras_de_tope(meta),
        **campos_extra,
        "costo_usd": round(float(costo), 9),
        "modelo_declarado": proc.modelo_declarado,
        "modelo_cline": proc.modelo_real or None,
        "provider_cline": proc.provider_real,
        "procedencia": proc.veredicto,
        "origen_procedencia": proc.origen,
        "verificado": False,
        **metricas,
        "parcial": parcial,
    }
    return cierre, metricas


def _leer_marcador(ruta_marcador) -> dict:
    try:
        return json.loads(ruta_marcador.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def _cerrar_por_tope(
    ruta_salida, meta, ruta_cierre, ruta_tope, *, registrar_fn=None, finops_fn=None, archivar_fn=None
):
    """Cierre de un despacho DETENIDO por tope: estado `detenido_por_tope` y costo real."""
    marcador = _leer_marcador(ruta_tope)
    costo = presupuesto.costo_acumulado(ruta_salida) or float(marcador.get("costo_usd") or 0.0)
    iteraciones = presupuesto.iteraciones_acumuladas(ruta_salida)
    cierre, metricas = _cierre_cortado_comun(
        ruta_salida, meta, "detenido_por_tope", costo, iteraciones, registrar_fn=registrar_fn
    )
    logger.warning(
        f"Despacho '{meta['agent_id']}' DETENIDO por tope: US$ {costo:.6f} "
        f"(tope {marcador.get('tope_usd', meta.get('tope_usd'))})"
    )
    return _finalizar_cierre_detenido(
        ruta_salida,
        meta,
        ruta_cierre,
        "detenido_por_tope",
        cierre,
        metricas,
        finops_fn=finops_fn,
        archivar_fn=archivar_fn,
    )


def _cerrar_por_iteraciones(
    ruta_salida,
    meta,
    ruta_cierre,
    ruta_iteraciones,
    *,
    registrar_fn=None,
    finops_fn=None,
    archivar_fn=None,
):
    """Cierre de un despacho DETENIDO por iteraciones: estado `detenido_por_iteraciones`."""
    marcador = _leer_marcador(ruta_iteraciones)
    costo = presupuesto.costo_acumulado(ruta_salida)
    iteraciones = marcador.get("iteraciones")
    if not isinstance(iteraciones, int) or isinstance(iteraciones, bool):
        iteraciones = presupuesto.iteraciones_acumuladas(ruta_salida)
    maximo = marcador.get("max_iteraciones", meta.get("max_iteraciones"))
    cierre, metricas = _cierre_cortado_comun(
        ruta_salida,
        meta,
        "detenido_por_iteraciones",
        costo,
        iteraciones,
        registrar_fn=registrar_fn,
        iteraciones=int(iteraciones),
        max_iteraciones=maximo,
    )
    logger.warning(
        f"Despacho '{meta['agent_id']}' DETENIDO por iteraciones: {cierre['iteraciones']} (maximo {maximo})"
    )
    return _finalizar_cierre_detenido(
        ruta_salida,
        meta,
        ruta_cierre,
        "detenido_por_iteraciones",
        cierre,
        metricas,
        finops_fn=finops_fn,
        archivar_fn=archivar_fn,
    )


def _cerrar_por_tiempo(
    ruta_salida,
    meta,
    ruta_cierre,
    ruta_tiempo,
    *,
    registrar_fn=None,
    finops_fn=None,
    archivar_fn=None,
):
    """Cierre de un despacho DETENIDO por TIEMPO (freno primario): estado `detenido_por_tiempo`."""
    marcador = _leer_marcador(ruta_tiempo)
    costo = presupuesto.costo_acumulado(ruta_salida)
    iteraciones = presupuesto.iteraciones_acumuladas(ruta_salida)
    minutos = marcador.get("minutos")
    if isinstance(minutos, bool) or not isinstance(minutos, (int, float)):
        minutos = presupuesto.minutos_desde_meta(ruta_salida)
    maximo = marcador.get("max_minutos", meta.get("max_minutos"))
    campos = {"max_minutos": maximo}
    if minutos is not None:
        campos["minutos"] = round(float(minutos), 3)
    cierre, metricas = _cierre_cortado_comun(
        ruta_salida, meta, "detenido_por_tiempo", costo, iteraciones, registrar_fn=registrar_fn, **campos
    )
    logger.warning(
        f"Despacho '{meta['agent_id']}' DETENIDO por tiempo: {cierre.get('minutos')} min "
        f"(maximo {maximo} min)"
    )
    return _finalizar_cierre_detenido(
        ruta_salida,
        meta,
        ruta_cierre,
        "detenido_por_tiempo",
        cierre,
        metricas,
        finops_fn=finops_fn,
        archivar_fn=archivar_fn,
    )
