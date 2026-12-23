"""Pruebas hermeticas del formateador Markdown -> HTML de Telegram (NAYF-69).

Cero red y cero secretos reales: todo corre en memoria y con `monkeypatch` sobre `requests.post`.
"""

from html.parser import HTMLParser

import pytest

from src.core import buzon_telegram
from src.core.formato_telegram import (
    SEPARADOR_HORIZONTAL,
    TOPE_TELEGRAM_HTML,
    html_a_texto_plano,
    markdown_a_html_telegram,
    partir_markdown_para_telegram,
)
from src.systems.radar import notificador_telegram


class _ValidadorEtiquetas(HTMLParser):
    """Comprueba que todas las etiquetas HTML abiertas se cierren en orden LIFO."""

    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.pila: list[str] = []

    def handle_starttag(self, tag, attrs):
        self.pila.append(tag)

    def handle_endtag(self, tag):
        assert self.pila, f"Cierre inesperado </{tag}> sin apertura"
        assert self.pila[-1] == tag, f"Etiqueta cruzada: esperaba </{self.pila[-1]}>, llego </{tag}>"
        self.pila.pop()


def _asegurar_html_balanceado(fragmento: str) -> None:
    validador = _ValidadorEtiquetas()
    validador.feed(fragmento)
    validador.close()
    assert validador.pila == [], f"Etiquetas sin cerrar: {validador.pila}"


# ----------------------------------------------------------------- markdown_a_html_telegram


def test_escapado_html_y_texto_plano_identico():
    assert markdown_a_html_telegram(None) == ""
    assert markdown_a_html_telegram("") == ""
    assert markdown_a_html_telegram("respuesta corta") == "respuesta corta"
    assert markdown_a_html_telegram('a < b & c > d "ok"') == 'a &lt; b &amp; c &gt; d "ok"'


def test_encabezados_h1_a_h6_con_espaciado_limpio():
    md = "# Titulo 1\n###   Subtitulo **fuerte** ###\n###### Nivel 6"
    salida = markdown_a_html_telegram(md)
    assert salida == "<b>Titulo 1</b>\n<b>Subtitulo fuerte</b>\n<b>Nivel 6</b>"


def test_reglas_horizontales_no_quedan_crudas():
    for regla in ("---", "***", "___", "- - -"):
        salida = markdown_a_html_telegram(f"Arriba\n{regla}\nAbajo")
        assert regla not in salida
        assert SEPARADOR_HORIZONTAL in salida


def test_cercas_de_codigo_no_transforman_enfasis_ni_pipes_y_cierran_si_falta_cierre():
    md = (
        "```python\n"
        "x = a < b & c > d\n"
        "**no negrita** | col1 | col2 |\n"
        "```\n"
        "\n"
        "```\n"
        "bloque sin cierre con **asteriscos** & <tag>"
    )
    salida = markdown_a_html_telegram(md)
    assert "<pre><code>x = a &lt; b &amp; c &gt; d\n**no negrita** | col1 | col2 |</code></pre>" in salida
    assert "<pre><code>bloque sin cierre con **asteriscos** &amp; &lt;tag&gt;</code></pre>" in salida
    assert "<b>no negrita</b>" not in salida
    _asegurar_html_balanceado(salida)


def test_codigo_inline_no_aplica_reglas_inline():
    md = "Usa `**no_negrita** & <x>` y ``a `b` < c``."
    salida = markdown_a_html_telegram(md)
    assert salida == "Usa <code>**no_negrita** &amp; &lt;x&gt;</code> y <code>a `b` &lt; c</code>."


def test_enlaces_http_https_file_y_otros_esquemas():
    md = (
        '[Doc & "guia"](https://ejemplo.com/a?x=1&y="2") '
        "[Web](http://ejemplo.org/Python_(3)) "
        "[archivo](file:///C:/Proyectos/Ecosistema_Multiagente/AGENTS.md) "
        "[correo](mailto:dev@ejemplo.com)"
    )
    salida = markdown_a_html_telegram(md)
    assert '<a href="https://ejemplo.com/a?x=1&amp;y=&quot;2&quot;">Doc &amp; "guia"</a>' in salida
    assert '<a href="http://ejemplo.org/Python_(3)">Web</a>' in salida
    assert "<code>archivo</code>" in salida
    assert "file:///" not in salida
    assert "<code>correo</code>" in salida
    assert "mailto:" not in salida


def test_tablas_markdown_a_bloques_moviles_sin_pipes_ni_separador():
    md = (
        "| Archivo | Estado | Detalle |\n"
        "| :--- | :---: | ---: |\n"
        "| `uno.py` | **OK** | a & b |\n"
        "| `dos.py` | | pendiente |"
    )
    salida = markdown_a_html_telegram(md)
    esperado = (
        "<b><code>uno.py</code></b>\n"
        "• <b>Estado</b>: <b>OK</b>\n"
        "• <b>Detalle</b>: a &amp; b\n"
        "\n"
        "<b><code>dos.py</code></b>\n"
        "• <b>Detalle</b>: pendiente"
    )
    assert salida == esperado
    assert ":---" not in salida
    assert "|" not in salida


