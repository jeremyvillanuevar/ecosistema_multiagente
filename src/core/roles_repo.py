"""Catalogo de roles del despacho: modelos, alias, skills y comando del hijo.

Responsabilidad unica: TODO lo que el ecosistema sabe de un rol. Lee los dos catalogos
(`config_roles_modelos.json` y `roles_operativos.json`), traduce los alias legados al id del SSOT,
devuelve las skills que el rol puede cargar bajo demanda y construye la linea de comandos de
`cline-cli` con el `--provider`/`--model` del rol y su system prompt.

Este modulo NO es el SSOT: el SSOT es `config_roles_modelos.json` (sellado); aqui solo se LEE y se
valida fail-closed con `RolDesconocidoError`, sin fallback silencioso ni tier por defecto.

Esta separado porque el catalogo cambia por gobierno de modelos y el despacho cambia por ejecucion:
asi `sesion_raiz`, la fachada `delegacion` y las pruebas comparten la MISMA resolucion de rol sin
arrastrar el cortacircuito, el ledger ni el monitoreo. Lo usan `delegacion`, `sesion_raiz` y los
tests de roles.
"""

from __future__ import annotations

import copy
import json
import math
import os
import re
import shutil
from pathlib import Path

from src.core import politica_escritura_agy

# Raiz del proyecto (roles_repo.py esta en src/core/)
_ROOT = Path(__file__).resolve().parents[2]

# --- Rutas de las CLI (portables, sin rutas de usuario) -----------------------
# Se leen del entorno del proceso, luego del `.env` del repo, y por ultimo el defecto.
# En sistemas no Windows el defecto `%LOCALAPPDATA%\...` no expande y no existe: se cae al PATH.
CLAVE_CLINE_CLI_PATH = "CLINE_CLI_PATH"
CLINE_CLI_PATH_DEFECTO = r"%LOCALAPPDATA%\Cline\cline-cli.exe"
CLAVE_AGY_CLI_PATH = "AGY_CLI_PATH"
AGY_CLI_PATH_DEFECTO = r"%LOCALAPPDATA%\agy\bin\agy.exe"

# Directorios que nunca se escanean al descubrir `.env*` del repo.
_DIRS_IGNORADOS_ESCANEO = frozenset({".git", ".venv", "node_modules", "__pycache__"})
# Tope defensivo de reglas dinamicas (evita un `--settings` gigantesco).
_LIMITE_REGLAS_DINAMICAS = 200
_RE_LINEA_DOTENV = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=(.*)$")


# Registro de modelos por rol (espejo de la seccion "MODELO REQUERIDO" de cada SKILL.md)
_CONFIG_ROLES = Path(__file__).resolve().parent / "config_roles_modelos.json"
# Roles definitivos (claves = SSOT) + skills de .cline/skills/ por rol y alias de ids legados.
# Archivo NO sellado; el SSOT sigue siendo config_roles_modelos.json.
_ROLES_OPERATIVOS = Path(__file__).resolve().parent / "roles_operativos.json"
# Directorio de skills (system prompt de cada rol)
_SKILLS_DIR = _ROOT / "src" / "skills"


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
    "- Trabaja siempre dentro del directorio de trabajo indicado en la tarea; no hagas cd "
    "a otra carpeta ni inventes rutas absolutas.\n"
)


# Linea fija agregada al final de la tarea en todo despacho (S2.42, idempotente).
RESTRICCION_ENV_TAREA = (
    "RESTRICCION FIJA: no abras, listes ni extraigas nombres de .env ni de variables de entorno; "
    "usa el codigo de configuracion, src/core/config_llaves.json o los runbooks."
)


def agregar_restriccion_env(task: str) -> str:
    """Agrega al final de la tarea la restriccion fija sobre .env (idempotente)."""
    texto = task or ""
    if RESTRICCION_ENV_TAREA in texto:
        return texto
    base = texto.rstrip()
    return f"{base}\n\n{RESTRICCION_ENV_TAREA}" if base else RESTRICCION_ENV_TAREA


