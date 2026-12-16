"""Capa 2 del banco: juez LLM (una sola llamada por caso, sin sesion de Cline).

El modelo y `max_tokens` salen de `config_evals.json` (nada cableado) y el modelo debe
figurar en la allowlist de `src/core/config_guardrails_llm.json` (la aplica
`cliente_openrouter.chat`). Es de otra familia que el ejecutor, a proposito: no se
califica a si mismo. Razonamiento apagado: el juicio es corto y barato.

Parseo TOLERANTE con la forma (JSON suelto, cercas ```json, texto alrededor) y ESTRICTO
en lo esencial: puntaje 0-10 y `cumple_criterios` con un booleano por criterio, en orden.
Si el JSON es invalido o la API falla, el caso queda `error_juez` sin romper la corrida.
"""

from __future__ import annotations

import json

from src.core import llaves_proposito
from src.systems.radar.cliente_openrouter import chat

SYSTEM_JUEZ = (
    "Eres un juez estricto e imparcial de un ecosistema multiagente. Evaluas UNA respuesta "
    "de agente contra la consulta y sus criterios. No uses herramientas ni leas archivos: "
    "todo esta en el mensaje. Responde SOLO con un objeto JSON de una linea: "
    '{"puntaje": 0-10, "cumple_criterios": [true/false por criterio, en orden], '
    '"justificacion": "maximo 40 palabras"}. '
    "puntaje: 0 si no responde o inventa; 10 si cumple todos los criterios con precision. "
    "cumple_criterios debe tener exactamente un booleano por criterio, en el mismo orden."
)

_EXTRA_RAZONAMIENTO_APAGADO = {"reasoning": {"enabled": False}}
_MARCA_RECORTE = "\n[... respuesta recortada ...]"


class JuicioInvalido(ValueError):
    """La respuesta del juez no es un juicio valido (JSON roto, puntaje o largo fuera de rango)."""


def construir_mensajes(
    caso: dict,
    respuesta: str,
    *,
    referencia: str | None = None,
    max_caracteres: int = 6000,
) -> list[dict]:
    """Mensajes system+user del juicio: consulta, criterios numerados, respuesta y referencia."""
    criterios = caso.get("criterios") or []
    lineas = "\n".join(f"{i}. {c}" for i, c in enumerate(criterios, 1))
    texto = respuesta or "(sin respuesta)"
    if len(texto) > max_caracteres:
        texto = texto[:max_caracteres] + _MARCA_RECORTE
    partes = [
        f"Consulta del usuario:\n{caso.get('consulta', '')}",
        f"Criterios ({len(criterios)}):\n{lineas}",
        f"Respuesta del agente ({caso.get('rol_esperado', '?')}):\n{texto}",
    ]
    ref = referencia if referencia is not None else caso.get("respuesta_referencia")
    if ref:
        partes.append(f"Referencia conocida (solo para verificar, no para copiar):\n{ref}")
    return [
        {"role": "system", "content": SYSTEM_JUEZ},
        {"role": "user", "content": "\n\n".join(partes)},
    ]


def _candidato_json(texto: str) -> str | None:
    """Trozo con forma de objeto JSON: el de una cerca ```json o, si no, del primer { al ultimo }."""
    if not isinstance(texto, str):
        return None
    limpio = texto.strip()
    for marca in ("```json", "```"):
        inicio = limpio.find(marca)
        if inicio != -1:
            fin = limpio.find("```", inicio + len(marca))
            if fin != -1:
                dentro = limpio[inicio + len(marca):fin].strip()
                if dentro.startswith("{") and dentro.endswith("}"):
                    return dentro
    desde = limpio.find("{")
    hasta = limpio.rfind("}")
    if desde == -1 or hasta < desde:
        return None
    return limpio[desde:hasta + 1]


