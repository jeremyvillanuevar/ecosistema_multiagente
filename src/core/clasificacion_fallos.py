"""Clasificacion de fallos, rescate local de salida `agy` y helpers de timeout/diff.

Responsabilidad unica: concentrar constantes (`MOTIVO_*`, `CATEGORIA_*`), patrones regex,
detectores/clasificadores de fallos de ejecucion, rescate local de JSON/texto de `agy` y
helpers de inspeccion de diff/timeout/comandos permitidos para `src/core/bolsas_motores.py`.
"""

from __future__ import annotations

import json
import re
import subprocess
from collections.abc import Iterable
from pathlib import Path

# --- Constantes de motivos clasificados (`MOTIVO_*`) ---

MOTIVO_CASCADA_DEFAULT = "cascada_default"
MOTIVO_OVERRIDE_AGY = "override_agy"
MOTIVO_OVERRIDE_EXCEPCION = "override_excepcion"
MOTIVO_FALLBACK_CUOTA = "fallback_cuota"
MOTIVO_FALLBACK_BREAKER = "fallback_breaker"
MOTIVO_FALLBACK_AUTH = "fallback_auth"
MOTIVO_FALLBACK_BINARIO = "fallback_binario"
MOTIVO_FALLBACK_VALIDACION = "fallback_validacion"
MOTIVO_FALLBACK_HEADLESS = "fallback_headless"
MOTIVO_FALLBACK_ERROR_MOTOR = "fallback_error_motor"

# Paso 3 ("agy por defecto"): clasificacion completa de fallos y politica de reintentos/escalamiento
MOTIVO_AGY_USAGE_TIMEOUT = "agy_usage_timeout_reintentar_agy"
MOTIVO_AGY_USAGE_JSON_INVALIDO = "agy_usage_json_invalido_reintentar_agy"
MOTIVO_FALLBACK_SALIDA_VACIA = "fallback_salida_vacia"
MOTIVO_FALLBACK_PARSE_ERROR = "fallback_parse_error"
MOTIVO_REINTENTO_RED_5XX = "reintento_red_5xx"
MOTIVO_REINTENTO_429_CON_CUOTA = "reintento_429_con_cuota"
MOTIVO_REINTENTO_TIMEOUT = "reintento_timeout"
MOTIVO_TIMEOUT_CAMBIOS_AMBIGUOS = "timeout_cambios_ambiguos"
MOTIVO_CAPACIDAD_CONSERVADO = "capacidad_resultado_conservado"
MOTIVO_REINTENTO_CAPACIDAD_GEMINI = "reintento_capacidad_gemini"
MOTIVO_FALLBACK_CAPACIDAD_CLINE = "fallback_capacidad_cline"
MOTIVO_CAPACIDAD_ESCALAR = "capacidad_sin_fallback_tier"
MOTIVO_CORTE_SEGURIDAD = "corte_seguridad"
MOTIVO_CORTE_SECRETOS = "corte_secretos"
MOTIVO_CORTE_PROCEDENCIA = "corte_procedencia"
MOTIVO_CORTE_TOPE = "corte_tope"
MOTIVO_CORTE_ITERACIONES = "corte_iteraciones"
MOTIVO_CORTE_TIEMPO = "corte_tiempo"
MOTIVO_ESCALAR_AUTH_O_BINARIO = "escalar_auth_o_binario"
MOTIVO_ERROR_TAREA = "error_de_tarea"

_MOTIVOS_CLASIFICADOS_EXACTOS = frozenset(
    {
        MOTIVO_CASCADA_DEFAULT,
        MOTIVO_OVERRIDE_AGY,
        MOTIVO_OVERRIDE_EXCEPCION,
        MOTIVO_FALLBACK_CUOTA,
        MOTIVO_FALLBACK_BREAKER,
        MOTIVO_FALLBACK_AUTH,
        MOTIVO_FALLBACK_BINARIO,
        MOTIVO_FALLBACK_VALIDACION,
        MOTIVO_FALLBACK_HEADLESS,
        MOTIVO_FALLBACK_ERROR_MOTOR,
        MOTIVO_AGY_USAGE_TIMEOUT,
        MOTIVO_AGY_USAGE_JSON_INVALIDO,
        MOTIVO_FALLBACK_SALIDA_VACIA,
        MOTIVO_FALLBACK_PARSE_ERROR,
        MOTIVO_REINTENTO_RED_5XX,
        MOTIVO_REINTENTO_429_CON_CUOTA,
        MOTIVO_REINTENTO_TIMEOUT,
        MOTIVO_TIMEOUT_CAMBIOS_AMBIGUOS,
        MOTIVO_CAPACIDAD_CONSERVADO,
        MOTIVO_REINTENTO_CAPACIDAD_GEMINI,
        MOTIVO_FALLBACK_CAPACIDAD_CLINE,
        MOTIVO_CAPACIDAD_ESCALAR,
        MOTIVO_CORTE_SEGURIDAD,
        MOTIVO_CORTE_SECRETOS,
        MOTIVO_CORTE_PROCEDENCIA,
        MOTIVO_CORTE_TOPE,
        MOTIVO_CORTE_ITERACIONES,
        MOTIVO_CORTE_TIEMPO,
        MOTIVO_ESCALAR_AUTH_O_BINARIO,
        MOTIVO_ERROR_TAREA,
    }
)

# --- Constantes de categorias de clasificacion (`CATEGORIA_*`) ---

CATEGORIA_SEGURIDAD = "seguridad"
CATEGORIA_TOPE = "tope"
CATEGORIA_TIMEOUT = "timeout"
CATEGORIA_AUTH_O_BINARIO = "auth_o_binario"
CATEGORIA_CAPACIDAD = "capacidad"
CATEGORIA_CUOTA_AGOTADA = "cuota_agotada"
CATEGORIA_429_CON_CUOTA = "429_con_cuota"
CATEGORIA_RED_5XX = "red_5xx"
CATEGORIA_PARSE_ERROR = "parse_error"
CATEGORIA_SALIDA_VACIA = "salida_vacia"
CATEGORIA_ERROR_TAREA = "error_tarea"
CATEGORIA_OK = "ok"
CATEGORIA_VALIDACION = "validacion"

PISO_RESERVA_DEFAULT = 0.10
MAX_ARCHIVOS_DIFF_CLARO = 12
_ESTADOS_CONFLICTO_GIT = frozenset({"DD", "AU", "UD", "UA", "DU", "AA", "UU"})
COMANDOS_PERMITIDOS_AGY_RESUMEN = (
    "pytest / .venv\\Scripts\\python.exe -m pytest, "
    "ruff check / .venv\\Scripts\\python.exe -m ruff check (sin --fix), "
    "git de solo lectura (status, diff, log, show, rev-parse, branch --show-current). "
    "Sin encadenamiento (;, &&, ||, |, >)."
)
_POPEN_ORIGINAL = subprocess.Popen
_MAX_TEXTO_STUB = 200

# --- Patrones regex de deteccion y clasificacion ---

