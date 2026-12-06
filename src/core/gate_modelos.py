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
        ok = modelo_real == mod_dec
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
