"""Pruebas herméticas del cliente de Telegram del buzón (encargo 36c, S2.30, parte 2).

Cero red, cero procesos y cero gasto: `get` y `enviar_fn` son DOBLES inyectados, la cola vive en
`tmp_path` (`ECOSISTEMA_DB_BUZON`) y el archivo de PID también (`ECOSISTEMA_BUZON_PID`). El token y
el chat son valores FALSOS puestos con `monkeypatch`; ninguna prueba llama a `api.telegram.org`.
"""

import hashlib
import logging

import pytest

from src.core import buzon_cola, buzon_ordenes, buzon_telegram
from src.core.formato_telegram import partir_markdown_para_telegram

TOKEN_FALSO = "123456:AAH-INVENTADO-para-pruebas-000"  # token FALSO: no existe
CHAT_AUTORIZADO = "555000111"
CHAT_AJENO = "999888777"


@pytest.fixture(autouse=True)
def entorno(tmp_path, monkeypatch):
    """Cola y PID en `tmp_path`; token y chat falsos en el entorno; sin profundidad heredada.

    S2.30b: la carga del `.env` queda APAGADA (`ECOSISTEMA_BUZON_SIN_DOTENV`) y la marca de carga se
    reinicia en cada prueba, para que ninguna lea el `.env` REAL del repo. Las pruebas del `.env`
    falso encienden la carga con `ECOSISTEMA_BUZON_DOTENV` apuntando a `tmp_path`.
    """
    monkeypatch.setenv("ECOSISTEMA_DB_BUZON", str(tmp_path / "buzon_ordenes.db"))
    monkeypatch.setenv("ECOSISTEMA_BUZON_PID", str(tmp_path / "buzon_ordenes.pid"))
    monkeypatch.setenv(buzon_ordenes._ENV_HILOS, str(tmp_path / "buzon_hilos.json"))
    monkeypatch.setenv(buzon_telegram.ENV_BOT, TOKEN_FALSO)
    monkeypatch.setenv(buzon_telegram.ENV_CHAT, CHAT_AUTORIZADO)
    monkeypatch.setenv(buzon_telegram.ENV_SIN_DOTENV, "1")
    monkeypatch.delenv(buzon_telegram.ENV_DOTENV, raising=False)
    monkeypatch.setattr(buzon_telegram, "_DOTENV_CARGADO", None)
    monkeypatch.delenv("ECOSISTEMA_DELEGATION_DEPTH", raising=False)
    return tmp_path


class RespuestaFalsa:
    """Doble mínimo de `requests.Response` (lo que usa `obtener_updates`)."""

    def __init__(self, datos, estado=200):
        self._datos = datos
        self.status_code = estado

    def raise_for_status(self):
        if self.status_code >= 400:
            error = RuntimeError(f"HTTP {self.status_code} for url: http://x/bot{TOKEN_FALSO}/y")
            error.response = self
            raise error

    def json(self):
        return self._datos


class GetFalso:
    """Doble de `requests.get`: guarda las llamadas y devuelve lo que diga la prueba."""

    def __init__(self, datos=None, error=None, estado=200):
        self.llamadas = []
        self.datos = datos if datos is not None else {"ok": True, "result": []}
        self.error = error
        self.estado = estado

    def __call__(self, url, params=None, timeout=None):
        self.llamadas.append({"url": url, "params": dict(params or {}), "timeout": timeout})
        if self.error is not None:
            raise self.error
        return RespuestaFalsa(self.datos, estado=self.estado)



class EnviarFalso:
    """Doble del envío: guarda los textos y devuelve lo que diga la prueba."""

    def __init__(self, acepta=True):
        self.textos = []
        self.acepta = acepta

    def __call__(self, texto):
        self.textos.append(texto)
        return self.acepta


def _update(update_id, texto, chat=CHAT_AUTORIZADO, fecha=1700000000):
    """Update con la forma real de la Bot API (solo lo que usa el cliente)."""
    ident = int(chat) if str(chat).isdigit() else chat
    return {
        "update_id": update_id,
        "message": {
            "message_id": update_id,
            "date": fecha,
            "chat": {"id": ident, "type": "private"},
            "from": {"id": ident},
            "text": texto,
        },
    }


# ------------------------------------------------------------------------------ obtener_updates


