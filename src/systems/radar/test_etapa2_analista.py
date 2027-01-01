import logging
import sqlite3
import sys
from pathlib import Path

import pytest

# Ajustar path para importar el módulo bajo prueba
sys.path.append(str(Path(__file__).parent.parent))
from src.systems.radar.etapa2_analista_openrouter import (
    ensure_db_schema,
    process_radar,
    run_security_audit,
)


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
    ensure_db_schema(conn)  # S2.3: agrega 'analizado' y 'resumen'
    cursor.execute("UPDATE radar_vistos SET resumen = 'Resumen real del feed' WHERE url_hash = 'hash1'")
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
            
    monkeypatch.setattr(
        "src.systems.radar.cliente_openrouter.llamar_llm_agy_primero",
        lambda *a, **k: (_ for _ in ()).throw(FileNotFoundError("sin agy")),
    )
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


# --- S2.3b: lee la fuente, NO VERIFICADO sin fuente, modelo/precios desde la config, tope por corrida ---
from src.systems.radar import cliente_openrouter


def _preparar(monkeypatch, db_path, respuestas):
    """Mock de requests.post: devuelve cada respuesta en orden y registra los payloads."""
    llamadas = []

    class Resp:
        status_code = 200

        def __init__(self, cuerpo):
            self._c = cuerpo

        def json(self):
            return self._c

    def falso_post(url, **kwargs):
        llamadas.append(kwargs["json"])
        return Resp(respuestas[min(len(llamadas) - 1, len(respuestas) - 1)])

    monkeypatch.setattr(
        cliente_openrouter,
        "llamar_llm_agy_primero",
        lambda *a, **k: (_ for _ in ()).throw(FileNotFoundError("sin agy")),
    )
    monkeypatch.setattr("requests.post", falso_post)
    monkeypatch.setattr("src.systems.radar.etapa2_analista_openrouter.DB_PATH", db_path)
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    monkeypatch.delenv("OPENROUTER_ANALYST_MODEL", raising=False)
    monkeypatch.setattr("src.systems.radar.etapa2_analista_openrouter.REPORT_DIR", db_path.parent / "reportes")
    monkeypatch.setattr("src.systems.radar.etapa2_analista_openrouter.run_security_audit", lambda: None)
    return llamadas


def _ok(texto="Informe", cost=None, pt=100, ct=50):
    uso = {"prompt_tokens": pt, "completion_tokens": ct}
    if cost is not None:
        uso["cost"] = cost
    return {"choices": [{"message": {"content": texto}}], "usage": uso}


def test_el_prompt_lleva_la_fuente_y_usa_el_preset(temp_db, monkeypatch):
    db_path, _conn = temp_db
    llamadas = _preparar(monkeypatch, db_path, [_ok()])
    process_radar()
    payload = llamadas[0]
    assert payload["model"] == "@preset/ejecutor-cohere-fp8"
    assert payload["max_tokens"] == 900
    assert payload["messages"][0]["role"] == "system"  # prefijo estable primero
    assert "Resumen real del feed" in payload["messages"][1]["content"]
    assert "NO VERIFICADO" in payload["messages"][0]["content"]


def test_sin_fuente_no_llama_al_modelo_y_marca_no_verificado(temp_db, monkeypatch):
    db_path, conn = temp_db
    conn.execute("UPDATE radar_vistos SET resumen = ''")
    conn.commit()
    llamadas = _preparar(monkeypatch, db_path, [_ok()])
    process_radar()
    assert llamadas == []
    reportes = list((db_path.parent / "reportes").glob("*.md"))
    assert len(reportes) == 1
    texto = reportes[0].read_text(encoding="utf-8")
    assert "estado_fuente: no_verificado" in texto and "NO VERIFICADO" in texto
    assert conn.execute("SELECT analizado FROM radar_vistos").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM finops_log").fetchone()[0] == 0


def test_reporte_verificado_lleva_cabecera_con_fuente_y_modelo(temp_db, monkeypatch):
    db_path, conn = temp_db
    _preparar(monkeypatch, db_path, [_ok("Cuerpo del informe", cost=0.0004)])
    process_radar()
    texto = next((db_path.parent / "reportes").glob("*.md")).read_text(encoding="utf-8")
    assert texto.startswith("---\ntitulo: Test Item\nfuente: http://url.com\n")
    assert "estado_fuente: verificado" in texto and "modelo: @preset/ejecutor-cohere-fp8" in texto
    assert texto.rstrip().endswith("Cuerpo del informe")
    assert conn.execute("SELECT costo_usd FROM finops_log").fetchone()[0] == 0.0004  # usage.cost real


