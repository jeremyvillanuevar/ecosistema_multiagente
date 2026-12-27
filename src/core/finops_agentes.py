"""Espejo del costo REAL de un despacho en `finops_log` (auditoria 14-dic, Bloque C, C3).

Motivacion (H-6): el ecosistema llevaba DOS contabilidades que no se hablaban. El ledger de
agentes (`delegacion_idempotencia.jsonl`) sabia cuanto costo cada despacho y `finops_log` solo
recibia lo que escribian el radar y el grafo genealogico. Resultado: el reporte FinOps unificado
sumaba un dinero (el ledger) y, al mismo tiempo, no veia el costo de los agentes en la base que
consulta el resto del sistema. Este modulo escribe esa fila que faltaba, con responsabilidad
unica: dado el cierre de un despacho, insertar UNA fila `sistema='agentes'` en `finops_log`.

Garantias (todas verificadas en `src/core/test_finops_agentes.py`):
    - Sin costo no se escribe nada: si `costo_usd` falta, no es numerico o es `<= 0`, se devuelve
      `None` SIN abrir la base (nunca se inventan costos).
    - No se crea la base: si el archivo de `finops_log` no existe, se avisa y no se escribe.
    - Idempotencia por `clave`: la tabla `finops_claves` (creada por `init_db.crear_tablas`) es el
      candado; dos cierres del mismo despacho dejan UNA sola fila.
    - Una sola transaccion: la `clave` y la fila de `finops_log` se confirman juntas o no se
      confirman (un fallo a mitad no quema la `clave`).
    - Fail-soft de verdad: solo se capturan `sqlite3.Error` y `OSError`; el cierre del despacho
      sigue aunque la base falle. Cualquier otra excepcion se propaga a proposito: la guardia de
      `conftest.py` lanza `BaseDatosRealTocada` (un `RuntimeError`) cuando una prueba intenta
      escribir en la base REAL, y ese error NO puede quedar silenciado.

Solo stdlib. `ahora` es inyectable para que las pruebas sean deterministas.
"""

from __future__ import annotations

import os
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from src.core import init_db
from src.core.logging_config import get_logger

logger = get_logger("FinOps")

# Lima no tiene horario de verano: offset fijo UTC-5 (misma convencion que el resto del reporte).
ZONA_LIMA = timezone(timedelta(hours=-5))
# Sistema con el que se etiquetan las filas espejo del ledger de agentes.
SISTEMA_AGENTES = "agentes"


def ruta_db_finops() -> Path:
    """Ruta de la base FinOps: `ECOSISTEMA_DB_FINOPS` si esta definida; si no, `init_db.DB_PATH`.

    Se lee en CADA llamada (no al importar): asi `monkeypatch.setenv` funciona en las pruebas y
    la base real nunca queda fijada por un import previo.
    """
    return Path(os.environ.get("ECOSISTEMA_DB_FINOPS") or init_db.DB_PATH)


def _asegurar_esquema(conexion) -> None:
    """Garantiza el esquema compartido en `conexion` delegando en `init_db.crear_tablas`."""
    init_db.crear_tablas(conexion)


def _a_float(valor):
    """float(valor) si es numerico (ni bool ni texto no numerico); None en otro caso."""
    if isinstance(valor, bool) or valor is None:
        return None
    try:
        return float(valor)
    except (TypeError, ValueError):
        return None


def _a_entero(valor) -> int:
    """Entero de tokens; `0` si no hay dato (los NULL de SQLite romperian las sumas)."""
    if isinstance(valor, bool) or valor is None:
        return 0
    try:
        return int(valor)
    except (TypeError, ValueError):
        return 0


def timestamp_lima(ahora=None) -> str:
    """ISO-8601 con offset de Lima (`-05:00`, segundos) del instante `ahora`.

    `ahora` puede ser `None` (reloj real), un epoch numerico o un `datetime`; inyectarlo es lo
    que hace deterministas las pruebas.
    """
    if ahora is None:
        momento = datetime.now(ZONA_LIMA)
    elif isinstance(ahora, datetime):
        momento = ahora if ahora.tzinfo is not None else ahora.replace(tzinfo=ZONA_LIMA)
        momento = momento.astimezone(ZONA_LIMA)
    else:
        momento = datetime.fromtimestamp(float(ahora), ZONA_LIMA)
    return momento.isoformat(timespec="seconds")


