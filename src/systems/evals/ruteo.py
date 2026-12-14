"""Capa 1 del banco: ruteo determinista (sin LLM, sin red, sin costo).

Llama directamente a `src.core.enrutador.enrutar` y compara con el rol esperado del
dataset. No usa Cline ni ningun modelo: el ruteo real es TF-IDF local.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

from src.core.enrutador import cargar_registro, enrutar, roles_enrutables

DIR_EVALS = Path(__file__).resolve().parent
RUTA_CASOS = DIR_EVALS / "casos.json"
RUTA_CONFIG = DIR_EVALS / "config_evals.json"

TIPOS = ("ruteo", "tarea")


class DatasetError(ValueError):
    """El dataset del banco no tiene la forma esperada."""


def cargar_casos(ruta: Path | None = None) -> list[dict]:
    """Lee el dataset (`{"casos": [...]}` o una lista directa) y devuelve la lista de casos."""
    with open(ruta or RUTA_CASOS, encoding="utf-8") as f:
        datos = json.load(f)
    casos = datos.get("casos") if isinstance(datos, dict) else datos
    if not isinstance(casos, list) or not casos:
        raise DatasetError(f"El dataset {ruta or RUTA_CASOS} no contiene una lista de casos.")
    return casos


def casos_de(casos: list[dict], tipo: str) -> list[dict]:
    """Casos de un tipo (`ruteo` | `tarea`), conservando el orden del archivo."""
    return [caso for caso in casos if caso.get("tipo") == tipo]


def roles_del_ssot() -> list[str]:
    """Roles registrados y enrutables del SSOT (los unicos `rol_esperado` validos)."""
    return sorted(roles_enrutables(cargar_registro()))


def evaluar_ruteo(casos: list[dict], enrutar: Callable[[str], object] = enrutar) -> dict:
    """Evalua la capa 1: por caso, rol decidido/metodo/confianza/ok; totales y misroutes.

    `enrutar` es inyectable para las pruebas (nunca se llama a la red).
    """
    resultados = []
    for caso in casos_de(casos, "ruteo"):
        decision = enrutar(caso["consulta"])
        rol_obtenido = getattr(decision, "rol", None)
        resultados.append(
            {
                "id": caso["id"],
                "consulta": caso["consulta"],
                "esperado": caso["rol_esperado"],
                "obtenido": rol_obtenido,
                "metodo": getattr(decision, "metodo", None),
                "confianza": round(float(getattr(decision, "confianza", 0.0) or 0.0), 4),
                "ok": rol_obtenido == caso["rol_esperado"],
            }
        )
    total = len(resultados)
    aciertos = sum(1 for r in resultados if r["ok"])
    misroutes = [
        {k: r[k] for k in ("id", "consulta", "esperado", "obtenido", "metodo", "confianza")}
        for r in resultados
        if not r["ok"]
    ]
    return {
        "resultados": resultados,
        "aciertos": aciertos,
        "total": total,
        "exactitud": round(aciertos / total, 4) if total else 0.0,
        "misroutes": misroutes,
        "aciertos_por_fallback": sum(
            1 for r in resultados if r["ok"] and r["metodo"] == "fallback"
        ),
    }