def test_obtener_updates_pide_offset_timeout_y_solo_mensajes():
    get = GetFalso({"ok": True, "result": [_update(5, "hola")]})

    updates, ok = buzon_telegram.obtener_updates(offset=5, timeout=20, limite=10, get=get)

    assert ok is True
    assert [u["update_id"] for u in updates] == [5]
    llamada = get.llamadas[0]
    assert llamada["params"]["offset"] == 5
    assert llamada["params"]["timeout"] == 20
    assert llamada["params"]["limit"] == 10
    assert llamada["params"]["allowed_updates"] == '["message"]'
    assert llamada["timeout"] > 20  # el cliente espera más que el servidor
    assert llamada["url"].startswith(buzon_telegram.API_BASE + "/bot")


def test_limite_fuera_de_rango_se_recorta_a_la_bot_api():
    get = GetFalso()

    buzon_telegram.obtener_updates(limite=500, get=get)

    assert get.llamadas[0]["params"]["limit"] == buzon_telegram.LIMITE_MAX


def test_sin_token_no_consulta_y_no_rompe(monkeypatch):
    monkeypatch.delenv(buzon_telegram.ENV_BOT, raising=False)
    get = GetFalso()

    assert buzon_telegram.obtener_updates(get=get) == ([], False)
    assert get.llamadas == []
    assert buzon_telegram.configurado() is False


def test_ok_false_y_result_invalido_devuelven_false():
    assert buzon_telegram.obtener_updates(get=GetFalso({"ok": False})) == ([], False)
    assert buzon_telegram.obtener_updates(get=GetFalso({"ok": True, "result": "x"})) == ([], False)


# --------------------------------------------------------------------------------- allowlist


def test_chat_ajeno_no_produce_mensaje_y_no_filtra_el_texto(caplog):
    secreto_ajeno = "mi direccion y mi telefono son privados"
    updates = [_update(10, secreto_ajeno, chat=CHAT_AJENO)]

    with caplog.at_level(logging.WARNING):
        mensajes = buzon_telegram.mensajes_nuevos(updates, CHAT_AUTORIZADO)

    assert mensajes == []
    assert "chat no autorizado" in caplog.text
    huella = hashlib.sha256(CHAT_AJENO.encode()).hexdigest()[:12]
    assert f"id_hash={huella}" in caplog.text
    assert f"largo={len(secreto_ajeno)}" in caplog.text
    assert secreto_ajeno not in caplog.text
    assert CHAT_AJENO not in caplog.text


def test_chat_autorizado_pasa_y_allowlist_vacia_ignora_todo():
    updates = [_update(11, "orden buena", chat=CHAT_AUTORIZADO)]

    mensajes = buzon_telegram.mensajes_nuevos(updates, CHAT_AUTORIZADO)

    assert mensajes == [
        {
            "update_id": 11,
            "message_id": 11,
            "reply_to_message_id": None,
            "chat_id": CHAT_AUTORIZADO,
            "texto": "orden buena",
            "date": 1700000000,
        }
    ]
    assert buzon_telegram.mensajes_nuevos(updates, None) == []


def test_updates_sin_texto_o_sin_message_se_ignoran():
    updates = [
        {"update_id": 12, "edited_message": {"text": "no es un mensaje nuevo"}},
        {"update_id": 13, "message": {"chat": {"id": int(CHAT_AUTORIZADO)}}},
        {"update_id": 14, "message": {"chat": {"id": int(CHAT_AUTORIZADO)}, "sticker": {}}},
        "basura",
    ]

    assert buzon_telegram.mensajes_nuevos(updates, CHAT_AUTORIZADO) == []


def test_desde_ts_descarta_lo_anterior_al_arranque():
    updates = [_update(20, "vieja", fecha=100), _update(21, "nueva", fecha=2000)]

    mensajes = buzon_telegram.mensajes_nuevos(updates, CHAT_AUTORIZADO, desde_ts=1000)

    assert [m["update_id"] for m in mensajes] == [21]


# ---------------------------------------------------------------------------- descartar backlog


def test_descartar_backlog_pide_el_ultimo_update():
    get = GetFalso({"ok": True, "result": [_update(77, "vieja")]})

    ultimo = buzon_telegram.descartar_backlog(
        obtener=lambda **kwargs: buzon_telegram.obtener_updates(get=get, **kwargs)
    )

    assert ultimo == 77
    assert get.llamadas[0]["params"]["offset"] == -1
    assert get.llamadas[0]["params"]["limit"] == 1
    assert get.llamadas[0]["params"]["timeout"] == 0


def test_descartar_backlog_sin_nada_o_con_fallo_devuelve_none():
    assert buzon_telegram.descartar_backlog(obtener=lambda **_k: ([], True)) is None
    assert buzon_telegram.descartar_backlog(obtener=lambda **_k: ([_update(1, "x")], False)) is None


# ------------------------------------------------------------------- offset e idempotencia


