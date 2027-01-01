"""Cola en disco del buzon de ordenes (S2.30): una sola cola, idempotente, en SQLite.

Motivacion: las ordenes que Jeremy manda al ecosistema (por Telegram en la parte 2, por consola
desde ya) se perdian si el proceso que las atendia no estaba vivo: no habia donde dejarlas
escritas, ni forma de no repetir la misma orden, ni registro de cuanto costo atenderla. Este
modulo es SOLO el almacenamiento y su API: no despacha, no habla con Telegram y no abre procesos.

Decisiones que se sostienen solas:
- **Ruta propia y resuelta en cada llamada** (`ECOSISTEMA_DB_BUZON` -> `shared/db/buzon_ordenes.db`).
  Resolverla por FUNCION (no al importar) permite que una prueba la redirija con `monkeypatch` sin
  tocar la base real: `conftest.py` la manda a un temporal de sesion y ademas intercepta cualquier
  `sqlite3.connect` que apunte a `shared/db/`.
- **Idempotencia por `clave` UNIQUE** (`tg:<update_id>` en Telegram, `cli:<sha256(origen|texto)>` en
  la consola): reencolar la misma orden NO duplica; `encolar` devuelve la orden existente con
  `creada=False`. `update_id` lleva ademas un indice unico PARCIAL (NULL permitido) porque un mismo
  mensaje de Telegram puede llegar con otra clave y no debe procesarse dos veces.
- **Sin hilos ni demonios**: un proceso a la vez (lo garantiza el lock de `buzon_ordenes`) y una
  orden a la vez (`tomar_siguiente` marca `en_proceso`).
- **Fechas en hora de Lima** con `timespec="seconds"` e ISO-8601 con offset: la fecha del dia se
  lee del propio texto (`substr(cerrada, 1, 10)`), asi `gasto_del_dia` no depende de la zona
  horaria del proceso que consulta.
"""

from __future__ import annotations

import hashlib
import os
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path

from src.core.qa_verificador import redactar_linea
from src.core.tiempo_lima import ZONA_LIMA

# Raiz del proyecto (buzon_cola.py esta en src/core/)
_ROOT = Path(__file__).resolve().parents[2]

# Variable de entorno que resuelve la base (las pruebas la redirigen; la real no se toca).
_ENV_DB = "ECOSISTEMA_DB_BUZON"
_DB_DEFAULT = _ROOT / "shared" / "db" / "buzon_ordenes.db"

# Estados de una orden. `pendiente` la espera, `en_proceso` la tiene el bucle, y las tres
# terminales (`cerrada`, `error`, `bloqueada`) llevan `cerrada` con la hora de Lima.
PENDIENTE = "pendiente"
EN_PROCESO = "en_proceso"
CERRADA = "cerrada"
ERROR = "error"
BLOQUEADA = "bloqueada"
ESTADOS = (PENDIENTE, EN_PROCESO, CERRADA, ERROR, BLOQUEADA)

# Solo una orden TERMINAL se puede reabrir con `forzar=True` (nunca se duplica una fila).
_ESTADOS_REABRIBLES = frozenset({CERRADA, ERROR, BLOQUEADA})

_ESQUEMA = """
CREATE TABLE IF NOT EXISTS ordenes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    clave TEXT NOT NULL UNIQUE,
    origen TEXT NOT NULL,
    update_id INTEGER,
    chat_id TEXT,
    rol TEXT,
    texto TEXT NOT NULL,
    estado TEXT NOT NULL,
    detalle TEXT,
    respuesta TEXT,
    costo_usd REAL NOT NULL DEFAULT 0.0,
    pid INTEGER,
    salida TEXT,
    creada TEXT NOT NULL,
    actualizada TEXT NOT NULL,
    cerrada TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_ordenes_update_id
    ON ordenes(update_id) WHERE update_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS ix_ordenes_estado ON ordenes(estado, id);
"""


