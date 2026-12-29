"""Politica de ramas (una rama por sesion) verificable en el cierre de cada encargo.

Hecho medido (encargo `skillopt_ramas`, 26-dic-2026): con dos sesiones de Cline sobre el MISMO
arbol, una rama por tarea fracasa. Las ramas `feat/admin-genealogia` y
`feat/enrutamiento-validacion-usuario` desaparecieron (otra sesion las renombro/limpio a
`PER1`) y `a55b004` acabo mezclando dos trabajos distintos. El recurso que se pisa no es la
rama: es el **arbol de trabajo**. Por eso la politica es una rama por SESION en su propio
`git worktree`, y este modulo comprueba lo unico que se puede comprobar desde una sesion:

1. La rama actual no es la congelada (`semana2` no se toca desde esta PC).
2. El nombre sigue el patron permitido: `main`, `PER1` o `sesion/<slug>`.
3. El arbol esta limpio: un encargo no se cierra con cambios sin commitear (precondicion del
   siguiente, que es lo que produce el "pisarnos").

No decide nada por si solo: es la compuerta que el cierre del encargo corre antes de publicar.
La doctrina completa vive en `docs/POLITICA_RAMAS.md`.

Uso:
    python -m src.core.politica_ramas --check
    python -m src.core.politica_ramas --rama
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from src.core.consola import habilitar_utf8

RAIZ_REPO = Path(__file__).resolve().parents[2]

# Ramas de integracion: `main` es la principal (entrega) y `PER1` la linea de esta PC.
RAMAS_INTEGRACION = ("main", "PER1")
# Rama historica congelada desde esta PC: no se trabaja, no se publica, no se mergea aqui.
RAMA_CONGELADA = "semana2"
PATRON_SESION = re.compile(r"^sesion/[a-z0-9][a-z0-9._-]*$")
ENV_GIT = "ECOSISTEMA_GIT_BIN"
_GIT_CANDIDATOS = (
    "C:/Program Files/Git/cmd/git.exe",
    "C:/Program Files (x86)/Git/cmd/git.exe",
    "/usr/bin/git",
    "/usr/local/bin/git",
)
MAX_CAMBIOS_LISTADOS = 20


class ErrorGit(RuntimeError):
    """git no disponible o fallo al consultar el estado del repositorio."""


def resolver_git(entorno: dict[str, str] | None = None) -> str | None:
    """Localiza el ejecutable de git (env, PATH y rutas de instalacion conocidas)."""
    env = os.environ if entorno is None else entorno
    propio = str(env.get(ENV_GIT) or "").strip()
    if propio and Path(propio).is_file():
        return propio
    en_path = shutil.which("git")
    if en_path:
        return en_path
    for candidato in _GIT_CANDIDATOS:
        if Path(candidato).is_file():
            return candidato
    return None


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
    if not actual:
        return ["no se pudo determinar la rama actual (HEAD desacoplado o git sin salida)"]
    if actual == RAMA_CONGELADA:
        return [
            (
                f"la rama '{RAMA_CONGELADA}' esta congelada desde esta PC: no se trabaja, no se "
                "publica ni se mergea en ella; usa PER1 o una rama 'sesion/<slug>'"
            )
        ]
    if actual in RAMAS_INTEGRACION or PATRON_SESION.match(actual):
        return []
    return [
        (
            f"la rama '{actual}' no sigue el patron de la politica: usa "
            f"{' / '.join(RAMAS_INTEGRACION)} o 'sesion/<slug>' (una rama por sesion, no por tarea)"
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
