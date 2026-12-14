"""S2.14: la migración de `radar_vistos` es idempotente y agrega `notificado` anulable.

Todo con una base temporal en `tmp_path`: ninguna prueba usa red.
"""

import sqlite3

from src.systems.radar.esquema import COLUMNAS_RADAR_VISTOS, asegurar_columnas


def _base_vieja(tmp_path):
    """Base con el esquema viejo de radar_vistos (sin analizado, resumen ni notificado)."""
    ruta = tmp_path / "ecosistema.db"
    conn = sqlite3.connect(ruta)
    conn.execute(
        "CREATE TABLE radar_vistos ("
        "url_hash TEXT PRIMARY KEY, url TEXT NOT NULL, titulo TEXT NOT NULL, "
        "relevante INTEGER NOT NULL, fecha_proceso TEXT NOT NULL)"
    )
    conn.execute(
        "INSERT INTO radar_vistos (url_hash, url, titulo, relevante, fecha_proceso) "
        "VALUES ('h1', 'http://ejemplo/1', 'Item viejo', 1, '2026-12-13 10:00:00')"
    )
    conn.commit()
    return conn


def _info_columnas(conn):
    return {fila[1]: fila for fila in conn.execute("PRAGMA table_info(radar_vistos)")}


def test_agrega_analizado_resumen_y_notificado(tmp_path):
    conn = _base_vieja(tmp_path)
    try:
        asegurar_columnas(conn)
        assert {"analizado", "resumen", "notificado"} <= set(_info_columnas(conn))
    finally:
        conn.close()


def test_llamarla_dos_veces_no_falla_ni_duplica(tmp_path):
    conn = _base_vieja(tmp_path)
    try:
        asegurar_columnas(conn)
        asegurar_columnas(conn)  # idempotente: no lanza "duplicate column name"
        nombres = [fila[1] for fila in conn.execute("PRAGMA table_info(radar_vistos)")]
        assert nombres.count("notificado") == 1
        assert nombres.count("analizado") == 1
        assert nombres.count("resumen") == 1
    finally:
        conn.close()


def test_notificado_es_anulable_sin_default_y_las_filas_viejas_quedan_en_null(tmp_path):
    conn = _base_vieja(tmp_path)
    try:
        asegurar_columnas(conn)
        columna = _info_columnas(conn)["notificado"]
        assert columna[3] == 0  # notnull = 0 -> anulable
        assert columna[4] is None  # sin DEFAULT
        assert conn.execute("SELECT notificado FROM radar_vistos").fetchone()[0] is None
        assert COLUMNAS_RADAR_VISTOS["notificado"] == "TEXT"
    finally:
        conn.close()
