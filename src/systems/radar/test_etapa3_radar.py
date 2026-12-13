import gc
import os
import sqlite3
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

# Asegurar que el root del proyecto esté en el path para los imports
sys.path.append(str(Path(__file__).resolve().parents[1]))

# Importar usando rutas relativas al root
from src.systems.radar import etapa1_curador_bionic as e1
from src.systems.radar import notificador_telegram
from src.systems.radar.etapa1_curador_bionic import obtener_noticias_rss


@pytest.fixture
def temp_db(monkeypatch):
    """Crea una base de datos temporal en un directorio único para evitar bloqueos."""
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "test_ecosistema.db"
        
        # Configurar la ruta de la base de datos
        monkeypatch.setattr(notificador_telegram, "DB_PATH", db_path)
        
        conn = sqlite3.connect(db_path)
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
        conn.commit()  # Asegurar que se escriban cambios
        
        yield conn
        
        # Cerrar conexión explícitamente antes de limpiar el directorio
        conn.close()
        gc.collect()

def test_rss_fetching():
    with patch('feedparser.parse') as mock_parse:
        mock_entry = MagicMock()
        mock_entry.title = "Test Feed Item"
        mock_entry.link = "http://test.url"
        mock_parse.return_value.entries = [mock_entry]
        
        noticias = obtener_noticias_rss("http://fake.url", limite=1)
        assert len(noticias) == 1
        assert noticias[0]["titulo"] == "Test Feed Item"

@patch('src.systems.radar.notificador_telegram.enviar_mensaje_telegram')
def test_notificador_finops_alert(mock_telegram, temp_db):
    temp_db.execute(
        "INSERT INTO finops_log (timestamp_lima, sistema, agente, modelo, costo_usd) VALUES (?, ?, ?, ?, ?)",
        (datetime.now().isoformat(), "sys3", "test", "test", 10.0)
    )
    temp_db.commit()
    
    with patch.dict(os.environ, {"FINOPS_ALERT_USD": "7.0"}):
        notificador_telegram.verificar_finops()
    
    mock_telegram.assert_called_once()
    assert "ALERTA FINOPS" in mock_telegram.call_args[0][0]

@patch('src.systems.radar.notificador_telegram.enviar_mensaje_telegram')
def test_notificador_reportes(mock_telegram, temp_db):
    temp_db.execute(
        "INSERT INTO radar_vistos (url_hash, url, titulo, relevante, fecha_proceso) VALUES (?, ?, ?, ?, ?)",
        ("hash1", "url1", "Nuevo Reporte", 1, datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    )
    temp_db.commit()
    
    notificador_telegram.notificar_nuevos_reportes()
    
    mock_telegram.assert_called_once()
    assert "Reportes nuevos hoy" in mock_telegram.call_args[0][0]


# --- S2.3a: el curador lee el contenido del feed, no solo el titulo ---


def test_limpiar_resumen_quita_html_y_recorta():
    sucio = "<p>Nueva <b>versi&oacute;n</b>   1.2</p>\n<ul><li>mejora A</li></ul>"
    assert e1.limpiar_resumen(sucio) == "Nueva versión 1.2 mejora A"
    assert len(e1.limpiar_resumen("x" * 5000)) == e1.MAX_CHARS_RESUMEN


def test_rss_trae_resumen_desde_summary_o_content():
    con_summary = SimpleNamespace(title="A", link="http://a", summary="<p>hola</p>")
    con_content = SimpleNamespace(title="B", link="http://b", content=[{"value": "<div>detalle</div>"}])
    sin_nada = SimpleNamespace(title="C", link="http://c")
    with patch("feedparser.parse") as mock_parse:
        mock_parse.return_value.entries = [con_summary, con_content, sin_nada]
        noticias = e1.obtener_noticias_rss("http://fake.url", limite=3)
    assert [n["resumen"] for n in noticias] == ["hola", "detalle", ""]


def test_evaluar_manda_el_resumen_al_modelo(monkeypatch):
    capturado = {}

    def falso(messages, model, timeout):
        capturado["messages"] = messages
        return {"content": '{"capa": "AGENTE", "relevante": true, "razon_corta": "ok"}'}

    monkeypatch.setattr(e1, "llamar_bionic_seguro", falso)
    e1.evaluar_con_bionic("SKILL", "Cline 4.0", "Agrega modo plan y baja el precio")
    assert capturado["messages"][0]["role"] == "system"  # el prefijo estable va primero
    assert "Agrega modo plan y baja el precio" in capturado["messages"][1]["content"]
    e1.evaluar_con_bionic("SKILL", "Cline 4.0", "")
    assert "no trajo resumen" in capturado["messages"][1]["content"]


def test_curador_guarda_el_resumen_en_radar_vistos(tmp_path, monkeypatch):
    db = tmp_path / "e.db"
    with sqlite3.connect(db) as conn:  # esquema viejo: sin 'resumen' ni 'analizado'
        conn.execute("CREATE TABLE radar_vistos (url_hash TEXT PRIMARY KEY, url TEXT NOT NULL, titulo TEXT NOT NULL, relevante INTEGER NOT NULL, fecha_proceso TEXT NOT NULL)")
        conn.execute("CREATE TABLE finops_log (id INTEGER PRIMARY KEY AUTOINCREMENT, timestamp_lima TEXT NOT NULL, sistema TEXT NOT NULL, agente TEXT NOT NULL, modelo TEXT NOT NULL, tokens_in INTEGER DEFAULT 0, tokens_out INTEGER DEFAULT 0, costo_usd REAL DEFAULT 0.0)")
    monkeypatch.setattr(e1, "DB_PATH", db)
    monkeypatch.setattr(e1, "cargar_skill", lambda: "SKILL")
    monkeypatch.setattr(e1, "get_rss_sources", lambda: ["http://feed"])
    monkeypatch.setattr(
        e1, "obtener_noticias_rss",
        lambda *_a, **_k: [{"titulo": "T", "url": "http://t", "resumen": "contenido real"}],
    )
    monkeypatch.setattr(
        e1, "evaluar_con_bionic",
        lambda skill, titulo, resumen="": e1.VeredictoRadar(capa="AGENTE", relevante=True, razon_corta="ok"),
    )
    e1.main()
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT resumen FROM radar_vistos").fetchone()[0] == "contenido real"
