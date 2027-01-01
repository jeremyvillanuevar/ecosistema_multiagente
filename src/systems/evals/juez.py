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

import hashlib
import json
import subprocess
import tempfile
from pathlib import Path

from src.core import llaves_proposito
from src.systems.radar.cliente_openrouter import chat as _CHAT_OPENROUTER_DEFAULT

chat = _CHAT_OPENROUTER_DEFAULT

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
JUEZ_DEFAULT = "agy"
MODELO_JUEZ_AGY_DEFAULT = "gemini-4-neon-high"
MODELO_RESPALDO_OPENROUTER_DEFAULT = "google/gemini-3.5-flash-lite"
JUECES_VALIDOS = ("agy", "openrouter")
MAX_PROMPT_CLI_CHARS = 7000
_ARCHIVO_PROMPT_AGY = "prompt_agy.txt"


def es_modelo_claude(modelo: str | None) -> bool:
    """True si el identificador corresponde a un modelo Claude/Anthropic (prohibido en respaldo)."""
    texto = str(modelo or "").strip().lower()
    return "claude" in texto or texto.startswith("anthropic/")


def resolver_modelo_respaldo_openrouter(modelo: str | None) -> str:
    """Devuelve un modelo OpenRouter barato no-Claude; reemplaza cualquier Claude por el defecto."""
    texto = str(modelo or "").strip()
    if not texto or es_modelo_claude(texto):
        return MODELO_RESPALDO_OPENROUTER_DEFAULT
    return texto

SCHEMA_JUICIO = {
    "type": "object",
    "properties": {
        "puntaje": {"type": "number", "minimum": 0, "maximum": 10},
        "cumple_criterios": {"type": "array", "items": {"type": "boolean"}},
        "justificacion": {"type": "string"},
    },
    "required": ["puntaje", "cumple_criterios", "justificacion"],
    "additionalProperties": False,
}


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


def _resultado_error_juez(
    error: str, *, costo_usd: float = 0.0, crudo: str | None = None
) -> dict:
    return {
        "estado": "error_juez",
        "puntaje": None,
        "cumple_criterios": [],
        "justificacion": "",
        "costo_usd": costo_usd,
        "error": error,
        "crudo": crudo,
    }


def _llamar_juez_seguro(fn, *args, **kwargs) -> dict:
    try:
        res = fn(*args, **kwargs)
    except Exception as exc:  # noqa: BLE001  un juez caido nunca debe romper la corrida
        return _resultado_error_juez(f"{type(exc).__name__}: {exc}")
    if not isinstance(res, dict):
        return _resultado_error_juez(f"respuesta invalida del juez: {type(res).__name__}")
    return res


def juzgar(
    caso: dict,
    respuesta: str,
    *,
    chat=None,
    api_key: str,
    modelo: str,
    max_tokens: int = 400,
    timeout: int = 60,
    max_caracteres: int = 6000,
    extra: dict | None = None,
) -> dict:
    """Una llamada al juez OpenRouter de respaldo. Nunca permite modelos Claude (fail-closed)."""
    if es_modelo_claude(modelo):
        return _resultado_error_juez(
            f"Modelo Claude no permitido como respaldo OpenRouter del juez: {modelo}"
        )
    chat_fn = globals()["chat"] if chat is None else chat
    mensajes = construir_mensajes(caso, respuesta, max_caracteres=max_caracteres)
    kwargs_chat: dict = {
        "api_key": api_key,
        "max_tokens": max_tokens,
        "modelo": modelo,
        "timeout": timeout,
        "extra": dict(extra or _EXTRA_RAZONAMIENTO_APAGADO),
    }
    if chat_fn is _CHAT_OPENROUTER_DEFAULT:
        # `juzgar` es el respaldo OpenRouter explicito; el camino principal ya intento agy.
        kwargs_chat["usar_agy"] = False
    try:
        texto, _usage, costo = chat_fn(mensajes, **kwargs_chat)
    except Exception as exc:  # noqa: BLE001  un juez caido no debe romper la corrida
        return _resultado_error_juez(f"{type(exc).__name__}: {exc}")
    costo_usd = float(costo or 0.0)
    try:
        juicio = parsear_juicio(texto, len(caso.get("criterios") or []))
    except JuicioInvalido as exc:
        return _resultado_error_juez(str(exc), costo_usd=costo_usd, crudo=(texto or "")[:300])
    return {
        "estado": "ok",
        **juicio,
        "costo_usd": costo_usd,
        "error": None,
        "crudo": None,
    }