def test_el_siguiente_offset_es_el_mayor_update_id_mas_uno():
    get = GetFalso(
        {"ok": True, "result": [_update(5, "cinco"), _update(6, "seis"), _update(7, "siete")]}
    )
    enviar = EnviarFalso()

    sondeo = buzon_ordenes._pasada_telegram(
        offset=5,
        obtener=lambda **kwargs: buzon_telegram.obtener_updates(get=get, **kwargs),
        enviar_fn=enviar,
    )

    assert sondeo == {"ok": True, "encoladas": 3, "offset": 8}
    assert buzon_cola.resumen()["pendientes"] == 3
    assert enviar.textos == [buzon_ordenes.ACUSE_RECIBIDO] * 3


def test_el_mismo_update_dos_veces_encola_una_sola_orden_y_un_solo_acuse():
    get = GetFalso({"ok": True, "result": [_update(30, "orden repetida")]})
    enviar = EnviarFalso()

    def obtener(**kwargs):
        return buzon_telegram.obtener_updates(get=get, **kwargs)

    primera = buzon_ordenes._pasada_telegram(obtener=obtener, enviar_fn=enviar)
    segunda = buzon_ordenes._pasada_telegram(offset=31, obtener=obtener, enviar_fn=enviar)

    assert primera["encoladas"] == 1
    assert segunda["encoladas"] == 0
    assert enviar.textos == [buzon_ordenes.ACUSE_RECIBIDO]
    ultima = buzon_cola.resumen()["ultima"]
    assert ultima["clave"] == "tg:30"
    assert ultima["update_id"] == 30
    assert ultima["origen"] == buzon_ordenes.ORIGEN_TELEGRAM
    assert buzon_cola.resumen()["pendientes"] == 1


def test_un_chat_ajeno_no_encola_pero_el_offset_avanza(caplog):
    get = GetFalso(
        {"ok": True, "result": [_update(40, "intruso", chat=CHAT_AJENO), _update(41, "mia")]}
    )
    enviar = EnviarFalso()

    with caplog.at_level(logging.WARNING):
        sondeo = buzon_ordenes._pasada_telegram(
            obtener=lambda **kwargs: buzon_telegram.obtener_updates(get=get, **kwargs),
            enviar_fn=enviar,
        )

    assert sondeo == {"ok": True, "encoladas": 1, "offset": 42}
    assert buzon_cola.resumen()["pendientes"] == 1
    assert buzon_cola.resumen()["ultima"]["clave"] == "tg:41"
    assert "intruso" not in caplog.text


def test_fallo_de_red_no_encola_y_conserva_el_offset():
    get = GetFalso(error=ConnectionError(f"fallo en http://x/bot{TOKEN_FALSO}/getUpdates"))

    sondeo = buzon_ordenes._pasada_telegram(
        offset=8, obtener=lambda **kwargs: buzon_telegram.obtener_updates(get=get, **kwargs)
    )

    assert sondeo == {"ok": False, "encoladas": 0, "offset": 8}
    assert buzon_cola.resumen()["pendientes"] == 0


def test_el_error_de_red_no_deja_el_token_en_el_registro(caplog):
    get = GetFalso(error=ConnectionError(f"Max retries exceeded with url: /bot{TOKEN_FALSO}/x"))

    with caplog.at_level(logging.DEBUG):
        updates, ok = buzon_telegram.obtener_updates(get=get)

    assert (updates, ok) == ([], False)
    assert TOKEN_FALSO not in caplog.text
    assert "getUpdates" in caplog.text


def test_error_http_registra_el_codigo_y_no_la_url(caplog):
    get = GetFalso({"ok": False}, estado=401)

    with caplog.at_level(logging.WARNING):
        updates, ok = buzon_telegram.obtener_updates(get=get)

    assert (updates, ok) == ([], False)
    assert "401" in caplog.text
    assert TOKEN_FALSO not in caplog.text


# --------------------------------------------------------------------- redacción y truncado


def test_enviar_redacta_trunca_y_nunca_manda_el_token():
    enviar = EnviarFalso()
    texto = f"token={TOKEN_FALSO} " + "a" * 5000

    assert buzon_telegram.enviar(texto, enviar_fn=enviar) is True

    mandado = enviar.textos[0]
    assert TOKEN_FALSO not in mandado
    assert "token=***" in mandado
    assert len(mandado) <= buzon_telegram.largo_maximo()
    assert mandado.endswith(buzon_telegram.MARCA_TRUNCADO)
    assert buzon_telegram.largo_maximo() == buzon_ordenes.cargar_config()["max_largo_parte"]


# ----------------------------------------------- respuesta completa partida (S2.32)