def test_listas_sublistas_y_numeradas():
    md = (
        "- primero\n"
        "* segundo\n"
        "+ tercero\n"
        "  - sub uno\n"
        "    * sub dos\n"
        "1. paso **uno**\n"
        "2. paso dos"
    )
    salida = markdown_a_html_telegram(md)
    esperado = (
        "• primero\n"
        "• segundo\n"
        "• tercero\n"
        "  ◦ sub uno\n"
        "  ◦ sub dos\n"
        "1. paso <b>uno</b>\n"
        "2. paso dos"
    )
    assert salida == esperado


def test_enfasis_y_snake_case_y_asteriscos_sueltos_intactos():
    md = (
        "**negrita** y __otra__ y *cursiva* y ~~tachado~~ y "
        "**negrita con *cursiva* dentro** | "
        "buzon_telegram.py sha256_skill_base a__b__c | 2 * 3 * 4"
    )
    salida = markdown_a_html_telegram(md)
    assert "<b>negrita</b>" in salida
    assert "<b>otra</b>" in salida
    assert "<i>cursiva</i>" in salida
    assert "<s>tachado</s>" in salida
    assert "<b>negrita con <i>cursiva</i> dentro</b>" in salida
    assert "buzon_telegram.py" in salida
    assert "sha256_skill_base" in salida
    assert "a__b__c" in salida
    assert "2 * 3 * 4" in salida
    _asegurar_html_balanceado(salida)


# ------------------------------------------------------------ partir_markdown_para_telegram


def test_partir_texto_vacio_y_tope_4000():
    assert partir_markdown_para_telegram("") == []
    assert partir_markdown_para_telegram("   \n ") == []

    largo = "\n".join(f"- item **{i}** con `codigo_{i}`" for i in range(400))
    partes = partir_markdown_para_telegram(largo, maximo=9999, partes_maximas=10)
    assert len(partes) > 1
    for i, parte in enumerate(partes, 1):
        assert len(parte) <= TOPE_TELEGRAM_HTML
        assert parte.startswith(f"{i}/{len(partes)} ")
        _asegurar_html_balanceado(parte)


def test_partir_largo_con_cercas_y_negritas_balanceado_y_numerado():
    bloque_codigo = "```python\n" + "\n".join(f"linea_codigo_{i} = {i}" for i in range(40)) + "\n```"
    texto_negrita = "**" + " ".join(f"palabra{i}" for i in range(80)) + "**"
    md = f"## Resumen\n\n{bloque_codigo}\n\n{texto_negrita}"

    partes = partir_markdown_para_telegram(md, maximo=220, partes_maximas=15)
    assert len(partes) > 2
    for i, parte in enumerate(partes, 1):
        assert len(parte) <= 220
        assert parte.startswith(f"{i}/{len(partes)} ")
        _asegurar_html_balanceado(parte)

    unido = "".join(p.split(" ", 1)[1] for p in partes)
    assert "<pre><code>" in unido
    assert "</code></pre>" in unido
    assert "linea_codigo_0 = 0" in unido
    assert "linea_codigo_39 = 39" in unido


def test_partir_respeta_entidades_html_en_linea_larga():
    md = "&<>" * 120
    partes = partir_markdown_para_telegram(md, maximo=100, partes_maximas=10)
    assert len(partes) > 1
    for parte in partes:
        assert len(parte) <= 100
        cuerpo = parte.split(" ", 1)[1]
        # Ninguna entidad quedo partida a la mitad (no hay '&' suelto sin ';').
        for trozo in cuerpo.split("&")[1:]:
            assert ";" in trozo[:6]


def test_partir_trunca_con_marca_y_cierra_etiquetas_antes_de_la_marca():
    md = "**" + " ".join(f"bloque_{i}" for i in range(150)) + "**"
    partes = partir_markdown_para_telegram(md, maximo=120, partes_maximas=3, marca_truncado="…[truncado]")
    assert len(partes) == 3
    for parte in partes:
        assert len(parte) <= 120
        _asegurar_html_balanceado(parte)
    assert partes[-1].endswith("</b>…[truncado]")


def test_html_a_texto_plano_quita_etiquetas_y_desescapa():
    html_txt = '<b>Hola</b> &amp; &lt;tag&gt; <a href="https://x.com">link</a><pre><code>x &gt; 0</code></pre>'
    assert html_a_texto_plano(html_txt) == "Hola & <tag> linkx > 0"
    assert html_a_texto_plano(None) == ""


