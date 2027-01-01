"""Continuacion de cascada detached y propagacion de trazabilidad en cierres y monitor.

Responsabilidad unica: dado un cierre de despacho detached bajo `politica=cascada`, evaluar si
corresponde lanzar el siguiente paso de la cascada (idempotente via `continuacion_lanzada` en
`.cascada.json`), persistir el resultado en `.cierre.json` y propagar los campos de trazabilidad
entre `cierre`, `monitor` y `monitor_desacoplado`.

Se extrajo de `cierre.py` y `monitor.py` para mantener ambos modulos por debajo del limite de
500 lineas del despacho sin cambiar el comportamiento ni las firmas publicas.
"""

from __future__ import annotations

import json
from pathlib import Path

from src.core import bolsas_motores
from src.core.ledger import ESTADOS_COMPLETADOS

CAMPOS_CASCADA = (
    "cascada_continuada",
    "nuevo_despacho",
    "escalar",
    "corte_cascada",
    "cascada_motivo",
)
CAMPOS_CASCADA_COMPACTO = (
    "cascada_continuada",
    "escalar",
    "corte_cascada",
    "cascada_motivo",
)


def propagar_campos_cascada(
    destino: dict, origen: dict | None, *, incluir_nuevo: bool = True
) -> None:
    """Propaga trazabilidad de continuacion/corte de cascada detached desde `origen`."""
    if not isinstance(origen, dict):
        return
    campos = CAMPOS_CASCADA if incluir_nuevo else CAMPOS_CASCADA_COMPACTO
    for campo in campos:
        if origen.get(campo) is not None:
            destino[campo] = origen[campo]


def aplicar_continuacion_cascada(
    ruta_salida,
    cierre: dict | None,
    ruta_cierre: Path | None,
    *,
    continuar_cascada: bool,
    lanzar_fn=None,
) -> dict | None:
    """Si un despacho detached bajo `cascada` cerro fallido, evalua/continua la cascada."""
    if not continuar_cascada or not isinstance(cierre, dict):
        return cierre
    if cierre.get("estado") in ESTADOS_COMPLETADOS:
        return cierre
    if cierre.get("cascada_evaluada") or isinstance(cierre.get("cascada_continuada"), dict):
        return cierre
    if bolsas_motores.cargar_contexto_cascada(ruta_salida) is None:
        return cierre
    cont = bolsas_motores.continuar_cascada_detached(
        ruta_salida,
        cierre=cierre,
        lanzar_fn=lanzar_fn,
    )
    cierre["cascada_evaluada"] = True
    cierre["cascada_motivo"] = cont.get("motivo")
    if cont.get("continuado") and isinstance(cont.get("nuevo_despacho"), dict):
        nuevo = cont["nuevo_despacho"]
        sel_sig = (
            cont.get("seleccion_siguiente")
            if isinstance(cont.get("seleccion_siguiente"), dict)
            else {}
        )
        cierre["cascada_continuada"] = {
            "salida": nuevo.get("salida"),
            "clave": nuevo.get("clave"),
            "pid": nuevo.get("pid"),
            "bolsa_id": nuevo.get("bolsa_id") or sel_sig.get("bolsa_id"),
            "model": nuevo.get("model") or sel_sig.get("model"),
            "completado": bool(nuevo.get("completado")),
            "estado": nuevo.get("estado"),
            "motivo": cont.get("motivo"),
        }
        cierre["nuevo_despacho"] = nuevo
    elif cont.get("motivo") == "ya_continuado" and isinstance(cont.get("nuevo_despacho"), dict):
        cierre["cascada_continuada"] = dict(cont["nuevo_despacho"])
    else:
        if cont.get("escalar"):
            cierre["escalar"] = True
        if cont.get("corte_cascada"):
            cierre["corte_cascada"] = cont["corte_cascada"]
        if cont.get("motivo_clasificado") and not cierre.get("motivo_clasificado"):
            cierre["motivo_clasificado"] = cont["motivo_clasificado"]
    if ruta_cierre is not None:
        cierre_disco = {k: v for k, v in cierre.items() if k != "nuevo_despacho"}
        try:
            ruta_cierre.write_text(
                json.dumps(cierre_disco, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except OSError:
            pass
    return cierre
