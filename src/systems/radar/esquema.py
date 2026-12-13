"""Migraciones minimas de radar_vistos (columnas que el radar agrega despues de init_db)."""

import sqlite3

# columna -> definicion. Se agregan solo si faltan (idempotente).
COLUMNAS_RADAR_VISTOS = {
    "analizado": "INTEGER DEFAULT 0",
    "resumen": "TEXT DEFAULT ''",
    # Anulable y SIN DEFAULT: NULL = pendiente de avisar por Telegram; al enviar se guarda
    # la fecha/hora de Lima en texto ISO (S2.14, evita avisos duplicados en cada corrida).
    "notificado": "TEXT",
}


def asegurar_columnas(conn: sqlite3.Connection) -> None:
    existentes = {fila[1] for fila in conn.execute("PRAGMA table_info(radar_vistos)")}
    for nombre, definicion in COLUMNAS_RADAR_VISTOS.items():
        if nombre not in existentes:
            conn.execute(f"ALTER TABLE radar_vistos ADD COLUMN {nombre} {definicion}")
    conn.commit()
