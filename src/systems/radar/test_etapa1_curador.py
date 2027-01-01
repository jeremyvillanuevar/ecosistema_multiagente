"""S2.12: la etapa 1 del radar sale de Bionic y pasa a OpenRouter, con tope compartido y salida con error.

S2.13: razonamiento apagado (el modelo gastaba todos los max_tokens razonando y devolvia content
vacio), `response_format` con degradacion segura y registro de lo ilegible.

Todo con monkeypatch: ninguna prueba usa red (ni OpenRouter, ni feeds, ni Telegram).
"""

import logging
import sqlite3

import pytest

from src.core import init_db
from src.core.event_bus import EventBus
from src.systems.radar import cliente_openrouter, ejecutar_radar
from src.systems.radar import etapa1_curador as e1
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
    """chat falso: registra cada llamada (incluido `extra`) y devuelve (texto, usage, costo)."""
    llamadas = []

    def falso(messages, *, api_key, max_tokens, modelo=None, timeout=60, extra=None):
        llamadas.append(
            {
                "messages": messages,
                "api_key": api_key,
                "max_tokens": max_tokens,
                "modelo": modelo,
                "extra": extra,
            }
        )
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
    assert chat.llamadas[0]["max_tokens"] == 400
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


def _agy_no_disponible(*_args, **_kwargs):
    raise FileNotFoundError("agy no instalado en prueba")


