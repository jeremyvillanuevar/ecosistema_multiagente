import json
import logging
import math
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import requests
from dotenv import load_dotenv

from src.core.clasificacion_fallos import parsear_salida_agy
from src.core.gate_modelos import modelo_coincide
from src.core.roles_repo import encontrar_agy

load_dotenv()

logger = logging.getLogger("GuardrailsLLM")

# Allowlist fail-closed del guardrail (SSOT de modelos invocables).
_guardrails_path = Path(__file__).parent / "config_guardrails_llm.json"
with open(_guardrails_path, "r", encoding="utf-8") as f:
    _CONFIG_GUARDRAILS = json.load(f)

_MODELOS_AGY_BASE: dict[str, str] = {
    "gemini-4-neon-low": "agy",
    "gemini-4-neon-medium": "agy",
    "gemini-4-neon-high": "agy",
    "gemini-4-neon-xhigh": "agy",
}


def _cargar_modelos_permitidos(config: dict[str, Any]) -> dict[str, str]:
    """Construye la allowlist excluyendo el proveedor retirado 'bionic' (fail-closed)."""
    crudos = config.get("modelos") if isinstance(config.get("modelos"), dict) else {}
    activos = {
        str(modelo): str(provider)
        for modelo, provider in crudos.items()
        if str(provider).strip().lower() != "bionic"
    }
    modelos_agy_cfg = config.get("modelos_agy")
    if isinstance(modelos_agy_cfg, list):
        for modelo in modelos_agy_cfg:
            if isinstance(modelo, str) and modelo.strip():
                activos[modelo.strip()] = "agy"
    if not any(prov == "agy" for prov in activos.values()):
        activos.update(_MODELOS_AGY_BASE)
    return activos


MODELOS: dict[str, str] = _cargar_modelos_permitidos(_CONFIG_GUARDRAILS)  # {modelo: provider}
MODELOS_PERMITIDOS = frozenset(MODELOS)
TIMEOUT_MINIMO = int(_CONFIG_GUARDRAILS["timeout_minimo"])
AGY_MODELO_DEFECTO = str(_CONFIG_GUARDRAILS.get("agy_defecto") or "gemini-4-neon-high")
OPENROUTER_RESPALDO_DEFECTO = str(
    _CONFIG_GUARDRAILS.get("openrouter_respaldo_defecto") or "google/gemini-3.5-flash-lite"
)

OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1/chat/completions"
DEEPSEEK_BASE_URL = "https://api.deepseek.com/chat/completions"

# Politica estricta de solo lectura para agy headless (sin ediciones ni comandos mutantes).
_SETTINGS_AGY_SOLO_LECTURA: dict[str, Any] = {
    "permissions": {
        "allow": [],
        "deny": [
            "write_file(.)",
            "write_file(.env)",
            "write_file(shared/db)",
            "write_file(.agents)",
            "command(*)",
        ],
    }
}


def exigir_modelo_permitido(model: str) -> None:
    """Fail-closed: lanza ValueError si `model` no esta en la allowlist (antes de cualquier red)."""
    if not isinstance(model, str) or not model.strip():
        raise ValueError("El parametro 'model' es obligatorio y debe ser un string no vacio.")
    if model not in MODELOS_PERMITIDOS:
        raise ValueError(f"Modelo no permitido: {model}")


def _encontrar_binario_agy() -> str | None:
    """Resuelve el ejecutable de agy reutilizando `roles_repo.encontrar_agy` con respaldo PATH."""
    return encontrar_agy() or shutil.which("agy")


def _formatear_messages_para_agy(messages: list[dict[str, str]]) -> str:
    """Convierte una lista de mensajes chat a un prompt compacto en modo solo lectura."""
    bloques = [
        (
            "Modo solo lectura: responde UNICAMENTE con el texto solicitado. "
            "No edites ni crees archivos y no ejecutes comandos."
        )
    ]
    for msg in messages:
        if not isinstance(msg, dict):
            continue
        rol = str(msg.get("role") or "user").strip().upper()
        contenido = str(msg.get("content") or "").strip()
        if contenido:
            bloques.append(f"[{rol}]\n{contenido}")
    return "\n\n".join(bloques)


