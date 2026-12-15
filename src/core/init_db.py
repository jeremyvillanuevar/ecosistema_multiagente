import sqlite3
from pathlib import Path

# SSOT de la base de datos: shared/db/ecosistema.db (ver shared/ontologia_ecosistema.md).
# init_db.py esta en src/core/, por lo que la raiz del repo es parents[2].
DB_PATH = Path(__file__).resolve().parents[2] / "shared" / "db" / "ecosistema.db"

def crear_tablas(conexion) -> None:
    """Crea (si faltan) las tablas del ecosistema en una conexion ABIERTA (SSOT del esquema).

    Es el unico lugar con DDL: `init_db()` la usa para la base completa y los modulos que
    escriben en `finops_log` (p. ej. `src.core.finops_agentes`) la reutilizan para no duplicar
    el esquema ni migrar nada (`CREATE TABLE IF NOT EXISTS`, nunca `ALTER TABLE`).
    `finops_claves` es el candado de idempotencia por despacho de las filas `sistema='agentes'`.
    """
    conexion.execute("""
        CREATE TABLE IF NOT EXISTS finops_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp_lima TEXT NOT NULL,
            sistema TEXT NOT NULL,
            agente TEXT NOT NULL,
            modelo TEXT NOT NULL,
            tokens_in INTEGER DEFAULT 0,
            tokens_out INTEGER DEFAULT 0,
            costo_usd REAL DEFAULT 0.0
        )
    """)
    conexion.execute("""
        CREATE TABLE IF NOT EXISTS finops_claves (
            clave TEXT PRIMARY KEY,
            sistema TEXT NOT NULL,
            registrado_lima TEXT NOT NULL
        )
    """)
    conexion.execute("""
        CREATE TABLE IF NOT EXISTS radar_vistos (
            url_hash TEXT PRIMARY KEY,
            url TEXT NOT NULL,
            titulo TEXT NOT NULL,
            relevante INTEGER NOT NULL,
            fecha_proceso TEXT NOT NULL
        )
    """)
    conexion.execute("""
        CREATE TABLE IF NOT EXISTS personas (
            id TEXT PRIMARY KEY,
            nombre TEXT NOT NULL,
            eventos TEXT
        )
    """)


def init_db(ruta=None) -> None:
    """Crea (si faltan) las tablas del ecosistema en `ruta` (por defecto `DB_PATH`).

    `ruta` permite inyectar una base distinta (pruebas con `tmp_path`): asi ninguna corrida
    de `pytest` necesita escribir en la base REAL `shared/db/ecosistema.db`. `DB_PATH` sigue
    siendo la ruta por defecto de produccion y no cambia.
    """
    destino = DB_PATH if ruta is None else Path(ruta)
    destino.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(destino) as conexion:
        crear_tablas(conexion)
    print(f"Base de datos lista en: {destino}")

if __name__ == "__main__":
    init_db()
