"""Revision local de BACKLOG.md contra evidencia del repositorio (S2.39, solo propuestas).

Uso:
    python -m src.core.backlog_revision
    python -m src.core.backlog_revision --json
    python -m src.core.backlog_revision --salida logs/backlog_revision/propuesta.md

Garantias:
    - Solo biblioteca estandar de Python (sin red, sin LLM, sin gasto).
    - Siempre solo lectura del repositorio: NUNCA modifica BACKLOG.md ni archivos versionados
      (`--dry-run` activo por defecto e inmutable sobre el repo).
    - Lee solo conteos y fechas de logs/evals/resultados_*.json y conteos por rol/estado de
      logs/delegacion_idempotencia.jsonl.
    - Redacta cualquier patron que parezca secreto antes de escribir o imprimir la salida.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

RAIZ_REPO = Path(__file__).resolve().parents[2]
_BACKLOG_REL = Path("BACKLOG.md")
_BITACORAS_REL = Path("docs/bitacora_cline")
_ESTADO_REL = Path("shared/ESTADO_PROYECTO.md")
_EVALS_REL = Path("logs/evals")
_LEDGER_REL = Path("logs/delegacion_idempotencia.jsonl")
_SALIDA_DIR_REL = Path("logs/backlog_revision")

SUGERENCIAS_VALIDAS = (
    "mantener",
    "proponer cerrar",
    "revisar estado",
    "evidencia faltante",
)

_EXT_ARCHIVO = frozenset(
    {
        ".py",
        ".md",
        ".json",
        ".jsonl",
        ".yml",
        ".yaml",
        ".ps1",
        ".txt",
        ".toml",
        ".ini",
        ".db",
    }
)

_PATRONES_REDACCION: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(?<![A-Za-z0-9])sk-or-v1-[A-Za-z0-9_-]{8,}"), "sk-or-v1-***"),
    (re.compile(r"(?<![A-Za-z0-9])sk-[A-Za-z0-9_-]{8,}"), "sk-***"),
    (re.compile(r"(?<![A-Za-z0-9])(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9_]{8,}"), "ghp_***"),
    (re.compile(r"(?<![A-Za-z0-9])github_pat_[A-Za-z0-9_]{8,}"), "github_pat_***"),
    (re.compile(r"\bbot\d+:[A-Za-z0-9_-]{10,}"), "bot***"),
    (re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._+/=-]{8,}"), "Bearer ***"),
    (
        re.compile(
            r"(?i)\b([A-Z0-9_]*(?:API_?KEY|KEY|TOKEN|SECRET|PASSWORD|PASSWD|PWD|AUTH|CREDENTIAL)[A-Z0-9_]*)"
            r"(\s*[=:]\s*)(['\"]?)([^\s'\";&|]+)\3"
        ),
        r"\1\2***",
    ),
    # Tokens opacos largos (>= 24 chars) con mezcla alfanumerica y al menos un digito.
    (
        re.compile(r"(?<![A-Za-z0-9_/\\.-])(?=[A-Za-z0-9_-]*\d)(?=[A-Za-z0-9_-]*[A-Za-z])[A-Za-z0-9_-]{24,}(?![A-Za-z0-9_/\\.-])"),
        "***TOKEN***",
    ),
)

_RE_ENCABEZADO_MD = re.compile(r"^(#{2,3})\s+(.+?)\s*$")
_RE_SEP_TABLA = re.compile(r"^\s*\|?(?:\s*:?-{3,}:?\s*\|)+\s*:?-{3,}:?\s*\|?\s*$")
_RE_BACKTICK = re.compile(r"`([^`]+)`")
_RE_RUTA_SUELTA = re.compile(r"(?<![A-Za-z0-9_./:-])(?:\.?[A-Za-z0-9_-]+/)+[A-Za-z0-9_.*#-]*")
_RAICES_RUTA = frozenset({"src", "docs", "shared", "logs", "scripts", "tests"})
_RE_BITACORA_CITADA = re.compile(r"docs/bitacora_cline/([A-Za-z0-9_.-]+\.md)")
_RE_VERSION_S2 = re.compile(r"\bS2\.\d+[a-z]?\b")
_RE_CLAVE_ID = re.compile(r"\b(?:NAYF-\d+|H-\d+|F\d+(?:-F\d+|-BARRERA)?|ITER-RAIZ|SKILLOPT|SEC-HOOKS|MENORES|HEREDADOS|BACKLOG-AUTOCORREGIBLE|E\d+|C\d+|S2\.\d+[a-z]?)\b")


def _habilitar_utf8() -> None:
    """Reconfigura stdout/stderr a UTF-8 en Windows sin depender de otros modulos."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="backslashreplace")
        except (ValueError, OSError):
            continue