# --------------------------------------------------------------------------- ruta y conexion


def ruta_db() -> Path:
    """Ruta de la base de la cola (`ECOSISTEMA_DB_BUZON`, o `shared/db/buzon_ordenes.db`).

    Se resuelve en CADA llamada a proposito: asi una prueba puede apuntarla a `tmp_path` con
    `monkeypatch.setenv` sin que el modulo la haya fijado al importarse.
    """
    return Path(os.environ.get(_ENV_DB) or _DB_DEFAULT)


def conectar(ruta=None) -> sqlite3.Connection:
    """Conexion a la cola, con el esquema garantizado (idempotente) y filas tipo dict.

    `timeout=5` es el default de sqlite3 y aqui basta: solo un proceso usa la cola a la vez (el
    lock de `buzon_ordenes`), asi que un bloqueo largo solo puede venir de una lectura concurrente
    de `estado`. Sin WAL: la cola escribe poco y WAL dejaria `-wal`/`-shm` junto a la base real.
    """
    destino = Path(ruta) if ruta is not None else ruta_db()
    destino.parent.mkdir(parents=True, exist_ok=True)
    conexion = sqlite3.connect(str(destino), timeout=5)
    conexion.row_factory = sqlite3.Row
    conexion.executescript(_ESQUEMA)
    conexion.commit()
    return conexion


# ----------------------------------------------------------------------------------- fechas


def _a_lima(ahora=None) -> datetime:
    """`datetime` de Lima a partir de `ahora` (None = reloj real, `datetime` o epoch)."""
    if ahora is None:
        return datetime.now(ZONA_LIMA)
    if isinstance(ahora, datetime):
        return (
            ahora.replace(tzinfo=ZONA_LIMA) if ahora.tzinfo is None else ahora.astimezone(ZONA_LIMA)
        )
    return datetime.fromtimestamp(float(ahora), ZONA_LIMA)


def iso_lima(ahora=None) -> str:
    """Marca de tiempo ISO-8601 en hora de Lima, con segundos (formato estable de la tabla)."""
    return _a_lima(ahora).isoformat(timespec="seconds")


def fecha_lima(ahora=None) -> str:
    """Fecha `AAAA-MM-DD` de Lima (la que usan el tope diario y el flujo del dia)."""
    return _a_lima(ahora).strftime("%Y-%m-%d")


# ------------------------------------------------------------------------------------ claves


def clave_orden(origen, texto, update_id=None) -> str:
    """Clave idempotente de una orden: `tg:<update_id>` o `cli:<sha256(origen|texto)[:16]>`.

    Telegram manda un `update_id` unico por mensaje: es la clave natural. En consola no hay id, asi
    que la clave se deriva del contenido: reencolar el MISMO texto no crea una segunda orden (y
    `forzar=True` reabre la cerrada en vez de duplicarla).
    """
    if update_id is not None:
        return f"tg:{int(update_id)}"
    semilla = f"{origen}|{texto}".encode()
    return f"cli:{hashlib.sha256(semilla).hexdigest()[:16]}"


# ---------------------------------------------------------------------------------- escritura


def _fila(conexion, orden_id):
    """Fila `orden_id` como dict (o None si ya no existe)."""
    fila = conexion.execute("SELECT * FROM ordenes WHERE id = ?", (int(orden_id),)).fetchone()
    return dict(fila) if fila is not None else None


def _buscar(conexion, clave, update_id=None):
    """Orden existente por `clave` o, si no hay, por `update_id` (idempotencia doble)."""
    fila = conexion.execute("SELECT * FROM ordenes WHERE clave = ?", (clave,)).fetchone()
    if fila is None and update_id is not None:
        fila = conexion.execute(
            "SELECT * FROM ordenes WHERE update_id = ?", (int(update_id),)
        ).fetchone()
    return dict(fila) if fila is not None else None


