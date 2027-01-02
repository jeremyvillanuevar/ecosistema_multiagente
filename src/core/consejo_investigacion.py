"""Modo consejo de `investigador-ia`: buscador multi-motor, consejo ciego en paralelo y sintetizador.

Implementa `BACKLOG.md` `CONSEJO-INVESTIGACION` sin crear rol nuevo ni subagentes (`MAX_DEPTH=1`
intacto). Toda llamada a modelos pasa por `src.core.guardrails_llm.llamar_llm_seguro` (cero
clientes HTTP nuevos).

Configuracion declarativa (NO hardcodeada en Python):
- Los 6 miembros de empresas distintas, el sintetizador (tier mid + respaldo), los motores del
  buscador y el tope se cargan desde `src/core/config_consejo_investigacion.json` (o una ruta
  explicita pasada a `cargar_config_consejo` / `ejecutar_consejo`).

Solo lectura y politica de cuotas:
- Todos los miembros y el sintetizador operan estrictamente en modo solo lectura (`agy` en modo
  `plan`/`sandbox` sin escritura; OpenRouter como chat puro sin herramientas de escritura).
- Ningun miembro instala, prueba ni se registra en herramientas ni modifica archivos del repo.
- Si la cuota de `agy-claude` esta agotada, ese miembro se OMITE y se registra en la sintesis,
  sin caer nunca a OpenRouter ni cambiar de esfuerzo.

Privacidad y FinOps:
- Tope duro US$0.10 por consulta, contado en el ledger (`logs/delegacion_idempotencia.jsonl`),
  estimado ANTES de cada llamada pagada; aborta llamadas pagadas restantes si se superaria y
  reporta resultado parcial.
- En el ledger y en `logs/consejo/*.meta.json` se escriben UNICAMENTE metadatos (nunca la
  pregunta, variantes, pool ni respuestas). El resultado completo se devuelve en memoria y en CLI
  se imprime por `stdout`.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import threading
import uuid
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from src.core import guardrails_llm, ledger, tiempo_lima
from src.core.consejo_buscador import (
    MAX_RESULTS_BUSQUEDA_DEFECTO,
    MAX_TOKENS_BUSQUEDA_DEFECTO,
    MODELO_AGY_BUSCADOR,
    MODELO_OPENROUTER_BUSQUEDA,
    MOTORES_BUSQUEDA_DEFECTO,
    NUM_VARIANTES_DEFECTO,
    PRESUPUESTO_BUSQUEDA_DEFECTO,
    SEARCH_CONTEXT_SIZE_DEFECTO,
    ControlPresupuesto,
    LlamadorLLM,
    _parsear_json_suelto,
    ejecutar_busqueda,
    extraer_costo_real,
    normalizar_url,
)
from src.core.consola import habilitar_utf8

__all__ = [
    "MAX_CMD_AGY_CHARS",
    "MAX_TOKENS_MIEMBRO_INICIAL",
    "MAX_TOKENS_MIEMBRO_REINTENTO",
    "MOTORES_GRATIS_AGY",
    "ROL_CONSEJO",
    "RUTA_CONFIG_CONSEJO",
    "TOPE_USD_CONSEJO",
    "cargar_config_consejo",
    "cargar_pool_guardado",
    "ejecutar_consejo",
    "formatear_informe",
]

ROL_CONSEJO = "investigador-ia"
MODO_CONSEJO = "consejo"
TOPE_USD_CONSEJO = 0.10

MAX_TOKENS_MIEMBRO_INICIAL = 3000
MAX_TOKENS_MIEMBRO_REINTENTO = 5000
MAX_CMD_AGY_CHARS = 28000

RUTA_CONFIG_CONSEJO = Path(__file__).parent / "config_consejo_investigacion.json"

MOTORES_GRATIS_AGY = frozenset({"agy", "agy-claude"})
_MOTORES_MIEMBRO_PERMITIDOS = frozenset({"agy", "agy-claude", "openrouter"})
_CLAVES_ESCRITURA_PROHIBIDAS = frozenset(
    {
        "tools",
        "tool_choice",
        "functions",
        "function_call",
        "write",
        "allow_write",
        "extra",
    }
)
_CLAVES_REASONING_SEGURAS = frozenset({"effort", "max_tokens", "exclude", "enabled"})

_RE_CONSULTA_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_RE_FUENTE_ID = re.compile(r"^\[?(?:[Ss]#?|#)?(\d+)\]?$")
_RE_THINK_BLOCK = re.compile(r"<think>.*?</think>", re.IGNORECASE | re.DOTALL)
_RE_THINK_ABIERTO = re.compile(r"<think>.*$", re.IGNORECASE | re.DOTALL)
_RE_FENCE_JSON = re.compile(r"```(?:json)?\s*\n(.*?)```", re.IGNORECASE | re.DOTALL)

_PATRON_CUOTA_AGOTADA = re.compile(
    r"quota|cuota|exhaust|rate.?limit|resource_exhausted|(?:^|\D)429(?:\D|$)|limit reached",
    re.IGNORECASE,
)

_ROOT = Path(__file__).resolve().parents[2]
_DIR_LOGS_CONSEJO_DEFECTO = _ROOT / "logs" / "consejo"

VerificadorCuotaBolsa = Callable[[str], bool]


def _es_error_cuota_agotada(exc: Exception) -> bool:
    """Detecta si una excepcion de `agy`/`agy-claude` corresponde a cuota agotada."""
    return bool(_PATRON_CUOTA_AGOTADA.search(str(exc)))


def _validar_invocacion_solo_lectura(kwargs: Mapping[str, Any]) -> None:
    """Impone que ninguna invocacion de miembro/sintetizador habilite herramientas o escritura."""
    prohibidas = _CLAVES_ESCRITURA_PROHIBIDAS.intersection(kwargs.keys())
    if prohibidas:
        raise ValueError(
            f"Invocacion de consejo viola modo solo lectura (claves prohibidas: {sorted(prohibidas)})"
        )
    if "reasoning" in kwargs and kwargs["reasoning"] is not None:
        reasoning = kwargs["reasoning"]
        if not isinstance(reasoning, Mapping):
            raise ValueError("El parametro 'reasoning' debe ser un objeto (dict) o None.")
        claves_invalidas = set(reasoning.keys()) - _CLAVES_REASONING_SEGURAS
        if claves_invalidas:
            raise ValueError(
                f"Parametro 'reasoning' contiene claves no permitidas: {sorted(claves_invalidas)}"
            )


def _es_deepseek_o_qwen(modelo: str, familia: str) -> bool:
    """Detecta miembros DeepSeek (`@preset/ejecutor-cohere-fp8`) o Qwen."""
    mod_low = (modelo or "").lower()
    fam_low = (familia or "").lower()
    return (
        mod_low == "@preset/ejecutor-cohere-fp8"
        or fam_low in ("deepseek", "qwen")
        or "deepseek" in mod_low
        or "qwen" in mod_low
    )


def _reasoning_por_defecto(modelo: str, familia: str, motor: str) -> dict[str, Any] | None:
    """Devuelve la configuracion segura de reasoning por defecto segun modelo/familia."""
    if motor != "openrouter":
        return None
    mod_low = modelo.lower()
    fam_low = familia.lower()
    if "gpt-5" in mod_low or fam_low == "openai":
        return {"effort": "minimal"}
    if _es_deepseek_o_qwen(modelo, familia):
        return {"effort": "none"}
    if fam_low == "mistral" or "mistral" in mod_low:
        return None
    return None


def _normalizar_reasoning_cfg(
    valor: Any,
    *,
    modelo: str,
    familia: str,
    motor: str,
    explicito: bool,
) -> dict[str, Any] | None:
    if not explicito:
        return _reasoning_por_defecto(modelo, familia, motor)
    if valor is None or valor is False:
        return None
    if not isinstance(valor, Mapping):
        raise TypeError(f"Miembro '{modelo}' tiene campo 'reasoning' invalido (debe ser objeto o null).")
    claves_invalidas = set(valor.keys()) - _CLAVES_REASONING_SEGURAS
    if claves_invalidas:
        raise ValueError(
            f"Miembro '{modelo}' tiene claves no permitidas en 'reasoning': {sorted(claves_invalidas)}"
        )
    return dict(valor) if valor else None


def _normalizar_config_consejo(cruda: Mapping[str, Any]) -> dict[str, Any]:
    """Valida y normaliza la configuracion declarativa del consejo (fail-closed)."""
    if not isinstance(cruda, Mapping):
        raise TypeError("La configuracion del consejo debe ser un objeto JSON.")

    miembros_crudos = cruda.get("miembros")
    if not isinstance(miembros_crudos, list) or not miembros_crudos:
        raise ValueError("La configuracion del consejo debe declarar una lista no vacia 'miembros'.")

    max_tokens_global = max(
        256,
        int(cruda.get("max_tokens_miembro", MAX_TOKENS_MIEMBRO_INICIAL)),
    )
    max_tokens_reintento_global = max(
        max_tokens_global,
        int(cruda.get("max_tokens_reintento", MAX_TOKENS_MIEMBRO_REINTENTO)),
    )

    miembros: list[dict[str, Any]] = []
    for idx, item in enumerate(miembros_crudos):
        if not isinstance(item, Mapping):
            raise TypeError(f"Miembro #{idx + 1} invalido: debe ser un objeto JSON.")
        modelo = str(item.get("modelo") or "").strip()
        if not modelo:
            raise ValueError(f"Miembro #{idx + 1} sin campo 'modelo'.")
        motor = str(item.get("motor") or "").strip().lower()
        if motor not in _MOTORES_MIEMBRO_PERMITIDOS:
            raise ValueError(
                f"Miembro '{modelo}' con motor no permitido: {motor!r} "
                f"(permitidos: {sorted(_MOTORES_MIEMBRO_PERMITIDOS)})."
            )
        if item.get("solo_lectura") is False:
            raise ValueError(f"Miembro '{modelo}' no puede desactivar 'solo_lectura'.")

        es_gratis = motor in MOTORES_GRATIS_AGY
        if es_gratis and item.get("permitir_fallback_openrouter") is True:
            raise ValueError(
                f"Miembro '{modelo}' ({motor}) tiene prohibido el fallback a OpenRouter."
            )
        costo_defecto = 0.0 if es_gratis else 0.0015
        costo_estimado = float(item.get("costo_estimado", costo_defecto))
        if es_gratis:
            costo_estimado = 0.0

        familia = str(item.get("familia") or modelo.split("/")[0]).strip()
        bolsa_defecto = "agy-claude" if motor == "agy-claude" else ("agy-gemini" if motor == "agy" else "")
        reasoning_cfg = _normalizar_reasoning_cfg(
            item.get("reasoning"),
            modelo=modelo,
            familia=familia,
            motor=motor,
            explicito="reasoning" in item,
        )
        max_tok = int(item.get("max_tokens", max_tokens_global)) if not es_gratis else None
        max_tok_reint = (
            int(item.get("max_tokens_reintento", max_tokens_reintento_global)) if not es_gratis else None
        )
        miembros.append(
            {
                "empresa": str(item.get("empresa") or "").strip(),
                "familia": familia,
                "modelo": modelo,
                "motor": motor,
                "bolsa": str(item.get("bolsa") or bolsa_defecto).strip(),
                "busqueda_google": bool(item.get("busqueda_google", False)),
                "solo_lectura": True,
                "costo_estimado": max(0.0, costo_estimado),
                "permitir_fallback_openrouter": False,
                "omitir_si_cuota_agotada": bool(
                    item.get("omitir_si_cuota_agotada", motor == "agy-claude")
                ),
                "max_tokens": max_tok,
                "max_tokens_reintento": max_tok_reint,
                "reasoning": reasoning_cfg,
            }
        )

    sint_crudo = cruda.get("sintetizador")
    if not isinstance(sint_crudo, Mapping):
        raise TypeError("La configuracion del consejo debe declarar el objeto 'sintetizador'.")
    if sint_crudo.get("solo_lectura") is False:
        raise ValueError("El sintetizador no puede desactivar 'solo_lectura'.")
    modelo_sint = str(sint_crudo.get("modelo") or "").strip()
    if not modelo_sint:
        raise ValueError("El sintetizador debe declarar 'modelo'.")
    motor_sint = str(sint_crudo.get("motor") or "agy").strip().lower()
    if motor_sint not in MOTORES_GRATIS_AGY:
        raise ValueError(f"El sintetizador debe usar motor agy solo lectura, no {motor_sint!r}.")

    respaldo_crudo = sint_crudo.get("respaldo")
    modelo_respaldo: str | None = None
    motor_respaldo = "agy"
    if isinstance(respaldo_crudo, str) and respaldo_crudo.strip():
        modelo_respaldo = respaldo_crudo.strip()
    elif isinstance(respaldo_crudo, Mapping):
        cand = str(respaldo_crudo.get("modelo") or "").strip()
        if cand:
            modelo_respaldo = cand
        motor_respaldo = str(respaldo_crudo.get("motor") or "agy").strip().lower()
        if motor_respaldo not in MOTORES_GRATIS_AGY:
            raise ValueError(
                f"El respaldo del sintetizador debe usar motor agy solo lectura, no {motor_respaldo!r}."
            )

    sintetizador = {
        "tier": str(sint_crudo.get("tier") or "mid").strip(),
        "motor": motor_sint,
        "modelo": modelo_sint,
        "respaldo": {"motor": motor_respaldo, "modelo": modelo_respaldo} if modelo_respaldo else None,
        "solo_lectura": True,
    }

    buscador_crudo = cruda.get("buscador") if isinstance(cruda.get("buscador"), Mapping) else {}
    motores_buscador_crudo = buscador_crudo.get("motores")
    motores_buscador = (
        tuple(str(m).strip() for m in motores_buscador_crudo if isinstance(m, str) and m.strip())
        if isinstance(motores_buscador_crudo, list) and motores_buscador_crudo
        else MOTORES_BUSQUEDA_DEFECTO
    )
    modelo_agy_buscador = str(buscador_crudo.get("modelo_agy") or "").strip()
    if not modelo_agy_buscador:
        for m in miembros:
            if m["motor"] == "agy":
                modelo_agy_buscador = m["modelo"]
                break
    if not modelo_agy_buscador:
        modelo_agy_buscador = MODELO_AGY_BUSCADOR

    modelo_openrouter_buscador = str(
        buscador_crudo.get("modelo_openrouter") or MODELO_OPENROUTER_BUSQUEDA
    ).strip()
    num_variantes_cfg = max(1, min(4, int(buscador_crudo.get("num_variantes", NUM_VARIANTES_DEFECTO))))
    presupuesto_busqueda_cfg = max(
        0.0,
        float(buscador_crudo.get("presupuesto_busqueda_usd", PRESUPUESTO_BUSQUEDA_DEFECTO)),
    )
    max_results_cfg = max(1, int(buscador_crudo.get("max_results", MAX_RESULTS_BUSQUEDA_DEFECTO)))
    search_context_size_cfg = str(
        buscador_crudo.get("search_context_size", SEARCH_CONTEXT_SIZE_DEFECTO)
    ).strip()
    max_tokens_busqueda_cfg = max(
        1,
        int(buscador_crudo.get("max_tokens_busqueda", MAX_TOKENS_BUSQUEDA_DEFECTO)),
    )

    tope_cfg = float(cruda.get("tope_usd", TOPE_USD_CONSEJO))
    if tope_cfg <= 0.0:
        raise ValueError("El campo 'tope_usd' de la configuracion debe ser positivo.")

    return {
        "tope_usd": min(tope_cfg, TOPE_USD_CONSEJO),
        "max_tokens_miembro": max_tokens_global,
        "max_tokens_reintento": max_tokens_reintento_global,
        "buscador": {
            "modelo_agy": modelo_agy_buscador,
            "modelo_openrouter": modelo_openrouter_buscador,
            "motores": motores_buscador,
            "num_variantes": num_variantes_cfg,
            "presupuesto_busqueda_usd": min(presupuesto_busqueda_cfg, TOPE_USD_CONSEJO),
            "max_results": max_results_cfg,
            "search_context_size": search_context_size_cfg,
            "max_tokens_busqueda": max_tokens_busqueda_cfg,
        },
        "miembros": tuple(miembros),
        "sintetizador": sintetizador,
    }


def cargar_config_consejo(ruta: Path | None = None) -> dict[str, Any]:
    """Carga y valida la configuracion del consejo desde JSON (sin hardcodear miembros en Python)."""
    destino = RUTA_CONFIG_CONSEJO if ruta is None else Path(ruta)
    if not destino.exists():
        raise FileNotFoundError(
            f"No existe el archivo de configuracion del consejo: {destino}. "
            "Crea 'src/core/config_consejo_investigacion.json' con miembros, sintetizador y tope_usd."
        )
    datos = json.loads(destino.read_text(encoding="utf-8"))
    return _normalizar_config_consejo(datos)


def _construir_registrador_ledger(
    consulta_id: str,
    ruta_ledger: Path | None,
) -> Callable[[dict[str, Any]], None]:
    """Devuelve un callback thread-safe que registra SOLO metadatos en el ledger."""
    panel = ledger.ruta_ledger() if ruta_ledger is None else Path(ruta_ledger)
    lock_ledger = threading.Lock()

    def _registrar(evento: dict[str, Any]) -> None:
        # Lista blanca estricta de campos permitidos: prohibido prompt, respuesta o pregunta.
        extra: dict[str, Any] = {
            "rol": ROL_CONSEJO,
            "agent_id": ROL_CONSEJO,
            "modo": MODO_CONSEJO,
            "consulta_id": consulta_id,
            "etapa": str(evento.get("etapa") or ""),
            "motor": str(evento.get("motor") or ""),
            "modelo": str(evento.get("modelo") or ""),
            "costo_usd": round(float(evento.get("costo_usd") or 0.0), 6),
        }
        if evento.get("motivo"):
            extra["motivo"] = str(evento["motivo"])
        if evento.get("resultado"):
            extra["resultado"] = str(evento["resultado"])
        if isinstance(evento.get("intento"), int):
            extra["intento"] = int(evento["intento"])
        if isinstance(evento.get("finish_reason"), str) and evento["finish_reason"].strip():
            extra["finish_reason"] = evento["finish_reason"].strip()
        for campo_num in (
            "prompt_tokens",
            "completion_tokens",
            "reasoning_tokens",
            "parse_error_pos",
        ):
            val_num = evento.get(campo_num)
            if isinstance(val_num, int) and not isinstance(val_num, bool) and val_num >= 0:
                extra[campo_num] = val_num
        estado = str(evento.get("estado") or "completado")
        sufijo_intento = f":i{extra['intento']}" if "intento" in extra else ""
        clave = f"consejo:{consulta_id}:{extra['etapa']}:{extra['motor']}:{extra['modelo']}{sufijo_intento}"
        with lock_ledger:
            ledger.anotar_despacho(clave, panel, estado=estado, extra=extra)

    return _registrar


def _validar_consulta_id(consulta_id: str) -> str:
    """Valida que `consulta_id` sea un identificador seguro sin separadores de ruta."""
    limpio = (consulta_id or "").strip()
    if not _RE_CONSULTA_ID.fullmatch(limpio):
        raise ValueError(
            f"consulta_id invalido: {consulta_id!r}. Solo se permiten caracteres alfanumericos, '-' y '_'."
        )
    return limpio


def cargar_pool_guardado(consulta_id: str, dir_logs: Path | None = None) -> dict[str, Any]:
    """Busca y carga un pool guardado por `consulta_id` dentro de `dir_logs` (solo lectura).

    Prioriza `<dir_logs>/<consulta_id>.pool.json` y, si no existe, busca en los archivos `.json`
    de `<dir_logs>` (excluyendo `*.meta.json`) un objeto cuyo campo `consulta_id` coincida y
    contenga una lista `pool` (compatible con `logs/consejo/consulta_real.json`).
    """
    cid = _validar_consulta_id(consulta_id)
    carpeta = (_DIR_LOGS_CONSEJO_DEFECTO if dir_logs is None else Path(dir_logs)).resolve()
    if not carpeta.exists() or not carpeta.is_dir():
        raise FileNotFoundError(f"No existe el directorio de pools del consejo: {carpeta}")

    candidato_pool = (carpeta / f"{cid}.pool.json").resolve()
    if candidato_pool.parent != carpeta:
        raise ValueError(f"consulta_id fuera del directorio permitido: {consulta_id!r}")

    candidatos: list[Path] = []
    if candidato_pool.is_file():
        candidatos.append(candidato_pool)
    for ruta in sorted(carpeta.glob("*.json")):
        if ruta.name.endswith(".meta.json") or ruta.resolve() == candidato_pool:
            continue
        if ruta.resolve().parent == carpeta:
            candidatos.append(ruta)

    for ruta in candidatos:
        try:
            datos = json.loads(ruta.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(datos, Mapping):
            continue
        if str(datos.get("consulta_id") or "").strip() != cid:
            continue
        pool = datos.get("pool")
        if isinstance(pool, list):
            return dict(datos)

    raise FileNotFoundError(
        f"No se encontro un pool guardado para consulta_id={cid!r} en {carpeta}."
    )


def _guardar_pool_consejo(
    dir_logs: Path,
    consulta_id: str,
    datos_pool: Mapping[str, Any],
) -> Path | None:
    """Guarda el pool en `logs/consejo/<consulta_id>.pool.json` (solo bajo opt-in explicito)."""
    try:
        cid = _validar_consulta_id(consulta_id)
        dir_logs.mkdir(parents=True, exist_ok=True)
        ruta = dir_logs / f"{cid}.pool.json"
        ruta.write_text(json.dumps(dict(datos_pool), ensure_ascii=False, indent=2), encoding="utf-8")
        return ruta
    except OSError:
        return None


def _guardar_meta_consejo(
    dir_logs: Path,
    consulta_id: str,
    metadatos: dict[str, Any],
) -> Path | None:
    """Guarda SOLO metadatos en `logs/consejo/<consulta_id>.meta.json` (sin contenido familiar)."""
    try:
        dir_logs.mkdir(parents=True, exist_ok=True)
        ruta = dir_logs / f"{consulta_id}.meta.json"
        ruta.write_text(json.dumps(metadatos, ensure_ascii=False, indent=2), encoding="utf-8")
        return ruta
    except OSError:
        return None


def _serializar_pool_para_prompt(
    pool: Sequence[Mapping[str, Any]],
    max_entradas: int = 25,
    max_extracto: int = 400,
) -> str:
    """Compacta el pool comun para entregarlo a cada miembro del consejo (solo lectura)."""
    entradas = []
    for idx, item in enumerate(pool[:max_entradas], start=1):
        entradas.append(
            {
                "id": idx,
                "url": item.get("url", ""),
                "titulo": item.get("titulo", ""),
                "extracto": str(item.get("extracto") or "")[:max_extracto],
                "motores": list(item.get("motores") or []),
            }
        )
    return json.dumps(entradas, ensure_ascii=False, indent=2)


def _extraer_texto_contenido(raw: Any) -> str:
    """Normaliza `message.content` (str, None o lista de partes de contenido) a texto plano."""
    if raw is None:
        return ""
    if isinstance(raw, str):
        return raw
    if isinstance(raw, list):
        partes: list[str] = []
        for item in raw:
            if isinstance(item, str):
                partes.append(item)
            elif isinstance(item, Mapping):
                tipo = str(item.get("type") or "text").strip().lower()
                if tipo in ("text", "output_text", ""):
                    txt = item.get("text")
                    if isinstance(txt, str):
                        partes.append(txt)
        return "\n".join(p for p in partes if p)
    return str(raw)


def _strip_think_blocks(texto: str) -> str:
    """Elimina bloques `<think>...</think>` (incluyendo etiquetas sin cerrar por truncamiento)."""
    limpio = _RE_THINK_BLOCK.sub("", texto or "")
    limpio = _RE_THINK_ABIERTO.sub("", limpio)
    return limpio.strip()


def _extraer_texto_reasoning(resp: Mapping[str, Any]) -> str:
    """Extrae texto de `reasoning` / `reasoning_details` en memoria (solo para recuperar JSON)."""
    partes: list[str] = []
    r_txt = resp.get("reasoning")
    if isinstance(r_txt, str) and r_txt.strip():
        partes.append(r_txt)
    detalles = resp.get("reasoning_details")
    if isinstance(detalles, list):
        for item in detalles:
            if isinstance(item, Mapping):
                for clave in ("text", "summary", "content"):
                    val = item.get(clave)
                    if isinstance(val, str) and val.strip():
                        partes.append(val)
    return "\n".join(partes).strip()


def _parsear_id_fuente(valor: Any) -> int | None:
    """Convierte un identificador corto de fuente (`1`, `'1'`, `'S1'`, `'[S1]'`) a int >= 1."""
    if isinstance(valor, bool) or valor is None:
        return None
    if isinstance(valor, int):
        return valor if valor >= 1 else None
    if isinstance(valor, str):
        limpio = valor.strip()
        if not limpio:
            return None
        match = _RE_FUENTE_ID.fullmatch(limpio)
        if match:
            num = int(match.group(1))
            return num if num >= 1 else None
    return None


def _objeto_externo_cerrado(candidato: str) -> bool:
    """Verifica que `candidato` sea un unico objeto `{...}` con llaves/corchetes cerrados."""
    txt = candidato.strip()
    if not (txt.startswith("{") and txt.endswith("}")):
        return False
    prof_llaves = 0
    prof_corchetes = 0
    en_string = False
    escape = False
    for idx, ch in enumerate(txt):
        if en_string:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                en_string = False
            continue
        if ch == '"':
            en_string = True
        elif ch == "{":
            prof_llaves += 1
        elif ch == "}":
            prof_llaves -= 1
            if prof_llaves < 0:
                return False
            if prof_llaves == 0 and idx < len(txt) - 1:
                return False
        elif ch == "[":
            prof_corchetes += 1
        elif ch == "]":
            prof_corchetes -= 1
            if prof_corchetes < 0:
                return False
    return not en_string and prof_llaves == 0 and prof_corchetes == 0


def _quitar_comas_finales_fuera_de_strings(texto: str) -> str:
    """Elimina comas finales antes de `}` o `]` ignorando el interior de strings JSON."""
    salida: list[str] = []
    en_string = False
    escape = False
    n = len(texto)
    for i, ch in enumerate(texto):
        if en_string:
            salida.append(ch)
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                en_string = False
            continue
        if ch == '"':
            en_string = True
            salida.append(ch)
            continue
        if ch == ",":
            j = i + 1
            while j < n and texto[j] in " \t\r\n":
                j += 1
            if j < n and texto[j] in "}]":
                continue
        salida.append(ch)
    return "".join(salida)


def _cargar_json_conservador(candidato: str) -> tuple[dict[str, Any] | None, int | None]:
    """Intenta parsear un dict JSON; solo aplica recuperacion conservadora si el objeto esta cerrado."""
    txt = candidato.strip()
    if not txt:
        return None, None
    try:
        obj = json.loads(txt)
        return (obj, None) if isinstance(obj, dict) else (None, 0)
    except json.JSONDecodeError as err:
        pos_error: int | None = int(err.pos) if isinstance(err.pos, int) else None

    if not _objeto_externo_cerrado(txt):
        return None, pos_error

    # Recuperacion conservadora 1: caracteres de control literales dentro de strings.
    try:
        obj_rel = json.loads(txt, strict=False)
        if isinstance(obj_rel, dict):
            return obj_rel, None
    except json.JSONDecodeError:
        pass

    # Recuperacion conservadora 2: comas finales antes de `}` o `]` (fuera de strings).
    sin_comas = _quitar_comas_finales_fuera_de_strings(txt)
    if sin_comas != txt:
        try:
            obj_limpio = json.loads(sin_comas, strict=False)
            if isinstance(obj_limpio, dict):
                return obj_limpio, None
        except json.JSONDecodeError as err2:
            if pos_error is None and isinstance(err2.pos, int):
                pos_error = int(err2.pos)

    return None, pos_error


def _extraer_objeto_json_con_diagnostico(
    texto: str,
) -> tuple[dict[str, Any] | None, str | None, int | None]:
    """Extrae un objeto JSON completo a nivel raiz devolviendo `(obj, error, parse_error_pos)`.

    `error` es `None`, `"vacio"`, `"truncado"` o `"invalido"`. Nunca acepta objetos internos de un
    JSON externo truncado.
    """
    crudo = _strip_think_blocks(texto)
    if not crudo:
        return None, "vacio", None

    ultimo_pos: int | None = None

    # 1. Cercas markdown completas (```json ... ``` o ``` ... ```).
    bloques_cerca = _RE_FENCE_JSON.findall(crudo)
    if bloques_cerca:
        for bloque in bloques_cerca:
            cand = bloque.strip()
            if not cand:
                continue
            obj, pos_err = _cargar_json_conservador(cand)
            if obj is not None:
                return obj, None, None
            if pos_err is not None and ultimo_pos is None:
                ultimo_pos = pos_err
    elif crudo.startswith("```"):
        # Cerca abierta sin cerrar: probable truncamiento; quitamos la primera linea y analizamos.
        lineas = crudo.splitlines()
        crudo = "\n".join(lineas[1:]).strip()
        if not crudo:
            return None, "truncado", 0

    # 2. Parseo directo (con recuperacion conservadora si el objeto externo esta cerrado).
    obj_directo, pos_dir = _cargar_json_conservador(crudo)
    if obj_directo is not None:
        return obj_directo, None, None
    if pos_dir is not None and ultimo_pos is None:
        ultimo_pos = pos_dir

    # 3. Escaneo por profundidad de llaves a nivel 0 (ignora strings y escapes).
    # Un `{` raiz que nunca cierra indica JSON externo truncado: NO se parsean objetos internos.
    profundidad = 0
    en_string = False
    escape = False
    vio_llave_abierta = False
    inicio_raiz: int | None = None
    vio_bloque_cerrado = False

    for idx, ch in enumerate(crudo):
        if en_string:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                en_string = False
            continue

        if ch == '"':
            en_string = True
            continue
        if ch == "{":
            vio_llave_abierta = True
            if profundidad == 0:
                inicio_raiz = idx
            profundidad += 1
        elif ch == "}" and profundidad > 0:
            profundidad -= 1
            if profundidad == 0 and inicio_raiz is not None:
                vio_bloque_cerrado = True
                bloque = crudo[inicio_raiz : idx + 1]
                obj_b, pos_b = _cargar_json_conservador(bloque)
                if obj_b is not None:
                    return obj_b, None, None
                if pos_b is not None:
                    ultimo_pos = inicio_raiz + pos_b
                inicio_raiz = None

    if vio_llave_abierta and not vio_bloque_cerrado and (profundidad > 0 or en_string):
        # Si el texto termina con `}` pero `en_string` quedo abierto, suele ser una comilla sin
        # escapar en un objeto completo (JSON malformado), no un corte por truncamiento.
        if crudo.rstrip().endswith("}") and en_string:
            return None, "invalido", ultimo_pos
        return None, "truncado", ultimo_pos
    return None, "invalido", ultimo_pos


def _extraer_objeto_json_estricto(texto: str) -> tuple[dict[str, Any] | None, str | None]:
    """Extrae un objeto JSON completo a nivel raiz sin aceptar objetos internos de un JSON truncado.

    Devuelve `(objeto, error)` donde `error` es `None`, `"vacio"`, `"truncado"` o `"invalido"`.
    """
    obj, err, _ = _extraer_objeto_json_con_diagnostico(texto)
    return obj, err


def _validar_y_normalizar_dict_consejero(
    modelo: str,
    familia: str,
    parsed: Mapping[str, Any],
    urls_pool_norm: set[str],
    mapa_id_url: Mapping[int, str] | None = None,
) -> dict[str, Any] | None:
    """Valida estructura minima (conclusion no vacia o hechos utiles) y normaliza el resultado."""
    criterios = [
        str(c).strip()
        for c in (parsed.get("criterios") or [])
        if isinstance(c, str) and c.strip()
    ]
    hechos_norm: list[dict[str, Any]] = []
    for h in parsed.get("hechos") or []:
        if isinstance(h, Mapping):
            afirmacion = str(h.get("hecho") or h.get("afirmacion") or h.get("texto") or "").strip()
            url = ""
            if mapa_id_url:
                for clave_id in ("id", "fuente_id", "source_id", "fuente", "url"):
                    id_num = _parsear_id_fuente(h.get(clave_id))
                    if id_num is not None and id_num in mapa_id_url:
                        url = str(mapa_id_url[id_num]).strip()
                        break
            if not url:
                raw_url = h.get("url")
                if raw_url is None:
                    raw_url = h.get("fuente")
                # Si el campo era un id inexistente en mapa_id_url, no tratar el numero como URL.
                if _parsear_id_fuente(raw_url) is None:
                    url = str(raw_url or "").strip()
            en_pool = bool(url and normalizar_url(url) in urls_pool_norm)
            if afirmacion:
                hechos_norm.append({"hecho": afirmacion, "url": url, "en_pool": en_pool})
        elif isinstance(h, str) and h.strip():
            hechos_norm.append({"hecho": h.strip(), "url": "", "en_pool": False})

    conclusion = str(parsed.get("conclusion") or "").strip()
    if not conclusion and not hechos_norm:
        return None

    evidencia_insuficiente = bool(parsed.get("evidencia_insuficiente", False))
    if not hechos_norm and not urls_pool_norm:
        evidencia_insuficiente = True

    return {
        "modelo": modelo,
        "familia": familia,
        "criterios": criterios,
        "hechos": hechos_norm,
        "conclusion": conclusion,
        "evidencia_insuficiente": evidencia_insuficiente,
        "formato_valido": True,
    }


def _evaluar_respuesta_consejero(
    modelo: str,
    familia: str,
    resp: Mapping[str, Any],
    urls_pool_norm: set[str],
    mapa_id_url: Mapping[int, str] | None = None,
    diag_out: dict[str, Any] | None = None,
) -> tuple[dict[str, Any] | None, str | None]:
    """Evalua una respuesta de consejero; devuelve `(normalizada, None)` o `(None, motivo)`."""
    finish_reason = str(resp.get("finish_reason") or "").strip().lower()
    texto_content = _extraer_texto_contenido(resp.get("content"))
    parsed, err_kind, parse_pos = _extraer_objeto_json_con_diagnostico(texto_content)

    if parsed is not None:
        normalizada = _validar_y_normalizar_dict_consejero(
            modelo, familia, parsed, urls_pool_norm, mapa_id_url=mapa_id_url
        )
        if normalizada is not None:
            return normalizada, None
        return None, "respuesta_truncada" if finish_reason == "length" else "json_invalido"

    if diag_out is not None and isinstance(parse_pos, int) and parse_pos >= 0:
        diag_out["parse_error_pos"] = parse_pos

    # Si `content` esta vacio, intentar recuperar SOLO un objeto JSON completo y valido de reasoning.
    if err_kind == "vacio":
        texto_reasoning = _extraer_texto_reasoning(resp)
        if texto_reasoning:
            parsed_r, _, _ = _extraer_objeto_json_con_diagnostico(texto_reasoning)
            if parsed_r is not None:
                normalizada_r = _validar_y_normalizar_dict_consejero(
                    modelo, familia, parsed_r, urls_pool_norm, mapa_id_url=mapa_id_url
                )
                if normalizada_r is not None:
                    normalizada_r["recuperado_de_reasoning"] = True
                    return normalizada_r, None
        return None, "respuesta_truncada" if finish_reason == "length" else "respuesta_vacia"

    if finish_reason == "length" or err_kind == "truncado":
        return None, "respuesta_truncada"
    return None, "json_invalido"


def _extraer_diagnostico_respuesta(resp: Mapping[str, Any] | None) -> dict[str, Any]:
    """Extrae metadatos seguros de diagnostico (finish_reason y tokens; nunca contenido)."""
    diag: dict[str, Any] = {}
    if not isinstance(resp, Mapping):
        return diag
    fr = resp.get("finish_reason")
    if isinstance(fr, str) and fr.strip():
        diag["finish_reason"] = fr.strip()
    usage = resp.get("usage")
    if isinstance(usage, Mapping):
        for clave_src, clave_dst in (
            ("prompt_tokens", "prompt_tokens"),
            ("input_tokens", "prompt_tokens"),
            ("completion_tokens", "completion_tokens"),
            ("output_tokens", "completion_tokens"),
            ("reasoning_tokens", "reasoning_tokens"),
        ):
            if clave_dst in diag:
                continue
            val = usage.get(clave_src)
            if isinstance(val, int) and not isinstance(val, bool) and val >= 0:
                diag[clave_dst] = val
        if "reasoning_tokens" not in diag:
            for det_key in ("completion_tokens_details", "output_tokens_details"):
                det = usage.get(det_key)
                if isinstance(det, Mapping):
                    val_r = det.get("reasoning_tokens")
                    if isinstance(val_r, int) and not isinstance(val_r, bool) and val_r >= 0:
                        diag["reasoning_tokens"] = val_r
                        break
    return diag


def _normalizar_respuesta_consejero(
    modelo: str,
    familia: str,
    contenido: str,
    urls_pool_norm: set[str],
) -> dict[str, Any]:
    """Parsea y normaliza la respuesta JSON de un modelo del consejo (compatibilidad)."""
    normalizada, _ = _evaluar_respuesta_consejero(
        modelo, familia, {"content": contenido}, urls_pool_norm
    )
    if normalizada is not None:
        return normalizada
    return {
        "modelo": modelo,
        "familia": familia,
        "criterios": [],
        "hechos": [],
        "conclusion": str(contenido or "").strip()[:800],
        "evidencia_insuficiente": True,
        "formato_valido": False,
    }


def _ejecutar_consejo_paralelo(
    pregunta: str,
    pool: Sequence[Mapping[str, Any]],
    *,
    modelos_consejo: Sequence[Mapping[str, Any]],
    presupuesto: ControlPresupuesto,
    llamar_llm: LlamadorLLM,
    registrar_ledger: Callable[[dict[str, Any]], None],
    verificar_cuota_bolsa: VerificadorCuotaBolsa | None = None,
    timeout: int = 60,
) -> tuple[list[dict[str, Any]], list[dict[str, str]], list[dict[str, str]]]:
    """Ejecuta los miembros del consejo en paralelo, a ciegas y estrictamente en solo lectura."""
    pool_json = _serializar_pool_para_prompt(pool, max_entradas=25, max_extracto=400)
    pool_json_compacto = _serializar_pool_para_prompt(pool, max_entradas=10, max_extracto=180)
    mapa_id_url_ini = {
        idx: str(item.get("url") or "").strip()
        for idx, item in enumerate(pool[:25], start=1)
        if item.get("url")
    }
    mapa_id_url_comp = {
        idx: str(item.get("url") or "").strip()
        for idx, item in enumerate(pool[:10], start=1)
        if item.get("url")
    }
    urls_pool_norm = {
        normalizar_url(str(item.get("url") or ""))
        for item in pool
        if item.get("url")
    }
    # Cada consejero recibe exactamente el mismo prompt base (ciego respecto a otros modelos).
    mensajes_base = [
        {
            "role": "system",
            "content": (
                "Modo solo lectura estricto. Eres un miembro independiente de un consejo de "
                "investigacion. Responde de forma CONCISA usando UNICAMENTE la evidencia del POOL "
                "proporcionado. NO edites ni crees archivos, NO ejecutes comandos, NO instales, "
                "pruebes ni te registres en herramientas externas y NO inventes fuentes. "
                "Para citar una fuente usa su 'id' numerico del POOL (ej. 1 o 'S1'); NO copies "
                "URLs largas. Limitate a maximo 3 criterios, maximo 6 a 8 hechos breves y una "
                "conclusion concisa. Devuelve UNICAMENTE JSON valido sin texto extra con las "
                "claves exactas: "
                '{"criterios": ["..."], "hechos": [{"hecho": "...", "id": 1}], '
                '"conclusion": "...", "evidencia_insuficiente": false}. '
                "Si el pool no alcanza para responder con certeza, marca evidencia_insuficiente en true."
            ),
        },
        {
            "role": "user",
            "content": f"Pregunta:\n{pregunta}\n\nPOOL DE EVIDENCIA (solo lectura):\n{pool_json}",
        },
    ]
    mensajes_compactos = [
        {
            "role": "system",
            "content": (
                "Modo solo lectura estricto. Responde de forma MUY BREVE y directa usando solo el "
                "POOL. Cita cada hecho con su 'id' numerico del POOL (ej. 1 o 'S1'), sin copiar "
                "URLs largas. Devuelve UNICAMENTE un objeto JSON valido sin texto extra ni bloques "
                "de pensamiento: "
                '{"criterios": ["..."], "hechos": [{"hecho": "...", "id": 1}], '
                '"conclusion": "...", "evidencia_insuficiente": false}. '
                "Maximo 2 criterios, 3 hechos breves y una conclusion concisa."
            ),
        },
        {
            "role": "user",
            "content": (
                f"Pregunta:\n{pregunta}\n\nPOOL COMPACTO (solo lectura):\n{pool_json_compacto}"
            ),
        },
    ]

    respuestas: list[dict[str, Any]] = []
    fallidos: list[dict[str, str]] = []
    omitidos: list[dict[str, str]] = []

    def _invocar_uno(
        spec: Mapping[str, Any],
    ) -> tuple[dict[str, Any] | None, dict[str, str] | None, dict[str, str] | None]:
        if spec.get("solo_lectura") is False:
            raise ValueError(f"Miembro '{spec.get('modelo')}' viola politica de solo lectura.")

        modelo = str(spec["modelo"])
        motor = str(spec.get("motor") or "openrouter").strip().lower()
        familia = str(spec.get("familia") or modelo.split("/")[0])
        bolsa = str(
            spec.get("bolsa")
            or ("agy-claude" if motor == "agy-claude" else ("agy-gemini" if motor == "agy" else ""))
        )
        es_gratis_agy = motor in MOTORES_GRATIS_AGY
        es_pagado = not es_gratis_agy
        estimado = 0.0 if es_gratis_agy else float(spec.get("costo_estimado") or 0.0015)

        max_tokens_ini = (
            int(spec.get("max_tokens") or MAX_TOKENS_MIEMBRO_INICIAL) if es_pagado else None
        )
        max_tokens_reint = (
            int(spec.get("max_tokens_reintento") or MAX_TOKENS_MIEMBRO_REINTENTO)
            if es_pagado
            else None
        )
        if "reasoning" in spec:
            reasoning_cfg = spec.get("reasoning")
        else:
            reasoning_cfg = _reasoning_por_defecto(modelo, familia, motor)

        # Verificacion previa de cuota para bolsas agy (en particular agy-claude):
        # si la cuota esta agotada, se OMITE sin fallback a OpenRouter ni otro esfuerzo.
        if es_gratis_agy and verificar_cuota_bolsa is not None and bolsa and not verificar_cuota_bolsa(bolsa):
            motivo = f"cuota_agotada_{bolsa}"
            registrar_ledger(
                {
                    "etapa": "consejo",
                    "motor": motor,
                    "modelo": modelo,
                    "costo_usd": 0.0,
                    "estado": "omitido_cuota",
                    "motivo": motivo,
                }
            )
            return None, None, {"modelo": modelo, "motor": motor, "bolsa": bolsa, "motivo": motivo}

        costo_total_miembro = 0.0
        ultimo_motivo = "respuesta_vacia"

        for intento in (1, 2):
            if es_pagado and not presupuesto.reservar(estimado):
                motivo_tope = "tope_usd" if intento == 1 else "sin_presupuesto_reintento"
                registrar_ledger(
                    {
                        "etapa": "consejo",
                        "motor": motor,
                        "modelo": modelo,
                        "costo_usd": 0.0,
                        "estado": "omitido_tope_usd",
                        "motivo": motivo_tope,
                        "intento": intento,
                    }
                )
                motivo_final = "tope_usd" if intento == 1 else ultimo_motivo
                return None, {"modelo": modelo, "motor": motor, "motivo": motivo_final}, None

            reserva_pendiente = es_pagado
            registrado = False
            mensajes = [dict(m) for m in (mensajes_base if intento == 1 else mensajes_compactos)]
            mapa_id_url_actual = mapa_id_url_ini if intento == 1 else mapa_id_url_comp
            try:
                kwargs: dict[str, Any] = {"model": modelo, "timeout": timeout, "temperature": 0.0}
                if es_pagado:
                    kwargs["max_tokens"] = max_tokens_ini if intento == 1 else max_tokens_reint
                    reasoning_intento: Mapping[str, Any] | None
                    if intento == 2 and _es_deepseek_o_qwen(modelo, familia):
                        reasoning_intento = {"effort": "none"}
                    else:
                        reasoning_intento = reasoning_cfg
                    if isinstance(reasoning_intento, Mapping) and reasoning_intento:
                        kwargs["reasoning"] = dict(reasoning_intento)
                _validar_invocacion_solo_lectura(kwargs)
                resp = llamar_llm(mensajes, **kwargs)
                costo = presupuesto.confirmar(estimado, extraer_costo_real(resp)) if es_pagado else 0.0
                reserva_pendiente = False
                costo_total_miembro += costo

                diag = _extraer_diagnostico_respuesta(resp)
                diag_parse: dict[str, Any] = {}
                normalizada, motivo_invalido = _evaluar_respuesta_consejero(
                    modelo,
                    familia,
                    resp,
                    urls_pool_norm,
                    mapa_id_url=mapa_id_url_actual,
                    diag_out=diag_parse,
                )
                if normalizada is not None:
                    registrar_ledger(
                        {
                            "etapa": "consejo",
                            "motor": motor,
                            "modelo": modelo,
                            "costo_usd": costo,
                            "estado": "completado",
                            "resultado": "ok",
                            "intento": intento,
                            **diag,
                        }
                    )
                    registrado = True
                    normalizada["motor"] = motor
                    normalizada["costo_usd"] = round(costo_total_miembro, 6)
                    normalizada["intentos"] = intento
                    return normalizada, None, None

                ultimo_motivo = motivo_invalido or "json_invalido"
                diag.update(diag_parse)
                registrar_ledger(
                    {
                        "etapa": "consejo",
                        "motor": motor,
                        "modelo": modelo,
                        "costo_usd": costo,
                        "estado": "invalido",
                        "resultado": "invalido",
                        "motivo": ultimo_motivo,
                        "intento": intento,
                        **diag,
                    }
                )
                registrado = True
                if intento == 2:
                    return None, {"modelo": modelo, "motor": motor, "motivo": ultimo_motivo}, None
            except ValueError as exc:
                if reserva_pendiente:
                    presupuesto.cancelar_reserva(estimado)
                    reserva_pendiente = False
                motivo = (
                    "modelo_no_en_allowlist"
                    if "no permitido" in str(exc).lower()
                    else "ValueError"
                )
                if not registrado:
                    registrar_ledger(
                        {
                            "etapa": "consejo",
                            "motor": motor,
                            "modelo": modelo,
                            "costo_usd": 0.0,
                            "estado": "fallido",
                            "resultado": "error",
                            "motivo": motivo,
                            "intento": intento,
                        }
                    )
                return None, {"modelo": modelo, "motor": motor, "motivo": motivo}, None
            except Exception as exc:  # noqa: BLE001 - un miembro fallido o sin cuota no aborta el consejo
                if reserva_pendiente:
                    presupuesto.cancelar_reserva(estimado)
                    reserva_pendiente = False
                if es_gratis_agy and _es_error_cuota_agotada(exc):
                    motivo = f"cuota_agotada_{bolsa}" if bolsa else "cuota_agotada"
                    if not registrado:
                        registrar_ledger(
                            {
                                "etapa": "consejo",
                                "motor": motor,
                                "modelo": modelo,
                                "costo_usd": 0.0,
                                "estado": "omitido_cuota",
                                "motivo": motivo,
                                "intento": intento,
                            }
                        )
                    return None, None, {"modelo": modelo, "motor": motor, "bolsa": bolsa, "motivo": motivo}
                motivo = type(exc).__name__
                if not registrado:
                    registrar_ledger(
                        {
                            "etapa": "consejo",
                            "motor": motor,
                            "modelo": modelo,
                            "costo_usd": 0.0,
                            "estado": "fallido",
                            "resultado": "error",
                            "motivo": motivo,
                            "intento": intento,
                        }
                    )
                return None, {"modelo": modelo, "motor": motor, "motivo": motivo}, None

        return None, {"modelo": modelo, "motor": motor, "motivo": ultimo_motivo}, None

    max_workers = max(1, len(modelos_consejo))
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futuros = {executor.submit(_invocar_uno, spec): idx for idx, spec in enumerate(modelos_consejo)}
        resultados_por_idx: dict[
            int, tuple[dict[str, Any] | None, dict[str, str] | None, dict[str, str] | None]
        ] = {}
        for futuro in as_completed(futuros):
            resultados_por_idx[futuros[futuro]] = futuro.result()

    for idx in sorted(resultados_por_idx):
        ok, err, omit = resultados_por_idx[idx]
        if ok is not None:
            respuestas.append(ok)
        if err is not None:
            fallidos.append(err)
        if omit is not None:
            omitidos.append(omit)
    return respuestas, fallidos, omitidos


def _formatear_nota_omitidos(modelos_omitidos: Sequence[Mapping[str, Any]]) -> str:
    """Construye nota explicita sobre miembros omitidos (p. ej. cuota agy-claude agotada)."""
    if not modelos_omitidos:
        return ""
    partes = []
    for item in modelos_omitidos:
        modelo = str(item.get("modelo") or "?")
        motor = str(item.get("motor") or "?")
        motivo = str(item.get("motivo") or "omitido")
        partes.append(f"{modelo} ({motor}: {motivo}, sin fallback a OpenRouter)")
    return "Miembros omitidos: " + "; ".join(partes) + "."


def _formatear_nota_fallidos(modelos_fallidos: Sequence[Mapping[str, Any]]) -> str:
    """Construye nota explicita sobre miembros fallidos y su motivo."""
    if not modelos_fallidos:
        return ""
    partes = []
    for item in modelos_fallidos:
        modelo = str(item.get("modelo") or "?")
        motor = str(item.get("motor") or "?")
        motivo = str(item.get("motivo") or "fallido")
        partes.append(f"{modelo} ({motor}: {motivo})")
    return "Miembros fallidos: " + "; ".join(partes) + "."


def _asegurar_mencion_omitidos(
    salida: dict[str, Any],
    modelos_omitidos: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """Garantiza que la sintesis mencione explicitamente cada miembro omitido."""
    if not modelos_omitidos:
        return salida
    sintesis_actual = str(salida.get("sintesis") or "").strip()
    faltantes = [
        item
        for item in modelos_omitidos
        if str(item.get("modelo") or "") and str(item.get("modelo") or "") not in sintesis_actual
    ]
    if faltantes:
        nota = _formatear_nota_omitidos(faltantes)
        salida["sintesis"] = f"{sintesis_actual} {nota}".strip() if sintesis_actual else nota
    return salida


def _asegurar_mencion_fallidos(
    salida: dict[str, Any],
    modelos_fallidos: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """Garantiza que la sintesis mencione explicitamente cada miembro fallido y su motivo."""
    if not modelos_fallidos:
        return salida
    sintesis_actual = str(salida.get("sintesis") or "").strip()
    faltantes = [
        item
        for item in modelos_fallidos
        if (
            str(item.get("modelo") or "")
            and (
                str(item.get("modelo") or "") not in sintesis_actual
                or (
                    str(item.get("motivo") or "")
                    and str(item.get("motivo") or "") not in sintesis_actual
                )
            )
        )
    ]
    if faltantes:
        nota = _formatear_nota_fallidos(faltantes)
        salida["sintesis"] = f"{sintesis_actual} {nota}".strip() if sintesis_actual else nota
    return salida


def _sintesis_determinista_respaldo(
    respuestas_consejo: Sequence[Mapping[str, Any]],
    modelos_omitidos: Sequence[Mapping[str, Any]] = (),
    modelos_fallidos: Sequence[Mapping[str, Any]] = (),
) -> dict[str, Any]:
    """Construye una sintesis estructurada sin opinar si el sintetizador LLM falla o omite campos."""
    conclusiones_por_modelo: dict[str, dict[str, Any]] = {}
    hechos_por_texto: dict[str, set[str]] = {}
    hechos_con_fuente: list[dict[str, Any]] = []

    for r in respuestas_consejo:
        modelo = str(r.get("modelo") or "")
        conclusiones_por_modelo[modelo] = {
            "conclusion": str(r.get("conclusion") or ""),
            "criterios": list(r.get("criterios") or []),
            "evidencia_insuficiente": bool(r.get("evidencia_insuficiente", False)),
        }
        for h in r.get("hechos") or []:
            texto = str(h.get("hecho") or "").strip()
            if not texto:
                continue
            clave = texto.lower()
            hechos_por_texto.setdefault(clave, set()).add(modelo)
            if h.get("en_pool"):
                hechos_con_fuente.append({"hecho": texto, "url": h.get("url", ""), "modelo": modelo})

    acuerdos = [texto for texto, modelos in hechos_por_texto.items() if len(modelos) >= 2]
    afirmaciones_unicas = [
        {"modelo": next(iter(modelos)), "afirmacion": texto}
        for texto, modelos in hechos_por_texto.items()
        if len(modelos) == 1
    ]

    conclusiones_distintas = {
        str(r.get("conclusion") or "").strip().lower()
        for r in respuestas_consejo
        if str(r.get("conclusion") or "").strip()
    }
    desacuerdos: list[str] = []
    mejor_por_caso: list[dict[str, str]] = []
    if len(conclusiones_distintas) > 1:
        desacuerdos.append("Los modelos del consejo no alcanzaron consenso en su conclusion final.")
        for r in respuestas_consejo:
            criterios = list(r.get("criterios") or [])
            caso = criterios[0] if criterios else f"Escenario priorizado por {r.get('modelo', 'modelo')}"
            mejor_por_caso.append(
                {
                    "caso_de_uso": caso,
                    "opcion": str(r.get("conclusion") or "").strip(),
                    "respaldado_por": str(r.get("modelo") or ""),
                }
            )

    if not respuestas_consejo:
        sintesis = "No se obtuvieron respuestas validas de los modelos del consejo."
    elif len(conclusiones_distintas) <= 1:
        sintesis = (
            f"Consenso entre {len(respuestas_consejo)} modelo(s) basado en "
            f"{len(hechos_con_fuente)} hecho(s) citados del pool."
        )
    else:
        sintesis = (
            f"Sin consenso unico entre {len(respuestas_consejo)} modelos; "
            "se detallan acuerdos, desacuerdos y la mejor opcion por caso de uso."
        )

    salida = {
        "sintesis": sintesis,
        "acuerdos": acuerdos,
        "desacuerdos": desacuerdos,
        "afirmaciones_unicas": afirmaciones_unicas,
        "mejor_por_caso_de_uso": mejor_por_caso,
        "conclusiones_por_modelo": conclusiones_por_modelo,
    }
    salida = _asegurar_mencion_omitidos(salida, modelos_omitidos)
    return _asegurar_mencion_fallidos(salida, modelos_fallidos)


def _recortar_texto(texto: str, limite: int) -> str:
    limpio = str(texto or "").strip()
    if limite <= 0:
        return ""
    if len(limpio) <= limite:
        return limpio
    if limite <= 3:
        return limpio[:limite]
    return limpio[: limite - 3].rstrip() + "..."


def _acortar_url_para_sintesis(url: str, limite: int = 80) -> str:
    limpio = str(url or "").strip()
    if len(limpio) <= limite:
        return limpio
    return limpio[: limite - 3] + "..."


def _longitud_comando_agy(
    mensajes: list[dict[str, str]],
    modelo: str,
    timeout: int,
    binario_ref: str | None = None,
) -> int:
    """Estima la longitud exacta del comando Windows de `agy` usando `subprocess.list2cmdline`."""
    binario = (
        binario_ref
        or guardrails_llm._encontrar_binario_agy()
        or ("C:\\" + "a" * 100 + "\\agy.exe")
    )
    prompt = guardrails_llm._formatear_messages_para_agy(mensajes)
    cmd = guardrails_llm._construir_comando_agy_solo_lectura(binario, modelo, prompt, timeout)
    return len(subprocess.list2cmdline(cmd))


def _compactar_respuestas_para_sintesis(
    respuestas_consejo: Sequence[Mapping[str, Any]],
    *,
    max_hechos: int | None,
    max_chars_hecho: int | None,
    max_criterios: int | None,
    max_chars_criterio: int | None,
    modo_url: str,
    max_chars_conclusion: int | None = None,
) -> list[dict[str, Any]]:
    """Compacta respuestas de miembros de forma equilibrada sin perder ningun miembro ni su conclusion."""
    compactas: list[dict[str, Any]] = []
    for r in respuestas_consejo:
        criterios_raw = [str(c).strip() for c in (r.get("criterios") or []) if str(c).strip()]
        if max_criterios is not None:
            criterios_raw = criterios_raw[:max_criterios]
        if max_chars_criterio is not None:
            criterios_raw = [_recortar_texto(c, max_chars_criterio) for c in criterios_raw]

        hechos_raw = [h for h in (r.get("hechos") or []) if isinstance(h, Mapping)]
        if max_hechos is not None:
            hechos_raw = hechos_raw[:max_hechos]
        hechos_out: list[dict[str, Any]] = []
        for h in hechos_raw:
            txt_h = str(h.get("hecho") or "").strip()
            if not txt_h:
                continue
            if max_chars_hecho is not None:
                txt_h = _recortar_texto(txt_h, max_chars_hecho)
            entry_h: dict[str, Any] = {
                "hecho": txt_h,
                "en_pool": bool(h.get("en_pool", False)),
            }
            url_h = str(h.get("url") or "").strip()
            if url_h and modo_url == "completa":
                entry_h["url"] = url_h
            elif url_h and modo_url == "corta":
                entry_h["url"] = _acortar_url_para_sintesis(url_h, 80)
            hechos_out.append(entry_h)

        conclusion_txt = str(r.get("conclusion") or "").strip()
        if max_chars_conclusion is not None:
            conclusion_txt = _recortar_texto(conclusion_txt, max_chars_conclusion)

        item: dict[str, Any] = {
            "modelo": str(r.get("modelo") or ""),
            "familia": str(r.get("familia") or ""),
            "conclusion": conclusion_txt,
            "evidencia_insuficiente": bool(r.get("evidencia_insuficiente", False)),
        }
        if criterios_raw:
            item["criterios"] = criterios_raw
        if hechos_out:
            item["hechos"] = hechos_out
        compactas.append(item)
    return compactas


def _preparar_mensajes_sintetizador(
    pregunta: str,
    pool: Sequence[Mapping[str, Any]],
    respuestas_consejo: Sequence[Mapping[str, Any]],
    *,
    modelo_primario: str,
    modelo_respaldo: str | None = None,
    modelos_omitidos: Sequence[Mapping[str, Any]] = (),
    modelos_fallidos: Sequence[Mapping[str, Any]] = (),
    timeout: int = 90,
    max_cmd_chars: int = MAX_CMD_AGY_CHARS,
    binario_ref: str | None = None,
) -> list[dict[str, str]]:
    """Construye el prompt del sintetizador garantizando comando Windows <= `max_cmd_chars`.

    Compacta el JSON sin `pool_urls` redundante (conservando las citas de las respuestas) y, si es
    necesario, recorta de forma equilibrada los hechos de cada miembro sin perder miembros,
    conclusiones ni `modelos_fallidos`/`modelos_omitidos`.
    """
    sys_msg = {
        "role": "system",
        "content": (
            "Modo solo lectura estricto. Eres un sintetizador neutral. NO opines ni elijas un "
            "ganador arbitrario. NO edites archivos ni ejecutes comandos. Compara las respuestas "
            "del consejo, separa hechos con fuente del pool de opiniones, y muestra acuerdos, "
            "desacuerdos y afirmaciones de un solo modelo. Si hubo miembros omitidos (por ejemplo "
            "por cuota agotada) o miembros fallidos, mencionalos explicitamente con su motivo en "
            "'sintesis'. "
            "Si no hay consenso sobre 'cual es el mejor', entrega la mejor opcion por caso de uso. "
            "Devuelve UNICAMENTE JSON valido con las claves exactas: "
            '{"sintesis": "...", "acuerdos": ["..."], "desacuerdos": ["..."], '
            '"afirmaciones_unicas": [{"modelo": "...", "afirmacion": "..."}], '
            '"mejor_por_caso_de_uso": [{"caso_de_uso": "...", "opcion": "...", "motivo": "..."}], '
            '"conclusiones_por_modelo": {"<modelo>": {"conclusion": "...", "evidencia_insuficiente": false}}}.'
        ),
    }

    modelo_ref = (
        modelo_respaldo
        if modelo_respaldo and len(modelo_respaldo) > len(modelo_primario)
        else modelo_primario
    )
    omitidos_list = [dict(x) for x in modelos_omitidos]
    fallidos_list = [dict(x) for x in modelos_fallidos]

    def _armar(resp_comp: list[dict[str, Any]], preg_txt: str) -> list[dict[str, str]]:
        payload: dict[str, Any] = {
            "pregunta": preg_txt,
            "pool_total": len(pool),
            "respuestas_consejo": resp_comp,
            "modelos_omitidos": omitidos_list,
            "modelos_fallidos": fallidos_list,
        }
        return [
            sys_msg,
            {
                "role": "user",
                "content": json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
            },
        ]

    # Etapas progresivas: primero todo completo pero compacto; luego recorte equilibrado de hechos.
    perfiles: list[tuple[int | None, int | None, int | None, int | None, str, int | None]] = [
        (None, None, None, None, "completa", None),
        (6, 220, 3, 80, "completa", None),
        (4, 160, 2, 70, "completa", None),
        (3, 120, 2, 60, "corta", None),
        (2, 100, 1, 50, "corta", None),
        (1, 90, 1, 40, "corta", None),
        (1, 70, 0, 0, "omitir", None),
        (0, 0, 0, 0, "omitir", None),
        (0, 0, 0, 0, "omitir", 400),
        (0, 0, 0, 0, "omitir", 220),
        (0, 0, 0, 0, "omitir", 120),
        (0, 0, 0, 0, "omitir", 60),
    ]

    ultimo_mensajes: list[dict[str, str]] = []
    for max_h, chars_h, max_c, chars_c, modo_url, chars_conc in perfiles:
        preg_txt = _recortar_texto(pregunta, 400) if chars_conc is not None else pregunta
        resp_comp = _compactar_respuestas_para_sintesis(
            respuestas_consejo,
            max_hechos=max_h,
            max_chars_hecho=chars_h,
            max_criterios=max_c,
            max_chars_criterio=chars_c,
            modo_url=modo_url,
            max_chars_conclusion=chars_conc,
        )
        mensajes = _armar(resp_comp, preg_txt)
        ultimo_mensajes = mensajes
        if _longitud_comando_agy(mensajes, modelo_ref, timeout, binario_ref=binario_ref) <= max_cmd_chars:
            return mensajes

    return ultimo_mensajes


def _ejecutar_sintetizador(
    pregunta: str,
    pool: Sequence[Mapping[str, Any]],
    respuestas_consejo: Sequence[Mapping[str, Any]],
    *,
    llamar_llm: LlamadorLLM,
    registrar_ledger: Callable[[dict[str, Any]], None],
    modelo_sintetizador: str,
    modelo_sintetizador_respaldo: str | None = None,
    modelos_omitidos: Sequence[Mapping[str, Any]] = (),
    modelos_fallidos: Sequence[Mapping[str, Any]] = (),
    timeout: int = 90,
) -> tuple[dict[str, Any], str | None, dict[str, Any]]:
    """Ejecuta sintetizador `agy` (primario + respaldo configurable); si ambos fallan, determinista."""
    respaldo_det = _sintesis_determinista_respaldo(
        respuestas_consejo,
        modelos_omitidos=modelos_omitidos,
        modelos_fallidos=modelos_fallidos,
    )
    meta_sint: dict[str, Any] = {
        "modelo_primario": modelo_sintetizador,
        "modelo_respaldo": modelo_sintetizador_respaldo,
        "modelo_usado": None,
        "respaldo_usado": False,
    }
    if not respuestas_consejo:
        return respaldo_det, "sin_respuestas_consejo", meta_sint

    mensajes = _preparar_mensajes_sintetizador(
        pregunta,
        pool,
        respuestas_consejo,
        modelo_primario=modelo_sintetizador,
        modelo_respaldo=modelo_sintetizador_respaldo,
        modelos_omitidos=modelos_omitidos,
        modelos_fallidos=modelos_fallidos,
        timeout=timeout,
    )

    candidatos: list[tuple[str, bool]] = [(modelo_sintetizador, False)]
    if modelo_sintetizador_respaldo and modelo_sintetizador_respaldo != modelo_sintetizador:
        candidatos.append((modelo_sintetizador_respaldo, True))

    ultimo_motivo: str | None = None
    for modelo_actual, es_respaldo in candidatos:
        etapa = "sintetizador_respaldo" if es_respaldo else "sintetizador"
        try:
            kwargs: dict[str, Any] = {
                "model": modelo_actual,
                "timeout": timeout,
                "temperature": 0.0,
            }
            _validar_invocacion_solo_lectura(kwargs)
            resp = llamar_llm(mensajes, **kwargs)
            parsed = _parsear_json_suelto(str(resp.get("content") or ""))
            if not isinstance(parsed, dict):
                ultimo_motivo = "sintetizador_json_invalido"
                registrar_ledger(
                    {
                        "etapa": etapa,
                        "motor": "agy",
                        "modelo": modelo_actual,
                        "costo_usd": 0.0,
                        "estado": "fallido",
                        "motivo": ultimo_motivo,
                    }
                )
                continue

            registrar_ledger(
                {
                    "etapa": etapa,
                    "motor": "agy",
                    "modelo": modelo_actual,
                    "costo_usd": 0.0,
                    "estado": "completado",
                }
            )
            salida = {
                "sintesis": str(parsed.get("sintesis") or respaldo_det["sintesis"]).strip(),
                "acuerdos": list(parsed.get("acuerdos"))
                if isinstance(parsed.get("acuerdos"), list)
                else respaldo_det["acuerdos"],
                "desacuerdos": list(parsed.get("desacuerdos"))
                if isinstance(parsed.get("desacuerdos"), list)
                else respaldo_det["desacuerdos"],
                "afirmaciones_unicas": list(parsed.get("afirmaciones_unicas"))
                if isinstance(parsed.get("afirmaciones_unicas"), list)
                else respaldo_det["afirmaciones_unicas"],
                "mejor_por_caso_de_uso": list(parsed.get("mejor_por_caso_de_uso"))
                if isinstance(parsed.get("mejor_por_caso_de_uso"), list)
                else respaldo_det["mejor_por_caso_de_uso"],
                "conclusiones_por_modelo": dict(parsed.get("conclusiones_por_modelo"))
                if isinstance(parsed.get("conclusiones_por_modelo"), Mapping)
                else respaldo_det["conclusiones_por_modelo"],
            }
            if (
                salida["desacuerdos"]
                and not salida["mejor_por_caso_de_uso"]
                and respaldo_det["mejor_por_caso_de_uso"]
            ):
                salida["mejor_por_caso_de_uso"] = respaldo_det["mejor_por_caso_de_uso"]
            salida = _asegurar_mencion_omitidos(salida, modelos_omitidos)
            salida = _asegurar_mencion_fallidos(salida, modelos_fallidos)
            meta_sint["modelo_usado"] = modelo_actual
            meta_sint["respaldo_usado"] = es_respaldo
            return salida, None, meta_sint
        except Exception as exc:  # noqa: BLE001
            ultimo_motivo = type(exc).__name__
            registrar_ledger(
                {
                    "etapa": etapa,
                    "motor": "agy",
                    "modelo": modelo_actual,
                    "costo_usd": 0.0,
                    "estado": "fallido",
                    "motivo": ultimo_motivo,
                }
            )

    return respaldo_det, ultimo_motivo, meta_sint


def _filtrar_miembros(
    miembros: Sequence[Mapping[str, Any]],
    seleccion: Sequence[str] | str | None,
) -> tuple[Mapping[str, Any], ...]:
    """Filtra miembros por motor (`openrouter`/`agy`), familia, empresa o modelo exacto."""
    if not seleccion:
        return tuple(miembros)
    tokens: list[str] = []
    if isinstance(seleccion, str):
        tokens = [t.strip().lower() for t in seleccion.split(",") if t.strip()]
    else:
        for item in seleccion:
            for parte in str(item).split(","):
                if parte.strip():
                    tokens.append(parte.strip().lower())
    if not tokens:
        return tuple(miembros)

    token_set = set(tokens)
    filtrados = []
    for m in miembros:
        candidatos = {
            str(m.get("modelo") or "").strip().lower(),
            str(m.get("familia") or "").strip().lower(),
            str(m.get("empresa") or "").strip().lower(),
            str(m.get("motor") or "").strip().lower(),
        }
        if str(m.get("motor") or "").strip().lower() in MOTORES_GRATIS_AGY:
            candidatos.add("agy")
        if candidatos.intersection(token_set):
            filtrados.append(m)

    if not filtrados:
        raise ValueError(
            f"La seleccion de miembros {tokens!r} no coincide con ningun miembro configurado."
        )
    return tuple(filtrados)


def _extraer_respuestas_agy_reutilizables(
    datos_guardados: Mapping[str, Any],
    miembros_cfg: Sequence[Mapping[str, Any]],
) -> dict[str, dict[str, Any]]:
    """Extrae respuestas agy validas desde un resultado guardado (completas o conclusiones)."""
    reutilizadas: dict[str, dict[str, Any]] = {}
    agy_por_modelo = {
        str(m["modelo"]): m
        for m in miembros_cfg
        if str(m.get("motor") or "").strip().lower() in MOTORES_GRATIS_AGY
    }

    # 1. Si el archivo guardado conserva respuestas_consejo completas, usarlas directamente.
    respuestas_prev = datos_guardados.get("respuestas_consejo")
    if isinstance(respuestas_prev, list):
        for r in respuestas_prev:
            if not isinstance(r, Mapping):
                continue
            mod = str(r.get("modelo") or "").strip()
            if mod in agy_por_modelo and r.get("formato_valido", True):
                copia = dict(r)
                copia["reutilizada"] = True
                copia["costo_usd"] = 0.0
                reutilizadas[mod] = copia

    # 2. Respaldo: si solo tiene conclusiones_por_modelo (como consulta_real.json), reutilizar las validas.
    conclusiones_prev = datos_guardados.get("conclusiones_por_modelo")
    if isinstance(conclusiones_prev, Mapping):
        for mod, spec in agy_por_modelo.items():
            if mod in reutilizadas:
                continue
            entry = conclusiones_prev.get(mod)
            if not isinstance(entry, Mapping):
                continue
            conclusion = str(entry.get("conclusion") or "").strip()
            if not conclusion:
                continue
            low = conclusion.lower()
            if low.startswith(("sin salida", "salida truncada", "respuesta vacia")):
                continue
            reutilizadas[mod] = {
                "modelo": mod,
                "familia": str(spec.get("familia") or mod.split("/")[0]),
                "motor": str(spec.get("motor") or "agy"),
                "criterios": list(entry.get("criterios") or []),
                "hechos": list(entry.get("hechos") or []),
                "conclusion": conclusion,
                "evidencia_insuficiente": bool(entry.get("evidencia_insuficiente", False)),
                "formato_valido": True,
                "costo_usd": 0.0,
                "reutilizada": True,
            }

    return reutilizadas


def ejecutar_consejo(
    pregunta: str,
    *,
    tope_usd: float | None = None,
    motores_busqueda: Sequence[str] | None = None,
    modelos_consejo: Sequence[Mapping[str, Any]] | None = None,
    modelo_sintetizador: str | None = None,
    modelo_sintetizador_respaldo: str | None = None,
    config: Mapping[str, Any] | None = None,
    ruta_config: Path | None = None,
    verificar_cuota_bolsa: VerificadorCuotaBolsa | None = None,
    llamar_llm: LlamadorLLM | None = None,
    ruta_ledger: Path | None = None,
    dir_logs: Path | None = None,
    num_variantes: int | None = None,
    presupuesto_busqueda_usd: float | None = None,
    reusar_pool: str | None = None,
    miembros_seleccion: Sequence[str] | str | None = None,
    reusar_respuestas_agy: bool = False,
    guardar_pool: bool = False,
    timeout: int = 60,
) -> dict[str, Any]:
    """Orquesta las 3 etapas del modo consejo de `investigador-ia` bajo tope duro US$0.10."""
    carpeta_logs = _DIR_LOGS_CONSEJO_DEFECTO if dir_logs is None else Path(dir_logs)

    datos_pool_origen: dict[str, Any] | None = None
    pool_origen_id: str | None = None
    if reusar_pool is not None:
        pool_origen_id = _validar_consulta_id(reusar_pool)
        datos_pool_origen = cargar_pool_guardado(pool_origen_id, dir_logs=carpeta_logs)

    texto = (pregunta or "").strip()
    if not texto and datos_pool_origen is not None:
        texto = str(datos_pool_origen.get("pregunta") or "").strip()
    if not texto:
        raise ValueError("La pregunta para el consejo de investigacion no puede estar vacia.")

    necesita_cfg = (
        config is not None
        or ruta_config is not None
        or modelos_consejo is None
        or modelo_sintetizador is None
    )
    cfg = (
        _normalizar_config_consejo(config)
        if config is not None
        else (cargar_config_consejo(ruta_config) if necesita_cfg else None)
    )

    if modelos_consejo is None:
        assert cfg is not None
        miembros_base: Sequence[Mapping[str, Any]] = cfg["miembros"]
    else:
        miembros_base = tuple(modelos_consejo)

    miembros_efectivos = _filtrar_miembros(miembros_base, miembros_seleccion)

    if modelo_sintetizador is None:
        assert cfg is not None
        sint_primario = str(cfg["sintetizador"]["modelo"])
    else:
        sint_primario = str(modelo_sintetizador)

    if modelo_sintetizador_respaldo is None and cfg is not None:
        respaldo_cfg = cfg["sintetizador"].get("respaldo")
        sint_respaldo = str(respaldo_cfg["modelo"]) if isinstance(respaldo_cfg, Mapping) else None
    else:
        sint_respaldo = modelo_sintetizador_respaldo

    if motores_busqueda is None:
        motores_efectivos: Sequence[str] = (
            cfg["buscador"]["motores"] if cfg is not None else MOTORES_BUSQUEDA_DEFECTO
        )
    else:
        motores_efectivos = tuple(motores_busqueda)

    modelo_agy_buscador = (
        str(cfg["buscador"]["modelo_agy"]) if cfg is not None else MODELO_AGY_BUSCADOR
    )
    modelo_or_buscador = (
        str(cfg["buscador"]["modelo_openrouter"])
        if cfg is not None
        else MODELO_OPENROUTER_BUSQUEDA
    )
    variantes_efectivas = (
        num_variantes
        if num_variantes is not None
        else (int(cfg["buscador"]["num_variantes"]) if cfg is not None else NUM_VARIANTES_DEFECTO)
    )
    presup_busq_efectivo = (
        float(presupuesto_busqueda_usd)
        if presupuesto_busqueda_usd is not None
        else (
            float(cfg["buscador"]["presupuesto_busqueda_usd"])
            if cfg is not None
            else PRESUPUESTO_BUSQUEDA_DEFECTO
        )
    )
    max_results_efectivo = (
        int(cfg["buscador"]["max_results"]) if cfg is not None else MAX_RESULTS_BUSQUEDA_DEFECTO
    )
    search_ctx_efectivo = (
        str(cfg["buscador"]["search_context_size"])
        if cfg is not None
        else SEARCH_CONTEXT_SIZE_DEFECTO
    )
    max_tokens_busq_efectivo = (
        int(cfg["buscador"]["max_tokens_busqueda"])
        if cfg is not None
        else MAX_TOKENS_BUSQUEDA_DEFECTO
    )

    tope_base = (
        float(tope_usd)
        if tope_usd is not None
        else (float(cfg["tope_usd"]) if cfg is not None else TOPE_USD_CONSEJO)
    )
    tope_efectivo = max(0.0, min(tope_base, TOPE_USD_CONSEJO))

    consulta_id = uuid.uuid4().hex[:12]
    invocar = guardrails_llm.llamar_llm_seguro if llamar_llm is None else llamar_llm
    presupuesto = ControlPresupuesto(tope_usd=tope_efectivo)
    registrar = _construir_registrador_ledger(consulta_id, ruta_ledger)

    # Etapa 1: Buscador (o reutilizacion de pool guardado)
    if datos_pool_origen is not None:
        pool = list(datos_pool_origen.get("pool") or [])
        busqueda = {
            "variantes": list(datos_pool_origen.get("variantes") or []),
            "pool": pool,
            "motores_usados": list(datos_pool_origen.get("motores_usados") or []),
            "motores_fallidos": [],
            "motores_omitidos": [],
            "costo_busqueda_usd": 0.0,
        }
        registrar(
            {
                "etapa": "buscador_reusado",
                "motor": "pool_guardado",
                "modelo": str(pool_origen_id),
                "costo_usd": 0.0,
                "estado": "completado",
            }
        )
    else:
        busqueda = ejecutar_busqueda(
            texto,
            presupuesto=presupuesto,
            motores=motores_efectivos,
            llamar_llm=invocar,
            registrar_ledger=registrar,
            modelo_agy=modelo_agy_buscador,
            modelo_openrouter=modelo_or_buscador,
            num_variantes=variantes_efectivas,
            presupuesto_busqueda_usd=min(presup_busq_efectivo, tope_efectivo),
            max_results=max_results_efectivo,
            search_context_size=search_ctx_efectivo,
            max_tokens_busqueda=max_tokens_busq_efectivo,
            timeout=timeout,
        )
        pool = busqueda["pool"]
        if guardar_pool:
            _guardar_pool_consejo(
                carpeta_logs,
                consulta_id,
                {
                    "consulta_id": consulta_id,
                    "ts_lima": tiempo_lima.ahora_lima().isoformat(),
                    "variantes": busqueda["variantes"],
                    "motores_usados": busqueda["motores_usados"],
                    "motores_fallidos": busqueda["motores_fallidos"],
                    "pool": pool,
                },
            )

    # Etapa 2: Consejo ciego en paralelo (solo lectura), con soporte de reutilizacion agy
    respuestas_reutilizadas: list[dict[str, Any]] = []
    miembros_a_ejecutar: list[Mapping[str, Any]] = list(miembros_efectivos)
    if reusar_respuestas_agy and datos_pool_origen is not None:
        reutilizadas_map = _extraer_respuestas_agy_reutilizables(datos_pool_origen, miembros_base)
        modelos_en_ejecucion = {str(m["modelo"]) for m in miembros_a_ejecutar}
        miembros_filtrados: list[Mapping[str, Any]] = []
        for m in miembros_a_ejecutar:
            mod = str(m["modelo"])
            if mod in reutilizadas_map:
                respuestas_reutilizadas.append(reutilizadas_map[mod])
            else:
                miembros_filtrados.append(m)
        # Si el usuario selecciono p.ej. solo openrouter + --reusar-respuestas-agy, incorporamos
        # las respuestas agy guardadas (o ejecutamos los miembros agy gratis que falten).
        for m in miembros_base:
            mod = str(m["modelo"])
            es_agy = str(m.get("motor") or "").strip().lower() in MOTORES_GRATIS_AGY
            if not es_agy or mod in modelos_en_ejecucion:
                continue
            if mod in reutilizadas_map:
                respuestas_reutilizadas.append(reutilizadas_map[mod])
            else:
                miembros_filtrados.append(m)
        miembros_a_ejecutar = miembros_filtrados

    if miembros_a_ejecutar:
        respuestas_nuevas, modelos_fallidos, modelos_omitidos = _ejecutar_consejo_paralelo(
            texto,
            pool,
            modelos_consejo=miembros_a_ejecutar,
            presupuesto=presupuesto,
            llamar_llm=invocar,
            registrar_ledger=registrar,
            verificar_cuota_bolsa=verificar_cuota_bolsa,
            timeout=timeout,
        )
    else:
        respuestas_nuevas, modelos_fallidos, modelos_omitidos = [], [], []

    respuestas_consejo = [*respuestas_reutilizadas, *respuestas_nuevas]

    # Etapa 3: Sintetizador (tier mid + respaldo configurable, agy gratis solo lectura)
    sintesis, fallo_sintetizador, meta_sint = _ejecutar_sintetizador(
        texto,
        pool,
        respuestas_consejo,
        llamar_llm=invocar,
        registrar_ledger=registrar,
        modelo_sintetizador=sint_primario,
        modelo_sintetizador_respaldo=sint_respaldo,
        modelos_omitidos=modelos_omitidos,
        modelos_fallidos=modelos_fallidos,
        timeout=max(timeout, 90),
    )

    parcial_tope = bool(presupuesto.tope_alcanzado)
    if parcial_tope:
        estado = "parcial"
        motivo = presupuesto.motivo_detencion or "tope_usd"
    elif not respuestas_consejo:
        estado = "fallido"
        motivo = "sin_respuestas_validas"
    elif modelos_fallidos:
        estado = "parcial"
        motivo = "miembros_fallidos"
    else:
        estado = "completado"
        motivo = ""

    modelo_cierre = str(meta_sint.get("modelo_usado") or sint_primario)
    registrar(
        {
            "etapa": "cierre",
            "motor": "consejo",
            "modelo": modelo_cierre,
            "costo_usd": round(presupuesto.gastado_usd, 6),
            "estado": "parcial_tope_usd" if parcial_tope else estado,
            "motivo": motivo or None,
        }
    )

    modelos_consejo_ok = [r["modelo"] for r in respuestas_consejo]

    # Metadatos puros para logs/consejo/ (sin pregunta, sin variantes, sin pool, sin respuestas).
    metadatos: dict[str, Any] = {
        "consulta_id": consulta_id,
        "ts_lima": tiempo_lima.ahora_lima().isoformat(),
        "rol": ROL_CONSEJO,
        "modo": MODO_CONSEJO,
        "estado": estado,
        "motivo": motivo,
        "tope_usd": tope_efectivo,
        "costo_usd_total": round(presupuesto.gastado_usd, 6),
        "tope_alcanzado": parcial_tope,
        "llamadas_pagadas": presupuesto.llamadas_pagadas,
        "pool_reutilizado": pool_origen_id is not None,
        "pool_origen_consulta_id": pool_origen_id,
        "motores_usados": list(busqueda["motores_usados"]),
        "motores_fallidos": list(busqueda["motores_fallidos"]),
        "modelos_consejo_ok": modelos_consejo_ok,
        "modelos_reutilizados_agy": [r["modelo"] for r in respuestas_reutilizadas],
        "modelos_fallidos": list(modelos_fallidos),
        "modelos_omitidos": list(modelos_omitidos),
        "modelo_sintetizador": sint_primario,
        "modelo_sintetizador_respaldo": sint_respaldo,
        "modelo_sintetizador_usado": meta_sint.get("modelo_usado"),
        "sintetizador_respaldo_usado": bool(meta_sint.get("respaldo_usado", False)),
        "fallo_sintetizador": fallo_sintetizador,
        "conteos": {
            "variantes": len(busqueda["variantes"]),
            "pool_urls": len(pool),
            "respuestas_consejo": len(respuestas_consejo),
            "motores_fallidos": len(busqueda["motores_fallidos"]),
            "modelos_fallidos": len(modelos_fallidos),
            "modelos_omitidos": len(modelos_omitidos),
        },
    }
    _guardar_meta_consejo(carpeta_logs, consulta_id, metadatos)

    return {
        "consulta_id": consulta_id,
        "rol": ROL_CONSEJO,
        "modo": MODO_CONSEJO,
        "estado": estado,
        "motivo": motivo,
        "tope_usd": tope_efectivo,
        "costo_usd": round(presupuesto.gastado_usd, 6),
        "pool_reutilizado": pool_origen_id is not None,
        "pool_origen_consulta_id": pool_origen_id,
        "variantes": busqueda["variantes"],
        "pool": pool,
        "motores_usados": busqueda["motores_usados"],
        "motores_fallidos": busqueda["motores_fallidos"],
        "modelos_consejo_ok": modelos_consejo_ok,
        "modelos_reutilizados_agy": [r["modelo"] for r in respuestas_reutilizadas],
        "modelos_fallidos": modelos_fallidos,
        "modelos_omitidos": modelos_omitidos,
        "respuestas_consejo": respuestas_consejo,
        "modelo_sintetizador_usado": meta_sint.get("modelo_usado"),
        "sintetizador_respaldo_usado": bool(meta_sint.get("respaldo_usado", False)),
        "sintesis": sintesis["sintesis"],
        "acuerdos": sintesis["acuerdos"],
        "desacuerdos": sintesis["desacuerdos"],
        "afirmaciones_unicas": sintesis["afirmaciones_unicas"],
        "mejor_por_caso_de_uso": sintesis["mejor_por_caso_de_uso"],
        "conclusiones_por_modelo": sintesis["conclusiones_por_modelo"],
    }


def formatear_informe(resultado: Mapping[str, Any]) -> str:
    """Resumen legible en texto plano para stdout o respuesta de Telegram."""
    lineas = [
        (
            f"Consejo ({resultado.get('consulta_id', '?')}) | estado={resultado.get('estado', '?')} "
            f"| costo=US$ {float(resultado.get('costo_usd') or 0.0):.4f} "
            f"/ US$ {float(resultado.get('tope_usd') or TOPE_USD_CONSEJO):.2f}"
        )
    ]
    if resultado.get("motivo"):
        lineas.append(f"Motivo: {resultado['motivo']}")
    if resultado.get("modelos_omitidos"):
        lineas.append(_formatear_nota_omitidos(resultado["modelos_omitidos"]))
    if resultado.get("modelos_fallidos"):
        lineas.append(_formatear_nota_fallidos(resultado["modelos_fallidos"]))
    lineas.append(f"\nSintesis:\n{resultado.get('sintesis') or ''}")
    if resultado.get("acuerdos"):
        lineas.append("\nAcuerdos:")
        for item in resultado["acuerdos"]:
            lineas.append(f"- {item}")
    if resultado.get("desacuerdos"):
        lineas.append("\nDesacuerdos:")
        for item in resultado["desacuerdos"]:
            lineas.append(f"- {item}")
    if resultado.get("mejor_por_caso_de_uso"):
        lineas.append("\nMejor opcion por caso de uso:")
        for item in resultado["mejor_por_caso_de_uso"]:
            if isinstance(item, Mapping):
                caso = item.get("caso_de_uso", "")
                opcion = item.get("opcion", "")
                lineas.append(f"- {caso}: {opcion}")
            else:
                lineas.append(f"- {item}")
    if resultado.get("afirmaciones_unicas"):
        lineas.append("\nAfirmaciones de un solo modelo:")
        for item in resultado["afirmaciones_unicas"]:
            if isinstance(item, Mapping):
                lineas.append(f"- [{item.get('modelo', '?')}] {item.get('afirmacion', '')}")
            else:
                lineas.append(f"- {item}")
    return "\n".join(lineas)


def _main(argv: Sequence[str] | None = None) -> int:
    habilitar_utf8()
    parser = argparse.ArgumentParser(
        description="Modo consejo de investigador-ia (buscador multi-motor + consejo ciego + sintetizador)."
    )
    parser.add_argument(
        "pregunta",
        nargs="?",
        default="",
        help="Pregunta de investigacion a consultar en modo consejo",
    )
    parser.add_argument(
        "--tope-usd",
        type=float,
        default=None,
        help=f"Tope duro en USD (maximo {TOPE_USD_CONSEJO:.2f})",
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=None,
        help="Ruta alternativa al JSON de configuracion del consejo",
    )
    parser.add_argument(
        "--variantes",
        type=int,
        default=None,
        help=f"Cantidad de variantes de busqueda (1..4; default {NUM_VARIANTES_DEFECTO})",
    )
    parser.add_argument(
        "--presupuesto-busqueda",
        type=float,
        default=None,
        help=f"Presupuesto maximo para etapa de busqueda en USD (default {PRESUPUESTO_BUSQUEDA_DEFECTO:.2f})",
    )
    parser.add_argument(
        "--reusar-pool",
        type=str,
        default=None,
        metavar="CONSULTA_ID",
        help="Reutiliza el pool guardado de una consulta previa (omite variantes y busqueda)",
    )
    parser.add_argument(
        "--miembros",
        type=str,
        default=None,
        help="Lista separada por comas de motores/familias/modelos a ejecutar (p. ej. openrouter)",
    )
    parser.add_argument(
        "--reusar-respuestas-agy",
        action="store_true",
        help="Al reusar pool, reutiliza respuestas agy guardadas (o re-ejecuta las que falten)",
    )
    parser.add_argument(
        "--guardar-pool",
        action="store_true",
        help="Guarda el pool en logs/consejo/<consulta_id>.pool.json para reutilizacion futura",
    )
    parser.add_argument(
        "--salida",
        type=Path,
        default=None,
        metavar="RUTA",
        help="Guarda la salida CLI directamente en un archivo UTF-8 sin BOM",
    )
    parser.add_argument(
        "--texto",
        action="store_true",
        help="Imprimir resumen legible en lugar de JSON completo",
    )
    args = parser.parse_args(argv)

    kwargs_cli: dict[str, Any] = {"tope_usd": args.tope_usd, "ruta_config": args.config}
    if args.variantes is not None:
        kwargs_cli["num_variantes"] = args.variantes
    if args.presupuesto_busqueda is not None:
        kwargs_cli["presupuesto_busqueda_usd"] = args.presupuesto_busqueda
    if args.reusar_pool is not None:
        kwargs_cli["reusar_pool"] = args.reusar_pool
    if args.miembros is not None:
        kwargs_cli["miembros_seleccion"] = args.miembros
    if args.reusar_respuestas_agy:
        kwargs_cli["reusar_respuestas_agy"] = True
    if args.guardar_pool:
        kwargs_cli["guardar_pool"] = True

    resultado = ejecutar_consejo(args.pregunta, **kwargs_cli)
    salida_txt = (
        formatear_informe(resultado)
        if args.texto
        else json.dumps(resultado, ensure_ascii=False, indent=2)
    )
    if args.salida is not None:
        args.salida.parent.mkdir(parents=True, exist_ok=True)
        args.salida.write_text(salida_txt, encoding="utf-8")
    else:
        print(salida_txt)
    return 0


if __name__ == "__main__":
    sys.exit(_main())