def _reconstruir(partes):
    """Concatena las partes quitando la numeracion `N/M ` de cada una."""
    trozos = []
    for parte in partes:
        cabecera, _, resto = parte.partition(" ")
        assert "/" in cabecera  # numeracion presente cuando hay varias partes
        trozos.append(resto)
    return "".join(trozos)


def test_un_texto_de_10000_caracteres_se_parte_en_trozos_reconstruibles():
    texto = "".join(f"linea {i} de relleno\n" for i in range(500))  # ~10 000 caracteres
    assert len(texto) >= 10000

    partes = partir_markdown_para_telegram(
        texto,
        maximo=buzon_telegram.largo_parte_maximo(),
        partes_maximas=buzon_telegram.max_partes(),
        marca_truncado=buzon_telegram.MARCA_TRUNCADO,
    )

    assert 1 < len(partes) <= buzon_telegram.max_partes()
    assert all(len(parte) <= buzon_telegram.largo_parte_maximo() for parte in partes)
    assert _reconstruir(partes) == texto.strip().replace("\n", "") or "\n".join(
        p.partition(" ")[2] for p in partes
    ) == texto.strip()


def test_con_mas_de_cinco_partes_se_trunca_con_marca():
    texto = "x" * 40000

    partes = partir_markdown_para_telegram(
        texto,
        maximo=buzon_telegram.largo_parte_maximo(),
        partes_maximas=buzon_telegram.max_partes(),
        marca_truncado=buzon_telegram.MARCA_TRUNCADO,
    )

    assert len(partes) == buzon_telegram.max_partes()
    assert all(len(parte) <= buzon_telegram.largo_parte_maximo() for parte in partes)
    assert partes[-1].endswith(buzon_telegram.MARCA_TRUNCADO)


def test_enviar_completo_parte_y_redacta_el_secreto_del_medio():
    enviar = EnviarFalso()
    texto = "a" * 3000 + f" token={TOKEN_FALSO} " + "b" * 3000

    assert buzon_telegram.enviar_completo(texto, enviar_fn=enviar) is True

    assert len(enviar.textos) > 1
    for parte in enviar.textos:
        assert TOKEN_FALSO not in parte
        assert len(parte) <= buzon_telegram.largo_parte_maximo()
    assert "token=***" in "".join(enviar.textos)


def test_un_salto_de_linea_temprano_no_produce_partes_casi_vacias():
    """Hallazgo (b): un `\n` al inicio no debe cortar; se corta en el ultimo espacio."""
    texto = "hola\n" + "palabra " * 100  # el unico salto esta en la posicion 4

    partes = partir_markdown_para_telegram(
        texto, maximo=200, partes_maximas=9, marca_truncado=buzon_telegram.MARCA_TRUNCADO
    )

    assert " ".join(p.partition(" ")[2] for p in partes).split() == texto.split()
    assert all(len(parte) <= 200 for parte in partes)
    assert len(partes[0].partition(" ")[2]) > 100


def test_el_salto_de_linea_en_la_segunda_mitad_si_corta():
    texto = "a" * 150 + "\n" + "b" * 400

    partes = partir_markdown_para_telegram(
        texto, maximo=200, partes_maximas=9, marca_truncado=buzon_telegram.MARCA_TRUNCADO
    )

    assert partes[0].partition(" ")[2] == "a" * 150
    assert _reconstruir(partes) == texto.replace("\n", "") or "\n".join(
        p.partition(" ")[2] for p in partes
    ) == texto


def test_sin_espacios_ni_saltos_utiles_corta_duro_en_el_presupuesto():
    texto = "z" * 1000

    partes = partir_markdown_para_telegram(
        texto, maximo=200, partes_maximas=9, marca_truncado=buzon_telegram.MARCA_TRUNCADO
    )

    assert all(len(parte) <= 200 for parte in partes)
    assert _reconstruir(partes) == texto


def test_un_tope_explicito_menor_a_200_no_se_eleva():
    partes = partir_markdown_para_telegram(
        "x " * 200, maximo=60, partes_maximas=9, marca_truncado=buzon_telegram.MARCA_TRUNCADO
    )

    assert len(partes) > 1
    assert all(len(parte) <= 60 for parte in partes)


def test_un_tope_mayor_a_4096_se_acota_al_limite_de_telegram():
    partes = partir_markdown_para_telegram(
        "y" * 20000, maximo=10000, partes_maximas=9, marca_truncado=buzon_telegram.MARCA_TRUNCADO
    )

    assert len(partes) > 1
    assert all(len(parte) <= buzon_telegram.LIMITE_TELEGRAM for parte in partes)


