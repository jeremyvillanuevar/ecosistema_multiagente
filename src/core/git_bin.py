"""Resolucion del binario `git` por RUTA, no por PATH (P2 del encargo 26-dic-2026).

Motivacion medida: en la sesion del 26-dic `Get-Command git` fallaba aunque el binario
existia en `C:\\Program Files\\Git\\cmd\\git.exe`. Cada modulo que llamaba `["git", ...]`
degradaba en silencio o caia a un recorrido `rglob("*")` que escaneaba `.venv/` y `logs/`
(falso positivo en `logs/fs_js_lite_readme.md:655` y `gen_indice_docs --check` en rc 1).

Responsabilidad unica: decir DONDE esta `git`. No ejecuta nada, no escribe, no lee `.env`.

Regla dura: NUNCA se hardcodea la letra de unidad. Las rutas conocidas de Windows se
derivan de `%ProgramFiles%`, `%ProgramFiles(x86)%`, `%ProgramW6432%` y `%LOCALAPPDATA%`,
que es el mismo patron que ya usa `src/core/roles_repo.encontrar_agy` para `agy`.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

# Mensaje unico (y accionable) para todo el que se quede sin `git`. Nunca incluye el PATH
# completo ni variables de entorno: solo los nombres de las carpetas conocidas.
MENSAJE_SIN_GIT = (
    "no se encontro 'git': ni en PATH ni en las rutas conocidas de Windows "
    "(%ProgramFiles%\\Git\\cmd\\git.exe, %ProgramFiles(x86)%\\Git\\cmd\\git.exe, "
    "%LOCALAPPDATA%\\Programs\\Git\\cmd\\git.exe). Instala Git o agrega su carpeta al PATH."
)

# Subrutas conocidas bajo cada variable de entorno de Windows (jamas una letra de unidad).
_SUBRUTAS_CONOCIDAS = (
    ("ProgramFiles", ("Git", "cmd", "git.exe")),
    ("ProgramW6432", ("Git", "cmd", "git.exe")),
    ("ProgramFiles(x86)", ("Git", "cmd", "git.exe")),
    ("LOCALAPPDATA", ("Programs", "Git", "cmd", "git.exe")),
)


def candidatos_windows() -> list[Path]:
    """Rutas candidatas de `git.exe` derivadas de las variables de entorno de Windows.

    Devuelve solo las que se pueden construir (si una variable no esta definida, se omite).
    """
    candidatos: list[Path] = []
    for variable, subruta in _SUBRUTAS_CONOCIDAS:
        base = os.environ.get(variable)
        if not base:
            continue
        candidatos.append(Path(base).joinpath(*subruta))
    return candidatos


def ruta_git() -> str | None:
    """Ruta absoluta del ejecutable `git`, o `None` si no se resuelve.

    Orden: PATH (`shutil.which`) y, en Windows, las rutas conocidas derivadas del entorno.
    Devolver `None` es un resultado legitimo: cada consumidor decide si falla cerrado
    (`audit_secrets`, `gen_indice_docs`, `clon`) o si avisa y degrada (`archivo_despachos`).
    """
    hallado = shutil.which("git")
    if hallado:
        return hallado
    if os.name == "nt":
        for candidato in candidatos_windows():
            if candidato.is_file():
                return str(candidato)
    return None


def comando_git(*args: str, binario: str | None = None) -> list[str]:
    """Lista de argumentos `[<git>, *args]` usando la ruta resuelta.

    Lanza `FileNotFoundError` con `MENSAJE_SIN_GIT` si no hay `git`: es la via fail-closed
    para quien no puede seguir sin el (auditoria de secretos, indice de docs, clon).
    """
    ejecutable = binario or ruta_git()
    if not ejecutable:
        raise FileNotFoundError(MENSAJE_SIN_GIT)
    return [ejecutable, *args]