def encontrar_agy() -> str | None:
    """Localiza el ejecutable de `agy` con la MISMA resolucion que el despacho.

    Orden: `AGY_CLI_PATH` (entorno o `.env` del repo, expandido), `%LOCALAPPDATA%\\agy\\bin\\agy.exe`,
    PATH. Import local para no acoplar el juez al modulo de roles en tiempo de importacion.
    """
    from src.core.roles_repo import (
        AGY_CLI_PATH_DEFECTO,
        CLAVE_AGY_CLI_PATH,
        _resolver_ejecutable_cli,
    )

    return _resolver_ejecutable_cli(CLAVE_AGY_CLI_PATH, AGY_CLI_PATH_DEFECTO, "agy")


def ejecutar_agy(
    prompt: str,
    *,
    modelo: str,
    print_timeout: str = "5m",
    output_format: str = "text",
    json_schema: dict | None = None,
    timeout_s: int = 360,
    ejecutar=subprocess.run,
    agy_bin: str | None = None,
) -> tuple[int, str, str]:
    """Ejecuta `agy` en modo plan + sandbox desde una carpeta temporal (nunca el repo)."""
    binario = agy_bin or encontrar_agy()
    if not binario:
        raise FileNotFoundError("agy no esta instalado ni en LOCALAPPDATA ni en PATH")
    cmd = [
        binario,
        "--model",
        modelo,
        "--mode",
        "plan",
        "--sandbox",
        "--print-timeout",
        print_timeout,
        "--output-format",
        output_format,
    ]
    if json_schema is not None:
        cmd.extend(["--json-schema", json.dumps(json_schema, separators=(",", ":"))])
    with tempfile.TemporaryDirectory(prefix="agy_tmp_") as tmpdir:
        if len(prompt) > MAX_PROMPT_CLI_CHARS:
            (Path(tmpdir) / _ARCHIVO_PROMPT_AGY).write_text(prompt, encoding="utf-8")
            prompt_cli = (
                f"Lee el archivo `{_ARCHIVO_PROMPT_AGY}` en tu directorio de trabajo actual "
                "y sigue exactamente todas las instrucciones contenidas en el."
            )
        else:
            prompt_cli = prompt
        proc = ejecutar(
            [*cmd, "-p", prompt_cli],
            cwd=tmpdir,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_s,
            check=False,
        )
    return proc.returncode, (proc.stdout or ""), (proc.stderr or "")


def _extraer_texto_agy(salida: str) -> str:
    """Desenvuelve `agy --output-format json` si viene en sobre (`result`/`response`/etc.)."""
    texto = (salida or "").strip()
    if not texto:
        return ""
    try:
        datos = json.loads(texto)
    except json.JSONDecodeError:
        return texto
    if not isinstance(datos, dict):
        return texto
    if "puntaje" in datos:
        return texto
    for clave in ("structured_output", "result", "response", "text", "content"):
        valor = datos.get(clave)
        if isinstance(valor, dict):
            return json.dumps(valor, ensure_ascii=False)
        if isinstance(valor, str) and valor.strip():
            return valor.strip()
    return texto