def redactar_secretos(texto: str) -> str:
    """Enmascara credenciales o tokens en cualquier cadena antes de emitirla."""
    limpio = str(texto or "")
    for patron, reemplazo in _PATRONES_REDACCION:
        limpio = patron.sub(reemplazo, limpio)
    return limpio


def _redactar_estructura(valor: Any) -> Any:
    """Aplica redaccion recursiva a dicts, listas y strings."""
    if isinstance(valor, str):
        return redactar_secretos(valor)
    if isinstance(valor, list):
        return [_redactar_estructura(v) for v in valor]
    if isinstance(valor, dict):
        return {redactar_secretos(str(k)): _redactar_estructura(v) for k, v in valor.items()}
    return valor


def _normalizar_texto(texto: str) -> str:
    sin_tildes = "".join(
        c for c in unicodedata.normalize("NFKD", texto or "") if not unicodedata.combining(c)
    )
    return " ".join(sin_tildes.lower().split())


def _partir_fila_md(linea: str) -> list[str]:
    """Divide una fila de tabla Markdown respetando pipes escapados (`\\|`)."""
    cruda = linea.strip().removeprefix("|")
    if cruda.endswith("|") and not cruda.endswith("\\|"):
        cruda = cruda[:-1]
    celdas: list[str] = []
    actual: list[str] = []
    escapado = False
    for ch in cruda:
        if escapado:
            actual.append(ch)
            escapado = False
        elif ch == "\\":
            escapado = True
        elif ch == "|":
            celdas.append("".join(actual).strip())
            actual = []
        else:
            actual.append(ch)
    celdas.append("".join(actual).strip())
    return celdas


def _indices_columnas(encabezado: list[str]) -> tuple[int, int | None, int, int] | None:
    """Devuelve `(idx_id, idx_que, idx_estado, idx_evidencia)` si la tabla tiene estado."""
    norm = [_normalizar_texto(c) for c in encabezado]
    idx_estado = next((i for i, c in enumerate(norm) if "estado" in c), None)
    if idx_estado is None:
        return None
    idx_id = next(
        (i for i, c in enumerate(norm) if c in {"id", "bloque", "item", "tarea"}),
        0,
    )
    idx_evidencia = next(
        (i for i, c in enumerate(norm) if "evidencia" in c or "hallazgo" in c),
        len(encabezado) - 1,
    )
    idx_que = next((i for i, c in enumerate(norm) if c in {"que", "descripcion"}), None)
    if idx_que is None and len(encabezado) >= 4 and idx_estado >= 2:
        idx_que = 1
    return idx_id, idx_que, idx_estado, idx_evidencia


def extraer_filas_backlog(texto: str) -> list[dict[str, Any]]:
    """Extrae las filas `(id, descripcion, estado, evidencia)` de las tablas de BACKLOG.md."""
    lineas = texto.replace("\r\n", "\n").split("\n")
    filas: list[dict[str, Any]] = []
    seccion = "(inicio)"
    i = 0
    while i < len(lineas):
        linea = lineas[i]
        m_sec = _RE_ENCABEZADO_MD.match(linea)
        if m_sec:
            seccion = m_sec.group(2).strip()
            i += 1
            continue
        if (
            "|" in linea
            and i + 1 < len(lineas)
            and _RE_SEP_TABLA.match(lineas[i + 1])
        ):
            encabezado = _partir_fila_md(linea)
            indices = _indices_columnas(encabezado)
            i += 2
            while i < len(lineas) and lineas[i].lstrip().startswith("|"):
                celdas = _partir_fila_md(lineas[i])
                if indices is not None and len(celdas) >= 3:
                    idx_id, idx_que, idx_estado, idx_evidencia = indices
                    if max(idx_id, idx_estado, idx_evidencia) < len(celdas):
                        id_val = celdas[idx_id].strip()
                        desc_val = (
                            celdas[idx_que].strip()
                            if idx_que is not None and idx_que < len(celdas)
                            else id_val
                        )
                        filas.append(
                            {
                                "seccion": seccion,
                                "linea": i + 1,
                                "id": id_val,
                                "descripcion": desc_val,
                                "estado": celdas[idx_estado].strip(),
                                "evidencia": celdas[idx_evidencia].strip(),
                            }
                        )
                i += 1
            continue
        i += 1
    return filas