def _construir_comando_agy_solo_lectura(
    binario: str,
    model: str,
    prompt: str,
    timeout: int,
) -> list[str]:
    """Construye la invocacion headless de solo lectura para agy."""
    minutos = max(1, math.ceil(timeout / 60))
    settings_str = json.dumps(_SETTINGS_AGY_SOLO_LECTURA, ensure_ascii=False, separators=(",", ":"))
    return [
        binario,
        "--model",
        model,
        "--mode",
        "plan",
        "--sandbox",
        "--settings",
        settings_str,
        "--output-format",
        "json",
        "--print-timeout",
        f"{minutos}m",
        "-p",
        prompt,
    ]


def _extraer_respuesta_agy(stdout: str, solicitado: str) -> dict[str, Any]:
    """Parsea la salida de agy solo lectura y construye el diccionario estandar."""
    parsed = parsear_salida_agy(stdout)
    if isinstance(parsed, dict):
        estado = str(parsed.get("status") or "").strip().upper()
        if estado in {"ERROR", "FAILED", "DENIED"}:
            raise RuntimeError(f"agy reporto estado {estado}")
        content = ""
        for clave in ("response", "text", "content"):
            valor = parsed.get(clave)
            if isinstance(valor, str) and valor.strip():
                content = valor.strip()
                break
        if not content:
            raise RuntimeError("agy devolvio salida vacia")

        usage = parsed.get("usage") if isinstance(parsed.get("usage"), dict) else {}
        request_id: str | None = None
        for clave_id in ("request_id", "session_id", "id"):
            val_id = parsed.get(clave_id)
            if isinstance(val_id, str) and val_id.strip():
                request_id = val_id.strip()
                break

        modelo_campo = parsed.get("model")
        if isinstance(modelo_campo, str) and modelo_campo.strip():
            modelo_real = modelo_campo.strip()
        elif (
            isinstance(modelo_campo, dict)
            and isinstance(modelo_campo.get("id"), str)
            and modelo_campo["id"].strip()
        ):
            modelo_real = modelo_campo["id"].strip()
        else:
            modelo_real = solicitado
    else:
        texto = (stdout or "").strip()
        if not texto:
            raise RuntimeError("agy devolvio salida vacia")
        if texto.startswith(("{", "[")):
            raise RuntimeError("agy devolvio JSON invalido")
        content = texto
        usage = {}
        request_id = None
        modelo_real = solicitado

    coincide = modelo_coincide(modelo_real, solicitado, "agy")
    if not coincide:
        logger.warning(
            "Modelo real distinto del solicitado: pedido=%r real=%r (agy)",
            solicitado,
            modelo_real,
        )
    return {
        "content": content,
        "finish_reason": None,
        "reasoning": None,
        "reasoning_details": None,
        "model": modelo_real,
        "modelo": modelo_real,
        "modelo_solicitado": solicitado,
        "modelo_coincide": coincide,
        "provider": "agy",
        "usage": usage,
        "request_id": request_id,
        "fallback_usado": False,
    }


def _motivo_fallo_seguro(exc: Exception) -> str:
    """Clasifica el error de agy en una etiqueta breve sin exponer datos del prompt."""
    if isinstance(exc, FileNotFoundError):
        return "agy_no_encontrado"
    if isinstance(exc, (subprocess.TimeoutExpired, TimeoutError)):
        return "agy_timeout"
    if isinstance(exc, RuntimeError):
        msg = str(exc).lower()
        if "vacia" in msg:
            return "agy_salida_vacia"
        if "codigo" in msg:
            return "agy_error_proceso"
        if "json" in msg:
            return "agy_json_invalido"
        if "estado" in msg:
            return "agy_estado_error"
    return f"agy_{type(exc).__name__}"


