import os
import requests
import json
from typing import Dict, Any, List, Optional
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

# Cargar configuración
config_path = Path(__file__).parent / "config_modelos.json"
with open(config_path, "r") as f:
    CONFIG_MODELOS = json.load(f)

BIONIC_BASE_URL = "http://localhost:1235/v1/chat/completions"

class RouterLLM:
    def __init__(self):
        self.api_key = os.getenv("OPENROUTER_API_KEY")

    def call(self, messages: List[Dict[str, str]], tier: str = "low", temperature: float = 0.0) -> Dict[str, Any]:
        config = CONFIG_MODELOS.get(tier)
        if not config:
            raise ValueError(f"Tier {tier} no configurado.")

        if config["provider"] == "bionic":
            return self._call_bionic(messages, config["model"], temperature)
        elif config["provider"] == "openrouter":
            return self._call_openrouter(messages, config["model"], temperature)
        
        raise ValueError("Proveedor desconocido.")

    def _call_bionic(self, messages, model, temperature):
        payload = {"model": model, "messages": messages, "temperature": temperature}
        response = requests.post(BIONIC_BASE_URL, json=payload, timeout=60)
        response.raise_for_status()
        data = response.json()
        return {"content": data["choices"][0]["message"]["content"], "modelo": model, "provider": "bionic"}

    def _call_openrouter(self, messages, model, temperature):
        if not self.api_key:
            raise ValueError("OPENROUTER_API_KEY no encontrada en .env")
        
        headers = {"Authorization": f"Bearer {self.api_key}", "HTTP-Referer": "https://ecosistema.local"}
        payload = {"model": model, "messages": messages, "temperature": temperature}
        response = requests.post("https://openrouter.ai/api/v1/chat/completions", headers=headers, json=payload, timeout=60)
        response.raise_for_status()
        data = response.json()
        return {"content": data["choices"][0]["message"]["content"], "modelo": model, "provider": "openrouter"}

def llamar_bionic_seguro(messages: List[Dict[str, str]], model: str, timeout: int = 60) -> Dict[str, Any]:
    # Wrapper para mantener compatibilidad con la API anterior
    router = RouterLLM()
    # Mapeamos 'model' a 'tier' simplificado si fuera necesario, 
    # o asumimos que model es el id directo si tier es 'low'
    return router.call(messages, tier="low", temperature=0.0)