def _leer_clave_dotenv(clave: str, ruta_env: Path | None = None) -> str | None:
    """Lee SOLO `clave` del `.env` del repo (nunca lee, registra ni devuelve otras claves)."""
    ruta = Path(ruta_env) if ruta_env is not None else _ROOT / ".env"
    try:
        if not ruta.is_file():
            return None
        with ruta.open("r", encoding="utf-8", errors="replace") as fh:
            for linea in fh:
                coincidencia = _RE_LINEA_DOTENV.match(linea)
                if not coincidencia or coincidencia.group(1) != clave:
                    continue
                valor = coincidencia.group(2).strip()
                if len(valor) >= 2 and valor[0] == valor[-1] and valor[0] in ("'", '"'):
                    valor = valor[1:-1].strip()
                return valor or None
    except OSError:
        return None
    return None


def valor_ruta_cli(clave: str, defecto: str, ruta_env: Path | None = None) -> str:
    """Valor configurado para una CLI: entorno del proceso, `.env` del repo o defecto portable.

    El valor se expande con `os.path.expandvars` (p. ej. `%LOCALAPPDATA%\\...`).
    """
    crudo = (os.environ.get(clave) or "").strip()
    if not crudo:
        crudo = _leer_clave_dotenv(clave, ruta_env) or ""
    if not crudo:
        crudo = defecto
    return os.path.expandvars(crudo) if crudo else ""


def _resolver_ejecutable_cli(
    clave: str, defecto: str, nombre_path: str, ruta_env: Path | None = None
) -> str | None:
    """Resuelve una CLI: valor configurado si el archivo existe; si no, el PATH."""
    candidato = valor_ruta_cli(clave, defecto, ruta_env)
    if candidato:
        ruta = Path(os.path.expanduser(candidato))
        try:
            if ruta.is_file():
                return str(ruta)
        except OSError:  # pragma: no cover - rutas invalidas en el SO
            pass
    return shutil.which(nombre_path)


def _ruta_cline_cli(ruta_env: Path | None = None) -> str:
    """Localiza cline-cli.exe sin hardcodear el usuario ni la ruta absoluta.

    Orden: 1) `CLINE_CLI_PATH` (entorno o `.env` del repo, expandido con expandvars),
    2) `%LOCALAPPDATA%\\Cline\\cline-cli.exe`, 3) PATH, 4) el nombre pelado `cline-cli`.
    """
    return (
        _resolver_ejecutable_cli(CLAVE_CLINE_CLI_PATH, CLINE_CLI_PATH_DEFECTO, "cline-cli", ruta_env)
        or "cline-cli"
    )


def cargar_config_roles():
    """Carga el registro de modelos por rol desde config_roles_modelos.json."""
    with open(_CONFIG_ROLES, "r", encoding="utf-8") as f:
        return json.load(f)


def cargar_roles_operativos() -> dict:
    """Carga el mapa de roles definitivos (clave = id del SSOT + skills) desde roles_operativos.json.

    Este archivo NO es el SSOT: declara que skills de `.cline/skills/` puede cargar cada rol bajo
    demanda. Sus claves son exactamente las de config_roles_modelos.json.
    """
    with open(_ROLES_OPERATIVOS, "r", encoding="utf-8") as f:
        return json.load(f).get("roles", {})


def cargar_alias_legados() -> dict:
    """Mapa {id legado -> id nuevo} para bitacoras, docs historicos y el ledger de idempotencia."""
    with open(_ROLES_OPERATIVOS, "r", encoding="utf-8") as f:
        return json.load(f).get("alias_legados", {})


def normalizar_rol(agent_id):
    """Devuelve el id del SSOT de un rol: id nuevo -> igual; alias legado -> id nuevo.

    Un id desconocido se devuelve igual a proposito: `resolver_modelo_rol` lanza
    `RolDesconocidoError` (fail-closed, sin fallback silencioso).
    """
    if not isinstance(agent_id, str):
        return agent_id
    if agent_id in cargar_roles_operativos():
        return agent_id
    return cargar_alias_legados().get(agent_id, agent_id)


def nombre_operativo(agent_id):
    """Nombre definitivo del rol (acepta alias legado o id nuevo); None si no esta registrado."""
    roles = cargar_roles_operativos()
    if agent_id in roles:
        return agent_id
    nuevo = cargar_alias_legados().get(agent_id)
    return nuevo if nuevo in roles else None