def _limpiar_candidato_ruta(crudo: str) -> str | None:
    """Normaliza una referencia de ruta y descarta URLs, globs, placeholders o .env."""
    texto = crudo.strip().strip("`'\"()").rstrip(".,;:)")
    if not texto:
        return None
    if texto.startswith(("http://", "https://", "github.com/", "~/")):
        return None
    if any(ch in texto for ch in ("<", ">", "*", "?", " ", "=")):
        return None
    texto = texto.split("::", 1)[0].split("#", 1)[0].rstrip(".,;:)")
    if not texto or texto in {".", ".."}:
        return None
    # Nunca abrir ni exigir .env (secreto local no versionado).
    if Path(texto).name.lower().startswith(".env"):
        return None
    tiene_barra = "/" in texto or "\\" in texto
    sufijo = Path(texto.rstrip("/")).suffix.lower()
    if not tiene_barra and sufijo not in _EXT_ARCHIVO:
        return None
    ruta_posix = texto.replace("\\", "/")
    partes = [p for p in ruta_posix.split("/") if p]
    if ".." in partes or ruta_posix.startswith("/") or re.match(r"^[A-Za-z]:", ruta_posix):
        return None
    primera = partes[0] if partes else ""
    es_carpeta = ruta_posix.endswith("/")
    if tiene_barra and sufijo not in _EXT_ARCHIVO and not es_carpeta and not (primera.startswith(".") or primera in _RAICES_RUTA):
        return None
    return ruta_posix


def extraer_rutas_evidencia(evidencia: str) -> list[str]:
    """Extrae rutas relativas del repositorio mencionadas en la columna de evidencia."""
    candidatos: list[str] = []
    for m in _RE_BACKTICK.finditer(evidencia or ""):
        candidatos.append(m.group(1))
    sin_backticks = _RE_BACKTICK.sub(" ", evidencia or "")
    for m in _RE_RUTA_SUELTA.finditer(sin_backticks):
        candidatos.append(m.group(0))
    rutas: list[str] = []
    vistas: set[str] = set()
    for c in candidatos:
        limpia = _limpiar_candidato_ruta(c)
        if limpia and limpia not in vistas:
            vistas.add(limpia)
            rutas.append(limpia)
    return rutas


def _leer_bitacoras(dir_bitacoras: Path) -> list[dict[str, str]]:
    if not dir_bitacoras.is_dir():
        return []
    resultado: list[dict[str, str]] = []
    for ruta in sorted(dir_bitacoras.glob("*.md")):
        if ruta.name.upper() == "INDICE.MD":
            continue
        try:
            contenido = ruta.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        encabezado = "\n".join(contenido.splitlines()[:25])
        resultado.append(
            {
                "nombre": ruta.name,
                "ruta": f"docs/bitacora_cline/{ruta.name}",
                "encabezado": encabezado,
                "texto": contenido,
            }
        )
    return resultado


def _leer_estado_proyecto(ruta_estado: Path) -> list[dict[str, str]]:
    if not ruta_estado.is_file():
        return []
    try:
        lineas = ruta_estado.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    entradas: list[dict[str, str]] = []
    for idx, linea in enumerate(lineas, start=1):
        if not linea.lstrip().startswith("|"):
            continue
        if _RE_SEP_TABLA.match(linea):
            continue
        celdas = _partir_fila_md(linea)
        if len(celdas) >= 3 and _normalizar_texto(celdas[0]) not in {"tarea", "bloque"}:
            entradas.append(
                {
                    "linea": str(idx),
                    "tarea": celdas[0],
                    "estado": celdas[1],
                    "evidencia": celdas[2],
                }
            )
    return entradas


