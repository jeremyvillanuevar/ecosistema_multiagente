import json
import os
import subprocess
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
    system_prompt = cargar_system_prompt(agent_id)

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
    cmd, provider, model, prioridad = construir_comando(agent_id, task, timeout, json_output, yolo)
    logger.info(f"Spawn '{agent_id}' | {provider}/{model} | prioridad={prioridad} | dry_run={dry_run}")

    # Gobernanza de modelos: registra la procedencia (declarado vs real forzado).
    # Aqui el modelo es forzado por construir_comando, por lo que debe dar MATCH.
    registrar_procedencia(verificar_procedencia(agent_id, model, provider))

    if dry_run:
        return {
            "agent_id": agent_id,
            "provider": provider,
            "model": model,
            "prioridad": prioridad,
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

