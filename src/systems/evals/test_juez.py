"""Pruebas de la capa 2: mensajes y parseo del juez (sin red, sin Cline)."""

import json
import subprocess
from pathlib import Path

import pytest

from src.core.llaves_proposito import LlavePropositoError
from src.systems.evals.juez import (
    JuicioInvalido,
    construir_mensajes,
    juzgar,
    juzgar_agy,
    juzgar_seleccionable,
    obtener_api_key,
    parsear_juicio,
    seleccionar_muestra_calibracion,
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


# --- Juez agy seleccionable, fallback a Haiku y calibracion (S2.33) ---


def test_juzgar_agy_salida_valida_y_envelope(tmp_path):
    registro = {}

    def fake_run(cmd, **kwargs):
        registro["cmd"] = cmd
        registro["cwd"] = Path(kwargs["cwd"])
        return subprocess.CompletedProcess(
            cmd,
            0,
            stdout=json.dumps({"result": json.dumps(VALIDO)}),
            stderr="",
        )

    res = juzgar_agy(CASO, "respuesta", modelo="gemini-4-neon-high", ejecutar=fake_run, agy_bin="agy")
    assert res["estado"] == "ok"
    assert res["puntaje"] == 8.0
    assert res["cumple_criterios"] == [True, False, True]
    assert "--mode" in registro["cmd"] and registro["cmd"][registro["cmd"].index("--mode") + 1] == "plan"
    assert "--sandbox" in registro["cmd"]
    assert registro["cmd"][registro["cmd"].index("--print-timeout") + 1] == "5m"
    assert registro["cmd"][registro["cmd"].index("--output-format") + 1] == "json"
    schema = json.loads(registro["cmd"][registro["cmd"].index("--json-schema") + 1])
    assert set(schema["required"]) == {"puntaje", "cumple_criterios", "justificacion"}


def test_juzgar_seleccionable_fallback_a_haiku_si_agy_falla():
    cfg = {
        "juez": "agy",
        "modelo_juez_agy": "gemini-4-neon-high",
        "modelo_juez": "anthropic/claude-haiku-5.5",
        "max_tokens_juez": 400,
        "max_caracteres_respuesta": 6000,
    }

    def agy_invalido(*args, **kwargs):
        return {
            "estado": "error_juez",
            "puntaje": None,
            "cumple_criterios": [],
            "justificacion": "",
            "costo_usd": 0.0,
            "error": "sin JSON reconocible",
            "crudo": "basura",
        }

    def haiku_ok(caso, respuesta, *, api_key, modelo, max_tokens, max_caracteres):
        assert api_key == CLAVE_FALSA
        assert modelo == "anthropic/claude-haiku-5.5"
        return {
            "estado": "ok",
            "puntaje": 7.5,
            "cumple_criterios": [True, True, False],
            "justificacion": "fallback haiku",
            "costo_usd": 0.0012,
            "error": None,
            "crudo": None,
        }

    clave, res = juzgar_seleccionable(
        CASO,
        "respuesta",
        cfg,
        juzgar_agy_fn=agy_invalido,
        juzgar_openrouter_fn=haiku_ok,
        obtener_key_fn=lambda: CLAVE_FALSA,
    )
    assert clave == CLAVE_FALSA
    assert res["estado"] == "ok"
    assert res["puntaje"] == 7.5
    assert res["juez_usado"] == "openrouter"
    assert res["modelo_juez_usado"] == "anthropic/claude-haiku-5.5"
    assert res["fallback_juez"] is True
    assert "sin JSON" in res["motivo_fallback_juez"]


def test_juzgar_seleccionable_calibracion_registra_ambas_notas_y_diferencia():
    cfg = {
        "juez": "agy",
        "modelo_juez_agy": "gemini-4-neon-high",
        "modelo_juez": "anthropic/claude-haiku-5.5",
        "max_tokens_juez": 400,
        "max_caracteres_respuesta": 6000,
    }

    def agy_ok(*args, **kwargs):
        return {
            "estado": "ok",
            "puntaje": 9.0,
            "cumple_criterios": [True, True, True],
            "justificacion": "agy ok",
            "costo_usd": 0.0,
            "error": None,
            "crudo": None,
        }

    def haiku_ok(caso, respuesta, *, api_key, modelo, max_tokens, max_caracteres):
        return {
            "estado": "ok",
            "puntaje": 7.5,
            "cumple_criterios": [True, True, False],
            "justificacion": "haiku ok",
            "costo_usd": 0.001,
            "error": None,
            "crudo": None,
        }

    _clave, res = juzgar_seleccionable(
        CASO,
        "respuesta",
        cfg,
        calibrar=True,
        juzgar_agy_fn=agy_ok,
        juzgar_openrouter_fn=haiku_ok,
        obtener_key_fn=lambda: CLAVE_FALSA,
    )
    assert res["estado"] == "ok"
    assert res["juez_usado"] == "agy"
    assert res["puntaje"] == 9.0
    assert res["calibracion"]["puntaje_openrouter"] == 7.5
    assert res["calibracion"]["diferencia"] == pytest.approx(1.5)
    assert res["costo_usd"] == pytest.approx(0.001)


def test_seleccionar_muestra_calibracion_determinista():
    ids = [f"T{i:02d}" for i in range(1, 11)]
    m1 = seleccionar_muestra_calibracion(ids, 0.1)
    m2 = seleccionar_muestra_calibracion(ids, 0.1)
    assert m1 == m2
    assert len(m1) == 1
    assert seleccionar_muestra_calibracion(["T01"], 0.1) == {"T01"}
    assert seleccionar_muestra_calibracion(ids, 0.0) == set()