def skills_de_rol(agent_id) -> list:
    """Skills de `.cline/skills/` que el rol puede cargar bajo demanda (acepta alias o id nuevo).

    Lista vacia si el rol no esta en roles_operativos.json o no declara skills.
    """
    entrada = cargar_roles_operativos().get(normalizar_rol(agent_id))
    if entrada is None:
        return []
    return list(entrada.get("skills", []))


def _bloque_skills(agent_id) -> str:
    """Bloque FIJO de skills disponibles para el rol (mismo texto siempre: no rompe la cache)."""
    skills = skills_de_rol(agent_id)
    if not skills:
        return ""
    lineas = [
        "\n\n## SKILLS DISPONIBLES (bajo demanda)",
        *[f"- {nombre}: Get-Content -Encoding UTF8 .cline\\skills\\{nombre}\\SKILL.md" for nombre in skills],
        "Léela solo antes de tocar esa tecnología.",
    ]
    return "\n".join(lineas)


def _con_nombre_operativo(resultado, agent_id):
    """Agrega 'nombre_operativo' al dict de salida cuando el rol tiene alias aprobado."""
    alias = nombre_operativo(agent_id)
    if alias is not None and isinstance(resultado, dict):
        return {**resultado, "nombre_operativo": alias}
    return resultado


TIERS_VALIDOS = ("low", "mid", "high")


class RolDesconocidoError(ValueError):
    """El id del rol no esta en config_roles_modelos.json (fail-closed, sin fallback)."""


def resolver_modelo_rol(agent_id):
    """Devuelve (provider, model, prioridad) para un rol registrado.

    Un rol no registrado lanza RolDesconocidoError: antes caia en silencio al tier "max",
    lo que ocultaba errores de tipeo y alias viejos (ver Semana 2, S2.2).
    """
    config = cargar_config_roles()
    rol = config.get("roles", {}).get(agent_id)
    if rol is None:
        raise RolDesconocidoError(
            f"Rol '{agent_id}' no registrado en config_roles_modelos.json "
            f"(registrados: {sorted(config.get('roles', {}))})"
        )
    return rol["provider"], rol["model"], rol.get("prioridad", "mid")


def resolver_tier_rol(agent_id: str) -> str:
    """Devuelve el tier FinOps ('low'|'mid'|'high') del rol en el SSOT (fail-closed)."""
    rol_id = normalizar_rol(agent_id)
    config = cargar_config_roles()
    rol = config.get("roles", {}).get(rol_id)
    if rol is None:
        raise RolDesconocidoError(
            f"Rol '{agent_id}' no registrado en config_roles_modelos.json "
            f"(registrados: {sorted(config.get('roles', {}))})"
        )
    if "tier" not in rol or rol["tier"] is None:
        return "high" if rol.get("prioridad") == "max" else "mid"
    tier = str(rol["tier"]).strip().lower()
    if tier not in TIERS_VALIDOS:
        raise ValueError(
            f"Tier invalido '{rol['tier']}' para rol '{rol_id}' (validos: {', '.join(TIERS_VALIDOS)})"
        )
    return tier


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
    # Acepta el id nuevo ('programador') o un alias legado ('rol-aula'); normaliza al id del SSOT.
    agent_id = normalizar_rol(agent_id)
    provider, model, prioridad = resolver_modelo_rol(agent_id)
    # Bloque de skills ANTES del cortacircuito (texto fijo: apto para la cache del prompt).
    system_prompt = cargar_system_prompt(agent_id) + _bloque_skills(agent_id) + _GUARDRAIL_TERMINAL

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
    cmd.append(agregar_restriccion_env(task))
    return cmd, provider, model, prioridad


def encontrar_agy() -> str | None:
    """Localiza el ejecutable de `agy`.

    Orden: 1) `AGY_CLI_PATH` (entorno o `.env` del repo, expandido con expandvars),
    2) `%LOCALAPPDATA%\\agy\\bin\\agy.exe`, 3) PATH.
    """
    return _resolver_ejecutable_cli(CLAVE_AGY_CLI_PATH, AGY_CLI_PATH_DEFECTO, "agy")


