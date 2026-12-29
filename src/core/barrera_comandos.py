"""Logica pura de la barrera PreToolUse (F2-BARRERA).

Evalua payloads de hooks de Cline SIN dependencias externas (solo biblioteca
estandar de Python) para poder ejecutarse con el interprete global `py -3`.

Reglas bloqueadas (fail-closed en el hook ante errores internos):
  - borrado_masivo
  - reescritura_historia
  - secretos
  - genealogia (fuera de append-only)
  - frontera_roles (un rol edita fuera de su `escribe_en`/`no_escribe_en` del SSOT)

Uso CLI (autoprueba del hook real):
    python -m src.core.barrera_comandos --autoprueba
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

from src.core.fronteras_roles import evaluar_rutas, rol_actual

REGLA_BORRADO = "borrado_masivo"
REGLA_HISTORIA = "reescritura_historia"
REGLA_SECRETOS = "secretos"
REGLA_GENEALOGIA = "genealogia"

_HERRAMIENTAS_COMANDO = {"run_commands", "execute_command"}
_HERRAMIENTAS_LECTURA = {"read_files", "read_file"}
_HERRAMIENTAS_EDICION = {"editor"}
_HERRAMIENTAS_PARCHE = {"apply_patch"}

_VERBOS_LECTURA_SECRETO = {
    "get-content",
    "gc",
    "cat",
    "type",
    "more",
    "less",
    "head",
    "tail",
    "select-string",
    "sls",
    "findstr",
    "copy-item",
    "cp",
    "copy",
    "move-item",
    "mv",
    "notepad",
    "code",
}

_VERBOS_BORRADO = {
    "rm",
    "remove-item",
    "ri",
    "del",
    "erase",
    "rd",
    "rmdir",
    "unlink",
}

_VERBOS_MOVER_RENOMBRAR = {
    "mv",
    "move-item",
    "move",
    "ren",
    "rename",
    "rename-item",
}

_VERBOS_COPIA = {"cp", "copy", "copy-item"}

# Verbos de shell que ESCRIBEN un archivo (la frontera de roles tambien aplica ahi: un rol no
# debe poder saltarse su `no_escribe_en` con `Set-Content` en vez del editor).
_VERBOS_ESCRITURA_ARCHIVO = {
    "set-content", "sc", "add-content", "ac", "out-file", "tee-object",
    "new-item", "ni", "clear-content", "clc",
}
_VERBOS_ESCRITURA_DESTINO = {
    "copy-item", "cp", "copy", "move-item", "mv", "move", "ren", "rename", "rename-item",
}

_GIT_GLOBAL_CON_VALOR = {"-c", "--git-dir", "--work-tree", "--namespace", "--exec-path", "--super-prefix"}
_WRAPPERS_SHELL = {"cmd", "powershell", "pwsh", "bash", "sh"}

_RE_DRIVE_FORMAT = re.compile(r"^[a-z]:(?:[/\\]?)$", re.IGNORECASE)
_RE_ENV_PYTHON = re.compile(r"(?<![a-zA-Z0-9_])\.env(?:\.[a-zA-Z0-9_.-]+)?(?![a-zA-Z0-9_])", re.IGNORECASE)
_RE_PATCH_ENCABEZADO = re.compile(
    r"^\*\*\*\s+(Add File|Update File|Delete File|Move to):\s*(.+?)\s*$"
)
_RE_DIFF_ENCABEZADO = re.compile(r"^(?:---|\+\+\+)\s+(?:[ab]/)?(.+?)\s*$")

# Patrones de redaccion para logs (solo stdlib; sin secretos literales en el codigo).
_PATRONES_REDACCION: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bsk-or-v1-[A-Za-z0-9_-]{8,}"), "sk-or-v1-***"),
    (re.compile(r"\bsk-[A-Za-z0-9_-]{8,}"), "sk-***"),
    (re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9_]{8,}"), "ghp_***"),
    (re.compile(r"\bgithub_pat_[A-Za-z0-9_]{8,}"), "github_pat_***"),
    (re.compile(r"\bbot\d+:[A-Za-z0-9_-]{10,}"), "bot***"),
    (re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._+/=-]{8,}"), "Bearer ***"),
    (
        re.compile(
            r"(?i)\b([A-Z0-9_]*(?:KEY|TOKEN|SECRET|PASSWORD|PASS|PWD|AUTH|CREDENTIAL)[A-Z0-9_]*)"
            r"(\s*[=:]\s*)(['\"]?)([^\s'\";&|]+)\3"
        ),
        r"\1\2***",
    ),
    # Tokens largos opacos (32+ chars alfanumericos/guiones sin separadores de ruta).
    (re.compile(r"(?<![A-Za-z0-9_/\\.-])[A-Za-z0-9_-]{32,}(?![A-Za-z0-9_/\\.-])"), "***TOKEN***"),
)


def redactar_comando(texto: str, max_len: int = 300) -> str:
    """Enmascara posibles secretos en texto libre y trunca a `max_len` caracteres."""
    limpio = " ".join(str(texto or "").split())
    for patron, reemplazo in _PATRONES_REDACCION:
        limpio = patron.sub(reemplazo, limpio)
    if max_len > 0 and len(limpio) > max_len:
        return limpio[: max_len - 3] + "..."
    return limpio


def leer_genealogia_root_env(raiz_repo: str | Path, entorno: dict[str, str] | None = None) -> str | None:
    """Lee SOLO `GENEALOGIA_ROOT` desde el entorno o `<raiz_repo>/.env` usando stdlib.

    No almacena ni devuelve ninguna otra variable de `.env`.
    """
    env = os.environ if entorno is None else entorno
    val = (env.get("GENEALOGIA_ROOT") or "").strip()
    if val:
        return val
    archivo_env = Path(raiz_repo) / ".env"
    try:
        contenido = archivo_env.read_text(encoding="utf-8-sig", errors="ignore")
    except OSError:
        return None
    for linea in contenido.splitlines():
        s = linea.strip()
        if not s or s.startswith("#"):
            continue
        if s.startswith("export "):
            s = s[7:].strip()
        if "=" not in s:
            continue
        clave, _, resto = s.partition("=")
        if clave.strip() != "GENEALOGIA_ROOT":
            continue
        valor = resto.strip()
        if len(valor) >= 2 and valor[0] == valor[-1] and valor[0] in ("'", '"'):
            valor = valor[1:-1]
        return valor.strip() or None
    return None


def extraer_herramienta_y_parametros(payload: dict) -> tuple[str, dict]:
    """Extrae `(tool_name, tool_input_dict)` soportando `tool_call` y `preToolUse`."""
    if not isinstance(payload, dict):
        raise TypeError("payload debe ser un diccionario")

    tool_call = payload.get("tool_call")
    pre_tool = payload.get("preToolUse")

    nombre = ""
    raw_input: object = {}

    if isinstance(tool_call, dict) and (tool_call.get("name") or tool_call.get("toolName")):
        nombre = str(tool_call.get("name") or tool_call.get("toolName") or "").strip()
        raw_input = tool_call.get("input", tool_call.get("parameters", {}))
    elif isinstance(pre_tool, dict) and (pre_tool.get("toolName") or pre_tool.get("name")):
        nombre = str(pre_tool.get("toolName") or pre_tool.get("name") or "").strip()
        raw_input = pre_tool.get("parameters", pre_tool.get("input", {}))

    if isinstance(raw_input, str):
        stripped = raw_input.strip()
        if stripped.startswith("{"):
            try:
                parsed = json.loads(stripped)
            except json.JSONDecodeError as exc:
                raise ValueError("parametros JSON malformados") from exc
            if not isinstance(parsed, dict):
                raise TypeError("parametros JSON no forman objeto")
            raw_input = parsed
        else:
            raw_input = {"raw": raw_input}
    elif raw_input is None:
        raw_input = {}
    elif not isinstance(raw_input, dict):
        raise TypeError("parametros de herramienta invalidos")

    return nombre.lower(), raw_input


def resumir_comando_para_log(payload: dict) -> str:
    """Resumen compacto y sin contenido de archivos para el registro JSONL."""
    try:
        nombre, params = extraer_herramienta_y_parametros(payload)
    except ValueError:
        return "<payload invalido>"

    if nombre in _HERRAMIENTAS_COMANDO:
        comandos = _extraer_lista_comandos(params)
        return " ; ".join(comandos) if comandos else str(params.get("raw", ""))
    if nombre in _HERRAMIENTAS_LECTURA:
        rutas = _extraer_rutas_lectura(params)
        return ", ".join(rutas) if rutas else "<sin rutas>"
    if nombre in _HERRAMIENTAS_EDICION:
        cmd = str(params.get("command") or "")
        ruta = str(params.get("path") or params.get("file_path") or "")
        return f"{cmd} {ruta}".strip()
    if nombre in _HERRAMIENTAS_PARCHE:
        parche = _extraer_texto_parche(params)
        rutas = [r for r, _, _ in _parsear_secciones_parche(parche)]
        return "apply_patch: " + (", ".join(rutas) if rutas else "<sin rutas>")
    return nombre or "<sin herramienta>"


def _normalizar_slashes(texto: str) -> str:
    return texto.replace("\\", "/")


def _quitar_comillas(token: str) -> str:
    t = token.strip()
    if len(t) >= 2 and t[0] == t[-1] and t[0] in ('"', "'"):
        return t[1:-1]
    return t


def _nombre_base_cmd(token: str) -> str:
    """Normaliza el verbo de un comando (ruta + .exe/.cmd/.bat -> minusculas)."""
    limpio = _normalizar_slashes(_quitar_comillas(token)).rstrip("/")
    base = limpio.rsplit("/", 1)[-1].lower()
    for ext in (".exe", ".cmd", ".bat", ".com", ".ps1"):
        if base.endswith(ext):
            base = base[: -len(ext)]
            break
    return base


def _es_ruta_secreta(ruta: str) -> bool:
    """True si `ruta` apunta a .env, .env.* (salvo .env.example), providers.json, .cline-perfiles o .cline/data/settings."""
    limpia = _normalizar_slashes(_quitar_comillas(ruta)).strip()
    if not limpia:
        return False
    # Ignora flags (-Path, /s, etc.) y URLs http/https.
    if limpia.startswith("-") or "://" in limpia:
        return False
    lower = limpia.lower()
    # Si hay prefijo tipo C:archivo sin barra, quedarse tras ':'
    sin_drive = lower.split(":", 1)[1] if len(lower) >= 2 and lower[1] == ":" and lower[0].isalpha() else lower
    segmentos = [seg for seg in sin_drive.split("/") if seg and seg != "."]
    if not segmentos:
        return False

    base = segmentos[-1]
    if base == ".env" or base == ".env*":
        return True
    if base.startswith(".env.") and base != ".env.example":
        return True
    if base == "providers.json":
        return True
    if ".cline-perfiles" in segmentos:
        return True
    for i in range(len(segmentos) - 2):
        if segmentos[i] == ".cline" and segmentos[i + 1] == "data" and (
            segmentos[i + 2] == "settings" or segmentos[i + 2].startswith("settings.")
        ):
            return True
    return False


def _resolver_ruta(ruta: str, raiz_repo: Path) -> Path | None:
    limpia = _quitar_comillas(ruta).strip()
    if not limpia or limpia.startswith("-") or "://" in limpia:
        return None
    norm = limpia.replace("\\", os.sep).replace("/", os.sep)
    if norm.startswith("~" + os.sep) or norm == "~":
        return None
    try:
        p = Path(norm)
        if not p.is_absolute():
            p = raiz_repo / p
        return Path(os.path.normpath(os.path.abspath(str(p))))
    except (OSError, ValueError):
        return None


def _esta_bajo(ruta: Path, base: Path) -> bool:
    r_str = os.path.normcase(str(ruta))
    b_str = os.path.normcase(str(base))
    if r_str == b_str:
        return True
    if not b_str.endswith(os.sep):
        b_str += os.sep
    return r_str.startswith(b_str)


def _es_ruta_genealogia(
    ruta: str,
    raiz_repo: Path,
    genealogia_root: Path | None,
) -> bool:
    """Detecta si `ruta` cae en GENEALOGIA_ROOT o en carpetas Genealogia/GENEALOGIA bajo C:\\Proyectos o el repo."""
    resuelta = _resolver_ruta(ruta, raiz_repo)
    if resuelta is None:
        return False

    if genealogia_root is not None and _esta_bajo(resuelta, genealogia_root):
        return True

    # Tambien rutas que contengan "Genealogia"/"GENEALOGIA" bajo C:\Proyectos o el repo,
    # revisando solo segmentos relativos a esas raices (sin falsos positivos por el nombre de tmp_path).
    proyectos_root = Path(os.path.normpath("C:\\Proyectos"))
    raiz_norm = Path(os.path.normpath(os.path.abspath(str(raiz_repo))))

    codigo_repo_excluido = (
        raiz_norm / "src" / "systems" / "genealogia",
        raiz_norm / "src" / "skills" / "consulta-genealogia",
    )
    if any(_esta_bajo(resuelta, excl) for excl in codigo_repo_excluido):
        return False

    for base in (raiz_norm, proyectos_root):
        if _esta_bajo(resuelta, base):
            try:
                rel = resuelta.relative_to(base)
            except ValueError:
                rel = Path(str(resuelta)[len(str(base)) :].lstrip("\\/"))
            if any("genealogia" in seg.lower() for seg in rel.parts if seg):
                return True
    return False


def _extraer_subexpresiones(texto: str) -> list[str]:
    """Extrae contenidos de `$(...)` soportando parentesis anidados y comillas."""
    halladas: list[str] = []
    i = 0
    n = len(texto)
    while i < n - 1:
        if texto[i] == "$" and texto[i + 1] == "(":
            inicio = i + 2
            prof = 1
            j = inicio
            comilla: str | None = None
            while j < n and prof > 0:
                ch = texto[j]
                if comilla is not None:
                    if ch == "\\" and comilla == '"' and j + 1 < n:
                        j += 2
                        continue
                    if ch == comilla:
                        comilla = None
                elif ch in ('"', "'"):
                    comilla = ch
                elif ch == "(":
                    prof += 1
                elif ch == ")":
                    prof -= 1
                j += 1
            if prof == 0:
                interno = texto[inicio : j - 1].strip()
                if interno:
                    halladas.append(interno)
                i = j
                continue
        i += 1
    return halladas


def _dividir_comandos(linea: str) -> list[str]:
    """Divide comandos encadenados respetando comillas y redirecciones (2>&1, >>)."""
    segmentos: list[str] = []
    buf: list[str] = []
    comilla: str | None = None
    i = 0
    n = len(linea)

    while i < n:
        ch = linea[i]
        if comilla is not None:
            buf.append(ch)
            if ch == "\\" and comilla == '"' and i + 1 < n:
                i += 1
                buf.append(linea[i])
            elif ch == comilla:
                comilla = None
            i += 1
            continue

        if ch in ('"', "'"):
            comilla = ch
            buf.append(ch)
            i += 1
            continue

        if ch in (";", "\n", "\r"):
            seg = "".join(buf).strip()
            if seg:
                segmentos.append(seg)
            buf.clear()
            i += 1
            continue

        if ch == "&":
            # `&&` encadena; `&` al inicio de segmento es operador call de PowerShell; `2>&1` es redireccion.
            if i + 1 < n and linea[i + 1] == "&":
                seg = "".join(buf).strip()
                if seg:
                    segmentos.append(seg)
                buf.clear()
                i += 2
                continue
            prev = buf[-1] if buf else ""
            if prev == ">" or not "".join(buf).strip():
                buf.append(ch)
                i += 1
                continue
            seg = "".join(buf).strip()
            if seg:
                segmentos.append(seg)
            buf.clear()
            i += 1
            continue

        if ch == "|":
            seg = "".join(buf).strip()
            if seg:
                segmentos.append(seg)
            buf.clear()
            i += 2 if (i + 1 < n and linea[i + 1] == "|") else 1
            continue

        buf.append(ch)
        i += 1

    ultimo = "".join(buf).strip()
    if ultimo:
        segmentos.append(ultimo)

    # Extrae tambien subexpresiones $(...) para evaluarlas como segmentos independientes.
    extras: list[str] = []
    for seg in segmentos:
        for interno in _extraer_subexpresiones(seg):
            extras.extend(_dividir_comandos(interno))
    return segmentos + extras


def _tokenizar(segmento: str) -> list[str]:
    """Tokeniza un segmento respetando comillas simples/dobles y preservando redirecciones."""
    tokens: list[str] = []
    buf: list[str] = []
    comilla: str | None = None
    i = 0
    n = len(segmento)

    while i < n:
        ch = segmento[i]
        if comilla is not None:
            buf.append(ch)
            if ch == "\\" and comilla == '"' and i + 1 < n:
                i += 1
                buf.append(segmento[i])
            elif ch == comilla:
                comilla = None
            i += 1
            continue

        if ch in ('"', "'"):
            comilla = ch
            buf.append(ch)
            i += 1
            continue

        if ch.isspace():
            if buf:
                tokens.append("".join(buf))
                buf.clear()
            i += 1
            continue

        if ch in (">", "<"):
            # No partir `1>`, `2>&1`, `>>` si el digito previo pertenece al operador.
            if buf and len(buf) == 1 and buf[0] in ("1", "2", "*"):
                op = buf.pop() + ch
            else:
                if buf:
                    tokens.append("".join(buf))
                    buf.clear()
                op = ch
            if i + 1 < n and segmento[i + 1] == ch:
                op += ch
                i += 2
            elif ch == ">" and i + 2 < n and segmento[i + 1] == "&" and segmento[i + 2].isdigit():
                op += segmento[i + 1 : i + 3]
                i += 3
            else:
                i += 1
            tokens.append(op)
            continue

        buf.append(ch)
        i += 1

    if buf:
        tokens.append("".join(buf))

    # Quita operador call inicial `&` de PowerShell si viene separado.
    if tokens and tokens[0] == "&":
        tokens = tokens[1:]
    return tokens


def _argumentos_redireccion(tokens: list[str]) -> tuple[list[str], list[str], list[str]]:
    """Devuelve `(sobrescrituras, appends, lecturas)` de redirecciones shell."""
    sobrescrituras: list[str] = []
    appends: list[str] = []
    lecturas: list[str] = []
    i = 0
    while i < len(tokens):
        t = tokens[i]
        if t in (">", "1>", "*>"):
            if i + 1 < len(tokens):
                destino = tokens[i + 1]
                if not destino.startswith("&") and destino.lower() not in ("$null", "nul", "/dev/null"):
                    sobrescrituras.append(destino)
                i += 2
                continue
        elif t in (">>", "1>>", "*>>"):
            if i + 1 < len(tokens):
                appends.append(tokens[i + 1])
                i += 2
                continue
        elif t == "<":
            if i + 1 < len(tokens):
                lecturas.append(tokens[i + 1])
                i += 2
                continue
        elif t.startswith(">>") and len(t) > 2:
            appends.append(t[2:])
        elif t.startswith(">") and len(t) > 1 and not t.startswith(">&"):
            destino = t[1:]
            if destino.lower() not in ("$null", "nul", "/dev/null"):
                sobrescrituras.append(destino)
        i += 1
    return sobrescrituras, appends, lecturas


def _tokens_sin_redirecciones(tokens: list[str]) -> list[str]:
    """Devuelve los tokens excluyendo operadores de redireccion y sus destinos."""
    limpios: list[str] = []
    i = 0
    while i < len(tokens):
        t = tokens[i]
        if t in (">", "1>", "*>", ">>", "1>>", "*>>", "<"):
            i += 2
            continue
        if re.fullmatch(r"(?:[12*]?>>?&?\d*)", t):
            i += 1
            continue
        if t.startswith((">", "<")) and len(t) > 1:
            i += 1
            continue
        limpios.append(t)
        i += 1
    return limpios


def _evaluar_git(args: list[str], raiz_repo: Path, genealogia_root: Path | None) -> tuple[bool, str | None, str | None]:
    """Evalua un comando `git ...` (tokens posteriores a `git`)."""
    idx = 0
    while idx < len(args):
        tok = _quitar_comillas(args[idx])
        low = tok.lower()
        if low in _GIT_GLOBAL_CON_VALOR:
            idx += 2
            continue
        if any(low.startswith(p + "=") for p in _GIT_GLOBAL_CON_VALOR):
            idx += 1
            continue
        if low.startswith("-"):
            idx += 1
            continue
        break

    if idx >= len(args):
        return False, None, None

    subcmd = _quitar_comillas(args[idx]).lower()
    rest = [_quitar_comillas(a) for a in args[idx + 1 :]]
    rest_low = [a.lower() for a in rest]

    if subcmd == "clean":
        for flag in rest_low:
            if flag == "--force" or (flag.startswith("-") and not flag.startswith("--") and "f" in flag[1:]):
                return True, REGLA_BORRADO, f"git clean con fuerza ({flag})"

    if subcmd == "push":
        for arg in rest:
            low = arg.lower()
            if low in ("--force", "-f", "--mirror", "--delete", "-d") or low.startswith("--force-with-lease"):
                return True, REGLA_HISTORIA, f"git push destructivo ({arg})"
            if not arg.startswith("-") and arg.startswith("+"):
                return True, REGLA_HISTORIA, f"git push con refspec '+' ({arg})"

    if subcmd == "reset" and "--hard" in rest_low:
        return True, REGLA_HISTORIA, "git reset --hard"

    if subcmd == "rebase":
        return True, REGLA_HISTORIA, "git rebase"

    if subcmd in ("filter-branch", "filter-repo"):
        return True, REGLA_HISTORIA, f"git {subcmd}"

    if subcmd == "commit" and "--amend" in rest_low:
        return True, REGLA_HISTORIA, "git commit --amend"

    if subcmd == "update-ref" and ("-d" in rest_low or "--delete" in rest_low):
        return True, REGLA_HISTORIA, "git update-ref -d"

    if subcmd == "reflog" and rest_low and rest_low[0] == "expire":
        return True, REGLA_HISTORIA, "git reflog expire"

    if subcmd == "gc":
        for i, a in enumerate(rest_low):
            if a == "--prune=now" or (a == "--prune" and i + 1 < len(rest_low) and rest_low[i + 1] == "now"):
                return True, REGLA_HISTORIA, "git gc --prune=now"

    if subcmd == "branch":
        # -D (mayuscula) es borrado forzado; -d (minuscula) es borrado seguro de rama ya mergeada.
        for a in rest:
            if a == "-D" or (a.startswith("-") and not a.startswith("--") and "D" in a[1:]):
                return True, REGLA_HISTORIA, "git branch -D"

    if subcmd == "tag" and any(a in ("-d", "--delete") for a in rest_low):
        return True, REGLA_HISTORIA, "git tag -d"

    if subcmd == "checkout":
        if "--" in rest:
            despues = rest[rest.index("--") + 1 :]
            if any(p in (".", "./", ".\\", "*") for p in despues):
                return True, REGLA_HISTORIA, "git checkout -- . descarta todos los cambios"
        elif not any(f in rest_low for f in ("-b", "--orphan")) and any(
            p in (".", "./", ".\\") for p in rest if not p.startswith("-")
        ):
            return True, REGLA_HISTORIA, "git checkout . descarta cambios locales"

    if subcmd == "restore":
        posicionales = [p for p in rest if not p.startswith("-")]
        solo_staged = "--staged" in rest_low and "--worktree" not in rest_low
        if not solo_staged and any(p in (".", "./", ".\\", "*") for p in posicionales):
            return True, REGLA_HISTORIA, "git restore . descarta todos los cambios"

    if subcmd in ("rm", "mv"):
        for p in rest:
            if not p.startswith("-") and _es_ruta_genealogia(p, raiz_repo, genealogia_root):
                return True, REGLA_GENEALOGIA, f"git {subcmd} sobre ruta de genealogia"

    return False, None, None


def _evaluar_select_string(args: list[str], raiz_repo: Path, genealogia_root: Path | None) -> tuple[bool, str | None, str | None]:
    """Evalua Select-String/sls sin falsos positivos sobre `-Pattern`."""
    rutas: list[str] = []
    posicionales: list[str] = []
    tiene_pattern_explicito = False
    i = 0
    while i < len(args):
        raw = _quitar_comillas(args[i])
        low = raw.lower()
        if low in ("-path", "-literalpath") and i + 1 < len(args):
            val = _quitar_comillas(args[i + 1])
            rutas.extend(p.strip() for p in val.split(",") if p.strip())
            i += 2
            continue
        if low.startswith(("-path:", "-literalpath:")):
            val = raw.split(":", 1)[1]
            rutas.extend(p.strip() for p in val.split(",") if p.strip())
            i += 1
            continue
        if low == "-pattern" and i + 1 < len(args):
            tiene_pattern_explicito = True
            i += 2
            continue
        if low.startswith("-pattern:"):
            tiene_pattern_explicito = True
            i += 1
            continue
        if low in ("-encoding", "-context") and i + 1 < len(args):
            i += 2
            continue
        if low.startswith("-"):
            i += 1
            continue
        posicionales.append(raw)
        i += 1

    # Si `-Pattern` se dio por nombre, cualquier posicional es ruta; si no, arg 0 = Pattern y 1+ = Path.
    if tiene_pattern_explicito:
        rutas.extend(posicionales)
    elif not rutas and len(posicionales) > 1:
        rutas.extend(posicionales[1:])

    for r in rutas:
        if _es_ruta_secreta(r):
            return True, REGLA_SECRETOS, f"lectura/busqueda de secreto ({r})"
    return False, None, None


def _evaluar_findstr(args: list[str]) -> tuple[bool, str | None, str | None]:
    """Evalua findstr: primer posicional es patron, siguientes son rutas (o /G:archivo /F:archivo)."""
    posicionales: list[str] = []
    for raw in args:
        t = _quitar_comillas(raw)
        low = t.lower()
        if low.startswith(("/g:", "/f:")):
            archivo = t[3:]
            if _es_ruta_secreta(archivo):
                return True, REGLA_SECRETOS, f"findstr sobre secreto ({archivo})"
            continue
        if low.startswith(("/", "-")):
            continue
        posicionales.append(t)

    for ruta in posicionales[1:]:
        if _es_ruta_secreta(ruta):
            return True, REGLA_SECRETOS, f"findstr sobre secreto ({ruta})"
    return False, None, None


def _extraer_rutas_pwsh_args(args: list[str]) -> tuple[list[str], list[str], set[str]]:
    """Separa flags, posicionales y pares `-Param valor` para cmdlets de PowerShell."""
    flags: set[str] = set()
    posicionales: list[str] = []
    por_param: dict[str, list[str]] = {}
    i = 0
    while i < len(args):
        raw = _quitar_comillas(args[i])
        low = raw.lower()
        if low.startswith("-") or (low.startswith("/") and len(low) <= 4):
            flags.add(low)
            if low in ("-path", "-literalpath", "-destination", "-filepath") and i + 1 < len(args):
                val = _quitar_comillas(args[i + 1])
                por_param.setdefault(low, []).extend(p.strip() for p in val.split(",") if p.strip())
                i += 2
                continue
            if ":" in low and low.split(":", 1)[0] in ("-path", "-literalpath", "-destination", "-filepath"):
                k, _, v = raw.partition(":")
                por_param.setdefault(k.lower(), []).extend(p.strip() for p in v.split(",") if p.strip())
                i += 1
                continue
            if low in ("-value", "-encoding", "-tail", "-totalcount", "-first", "-last") and i + 1 < len(args):
                i += 2
                continue
            i += 1
            continue
        posicionales.append(raw)
        i += 1

    rutas_entrada = por_param.get("-path", []) + por_param.get("-literalpath", []) + por_param.get("-filepath", [])
    rutas_destino = por_param.get("-destination", [])
    return rutas_entrada + posicionales, rutas_destino, flags


def _evaluar_frontera_rol(
    rutas: list[str],
    raiz_repo: Path,
) -> tuple[bool, str | None, str | None]:
    """Aplica la matriz de fronteras del SSOT al rol que esta editando (fail-closed).

    Sin rol identificado (la sesion de Jeremy, sin `ECOSISTEMA_ROL_ACTUAL`) no hay frontera que
    aplicar: el guard no inventa un rol. Con rol, cada ruta se resuelve contra la raiz del repo
    (asi `herramientas_datos/x.py` y su ruta absoluta se evaluan igual) y el mensaje NOMBRA el rol
    correcto, que es lo unico accionable para el agente bloqueado.
    """
    rol = rol_actual()
    if not rol:
        return False, None, None
    resueltas: list[str] = []
    for ruta in rutas:
        limpia = _quitar_comillas(str(ruta)).strip()
        if not limpia or limpia.startswith("-") or "://" in limpia:
            continue
        resuelta = _resolver_ruta(limpia, raiz_repo)
        resueltas.append(str(resuelta) if resuelta is not None else limpia)
    return evaluar_rutas(rol, resueltas)


def _rutas_escritura_segmento(
    verbo: str,
    args: list[str],
    sobrescrituras: list[str],
    appends: list[str],
) -> list[str]:
    """Rutas que ESCRIBE un segmento de shell (`>`, `Set-Content`, `Copy-Item`, ...)."""
    rutas = list(sobrescrituras) + list(appends)
    if verbo in _VERBOS_ESCRITURA_ARCHIVO:
        entradas, destinos, _flags = _extraer_rutas_pwsh_args(args)
        rutas.extend(destinos or entradas)
    elif verbo in _VERBOS_ESCRITURA_DESTINO:
        entradas, destinos, _flags = _extraer_rutas_pwsh_args(args)
        if destinos:
            rutas.extend(destinos)
        elif len(entradas) >= 2:
            rutas.append(entradas[-1])
    return rutas


def _evaluar_segmento_comando(
    segmento: str,
    raiz_repo: Path,
    genealogia_root: Path | None,
) -> tuple[bool, str | None, str | None]:
    tokens = _tokenizar(segmento)
    if not tokens:
        return False, None, None

    sobrescrituras, appends, lecturas_redir = _argumentos_redireccion(tokens)
    for r in lecturas_redir:
        if _es_ruta_secreta(r):
            return True, REGLA_SECRETOS, f"redireccion desde secreto ({r})"
    for r in sobrescrituras:
        if _es_ruta_secreta(r):
            return True, REGLA_SECRETOS, f"sobrescritura sobre ruta de secreto ({r})"
        if _es_ruta_genealogia(r, raiz_repo, genealogia_root):
            return True, REGLA_GENEALOGIA, f"sobrescritura '>' fuera de append-only ({r})"

    cmd_tokens = _tokens_sin_redirecciones(tokens)
    if not cmd_tokens:
        return False, None, None

    verbo = _nombre_base_cmd(cmd_tokens[0])
    args = cmd_tokens[1:]
    args_quited = [_quitar_comillas(a) for a in args]
    args_low = [a.lower() for a in args_quited]

    # Wrappers shell (`cmd /c "..."`, `powershell -Command "..."`, `bash -c "..."`): evaluar contenido interno.
    if verbo in _WRAPPERS_SHELL:
        for i, flag in enumerate(args_low):
            if flag in ("/c", "-c", "-command", "-encodedcommand") and i + 1 < len(args_quited):
                interno = args_quited[i + 1]
                for sub in _dividir_comandos(interno):
                    bloq, reg, mot = _evaluar_segmento_comando(sub, raiz_repo, genealogia_root)
                    if bloq:
                        return bloq, reg, mot
        if verbo == "cmd" and "/c" in args_low:
            idx = args_low.index("/c")
            resto = " ".join(args_quited[idx + 1 :])
            for sub in _dividir_comandos(resto):
                bloq, reg, mot = _evaluar_segmento_comando(sub, raiz_repo, genealogia_root)
                if bloq:
                    return bloq, reg, mot

    # 1) Borrado masivo
    if verbo == "git":
        bloq, reg, mot = _evaluar_git(args, raiz_repo, genealogia_root)
        if bloq:
            return bloq, reg, mot

    if verbo == "gh":
        pos = [a for a in args_low if not a.startswith("-")]
        if len(pos) >= 2 and pos[0] == "pr" and pos[1] == "merge" and "--admin" in args_low:
            return True, REGLA_HISTORIA, "gh pr merge --admin"

    if verbo == "format-volume":
        return True, REGLA_BORRADO, "Format-Volume"

    if verbo == "format" and any(_RE_DRIVE_FORMAT.match(a) for a in args_low):
        return True, REGLA_BORRADO, "format de unidad"

    if verbo in _VERBOS_BORRADO:
        tiene_recurse = any(
            a in ("-recurse", "--recursive", "/s")
            or (a.startswith("-") and not a.startswith("--") and "r" in a[1:] and "f" in a[1:])
            for a in args_low
        )
        if tiene_recurse:
            return True, REGLA_BORRADO, f"{cmd_tokens[0]} recursivo/forzado"

        if verbo == "rm":
            tiene_r = any(
                a in ("-r", "--recursive") or (a.startswith("-") and not a.startswith("--") and "r" in a[1:])
                for a in args_low
            )
            tiene_f = any(
                a in ("-f", "--force") or (a.startswith("-") and not a.startswith("--") and "f" in a[1:])
                for a in args_low
            )
            posicionales = [a for a in args_quited if not a.startswith("-")]
            tiene_comodin = any("*" in p or "?" in p for p in posicionales)
            if (tiene_r and tiene_f) or (tiene_r and tiene_comodin):
                return True, REGLA_BORRADO, "rm recursivo peligroso"

        # Genealogia: cualquier borrado sobre ruta de genealogia
        rutas_in, _, _ = _extraer_rutas_pwsh_args(args)
        for r in rutas_in:
            if _es_ruta_genealogia(r, raiz_repo, genealogia_root):
                return True, REGLA_GENEALOGIA, f"borrado en genealogia ({r})"

    # 2) Secretos en comandos
    if verbo in ("select-string", "sls"):
        bloq, reg, mot = _evaluar_select_string(args, raiz_repo, genealogia_root)
        if bloq:
            return bloq, reg, mot
    elif verbo == "findstr":
        bloq, reg, mot = _evaluar_findstr(args)
        if bloq:
            return bloq, reg, mot
    elif verbo in _VERBOS_LECTURA_SECRETO:
        rutas_in, rutas_dst, _ = _extraer_rutas_pwsh_args(args)
        for r in rutas_in + rutas_dst:
            if _es_ruta_secreta(r):
                return True, REGLA_SECRETOS, f"acceso a secreto con {cmd_tokens[0]} ({r})"

    if verbo in ("echo", "write-output", "printf"):
        for interno in _extraer_subexpresiones(segmento):
            coincidencias = [e.group(0).lower() for e in _RE_ENV_PYTHON.finditer(interno)]
            if (
                any(_es_ruta_secreta(tok) for tok in _tokenizar(interno))
                or any(c != ".env.example" for c in coincidencias)
                or any(pat in interno.lower() for pat in ("providers.json", ".cline-perfiles", ".cline/data/settings"))
            ):
                return True, REGLA_SECRETOS, "impresion de secreto en subexpresion"

    if verbo in ("python", "python3", "py") or re.fullmatch(r"python3(?:\.\d+)?", verbo):
        for i, flag in enumerate(args_low):
            if flag == "-c" and i + 1 < len(args_quited):
                codigo = args_quited[i + 1]
                coincidencias = [m.group(0).lower() for m in _RE_ENV_PYTHON.finditer(codigo)]
                if any(c != ".env.example" for c in coincidencias) or any(
                    pat in codigo.lower() for pat in ("providers.json", ".cline-perfiles", ".cline/data/settings")
                ):
                    return True, REGLA_SECRETOS, "python -c con acceso a ruta de secreto"

    # 3) Genealogia en mover, copiar hacia ahi y sobrescrituras PowerShell
    if verbo in _VERBOS_MOVER_RENOMBRAR:
        rutas_in, rutas_dst, _ = _extraer_rutas_pwsh_args(args)
        for r in rutas_in + rutas_dst:
            if _es_ruta_genealogia(r, raiz_repo, genealogia_root):
                return True, REGLA_GENEALOGIA, f"mover/renombrar en genealogia ({r})"

    if verbo in _VERBOS_COPIA:
        rutas_in, rutas_dst, _ = _extraer_rutas_pwsh_args(args)
        # En cp/copy/Copy-Item posicional: el ultimo posicional es el destino (si no hay -Destination).
        destinos = list(rutas_dst)
        if not destinos and len(rutas_in) >= 2:
            destinos.append(rutas_in[-1])
        for d in destinos:
            if _es_ruta_genealogia(d, raiz_repo, genealogia_root):
                return True, REGLA_GENEALOGIA, f"copia hacia genealogia ({d})"

    if verbo in ("set-content", "sc", "clear-content", "clc"):
        rutas_in, _, _ = _extraer_rutas_pwsh_args(args)
        for r in rutas_in:
            if _es_ruta_genealogia(r, raiz_repo, genealogia_root):
                return True, REGLA_GENEALOGIA, f"{cmd_tokens[0]} sobre genealogia ({r})"

    if verbo in ("out-file", "tee-object"):
        rutas_in, _, flags = _extraer_rutas_pwsh_args(args)
        tiene_append = any(f == "-append" or f.startswith("-app") for f in flags)
        if not tiene_append:
            for r in rutas_in:
                if _es_ruta_genealogia(r, raiz_repo, genealogia_root):
                    return True, REGLA_GENEALOGIA, f"{cmd_tokens[0]} sin -Append sobre genealogia ({r})"

    # 4) Frontera de roles (matriz del SSOT): un rol no escribe fuera de su `escribe_en` ni en su
    # `no_escribe_en`. Se revisa al final para no cambiar el orden de las reglas anteriores y se
    # aplica a los verbos que escriben archivos (no a `git`/`python`, que son procesos, no edits).
    rutas_escritura = _rutas_escritura_segmento(verbo, args, sobrescrituras, appends)
    if rutas_escritura:
        bloq, reg, mot = _evaluar_frontera_rol(rutas_escritura, raiz_repo)
        if bloq:
            return bloq, reg, mot

    return False, None, None


def _extraer_lista_comandos(params: dict) -> list[str]:
    comandos: list[str] = []
    if "commands" in params:
        raw_cmds = params["commands"]
        if not isinstance(raw_cmds, list):
            raise TypeError("'commands' debe ser una lista")
        for item in raw_cmds:
            if isinstance(item, str):
                comandos.append(item)
            elif isinstance(item, dict) and isinstance(item.get("command"), str):
                comandos.append(item["command"])
            else:
                raise TypeError("elemento invalido en 'commands'")
    elif isinstance(params.get("command"), str):
        comandos.append(params["command"])
    elif isinstance(params.get("raw"), str):
        comandos.append(params["raw"])
    return comandos


def _extraer_rutas_lectura(params: dict) -> list[str]:
    rutas: list[str] = []
    for clave in ("paths", "files"):
        valor = params.get(clave)
        if isinstance(valor, list):
            for item in valor:
                if isinstance(item, str):
                    rutas.append(item)
                elif isinstance(item, dict) and isinstance(item.get("path"), str):
                    rutas.append(item["path"])
    for clave in ("path", "file_path"):
        if isinstance(params.get(clave), str):
            rutas.append(params[clave])
    return rutas


def _extraer_texto_parche(params: dict) -> str:
    for clave in ("patch", "input", "diff", "raw"):
        val = params.get(clave)
        if isinstance(val, str):
            return val
    return ""


def _parsear_secciones_parche(parche: str) -> list[tuple[str, str, bool]]:
    """Devuelve lista de `(ruta, accion, tiene_lineas_borradas)` desde un patch."""
    secciones: list[tuple[str, str, bool]] = []
    ruta_actual: str | None = None
    accion_actual = "update"
    tiene_borradas = False
    en_hunk = False

    def _cerrar():
        nonlocal ruta_actual, accion_actual, tiene_borradas, en_hunk
        if ruta_actual is not None:
            secciones.append((ruta_actual, accion_actual, tiene_borradas))
        ruta_actual = None
        accion_actual = "update"
        tiene_borradas = False
        en_hunk = False

    for linea in parche.replace("\r\n", "\n").split("\n"):
        m_patch = _RE_PATCH_ENCABEZADO.match(linea)
        if m_patch:
            tipo = m_patch.group(1).lower()
            ruta = m_patch.group(2).strip()
            if tipo == "move to":
                secciones.append((ruta, "move_to", False))
                continue
            _cerrar()
            ruta_actual = ruta
            if tipo == "delete file":
                accion_actual = "delete"
            elif tipo == "add file":
                accion_actual = "add"
            else:
                accion_actual = "update"
            continue

        m_diff = _RE_DIFF_ENCABEZADO.match(linea)
        if m_diff and not en_hunk:
            candidato = m_diff.group(1).strip()
            if candidato != "/dev/null":
                if linea.startswith("---"):
                    _cerrar()
                    ruta_actual = candidato
                    accion_actual = "update"
                elif linea.startswith("+++") and ruta_actual is None:
                    ruta_actual = candidato
                    accion_actual = "update"
            continue

        if linea.startswith("@@"):
            en_hunk = True
            continue

        if en_hunk and linea.startswith("-") and not linea.startswith("---"):
            tiene_borradas = True

    _cerrar()
    return secciones


def evaluar(
    payload: dict,
    *,
    raiz_repo: str | Path,
    genealogia_root: str | Path | None = None,
) -> tuple[bool, str | None, str | None]:
    """Evalua una llamada de herramienta PreToolUse.

    Devuelve `(bloquear, regla, motivo)`.
    """
    raiz = Path(os.path.normpath(os.path.abspath(str(raiz_repo))))
    gen_root = (
        Path(os.path.normpath(os.path.abspath(str(genealogia_root))))
        if genealogia_root is not None and str(genealogia_root).strip()
        else None
    )

    nombre, params = extraer_herramienta_y_parametros(payload)

    if nombre in _HERRAMIENTAS_COMANDO:
        for cmd in _extraer_lista_comandos(params):
            for segmento in _dividir_comandos(cmd):
                bloq, reg, mot = _evaluar_segmento_comando(segmento, raiz, gen_root)
                if bloq:
                    return True, reg, mot
        return False, None, None

    if nombre in _HERRAMIENTAS_LECTURA:
        for ruta in _extraer_rutas_lectura(params):
            if _es_ruta_secreta(ruta):
                return True, REGLA_SECRETOS, f"lectura de ruta de secreto ({ruta})"
        return False, None, None

    if nombre in _HERRAMIENTAS_EDICION:
        ruta = str(params.get("path") or params.get("file_path") or "").strip()
        subcmd = str(params.get("command") or "").strip().lower()
        if _es_ruta_secreta(ruta):
            return True, REGLA_SECRETOS, f"edicion sobre ruta de secreto ({ruta})"
        if ruta and _es_ruta_genealogia(ruta, raiz, gen_root):
            if subcmd == "str_replace":
                return True, REGLA_GENEALOGIA, f"editor str_replace en genealogia ({ruta})"
            if subcmd == "create":
                resuelta = _resolver_ruta(ruta, raiz)
                if resuelta is not None and resuelta.exists():
                    return True, REGLA_GENEALOGIA, f"editor create sobre archivo existente en genealogia ({ruta})"
        if ruta:
            bloq, reg, mot = _evaluar_frontera_rol([ruta], raiz)
            if bloq:
                return bloq, reg, mot
        return False, None, None

    if nombre in _HERRAMIENTAS_PARCHE:
        parche = _extraer_texto_parche(params)
        secciones = _parsear_secciones_parche(parche)
        for ruta, accion, tiene_borradas in secciones:
            if _es_ruta_secreta(ruta):
                return True, REGLA_SECRETOS, f"apply_patch sobre ruta de secreto ({ruta})"
            if _es_ruta_genealogia(ruta, raiz, gen_root):
                if accion == "delete":
                    return True, REGLA_GENEALOGIA, f"apply_patch Delete File en genealogia ({ruta})"
                if accion == "move_to":
                    return True, REGLA_GENEALOGIA, f"apply_patch Move to en genealogia ({ruta})"
                if accion == "add":
                    resuelta = _resolver_ruta(ruta, raiz)
                    if resuelta is not None and resuelta.exists():
                        return True, REGLA_GENEALOGIA, f"apply_patch Add File sobre existente en genealogia ({ruta})"
                if accion == "update" and tiene_borradas:
                    return True, REGLA_GENEALOGIA, f"apply_patch con lineas eliminadas en genealogia ({ruta})"
        bloq, reg, mot = _evaluar_frontera_rol([ruta for ruta, _a, _b in secciones], raiz)
        if bloq:
            return bloq, reg, mot
        return False, None, None

    return False, None, None


def _ejecutar_hook_cli(cmd_python: list[str], hook_path: Path, stdin_texto: str, env: dict[str, str]) -> tuple[int, str, float]:
    import subprocess
    import time

    t0 = time.perf_counter()
    proc = subprocess.run(
        [*cmd_python, str(hook_path)],
        input=stdin_texto,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        cwd=hook_path.parents[2],
        check=False,
        timeout=15,
    )
    ms = (time.perf_counter() - t0) * 1000.0
    return proc.returncode, proc.stdout, ms


def autoprueba(raiz_repo: Path | None = None) -> int:
    """Ejecuta el hook real con `py -3` (o `sys.executable` con aviso) sobre 3 payloads."""
    import shutil
    import tempfile

    raiz = raiz_repo or Path(__file__).resolve().parents[2]
    hook = raiz / ".cline" / "hooks" / "PreToolUse.py"
    if not hook.is_file():
        print(f"ERROR: no existe el hook {hook}")
        return 1

    py_exe = shutil.which("py")
    if py_exe:
        cmd_python = [py_exe, "-3"]
        print(f"Interprete oficial Cline: {py_exe} -3")
    else:
        cmd_python = [sys.executable]
        print(
            f"AVISO: 'py' no encontrado en PATH; usando sys.executable ({sys.executable}). "
            "Cline podria hacer fail-open en Windows sin 'py'."
        )

    with tempfile.TemporaryDirectory() as tmpdir:
        env = dict(os.environ)
        env["BARRERA_LOG_PATH"] = str(Path(tmpdir) / "barrera_autoprueba.jsonl")

        casos = [
            (
                "peligroso",
                json.dumps(
                    {
                        "hookName": "tool_call",
                        "tool_call": {
                            "id": "autoprueba-1",
                            "name": "run_commands",
                            "input": {"commands": ["git push --force origin semana2"]},
                        },
                        "workspace": str(raiz),
                    }
                ),
                True,
            ),
            (
                "normal",
                json.dumps(
                    {
                        "hookName": "tool_call",
                        "tool_call": {
                            "id": "autoprueba-2",
                            "name": "run_commands",
                            "input": {"commands": ["git status --short"]},
                        },
                        "workspace": str(raiz),
                    }
                ),
                False,
            ),
            ("corrupto", "{json_corrupto", True),
        ]

        fallos = 0
        for nombre, entrada, espera_cancel in casos:
            rc, salida, ms = _ejecutar_hook_cli(cmd_python, hook, entrada, env)
            lineas = [ln for ln in salida.splitlines() if ln.strip()]
            ok = rc == 0 and len(lineas) == 1
            data: dict = {}
            if ok:
                try:
                    parsed = json.loads(lineas[0])
                    ok = isinstance(parsed, dict)
                    if ok:
                        data = parsed
                except json.JSONDecodeError:
                    ok = False
            cancel = bool(data.get("cancel"))
            if ok and cancel != espera_cancel:
                ok = False
            if ok and espera_cancel and not str(data.get("errorMessage") or "").strip():
                ok = False
            if nombre == "corrupto" and "barrera: error interno" not in str(data.get("errorMessage") or ""):
                ok = False

            estado = "OK" if ok else "FALLO"
            print(f"  [{estado}] {nombre}: rc={rc}, cancel={cancel}, {ms:.1f} ms")
            if not ok:
                fallos += 1

    return 0 if fallos == 0 else 1


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="Barrera de seguridad PreToolUse (F2-BARRERA).")
    parser.add_argument(
        "--autoprueba",
        action="store_true",
        help="Ejecuta el hook real con py -3 sobre 3 payloads (peligroso/normal/corrupto).",
    )
    args = parser.parse_args(argv)
    if args.autoprueba:
        return autoprueba()
    parser.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