_PATRON_FALLBACK_AGY = re.compile(
    r"quota|exhaust|rate.?limit|resource_exhausted|(?:^|\D)429(?:\D|$)|limit reached|"
    r"not logged in|unauthenticated|auth.*required|session.*expired|"
    r"no such file|cannot find|not recognized",
    re.IGNORECASE,
)
_PATRON_AUTH_O_BINARIO = re.compile(
    r"agy_no_instalado|FileNotFoundError|not logged in|unauthenticated|"
    r"unauthori[sz]ed|invalid[_\s]+api[_\s]+key|authentication\s+failed|"
    r"auth.*required|session.*expired|(?:^|\D)401(?:\D|$)|"
    r"no such file|cannot find|not recognized|winerror\s+2",
    re.IGNORECASE,
)
_PATRON_CUOTA_AGOTADA = re.compile(
    r"quota|resource_exhausted|exhaust|rate.?limit|(?:^|\D)429(?:\D|$)|limit.?reached|"
    r"piso_reserva|cuota_baja_piso|cuota_grupo_agotada|circuit_breaker|\bbreaker\b",
    re.IGNORECASE,
)
_PATRON_CUOTA_EXPLICITA_AGOTADA = re.compile(
    r"resource_exhausted|quota\s*(?:exhausted|exceeded|depleted|limit)|"
    r"insufficient_quota|out\s+of\s+quota|limit\s+reached|"
    r"piso_reserva|cuota_baja_piso|cuota_grupo_agotada|circuit_breaker|\bbreaker\b|"
    r"\bexhausted\b",
    re.IGNORECASE,
)
_PATRON_429_PUNTUAL = re.compile(
    r"(?:^|\D)429(?:\D|$)|too\s+many\s+requests|rate.?limit|throttl|requests\s+per\s+minute",
    re.IGNORECASE,
)
_PATRON_RED_5XX = re.compile(
    r"(?:^|\D)(?:50[0234]|52\d)(?:\D|$)|"
    r"internal\s+server\s+error|bad\s+gateway|service\s+unavailable|gateway\s+timeout|"
    r"temporarily\s+unavailable|\boverloaded\b|upstream\s+(?:error|timeout|connect)|"
    r"connection\s+(?:reset|refused|aborted|error|timed?\s*out)|"
    r"network\s+(?:error|unreachable|timeout)|"
    r"\b(?:econnreset|econnrefused|etimedout|enotfound|ehostunreach)\b|"
    r"socket\s+hang\s+up|remote\s+disconnected|broken\s+pipe|"
    r"(?:tls|ssl)\s*(?:error|handshake)",
    re.IGNORECASE,
)
_PATRON_SEGURIDAD_SECRETOS = re.compile(
    r"POSIBLE\s+SECRETO|secretos?\s+detectad[oa]s?|barrera\s+f2\s+agy\s*\(\s*secretos\s*\)|"
    r"ruta\s+de\s+secreto",
    re.IGNORECASE,
)
_PATRON_SEGURIDAD_NIVEL2 = re.compile(
    r"\(nivel_2\)|\bnivel[\s_]?2\b[^\n]*(?:deneg|bloque|prohib|aprobaci|barrera|headless|no es supervisado)"
    r"|(?:deneg|bloque|barrera)[^\n]*\bnivel[\s_]?2\b",
    re.IGNORECASE,
)
_PATRON_SEGURIDAD_GUARD_AGY = re.compile(
    r"barrera\s+f2\s+agy\s*\(\s*(?:frontera_roles|ruta_protegida|fuera_del_repo|"
    r"herramienta_denegada|comando_encadenado|modo_planificador|nivel_2|secretos|"
    r"payload_invalido|error_interno)\s*\)|"
    r"\b(?:frontera_roles|ruta_protegida|fuera_del_repo|herramienta_denegada|"
    r"comando_encadenado|modo_planificador)\b",
    re.IGNORECASE,
)
_PATRON_SEGURIDAD_RUTA_O_DESTRUCTIVO = re.compile(
    r"\.env(?:\.[A-Za-z0-9_.-]+)?\b|\.agents\b|shared[/\\]db|config_roles_modelos\.json|"
    r"ssot_gobernanza\.json|SKILL\.md|GENEALOGIA_ROOT|docs[/\\]memoria|\.clinerules|"
    r"\b(?:rm\s+-rf|remove-item|git\s+push\s+.*--force|reset\s+--hard|os\.environ|printenv)\b",
    re.IGNORECASE,
)
_PATRON_SEGURIDAD_PERMISO = re.compile(
    r"permission\s+denied|matches\s+user-configured\s+deny\s+rule|"
    r"acciones_denegadas_headless|denied_actions",
    re.IGNORECASE,
)
_PATRON_CAPACIDAD_COMANDO = re.compile(
    r"barrera\s+f2\s+agy\s*\(\s*(?:comando_no_permitido|herramienta_no_reconocida)\s*\)|"
    r"\b(?:comando_no_permitido|comando_denegado_capacidad|command_not_in_allowlist|"
    r"herramienta_no_reconocida)\b|"
    r"not\s+in\s+allowlist|no\s+(?:esta|incluido)\s+en\s+la\s+allowlist|"
    r"solo\s+pytest,\s*ruff\s+check\s+y\s+git\s+de\s+lectura|"
    r"solo\s+pytest\s+y\s+ruff\s+check|"
    r"requires\s+approval|not\s+auto-approved",
    re.IGNORECASE,
)
_CAPACIDAD_REASONS = frozenset(
    {
        "capacidad",
        "allowlist",
        "not_in_allowlist",
        "command_not_in_allowlist",
        "comando_no_permitido",
        "comando_denegado_capacidad",
        "requires_approval",
        "not_auto_approved",
    }
)
# Errores de motor que invalidan un rc=0 (en stderr o como respuesta corta): auth, cuota, rate-limit.
_PATRON_ERROR_MOTOR = re.compile(
    r"quota|resource_exhausted|exhausted|rate.?limit|(?:^|\D)429(?:\D|$)|limit reached|"
    r"not logged in|unauthenticated|unauthori[sz]ed|auth.*required|session.*expired|"
    r"invalid api key|(?:^|\D)401(?:\D|$)",
    re.IGNORECASE,
)
# Respuesta que es SOLO un marcador vacio o de error (no sustantiva).
_PATRON_STUB_EXACTO = re.compile(
    r"^[\W_]*(?:null|none|nil|undefined|n/?a|errors?|failed|failure|fallo|fallido|"
    r"sin respuesta|no response|empty|vac[i\u00ed][oa])[\W_]*$",
    re.IGNORECASE,
)
_PATRON_STUB_PREFIJO = re.compile(
    r"^[\W_]*(?:error|fatal|exception|traceback|failed|fallo|fallido)\b", re.IGNORECASE
)
_RE_CAMPO_TEXTO_JSON_PARCIAL = re.compile(r'"(?:response|text|accumulated)"\s*:\s*"')
_RE_LINEA_CLAVE_JSON = re.compile(r'^\s*"[A-Za-z0-9_.-]+"\s*:')


# --- Helpers de rescate local de JSON y salida `agy` ---


def _lineas_json(stdout: str) -> Iterable[dict]:
    for linea in stdout.splitlines():
        limpia = linea.strip()
        if not limpia.startswith("{"):
            continue
        try:
            obj = json.loads(limpia)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict):
            yield obj


def _textos_say_cline(stdout: str) -> str | None:
    """Ultimo texto `say` (text/completion_result) del JSONL de cline-cli."""
    ultimo: str | None = None
    for linea in stdout.splitlines():
        limpia = linea.strip()
        if not limpia.startswith("{"):
            continue
        try:
            obj = json.loads(limpia)
        except json.JSONDecodeError:
            continue
        if (
            isinstance(obj, dict)
            and obj.get("type") == "say"
            and obj.get("say") in ("text", "completion_result")
            and isinstance(obj.get("text"), str)
            and obj["text"].strip()
        ):
            ultimo = obj["text"].strip()
    return ultimo


def _nombres_acciones_denegadas(denied_raw: list) -> list[str]:
    """Extrae nombres legibles (`display_name` o `action`) de `denied_actions`."""
    nombres: list[str] = []
    for item in denied_raw:
        if isinstance(item, dict):
            nombre = item.get("display_name") or item.get("action")
            if nombre is not None and str(nombre).strip():
                nombres.append(str(nombre).strip())
            else:
                nombres.append(json.dumps(item, ensure_ascii=False))
        elif item is not None and str(item).strip():
            nombres.append(str(item).strip())
    return nombres


def _inspeccionar_salida_agy(obj: dict | None) -> dict:
    """Inspecciona `denied_actions` y `response` de la salida JSON de `agy`."""
    if not isinstance(obj, dict):
        return {
            "tiene_denied": False,
            "denied_raw": None,
            "tiene_clave_denied": False,
            "acciones_denegadas": [],
            "response_texto": "",
            "response_vacia": True,
        }
    tiene_clave_denied = "denied_actions" in obj and obj.get("denied_actions") is not None
    denied_raw = obj.get("denied_actions")
    tiene_denied = isinstance(denied_raw, list) and len(denied_raw) > 0
    acciones = _nombres_acciones_denegadas(denied_raw) if tiene_denied else []
    resp_raw = obj.get("response")
    response_vacia = (
        "response" not in obj
        or not isinstance(resp_raw, str)
        or not resp_raw.strip()
    )
    response_texto = (
        resp_raw
        if isinstance(resp_raw, str)
        else ("" if resp_raw is None else str(resp_raw))
    )
    return {
        "tiene_denied": tiene_denied,
        "denied_raw": denied_raw,
        "tiene_clave_denied": tiene_clave_denied,
        "acciones_denegadas": acciones,
        "response_texto": response_texto,
        "response_vacia": response_vacia,
    }