def _es_nombre_dotenv(nombre: str) -> bool:
    """`True` si el NOMBRE de archivo es un `.env*` (empieza por `.env`, contiene `.env.` o acaba en `.env`)."""
    bajo = nombre.lower()
    return bajo.startswith(".env") or ".env." in bajo or bajo.endswith(".env")


def _descubrir_archivos_sensibles(raiz: Path | None = None) -> tuple[list[str], list[str]]:
    """Descubre SOLO por NOMBRE (nunca por contenido) los `.env*` y los `SKILL.md` del repo.

    Devuelve `(rutas_dotenv, rutas_skill)` relativas a `raiz` con separador `/` y ordenadas.
    Omite `.git`, `.venv`, `node_modules` y `__pycache__`, y no sigue symlinks.
    """
    base = Path(raiz) if raiz is not None else _ROOT
    dotenv: list[str] = []
    skills: list[str] = []
    for dirpath, dirnames, filenames in os.walk(base, followlinks=False):
        dirnames[:] = [d for d in dirnames if d.lower() not in _DIRS_IGNORADOS_ESCANEO]
        for nombre in filenames:
            bajo = nombre.lower()
            es_dotenv = _es_nombre_dotenv(nombre)
            if not es_dotenv and bajo != "skill.md":
                continue
            ruta = Path(dirpath) / nombre
            try:
                if ruta.is_symlink():
                    continue
                relativa = ruta.relative_to(base).as_posix()
            except (OSError, ValueError):  # pragma: no cover - SO sin symlinks / ruta fuera de base
                continue
            (dotenv if es_dotenv else skills).append(relativa)
    return sorted(dotenv), sorted(skills)


def reglas_write_file_protegidas(raiz: Path | None = None) -> list[str]:
    """Reglas `write_file(<ruta relativa>)` para `.env*` (primero) y los `SKILL.md` sellados.

    Incluye siempre `.env`, `src/core/config_roles_modelos.json`, `shared/db` y `.agents` (el hook
    nativo de agy: sin esta regla agy podria reescribir su propia barrera, encargo D). Si el total
    excede `_LIMITE_REGLAS_DINAMICAS` falla de forma segura (`ValueError`): nunca omite un `.env`.
    """
    dotenv, skills = _descubrir_archivos_sensibles(raiz)
    protegidas: list[str] = []
    for ruta in (".env", "src/core/config_roles_modelos.json", "shared/db", ".agents", *dotenv):
        if ruta not in protegidas:
            protegidas.append(ruta)
    reglas = [f"write_file({ruta})" for ruta in protegidas]
    if len(reglas) > _LIMITE_REGLAS_DINAMICAS:
        raise ValueError(
            f"demasiados .env para proteger ({len(reglas)} > {_LIMITE_REGLAS_DINAMICAS}): "
            "no se puede construir --settings sin omitir un .env"
        )
    for ruta in skills:
        regla = f"write_file({ruta})"
        if regla in reglas:
            continue
        if len(reglas) >= _LIMITE_REGLAS_DINAMICAS:
            raise ValueError(
                f"demasiados archivos que proteger (> {_LIMITE_REGLAS_DINAMICAS} reglas): "
                "no se puede construir --settings sin omitir protecciones"
            )
        reglas.append(regla)
    return reglas


def _permisos_con_protecciones(obj: dict) -> dict:
    """Copia profunda de `obj` con las reglas `write_file` dinamicas agregadas a `permissions.deny`.

    No muta `obj` (el original sigue intacto) y no duplica reglas ya presentes.
    """
    copia = copy.deepcopy(obj)
    reglas = reglas_write_file_protegidas()
    permisos = copia.get("permissions")
    if permisos is None:
        permisos = {}
        copia["permissions"] = permisos
    elif not isinstance(permisos, dict):
        raise TypeError("settings_json para agy: 'permissions' debe ser un objeto JSON")
    deny = permisos.get("deny")
    if deny is None:
        deny = []
    elif not isinstance(deny, list):
        raise TypeError("settings_json para agy: 'permissions.deny' debe ser una lista")
    else:
        deny = list(deny)
    existentes = {str(regla).strip() for regla in deny}
    for regla in reglas:
        if regla not in existentes:
            deny.append(regla)
            existentes.add(regla)
    permisos["deny"] = deny
    return copia


