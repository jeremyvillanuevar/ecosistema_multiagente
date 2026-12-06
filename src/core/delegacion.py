from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from src.core.auditoria import log_execution
from src.core.gate_modelos import registrar_procedencia, verificar_procedencia
from src.core.logging_config import get_logger

logger = get_logger("Delegacion")

# Raiz del proyecto (delegacion.py esta en src/core/)
_ROOT = Path(__file__).resolve().parents[2]
# Registro de modelos por rol (espejo de la seccion "MODELO REQUERIDO" de cada SKILL.md)
_CONFIG_ROLES = Path(__file__).resolve().parent / "config_roles_modelos.json"
# Directorio de skills (system prompt de cada rol)
_SKILLS_DIR = _ROOT / "src" / "skills"

# --- Cortacircuito de delegacion (anti-"tormenta de spawns") ---
# El orquestador raiz despacha en profundidad 0; el hijo recibe la profundidad
# incrementada en su entorno. Si un agente intenta despachar mas alla de
# MAX_DEPTH, se BLOQUEA (fail-closed): el arbol de despacho no crece sin cota.
_ENV_PROFUNDIDAD = "ECOSISTEMA_DELEGATION_DEPTH"
MAX_DEPTH = 1

# Directiva inyectada SIEMPRE en el system prompt del hijo: lo convierte en hoja
# TERMINAL del arbol de despacho (no re-delega), neutralizando la regla de
# enrutamiento de `.clinerules` que solo aplica al orquestador de nivel raiz.
_GUARDRAIL_TERMINAL = (
    "\n\n## CORTACIRCUITO DE DELEGACION (inyectado por el orquestador)\n"
    "- Eres un agente TERMINAL (hoja del arbol de despacho). TIENES PROHIBIDO delegar "
    "a otros roles.\n"
    "- IGNORA cualquier regla de enrutamiento de `.clinerules` que te ordene delegar: "
    "esa regla aplica SOLO al orquestador de nivel raiz.\n"
    "- Ejecuta tu tarea directamente y termina.\n"
)


class DelegacionBloqueadaError(RuntimeError):
    """Cortacircuito de delegacion: re-entrada por encima de MAX_DEPTH (fail-closed)."""


def profundidad_actual() -> int:
    """Profundidad de anidamiento actual (env ECOSISTEMA_DELEGATION_DEPTH)."""
    try:
        return int(os.environ.get(_ENV_PROFUNDIDAD, "0"))
    except ValueError:
        return 0


def entorno_hijo(profundidad: int | None = None) -> dict:
    """Entorno para el hijo con la profundidad incrementada (cortacircuito)."""
    base = profundidad_actual() if profundidad is None else profundidad
    return {**os.environ, _ENV_PROFUNDIDAD: str(base + 1)}


# --- Idempotencia de despacho (anti-duplicados) ---
# Misma consulta al mismo rol dentro de la ventana TTL no se vuelve a despachar.
# El cortacircuito limita la PROFUNDIDAD; esto limita los DUPLICADOS del nivel raiz.
# Ledger append-only (jsonl) en logs/.
_ENV_LEDGER = "ECOSISTEMA_DELEGATION_LEDGER"
_LEDGER_DEFAULT = _ROOT / "logs" / "delegacion_idempotencia.jsonl"
IDEMPOTENCIA_TTL_SEGUNDOS = 300


def ruta_ledger() -> Path:
    """Ruta del ledger de idempotencia (override por env para tests/entornos)."""
    return Path(os.environ.get(_ENV_LEDGER, str(_LEDGER_DEFAULT)))


def clave_idempotencia(agent_id: str, task: str) -> str:
    """Clave estable de despacho: misma (rol, tarea) => misma clave."""
    return hashlib.sha256(f"{agent_id}\x00{task}".encode()).hexdigest()


def despacho_reciente(clave: str, panel: Path, ahora: float | None = None) -> bool:
    """True si `clave` ya se despacho dentro de la ventana TTL."""
    if not panel.exists():
        return False
    ahora = time.time() if ahora is None else ahora
    try:
        with open(panel, encoding="utf-8") as f:
            for linea in f:
                try:
                    registro = json.loads(linea)
                except json.JSONDecodeError:
                    continue
                if (
                    registro.get("clave") == clave
                    and (ahora - float(registro.get("ts", 0))) < IDEMPOTENCIA_TTL_SEGUNDOS
                ):
                    return True
    except OSError:
        return False
    return False