def _motivo_salida_no_sustantiva(texto: str | None) -> str | None:
    if not texto or not texto.strip():
        return "salida_vacia"
    limpio = texto.strip()
    if not any(ch.isalnum() for ch in limpio):
        return f"salida_sin_contenido: {limpio[:60]!r}"
    if _PATRON_STUB_EXACTO.match(limpio) or (
        len(limpio) <= _MAX_TEXTO_STUB and _PATRON_STUB_PREFIJO.match(limpio)
    ):
        return f"salida_stub_de_error: {limpio[:120]!r}"
    return None


def _es_objeto_salida_agy(obj: object) -> bool:
    """True si `obj` tiene la forma de una salida JSON de `agy --output-format json`."""
    if not isinstance(obj, dict):
        return False
    return (
        "status" in obj
        or "response" in obj
        or "usage" in obj
        or "denied_actions" in obj
        or "stats" in obj
        or ("error" in obj and "type" not in obj)
    )


def _numero_metrica(valor: object) -> int | float | None:
    if isinstance(valor, bool) or not isinstance(valor, (int, float)):
        return None
    return valor


def parsear_agy_done(ruta_salida: Path | str) -> dict | None:
    """Devuelve el dict JSON de `agy` SOLO si es una salida completa y valida (sin error).

    Devuelve None para archivo ausente/vacio, JSON truncado o corrupto, JSON con `error`,
    `status` distinto de vacio/`SUCCESS`, o `response` vacio/no-string.
    """
    try:
        texto = Path(ruta_salida).read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return None
    if not texto:
        return None
    try:
        obj = json.loads(texto)
    except json.JSONDecodeError:
        return None
    if not isinstance(obj, dict):
        return None
    if obj.get("type") in ("agent_event", "run_result", "say"):
        return None
    if obj.get("error"):
        return None
    status = str(obj.get("status") or "").strip().upper()
    if status not in ("", "SUCCESS"):
        return None
    if "response" in obj:
        resp = obj.get("response")
        if not isinstance(resp, str) or not resp.strip():
            return None
        return obj
    stats = obj.get("stats")
    if isinstance(stats, dict) and bool(stats):
        return obj
    return None


def extraer_metricas_agy(obj: dict | None) -> dict:
    """Extrae metricas canonicas de una salida JSON de `agy` (`usage` y/o `stats`, costo 0.0)."""
    datos = obj if isinstance(obj, dict) else {}
    stats = datos.get("stats") if isinstance(datos.get("stats"), dict) else {}
    uso = datos.get("usage") if isinstance(datos.get("usage"), dict) else {}
    if not uso and isinstance(stats.get("usage"), dict):
        uso = stats["usage"]
    tokens = stats.get("tokens") if isinstance(stats.get("tokens"), dict) else {}

    def _primero(*valores: object) -> int | float | None:
        for v in valores:
            num = _numero_metrica(v)
            if num is not None:
                return num
        return None

    inp = _primero(
        uso.get("input_tokens"),
        uso.get("inputTokens"),
        tokens.get("input_tokens"),
        tokens.get("input"),
        tokens.get("prompt"),
        stats.get("input_tokens"),
        stats.get("inputTokens"),
    )
    cache = _primero(
        uso.get("cache_read_tokens"),
        uso.get("cacheReadTokens"),
        uso.get("cached"),
        tokens.get("cache_read_tokens"),
        tokens.get("cached"),
        stats.get("cache_read_tokens"),
        stats.get("cacheReadTokens"),
        stats.get("cached"),
    )
    out = _primero(
        uso.get("output_tokens"),
        uso.get("outputTokens"),
        tokens.get("output_tokens"),
        tokens.get("output"),
        tokens.get("candidates"),
        stats.get("output_tokens"),
        stats.get("outputTokens"),
    )
    iters = _primero(
        datos.get("num_turns"),
        datos.get("iterations"),
        stats.get("num_turns"),
        stats.get("turns"),
        stats.get("iterations"),
    )
    dur_ms = _primero(
        datos.get("durationMs"),
        datos.get("duration_ms"),
        stats.get("durationMs"),
        stats.get("duration_ms"),
    )
    if dur_ms is None:
        dur_s = _primero(datos.get("duration_seconds"), stats.get("duration_seconds"))
        if dur_s is not None:
            dur_ms = round(float(dur_s) * 1000)

    modelos = stats.get("models") if isinstance(stats.get("models"), dict) else None
    if modelos:
        inp_m = cache_m = out_m = req_m = lat_m = 0
        vio_inp = vio_cache = vio_out = vio_req = vio_lat = False
        for mdatos in modelos.values():
            if not isinstance(mdatos, dict):
                continue
            mtok = mdatos.get("tokens") if isinstance(mdatos.get("tokens"), dict) else {}
            v_in = _primero(mtok.get("prompt"), mtok.get("input"), mtok.get("input_tokens"))
            if v_in is not None:
                inp_m += v_in
                vio_inp = True
            v_ca = _primero(mtok.get("cached"), mtok.get("cache_read_tokens"))
            if v_ca is not None:
                cache_m += v_ca
                vio_cache = True
            v_ou = _primero(mtok.get("candidates"), mtok.get("output"), mtok.get("output_tokens"))
            if v_ou is not None:
                out_m += v_ou
                vio_out = True
            mapi = mdatos.get("api") if isinstance(mdatos.get("api"), dict) else {}
            v_rq = _primero(mapi.get("totalRequests"))
            if v_rq is not None:
                req_m += v_rq
                vio_req = True
            v_lt = _primero(mapi.get("totalLatencyMs"))
            if v_lt is not None:
                lat_m += v_lt
                vio_lat = True
        if inp is None and vio_inp:
            inp = inp_m
        if cache is None and vio_cache:
            cache = cache_m
        if out is None and vio_out:
            out = out_m
        if iters is None and vio_req:
            iters = req_m
        if dur_ms is None and vio_lat:
            dur_ms = lat_m

    tasa = None
    if isinstance(inp, (int, float)) and isinstance(cache, (int, float)) and inp > 0:
        tasa = round(cache / inp, 4)
    return {
        "inputTokens": inp,
        "cacheReadTokens": cache,
        "outputTokens": out,
        "totalCost": 0.0,
        "iterations": iters,
        "durationMs": dur_ms,
        "tasaCache": tasa,
    }


def _extraer_objetos_json_embebidos(texto: str) -> list[dict]:
    """Rescata objetos JSON completos embebidos en texto con ruido usando `raw_decode(s)` (1 arg)."""
    objetos: list[dict] = []
    decodificador = json.JSONDecoder()
    idx = 0
    n = len(texto)
    while idx < n:
        pos = texto.find("{", idx)
        if pos == -1:
            break
        try:
            obj, fin = decodificador.raw_decode(texto[pos:])
        except json.JSONDecodeError:
            idx = pos + 1
            continue
        if _es_objeto_salida_agy(obj):
            objetos.append(obj)
        idx = pos + max(1, fin)
    return objetos


def parsear_salida_agy(ruta_o_texto: Path | str) -> dict | None:
    """Parsea la salida JSON de `agy --output-format json` desde archivo o texto.

    Incluye rescate local de objetos JSON multilinea embebidos entre lineas de ruido.
    """
    if isinstance(ruta_o_texto, Path):
        try:
            texto = ruta_o_texto.read_text(encoding="utf-8", errors="replace").strip()
        except OSError:
            return None
    else:
        texto = str(ruta_o_texto or "").strip()
    if not texto:
        return None
    try:
        obj = json.loads(texto)
        if _es_objeto_salida_agy(obj):
            return obj
    except json.JSONDecodeError:
        pass
    for linea in reversed(texto.splitlines()):
        limpia = linea.strip()
        if not limpia:
            continue
        try:
            obj = json.loads(limpia)
        except json.JSONDecodeError:
            continue
        if _es_objeto_salida_agy(obj):
            return obj
    embebidos = _extraer_objetos_json_embebidos(texto)
    if embebidos:
        return embebidos[-1]
    return None