def parsear_juicio(texto: str, n_criterios: int) -> dict:
    """Texto del juez -> {"puntaje", "cumple_criterios", "justificacion"}; lanza JuicioInvalido."""
    candidato = _candidato_json(texto)
    if candidato is None:
        raise JuicioInvalido("sin JSON reconocible en la respuesta del juez")
    try:
        datos = json.loads(candidato)
    except json.JSONDecodeError as exc:
        raise JuicioInvalido(f"JSON malformado: {exc}") from exc
    if not isinstance(datos, dict):
        raise JuicioInvalido("el JSON del juez no es un objeto")
    puntaje = datos.get("puntaje")
    if isinstance(puntaje, bool) or not isinstance(puntaje, (int, float)):
        raise JuicioInvalido("puntaje ausente o no numerico")
    if not 0 <= float(puntaje) <= 10:
        raise JuicioInvalido(f"puntaje fuera de rango 0-10: {puntaje}")
    cumple = datos.get("cumple_criterios")
    if not isinstance(cumple, list):
        raise JuicioInvalido("cumple_criterios ausente o no es lista")
    if len(cumple) != n_criterios:
        raise JuicioInvalido(
            f"cumple_criterios tiene {len(cumple)} elementos y se esperaban {n_criterios}"
        )
    booleanos = []
    for valor in cumple:
        if isinstance(valor, bool):
            booleanos.append(valor)
        elif isinstance(valor, int) and valor in (0, 1):
            booleanos.append(bool(valor))  # tolera 0/1 de algunos modelos
        else:
            raise JuicioInvalido(f"cumple_criterios tiene un valor no booleano: {valor!r}")
    justificacion = datos.get("justificacion", "")
    if not isinstance(justificacion, str):
        raise JuicioInvalido("justificacion no es texto")
    return {
        "puntaje": float(puntaje),
        "cumple_criterios": booleanos,
        "justificacion": justificacion.strip()[:400],
    }


def obtener_api_key(proposito=llaves_proposito.PROPOSITO_PRUEBAS_JUEZ) -> str:
    """Clave de OpenRouter del archivo de llaves del proposito de PRUEBAS (S2.31).

    El juez NO usa `OPENROUTER_API_KEY` del entorno ni el `.env` del repo: la llave es la de
    `%USERPROFILE%\\.cline-keys\\pruebas-juez.env` (proposito `pruebas-juez`). Fail-closed: si el
    archivo falta, esta vacio o no trae la variable, `LlavePropositoError` (un `RuntimeError`)
    nombra el proposito y la ruta, nunca el valor. Nunca se imprime.
    """
    return llaves_proposito.leer_llave(proposito)


def juzgar(
    caso: dict,
    respuesta: str,
    *,
    chat=chat,
    api_key: str,
    modelo: str,
    max_tokens: int = 400,
    timeout: int = 60,
    max_caracteres: int = 6000,
    extra: dict | None = None,
) -> dict:
    """Una llamada al juez. Devuelve estado `ok` o `error_juez`; el costo se registra siempre."""
    mensajes = construir_mensajes(caso, respuesta, max_caracteres=max_caracteres)
    try:
        texto, _usage, costo = chat(
            mensajes,
            api_key=api_key,
            max_tokens=max_tokens,
            modelo=modelo,
            timeout=timeout,
            extra=dict(extra or _EXTRA_RAZONAMIENTO_APAGADO),
        )
    except Exception as exc:  # noqa: BLE001  un juez caido no debe romper la corrida
        return {
            "estado": "error_juez",
            "puntaje": None,
            "cumple_criterios": [],
            "justificacion": "",
            "costo_usd": 0.0,
            "error": f"{type(exc).__name__}: {exc}",
            "crudo": None,
        }
    costo_usd = float(costo or 0.0)
    try:
        juicio = parsear_juicio(texto, len(caso.get("criterios") or []))
    except JuicioInvalido as exc:
        return {
            "estado": "error_juez",
            "puntaje": None,
            "cumple_criterios": [],
            "justificacion": "",
            "costo_usd": costo_usd,
            "error": str(exc),
            "crudo": (texto or "")[:300],
        }
    return {
        "estado": "ok",
        **juicio,
        "costo_usd": costo_usd,
        "error": None,
        "crudo": None,
    }