class RouterLLM:
    def __init__(self):
        self.api_key = os.getenv("OPENROUTER_API_KEY")

    def call(
        self,
        messages: list[dict[str, str]],
        model: str,
        temperature: float = 0.0,
        timeout: int = 60,
        *,
        max_tokens: int | None = None,
        reasoning: dict[str, Any] | None = None,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        # Validacion fail-closed ANTES de cualquier peticion externa.
        exigir_modelo_permitido(model)
        if timeout < TIMEOUT_MINIMO:
            raise ValueError(f"Timeout muy bajo: {timeout}s (minimo {TIMEOUT_MINIMO}s)")

        provider = MODELOS[model]
        if provider in ("agy", "agy-claude"):
            return self._call_agy_solo_lectura(messages, model, timeout)
        if provider == "openrouter":
            return self._call_openrouter(
                messages,
                model,
                temperature,
                timeout,
                max_tokens=max_tokens,
                reasoning=reasoning,
                extra=extra,
            )
        if provider == "deepseek":
            return self._call_deepseek(
                messages,
                model,
                temperature,
                timeout,
                max_tokens=max_tokens,
                extra=extra,
            )

        raise ValueError("Proveedor desconocido.")

    def _call_agy_solo_lectura(
        self,
        messages: list[dict[str, str]],
        model: str,
        timeout: int,
    ) -> dict[str, Any]:
        binario = _encontrar_binario_agy()
        if not binario:
            raise FileNotFoundError("Binario 'agy' no encontrado")
        prompt = _formatear_messages_para_agy(messages)
        cmd = _construir_comando_agy_solo_lectura(binario, model, prompt, timeout)
        with tempfile.TemporaryDirectory(prefix="agy_ro_") as tmpdir:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                check=False,
                cwd=tmpdir,
            )
        if proc.returncode != 0:
            raise RuntimeError(f"agy termino con codigo {proc.returncode}")
        return _extraer_respuesta_agy(proc.stdout or "", model)

    def _call_deepseek(
        self,
        messages: list[dict[str, str]],
        model: str,
        temperature: float,
        timeout: int,
        *,
        max_tokens: int | None = None,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        return _call_deepseek_impl(
            messages,
            model,
            temperature,
            timeout,
            max_tokens=max_tokens,
            extra=extra,
        )

    def _call_openrouter(
        self,
        messages: list[dict[str, str]],
        model: str,
        temperature: float,
        timeout: int,
        *,
        max_tokens: int | None = None,
        reasoning: dict[str, Any] | None = None,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if not self.api_key:
            raise ValueError("OPENROUTER_API_KEY no encontrada en .env")

        headers = {"Authorization": f"Bearer {self.api_key}", "HTTP-Referer": "https://ecosistema.local"}
        payload: dict[str, Any] = {"model": model, "messages": messages, "temperature": temperature}
        if max_tokens is not None:
            payload["max_tokens"] = max_tokens
        if isinstance(reasoning, dict) and reasoning:
            payload["reasoning"] = dict(reasoning)
        if isinstance(extra, dict):
            for k, v in extra.items():
                if k not in ("model", "messages"):
                    payload[k] = v
        response = requests.post(OPENROUTER_BASE_URL, headers=headers, json=payload, timeout=timeout)
        response.raise_for_status()
        data = response.json()
        return _resultado(data, model, "openrouter", response)


def _call_deepseek_impl(
    messages: list[dict[str, str]],
    model: str,
    temperature: float,
    timeout: int,
    *,
    max_tokens: int | None = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    clave = os.getenv("DEEPSEEK_API_KEY")
    if not clave:
        raise ValueError("DEEPSEEK_API_KEY no encontrada en .env")
    payload: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "thinking": {"type": "disabled"},  # el thinking viene activo por defecto en la API de DeepSeek
    }
    if max_tokens is not None:
        payload["max_tokens"] = max_tokens
    if isinstance(extra, dict):
        for k, v in extra.items():
            if k not in ("model", "messages"):
                payload[k] = v
    response = requests.post(
        DEEPSEEK_BASE_URL, headers={"Authorization": f"Bearer {clave}"}, json=payload, timeout=timeout
    )
    response.raise_for_status()
    return _resultado(response.json(), model, "deepseek", response)


def _resultado(data: dict, solicitado: str, provider: str, response) -> dict[str, Any]:
    """Arma la respuesta con el modelo REAL que reporta el proveedor (`data["model"]`).

    `modelo`/`model` = real (si el proveedor no lo informa, el solicitado); `modelo_solicitado`
    conserva lo pedido. Si difieren se registra una advertencia y `modelo_coincide` queda en False.
    Conserva `finish_reason`, `reasoning`, `reasoning_details` (solo en memoria) y `usage`.
    """
    real = data.get("model") if isinstance(data.get("model"), str) and data.get("model") else solicitado
    coincide = modelo_coincide(real, solicitado, provider)
    if not coincide:
        logger.warning(f"Modelo real distinto del solicitado: pedido={solicitado!r} real={real!r} ({provider})")
    usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
    choice = data["choices"][0]
    mensaje = choice["message"]
    anotaciones = mensaje.get("annotations")
    annotations = anotaciones if isinstance(anotaciones, list) else []
    finish_reason = choice.get("finish_reason")
    if finish_reason is None:
        finish_reason = choice.get("native_finish_reason")
    reasoning = mensaje.get("reasoning")
    if reasoning is None:
        reasoning = mensaje.get("reasoning_content")
    reasoning_details = mensaje.get("reasoning_details")
    if not isinstance(reasoning_details, list):
        reasoning_details = None
    contenido = mensaje.get("content")
    if contenido is None:
        contenido = ""
    return {
        "content": contenido,
        "annotations": annotations,
        "finish_reason": finish_reason if isinstance(finish_reason, str) else None,
        "reasoning": reasoning if isinstance(reasoning, str) else None,
        "reasoning_details": reasoning_details,
        "model": real,
        "modelo": real,
        "modelo_solicitado": solicitado,
        "modelo_coincide": coincide,
        "provider": provider,
        "usage": usage,
        "request_id": _extraer_request_id(response),
        "fallback_usado": False,
    }


def _extraer_request_id(response) -> str | None:
    """Devuelve el x-request-id de la respuesta si es un string; si no, None."""
    try:
        rid = response.headers.get("x-request-id")
    except (AttributeError, TypeError):
        return None
    return rid if isinstance(rid, str) else None


def llamar_llm_seguro(
    messages: list[dict[str, str]],
    model: str,
    timeout: int = 60,
    *,
    temperature: float = 0.0,
    max_tokens: int | None = None,
    reasoning: dict[str, Any] | None = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Punto de entrada fail-closed para invocar un LLM de la allowlist (agy, OpenRouter, DeepSeek).

    HONRA `model` y `timeout` (exige `model` explicito, sin tier ni modelo por defecto)
    y aplica la allowlist de modelos. Lanza ValueError si el modelo falta, no es valido,
    no esta permitido o el timeout es demasiado bajo. Sin degradacion silenciosa.
    """
    router = RouterLLM()
    return router.call(
        messages,
        model=model,
        timeout=timeout,
        temperature=temperature,
        max_tokens=max_tokens,
        reasoning=reasoning,
        extra=extra,
    )


def llamar_llm_agy_primero(
    messages: list[dict[str, str]],
    *,
    modelo_agy: str | None = None,
    modelo_respaldo: str | None = None,
    temperature: float = 0.0,
    timeout: int = 60,
    permitir_respaldo_openrouter: bool = True,
    max_tokens: int | None = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Invoca `agy` en modo solo lectura primero y cae a OpenRouter si agy falla.

    Validacion fail-closed ANTES de cualquier llamada externa:
    - `modelo_agy` debe estar en la allowlist con proveedor `"agy"`.
    - `timeout` debe ser >= `TIMEOUT_MINIMO`.
    - Si `permitir_respaldo_openrouter=True`, `modelo_respaldo` debe estar en la allowlist
      con proveedor `"openrouter"`.
    Nunca registra el contenido del prompt ni de la respuesta en logs.
    """
    mod_agy = AGY_MODELO_DEFECTO if modelo_agy is None else modelo_agy
    exigir_modelo_permitido(mod_agy)
    if MODELOS[mod_agy] != "agy":
        raise ValueError(f"El modelo primario debe pertenecer al proveedor 'agy': {mod_agy}")

    if timeout < TIMEOUT_MINIMO:
        raise ValueError(f"Timeout muy bajo: {timeout}s (minimo {TIMEOUT_MINIMO}s)")

    mod_respaldo: str | None = None
    if permitir_respaldo_openrouter:
        mod_respaldo = OPENROUTER_RESPALDO_DEFECTO if modelo_respaldo is None else modelo_respaldo
        exigir_modelo_permitido(mod_respaldo)
        if MODELOS[mod_respaldo] != "openrouter":
            raise ValueError(
                f"El modelo de respaldo debe pertenecer al proveedor 'openrouter': {mod_respaldo}"
            )

    router = RouterLLM()
    try:
        resultado = router.call(
            messages,
            model=mod_agy,
            temperature=temperature,
            timeout=timeout,
            max_tokens=max_tokens,
            extra=extra,
        )
        resultado.setdefault("fallback_usado", False)
        return resultado
    except (OSError, subprocess.SubprocessError, RuntimeError, TimeoutError, json.JSONDecodeError) as exc:
        motivo = _motivo_fallo_seguro(exc)
        logger.warning(
            "Fallo agy solo-lectura (%s); respaldo_openrouter=%s",
            motivo,
            permitir_respaldo_openrouter,
        )
        if not permitir_respaldo_openrouter or mod_respaldo is None:
            raise
        respaldo = llamar_llm_seguro(
            messages,
            model=mod_respaldo,
            timeout=timeout,
            temperature=temperature,
            max_tokens=max_tokens,
            extra=extra,
        )
        return {**respaldo, "fallback_usado": True, "motivo_fallback": motivo}


