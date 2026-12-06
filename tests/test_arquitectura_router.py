# Test básico de RouterLLM y Guardrails
import pytest

from src.core.guardrails_llm import CONFIG_MODELOS, RouterLLM
from src.systems.genealogia.guardrails_genealogia import validar_ruta_escritura


def test_router_carga():
    router = RouterLLM()
    assert router is not None
    # Verificamos que se cargan tiers en la config global
    assert "low" in CONFIG_MODELOS 

def test_validar_ruta_protegida():
    # Debería lanzar error por estar en zonas protegidas (config_guardrails.json)
    path = "Bitacora_y_Pendientes/Acorde/archivo.txt"
    with pytest.raises(PermissionError):
        validar_ruta_escritura(path)