def test_el_tope_diminuto_conserva_espacio_para_numeracion_y_marca():
    partes = partir_markdown_para_telegram(
        "w" * 500, maximo=1, partes_maximas=2, marca_truncado=buzon_telegram.MARCA_TRUNCADO
    )

    assert len(partes) == 2
    assert partes[-1].endswith(buzon_telegram.MARCA_TRUNCADO)
    assert all(len(parte) > len("1/2 ") for parte in partes)


@pytest.mark.parametrize("invalido", ["abc", 0, -5, {}, True])
def test_enviar_completo_con_tope_invalido_usa_el_default(invalido):
    enviar = EnviarFalso()

    assert buzon_telegram.enviar_completo("q" * 5000, enviar_fn=enviar, maximo=invalido) is True

    assert len(enviar.textos) == 2  # 3900 de default => 2 partes
    assert all(len(parte) <= buzon_telegram.MAX_LARGO_DEFECTO for parte in enviar.textos)
    assert max(len(parte) for parte in enviar.textos) > 1000


def test_enviar_completo_registra_el_indice_real_de_la_parte_rechazada(caplog):
    llamadas = []

    def enviar(texto):
        llamadas.append(texto)
        return len(llamadas) != 2  # solo la parte 2 se rechaza (la 1 y la 3 si)

    texto = "k" * 450

    with caplog.at_level(logging.WARNING):
        resultado = buzon_telegram.enviar_completo(
            texto, enviar_fn=enviar, maximo=200, partes_maximas=9
        )

    assert resultado is False
    assert len(llamadas) >= 3
    assert f"parte 2/{len(llamadas)} no aceptada" in caplog.text
    assert "parte 3/" not in caplog.text


def test_enviar_completo_con_texto_corto_manda_un_solo_mensaje():
    enviar = EnviarFalso()

    assert buzon_telegram.enviar_completo("respuesta corta", enviar_fn=enviar) is True

    assert enviar.textos == ["respuesta corta"]


def test_enviar_completo_sin_texto_no_manda_nada():
    enviar = EnviarFalso()

    assert buzon_telegram.enviar_completo("   ", enviar_fn=enviar) is False

    assert enviar.textos == []



def test_enviar_acepta_el_techo_explicito_y_un_fallo_devuelve_false():
    enviar = EnviarFalso()

    buzon_telegram.enviar("b" * 100, enviar_fn=enviar, maximo=50)

    assert len(enviar.textos[0]) == 50

    def revienta(_texto):
        raise RuntimeError(f"no se pudo enviar a http://x/bot{TOKEN_FALSO}/sendMessage")

    assert buzon_telegram.enviar("hola", enviar_fn=revienta) is False


def test_el_acuse_no_lleva_el_token():
    enviar = EnviarFalso()

    buzon_ordenes._pasada_telegram(
        obtener=lambda **_k: ([_update(50, f"con {TOKEN_FALSO} dentro")], True),
        enviar_fn=enviar,
    )

    assert enviar.textos == [buzon_ordenes.ACUSE_RECIBIDO]
    assert TOKEN_FALSO not in enviar.textos[0]


# ------------------------------------------------------------------------------ parsear_rol


def test_parsear_rol_con_y_sin_arroba():
    roles = buzon_telegram.roles_disponibles()
    assert "documentador" in roles

    assert buzon_telegram.parsear_rol("/rol documentador escribe la bitácora", roles) == (
        "documentador",
        "escribe la bitácora",
    )
    assert buzon_telegram.parsear_rol("/rol@MiBot programador arregla X", roles) == (
        "programador",
        "arregla X",
    )


def test_parsear_rol_sin_prefijo_o_con_rol_desconocido_devuelve_el_texto():
    roles = buzon_telegram.roles_disponibles()
    texto = "revisa el backlog y dime algo"

    assert buzon_telegram.parsear_rol(texto, roles) == (None, texto)
    assert buzon_telegram.parsear_rol("/rol inventado haz algo", roles) == (
        None,
        "/rol inventado haz algo",
    )


# ------------------------------------------------------------------------------------ estado


def test_estado_solo_publica_booleanos_de_telegram(capsys):
    buzon_ordenes.main(["estado"])

    salida = capsys.readouterr().out
    assert '"configurado": true' in salida
    assert '"chat_configurado": true' in salida
    assert TOKEN_FALSO not in salida
    assert CHAT_AUTORIZADO not in salida


# ------------------------------------------------------------- carga del .env (S2.30b, 36f)

TOKEN_DOTENV = "999000:AAF-FALSO-en-archivo-111"  # token FALSO escrito en el `.env` de prueba


