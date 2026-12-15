"""Candado de gobernanza de modelos por rol (fail-closed).

Motivacion (incidente session_1796575531144_tdfnn):
    El runtime de equipos (team_spawn_teammate / team_run_task) NO lee el registro de
    modelos por rol (config_roles_modelos.json): los subagentes HEREDAN el modelo de la
    sesion padre (28/28 medidos). El unico camino que FUERZA el modelo por rol es
    delegacion.py::lanzar_agente_rol() (cline-cli --provider/--model/--system).

Este modulo aporta la gobernanza que faltaba:
    1. Verificador fail-closed: compara el modelo DECLARADO por rol vs el modelo REAL.
    2. Log de procedencia (logs/model_provenance.jsonl) para auditar cada spawn.

Regla: si el rol no esta registrado, o el modelo real no coincide con el declarado,
se BLOQUEA (fail-closed) y se registra la evidencia. NO hay degradacion silenciosa.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

from src.core.consola import habilitar_utf8
from src.core.logging_config import get_logger

logger = get_logger("GateModelos")

# Raiz del proyecto (gate_modelos.py esta en src/core/)
_ROOT = Path(__file__).resolve().parents[2]
# Registro de modelos por rol (SSOT espejo de la seccion "MODELO REQUERIDO" de cada SKILL.md)
_CONFIG_ROLES = Path(__file__).resolve().parent / "config_roles_modelos.json"
# Log de procedencia: una linea JSON por cada verificacion (declarado vs real)
_LOG_PROCEDENCIA = _ROOT / "logs" / "model_provenance.jsonl"

VEREDICTO_MATCH = "MATCH"
VEREDICTO_MISMATCH = "MISMATCH"
VEREDICTO_DESCONOCIDO = "ROL_DESCONOCIDO"
VEREDICTO_UNKNOWN = "UNKNOWN"  # Cline no registro el modelo en ningun agent_event (no se puede verificar)
# Encargo 27: un despacho CORTADO por tope o por iteraciones no llego a informar su modelo en
# ninguna fuente (no hay `run_result`). Eso NO es el UNKNOWN generico de un despacho que termino:
# se distingue para que el reporte no lo confunda con "termino y no se pudo verificar".
VEREDICTO_NO_VERIFICADO_POR_CORTE = "no_verificado_por_corte"
ORIGEN_CORTE = "corte"


class ModeloNoAutorizadoError(RuntimeError):
    """Se lanza cuando un agente intenta correr con un modelo no declarado (fail-closed)."""


@dataclass(frozen=True)
class Procedencia:
    """Resultado de verificar la procedencia del modelo de un agente."""

    rol: str
    modelo_declarado: str | None
    modelo_real: str
    provider_declarado: str | None
    provider_real: str | None
    prioridad: str | None
    veredicto: str
    ok: bool
    ts: str
    origen: str = "forzado"  # "forzado" (lo que el despachador pidio) | "agent_event" (lo que Cline registro)


def cargar_registro() -> dict:
    """Carga el registro de modelos por rol desde config_roles_modelos.json."""
    with open(_CONFIG_ROLES, "r", encoding="utf-8") as f:
        return json.load(f)


def modelo_declarado(rol: str):
    """Devuelve (provider, model, prioridad) declarados para el rol, o None si no existe."""
    entrada = cargar_registro().get("roles", {}).get(rol)
    if entrada is None:
        return None
    return entrada.get("provider"), entrada.get("model"), entrada.get("prioridad")


def _buscar_clave_modelo(obj) -> dict | None:
    """Busca recursivamente la PRIMERA clave "model" cuyo valor es un objeto con "id" (texto no vacio)."""
    if isinstance(obj, dict):
        modelo = obj.get("model")
        if isinstance(modelo, dict) and isinstance(modelo.get("id"), str) and modelo["id"].strip():
            return modelo
        for valor in obj.values():
            hallado = _buscar_clave_modelo(valor)
            if hallado is not None:
                return hallado
    elif isinstance(obj, list):
        for valor in obj:
            hallado = _buscar_clave_modelo(valor)
            if hallado is not None:
                return hallado
    return None


def extraer_modelo_agent_event(evento) -> tuple[str, str | None] | None:
    """(model.id, model.provider) del PRIMER objeto `model` dentro de un `agent_event`; None si no hay.

    Compatibilidad con salidas ANTIGUAS de cline-cli (<= 3.0.7x, 9-dic): ahi el modelo aparecia
    dentro de un `agent_event` como `{"id": "...", "provider": "...", "info": {...}}` y el subtipo
    exacto del evento no estaba identificado, por eso la busqueda es recursiva.

    En las salidas ACTUALES (14-dic) ningun `agent_event` trae `model`: el modelo viene en el
    `run_result` de primer nivel (ver `extraer_modelo_run_result`).
    """
    if not isinstance(evento, dict) or evento.get("type") != "agent_event":
        return None
    modelo = _buscar_clave_modelo(evento)
    if modelo is None:
        return None
    provider = modelo.get("provider")
    provider = provider.strip() if isinstance(provider, str) and provider.strip() else None
    return modelo["id"].strip(), provider


def extraer_modelo_run_result(obj) -> tuple[str, str | None] | None:
    """(model.id, model.provider) del `run_result` de un despacho; None si no lo trae.

    Forma real observada en los logs de cline-cli 3.0.76 (14-dic): el cierre del proceso trae el
    modelo como objeto de PRIMER nivel:
    `{"type": "run_result", "finishReason": "completed", ..., "model": {"id": "...", "provider": "..."}}`.
    No hay busqueda recursiva: el campo es de primer nivel (o no esta).

    Limite honesto: es lo que cline-cli INFORMA haber usado (mismo nivel de confianza que el
    `agent_event` anterior); no prueba que endpoint del proveedor respondio ni que modelo hay
    detras de un `@preset`.
    """
    if not isinstance(obj, dict) or obj.get("type") != "run_result":
        return None
    modelo = obj.get("model")
    if not isinstance(modelo, dict):
        return None
    id_modelo = modelo.get("id")
    if not isinstance(id_modelo, str) or not id_modelo.strip():
        return None
    provider = modelo.get("provider")
    provider = provider.strip() if isinstance(provider, str) and provider.strip() else None
    return id_modelo.strip(), provider


def modelo_coincide(real: str, declarado: str, provider: str | None = None) -> bool:
    """Igualdad exacta (sin mayusculas), tolerando solo el prefijo `<provider>/` en el real."""
    r, d = real.strip().casefold(), declarado.strip().casefold()
    if r == d:
        return True
    p = (provider or "").strip().casefold()
    return bool(p) and r == f"{p}/{d}"


def verificar_procedencia_evento(
    rol: str, modelo_evento: tuple[str, str | None] | None, origen: str = "agent_event"
) -> Procedencia:
    """Procedencia de lo que Cline PIDIO: compara el modelo/provider DECLARADO del rol (SSOT) con
    el objeto `model` que Cline registro en su salida (`model.id` y `model.provider`).

    `origen` dice de DONDE salio ese objeto y se guarda en `Procedencia.origen`:
    `"run_result"` (cierre del proceso; fuente actual) o `"agent_event"` (salidas antiguas).

    - No aparece (o aparece sin `provider`) => UNKNOWN, ok=False. No se asume MATCH.
    - `model.id` o `model.provider` distinto del declarado => MISMATCH, ok=False.
    - Ambos coinciden => MATCH.
    Limite: prueba que Cline configuro/pidio ese modelo a traves de ese proveedor (p.ej. OpenRouter),
    NO cual proveedor/endpoint de OpenRouter respondio realmente la peticion.
    """
    declarado = modelo_declarado(rol)
    if declarado is None:
        return Procedencia(
            rol=rol, modelo_declarado=None, modelo_real="", provider_declarado=None,
            provider_real=None, prioridad=None, veredicto=VEREDICTO_DESCONOCIDO, ok=False,
            ts=datetime.now(UTC).isoformat(), origen=origen,
        )
    prov_dec, mod_dec, prio = declarado
    if modelo_evento is None or modelo_evento[1] is None:
        id_real = modelo_evento[0] if modelo_evento is not None else ""
        return Procedencia(
            rol=rol, modelo_declarado=mod_dec, modelo_real=id_real, provider_declarado=prov_dec,
            provider_real=None, prioridad=prio, veredicto=VEREDICTO_UNKNOWN, ok=False,
            ts=datetime.now(UTC).isoformat(), origen=origen,
        )
    id_real, prov_real = modelo_evento
    ok = modelo_coincide(id_real, mod_dec, prov_dec) and prov_real.casefold() == prov_dec.casefold()
    return Procedencia(
        rol=rol, modelo_declarado=mod_dec, modelo_real=id_real, provider_declarado=prov_dec,
        provider_real=prov_real, prioridad=prio,
        veredicto=VEREDICTO_MATCH if ok else VEREDICTO_MISMATCH, ok=ok,
        ts=datetime.now(UTC).isoformat(), origen=origen,
    )


def verificar_procedencia(rol: str, modelo_real: str, provider_real: str | None = None) -> Procedencia:
    """Compara el modelo DECLARADO del rol contra el modelo REAL observado.

    Fail-closed por diseno: un rol desconocido se marca como no autorizado (ok=False),
    igual que un mismatch. Nunca degrada en silencio a un modelo por defecto.
    """
    declarado = modelo_declarado(rol)
    if declarado is None:
        prov_dec, mod_dec, prioridad = None, None, None
        veredicto, ok = VEREDICTO_DESCONOCIDO, False
    else:
        prov_dec, mod_dec, prioridad = declarado
        ok = modelo_coincide(modelo_real, mod_dec, prov_dec)
        veredicto = VEREDICTO_MATCH if ok else VEREDICTO_MISMATCH

    return Procedencia(
        rol=rol,
        modelo_declarado=mod_dec,
        modelo_real=modelo_real,
        provider_declarado=prov_dec,
        provider_real=provider_real,
        prioridad=prioridad,
        veredicto=veredicto,
        ok=ok,
        ts=datetime.now(UTC).isoformat(),
    )


def procedencia_por_corte(rol: str, origen: str = ORIGEN_CORTE) -> Procedencia:
    """Procedencia de un despacho CORTADO antes de que Cline informara su modelo.

    Se usa en los cierres `detenido_por_tope` y `detenido_por_iteraciones` cuando NINGUNA fuente
    (ni `run_result` ni `agent_event`) trae el modelo: el hijo fue matado a mitad, asi que no hay
    evidencia de que modelo corrio. El veredicto es `no_verificado_por_corte` (nunca MATCH y nunca
    el UNKNOWN generico de un despacho que si termino), `modelo_cline` queda vacio y
    `verificado` es False. El `modelo_declarado` sale del SSOT para que el reporte muestre que
    modelo se HABIA pedido.
    """
    declarado = modelo_declarado(rol)
    if declarado is None:
        return Procedencia(
            rol=rol, modelo_declarado=None, modelo_real="", provider_declarado=None,
            provider_real=None, prioridad=None, veredicto=VEREDICTO_DESCONOCIDO, ok=False,
            ts=datetime.now(UTC).isoformat(), origen=origen,
        )
    prov_dec, mod_dec, prio = declarado
    return Procedencia(
        rol=rol, modelo_declarado=mod_dec, modelo_real="", provider_declarado=prov_dec,
        provider_real=None, prioridad=prio, veredicto=VEREDICTO_NO_VERIFICADO_POR_CORTE,
        ok=False, ts=datetime.now(UTC).isoformat(), origen=origen,
    )


def registrar_procedencia(proc: Procedencia, ruta: Path | str | None = None) -> Path:
    """Anexa una linea JSON con la procedencia verificada. Devuelve la ruta del log."""
    destino = Path(ruta) if ruta is not None else _LOG_PROCEDENCIA
    destino.parent.mkdir(parents=True, exist_ok=True)
    with open(destino, "a", encoding="utf-8") as f:
        f.write(json.dumps(asdict(proc), ensure_ascii=False) + "\n")
    return destino


def exigir_procedencia(
    rol: str,
    modelo_real: str,
    provider_real: str | None = None,
    ruta_log: Path | str | None = None,
) -> Procedencia:
    """Verifica y registra la procedencia; BLOQUEA (raise) si no es la declarada.

    Es el gate fail-closed: se invoca antes de despachar/ejecutar un agente cuando el
    modelo real es conocido (p.ej. el runtime de equipos, que hereda el del padre).
    """
    proc = verificar_procedencia(rol, modelo_real, provider_real)
    registrar_procedencia(proc, ruta_log)
    if not proc.ok:
        logger.error(f"Bloqueo de modelo (fail-closed): {proc}")
        raise ModeloNoAutorizadoError(
            f"Modelo no autorizado para '{rol}': "
            f"declarado={proc.modelo_declarado!r} real={proc.modelo_real!r} "
            f"veredicto={proc.veredicto}"
        )
    logger.info(f"Procedencia de modelo OK: {rol} -> {proc.modelo_real}")
    return proc


def _main(argv=None):
    """CLI: verifica la procedencia de un rol. Exit 0 si MATCH, 2 si bloqueado."""
    import argparse

    habilitar_utf8()  # E/S en UTF-8: evita UnicodeEncodeError cp1252 al imprimir el JSON.

    parser = argparse.ArgumentParser(description="Candado de gobernanza de modelos por rol.")
    parser.add_argument("--check", metavar="ROL", help="Rol a verificar")
    parser.add_argument("--model", metavar="MODELO_REAL", default="", help="Modelo realmente usado")
    parser.add_argument("--provider", metavar="PROVIDER_REAL", default=None, help="Provider real (opcional)")
    parser.add_argument("--log", metavar="RUTA", default=None, help="Ruta del log de procedencia")
    args = parser.parse_args(argv)

    if not args.check:
        parser.print_help()
        return 0

    proc = verificar_procedencia(args.check, args.model, args.provider)
    registrar_procedencia(proc, args.log)
    print(json.dumps(asdict(proc), ensure_ascii=False, indent=2))
    return 0 if proc.ok else 2


if __name__ == "__main__":
    import sys

    sys.exit(_main())
