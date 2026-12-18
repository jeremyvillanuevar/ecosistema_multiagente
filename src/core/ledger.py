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

from src.core import presupuesto
from src.core.eventos import _ruta_hermana, buscar_evento_done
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
ESTADOS_NO_BLOQUEANTES = ("procedencia_rechazada", "detenido_por_barrera", "fallido")

# Codigo de salida propio del rechazo de procedencia (H-7): es un FALLO DURO, no un aviso.
# 3 = omitido por idempotencia, 4 = presupuesto, 5 = procedencia rechazada,
# 6 = llave/proposito, 7 = concurrencia de workspace.
RC_PROCEDENCIA_RECHAZADA = 5
RC_CONCURRENCIA = 7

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


def ruta_lock_workspace() -> Path:
    """Ruta del lock de concurrencia de cline-cli en el workspace (aislado por env)."""
    return ruta_logs_delegacion() / "delegacion_workspace.lock.json"


def leer_ledger(panel: Path | None = None) -> list[dict]:
    """Lee las entradas validas del ledger JSONL; devuelve [] si aun no existe."""
    ruta = ruta_ledger() if panel is None else Path(panel)
    if not ruta.exists():
        return []
    registros: list[dict] = []
    try:
        with open(ruta, encoding="utf-8") as f:
            for linea in f:
                linea = linea.strip()
                if not linea:
                    continue
                try:
                    reg = json.loads(linea)
                except json.JSONDecodeError:
                    continue
                if isinstance(reg, dict):
                    registros.append(reg)
    except OSError:
        return []
    return registros


def leer_lock_workspace() -> dict | None:
    """Lee el lock de workspace si existe y es un JSON valido; None en caso contrario."""
    ruta = ruta_lock_workspace()
    if not ruta.exists():
        return None
    try:
        datos = json.loads(ruta.read_text(encoding="utf-8"))
        return datos if isinstance(datos, dict) else None
    except (OSError, json.JSONDecodeError):
        return None


def adquirir_lock_workspace(
    *, pid: int, agent_id: str, clave: str | None, salida: str | Path, ts: float | None = None
) -> Path:
    """Escribe el lock de concurrencia del workspace con el PID del hijo lanzado."""
    ruta = ruta_lock_workspace()
    ruta.parent.mkdir(parents=True, exist_ok=True)
    datos = {
        "pid": int(pid),
        "agent_id": agent_id,
        "clave": clave,
        "salida": str(salida),
        "ts": time.time() if ts is None else ts,
    }
    ruta.write_text(json.dumps(datos, ensure_ascii=False), encoding="utf-8")
    return ruta


def liberar_lock_workspace(
    *, clave: str | None = None, pid: int | None = None, forzar: bool = False
) -> bool:
    """Libera el lock si `forzar=True` o si pertenece a `clave` / `pid`."""
    ruta = ruta_lock_workspace()
    if not ruta.exists():
        return False
    if forzar:
        ruta.unlink(missing_ok=True)
        return True
    lock = leer_lock_workspace()
    if lock is None:
        ruta.unlink(missing_ok=True)
        return True
    coincide_clave = clave is not None and lock.get("clave") == clave
    coincide_pid = pid is not None and lock.get("pid") == pid
    if coincide_clave or coincide_pid:
        ruta.unlink(missing_ok=True)
        return True
    return False