def encolar(
    origen="cli",
    texto="",
    clave=None,
    update_id=None,
    chat_id=None,
    rol=None,
    forzar=False,
    ahora=None,
) -> dict:
    """Encola una orden (idempotente por `clave`/`update_id`). Devuelve `{creada, orden}`.

    - Si la clave (o el `update_id`) ya existe, NO se crea otra fila: `creada=False` y la orden
      existente tal como esta.
    - `forzar=True` reabre una orden TERMINAL (`cerrada`/`error`/`bloqueada`) como `pendiente`,
      limpiando detalle, respuesta, costo y pid: sirve para reintentar la misma orden sin
      duplicarla. Una orden `pendiente` o `en_proceso` no se toca.
    """
    momento = iso_lima(ahora)
    texto = "" if texto is None else str(texto)
    clave = clave or clave_orden(origen, texto, update_id)
    with closing(conectar()) as conexion:
        existente = _buscar(conexion, clave, update_id)
        if existente is not None:
            if forzar and existente["estado"] in _ESTADOS_REABRIBLES:
                conexion.execute(
                    "UPDATE ordenes SET estado = ?, detalle = NULL, respuesta = NULL, "
                    "costo_usd = 0.0, pid = NULL, salida = NULL, cerrada = NULL, actualizada = ? "
                    "WHERE id = ?",
                    (PENDIENTE, momento, existente["id"]),
                )
                conexion.commit()
                return {"creada": False, "orden": _fila(conexion, existente["id"])}
            return {"creada": False, "orden": existente}
        try:
            cursor = conexion.execute(
                "INSERT INTO ordenes (clave, origen, update_id, chat_id, rol, texto, estado, "
                "costo_usd, creada, actualizada) VALUES (?, ?, ?, ?, ?, ?, ?, 0.0, ?, ?)",
                (
                    clave,
                    str(origen),
                    None if update_id is None else int(update_id),
                    None if chat_id is None else str(chat_id),
                    None if rol is None else str(rol),
                    texto,
                    PENDIENTE,
                    momento,
                    momento,
                ),
            )
            conexion.commit()
        except sqlite3.IntegrityError:
            # Choque del indice unico parcial de `update_id` (misma orden, otra clave): ya esta.
            conexion.rollback()
            existente = _buscar(conexion, clave, update_id)
            if existente is None:
                raise
            return {"creada": False, "orden": existente}
        return {"creada": True, "orden": _fila(conexion, cursor.lastrowid)}


def tomar_siguiente(ahora=None) -> dict | None:
    """Toma la orden pendiente mas antigua y la marca `en_proceso` (None si la cola esta vacia).

    FIFO por `id`. El `UPDATE` va condicionado a `estado = 'pendiente'`: si otra pasada ya la tomo,
    esta no la devuelve dos veces (`rowcount == 0`). Un solo proceso usa la cola (el lock), asi que
    la seleccion y la marca no necesitan un bloqueo mas fino.
    """
    momento = iso_lima(ahora)
    with closing(conectar()) as conexion:
        fila = conexion.execute(
            "SELECT id FROM ordenes WHERE estado = ? ORDER BY id LIMIT 1", (PENDIENTE,)
        ).fetchone()
        if fila is None:
            return None
        cursor = conexion.execute(
            "UPDATE ordenes SET estado = ?, actualizada = ? WHERE id = ? AND estado = ?",
            (EN_PROCESO, momento, fila["id"], PENDIENTE),
        )
        conexion.commit()
        if cursor.rowcount == 0:
            return None
        return _fila(conexion, fila["id"])


