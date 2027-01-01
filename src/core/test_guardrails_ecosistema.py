import json
import logging
import subprocess

import pytest

from src.core import guardrails_llm
from src.core.guardrails_llm import (
    AGY_MODELO_DEFECTO,
    OPENROUTER_RESPALDO_DEFECTO,
    RouterLLM,
    llamar_llm_agy_primero,
    llamar_llm_seguro,
)
from src.systems.radar import cliente_openrouter


def test_modelo_no_permitido():
    with pytest.raises(ValueError, match="Modelo no permitido"):
        llamar_llm_seguro([], model="google/gemini-2.5-flash")


def test_timeout_bajo():
    # Aseguramos que pasamos un modelo válido para que el chequeo de timeout ocurra
    with pytest.raises(ValueError, match="Timeout muy bajo"):
        llamar_llm_seguro([], model="openai/gpt-4o-mini", timeout=1)


def test_bionic_retirado_del_guardrail():
    """Bionic fue retirado: sin alias, sin URL local, sin rama y modelos bloqueados fail-closed."""
    assert not hasattr(guardrails_llm, "llamar_bionic_seguro")
    assert not hasattr(guardrails_llm, "BIONIC_BASE_URL")
    assert not hasattr(RouterLLM, "_call_bionic")
    for modelo_bionic in ("qwen2.5-coder-7b-instruct", "gemma-4-e2b"):
        assert modelo_bionic not in guardrails_llm.MODELOS_PERMITIDOS
        with pytest.raises(ValueError, match="Modelo no permitido"):
            llamar_llm_seguro([], model=modelo_bionic)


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
    assert "llamar_llm_agy_primero" in content
    assert "bionic" not in content.lower()
    assert "requests.post" not in content  # Asegurar que no se use directamente


class _RespuestaFalsa:
    def __init__(self, modelo, content="ok", request_id="req-or-1"):
        self.headers = {"x-request-id": request_id} if request_id else {}
        self._modelo = modelo
        self._content = content

    def raise_for_status(self):
        return None

    def json(self):
        datos = {
            "choices": [{"message": {"content": self._content}}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5},
        }
        if self._modelo is not None:
            datos["model"] = self._modelo
        return datos


class _ProcAgyFalso:
    def __init__(self, returncode=0, stdout="", stderr=""):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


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
    assert resp["model"] == real_esperado
    assert resp["modelo_solicitado"] == "openai/gpt-4o-mini"
    assert resp["modelo_coincide"] is coincide
    assert resp["fallback_usado"] is False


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


# --- Paso 5a: Adaptador agy solo-lectura primero + respaldo OpenRouter ---


def test_llamar_llm_agy_primero_usa_agy_solo_lectura_sin_red(monkeypatch):
    capturado = {}

    def falso_run(cmd, **kwargs):
        capturado["cmd"] = list(cmd)
        capturado["kwargs"] = kwargs
        salida = json.dumps(
            {
                "status": "SUCCESS",
                "response": "respuesta desde agy",
                "model": AGY_MODELO_DEFECTO,
                "usage": {"input_tokens": 12, "output_tokens": 4},
                "session_id": "agy-sess-001",
            }
        )
        return _ProcAgyFalso(returncode=0, stdout=salida)

    monkeypatch.setattr(guardrails_llm, "_encontrar_binario_agy", lambda: "agy-fake.exe")
    monkeypatch.setattr(guardrails_llm.subprocess, "run", falso_run)
    monkeypatch.setattr(
        guardrails_llm.requests, "post", lambda *a, **k: pytest.fail("no debe llamar a OpenRouter")
    )

    resp = llamar_llm_agy_primero(
        [
            {"role": "system", "content": "Se breve."},
            {"role": "user", "content": "Hola"},
        ],
        timeout=30,
    )

    assert resp["content"] == "respuesta desde agy"
    assert resp["provider"] == "agy"
    assert resp["model"] == AGY_MODELO_DEFECTO
    assert resp["modelo"] == AGY_MODELO_DEFECTO
    assert resp["usage"] == {"input_tokens": 12, "output_tokens": 4}
    assert resp["request_id"] == "agy-sess-001"
    assert resp["fallback_usado"] is False

    cmd = capturado["cmd"]
    assert cmd[0] == "agy-fake.exe"
    assert "--mode" in cmd and cmd[cmd.index("--mode") + 1] == "plan"
    assert "--sandbox" in cmd
    assert "--dangerously-skip-permissions" not in cmd
    assert "--settings" in cmd
    settings = json.loads(cmd[cmd.index("--settings") + 1])
    assert settings["permissions"]["allow"] == []
    assert "command(*)" in settings["permissions"]["deny"]
    assert "write_file(.)" in settings["permissions"]["deny"]


