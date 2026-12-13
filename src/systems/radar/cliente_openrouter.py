"""Cliente minimo de OpenRouter para el radar: modelo y precios salen de config_radar.json."""

import json
import os
from pathlib import Path

import requests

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


def chat(messages: list[dict], *, api_key: str, max_tokens: int, modelo: str | None = None, timeout: int = 60):
    """Una llamada. Devuelve (texto, usage, costo_usd); lanza RuntimeError si la API responde mal."""
    cfg = cargar_config()
    respuesta = requests.post(
        f"{os.getenv('OPENROUTER_BASE_URL', cfg['base_url'])}/chat/completions",
        headers={"Authorization": f"Bearer {api_key}", "HTTP-Referer": "https://ecosistema.local"},
        json={"model": modelo or modelo_analista(), "messages": messages, "max_tokens": max_tokens},
        timeout=timeout,
    )
    if respuesta.status_code != 200:
        raise RuntimeError(f"OpenRouter {respuesta.status_code}: {respuesta.text[:200]}")
    datos = respuesta.json()
    usage = datos.get("usage", {}) or {}
    return datos["choices"][0]["message"]["content"], usage, costo_de_uso(usage, cfg["precios_usd_por_millon"])
