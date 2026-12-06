import sqlite3
import sys
from pathlib import Path

import pytest

# Ajustar path para importar el módulo bajo prueba
sys.path.append(str(Path(__file__).parent.parent))
from src.systems.radar.etapa2_analista_openrouter import ensure_db_schema, process_radar


@pytest.fixture
def temp_db(tmp_path):
    # Setup temporary database using the actual init_db logic
    db_path = tmp_path / "ecosistema.db"
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    cursor.execute("""
        CREATE TABLE finops_log (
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
    cursor.execute("""
        CREATE TABLE radar_vistos (
            url_hash TEXT PRIMARY KEY,
            url TEXT NOT NULL,
            titulo TEXT NOT NULL,
            relevante INTEGER NOT NULL,
            fecha_proceso TEXT NOT NULL
        )
    """)
    cursor.execute("INSERT INTO radar_vistos (url_hash, url, titulo, relevante, fecha_proceso) VALUES ('hash1', 'http://url.com', 'Test Item', 1, '2026-01-01')")
    conn.commit()
    return db_path, conn

def test_migration_adds_column(temp_db):
    _db_path, conn = temp_db
    ensure_db_schema(conn)
    cursor = conn.cursor()
    cursor.execute("PRAGMA table_info(radar_vistos)")
    columns = [row[1] for row in cursor.fetchall()]
    assert "analizado" in columns

def test_process_radar_logic(temp_db, monkeypatch):
    db_path, conn = temp_db
    
    # Mock requests.post
    class MockResponse:
        status_code = 200
        def json(self):
            return {
                "choices": [{"message": {"content": "Report Content"}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 10}
            }
            
    monkeypatch.setattr("requests.post", lambda *args, **kwargs: MockResponse())
    monkeypatch.setattr("src.systems.radar.etapa2_analista_openrouter.DB_PATH", db_path)
    # Hermeticidad: la clave y el directorio de reportes no deben depender del entorno real.
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    monkeypatch.setattr("src.systems.radar.etapa2_analista_openrouter.REPORT_DIR", db_path.parent / "reportes")
    # La auditoría de seguridad no es el objeto de esta prueba: se neutraliza (evita subprocess).
    monkeypatch.setattr("src.systems.radar.etapa2_analista_openrouter.run_security_audit", lambda: None)
    
    process_radar()
    
    cursor = conn.cursor()
    cursor.execute("SELECT analizado FROM radar_vistos WHERE titulo = 'Test Item'")
    assert cursor.fetchone()[0] == 1
    
    cursor.execute("SELECT COUNT(*) FROM finops_log")
    assert cursor.fetchone()[0] == 1