def juzgar_agy(
    caso: dict,
    respuesta: str,
    *,
    modelo: str = MODELO_JUEZ_AGY_DEFAULT,
    max_caracteres: int = 6000,
    timeout_s: int = 360,
    ejecutar=subprocess.run,
    agy_bin: str | None = None,
) -> dict:
    """Una llamada al juez `agy` en carpeta temporal con `--json-schema`."""
    mensajes = construir_mensajes(caso, respuesta, max_caracteres=max_caracteres)
    prompt = f"{mensajes[0]['content']}\n\n{mensajes[1]['content']}"
    try:
        rc, stdout, stderr = ejecutar_agy(
            prompt,
            modelo=modelo,
            print_timeout="5m",
            output_format="json",
            json_schema=SCHEMA_JUICIO,
            timeout_s=timeout_s,
            ejecutar=ejecutar,
            agy_bin=agy_bin,
        )
    except Exception as exc:  # noqa: BLE001  el juez caido cae a fallback
        return {
            "estado": "error_juez",
            "puntaje": None,
            "cumple_criterios": [],
            "justificacion": "",
            "costo_usd": 0.0,
            "error": f"{type(exc).__name__}: {exc}",
            "crudo": None,
        }
    if rc != 0:
        detalle = (stderr or stdout or f"rc={rc}").strip()[:300]
        return {
            "estado": "error_juez",
            "puntaje": None,
            "cumple_criterios": [],
            "justificacion": "",
            "costo_usd": 0.0,
            "error": f"agy salio con rc={rc}: {detalle}",
            "crudo": (stdout or "")[:300] or None,
        }
    texto = _extraer_texto_agy(stdout)
    try:
        juicio = parsear_juicio(texto, len(caso.get("criterios") or []))
    except JuicioInvalido as exc:
        return {
            "estado": "error_juez",
            "puntaje": None,
            "cumple_criterios": [],
            "justificacion": "",
            "costo_usd": 0.0,
            "error": str(exc),
            "crudo": (stdout or "")[:300] or None,
        }
    return {
        "estado": "ok",
        **juicio,
        "costo_usd": 0.0,
        "error": None,
        "crudo": None,
    }


def seleccionar_muestra_calibracion(ids: list[str], ratio: float) -> set[str]:
    """Subconjunto determinista de ~`ratio` de `ids` (>=1 si hay >=1 id y ratio > 0)."""
    if not ids or ratio <= 0:
        return set()
    ordenados = sorted(
        dict.fromkeys(ids),
        key=lambda cid: (hashlib.sha256(str(cid).encode("utf-8")).hexdigest(), str(cid)),
    )
    cantidad = min(len(ordenados), max(1, round(len(ordenados) * float(ratio))))
    return set(ordenados[:cantidad])


def _resolver_key_segura(api_key: str | None, obtener_key_fn) -> tuple[str | None, str | None]:
    if api_key:
        return api_key, None
    try:
        return obtener_key_fn(), None
    except Exception as exc:  # noqa: BLE001
        return None, f"{type(exc).__name__}: {exc}"


