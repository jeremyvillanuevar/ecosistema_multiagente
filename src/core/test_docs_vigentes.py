"""S2.17: documentacion vigente (H-8, H-10 y H-18 del informe de auditoria).

Solo lectura de los `.md` rastreados por git: sin red y sin abrir `.env`.
  a) Ningun `SKILL.md`/`FINOPS.md`/`PROTOCOLOS_OPERATIVOS.md` escribe a mano una letra
     de unidad `X:\\` (la zona de genealogia se resuelve por `GENEALOGIA_ROOT` en `.env`).
  b) `PROTOCOLOS_OPERATIVOS.md` y los `SKILL.md` de rol no ordenan herramientas que no
     existen en el repositorio (`team_task`, `team_mission_log`, `CONTEXTO.md`).
  c) Las menciones de la via prohibida de despacho en los `SKILL.md` siguen siendo
     prohibiciones: el runtime de equipos hereda el modelo del padre.
  d) `ESTADO_PROYECTO.md` cubre el roadmap de la semana 2 (S2.11-S2.17).
"""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

_RAIZ = Path(__file__).resolve().parents[2]

# Literales armados por partes: este archivo no debe autodetectarse como infractor.
_HERRAMIENTAS_INEXISTENTES = ("team_" + "task", "team_" + "mission_log", "CONTEXTO" + ".md")
_VIA_PROHIBIDA = "team_run" + "_task"
_UNIDAD = re.compile(r"[A-Za-z]:\\")

# Unico ejemplo generico que ya existia: el skill del arquitecto pide migrar a una ruta
# local `C:\` si el proyecto corre desde red o nube (no es ruta de datos ni personal).
_UNIDAD_PERMITIDA = ("una ruta local `C:" + "\\`",)

_PROTOCOLOS = "shared/PROTOCOLOS_OPERATIVOS.md"
_ESTADO = "shared/ESTADO_PROYECTO.md"


def _rastreados() -> list[str]:
    """`.md` rastreados por git (rutas relativas con `/`)."""
    if shutil.which("git") is None:
        pytest.skip("git no disponible: no se pueden listar los .md rastreados")
    proc = subprocess.run(
        ["git", "ls-files", "*.md"],
        cwd=_RAIZ,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    if proc.returncode != 0:
        pytest.skip("git ls-files fallo (¿no es un repositorio git?)")
    return [linea for linea in proc.stdout.replace("\r\n", "\n").split("\n") if linea]


def _leer(ruta: str) -> str:
    return (_RAIZ / ruta).read_text(encoding="utf-8")


def _vigilados() -> list[str]:
    """`SKILL.md`, `FINOPS.md` y `PROTOCOLOS_OPERATIVOS.md` rastreados."""
    return [
        ruta
        for ruta in _rastreados()
        if ruta.endswith(("/SKILL.md", "/FINOPS.md")) or ruta == _PROTOCOLOS
    ]


def _skills_de_rol() -> list[str]:
    """`src/skills/<rol>/SKILL.md`: se cargan como system prompt de cada rol."""
    return [ruta for ruta in _rastreados() if ruta.startswith("src/skills/") and ruta.endswith("/SKILL.md")]


def test_hay_documentos_vigilados():
    assert _vigilados(), "ningun SKILL.md/FINOPS.md/PROTOCOLOS_OPERATIVOS.md rastreado: la prueba no vigila nada"
    assert _skills_de_rol(), "ningun SKILL.md de rol rastreado: la prueba no vigila nada"


def test_ningun_documento_escribe_una_letra_de_unidad_a_mano():
    infractores = []
    for ruta in _vigilados():
        for numero, linea in enumerate(_leer(ruta).splitlines(), start=1):
            if _UNIDAD.search(linea) and not any(permitido in linea for permitido in _UNIDAD_PERMITIDA):
                infractores.append(f"{ruta}:{numero}")
    assert not infractores, (
        "Rutas de unidad escritas a mano (usar la zona de genealogia definida en "
        "GENEALOGIA_ROOT (.env)):\n" + "\n".join(infractores)
    )


def test_protocolos_y_skills_de_rol_no_ordenan_herramientas_inexistentes():
    infractores = []
    for ruta in [_PROTOCOLOS, *_skills_de_rol()]:
        texto = _leer(ruta)
        for cadena in _HERRAMIENTAS_INEXISTENTES:
            if cadena in texto:
                infractores.append(f"{ruta}: {cadena}")
    assert not infractores, (
        "Documentos que mandan herramientas inexistentes en el repositorio:\n" + "\n".join(infractores)
    )


def test_team_run_task_en_skills_sigue_siendo_prohibicion():
    infractores = []
    for ruta in [r for r in _rastreados() if r.endswith("/SKILL.md")]:
        for numero, linea in enumerate(_leer(ruta).splitlines(), start=1):
            if _VIA_PROHIBIDA in linea and "PROHIBIDO" not in linea:
                infractores.append(f"{ruta}:{numero}")
    assert not infractores, (
        "SKILL.md que ordenan despachar con el runtime de equipos (hereda el modelo del "
        "padre; usar `python -m src.core.delegacion --agent <rol>`):\n" + "\n".join(infractores)
    )


def test_estado_proyecto_cubre_la_semana_2():
    texto = _leer(_ESTADO)
    faltan = [hito for hito in ("S2.11", "S2.17") if hito not in texto]
    assert not faltan, f"{_ESTADO} no menciona el roadmap: {', '.join(faltan)}"
