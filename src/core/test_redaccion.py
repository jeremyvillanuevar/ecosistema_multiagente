"""Candado de la redaccion unica de secretos (B9: redaccion debil del canal de respuesta).

Que vigila este archivo, siempre con valores FALSOS y sin depender del `.env` real:

1. Los huecos medidos de `qa_verificador.redactar_linea` (punto unico por el que salen el monitor,
   `mcp_despacho`, el buzon de Telegram y las bitacoras): `sk-or-v1-...`, `ghp_...`,
   `Authorization: Bearer ...`, `bot<id>:<token>` de Telegram y valores entrecomillados con
   espacios.
2. Las garantias de `redaccion.redactar_texto`: no colapsa saltos de linea ni espacios, no trunca
   salvo `max_len`, es idempotente y tolera `None` y valores que no son `str`.
3. Que tapa los VALORES literales de secretos del entorno (nombre tipo `FAKE_API_KEY`) sin tapar
   valores de variables no secretas (rutas, flags).

Ninguna prueba imprime secretos: solo se comparan subcadenas.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from src.core import qa_verificador, redaccion

#: Secretos FALSOS con la forma de cada proveedor: jamas son credenciales reales.
_SECRETOS_FALSOS = (
    ("sk-or-v1-abcdef1234567890", "clave sk-or-v1-abcdef1234567890 fin", "abcdef1234567890"),
    ("ghp_abcdefghij1234567890", "token ghp_abcdefghij1234567890", "abcdefghij1234567890"),
    ("github_pat_abcdefghij1234567890", "usa github_pat_abcdefghij1234567890", "abcdefghij1234567890"),
    ("sk-ant-abcdefgh12345678", "anthropic sk-ant-abcdefgh12345678", "abcdefgh12345678"),
    ("sk-proj-abcdefgh12345678", "openai sk-proj-abcdefgh12345678", "abcdefgh12345678"),
    ("xai-abcdefgh12345678", "grok xai-abcdefgh12345678", "abcdefgh12345678"),
    ("AKIAFAKE123456789012", "aws AKIAFAKE123456789012", "FAKE123456789012"),
    ("bot123456789:AAHfakefakefakefake", "bot123456789:AAHfakefakefakefake", "AAHfakefakefakefake"),
    ("Bearer abcdefgh12345678", "Authorization: Bearer abcdefgh12345678", "abcdefgh12345678"),
)


@pytest.fixture(autouse=True)
def _sin_dotenv_real(tmp_path, monkeypatch):
    """Aisla la redaccion del `.env` del repo y de la cache de valores secretos."""
    monkeypatch.setattr(redaccion, "_RAIZ_REPO", tmp_path)
    redaccion.limpiar_cache()
    yield
    redaccion.limpiar_cache()


# --- 1. los huecos medidos (canal de respuesta) ------------------------------------------


@pytest.mark.parametrize(("secreto", "texto", "cuerpo"), _SECRETOS_FALSOS)
def test_redactar_linea_tapa_el_secreto_y_deja_el_resto(secreto, texto, cuerpo):
    """Cada forma de credencial queda tapada y el texto de alrededor sobrevive."""
    limpio = qa_verificador.redactar_linea(texto)
    assert secreto not in limpio
    assert cuerpo not in limpio
    assert redaccion.MARCA in limpio


def test_redactar_linea_tapa_la_clave_sk_or_v1_del_hallazgo():
    """El hueco exacto medido: `redactar_linea` dejaba pasar una clave `sk-or-v1`."""
    limpio = qa_verificador.redactar_linea("clave sk-or-v1-abcdef1234567890 fin")
    assert "abcdef1234567890" not in limpio
    assert limpio.startswith("clave ")
    assert limpio.endswith(" fin")


def test_redactar_linea_tapa_el_token_de_telegram_completo():
    """Antes solo se tapaba la parte numerica anterior a `:`; el token real quedaba a la vista."""
    limpio = qa_verificador.redactar_linea("TELEGRAM_BOT_TOKEN=123456789:AAHfakefakefake")
    assert "AAHfakefakefake" not in limpio
    assert limpio == "TELEGRAM_BOT_TOKEN=***"


def test_redactar_texto_tapa_el_valor_entrecomillado_con_espacios():
    """`password = "a b"` pasaba entero: el valor entrecomillado con espacios se tapa."""
    limpio = redaccion.redactar_texto('password = "a b c"')
    assert "a b c" not in limpio
    assert limpio == 'password = "***"'


def test_redactar_texto_tapa_cabeceras_de_api():
    """Cabeceras tipo `x-api-key` y `Authorization: Bearer` no sobreviven."""
    assert "abc123def" not in redaccion.redactar_texto("x-api-key: abc123def")
    assert "abc123def" not in redaccion.redactar_texto("Authorization: Bearer abc123def")
    assert "abc123def" not in redaccion.redactar_texto("X-Api-Key: abc123def")


# --- 2. garantias de formato ------------------------------------------------------------


@pytest.mark.parametrize(
    "texto",
    [
        "los padres de Jeremy son A y B",
        "el author: Jeremy escribio",
        "monkeypatch = 5",
        "keywords = [1,2]",
        "hockey = 3",
        "informe_final_de_la_tarea_b9_shareddb_completo",
        "docs/bitacora_cline/55_hueco_fronteras_escritura_agy.md",
        "pytest -q y ruff check .",
        "",
    ],
)
def test_texto_inocuo_no_cambia(texto):
    """Sin secretos no se toca ni una letra: ni prosa, ni nombres largos, ni rutas."""
    assert redaccion.redactar_texto(texto) == texto


def test_multilinea_conserva_saltos_de_linea_y_espacios():
    """Una respuesta multilinea mantiene su formato; solo se tapa el secreto."""
    texto = "primera linea\n  segunda con  dos espacios\n\nTOKEN=abcdef1234567890\nfin"
    limpio = redaccion.redactar_texto(texto)
    assert limpio.count("\n") == texto.count("\n")
    assert "  segunda con  dos espacios" in limpio
    assert "abcdef1234567890" not in limpio


def test_redactar_es_idempotente():
    """Redactar dos veces da lo mismo que redactar una (nada se re-redacta ni se degrada)."""
    corpus = [texto for _secreto, texto, _cuerpo in _SECRETOS_FALSOS] + [
        'password = "a b c"',
        "Authorization: Bearer abc123def456",
        "primera\nTOKEN=abcdef1234567890\nfin",
        "texto sin secretos",
    ]
    for texto in corpus:
        una = redaccion.redactar_texto(texto)
        assert redaccion.redactar_texto(una) == una, texto


def test_no_trunca_salvo_que_se_pida_max_len():
    """Sin `max_len` no hay recorte; con `max_len` se acota y se marca el recorte."""
    largo = "x" * 500
    assert redaccion.redactar_texto(largo) == largo
    recortado = redaccion.redactar_texto(largo, max_len=20)
    assert len(recortado) == 20
    assert recortado.endswith("...")


def test_tolera_none_y_valores_que_no_son_str():
    """`None` devuelve cadena vacia y cualquier otro objeto se convierte sin romper."""
    assert redaccion.redactar_texto(None) == ""
    assert redaccion.redactar_texto(12345) == "12345"


def test_redaccion_solo_usa_biblioteca_estandar():
    """El modulo no puede importar `requests`: `procedencia_reporte` evita justo eso."""
    fuente = Path(redaccion.__file__).read_text(encoding="utf-8")
    assert "import requests" not in fuente


def test_redactar_linea_delega_en_redactar_texto():
    """`qa_verificador.redactar_linea` conserva su firma pero usa la redaccion unica."""
    texto = "clave sk-or-v1-abcdef1234567890\nsegunda linea"
    assert qa_verificador.redactar_linea(texto) == redaccion.redactar_texto(texto)


# --- 3. valores literales de secretos del entorno ---------------------------------------


def test_valor_literal_de_un_secreto_del_entorno_se_redacta(monkeypatch):
    """Un secreto sin forma reconocible se tapa porque su NOMBRE indica que lo es."""
    monkeypatch.setenv("FAKE_API_KEY", "zumo-de-limon-42")
    redaccion.limpiar_cache()
    limpio = redaccion.redactar_texto("el valor es zumo-de-limon-42 y nada mas")
    assert "zumo-de-limon-42" not in limpio
    assert limpio == "el valor es *** y nada mas"


def test_valor_de_variable_no_secreta_no_se_redacta(monkeypatch):
    """Rutas y flags de variables sin marca de secreto quedan intactas."""
    monkeypatch.setenv("FAKE_RUTA_DATOS", "datos/internos/arbol")
    redaccion.limpiar_cache()
    texto = "la ruta es datos/internos/arbol del repo"
    assert redaccion.redactar_texto(texto) == texto


def test_valor_corto_de_variable_secreta_no_se_redacta(monkeypatch):
    """Un valor de menos de 8 caracteres no se considera secreto (evita tapar `1`, `si`...)."""
    monkeypatch.setenv("FAKE_API_KEY", "1")
    redaccion.limpiar_cache()
    assert redaccion.redactar_texto("quedan 1 pendiente") == "quedan 1 pendiente"


def test_dotenv_ausente_es_fail_soft(tmp_path, monkeypatch):
    """Sin `.env` legible la redaccion sigue funcionando con los patrones."""
    monkeypatch.setattr(redaccion, "_RAIZ_REPO", tmp_path / "sin_dotenv")
    redaccion.limpiar_cache()
    assert redaccion._leer_dotenv() == {}
    assert "abcdef1234567890" not in redaccion.redactar_texto("TOKEN=abcdef1234567890")