def juzgar_seleccionable(
    caso: dict,
    respuesta: str,
    config: dict,
    *,
    api_key: str | None = None,
    calibrar: bool = False,
    juzgar_agy_fn=juzgar_agy,
    juzgar_openrouter_fn=juzgar,
    obtener_key_fn=obtener_api_key,
) -> tuple[str | None, dict]:
    """Juzga con `agy` por defecto (o `openrouter` si se pide), respaldo no-Claude y calibracion opcional."""
    tipo = str(config.get("juez") or JUEZ_DEFAULT).strip().lower()
    if tipo not in JUECES_VALIDOS:
        return api_key, {
            "estado": "error_juez",
            "puntaje": None,
            "cumple_criterios": [],
            "justificacion": "",
            "costo_usd": 0.0,
            "error": f"juez desconocido en config_evals.json: {tipo!r}",
            "juez_usado": tipo,
            "modelo_juez_usado": None,
            "fallback_juez": False,
            "calibracion": None,
            "crudo": None,
        }

    modelo_or_raw = config.get("modelo_juez") or MODELO_RESPALDO_OPENROUTER_DEFAULT
    modelo_or = (
        resolver_modelo_respaldo_openrouter(modelo_or_raw)
        if juzgar_openrouter_fn is juzgar
        else modelo_or_raw
    )
    modelo_agy = config.get("modelo_juez_agy") or MODELO_JUEZ_AGY_DEFAULT
    max_tokens = int(config.get("max_tokens_juez", 400))
    max_caracteres = int(config.get("max_caracteres_respuesta", 6000))

    if tipo == "openrouter":
        clave, err_key = _resolver_key_segura(api_key, obtener_key_fn)
        if err_key:
            return api_key, {
                "estado": "error_juez",
                "puntaje": None,
                "cumple_criterios": [],
                "justificacion": "",
                "costo_usd": 0.0,
                "error": err_key,
                "juez_usado": "openrouter",
                "modelo_juez_usado": modelo_or,
                "fallback_juez": False,
                "calibracion": None,
                "crudo": None,
            }
        juicio = _llamar_juez_seguro(
            juzgar_openrouter_fn,
            caso,
            respuesta,
            api_key=clave,
            modelo=modelo_or,
            max_tokens=max_tokens,
            max_caracteres=max_caracteres,
        )
        return clave, {
            **juicio,
            "juez_usado": "openrouter",
            "modelo_juez_usado": modelo_or,
            "fallback_juez": False,
            "calibracion": None,
        }

    # tipo == "agy"
    juicio_agy = _llamar_juez_seguro(
        juzgar_agy_fn,
        caso,
        respuesta,
        modelo=modelo_agy,
        max_caracteres=max_caracteres,
    )
    if juicio_agy.get("estado") != "ok":
        motivo = juicio_agy.get("error") or "agy fallo"
        clave, err_key = _resolver_key_segura(api_key, obtener_key_fn)
        if err_key:
            return api_key, {
                "estado": "error_juez",
                "puntaje": None,
                "cumple_criterios": [],
                "justificacion": "",
                "costo_usd": 0.0,
                "error": f"agy ({motivo}); fallback openrouter ({err_key})",
                "juez_usado": "openrouter",
                "modelo_juez_usado": modelo_or,
                "fallback_juez": True,
                "motivo_fallback_juez": motivo,
                "calibracion": None,
                "crudo": juicio_agy.get("crudo"),
            }
        juicio_or = _llamar_juez_seguro(
            juzgar_openrouter_fn,
            caso,
            respuesta,
            api_key=clave,
            modelo=modelo_or,
            max_tokens=max_tokens,
            max_caracteres=max_caracteres,
        )
        if juicio_or.get("estado") != "ok":
            err_or = juicio_or.get("error") or "fallo"
            return clave, {
                **juicio_or,
                "estado": "error_juez",
                "puntaje": None,
                "error": f"agy ({motivo}); fallback openrouter ({err_or})",
                "juez_usado": "openrouter",
                "modelo_juez_usado": modelo_or,
                "fallback_juez": True,
                "motivo_fallback_juez": motivo,
                "calibracion": None,
                "crudo": juicio_or.get("crudo") or juicio_agy.get("crudo"),
            }
        return clave, {
            **juicio_or,
            "juez_usado": "openrouter",
            "modelo_juez_usado": modelo_or,
            "fallback_juez": True,
            "motivo_fallback_juez": motivo,
            "calibracion": None,
        }

    resultado = {
        **juicio_agy,
        "juez_usado": "agy",
        "modelo_juez_usado": modelo_agy,
        "fallback_juez": False,
        "calibracion": None,
    }
    if calibrar:
        clave, err_key = _resolver_key_segura(api_key, obtener_key_fn)
        if err_key:
            resultado["calibracion"] = {
                "juez": "openrouter",
                "modelo": modelo_or,
                "estado": "error_juez",
                "error": err_key,
                "costo_usd": 0.0,
            }
            return api_key, resultado
        juicio_or = _llamar_juez_seguro(
            juzgar_openrouter_fn,
            caso,
            respuesta,
            api_key=clave,
            modelo=modelo_or,
            max_tokens=max_tokens,
            max_caracteres=max_caracteres,
        )
        costo_cal = float(juicio_or.get("costo_usd") or 0.0)
        resultado["costo_usd"] = round(float(resultado.get("costo_usd") or 0.0) + costo_cal, 6)
        if juicio_or.get("estado") == "ok" and juicio_or.get("puntaje") is not None:
            resultado["calibracion"] = {
                "juez": "openrouter",
                "modelo": modelo_or,
                "estado": "ok",
                "puntaje_openrouter": juicio_or["puntaje"],
                "cumple_criterios_openrouter": juicio_or.get("cumple_criterios"),
                "diferencia": round(float(juicio_agy["puntaje"]) - float(juicio_or["puntaje"]), 2),
                "costo_usd": round(costo_cal, 6),
            }
        else:
            resultado["calibracion"] = {
                "juez": "openrouter",
                "modelo": modelo_or,
                "estado": juicio_or.get("estado") or "error_juez",
                "error": juicio_or.get("error"),
                "costo_usd": round(costo_cal, 6),
            }
        return clave, resultado

    return api_key, resultado
