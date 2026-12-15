"""Pruebas del circuito de Genealogia (StateGraph de LangGraph).

Hermeticas: los archivos de entrada viven en `tmp_path` (antes se escribian dentro del repo y
ensuciaban el arbol de trabajo) y cada prueba usa un `thread_id` unico por corrida (el
checkpointer es una base temporal de la sesion: ver `conftest.py` de la raiz).
"""

from unittest.mock import MagicMock, patch
from uuid import uuid4

from langgraph.types import Command

from src.systems.genealogia.grafo_genealogia import graph


@patch("src.core.guardrails_llm.requests.post")
def test_flujo_impreso(mock_post, tmp_path):
    mock_response = MagicMock()
    mock_response.json.return_value = {"choices": [{"message": {"content": "Texto mockeado"}}]}
    mock_post.return_value = mock_response

    thread_config = {"configurable": {"thread_id": f"test_impreso_{uuid4().hex}"}}
    # El archivo debe existir para la lectura real en admision
    entrada = tmp_path / "impreso_test.txt"
    entrada.write_text("dummy", encoding="utf-8")

    initial_state = {"input_file": str(entrada)}

    # Ejecutar
    for event in graph.stream(initial_state, thread_config):
        pass

    snapshot = graph.get_state(thread_config)
    assert snapshot.next == ("aprobacion",)

    result = graph.invoke(Command(resume=True), thread_config)
    assert result["aprobado"] is True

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

