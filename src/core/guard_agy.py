"""Adaptador de la barrera F2 para los hooks nativos de agy (Antigravity).

`agy` NO pasa por el hook `PreToolUse` de Cline. Desde el encargo D su barrera es el hook de
workspace `.agents/hooks.json`, que ejecuta ESTE adaptador. El adaptador traduce el payload de agy
(`toolCall.name` / `toolCall.args`) al payload que ya entiende la barrera existente
(`.cline/hooks/PreToolUse.py` -> `src.core.barrera_comandos.evaluar`) y devuelve la respuesta en el
formato de agy (`{"decision": "allow"|"deny", "reason": "..."}`).

Reutiliza, SIN duplicar:
  - las reglas de `barrera_comandos` (secretos, genealogia, borrado, historia git),
  - la matriz de fronteras del SSOT via `fronteras_roles` (SOLO lectura; el SSOT no se toca),
  - el mismo `ECOSISTEMA_ROL_ACTUAL` que usa el hook de Cline.

Capas propias de este adaptador (agy no tiene las de Cline):
  1. Denegacion SIEMPRE, sea cual sea el rol: `.agents/**` (agy no edita su propio hook),
     `shared/db/**`, `.env*`, `.git/**` y cualquier ruta fuera del repo.
  2. Nivel 2 (`nivel_2_en` del SSOT): se DENIEGA salvo aprobacion registrada verificable para la
     terna exacta `(despacho_id, rol, ruta_relativa)` (`politica_escritura_agy`,
     `ECOSISTEMA_DESPACHO_ID`). `src/core/config_roles_modelos.json` solo admite aprobacion para
     `arquitecto-ecosistema` y queda denegada en cualquier otro caso.
  3. `run_command` con lista blanca en paridad con `permisos_headless_agy`: `pytest`,
     `<python> -m pytest`, `ruff check` (sin `--fix` ni `format`), modulos Python de solo lectura
     (`--check` obligatorio cuando el modulo escribe por defecto), `git` de solo lectura y cmdlets
     PowerShell de solo lectura (sin `Get-Date`). Se deniega cualquier encadenamiento, redireccion,
     expansion o mencion a secretos/rutas protegidas.
  4. Subagentes nativos (`invoke_subagent`, `define_subagent`) SIEMPRE denegados; herramientas MCP
     (`call_mcp_tool`, `mcp_*`, `mcp__*`) solo si figuran en la allowlist explicita
     (`MCP_HERRAMIENTAS_PERMITIDAS` / `ECOSISTEMA_AGY_MCP_ALLOWLIST`, respetando modo planificador);
     `manage_task` solo acciones de consulta.
  5. Herramientas NO clasificadas: DENEGADAS. Solo se permite la lista explicita de herramientas
     de lectura (`_HERRAMIENTAS_LECTURA`); una herramienta nueva de agy no se auto-habilita.

Fail-closed DENTRO del adaptador: ante excepcion, payload invalido, herramienta de escritura sin
ruta o import fallido se sale con codigo 0 y `{"decision": "deny", ...}` en stdout (los hooks de
workspace de agy hacen FAIL OPEN ante codigo distinto de 0, timeout o JSON invalido). Limitacion
conocida y no resoluble desde aqui: si el proceso no arranca (sin `.venv` ni `py`) o supera el
`timeout` del hook, agy continua; la segunda capa es la denegacion literal `write_file(.agents)` de
`--settings` (`roles_repo.reglas_write_file_protegidas`).

Uso (lo invoca `.agents/hooks.json`; no se llama a mano):
    <python> src/core/guard_agy.py < payload.json
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import sys
from collections.abc import Iterable, Mapping
from datetime import datetime, timedelta, timezone
from pathlib import Path

# Raiz del repo: este archivo vive en src/core/.
_RAIZ_REPO = Path(__file__).resolve().parents[2]

# --- Herramientas de agy -------------------------------------------------------------------
_HERRAMIENTAS_ESCRITURA = frozenset(
    {
        "write_file",
        "write_to_file",
        "edit_file",
        "replace_file_content",
        "multi_replace_file_content",
    }
)
_HERRAMIENTAS_EDICION = frozenset(
    {"edit_file", "replace_file_content", "multi_replace_file_content"}
)
_HERRAMIENTAS_COMANDO = frozenset({"run_command"})
_HERRAMIENTAS_LECTURA = frozenset(
    {
        "read_file",
        "read_many_files",
        "view_file",
        "open_file",
        "list_dir",
        "list_files",
        "find_file",
        "grep",
        "search_files",
    }
)
#: Subagentes nativos SIEMPRE denegados (ni una allowlist MCP puede habilitarlos).
_SUBAGENTES_NATIVOS_DENEGADOS = frozenset({"invoke_subagent", "define_subagent"})
_HERRAMIENTAS_DENEGADAS = _SUBAGENTES_NATIVOS_DENEGADOS
_CALL_MCP_TOOL = "call_mcp_tool"
_PREFIJOS_HERRAMIENTA_MCP = ("mcp_", "mcp__")
#: Variable de entorno para configurar/sobrescribir la allowlist explicita de herramientas MCP.
ENV_MCP_ALLOWLIST = "ECOSISTEMA_AGY_MCP_ALLOWLIST"
#: Allowlist explicita por defecto de herramientas MCP de solo lectura permitidas en agy.
MCP_HERRAMIENTAS_PERMITIDAS: frozenset[str] = frozenset(
    {
        "estado_bolsas",
        "estado_despacho",
        "mcp_ecosistema_despacho_estado_bolsas",
        "mcp_ecosistema_despacho_estado_despacho",
        "mcp__ecosistema-despacho__estado_bolsas",
        "mcp__ecosistema-despacho__estado_despacho",
    }
)
_MANAGE_TASK = "manage_task"
#: Unicas acciones de `manage_task` que no inyectan entrada en un proceso.
_MANAGE_TASK_LECTURA = frozenset({"list", "status", "get", "read", "wait", "output", "info"})

# --- Protecciones independientes del rol ----------------------------------------------------
#: Globs/rutas que NINGUN rol puede escribir desde agy (sin excepcion ni aprobacion posible).
_PROTEGIDAS_SIEMPRE = (
    ".agents",
    "shared/db",
    ".git",
)
#: SSOT sellado: denegado salvo `arquitecto-ecosistema` con aprobacion Nivel 2 explicita.
_RUTA_SSOT = "src/core/config_roles_modelos.json"
_ROL_DUENO_SSOT = "arquitecto-ecosistema"
#: Variable de entorno con el identificador del despacho actual (para validar Nivel 2).
ENV_DESPACHO_ID = "ECOSISTEMA_DESPACHO_ID"

# --- Lista blanca de comandos ---------------------------------------------------------------
_VERBOS_PYTHON = frozenset({"python", "python3", "py"})
_GIT_LECTURA = frozenset(
    {"status", "diff", "log", "grep", "show", "ls-files", "rev-parse", "branch"}
)
#: Cmdlets PowerShell de solo lectura en paridad exacta con `config_bolsas_motores.json` (sin Get-Date).
_PS_CMDLETS_LECTURA = frozenset(
    {
        "get-childitem",
        "get-content",
        "select-string",
        "test-path",
        "get-process",
        "measure-object",
    }
)
#: Modulos Python permitidos SOLO cuando se invocan con `--check` (sin flags de escritura).
_MODULOS_PYTHON_SOLO_CHECK = frozenset(
    {
        "src.core.gen_indice_docs",
        "src.core.gen_indice_bitacora",
        "src.core.gen_registro_roles",
        "src.core.memoria_check",
        "src.core.candado_ssot",
        "src.core.huerfanos_despacho",
        "src.core.politica_ramas",
        "src.core.fronteras_roles",
        "src.core.skillopt_gobierno",
    }
)
#: Modulos Python estrictamente de solo lectura que no requieren `--check`.
_MODULOS_PYTHON_LECTURA_SIN_CHECK = frozenset({"src.systems.radar.audit_secrets"})
#: Flags de escritura prohibidos en modulos Python de solo lectura.
_PYTHON_MODULO_FLAGS_ESCRITURA = (
    "--sellar",
    "--cerrar",
    "--generar",
    "--escribir",
    "--fix",
    "--fix-only",
    "--unsafe-fixes",
    "--aplicar",
    "--output",
    "--output-file",
    "-o",
)
#: Unico subcomando de `ruff` permitido: `check` no escribe archivos.
_RUFF_SUBCOMANDO = "check"
#: Flags de `ruff` que ESCRIBEN (o reescriben) archivos: prohibidos en agy headless.
_RUFF_FLAGS_ESCRITURA = ("--fix", "--fix-only", "--unsafe-fixes", "--add-noqa", "--output-file")

#: Metacaracteres de cmd.exe/PowerShell que permiten encadenar, redirigir o expandir.
_METACARACTERES_PROHIBIDOS = (";", "&", "|", ">", "<", "`", "$", "\n", "\r", "%", "^", "!")

#: Patrones de secretos o rutas protegidas prohibidos en cualquier `run_command` (paridad --settings).
_PATRONES_COMANDO_SENSIBLE: tuple[tuple[str, str, re.Pattern[str]], ...] = (
    (
        "secretos",
        "el comando menciona una ruta de secreto (.env*)",
        re.compile(r"(?i)\.env(?:\.[A-Za-z0-9_.-]+)?(?![A-Za-z0-9_])"),
    ),
    (
        "secretos",
        "el comando intenta consultar variables de entorno (env:/os.environ/printenv)",
        re.compile(r"(?i)(?:\benv:|os\.environ|\bprintenv\b)"),
    ),
    (
        "ruta_protegida",
        "el comando menciona una ruta protegida (shared/db o variables de genealogia)",
        re.compile(r"(?i)(?:shared[/\\]db|\bGENEALOGIA_DIR\b|\bGENEALOGIA_REPO_DIR\b)"),
    ),
)

# --- Modo PLANIFICADOR (solo lectura) -------------------------------------------------------
#: Variable que marca un despacho como PLANIFICADOR. La fija `src/core/flujo.py` y SOLO mientras
#: crea el proceso de ese despacho (el hijo la hereda en el `Popen`). Es DISTINTA de
#: `ECOSISTEMA_DELEGATION_DEPTH`, que no se toca.
ENV_MODO_PLANIFICADOR = "ECOSISTEMA_MODO_PLANIFICADOR"
#: Valores que NO activan el modo (todo lo demas lo activa: fail-closed).
_VALORES_INACTIVO = frozenset({"", "0", "false", "no", "off", "none"})


def modo_planificador_activo(entorno: dict | None = None) -> bool:
    """True si el despacho en curso es el PLANIFICADOR (solo lectura).

    Fail-closed: cualquier valor que no sea explicitamente inactivo activa el modo, de modo que un
    valor raro nunca deja escribir al planificador.
    """
    valores = os.environ if entorno is None else entorno
    return str(valores.get(ENV_MODO_PLANIFICADOR, "")).strip().lower() not in _VALORES_INACTIVO



_CLAVES_LLAMADA = ("toolCall", "tool_call", "toolUse", "tool_use", "tool")

_BARRERA: tuple | None = None


# --------------------------------------------------------------------------- carga de la barrera


def _barrera():
    """Importa (una vez) la barrera, la matriz del SSOT y la politica Nivel 2 de agy.

    Se hace de forma perezosa porque el archivo se ejecuta como script desde `src/core/`
    (`sys.path[0]` es esa carpeta) y porque un import fallido debe acabar en `deny`, no en
    traceback.
    """
    global _BARRERA
    if _BARRERA is None:
        if str(_RAIZ_REPO) not in sys.path:
            sys.path.insert(0, str(_RAIZ_REPO))
        from src.core import barrera_comandos, fronteras_roles, politica_escritura_agy

        _BARRERA = (barrera_comandos, fronteras_roles, politica_escritura_agy)
    return _BARRERA


# --------------------------------------------------------------------------- utilidades


def _leer_stdin() -> str:
    if hasattr(sys.stdin, "buffer"):
        return sys.stdin.buffer.read().decode("utf-8", errors="replace")
    return sys.stdin.read()


def _responder(decision: str, motivo: str | None = None) -> None:
    """Escribe UNA sola linea JSON en stdout (nada mas)."""
    if hasattr(sys.stdout, "reconfigure"):
        with contextlib.suppress(AttributeError, OSError, ValueError):
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    data: dict[str, str] = {"decision": decision}
    if motivo:
        data["reason"] = motivo
    sys.stdout.write(json.dumps(data, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def _redactar_minimo(texto: str, max_len: int = 300) -> str:
    """Redaccion local stdlib para cuando `barrera_comandos` no se pudo importar."""
    limpio = " ".join(str(texto or "").split())
    for patron, reemplazo in (
        (re.compile(r"\bsk-or-v1-[A-Za-z0-9_-]{8,}"), "sk-or-v1-***"),
        (re.compile(r"\bsk-[A-Za-z0-9_-]{8,}"), "sk-***"),
        (re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9_]{8,}"), "ghp_***"),
        (re.compile(r"\bbot\d+:[A-Za-z0-9_-]{10,}"), "bot***"),
        (re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._+/=-]{8,}"), "Bearer ***"),
    ):
        limpio = patron.sub(reemplazo, limpio)
    if max_len > 0 and len(limpio) > max_len:
        return limpio[: max_len - 3] + "..."
    return limpio


def _redactar(texto: str) -> str:
    try:
        barrera, _f, _p = _barrera()
        return barrera.redactar_comando(texto, max_len=300)
    except Exception:  # noqa: BLE001 - el log nunca debe romper la respuesta del hook
        return _redactar_minimo(texto)


def _iso_lima_seguro() -> str:
    """Timestamp ISO-8601 en America/Lima (`-05:00`) con fallback local si falla el import."""
    try:
        if str(_RAIZ_REPO) not in sys.path:
            sys.path.insert(0, str(_RAIZ_REPO))
        from src.core import tiempo_lima

        return tiempo_lima.iso_lima()
    except Exception:  # noqa: BLE001 - el log nunca debe romper la respuesta del hook
        return datetime.now(timezone(timedelta(hours=-5))).isoformat(timespec="seconds")


def _registrar_evento(*, regla: str, herramienta: str, resumen: str) -> None:
    """Registra el bloqueo en `logs/barrera_comandos.jsonl` (mismo formato que el hook de Cline)."""
    ruta_log = Path(
        os.environ.get("BARRERA_LOG_PATH") or (_RAIZ_REPO / "logs" / "barrera_comandos.jsonl")
    )
    entrada = {
        "ts": _iso_lima_seguro(),
        "regla": regla,
        "herramienta": herramienta or "desconocida",
        "comando": _redactar(resumen),
        "workspace": str(_RAIZ_REPO),
        "origen": "agy",
    }
    try:
        ruta_log.parent.mkdir(parents=True, exist_ok=True)
        with ruta_log.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entrada, ensure_ascii=False) + "\n")
    except OSError:
        pass


def _normalizar_args(args: dict) -> dict:
    """Claves de `args` en minusculas (agy usa PascalCase y a veces minusculas)."""
    return {str(clave).strip().lower(): valor for clave, valor in (args or {}).items()}


def _valor(args: dict, *claves):
    for clave in claves:
        if clave in args and args[clave] is not None:
            return args[clave]
    return None


def extraer_llamada(payload: dict) -> tuple[str, dict]:
    """Extrae `(nombre_herramienta, args_normalizados)` del payload de agy."""
    if not isinstance(payload, dict):
        raise TypeError("payload no es un objeto JSON")
    for clave in _CLAVES_LLAMADA:
        bloque = payload.get(clave)
        if not isinstance(bloque, dict):
            continue
        nombre = bloque.get("name") or bloque.get("toolName") or bloque.get("tool_name") or ""
        crudos = bloque.get("args")
        if crudos is None:
            crudos = bloque.get("input")
        if crudos is None:
            crudos = bloque.get("parameters")
        if crudos is None:
            crudos = {}
        if not isinstance(crudos, dict):
            raise TypeError("los 'args' de la llamada no son un objeto JSON")
        return str(nombre or "").strip(), _normalizar_args(crudos)

    nombre = payload.get("toolName") or payload.get("tool_name") or payload.get("name") or ""
    crudos = payload.get("args") or payload.get("input") or {}
    if not isinstance(crudos, dict):
        raise TypeError("los 'args' de la llamada no son un objeto JSON")
    return str(nombre or "").strip(), _normalizar_args(crudos)


def _resumen(nombre: str, args: dict) -> str:
    """Resumen sin contenido de archivos para el log."""
    comando = _valor(
        args, "commandline", "command_line", "command", "cmd", "shell_command", "script"
    )
    if isinstance(comando, str) and comando.strip():
        return f"{nombre}: {comando.strip()}"
    ruta = _valor(args, "path", "file_path", "filepath", "target_file", "targetfile", "file")
    if isinstance(ruta, str) and ruta.strip():
        return f"{nombre}: {ruta.strip()}"
    return nombre or "<sin herramienta>"


# --------------------------------------------------------------------------- rutas


def _resolver(ruta_texto: str, raiz: Path, cwd: str | None = None) -> Path | None:
    """Ruta absoluta normalizada; `None` si el texto no es una ruta evaluable."""
    limpia = str(ruta_texto or "").strip().strip('"').strip("'")
    if not limpia or limpia.startswith("-") or "://" in limpia:
        return None
    norm = limpia.replace("\\", os.sep).replace("/", os.sep)
    try:
        p = Path(norm)
        if not p.is_absolute():
            base = Path(cwd) if cwd else raiz
            p = base / p
        return Path(os.path.normpath(os.path.abspath(str(p))))
    except (OSError, ValueError):
        return None


def _relativa(ruta: Path, raiz: Path) -> str | None:
    """Ruta relativa con `/` o `None` si queda fuera del repo."""
    try:
        rel = os.path.relpath(str(ruta), str(raiz))
    except (OSError, ValueError):
        return None
    rel = rel.replace("\\", "/")
    if rel == ".." or rel.startswith("../"):
        return None
    return rel


def _motivo_protegida(relativa: str) -> tuple[str, str] | None:
    """Denegacion incondicional (`.agents`, `shared/db`, `.git`, `.env*`) o `None`."""
    bajo = relativa.lower()
    for patron in _PROTEGIDAS_SIEMPRE:
        if bajo == patron or bajo.startswith(patron + "/"):
            return "ruta_protegida", f"escritura en '{patron}' ({relativa}) prohibida para agy"
    for seg in bajo.split("/"):
        if seg == ".env" or seg.startswith(".env.") or ".env." in seg or seg.endswith(".env"):
            return "secretos", f"escritura sobre ruta de secreto ({relativa})"
    return None


# --------------------------------------------------------------------------- evaluacion


def _evaluar_escritura(
    herramienta: str, args: dict, raiz: Path, cwd: str | None
) -> tuple[bool, str | None, str | None]:
    """Evalua `write_file`/`edit_file`: protecciones fijas, Nivel 2 aprobado y matriz del SSOT."""
    ruta_texto = _valor(args, "path", "file_path", "filepath", "target_file", "targetfile", "file")
    if not isinstance(ruta_texto, str) or not ruta_texto.strip():
        return True, "payload_invalido", f"'{herramienta}' sin ruta: no se puede evaluar la frontera"
    resuelta = _resolver(ruta_texto, raiz, cwd)
    if resuelta is None:
        return True, "payload_invalido", f"ruta invalida en '{herramienta}'"
    relativa = _relativa(resuelta, raiz)
    if relativa is None:
        return True, "fuera_del_repo", f"escritura fuera del repo ({resuelta})"

    protegida = _motivo_protegida(relativa)
    if protegida is not None:
        return True, protegida[0], protegida[1]

    barrera, fronteras, politica = _barrera()
    rol = fronteras.rol_actual()
    despacho_id = (os.environ.get(ENV_DESPACHO_ID) or "").strip() or None

    if fronteras.normalizar_ruta(relativa) == _RUTA_SSOT and rol != _ROL_DUENO_SSOT:
        return (
            True,
            "ruta_protegida",
            f"escritura en '{_RUTA_SSOT}' ({relativa}) prohibida para agy",
        )

    if rol:
        f = fronteras.frontera(rol)
        if f is not None:
            for patron in f.nivel_2_en:
                if fronteras.coincide(patron, relativa):
                    if despacho_id and politica.tiene_aprobacion_nivel2(
                        despacho_id, f.rol, relativa
                    ):
                        break
                    motivo = (
                        f"Nivel 2 ({patron}): '{rol}' exige aprobacion registrada "
                        "para (despacho_id, rol, ruta)"
                    )
                    return True, "nivel_2", motivo

    subcomando = "str_replace" if herramienta in _HERRAMIENTAS_EDICION else "create"
    payload = {
        "tool_call": {
            "name": "editor",
            "input": {"path": str(resuelta), "command": subcomando},
        }
    }
    bloquear, regla, motivo = barrera.evaluar(
        payload, raiz_repo=raiz, genealogia_root=barrera.leer_genealogia_root_env(raiz)
    )
    if bloquear:
        return bloquear, regla, motivo
    return _frontera_por_defecto(relativa)


def _frontera_por_defecto(relativa: str) -> tuple[bool, str | None, str | None]:
    """agy es DEFAULT-DENY de escritura: sin rol tambien se deniega.

    `fronteras_roles.evaluar_escritura` no bloquea una ruta que no es de nadie (p. ej. un archivo
    NUEVO con extension que no casa con `src/**/*.py`), pero `agy` headless no tiene sesion
    supervisada: aqui se exige que la ruta este DENTRO de la frontera concedida, igual que el
    default-deny de `--settings` (`politica_escritura_agy`).

    Sin `ECOSISTEMA_ROL_ACTUAL` NO se inventa frontera: se deniega toda escritura. Antes se
    permitia (se imitaba el hook de Cline), lo que dejaba a agy escribiendo sin rol conocido
    --justo el caso en que la matriz no puede decidir--; el hook de Cline es interactivo y agy no.
    """
    _barrera_mod, fronteras, _politica = _barrera()
    rol = fronteras.rol_actual()
    if not rol:
        return (
            True,
            "frontera_roles",
            "sin ECOSISTEMA_ROL_ACTUAL agy no escribe: no hay frontera que aplicar (fail-closed)",
        )
    f = fronteras.frontera(rol)
    if f is None:
        return True, "frontera_roles", f"'{rol}' no esta en el SSOT: sin frontera de escritura"

    if fronteras.cubre(f, relativa) and not fronteras.prohibida(f, relativa):
        return False, None, None
    capaz = fronteras.roles_capaces([relativa], excluir=rol)
    destino = f"el rol correcto es '{capaz}'" if capaz else "ningun rol del SSOT es su escritor"
    return True, "frontera_roles", f"'{rol}' no escribe en '{relativa}'; {destino}"


def _evaluar_lectura(
    args: dict, raiz: Path, cwd: str | None
) -> tuple[bool, str | None, str | None]:
    """Delega la lectura en la barrera (bloquea `.env*` y rutas de secreto)."""
    ruta_texto = _valor(args, "path", "file_path", "filepath", "target_file", "file")
    if not isinstance(ruta_texto, str) or not ruta_texto.strip():
        return False, None, None
    resuelta = _resolver(ruta_texto, raiz, cwd)
    if resuelta is None:
        return True, "payload_invalido", "lectura con ruta invalida"
    barrera, _f, _p = _barrera()
    payload = {"tool_call": {"name": "read_file", "input": {"path": str(resuelta)}}}
    return barrera.evaluar(payload, raiz_repo=raiz)


def _tokenizar(comando: str) -> list[str]:
    """Divide el comando en tokens respetando comillas (sin comerse las `\\` de Windows)."""
    tokens: list[str] = []
    buf: list[str] = []
    comilla: str | None = None
    for caracter in comando:
        if comilla is not None:
            if caracter == comilla:
                comilla = None
            else:
                buf.append(caracter)
        elif caracter in ('"', "'"):
            comilla = caracter
        elif caracter.isspace():
            if buf:
                tokens.append("".join(buf))
                buf = []
        else:
            buf.append(caracter)
    if buf:
        tokens.append("".join(buf))
    return tokens


def _nombre_base(token: str) -> str:
    limpio = token.replace("\\", "/").strip().strip('"').strip("'").rstrip("/")
    base = limpio.rsplit("/", 1)[-1].lower()
    for extension in (".exe", ".cmd", ".bat", ".com", ".ps1"):
        if base.endswith(extension):
            base = base[: -len(extension)]
            break
    return base


def _sin_flags_version(args: list[str]) -> list[str]:
    """Quita `-3`, `-3.13`... de `py` (seleccion de version, no ejecuta codigo)."""
    resto = list(args)
    while resto and re.fullmatch(r"-[23](?:\.\d+)?", resto[0]):
        resto.pop(0)
    return resto


def _git_lectura(args: list[str]) -> tuple[bool, str | None, str | None]:
    if not args:
        return True, "comando_no_permitido", "git sin subcomando"
    subcomando = args[0].lower()
    if subcomando not in _GIT_LECTURA:
        return True, "comando_no_permitido", f"'git {subcomando}' no es de solo lectura"
    resto = [a.lower() for a in args[1:]]
    if any(a.startswith("--output") for a in resto):
        return True, "comando_no_permitido", "git con --output escribe archivos"
    if subcomando == "branch" and resto != ["--show-current"]:
        return True, "comando_no_permitido", "solo se permite 'git branch --show-current'"
    return False, None, None


def _ruff_check(args: list[str]) -> tuple[bool, str | None, str | None]:
    """Solo `ruff check ...`, sin `--fix`/`format`: cualquier otra forma escribe archivos.

    Alineado con el `allow` de `--settings` (`config_bolsas_motores.json`): el despacho ya
    permite `-m ruff`; aqui se abre exactamente la misma puerta, nunca `ruff format` ni `--fix`.
    """
    if not args:
        return True, "comando_no_permitido", "ruff sin subcomando (solo se permite 'ruff check')"
    subcomando = args[0].lower()
    if subcomando != _RUFF_SUBCOMANDO:
        return (
            True,
            "comando_no_permitido",
            f"'ruff {subcomando}' no esta permitido en agy (solo 'ruff check')",
        )
    for argumento in args[1:]:
        bajo = argumento.lower()
        if any(bajo == flag or bajo.startswith(flag + "=") for flag in _RUFF_FLAGS_ESCRITURA):
            return (
                True,
                "comando_no_permitido",
                f"'ruff check {argumento}' reescribe archivos: prohibido en agy headless",
            )
    return False, None, None


def _python_modulo_lectura(
    verbo: str, modulo: str, args: list[str]
) -> tuple[bool, str | None, str | None]:
    """Permite modulos Python de solo lectura y rechaza invocaciones sin `--check` o con escritura."""
    bajos = [a.lower() for a in args]
    for argumento, bajo in zip(args, bajos):
        if any(
            bajo == flag or bajo.startswith(flag + "=")
            for flag in _PYTHON_MODULO_FLAGS_ESCRITURA
        ):
            return (
                True,
                "comando_no_permitido",
                f"'{verbo} -m {modulo} {argumento}' usa flag de escritura: prohibido en agy",
            )
    if modulo in _MODULOS_PYTHON_SOLO_CHECK:
        if "--check" not in bajos:
            return (
                True,
                "comando_no_permitido",
                f"'{verbo} -m {modulo}' requiere '--check' en agy (solo lectura)",
            )
        return False, None, None
    if modulo in _MODULOS_PYTHON_LECTURA_SIN_CHECK:
        return False, None, None
    return (
        True,
        "comando_no_permitido",
        f"'{verbo} -m {modulo}' no esta permitido en agy (solo pytest, ruff check y modulos de lectura)",
    )


def _lista_blanca(comando: str) -> tuple[bool, str | None, str | None]:
    """Solo `pytest`, `ruff check`, modulos Python de lectura, `git` y cmdlets PS de lectura."""
    tokens = _tokenizar(comando)
    if not tokens:
        return True, "comando_no_permitido", "comando vacio"
    verbo = _nombre_base(tokens[0])
    resto = tokens[1:]
    if verbo == "pytest":
        return False, None, None
    if verbo == "ruff":
        return _ruff_check(resto)
    if verbo in _VERBOS_PYTHON or re.fullmatch(r"python3(?:\.\d+)?", verbo):
        resto = _sin_flags_version(resto)
        if len(resto) >= 2 and resto[0].lower() == "-m":
            modulo = resto[1].lower()
            if modulo == "pytest":
                return False, None, None
            if modulo == "ruff":
                return _ruff_check(resto[2:])
            return _python_modulo_lectura(verbo, modulo, resto[2:])
        return (
            True,
            "comando_no_permitido",
            f"'{verbo}' solo se permite con '-m pytest|ruff check|<modulo de lectura>'",
        )
    if verbo == "git":
        return _git_lectura(resto)
    if verbo in _PS_CMDLETS_LECTURA:
        return False, None, None
    return (
        True,
        "comando_no_permitido",
        (
            f"comando '{verbo}' no permitido en agy "
            "(solo pytest, ruff check, modulos de lectura, git y cmdlets PS de lectura)"
        ),
    )


def _menciona_secreto(comando: str) -> str | None:
    """Nombre de `.env*` mencionado como token del comando (`pytest -q .env`), o `None`."""
    for token in _tokenizar(comando):
        nombre = token.replace("\\", "/").rsplit("/", 1)[-1].lower()
        if nombre == ".env" or nombre.startswith(".env.") or ".env." in nombre or nombre.endswith(".env"):
            return nombre
    return None


def _comando_sensible(comando: str) -> tuple[str, str] | None:
    """Detecta secretos o rutas protegidas en el comando (paridad con `permisos_headless_agy`)."""
    for regla, motivo, patron in _PATRONES_COMANDO_SENSIBLE:
        if patron.search(comando):
            return regla, motivo
    secreto = _menciona_secreto(comando)
    if secreto:
        return "secretos", f"el comando menciona una ruta de secreto ({secreto})"
    return None


def _evaluar_run_command(args: dict, raiz: Path) -> tuple[bool, str | None, str | None]:
    """Lista blanca + reglas generales de la barrera (secretos, genealogia, git destructivo)."""
    comando = _valor(
        args, "commandline", "command_line", "command", "cmd", "shell_command", "script"
    )
    if not isinstance(comando, str) or not comando.strip():
        return True, "payload_invalido", "run_command sin comando"
    for metacaracter in _METACARACTERES_PROHIBIDOS:
        if metacaracter in comando:
            return (
                True,
                "comando_encadenado",
                f"el comando contiene '{metacaracter}' (encadenado, redireccion o subexpresion)",
            )
    sensible = _comando_sensible(comando)
    if sensible is not None:
        return True, sensible[0], sensible[1]
    bloquear, regla, motivo = _lista_blanca(comando)
    if bloquear:
        return bloquear, regla, motivo
    barrera, _f, _p = _barrera()
    payload = {"tool_call": {"name": "execute_command", "input": {"commands": [comando]}}}
    return barrera.evaluar(
        payload, raiz_repo=raiz, genealogia_root=barrera.leer_genealogia_root_env(raiz)
    )


def _es_subagente_nativo(nombre: str) -> bool:
    limpio = str(nombre or "").strip().lower()
    if limpio in _SUBAGENTES_NATIVOS_DENEGADOS:
        return True
    return any(limpio.endswith("_" + prohibida) for prohibida in _SUBAGENTES_NATIVOS_DENEGADOS)


def mcp_allowlist_efectiva(
    mcp_allowlist: Iterable[str] | None = None,
    entorno: Mapping[str, str] | None = None,
) -> frozenset[str]:
    """Allowlist efectiva de herramientas MCP (siempre excluye subagentes nativos y comodines)."""
    if mcp_allowlist is not None:
        crudos: Iterable[str] = mcp_allowlist
    else:
        valores = os.environ if entorno is None else entorno
        if ENV_MCP_ALLOWLIST in valores:
            texto = str(valores.get(ENV_MCP_ALLOWLIST) or "")
            crudos = (item.strip() for item in texto.split(","))
        else:
            crudos = MCP_HERRAMIENTAS_PERMITIDAS
    salida: set[str] = set()
    for item in crudos:
        limpio = str(item or "").strip().lower()
        if not limpio or any(caracter in limpio for caracter in "*?["):
            continue
        if _es_subagente_nativo(limpio):
            continue
        salida.add(limpio)
    return frozenset(salida)


def _evaluar_mcp(
    herramienta: str,
    args: dict,
    *,
    mcp_allowlist: Iterable[str] | None = None,
) -> tuple[bool, str | None, str | None]:
    """Permite herramientas MCP SOLO si figuran en la allowlist explicita (nunca subagentes)."""
    permitidas = mcp_allowlist_efectiva(mcp_allowlist)
    if herramienta == _CALL_MCP_TOOL:
        objetivo_raw = _valor(args, "tool_name", "toolname", "name", "tool")
        if not isinstance(objetivo_raw, str) or not objetivo_raw.strip():
            return (
                True,
                "herramienta_denegada",
                "'call_mcp_tool' sin nombre de herramienta MCP explicito",
            )
        objetivo = objetivo_raw.strip().lower()
        if _es_subagente_nativo(objetivo):
            return (
                True,
                "herramienta_denegada",
                f"'{objetivo}' es un subagente nativo y esta siempre denegado en agy",
            )
        candidatos = [objetivo]
        servidor_raw = _valor(args, "server_name", "servername", "server")
        if isinstance(servidor_raw, str) and servidor_raw.strip():
            srv = servidor_raw.strip().lower()
            candidatos.extend(
                (
                    f"mcp__{srv}__{objetivo}",
                    f"mcp_{srv}_{objetivo}",
                    f"{srv}.{objetivo}",
                    f"{srv}:{objetivo}",
                )
            )
        if any(cand in permitidas for cand in candidatos):
            return False, None, None
        return (
            True,
            "herramienta_denegada",
            f"herramienta MCP '{objetivo}' fuera de la allowlist permitida en agy",
        )

    if _es_subagente_nativo(herramienta):
        return (
            True,
            "herramienta_denegada",
            f"'{herramienta}' refiere a un subagente nativo y esta siempre denegado en agy",
        )
    if herramienta in permitidas:
        return False, None, None
    return (
        True,
        "herramienta_denegada",
        f"herramienta MCP '{herramienta}' fuera de la allowlist permitida en agy",
    )


def _evaluar_manage_task(args: dict) -> tuple[bool, str | None, str | None]:
    accion = _valor(args, "action", "operation", "type", "command")
    if str(accion or "").strip().lower() in _MANAGE_TASK_LECTURA:
        return False, None, None
    return (
        True,
        "herramienta_denegada",
        "manage_task puede enviar entrada a un proceso (send_input) y saltarse la barrera F2",
    )


def evaluar_llamada(
    nombre: str,
    args: dict,
    raiz: Path,
    cwd: str | None = None,
    *,
    mcp_allowlist: Iterable[str] | None = None,
) -> tuple[bool, str | None, str | None]:
    """Evalua una llamada de agy y devuelve `(bloquear, regla, motivo)`."""
    herramienta = (nombre or "").strip().lower()
    if not herramienta:
        return True, "payload_invalido", "la llamada no declara herramienta"
    # Subagentes nativos: SIEMPRE denegados, sin excepcion (ni allowlist MCP ni rol).
    if herramienta in _SUBAGENTES_NATIVOS_DENEGADOS:
        return (
            True,
            "herramienta_denegada",
            f"'{herramienta}' puede saltarse la barrera F2 en agy",
        )
    es_mcp = herramienta == _CALL_MCP_TOOL or herramienta.startswith(_PREFIJOS_HERRAMIENTA_MCP)
    # Capa del PLANIFICADOR (ADR-002 punto 7): un despacho de solo lectura no escribe, no ejecuta
    # comandos y no invoca herramientas MCP.
    if modo_planificador_activo() and (
        herramienta in _HERRAMIENTAS_ESCRITURA
        or herramienta in _HERRAMIENTAS_COMANDO
        or es_mcp
    ):
        return (
            True,
            "modo_planificador",
            f"el despacho es PLANIFICADOR (solo lectura): '{herramienta}' esta denegada",
        )
    if herramienta in _HERRAMIENTAS_ESCRITURA:
        return _evaluar_escritura(herramienta, args, raiz, cwd)
    if herramienta in _HERRAMIENTAS_COMANDO:
        return _evaluar_run_command(args, raiz)
    if es_mcp:
        return _evaluar_mcp(herramienta, args, mcp_allowlist=mcp_allowlist)
    if herramienta == _MANAGE_TASK:
        return _evaluar_manage_task(args)
    if herramienta in _HERRAMIENTAS_LECTURA:
        return _evaluar_lectura(args, raiz, cwd)
    # Herramienta NO clasificada: DENEGADA. Antes se permitia ("no se inventan reglas"), pero una
    # herramienta nueva de agy no debe auto-habilitarse en un despacho headless sin supervision.
    return (
        True,
        "herramienta_no_reconocida",
        (
            f"'{herramienta}' no esta en la lista de herramientas reconocidas para agy "
            "(solo lectura, escritura, run_command, MCP en allowlist y manage_task de consulta)"
        ),
    )




def main() -> int:
    nombre = ""
    resumen = ""
    try:
        payload = json.loads(_leer_stdin())
        if not isinstance(payload, dict):
            raise TypeError("payload no es un objeto JSON")
        nombre, args = extraer_llamada(payload)
        resumen = _resumen(nombre, args)
        cwd = payload.get("cwd") if isinstance(payload.get("cwd"), str) else None
        bloquear, regla, motivo = evaluar_llamada(nombre, args, _RAIZ_REPO, cwd)
    except Exception as exc:  # noqa: BLE001 - fail-closed obligatorio
        _registrar_evento(
            regla="error_interno", herramienta=nombre, resumen=resumen or type(exc).__name__
        )
        _responder(
            "deny",
            f"Barrera F2 agy (error_interno): {type(exc).__name__}. "
            "Pide autorizacion a Nexo/Jeremy.",
        )
        return 0

    if bloquear:
        regla_str = regla or "regla"
        motivo_str = motivo or "llamada bloqueada"
        _registrar_evento(regla=regla_str, herramienta=nombre, resumen=resumen)
        _responder(
            "deny",
            f"Barrera F2 agy ({regla_str}): {motivo_str}. Pide autorizacion a Nexo/Jeremy.",
        )
    else:
        _responder("allow")
    return 0


if __name__ == "__main__":
    sys.exit(main())
