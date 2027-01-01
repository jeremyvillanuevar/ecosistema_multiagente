"""Lock de concurrencia del workspace (un solo `cline-cli` a la vez) y ruta de `logs/`.

Responsabilidad unica: decidir QUIEN puede despachar ahora mismo. El lock es un JSON de una
linea en `logs/delegacion_workspace.lock.json` (o en `ECOSISTEMA_DELEGATION_LOGS_DIR`) con el
`pid`, el rol, la clave de idempotencia y la salida del despacho que lo tiene.

Esta separado de `ledger` porque son dos estados distintos: el ledger es *memoria* (que ya se
hizo, para no repetirlo) y el lock es *exclusion mutua* (quien puede correr ahora). Se extrajo
para dejar `ledger.py` por debajo del limite de 500 lineas del repo, sin cambiar comportamiento:
`ledger` reexporta estos nombres publicos y los consumidores (`delegacion`, `runner`, `cierre`,
`monitor`) siguen importando igual.

Reglas de concurrencia que implementa (con prueba en `test_lock_concurrencia.py`):

- La creacion es exclusiva (`O_CREAT|O_EXCL`): dos despachos no pueden pasar el chequeo a la vez.
- Un lock con `pid` VIVO es bloqueo duro (`WorkspaceOcupadoError` -> `RC_CONCURRENCIA`).
- Un lock con `pid` MUERTO (huerfano) se toma con *takeover* atomico (temporal + `os.replace`).
- La liberacion es compare-and-delete por `clave` **y** `pid`: nunca se borra el lock ajeno.

No lee `.env` ni variables de entorno salvo la ruta de `logs/` (aislada en pruebas).
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

from src.core import presupuesto

# Raiz del proyecto (este modulo esta en src/core/)
_ROOT = Path(__file__).resolve().parents[2]

# Codigo de salida propio de la concurrencia de workspace (lo comparten runner y la fachada).
RC_CONCURRENCIA = 7

# Directorio de salida de despachos en segundo plano (override por env para tests).
_ENV_LOGS_DIR = "ECOSISTEMA_DELEGATION_LOGS_DIR"


def ruta_logs_delegacion() -> Path:
    """Directorio donde el modo detach deja la salida del hijo (override por env)."""
    return Path(os.environ.get(_ENV_LOGS_DIR, str(_ROOT / "logs")))


def ruta_lock_workspace() -> Path:
    """Ruta del lock de concurrencia de cline-cli en el workspace (aislado por env)."""
    return ruta_logs_delegacion() / "delegacion_workspace.lock.json"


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


class WorkspaceOcupadoError(RuntimeError):
    """El lock del workspace lo tiene OTRO proceso vivo: el despacho no puede continuar.

    Se lanza desde `adquirir_lock_workspace` cuando la creacion exclusiva falla y el `pid`
    del lock sigue vivo. El `runner` la traduce a `RC_CONCURRENCIA` matando el hijo perdedor.
    """

    def __init__(self, lock: dict | None = None, motivo: str | None = None):
        self.lock = lock if isinstance(lock, dict) else {}
        self.motivo = motivo or motivo_bloqueo_workspace(self.lock)
        super().__init__(self.motivo)

    @property
    def pid_activo(self):
        """PID del lock ajeno (None si no se pudo leer)."""
        return self.lock.get("pid")


def motivo_bloqueo_workspace(lock: dict) -> str:
    """Texto unico del bloqueo por concurrencia (lo comparten el lock y el runner)."""
    pid = lock.get("pid")
    return (
        "Workspace bloqueado por concurrencia: hay otro cline-cli activo "
        f"(pid_activo={pid}, agent_id_activo={lock.get('agent_id')}, "
        f"salida_activa={lock.get('salida')})"
    )


def _contenido_lock(
    *, pid: int, agent_id: str, clave: str | None, salida: str | Path, ts: float | None
) -> str:
    """JSON del lock (una sola linea) listo para escribir."""
    datos = {
        "pid": int(pid),
        "agent_id": agent_id,
        "clave": clave,
        "salida": str(salida),
        "ts": time.time() if ts is None else ts,
    }
    return json.dumps(datos, ensure_ascii=False)


def _takeover_lock(ruta: Path, contenido: str) -> None:
    """Publica el lock de un despacho huerfano: temporal en el mismo directorio + `os.replace`.

    `os.replace` es atomico en el mismo volumen: nadie puede leer un lock a medio escribir.
    """
    temporal = ruta.with_name(f"{ruta.name}.{os.getpid()}.tmp")
    with open(temporal, "w", encoding="utf-8") as archivo:
        archivo.write(contenido)
    os.replace(temporal, ruta)


def _es_json_valido(texto: str) -> bool:
    """True si `texto` es un objeto JSON (el lock esta completo)."""
    try:
        return isinstance(json.loads(texto), dict)
    except json.JSONDecodeError:
        return False


def _leer_lock_ocupado(ruta: Path, espera_total: float = 0.25, intervalo: float = 0.02) -> dict | None:
    """Lee el lock ajeno esperando a que su duenio acabe de escribirlo.

    La creacion es exclusiva (`O_EXCL`) y el contenido se escribe DESPUES: entre ambos pasos
    el archivo existe vacio. Sin esta espera, el perdedor de la carrera leeria un JSON vacio,
    lo tomaria por huerfano y haria takeover (dos duenios del lock). Si tras la espera el
    archivo sigue vacio o ilegible, se considera huerfano: el creador murio a medio escribir.
    """
    limite = time.monotonic() + espera_total
    while True:
        lock = leer_lock_workspace()
        if lock is not None:
            return lock
        try:
            crudo = ruta.read_text(encoding="utf-8")
        except OSError:
            crudo = ""
        if crudo.strip() and not _es_json_valido(crudo):
            return None  # contenido corrupto (no transitorio): se puede tomar
        if time.monotonic() >= limite:
            return None
        time.sleep(intervalo)


def adquirir_lock_workspace(
    *, pid: int, agent_id: str, clave: str | None, salida: str | Path, ts: float | None = None
) -> Path:
    """Crea el lock de concurrencia del workspace de forma ATOMICA y exclusiva.

    Antes se escribia con `write_text`: dos despachos podian pasar la comprobacion y escribir
    el lock a la vez (incidente 13:34:40 con dos `cline-cli` en paralelo). Ahora la creacion
    es exclusiva (`O_CREAT|O_EXCL`): si el archivo ya existe, se LEE el lock y se comprueba el
    `pid`; solo si ese proceso ya murio se hace *takeover* (temporal + `os.replace`).

    Lanza `WorkspaceOcupadoError` si el lock lo tiene un proceso VIVO: el llamador debe abortar
    con `RC_CONCURRENCIA` y matar el hijo que acaba de lanzar.
    """
    ruta = ruta_lock_workspace()
    ruta.parent.mkdir(parents=True, exist_ok=True)
    contenido = _contenido_lock(pid=pid, agent_id=agent_id, clave=clave, salida=salida, ts=ts)
    try:
        descriptor = os.open(ruta, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        lock = _leer_lock_ocupado(ruta)
        pid_previo = (lock or {}).get("pid")
        if pid_previo is not None and presupuesto.pid_vivo(pid_previo):
            raise WorkspaceOcupadoError(lock) from None
        # Lock huerfano (pid muerto) o ilegible: takeover atomico.
        _takeover_lock(ruta, contenido)
        return ruta
    except OSError as exc:
        raise WorkspaceOcupadoError(None, f"No se pudo crear el lock {ruta}: {exc}") from exc
    try:
        os.write(descriptor, contenido.encode("utf-8"))
    finally:
        os.close(descriptor)
    return ruta


def _coincide_lock(lock: dict, *, clave: str | None = None, pid: int | None = None) -> bool:
    """True si TODOS los criterios informados coinciden con el lock (nunca OR)."""
    criterios = []
    if clave is not None:
        criterios.append(lock.get("clave") == clave)
    if pid is not None:
        criterios.append(lock.get("pid") == pid)
    return bool(criterios) and all(criterios)


def _huella_lock(lock: dict) -> tuple:
    """Identidad del lock leido: (clave, pid, ts). Sirve para comparar antes de borrar."""
    return (lock.get("clave"), lock.get("pid"), lock.get("ts"))


def liberar_lock_identico(lock: dict | None) -> bool:
    """Borra el lock SOLO si el archivo sigue conteniendo exactamente el lock leido.

    Es el compare-and-delete de la limpieza de huerfanos: antes se hacia
    `liberar_lock_workspace(forzar=True)`, que borraba el lock de CUALQUIERA aunque otro
    proceso lo hubiera tomado entre la lectura y el borrado.
    """
    if not isinstance(lock, dict):
        return False
    actual = leer_lock_workspace()
    if actual is None or _huella_lock(actual) != _huella_lock(lock):
        return False
    ruta_lock_workspace().unlink(missing_ok=True)
    return True


def liberar_lock_workspace(
    *, clave: str | None = None, pid: int | None = None, forzar: bool = False
) -> bool:
    """Libera el lock solo si es NUESTRO (compare-and-delete por `clave` Y `pid`).

    Antes bastaba con que coincidiera `clave` **o** `pid` (OR): un cierre podia borrar el lock
    de otro despacho vivo. Ahora se exige que coincidan TODOS los criterios informados; si no
    se informa ninguno, no se borra nada. `forzar=True` queda como recuperacion manual
    (ninguna ruta de produccion lo usa: la limpieza de huerfanos pasa por `liberar_lock_identico`).
    """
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
    if not _coincide_lock(lock, clave=clave, pid=pid):
        return False
    ruta.unlink(missing_ok=True)
    return True


def verificar_lock_workspace() -> dict | None:
    """Devuelve dict de bloqueo si hay PID vivo; si el PID murio, limpia lock y cierra huerfano."""
    # Import perezoso a proposito: `ledger` importa este modulo a nivel de modulo, asi que un
    # import arriba crearia un ciclo real (y romperia el orden de carga de `runner`).
    from src.core.cierre import cerrar_despacho
    from src.core.eventos import _ruta_hermana, buscar_evento_done
    from src.core.ledger import _cerrar_muerte_silenciosa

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
            "motivo": motivo_bloqueo_workspace(lock),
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
            if buscar_evento_done(out_path) is not None:
                cerrar_despacho(out_path, gracia=0.0, continuar_cascada=False)
            else:
                _cerrar_muerte_silenciosa(
                    out_path,
                    clave=lock.get("clave"),
                    agent_id=lock.get("agent_id"),
                    pid=pid_activo,
                )
    # Compare-and-delete: se borra SOLO el lock que se acaba de leer (nunca el de otro
    # proceso que lo haya tomado en medio, como hacia el viejo `forzar=True`).
    liberar_lock_identico(lock)
    return None
