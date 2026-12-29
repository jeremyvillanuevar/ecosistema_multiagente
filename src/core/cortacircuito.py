"""Cortacircuito de delegacion: tope de anidamiento del arbol de despacho y entorno del hijo.

Responsabilidad unica: decidir si un agente puede volver a delegar y preparar el entorno del
proceso hijo. El orquestador raiz despacha en profundidad 0; el hijo recibe la profundidad
incrementada en su entorno (`ECOSISTEMA_DELEGATION_DEPTH`) y, si intenta despachar mas alla de
`MAX_DEPTH`, se BLOQUEA (fail-closed) con `DelegacionBloqueadaError`: el arbol no crece sin cota.

Esta separado porque es una politica de seguridad, no de ejecucion: `runner` la consulta antes de
construir el comando y `monitor` la usa para el entorno del vigilante, sin que ninguno de los dos
arrastre el ledger, el cierre ni el monitoreo. No registra nada en el log (no tiene logger): quien
bloquea es `runner`, que es el que conoce el rol afectado. Lo usan `runner`, `monitor` y la fachada
`delegacion`.
"""

from __future__ import annotations

import os

# --- Cortacircuito de delegacion (anti-"tormenta de spawns") ---
# El orquestador raiz despacha en profundidad 0; el hijo recibe la profundidad
# incrementada en su entorno. Si un agente intenta despachar mas alla de
# MAX_DEPTH, se BLOQUEA (fail-closed): el arbol de despacho no crece sin cota.
_ENV_PROFUNDIDAD = "ECOSISTEMA_DELEGATION_DEPTH"
# Rol que corre en el proceso hijo: lo consume `fronteras_roles` (matriz de escritura por rol)
# para que el hook PreToolUse sepa QUIEN esta editando y pueda bloquear fuera de su frontera.
_ENV_ROL = "ECOSISTEMA_ROL_ACTUAL"
MAX_DEPTH = 1


class DelegacionBloqueadaError(RuntimeError):
    """Cortacircuito de delegacion: re-entrada por encima de MAX_DEPTH (fail-closed)."""


def profundidad_actual() -> int:
    """Profundidad de anidamiento actual (env ECOSISTEMA_DELEGATION_DEPTH)."""
    try:
        return int(os.environ.get(_ENV_PROFUNDIDAD, "0"))
    except ValueError:
        return 0


def entorno_hijo(profundidad: int | None = None, rol: str | None = None) -> dict:
    """Entorno para el hijo con la profundidad incrementada (cortacircuito).

    Fuerza E/S UTF-8 en el hijo (`PYTHONUTF8`/`PYTHONIOENCODING`): el hijo y sus nietos no
    deben repetir el `UnicodeEncodeError` cp1252 de Windows.

    Si se conoce el `rol` del hijo se publica en `ECOSISTEMA_ROL_ACTUAL`: es la unica forma de
    que el hook `PreToolUse` (proceso aparte) sepa que rol esta editando y aplique la matriz de
    fronteras (`src/core/fronteras_roles.py`). Sin rol (p.ej. el vigilante de presupuesto) la
    variable no se publica y no hay frontera que aplicar.
    """
    base = profundidad_actual() if profundidad is None else profundidad
    entorno = {
        **os.environ,
        _ENV_PROFUNDIDAD: str(base + 1),
        "PYTHONUTF8": "1",
        "PYTHONIOENCODING": "utf-8",
    }
    if rol:
        entorno[_ENV_ROL] = str(rol).strip().lower()
    return entorno