def anotar_despacho(clave: str, panel: Path, ahora: float | None = None) -> None:
    """Registra la clave en el ledger append-only."""
    ahora = time.time() if ahora is None else ahora
    panel.parent.mkdir(parents=True, exist_ok=True)
    with open(panel, "a", encoding="utf-8") as f:
        f.write(json.dumps({"clave": clave, "ts": ahora}, ensure_ascii=False) + "\n")


def _ruta_cline_cli():
    """Localiza cline-cli.exe sin hardcodear el usuario ni la ruta absoluta.

    Orden: 1) LOCALAPPDATA\\Cline\\cline-cli.exe  2) PATH.
    """
    local = os.environ.get("LOCALAPPDATA")
    if local:
        candidato = Path(local) / "Cline" / "cline-cli.exe"
        if candidato.exists():
            return str(candidato)
    return "cline-cli"


def cargar_config_roles():
    """Carga el registro de modelos por rol desde config_roles_modelos.json."""
    with open(_CONFIG_ROLES, "r", encoding="utf-8") as f:
        return json.load(f)


def resolver_modelo_rol(agent_id):
    """Devuelve (provider, model, prioridad) para un rol.

    Si el rol no esta registrado, aplica fallback al tier de mayor prioridad ("max").
    Esto garantiza que un agente desconocido nunca herede un modelo debil por accidente.
    """
    config = cargar_config_roles()
    rol = config.get("roles", {}).get(agent_id)

    if rol is None:
        fallback = config["_prioridades"]["max"]
        logger.warning(
            f"Rol '{agent_id}' no registrado. Aplicando fallback max -> "
            f"{fallback['provider']}/{fallback['model']}"
        )
        return fallback["provider"], fallback["model"], "max"

    return rol["provider"], rol["model"], rol.get("prioridad", "mid")


def cargar_system_prompt(agent_id):
    """Carga el SKILL.md del rol para usarlo como system prompt del agente generado."""
    skill = _SKILLS_DIR / agent_id / "SKILL.md"
    if not skill.exists():
        raise FileNotFoundError(f"No existe SKILL.md para el rol '{agent_id}': {skill}")
    return skill.read_text(encoding="utf-8")


def construir_comando(agent_id, task, timeout=0, json_output=True, yolo=True):
    """Construye la lista de argumentos para cline-cli.exe forzando el modelo del rol.

    yolo=True  -> modo autonomo (auto-aprueba un set limitado de herramientas). Necesario
                  para subagentes que deben ejecutar herramientas sin intervencion humana.
    yolo=False -> modo act (requiere aprobacion). Mas seguro, pero bloquea agentes autonomos.

    No incluye secretos: el CLI usa su propia autenticacion (cline auth). Cumple la
    regla de seguridad del ecosistema (cero secretos en codigo).
    """
    provider, model, prioridad = resolver_modelo_rol(agent_id)
    # Cortacircuito: marca al hijo como agente TERMINAL (no re-delega).
    system_prompt = cargar_system_prompt(agent_id) + _GUARDRAIL_TERMINAL

    cmd = [
        _ruta_cline_cli(),
        "--provider", provider,
        "--model", model,
        "--system", system_prompt,
        "--cwd", str(_ROOT),
    ]
    if yolo:
        cmd.append("-y")  # modo autonomo (set limitado de herramientas auto-aprobadas)
    else:
        cmd += ["--auto-approve", "false"]  # modo act: requiere aprobacion
    if json_output:
        cmd.append("--json")
    if timeout:
        cmd += ["--timeout", str(timeout)]
    cmd.append(task)
    return cmd, provider, model, prioridad


