"""Pruebas del circuito de Genealogia (StateGraph de LangGraph).

Hermeticas: los archivos de entrada viven en `tmp_path` (antes se escribian dentro del repo y
ensuciaban el arbol de trabajo) y cada prueba usa un `thread_id` unico por corrida (el
checkpointer es una base temporal de la sesion: ver `conftest.py` de la raiz).
"""

import json
import logging
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from langgraph.types import Command

from src.core import guardrails_llm
from src.systems.genealogia import grafo_genealogia
from src.systems.genealogia.grafo_genealogia import State, graph, transcripcion
from src.systems.genealogia.ontologia import CategoriaFuente


class _ProcAgyFalso:
    def __init__(self, returncode=0, stdout="", stderr=""):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


def test_state_usa_llm_request_id_sin_bionic():
    assert "llm_request_id" in State.__annotations__
    assert "bionic_request_id" not in State.__annotations__


def test_flujo_impreso_usa_agy_primero(monkeypatch, tmp_path):
    """El nodo transcripcion llama a agy solo-lectura primero y no toca OpenRouter si agy responde."""
    salida_agy = json.dumps(
        {
            "status": "SUCCESS",
            "response": "Texto mockeado desde agy",
            "model": guardrails_llm.AGY_MODELO_DEFECTO,
            "session_id": "agy-req-123",
        }
    )
    monkeypatch.setattr(guardrails_llm, "_encontrar_binario_agy", lambda: "agy-fake.exe")
    monkeypatch.setattr(
        guardrails_llm.subprocess,
        "run",
        lambda *a, **k: _ProcAgyFalso(returncode=0, stdout=salida_agy),
    )
    monkeypatch.setattr(
        guardrails_llm.requests,
        "post",
        lambda *a, **k: pytest.fail("no debe llamar a OpenRouter cuando agy responde"),
    )

    thread_config = {"configurable": {"thread_id": f"test_impreso_{uuid4().hex}"}}
    entrada = tmp_path / "impreso_test.txt"
    entrada.write_text("dummy", encoding="utf-8")

    initial_state = {"input_file": str(entrada)}
    for _event in graph.stream(initial_state, thread_config):
        pass

    snapshot = graph.get_state(thread_config)
    assert snapshot.next == ("aprobacion",)
    assert snapshot.values["raw_text"] == "Texto mockeado desde agy"
    assert snapshot.values["llm_request_id"] == "agy-req-123"

    result = graph.invoke(Command(resume=True), thread_config)
    assert result["aprobado"] is True


def test_transcripcion_cae_a_openrouter_si_agy_falla(monkeypatch, tmp_path):
    """Si agy no esta disponible, transcripcion usa OpenRouter como respaldo normal."""
    monkeypatch.setenv("OPENROUTER_API_KEY", "k-test")
    monkeypatch.setattr(guardrails_llm, "_encontrar_binario_agy", lambda: None)

    mock_response = MagicMock()
    mock_response.headers = {"x-request-id": "or-req-777"}
    mock_response.json.return_value = {
        "model": guardrails_llm.OPENROUTER_RESPALDO_DEFECTO,
        "choices": [{"message": {"content": "Texto respaldo OpenRouter"}}],
    }
    monkeypatch.setattr(guardrails_llm.requests, "post", lambda *a, **k: mock_response)

    entrada = tmp_path / "impreso_respaldo.txt"
    entrada.write_text("contenido local", encoding="utf-8")

    salida = transcripcion(
        {
            "input_file": str(entrada),
            "categoria": CategoriaFuente.IMPRESO,
        }
    )
    assert salida["raw_text"] == "Texto respaldo OpenRouter"
    assert salida["llm_request_id"] == "or-req-777"
    assert "bionic_request_id" not in salida


def test_transcripcion_privacidad_envia_solo_minimo_y_no_loguea_datos_familiares(
    monkeypatch, tmp_path, caplog
):
    """Envia solo el nombre base del archivo (sin rutas locales ni contenido) y no loguea datos."""
    carpeta_privada = tmp_path / "carpeta_personal_secreta"
    carpeta_privada.mkdir()
    entrada = carpeta_privada / "impreso_acta_01.txt"
    dato_familiar = "FAMILIA_PRIVADA_SECRETA_123"
    entrada.write_text(dato_familiar, encoding="utf-8")

    mensajes_enviados = []

    def falso_agy_primero(messages, **kwargs):
        mensajes_enviados.append((messages, kwargs))
        return {
            "content": "TRANSCRIPCION_PRIVADA_456",
            "provider": "agy",
            "request_id": "req-priv-1",
            "fallback_usado": False,
        }

    monkeypatch.setattr(grafo_genealogia, "llamar_llm_agy_primero", falso_agy_primero)

    with caplog.at_level(logging.DEBUG):
        salida = transcripcion(
            {
                "input_file": str(entrada),
                "categoria": CategoriaFuente.IMPRESO,
                "raw_text": dato_familiar,
            }
        )

    assert len(mensajes_enviados) == 1
    msgs, kwargs = mensajes_enviados[0]
    assert kwargs["permitir_respaldo_openrouter"] is True
    prompt_enviado = " ".join(m["content"] for m in msgs)
    assert "impreso_acta_01.txt" in prompt_enviado
    assert "carpeta_personal_secreta" not in prompt_enviado
    assert dato_familiar not in prompt_enviado

    assert salida == {"raw_text": "TRANSCRIPCION_PRIVADA_456", "llm_request_id": "req-priv-1"}
    assert dato_familiar not in caplog.text
    assert "carpeta_personal_secreta" not in caplog.text
    assert "TRANSCRIPCION_PRIVADA_456" not in caplog.text


def test_flujo_manuscrito_interrupcion(tmp_path):
    thread_config = {"configurable": {"thread_id": f"test_manuscrito_{uuid4().hex}"}}
    entrada = tmp_path / "manuscrito_test.txt"
    entrada.write_text("dummy", encoding="utf-8")

    initial_state = {"input_file": str(entrada)}

    # Detención
    _ = list(graph.stream(initial_state, thread_config))

    snapshot = graph.get_state(thread_config)
    assert snapshot.next == ("transcripcion",)

    # Reanudar con comando
    graph.invoke(Command(resume="Transcripción manual"), thread_config)

    snapshot = graph.get_state(thread_config)
    assert snapshot.next == ("aprobacion",)

