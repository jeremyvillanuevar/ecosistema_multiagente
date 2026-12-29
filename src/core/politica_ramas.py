"""Politica de ramas por PC verificable en el cierre de cada encargo.

Decidida por Jeremy el 29-dic-2026: cada PC trabaja en su propia rama con el nombre corto de la
PC en mayusculas (`YOSI`, `PER0`, o cualquier `^[A-Z][A-Z0-9]{1,15}$`). `main` es la unica rama
principal (solo entra por PR con CI en verde y `gh pr merge --merge`, sin borrar ramas). Las ramas
`semana2`, `PER1` y `version-unificada` son historicas: no se trabaja ni se publica en ellas, pero
no se borran. Las ramas `sesion/<slug>` en worktree siguen como aislamiento opcional dentro de una
PC, creadas desde la rama de la PC y mergeadas a ella.

Este modulo comprueba lo verificable localmente:

1. La rama actual no es una rama historica (`semana2`, `PER1`, `version-unificada`).
2. El nombre sigue el patron permitido: `main`, rama de PC (`YOSI`, `PER0`, o nombre corto
   en mayusculas) o `sesion/<slug>`.
3. El arbol esta limpio: un encargo no se cierra con cambios sin commitear.

No decide nada por si solo: es la compuerta que el cierre del encargo corre antes de publicar.
La doctrina completa vive en `docs/POLITICA_RAMAS.md`.

Uso:
    python -m src.core.politica_ramas --check
    python -m src.core.politica_ramas --rama
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path

from src.core import git_bin
from src.core.consola import habilitar_utf8

RAIZ_REPO = Path(__file__).resolve().parents[2]

# Ramas de integracion: `main` es la unica rama principal; cada PC tiene su rama corta en mayusculas.
RAMAS_INTEGRACION = ("main", "YOSI", "PER0")
# Ramas historicas: no se trabaja, no se publica ni se mergea en ellas, pero no se borran.
RAMAS_HISTORICAS = ("semana2", "PER1", "version-unificada")
# Patron para el nombre corto de una PC nueva (p. ej. YOSI, PER0, OFICINA2).
PATRON_PC = re.compile(r"^[A-Z][A-Z0-9]{1,15}$")
PATRON_SESION = re.compile(r"^sesion/[a-z0-9][a-z0-9._-]*$")
ENV_GIT = git_bin.ENV_GIT
MAX_CAMBIOS_LISTADOS = 20


class ErrorGit(RuntimeError):
    """git no disponible o fallo al consultar el estado del repositorio."""


def resolver_git(entorno: Mapping[str, str] | None = None) -> str | None:
    """Localiza el ejecutable de git delegando en `src.core.git_bin.ruta_git`."""
    return git_bin.ruta_git(entorno=entorno)


def _git(args: list[str], *, git: str | None = None, raiz: Path | None = None) -> str:
    """Ejecuta `git <args>` en la raiz del repo y devuelve la salida (sin red)."""
    binario = git or resolver_git()
    if not binario:
        raise ErrorGit(
            "git no disponible: define ECOSISTEMA_GIT_BIN o instala git fuera del PATH actual."
        )
    try:
        completado = subprocess.run(
            [binario, *args],
            cwd=str(raiz or RAIZ_REPO),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except OSError as exc:
        raise ErrorGit(f"no se pudo ejecutar git: {exc}") from exc
    if completado.returncode != 0:
        detalle = (completado.stderr or completado.stdout or "").strip()[:200]
        raise ErrorGit(f"git {' '.join(args)} fallo (rc={completado.returncode}): {detalle}")
    return completado.stdout


def leer_rama(*, git: str | None = None, raiz: Path | None = None) -> str:
    """Nombre de la rama actual (`HEAD` si esta desacoplado)."""
    return _git(["rev-parse", "--abbrev-ref", "HEAD"], git=git, raiz=raiz).strip()


def leer_arbol(*, git: str | None = None, raiz: Path | None = None) -> str:
    """Salida de `git status --porcelain` (una linea por cambio, sin valores sensibles)."""
    return _git(["status", "--porcelain"], git=git, raiz=raiz)


def evaluar_nombre(rama: str) -> list[str]:
    """Fallos del nombre/estado de la rama (vacio = cumple la politica)."""
    actual = str(rama or "").strip()
    if not actual or actual == "HEAD":
        return ["no se pudo determinar la rama actual (HEAD desacoplado o git sin salida)"]
    if actual in RAMAS_HISTORICAS:
        return [
            (
                f"la rama '{actual}' es historica: no se trabaja, no se publica ni se mergea "
                "en ella; usa la rama de tu PC (YOSI, PER0 o nombre corto en mayusculas) o "
                "'sesion/<slug>'"
            )
        ]
    if actual in RAMAS_INTEGRACION or PATRON_PC.match(actual) or PATRON_SESION.match(actual):
        return []
    return [
        (
            f"la rama '{actual}' no sigue el patron de la politica: usa 'main', una rama de PC "
            "(YOSI, PER0 o ^[A-Z][A-Z0-9]{1,15}$) o 'sesion/<slug>'"
        )
    ]


def evaluar_arbol(porcelana: str) -> list[str]:
    """Fallos del arbol de trabajo: debe estar limpio al cerrar el encargo."""
    cambios = [linea.rstrip() for linea in str(porcelana or "").splitlines() if linea.strip()]
    if not cambios:
        return []
    mostrados = cambios[:MAX_CAMBIOS_LISTADOS]
    rutas = [
        (linea[3:].strip() if len(linea) > 3 else linea.strip()).replace("\\", "/")
        for linea in mostrados
    ]
    sufijo = ""
    if len(cambios) > MAX_CAMBIOS_LISTADOS:
        sufijo = f" (+{len(cambios) - len(mostrados)} mas)"
    return [
        f"el arbol tiene {len(cambios)} cambio(s) sin commitear{sufijo}: "
        + ", ".join(rutas)
        + "; commitea lo tuyo por nombre antes de cerrar (y no dejes trabajo de otra sesion)"
    ]


def verificar(
    *,
    rama: str | None = None,
    porcelana: str | None = None,
    git: str | None = None,
    raiz: Path | None = None,
) -> dict:
    """Verifica la politica de ramas; devuelve `{ok, rama, cambios, fallos}` (nunca lanza)."""
    fallos: list[str] = []
    actual = rama
    if actual is None:
        try:
            actual = leer_rama(git=git, raiz=raiz)
        except ErrorGit as exc:
            return {"ok": False, "rama": None, "cambios": None, "fallos": [str(exc)]}
    fallos.extend(evaluar_nombre(actual))

    cambios = porcelana
    if cambios is None:
        try:
            cambios = leer_arbol(git=git, raiz=raiz)
        except ErrorGit as exc:
            fallos.append(str(exc))
            cambios = ""
    fallos.extend(evaluar_arbol(cambios))
    return {
        "ok": not fallos,
        "rama": actual,
        "cambios": len([ln for ln in str(cambios or "").splitlines() if ln.strip()]),
        "fallos": fallos,
    }


def main(argv=None) -> int:
    habilitar_utf8()
    parser = argparse.ArgumentParser(
        prog="python -m src.core.politica_ramas",
        description="Verifica la politica de ramas (una rama por sesion) y el arbol limpio.",
    )
    grupo = parser.add_mutually_exclusive_group(required=True)
    grupo.add_argument("--check", action="store_true", help="Verifica (exit 2 si falla).")
    grupo.add_argument("--rama", action="store_true", help="Imprime la rama actual.")
    parser.add_argument("--json", action="store_true", help="Salida JSON.")
    args = parser.parse_args(argv)

    if args.rama:
        try:
            print(leer_rama())
        except ErrorGit as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 2
        return 0

    resultado = verificar()
    if args.json:
        print(json.dumps(resultado, ensure_ascii=False, indent=2))
    elif resultado["ok"]:
        print(f"Politica de ramas OK (rama '{resultado['rama']}', arbol limpio).")
    else:
        print("POLITICA DE RAMAS INCUMPLIDA:")
        for fallo in resultado["fallos"]:
            print(f" - {fallo}")
    return 0 if resultado["ok"] else 2


if __name__ == "__main__":
    sys.exit(main())