@log_execution
def lanzar_agente_rol(agent_id, task, timeout=0, json_output=True, dry_run=False, yolo=True):
    """Genera (spawn) un agente con el modelo EXACTO declarado en su SKILL.md.

    Es la via programatica real: invoca cline-cli.exe con --provider/--model/--system,
    de modo que cada rol corre SIEMPRE con su modelo optimo, sin depender de la UI.

    dry_run=True devuelve el comando construido sin ejecutarlo (para QA/tests).
    """
    profundidad = profundidad_actual()
    # Cortacircuito fail-closed: bloquea la re-entrada por encima de MAX_DEPTH.
    # dry_run no genera proceso, por lo que se permite inspeccionar el comando.
    if profundidad >= MAX_DEPTH and not dry_run:
        logger.error(
            f"Cortacircuito de delegacion: re-entrada bloqueada "
            f"(depth={profundidad} >= {MAX_DEPTH}) para '{agent_id}'"
        )
        raise DelegacionBloqueadaError(
            f"Delegacion bloqueada (fail-closed): profundidad {profundidad} >= {MAX_DEPTH}. "
            "Un agente terminal no puede re-delegar."
        )

    # Idempotencia: no repetir el MISMO despacho dentro de la ventana TTL.
    # dry_run no aplica (no genera proceso ni efectos).
    if not dry_run:
        clave = clave_idempotencia(agent_id, task)
        panel = ruta_ledger()
        if despacho_reciente(clave, panel):
            logger.info(
                f"Idempotencia: despacho omitido para '{agent_id}' "
                f"(clave={clave[:12]}...) dentro de {IDEMPOTENCIA_TTL_SEGUNDOS}s"
            )
            return {
                "agent_id": agent_id,
                "omitido": True,
                "motivo": "idempotencia",
                "clave": clave,
            }
        anotar_despacho(clave, panel)

    cmd, provider, model, prioridad = construir_comando(agent_id, task, timeout, json_output, yolo)
    logger.info(
        f"Spawn '{agent_id}' | {provider}/{model} | prioridad={prioridad} "
        f"| depth={profundidad} | dry_run={dry_run}"
    )

    # Gobernanza de modelos: registra la procedencia (declarado vs real forzado).
    # Aqui el modelo es forzado por construir_comando, por lo que debe dar MATCH.
    registrar_procedencia(verificar_procedencia(agent_id, model, provider))

    if dry_run:
        return {
            "agent_id": agent_id,
            "provider": provider,
            "model": model,
            "prioridad": prioridad,
            "profundidad": profundidad,
            "dry_run": True,
            "comando": cmd,
        }

    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=(timeout or None),
        check=False,
        env=entorno_hijo(profundidad),
    )
    if proc.returncode != 0:
        logger.error(f"Fallo al generar '{agent_id}' | rc={proc.returncode} | stderr={proc.stderr[:500]}")
    return {
        "agent_id": agent_id,
        "provider": provider,
        "model": model,
        "returncode": proc.returncode,
        "stdout": proc.stdout,
        "stderr": proc.stderr,
    }


# --- Compatibilidad: gateway de delegacion legado ---

@log_execution
def delegar_tarea_run_task(agent_id, task, run_mode="sync"):
    """Proxy legacy: resuelve el modelo del rol y delega (sin lanzar proceso)."""
    provider, model, prioridad = resolver_modelo_rol(agent_id)
    logger.info(
        f"Delegando a '{agent_id}' | modelo={provider}/{model} | prioridad={prioridad} "
        f"| run_mode={run_mode}"
    )
    return {"agent_id": agent_id, "provider": provider, "model": model, "task": task}


@log_execution
def broadcast_mensaje(subject, body):
    """Proxy para team_broadcast"""
    # Aquí iría la llamada real al sistema


@log_execution
def enviar_mensaje_agente(to_agent_id, subject, body):
    """Proxy para team_send_message"""
    # Aquí iría la llamada real al sistema


def _main(argv=None):
    """CLI: despacha un rol FORZANDO su modelo (provider/model) via cline-cli.

    Es la via que el orquestador DEBE usar en lugar de la herramienta de equipos
    integrada. Motivo (incidente session_1796575531144_tdfnn): el runtime de equipos
    hereda el modelo de la sesion padre y NO puede fijar el del rol; por eso
    `rol-genealogia` corria en deepseek en vez de gemini-3.5-flash-lite.
    """
    import argparse

    parser = argparse.ArgumentParser(
        description="Despacho de roles con modelo forzado (gobernanza de modelos)."
    )
    parser.add_argument("--agent", required=True, metavar="ROL", help="ID del rol (p.ej. rol-genealogia)")
    parser.add_argument("--task", required=True, metavar="TAREA", help="Tarea a delegar")
    parser.add_argument("--timeout", type=int, default=0, help="Timeout en segundos (0 = sin limite)")
    parser.add_argument("--dry-run", action="store_true", help="No ejecuta; imprime el comando construido")
    parser.add_argument("--act", action="store_true", help="Modo act (requiere aprobacion) en vez de yolo")
    args = parser.parse_args(argv)

    resultado = lanzar_agente_rol(
        args.agent,
        args.task,
        timeout=args.timeout,
        json_output=True,
        dry_run=args.dry_run,
        yolo=not args.act,
    )
    print(json.dumps(resultado, ensure_ascii=False, indent=2))
    rc = resultado.get("returncode", 0)
    return 0 if rc == 0 else int(rc)


if __name__ == "__main__":
    sys.exit(_main())

