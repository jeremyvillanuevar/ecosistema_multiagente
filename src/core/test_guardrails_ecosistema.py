import pytest

from src.core.guardrails_llm import llamar_bionic_seguro, llamar_llm_seguro


def test_modelo_no_permitido():
    with pytest.raises(ValueError, match="Modelo no permitido"):
        llamar_llm_seguro([], model="google/gemini-2.5-flash")

def test_timeout_bajo():
    # Aseguramos que pasamos un modelo válido para que el chequeo de timeout ocurra
    with pytest.raises(ValueError, match="Timeout muy bajo"):
        llamar_llm_seguro([], model="openai/gpt-4o-mini", timeout=1)


def test_h15_el_alias_deprecado_sigue_siendo_el_guardrail():
    # H-15: `llamar_bionic_seguro` es solo un alias del nombre nuevo; no es otra funcion
    # ni se salta la allowlist (un consumidor externo viejo sigue fail-closed).
    assert llamar_bionic_seguro is llamar_llm_seguro
    with pytest.raises(ValueError, match="Modelo no permitido"):
        llamar_bionic_seguro([], model="google/gemini-2.5-flash")

def test_auditoria_estatica_radar():
    path = "src/systems/radar/etapa1_curador.py"
    with open(path, "r", encoding="utf-8") as f:
        content = f.read()
    assert "google/" not in content
    assert "gemini" not in content
    # S2.12: la etapa 1 ya no habla con Bionic; usa el cliente de OpenRouter.
    assert "qwen2.5-coder-7b-instruct" not in content
    assert "llamar_llm_seguro" not in content
    assert "cliente_openrouter" in content

def test_auditoria_estatica_genealogia():
    path = "src/systems/genealogia/grafo_genealogia.py"
    with open(path, "r", encoding="utf-8") as f:
        content = f.read()
    assert "llamar_llm_seguro" in content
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
    resp = llamar_llm_seguro([{"role": "user", "content": "x"}], model="openai/gpt-4o-mini")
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
    resp = llamar_llm_seguro([{"role": "user", "content": "x"}], model="deepseek-flash")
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
        llamar_llm_seguro([{"role": "user", "content": "x"}], model="deepseek-flash")


# --- S2.15 (H-4/A3): la allowlist se aplica DENTRO de los clientes ---

from src.systems.radar import cliente_openrouter


def test_auditoria_estatica_los_clientes_exigen_la_allowlist():
    for ruta in ("src/systems/radar/cliente_openrouter.py", "src/core/ejecutor_bionic.py"):
        with open(ruta, "r", encoding="utf-8") as f:
            assert "exigir_modelo_permitido" in f.read(), ruta


def _sin_red(*a, **k):
    pytest.fail("no debe llamar a requests.post")


def test_cliente_openrouter_rechaza_modelo_fuera_de_la_allowlist(monkeypatch):
    monkeypatch.setattr(cliente_openrouter.requests, "post", _sin_red)
    with pytest.raises(ValueError, match="Modelo no permitido"):
        cliente_openrouter.chat([], api_key="k-test", max_tokens=10, modelo="modelo/arbitrario")


def test_cliente_openrouter_rechaza_el_modelo_arbitrario_del_entorno(monkeypatch):
    monkeypatch.setenv("OPENROUTER_ANALYST_MODEL", "modelo/arbitrario")
    monkeypatch.setattr(cliente_openrouter.requests, "post", _sin_red)
    with pytest.raises(ValueError, match="Modelo no permitido"):
        cliente_openrouter.chat([], api_key="k-test", max_tokens=10)


def test_cliente_openrouter_acepta_el_preset_y_llama_a_la_red(monkeypatch):
    capturado = {}

    class _Respuesta:
        status_code = 200

        def json(self):
            return {"choices": [{"message": {"content": "ok"}}], "usage": {}}

    def post(url, **kwargs):
        capturado["json"] = kwargs["json"]
        return _Respuesta()

    monkeypatch.setattr(cliente_openrouter.requests, "post", post)
    texto, _usage, _costo = cliente_openrouter.chat(
        [], api_key="k-test", max_tokens=10, modelo="@preset/ejecutor-cohere-fp8"
    )
    assert texto == "ok"
    assert capturado["json"]["model"] == "@preset/ejecutor-cohere-fp8"