@pytest.mark.parametrize(
    "escenario, motivo_esperado",
    [
        ("sin_binario", "agy_no_encontrado"),
        ("timeout", "agy_timeout"),
        ("rc_error", "agy_error_proceso"),
        ("salida_vacia", "agy_salida_vacia"),
    ],
)
def test_llamar_llm_agy_primero_cae_a_openrouter_si_agy_falla(
    monkeypatch, caplog, escenario, motivo_esperado
):
    monkeypatch.setenv("OPENROUTER_API_KEY", "k-test")
    if escenario == "sin_binario":
        monkeypatch.setattr(guardrails_llm, "_encontrar_binario_agy", lambda: None)
    else:
        monkeypatch.setattr(guardrails_llm, "_encontrar_binario_agy", lambda: "agy-fake.exe")

        def run_fallido(cmd, **kwargs):
            if escenario == "timeout":
                raise subprocess.TimeoutExpired(cmd=cmd, timeout=10)
            if escenario == "rc_error":
                return _ProcAgyFalso(returncode=2, stderr="error interno confidencial")
            return _ProcAgyFalso(returncode=0, stdout="   ")

        monkeypatch.setattr(guardrails_llm.subprocess, "run", run_fallido)

    llamadas_or = []

    def falso_post(url, headers=None, json=None, timeout=None):
        llamadas_or.append({"url": url, "json": json})
        return _RespuestaFalsa(
            OPENROUTER_RESPALDO_DEFECTO,
            content="RESPUESTA_SENSIBLE_OPENROUTER",
            request_id="or-req-99",
        )

    monkeypatch.setattr(guardrails_llm.requests, "post", falso_post)

    with caplog.at_level(logging.DEBUG):
        resp = llamar_llm_agy_primero(
            [{"role": "user", "content": "PROMPT_CONFIDENCIAL_NO_LOGUEAR"}],
            timeout=20,
            max_tokens=128,
        )

    assert len(llamadas_or) == 1
    assert llamadas_or[0]["json"]["model"] == OPENROUTER_RESPALDO_DEFECTO
    assert llamadas_or[0]["json"]["max_tokens"] == 128
    assert resp["provider"] == "openrouter"
    assert resp["content"] == "RESPUESTA_SENSIBLE_OPENROUTER"
    assert resp["request_id"] == "or-req-99"
    assert resp["fallback_usado"] is True
    assert resp["motivo_fallback"] == motivo_esperado
    # Privacidad: ni el prompt ni la respuesta aparecen en logs.
    assert "PROMPT_CONFIDENCIAL_NO_LOGUEAR" not in caplog.text
    assert "RESPUESTA_SENSIBLE_OPENROUTER" not in caplog.text


def test_llamar_llm_agy_primero_sin_respaldo_propaga_fallo_de_agy(monkeypatch):
    monkeypatch.setattr(guardrails_llm, "_encontrar_binario_agy", lambda: None)
    monkeypatch.setattr(
        guardrails_llm.requests, "post", lambda *a, **k: pytest.fail("no debe llamar a OpenRouter")
    )
    with pytest.raises(FileNotFoundError):
        llamar_llm_agy_primero(
            [{"role": "user", "content": "hola"}],
            permitir_respaldo_openrouter=False,
        )


@pytest.mark.parametrize(
    "kwargs",
    [
        {"modelo_agy": "modelo/prohibido"},
        {"modelo_agy": "qwen2.5-coder-7b-instruct"},
        {"modelo_agy": "openai/gpt-4o-mini"},  # no es proveedor agy
        {"modelo_respaldo": "modelo/prohibido"},
        {"modelo_respaldo": "qwen2.5-coder-7b-instruct"},
        {"modelo_respaldo": "gemini-4-neon-high"},  # no es proveedor openrouter
        {"timeout": 1},
    ],
)
def test_llamar_llm_agy_primero_bloquea_fail_closed_antes_de_invocar(monkeypatch, kwargs):
    monkeypatch.setattr(
        guardrails_llm.subprocess, "run", lambda *a, **k: pytest.fail("no debe ejecutar agy")
    )
    monkeypatch.setattr(
        guardrails_llm.requests, "post", lambda *a, **k: pytest.fail("no debe llamar a la red")
    )
    with pytest.raises(ValueError):
        llamar_llm_agy_primero([{"role": "user", "content": "hola"}], **kwargs)


# --- S2.15 (H-4/A3): la allowlist se aplica DENTRO de los clientes ---


def test_auditoria_estatica_los_clientes_exigen_la_allowlist():
    for ruta in ("src/systems/radar/cliente_openrouter.py",):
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

    monkeypatch.setattr(
        cliente_openrouter,
        "llamar_llm_agy_primero",
        lambda *a, **k: (_ for _ in ()).throw(FileNotFoundError("sin agy")),
    )
    monkeypatch.setattr(cliente_openrouter.requests, "post", post)
    texto, _usage, _costo = cliente_openrouter.chat(
        [], api_key="k-test", max_tokens=10, modelo="@preset/ejecutor-cohere-fp8"
    )
    assert texto == "ok"
    assert capturado["json"]["model"] == "@preset/ejecutor-cohere-fp8"