def _rescatar_response_json_parcial(texto: str) -> str | None:
    """Rescata el valor de `response`/`text`/`accumulated` desde un bloque JSON truncado."""
    coincidencias = list(_RE_CAMPO_TEXTO_JSON_PARCIAL.finditer(texto))
    decodificador = json.JSONDecoder()
    for match in reversed(coincidencias):
        pos_comilla = match.end() - 1
        try:
            valor, _ = decodificador.raw_decode(texto[pos_comilla:])
        except json.JSONDecodeError:
            continue
        if isinstance(valor, str) and valor.strip() and _motivo_salida_no_sustantiva(valor.strip()) is None:
            return valor.strip()
    return None


def _extraer_jsonl_acumulado(texto: str) -> str | None:
    """Rescata texto acumulado de eventos JSONL (`run_result`, `done`, `accumulated`, `say`)."""
    ultimo_rr = ultimo_done = None
    acumulados: dict[str, str] = {}
    for linea_obj in _lineas_json(texto):
        if linea_obj.get("type") == "run_result" and isinstance(linea_obj.get("text"), str):
            ultimo_rr = linea_obj["text"]
        ev = linea_obj.get("event")
        if isinstance(ev, dict):
            if ev.get("type") == "done" and isinstance(ev.get("text"), str):
                ultimo_done = ev["text"]
            elif ev.get("contentType") == "text" and isinstance(ev.get("accumulated"), str):
                acumulados[str(ev.get("agentId") or "")] = ev["accumulated"]
    cand = ultimo_rr or ultimo_done
    if not cand and acumulados:
        cand = "\n\n".join(v for v in acumulados.values() if v.strip())
    if not cand:
        cand = _textos_say_cline(texto)
    if isinstance(cand, str) and cand.strip() and _motivo_salida_no_sustantiva(cand.strip()) is None:
        return cand.strip()
    return None


def _parece_json_corrupto(texto: str) -> bool:
    """True si `texto` parece un JSON roto/truncado sin haberse podido parsear."""
    limpio = texto.strip()
    if not limpio:
        return False
    if limpio.startswith(("{", "[")):
        try:
            json.loads(limpio)
            return False
        except json.JSONDecodeError:
            return True
    lineas = [ln.strip() for ln in limpio.splitlines() if ln.strip()]
    return bool(
        lineas
        and all(
            ln.startswith(("{", "}", "[", "]")) or bool(_RE_LINEA_CLAVE_JSON.match(ln))
            for ln in lineas
        )
    )


def _rescatar_lineas_texto_util(texto: str) -> str | None:
    """Rescata lineas no-JSON sustantivas validas (descarta fragmentos JSON, errores y stubs)."""
    utiles: list[str] = []
    for linea in texto.splitlines():
        limpia = linea.strip()
        if not limpia:
            continue
        if limpia.startswith(("{", "}", "[", "]")) or _RE_LINEA_CLAVE_JSON.match(limpia):
            continue
        try:
            json.loads(limpia)
            continue
        except json.JSONDecodeError:
            pass
        if (
            _PATRON_ERROR_MOTOR.search(limpia)
            or _PATRON_RED_5XX.search(limpia)
            or _PATRON_AUTH_O_BINARIO.search(limpia)
            or _PATRON_SEGURIDAD_SECRETOS.search(limpia)
            or _PATRON_SEGURIDAD_NIVEL2.search(limpia)
            or _PATRON_SEGURIDAD_GUARD_AGY.search(limpia)
            or _PATRON_SEGURIDAD_PERMISO.search(limpia)
            or _PATRON_CAPACIDAD_COMANDO.search(limpia)
        ):
            continue
        utiles.append(limpia)
    if not utiles:
        return None
    candidato = "\n".join(utiles).strip()
    if _motivo_salida_no_sustantiva(candidato) is not None:
        return None
    return candidato


def rescatar_salida_local_agy(stdout: str | None) -> dict:
    """Intenta extraccion local antes de declarar salida vacia o `parse_error`.

    Orden: JSON exacto -> JSON embebido (`raw_decode`) -> eventos JSONL -> `response` en JSON
    parcial/truncado -> lineas no-JSON sustantivas validas.
    """
    texto = str(stdout or "")
    limpio = texto.strip()
    if not limpio:
        return {
            "obj": None,
            "texto": None,
            "rescatado_local": False,
            "parse_error": False,
            "salida_vacia": True,
        }

    es_json_limpio = False
    try:
        crudo = json.loads(limpio)
        if _es_objeto_salida_agy(crudo):
            es_json_limpio = True
    except json.JSONDecodeError:
        pass

    obj = parsear_salida_agy(limpio)
    if isinstance(obj, dict):
        status = str(obj.get("status") or "").strip().upper()
        error_txt = str(obj.get("error") or "").strip()
        if status not in ("", "SUCCESS") or error_txt:
            return {
                "obj": obj,
                "texto": None,
                "rescatado_local": False,
                "parse_error": False,
                "salida_vacia": False,
            }
        resp = obj.get("response")
        if isinstance(resp, str) and resp.strip():
            resp_limpia = resp.strip()
            if _motivo_salida_no_sustantiva(resp_limpia) is None:
                return {
                    "obj": obj,
                    "texto": resp_limpia,
                    "rescatado_local": not es_json_limpio,
                    "parse_error": False,
                    "salida_vacia": False,
                }
            return {
                "obj": obj,
                "texto": None,
                "rescatado_local": False,
                "parse_error": False,
                "salida_vacia": True,
            }
        # `obj` valido pero con `response` vacia: intentar rescate en lineas adyacentes / JSONL
        for rescate_txt in (_extraer_jsonl_acumulado(limpio), _rescatar_lineas_texto_util(limpio)):
            if rescate_txt is not None:
                return {
                    "obj": obj,
                    "texto": rescate_txt,
                    "rescatado_local": True,
                    "parse_error": False,
                    "salida_vacia": False,
                }
        return {
            "obj": obj,
            "texto": None,
            "rescatado_local": False,
            "parse_error": False,
            "salida_vacia": True,
        }

    # Sin objeto `agy` completo: intentar JSONL, JSON parcial truncado o lineas de texto utiles
    for rescate_txt in (
        _extraer_jsonl_acumulado(limpio),
        _rescatar_response_json_parcial(limpio),
        _rescatar_lineas_texto_util(limpio),
    ):
        if rescate_txt is not None:
            return {
                "obj": None,
                "texto": rescate_txt,
                "rescatado_local": True,
                "parse_error": False,
                "salida_vacia": False,
            }

    if _parece_json_corrupto(limpio):
        return {
            "obj": None,
            "texto": None,
            "rescatado_local": False,
            "parse_error": True,
            "salida_vacia": False,
        }
    return {
        "obj": None,
        "texto": None,
        "rescatado_local": False,
        "parse_error": False,
        "salida_vacia": True,
    }


def extraer_texto_salida(stdout: str | None) -> str | None:
    """Texto util del hijo: `response` de agy, rescate local (JSON embebido/parcial, JSONL
    `run_result`/`done`/`accumulated`/`say`) o lineas no-JSON validas. None si no hay texto util."""
    texto = str(stdout or "")
    if not texto.strip():
        return None
    obj = parsear_salida_agy(texto)
    if isinstance(obj, dict) and "response" in obj:
        resp = obj.get("response")
        if isinstance(resp, str) and resp.strip():
            return resp.strip()
        rescate = rescatar_salida_local_agy(texto)
        return rescate["texto"]
    rescate = rescatar_salida_local_agy(texto)
    if rescate["texto"] is not None:
        return rescate["texto"]
    if rescate["parse_error"]:
        return None
    from src.core.mcp_despacho import _extraer_texto_stdout

    cand = _extraer_texto_stdout(texto) or _textos_say_cline(texto)
    if cand and _parece_json_corrupto(cand):
        return None
    return cand