def resumir_evals(dir_evals: Path) -> dict[str, Any]:
    """Lee SOLO conteos y fechas de logs/evals/resultados_*.json (sin textos ni crudos)."""
    resumen: dict[str, Any] = {"disponible": False, "n_archivos": 0, "ultima_fecha": None, "archivos": []}
    if not dir_evals.is_dir():
        return resumen
    archivos = sorted(dir_evals.glob("resultados_*.json"))
    resumen["disponible"] = bool(archivos)
    resumen["n_archivos"] = len(archivos)
    fechas: list[str] = []
    for archivo in archivos:
        fecha: str | None = None
        n_casos = 0
        ruteo_aciertos = None
        ruteo_total = None
        try:
            datos = json.loads(archivo.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            datos = None
        if isinstance(datos, dict):
            cabecera = datos.get("cabecera")
            if isinstance(cabecera, dict) and isinstance(cabecera.get("fecha"), str):
                fecha = cabecera["fecha"]
            ruteo = datos.get("ruteo")
            if isinstance(ruteo, dict):
                if isinstance(ruteo.get("aciertos"), int):
                    ruteo_aciertos = ruteo["aciertos"]
                if isinstance(ruteo.get("total"), int):
                    ruteo_total = ruteo["total"]
            tareas = datos.get("tareas")
            if isinstance(tareas, dict) and isinstance(tareas.get("casos"), list):
                n_casos = len(tareas["casos"])
        if fecha:
            fechas.append(fecha)
        resumen["archivos"].append(
            {
                "archivo": archivo.name,
                "fecha": fecha,
                "n_casos": n_casos,
                "ruteo_aciertos": ruteo_aciertos,
                "ruteo_total": ruteo_total,
            }
        )
    if fechas:
        resumen["ultima_fecha"] = max(fechas)
    return resumen


def resumir_idempotencia(ruta_ledger: Path) -> dict[str, Any]:
    """Lee SOLO conteos por rol y estado de logs/delegacion_idempotencia.jsonl."""
    resumen: dict[str, Any] = {
        "existe": ruta_ledger.is_file(),
        "total_registros": 0,
        "por_estado": {},
        "por_rol_estado": {},
    }
    if not resumen["existe"]:
        return resumen
    por_estado: Counter[str] = Counter()
    por_rol_estado: dict[str, Counter[str]] = defaultdict(Counter)
    total = 0
    try:
        with open(ruta_ledger, encoding="utf-8", errors="replace") as f:
            for linea in f:
                linea = linea.strip()
                if not linea:
                    continue
                try:
                    obj = json.loads(linea)
                except json.JSONDecodeError:
                    continue
                if not isinstance(obj, dict):
                    continue
                total += 1
                estado = str(obj.get("estado") or "desconocido")
                rol = str(obj.get("agent_id") or "(sin_rol)")
                por_estado[estado] += 1
                por_rol_estado[rol][estado] += 1
    except OSError:
        return resumen
    resumen["total_registros"] = total
    resumen["por_estado"] = dict(sorted(por_estado.items()))
    resumen["por_rol_estado"] = {
        rol: dict(sorted(conteos.items())) for rol, conteos in sorted(por_rol_estado.items())
    }
    return resumen


def _tokens_id(fila: dict[str, Any]) -> list[str]:
    """Extrae identificadores clave de la fila para buscar menciones con frontera de palabra."""
    id_raw = fila["id"]
    tokens: list[str] = []
    for m in _RE_CLAVE_ID.finditer(id_raw):
        tokens.append(m.group(0))
    for m in _RE_CLAVE_ID.finditer(fila.get("descripcion", "")):
        tokens.append(m.group(0))
    if "·" in id_raw:
        cabeza = id_raw.split("·", 1)[0].strip()
        if len(cabeza) == 1 and cabeza.isalpha():
            tokens.append(f"Bloque {cabeza}")
        elif cabeza:
            tokens.append(cabeza)
    if "GitHub Secrets" in id_raw:
        tokens.append("GitHub Secrets")
    if "pydantic-settings" in id_raw:
        tokens.append("pydantic-settings")
    if "NUEVA_GENEALOGIA_DETECTADA" in id_raw:
        tokens.append("NUEVA_GENEALOGIA_DETECTADA")
    if "bionic_health" in fila.get("evidencia", ""):
        tokens.append("bionic_health")
    if "Event Bus" in id_raw:
        tokens.append("event_bus.py")
    if "Logger centralizado" in id_raw:
        tokens.append("logging_config.py")
    if not tokens:
        limpio = re.sub(r"[`*_]", "", id_raw).strip()
        if limpio:
            tokens.append(limpio)
    vistos: set[str] = set()
    unicos: list[str] = []
    for t in tokens:
        k = t.lower()
        if k not in vistos:
            vistos.add(k)
            unicos.append(t)
    return unicos


def _contiene_token(texto: str, token: str) -> bool:
    patron = re.compile(rf"(?<![A-Za-z0-9_-]){re.escape(token)}(?![A-Za-z0-9_-])", re.IGNORECASE)
    return bool(patron.search(texto or ""))


def _clasificar_estado(estado: str) -> str:
    norm = _normalizar_texto(estado)
    principal = norm.split("(", 1)[0].split("—", 1)[0].replace("*", "").strip()
    objetivo = principal or norm.replace("*", "").strip()
    if "abierto" in objetivo:
        return "abierto"
    if any(p in objetivo for p in ("en curso", "salvo", "parcial", "pendiente", "propuesta")):
        return "en_curso"
    if any(
        p in objetivo
        for p in (
            "cerrado",
            "hecho",
            "finalizado",
            "implementado",
            "no aplica",
            "resuelto",
            "descartado",
            "rechazado",
        )
    ):
        return "cerrado"
    return "otro"


def _evaluar_fila(
    fila: dict[str, Any],
    raiz: Path,
    bitacoras: list[dict[str, str]],
    entradas_estado: list[dict[str, str]],
) -> dict[str, Any]:
    rutas_citadas = extraer_rutas_evidencia(fila["evidencia"])
    rutas_existentes: list[str] = []
    rutas_faltantes: list[str] = []
    raiz_resuelta = raiz.resolve()
    for rel in rutas_citadas:
        objetivo = (raiz / rel).resolve()
        try:
            objetivo.relative_to(raiz_resuelta)
        except ValueError:
            rutas_faltantes.append(rel)
            continue
        if objetivo.exists():
            rutas_existentes.append(rel)
        else:
            rutas_faltantes.append(rel)

    tokens = _tokens_id(fila)
    bitacoras_citadas = set(_RE_BITACORA_CITADA.findall(fila["evidencia"]))
    bitacoras_por_id: list[str] = []
    bitacoras_titulo_id: list[str] = []
    for b in bitacoras:
        nombre = b["nombre"]
        mencion_titulo = any(_contiene_token(b["encabezado"], t) for t in tokens)
        mencion_cuerpo = any(_contiene_token(b["texto"], t) for t in tokens)
        if nombre in bitacoras_citadas or mencion_cuerpo:
            bitacoras_por_id.append(b["ruta"])
        if mencion_titulo:
            bitacoras_titulo_id.append(b["ruta"])

    estados_relacionados: list[dict[str, str]] = []
    for ent in entradas_estado:
        combinado = f"{ent['tarea']} {ent['evidencia']}"
        coincide_bitacora = any(nb in ent["evidencia"] for nb in bitacoras_citadas)
        coincide_token = any(_contiene_token(combinado, t) for t in tokens)
        if coincide_bitacora or coincide_token:
            estados_relacionados.append(ent)

    estado_backlog = _clasificar_estado(fila["estado"])
    hay_estado_finalizado = any(
        _normalizar_texto(e["estado"]).startswith("finalizado")
        and not any(p in _normalizar_texto(e["estado"]) for p in ("salvo", "pendiente"))
        for e in estados_relacionados
    )
    hay_estado_en_curso = any(
        "en curso" in _normalizar_texto(e["estado"]) for e in estados_relacionados
    )
    es_pendiente_humano = any(
        p in _normalizar_texto(fila["estado"])
        for p in ("decision de jeremy", "aprobacion de jeremy", "pendiente de", "propuesta registrada")
    )

    estado_legible = " ".join(fila["estado"].replace("**", "").split()).strip()
    es_no_aplica = "no aplica" in _normalizar_texto(fila["estado"]).split("(", 1)[0].split("—", 1)[0]

    if rutas_faltantes:
        sugerencia = "evidencia faltante"
        motivo = f"Faltan en disco rutas citadas en evidencia: {', '.join(rutas_faltantes)}."
    elif estado_backlog == "abierto":
        if hay_estado_finalizado and (bitacoras_por_id or rutas_existentes):
            sugerencia = "proponer cerrar"
            motivo = (
                f"BACKLOG.md indica '{estado_legible}', pero shared/ESTADO_PROYECTO.md "
                "ya registra Finalizado con evidencia local."
            )
        elif hay_estado_en_curso and bitacoras_titulo_id:
            sugerencia = "revisar estado"
            motivo = (
                f"BACKLOG.md indica '{estado_legible}', pero ya existe bitácora propia y "
                "figura 'En curso' en shared/ESTADO_PROYECTO.md."
            )
        else:
            sugerencia = "mantener"
            motivo = f"Estado '{estado_legible}' en BACKLOG.md sin evidencia contradictoria de cierre."
    elif estado_backlog == "en_curso":
        if hay_estado_finalizado and not es_pendiente_humano:
            sugerencia = "proponer cerrar"
            motivo = (
                f"BACKLOG.md indica '{estado_legible}', pero shared/ESTADO_PROYECTO.md "
                "lo marca Finalizado."
            )
        elif hay_estado_finalizado and es_pendiente_humano:
            sugerencia = "revisar estado"
            motivo = (
                f"Aún espera decisión/aprobación humana en BACKLOG.md ('{estado_legible}') "
                "mientras shared/ESTADO_PROYECTO.md marca Finalizado."
            )
        else:
            sugerencia = "mantener"
            motivo = f"Estado '{estado_legible}' en BACKLOG.md coherente con la evidencia local."
    elif estado_backlog == "cerrado":
        if hay_estado_en_curso and not hay_estado_finalizado:
            sugerencia = "revisar estado"
            motivo = (
                f"BACKLOG.md indica '{estado_legible}', pero shared/ESTADO_PROYECTO.md "
                "todavía indica 'En curso'."
            )
        elif es_no_aplica:
            sugerencia = "mantener"
            motivo = f"Cerrado como '{estado_legible}' en BACKLOG.md."
        elif not rutas_existentes and not bitacoras_por_id:
            sugerencia = "evidencia faltante"
            motivo = (
                f"Estado '{estado_legible}' en BACKLOG.md sin rutas verificadas en disco "
                "ni bitácora local asociada."
            )
        else:
            sugerencia = "mantener"
            motivo = f"Cierre ('{estado_legible}') respaldado por evidencia local existente."
    else:
        sugerencia = "revisar estado"
        motivo = f"Estado no estándar ('{estado_legible}') en BACKLOG.md; requiere revisión manual."

    return {
        "seccion": fila["seccion"],
        "linea": fila["linea"],
        "id": fila["id"],
        "estado_actual": fila["estado"],
        "sugerencia": sugerencia,
        "motivo": motivo,
        "evidencia_encontrada": {
            "rutas_existentes": rutas_existentes,
            "rutas_faltantes": rutas_faltantes,
            "bitacoras": bitacoras_por_id,
            "estado_proyecto": [
                f"L{e['linea']}: {e['tarea']} -> {e['estado']}" for e in estados_relacionados
            ],
        },
    }


def analizar_backlog(
    *,
    raiz: Path = RAIZ_REPO,
    ruta_backlog: Path | None = None,
    dir_bitacoras: Path | None = None,
    ruta_estado: Path | None = None,
    dir_evals: Path | None = None,
    ruta_ledger: Path | None = None,
    ahora: datetime | None = None,
) -> dict[str, Any]:
    """Ejecuta la revision de solo lectura y devuelve el reporte estructurado redactado."""
    raiz = Path(raiz)
    backlog_path = raiz / _BACKLOG_REL if ruta_backlog is None else Path(ruta_backlog)
    if not backlog_path.is_file():
        raise FileNotFoundError(f"No existe BACKLOG.md en: {backlog_path}")

    bitacoras = _leer_bitacoras(raiz / _BITACORAS_REL if dir_bitacoras is None else Path(dir_bitacoras))
    entradas_estado = _leer_estado_proyecto(
        raiz / _ESTADO_REL if ruta_estado is None else Path(ruta_estado)
    )
    evals = resumir_evals(raiz / _EVALS_REL if dir_evals is None else Path(dir_evals))
    idempotencia = resumir_idempotencia(
        raiz / _LEDGER_REL if ruta_ledger is None else Path(ruta_ledger)
    )

    texto_backlog = backlog_path.read_text(encoding="utf-8", errors="replace")
    filas = extraer_filas_backlog(texto_backlog)
    propuestas = [
        _evaluar_fila(fila, raiz, bitacoras, entradas_estado) for fila in filas
    ]

    conteo = Counter(p["sugerencia"] for p in propuestas)
    ts = datetime.now() if ahora is None else ahora
    reporte = {
        "fecha": ts.strftime("%Y-%m-%d %H:%M:%S"),
        "modo": "solo_propuestas_dry_run",
        "backlog_modificado": False,
        "total_filas": len(propuestas),
        "conteo_sugerencias": {s: conteo.get(s, 0) for s in SUGERENCIAS_VALIDAS},
        "contexto_local": {
            "bitacoras_leidas": len(bitacoras),
            "entradas_estado_proyecto": len(entradas_estado),
            "evals": evals,
            "idempotencia": idempotencia,
        },
        "propuestas": propuestas,
    }
    return _redactar_estructura(reporte)


def _celda_md(texto: str) -> str:
    return redactar_secretos(" ".join(str(texto or "").split())).replace("|", "\\|")


def renderizar_markdown(reporte: dict[str, Any]) -> str:
    """Formatea el reporte como Markdown redactado listo para guardar."""
    ctx = reporte["contexto_local"]
    evals = ctx["evals"]
    idem = ctx["idempotencia"]
    conteo = reporte["conteo_sugerencias"]

    lineas = [
        "# Propuesta de revisión de BACKLOG.md (solo lectura)",
        "",
        f"- **Fecha:** {reporte['fecha']}",
        "- **Modo:** solo propuestas (`--dry-run` activo por defecto; `BACKLOG.md` sin cambios)",
        f"- **Filas analizadas:** {reporte['total_filas']}",
        (
            "- **Resumen de sugerencias:** "
            + ", ".join(f"{k}: {conteo.get(k, 0)}" for k in SUGERENCIAS_VALIDAS)
        ),
        "",
        "## Evidencia local consultada (sin red ni secretos)",
        "",
        f"- `docs/bitacora_cline/*.md`: {ctx['bitacoras_leidas']} bitácoras leídas",
        f"- `shared/ESTADO_PROYECTO.md`: {ctx['entradas_estado_proyecto']} entradas de tabla",
        (
            f"- `logs/evals/resultados_*.json`: {evals['n_archivos']} archivo(s)"
            + (f" (última fecha: {evals['ultima_fecha']})" if evals["ultima_fecha"] else "")
        ),
        (
            f"- `logs/delegacion_idempotencia.jsonl`: {idem['total_registros']} registro(s)"
            if idem["existe"]
            else "- `logs/delegacion_idempotencia.jsonl`: no existe en disco"
        ),
        "",
    ]

    if evals["archivos"]:
        lineas.append("### Conteos y fechas de evals")
        lineas.append("")
        lineas.append("| Archivo | Fecha | Casos tarea | Ruteo |")
        lineas.append("| :--- | :--- | ---: | :--- |")
        for item in evals["archivos"]:
            ruteo_txt = (
                f"{item['ruteo_aciertos']}/{item['ruteo_total']}"
                if item["ruteo_aciertos"] is not None and item["ruteo_total"] is not None
                else "-"
            )
            lineas.append(
                f"| {_celda_md(item['archivo'])} | {_celda_md(item['fecha'] or '-')} | "
                f"{item['n_casos']} | {ruteo_txt} |"
            )
        lineas.append("")

    if idem["por_rol_estado"]:
        lineas.append("### Conteos por rol y estado en idempotencia")
        lineas.append("")
        lineas.append("| Rol | Estados (conteo) |")
        lineas.append("| :--- | :--- |")
        for rol, estados in idem["por_rol_estado"].items():
            resumen_est = ", ".join(f"{est}: {cnt}" for est, cnt in estados.items())
            lineas.append(f"| {_celda_md(rol)} | {_celda_md(resumen_est)} |")
        lineas.append("")

    lineas.append("## Propuestas por fila")
    lineas.append("")
    lineas.append("| Línea | Sección | ID / Ítem | Estado actual | Sugerencia | Motivo | Evidencia encontrada |")
    lineas.append("| ---: | :--- | :--- | :--- | :--- | :--- | :--- |")

    for p in reporte["propuestas"]:
        ev = p["evidencia_encontrada"]
        partes_ev: list[str] = []
        if ev["rutas_existentes"]:
            partes_ev.append("rutas ok: " + ", ".join(ev["rutas_existentes"]))
        if ev["rutas_faltantes"]:
            partes_ev.append("faltan: " + ", ".join(ev["rutas_faltantes"]))
        if ev["bitacoras"]:
            partes_ev.append("bitácoras: " + ", ".join(ev["bitacoras"]))
        if ev["estado_proyecto"]:
            partes_ev.append("estado: " + "; ".join(ev["estado_proyecto"]))
        ev_texto = " | ".join(partes_ev) if partes_ev else "(sin coincidencias locales)"
        lineas.append(
            f"| {p['linea']} | {_celda_md(p['seccion'])} | {_celda_md(p['id'])} | "
            f"{_celda_md(p['estado_actual'])} | **{_celda_md(p['sugerencia'])}** | "
            f"{_celda_md(p['motivo'])} | {_celda_md(ev_texto)} |"
        )
    lineas.append("")
    return redactar_secretos("\n".join(lineas))


def ejecutar_revision(
    *,
    raiz: Path = RAIZ_REPO,
    ruta_salida: Path | None = None,
    como_json: bool = False,
    ahora: datetime | None = None,
) -> tuple[dict[str, Any], Path, str]:
    """Ejecuta analisis, escribe el archivo de propuesta y devuelve `(reporte, ruta, markdown)`."""
    ts = datetime.now() if ahora is None else ahora
    reporte = analizar_backlog(raiz=raiz, ahora=ts)
    markdown = renderizar_markdown(reporte)

    if ruta_salida is None:
        nombre = f"propuesta_{ts.strftime('%Y%m%d_%H%M%S')}.md"
        destino = Path(raiz) / _SALIDA_DIR_REL / nombre
    else:
        destino = Path(ruta_salida)
        if not destino.is_absolute():
            destino = Path(raiz) / destino

    destino.parent.mkdir(parents=True, exist_ok=True)
    if como_json and destino.suffix.lower() == ".json":
        contenido = redactar_secretos(json.dumps(reporte, ensure_ascii=False, indent=2) + "\n")
    else:
        contenido = markdown
    destino.write_text(contenido, encoding="utf-8")
    return reporte, destino, markdown


def _construir_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m src.core.backlog_revision",
        description=(
            "Genera propuestas de revision para BACKLOG.md usando solo evidencia local "
            "(siempre solo lectura sobre el repo)."
        ),
    )
    parser.add_argument(
        "--salida",
        type=Path,
        default=None,
        help="Ruta opcional para guardar la salida (por defecto logs/backlog_revision/propuesta_<AAAAMMDD_HHMMSS>.md).",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Imprime el reporte estructurado en JSON por stdout.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        default=True,
        help="Modo solo propuestas sin tocar BACKLOG.md (activo por defecto).",
    )
    return parser


