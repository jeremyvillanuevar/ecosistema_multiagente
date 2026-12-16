"""Pruebas de la capa 2: mensajes y parseo del juez (sin red, sin Cline)."""

import json

import pytest

from src.core.llaves_proposito import LlavePropositoError
from src.systems.evals.juez import (
    JuicioInvalido,
    construir_mensajes,
    juzgar,
    obtener_api_key,
    parsear_juicio,
)

# Clave de mentira armada por partes (no es un secreto ni dispara el detector del radar).
CLAVE_FALSA = "clave-" + "falsa-del-juez-0123456789"

CASO = {
    "id": "T01",
    "consulta": "pregunta de prueba",
    "rol_esperado": "programador",
    "criterios": ["c1", "c2", "c3"],
    "respuesta_referencia": "referencia conocida",
}
VALIDO = {"puntaje": 8, "cumple_criterios": [True, False, True], "justificacion": "ok"}


def test_parsear_json_valido():
    juicio = parsear_juicio(json.dumps(VALIDO), 3)
    assert juicio == {
        "puntaje": 8.0,
        "cumple_criterios": [True, False, True],
        "justificacion": "ok",
    }


def test_parsear_json_en_cerca_con_texto_alrededor():
    texto = "Aqui va el juicio:\n```json\n" + json.dumps(VALIDO) + "\n```\nfin."
    assert parsear_juicio(texto, 3)["puntaje"] == 8.0


def test_parsear_json_suelto_con_texto():
    texto = "Comentario previo " + json.dumps(VALIDO) + " comentario final"
    assert parsear_juicio(texto, 3)["cumple_criterios"] == [True, False, True]


def test_parsear_tolera_0_y_1_como_booleanos():
    datos = {"puntaje": 5, "cumple_criterios": [1, 0, 1], "justificacion": "x"}
    assert parsear_juicio(json.dumps(datos), 3)["cumple_criterios"] == [True, False, True]


def test_parsear_tolera_justificacion_ausente():
    datos = {"puntaje": 5, "cumple_criterios": [True, True, True]}
    assert parsear_juicio(json.dumps(datos), 3)["justificacion"] == ""


@pytest.mark.parametrize(
    "texto,n",
    [
        ("no hay json aqui", 3),
        ('{"puntaje": 8, "cumple_criterios": [true, false, true]', 3),
        ("{'puntaje': 8, 'cumple_criterios': [true, false, true]}", 3),
        (json.dumps({**VALIDO, "puntaje": 11}), 3),
        (json.dumps({**VALIDO, "puntaje": -1}), 3),
        (json.dumps({**VALIDO, "puntaje": "ocho"}), 3),
        (json.dumps({**VALIDO, "puntaje": True}), 3),
        (json.dumps({**VALIDO, "cumple_criterios": [True, False]}), 3),
        (json.dumps({**VALIDO, "cumple_criterios": [True, "si", True]}), 3),
        (json.dumps({**VALIDO, "cumple_criterios": "si"}), 3),
        (json.dumps({**VALIDO, "justificacion": 3}), 3),
        (json.dumps([1, 2, 3]), 3),
    ],
)
def test_parsear_rechaza_juicios_invalidos(texto, n):
    with pytest.raises(JuicioInvalido):
        parsear_juicio(texto, n)


def test_construir_mensajes_numerados_con_referencia_y_recorte():
    mensajes = construir_mensajes(CASO, "x" * 10000, max_caracteres=6000)
    assert mensajes[0]["role"] == "system"
    assert mensajes[1]["role"] == "user"
    user = mensajes[1]["content"]
    assert "1. c1" in user and "3. c3" in user
    assert "Referencia conocida" in user
    assert "respuesta recortada" in user
    assert len(user) < 7000


