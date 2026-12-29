"""Verificador de integridad y seguridad de la memoria persistente (MODO-NEXO-F1d).

Uso CLI:
    python -m src.core.memoria_check --check
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

from src.core.consola import habilitar_utf8

_RAIZ = Path(__file__).resolve().parents[2]

MAX_LINEAS_INDICE = 150
MAX_LINEAS_AGENTS = 120
MAX_REGLA_CORRECCION = 600

ARCHIVOS_REQUERIDOS = (
    "AGENTS.md",
    ".cline/rules/00-memoria.md",
    "docs/memoria/INDICE.md",
    "docs/memoria/preferencias_globales.md",
    "docs/memoria/decisiones.md",
)
CARPETAS_REQUERIDAS = ("docs/memoria/archivo",)
TIPOS_DECISION_REQUERIDOS = ("[ADR]", "[RECHAZADA]", "[CORRECCION]")

_RE_ENV = re.compile(
    r"(?<![A-Za-z0-9_])\.env(?:\.[A-Za-z0-9_.-]+)?(?![A-Za-z0-9_])",
    re.IGNORECASE,
)
_PATRON_COR_ENCABEZADO = re.compile(r"^###\s+\[CORRECCION\](?:\s|$)")
_PATRON_SECCION_DEC = re.compile(r"^#{2,3}\s+")
_PATRON_REGLA_LINEA = re.compile(
    r"^(?:[-*]\s+)?(?:\*\*Regla:\*\*|\*\*Regla\*\*:|Regla:)\s*(.*)$",
    re.IGNORECASE,
)

# Patrones armados por partes para evitar falsos positivos en audit_secrets sobre este archivo.
_PATRONES_SECRETOS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("prefijo " + "sk-" + "or-", re.compile(r"\bsk-" + r"or-[A-Za-z0-9_-]*", re.IGNORECASE)),
    ("prefijo " + "sk-...", re.compile(r"\bsk-" + r"[A-Za-z0-9_-]{20,}")),
    (
        "token GitHub (" + "gh" + "p_/...)",
        re.compile(r"\b(?:gh" + r"p|gh" + r"o|gh" + r"u|gh" + r"s|gh" + r"r)_[A-Za-z0-9_]*"),
    ),
    ("token " + "github_" + "pat_", re.compile(r"\bgithub_" + r"pat_[A-Za-z0-9_]*")),
    (
        "asignacion de secreto",
        re.compile(
            r"(?i)\b(?:api[_-]?key|secret|token|password|auth[_-]?token)"
            r"[\s:=]+['\"][A-Za-z0-9_.\-]{16,}['\"]"
        ),
    ),
)


def _contar_lineas(ruta: Path) -> int:
    texto = ruta.read_text(encoding="utf-8")
    return len(texto.splitlines())


def _revisar_archivo_memoria(ruta: Path, rel: str) -> list[str]:
    """Valida que un archivo en docs/memoria/ no contenga rutas prohibidas ni secretos."""
    fallos: list[str] = []
    try:
        contenido = ruta.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        contenido = ruta.read_text(encoding="utf-8", errors="replace")

    for num, linea in enumerate(contenido.splitlines(), start=1):
        low = linea.lower()
        if "shared/db/" in low or "shared\\db\\" in low:
            fallos.append(f"{rel}:{num}: referencia prohibida a ruta local de base de datos")
        if _RE_ENV.search(linea):
            fallos.append(f"{rel}:{num}: referencia prohibida a archivo de entorno (.env)")
        for etiqueta, patron in _PATRONES_SECRETOS:
            if patron.search(linea):
                fallos.append(f"{rel}:{num}: posible patron de secreto ({etiqueta})")
    return fallos


def _revisar_reglas_decisiones(contenido: str, rel: str) -> list[str]:
    """Valida que toda linea Regla: dentro de [CORRECCION] no supere MAX_REGLA_CORRECCION."""
    fallos: list[str] = []
    en_correccion = False
    encabezado_actual = ""
    for num, linea in enumerate(contenido.splitlines(), start=1):
        limpia = linea.strip()
        if _PATRON_COR_ENCABEZADO.match(limpia):
            en_correccion = True
            encabezado_actual = limpia
            continue
        if en_correccion and _PATRON_SECCION_DEC.match(limpia):
            en_correccion = False
            encabezado_actual = ""
            continue
        if not en_correccion:
            continue
        casado = _PATRON_REGLA_LINEA.match(limpia)
        if not casado:
            continue
        texto_regla = casado.group(1).strip()
        if len(texto_regla) > MAX_REGLA_CORRECCION:
            fallos.append(
                f"{rel}:{num}: la linea Regla: de '{encabezado_actual}' supera el tope "
                f"de {MAX_REGLA_CORRECCION} caracteres ({len(texto_regla)})"
            )
    return fallos


def verificar_memoria(raiz: Path | None = None) -> tuple[bool, list[str]]:
    """Ejecuta todas las comprobaciones de memoria persistente.

    Devuelve `(ok, fallos)`. Nunca imprime ni devuelve valores de posibles secretos.
    """
    base = Path(raiz) if raiz is not None else _RAIZ
    fallos: list[str] = []

    for rel in ARCHIVOS_REQUERIDOS:
        ruta = base / rel
        if not ruta.is_file():
            fallos.append(f"Falta archivo obligatorio de memoria: {rel}")

    for rel in CARPETAS_REQUERIDAS:
        ruta = base / rel
        if not ruta.is_dir():
            fallos.append(f"Falta carpeta obligatoria de memoria: {rel}/")

    ruta_indice = base / "docs/memoria/INDICE.md"
    if ruta_indice.is_file():
        lineas_indice = _contar_lineas(ruta_indice)
        if lineas_indice > MAX_LINEAS_INDICE:
            fallos.append(
                f"docs/memoria/INDICE.md supera el tope de {MAX_LINEAS_INDICE} lineas "
                f"({lineas_indice} lineas)"
            )

    ruta_agents = base / "AGENTS.md"
    if ruta_agents.is_file():
        lineas_agents = _contar_lineas(ruta_agents)
        if lineas_agents > MAX_LINEAS_AGENTS:
            fallos.append(
                f"AGENTS.md supera el tope de {MAX_LINEAS_AGENTS} lineas ({lineas_agents} lineas)"
            )

    ruta_decisiones = base / "docs/memoria/decisiones.md"
    if ruta_decisiones.is_file():
        texto_dec = ruta_decisiones.read_text(encoding="utf-8")
        for tipo in TIPOS_DECISION_REQUERIDOS:
            if tipo not in texto_dec:
                fallos.append(f"docs/memoria/decisiones.md debe incluir al menos una entrada {tipo}")
        fallos.extend(_revisar_reglas_decisiones(texto_dec, "docs/memoria/decisiones.md"))

    dir_memoria = base / "docs/memoria"
    if dir_memoria.is_dir():
        for archivo in sorted(dir_memoria.rglob("*")):
            if archivo.is_file():
                rel = archivo.relative_to(base).as_posix()
                fallos.extend(_revisar_archivo_memoria(archivo, rel))

    return (len(fallos) == 0), fallos


def main(argv: list[str] | None = None) -> int:
    habilitar_utf8()
    parser = argparse.ArgumentParser(
        description="Verifica estructura, limites y seguridad de la memoria persistente (Modo Nexo)."
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Verifica la memoria persistente y sale con 0 si pasa o 1 si falla.",
    )
    parser.add_argument(
        "--raiz",
        default=None,
        help="Ruta raiz alternativa del repositorio (opcional, para pruebas).",
    )
    args = parser.parse_args(argv)

    raiz = Path(args.raiz) if args.raiz else _RAIZ
    ok, fallos = verificar_memoria(raiz)
    if not ok:
        print("MEMORIA CHECK FALLO:")
        for fallo in fallos:
            print(f" - {fallo}")
        return 1

    lineas_indice = _contar_lineas(raiz / "docs/memoria/INDICE.md")
    lineas_agents = _contar_lineas(raiz / "AGENTS.md")
    print(
        f"Memoria OK (INDICE.md={lineas_indice}/{MAX_LINEAS_INDICE} lineas, "
        f"AGENTS.md={lineas_agents}/{MAX_LINEAS_AGENTS} lineas)."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