def main(argv: Sequence[str] | None = None, *, raiz: Path = RAIZ_REPO) -> int:
    _habilitar_utf8()
    args = _construir_parser().parse_args(list(argv) if argv is not None else None)
    try:
        reporte, destino, _markdown = ejecutar_revision(
            raiz=raiz,
            ruta_salida=args.salida,
            como_json=args.json,
        )
    except FileNotFoundError as exc:
        print(redactar_secretos(f"Error: {exc}"), file=sys.stderr)
        return 1

    if args.json:
        salida_json = redactar_secretos(
            json.dumps({**reporte, "archivo_salida": str(destino)}, ensure_ascii=False, indent=2)
        )
        print(salida_json)
    else:
        conteo = reporte["conteo_sugerencias"]
        resumen = ", ".join(f"{k}={conteo.get(k, 0)}" for k in SUGERENCIAS_VALIDAS)
        lineas = [
            f"Revisión BACKLOG (solo propuestas, dry-run={args.dry_run}): {reporte['total_filas']} filas -> {resumen}",
            f"Archivo generado: {destino}",
        ]
        atencion = [p for p in reporte["propuestas"] if p["sugerencia"] != "mantener"]
        for p in atencion:
            lineas.append(f"  - [{p['sugerencia']}] {p['id']}: {p['motivo']}")
        print(redactar_secretos("\n".join(lineas)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
