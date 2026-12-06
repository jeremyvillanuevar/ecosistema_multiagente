import pytest

from src.core.guardrails_llm import llamar_bionic_seguro


def test_modelo_no_permitido():
    with pytest.raises(ValueError, match="Modelo no permitido"):
        llamar_bionic_seguro([], model="google/gemini-2.5-flash")

def test_timeout_bajo():
    # Aseguramos que pasamos un modelo válido para que el chequeo de timeout ocurra
    with pytest.raises(ValueError, match="Timeout muy bajo"):
        llamar_bionic_seguro([], model="openai/gpt-4o-mini", timeout=1)

def test_auditoria_estatica_radar():
    path = "src/systems/radar/etapa1_curador_bionic.py"
    with open(path, "r", encoding="utf-8") as f:
        content = f.read()
    assert "google/" not in content
    assert "gemini" not in content

def test_auditoria_estatica_genealogia():
    path = "src/systems/genealogia/grafo_genealogia.py"
    with open(path, "r", encoding="utf-8") as f:
        content = f.read()
    assert "llamar_bionic_seguro" in content
    assert "requests.post" not in content # Asegurar que no se use directamente