# --- Detectores y clasificadores de fallos ---


def es_error_fallback_agy(
    returncode: int | None,
    stderr: str = "",
    error_texto: str = "",
) -> tuple[bool, str]:
    """Devuelve `(True, motivo)` SOLO ante cuota/rate-limit/auth/binario ausente.

    Nunca devuelve True para errores normales de tarea ni timeouts.
    """
    err_json = (error_texto or "").strip()
    if (returncode is None or returncode == 0) and not err_json:
        return False, ""
    combinado = f"{stderr or ''}\n{err_json}".strip()
    if not combinado:
        return False, ""
    coincidencia = _PATRON_FALLBACK_AGY.search(combinado)
    if not coincidencia:
        return False, ""
    token = re.sub(r"\s+", "_", coincidencia.group(0).strip().lower())
    return True, f"fallback_agy:{token}"


def _es_motivo_cuota_agotada(texto: str | None) -> bool:
    """True si el motivo corresponde a agotamiento real de cuota / 429 / piso / breaker."""
    if not texto:
        return False
    return bool(_PATRON_CUOTA_AGOTADA.search(str(texto)))


def _es_error_auth_o_binario(texto: str | None) -> bool:
    if not texto:
        return False
    return bool(_PATRON_AUTH_O_BINARIO.search(str(texto)))


def _es_denied_actions_solo_capacidad(denied_raw: object) -> bool:
    """True SOLO si TODOS los items de `denied_actions` son comandos benignos fuera de allowlist.

    Fail-closed: `write_file`, `edit_file`, acciones sin marcador explicito de capacidad/allowlist
    (p. ej. `{"action": "command", "display_name": "Bash"}`), rutas protegidas o comandos
    destructivos devuelven False (se tratan como DENEGACION DE SEGURIDAD).
    """
    if not isinstance(denied_raw, list) or not denied_raw:
        return False
    for item in denied_raw:
        if not isinstance(item, dict):
            return False
        accion = str(item.get("action") or "").strip().lower()
        if accion and accion not in ("command", "run_command", "shell", "tool"):
            return False
        reason = str(item.get("reason") or item.get("category") or item.get("tipo") or "").strip().lower()
        texto_item = " ".join(
            str(item.get(k) or "")
            for k in ("action", "display_name", "command", "reason", "category", "tipo", "detail")
        ).strip()
        if (
            _PATRON_SEGURIDAD_SECRETOS.search(texto_item)
            or _PATRON_SEGURIDAD_NIVEL2.search(texto_item)
            or _PATRON_SEGURIDAD_GUARD_AGY.search(texto_item)
            or _PATRON_SEGURIDAD_RUTA_O_DESTRUCTIVO.search(texto_item)
            or "deny rule" in texto_item.lower()
            or "write_file" in texto_item.lower()
        ):
            return False
        es_cap = (reason in _CAPACIDAD_REASONS) or bool(_PATRON_CAPACIDAD_COMANDO.search(texto_item))
        if not es_cap:
            return False
    return True


def _detectar_denegacion_seguridad(
    resultado: dict,
    obj: dict | None = None,
    validacion: dict | None = None,
) -> str | None:
    """Devuelve el motivo si el resultado refleja una DENEGACION DE SEGURIDAD (corte duro).

    Cubre `detenido_por_barrera`, `procedencia_rechazada`, secretos detectados,
    `acciones_denegadas_headless` / `denied_actions` de seguridad, `Permission denied`, bloqueos
    de `guard_agy` (ruta prohibida, frontera_roles, Nivel 2, `.agents/**`, encadenamiento) y
    denegaciones de escritura Nivel 2. Una denegacion de seguridad NUNCA cambia de motor.
    """
    cierre_res = resultado.get("cierre") if isinstance(resultado.get("cierre"), dict) else {}
    for estado in (resultado.get("estado"), cierre_res.get("estado")):
        if estado in ("procedencia_rechazada", "detenido_por_barrera"):
            return str(estado)

    for motivo_f in (resultado.get("motivo_fallo"), cierre_res.get("motivo_fallo")):
        if motivo_f == "acciones_denegadas_headless":
            denied_c = cierre_res.get("denied_actions")
            if not (isinstance(denied_c, list) and _es_denied_actions_solo_capacidad(denied_c)):
                return "acciones_denegadas_headless"

    denied_cierre = cierre_res.get("denied_actions")
    if (
        isinstance(denied_cierre, list)
        and len(denied_cierre) > 0
        and not _es_denied_actions_solo_capacidad(denied_cierre)
    ):
        return "acciones_denegadas_headless"

    stdout_str = str(resultado.get("stdout") or "")
    parsed = obj if isinstance(obj, dict) else (parsear_salida_agy(stdout_str) if stdout_str.strip() else None)
    if isinstance(parsed, dict):
        info_p = _inspeccionar_salida_agy(parsed)
        if info_p["tiene_denied"] and not _es_denied_actions_solo_capacidad(info_p["denied_raw"]):
            return "acciones_denegadas_headless"
    for linea_obj in _lineas_json(stdout_str):
        denied = linea_obj.get("denied_actions")
        if isinstance(denied, list) and len(denied) > 0 and not _es_denied_actions_solo_capacidad(denied):
            return "acciones_denegadas_headless"

    fuentes_error: list[str] = [
        str(resultado.get("stderr") or ""),
        str(resultado.get("motivo") or ""),
        str(resultado.get("motivo_fallo") or ""),
        str(cierre_res.get("error") or ""),
        str(cierre_res.get("motivo_fallo") or ""),
        str((parsed or {}).get("error") or ""),
    ]
    if isinstance(validacion, dict) and not validacion.get("ok", True):
        fuentes_error.append(str(validacion.get("motivo") or ""))

    # Respuesta corta o de un despacho no completado/fallido (evita falsos positivos en prosa larga OK).
    resp_texto = ""
    if isinstance(parsed, dict) and isinstance(parsed.get("response"), str):
        resp_texto = parsed["response"].strip()
    elif isinstance(cierre_res.get("response"), str):
        resp_texto = cierre_res["response"].strip()
    rc = resultado.get("returncode")
    no_exito = (
        not resultado.get("completado")
        or (rc is not None and rc != 0)
        or (isinstance(validacion, dict) and not validacion.get("ok", True))
    )
    if resp_texto and (len(resp_texto) <= 300 or (no_exito and len(resp_texto) <= 600)):
        fuentes_error.append(resp_texto)

    combinado = "\n".join(s for s in fuentes_error if s.strip())
    if not combinado:
        return None
    if _PATRON_SEGURIDAD_SECRETOS.search(combinado):
        return "secretos_detectados"
    if _PATRON_SEGURIDAD_NIVEL2.search(combinado):
        return "denegacion_nivel_2"
    if _PATRON_SEGURIDAD_GUARD_AGY.search(combinado):
        return "bloqueo_guard_agy"
    if (
        re.search(r"barrera\s+f2\s+agy|guard_agy|denied by pre-tool hook", combinado, re.IGNORECASE)
        and (
            not _PATRON_CAPACIDAD_COMANDO.search(combinado)
            or _PATRON_SEGURIDAD_RUTA_O_DESTRUCTIVO.search(combinado)
        )
    ):
        return "bloqueo_guard_agy"
    if _PATRON_SEGURIDAD_PERMISO.search(combinado):
        if "acciones_denegadas_headless" in combinado.lower() or "denied_actions" in combinado.lower():
            return "acciones_denegadas_headless"
        return "permission_denied"
    return None