def test_variable_de_entorno_sobrescribe_el_modelo(temp_db, monkeypatch):
    db_path, _ = temp_db
    llamadas = _preparar(monkeypatch, db_path, [_ok()])
    monkeypatch.setenv("OPENROUTER_ANALYST_MODEL", "deepseek/deepseek-v4.1-flash")
    process_radar()
    assert llamadas[0]["model"] == "deepseek/deepseek-v4.1-flash"


def test_costo_estimado_con_los_precios_de_la_config_si_falta_usage_cost():
    precios = cliente_openrouter.cargar_config()["precios_usd_por_millon"]
    uso = {"prompt_tokens": 1_000_000, "completion_tokens": 1_000_000,
           "prompt_tokens_details": {"cached_tokens": 500_000}}
    esperado = 500_000 * 0.045 / 1e6 + 500_000 * 0.0025 / 1e6 + 1_000_000 * 0.27 / 1e6
    assert cliente_openrouter.costo_de_uso(uso, precios) == pytest.approx(esperado)


def test_tope_por_corrida_detiene_las_llamadas(temp_db, monkeypatch):
    db_path, conn = temp_db
    for i in (2, 3):
        conn.execute(
            "INSERT INTO radar_vistos (url_hash, url, titulo, relevante, fecha_proceso, resumen) "
            "VALUES (?, 'http://u', ?, 1, '2026-01-01', 'r')", (f"h{i}", f"Item {i}"))
    conn.commit()
    llamadas = _preparar(monkeypatch, db_path, [_ok(cost=0.06)])  # cada llamada supera el tope de 0.05
    process_radar()
    assert len(llamadas) == 1
    assert conn.execute("SELECT COUNT(*) FROM radar_vistos WHERE analizado = 0").fetchone()[0] == 2


def test_slug_seguro_para_windows():
    from src.systems.radar.etapa2_analista_openrouter import slug_seguro

    assert slug_seguro('A/B: "x"?') == "a_b_x"
    assert len(slug_seguro("y" * 300)) == 80


def test_el_analista_no_usa_modelo_ni_precios_fijos_en_el_codigo():
    codigo = Path(cliente_openrouter.__file__).with_name("etapa2_analista_openrouter.py").read_text(encoding="utf-8")
    assert "gpt-4o-mini" not in codigo and "0.00000015" not in codigo


# --- S2.14: razonamiento apagado y salida vacía que no se guarda ---


def test_process_radar_manda_extra_con_el_razonamiento_apagado(temp_db, monkeypatch):
    db_path, _conn = temp_db
    capturado = {}

    def falso_chat(messages, *, api_key, max_tokens, modelo=None, extra=None):
        capturado["extra"] = extra
        capturado["max_tokens"] = max_tokens
        return "Informe", {"prompt_tokens": 10, "completion_tokens": 5, "cost": 0.0001}, 0.0001

    monkeypatch.setattr(cliente_openrouter, "chat", falso_chat)
    monkeypatch.setattr("src.systems.radar.etapa2_analista_openrouter.DB_PATH", db_path)
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    monkeypatch.setattr("src.systems.radar.etapa2_analista_openrouter.REPORT_DIR", db_path.parent / "reportes")
    monkeypatch.setattr("src.systems.radar.etapa2_analista_openrouter.run_security_audit", lambda: None)

    process_radar()

    assert capturado["extra"] == {"reasoning": {"enabled": False}}
    assert capturado["max_tokens"] == 900


def test_respuesta_vacia_no_guarda_reporte_ni_marca_analizado_pero_si_registra_el_costo(temp_db, monkeypatch):
    db_path, conn = temp_db
    llamadas = _preparar(monkeypatch, db_path, [_ok("   \n  ", cost=0.0003, ct=900)])

    process_radar()

    assert len(llamadas) == 1  # la llamada se hizo y se pagó
    assert list((db_path.parent / "reportes").glob("*.md")) == []
    assert conn.execute("SELECT analizado FROM radar_vistos WHERE url_hash = 'hash1'").fetchone()[0] == 0
    assert conn.execute("SELECT costo_usd FROM finops_log").fetchone()[0] == 0.0003