def _chat_ok(mensajes, *, api_key, max_tokens, modelo=None, timeout=60, extra=None):
    assert api_key == "clave-falsa"
    assert modelo == "anthropic/claude-haiku-5.5"
    assert max_tokens == 400
    assert extra == {"reasoning": {"enabled": False}}
    assert mensajes[0]["role"] == "system"
    return json.dumps(VALIDO), {"prompt_tokens": 10}, 0.002


def test_juzgar_ok_una_llamada_y_costo():
    resultado = juzgar(
        CASO,
        "respuesta",
        chat=_chat_ok,
        api_key="clave-falsa",
        modelo="anthropic/claude-haiku-5.5",
    )
    assert resultado["estado"] == "ok"
    assert resultado["puntaje"] == 8.0
    assert resultado["cumple_criterios"] == [True, False, True]
    assert resultado["costo_usd"] == pytest.approx(0.002)


def test_juzgar_texto_no_json_es_error_juez_con_crudo_y_costo():
    resultado = juzgar(
        CASO,
        "respuesta",
        chat=lambda *a, **k: ("no se que decir", {}, 0.001),
        api_key="k",
        modelo="m",
    )
    assert resultado["estado"] == "error_juez"
    assert resultado["puntaje"] is None
    assert resultado["costo_usd"] == pytest.approx(0.001)
    assert resultado["crudo"] == "no se que decir"


def test_juzgar_error_de_api_es_error_juez():
    def chat_roto(*args, **kwargs):
        raise RuntimeError("OpenRouter 500: caido")

    resultado = juzgar(CASO, "respuesta", chat=chat_roto, api_key="k", modelo="m")
    assert resultado["estado"] == "error_juez"
    assert resultado["puntaje"] is None
    assert "OpenRouter 500" in resultado["error"]


def test_juzgar_recorta_crudo_a_300_caracteres():
    resultado = juzgar(
        CASO,
        "respuesta",
        chat=lambda *a, **k: ("y" * 5000, {}, 0.0),
        api_key="k",
        modelo="m",
    )
    assert resultado["estado"] == "error_juez"
    assert len(resultado["crudo"]) == 300


# --- Llave del juez: archivo del proposito pruebas-juez (S2.31) ---


def _archivo_de_llaves(tmp_path, monkeypatch, contenido=None):
    """`%USERPROFILE%` falso con el archivo de llaves del proposito de pruebas."""
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    carpeta = tmp_path / ".cline-keys"
    carpeta.mkdir()
    archivo = carpeta / "pruebas-juez.env"
    archivo.write_text(
        f"OPENROUTER_API_KEY={CLAVE_FALSA}\n" if contenido is None else contenido,
        encoding="utf-8",
    )
    return archivo


def test_obtener_api_key_lee_el_archivo_de_pruebas_juez(tmp_path, monkeypatch):
    _archivo_de_llaves(tmp_path, monkeypatch)
    assert obtener_api_key() == CLAVE_FALSA


def test_obtener_api_key_ignora_la_del_entorno_y_el_dotenv(tmp_path, monkeypatch):
    _archivo_de_llaves(tmp_path, monkeypatch)
    monkeypatch.setenv("OPENROUTER_API_KEY", "otra-" + "llave-falsa-0123456789")
    assert obtener_api_key() == CLAVE_FALSA


def test_obtener_api_key_falla_si_no_hay_archivo(tmp_path, monkeypatch):
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("OPENROUTER_API_KEY", "otra-" + "llave-falsa-0123456789")
    with pytest.raises(LlavePropositoError) as excinfo:
        obtener_api_key()
    mensaje = str(excinfo.value)
    assert "pruebas-juez" in mensaje
    assert "pruebas-juez.env" in mensaje
    assert CLAVE_FALSA not in mensaje


def test_obtener_api_key_falla_si_el_archivo_esta_vacio(tmp_path, monkeypatch):
    _archivo_de_llaves(tmp_path, monkeypatch, contenido="")
    with pytest.raises(LlavePropositoError):
        obtener_api_key()

