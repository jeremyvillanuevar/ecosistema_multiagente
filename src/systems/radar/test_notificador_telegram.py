"""S2.13: el notificador solo avisa de los reportes relevantes (relevante = 1).

Todo con monkeypatch y una base temporal: ninguna prueba usa red (Telegram no se llama).
"""

import sqlite3
from datetime import datetime

import pytest

from src.systems.radar import notificador_telegram


@pytest.fixture
def db(tmp_path, monkeypatch):
    """Base temporal con radar_vistos (sin 'resumen' ni 'analizado': la consulta no los usa)."""
    ruta = tmp_path / "ecosistema.db"
    with sqlite3.connect(ruta) as conn:
        conn.execute(
            "CREATE TABLE radar_vistos ("
            "url_hash TEXT PRIMARY KEY, url TEXT NOT NULL, titulo TEXT NOT NULL, "
            "relevante INTEGER NOT NULL, fecha_proceso TEXT NOT NULL)"
        )
    monkeypatch.setattr(notificador_telegram, "DB_PATH", ruta)
    return ruta


def _insertar(ruta, titulo, relevante):
    hoy = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with sqlite3.connect(ruta) as conn:
        conn.execute(
            "INSERT INTO radar_vistos (url_hash, url, titulo, relevante, fecha_proceso) "
            "VALUES (?, ?, ?, ?, ?)",
            (f"h-{relevante}-{titulo}", f"http://ejemplo/{titulo}", titulo, relevante, hoy),
        )


def _capturar_envios(monkeypatch):
    enviados = []
    monkeypatch.setattr(notificador_telegram, "enviar_mensaje_telegram", enviados.append)
    return enviados


def test_solo_avisa_de_los_relevantes(db, monkeypatch):
    enviados = _capturar_envios(monkeypatch)
    _insertar(db, "Noticia util", 1)
    _insertar(db, "Ruido descartado", 0)

    notificador_telegram.notificar_nuevos_reportes()

    assert len(enviados) == 1
    assert "Noticia util" in enviados[0]
    assert "Ruido descartado" not in enviados[0]


def test_si_solo_hay_no_relevantes_no_envia_nada(db, monkeypatch):
    enviados = _capturar_envios(monkeypatch)
    _insertar(db, "Ruido descartado", 0)

    notificador_telegram.notificar_nuevos_reportes()

    assert enviados == []
