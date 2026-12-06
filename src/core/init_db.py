import sqlite3
from pathlib import Path

# SSOT de la base de datos: shared/db/ecosistema.db (ver shared/ontologia_ecosistema.md).
# init_db.py esta en src/core/, por lo que la raiz del repo es parents[2].
DB_PATH = Path(__file__).resolve().parents[2] / "shared" / "db" / "ecosistema.db"

def init_db() -> None:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("""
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
        conn.execute("""
            CREATE TABLE IF NOT EXISTS radar_vistos (
                url_hash TEXT PRIMARY KEY,
                url TEXT NOT NULL,
                titulo TEXT NOT NULL,
                relevante INTEGER NOT NULL,
                fecha_proceso TEXT NOT NULL
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS personas (
                id TEXT PRIMARY KEY,
                nombre TEXT NOT NULL,
                eventos TEXT
            )
        """)
    print(f"Base de datos lista en: {DB_PATH}")

if __name__ == "__main__":
    init_db()
