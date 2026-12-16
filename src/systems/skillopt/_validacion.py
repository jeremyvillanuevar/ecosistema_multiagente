"""Validacion y utilidades compartidas de propuestas SkillOpt (S2.33)."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from src.systems.radar.audit_secrets import SECRET_PATTERNS

RAIZ_REPO = Path(__file__).resolve().parents[3]
DIR_SKILLS = RAIZ_REPO / "src" / "skills"
DIR_PROPUESTAS = RAIZ_REPO / "shared" / "skillopt" / "propuestas"
DIR_LOGS_EVALS = RAIZ_REPO / "logs" / "evals"

MIN_TAMANO_SKILL = 80
MAX_TAMANO_FACTOR = 3
MAX_TAMANO_PISO = 16000

_PATRON_CABECERA_MODELO = re.compile(r"^##\s+MODELO REQUERIDO\b.*$")
_PATRON_CABECERA_MODELO_ANY = re.compile(r"^#{1,6}\s+MODELO REQUERIDO\b.*$", re.IGNORECASE)
_PATRON_DIRECTIVA_MODELO = re.compile(
    r"^\s*[-*]\s*\*\*(?:Modelo|Prioridad|Justificaci[oó]n|Regla)\s*:",
    re.IGNORECASE,
)
_VIA_PROHIBIDA = "team_run" + "_task"
_PATRON_UNIDAD = re.compile(r"[A-Za-z]:\\")
_UNIDAD_PERMITIDA = ("una ruta local `C:" + "\\`",)


class ErrorPropuesta(ValueError):
    """Propuesta invalida o rechazada por validacion fail-closed."""


def normalizar_lf(texto: str) -> str:
    return (texto or "").replace("\r\n", "\n")


def sha256_texto(texto: str) -> str:
    """SHA-256 determinista del texto normalizado a LF."""
    return hashlib.sha256(normalizar_lf(texto).encode("utf-8")).hexdigest()


def limpiar_respuesta_skill(texto: str) -> str:
    """Quita una cerca externa ```markdown ... ``` si agy envolvio todo el documento."""
    limpio = normalizar_lf(texto).strip()
    if not limpio:
        return ""
    lineas = limpio.split("\n")
    if (
        len(lineas) >= 3
        and lineas[0].strip().startswith("```")
        and lineas[-1].strip() == "```"
    ):
        interior = "\n".join(lineas[1:-1]).strip()
        if interior:
            limpio = interior
    return limpio + "\n"


def _rango_bloque_modelo_requerido(lineas: list[str]) -> tuple[int, int] | None:
    """Indices (inicio, fin_exclusivo) de la primera seccion `## MODELO REQUERIDO`."""
    inicio = None
    for idx, linea in enumerate(lineas):
        if _PATRON_CABECERA_MODELO.match(linea.strip()):
            inicio = idx
            break
    if inicio is None:
        return None

    fin = inicio + 1
    empezo_lista = False
    for offset, linea in enumerate(lineas[inicio + 1 :], start=inicio + 1):
        limpia = linea.strip()
        if not limpia:
            if not empezo_lista:
                fin = offset + 1
            continue
        if limpia.startswith("- "):
            empezo_lista = True
            fin = offset + 1
            continue
        if empezo_lista and linea.startswith(("  ", "\t")):
            fin = offset + 1
            continue
        break
    return inicio, fin


def extraer_bloque_modelo_requerido(texto: str) -> str:
    """Extrae la seccion `## MODELO REQUERIDO (Directiva de Spawn)` y sus vinetas."""
    lineas = normalizar_lf(texto).split("\n")
    rango = _rango_bloque_modelo_requerido(lineas)
    if rango is None:
        return ""
    inicio, fin = rango
    capturadas = [lineas[inicio].rstrip()]
    for linea in lineas[inicio + 1 : fin]:
        if linea.strip() or len(capturadas) > 1:
            capturadas.append(linea.rstrip())
    return "\n".join(capturadas).strip()


def extraer_frontmatter(texto: str) -> dict[str, str] | None:
    """Parsea el frontmatter YAML inicial `--- ... ---` si existe."""
    lineas = normalizar_lf(texto).lstrip("\ufeff").split("\n")
    if not lineas or lineas[0].strip() != "---":
        return None
    datos: dict[str, str] = {}
    for linea in lineas[1:]:
        if linea.strip() == "---":
            return datos
        clave, sep, valor = linea.partition(":")
        if sep:
            datos[clave.strip()] = valor.strip()
    return None


def validar_skill_propuesto(actual: str, propuesto: str, rol: str) -> list[str]:
    """Valida una propuesta de `SKILL.md` (no vacia, tamano razonable, MODELO REQUERIDO identico)."""
    errores: list[str] = []
    prop_norm = normalizar_lf(propuesto).strip()
    if not prop_norm:
        return ["el SKILL.md propuesto esta vacio"]
    if len(prop_norm) < MIN_TAMANO_SKILL:
        errores.append(f"tamano demasiado pequeno ({len(prop_norm)} < {MIN_TAMANO_SKILL} caracteres)")
    tope_tamano = max(MAX_TAMANO_PISO, len(normalizar_lf(actual)) * MAX_TAMANO_FACTOR)
    if len(prop_norm) > tope_tamano:
        errores.append(f"tamano excesivo ({len(prop_norm)} > {tope_tamano} caracteres)")

    lineas_prop = prop_norm.split("\n")
    cabeceras_modelo = [
        i + 1
        for i, linea in enumerate(lineas_prop)
        if _PATRON_CABECERA_MODELO.match(linea.strip())
    ]
    if len(cabeceras_modelo) > 1:
        errores.append(
            f"hay mas de una cabecera '## MODELO REQUERIDO' (lineas {cabeceras_modelo})"
        )

    bloque_actual = extraer_bloque_modelo_requerido(actual)
    bloque_prop = extraer_bloque_modelo_requerido(prop_norm)
    if not bloque_actual:
        errores.append(f"el SKILL.md actual de {rol!r} no tiene seccion MODELO REQUERIDO")
    elif bloque_prop != bloque_actual:
        errores.append("la seccion '## MODELO REQUERIDO (Directiva de Spawn)' cambio o falta")

    rango_prop = _rango_bloque_modelo_requerido(lineas_prop)
    if rango_prop is not None:
        inicio_b, fin_b = rango_prop
        for idx, linea in enumerate(lineas_prop):
            if inicio_b <= idx < fin_b:
                continue
            if _PATRON_CABECERA_MODELO_ANY.match(linea.strip()):
                errores.append(
                    f"linea {idx + 1}: cabecera MODELO REQUERIDO duplicada fuera del bloque"
                )
            elif _PATRON_DIRECTIVA_MODELO.match(linea):
                errores.append(
                    f"linea {idx + 1}: directiva de modelo fuera de la seccion MODELO REQUERIDO"
                )

    fm_actual = extraer_frontmatter(actual)
    if fm_actual is not None and "name" in fm_actual:
        fm_prop = extraer_frontmatter(prop_norm)
        if fm_prop is None:
            errores.append("falta el frontmatter YAML requerido")
        else:
            if fm_prop.get("name") != rol:
                errores.append(f"frontmatter name={fm_prop.get('name')!r} debe ser {rol!r}")
            if not fm_prop.get("description"):
                errores.append("frontmatter sin 'description'")

    for numero, linea in enumerate(prop_norm.split("\n"), start=1):
        if _VIA_PROHIBIDA in linea and "PROHIBIDO" not in linea:
            errores.append(f"linea {numero}: menciona {_VIA_PROHIBIDA} sin PROHIBIDO")
        if _PATRON_UNIDAD.search(linea) and not any(p in linea for p in _UNIDAD_PERMITIDA):
            errores.append(f"linea {numero}: incluye letra de unidad escrita a mano")
        if any(p.search(linea) for p in SECRET_PATTERNS):
            errores.append(f"linea {numero}: posible secreto detectado")

    return errores


def leer_aprobacion(propuesta_dir: Path) -> dict | None:
    """Lee `aprobacion.json` de una carpeta de propuesta, o None si aun no esta aprobada."""
    ruta = Path(propuesta_dir) / "aprobacion.json"
    if not ruta.exists():
        return None
    try:
        dato = json.loads(ruta.read_text(encoding="utf-8"))
        return dato if isinstance(dato, dict) else None
    except (OSError, json.JSONDecodeError):
        return None
