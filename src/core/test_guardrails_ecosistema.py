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
    # S2.12: la etapa 1 ya no habla con Bionic; usa el cliente de OpenRouter.
    assert "qwen2.5-coder-7b-instruct" not in content
    assert "llamar_bionic_seguro" not in content
    assert "cliente_openrouter" in content

def test_auditoria_estatica_genealogia():
    path = "src/systems/genealogia/grafo_genealogia.py"
    with open(path, "r", encoding="utf-8") as f:
        content = f.read()
    assert "llamar_bionic_seguro" in content
    assert "requests.post" not in content # Asegurar que no se use directamente


class _RespuestaFalsa:
    def __init__(self, modelo):
        self.headers = {}
        self._modelo = modelo

    def raise_for_status(self):
        return None

    def json(self):
        datos = {"choices": [{"message": {"content": "ok"}}]}
        if self._modelo is not None:
            datos["model"] = self._modelo
        return datos


@pytest.mark.parametrize(
    "devuelto, real_esperado, coincide",
    [
        ("openai/gpt-4o-mini", "openai/gpt-4o-mini", True),
        ("anthropic/claude-haiku-5.5", "anthropic/claude-haiku-5.5", False),
        (None, "openai/gpt-4o-mini", True),  # el proveedor no informa modelo: se conserva el solicitado
    ],
)
def test_h4_guardrail_devuelve_el_modelo_real_del_proveedor(monkeypatch, devuelto, real_esperado, coincide):
    monkeypatch.setenv("OPENROUTER_API_KEY", "k-test")
    monkeypatch.setattr(
        "src.core.guardrails_llm.requests.post", lambda *a, **k: _RespuestaFalsa(devuelto)
    )
    resp = llamar_bionic_seguro([{"role": "user", "content": "x"}], model="openai/gpt-4o-mini")
    assert resp["modelo"] == real_esperado
    assert resp["modelo_solicitado"] == "openai/gpt-4o-mini"
    assert resp["modelo_coincide"] is coincide


def test_guardrail_deepseek_directo_envia_clave_y_desactiva_thinking(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "k-test")
    visto = {}

    def post(url, headers=None, json=None, timeout=None):
        visto.update(url=url, headers=headers, payload=json)
        return _RespuestaFalsa("deepseek-flash")

    monkeypatch.setattr("src.core.guardrails_llm.requests.post", post)
    resp = llamar_bionic_seguro([{"role": "user", "content": "x"}], model="deepseek-flash")
    assert visto["url"] == "https://api.deepseek.com/chat/completions"
    assert visto["headers"]["Authorization"] == "Bearer k-test"
    assert visto["payload"]["thinking"] == {"type": "disabled"}
    assert (resp["provider"], resp["modelo"], resp["modelo_coincide"]) == ("deepseek", "deepseek-flash", True)


def test_guardrail_deepseek_directo_sin_clave_falla_antes_de_la_red(monkeypatch):
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    monkeypatch.setattr(
        "src.core.guardrails_llm.requests.post", lambda *a, **k: pytest.fail("no debe llamar a la red")
    )
    with pytest.raises(ValueError, match="DEEPSEEK_API_KEY"):
        llamar_bionic_seguro([{"role": "user", "content": "x"}], model="deepseek-flash")