# ----------------------------------------------- fallback HTTP 400 del notificador y buzon


class _RespuestaFalsa:
    def __init__(self, status_code):
        self.status_code = status_code

    def raise_for_status(self):
        if self.status_code >= 400:
            raise notificador_telegram.requests.exceptions.HTTPError(response=self)


def test_notificador_reintenta_una_vez_sin_parse_mode_en_http_400(monkeypatch, capsys):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "token-secreto-test")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "12345")
    llamadas = []
    codigos = [400, 200]

    def post_falso(url, json=None, **_kwargs):
        llamadas.append({"url": url, "json": dict(json or {})})
        return _RespuestaFalsa(codigos.pop(0))

    monkeypatch.setattr(notificador_telegram.requests, "post", post_falso)

    ok = notificador_telegram.enviar_mensaje_telegram("<b>Hola</b> &amp; adios")
    salida = capsys.readouterr().out

    assert ok is True
    assert len(llamadas) == 2
    assert llamadas[0]["json"]["parse_mode"] == "HTML"
    assert "parse_mode" not in llamadas[1]["json"]
    assert llamadas[1]["json"]["text"] == "Hola & adios"
    assert "400" in salida
    assert "token-secreto-test" not in salida
    assert "Hola" not in salida


def test_notificador_no_reintenta_en_http_500(monkeypatch, capsys):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "token-secreto-test")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "12345")
    llamadas = []

    def post_falso(url, json=None, **_kwargs):
        llamadas.append({"url": url, "json": dict(json or {})})
        return _RespuestaFalsa(500)

    monkeypatch.setattr(notificador_telegram.requests, "post", post_falso)

    ok = notificador_telegram.enviar_mensaje_telegram("<b>Hola</b>")
    salida = capsys.readouterr().out

    assert ok is False
    assert len(llamadas) == 1
    assert "500" in salida
    assert "token-secreto-test" not in salida


def test_buzon_enviar_real_hace_fallback_a_texto_plano_en_400_y_redacta(monkeypatch):
    token_falso = "987654:AAH-TOKEN-PRUEBA-000"
    monkeypatch.setenv(buzon_telegram.ENV_SIN_DOTENV, "1")
    monkeypatch.setenv(buzon_telegram.ENV_BOT, token_falso)
    monkeypatch.setenv(buzon_telegram.ENV_CHAT, "555000111")
    monkeypatch.setattr(buzon_telegram, "_DOTENV_CARGADO", None)

    llamadas = []
    codigos = [400, 200]

    def post_falso(url, json=None, **_kwargs):
        llamadas.append({"url": url, "json": dict(json or {})})
        return _RespuestaFalsa(codigos.pop(0))

    monkeypatch.setattr(notificador_telegram.requests, "post", post_falso)

    ok = buzon_telegram.enviar_completo(f"**Listo** con token={token_falso} & <ok>")

    assert ok is True
    assert len(llamadas) == 2
    assert llamadas[0]["json"]["parse_mode"] == "HTML"
    assert llamadas[0]["json"]["text"] == "<b>Listo</b> con token=*** &amp; &lt;ok&gt;"
    assert "parse_mode" not in llamadas[1]["json"]
    assert llamadas[1]["json"]["text"] == "Listo con token=*** & <ok>"
    assert token_falso not in llamadas[0]["json"]["text"]
    assert token_falso not in llamadas[1]["json"]["text"]


def test_buzon_enviar_formatea_y_recorta_con_etiquetas_balanceadas(monkeypatch):
    monkeypatch.setenv(buzon_telegram.ENV_SIN_DOTENV, "1")
    monkeypatch.setenv(buzon_telegram.ENV_BOT, "111:AAA")
    monkeypatch.setenv(buzon_telegram.ENV_CHAT, "222")
    monkeypatch.setattr(buzon_telegram, "_DOTENV_CARGADO", None)

    enviados = []
    ok = buzon_telegram.enviar(
        "**Encabezado largo** " + "**mucho texto repetido** " * 4,
        enviar_fn=lambda txt: enviados.append(txt) or True,
        maximo=45,
    )

    assert ok is True
    assert len(enviados) == 1
    assert len(enviados[0]) <= 45
    assert enviados[0].endswith(buzon_telegram.MARCA_TRUNCADO)
    _asegurar_html_balanceado(enviados[0])


@pytest.mark.parametrize("mensaje", ["respuesta corta", "recibido, en cola"])
def test_compatibilidad_mensajes_sin_markdown(mensaje):
    enviados = []
    assert buzon_telegram.enviar(mensaje, enviar_fn=lambda t: enviados.append(t) or True) is True
    assert buzon_telegram.enviar_completo(mensaje, enviar_fn=lambda t: enviados.append(t) or True) is True
    assert enviados == [mensaje, mensaje]
