import json
import logging
import os
from pathlib import Path
from typing import Any

import requests
from dotenv import load_dotenv

from src.core.gate_modelos import modelo_coincide
from src.core.roles_repo import catalogo_tiers

load_dotenv()

logger = logging.getLogger("GuardrailsLLM")

# Catalogo de tiers (compatibilidad hacia atras: call(..., tier=...)).
# ARTEFACTO DERIVADO del SSOT (src/core/config_roles_modelos.json, bloque `_tiers`):
# este modulo ya NO lee config_modelos.json (eliminado en S2.26) ni declara modelos propios.
CONFIG_MODELOS = catalogo_tiers()

# Allowlist fail-closed del guardrail (SSOT de modelos invocables).
_guardrails_path = Path(__file__).parent / "config_guardrails_llm.json"
with open(_guardrails_path, "r", encoding="utf-8") as f:
    _CONFIG_GUARDRAILS = json.load(f)

MODELOS = _CONFIG_GUARDRAILS["modelos"]              # {modelo: provider}
MODELOS_PERMITIDOS = frozenset(MODELOS)
TIMEOUT_MINIMO = int(_CONFIG_GUARDRAILS["timeout_minimo"])

BIONIC_BASE_URL = "http://localhost:1235/v1/chat/completions"
OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1/chat/completions"
DEEPSEEK_BASE_URL = "https://api.deepseek.com/chat/completions"

def exigir_modelo_permitido(model: str) -> None:
    """Fail-closed: lanza ValueError si `model` no esta en la allowlist (antes de cualquier red)."""
    if model not in MODELOS_PERMITIDOS:
        raise ValueError(f"Modelo no permitido: {model}")


class RouterLLM:
    def __init__(self):
        self.api_key = os.getenv("OPENROUTER_API_KEY")

    def call(
        self,
        messages: list[dict[str, str]],
        tier: str = "low",
        temperature: float = 0.0,
        model: str | None = None,
        timeout: int = 60,
    ) -> dict[str, Any]:
        # Resolucion del modelo: explicito (model) o por tier (compat).
        if model is None:
            config = CONFIG_MODELOS.get(tier)
            if not config:
                raise ValueError(f"Tier {tier} no configurado.")
            model = config["model"]

        # Validacion fail-closed ANTES de cualquier peticion de red.
        exigir_modelo_permitido(model)
        if timeout < TIMEOUT_MINIMO:
            raise ValueError(f"Timeout muy bajo: {timeout}s (minimo {TIMEOUT_MINIMO}s)")

        provider = MODELOS[model]
        if provider == "bionic":
            return self._call_bionic(messages, model, temperature, timeout)
        if provider == "openrouter":
            return self._call_openrouter(messages, model, temperature, timeout)
        if provider == "deepseek":
            return self._call_deepseek(messages, model, temperature, timeout)
        
        raise ValueError("Proveedor desconocido.")

    def _call_bionic(self, messages, model, temperature, timeout):
        payload = {"model": model, "messages": messages, "temperature": temperature}
        response = requests.post(BIONIC_BASE_URL, json=payload, timeout=timeout)
        response.raise_for_status()
        data = response.json()
        return _resultado(data, model, "bionic", response)

    def _call_deepseek(self, messages, model, temperature, timeout):
        return _call_deepseek_impl(messages, model, temperature, timeout)

    def _call_openrouter(self, messages, model, temperature, timeout):
        if not self.api_key:
            raise ValueError("OPENROUTER_API_KEY no encontrada en .env")
        
        headers = {"Authorization": f"Bearer {self.api_key}", "HTTP-Referer": "https://ecosistema.local"}
        payload = {"model": model, "messages": messages, "temperature": temperature}
        response = requests.post(OPENROUTER_BASE_URL, headers=headers, json=payload, timeout=timeout)
        response.raise_for_status()
        data = response.json()
        return _resultado(data, model, "openrouter", response)

def _call_deepseek_impl(messages, model, temperature, timeout):
    clave = os.getenv("DEEPSEEK_API_KEY")
    if not clave:
        raise ValueError("DEEPSEEK_API_KEY no encontrada en .env")
    payload = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "thinking": {"type": "disabled"},  # el thinking viene activo por defecto en la API de DeepSeek
    }
    response = requests.post(
        DEEPSEEK_BASE_URL, headers={"Authorization": f"Bearer {clave}"}, json=payload, timeout=timeout
    )
    response.raise_for_status()
    return _resultado(response.json(), model, "deepseek", response)


def _resultado(data: dict, solicitado: str, provider: str, response) -> dict[str, Any]:
    """Arma la respuesta con el modelo REAL que reporta el proveedor (`data["model"]`).

    `modelo` = real (si el proveedor no lo informa, el solicitado); `modelo_solicitado` conserva
    lo pedido. Si difieren se registra una advertencia y `modelo_coincide` queda en False.
    """
    real = data.get("model") if isinstance(data.get("model"), str) and data.get("model") else solicitado
    coincide = modelo_coincide(real, solicitado, provider)
    if not coincide:
        logger.warning(f"Modelo real distinto del solicitado: pedido={solicitado!r} real={real!r} ({provider})")
    return {
        "content": data["choices"][0]["message"]["content"],
        "modelo": real,
        "modelo_solicitado": solicitado,
        "modelo_coincide": coincide,
        "provider": provider,
        "request_id": _extraer_request_id(response),
    }


def _extraer_request_id(response) -> str | None:
    """Devuelve el x-request-id de la respuesta si es un string; si no, None."""
    try:
        rid = response.headers.get("x-request-id")
    except (AttributeError, TypeError):
        return None
    return rid if isinstance(rid, str) else None


def llamar_llm_seguro(messages: list[dict[str, str]], model: str, timeout: int = 60) -> dict[str, Any]:
    """Punto de entrada unico y fail-closed para invocar un LLM del Ecosistema.

    Sirve para cualquier proveedor de la allowlist: OpenRouter, DeepSeek y Bionic
    (el nombre anterior, `llamar_bionic_seguro`, mentia: no era solo Bionic).
    HONRA `model` y `timeout` (antes se ignoraban: la version previa forzaba
    tier="low") y aplica la allowlist de modelos. Lanza ValueError si el modelo
    no esta permitido o el timeout es demasiado bajo. Sin degradacion silenciosa.
    """
    router = RouterLLM()
    return router.call(messages, model=model, timeout=timeout, temperature=0.0)


# Alias deprecado: conservado para no romper consumidores externos.
llamar_bionic_seguro = llamar_llm_seguro

