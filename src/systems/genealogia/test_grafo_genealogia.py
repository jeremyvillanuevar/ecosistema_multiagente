from unittest.mock import MagicMock, patch
from datetime import date

from langgraph.types import Command
from src.systems.genealogia.grafo_genealogia import graph
from src.systems.genealogia.ontologia import CategoriaFuente, Certeza

@patch("src.systems.genealogia.grafo_genealogia.requests.post")
def test_flujo_impreso(mock_post):
    mock_response = MagicMock()
    mock_response.json.return_value = {"choices": [{"message": {"content": "Texto mockeado"}}]}
    mock_post.return_value = mock_response

    thread_config = {"configurable": {"thread_id": "test_impreso_1"}}
    # El archivo debe existir para la lectura real en admision
    with open("src/systems/genealogia/impreso_test.txt", "w") as f: f.write("dummy")
    
    initial_state = {"input_file": "src/systems/genealogia/impreso_test.txt"}
    
    # Ejecutar
    for event in graph.stream(initial_state, thread_config):
        pass
    
    snapshot = graph.get_state(thread_config)
    assert snapshot.next == ("aprobacion",)
    
    result = graph.invoke(Command(resume=True), thread_config)
    assert result["aprobado"] is True

def test_flujo_manuscrito_interrupcion():
    thread_config = {"configurable": {"thread_id": "test_manuscrito_1"}}
    with open("src/systems/genealogia/manuscrito_test.txt", "w") as f: f.write("dummy")
    
    initial_state = {"input_file": "src/systems/genealogia/manuscrito_test.txt"}
    
    # Detención
    _ = list(graph.stream(initial_state, thread_config))
        
    snapshot = graph.get_state(thread_config)
    assert snapshot.next == ("transcripcion",)
    
    # Reanudar con comando
    graph.invoke(Command(resume="Transcripción manual"), thread_config)
    
    snapshot = graph.get_state(thread_config)
    assert snapshot.next == ("aprobacion",)
