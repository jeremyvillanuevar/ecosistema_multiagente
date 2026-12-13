"""S2.12: la etapa 1 del radar sale de Bionic y pasa a OpenRouter, con tope compartido y salida con error.

Todo con monkeypatch: ninguna prueba usa red (ni OpenRouter, ni feeds, ni Telegram).
"""

import sqlite3

import pytest

from src.core import init_db
from src.core.event_bus import EventBus
from src.systems.radar import cliente_openrouter, ejecutar_radar
from src.systems.radar import etapa1_curador_bionic as e1
from src.systems.radar import etapa2_analista_openrouter as e2

CLAVE_FALSA = "clave-falsa-de-prueba"
MODELO_CONFIG = "@preset/ejecutor-cohere-fp8"


@pytest.fixture
def db(tmp_path, monkeypatch):
    """Base temporal con el esquema de init_db, apuntada por la etapa 1."""
    ruta = tmp_path / "ecosistema.db"
    monkeypatch.setattr(init_db, "DB_PATH", ruta)
    init_db.init_db()
    monkeypatch.setattr(e1, "DB_PATH", ruta)
    return ruta


def _preparar_etapa1(monkeypatch, chat, *, feeds=("http://feed",), noticias=None):
    """Entorno hermetico de la etapa 1: clave falsa, skill y feeds fijos, chat falso."""
    monkeypatch.setenv("OPENROUTER_API_KEY", CLAVE_FALSA)
    monkeypatch.delenv("OPENROUTER_ANALYST_MODEL", raising=False)
    monkeypatch.setattr(e1, "cargar_skill", lambda: "SKILL")
    monkeypatch.setattr(e1, "get_rss_sources", lambda: list(feeds))
    if noticias is not None:
        monkeypatch.setattr(e1, "obtener_noticias_rss", lambda *_a, **_k: [dict(n) for n in noticias])
    monkeypatch.setattr(cliente_openrouter, "chat", chat)


def _chat_fijo(texto, costo=0.0001, usage=None):
    """chat falso: registra cada llamada y devuelve (texto, usage, costo)."""
    llamadas = []

    def falso(messages, *, api_key, max_tokens, modelo=None, timeout=60):
        llamadas.append({"messages": messages, "api_key": api_key, "max_tokens": max_tokens, "modelo": modelo})
        return texto, usage or {"prompt_tokens": 10, "completion_tokens": 5}, costo

    falso.llamadas = llamadas
    return falso


VEREDICTO_RELEVANTE = '{"capa": "AGENTE", "relevante": true, "razon_corta": "ok"}'
VEREDICTO_NO_RELEVANTE = '{"capa": "OTRO", "relevante": false, "razon_corta": "no aplica"}'


def _noticias(n=3):
    return [{"titulo": f"Item {i}", "url": f"http://t{i}", "resumen": f"resumen {i}"} for i in range(n)]


def test_corte_por_tope_acumula_costo_y_registra_finops(db, monkeypatch):
    chat = _chat_fijo(VEREDICTO_RELEVANTE, costo=0.03)
    _preparar_etapa1(monkeypatch, chat, noticias=_noticias(3))

    resumen = e1.main()

    assert len(chat.llamadas) == 2  # 0.00 < 0.05 -> 1.ª; 0.03 < 0.05 -> 2.ª; 0.06 >= 0.05 -> para
    assert resumen["detenido_por_tope"] is True
    assert resumen["costo_usd"] == pytest.approx(0.06)
    assert resumen["evaluados"] == 2
    assert chat.llamadas[0]["modelo"] == MODELO_CONFIG
    assert chat.llamadas[0]["max_tokens"] == 300
    assert chat.llamadas[0]["api_key"] == CLAVE_FALSA
    with sqlite3.connect(db) as conn:
        filas = conn.execute("SELECT agente, modelo, costo_usd FROM finops_log").fetchall()
    assert len(filas) == 2
    assert {f[0] for f in filas} == {"curador"}
    assert {f[1] for f in filas} == {MODELO_CONFIG}
    assert sum(f[2] for f in filas) == pytest.approx(0.06)