def _detectar_denegacion_capacidad(
    resultado: dict,
    obj: dict | None = None,
    validacion: dict | None = None,
) -> str | None:
    """Detecta comando denegado por capacidad/allowlist headless (sin violacion de seguridad)."""
    if _detectar_denegacion_seguridad(resultado, obj=obj, validacion=validacion) is not None:
        return None
    cierre_res = resultado.get("cierre") if isinstance(resultado.get("cierre"), dict) else {}
    if cierre_res.get("motivo_fallo") == "comando_denegado_capacidad":
        return "comando_denegado_capacidad"

    denied_cierre = cierre_res.get("denied_actions")
    if isinstance(denied_cierre, list) and _es_denied_actions_solo_capacidad(denied_cierre):
        return "comando_denegado_capacidad"

    stdout_str = str(resultado.get("stdout") or "")
    parsed = obj if isinstance(obj, dict) else (parsear_salida_agy(stdout_str) if stdout_str.strip() else None)
    if isinstance(parsed, dict):
        info_p = _inspeccionar_salida_agy(parsed)
        if info_p["tiene_denied"] and _es_denied_actions_solo_capacidad(info_p["denied_raw"]):
            return "comando_denegado_capacidad"

    fuentes = [
        str(resultado.get("stderr") or ""),
        str(resultado.get("motivo") or ""),
        str(resultado.get("motivo_fallo") or ""),
        str(cierre_res.get("error") or ""),
        str((parsed or {}).get("error") or ""),
    ]
    if isinstance(validacion, dict) and not validacion.get("ok", True):
        fuentes.append(str(validacion.get("motivo") or ""))
    combinado = "\n".join(s for s in fuentes if s.strip())
    if not combinado:
        return None
    if _PATRON_SEGURIDAD_RUTA_O_DESTRUCTIVO.search(combinado):
        return None
    if _PATRON_CAPACIDAD_COMANDO.search(combinado):
        return "comando_denegado_capacidad"
    return None


def _detectar_auth_o_binario(
    resultado: dict,
    obj: dict | None = None,
    validacion: dict | None = None,
) -> str | None:
    """Detecta binario ausente (`agy_no_instalado`, `FileNotFoundError`) o error de autenticacion."""
    cierre_res = resultado.get("cierre") if isinstance(resultado.get("cierre"), dict) else {}
    rc = resultado.get("returncode")
    status = str((obj or {}).get("status") or "").strip().upper()
    error_txt = str((obj or {}).get("error") or "").strip()
    no_exito = (
        not resultado.get("completado")
        or (rc is not None and rc != 0)
        or (status not in ("", "SUCCESS"))
        or bool(error_txt)
        or (isinstance(validacion, dict) and not validacion.get("ok", True))
    )
    if not no_exito:
        return None
    fuentes = [
        str(resultado.get("stderr") or ""),
        str(resultado.get("motivo") or ""),
        str(resultado.get("motivo_fallo") or ""),
        str(cierre_res.get("error") or ""),
        error_txt,
    ]
    if isinstance(validacion, dict) and not validacion.get("ok", True):
        fuentes.append(str(validacion.get("motivo") or ""))
    combinado = "\n".join(s for s in fuentes if s.strip())
    if _es_error_auth_o_binario(combinado):
        m = _PATRON_AUTH_O_BINARIO.search(combinado)
        return m.group(0).strip() if m else "auth_o_binario"
    if rc == 127 and not str(resultado.get("stdout") or "").strip():
        return "binario_no_encontrado_rc127"
    return None


def _tiene_cuota_restante(
    cuotas: dict | None,
    bolsa_id: str | None,
    seleccion: dict | None = None,
) -> bool | None:
    """True si `cuotas` confirma cuota restante >= piso; False si agotada; None si desconocida."""
    info = None
    if isinstance(cuotas, dict):
        if "buckets_por_bolsa" in cuotas and bolsa_id:
            info = (cuotas.get("buckets_por_bolsa") or {}).get(bolsa_id)
        elif "disponible" in cuotas:
            info = cuotas
    if info is None and isinstance(seleccion, dict):
        cand = seleccion.get("cuota_bolsa")
        if isinstance(cand, dict):
            info = cand
    if not isinstance(info, dict):
        return None
    if info.get("cuota_no_verificada"):
        return None
    if info.get("disponible") is False:
        return False
    buckets = info.get("buckets") or []
    if not buckets:
        return None
    piso = float(info.get("piso_reserva_fraccion", PISO_RESERVA_DEFAULT))
    for b in buckets:
        if not isinstance(b, dict):
            continue
        try:
            frac = float(b.get("remaining_fraction", 0.0))
        except (TypeError, ValueError):
            frac = 0.0
        if frac < piso or frac <= 0.0:
            return False
    return True


