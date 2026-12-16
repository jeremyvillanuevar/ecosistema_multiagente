# Test básico de RouterLLM y Guardrails
import pytest

from src.core.guardrails_llm import RouterLLM
from src.systems.genealogia.guardrails_genealogia import validar_ruta_escritura


def _sin_red(*_args, **_kwargs):
    pytest.fail("No debe llamar a requests.post")


def test_router_carga():
    router = RouterLLM()
    assert router is not None


def test_router_call_exige_model_sin_tier(monkeypatch):
    monkeypatch.setattr("src.core.guardrails_llm.requests.post", _sin_red)
    router = RouterLLM()
    mensajes = [{"role": "user", "content": "hola"}]

    with pytest.raises(TypeError):
        router.call(mensajes)

    with pytest.raises(TypeError):
        router.call(mensajes, tier="low")


@pytest.mark.parametrize(
    "modelo_invalido",
    [None, "", "   ", 123, "modelo/no-permitido"],
)
def test_router_call_fail_closed_modelo_invalido(monkeypatch, modelo_invalido):
    monkeypatch.setattr("src.core.guardrails_llm.requests.post", _sin_red)
    router = RouterLLM()
    mensajes = [{"role": "user", "content": "hola"}]

    with pytest.raises(ValueError):
        router.call(mensajes, model=modelo_invalido)


def test_validar_ruta_protegida():
    # Debería lanzar error por estar en zonas protegidas (config_guardrails.json)
    path = "Bitacora_y_Pendientes/Acorde/archivo.txt"
    with pytest.raises(PermissionError):
        validar_ruta_escritura(path)