def test_no_relevantes_se_guardan_y_no_se_reevaluan(db, monkeypatch):
    chat = _chat_fijo(VEREDICTO_NO_RELEVANTE)
    _preparar_etapa1(monkeypatch, chat, noticias=_noticias(1))

    primera = e1.main()
    assert primera["evaluados"] == 1
    assert primera["relevantes"] == 0
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT relevante FROM radar_vistos").fetchone()[0] == 0

    chat.llamadas.clear()
    segunda = e1.main()
    assert chat.llamadas == []  # ya visto: no se vuelve a pagar
    assert segunda["evaluados"] == 0


def test_si_fallan_todos_los_feeds_lanza_y_ejecutar_radar_sale_con_error(db, monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", CLAVE_FALSA)
    monkeypatch.setattr(e1, "get_rss_sources", lambda: ["http://a", "http://b"])
    monkeypatch.setattr(e1, "obtener_noticias_rss", lambda *_a, **_k: [])  # feed vacio = fallido

    with pytest.raises(RuntimeError):
        e1.main()

    # El bus es fail-soft: la falla debe llegar igual a main() de ejecutar_radar.
    monkeypatch.setattr(ejecutar_radar, "bus", EventBus())
    assert ejecutar_radar.main() != 0


def test_si_todas_las_evaluaciones_fallan_lanza_y_el_costo_queda(db, monkeypatch):
    chat = _chat_fijo("esto no es un JSON", costo=0.001)
    _preparar_etapa1(monkeypatch, chat, noticias=_noticias(1))

    with pytest.raises(RuntimeError):
        e1.main()

    assert len(chat.llamadas) == 1
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT COUNT(*) FROM finops_log").fetchone()[0] == 1  # la llamada se pago
        assert conn.execute("SELECT COUNT(*) FROM radar_vistos").fetchone()[0] == 0  # se reintenta


def test_parseo_tolerante_acepta_cercas_y_texto_alrededor():
    for texto in (
        VEREDICTO_RELEVANTE,
        f"```json\n{VEREDICTO_RELEVANTE}\n```",
        f"Claro, aqui va el veredicto:\n{VEREDICTO_RELEVANTE}\nEspero que sirva.",
    ):
        veredicto = e1.parsear_veredicto(texto)
        assert veredicto is not None
        assert veredicto.capa == "AGENTE"
        assert veredicto.relevante is True

    assert e1.parsear_veredicto("sin ningun objeto") is None
    assert e1.parsear_veredicto('{"capa": "NO_EXISTE", "relevante": true, "razon_corta": "x"}') is None


def test_falta_la_clave_lanza_y_no_llama(db, monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    chat = _chat_fijo(VEREDICTO_RELEVANTE)
    monkeypatch.setattr(cliente_openrouter, "chat", chat)
    monkeypatch.setattr(e1, "get_rss_sources", lambda: ["http://feed"])

    with pytest.raises(RuntimeError):
        e1.main()
    assert chat.llamadas == []


def test_la_etapa2_arranca_con_el_gasto_de_la_etapa1(db, monkeypatch):
    with sqlite3.connect(db) as conn:
        e2.ensure_db_schema(conn)
        conn.execute(
            "INSERT INTO radar_vistos (url_hash, url, titulo, relevante, fecha_proceso, resumen) "
            "VALUES ('h', 'http://u', 'T', 1, '2026-01-01', 'resumen real')"
        )
    chat = _chat_fijo("Informe")
    monkeypatch.setattr(cliente_openrouter, "chat", chat)
    monkeypatch.setattr(e2, "DB_PATH", db)
    monkeypatch.setattr(e2, "REPORT_DIR", db.parent / "reportes")
    monkeypatch.setattr(e2, "run_security_audit", lambda: None)
    monkeypatch.setattr(e2, "bus", EventBus())
    monkeypatch.setenv("OPENROUTER_API_KEY", CLAVE_FALSA)

    e2.run_analyst({"status": "success", "gasto_usd": 0.05})

    assert chat.llamadas == []  # el tope ya se gasto en la etapa 1: no hay segunda llamada
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT analizado FROM radar_vistos").fetchone()[0] == 0