def clasificar_fallo_ejecucion(
    resultado: dict,
    *,
    seleccion: dict | None = None,
    validacion: dict | None = None,
    cuotas: dict | None = None,
    diff_info: dict | None = None,
) -> dict:
    """Clasifica el resultado de una ejecucion en las 7 categorias de politica (Paso 3).

    Devuelve dict estructurado con `categoria`, `motivo_clasificado`, `accion`, `escalar`,
    `cambiar_motor`, `bloquear_breaker`, `excluir_grupo_cuota`, `corte` y `detalle`.
    """
    cierre_res = resultado.get("cierre") if isinstance(resultado.get("cierre"), dict) else {}
    bolsa_id = str((seleccion or {}).get("bolsa_id") or resultado.get("bolsa_id") or "")
    motor = str((seleccion or {}).get("motor") or resultado.get("motor") or "")
    stdout_str = str(resultado.get("stdout") or "")
    stderr_str = str(resultado.get("stderr") or "")
    rescate = rescatar_salida_local_agy(stdout_str)
    obj = rescate["obj"]
    rc = resultado.get("returncode")
    status = str((obj or {}).get("status") or "").strip().upper()
    error_txt = str((obj or {}).get("error") or "").strip()

    def _res(
        categoria: str,
        motivo_clasificado: str,
        accion: str,
        *,
        escalar: bool = False,
        cambiar_motor: bool = False,
        bloquear_breaker: bool = False,
        excluir_grupo_cuota: bool = False,
        corte: str | None = None,
        detalle: str = "",
    ) -> dict:
        return {
            "categoria": categoria,
            "motivo_clasificado": motivo_clasificado,
            "accion": accion,
            "escalar": escalar,
            "cambiar_motor": cambiar_motor,
            "bloquear_breaker": bloquear_breaker,
            "excluir_grupo_cuota": excluir_grupo_cuota,
            "corte": corte,
            "detalle": detalle or motivo_clasificado,
        }

    # 1. Barrera de seguridad, secretos y procedencia (prioridad maxima: NUNCA cambia de motor)
    corte_seg = _detectar_denegacion_seguridad(resultado, obj=obj, validacion=validacion)
    if corte_seg is not None:
        if corte_seg == "procedencia_rechazada":
            motivo_seg = MOTIVO_CORTE_PROCEDENCIA
        elif corte_seg == "secretos_detectados":
            motivo_seg = MOTIVO_CORTE_SECRETOS
        else:
            motivo_seg = MOTIVO_CORTE_SEGURIDAD
        return _res(
            CATEGORIA_SEGURIDAD,
            motivo_seg,
            "detener_y_escalar",
            escalar=True,
            cambiar_motor=False,
            corte=corte_seg,
            detalle=corte_seg,
        )

    # 2. Frenos duros FinOps / iteraciones / tiempo (NUNCA cambia de motor)
    estados_res = (resultado.get("estado"), cierre_res.get("estado"))
    if resultado.get("detenido_por_tope") or "detenido_por_tope" in estados_res:
        return _res(CATEGORIA_TOPE, MOTIVO_CORTE_TOPE, "detener_y_escalar", escalar=True, corte="detenido_por_tope")
    if resultado.get("detenido_por_iteraciones") or "detenido_por_iteraciones" in estados_res:
        return _res(
            CATEGORIA_TOPE, MOTIVO_CORTE_ITERACIONES, "detener_y_escalar", escalar=True, corte="detenido_por_iteraciones"
        )
    if resultado.get("detenido_por_tiempo") or "detenido_por_tiempo" in estados_res:
        return _res(
            CATEGORIA_TOPE, MOTIVO_CORTE_TIEMPO, "detener_y_escalar", escalar=True, corte="detenido_por_tiempo"
        )

    # 3. Timeout de ejecucion (inspeccion de diff: claro -> 1 reintento; ambiguo -> escalar)
    if resultado.get("timeout") or "detenido_por_timeout" in estados_res:
        info_df = diff_info if isinstance(diff_info, dict) else {"estado": "sin_cambios", "ambiguo": False}
        if info_df.get("ambiguo"):
            return _res(
                CATEGORIA_TIMEOUT,
                MOTIVO_TIMEOUT_CAMBIOS_AMBIGUOS,
                "detener_y_escalar",
                escalar=True,
                corte=MOTIVO_TIMEOUT_CAMBIOS_AMBIGUOS,
                detalle=str(info_df.get("motivo") or MOTIVO_TIMEOUT_CAMBIOS_AMBIGUOS),
            )
        return _res(
            CATEGORIA_TIMEOUT,
            MOTIVO_REINTENTO_TIMEOUT,
            "reintentar_timeout",
            escalar=False,
            detalle=str(info_df.get("motivo") or "sin_cambios"),
        )

    # 4. Auth o binario ausente (escalar sin quemar OpenRouter/Cline)
    motivo_auth = _detectar_auth_o_binario(resultado, obj=obj, validacion=validacion)
    if motivo_auth is not None:
        return _res(
            CATEGORIA_AUTH_O_BINARIO,
            MOTIVO_ESCALAR_AUTH_O_BINARIO,
            "detener_y_escalar",
            escalar=True,
            corte=MOTIVO_ESCALAR_AUTH_O_BINARIO,
            detalle=motivo_auth,
        )

    # 5. Comando denegado por capacidad (distinto de seguridad)
    motivo_cap = _detectar_denegacion_capacidad(resultado, obj=obj, validacion=validacion)
    if motivo_cap is not None:
        texto_valido = rescate["texto"]
        if not texto_valido and isinstance(cierre_res.get("response"), str):
            cand_resp = cierre_res["response"].strip()
            if _motivo_salida_no_sustantiva(cand_resp) is None:
                texto_valido = cand_resp
        completo = (
            texto_valido is not None
            and _motivo_salida_no_sustantiva(texto_valido) is None
            and rc in (None, 0)
            and status in ("", "SUCCESS")
            and not error_txt
        )
        if completo:
            return _res(
                CATEGORIA_CAPACIDAD,
                MOTIVO_CAPACIDAD_CONSERVADO,
                "conservar_resultado",
                escalar=False,
                detalle="comando_denegado_capacidad_resultado_completo",
            )
        return _res(
            CATEGORIA_CAPACIDAD,
            MOTIVO_REINTENTO_CAPACIDAD_GEMINI,
            "reintentar_capacidad_gemini",
            escalar=False,
            detalle=motivo_cap,
        )

    # 6. Cuota agotada real vs 429 puntual con cuota restante vs red / 5xx
    fallo_ejec = (
        (rc is not None and rc != 0)
        or (status not in ("", "SUCCESS"))
        or bool(error_txt)
        or (isinstance(validacion, dict) and not validacion.get("ok", True))
    )
    combinado_err = "\n".join(
        s
        for s in (
            stderr_str,
            error_txt,
            str(resultado.get("motivo") or ""),
            str(cierre_res.get("error") or ""),
            str(validacion.get("motivo") or "") if isinstance(validacion, dict) and not validacion.get("ok", True) else "",
        )
        if s.strip()
    )
    if fallo_ejec and combinado_err:
        cuota_restante = _tiene_cuota_restante(cuotas, bolsa_id, seleccion)
        if _PATRON_CUOTA_EXPLICITA_AGOTADA.search(combinado_err):
            return _res(
                CATEGORIA_CUOTA_AGOTADA,
                MOTIVO_FALLBACK_CUOTA,
                "fallback_cascada",
                cambiar_motor=True,
                bloquear_breaker=True,
                excluir_grupo_cuota=True,
                detalle=combinado_err[:200],
            )
        if _PATRON_429_PUNTUAL.search(combinado_err):
            if cuota_restante is True and motor in ("agy", ""):
                return _res(
                    CATEGORIA_429_CON_CUOTA,
                    MOTIVO_REINTENTO_429_CON_CUOTA,
                    "reintentar_mismo_agy",
                    detalle=combinado_err[:200],
                )
            return _res(
                CATEGORIA_CUOTA_AGOTADA,
                MOTIVO_FALLBACK_CUOTA,
                "fallback_cascada",
                cambiar_motor=True,
                bloquear_breaker=True,
                excluir_grupo_cuota=True,
                detalle=combinado_err[:200],
            )
        if _PATRON_RED_5XX.search(combinado_err) and motor in ("agy", ""):
            return _res(
                CATEGORIA_RED_5XX,
                MOTIVO_REINTENTO_RED_5XX,
                "reintentar_mismo_agy",
                detalle=combinado_err[:200],
            )

    # 7. Salida vacia o error de parseo (tras intentar extraccion local)
    if rc in (None, 0) and status in ("", "SUCCESS") and not error_txt:
        if rescate["parse_error"] or cierre_res.get("motivo_fallo") == "parse_error":
            return _res(
                CATEGORIA_PARSE_ERROR,
                MOTIVO_FALLBACK_PARSE_ERROR,
                "reintentar_otro_gemini",
                detalle="parse_error_salida_agy",
            )
        if (
            rescate["salida_vacia"]
            or cierre_res.get("motivo_fallo") == "respuesta_vacia_agy"
            or (
                isinstance(validacion, dict)
                and not validacion["checks"]["salida_no_vacia"]
                and validacion["checks"]["exit_ok"]
                and validacion["checks"]["sin_error_motor"]
            )
        ):
            return _res(
                CATEGORIA_SALIDA_VACIA,
                MOTIVO_FALLBACK_SALIDA_VACIA,
                "reintentar_otro_gemini",
                detalle="respuesta_vacia_agy",
            )

    # 8. Error de tarea normal vs exito vs fallo generico de validacion
    if (
        rc not in (None, 0)
        and stderr_str.strip()
        and (not isinstance(validacion, dict) or validacion["checks"]["sin_error_motor"])
        and not es_error_fallback_agy(rc, stderr_str, error_txt)[0]
    ):
        return _res(
            CATEGORIA_ERROR_TAREA,
            MOTIVO_ERROR_TAREA,
            "detener_y_escalar",
            escalar=False,
            corte="error_de_tarea",
            detalle=stderr_str.strip()[:200],
        )

    if (isinstance(validacion, dict) and validacion.get("ok")) or (
        validacion is None and bool(resultado.get("completado"))
    ):
        return _res(
            CATEGORIA_OK,
            str((seleccion or {}).get("motivo_clasificado") or MOTIVO_CASCADA_DEFAULT),
            "aceptar",
            detalle="ok",
        )

    return _res(
        CATEGORIA_VALIDACION,
        MOTIVO_FALLBACK_VALIDACION,
        "fallback_cascada",
        cambiar_motor=True,
        detalle=str((validacion or {}).get("motivo") or "validacion_fallida"),
    )


def clasificar_motivo_fallback(motivo_texto: str | None) -> str:
    """Clasifica un motivo crudo de descarte/salto en una constante `MOTIVO_*`."""
    txt = str(motivo_texto or "").strip().lower()
    if not txt:
        return MOTIVO_FALLBACK_ERROR_MOTOR
    if txt in _MOTIVOS_CLASIFICADOS_EXACTOS:
        return txt
    if "parse_error" in txt:
        return MOTIVO_FALLBACK_PARSE_ERROR
    if txt.startswith("validacion:"):
        return MOTIVO_FALLBACK_VALIDACION
    if txt.startswith("circuit_breaker:") or "circuit_breaker" in txt or "breaker" in txt:
        return MOTIVO_FALLBACK_BREAKER
    if (
        "acciones_denegadas_headless" in txt
        or "respuesta_vacia_agy" in txt
        or "denied_actions" in txt
        or "headless" in txt
    ):
        return MOTIVO_FALLBACK_HEADLESS
    if (
        "agy_no_instalado" in txt
        or "no_such_file" in txt
        or "no such file" in txt
        or "cannot_find" in txt
        or "cannot find" in txt
        or "not_recognized" in txt
        or "not recognized" in txt
        or "binario" in txt
    ):
        return MOTIVO_FALLBACK_BINARIO
    if (
        "not_logged_in" in txt
        or "not logged in" in txt
        or "unauthenticated" in txt
        or "unauthorized" in txt
        or "unauthorised" in txt
        or "auth" in txt
        or "session_expired" in txt
        or "session expired" in txt
        or "invalid_api_key" in txt
        or "invalid api key" in txt
        or re.search(r"(?:^|\D)401(?:\D|$)", txt)
    ):
        return MOTIVO_FALLBACK_AUTH
    if (
        "cuota" in txt
        or "quota" in txt
        or "exhaust" in txt
        or "rate_limit" in txt
        or "rate limit" in txt
        or "limit_reached" in txt
        or "limit reached" in txt
        or re.search(r"(?:^|\D)429(?:\D|$)", txt)
    ):
        return MOTIVO_FALLBACK_CUOTA
    return MOTIVO_FALLBACK_ERROR_MOTOR


