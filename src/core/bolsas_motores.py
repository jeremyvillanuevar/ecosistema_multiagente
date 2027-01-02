"""Gestion multi-bolsa de motores y modelos (extensible a N bolsas) + circuit breaker.

Responsabilidad unica: resolver que motor/bolsa/modelo usa cada despacho segun
`src/core/config_bolsas_motores.json`, las cuotas en vivo de `agy usage --json` y el
circuit breaker persistente en `logs/agy_estado.json`, ademas de exponer su CLI de
administracion (`python -m src.core.bolsas_motores`).
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path

from src.core import contexto_workspace, politica_escritura_agy, presupuesto, roles_repo
from src.core.clasificacion_fallos import (  # noqa: F401
    _CAPACIDAD_REASONS,
    _ESTADOS_CONFLICTO_GIT,
    _MAX_TEXTO_STUB,
    _MOTIVOS_CLASIFICADOS_EXACTOS,
    _PATRON_429_PUNTUAL,
    _PATRON_AUTH_O_BINARIO,
    _PATRON_CAPACIDAD_COMANDO,
    _PATRON_CUOTA_AGOTADA,
    _PATRON_CUOTA_EXPLICITA_AGOTADA,
    _PATRON_ERROR_MOTOR,
    _PATRON_FALLBACK_AGY,
    _PATRON_RED_5XX,
    _PATRON_SEGURIDAD_GUARD_AGY,
    _PATRON_SEGURIDAD_NIVEL2,
    _PATRON_SEGURIDAD_PERMISO,
    _PATRON_SEGURIDAD_RUTA_O_DESTRUCTIVO,
    _PATRON_SEGURIDAD_SECRETOS,
    _PATRON_STUB_EXACTO,
    _PATRON_STUB_PREFIJO,
    _POPEN_ORIGINAL,
    _RE_CAMPO_TEXTO_JSON_PARCIAL,
    _RE_LINEA_CLAVE_JSON,
    CATEGORIA_429_CON_CUOTA,
    CATEGORIA_AUTH_O_BINARIO,
    CATEGORIA_CAPACIDAD,
    CATEGORIA_CUOTA_AGOTADA,
    CATEGORIA_ERROR_TAREA,
    CATEGORIA_OK,
    CATEGORIA_PARSE_ERROR,
    CATEGORIA_RED_5XX,
    CATEGORIA_SALIDA_VACIA,
    CATEGORIA_SEGURIDAD,
    CATEGORIA_TIMEOUT,
    CATEGORIA_TOPE,
    CATEGORIA_VALIDACION,
    COMANDOS_PERMITIDOS_AGY_RESUMEN,
    MAX_ARCHIVOS_DIFF_CLARO,
    MOTIVO_AGY_USAGE_JSON_INVALIDO,
    MOTIVO_AGY_USAGE_TIMEOUT,
    MOTIVO_CAPACIDAD_CONSERVADO,
    MOTIVO_CAPACIDAD_ESCALAR,
    MOTIVO_CASCADA_DEFAULT,
    MOTIVO_CORTE_ITERACIONES,
    MOTIVO_CORTE_PROCEDENCIA,
    MOTIVO_CORTE_SECRETOS,
    MOTIVO_CORTE_SEGURIDAD,
    MOTIVO_CORTE_TIEMPO,
    MOTIVO_CORTE_TOPE,
    MOTIVO_ERROR_TAREA,
    MOTIVO_ESCALAR_AUTH_O_BINARIO,
    MOTIVO_FALLBACK_AUTH,
    MOTIVO_FALLBACK_BINARIO,
    MOTIVO_FALLBACK_BREAKER,
    MOTIVO_FALLBACK_CAPACIDAD_CLINE,
    MOTIVO_FALLBACK_CUOTA,
    MOTIVO_FALLBACK_ERROR_MOTOR,
    MOTIVO_FALLBACK_HEADLESS,
    MOTIVO_FALLBACK_PARSE_ERROR,
    MOTIVO_FALLBACK_SALIDA_VACIA,
    MOTIVO_FALLBACK_VALIDACION,
    MOTIVO_OVERRIDE_AGY,
    MOTIVO_OVERRIDE_EXCEPCION,
    MOTIVO_REINTENTO_429_CON_CUOTA,
    MOTIVO_REINTENTO_CAPACIDAD_GEMINI,
    MOTIVO_REINTENTO_RED_5XX,
    MOTIVO_REINTENTO_TIMEOUT,
    MOTIVO_TIMEOUT_CAMBIOS_AMBIGUOS,
    PISO_RESERVA_DEFAULT,
    _detectar_auth_o_binario,
    _detectar_denegacion_capacidad,
    _detectar_denegacion_seguridad,
    _es_denied_actions_solo_capacidad,
    _es_error_auth_o_binario,
    _es_motivo_cuota_agotada,
    _extraer_jsonl_acumulado,
    _extraer_objetos_json_embebidos,
    _inspeccionar_salida_agy,
    _lineas_json,
    _motivo_salida_no_sustantiva,
    _nombres_acciones_denegadas,
    _parece_json_corrupto,
    _rescatar_lineas_texto_util,
    _rescatar_response_json_parcial,
    _textos_say_cline,
    _tiene_cuota_restante,
    clasificar_fallo_ejecucion,
    clasificar_motivo_fallback,
    construir_nota_continuacion_timeout,
    es_error_fallback_agy,
    evaluar_diff_porcelain,
    extraer_metricas_agy,
    extraer_texto_salida,
    inspeccionar_diff_workspace,
    inyectar_comandos_permitidos_prompt,
    parsear_salida_agy,
    rescatar_salida_local_agy,
)
from src.core.consola import habilitar_utf8
from src.core.cortacircuito import entorno_hijo
from src.core.gate_modelos import (
    ORIGEN_FORZADO,
    VEREDICTO_MATCH,
    VEREDICTO_MISMATCH,
    Procedencia,
    verificar_procedencia,
)
from src.core.ledger import ESTADOS_COMPLETADOS, anotar_despacho, ruta_logs_delegacion
from src.core.logging_config import get_logger
from src.core.tiempo_lima import ahora_lima

logger = get_logger("BolsasMotores")

RUTA_CONFIG_DEFAULT = Path(__file__).resolve().parent / "config_bolsas_motores.json"
ENV_CONFIG_BOLSAS = "ECOSISTEMA_CONFIG_BOLSAS"
ENV_AGY_ESTADO = "ECOSISTEMA_AGY_ESTADO"
ENV_POLITICA_MOTOR = "ECOSISTEMA_POLITICA_MOTOR"
ENV_MOTIVO_OVERRIDE = "ECOSISTEMA_MOTIVO_OVERRIDE"

POLITICA_CASCADA = "cascada"
POLITICA_SOLO_BOLSA = "solo-bolsa"
POLITICA_OPENROUTER = "openrouter"
POLITICAS_VALIDAS = (POLITICA_CASCADA, POLITICA_SOLO_BOLSA, POLITICA_OPENROUTER)

BACKOFF_TRANSITORIO_SEGUNDOS = 2.0
_dormir_backoff = time.sleep

MIN_LEN_MOTIVO_OVERRIDE = 5
MAX_LEN_MOTIVO_OVERRIDE = 200
_CAMPOS_TRAZA_MOTOR = (
    "politica",
    "motor",
    "bolsa_id",
    "model",
    "motivo_clasificado",
    "motivo_override",
    "fallback_desde",
    "intentos_motor",
)

TIMEOUT_CUOTAS_SEGUNDOS = 15
COOLDOWN_DEFAULT_MIN = 30


class BolsaNoDisponibleError(RuntimeError):
    """Ninguna bolsa elegible esta disponible para ejecutar el despacho (fail-closed)."""


class OverrideMotorBloqueadoError(BolsaNoDisponibleError):
    """Override que arranca en Cline/OpenRouter bloqueado sin motivo de excepcion aprobado."""


class ConfigBolsasError(ValueError):
    """`config_bolsas_motores.json` ausente o mal formado."""


def ruta_config(ruta: Path | str | None = None) -> Path:
    """Ruta del JSON de configuracion multi-bolsa."""
    if ruta is not None:
        return Path(ruta)
    return Path(os.environ.get(ENV_CONFIG_BOLSAS) or RUTA_CONFIG_DEFAULT)


def ruta_estado_breaker(ruta: Path | str | None = None) -> Path:
    """Ruta del circuit breaker persistente (`logs/agy_estado.json`, aislado por env)."""
    if ruta is not None:
        return Path(ruta)
    override = os.environ.get(ENV_AGY_ESTADO)
    if override:
        return Path(override)
    return ruta_logs_delegacion() / "agy_estado.json"


def _ahora_utc(ahora: datetime | None = None) -> datetime:
    if ahora is None:
        return datetime.now(UTC)
    if ahora.tzinfo is None:
        return ahora.replace(tzinfo=UTC)
    return ahora.astimezone(UTC)


def parsear_iso_utc(texto: str | None) -> datetime | None:
    """Convierte ISO-8601 (con o sin `Z`) a datetime UTC; None si es invalido."""
    if not texto or not isinstance(texto, str):
        return None
    limpio = texto.strip()
    if not limpio:
        return None
    if limpio.endswith("Z"):
        limpio = limpio[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(limpio)
    except ValueError:
        return None
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def formatear_utc_iso(dt: datetime) -> str:
    """ISO-8601 UTC compacto con sufijo `Z`."""
    return _ahora_utc(dt).strftime("%Y-%m-%dT%H:%M:%SZ")


def formatear_hora_lima(valor: str | datetime | None) -> str:
    """Formatea un timestamp UTC/ISO a hora de Lima (`America/Lima`) usando `tiempo_lima`."""
    if valor is None or valor == "":
        return "-"
    dt = valor if isinstance(valor, datetime) else parsear_iso_utc(str(valor))
    if dt is None:
        return str(valor)
    return ahora_lima(dt).strftime("%Y-%m-%d %H:%M:%S (Lima)")


def cargar_config(ruta: Path | str | None = None) -> dict:
    """Carga y valida lo minimo de `config_bolsas_motores.json`."""
    destino = ruta_config(ruta)
    try:
        datos = json.loads(destino.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ConfigBolsasError(f"No se pudo leer {destino}: {exc}") from exc
    if not isinstance(datos, dict) or not isinstance(datos.get("bolsas"), dict):
        raise ConfigBolsasError(f"{destino} sin bloque valido 'bolsas'")
    if not isinstance(datos.get("orden_cascada"), list):
        raise ConfigBolsasError(f"{destino} sin lista 'orden_cascada'")
    return datos


def guardar_config(config: dict, ruta: Path | str | None = None) -> Path:
    """Persiste `config_bolsas_motores.json` formateado en UTF-8."""
    destino = ruta_config(ruta)
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(json.dumps(config, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return destino


# --- Circuit breaker persistente (`logs/agy_estado.json`) ---


def cargar_estado_breaker(ruta: Path | str | None = None) -> dict[str, dict]:
    """Lee el estado persistente del breaker (solo lectura; nunca crea el archivo)."""
    destino = ruta_estado_breaker(ruta)
    if not destino.is_file():
        return {}
    try:
        crudo = json.loads(destino.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(crudo, dict):
        return {}
    if isinstance(crudo.get("bolsas"), dict) and "bloqueada_hasta_utc" not in crudo.get("bolsas", {}):
        crudo = crudo["bolsas"]
    return {
        str(k): dict(v)
        for k, v in crudo.items()
        if isinstance(v, dict) and v.get("bloqueada_hasta_utc")
    }


def _guardar_estado_breaker(estado: dict[str, dict], ruta: Path | str | None = None) -> Path:
    destino = ruta_estado_breaker(ruta)
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(json.dumps(estado, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return destino


def esta_bloqueada(
    bolsa_id: str,
    estado_breaker: dict[str, dict] | None = None,
    ahora_utc: datetime | None = None,
) -> tuple[bool, dict | None]:
    """True si `bolsa_id` tiene un bloqueo vigente (`bloqueada_hasta_utc > ahora_utc`)."""
    estado = cargar_estado_breaker() if estado_breaker is None else estado_breaker
    entrada = estado.get(bolsa_id)
    if not isinstance(entrada, dict):
        return False, None
    hasta = parsear_iso_utc(entrada.get("bloqueada_hasta_utc"))
    if hasta is None:
        return False, None
    if _ahora_utc(ahora_utc) >= hasta:
        return False, None  # Desbloqueo automatico al vencer el tiempo
    return True, entrada


def bloquear_bolsa(
    bolsa_id: str,
    motivo: str,
    *,
    hasta_utc: str | datetime | None = None,
    cooldown_min: int = COOLDOWN_DEFAULT_MIN,
    ahora_utc: datetime | None = None,
    ruta: Path | str | None = None,
) -> dict:
    """Registra o actualiza el bloqueo persistente de una bolsa en `agy_estado.json`."""
    ahora = _ahora_utc(ahora_utc)
    hasta = (
        hasta_utc
        if isinstance(hasta_utc, datetime)
        else parsear_iso_utc(hasta_utc) if isinstance(hasta_utc, str) else None
    )
    if hasta is not None:
        hasta = _ahora_utc(hasta)
    if hasta is None or hasta <= ahora:
        hasta = ahora + timedelta(minutes=max(1, int(cooldown_min)))

    estado = cargar_estado_breaker(ruta)
    # Limpia entradas ya vencidas al escribir para mantener compacto el archivo
    limpio = {
        k: v
        for k, v in estado.items()
        if (dt := parsear_iso_utc(v.get("bloqueada_hasta_utc"))) is not None and dt > ahora
    }
    registro = {
        "bloqueada_hasta_utc": formatear_utc_iso(hasta),
        "motivo": str(motivo),
        "actualizado_utc": formatear_utc_iso(ahora),
    }
    limpio[bolsa_id] = registro
    _guardar_estado_breaker(limpio, ruta)
    return registro


def reset_breaker(bolsa_id: str | None = None, *, ruta: Path | str | None = None) -> dict[str, dict]:
    """Limpia el bloqueo de `bolsa_id` o de todas las bolsas si `bolsa_id is None`."""
    if bolsa_id is None:
        _guardar_estado_breaker({}, ruta)
        return {}
    estado = cargar_estado_breaker(ruta)
    estado.pop(bolsa_id, None)
    _guardar_estado_breaker(estado, ruta)
    return estado


# --- Lectura de cuotas en vivo (`agy usage --json`) ---


def _evaluar_bolsa_en_grupos(bolsa_id: str, bolsa_cfg: dict, grupos: list[dict]) -> dict:
    grupo_nombre = bolsa_cfg.get("grupo_cuota")
    bucket_ids = list(bolsa_cfg.get("bucket_ids") or [])
    piso = float(bolsa_cfg.get("piso_reserva_fraccion", PISO_RESERVA_DEFAULT))

    buckets_hallados: list[dict] = []
    for grupo in grupos:
        if not isinstance(grupo, dict):
            continue
        if grupo_nombre and grupo.get("name") != grupo_nombre:
            continue
        for b in grupo.get("buckets") or []:
            if not isinstance(b, dict):
                continue
            bid = b.get("id")
            if not bucket_ids or bid in bucket_ids:
                buckets_hallados.append(b)
    # Si se declararon bucket_ids y el nombre del grupo no coincidio, buscar por id
    if not buckets_hallados and bucket_ids:
        for grupo in grupos:
            for b in (grupo.get("buckets") or []) if isinstance(grupo, dict) else []:
                if isinstance(b, dict) and b.get("id") in bucket_ids:
                    buckets_hallados.append(b)

    if not buckets_hallados:
        return {
            "disponible": False,
            "motivo": f"sin_datos_cuota:{grupo_nombre or bolsa_id}",
            "buckets": [],
            "piso_reserva_fraccion": piso,
            "reset_time_bloqueo": None,
        }

    bajos: list[tuple[str, float, str | None]] = []
    resumen_buckets: list[dict] = []
    for b in buckets_hallados:
        bid = str(b.get("id") or b.get("window") or "bucket")
        frac = b.get("remaining_fraction")
        reset_time = b.get("reset_time") or None
        try:
            frac_f = float(frac)
        except (TypeError, ValueError):
            frac_f = 0.0
        resumen_buckets.append(
            {
                "id": bid,
                "window": b.get("window"),
                "remaining_fraction": frac_f,
                "reset_time": reset_time,
            }
        )
        if frac_f < piso or frac_f <= 0.0:
            bajos.append((bid, frac_f, reset_time))

    if bajos:
        detalle = ", ".join(f"{bid}={frac:.2%}<{piso:.0%}" for bid, frac, _ in bajos)
        resets = [r for _, _, r in bajos if r]
        reset_bloqueo = max(resets, key=lambda r: parsear_iso_utc(r) or datetime.min.replace(tzinfo=UTC)) if resets else None
        return {
            "disponible": False,
            "motivo": f"cuota_baja_piso:{detalle}",
            "buckets": resumen_buckets,
            "piso_reserva_fraccion": piso,
            "reset_time_bloqueo": reset_bloqueo,
        }

    return {
        "disponible": True,
        "motivo": None,
        "buckets": resumen_buckets,
        "piso_reserva_fraccion": piso,
        "reset_time_bloqueo": None,
    }


def _resultado_cuotas_error(config: dict, motivo: str) -> dict:
    por_bolsa = {}
    for bolsa_id, cfg in (config.get("bolsas") or {}).items():
        if isinstance(cfg, dict) and cfg.get("motor") == "agy":
            por_bolsa[bolsa_id] = {
                "disponible": False,
                "motivo": motivo,
                "buckets": [],
                "piso_reserva_fraccion": float(cfg.get("piso_reserva_fraccion", PISO_RESERVA_DEFAULT)),
                "reset_time_bloqueo": None,
            }
    return {"ok": False, "error": motivo, "grupos": [], "buckets_por_bolsa": por_bolsa}


def _resultado_cuotas_no_verificadas(
    config: dict,
    motivo: str,
    *,
    error_original: str,
    intentos: int = 1,
) -> dict:
    """Devuelve bolsas `agy` disponibles con `cuota_no_verificada=True` para intentar `agy`."""
    por_bolsa = {}
    for bolsa_id, cfg in (config.get("bolsas") or {}).items():
        if isinstance(cfg, dict) and cfg.get("motor") == "agy":
            por_bolsa[bolsa_id] = {
                "disponible": True,
                "cuota_no_verificada": True,
                "motivo": motivo,
                "buckets": [],
                "piso_reserva_fraccion": float(cfg.get("piso_reserva_fraccion", PISO_RESERVA_DEFAULT)),
                "reset_time_bloqueo": None,
            }
    return {
        "ok": False,
        "error": motivo,
        "error_original": error_original,
        "cuota_no_verificada": True,
        "intentos_consulta": intentos,
        "grupos": [],
        "buckets_por_bolsa": por_bolsa,
    }


def leer_cuotas_agy(
    config: dict | None = None,
    *,
    agy_bin: str | None = None,
    ejecutar=None,
    timeout_s: int = TIMEOUT_CUOTAS_SEGUNDOS,
    reintentos_consulta: int = 1,
) -> dict:
    """Ejecuta `agy usage --json` (sin gastar tokens) y resume cuotas por cada bolsa `agy`.

    Ante `TimeoutExpired` o `JSONDecodeError`, reintenta `reintentos_consulta` veces (por defecto
    1 vez). Si sigue fallando por timeout o JSON invalido (NO por `agy_no_instalado` ni error de
    autenticacion), mantiene las bolsas `agy` como `disponible: True` con
    `cuota_no_verificada: True` para que `resolver_motor_rol` intente ejecutar `agy` igualmente.
    """
    cfg = cargar_config() if config is None else config
    binario = agy_bin or roles_repo.encontrar_agy()
    if not binario:
        return _resultado_cuotas_error(cfg, "agy_no_instalado")
    correr = ejecutar or subprocess.run
    total_intentos = max(1, int(reintentos_consulta) + 1)

    for intento in range(1, total_intentos + 1):
        try:
            proc = correr(
                [binario, "usage", "--json"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout_s,
                check=False,
            )
        except FileNotFoundError:
            return _resultado_cuotas_error(cfg, "agy_no_instalado")
        except subprocess.TimeoutExpired:
            if intento < total_intentos:
                continue
            return _resultado_cuotas_no_verificadas(
                cfg,
                MOTIVO_AGY_USAGE_TIMEOUT,
                error_original=f"agy_usage_timeout_{timeout_s}s",
                intentos=intento,
            )
        except OSError as exc:
            return _resultado_cuotas_error(cfg, f"agy_usage_oserror:{type(exc).__name__}")

        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout or "").strip()[:200]
            return _resultado_cuotas_error(cfg, f"agy_usage_rc_{proc.returncode}:{err}")

        try:
            datos = json.loads(proc.stdout or "")
        except json.JSONDecodeError:
            if intento < total_intentos:
                continue
            return _resultado_cuotas_no_verificadas(
                cfg,
                MOTIVO_AGY_USAGE_JSON_INVALIDO,
                error_original="agy_usage_json_invalido",
                intentos=intento,
            )

        if not isinstance(datos, dict) or str(datos.get("status", "")).upper() != "SUCCESS":
            err = str(datos.get("error") or datos.get("status") or "error") if isinstance(datos, dict) else "error"
            return _resultado_cuotas_error(cfg, f"agy_usage_error:{err[:160]}")

        grupos = (((datos.get("command") or {}).get("data") or {}).get("groups")) or []
        if not isinstance(grupos, list):
            grupos = []

        por_bolsa = {}
        for bolsa_id, bcfg in (cfg.get("bolsas") or {}).items():
            if isinstance(bcfg, dict) and bcfg.get("motor") == "agy":
                por_bolsa[bolsa_id] = _evaluar_bolsa_en_grupos(bolsa_id, bcfg, grupos)

        return {
            "ok": True,
            "error": None,
            "grupos": grupos,
            "buckets_por_bolsa": por_bolsa,
            "intentos_consulta": intento,
        }

    return _resultado_cuotas_error(cfg, "agy_usage_error:sin_intentos")


# --- Resolucion de bolsa / motor / modelo por rol ---


def _resolver_politica_efectiva(
    config: dict,
    *,
    bolsa_override: str | None,
    politica_override: str | None,
) -> str:
    if politica_override is not None:
        politica = str(politica_override).strip()
    elif bolsa_override is not None:
        politica = str(config.get("politica_activa") or POLITICA_CASCADA).strip()
    else:
        politica = str(
            os.environ.get(ENV_POLITICA_MOTOR)
            or config.get("politica_activa")
            or POLITICA_CASCADA
        ).strip()
    if politica not in POLITICAS_VALIDAS:
        raise ValueError(
            f"Politica de motor invalida: '{politica}' (validas: {', '.join(POLITICAS_VALIDAS)})"
        )
    return politica


def _orden_candidatas(
    config: dict,
    *,
    politica: str,
    bolsa_override: str | None,
) -> list[str]:
    bolsas = config.get("bolsas") or {}
    orden_base = [str(b) for b in config.get("orden_cascada") or []]
    objetivo = bolsa_override or config.get("bolsa_forzada")

    if politica == POLITICA_OPENROUTER:
        if "openrouter" in bolsas:
            return ["openrouter"]
        return [bid for bid in orden_base if (bolsas.get(bid) or {}).get("motor") == "cline"]

    if politica == POLITICA_SOLO_BOLSA:
        if not objetivo:
            raise ValueError("Politica 'solo-bolsa' requiere --bolsa o 'bolsa_forzada' configurada")
        if objetivo not in bolsas:
            raise ValueError(f"Bolsa desconocida: '{objetivo}' (disponibles: {sorted(bolsas)})")
        return [objetivo]

    # politica == "cascada"
    if objetivo is not None:
        if objetivo not in bolsas:
            raise ValueError(f"Bolsa desconocida: '{objetivo}' (disponibles: {sorted(bolsas)})")
        return [objetivo, *[b for b in orden_base if b != objetivo]]
    return orden_base


def _modelo_de_bolsa(
    bolsa_id: str,
    bolsa_cfg: dict,
    agent_id: str,
    model_ssot: str,
    modelo_override: str | None,
) -> str:
    permitidos = bolsa_cfg.get("modelos_permitidos")
    if modelo_override is not None:
        if isinstance(permitidos, list) and permitidos and modelo_override not in permitidos:
            raise ValueError(
                f"Modelo '{modelo_override}' no esta permitido en bolsa '{bolsa_id}'. "
                f"Permitidos: {permitidos}"
            )
        return str(modelo_override)

    if bolsa_cfg.get("fuente_modelo") == "ssot":
        return model_ssot
    por_rol = bolsa_cfg.get("modelos_por_rol") or {}
    if isinstance(por_rol, dict) and por_rol.get(agent_id):
        return str(por_rol[agent_id])
    if bolsa_cfg.get("modelo_default"):
        return str(bolsa_cfg["modelo_default"])
    return model_ssot


def _provider_de_bolsa(bolsa_cfg: dict, provider_ssot: str) -> str:
    if bolsa_cfg.get("provider"):
        return str(bolsa_cfg["provider"])
    if bolsa_cfg.get("motor") == "cline" or bolsa_cfg.get("fuente_modelo") == "ssot":
        return provider_ssot
    return str(bolsa_cfg.get("motor") or provider_ssot)


def _sanear_motivo_override(texto: str) -> str:
    """Redacta secretos, colapsa espacios y recorta a `MAX_LEN_MOTIVO_OVERRIDE`."""
    from src.core.qa_verificador import redactar_linea

    limpio = " ".join(str(texto).strip().split())
    return redactar_linea(limpio)[:MAX_LEN_MOTIVO_OVERRIDE]


def _pasos_candidatos(
    config: dict,
    *,
    politica: str,
    bolsa_override: str | None,
    tier: str | None = None,
) -> list[tuple[str, str | None]]:
    """Secuencia ordenada de pasos `(bolsa_id, modelo_paso)` segun politica y tier.

    Cuando `politica == 'cascada'`, no hay `bolsa_override` ni `bolsa_forzada`, y la
    configuracion declara `cascada_por_tier[tier]`, usa esa cascada por tier. Si la
    configuracion no define `cascada_por_tier` (p. ej. pruebas sinteticas antiguas),
    mantiene el comportamiento previo basado en `orden_cascada`.
    """
    cascada_tiers = config.get("cascada_por_tier")
    if (
        politica == POLITICA_CASCADA
        and bolsa_override is None
        and config.get("bolsa_forzada") is None
        and tier is not None
        and isinstance(cascada_tiers, dict)
        and tier in cascada_tiers
    ):
        pasos_raw = cascada_tiers.get(tier)
        if not isinstance(pasos_raw, list):
            raise ConfigBolsasError(f"cascada_por_tier['{tier}'] debe ser una lista de pasos")
        pasos: list[tuple[str, str | None]] = []
        for idx, item in enumerate(pasos_raw):
            if not isinstance(item, dict) or not item.get("bolsa"):
                raise ConfigBolsasError(
                    f"Paso {idx} invalido en cascada_por_tier['{tier}']: se esperaba {{'bolsa', 'modelo'}}"
                )
            mod = item.get("modelo")
            pasos.append((str(item["bolsa"]), None if mod is None else str(mod)))
        return pasos
    return [(bid, None) for bid in _orden_candidatas(config, politica=politica, bolsa_override=bolsa_override)]


def _normalizar_pasos_excluidos(
    pasos_excluidos: Iterable[tuple[str, str | None] | list | dict] | None,
) -> set[tuple[str, str | None]]:
    """Normaliza una coleccion de pasos excluidos a `set[(bolsa_id, model_o_none)]`."""
    resultado: set[tuple[str, str | None]] = set()
    for item in pasos_excluidos or ():
        if isinstance(item, dict) and item.get("bolsa_id"):
            mod = item.get("model")
            resultado.add((str(item["bolsa_id"]), None if mod is None else str(mod)))
        elif isinstance(item, (tuple, list)) and len(item) >= 2:
            mod = item[1]
            resultado.add((str(item[0]), None if mod is None else str(mod)))
    return resultado


def _esta_bloqueada_bolsa_o_grupo(
    bolsa_id: str,
    bcfg: dict,
    bolsas: dict,
    breaker: dict[str, dict],
    ahora: datetime,
) -> tuple[bool, str | None, dict | None]:
    """True si `bolsa_id` o cualquier otra bolsa del mismo `grupo_cuota` tiene breaker vigente."""
    bloqueada, info_b = esta_bloqueada(bolsa_id, breaker, ahora)
    if bloqueada and info_b is not None:
        return True, bolsa_id, info_b
    grupo = bcfg.get("grupo_cuota")
    if not grupo:
        return False, None, None
    for otro_id, otro_cfg in bolsas.items():
        if otro_id == bolsa_id or not isinstance(otro_cfg, dict):
            continue
        if otro_cfg.get("grupo_cuota") != grupo:
            continue
        bloq_otro, info_otro = esta_bloqueada(str(otro_id), breaker, ahora)
        if bloq_otro and info_otro is not None:
            return True, str(otro_id), info_otro
    return False, None, None


def _registrar_descarte(
    descartadas: list[dict[str, str]],
    bolsa_id: str,
    motivo: str,
    *,
    model: str | None = None,
) -> None:
    """Agrega un descarte evitando duplicados identicos para la misma bolsa/modelo."""
    for prev in descartadas:
        if prev.get("bolsa_id") == bolsa_id and prev.get("model") == model:
            return
    entrada: dict[str, str] = {"bolsa_id": bolsa_id, "motivo": motivo}
    if model is not None:
        entrada["model"] = model
    descartadas.append(entrada)


def _grupo_cuota_de_bolsa(
    bolsa_id: str,
    *,
    seleccion: dict | None = None,
    config: dict | None = None,
) -> str | None:
    """Resuelve el `grupo_cuota` de una bolsa (p. ej. `'Gemini Models'`), o None si no aplica."""
    if isinstance(seleccion, dict):
        if seleccion.get("bolsa_id") == bolsa_id and seleccion.get("grupo_cuota"):
            return str(seleccion["grupo_cuota"])
        for paso in seleccion.get("pasos_restantes") or ():
            if isinstance(paso, dict) and paso.get("bolsa_id") == bolsa_id and paso.get("grupo_cuota"):
                return str(paso["grupo_cuota"])
    cfg = config
    if cfg is None:
        try:
            cfg = cargar_config()
        except ConfigBolsasError:
            return None
    bcfg = (cfg.get("bolsas") or {}).get(bolsa_id)
    if isinstance(bcfg, dict) and bcfg.get("grupo_cuota"):
        return str(bcfg["grupo_cuota"])
    return None


def _pasos_restantes_de_seleccion(
    seleccion: dict,
    config: dict | None = None,
) -> list[tuple[str, str | None, str | None]]:
    """Extrae lista de `(bolsa_id, model_o_none, grupo_cuota_o_none)` restantes de `seleccion`."""
    crudos = (
        seleccion.get("pasos_restantes")
        if "pasos_restantes" in seleccion
        else seleccion.get("candidatas_restantes")
    )
    pasos: list[tuple[str, str | None, str | None]] = []
    for item in crudos or ():
        if isinstance(item, dict) and item.get("bolsa_id"):
            bid = str(item["bolsa_id"])
            mod = None if item.get("model") is None else str(item["model"])
            grp = item.get("grupo_cuota") or _grupo_cuota_de_bolsa(bid, config=config)
            pasos.append((bid, mod, str(grp) if grp else None))
        elif isinstance(item, (tuple, list)) and len(item) >= 2:
            bid = str(item[0])
            mod = None if item[1] is None else str(item[1])
            grp = _grupo_cuota_de_bolsa(bid, config=config)
            pasos.append((bid, mod, grp))
        elif isinstance(item, str) and item.strip():
            bid = item.strip()
            grp = _grupo_cuota_de_bolsa(bid, config=config)
            pasos.append((bid, None, grp))
    return pasos


def _es_override_arranque_cline(
    cfg: dict,
    *,
    politica: str,
    bolsa_override: str | None,
    candidatas: list[str],
    bolsas_excluidas: set[str],
    pasos_excluidos: set[tuple[str, str | None]] | None = None,
) -> bool:
    """True si la configuracion/override fuerza arrancar directamente en una bolsa `cline`."""
    bolsas = cfg.get("bolsas") or {}
    if politica == POLITICA_OPENROUTER:
        return True
    primera = candidatas[0] if candidatas else None
    if not primera or (bolsas.get(primera) or {}).get("motor") != "cline":
        return False
    if politica == POLITICA_SOLO_BOLSA:
        return True
    objetivo = bolsa_override or cfg.get("bolsa_forzada")
    return bool(objetivo == primera and not bolsas_excluidas and not pasos_excluidos)


def validar_override_motor(
    *,
    config: dict | None = None,
    bolsa_override: str | None = None,
    politica_override: str | None = None,
    motivo_override: str | None = None,
    bolsas_excluidas: Iterable[str] | None = None,
    pasos_excluidos: Iterable[tuple[str, str | None] | list | dict] | None = None,
    ruta_config_path: Path | str | None = None,
    loguear_warning: bool = True,
) -> tuple[bool, str | None]:
    """Valida si un override arranca en Cline/OpenRouter y exige `motivo_override` aprobado.

    Devuelve `(es_override_cline, motivo_saneado_o_none)`. Lanza `OverrideMotorBloqueadoError`
    cuando el arranque directo en `cline` no trae un motivo valido (>= 5 chars tras strip).
    """
    cfg = cargar_config(ruta_config_path) if config is None else config
    politica = _resolver_politica_efectiva(
        cfg, bolsa_override=bolsa_override, politica_override=politica_override
    )
    candidatas = _orden_candidatas(cfg, politica=politica, bolsa_override=bolsa_override)
    excluidas = set(bolsas_excluidas or ())
    pasos_excl = _normalizar_pasos_excluidos(pasos_excluidos)
    es_cline = _es_override_arranque_cline(
        cfg,
        politica=politica,
        bolsa_override=bolsa_override,
        candidatas=candidatas,
        bolsas_excluidas=excluidas,
        pasos_excluidos=pasos_excl,
    )
    if not es_cline:
        if motivo_override is not None and str(motivo_override).strip():
            return False, _sanear_motivo_override(motivo_override)
        return False, None

    crudo = os.environ.get(ENV_MOTIVO_OVERRIDE) if motivo_override is None else motivo_override
    limpio = " ".join(str(crudo).strip().split()) if crudo is not None else ""
    if len(limpio) < MIN_LEN_MOTIVO_OVERRIDE:
        bolsa_obj = candidatas[0] if candidatas else "openrouter"
        raise OverrideMotorBloqueadoError(
            f"Override bloqueado: arrancar directo en '{bolsa_obj}' (politica='{politica}') "
            "con motor Cline/OpenRouter requiere una excepcion aprobada. "
            f"Pasa --motivo-override \"<motivo >= {MIN_LEN_MOTIVO_OVERRIDE} chars>\" "
            f"o define {ENV_MOTIVO_OVERRIDE}."
        )
    saneado = _sanear_motivo_override(limpio)
    if loguear_warning:
        bolsa_obj = candidatas[0] if candidatas else "openrouter"
        logger.warning(
            f"Override a motor Cline/OpenRouter autorizado por excepcion "
            f"(politica={politica}, bolsa={bolsa_obj}): motivo='{saneado}'"
        )
    return True, saneado


def resolver_motor_rol(
    agent_id: str,
    bolsa_override: str | None = None,
    modelo_override: str | None = None,
    politica_override: str | None = None,
    *,
    motivo_override: str | None = None,
    motivo_fallback_previo: str | None = None,
    config: dict | None = None,
    cuotas: dict | None = None,
    estado_breaker: dict[str, dict] | None = None,
    ahora_utc: datetime | None = None,
    ruta_config_path: Path | str | None = None,
    ruta_breaker_path: Path | str | None = None,
    persistir_breaker: bool = False,
    agy_bin: str | None = None,
    ejecutar_cuotas=None,
    bolsas_excluidas: Iterable[str] | None = None,
    pasos_excluidos: Iterable[tuple[str, str | None] | list | dict] | None = None,
    grupos_cuota_excluidos: Iterable[str] | None = None,
) -> dict:
    """Resuelve bolsa, motor, provider y model para `agent_id` (fail-closed si el rol no existe)."""
    rol_norm = roles_repo.normalizar_rol(agent_id)
    provider_ssot, model_ssot, prioridad_ssot = roles_repo.resolver_modelo_rol(rol_norm)
    tier = roles_repo.resolver_tier_rol(rol_norm)

    cfg = cargar_config(ruta_config_path) if config is None else config
    bolsas = cfg.get("bolsas") or {}
    politica = _resolver_politica_efectiva(
        cfg, bolsa_override=bolsa_override, politica_override=politica_override
    )
    pasos_candidatos = _pasos_candidatos(
        cfg, politica=politica, bolsa_override=bolsa_override, tier=tier
    )
    excluidas = set(bolsas_excluidas or ())
    pasos_excl_set = _normalizar_pasos_excluidos(pasos_excluidos)
    grupos_excl_iniciales = {str(g) for g in (grupos_cuota_excluidos or ()) if g}
    grupos_excluidos = set(grupos_excl_iniciales)
    es_override_cline, motivo_ov_efectivo = validar_override_motor(
        config=cfg,
        bolsa_override=bolsa_override,
        politica_override=politica,
        motivo_override=motivo_override,
        bolsas_excluidas=excluidas,
        pasos_excluidos=pasos_excl_set,
    )
    breaker = cargar_estado_breaker(ruta_breaker_path) if estado_breaker is None else estado_breaker
    ahora = _ahora_utc(ahora_utc)
    cooldown_min = int(cfg.get("cooldown_sin_reset_min", COOLDOWN_DEFAULT_MIN))

    cuotas_cache = cuotas
    descartadas: list[dict[str, str]] = []
    descartadas_antes_sel: list[dict[str, str]] = []
    elegibles: list[tuple[str, dict, str, str, dict | None]] = []
    pasos_elegibles_vistos: set[tuple[str, str]] = set()
    override_modelo_aplicado = False
    error_auth_binario_agy: str | None = None

    for bolsa_id, modelo_paso in pasos_candidatos:
        bcfg = bolsas.get(bolsa_id)
        if not isinstance(bcfg, dict):
            _registrar_descarte(descartadas, bolsa_id, "bolsa_no_configurada")
            continue

        grupo_cuota = bcfg.get("grupo_cuota")
        if bolsa_id in excluidas:
            _registrar_descarte(descartadas, bolsa_id, "excluida_en_fallback")
            continue
        if grupo_cuota and str(grupo_cuota) in grupos_excluidos:
            _registrar_descarte(descartadas, bolsa_id, f"cuota_grupo_agotada:{grupo_cuota}")
            continue
        if not bcfg.get("habilitada", True):
            _registrar_descarte(descartadas, bolsa_id, "deshabilitada")
            continue

        bloqueada, _bolsa_brk, info_b = _esta_bloqueada_bolsa_o_grupo(
            bolsa_id, bcfg, bolsas, breaker, ahora
        )
        if bloqueada and info_b is not None:
            if grupo_cuota:
                grupos_excluidos.add(str(grupo_cuota))
            hasta_lima = formatear_hora_lima(info_b.get("bloqueada_hasta_utc"))
            _registrar_descarte(
                descartadas,
                bolsa_id,
                f"circuit_breaker:{info_b.get('motivo')} (hasta {hasta_lima})",
            )
            continue

        motor = str(bcfg.get("motor") or "")
        info_cuota_paso: dict | None = None
        if motor == "agy":
            if cuotas_cache is None:
                cuotas_cache = leer_cuotas_agy(cfg, agy_bin=agy_bin, ejecutar=ejecutar_cuotas)
            info_cuota = (cuotas_cache.get("buckets_por_bolsa") or {}).get(bolsa_id)
            if not info_cuota or not info_cuota.get("disponible"):
                motivo_c = (
                    (info_cuota or {}).get("motivo")
                    or cuotas_cache.get("error")
                    or "cuota_no_disponible"
                )
                if _es_error_auth_o_binario(str(motivo_c)):
                    error_auth_binario_agy = str(motivo_c)
                if grupo_cuota:
                    grupos_excluidos.add(str(grupo_cuota))
                _registrar_descarte(descartadas, bolsa_id, str(motivo_c))
                if persistir_breaker and str(motivo_c).startswith("cuota_baja_piso:"):
                    bloquear_bolsa(
                        bolsa_id,
                        str(motivo_c),
                        hasta_utc=(info_cuota or {}).get("reset_time_bloqueo"),
                        cooldown_min=cooldown_min,
                        ahora_utc=ahora,
                        ruta=ruta_breaker_path,
                    )
                continue
            info_cuota_paso = dict(info_cuota)

        usar_override_modelo = (
            modelo_override is not None
            and not override_modelo_aplicado
            and (bolsa_override is None or bolsa_override == bolsa_id)
            and (
                bcfg.get("fuente_modelo") != "ssot"
                or bolsa_override == bolsa_id
                or politica == POLITICA_OPENROUTER
            )
        )
        model_paso = _modelo_de_bolsa(
            bolsa_id,
            bcfg,
            rol_norm,
            model_ssot,
            modelo_override if usar_override_modelo else modelo_paso,
        )
        clave_paso = (bolsa_id, model_paso)
        if clave_paso in pasos_excl_set or (bolsa_id, None) in pasos_excl_set:
            _registrar_descarte(descartadas, bolsa_id, "excluida_en_fallback", model=model_paso)
            continue
        if clave_paso in pasos_elegibles_vistos:
            continue
        if usar_override_modelo:
            override_modelo_aplicado = True
        pasos_elegibles_vistos.add(clave_paso)

        motivo_sel = f"politica={politica}; tier={tier}; bolsa={bolsa_id}"
        if not elegibles:
            descartadas_antes_sel = list(descartadas)
            if descartadas:
                bolsas_desc = list(dict.fromkeys(d["bolsa_id"] for d in descartadas))
                motivo_sel += f"; tras_descartar={','.join(bolsas_desc)}"
        elegibles.append((bolsa_id, bcfg, model_paso, motivo_sel, info_cuota_paso))

    # Regla 7 (Paso 3): auth o binario ausente en `agy` escala y detiene sin quemar OpenRouter/Cline
    if (
        error_auth_binario_agy
        and not es_override_cline
        and (not elegibles or str(elegibles[0][1].get("motor") or "") == "cline")
    ):
        raise BolsaNoDisponibleError(
            f"{MOTIVO_ESCALAR_AUTH_O_BINARIO}: '{rol_norm}' (politica={politica}, tier={tier}) "
            f"no puede ejecutar agy ({error_auth_binario_agy}); se detiene sin cambiar a OpenRouter/Cline"
        )

    if not elegibles:
        detalle = "; ".join(f"{d['bolsa_id']}:{d['motivo']}" for d in descartadas) or "sin candidatas"
        raise BolsaNoDisponibleError(
            f"No hay bolsa disponible para '{rol_norm}' (politica={politica}, tier={tier}): {detalle}"
        )

    bolsa_sel, bcfg_sel, model_sel, motivo_sel, info_cuota_sel = elegibles[0]
    motor_sel = str(bcfg_sel.get("motor") or "")
    provider_sel = _provider_de_bolsa(bcfg_sel, provider_ssot)
    restantes = [bid for bid, _, _, _, _ in elegibles[1:]] if politica == POLITICA_CASCADA else []
    pasos_restantes = (
        [
            {"bolsa_id": bid, "model": mod, "grupo_cuota": bcfg.get("grupo_cuota")}
            for bid, bcfg, mod, _, _ in elegibles[1:]
        ]
        if politica == POLITICA_CASCADA
        else []
    )

    if es_override_cline:
        motivo_clasificado = MOTIVO_OVERRIDE_EXCEPCION
        motivo_detalle = motivo_ov_efectivo or motivo_sel
    elif (
        descartadas_antes_sel
        or excluidas
        or pasos_excl_set
        or grupos_excl_iniciales
        or motivo_fallback_previo
    ):
        descartadas_reales = [
            d
            for d in descartadas_antes_sel
            if d.get("motivo") not in ("excluida_en_fallback", "deshabilitada")
        ]
        if motivo_fallback_previo and str(motivo_fallback_previo).strip().lower() in _MOTIVOS_CLASIFICADOS_EXACTOS:
            motivo_crudo = str(motivo_fallback_previo)
        elif descartadas_reales:
            motivo_crudo = str(descartadas_reales[-1]["motivo"])
        elif motivo_fallback_previo:
            motivo_crudo = str(motivo_fallback_previo)
        elif descartadas_antes_sel:
            motivo_crudo = str(descartadas_antes_sel[-1]["motivo"])
        else:
            motivo_crudo = ""
        motivo_clasificado = clasificar_motivo_fallback(motivo_crudo)
        motivo_detalle = motivo_crudo or motivo_sel
    elif motor_sel == "agy" and (
        bolsa_override is not None
        or modelo_override is not None
        or politica == POLITICA_SOLO_BOLSA
        or cfg.get("bolsa_forzada") is not None
    ):
        motivo_clasificado = MOTIVO_OVERRIDE_AGY
        motivo_detalle = motivo_sel
    elif isinstance(info_cuota_sel, dict) and info_cuota_sel.get("cuota_no_verificada"):
        motivo_clasificado = str(info_cuota_sel.get("motivo") or MOTIVO_AGY_USAGE_TIMEOUT)
        motivo_detalle = motivo_clasificado
    else:
        motivo_clasificado = MOTIVO_CASCADA_DEFAULT
        motivo_detalle = motivo_sel

    seleccion = {
        "agent_id": rol_norm,
        "tier": tier,
        "bolsa_id": bolsa_sel,
        "grupo_cuota": bcfg_sel.get("grupo_cuota"),
        "motor": motor_sel,
        "provider": provider_sel,
        "model": model_sel,
        "prioridad": prioridad_ssot,
        "modo_permisos": bcfg_sel.get("modo_permisos"),
        "settings_agy": (
            bcfg_sel.get("permisos_headless_agy") or cfg.get("permisos_headless_agy")
            if motor_sel == "agy"
            else None
        ),
        "politica": politica,
        "validar_cada_paso": bool(cfg.get("validar_cada_paso", False)),
        "motivo_seleccion": motivo_sel,
        "motivo_clasificado": motivo_clasificado,
        "motivo_detalle": motivo_detalle,
        "motivo_override": motivo_ov_efectivo,
        "bolsas_descartadas": descartadas,
        "candidatas_restantes": restantes,
        "pasos_restantes": pasos_restantes,
    }
    if isinstance(info_cuota_sel, dict):
        seleccion["cuota_bolsa"] = info_cuota_sel
        if info_cuota_sel.get("cuota_no_verificada"):
            seleccion["cuota_no_verificada"] = True
    return seleccion


def resolver_modelo_agy_para_rol(
    agent_id: str = "documentador",
    *,
    config: dict | None = None,
    ruta_config_path: Path | str | None = None,
) -> str:
    """Resuelve el slug de modelo `agy` para `agent_id` leyendo solo `config_bolsas_motores.json`."""
    rol = roles_repo.normalizar_rol(agent_id)
    cfg = cargar_config(ruta_config_path) if config is None else config
    bolsas = cfg.get("bolsas") or {}
    orden = list(cfg.get("orden_cascada") or [])
    forzada = cfg.get("bolsa_forzada")
    if forzada and forzada in bolsas:
        orden = [forzada, *[b for b in orden if b != forzada]]
    for bid in orden:
        bcfg = bolsas.get(bid)
        if isinstance(bcfg, dict) and bcfg.get("motor") == "agy" and bcfg.get("habilitada", True):
            por_rol = bcfg.get("modelos_por_rol") or {}
            if isinstance(por_rol, dict) and por_rol.get(rol):
                return str(por_rol[rol])
            if bcfg.get("modelo_default"):
                return str(bcfg["modelo_default"])
    return "gemini-4-neon-medium"


# --- Helpers de ejecucion, traduccion JSON y trazabilidad para runner/cierre ---


def entorno_sin_openrouter(env: dict[str, str]) -> dict[str, str]:
    """Devuelve copia de `env` eliminando llaves OpenRouter y proposito heredado."""
    return {
        k: v
        for k, v in env.items()
        if "OPENROUTER" not in k.upper() and k != "ECOSISTEMA_PROPOSITO_LLAVE"
    }


def metricas_de_agy(obj: dict | None) -> dict:
    """Traduce `usage`, `stats`, `num_turns` y duracion de `agy` al formato del ledger/cierre."""
    return extraer_metricas_agy(obj)


def registrar_procedencia_bolsa(seleccion: dict, registrar_fn) -> None:
    """Registra la procedencia al lanzar segun el motor de la bolsa resuelta."""
    agent_id = seleccion["agent_id"]
    model = seleccion["model"]
    provider = seleccion["provider"]
    if seleccion.get("motor") == "cline" and provider == "openrouter":
        registrar_fn(verificar_procedencia(agent_id, model, provider))
        return
    registrar_fn(
        Procedencia(
            rol=agent_id,
            modelo_declarado=model,
            modelo_real=model,
            provider_declarado=provider,
            provider_real=provider,
            prioridad=seleccion.get("prioridad"),
            veredicto=VEREDICTO_MATCH,
            ok=True,
            ts=datetime.now(UTC).isoformat(),
            origen=ORIGEN_FORZADO,
        )
    )


_MOTIVOS_FALLO_HEADLESS_AGY = (
    "acciones_denegadas_headless",
    "respuesta_vacia_agy",
    "parse_error",
    "comando_denegado_capacidad",
)


def construir_cierre_agy(
    ruta_salida: Path,
    meta: dict,
    returncode: int | None = None,
) -> tuple[dict, dict, Procedencia]:
    """Construye `(cierre, metricas, procedencia)` para una ejecucion `agy`."""
    try:
        texto_crudo = ruta_salida.read_text(encoding="utf-8", errors="replace")
    except OSError:
        texto_crudo = ""
    rescate = rescatar_salida_local_agy(texto_crudo)
    obj = rescate["obj"]
    metricas = metricas_de_agy(obj)
    info_salida = _inspeccionar_salida_agy(obj)
    status = str((obj or {}).get("status") or "").strip().upper()
    error_txt = str((obj or {}).get("error") or "").strip()
    if returncode is not None:
        exito = (returncode == 0) and (status in ("", "SUCCESS")) and not error_txt
    else:
        tiene_payload_agy = isinstance(obj, dict) and (
            not info_salida["response_vacia"]
            or (isinstance(obj.get("stats"), dict) and bool(obj.get("stats")))
        )
        exito = (
            ((status == "SUCCESS") or (status == "" and tiene_payload_agy))
            and not error_txt
        )

    modelo_bolsa = str(meta.get("model") or "")
    modelo_resp = (obj or {}).get("model")
    modelo_real = str(modelo_resp).strip() if isinstance(modelo_resp, str) and modelo_resp.strip() else modelo_bolsa
    coincide = (not modelo_bolsa) or (modelo_real.casefold() == modelo_bolsa.casefold())
    veredicto = VEREDICTO_MATCH if coincide else VEREDICTO_MISMATCH
    proc = Procedencia(
        rol=meta["agent_id"],
        modelo_declarado=modelo_bolsa or None,
        modelo_real=modelo_real,
        provider_declarado="agy",
        provider_real="agy",
        prioridad=meta.get("prioridad"),
        veredicto=veredicto,
        ok=coincide,
        ts=datetime.now(UTC).isoformat(),
        origen=ORIGEN_FORZADO,
    )
    motivo_fallo: str | None = None
    motivo_clasificado_cierre: str | None = None
    response_final = info_salida["response_texto"]
    rescate_local = False

    if veredicto == VEREDICTO_MISMATCH:
        estado, verificado = "procedencia_rechazada", False
        motivo_clasificado_cierre = MOTIVO_CORTE_PROCEDENCIA
    elif info_salida["tiene_denied"]:
        if _es_denied_actions_solo_capacidad(info_salida["denied_raw"]):
            texto_cap = rescate["texto"] or (
                response_final.strip()
                if response_final.strip() and _motivo_salida_no_sustantiva(response_final.strip()) is None
                else None
            )
            if exito and texto_cap:
                estado, verificado = "completado", True
                response_final = texto_cap
                motivo_clasificado_cierre = MOTIVO_CAPACIDAD_CONSERVADO
            else:
                estado, verificado = "fallido", False
                motivo_fallo = "comando_denegado_capacidad"
                motivo_clasificado_cierre = MOTIVO_REINTENTO_CAPACIDAD_GEMINI
        else:
            estado, verificado = "fallido", False
            motivo_fallo = "acciones_denegadas_headless"
            motivo_clasificado_cierre = MOTIVO_CORTE_SEGURIDAD
    elif (isinstance(obj, dict) and not error_txt and info_salida["response_vacia"]) or (
        obj is None and exito
    ):
        if exito and rescate["rescatado_local"] and rescate["texto"]:
            estado, verificado = "completado", True
            response_final = rescate["texto"]
            rescate_local = True
        elif rescate["parse_error"]:
            estado, verificado = "fallido", False
            motivo_fallo = "parse_error"
            motivo_clasificado_cierre = MOTIVO_FALLBACK_PARSE_ERROR
        else:
            estado, verificado = "fallido", False
            motivo_fallo = "respuesta_vacia_agy"
    elif exito:
        estado, verificado = "completado", True
    else:
        estado, verificado = "fallido", False

    cierre = {
        "estado": estado,
        "agent_id": meta["agent_id"],
        "clave": meta["clave"],
        "motor": "agy",
        "bolsa_id": meta.get("bolsa_id") or "agy",
        "model": modelo_bolsa,
        "costo_usd": 0.0,
        "costo_openrouter_usd": 0.0,
        "modelo_declarado": proc.modelo_declarado,
        "modelo_cline": proc.modelo_real or None,
        "provider_cline": proc.provider_real,
        "procedencia": proc.veredicto,
        "origen_procedencia": "agy_bolsa",
        "verificado": verificado,
        "response": response_final,
        **metricas,
    }
    if rescate_local:
        cierre["rescate_local"] = True
    if info_salida["tiene_clave_denied"]:
        cierre["denied_actions"] = info_salida["denied_raw"]
    if motivo_fallo is not None:
        cierre["motivo_fallo"] = motivo_fallo
    if info_salida["acciones_denegadas"]:
        cierre["acciones_denegadas"] = info_salida["acciones_denegadas"]
    if meta.get("fallback_desde"):
        cierre["fallback_desde"] = meta["fallback_desde"]
    for campo in ("politica", "motivo_clasificado", "motivo_override", "intentos_motor"):
        if meta.get(campo) is not None:
            cierre[campo] = meta[campo]
    if motivo_clasificado_cierre is not None:
        cierre["motivo_clasificado"] = motivo_clasificado_cierre
    if error_txt:
        cierre["error"] = error_txt
    if meta.get("flujo") is not None:
        cierre["flujo"] = meta["flujo"]
    if meta.get("tope_usd") is not None:
        cierre["tope_usd"] = meta["tope_usd"]
    return cierre, metricas, proc


def extraer_traza_motor(origen: dict | None, *, motor_default: str | None = None) -> dict:
    """Extrae los campos de trazabilidad de motor presentes en `origen` (omite None/vacios)."""
    src = origen if isinstance(origen, dict) else {}
    datos: dict = {}
    for campo in _CAMPOS_TRAZA_MOTOR:
        val = src.get(campo)
        if val is None:
            continue
        if campo == "motor" and val == "cline":
            val = "openrouter"
        if campo == "intentos_motor":
            if isinstance(val, list) and val:
                datos[campo] = [dict(i) for i in val if isinstance(i, dict)]
            continue
        datos[campo] = val
    if "motor" not in datos and motor_default is not None:
        datos["motor"] = "openrouter" if motor_default == "cline" else motor_default
    return datos


def traza_motor_de_seleccion(seleccion: dict, estado_fb: dict) -> dict:
    """Arma el dict de trazabilidad de motor para meta/ledger/cierre desde `seleccion` y `estado_fb`."""
    motor_pub = "openrouter" if seleccion.get("motor") == "cline" else seleccion.get("motor")
    fallback_str = " -> ".join(estado_fb["bolsas_saltadas"]) if estado_fb.get("bolsas_saltadas") else None
    datos: dict = {
        "politica": seleccion.get("politica"),
        "motor": motor_pub,
        "bolsa_id": seleccion.get("bolsa_id"),
        "model": seleccion.get("model"),
        "motivo_clasificado": seleccion.get("motivo_clasificado") or MOTIVO_CASCADA_DEFAULT,
    }
    if seleccion.get("motivo_override"):
        datos["motivo_override"] = seleccion["motivo_override"]
    if fallback_str:
        datos["fallback_desde"] = fallback_str
    intentos = estado_fb.get("intentos_motor")
    if isinstance(intentos, list) and intentos:
        datos["intentos_motor"] = [dict(i) for i in intentos]
    return {k: v for k, v in datos.items() if v is not None}


def anotar_traza_motor_meta(out_path: Path, traza_motor: dict | None) -> None:
    """Fusiona `traza_motor` en `deleg_<tag>.meta.json` si el archivo ya existe."""
    if not traza_motor:
        return
    from src.core.eventos import _ruta_hermana

    ruta_meta = _ruta_hermana(out_path, "meta")
    if ruta_meta is None or not ruta_meta.is_file():
        return
    try:
        meta = json.loads(ruta_meta.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return
    if not isinstance(meta, dict):
        return
    meta.update(extraer_traza_motor(traza_motor))
    ruta_meta.write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")


def trazabilidad_cierre_cline(meta: dict, metricas: dict) -> dict:
    """Campos de trazabilidad para cierres de cline-cli / OpenRouter."""
    costo = metricas.get("totalCost")
    datos = {
        "motor": "openrouter",
        "bolsa_id": meta.get("bolsa_id") or "openrouter",
        "costo_openrouter_usd": (
            float(costo) if isinstance(costo, (int, float)) and not isinstance(costo, bool) else None
        ),
    }
    if meta.get("model"):
        datos["model"] = meta["model"]
    if meta.get("fallback_desde"):
        datos["fallback_desde"] = meta["fallback_desde"]
    for campo in ("politica", "motivo_clasificado", "motivo_override", "intentos_motor"):
        if meta.get(campo) is not None:
            datos[campo] = meta[campo]
    return datos


def ejecutar_cierre_agy(
    ruta_salida: Path,
    meta: dict,
    ruta_cierre: Path,
    *,
    returncode: int | None = None,
    registrar_fn,
    anotar_fn,
    finops_fn,
    archivar_fn,
    liberar_lock_fn,
) -> dict:
    """Cierra un despacho `agy`: valida contra su modelo de bolsa y anota en ledger."""
    cierre, metricas, proc = construir_cierre_agy(ruta_salida, meta, returncode=returncode)
    registrar_fn(proc)
    if cierre["estado"] in ("completado", "procedencia_rechazada") or (
        cierre["estado"] == "fallido"
        and cierre.get("motivo_fallo") in _MOTIVOS_FALLO_HEADLESS_AGY
    ):
        anotar_fn(
            meta["clave"],
            Path(meta["panel"]),
            estado=cierre["estado"],
            extra={**cierre, "verificado": cierre["verificado"]},
        )
    finops_fn(cierre, metricas)
    ruta_cierre.write_text(json.dumps(cierre, ensure_ascii=False, indent=2), encoding="utf-8")
    archivar_fn(cierre, ruta_salida)
    liberar_lock_fn(clave=meta.get("clave"), pid=meta.get("pid"))
    return cierre


def preparar_ejecucion(
    agent_id: str,
    task: str,
    seleccion: dict,
    *,
    timeout: int,
    json_output: bool,
    yolo: bool,
    profundidad: int,
    proposito: str,
    construir_cline_fn,
    aplicar_proposito_fn,
    entorno_proposito_fn,
    sin_llave_fn,
    proposito_diario: str = "diario",
    dry_run: bool = False,
    despacho_id: str | None = None,
    aprobaciones_nivel2: Iterable[str] | None = None,
    ruta_aprobaciones_nivel2: Path | str | None = None,
) -> tuple[list[str], dict[str, str], dict[str, str] | None]:
    """Construye comando y entorno del hijo segun el motor resuelto (`agy` o `cline`)."""
    # El rol viaja SIEMPRE en el entorno del hijo: es lo que permite al hook `PreToolUse`
    # (`barrera_comandos` -> `fronteras_roles`) aplicar la matriz de escritura del rol. Antes se
    # omitia aqui y el fallback de `runner.py` nunca aplicaba (hueco medido el 31-dic-2026).
    base_env = entorno_hijo(profundidad, rol=agent_id)
    if seleccion.get("motor") == "agy":
        # Pre-chequeo fail-closed (encargo D2): los hooks de workspace de agy hacen FAIL OPEN
        # (binario ausente, timeout, JSON invalido) y ademas agy no lee `.clinerules`. Si falta
        # `hooks.json`, algun adaptador o los archivos de reglas, NO se lanza agy: un fallback
        # silencioso lo dejaria corriendo sin barrera F2 y sin contexto.
        contexto_workspace.verificar_hooks_agy()
        rol_norm = roles_repo.normalizar_rol(agent_id)
        if despacho_id is not None:
            despacho_eff = str(despacho_id).strip() or None
        else:
            crudo_desp = (
                seleccion.get("despacho_id")
                or seleccion.get("clave")
                or base_env.get(politica_escritura_agy.ENV_DESPACHO_ID)
            )
            despacho_eff = str(crudo_desp).strip() if crudo_desp else None
        if despacho_eff:
            base_env[politica_escritura_agy.ENV_DESPACHO_ID] = despacho_eff
        else:
            base_env.pop(politica_escritura_agy.ENV_DESPACHO_ID, None)

        aprobaciones_eff: list[str] = []
        if aprobaciones_nivel2 is not None:
            aprobaciones_eff.extend(
                str(ruta).strip() for ruta in aprobaciones_nivel2 if str(ruta).strip()
            )
        if despacho_eff:
            aprobaciones_eff.extend(
                politica_escritura_agy.aprobaciones_nivel2_para_despacho(
                    despacho_eff,
                    rol_norm,
                    ruta_registro=ruta_aprobaciones_nivel2,
                )
            )

        cmd = roles_repo.construir_comando_agy(
            agent_id,
            task,
            seleccion["model"],
            timeout=timeout,
            modo_permisos=seleccion.get("modo_permisos") or "auto",
            json_output=json_output,
            settings_json=seleccion.get("settings_agy"),
        )
        if aprobaciones_eff and "--settings" in cmd:
            idx_settings = cmd.index("--settings") + 1
            if idx_settings < len(cmd):
                settings_obj = json.loads(cmd[idx_settings])
                settings_obj = politica_escritura_agy.aplicar_frontera_rol(
                    settings_obj,
                    rol_norm,
                    raiz=roles_repo._ROOT,
                    aprobaciones_nivel2=aprobaciones_eff,
                    despacho_id=despacho_eff,
                    ruta_registro=ruta_aprobaciones_nivel2,
                )
                permisos_finales = settings_obj.get("permissions") or {}
                total_reglas = len(permisos_finales.get("allow") or []) + len(
                    permisos_finales.get("deny") or []
                )
                if total_reglas > roles_repo._LIMITE_REGLAS_DINAMICAS:
                    raise ValueError(
                        f"demasiadas reglas para --settings ({total_reglas} > "
                        f"{roles_repo._LIMITE_REGLAS_DINAMICAS}) en el rol '{rol_norm}'"
                    )
                cmd[idx_settings] = json.dumps(
                    settings_obj, ensure_ascii=False, separators=(",", ":")
                )
        if dry_run:
            return cmd, base_env, None
        env = entorno_sin_openrouter(base_env)
        return cmd, env, sin_llave_fn(env)

    cmd, _provider, model_ssot, _prio = construir_cline_fn(
        agent_id, task, timeout, json_output, yolo
    )
    if seleccion.get("model") and seleccion["model"] != model_ssot and "--model" in cmd:
        idx = cmd.index("--model")
        if idx + 1 < len(cmd):
            cmd[idx + 1] = seleccion["model"]
    cmd = aplicar_proposito_fn(cmd, proposito)
    if dry_run:
        return cmd, base_env, None
    env = entorno_proposito_fn(base_env, proposito)
    env_vigilante = sin_llave_fn(env) if proposito != proposito_diario else None
    return cmd, env, env_vigilante


def resultado_dry_run(
    seleccion: dict,
    cmd: list[str],
    *,
    profundidad: int,
    tope_efectivo: float,
    flujo: str | None,
    limite_iter: int | None,
    tope_flujo: float,
    proposito: str,
    limite_min: float | None = None,
) -> dict:
    """Construye la respuesta de `dry_run=True` conservando todos los campos existentes."""
    res = {
        "agent_id": seleccion["agent_id"],
        "tier": seleccion.get("tier"),
        "provider": seleccion["provider"],
        "model": seleccion["model"],
        "prioridad": seleccion["prioridad"],
        "politica": seleccion.get("politica"),
        "motor": "openrouter" if seleccion["motor"] == "cline" else seleccion["motor"],
        "bolsa_id": seleccion["bolsa_id"],
        "modo_permisos": seleccion.get("modo_permisos"),
        "motivo_seleccion": seleccion.get("motivo_seleccion"),
        "motivo_clasificado": seleccion.get("motivo_clasificado") or MOTIVO_CASCADA_DEFAULT,
        "bolsas_descartadas": seleccion.get("bolsas_descartadas", []),
        "candidatas_restantes": seleccion.get("candidatas_restantes", []),
        "pasos_restantes": seleccion.get("pasos_restantes", []),
        "profundidad": profundidad,
        "dry_run": True,
        "tope_usd": tope_efectivo,
        "flujo": flujo,
        "max_iteraciones": limite_iter,
        "max_minutos": limite_min,
        "tope_flujo_usd": tope_flujo,
        "proposito": proposito,
        "comando": cmd,
    }
    if seleccion.get("motivo_override"):
        res["motivo_override"] = seleccion["motivo_override"]
    return res


def _anomalia_headless_agy(obj: dict | None, cierre_res: dict | None) -> str | None:
    """Detecta respuesta vacia o error de parseo de `agy` headless (no cuota ni seguridad).

    `acciones_denegadas_headless` / `denied_actions` de seguridad cortan la cascada en
    `_detectar_denegacion_seguridad`: ya no disparan fallback.
    """
    if isinstance(obj, dict):
        info = _inspeccionar_salida_agy(obj)
        if info["tiene_denied"]:
            return None
        status = str(obj.get("status") or "").strip().upper()
        error_txt = str(obj.get("error") or "").strip()
        if status == "SUCCESS" and info["response_vacia"] and not error_txt:
            return "respuesta_vacia_agy"
    if isinstance(cierre_res, dict):
        motivo = cierre_res.get("motivo_fallo")
        if motivo in ("respuesta_vacia_agy", "parse_error"):
            return str(motivo)
    return None


# --- Compuerta de validacion tras CADA nivel de la cascada (27-dic-2026) ---
#
# `pasos_cascada` declara `[bolsa, "validacion_anterior", bolsa, ...]`: despues de ejecutar cada
# bolsa se valida su resultado (rc, errores de motor/permisos/auth/cuota y salida sustantiva).
# Si valida, la cascada se detiene; si no, se registra el motivo exacto y se cae al siguiente nivel.
# El ultimo nivel (openrouter) tambien se valida: nunca se acepta a ciegas un resultado vacio.

PASO_VALIDACION = "validacion_anterior"
CODIGO_ERROR_CASCADA = "CASCADA_SIN_RESULTADO_VALIDO"
_MAX_MOTIVO_VALIDACION = 300
_MAX_LECTURA_VALIDACION = 2_000_000
_TOKENS_HEADLESS = ("acciones_denegadas_headless", "denied_actions")


def secuencia_cascada_validada(cfg: dict | None = None) -> list[str]:
    """Secuencia `[bolsa, "validacion_anterior", ...]` garantizando validacion tras cada bolsa.

    Lee `pasos_cascada`; si falta (o sus bolsas no coinciden con `orden_cascada`, que es el orden
    efectivo del resolvedor) la deriva de `orden_cascada`. Normaliza validaciones faltantes o
    duplicadas para que despues de CADA bolsa haya exactamente un paso de validacion.
    """
    datos = cargar_config() if cfg is None else cfg
    orden = [str(b) for b in datos.get("orden_cascada") or []]
    pasos = datos.get("pasos_cascada")
    bolsas = orden
    if isinstance(pasos, list) and pasos:
        declaradas = [str(p) for p in pasos if str(p) != PASO_VALIDACION]
        if not orden or declaradas == orden:
            bolsas = declaradas
        else:
            logger.warning(
                f"pasos_cascada {declaradas} no coincide con orden_cascada {orden}: se usa orden_cascada"
            )
    secuencia: list[str] = []
    for bolsa in bolsas:
        secuencia.extend([bolsa, PASO_VALIDACION])
    return secuencia


def _detectar_error_motor(stdout: str, stderr: str, texto: str | None) -> str | None:
    """Motivo de error de motor/permisos/auth/cuota/5xx o None. Solo mira campos ESTRUCTURADOS de
    stdout (una respuesta legitima puede hablar de cuotas o de `denied_actions`)."""
    texto_sustantivo = _motivo_salida_no_sustantiva(texto) is None
    obj = parsear_salida_agy(stdout) if stdout.strip() else None
    if isinstance(obj, dict):
        info = _inspeccionar_salida_agy(obj)
        if info["tiene_denied"]:
            if _es_denied_actions_solo_capacidad(info["denied_raw"]):
                if not texto_sustantivo:
                    nombres = ", ".join(info["acciones_denegadas"])[:150]
                    return f"comando_denegado_capacidad (denied_actions: {nombres})"
            else:
                nombres = ", ".join(info["acciones_denegadas"])[:150]
                return f"acciones_denegadas_headless (denied_actions: {nombres})"
        status = str(obj.get("status") or "").strip().upper()
        if status not in ("", "SUCCESS"):
            return f"status_motor={status}"
        error_txt = str(obj.get("error") or "").strip()
        if error_txt:
            return f"error_motor: {error_txt[:200]}"
    for linea_obj in _lineas_json(stdout):
        denied = linea_obj.get("denied_actions")
        if isinstance(denied, list) and denied:
            if _es_denied_actions_solo_capacidad(denied):
                if not texto_sustantivo:
                    return "comando_denegado_capacidad (denied_actions en stdout)"
            else:
                return "acciones_denegadas_headless (denied_actions en stdout)"
        if linea_obj.get("type") == "run_result" and str(linea_obj.get("finishReason") or "").lower() == "error":
            return "error_motor: run_result con finishReason=error"
    for token in _TOKENS_HEADLESS:
        if token in stderr:
            return f"acciones_denegadas_headless ({token} en stderr)"
    for linea in stderr.splitlines():
        if (
            _PATRON_SEGURIDAD_SECRETOS.search(linea)
            or _PATRON_SEGURIDAD_NIVEL2.search(linea)
            or _PATRON_SEGURIDAD_GUARD_AGY.search(linea)
            or _PATRON_SEGURIDAD_PERMISO.search(linea)
        ):
            return f"denegacion_seguridad_stderr: {linea.strip()[:200]}"
        if _PATRON_ERROR_MOTOR.search(linea) or _PATRON_AUTH_O_BINARIO.search(linea) or _PATRON_RED_5XX.search(linea):
            return f"error_motor_stderr: {linea.strip()[:200]}"
        if _PATRON_CAPACIDAD_COMANDO.search(linea) and not texto_sustantivo:
            return f"comando_denegado_capacidad: {linea.strip()[:200]}"
    if texto and len(texto) <= _MAX_TEXTO_STUB:
        if (
            _PATRON_SEGURIDAD_SECRETOS.search(texto)
            or _PATRON_SEGURIDAD_NIVEL2.search(texto)
            or _PATRON_SEGURIDAD_GUARD_AGY.search(texto)
            or _PATRON_SEGURIDAD_PERMISO.search(texto)
        ):
            return f"denegacion_seguridad: {texto[:120]}"
        if _PATRON_ERROR_MOTOR.search(texto) or _PATRON_AUTH_O_BINARIO.search(texto):
            return f"respuesta_es_error_de_motor: {texto[:120]}"
    return None


def validar_resultado_bolsa(
    bolsa: str,
    returncode: int,
    stdout: str,
    stderr: str,
    respuesta_texto: str | None = None,
) -> dict:
    """Compuerta determinista tras CADA nivel de la cascada (sin red ni efectos).

    Exige rc == 0, ningun error de permisos/headless (`acciones_denegadas_headless`,
    `denied_actions`) ni de auth/cuota/rate-limit, y una salida sustantiva no vacia (usa
    `respuesta_texto` si se pasa; si no, extrae el texto util de `stdout`).
    """
    out = str(stdout or "")
    err = str(stderr or "")
    motivos: list[str] = []

    exit_ok = isinstance(returncode, int) and not isinstance(returncode, bool) and returncode == 0
    if not exit_ok:
        motivos.append(f"returncode={returncode!r} (se esperaba 0)")

    if isinstance(respuesta_texto, str) and respuesta_texto.strip():
        texto: str | None = respuesta_texto.strip()
    else:
        texto = extraer_texto_salida(out)

    error_motor = _detectar_error_motor(out, err, texto)
    if error_motor is not None:
        motivos.append(error_motor)

    motivo_salida = _motivo_salida_no_sustantiva(texto)
    if motivo_salida is not None:
        motivos.append(motivo_salida)

    checks = {
        "exit_ok": exit_ok,
        "sin_error_motor": error_motor is None,
        "salida_no_vacia": motivo_salida is None,
    }
    ok = all(checks.values())
    motivo = "ok" if ok else "; ".join(motivos)[:_MAX_MOTIVO_VALIDACION]
    return {"ok": ok, "bolsa": bolsa, "motivo": motivo, "checks": checks}


def _entradas_validacion(resultado: dict) -> tuple[str, str | None]:
    """`(stdout, respuesta)` a validar: `stdout` del resultado (o la evidencia `salida`) y la
    `response` del cierre si existe. Una procedencia rechazada no aporta salida."""
    cierre_res = resultado.get("cierre") if isinstance(resultado.get("cierre"), dict) else {}
    rechazada = "procedencia_rechazada" in (resultado.get("estado"), cierre_res.get("estado"))
    if rechazada:
        return "", None
    stdout = str(resultado.get("stdout") or "")
    if not stdout.strip() and resultado.get("salida"):
        try:
            stdout = Path(resultado["salida"]).read_text(encoding="utf-8", errors="replace")[
                -_MAX_LECTURA_VALIDACION:
            ]
        except OSError:
            stdout = ""
    resp = cierre_res.get("response")
    return stdout, (resp if isinstance(resp, str) and resp.strip() else None)


def _escribir_evidencia_validacion(resultado: dict, traza: list[dict]) -> None:
    """Deja la traza en `logs/deleg_<tag>.validacion.json` junto a la evidencia del despacho."""
    salida = resultado.get("salida")
    if not salida:
        return
    from src.core.eventos import _ruta_hermana

    ruta = _ruta_hermana(salida, "validacion")
    if ruta is None:
        return
    try:
        ruta.write_text(
            json.dumps({"traza_validacion_cascada": traza}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    except OSError as exc:
        logger.warning(f"No se pudo escribir la evidencia de validacion en {ruta}: {exc}")


def _validar_paso_cascada(seleccion: dict, resultado: dict, estado_fb: dict) -> dict | None:
    """Ejecuta la compuerta tras un nivel; None si esta desactivada o el hijo sigue en curso."""
    if not seleccion.get("validar_cada_paso") or seleccion.get("politica") != POLITICA_CASCADA:
        return None
    if resultado.get("detached") and resultado.get("returncode") is None:
        return None  # hijo aun corriendo (`--detach`): no hay resultado que validar todavia
    stdout, respuesta = _entradas_validacion(resultado)
    validacion = validar_resultado_bolsa(
        str(seleccion.get("bolsa_id") or ""),
        resultado.get("returncode"),
        stdout,
        str(resultado.get("stderr") or ""),
        respuesta,
    )
    traza = estado_fb.setdefault("traza_validacion_cascada", [])
    traza.append({**validacion, "nivel": len(traza) + 1, "model": seleccion.get("model")})
    if validacion["ok"]:
        logger.info(f"Validacion cascada OK: bolsa={validacion['bolsa']} (nivel {len(traza)})")
    else:
        logger.warning(
            f"Validacion cascada FALLIDA: bolsa={validacion['bolsa']} (nivel {len(traza)}) "
            f"motivo={validacion['motivo']}"
        )
    _escribir_evidencia_validacion(resultado, traza)
    return validacion


def _motivo_corte_cascada(resultado: dict, validacion: dict) -> str | None:
    """Fallos que NO deben reintentarse en otra bolsa aunque la validacion falle.

    Frenos FinOps/tiempo (timeout, tope, iteraciones, tiempo), cualquier denegacion de
    seguridad (`detenido_por_barrera`, `procedencia_rechazada`, `acciones_denegadas_headless` /
    `denied_actions`, `Permission denied`, `guard_agy`, Nivel 2) y errores de TAREA (rc != 0
    con stderr propio y sin firma de motor): reintentar repetiria efectos, gasto o saltaria
    una barrera de seguridad. Se registran en la traza y la cascada se detiene.
    """
    for campo, motivo in (
        ("timeout", "timeout"),
        ("detenido_por_tope", "detenido_por_tope"),
        ("detenido_por_iteraciones", "detenido_por_iteraciones"),
        ("detenido_por_tiempo", "detenido_por_tiempo"),
    ):
        if resultado.get(campo):
            return motivo
    corte_seg = _detectar_denegacion_seguridad(resultado, validacion=validacion)
    if corte_seg is not None:
        return corte_seg
    if _detectar_auth_o_binario(resultado, validacion=validacion) is not None:
        return MOTIVO_ESCALAR_AUTH_O_BINARIO
    rc = resultado.get("returncode")
    stderr = str(resultado.get("stderr") or "").strip()
    if (
        rc not in (None, 0)
        and stderr
        and validacion["checks"]["sin_error_motor"]
        and not es_error_fallback_agy(rc, stderr, "")[0]
    ):
        return "error_de_tarea"
    return None


def _adjuntar_validacion_cascada(resultado: dict, estado_fb: dict) -> dict:
    """Adjunta la traza y, si el ultimo nivel no valido, el error estructurado de la cascada."""
    traza = estado_fb.get("traza_validacion_cascada") or []
    if not traza:
        if estado_fb.get("corte_cascada"):
            resultado.setdefault("motivo", str(estado_fb["corte_cascada"]))
        return resultado
    resultado["traza_validacion_cascada"] = [dict(v) for v in traza]
    if traza[-1].get("ok"):
        return resultado
    fallos = [
        {
            "bolsa": v.get("bolsa"),
            **({"model": v["model"]} if v.get("model") else {}),
            "motivo": v.get("motivo"),
        }
        for v in traza
        if not v.get("ok")
    ]
    motivo = "cascada_sin_resultado_valido: " + " | ".join(f"{f['bolsa']}: {f['motivo']}" for f in fallos)
    error = {
        "codigo": CODIGO_ERROR_CASCADA,
        "motivo": motivo,
        "fallos": fallos,
        "niveles_intentados": [v.get("bolsa") for v in traza],
        "pasos_intentados": [
            {"bolsa_id": v.get("bolsa"), "model": v.get("model")} for v in traza
        ],
    }
    if estado_fb.get("corte_cascada"):
        error["cascada_detenida_por"] = estado_fb["corte_cascada"]
    resultado["error_cascada"] = error
    resultado["completado"] = False  # nunca se acepta a ciegas un resultado que no valido
    resultado.setdefault("estado", "fallido")
    resultado.setdefault("motivo", motivo)
    return resultado


def evaluar_fallback_tras_ejecucion(
    seleccion: dict,
    resultado: dict,
    *,
    bolsas_saltadas: list[str],
    motivos_saltos: list[str],
    politica: str,
    ruta_breaker: Path | str | None = None,
    cuotas: dict | None = None,
    config: dict | None = None,
    pasos_excluidos: Iterable[tuple[str, str | None] | list | dict] | None = None,
    bolsas_excluidas: Iterable[str] | None = None,
    grupos_cuota_excluidos: Iterable[str] | None = None,
) -> tuple[bool, list[str], list[str]]:
    """Evalua si un fallo de `agy` dispara salto al siguiente paso/bolsa.

    - Cualquier denegacion de seguridad (`detenido_por_barrera`, `procedencia_rechazada`,
      `acciones_denegadas_headless` / `denied_actions`, `Permission denied`, `guard_agy`,
      Nivel 2) corta la cascada de inmediato y NUNCA cae a Cline/OpenRouter.
    - Un agotamiento real de cuota (429, `resource_exhausted`, `quota`, `piso_reserva`,
      breaker) bloquea la bolsa y excluye todo paso que comparta `grupo_cuota` (p. ej.
      `"Gemini Models"`), evitando rotar a otro modelo Gemini.
    - Un fallo de salida vacia (`respuesta_vacia_agy`) excluye solo `(bolsa_id, model)` sin
      bloquear el breaker, permitiendo avanzar al siguiente paso del tier.
    """
    if seleccion.get("motor") != "agy":
        return False, bolsas_saltadas, motivos_saltos
    if (
        resultado.get("timeout")
        or resultado.get("detenido_por_tope")
        or resultado.get("detenido_por_iteraciones")
        or resultado.get("detenido_por_tiempo")
    ):
        return False, bolsas_saltadas, motivos_saltos
    if resultado.get("detached") and resultado.get("returncode") is None and not resultado.get("completado"):
        # Hijo REALMENTE en curso (el `--detach` lo dejo corriendo): saltar de bolsa lanzaria un
        # segundo cline-cli en el mismo workspace. La carrera "cerro justo despues de la ventana"
        # ya no llega aqui sin `returncode`: `runner` la resuelve con `_esperar_cierre_en_gracia`.
        return False, bolsas_saltadas, motivos_saltos

    obj = parsear_salida_agy(str(resultado.get("stdout") or ""))
    if _detectar_denegacion_seguridad(resultado, obj=obj) is not None:
        return False, bolsas_saltadas, motivos_saltos
    if _detectar_auth_o_binario(resultado, obj=obj) is not None:
        return False, bolsas_saltadas, motivos_saltos

    bolsa_id = str(seleccion.get("bolsa_id") or "")
    modelo_sel = seleccion.get("model")
    paso_actual = (bolsa_id, None if modelo_sel is None else str(modelo_sel))
    pasos_excl = _normalizar_pasos_excluidos(pasos_excluidos)
    bolsas_excl = set(bolsas_excluidas or ())
    grupos_excl = {str(g) for g in (grupos_cuota_excluidos or ()) if g}

    if pasos_excluidos is None and bolsas_excluidas is None:
        if bolsa_id in bolsas_saltadas:
            return False, bolsas_saltadas, motivos_saltos
    elif bolsa_id in bolsas_excl or paso_actual in pasos_excl:
        return False, bolsas_saltadas, motivos_saltos

    cierre_res = resultado.get("cierre") if isinstance(resultado.get("cierre"), dict) else None
    rc = resultado.get("returncode")
    stderr = str(resultado.get("stderr") or "")
    status = str((obj or {}).get("status") or "").strip().upper()
    error_txt = str((obj or {}).get("error") or "").strip()
    cfg = config
    if cfg is None:
        try:
            cfg = cargar_config()
        except ConfigBolsasError:
            cfg = {}
    grupo_actual = _grupo_cuota_de_bolsa(bolsa_id, seleccion=seleccion, config=cfg)
    pasos_restantes = _pasos_restantes_de_seleccion(seleccion, config=cfg)
    nuevas_saltadas = [*bolsas_saltadas, bolsa_id]

    fallo_motor = (rc is not None and rc != 0) or (status not in ("", "SUCCESS")) or bool(error_txt)
    es_fb, motivo_fb = es_error_fallback_agy(rc, stderr, error_txt) if fallo_motor else (False, "")
    if es_fb:
        cooldown = int(cfg.get("cooldown_sin_reset_min", COOLDOWN_DEFAULT_MIN))
        reset_ts = reset_time_para_fallback(bolsa_id, f"{stderr} {error_txt}", cuotas=cuotas, config=cfg)
        bloquear_bolsa(
            bolsa_id,
            motivo_fb,
            hasta_utc=reset_ts,
            cooldown_min=cooldown,
            ruta=ruta_breaker,
        )
        excl_bolsas_sig = bolsas_excl | {bolsa_id}
        excl_grupos_sig = set(grupos_excl)
        if grupo_actual and _es_motivo_cuota_agotada(f"{stderr} {error_txt} {motivo_fb}"):
            excl_grupos_sig.add(grupo_actual)
        candidatas_validas = [
            (b, m)
            for b, m, grp in pasos_restantes
            if b not in excl_bolsas_sig
            and (not grp or grp not in excl_grupos_sig)
            and (b, m) not in pasos_excl
            and (m is not None or b not in nuevas_saltadas)
        ]
        if politica != POLITICA_CASCADA or not candidatas_validas:
            return False, bolsas_saltadas, motivos_saltos
        return True, nuevas_saltadas, [*motivos_saltos, motivo_fb]

    anomalia = _anomalia_headless_agy(obj, cierre_res)
    if anomalia is None:
        return False, bolsas_saltadas, motivos_saltos
    excl_pasos_sig = pasos_excl | {paso_actual}
    candidatas_validas = [
        (b, m)
        for b, m, grp in pasos_restantes
        if b not in bolsas_excl
        and (not grp or grp not in grupos_excl)
        and (b, m) not in excl_pasos_sig
        and (m is not None or b not in nuevas_saltadas)
    ]
    if politica != POLITICA_CASCADA or not candidatas_validas:
        return False, bolsas_saltadas, motivos_saltos
    return True, nuevas_saltadas, [*motivos_saltos, f"fallback_agy:{anomalia}"]


def registrar_intento_motor(estado_fb: dict, seleccion: dict) -> dict:
    """Registra una entrada por intento en `estado_fb['intentos_motor']` (idempotente por seleccion)."""
    intentos = estado_fb.setdefault("intentos_motor", [])
    if estado_fb.get("_ultimo_intento_sel") is seleccion and intentos:
        return intentos[-1]
    motor_pub = "openrouter" if seleccion.get("motor") == "cline" else seleccion.get("motor")
    motivo_clasificado = seleccion.get("motivo_clasificado")
    if not motivo_clasificado:
        motivos_prev = estado_fb.get("motivos_saltos") or []
        motivo_clasificado = (
            clasificar_motivo_fallback(motivos_prev[-1])
            if motivos_prev
            else MOTIVO_CASCADA_DEFAULT
        )
    motivo_detalle = (
        seleccion.get("motivo_detalle")
        or (estado_fb["motivos_saltos"][-1] if estado_fb.get("motivos_saltos") else None)
        or seleccion.get("motivo_seleccion")
        or f"politica={seleccion.get('politica')}; bolsa={seleccion.get('bolsa_id')}"
    )
    entrada: dict = {
        "intento": len(intentos) + 1,
        "politica": seleccion.get("politica"),
        "bolsa_id": seleccion.get("bolsa_id"),
        "motor": motor_pub,
        "model": seleccion.get("model"),
        "motivo_clasificado": motivo_clasificado,
        "motivo_detalle": motivo_detalle,
    }
    if seleccion.get("tier"):
        entrada["tier"] = seleccion["tier"]
    if seleccion.get("motivo_override"):
        entrada["motivo_override"] = seleccion["motivo_override"]
    intentos.append(entrada)
    estado_fb["_ultimo_intento_sel"] = seleccion
    return entrada


def enriquecer_resultado_bolsa(
    resultado: dict,
    seleccion: dict,
    bolsas_saltadas: list[str],
    motivos_saltos: list[str],
    *,
    intentos_motor: list[dict] | None = None,
    motivo_clasificado_override: str | None = None,
) -> dict:
    """Agrega trazabilidad de politica, motor, bolsa, modelo, motivo, intentos y fallback."""
    motor_pub = "openrouter" if seleccion.get("motor") == "cline" else seleccion.get("motor")
    if seleccion.get("politica") is not None:
        resultado["politica"] = seleccion.get("politica")
    if seleccion.get("tier") is not None:
        resultado["tier"] = seleccion.get("tier")
    resultado["motor"] = motor_pub
    resultado["bolsa_id"] = seleccion.get("bolsa_id")
    if seleccion.get("model") is not None and not resultado.get("model"):
        resultado["model"] = seleccion.get("model")
    motivo_cl = (
        motivo_clasificado_override
        or resultado.get("motivo_clasificado")
        or seleccion.get("motivo_clasificado")
        or (
            intentos_motor[-1].get("motivo_clasificado")
            if intentos_motor
            else MOTIVO_CASCADA_DEFAULT
        )
    )
    resultado["motivo_clasificado"] = motivo_cl
    if seleccion.get("motivo_override"):
        resultado["motivo_override"] = seleccion["motivo_override"]
    if intentos_motor:
        resultado["intentos_motor"] = [dict(i) for i in intentos_motor]
    if motor_pub == "agy":
        resultado["costo_usd"] = 0.0
        resultado["costo_openrouter_usd"] = 0.0
    else:
        costo_or = resultado.get("costo_usd")
        if costo_or is None and isinstance(resultado.get("cierre"), dict):
            costo_or = resultado["cierre"].get("totalCost")
        resultado["costo_openrouter_usd"] = costo_or
    if bolsas_saltadas:
        resultado["fallback_desde"] = " -> ".join(bolsas_saltadas)
        resultado["fallback_motivo"] = "; ".join(motivos_saltos)
    return resultado


def iniciar_estado_fallback(
    bolsa: str | None,
    modelo: str | None,
    *,
    motivo_override: str | None = None,
    task: str | None = None,
) -> dict:
    """Inicializa el estado mutable del bucle de fallback multi-bolsa para `lanzar_agente_rol`."""
    return {
        "bolsa_actual": bolsa,
        "modelo_actual": modelo,
        "_en_fallback": False,
        "motivo_override": motivo_override,
        "task_original": task,
        "task_override": None,
        "bolsas_saltadas": [],
        "motivos_saltos": [],
        "bolsas_saltadas_prev": [],
        "motivos_saltos_prev": [],
        "bolsas_excluidas": [],
        "grupos_cuota_excluidos": set(),
        "pasos_excluidos": [],
        "bolsas_intentadas": set(),
        "pasos_intentados": set(),
        "intentos_motor": [],
        "_ultimo_intento_sel": None,
        "ultimo_resultado": None,
        "ultima_seleccion": None,
        "traza_validacion_cascada": [],
        "corte_cascada": None,
        "reintentos_transitorios": 0,
        "reintentos_timeout": 0,
        "reintentos_capacidad_gemini": 0,
        "reintentar_mismo_paso": False,
        "seleccion_reintento": None,
        "motivo_clasificado_siguiente": None,
    }


def _buscar_otro_gemini(seleccion: dict, estado_fb: dict) -> tuple[str, str, bool] | None:
    """Busca otro paso `(bolsa_id, model, esta_en_pasos_restantes)` de Gemini para reintentar."""
    pasos_excl = _normalizar_pasos_excluidos(estado_fb.get("pasos_excluidos"))
    pasos_int = estado_fb.get("pasos_intentados") or set()
    bolsas_excl = set(estado_fb.get("bolsas_excluidas") or ())
    grupos_excl = set(estado_fb.get("grupos_cuota_excluidos") or ())
    for cand_b, cand_m, cand_grp in _pasos_restantes_de_seleccion(seleccion):
        es_gemini = (cand_grp == "Gemini Models") or (cand_b == "agy-gemini")
        if not es_gemini or not cand_m:
            continue
        if cand_b in bolsas_excl or (cand_grp and cand_grp in grupos_excl):
            continue
        if (cand_b, cand_m) in pasos_excl or (cand_b, cand_m) in pasos_int:
            continue
        return cand_b, cand_m, True
    # Si el tier no declara un 2do paso Gemini (p. ej. high), ofrece un modelo Gemini alternativo
    bolsa_actual = str(seleccion.get("bolsa_id") or "")
    modelo_actual = str(seleccion.get("model") or "")
    if bolsa_actual == "agy-gemini":
        try:
            cfg = cargar_config()
            permitidos = ((cfg.get("bolsas") or {}).get("agy-gemini") or {}).get("modelos_permitidos") or []
        except ConfigBolsasError:
            permitidos = []
        preferidos = ("gemini-4-neon-high", "gemini-4-neon-medium", "gemini-4-neon-xhigh", "gemini-4-neon-low")
        for cand_m in (*preferidos, *[str(m) for m in permitidos]):
            if (
                cand_m != modelo_actual
                and (not permitidos or cand_m in permitidos)
                and (bolsa_actual, cand_m) not in pasos_int
                and (bolsa_actual, cand_m) not in pasos_excl
            ):
                return bolsa_actual, cand_m, False
    return None


def _buscar_paso_cline_en_tier(seleccion: dict, estado_fb: dict) -> tuple[str, str | None] | None:
    """Devuelve `(bolsa_id, model)` de Cline/OpenRouter SOLO si existe en los pasos del tier."""
    if seleccion.get("politica") != POLITICA_CASCADA:
        return None
    bolsas_excl = set(estado_fb.get("bolsas_excluidas") or ())
    pasos_excl = _normalizar_pasos_excluidos(estado_fb.get("pasos_excluidos"))
    pasos_int = estado_fb.get("pasos_intentados") or set()
    try:
        cfg = cargar_config()
        bolsas_cfg = cfg.get("bolsas") or {}
    except ConfigBolsasError:
        bolsas_cfg = {}
    for cand_b, cand_m, _cand_grp in _pasos_restantes_de_seleccion(seleccion):
        motor_b = str((bolsas_cfg.get(cand_b) or {}).get("motor") or "")
        if cand_b == "openrouter" or motor_b == "cline":
            if cand_b in bolsas_excl or (cand_b, cand_m) in pasos_excl or (cand_b, cand_m) in pasos_int:
                continue
            return cand_b, cand_m
    return None


def resolver_siguiente_bolsa(
    agent_id: str,
    estado_fb: dict,
    *,
    politica: str | None,
    dry_run: bool,
    config: dict | None = None,
    cuotas: dict | None = None,
    ruta_config_path: Path | str | None = None,
    ruta_breaker_path: Path | str | None = None,
) -> tuple[dict | None, dict | None]:
    """Resuelve el paso `(bolsa_id, model)` siguiente y corta si se agotan o se repite paso."""
    sel_pre = estado_fb.pop("_seleccion_preseleccionada", None)
    if isinstance(sel_pre, dict):
        paso_pre = (
            str(sel_pre["bolsa_id"]),
            None if sel_pre.get("model") is None else str(sel_pre["model"]),
        )
        estado_fb.setdefault("pasos_intentados", set()).add(paso_pre)
        estado_fb["bolsas_intentadas"].add(sel_pre["bolsa_id"])
        if not dry_run:
            registrar_intento_motor(estado_fb, sel_pre)
        return sel_pre, None

    if estado_fb.pop("reintentar_mismo_paso", False):
        sel_re = estado_fb.pop("seleccion_reintento", None)
        if isinstance(sel_re, dict):
            paso_re = (
                str(sel_re["bolsa_id"]),
                None if sel_re.get("model") is None else str(sel_re["model"]),
            )
            estado_fb.setdefault("pasos_intentados", set()).add(paso_re)
            estado_fb["bolsas_intentadas"].add(sel_re["bolsa_id"])
            if not dry_run:
                registrar_intento_motor(estado_fb, sel_re)
            return sel_re, None

    en_fallback = bool(estado_fb.get("_en_fallback"))
    motivo_sig = estado_fb.pop("motivo_clasificado_siguiente", None)
    kwargs_resolver: dict = {
        "bolsa_override": None if en_fallback else estado_fb["bolsa_actual"],
        "modelo_override": None if en_fallback else estado_fb["modelo_actual"],
        "politica_override": politica,
        "motivo_override": estado_fb.get("motivo_override"),
        "persistir_breaker": not dry_run,
    }
    if config is not None:
        kwargs_resolver["config"] = config
    if cuotas is not None:
        kwargs_resolver["cuotas"] = cuotas
    if ruta_config_path is not None:
        kwargs_resolver["ruta_config_path"] = ruta_config_path
    if ruta_breaker_path is not None:
        kwargs_resolver["ruta_breaker_path"] = ruta_breaker_path
    if estado_fb.get("bolsas_excluidas"):
        kwargs_resolver["bolsas_excluidas"] = list(estado_fb["bolsas_excluidas"])
    if estado_fb.get("pasos_excluidos"):
        kwargs_resolver["pasos_excluidos"] = list(estado_fb["pasos_excluidos"])
    if estado_fb.get("grupos_cuota_excluidos"):
        kwargs_resolver["grupos_cuota_excluidos"] = sorted(estado_fb["grupos_cuota_excluidos"])
    if motivo_sig:
        kwargs_resolver["motivo_fallback_previo"] = motivo_sig
    elif estado_fb.get("motivos_saltos"):
        kwargs_resolver["motivo_fallback_previo"] = estado_fb["motivos_saltos"][-1]
    try:
        seleccion = resolver_motor_rol(agent_id, **kwargs_resolver)
    except OverrideMotorBloqueadoError:
        raise
    except BolsaNoDisponibleError:
        if estado_fb["ultimo_resultado"] is not None and estado_fb["ultima_seleccion"] is not None:
            final = enriquecer_resultado_bolsa(
                estado_fb["ultimo_resultado"],
                estado_fb["ultima_seleccion"],
                estado_fb["bolsas_saltadas_prev"],
                estado_fb["motivos_saltos_prev"],
                intentos_motor=estado_fb.get("intentos_motor"),
            )
            return None, _adjuntar_validacion_cascada(final, estado_fb)
        raise
    if motivo_sig and not seleccion.get("motivo_clasificado"):
        seleccion["motivo_clasificado"] = motivo_sig
    paso_sel = (
        str(seleccion["bolsa_id"]),
        None if seleccion.get("model") is None else str(seleccion["model"]),
    )
    pasos_intentados = estado_fb.setdefault("pasos_intentados", set())
    if (
        paso_sel in pasos_intentados
        and estado_fb["ultimo_resultado"] is not None
        and estado_fb["ultima_seleccion"] is not None
    ):
        final = enriquecer_resultado_bolsa(
            estado_fb["ultimo_resultado"],
            estado_fb["ultima_seleccion"],
            estado_fb["bolsas_saltadas_prev"],
            estado_fb["motivos_saltos_prev"],
            intentos_motor=estado_fb.get("intentos_motor"),
        )
        return None, _adjuntar_validacion_cascada(final, estado_fb)
    pasos_intentados.add(paso_sel)
    estado_fb["bolsas_intentadas"].add(seleccion["bolsa_id"])
    if not dry_run:
        registrar_intento_motor(estado_fb, seleccion)
    return seleccion, None


def avanzar_o_cerrar_fallback(
    seleccion: dict,
    resultado: dict,
    estado_fb: dict,
    *,
    dormir_fn=None,
    inspeccionar_diff_fn=None,
    cuotas: dict | None = None,
    config: dict | None = None,
    ruta_breaker: Path | str | None = None,
) -> dict | None:
    """Evalua clasificacion de fallos y politica de reintentos/escalamiento tras ejecutar.

    Devuelve `None` para reintentar (mismo paso o siguiente paso) o el dict de resultado final
    enriquecido con `motivo_clasificado`, `intentos_motor` y trazabilidad completa.
    """
    intento_actual = registrar_intento_motor(estado_fb, seleccion)
    bolsa_id = str(seleccion["bolsa_id"])
    model_sel = None if seleccion.get("model") is None else str(seleccion["model"])
    paso_actual = (bolsa_id, model_sel)
    pasos_intentados = estado_fb.setdefault("pasos_intentados", set())
    pasos_intentados.add(paso_actual)
    estado_fb["bolsas_intentadas"].add(bolsa_id)
    bolsas_excluidas = estado_fb.setdefault("bolsas_excluidas", [])
    grupos_excluidos = estado_fb.setdefault("grupos_cuota_excluidos", set())
    pasos_excluidos = estado_fb.setdefault("pasos_excluidos", [])

    saltadas_prev = list(estado_fb["bolsas_saltadas"])
    motivos_prev = list(estado_fb["motivos_saltos"])
    estado_fb["bolsas_saltadas_prev"] = saltadas_prev
    estado_fb["motivos_saltos_prev"] = motivos_prev
    estado_fb["ultimo_resultado"] = resultado
    estado_fb["ultima_seleccion"] = seleccion

    # Hijo realmente en curso (`--detach` sin returncode): no clasificar ni reintentar todavia.
    if resultado.get("detached") and resultado.get("returncode") is None and not resultado.get("completado"):
        final = enriquecer_resultado_bolsa(
            resultado,
            seleccion,
            saltadas_prev,
            motivos_prev,
            intentos_motor=estado_fb.get("intentos_motor"),
        )
        return _adjuntar_validacion_cascada(final, estado_fb)

    diff_info: dict | None = None
    if resultado.get("timeout") or resultado.get("estado") == "detenido_por_timeout":
        diff_info = (inspeccionar_diff_fn or inspeccionar_diff_workspace)()
        resultado["diff_timeout"] = diff_info

    validacion = _validar_paso_cascada(seleccion, resultado, estado_fb)
    clasificacion = clasificar_fallo_ejecucion(
        resultado,
        seleccion=seleccion,
        validacion=validacion,
        cuotas=cuotas,
        diff_info=diff_info,
    )
    categoria = clasificacion["categoria"]
    motivo_cl = clasificacion["motivo_clasificado"]

    # --- Reglas 6 y 7: seguridad, secretos, procedencia, topes y auth/binario ausente ---
    if categoria in (CATEGORIA_SEGURIDAD, CATEGORIA_TOPE, CATEGORIA_AUTH_O_BINARIO):
        corte = clasificacion["corte"] or motivo_cl
        estado_fb["corte_cascada"] = corte
        estado_fb["bolsas_saltadas"] = saltadas_prev
        estado_fb["motivos_saltos"] = motivos_prev
        intento_actual["fallo_clasificado"] = motivo_cl
        if len(estado_fb.get("intentos_motor") or ()) == 1 or intento_actual.get("motivo_clasificado") == MOTIVO_CASCADA_DEFAULT:
            intento_actual["motivo_clasificado"] = motivo_cl
        resultado["completado"] = False
        resultado["escalar"] = True
        resultado["motivo_clasificado"] = motivo_cl
        resultado.setdefault("estado", "fallido")
        final = enriquecer_resultado_bolsa(
            resultado,
            seleccion,
            saltadas_prev,
            motivos_prev,
            intentos_motor=estado_fb.get("intentos_motor"),
            motivo_clasificado_override=motivo_cl,
        )
        return _adjuntar_validacion_cascada(final, estado_fb)

    # --- Regla 4: timeout de ejecucion (inspeccion de diff) ---
    if categoria == CATEGORIA_TIMEOUT:
        if (
            clasificacion["accion"] == "detener_y_escalar"
            or seleccion.get("politica") == POLITICA_OPENROUTER
            or estado_fb.get("reintentos_timeout", 0) >= 1
        ):
            motivo_to = (
                MOTIVO_TIMEOUT_CAMBIOS_AMBIGUOS
                if clasificacion["accion"] == "detener_y_escalar"
                else MOTIVO_REINTENTO_TIMEOUT
            )
            intento_actual["fallo_clasificado"] = motivo_to
            if seleccion.get("politica") != POLITICA_OPENROUTER or clasificacion["accion"] == "detener_y_escalar":
                if clasificacion["accion"] == "detener_y_escalar":
                    intento_actual["motivo_clasificado"] = motivo_to
                resultado["escalar"] = True
                resultado["motivo_clasificado"] = motivo_to
                estado_fb["corte_cascada"] = (
                    MOTIVO_TIMEOUT_CAMBIOS_AMBIGUOS
                    if clasificacion["accion"] == "detener_y_escalar"
                    else "timeout"
                )
            estado_fb["bolsas_saltadas"] = saltadas_prev
            estado_fb["motivos_saltos"] = motivos_prev
            final = enriquecer_resultado_bolsa(
                resultado,
                seleccion,
                saltadas_prev,
                motivos_prev,
                intentos_motor=estado_fb.get("intentos_motor"),
                motivo_clasificado_override=(
                    motivo_to
                    if (seleccion.get("politica") != POLITICA_OPENROUTER or clasificacion["accion"] == "detener_y_escalar")
                    else None
                ),
            )
            return _adjuntar_validacion_cascada(final, estado_fb)

        estado_fb["reintentos_timeout"] = 1
        intento_actual["fallo_clasificado"] = MOTIVO_REINTENTO_TIMEOUT
        estado_fb["task_override"] = construir_nota_continuacion_timeout(
            estado_fb.get("task_original") or "", diff_info
        )
        estado_fb["reintentar_mismo_paso"] = True
        estado_fb["seleccion_reintento"] = {
            **seleccion,
            "motivo_clasificado": MOTIVO_REINTENTO_TIMEOUT,
            "motivo_detalle": clasificacion["detalle"],
        }
        estado_fb["bolsas_saltadas"] = saltadas_prev
        estado_fb["motivos_saltos"] = motivos_prev
        return None

    # --- Regla 5: comando denegado por capacidad (distinto de barrera de seguridad) ---
    if categoria == CATEGORIA_CAPACIDAD:
        if clasificacion["accion"] == "conservar_resultado":
            rescate_cap = rescatar_salida_local_agy(str(resultado.get("stdout") or ""))
            resultado["completado"] = True
            resultado["estado"] = "completado"
            resultado["capacidad_conservada"] = True
            resultado["motivo_clasificado"] = MOTIVO_CAPACIDAD_CONSERVADO
            if isinstance(resultado.get("cierre"), dict):
                resultado["cierre"]["estado"] = "completado"
                resultado["cierre"]["verificado"] = True
                resultado["cierre"]["motivo_clasificado"] = MOTIVO_CAPACIDAD_CONSERVADO
                if rescate_cap["texto"] and not str(resultado["cierre"].get("response") or "").strip():
                    resultado["cierre"]["response"] = rescate_cap["texto"]
            traza = estado_fb.get("traza_validacion_cascada") or []
            if traza and not traza[-1].get("ok"):
                traza[-1]["ok"] = True
                traza[-1]["motivo"] = MOTIVO_CAPACIDAD_CONSERVADO
            intento_actual["fallo_clasificado"] = MOTIVO_CAPACIDAD_CONSERVADO
            if intento_actual.get("motivo_clasificado") == MOTIVO_CASCADA_DEFAULT:
                intento_actual["motivo_clasificado"] = MOTIVO_CAPACIDAD_CONSERVADO
            final = enriquecer_resultado_bolsa(
                resultado,
                seleccion,
                saltadas_prev,
                motivos_prev,
                intentos_motor=estado_fb.get("intentos_motor"),
                motivo_clasificado_override=MOTIVO_CAPACIDAD_CONSERVADO,
            )
            return _adjuntar_validacion_cascada(final, estado_fb)

        if estado_fb.get("reintentos_capacidad_gemini", 0) < 1:
            otro_gem = _buscar_otro_gemini(seleccion, estado_fb)
            if otro_gem is not None:
                gem_b, gem_m, en_restantes = otro_gem
                estado_fb["reintentos_capacidad_gemini"] = 1
                intento_actual["fallo_clasificado"] = MOTIVO_REINTENTO_CAPACIDAD_GEMINI
                estado_fb["task_override"] = inyectar_comandos_permitidos_prompt(
                    estado_fb.get("task_original") or ""
                )
                if paso_actual not in pasos_excluidos:
                    pasos_excluidos.append(paso_actual)
                estado_fb["bolsas_saltadas"] = [*saltadas_prev, bolsa_id]
                estado_fb["motivos_saltos"] = [*motivos_prev, MOTIVO_REINTENTO_CAPACIDAD_GEMINI]
                if en_restantes:
                    estado_fb["bolsa_actual"] = gem_b
                    estado_fb["modelo_actual"] = gem_m
                    estado_fb["_en_fallback"] = True
                    estado_fb["motivo_clasificado_siguiente"] = MOTIVO_REINTENTO_CAPACIDAD_GEMINI
                else:
                    estado_fb["reintentar_mismo_paso"] = True
                    estado_fb["seleccion_reintento"] = {
                        **seleccion,
                        "bolsa_id": gem_b,
                        "model": gem_m,
                        "motivo_clasificado": MOTIVO_REINTENTO_CAPACIDAD_GEMINI,
                        "motivo_detalle": "reintento_capacidad_gemini",
                    }
                return None

        # Solo tras fallar el reintento con otro Gemini, cae a Cline UNICAMENTE si el tier lo permite
        paso_cline = _buscar_paso_cline_en_tier(seleccion, estado_fb)
        if paso_cline is not None:
            cline_b, cline_m = paso_cline
            intento_actual["fallo_clasificado"] = MOTIVO_FALLBACK_CAPACIDAD_CLINE
            estado_fb["task_override"] = None
            if paso_actual not in pasos_excluidos:
                pasos_excluidos.append(paso_actual)
            if bolsa_id not in bolsas_excluidas:
                bolsas_excluidas.append(bolsa_id)
            estado_fb["bolsas_saltadas"] = [*saltadas_prev, bolsa_id]
            estado_fb["motivos_saltos"] = [*motivos_prev, MOTIVO_FALLBACK_CAPACIDAD_CLINE]
            estado_fb["bolsa_actual"] = cline_b
            estado_fb["modelo_actual"] = cline_m
            estado_fb["_en_fallback"] = True
            estado_fb["motivo_clasificado_siguiente"] = MOTIVO_FALLBACK_CAPACIDAD_CLINE
            return None

        # En mid / high (sin OpenRouter/Cline en el tier): detener y escalar
        intento_actual["fallo_clasificado"] = MOTIVO_CAPACIDAD_ESCALAR
        estado_fb["corte_cascada"] = MOTIVO_CAPACIDAD_ESCALAR
        resultado["completado"] = False
        resultado["escalar"] = True
        resultado["motivo_clasificado"] = MOTIVO_CAPACIDAD_ESCALAR
        resultado.setdefault("estado", "fallido")
        final = enriquecer_resultado_bolsa(
            resultado,
            seleccion,
            saltadas_prev,
            motivos_prev,
            intentos_motor=estado_fb.get("intentos_motor"),
            motivo_clasificado_override=MOTIVO_CAPACIDAD_ESCALAR,
        )
        return _adjuntar_validacion_cascada(final, estado_fb)

    # --- Regla 3: red / 5xx / 429 puntual con cuota restante (backoff + 1 reintento en agy) ---
    if categoria in (CATEGORIA_RED_5XX, CATEGORIA_429_CON_CUOTA):
        if estado_fb.get("reintentos_transitorios", 0) < 1:
            estado_fb["reintentos_transitorios"] = 1
            (dormir_fn or _dormir_backoff)(BACKOFF_TRANSITORIO_SEGUNDOS)
            intento_actual["fallo_clasificado"] = motivo_cl
            estado_fb["reintentar_mismo_paso"] = True
            estado_fb["seleccion_reintento"] = {
                **seleccion,
                "motivo_clasificado": motivo_cl,
                "motivo_detalle": clasificacion["detalle"],
            }
            estado_fb["bolsas_saltadas"] = saltadas_prev
            estado_fb["motivos_saltos"] = motivos_prev
            return None
        if categoria == CATEGORIA_RED_5XX:
            intento_actual["fallo_clasificado"] = MOTIVO_REINTENTO_RED_5XX
            estado_fb["corte_cascada"] = MOTIVO_REINTENTO_RED_5XX
            resultado["completado"] = False
            resultado["escalar"] = True
            resultado["motivo_clasificado"] = MOTIVO_REINTENTO_RED_5XX
            resultado.setdefault("estado", "fallido")
            final = enriquecer_resultado_bolsa(
                resultado,
                seleccion,
                saltadas_prev,
                motivos_prev,
                intentos_motor=estado_fb.get("intentos_motor"),
                motivo_clasificado_override=MOTIVO_REINTENTO_RED_5XX,
            )
            return _adjuntar_validacion_cascada(final, estado_fb)

    # --- Flujo de cascada (OK, cuota agotada real, salida vacia / parse error, validacion) ---
    debe_saltar, saltadas, motivos = evaluar_fallback_tras_ejecucion(
        seleccion,
        resultado,
        bolsas_saltadas=saltadas_prev,
        motivos_saltos=motivos_prev,
        politica=seleccion["politica"],
        ruta_breaker=ruta_breaker,
        cuotas=cuotas,
        config=config,
        pasos_excluidos=pasos_excluidos,
        bolsas_excluidas=bolsas_excluidas,
        grupos_cuota_excluidos=grupos_excluidos,
    )
    estado_fb["bolsas_saltadas"] = saltadas
    estado_fb["motivos_saltos"] = motivos

    corte_seg = _detectar_denegacion_seguridad(resultado, validacion=validacion)
    if corte_seg is not None:
        debe_saltar = False
        estado_fb["corte_cascada"] = corte_seg
        estado_fb["bolsas_saltadas"] = saltadas_prev
        estado_fb["motivos_saltos"] = motivos_prev
    elif validacion is not None and validacion["ok"]:
        debe_saltar = False
        estado_fb["bolsas_saltadas"] = saltadas_prev
        estado_fb["motivos_saltos"] = motivos_prev
    elif validacion is not None and not debe_saltar:
        corte = _motivo_corte_cascada(resultado, validacion)
        if corte is None and seleccion.get("politica") == POLITICA_CASCADA:
            debe_saltar = True
            saltadas = [*saltadas_prev, bolsa_id]
            motivos = [*motivos_prev, f"validacion:{validacion['motivo']}"[:_MAX_MOTIVO_VALIDACION]]
            estado_fb["bolsas_saltadas"] = saltadas
            estado_fb["motivos_saltos"] = motivos
        elif corte is not None:
            estado_fb["corte_cascada"] = corte
    elif (
        validacion is None
        and not debe_saltar
        and categoria in (CATEGORIA_SALIDA_VACIA, CATEGORIA_PARSE_ERROR)
        and seleccion.get("politica") == POLITICA_CASCADA
    ):
        debe_saltar = True
        saltadas = [*saltadas_prev, bolsa_id]
        motivos = [*motivos_prev, motivo_cl]
        estado_fb["bolsas_saltadas"] = saltadas
        estado_fb["motivos_saltos"] = motivos

    stderr_str = str(resultado.get("stderr") or "")
    motivo_ultimo = motivos[-1] if motivos else ""
    motivo_val = str(validacion.get("motivo") or "") if isinstance(validacion, dict) else ""
    es_cuota = categoria == CATEGORIA_CUOTA_AGOTADA or _es_motivo_cuota_agotada(
        f"{stderr_str}\n{motivo_ultimo}\n{motivo_val}"
    )
    grupo_actual = _grupo_cuota_de_bolsa(bolsa_id, seleccion=seleccion, config=config)

    if es_cuota and corte_seg is None and not (validacion is not None and validacion["ok"]):
        if bolsa_id not in bolsas_excluidas:
            bolsas_excluidas.append(bolsa_id)
        if grupo_actual:
            grupos_excluidos.add(grupo_actual)
        if seleccion.get("motor") == "agy":
            breaker_actual = cargar_estado_breaker(ruta_breaker)
            bloqueada_ya, _ = esta_bloqueada(bolsa_id, breaker_actual)
            if not bloqueada_ya:
                try:
                    cfg_brk = config if config is not None else cargar_config()
                    cooldown_brk = int(cfg_brk.get("cooldown_sin_reset_min", COOLDOWN_DEFAULT_MIN))
                except ConfigBolsasError:
                    cooldown_brk = COOLDOWN_DEFAULT_MIN
                bloquear_bolsa(
                    bolsa_id,
                    motivo_ultimo or motivo_val or "fallback_agy:cuota",
                    cooldown_min=cooldown_brk,
                    ruta=ruta_breaker,
                )

    if debe_saltar:
        if paso_actual not in pasos_excluidos:
            pasos_excluidos.append(paso_actual)

        pasos_restantes = _pasos_restantes_de_seleccion(seleccion, config=config)
        pasos_sig = [
            (cand_bolsa, cand_model)
            for cand_bolsa, cand_model, cand_grupo in pasos_restantes
            if cand_bolsa not in bolsas_excluidas
            and (not cand_grupo or cand_grupo not in grupos_excluidos)
            and (cand_bolsa, cand_model) not in pasos_excluidos
            and (cand_bolsa, cand_model) not in pasos_intentados
            and (cand_model is not None or cand_bolsa not in estado_fb["bolsas_intentadas"])
        ]
        if pasos_sig:
            sig_bolsa, sig_model = pasos_sig[0]
            if categoria == CATEGORIA_PARSE_ERROR:
                intento_actual["fallo_clasificado"] = MOTIVO_FALLBACK_PARSE_ERROR
                estado_fb["motivo_clasificado_siguiente"] = MOTIVO_FALLBACK_PARSE_ERROR
                estado_fb["motivos_saltos"] = [*motivos_prev, MOTIVO_FALLBACK_PARSE_ERROR]
            elif categoria == CATEGORIA_SALIDA_VACIA:
                intento_actual["fallo_clasificado"] = MOTIVO_FALLBACK_SALIDA_VACIA
                if sig_bolsa == "agy-gemini":
                    estado_fb["motivo_clasificado_siguiente"] = MOTIVO_FALLBACK_SALIDA_VACIA
                    estado_fb["motivos_saltos"] = [*motivos_prev, MOTIVO_FALLBACK_SALIDA_VACIA]
            elif es_cuota:
                intento_actual["fallo_clasificado"] = MOTIVO_FALLBACK_CUOTA
            else:
                intento_actual["fallo_clasificado"] = motivo_cl
            estado_fb["bolsa_actual"] = sig_bolsa
            estado_fb["modelo_actual"] = sig_model
            estado_fb["_en_fallback"] = True
            return None
        if es_cuota and grupo_actual and not estado_fb.get("corte_cascada"):
            estado_fb["corte_cascada"] = f"cuota_grupo_agotada:{grupo_actual}"
        estado_fb["bolsas_saltadas"] = saltadas_prev
        estado_fb["motivos_saltos"] = motivos_prev
    elif (
        es_cuota
        and grupo_actual
        and corte_seg is None
        and not (validacion is not None and validacion["ok"])
        and not estado_fb.get("corte_cascada")
    ):
        estado_fb["corte_cascada"] = f"cuota_grupo_agotada:{grupo_actual}"

    motivo_final_ov: str | None = None
    if categoria in (
        CATEGORIA_CUOTA_AGOTADA,
        CATEGORIA_PARSE_ERROR,
        CATEGORIA_SALIDA_VACIA,
        CATEGORIA_ERROR_TAREA,
    ) and not (validacion is not None and validacion["ok"]):
        intento_actual["fallo_clasificado"] = motivo_cl
        if es_cuota and not resultado.get("completado"):
            resultado["escalar"] = True
            motivo_final_ov = MOTIVO_FALLBACK_CUOTA
        elif categoria in (CATEGORIA_PARSE_ERROR, CATEGORIA_SALIDA_VACIA) and not resultado.get("completado"):
            motivo_final_ov = motivo_cl

    final = enriquecer_resultado_bolsa(
        resultado,
        seleccion,
        estado_fb["bolsas_saltadas"],
        estado_fb["motivos_saltos"],
        intentos_motor=estado_fb.get("intentos_motor"),
        motivo_clasificado_override=motivo_final_ov,
    )
    return _adjuntar_validacion_cascada(final, estado_fb)


_MOTIVOS_PERSISTIR_LEDGER = frozenset(
    {
        MOTIVO_CORTE_SEGURIDAD,
        MOTIVO_CORTE_SECRETOS,
        MOTIVO_CORTE_PROCEDENCIA,
        MOTIVO_CORTE_TOPE,
        MOTIVO_CORTE_ITERACIONES,
        MOTIVO_CORTE_TIEMPO,
        MOTIVO_ESCALAR_AUTH_O_BINARIO,
        MOTIVO_TIMEOUT_CAMBIOS_AMBIGUOS,
        MOTIVO_REINTENTO_TIMEOUT,
        MOTIVO_CAPACIDAD_CONSERVADO,
        MOTIVO_CAPACIDAD_ESCALAR,
        MOTIVO_REINTENTO_RED_5XX,
        MOTIVO_FALLBACK_CUOTA,
        MOTIVO_FALLBACK_PARSE_ERROR,
        MOTIVO_FALLBACK_SALIDA_VACIA,
    }
)


def persistir_cierre_escalamiento_ledger(
    final: dict,
    clave: str | None,
    panel: Path | None,
) -> None:
    """Garantiza que `motivo_clasificado` e `intentos_motor` queden persistidos en el ledger JSONL.

    Cubre cierres y escalamientos de `runner.py` / `bolsas_motores.py` (incluidos cortes por
    seguridad/stderr, auth/binario ausente, timeout y resultado conservado por capacidad), sin
    duplicar registros ya escritos ni alterar fallos simples de `politica=openrouter`.
    """
    if clave is None or panel is None or not isinstance(final, dict):
        return
    if final.get("detached") and final.get("returncode") is None and not final.get("completado"):
        return
    motivo_cl = str(final.get("motivo_clasificado") or "")
    estado_final = str(
        final.get("estado")
        or (final.get("cierre") or {}).get("estado")
        or ("detenido_por_timeout" if final.get("timeout") else ("completado" if final.get("completado") else "fallido"))
    )
    debe_persistir = (
        bool(final.get("escalar"))
        or bool(final.get("capacidad_conservada"))
        or bool(final.get("error_cascada"))
        or (bool(final.get("timeout")) and final.get("politica") != POLITICA_OPENROUTER)
        or (motivo_cl in _MOTIVOS_PERSISTIR_LEDGER and final.get("politica") != POLITICA_OPENROUTER)
    )
    if not debe_persistir:
        return
    from src.core.ledger import leer_ledger

    registros = leer_ledger(Path(panel))
    ultimo_clave = next((r for r in reversed(registros) if r.get("clave") == clave), None)
    if (
        ultimo_clave is not None
        and ultimo_clave.get("estado") == estado_final
        and ultimo_clave.get("motivo_clasificado") == final.get("motivo_clasificado")
        and ultimo_clave.get("intentos_motor") == final.get("intentos_motor")
    ):
        return
    extra: dict = {
        "agent_id": final.get("agent_id"),
        "verificado": bool(final.get("completado")),
        **extraer_traza_motor(final),
    }
    if final.get("escalar"):
        extra["escalar"] = True
    if isinstance(final.get("error_cascada"), dict):
        corte = final["error_cascada"].get("cascada_detenida_por") or final["error_cascada"].get("motivo")
        if corte:
            extra["corte_cascada"] = corte
    if isinstance(final.get("diff_timeout"), dict):
        extra["diff_timeout"] = {
            "estado": final["diff_timeout"].get("estado"),
            "motivo": final["diff_timeout"].get("motivo"),
        }
    if final.get("salida"):
        extra["salida"] = final["salida"]
    anotar_despacho(clave, Path(panel), estado=estado_final, extra=extra)


def anotar_escalamiento_sin_bolsa(
    agent_id: str,
    exc: Exception,
    clave: str | None,
    panel: Path | None,
    *,
    politica: str | None = None,
) -> None:
    """Persiste en el ledger un escalamiento previo al spawn (p. ej. `escalar_auth_o_binario`)."""
    if clave is None or panel is None:
        return
    msg = str(exc)
    if MOTIVO_ESCALAR_AUTH_O_BINARIO not in msg:
        return
    extra: dict = {
        "agent_id": agent_id,
        "verificado": False,
        "escalar": True,
        "motivo_clasificado": MOTIVO_ESCALAR_AUTH_O_BINARIO,
        "motivo": msg[:300],
        "intentos_motor": [
            {
                "intento": 1,
                "politica": politica or POLITICA_CASCADA,
                "bolsa_id": "agy-gemini",
                "motor": "agy",
                "model": None,
                "motivo_clasificado": MOTIVO_ESCALAR_AUTH_O_BINARIO,
                "fallo_clasificado": MOTIVO_ESCALAR_AUTH_O_BINARIO,
                "motivo_detalle": msg[:300],
            }
        ],
    }
    anotar_despacho(clave, Path(panel), estado="fallido", extra=extra)


_MAX_TASK_CASCADA = 16000
_CLAVES_SELECCION_CASCADA = (
    "agent_id",
    "tier",
    "bolsa_id",
    "grupo_cuota",
    "motor",
    "provider",
    "model",
    "prioridad",
    "politica",
    "validar_cada_paso",
    "modo_permisos",
    "motivo_seleccion",
    "motivo_clasificado",
    "motivo_detalle",
    "motivo_override",
    "candidatas_restantes",
    "pasos_restantes",
    "cuota_bolsa",
    "cuota_no_verificada",
)
_MOTIVOS_CIERRE_RC0 = frozenset(
    {
        "muerte_silenciosa_sin_done",
        "respuesta_vacia_agy",
        "parse_error",
        "comando_denegado_capacidad",
        "acciones_denegadas_headless",
    }
)


def _ruta_error_de_salida(ruta_salida: Path | str, ruta_error: Path | str | None = None) -> Path | None:
    if ruta_error:
        return Path(ruta_error)
    from src.core.eventos import _tag_desde_ruta

    tag = _tag_desde_ruta(ruta_salida)
    if tag is None:
        return None
    return Path(ruta_salida).with_name(f"deleg_{tag}.err.txt")


def _serializar_seleccion_cascada(seleccion: dict) -> dict:
    from src.core.redaccion import redactar_texto

    datos: dict = {}
    for clave in _CLAVES_SELECCION_CASCADA:
        val = seleccion.get(clave)
        if val is None:
            continue
        if clave in ("motivo_seleccion", "motivo_detalle", "motivo_override") and isinstance(val, str):
            datos[clave] = redactar_texto(val, max_len=500)
        elif clave == "pasos_restantes" and isinstance(val, list):
            datos[clave] = [dict(p) if isinstance(p, dict) else p for p in val]
        elif clave == "candidatas_restantes" and isinstance(val, list):
            datos[clave] = list(val)
        elif clave == "cuota_bolsa" and isinstance(val, dict):
            datos[clave] = dict(val)
        else:
            datos[clave] = val
    return datos


def _serializar_estado_fb(estado_fb: dict, seleccion: dict) -> dict:
    from src.core.redaccion import redactar_texto

    if isinstance(seleccion, dict) and seleccion.get("bolsa_id"):
        registrar_intento_motor(estado_fb, seleccion)
    bolsa_id = str(seleccion.get("bolsa_id") or "")
    model_sel = None if seleccion.get("model") is None else str(seleccion.get("model"))
    pasos_int = set(estado_fb.get("pasos_intentados") or ())
    if bolsa_id:
        pasos_int.add((bolsa_id, model_sel))
    bolsas_int = set(estado_fb.get("bolsas_intentadas") or ())
    if bolsa_id:
        bolsas_int.add(bolsa_id)
    pasos_excl = [
        [str(p[0]), None if p[1] is None else str(p[1])]
        for p in _normalizar_pasos_excluidos(estado_fb.get("pasos_excluidos"))
    ]
    intentos_limpios: list[dict] = []
    for item in estado_fb.get("intentos_motor") or ():
        if not isinstance(item, dict):
            continue
        copia = dict(item)
        for campo in ("motivo_detalle", "motivo_override"):
            if isinstance(copia.get(campo), str):
                copia[campo] = redactar_texto(copia[campo], max_len=500)
        intentos_limpios.append(copia)
    return {
        "bolsa_actual": estado_fb.get("bolsa_actual"),
        "modelo_actual": estado_fb.get("modelo_actual"),
        "_en_fallback": bool(estado_fb.get("_en_fallback")),
        "motivo_override": (
            redactar_texto(estado_fb["motivo_override"], max_len=MAX_LEN_MOTIVO_OVERRIDE)
            if estado_fb.get("motivo_override")
            else None
        ),
        "bolsas_saltadas": [str(b) for b in (estado_fb.get("bolsas_saltadas") or ())],
        "motivos_saltos": [
            redactar_texto(str(m), max_len=300) for m in (estado_fb.get("motivos_saltos") or ())
        ],
        "bolsas_saltadas_prev": [str(b) for b in (estado_fb.get("bolsas_saltadas_prev") or ())],
        "motivos_saltos_prev": [
            redactar_texto(str(m), max_len=300)
            for m in (estado_fb.get("motivos_saltos_prev") or ())
        ],
        "bolsas_excluidas": [str(b) for b in (estado_fb.get("bolsas_excluidas") or ())],
        "grupos_cuota_excluidos": sorted(
            str(g) for g in (estado_fb.get("grupos_cuota_excluidos") or ()) if g
        ),
        "pasos_excluidos": sorted(pasos_excl, key=lambda x: (x[0], x[1] or "")),
        "bolsas_intentadas": sorted(str(b) for b in bolsas_int if b),
        "pasos_intentados": sorted(
            [[str(p[0]), None if p[1] is None else str(p[1])] for p in pasos_int],
            key=lambda x: (x[0], x[1] or ""),
        ),
        "intentos_motor": intentos_limpios,
        "traza_validacion_cascada": [
            dict(v) for v in (estado_fb.get("traza_validacion_cascada") or ()) if isinstance(v, dict)
        ],
        "corte_cascada": estado_fb.get("corte_cascada"),
        "reintentos_transitorios": int(estado_fb.get("reintentos_transitorios", 0) or 0),
        "reintentos_timeout": int(estado_fb.get("reintentos_timeout", 0) or 0),
        "reintentos_capacidad_gemini": int(estado_fb.get("reintentos_capacidad_gemini", 0) or 0),
        "motivo_clasificado_siguiente": estado_fb.get("motivo_clasificado_siguiente"),
    }


def _restaurar_estado_fb(ctx: dict, seleccion: dict) -> dict:
    raw = ctx.get("estado_fb") if isinstance(ctx.get("estado_fb"), dict) else {}
    estado = iniciar_estado_fallback(
        raw.get("bolsa_actual"),
        raw.get("modelo_actual"),
        motivo_override=raw.get("motivo_override") or ctx.get("motivo_override"),
        task=ctx.get("task") or "",
    )
    estado["_en_fallback"] = bool(raw.get("_en_fallback"))
    estado["task_override"] = ctx.get("task_override")
    estado["bolsas_saltadas"] = list(raw.get("bolsas_saltadas") or ())
    estado["motivos_saltos"] = list(raw.get("motivos_saltos") or ())
    estado["bolsas_saltadas_prev"] = list(raw.get("bolsas_saltadas_prev") or ())
    estado["motivos_saltos_prev"] = list(raw.get("motivos_saltos_prev") or ())
    estado["bolsas_excluidas"] = list(raw.get("bolsas_excluidas") or ())
    estado["grupos_cuota_excluidos"] = {
        str(g) for g in (raw.get("grupos_cuota_excluidos") or ()) if g
    }
    estado["pasos_excluidos"] = sorted(_normalizar_pasos_excluidos(raw.get("pasos_excluidos")), key=lambda x: (x[0], x[1] or ""))
    estado["bolsas_intentadas"] = {str(b) for b in (raw.get("bolsas_intentadas") or ()) if b}
    estado["pasos_intentados"] = _normalizar_pasos_excluidos(raw.get("pasos_intentados"))
    estado["intentos_motor"] = [
        dict(i) for i in (raw.get("intentos_motor") or ()) if isinstance(i, dict)
    ]
    if estado["intentos_motor"]:
        estado["_ultimo_intento_sel"] = seleccion
    estado["traza_validacion_cascada"] = [
        dict(v) for v in (raw.get("traza_validacion_cascada") or ()) if isinstance(v, dict)
    ]
    estado["corte_cascada"] = raw.get("corte_cascada")
    estado["reintentos_transitorios"] = int(raw.get("reintentos_transitorios", 0) or 0)
    estado["reintentos_timeout"] = int(raw.get("reintentos_timeout", 0) or 0)
    estado["reintentos_capacidad_gemini"] = int(raw.get("reintentos_capacidad_gemini", 0) or 0)
    estado["motivo_clasificado_siguiente"] = raw.get("motivo_clasificado_siguiente")
    return estado


def guardar_contexto_cascada(
    ruta_salida: Path | str,
    seleccion: dict,
    estado_fb: dict,
    *,
    task: str,
    timeout: int = 0,
    json_output: bool = True,
    yolo: bool = True,
    espera: float = 0,
    tope_usd: float | None = None,
    flujo: str | None = None,
    max_iteraciones: int | None = None,
    max_minutos: float | None = None,
    tope_flujo_usd: float | None = None,
    proposito: str | None = None,
    clave: str | None = None,
    panel: Path | str | None = None,
    ruta_error: Path | str | None = None,
) -> Path | None:
    """Persiste `deleg_<tag>.cascada.json` (redactado, sin secretos) para continuar cascada detached."""
    from src.core.eventos import _ruta_hermana
    from src.core.redaccion import redactar_texto

    ruta_cascada = _ruta_hermana(ruta_salida, "cascada")
    if ruta_cascada is None:
        return None
    task_segura = redactar_texto(task or "", max_len=_MAX_TASK_CASCADA)
    task_ov = estado_fb.get("task_override")
    task_ov_segura = (
        redactar_texto(task_ov, max_len=_MAX_TASK_CASCADA)
        if isinstance(task_ov, str) and task_ov.strip()
        else None
    )
    payload = {
        "version": 1,
        "agent_id": seleccion.get("agent_id"),
        "clave": clave,
        "panel": str(panel) if panel is not None else None,
        "politica": seleccion.get("politica"),
        "tier": seleccion.get("tier"),
        "task": task_segura,
        "task_override": task_ov_segura,
        "timeout": int(timeout or 0),
        "json_output": bool(json_output),
        "yolo": bool(yolo),
        "espera": float(espera or 0),
        "tope_usd": tope_usd,
        "flujo": flujo,
        "max_iteraciones": max_iteraciones,
        "max_minutos": max_minutos,
        "tope_flujo_usd": tope_flujo_usd,
        "proposito": proposito,
        "motivo_override": (
            redactar_texto(estado_fb["motivo_override"], max_len=MAX_LEN_MOTIVO_OVERRIDE)
            if estado_fb.get("motivo_override")
            else None
        ),
        "ruta_salida": str(ruta_salida),
        "ruta_error": str(ruta_error) if ruta_error is not None else None,
        "seleccion": _serializar_seleccion_cascada(seleccion),
        "estado_fb": _serializar_estado_fb(estado_fb, seleccion),
    }
    try:
        ruta_cascada.parent.mkdir(parents=True, exist_ok=True)
        ruta_cascada.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return ruta_cascada
    except OSError as exc:
        logger.warning(f"No se pudo escribir contexto de cascada en {ruta_cascada}: {exc}")
        return None


def persistir_contexto_si_detached(
    resultado: dict,
    seleccion: dict,
    estado_fb: dict,
    **kwargs,
) -> Path | None:
    """Guarda `deleg_<tag>.cascada.json` solo si el despacho quedo corriendo bajo `cascada`."""
    if not isinstance(resultado, dict):
        return None
    if not (
        resultado.get("detached")
        and resultado.get("returncode") is None
        and not resultado.get("completado")
        and resultado.get("salida")
    ):
        return None
    if seleccion.get("politica") != POLITICA_CASCADA:
        return None
    return guardar_contexto_cascada(
        resultado["salida"],
        seleccion,
        estado_fb,
        clave=resultado.get("clave"),
        ruta_error=resultado.get("error"),
        **kwargs,
    )


def cargar_contexto_cascada(ruta_salida: Path | str) -> dict | None:
    """Lee `deleg_<tag>.cascada.json`; None si falta o esta corrupto."""
    from src.core.eventos import _ruta_hermana

    ruta_cascada = _ruta_hermana(ruta_salida, "cascada")
    if ruta_cascada is None or not ruta_cascada.is_file():
        return None
    try:
        datos = json.loads(ruta_cascada.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return datos if isinstance(datos, dict) else None


def _cargar_cierre_detached(ruta: Path, cierre: dict | None) -> tuple[dict | None, str | None]:
    from src.core.eventos import _ruta_hermana, buscar_evento_done

    ruta_cierre = _ruta_hermana(ruta, "cierre")
    cierre_disco: dict = {}
    if ruta_cierre is not None and ruta_cierre.is_file():
        try:
            crudo = json.loads(ruta_cierre.read_text(encoding="utf-8"))
            if isinstance(crudo, dict):
                cierre_disco = crudo
        except (OSError, json.JSONDecodeError):
            cierre_disco = {}
    if isinstance(cierre, dict):
        return ({**cierre_disco, **cierre} if cierre_disco else dict(cierre)), None
    if cierre_disco:
        return cierre_disco, None
    if buscar_evento_done(ruta) is not None:
        from src.core.cierre import cerrar_despacho

        return cerrar_despacho(ruta, gracia=0.0, continuar_cascada=False), None
    ruta_meta = _ruta_hermana(ruta, "meta")
    if ruta_meta is not None and ruta_meta.is_file():
        try:
            meta = json.loads(ruta_meta.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            meta = {}
        pid = meta.get("pid") if isinstance(meta, dict) else None
        if isinstance(pid, int) and not isinstance(pid, bool) and presupuesto.pid_vivo(pid):
            return None, "en_curso"
        from src.core.cierre import cerrar_despacho

        return cerrar_despacho(ruta, gracia=0.0, continuar_cascada=False), None
    return None, "sin_cierre"


def _construir_resultado_detached(
    ruta: Path,
    ctx: dict,
    seleccion: dict,
    cierre_eff: dict,
    agent_id: str,
) -> dict:
    try:
        stdout = ruta.read_text(encoding="utf-8", errors="replace")[-_MAX_LECTURA_VALIDACION:]
    except OSError:
        stdout = ""
    err_path = _ruta_error_de_salida(ruta, ctx.get("ruta_error"))
    try:
        stderr = (
            err_path.read_text(encoding="utf-8", errors="replace")[-_MAX_LECTURA_VALIDACION:]
            if err_path is not None and err_path.is_file()
            else ""
        )
    except OSError:
        stderr = ""

    estado_cierre = str(cierre_eff.get("estado") or "fallido")
    motivo_fallo = str(cierre_eff.get("motivo_fallo") or "")
    motivo_cierre = str(cierre_eff.get("motivo") or "").strip()
    error_cierre = str(cierre_eff.get("error") or "").strip()

    if cierre_eff.get("returncode") is not None:
        rc = cierre_eff["returncode"]
    elif motivo_fallo in _MOTIVOS_CIERRE_RC0:
        rc = 0
    elif (
        estado_cierre
        in (
            "detenido_por_tope",
            "detenido_por_iteraciones",
            "detenido_por_tiempo",
            "detenido_por_timeout",
            "detenido_por_barrera",
            "procedencia_rechazada",
        )
        or stderr.strip()
        or error_cierre
        or (motivo_cierre and motivo_cierre not in _MOTIVOS_CIERRE_RC0)
    ):
        rc = 1
    else:
        obj_out = parsear_salida_agy(stdout) if stdout.strip() else None
        if isinstance(obj_out, dict) and (
            obj_out.get("error") or str(obj_out.get("status") or "").strip().upper() not in ("", "SUCCESS")
        ):
            rc = 1
        else:
            rc = 0

    resultado_intento: dict = {
        "agent_id": agent_id,
        "provider": seleccion.get("provider"),
        "model": seleccion.get("model"),
        "bolsa_id": seleccion.get("bolsa_id"),
        "motor": seleccion.get("motor"),
        "detached": False,
        "completado": False,
        "returncode": rc,
        "estado": estado_cierre,
        "salida": str(ruta),
        "clave": ctx.get("clave") or cierre_eff.get("clave"),
        "stdout": stdout,
        "stderr": stderr,
        "cierre": cierre_eff,
    }
    for campo in ("motivo", "motivo_fallo", "barrera", "error"):
        if cierre_eff.get(campo) is not None:
            resultado_intento[campo] = cierre_eff[campo]
    if estado_cierre == "detenido_por_tope":
        resultado_intento["detenido_por_tope"] = True
    elif estado_cierre == "detenido_por_iteraciones":
        resultado_intento["detenido_por_iteraciones"] = True
    elif estado_cierre == "detenido_por_tiempo":
        resultado_intento["detenido_por_tiempo"] = True
    elif estado_cierre == "detenido_por_timeout":
        resultado_intento["timeout"] = True
    return resultado_intento


def continuar_cascada_detached(
    ruta_salida: Path | str,
    *,
    cierre: dict | None = None,
    lanzar_fn=None,
    cuotas: dict | None = None,
    config: dict | None = None,
    ruta_config_path: Path | str | None = None,
    ruta_breaker_path: Path | str | None = None,
    dormir_fn=None,
    inspeccionar_diff_fn=None,
    espera: float | None = None,
) -> dict:
    """Continua la cascada tras el cierre fallido de un despacho `detach=True`.

    1. Lee `deleg_<tag>.cascada.json` y el cierre del intento que termino.
    2. Si el intento fue `completado`, no hace nada (`continuado=False, motivo='completado'`).
    3. Clasifica el fallo con `clasificar_fallo_ejecucion` / `avanzar_o_cerrar_fallback`:
       - Bloqueos de seguridad, secretos, procedencia, tope, auth/binario ausente o cuotas del tier
         agotadas (sin pasos validos restantes): detiene y escala sin reintentar.
       - Fallo reintentable con paso valido siguiente en el tier (sin repetir `bolsa_id + model`):
         lanza el siguiente paso con `detach=True` heredando `intentos_motor`, `bolsas_saltadas`,
         `motivos_saltos`, `flujo`, `tope_usd`, `max_iteraciones`, `max_minutos` y `proposito`.
       - Sin pasos validos restantes: devuelve `continuado=False, motivo='cascada_agotada'`.
    """
    from src.core.eventos import _ruta_hermana
    from src.core.ledger import clave_idempotencia

    ruta = Path(ruta_salida)
    ctx = cargar_contexto_cascada(ruta)
    cierre_eff, motivo_sin_cierre = _cargar_cierre_detached(ruta, cierre)

    if isinstance(cierre_eff, dict) and cierre_eff.get("estado") in ESTADOS_COMPLETADOS:
        intentos_prev = (
            list((ctx.get("estado_fb") or {}).get("intentos_motor") or [])
            if isinstance(ctx, dict)
            else []
        )
        return {
            "continuado": False,
            "motivo": "completado",
            "cierre": cierre_eff,
            "intentos_motor": intentos_prev,
        }
    if ctx is None:
        return {"continuado": False, "motivo": "sin_contexto_cascada", "cierre": cierre_eff}
    if cierre_eff is None:
        return {
            "continuado": False,
            "motivo": motivo_sin_cierre or "sin_cierre",
            "cierre": None,
            "intentos_motor": list((ctx.get("estado_fb") or {}).get("intentos_motor") or []),
        }
    if isinstance(ctx.get("continuacion_lanzada"), dict):
        return {
            "continuado": False,
            "motivo": "ya_continuado",
            "cierre": cierre_eff,
            "nuevo_despacho": dict(ctx["continuacion_lanzada"]),
            "intentos_motor": list((ctx.get("estado_fb") or {}).get("intentos_motor") or []),
        }

    seleccion = dict(ctx.get("seleccion") or {})
    estado_fb = _restaurar_estado_fb(ctx, seleccion)
    agent_id = str(ctx.get("agent_id") or seleccion.get("agent_id") or cierre_eff.get("agent_id") or "")
    politica = str(ctx.get("politica") or seleccion.get("politica") or POLITICA_CASCADA)
    if politica != POLITICA_CASCADA or not agent_id:
        return {
            "continuado": False,
            "motivo": "politica_sin_cascada",
            "cierre": cierre_eff,
            "intentos_motor": [dict(i) for i in (estado_fb.get("intentos_motor") or [])],
        }

    resultado_intento = _construir_resultado_detached(ruta, ctx, seleccion, cierre_eff, agent_id)
    panel_path = Path(ctx["panel"]) if ctx.get("panel") else None
    final = avanzar_o_cerrar_fallback(
        seleccion,
        resultado_intento,
        estado_fb,
        dormir_fn=dormir_fn,
        inspeccionar_diff_fn=inspeccionar_diff_fn,
        cuotas=cuotas,
        config=config,
        ruta_breaker=ruta_breaker_path,
    )
    if final is not None:
        if final.get("capacidad_conservada") and final.get("completado"):
            return {
                "continuado": False,
                "motivo": "completado",
                "cierre": final.get("cierre") or cierre_eff,
                "resultado": final,
                "intentos_motor": [
                    dict(i)
                    for i in (final.get("intentos_motor") or estado_fb.get("intentos_motor") or [])
                ],
            }
        persistir_cierre_escalamiento_ledger(final, ctx.get("clave"), panel_path)
        corte = estado_fb.get("corte_cascada")
        if corte or final.get("escalar"):
            motivo_det = str(final.get("motivo_clasificado") or corte or "detenido_sin_reintento")
        else:
            motivo_det = "cascada_agotada"
        return {
            "continuado": False,
            "motivo": motivo_det,
            "motivo_clasificado": final.get("motivo_clasificado"),
            "escalar": bool(final.get("escalar")),
            "corte_cascada": corte,
            "cierre": cierre_eff,
            "resultado": final,
            "intentos_motor": [
                dict(i)
                for i in (final.get("intentos_motor") or estado_fb.get("intentos_motor") or [])
            ],
            "bolsas_saltadas": list(estado_fb.get("bolsas_saltadas") or []),
            "motivos_saltos": list(estado_fb.get("motivos_saltos") or []),
        }

    try:
        nueva_seleccion, cierre_fb = resolver_siguiente_bolsa(
            agent_id,
            estado_fb,
            politica=politica,
            dry_run=False,
            config=config,
            cuotas=cuotas,
            ruta_config_path=ruta_config_path,
            ruta_breaker_path=ruta_breaker_path,
        )
    except BolsaNoDisponibleError as exc:
        anotar_escalamiento_sin_bolsa(agent_id, exc, ctx.get("clave"), panel_path, politica=politica)
        es_auth = MOTIVO_ESCALAR_AUTH_O_BINARIO in str(exc)
        return {
            "continuado": False,
            "motivo": MOTIVO_ESCALAR_AUTH_O_BINARIO if es_auth else "cascada_agotada",
            "motivo_clasificado": (
                MOTIVO_ESCALAR_AUTH_O_BINARIO if es_auth else MOTIVO_FALLBACK_CUOTA
            ),
            "escalar": True,
            "detalle": str(exc),
            "cierre": cierre_eff,
            "intentos_motor": [dict(i) for i in (estado_fb.get("intentos_motor") or [])],
            "bolsas_saltadas": list(estado_fb.get("bolsas_saltadas") or []),
            "motivos_saltos": list(estado_fb.get("motivos_saltos") or []),
        }
    if cierre_fb is not None or nueva_seleccion is None:
        if cierre_fb is not None:
            persistir_cierre_escalamiento_ledger(cierre_fb, ctx.get("clave"), panel_path)
        return {
            "continuado": False,
            "motivo": "cascada_agotada",
            "motivo_clasificado": (cierre_fb or {}).get("motivo_clasificado"),
            "escalar": bool((cierre_fb or {}).get("escalar")),
            "cierre": cierre_eff,
            "resultado": cierre_fb,
            "intentos_motor": [dict(i) for i in (estado_fb.get("intentos_motor") or [])],
            "bolsas_saltadas": list(estado_fb.get("bolsas_saltadas") or []),
            "motivos_saltos": list(estado_fb.get("motivos_saltos") or []),
        }

    tarea_sig = estado_fb.get("task_override") or ctx.get("task") or ""
    espera_sig = ctx.get("espera", 0) if espera is None else espera
    intento_num = len(estado_fb.get("intentos_motor") or [])
    clave_sig = clave_idempotencia(
        agent_id,
        f"{tarea_sig}\x00cascada:{intento_num}:{nueva_seleccion['bolsa_id']}:{nueva_seleccion.get('model')}",
    )
    estado_fb["bolsa_actual"] = nueva_seleccion["bolsa_id"]
    estado_fb["modelo_actual"] = nueva_seleccion.get("model")
    estado_fb["_seleccion_preseleccionada"] = nueva_seleccion

    if lanzar_fn is None:
        from src.core.runner import lanzar_agente_rol

        resultado_nuevo = lanzar_agente_rol(
            agent_id,
            tarea_sig,
            timeout=int(ctx.get("timeout", 0) or 0),
            json_output=bool(ctx.get("json_output", True)),
            dry_run=False,
            yolo=bool(ctx.get("yolo", True)),
            detach=True,
            espera=espera_sig,
            forzar=True,
            tope_usd=ctx.get("tope_usd"),
            flujo=ctx.get("flujo"),
            max_iteraciones=ctx.get("max_iteraciones"),
            max_minutos=ctx.get("max_minutos"),
            tope_flujo_usd=ctx.get("tope_flujo_usd"),
            proposito=ctx.get("proposito"),
            bolsa=nueva_seleccion["bolsa_id"],
            modelo=nueva_seleccion.get("model"),
            politica=politica,
            motivo_override=ctx.get("motivo_override"),
            dormir_fn=dormir_fn,
            inspeccionar_diff_fn=inspeccionar_diff_fn,
            _estado_cascada=estado_fb,
            _clave_override=clave_sig,
        )
    else:
        crudo_nuevo = lanzar_fn(
            agent_id,
            tarea_sig,
            detach=True,
            espera=espera_sig,
            forzar=True,
            bolsa=nueva_seleccion["bolsa_id"],
            modelo=nueva_seleccion.get("model"),
            politica=politica,
            flujo=ctx.get("flujo"),
            tope_usd=ctx.get("tope_usd"),
            max_iteraciones=ctx.get("max_iteraciones"),
            max_minutos=ctx.get("max_minutos"),
            tope_flujo_usd=ctx.get("tope_flujo_usd"),
            proposito=ctx.get("proposito"),
            motivo_override=ctx.get("motivo_override"),
        )
        resultado_nuevo = dict(crudo_nuevo) if isinstance(crudo_nuevo, Mapping) else {}
        resultado_nuevo = enriquecer_resultado_bolsa(
            resultado_nuevo,
            nueva_seleccion,
            list(estado_fb.get("bolsas_saltadas") or []),
            list(estado_fb.get("motivos_saltos") or []),
            intentos_motor=estado_fb.get("intentos_motor"),
        )
        nueva_salida = resultado_nuevo.get("salida")
        if nueva_salida and not resultado_nuevo.get("completado"):
            ruta_cascada_nueva = _ruta_hermana(nueva_salida, "cascada")
            if ruta_cascada_nueva is not None and not ruta_cascada_nueva.exists():
                estado_fb.pop("_seleccion_preseleccionada", None)
                guardar_contexto_cascada(
                    nueva_salida,
                    nueva_seleccion,
                    estado_fb,
                    task=ctx.get("task") or tarea_sig,
                    timeout=int(ctx.get("timeout", 0) or 0),
                    json_output=bool(ctx.get("json_output", True)),
                    yolo=bool(ctx.get("yolo", True)),
                    espera=espera_sig,
                    tope_usd=ctx.get("tope_usd"),
                    flujo=ctx.get("flujo"),
                    max_iteraciones=ctx.get("max_iteraciones"),
                    max_minutos=ctx.get("max_minutos"),
                    tope_flujo_usd=ctx.get("tope_flujo_usd"),
                    proposito=ctx.get("proposito"),
                    clave=resultado_nuevo.get("clave") or clave_sig,
                    panel=ctx.get("panel"),
                    ruta_error=resultado_nuevo.get("error"),
                )

    for bloqueo_key in ("bloqueado_por_presupuesto", "bloqueado_por_concurrencia", "omitido"):
        if resultado_nuevo.get(bloqueo_key):
            return {
                "continuado": False,
                "motivo": bloqueo_key,
                "nuevo_despacho": resultado_nuevo,
                "cierre": cierre_eff,
                "intentos_motor": [
                    dict(i)
                    for i in (resultado_nuevo.get("intentos_motor") or estado_fb.get("intentos_motor") or [])
                ],
                "bolsas_saltadas": list(estado_fb.get("bolsas_saltadas") or []),
                "motivos_saltos": list(estado_fb.get("motivos_saltos") or []),
            }

    ruta_cascada = _ruta_hermana(ruta, "cascada")
    if ruta_cascada is not None:
        ctx["continuacion_lanzada"] = {
            "salida": resultado_nuevo.get("salida"),
            "clave": resultado_nuevo.get("clave"),
            "pid": resultado_nuevo.get("pid"),
            "bolsa_id": nueva_seleccion.get("bolsa_id"),
            "model": nueva_seleccion.get("model"),
        }
        try:
            ruta_cascada.write_text(json.dumps(ctx, ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError:
            pass

    return {
        "continuado": True,
        "motivo": nueva_seleccion.get("motivo_clasificado") or MOTIVO_CASCADA_DEFAULT,
        "nuevo_despacho": resultado_nuevo,
        "seleccion_siguiente": nueva_seleccion,
        "intentos_motor": [
            dict(i)
            for i in (resultado_nuevo.get("intentos_motor") or estado_fb.get("intentos_motor") or [])
        ],
        "bolsas_saltadas": list(estado_fb.get("bolsas_saltadas") or []),
        "motivos_saltos": list(estado_fb.get("motivos_saltos") or []),
        "cierre_anterior": cierre_eff,
    }


def cerrar_y_armar_resultado_sync(
    out_path: Path,
    err_path: Path,
    *,
    pid: int | None,
    rc: int,
    vencido: bool,
    agent_id: str,
    provider: str,
    model: str,
    clave: str | None,
    panel: Path | None,
    tope_efectivo: float,
    flujo: str | None,
    limite_iter: int | None,
    tope_flujo: float,
    proposito: str,
    motor: str,
    bolsa_id: str,
    fallback_desde: str | None,
    leer_fn,
    escribir_meta_fn,
    cerrar_fn,
    limite_min: float | None = None,
    traza_motor: dict | None = None,
) -> dict:
    """Cierra una corrida sincrona (frenos, meta, cierre) y arma el dict de resultado."""
    stdout = leer_fn(out_path)
    stderr = leer_fn(err_path)
    costo = 0.0 if motor == "agy" else presupuesto.costo_acumulado(out_path)
    detenido = presupuesto.ruta_marcador(out_path).exists()
    detenido_iter = presupuesto.ruta_marcador_iteraciones(out_path).exists()
    detenido_tiempo = presupuesto.ruta_marcador_tiempo(out_path).exists()
    extra = {
        "agent_id": agent_id,
        "totalCost": costo,
        "tope_usd": tope_efectivo,
        **extraer_traza_motor(traza_motor),
    }
    if flujo:
        extra["flujo"] = flujo
    cierre = None
    if vencido:
        if detenido:
            motivo = "tope"
        elif detenido_iter:
            motivo = "iteraciones"
        elif detenido_tiempo:
            motivo = "tiempo"
        else:
            motivo = "timeout"
        logger.error(f"Despacho '{agent_id}' detenido por {motivo} (sincrono): arbol terminado, rc={rc}, costo US$ {costo:.6f}")
    if detenido:
        logger.error(f"Despacho '{agent_id}' DETENIDO por tope (sincrono): US$ {costo:.6f}")
        extra["motivo_clasificado"] = MOTIVO_CORTE_TOPE
        if clave is not None:
            anotar_despacho(clave, panel, estado="detenido_por_tope", extra=extra)
    elif detenido_iter:
        logger.error(f"Despacho '{agent_id}' DETENIDO por iteraciones (sincrono): {presupuesto.iteraciones_acumuladas(out_path)} (maximo {limite_iter})")
        extra["motivo_clasificado"] = MOTIVO_CORTE_ITERACIONES
        if clave is not None:
            anotar_despacho(clave, panel, estado="detenido_por_iteraciones", extra=extra)
    elif detenido_tiempo:
        logger.error(f"Despacho '{agent_id}' DETENIDO por tiempo (sincrono): {presupuesto.minutos_desde_meta(out_path)} min (maximo {limite_min})")
        extra["motivo_clasificado"] = MOTIVO_CORTE_TIEMPO
        if clave is not None:
            anotar_despacho(clave, panel, estado="detenido_por_tiempo", extra=extra)
    elif not vencido:
        if rc != 0:
            logger.error(f"Fallo al generar '{agent_id}' | rc={rc} | stderr={stderr[:500]}")
        if clave is not None:
            escribir_meta_fn(
                out_path, agent_id=agent_id, provider=provider, model=model, clave=clave,
                panel=panel, pid=pid, tope_usd=tope_efectivo, flujo=flujo,
                max_iteraciones=limite_iter, motor=motor, bolsa_id=bolsa_id,
                fallback_desde=fallback_desde, max_minutos=limite_min,
            )
            anotar_traza_motor_meta(out_path, traza_motor)
            cierre = cerrar_fn(out_path, returncode=rc, gracia=0.0)

    estado_cierre = cierre.get("estado") if cierre is not None else None
    rechazada = estado_cierre == "procedencia_rechazada"
    completado = (
        not detenido and not detenido_iter and not detenido_tiempo and not vencido and rc == 0
        and (cierre is None or cierre["estado"] in ESTADOS_COMPLETADOS)
    )
    resultado = {
        "agent_id": agent_id,
        "provider": provider,
        "model": model,
        "returncode": rc,
        "completado": completado,
        "detenido_por_tope": detenido,
        "detenido_por_iteraciones": detenido_iter,
        "detenido_por_tiempo": detenido_tiempo,
        "costo_usd": costo,
        "tope_usd": tope_efectivo,
        "flujo": flujo,
        "max_iteraciones": limite_iter,
        "max_minutos": limite_min,
        "tope_flujo_usd": tope_flujo,
        "proposito": proposito,
        "stdout": "" if rechazada else stdout,
        "stderr": stderr,
    }
    if cierre is not None:
        resultado["cierre"] = cierre
    if detenido:
        resultado["estado"] = "detenido_por_tope"
    elif detenido_iter:
        resultado["estado"] = "detenido_por_iteraciones"
    elif detenido_tiempo:
        resultado["estado"] = "detenido_por_tiempo"
    elif vencido:
        resultado["timeout"] = True
        resultado["estado"] = "detenido_por_timeout"
    elif estado_cierre in ("procedencia_rechazada", "detenido_por_barrera", "fallido"):
        resultado["estado"] = estado_cierre
    return resultado


def reset_time_para_fallback(
    bolsa_id: str,
    motivo: str,
    *,
    cuotas: dict | None = None,
    config: dict | None = None,
) -> str | None:
    """Devuelve `reset_time` si el fallo es de cuota/rate-limit y la bolsa lo informa."""
    if _PATRON_AUTH_O_BINARIO.search(motivo or ""):
        return None
    if not cuotas:
        return None
    info = (cuotas.get("buckets_por_bolsa") or {}).get(bolsa_id) or {}
    if info.get("reset_time_bloqueo"):
        return info["reset_time_bloqueo"]
    resets = [b.get("reset_time") for b in info.get("buckets") or [] if b.get("reset_time")]
    if not resets:
        return None
    return min(resets, key=lambda r: parsear_iso_utc(r) or datetime.max.replace(tzinfo=UTC))


# --- Estado legible para CLI (--estado / --simular) ---


def obtener_estado_sistema(
    *,
    config: dict | None = None,
    cuotas: dict | None = None,
    estado_breaker: dict[str, dict] | None = None,
    ahora_utc: datetime | None = None,
    ruta_config_path: Path | str | None = None,
    ruta_breaker_path: Path | str | None = None,
    agy_bin: str | None = None,
    ejecutar_cuotas=None,
) -> dict:
    """Construye el reporte de estado en vivo de todas las bolsas (100% solo lectura)."""
    cfg = cargar_config(ruta_config_path) if config is None else config
    breaker = cargar_estado_breaker(ruta_breaker_path) if estado_breaker is None else estado_breaker
    ahora = _ahora_utc(ahora_utc)
    tiene_agy = any(
        isinstance(b, dict) and b.get("motor") == "agy"
        for b in (cfg.get("bolsas") or {}).values()
    )
    cuotas_res = (
        cuotas
        if cuotas is not None
        else (leer_cuotas_agy(cfg, agy_bin=agy_bin, ejecutar=ejecutar_cuotas) if tiene_agy else {"ok": True, "error": None, "buckets_por_bolsa": {}})
    )

    detalle_bolsas = {}
    for bolsa_id, bcfg in (cfg.get("bolsas") or {}).items():
        if not isinstance(bcfg, dict):
            continue
        bloqueada, info_b = esta_bloqueada(bolsa_id, breaker, ahora)
        cuota_b = (cuotas_res.get("buckets_por_bolsa") or {}).get(bolsa_id)
        buckets_fmt = []
        for b in (cuota_b or {}).get("buckets") or []:
            buckets_fmt.append(
                {
                    **b,
                    "reset_time_lima": formatear_hora_lima(b.get("reset_time")),
                }
            )
        detalle_bolsas[bolsa_id] = {
            "motor": bcfg.get("motor"),
            "habilitada": bool(bcfg.get("habilitada", True)),
            "modelo_default": bcfg.get("modelo_default"),
            "modelos_por_rol": bcfg.get("modelos_por_rol") or {},
            "fuente_modelo": bcfg.get("fuente_modelo"),
            "piso_reserva_fraccion": bcfg.get("piso_reserva_fraccion"),
            "modo_permisos": bcfg.get("modo_permisos"),
            "cuota_disponible": cuota_b.get("disponible") if cuota_b is not None else None,
            "cuota_motivo": cuota_b.get("motivo") if cuota_b is not None else None,
            "buckets": buckets_fmt,
            "circuit_breaker": {
                "bloqueada": bloqueada,
                "motivo": info_b.get("motivo") if bloqueada and info_b else None,
                "bloqueada_hasta_utc": info_b.get("bloqueada_hasta_utc") if bloqueada and info_b else None,
                "bloqueada_hasta_lima": formatear_hora_lima(info_b.get("bloqueada_hasta_utc")) if bloqueada and info_b else None,
            },
        }

    return {
        "consultado_lima": formatear_hora_lima(ahora),
        "politica_activa": cfg.get("politica_activa"),
        "bolsa_forzada": cfg.get("bolsa_forzada"),
        "orden_cascada": list(cfg.get("orden_cascada") or []),
        "cascada_por_tier": cfg.get("cascada_por_tier"),
        "cooldown_sin_reset_min": cfg.get("cooldown_sin_reset_min", COOLDOWN_DEFAULT_MIN),
        "agy_usage_ok": cuotas_res.get("ok"),
        "agy_usage_error": cuotas_res.get("error"),
        "bolsas": detalle_bolsas,
    }


def _imprimir_estado(estado: dict) -> None:
    print(f"Estado multi-bolsa ({estado['consultado_lima']})")
    print(
        f"Politica activa: {estado['politica_activa']} | Bolsa forzada: {estado['bolsa_forzada'] or '-'}"
    )
    print(f"Orden cascada: {' -> '.join(estado['orden_cascada'])}")
    if not estado.get("agy_usage_ok") and estado.get("agy_usage_error"):
        print(f"Aviso agy usage: {estado['agy_usage_error']}")
    for bid, info in estado["bolsas"].items():
        hab = "habilitada" if info["habilitada"] else "deshabilitada"
        mod = info["modelo_default"] or f"fuente={info['fuente_modelo']}"
        cb = info["circuit_breaker"]
        cb_txt = (
            f"BLOQUEADA hasta {cb['bloqueada_hasta_lima']} ({cb['motivo']})"
            if cb["bloqueada"]
            else "libre"
        )
        print(f"- {bid} [motor={info['motor']}, {hab}, modelo={mod}, piso={info['piso_reserva_fraccion']}, breaker={cb_txt}]")
        for b in info.get("buckets") or []:
            pct = f"{b['remaining_fraction'] * 100:.1f}%"
            print(f"    * {b['id']} ({b.get('window')}): {pct} | reset={b['reset_time_lima']}")


def _cli_cambiar_modelo(args, cfg: dict, ruta_cfg: Path | None) -> int:
    if not args.bolsa:
        print("ERROR: --cambiar-modelo requiere --bolsa <BOLSA>", file=sys.stderr)
        return 2
    bolsas = cfg.get("bolsas") or {}
    if args.bolsa not in bolsas:
        print(f"ERROR: bolsa desconocida '{args.bolsa}'", file=sys.stderr)
        return 2
    bcfg = bolsas[args.bolsa]
    if bcfg.get("fuente_modelo") == "ssot":
        print("ERROR: la bolsa 'openrouter' usa SSOT (src/core/config_roles_modelos.json)", file=sys.stderr)
        return 2
    permitidos = bcfg.get("modelos_permitidos")
    if not args.forzar and isinstance(permitidos, list) and permitidos and args.cambiar_modelo not in permitidos:
        print(
            f"ERROR: modelo '{args.cambiar_modelo}' no permitido en '{args.bolsa}'. "
            f"Permitidos: {permitidos}. Usa --forzar para omitir validacion.",
            file=sys.stderr,
        )
        return 2
    if args.rol:
        rol_norm = roles_repo.normalizar_rol(args.rol)
        roles_repo.resolver_modelo_rol(rol_norm)
        bcfg.setdefault("modelos_por_rol", {})[rol_norm] = args.cambiar_modelo
    else:
        bcfg["modelo_default"] = args.cambiar_modelo
    guardar_config(cfg, ruta_cfg)
    print(f"OK: modelo '{args.cambiar_modelo}' asignado en '{args.bolsa}'" + (f" para rol '{rol_norm}'" if args.rol else " como default"))
    return 0


def _cli_admin_config(args, parser, ruta_cfg: Path | None, ruta_brk: Path | None) -> int | None:
    cfg = cargar_config(ruta_cfg)
    bolsas = cfg.get("bolsas") or {}

    if args.cambiar_modelo:
        return _cli_cambiar_modelo(args, cfg, ruta_cfg)
    if args.cambiar_orden:
        nueva = [x.strip() for x in args.cambiar_orden.split(",") if x.strip()]
        invalidas = [b for b in nueva if b not in bolsas]
        if not nueva or invalidas or len(nueva) != len(set(nueva)):
            print(f"ERROR: orden invalido ({nueva}); desconocidas={invalidas}", file=sys.stderr)
            return 2
        cfg["orden_cascada"] = nueva
        if "pasos_cascada" in cfg:
            cfg["pasos_cascada"] = secuencia_cascada_validada({"orden_cascada": nueva})
        guardar_config(cfg, ruta_cfg)
        print(f"OK: orden_cascada = {nueva}")
        return 0
    if args.politica:
        if args.politica == POLITICA_SOLO_BOLSA:
            objetivo = args.bolsa or cfg.get("bolsa_forzada")
            if not objetivo or objetivo not in bolsas:
                print("ERROR: --politica solo-bolsa requiere --bolsa <BOLSA> valida", file=sys.stderr)
                return 2
            cfg["bolsa_forzada"] = objetivo
        elif args.bolsa:
            if args.bolsa not in bolsas:
                print(f"ERROR: bolsa desconocida '{args.bolsa}'", file=sys.stderr)
                return 2
            cfg["bolsa_forzada"] = args.bolsa
        else:
            cfg["bolsa_forzada"] = None
        cfg["politica_activa"] = args.politica
        guardar_config(cfg, ruta_cfg)
        print(f"OK: politica_activa={cfg['politica_activa']}, bolsa_forzada={cfg['bolsa_forzada']}")
        return 0
    if args.habilitar or args.deshabilitar:
        bid = args.habilitar or args.deshabilitar
        if bid not in bolsas:
            print(f"ERROR: bolsa desconocida '{bid}'", file=sys.stderr)
            return 2
        bolsas[bid]["habilitada"] = bool(args.habilitar)
        guardar_config(cfg, ruta_cfg)
        print(f"OK: bolsa '{bid}' habilitada={bolsas[bid]['habilitada']}")
        return 0
    if args.reset_breaker is not None:
        objetivo = None if args.reset_breaker == "__ALL__" else args.reset_breaker
        if objetivo is not None and objetivo not in bolsas:
            print(f"ERROR: bolsa desconocida '{objetivo}'", file=sys.stderr)
            return 2
        reset_breaker(objetivo, ruta=ruta_brk)
        print("OK: circuit breaker reseteado" + (f" ({objetivo})" if objetivo else " (todas)"))
        return 0
    return None


def main(
    argv: list[str] | None = None,
    *,
    ruta_config_path: Path | str | None = None,
    ruta_breaker_path: Path | str | None = None,
    cuotas_inyectadas: dict | None = None,
) -> int:
    """CLI de administracion y consulta de bolsas/motores."""
    habilitar_utf8()
    parser = argparse.ArgumentParser(description="Gestion multi-bolsa de motores y modelos.")
    parser.add_argument("--estado", action="store_true", help="Muestra estado en vivo (solo lectura).")
    parser.add_argument("--simular", metavar="ROL", help="Simula seleccion de bolsa y modelo para ROL.")
    parser.add_argument("--cambiar-modelo", metavar="MODELO", help="Cambia modelo default o por rol.")
    parser.add_argument("--bolsa", metavar="BOLSA", help="Bolsa objetivo para --cambiar-modelo o --politica.")
    parser.add_argument("--rol", metavar="ROL", help="Rol opcional para --cambiar-modelo.")
    parser.add_argument("--forzar", action="store_true", help="Omite validacion de modelos_permitidos.")
    parser.add_argument("--cambiar-orden", metavar="LISTA", help="Orden de cascada separado por comas.")
    parser.add_argument("--politica", choices=POLITICAS_VALIDAS, help="Politica activa.")
    parser.add_argument(
        "--motivo-override",
        default=None,
        metavar="MOTIVO",
        help="Motivo aprobado (>= 5 chars) para simular overrides que arrancan en Cline/OpenRouter.",
    )
    parser.add_argument("--habilitar", metavar="BOLSA", help="Habilita una bolsa.")
    parser.add_argument("--deshabilitar", metavar="BOLSA", help="Deshabilita una bolsa.")
    parser.add_argument("--reset-breaker", nargs="?", const="__ALL__", default=None, metavar="BOLSA", help="Resetea circuit breaker.")
    parser.add_argument("--json", action="store_true", help="Salida estructurada en JSON.")
    args = parser.parse_args(argv)

    try:
        rc_admin = _cli_admin_config(args, parser, ruta_config_path, ruta_breaker_path)
        if rc_admin is not None:
            return rc_admin

        if args.simular:
            res = resolver_motor_rol(
                args.simular,
                bolsa_override=args.bolsa,
                politica_override=args.politica,
                motivo_override=args.motivo_override,
                cuotas=cuotas_inyectadas,
                ruta_config_path=ruta_config_path,
                ruta_breaker_path=ruta_breaker_path,
                persistir_breaker=False,
            )
            if args.json:
                print(json.dumps(res, ensure_ascii=False, indent=2))
            else:
                print(
                    f"Simulacion rol={res['agent_id']} -> bolsa={res['bolsa_id']} "
                    f"motor={res['motor']} model={res['model']} ({res['motivo_seleccion']})"
                )
            return 0

        if args.estado:
            estado = obtener_estado_sistema(
                cuotas=cuotas_inyectadas,
                ruta_config_path=ruta_config_path,
                ruta_breaker_path=ruta_breaker_path,
            )
            if args.json:
                print(json.dumps(estado, ensure_ascii=False, indent=2))
            else:
                _imprimir_estado(estado)
            return 0
    except (roles_repo.RolDesconocidoError, BolsaNoDisponibleError, ConfigBolsasError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    parser.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
