"""Persistencia del despacho: ledger de idempotencia y alertas locales de procedencia.

Responsabilidad unica: lo que un despacho DEJA ESCRITO en disco para no repetirse y para dejar
rastro. Por un lado el ledger append-only de claves de idempotencia (JSONL en `logs/`), con su TTL
de 300 s y su ventana corta de "en vuelo" que evita que un despacho interrumpido envenene el
registro. Por otro, las alertas LOCALES de procedencia rechazada (H-7): un JSONL local por despacho,
sin red, sin Telegram y sin correo.

Esta separado porque la idempotencia es estado en disco, no ejecucion: el cortacircuito y el
monitoreo funcionan sin ella, y las pruebas la aislan con `ECOSISTEMA_DELEGATION_LEDGER` y
`ECOSISTEMA_DELEGATION_LOGS_DIR` sin lanzar procesos ni tocar `logs/`.

Lo usan `delegacion` (fachada), `sesion_raiz` (su propio ledger) y `presupuesto`, que lee el mismo
JSONL para el gasto acumulado por flujo.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path

from src.core.logging_config import get_logger

# Raiz del proyecto (ledger.py esta en src/core/)
_ROOT = Path(__file__).resolve().parents[2]

logger = get_logger("Delegacion")


# --- Idempotencia de despacho (anti-duplicados) ---
# Misma consulta al mismo rol dentro de la ventana TTL no se vuelve a despachar.
# El cortacircuito limita la PROFUNDIDAD; esto limita los DUPLICADOS del nivel raiz.
# Ledger append-only (jsonl) en logs/.
_ENV_LEDGER = "ECOSISTEMA_DELEGATION_LEDGER"
_LEDGER_DEFAULT = _ROOT / "logs" / "delegacion_idempotencia.jsonl"
IDEMPOTENCIA_TTL_SEGUNDOS = 300
# Ventana corta de "en vuelo": un despacho lanzado en segundo plano (estado="lanzado")
# bloquea duplicados solo mientras corre. Asi un despacho INTERRUMPIDO no envenena el
# ledger 300s (fallo observado: "timeout del shell + despacho omitido").
IDEMPOTENCIA_EN_VUELO_SEGUNDOS = 90

# Estados de cierre que cuentan como despacho COMPLETADO (y por tanto anotado en el ledger):
# procedencia verificada (MATCH) o exito sin fuente de modelo (UNKNOWN -> no verificado).
ESTADOS_COMPLETADOS = ("completado", "completado_no_verificado")

# Estados que se anotan en el ledger pero NO bloquean la idempotencia: un rechazo de procedencia
# o un alto de la barrera F2 NO es un exito (no se marca completado), pero tampoco debe impedir
# reintentar el despacho de inmediato: la linea queda como rastro de auditoria y costo.
ESTADOS_NO_BLOQUEANTES = ("procedencia_rechazada", "detenido_por_barrera")

# Codigo de salida propio del rechazo de procedencia (H-7): es un FALLO DURO, no un aviso.
# 3 = despacho omitido por idempotencia, 4 = bloqueado por presupuesto, 5 = procedencia rechazada.
RC_PROCEDENCIA_RECHAZADA = 5

# Directorio de salida de despachos en segundo plano (override por env para tests).
_ENV_LOGS_DIR = "ECOSISTEMA_DELEGATION_LOGS_DIR"


def ruta_logs_delegacion() -> Path:
    """Directorio donde el modo detach deja la salida del hijo (override por env)."""
    return Path(os.environ.get(_ENV_LOGS_DIR, str(_ROOT / "logs")))


def ruta_alertas() -> Path:
    """Archivo de alertas LOCALES de despachos (`alertas_despachos.jsonl`).

    Vive en el mismo directorio que las salidas de los despachos, asi que el override
    `ECOSISTEMA_DELEGATION_LOGS_DIR` que ya usan las pruebas lo mantiene hermetico.
    """
    return ruta_logs_delegacion() / "alertas_despachos.jsonl"


def ruta_ledger() -> Path:
    """Ruta del ledger de idempotencia (override por env para tests/entornos)."""
    return Path(os.environ.get(_ENV_LEDGER, str(_LEDGER_DEFAULT)))


def clave_idempotencia(agent_id: str, task: str) -> str:
    """Clave estable de despacho: misma (rol, tarea) => misma clave."""
    return hashlib.sha256(f"{agent_id}\x00{task}".encode()).hexdigest()


def despacho_reciente(clave: str, panel: Path, ahora: float | None = None) -> bool:
    """True si `clave` ya se COMPLETO (o esta en vuelo) dentro de su ventana.

    Un despacho solo bloquea a los duplicados cuando consta COMPLETADO (TTL normal).
    Un despacho en vuelo (estado="lanzado", p.ej. un hijo en segundo plano) bloquea
    solo durante la ventana corta de re-entrada. Asi un despacho INTERRUMPIDO no
    envenena el ledger: permite reintentar (corrige "timeout + despacho omitido").

    Manda el ULTIMO registro de la clave (el estado VIGENTE): sin eso, la linea "lanzado"
    del lanzamiento original seguiria bloqueando 90 s aunque despues se hubiera anotado un
    rechazo, y el reintento inmediato que exige H-7 quedaria frenado.
    Los estados de `ESTADOS_NO_BLOQUEANTES` (procedencia rechazada) se anotan pero NO
    bloquean: no son un exito, solo un rastro para la auditoria.
    """
    if not panel.exists():
        return False
    ahora = time.time() if ahora is None else ahora
    ultimo = None
    try:
        with open(panel, encoding="utf-8") as f:
            for linea in f:
                try:
                    registro = json.loads(linea)
                except json.JSONDecodeError:
                    continue
                if registro.get("clave") == clave:
                    ultimo = registro
    except OSError:
        return False
    if ultimo is None or ultimo.get("estado") in ESTADOS_NO_BLOQUEANTES:
        return False
    try:
        edad = ahora - float(ultimo.get("ts", 0))
    except (TypeError, ValueError):
        return False
    if ultimo.get("estado") == "lanzado":
        return edad < IDEMPOTENCIA_EN_VUELO_SEGUNDOS
    return edad < IDEMPOTENCIA_TTL_SEGUNDOS


def anotar_despacho(
    clave: str, panel: Path, ahora: float | None = None, estado: str = "completado", extra: dict | None = None
) -> None:
    """Registra la clave en el ledger append-only (con su estado).

    estado="completado": despacho que termino con exito (bloquea duplicados por TTL).
    estado="lanzado": despacho en segundo plano aun en vuelo (bloqueo corto).
    `extra`: campos adicionales (p.ej. metricas de uso/costo y procedencia al cerrar un despacho).
    """
    ahora = time.time() if ahora is None else ahora
    panel.parent.mkdir(parents=True, exist_ok=True)
    registro = {"clave": clave, "ts": ahora, "estado": estado}
    if extra:
        registro.update({k: v for k, v in extra.items() if k not in registro})
    with open(panel, "a", encoding="utf-8") as f:
        f.write(json.dumps(registro, ensure_ascii=False) + "\n")


def registrar_alerta_procedencia(cierre) -> Path | None:
    """Deja UNA linea de alerta LOCAL por cada procedencia rechazada (H-7).

    Antes, un MISMATCH solo producia un `logger.error`: el hijo ya habia gastado tokens y
    escrito archivos y nadie se enteraba. La alerta es **local** (un JSONL append en
    `ruta_alertas()`): nada de red, Telegram ni correo.

    Nunca tumba el cierre: si la escritura falla (permisos, ruta imposible, disco lleno),
    se avisa con `logger.warning` y se devuelve `None`.
    """
    ruta = None
    try:
        ruta = ruta_alertas()
        ruta.parent.mkdir(parents=True, exist_ok=True)
        cierre = cierre or {}
        registro = {
            "ts": time.time(),
            "tipo": "procedencia_rechazada",
            "estado": cierre.get("estado"),
            "agent_id": cierre.get("agent_id"),
            "clave": cierre.get("clave"),
            "procedencia": cierre.get("procedencia"),
            "modelo_declarado": cierre.get("modelo_declarado"),
            "modelo_cline": cierre.get("modelo_cline"),
            "provider_cline": cierre.get("provider_cline"),
            "costo_usd": cierre.get("costo_usd", cierre.get("totalCost")),
            "verificado": False,
            "aviso_telegram": cierre.get("aviso_telegram") or "desactivado",
        }
        with open(ruta, "a", encoding="utf-8") as f:
            f.write(json.dumps(registro, ensure_ascii=False) + "\n")
        return ruta
    except OSError as exc:
        logger.warning(f"No se pudo registrar la alerta de procedencia en {ruta}: {exc}")
        return None