def _escribir_dotenv(tmp_path, token=TOKEN_DOTENV, chat=CHAT_AUTORIZADO):
    """Escribe un `.env` FALSO en `tmp_path` (nunca el real) y devuelve su ruta."""
    ruta = tmp_path / ".env"
    lineas = [f"{buzon_telegram.ENV_BOT}={token}", f"{buzon_telegram.ENV_CHAT}={chat}"]
    ruta.write_text("\n".join(lineas) + "\n", encoding="utf-8")
    return ruta


def _activar_dotenv(monkeypatch, ruta):
    """Enciende la carga del `.env` apuntando a `ruta` y deja las variables fuera del entorno."""
    monkeypatch.delenv(buzon_telegram.ENV_SIN_DOTENV, raising=False)
    monkeypatch.setenv(buzon_telegram.ENV_DOTENV, str(ruta))
    monkeypatch.delenv(buzon_telegram.ENV_BOT, raising=False)
    monkeypatch.delenv(buzon_telegram.ENV_CHAT, raising=False)
    monkeypatch.setattr(buzon_telegram, "_DOTENV_CARGADO", None)


def test_un_dotenv_con_token_y_chat_deja_el_estado_configurado(tmp_path, monkeypatch, capsys):
    _activar_dotenv(monkeypatch, _escribir_dotenv(tmp_path))

    assert buzon_telegram.token() == TOKEN_DOTENV
    assert buzon_telegram.chat_id() == CHAT_AUTORIZADO
    assert buzon_telegram.configurado() is True
    assert buzon_telegram.chat_configurado() is True

    assert buzon_ordenes.main(["estado"]) == buzon_ordenes.RC_OK
    salida = capsys.readouterr().out
    assert '"configurado": true' in salida
    assert '"chat_configurado": true' in salida
    # Solo booleanos: ni el token del archivo ni el chat salen por consola.
    assert TOKEN_DOTENV not in salida
    assert CHAT_AUTORIZADO not in salida


def test_sin_dotenv_y_sin_variables_el_estado_no_esta_configurado(tmp_path, monkeypatch):
    _activar_dotenv(monkeypatch, tmp_path / "no_existe.env")

    assert buzon_telegram.cargar_dotenv() is False
    assert buzon_telegram.token() is None
    assert buzon_telegram.chat_id() is None
    assert buzon_telegram.configurado() is False
    assert buzon_telegram.chat_configurado() is False


def test_una_variable_del_entorno_manda_sobre_el_dotenv(tmp_path, monkeypatch):
    _activar_dotenv(monkeypatch, _escribir_dotenv(tmp_path))
    monkeypatch.setenv(buzon_telegram.ENV_BOT, TOKEN_FALSO)
    monkeypatch.setenv(buzon_telegram.ENV_CHAT, CHAT_AJENO)

    assert buzon_telegram.token() == TOKEN_FALSO
    assert buzon_telegram.chat_id() == CHAT_AJENO
    assert buzon_telegram.chat_id() != CHAT_AUTORIZADO  # el archivo no pisa el entorno


def test_la_carga_del_dotenv_es_una_sola_vez_por_ruta(tmp_path, monkeypatch):
    ruta = _escribir_dotenv(tmp_path)
    _activar_dotenv(monkeypatch, ruta)

    assert buzon_telegram.cargar_dotenv() is True
    assert buzon_telegram._DOTENV_CARGADO == ruta
    assert buzon_telegram.cargar_dotenv() is False  # segunda vez: no se vuelve a leer


def test_el_apagador_del_dotenv_deja_solo_el_entorno(tmp_path, monkeypatch):
    _activar_dotenv(monkeypatch, _escribir_dotenv(tmp_path))
    monkeypatch.setenv(buzon_telegram.ENV_SIN_DOTENV, "1")

    assert buzon_telegram.cargar_dotenv() is False
    assert buzon_telegram.token() is None
    assert buzon_telegram.chat_configurado() is False


# ----------------------------------------------------------- hilos y replies (30-dic-2026)


class EnviarConReplyFalso:
    """Doble de envio que registra `reply_to_message_id` y asigna `message_id` consecutivos."""

    def __init__(self, primer_id=500):
        self.llamadas = []
        self._siguiente_id = primer_id

    def __call__(self, texto, reply_to_message_id=None):
        msg_id = self._siguiente_id
        self._siguiente_id += 1
        self.llamadas.append(
            {"texto": texto, "reply_to_message_id": reply_to_message_id, "message_id": msg_id}
        )
        return (True, msg_id)