# --- S2.15 (H-2): la auditoría de secretos es un gate real antes de llamar a OpenRouter ---


class _ResultadoAuditoria:
    def __init__(self, returncode, stdout="", stderr=""):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


def test_run_security_audit_con_codigo_1_lanza_y_no_dice_finalizada_correctamente(monkeypatch, caplog):
    monkeypatch.setattr(
        "src.systems.radar.etapa2_analista_openrouter.subprocess.run",
        lambda *a, **k: _ResultadoAuditoria(1, stdout="config.txt:3\n"),
    )
    with (
        caplog.at_level(logging.INFO),
        pytest.raises(RuntimeError, match="Auditoría de secretos falló"),
    ):
        run_security_audit()
    assert "finalizada correctamente" not in caplog.text
    assert "config.txt:3" in caplog.text  # solo archivo:línea, nunca el valor


def test_run_security_audit_con_codigo_0_no_lanza_y_lo_registra(monkeypatch, caplog):
    monkeypatch.setattr(
        "src.systems.radar.etapa2_analista_openrouter.subprocess.run",
        lambda *a, **k: _ResultadoAuditoria(0),
    )
    with caplog.at_level(logging.INFO):
        run_security_audit()
    assert "finalizada correctamente" in caplog.text


def test_process_radar_con_auditoria_fallida_no_llama_al_modelo(temp_db, monkeypatch):
    db_path, _conn = temp_db
    llamado = {"chat": False}

    def falso_chat(*a, **k):
        llamado["chat"] = True
        raise AssertionError("no debe llamar al modelo")

    def auditoria_fallida():
        raise RuntimeError("Auditoría de secretos falló (código 1): no se procesa el radar")

    monkeypatch.setattr(cliente_openrouter, "chat", falso_chat)
    monkeypatch.setattr("src.systems.radar.etapa2_analista_openrouter.DB_PATH", db_path)
    monkeypatch.setattr("src.systems.radar.etapa2_analista_openrouter.run_security_audit", auditoria_fallida)

    with pytest.raises(RuntimeError, match="Auditoría de secretos"):
        process_radar()
    assert llamado["chat"] is False


def test_process_radar_usa_agy_primero_sin_openrouter_api_key(temp_db, monkeypatch):
    db_path, conn = temp_db
    llamadas_agy = []

    def fake_agy(messages, **kwargs):
        llamadas_agy.append(messages)
        return {
            "content": "Informe generado por agy",
            "provider": "agy",
            "usage": {"input_tokens": 20, "output_tokens": 10},
        }

    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("OPENROUTER_ANALYST_MODEL", raising=False)
    monkeypatch.setattr(cliente_openrouter, "llamar_llm_agy_primero", fake_agy)
    monkeypatch.setattr(
        cliente_openrouter.requests,
        "post",
        lambda *a, **k: pytest.fail("no debe llamar a OpenRouter si agy responde"),
    )
    monkeypatch.setattr("src.systems.radar.etapa2_analista_openrouter.DB_PATH", db_path)
    monkeypatch.setattr(
        "src.systems.radar.etapa2_analista_openrouter.REPORT_DIR", db_path.parent / "reportes"
    )
    monkeypatch.setattr("src.systems.radar.etapa2_analista_openrouter.run_security_audit", lambda: None)

    process_radar()

    assert len(llamadas_agy) == 1
    assert conn.execute("SELECT analizado FROM radar_vistos WHERE url_hash = 'hash1'").fetchone()[0] == 1
    assert conn.execute("SELECT costo_usd FROM finops_log").fetchone()[0] == 0.0
    reportes = list((db_path.parent / "reportes").glob("*.md"))
    assert len(reportes) == 1
    assert "Informe generado por agy" in reportes[0].read_text(encoding="utf-8")


def test_process_radar_hace_fallback_a_openrouter_si_agy_falla(temp_db, monkeypatch):
    db_path, conn = temp_db
    llamadas = _preparar(monkeypatch, db_path, [_ok("Informe de respaldo", cost=0.0002)])

    process_radar()

    assert len(llamadas) == 1
    assert conn.execute("SELECT analizado FROM radar_vistos WHERE url_hash = 'hash1'").fetchone()[0] == 1
    assert conn.execute("SELECT costo_usd FROM finops_log").fetchone()[0] == pytest.approx(0.0002)


