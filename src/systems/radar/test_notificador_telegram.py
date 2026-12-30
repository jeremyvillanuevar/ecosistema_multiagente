"""S2.13/S2.14: el notificador avisa solo de los relevantes y no repite avisos.

Todo con monkeypatch y una base temporal: ninguna prueba usa red (Telegram no se llama).
"""

import sqlite3
from datetime import datetime

import pytest

from src.systems.radar import notificador_telegram


@pytest.fixture
def db(tmp_path, monkeypatch):
    """Base temporal con el esquema viejo de radar_vistos (la migración la hace el notificador)."""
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


def _capturar_envios(monkeypatch, resultado=True):
    """Sustituye el envío real y devuelve la lista de mensajes; `resultado` simula el éxito."""
    enviados = []

    def falso(mensaje):
        enviados.append(mensaje)
        return resultado

    monkeypatch.setattr(notificador_telegram, "enviar_mensaje_telegram", falso)
    return enviados


def _contar(ruta, condicion):
    with sqlite3.connect(ruta) as conn:
        return conn.execute(f"SELECT COUNT(*) FROM radar_vistos WHERE {condicion}").fetchone()[0]


def _pendientes(ruta):
    """Relevantes sin avisar (los no relevantes nunca se avisan y no cuentan)."""
    return _contar(ruta, "relevante = 1 AND notificado IS NULL")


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


# --- S2.14: sin duplicados (columna `notificado`) ---


def test_la_segunda_corrida_no_vuelve_a_avisar(db, monkeypatch):
    enviados = _capturar_envios(monkeypatch)
    _insertar(db, "Noticia util", 1)
    _insertar(db, "Ruido descartado", 0)

    assert notificador_telegram.notificar_nuevos_reportes() == 1
    assert len(enviados) == 1
    assert _pendientes(db) == 0

    # Segunda corrida: no queda nada pendiente, así que no se envía nada.
    assert notificador_telegram.notificar_nuevos_reportes() == 0
    assert len(enviados) == 1

    # Un ítem relevante insertado después sí se avisa (y solo él).
    _insertar(db, "Noticia posterior", 1)
    assert notificador_telegram.notificar_nuevos_reportes() == 1
    assert len(enviados) == 2
    assert "Noticia posterior" in enviados[1]
    assert "Noticia util" not in enviados[1]


def test_envio_fallido_deja_el_aviso_pendiente(db, monkeypatch):
    enviados = _capturar_envios(monkeypatch, resultado=False)
    _insertar(db, "Noticia util", 1)

    assert notificador_telegram.notificar_nuevos_reportes() == 0
    assert len(enviados) == 1
    assert _pendientes(db) == 1  # no se marcó nada

    # Una corrida posterior con envío correcto sí la avisa y la marca.
    enviados_ok = _capturar_envios(monkeypatch, resultado=True)
    assert notificador_telegram.notificar_nuevos_reportes() == 1
    assert len(enviados_ok) == 1
    assert "Noticia util" in enviados_ok[0]
    assert _pendientes(db) == 0


def test_mas_de_veinte_pendientes_van_en_dos_mensajes_y_solo_marca_el_lote_entregado(db, monkeypatch):
    for i in range(25):
        _insertar(db, f"Noticia {i:02d}", 1)

    enviados = []

    def falso(mensaje):
        enviados.append(mensaje)
        return len(enviados) == 1  # el primer lote se entrega; el segundo falla

    monkeypatch.setattr(notificador_telegram, "enviar_mensaje_telegram", falso)

    assert notificador_telegram.notificar_nuevos_reportes() == 20
    assert len(enviados) == 2
    assert "(1/2)" in enviados[0] and "(2/2)" in enviados[1]
    assert len(enviados[0].splitlines()) == 21  # encabezado + 20 títulos
    assert len(enviados[1].splitlines()) == 6  # encabezado + 5 títulos
    assert _pendientes(db) == 5  # el lote fallido sigue pendiente

# --- S2.14: enviar_mensaje_telegram informa si el envío tuvo éxito ---


class _Respuesta:
    def __init__(self, status_code):
        self.status_code = status_code

    def raise_for_status(self):
        if self.status_code >= 400:
            raise notificador_telegram.requests.exceptions.HTTPError(response=self)


def test_sin_token_ni_chat_devuelve_false_sin_llamar_a_telegram(monkeypatch, capsys):
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.delenv("TELEGRAM_CHAT_ID", raising=False)
    llamadas = []
    monkeypatch.setattr(notificador_telegram.requests, "post", lambda *a, **k: llamadas.append(a))

    assert notificador_telegram.enviar_mensaje_telegram("hola") is False
    assert llamadas == []
    assert "faltan en .env" in capsys.readouterr().out


def test_envio_correcto_devuelve_true(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "token-de-prueba")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "123")
    monkeypatch.setattr(notificador_telegram.requests, "post", lambda *a, **k: _Respuesta(200))

    assert notificador_telegram.enviar_mensaje_telegram("hola") is True


def test_error_http_devuelve_false_y_no_imprime_el_token(monkeypatch, capsys):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "token-secreto-de-prueba")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "123")
    monkeypatch.setattr(notificador_telegram.requests, "post", lambda *a, **k: _Respuesta(500))

    assert notificador_telegram.enviar_mensaje_telegram("hola") is False
    salida = capsys.readouterr().out
    assert "500" in salida
    assert "token-secreto-de-prueba" not in salida


def test_titulos_con_html_se_escapan_en_el_mensaje(db, monkeypatch):
    enviados = _capturar_envios(monkeypatch)
    _insertar(db, "Alerta <script> & modelo > v2", 1)

    assert notificador_telegram.notificar_nuevos_reportes() == 1
    assert len(enviados) == 1
    assert "Alerta &lt;script&gt; &amp; modelo &gt; v2" in enviados[0]
    assert "<script>" not in enviados[0]


def test_enviar_mensaje_telegram_con_reply_y_extrae_message_id(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "token-de-prueba")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "123")
    capturado = {}

    class _RespJson(_Respuesta):
        def json(self):
            return {"ok": True, "result": {"message_id": 777}}

    def _post(url, json=None):
        capturado["payload"] = json
        return _RespJson(200)

    monkeypatch.setattr(notificador_telegram.requests, "post", _post)

    ok, msg_id = notificador_telegram.enviar_mensaje_telegram_con_id(
        "hola", reply_to_message_id=42
    )

    assert ok is True
    assert msg_id == 777
    assert capturado["payload"]["reply_to_message_id"] == 42