def _update_reply(update_id, message_id, texto, reply_to_message_id=None, chat=CHAT_AUTORIZADO):
    update = _update(update_id, texto, chat=chat)
    update["message"]["message_id"] = message_id
    if reply_to_message_id is not None:
        update["message"]["reply_to_message"] = {"message_id": reply_to_message_id}
    return update


def test_mensajes_nuevos_captura_message_id_y_reply_to_message_id():
    updates = [
        _update_reply(1, 101, "hola"),
        _update_reply(2, 102, "sigue", reply_to_message_id=500),
    ]

    mensajes = buzon_telegram.mensajes_nuevos(updates, CHAT_AUTORIZADO)

    assert mensajes[0]["message_id"] == 101
    assert mensajes[0]["reply_to_message_id"] is None
    assert mensajes[1]["message_id"] == 102
    assert mensajes[1]["reply_to_message_id"] == 500


def test_enviar_completo_con_ids_responde_al_mensaje_y_encadena_partes():
    enviar = EnviarConReplyFalso(primer_id=700)

    ok, ids = buzon_telegram.enviar_completo_con_ids(
        "a" * 500,
        enviar_fn=enviar,
        maximo=200,
        partes_maximas=5,
        reply_to_message_id=101,
    )

    assert ok is True
    assert len(ids) >= 3
    assert enviar.llamadas[0]["reply_to_message_id"] == 101
    assert enviar.llamadas[1]["reply_to_message_id"] == enviar.llamadas[0]["message_id"]
    assert enviar.llamadas[2]["reply_to_message_id"] == enviar.llamadas[1]["message_id"]


def test_flujo_completo_reply_incluye_contexto_y_sin_reply_no_incluye():
    envio = EnviarConReplyFalso(primer_id=500)
    tareas_recibidas = []

    def despachar(rol, texto, **kwargs):
        tareas_recibidas.append(texto)
        return {"completado": True, "estado": "completado", "costo_usd": 0.01, "respuesta": "Resp"}

    def enrutar_falso(_texto):
        from src.core.enrutador import METODO_SEMANTICO, Decision

        return Decision(
            rol="documentador",
            metodo=METODO_SEMANTICO,
            confianza=1.0,
            motivo="test",
            ranking=[],
        )

    # 1. Mensaje inicial (sin reply)
    sondeo1 = buzon_ordenes._pasada_telegram(
        obtener=lambda **_k: ([_update_reply(1, 100, "Primera pregunta")], True),
        enviar_fn=envio,
    )
    assert sondeo1["encoladas"] == 1
    assert envio.llamadas[0]["reply_to_message_id"] == 100  # acuse responde a 100

    buzon_ordenes._pasada(
        despachar=despachar,
        enrutar_fn=enrutar_falso,
        al_cerrar=lambda o: buzon_ordenes._notificar_cierre(o, enviar_fn=envio),
    )
    assert tareas_recibidas[0] == "Primera pregunta"
    bot_resp_id = envio.llamadas[1]["message_id"]
    assert envio.llamadas[1]["reply_to_message_id"] == 100

    # 2. Reply al mensaje del bot -> incluye contexto
    buzon_ordenes._pasada_telegram(
        obtener=lambda **_k: (
            [_update_reply(2, 101, "Segunda pregunta", reply_to_message_id=bot_resp_id)],
            True,
        ),
        enviar_fn=envio,
    )
    buzon_ordenes._pasada(
        despachar=despachar,
        enrutar_fn=enrutar_falso,
        al_cerrar=lambda o: buzon_ordenes._notificar_cierre(o, enviar_fn=envio),
    )
    assert buzon_ordenes.ENCABEZADO_CONTEXTO_HILO in tareas_recibidas[1]
    assert "Primera pregunta" in tareas_recibidas[1]
    assert "Resp" in tareas_recibidas[1]
    assert "Segunda pregunta" in tareas_recibidas[1]

    # 3. Mensaje nuevo SIN reply -> sin memoria
    buzon_ordenes._pasada_telegram(
        obtener=lambda **_k: ([_update_reply(3, 102, "Tema aparte")], True),
        enviar_fn=envio,
    )
    buzon_ordenes._pasada(
        despachar=despachar,
        enrutar_fn=enrutar_falso,
        al_cerrar=lambda o: buzon_ordenes._notificar_cierre(o, enviar_fn=envio),
    )
    assert tareas_recibidas[2] == "Tema aparte"

    # 4. Reply a mensaje desconocido -> sin memoria
    buzon_ordenes._pasada_telegram(
        obtener=lambda **_k: (
            [_update_reply(4, 103, "Reply viejo", reply_to_message_id=99999)],
            True,
        ),
        enviar_fn=envio,
    )
    buzon_ordenes._pasada(
        despachar=despachar,
        enrutar_fn=enrutar_falso,
        al_cerrar=lambda o: buzon_ordenes._notificar_cierre(o, enviar_fn=envio),
    )
    assert tareas_recibidas[3] == "Reply viejo"