def actualizar_en_curso(
    orden_id,
    *,
    pid=None,
    salida=None,
    detalle=None,
    costo_usd=None,
    ahora=None,
) -> dict | None:
    """Actualiza pid/salida/detalle/costo de una orden EN_PROCESO sin cerrarla."""
    momento = iso_lima(ahora)
    with closing(conectar()) as conexion:
        conexion.execute(
            "UPDATE ordenes SET estado = ?, "
            "pid = COALESCE(?, pid), salida = COALESCE(?, salida), "
            "detalle = COALESCE(?, detalle), "
            "costo_usd = COALESCE(?, costo_usd), "
            "actualizada = ? "
            "WHERE id = ?",
            (
                EN_PROCESO,
                None if pid is None else int(pid),
                None if salida is None else str(salida),
                None if detalle is None else redactar_linea(str(detalle))[:200],
                None if costo_usd is None else float(costo_usd),
                momento,
                int(orden_id),
            ),
        )
        conexion.commit()
        return _fila(conexion, orden_id)


def cerrar(
    orden_id,
    estado,
    respuesta=None,
    detalle=None,
    costo_usd=0.0,
    pid=None,
    salida=None,
    ahora=None,
) -> dict | None:
    """Cierra una orden en un estado terminal y devuelve la fila actualizada.

    La `respuesta` se guarda REDACTADA (`qa_verificador.redactar_linea`): la cola es un registro que
    se consulta desde la consola y no puede convertirse en un sitio donde quede una clave. El
    truncado por longitud lo aplica quien conoce el limite (`config_buzon.json`).
    """
    if estado not in ESTADOS:
        raise ValueError(f"estado invalido para cerrar la orden: {estado!r}")
    momento = iso_lima(ahora)
    with closing(conectar()) as conexion:
        conexion.execute(
            "UPDATE ordenes SET estado = ?, detalle = ?, respuesta = ?, costo_usd = ?, "
            "pid = COALESCE(?, pid), salida = COALESCE(?, salida), actualizada = ?, cerrada = ? "
            "WHERE id = ?",
            (
                estado,
                None if detalle is None else redactar_linea(str(detalle))[:200],
                None if respuesta is None else redactar_linea(str(respuesta)),
                float(costo_usd or 0.0),
                None if pid is None else int(pid),
                None if salida is None else str(salida),
                momento,
                momento,
                int(orden_id),
            ),
        )
        conexion.commit()
        return _fila(conexion, orden_id)


# ------------------------------------------------------------------------------------ lectura


def gasto_del_dia(ahora=None) -> float:
    """Suma de `costo_usd` de las ordenes cerradas HOY en hora de Lima.

    La fecha se compara contra los 10 primeros caracteres de `cerrada`, que se guarda siempre en
    ISO-8601 de Lima: no hay conversion implicita ni dependencia de la zona del proceso. Una orden
    reabierta deja de contar (ya no tiene `cerrada`), y su costo anterior sigue en el ledger.
    """
    fecha = fecha_lima(ahora)
    with closing(conectar()) as conexion:
        fila = conexion.execute(
            "SELECT COALESCE(SUM(costo_usd), 0.0) FROM ordenes "
            "WHERE cerrada IS NOT NULL AND substr(cerrada, 1, 10) = ?",
            (fecha,),
        ).fetchone()
    return round(float(fila[0] or 0.0), 6)


def resumen(ahora=None) -> dict:
    """Estado de la cola: pendientes, en proceso, gasto del dia y la ultima orden registrada."""
    with closing(conectar()) as conexion:
        pendientes = conexion.execute(
            "SELECT COUNT(*) FROM ordenes WHERE estado = ?", (PENDIENTE,)
        ).fetchone()[0]
        en_proceso = conexion.execute(
            "SELECT COUNT(*) FROM ordenes WHERE estado = ?", (EN_PROCESO,)
        ).fetchone()[0]
        ultima = conexion.execute("SELECT * FROM ordenes ORDER BY id DESC LIMIT 1").fetchone()
    return {
        "pendientes": int(pendientes),
        "en_proceso": int(en_proceso),
        "gasto_del_dia": gasto_del_dia(ahora=ahora),
        "ultima": dict(ultima) if ultima is not None else None,
    }