def espejar_costo_despacho(
    clave,
    agente,
    modelo,
    tokens_in=None,
    tokens_out=None,
    costo_usd=None,
    ahora=None,
):
    """Espeja la fila `sistema='agentes'` y devuelve `(fila, motivo)`.

    `fila` es el dict escrito (o `None` si no se escribio nada) y `motivo` explica **por que**
    no se escribio (`None` cuando si se escribio). P3: el motivo viaja al `.cierre.json`
    (`finops_espejado` / `finops_motivo`), asi la degradacion deja de ser invisible. Los
    motivos no llevan valores de secretos: solo la ruta de la base y el error de SQLite.
    """
    costo = _a_float(costo_usd)
    if costo is None or costo <= 0:
        return None, "sin_costo_real"  # sin costo real no hay fila: nunca se inventan costos
    ruta = ruta_db_finops()
    if not ruta.exists():
        logger.warning(
            f"No se espeja el costo del despacho '{clave}' en finops_log: la base {ruta} no existe"
        )
        return None, f"base_inexistente: {ruta}"

    sello = timestamp_lima(ahora)
    fila = {
        "clave": None if clave is None else str(clave),
        "agente": None if agente is None else str(agente),
        "modelo": None if modelo is None else str(modelo),
        "tokens_in": _a_entero(tokens_in),
        "tokens_out": _a_entero(tokens_out),
        "costo_usd": round(costo, 9),
        "timestamp_lima": sello,
    }
    try:
        conexion = sqlite3.connect(ruta)
    except (sqlite3.Error, OSError) as exc:
        logger.warning(f"No se pudo abrir finops_log ({ruta}): {exc}")
        return None, f"error_abriendo_base: {exc}"
    try:
        _asegurar_esquema(conexion)
        with conexion:  # una sola transaccion: commit si todo va bien, rollback si algo falla
            cursor = conexion.execute(
                "INSERT OR IGNORE INTO finops_claves (clave, sistema, registrado_lima) "
                "VALUES (?, ?, ?)",
                (fila["clave"], SISTEMA_AGENTES, sello),
            )
            if cursor.rowcount == 0:
                # Idempotencia: esa clave ya tenia su fila (o la esta escribiendo otro cierre).
                logger.info(f"El despacho '{fila['clave']}' ya estaba en finops_log: no se duplica")
                return None, "clave_ya_registrada"
            conexion.execute(
                "INSERT INTO finops_log "
                "(timestamp_lima, sistema, agente, modelo, tokens_in, tokens_out, costo_usd) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    sello,
                    SISTEMA_AGENTES,
                    fila["agente"],
                    fila["modelo"],
                    fila["tokens_in"],
                    fila["tokens_out"],
                    fila["costo_usd"],
                ),
            )
    except (sqlite3.Error, OSError) as exc:
        logger.warning(f"No se pudo espejar el costo del despacho '{clave}' en finops_log: {exc}")
        return None, f"error_escribiendo: {exc}"
    finally:
        conexion.close()
    return fila, None


def registrar_costo_despacho(
    clave,
    agente,
    modelo,
    tokens_in=None,
    tokens_out=None,
    costo_usd=None,
    ahora=None,
):
    """Inserta la fila `sistema='agentes'` del despacho `clave` en `finops_log`.

    Devuelve el dict de lo escrito (`clave`, `agente`, `modelo`, `tokens_in`, `tokens_out`,
    `costo_usd`, `timestamp_lima`) o `None` si no se escribio nada: sin costo, base inexistente,
    `clave` ya registrada o error de SQLite/OS (fail-soft). Nunca lanza por esas causas.

    Envoltorio compatible de `espejar_costo_despacho` (que ademas dice el motivo).
    """
    fila, _motivo = espejar_costo_despacho(
        clave,
        agente,
        modelo,
        tokens_in=tokens_in,
        tokens_out=tokens_out,
        costo_usd=costo_usd,
        ahora=ahora,
    )
    return fila
