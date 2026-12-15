"""Lectura de la salida JSONL del hijo y de sus rutas hermanas.

Responsabilidad unica: interpretar lo que `cline-cli --json` dejo en `deleg_<tag>.out.json`.
Itera los eventos tolerando lineas vacias o corruptas (la salida se escribe de forma incremental),
localiza el evento `done` y el `run_result` del cierre, saca el modelo que Cline registro de verdad
(gobernanza de modelos: la fuente del veredicto de procedencia) y extrae las metricas de uso/costo
que alimentan el ledger, el tope de presupuesto y la cache.

Tambien resuelve las rutas HERMANAS de la salida (`deleg_<tag>.meta.json`, `.cierre.json`,
`.tope.json`, `.iteraciones.json`): son la convencion compartida entre el lanzamiento, el cierre y
el monitor, y por eso viven juntas y no repartidas.

Esta separado porque es lectura pura de un formato externo: no lanza procesos ni escribe estado, de
modo que `presupuesto` y el monitoreo pueden reutilizarla. Lo usan `delegacion` y sus tests.
"""

from __future__ import annotations

import json
from pathlib import Path

from src.core.gate_modelos import extraer_modelo_agent_event, extraer_modelo_run_result

_TIPOS_EVENTO_DONE = ("done",)


def _iterar_eventos_jsonl(ruta):
    """Genera los objetos JSON ya parseados del archivo de salida JSONL del hijo (tolerante).

    Ignora lineas vacias o corruptas: la salida del hijo se escribe de forma incremental, por
    lo que la ultima linea puede estar a medias mientras el proceso sigue vivo.
    """
    try:
        with open(ruta, encoding="utf-8", errors="replace") as f:
            for linea in f:
                linea = linea.strip()
                if not linea:
                    continue
                try:
                    yield json.loads(linea)
                except json.JSONDecodeError:
                    continue
    except OSError:
        return


def buscar_evento_done(ruta_salida):
    """Devuelve el evento que marca el FIN del hijo si ya esta en la salida, o None.

    El hijo (`cline-cli --json`) emite eventos JSONL; el cierre llega como:
      - {"type": "agent_event", "event": {"type": "done", ...}}   (evento explicito del agente)
      - {"type": "run_result", "finishReason": "completed", ...}  (cierre del proceso, respaldo)
    Se prioriza el evento `done`; si solo esta el `run_result`, se usa como respaldo.
    """
    done = None
    run_result = None
    for obj in _iterar_eventos_jsonl(ruta_salida):
        if not isinstance(obj, dict):
            continue
        evento = obj.get("event")
        if isinstance(evento, dict) and evento.get("type") in _TIPOS_EVENTO_DONE:
            done = evento
        if obj.get("type") == "run_result":
            run_result = obj
    crudo = done if done is not None else run_result
    if crudo is None:
        return None
    return {
        "tipo": "done" if done is not None else "run_result",
        "reason": crudo.get("reason") or crudo.get("finishReason"),
        "texto": crudo.get("text") or "",
        "iteraciones": crudo.get("iterations"),
        "uso": crudo.get("usage"),
        "crudo": crudo,
    }


def buscar_run_result(ruta_salida):
    """Ultimo evento `run_result` (cierre del proceso hijo) del JSONL, o None si aun no esta."""
    ultimo = None
    for obj in _iterar_eventos_jsonl(ruta_salida):
        if isinstance(obj, dict) and obj.get("type") == "run_result":
            ultimo = obj
    return ultimo


def buscar_modelo_despacho(ruta_salida):
    """Modelo que Cline registro en la salida del despacho: `((model.id, model.provider), origen)`.

    Orden de busqueda (el mas fiable primero):
      1. el ULTIMO `run_result` que traiga `model` (origen `"run_result"`; forma actual 14-dic);
      2. si no hay, el PRIMER `agent_event` con `model` (origen `"agent_event"`; salidas antiguas).

    None si ninguna fuente trae el modelo (=> procedencia UNKNOWN, nunca se asume MATCH).
    Tolerante a lineas corruptas del JSONL.
    """
    run_result = None
    for obj in _iterar_eventos_jsonl(ruta_salida):
        if isinstance(obj, dict) and obj.get("type") == "run_result" and obj.get("model") is not None:
            run_result = obj  # se queda con el ULTIMO run_result que traiga modelo
    hallado = extraer_modelo_run_result(run_result) if run_result is not None else None
    if hallado is not None:
        return hallado, "run_result"
    for obj in _iterar_eventos_jsonl(ruta_salida):
        hallado = extraer_modelo_agent_event(obj)
        if hallado is not None:
            return hallado, "agent_event"
    return None


def extraer_metricas(run_result) -> dict:
    """Metricas de uso/costo del `run_result` para el ledger (alimenta el tope de costo y la cache).

    Claves: inputTokens, cacheReadTokens, outputTokens, totalCost, iterations, durationMs,
    tasaCache (= cacheReadTokens / inputTokens, 4 decimales; None si no se puede calcular).
    Lo que no venga en el run_result queda en None (no se inventa).
    """
    rr = run_result if isinstance(run_result, dict) else {}
    uso = rr.get("usage") if isinstance(rr.get("usage"), dict) else {}
    entrada = uso.get("inputTokens")
    cache = uso.get("cacheReadTokens")
    tasa = None
    if isinstance(entrada, (int, float)) and isinstance(cache, (int, float)) and entrada > 0:
        tasa = round(cache / entrada, 4)
    return {
        "inputTokens": entrada,
        "cacheReadTokens": cache,
        "outputTokens": uso.get("outputTokens"),
        "totalCost": uso.get("totalCost"),
        "iterations": rr.get("iterations"),
        "durationMs": rr.get("durationMs"),
        "tasaCache": tasa,
    }


def _tag_desde_ruta(ruta):
    """Extrae el tag del nombre de salida de un despacho --detach (`deleg_<tag>.out.json`).

    Es el prefijo (12 hex) de la clave de idempotencia del despacho; permite reportar una
    `clave` identificable aunque el monitor solo reciba la RUTA_SALIDA.
    """
    nombre = Path(ruta).name
    prefijo, sufijo = "deleg_", ".out.json"
    if nombre.startswith(prefijo) and nombre.endswith(sufijo):
        return nombre[len(prefijo):-len(sufijo)] or None
    return None


def _ruta_hermana(ruta_salida, sufijo):
    """`deleg_<tag>.out.json` -> `deleg_<tag>.<sufijo>.json` (meta / cierre); None si no es de despacho."""
    tag = _tag_desde_ruta(ruta_salida)
    if tag is None:
        return None
    return Path(ruta_salida).with_name(f"deleg_{tag}.{sufijo}.json")


def _extras_de_tope(meta) -> dict:
    """Campos de tope/flujo/sesion que acompanan a las lineas del ledger y al cierre (si los hay)."""
    extra = {}
    if meta.get("flujo") is not None:
        extra["flujo"] = meta["flujo"]
    if meta.get("tope_usd") is not None:
        extra["tope_usd"] = meta["tope_usd"]
    if meta.get("sesion") is not None:
        extra["sesion"] = meta["sesion"]
    return extra