def _cerrar_muerte_silenciosa(
    out_path: Path,
    *,
    clave: str | None = None,
    panel: Path | None = None,
    agent_id: str | None = None,
    pid: int | None = None,
) -> dict:
    """Cierra un despacho cuyo PID murio en silencio como `fallido` (`muerte_silenciosa_sin_done`)."""
    ruta_meta = _ruta_hermana(out_path, "meta")
    ruta_cierre = _ruta_hermana(out_path, "cierre") or out_path.with_suffix(".cierre.json")
    meta: dict = {}
    if ruta_meta is not None and ruta_meta.exists():
        try:
            crudo = json.loads(ruta_meta.read_text(encoding="utf-8"))
            if isinstance(crudo, dict):
                meta = crudo
        except (OSError, json.JSONDecodeError):
            meta = {}
    clave_real = clave or meta.get("clave")
    panel_real = Path(panel) if panel is not None else (
        Path(meta["panel"]) if meta.get("panel") else ruta_ledger()
    )
    agent_real = agent_id or meta.get("agent_id")
    pid_real = pid if pid is not None else meta.get("pid")
    cierre = {
        "estado": "fallido",
        "motivo": "muerte_silenciosa_sin_done",
        "agent_id": agent_real,
        "clave": clave_real,
        "pid": pid_real,
        "verificado": False,
    }
    if meta.get("model"):
        cierre["modelo_declarado"] = meta["model"]
    for campo in ("tope_usd", "flujo", "max_iteraciones", "sesion"):
        if meta.get(campo) is not None:
            cierre[campo] = meta[campo]
    if not ruta_cierre.exists():
        ruta_cierre.parent.mkdir(parents=True, exist_ok=True)
        ruta_cierre.write_text(json.dumps(cierre, ensure_ascii=False, indent=2), encoding="utf-8")
    if clave_real:
        extra = {
            "motivo": "muerte_silenciosa_sin_done",
            "verificado": False,
            "salida": str(out_path),
        }
        if agent_real:
            extra["agent_id"] = agent_real
        if pid_real is not None:
            extra["pid"] = pid_real
        anotar_despacho(clave_real, panel_real, estado="fallido", extra=extra)
    liberar_lock_workspace(clave=clave_real, pid=pid_real)
    return cierre


def recuperar_despacho_muerto(clave: str, panel: Path, ahora: float | None = None) -> bool:
    """Cierra como `fallido` un registro `lanzado` cuyo PID murio sin `.cierre.json` ni `done`."""
    registros = leer_ledger(panel)
    ultimo = next((r for r in reversed(registros) if r.get("clave") == clave), None)
    if ultimo is None or ultimo.get("estado") != "lanzado":
        return False
    ahora_ts = time.time() if ahora is None else ahora
    try:
        edad = ahora_ts - float(ultimo.get("ts", 0))
    except (TypeError, ValueError):
        return False
    if edad >= IDEMPOTENCIA_EN_VUELO_SEGUNDOS:
        return False
    salida_str = ultimo.get("salida")
    out_path = Path(salida_str) if salida_str else ruta_logs_delegacion() / f"deleg_{clave[:12]}.out.json"
    ruta_meta = _ruta_hermana(out_path, "meta")
    meta_pid = None
    meta_agent = None
    if ruta_meta is not None and ruta_meta.exists():
        try:
            meta = json.loads(ruta_meta.read_text(encoding="utf-8"))
            if isinstance(meta, dict):
                meta_pid = meta.get("pid")
                meta_agent = meta.get("agent_id")
        except (OSError, json.JSONDecodeError):
            pass
    pid = ultimo.get("pid") if ultimo.get("pid") is not None else meta_pid
    if pid is None or presupuesto.pid_vivo(pid):
        return False
    ruta_cierre = _ruta_hermana(out_path, "cierre")
    if (ruta_cierre is not None and ruta_cierre.exists()) or buscar_evento_done(out_path) is not None:
        return False
    _cerrar_muerte_silenciosa(
        out_path,
        clave=clave,
        panel=panel,
        agent_id=ultimo.get("agent_id") or meta_agent,
        pid=pid,
    )
    return True


def verificar_lock_workspace() -> dict | None:
    """Devuelve dict de bloqueo si hay PID vivo; si el PID murio, limpia lock y cierra huerfano."""
    lock = leer_lock_workspace()
    if lock is None:
        return None
    pid_activo = lock.get("pid")
    if pid_activo is not None and presupuesto.pid_vivo(pid_activo):
        return {
            "completado": False,
            "bloqueado_por_concurrencia": True,
            "pid_activo": pid_activo,
            "agent_id_activo": lock.get("agent_id"),
            "salida_activa": lock.get("salida"),
            "motivo": (
                "Workspace bloqueado por concurrencia: hay otro cline-cli activo "
                f"(pid_activo={pid_activo}, agent_id_activo={lock.get('agent_id')}, "
                f"salida_activa={lock.get('salida')})"
            ),
        }
    salida_str = lock.get("salida")
    if salida_str:
        out_path = Path(salida_str)
        ruta_meta = _ruta_hermana(out_path, "meta")
        ruta_cierre = _ruta_hermana(out_path, "cierre")
        if (
            ruta_meta is not None
            and ruta_meta.exists()
            and (ruta_cierre is None or not ruta_cierre.exists())
        ):
            _cerrar_muerte_silenciosa(
                out_path,
                clave=lock.get("clave"),
                agent_id=lock.get("agent_id"),
                pid=pid_activo,
            )
    liberar_lock_workspace(forzar=True)
    return None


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