def _serializar_settings_agy(settings_json: dict | str | None, rol: str | None = None) -> str | None:
    """Valida (fail-closed) y serializa `--settings` para `agy` sin permitir `command(*)`.

    Ademas agrega a `permissions.deny` (copia profunda, sin mutar la entrada) las reglas
    `write_file(<ruta>)` de los `.env*` y los SKILL.md del repo, y reemplaza cualquier allow de
    escritura por las rutas literales de la frontera del rol
    (`politica_escritura_agy.aplicar_frontera_rol`, derivada del SSOT).
    """
    if settings_json is None:
        return None
    if isinstance(settings_json, str):
        texto = settings_json.strip()
        if not texto:
            return None
        try:
            obj = json.loads(texto)
        except json.JSONDecodeError as exc:
            raise ValueError(f"settings_json invalido para agy: {exc}") from exc
    elif isinstance(settings_json, dict):
        if not settings_json:
            return None
        obj = settings_json
    else:
        raise TypeError(f"settings_json debe ser dict, str o None (recibido {type(settings_json).__name__})")

    if not isinstance(obj, dict):
        raise TypeError("settings_json para agy debe ser un objeto JSON")

    permisos = obj.get("permissions")
    if isinstance(permisos, dict):
        allow = permisos.get("allow")
        if isinstance(allow, list):
            for regla in allow:
                regla_s = str(regla).strip()
                if regla_s in ("command(*)", "write_file(*)") or (
                    "--dangerously-skip-permissions" in regla_s
                ):
                    raise ValueError(f"Regla de permisos prohibida para agy headless: {regla_s}")
    # Copia profunda + deny dinamico de `.env*` y SKILL.md: el original queda intacto.
    protegido = _permisos_con_protecciones(obj)
    # Frontera de escritura POR ROL (31-dic-2026): sin `write_file(.)`, solo lo suyo.
    protegido = politica_escritura_agy.aplicar_frontera_rol(protegido, rol, raiz=_ROOT)
    permisos_finales = protegido.get("permissions") or {}
    total = len(permisos_finales.get("allow") or []) + len(permisos_finales.get("deny") or [])
    if total > _LIMITE_REGLAS_DINAMICAS:
        raise ValueError(
            f"demasiadas reglas para --settings ({total} > {_LIMITE_REGLAS_DINAMICAS}) en el rol "
            f"'{rol}': no se puede enviar la politica de escritura completa"
        )
    return json.dumps(protegido, ensure_ascii=False, separators=(",", ":"))


def construir_comando_agy(
    agent_id: str,
    task: str,
    model: str,
    timeout: int = 0,
    modo_permisos: str = "auto",
    json_output: bool = True,
    agy_bin: str | None = None,
    settings_json: dict | str | None = None,
) -> list[str]:
    """Construye el comando CLI de `agy` inyectando system prompt y restricciones en `-p`."""
    agent_id = normalizar_rol(agent_id)
    resolver_modelo_rol(agent_id)
    system_prompt = cargar_system_prompt(agent_id) + _bloque_skills(agent_id) + _GUARDRAIL_TERMINAL
    prompt = f"{system_prompt}\n\n## TAREA\n{agregar_restriccion_env(task)}"

    binario = agy_bin or encontrar_agy() or "agy"
    cmd = [binario, "--model", str(model)]
    if modo_permisos:
        cmd += ["--mode", str(modo_permisos)]
    settings_str = _serializar_settings_agy(settings_json, rol=agent_id)
    if settings_str:
        cmd += ["--settings", settings_str]
    if timeout and int(timeout) > 0:
        minutos = max(1, math.ceil(int(timeout) / 60))
        cmd += ["--print-timeout", f"{minutos}m"]
    if json_output:
        cmd += ["--output-format", "json"]
    cmd += ["-p", prompt]
    return cmd