def test_hilo_limita_a_seis_intercambios():
    padre = None
    for i in range(1, 9):
        buzon_ordenes.registrar_orden_hilo(
            i,
            user_message_id=100 + i,
            reply_to_message_id=200 + i - 1 if padre else None,
            parent_orden_id=padre,
            texto_usuario=f"pregunta-{i}",
            bot_message_ids=[200 + i],
        )
        buzon_ordenes.registrar_respuesta_hilo(i, respuesta_bot=f"respuesta-{i}")
        padre = i

    buzon_ordenes.registrar_orden_hilo(
        9,
        user_message_id=109,
        reply_to_message_id=208,
        parent_orden_id=8,
        texto_usuario="pregunta-9",
    )

    contexto = buzon_ordenes.construir_contexto_hilo(9)
    assert "pregunta-1" not in contexto
    assert "pregunta-2" not in contexto
    for i in range(3, 9):
        assert f"pregunta-{i}" in contexto
        assert f"respuesta-{i}" in contexto


def test_hilo_trunca_por_caracteres_descartando_mas_antiguos():
    padre = None
    for i in range(1, 5):
        buzon_ordenes.registrar_orden_hilo(
            i,
            user_message_id=10 + i,
            parent_orden_id=padre,
            texto_usuario=f"U{i} " + ("x" * 200),
            bot_message_ids=[20 + i],
        )
        buzon_ordenes.registrar_respuesta_hilo(i, respuesta_bot=f"B{i} " + ("y" * 200))
        padre = i

    buzon_ordenes.registrar_orden_hilo(
        5, user_message_id=15, parent_orden_id=4, texto_usuario="actual"
    )

    contexto = buzon_ordenes.construir_contexto_hilo(
        5, max_intercambios=6, max_chars_total=550, max_chars_mensaje=220
    )
    assert len(contexto) <= 550
    assert "U1 " not in contexto
    assert "U4 " in contexto


def test_mapeo_hilos_acota_registros_en_disco():
    for i in range(1, 8):
        buzon_ordenes.registrar_orden_hilo(
            i,
            user_message_id=i,
            texto_usuario=f"msg-{i}",
            bot_message_ids=[100 + i],
            max_registros=4,
        )

    datos = buzon_ordenes._cargar_hilos()
    assert sorted(int(k) for k in datos["ordenes"]) == [4, 5, 6, 7]
    assert "101" not in datos["mensajes_bot"]
    assert "107" in datos["mensajes_bot"]


def test_tope_diario_sigue_bloqueando_con_hilo_activo(monkeypatch):
    buzon_ordenes.registrar_orden_hilo(
        1,
        user_message_id=100,
        texto_usuario="previa",
        bot_message_ids=[200],
    )
    buzon_ordenes.registrar_respuesta_hilo(1, respuesta_bot="resp previa")

    res = buzon_cola.encolar(origen=buzon_ordenes.ORIGEN_TELEGRAM, texto="otra", update_id=99)
    orden_id = res["orden"]["id"]
    buzon_ordenes.registrar_orden_hilo(
        orden_id,
        user_message_id=101,
        reply_to_message_id=200,
        parent_orden_id=1,
        texto_usuario="otra",
    )

    monkeypatch.setattr(buzon_cola, "gasto_del_dia", lambda ahora=None: 1.0)
    llamadas = []
    cerrada = buzon_ordenes._procesar_orden(
        res["orden"],
        despachar=lambda *a, **k: llamadas.append(a),
        enrutar_fn=lambda _t: __import__("src.core.enrutador", fromlist=["Decision"]).Decision(
            rol="documentador", metodo="semantico", confianza=1.0, motivo="test", ranking=[]
        ),
    )

    assert cerrada["estado"] == buzon_cola.BLOQUEADA
    assert cerrada["detalle"] == buzon_ordenes.DETALLE_TOPE_DIARIO
    assert llamadas == []


def test_hilos_no_guarda_token_literal_en_disco():
    buzon_ordenes.registrar_orden_hilo(
        1,
        user_message_id=10,
        texto_usuario=f"hola token={TOKEN_FALSO}",
        bot_message_ids=[20],
    )
    buzon_ordenes.registrar_respuesta_hilo(1, respuesta_bot=f"ok {TOKEN_FALSO}")

    contenido = buzon_ordenes.ruta_hilos().read_text(encoding="utf-8")
    assert TOKEN_FALSO not in contenido