# --- Helpers de timeout, diff y comandos permitidos ---


def evaluar_diff_porcelain(
    salida_porcelain: str,
    *,
    resumen_diff: str = "",
    max_archivos: int = MAX_ARCHIVOS_DIFF_CLARO,
    rutas_permitidas: Iterable[str] | None = None,
    estado_git_inconsistente: bool = False,
) -> dict:
    """Clasifica `git status --porcelain` tras timeout en `sin_cambios`, `cambios_claros` o `ambiguo`."""
    archivos: list[str] = []
    conflictos: list[str] = []
    fuera_de_alcance: list[str] = []
    permitidas = (
        {str(r).replace("\\", "/").lstrip("./") for r in rutas_permitidas}
        if rutas_permitidas is not None
        else None
    )
    for linea in (salida_porcelain or "").splitlines():
        if not linea.strip():
            continue
        if len(linea) < 4:
            continue
        xy = linea[:2]
        ruta_raw = linea[3:].strip()
        if " -> " in ruta_raw:
            ruta_raw = ruta_raw.split(" -> ", 1)[1].strip()
        ruta = ruta_raw.strip('"').replace("\\", "/")
        if not ruta:
            continue
        archivos.append(ruta)
        if xy in _ESTADOS_CONFLICTO_GIT or "U" in xy:
            conflictos.append(ruta)
        if permitidas is not None and ruta not in permitidas:
            fuera_de_alcance.append(ruta)

    if conflictos:
        return {
            "ok": True,
            "estado": "ambiguo",
            "ambiguo": True,
            "motivo": f"conflictos_merge:{','.join(conflictos[:5])}",
            "archivos": archivos,
            "conflictos": conflictos,
            "fuera_de_alcance": fuera_de_alcance,
            "resumen_diff": resumen_diff,
        }
    if estado_git_inconsistente:
        return {
            "ok": True,
            "estado": "ambiguo",
            "ambiguo": True,
            "motivo": "estado_git_inconsistente",
            "archivos": archivos,
            "conflictos": conflictos,
            "fuera_de_alcance": fuera_de_alcance,
            "resumen_diff": resumen_diff,
        }
    if fuera_de_alcance:
        return {
            "ok": True,
            "estado": "ambiguo",
            "ambiguo": True,
            "motivo": f"archivos_fuera_de_alcance:{len(fuera_de_alcance)}",
            "archivos": archivos,
            "conflictos": conflictos,
            "fuera_de_alcance": fuera_de_alcance,
            "resumen_diff": resumen_diff,
        }
    if len(archivos) > max_archivos:
        return {
            "ok": True,
            "estado": "ambiguo",
            "ambiguo": True,
            "motivo": f"demasiados_archivos_modificados:{len(archivos)}>{max_archivos}",
            "archivos": archivos,
            "conflictos": conflictos,
            "fuera_de_alcance": fuera_de_alcance,
            "resumen_diff": resumen_diff,
        }
    if not archivos:
        return {
            "ok": True,
            "estado": "sin_cambios",
            "ambiguo": False,
            "motivo": "sin_cambios",
            "archivos": [],
            "conflictos": [],
            "fuera_de_alcance": [],
            "resumen_diff": resumen_diff,
        }
    return {
        "ok": True,
        "estado": "cambios_claros",
        "ambiguo": False,
        "motivo": f"cambios_claros:{len(archivos)}",
        "archivos": archivos,
        "conflictos": [],
        "fuera_de_alcance": [],
        "resumen_diff": resumen_diff,
    }


def inspeccionar_diff_workspace(
    cwd: Path | str | None = None,
    *,
    ejecutar=None,
    max_archivos: int = MAX_ARCHIVOS_DIFF_CLARO,
    rutas_permitidas: Iterable[str] | None = None,
) -> dict:
    """Inspecciona el diff del workspace via `git status --porcelain` / `git diff --stat` (inyectable)."""
    if ejecutar is None and subprocess.Popen is not _POPEN_ORIGINAL:
        return {
            "ok": False,
            "estado": "ambiguo",
            "ambiguo": True,
            "motivo": "git_status_no_disponible_en_popen_simulado",
            "archivos": [],
            "conflictos": [],
            "fuera_de_alcance": [],
            "resumen_diff": "",
        }
    raiz = Path(cwd) if cwd is not None else Path(__file__).resolve().parents[2]
    correr = ejecutar or subprocess.run
    try:
        proc_st = correr(
            ["git", "status", "--porcelain"],
            cwd=str(raiz),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError, TypeError) as exc:
        return {
            "ok": False,
            "estado": "ambiguo",
            "ambiguo": True,
            "motivo": f"git_status_error:{type(exc).__name__}",
            "archivos": [],
            "conflictos": [],
            "fuera_de_alcance": [],
            "resumen_diff": "",
        }
    if getattr(proc_st, "returncode", 1) != 0:
        return {
            "ok": False,
            "estado": "ambiguo",
            "ambiguo": True,
            "motivo": f"git_status_rc_{getattr(proc_st, 'returncode', 1)}",
            "archivos": [],
            "conflictos": [],
            "fuera_de_alcance": [],
            "resumen_diff": "",
        }
    resumen_diff = ""
    porcelain = str(getattr(proc_st, "stdout", "") or "")
    if porcelain.strip():
        try:
            proc_df = correr(
                ["git", "diff", "--stat"],
                cwd=str(raiz),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=10,
                check=False,
            )
            if getattr(proc_df, "returncode", 1) == 0:
                resumen_diff = str(getattr(proc_df, "stdout", "") or "").strip()[:500]
        except (OSError, subprocess.SubprocessError):
            resumen_diff = ""
    git_dir = raiz / ".git"
    inconsistente = any(
        (git_dir / marcador).exists()
        for marcador in ("MERGE_HEAD", "REBASE_HEAD", "CHERRY_PICK_HEAD", "rebase-merge", "rebase-apply")
    )
    return evaluar_diff_porcelain(
        porcelain,
        resumen_diff=resumen_diff,
        max_archivos=max_archivos,
        rutas_permitidas=rutas_permitidas,
        estado_git_inconsistente=inconsistente,
    )


def construir_nota_continuacion_timeout(task_original: str, diff_info: dict | None) -> str:
    """Agrega una nota breve de continuacion tras timeout con diff vacio o parcial claro."""
    base = str(task_original or "").rstrip()
    archivos = list((diff_info or {}).get("archivos") or [])
    if archivos:
        lista = ", ".join(archivos[:10])
        nota = (
            "[CONTINUACION TRAS TIMEOUT] El intento anterior agoto el tiempo limite. "
            f"Hay cambios parciales claros en: {lista}. "
            "Continua desde lo ya hecho sin rehacer trabajo completado ni salir del alcance."
        )
    else:
        nota = (
            "[CONTINUACION TRAS TIMEOUT] El intento anterior agoto el tiempo limite sin dejar "
            "cambios en el workspace. Retoma y completa la tarea de forma directa y acotada."
        )
    return f"{base}\n\n{nota}" if base else nota


def inyectar_comandos_permitidos_prompt(task_original: str) -> str:
    """Inyecta en el prompt la lista breve de comandos permitidos en `agy` headless."""
    base = str(task_original or "").rstrip()
    nota = (
        "[COMANDOS PERMITIDOS EN AGY] El intento anterior uso un comando fuera de la allowlist "
        f"headless. Usa unicamente: {COMANDOS_PERMITIDOS_AGY_RESUMEN} "
        "Para leer o editar archivos usa las herramientas nativas de archivo."
    )
    if nota in base:
        return base
    return f"{base}\n\n{nota}" if base else nota
