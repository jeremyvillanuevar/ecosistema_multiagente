"""Cliente LLM para el radar: `agy` solo-lectura primero y OpenRouter como ultimo respaldo."""

import json
import logging
import os
import subprocess
from pathlib import Path

import requests

from src.core.guardrails_llm import exigir_modelo_permitido, llamar_llm_agy_primero

logger = logging.getLogger(__name__)

RUTA_CONFIG = Path(__file__).resolve().parent / "config_radar.json"


def cargar_config() -> dict:
    return json.loads(RUTA_CONFIG.read_text(encoding="utf-8"))


def modelo_analista() -> str:
    """Variable OPENROUTER_ANALYST_MODEL si existe; si no, el modelo de config_radar.json."""
    return os.getenv("OPENROUTER_ANALYST_MODEL") or cargar_config()["modelo"]


def costo_de_uso(usage: dict, precios: dict) -> float:
    """Costo real (usage.cost de OpenRouter) o, si falta, estimado con los precios de la config."""
    real = usage.get("cost")
    if isinstance(real, int | float):
        return float(real)
    entrada = usage.get("prompt_tokens", 0) or 0
    salida = usage.get("completion_tokens", 0) or 0
    en_cache = (usage.get("prompt_tokens_details") or {}).get("cached_tokens", 0) or 0
    return (
        (entrada - en_cache) * precios["input"] + en_cache * precios["cache"] + salida * precios["output"]
    ) / 1_000_000


def chat(
    messages: list[dict],
    *,
    api_key: str | None = None,
    max_tokens: int,
    modelo: str | None = None,
    timeout: int = 60,
    extra: dict | None = None,
    usar_agy: bool = True,
):
    """Una llamada LLM. Intenta `agy` primero y cae a OpenRouter solo si `agy` falla.

    Devuelve `(texto, usage, costo_usd)`. Cuando responde `agy`, `costo_usd` es `0.0` y no
    requiere `OPENROUTER_API_KEY`. Si `agy` falla (o `usar_agy=False`), cae a OpenRouter como
    ultimo respaldo (requiere `api_key`). La allowlist fail-closed (`exigir_modelo_permitido`)
    se valida ANTES de cualquier proceso o llamada de red.

    `extra` (opcional) se mezcla en el cuerpo JSON de la peticion al respaldo OpenRouter: sirve
    para parametros del proveedor como `reasoning` o `response_format`. Sin `extra` el cuerpo es
    el de siempre.
    """
    cfg = cargar_config()
    modelo = modelo or modelo_analista()
    # Allowlist fail-closed ANTES de cualquier red o subproceso (incluye OPENROUTER_ANALYST_MODEL).
    exigir_modelo_permitido(modelo)

    if usar_agy:
        try:
            resp_agy = llamar_llm_agy_primero(
                messages,
                timeout=timeout,
                permitir_respaldo_openrouter=False,
                max_tokens=max_tokens,
                extra=extra,
            )
            usage_agy = resp_agy.get("usage") if isinstance(resp_agy.get("usage"), dict) else {}
            return resp_agy["content"], usage_agy, 0.0
        except (
            OSError,
            subprocess.SubprocessError,
            RuntimeError,
            TimeoutError,
            json.JSONDecodeError,
        ) as exc:
            logger.warning(
                "Fallo agy en cliente_openrouter (%s); usando respaldo OpenRouter.",
                type(exc).__name__,
            )

    if not api_key:
        raise RuntimeError(
            "OPENROUTER_API_KEY no encontrada: agy fallo y se requiere clave para el respaldo OpenRouter."
        )

    cuerpo = {"model": modelo, "messages": messages, "max_tokens": max_tokens}
    respuesta = requests.post(
        f"{os.getenv('OPENROUTER_BASE_URL', cfg['base_url'])}/chat/completions",
        headers={"Authorization": f"Bearer {api_key}", "HTTP-Referer": "https://ecosistema.local"},
        json={**cuerpo, **(extra or {})},
        timeout=timeout,
    )
    if respuesta.status_code != 200:
        raise RuntimeError(f"OpenRouter {respuesta.status_code}: {respuesta.text[:200]}")
    datos = respuesta.json()
    usage = datos.get("usage", {}) or {}
    return datos["choices"][0]["message"]["content"], usage, costo_de_uso(usage, cfg["precios_usd_por_millon"])