def test_sin_clave_funciona_si_agy_responde(db, monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("OPENROUTER_ANALYST_MODEL", raising=False)
    monkeypatch.setattr(e1, "cargar_skill", lambda: "SKILL")
    monkeypatch.setattr(e1, "get_rss_sources", lambda: ["http://feed"])
    monkeypatch.setattr(e1, "obtener_noticias_rss", lambda *_a, **_k: _noticias(1))
    llamadas_agy = []

    def fake_agy(messages, **kwargs):
        llamadas_agy.append({"messages": messages, "kwargs": kwargs})
        return {
            "content": VEREDICTO_RELEVANTE,
            "provider": "agy",
            "model": "gemini-4-neon-high",
            "modelo": "gemini-4-neon-high",
            "usage": {"input_tokens": 10, "output_tokens": 5},
            "fallback_usado": False,
        }

    monkeypatch.setattr(cliente_openrouter, "llamar_llm_agy_primero", fake_agy)
    monkeypatch.setattr(
        cliente_openrouter.requests,
        "post",
        lambda *a, **k: pytest.fail("no debe llamar a OpenRouter si agy responde"),
    )

    resumen = e1.main()
    assert len(llamadas_agy) == 1
    assert resumen["evaluados"] == 1
    assert resumen["relevantes"] == 1
    assert resumen["costo_usd"] == 0.0


def test_falta_la_clave_lanza_si_agy_falla_y_no_llama_red(db, monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("OPENROUTER_ANALYST_MODEL", raising=False)
    monkeypatch.setattr(e1, "cargar_skill", lambda: "SKILL")
    monkeypatch.setattr(e1, "get_rss_sources", lambda: ["http://feed"])
    monkeypatch.setattr(e1, "obtener_noticias_rss", lambda *_a, **_k: _noticias(1))
    monkeypatch.setattr(cliente_openrouter, "llamar_llm_agy_primero", _agy_no_disponible)
    llamadas_red = []
    monkeypatch.setattr(
        cliente_openrouter.requests,
        "post",
        lambda *a, **k: llamadas_red.append(a),
    )

    with pytest.raises(RuntimeError):
        e1.main()
    assert llamadas_red == []


def test_cliente_chat_usa_agy_primero_y_hace_fallback_a_openrouter(monkeypatch):
    monkeypatch.delenv("OPENROUTER_ANALYST_MODEL", raising=False)
    mensajes = [{"role": "user", "content": "hola"}]

    # 1) agy responde -> costo 0.0 y sin llamar a OpenRouter ni requerir api_key.
    llamadas_agy = []

    def fake_agy(msgs, **kwargs):
        llamadas_agy.append(msgs)
        return {"content": "desde-agy", "provider": "agy", "usage": {"input_tokens": 5}}

    monkeypatch.setattr(cliente_openrouter, "llamar_llm_agy_primero", fake_agy)
    monkeypatch.setattr(
        cliente_openrouter.requests,
        "post",
        lambda *a, **k: pytest.fail("no debe llamar a OpenRouter si agy responde"),
    )
    texto, usage, costo = cliente_openrouter.chat(mensajes, api_key="", max_tokens=100)
    assert len(llamadas_agy) == 1
    assert texto == "desde-agy"
    assert usage == {"input_tokens": 5}
    assert costo == 0.0

    # 2) agy falla -> cae a OpenRouter como respaldo.
    monkeypatch.setattr(cliente_openrouter, "llamar_llm_agy_primero", _agy_no_disponible)

    class Respuesta:
        status_code = 200
        text = ""

        def json(self):
            return {
                "choices": [{"message": {"content": "desde-openrouter"}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5, "cost": 0.0004},
            }

    llamadas_or = []
    monkeypatch.setattr(
        cliente_openrouter.requests,
        "post",
        lambda *a, **k: llamadas_or.append(k["json"]) or Respuesta(),
    )
    texto_fb, _usage_fb, costo_fb = cliente_openrouter.chat(
        mensajes, api_key=CLAVE_FALSA, max_tokens=100
    )
    assert len(llamadas_or) == 1
    assert texto_fb == "desde-openrouter"
    assert costo_fb == pytest.approx(0.0004)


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



# --- S2.13: razonamiento apagado, response_format con degradacion y registro de lo ilegible ---


def test_parseo_tolerante_no_lanza_con_vacio_ni_none():
    assert e1.parsear_veredicto("") is None
    assert e1.parsear_veredicto("   \n ") is None
    assert e1.parsear_veredicto(None) is None
    assert e1.parsear_veredicto("```json\n\n```") is None
    assert e1.parsear_veredicto("texto sin ningun objeto") is None
    assert e1.parsear_veredicto(f"```\n{VEREDICTO_RELEVANTE}\n```") is not None


def test_evaluar_item_manda_reasoning_y_response_format_de_la_config(monkeypatch):
    chat = _chat_fijo(VEREDICTO_RELEVANTE)
    monkeypatch.setattr(cliente_openrouter, "chat", chat)
    curador_cfg = cliente_openrouter.cargar_config()["curador"]

    veredicto, _usage, _costo = e1.evaluar_item(
        "SKILL", "Item", "", api_key=CLAVE_FALSA, modelo=MODELO_CONFIG, max_tokens=400
    )

    assert veredicto is not None and veredicto.relevante is True
    assert len(chat.llamadas) == 1
    extra = chat.llamadas[0]["extra"]
    assert extra["reasoning"] == {"enabled": False}
    assert extra["reasoning"] == curador_cfg["reasoning"]
    assert extra["response_format"] == {"type": "json_object"}
    assert extra["response_format"] == curador_cfg["response_format"]


def test_main_manda_reasoning_apagado_y_response_format(db, monkeypatch):
    """El camino real (main -> evaluar_item -> chat) manda los parametros de config['curador']."""
    chat = _chat_fijo(VEREDICTO_RELEVANTE)
    _preparar_etapa1(monkeypatch, chat, noticias=_noticias(1))

    e1.main()

    extra = chat.llamadas[0]["extra"]
    assert extra["reasoning"] == {"enabled": False}
    assert extra["response_format"] == {"type": "json_object"}
    assert chat.llamadas[0]["max_tokens"] == 400


def test_respuesta_vacia_se_registra_y_el_costo_queda_en_finops(db, monkeypatch, caplog):
    usage = {
        "prompt_tokens": 10,
        "completion_tokens": 300,
        "completion_tokens_details": {"reasoning_tokens": 300},
    }
    chat = _chat_fijo("", costo=0.0007, usage=usage)
    _preparar_etapa1(monkeypatch, chat, noticias=_noticias(1))

    with caplog.at_level(logging.WARNING), pytest.raises(RuntimeError):
        e1.main()

    assert "respuesta vacía" in caplog.text
    assert "reasoning_tokens=300" in caplog.text
    with sqlite3.connect(db) as conn:
        filas = conn.execute("SELECT costo_usd FROM finops_log").fetchall()
    assert len(filas) == 1
    assert filas[0][0] == pytest.approx(0.0007)


def test_respuesta_ilegible_loguea_solo_los_primeros_200_caracteres(monkeypatch, caplog):
    basura = "x" * 500
    chat = _chat_fijo(basura)
    monkeypatch.setattr(cliente_openrouter, "chat", chat)

    with caplog.at_level(logging.WARNING):
        veredicto, _usage, _costo = e1.evaluar_item(
            "SKILL", "Item", "", api_key=CLAVE_FALSA, modelo=MODELO_CONFIG, max_tokens=400
        )

    assert veredicto is None
    assert "x" * 200 in caplog.text
    assert "x" * 201 not in caplog.text
    assert CLAVE_FALSA not in caplog.text  # nunca se loguea la clave


def test_degradacion_si_el_proveedor_rechaza_response_format(monkeypatch, caplog):
    llamadas = []

    def falso(messages, *, api_key, max_tokens, modelo=None, timeout=60, extra=None):
        llamadas.append({"extra": extra})
        if extra and "response_format" in extra:
            raise RuntimeError("OpenRouter 400: response_format no soportado por el proveedor")
        return VEREDICTO_RELEVANTE, {"prompt_tokens": 10, "completion_tokens": 20}, 0.0002

    monkeypatch.setattr(cliente_openrouter, "chat", falso)

    with caplog.at_level(logging.WARNING):
        veredicto, usage, costo = e1.evaluar_item(
            "SKILL", "Item", "", api_key=CLAVE_FALSA, modelo=MODELO_CONFIG, max_tokens=400
        )

    assert veredicto is not None and veredicto.relevante is True
    assert len(llamadas) == 2  # un solo reintento
    assert "response_format" in llamadas[0]["extra"]
    assert "response_format" not in llamadas[1]["extra"]
    assert llamadas[1]["extra"]["reasoning"] == {"enabled": False}
    assert "degradacion segura" in caplog.text
    # el 400 no se cobra; el costo pagado de la segunda llamada es el que queda
    assert costo == pytest.approx(0.0002)
    assert usage["completion_tokens"] == 20


def test_error_500_no_reintenta(monkeypatch):
    llamadas = []

    def falso(messages, *, api_key, max_tokens, modelo=None, timeout=60, extra=None):
        llamadas.append(extra)
        raise RuntimeError("OpenRouter 500: caida del proveedor")

    monkeypatch.setattr(cliente_openrouter, "chat", falso)

    with pytest.raises(RuntimeError, match="OpenRouter 500"):
        e1.evaluar_item("SKILL", "Item", "", api_key=CLAVE_FALSA, modelo=MODELO_CONFIG, max_tokens=400)
    assert len(llamadas) == 1


def test_cliente_chat_manda_extra_en_el_cuerpo_y_sin_extra_no_cambia(monkeypatch):
    capturado = {}

    class Respuesta:
        status_code = 200
        text = ""

        def json(self):
            return {
                "choices": [{"message": {"content": "ok"}}],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1, "cost": 0.0},
            }

    def falso_post(url, *, headers, json, timeout):
        capturado["cuerpo"] = json
        return Respuesta()

    monkeypatch.setattr(cliente_openrouter, "llamar_llm_agy_primero", _agy_no_disponible)
    monkeypatch.setattr(cliente_openrouter.requests, "post", falso_post)
    monkeypatch.delenv("OPENROUTER_ANALYST_MODEL", raising=False)
    mensajes = [{"role": "user", "content": "x"}]

    texto, _usage, _costo = cliente_openrouter.chat(
        mensajes, api_key=CLAVE_FALSA, max_tokens=400, extra={"reasoning": {"enabled": False}}
    )
    assert texto == "ok"
    assert capturado["cuerpo"]["reasoning"] == {"enabled": False}
    assert capturado["cuerpo"]["model"] == MODELO_CONFIG

    cliente_openrouter.chat(mensajes, api_key=CLAVE_FALSA, max_tokens=400)
    assert set(capturado["cuerpo"]) == {"model", "messages", "max_tokens"}

