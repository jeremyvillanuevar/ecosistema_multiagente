"""Pruebas de los 5 skills portados, del rol `investigador-genealogia` y privacidad.

Reutiliza los patrones de privacidad de `test_admin_genealogia.py` sin escribir
literales de apellidos familiares reales en este archivo.
"""

from __future__ import annotations

import json
import unicodedata
from pathlib import Path

import pytest

from src.core.gen_indice_docs import _parsear_ficha, _validar_ficha
from src.systems.genealogia.test_admin_genealogia import _PATRONES_PROHIBIDOS

_RAIZ_REPO = Path(__file__).resolve().parents[3]
_DIR_GEN = Path(__file__).resolve().parent
_DIR_SKILLS = _DIR_GEN / "skills"
_DIR_ROLES = _DIR_GEN / "roles"
_DIR_GUARDRAILS = _RAIZ_REPO / "src" / "core" / "config_guardrails_llm.json"

_SKILLS_ESPERADOS: dict[Path, tuple[str, ...]] = {
    _DIR_SKILLS / "gobierno-genealogia-drive.md": (
        "GENEALOGIA_DIR",
        "GENEALOGIA_REPO_DIR",
        "AGENTS.md",
        "INDICE.md",
        "INDICE_PERSONAS.txt",
        "MANIFIESTO_FUENTES.json",
        "decisiones.md",
        "Antiguo/",
        "BACKLOG_MAESTRO.csv",
        "Nivel 1",
        "Nivel 2",
        "MAX_PATH",
        "RESN privacy",
        "publicable: false",
        "append-only",
    ),
    _DIR_SKILLS / "investigacion-genealogia-brick-walls.md": (
        "Paso 1",
        "Paso 2",
        "Paso 3",
        "Paso 4",
        "Paso 5",
        "Paso 6",
        "Club FAN",
        "Evidencia negativa",
        "FamilySearch",
    ),
    _DIR_SKILLS / "transcripcion-actas-autoauditoria.md": (
        "Paso 1",
        "Paso 2",
        "Paso 3",
        "Paso 4",
        "Paso 5",
        "few-shot",
        "[ilegible]",
        "[roto]",
        "Dudas pendientes",
    ),
    _DIR_SKILLS / "identificacion-fotos-antiguas.md": (
        "Paso 1",
        "Paso 2",
        "Paso 3",
        "Paso 4",
        "Paso 5",
        "Observacion",
        "Interpretacion",
        "Nivel de confianza",
        "800 px",
        "publicable: false",
    ),
    _RAIZ_REPO / "docs" / "skills_portados" / "revisar-google-sheet-via-csv.md": (
        "CSV",
        "5 filas",
        "30 filas",
        "Python",
        "formulas",
    ),
}

_INVESTIGADOR_MD = _DIR_ROLES / "investigador-genealogia.md"
_PERFILES_EXAMPLE = _DIR_ROLES / "perfiles.example.json"
_INVESTIGADOR_SSOT = _DIR_ROLES / "investigador-genealogia_ssot_propuesto.json"
_ADMIN_MD = _DIR_ROLES / "admin-genealogia.md"
_PROPUESTA_SKILLOPT = (
    _RAIZ_REPO / "docs" / "propuestas" / "skillopt_arquitecto_ecosistema_finops_higiene.md"
)

_ARCHIVOS_PRIVACIDAD = (
    *tuple(_SKILLS_ESPERADOS.keys()),
    _INVESTIGADOR_MD,
    _PERFILES_EXAMPLE,
    _INVESTIGADOR_SSOT,
    _ADMIN_MD,
    _PROPUESTA_SKILLOPT,
    Path(__file__).resolve(),
)


def _sin_tildes(texto: str) -> str:
    descompuesto = unicodedata.normalize("NFKD", texto)
    return "".join(c for c in descompuesto if not unicodedata.combining(c))


def _texto(ruta: Path) -> str:
    return ruta.read_text(encoding="utf-8")


# --- Skills portados -----------------------------------------------------------


@pytest.mark.parametrize("ruta", list(_SKILLS_ESPERADOS.keys()), ids=lambda p: p.name)
def test_skill_existe_con_ficha_valida_y_secciones(ruta: Path):
    assert ruta.is_file(), f"Falta el skill {ruta}"
    contenido = _texto(ruta)
    datos, error = _parsear_ficha(contenido)
    assert error is None, f"{ruta.name}: {error}"
    assert datos is not None, f"{ruta.name}: debe empezar con ficha YAML (---)"
    assert _validar_ficha(datos, set()) == [], f"{ruta.name}: ficha invalida"
    assert datos["tipo"] == "referencia"
    assert datos["estado"] == "vigente"

    normalizado = _sin_tildes(contenido).lower()
    for termino in _SKILLS_ESPERADOS[ruta]:
        assert _sin_tildes(termino).lower() in normalizado, (
            f"{ruta.name}: falta termino requerido {termino!r}"
        )


# --- Rol investigador-genealogia y propuesta SkillOpt --------------------------


def test_investigador_playbook_valido():
    assert _INVESTIGADOR_MD.is_file()
    contenido = _texto(_INVESTIGADOR_MD)
    datos, error = _parsear_ficha(contenido)
    assert error is None, error
    assert datos is not None
    assert _validar_ficha(datos, set()) == []
    assert datos["tipo"] == "norma"
    assert datos["estado"] == "vigente"

    for termino in (
        "--perfil",
        "config_perfiles.json",
        "rama_csv",
        "Bitacora_y_Pendientes/<perfil>/",
        "Por_confirmar/<perfil>/",
        "admin-genealogia",
        "gobierno-genealogia-drive.md",
        "investigacion-genealogia-brick-walls.md",
        "transcripcion-actas-autoauditoria.md",
        "identificacion-fotos-antiguas.md",
    ):
        assert termino in contenido, f"investigador-genealogia.md: falta {termino!r}"


def test_perfiles_example_json_valido():
    assert _PERFILES_EXAMPLE.is_file()
    datos = json.loads(_texto(_PERFILES_EXAMPLE))
    assert "config_perfiles.json" in datos.get("_nota", "")
    perfiles = datos.get("perfiles", {})
    assert set(perfiles.keys()) == {"rama_a", "rama_b"}
    for nombre, perfil in perfiles.items():
        for clave in ("alias", "rama_csv", "parejas", "guia_localidades", "notas"):
            assert clave in perfil, f"perfil {nombre}: falta clave {clave!r}"
        assert isinstance(perfil["parejas"], list) and perfil["parejas"]


def test_investigador_ssot_propuesto_valido():
    assert _INVESTIGADOR_SSOT.is_file()
    datos = json.loads(_texto(_INVESTIGADOR_SSOT))
    assert set(datos) == {"_nota", "investigador-genealogia"}
    for fragmento in ("NO APLICADA", "arquitecto-ecosistema", "--sellar", "SKILL.md"):
        assert fragmento in datos["_nota"]
    entrada = datos["investigador-genealogia"]
    assert entrada["provider"] == "openrouter"
    assert entrada["model"] == "@preset/ejecutor-cohere-fp8"
    assert entrada["prioridad"] == "mid"
    assert entrada["enrutable"] is True
    assert entrada["descripcion"].strip()
    ejemplos = entrada["ejemplos"]
    assert 6 <= len(ejemplos) <= 8
    assert all(isinstance(e, str) and e.strip() for e in ejemplos)
    assert len(set(ejemplos)) == len(ejemplos)
    allowlist = json.loads(_texto(_DIR_GUARDRAILS))["modelos"]
    assert allowlist.get(entrada["model"]) == entrada["provider"]


def test_propuesta_skillopt_valida():
    assert _PROPUESTA_SKILLOPT.is_file()
    contenido = _texto(_PROPUESTA_SKILLOPT)
    datos, error = _parsear_ficha(contenido)
    assert error is None, error
    assert datos is not None
    assert _validar_ficha(datos, set()) == []
    assert datos["tipo"] == "propuesta"
    assert datos["estado"] == "vigente"
    normalizado = _sin_tildes(contenido).lower()
    for termino in ("finops", "csv", "backlog", "lista maestra", "skillopt"):
        assert termino in normalizado, f"propuesta SkillOpt: falta {termino!r}"


# --- Escaneo estricto de privacidad --------------------------------------------


@pytest.mark.parametrize("ruta", _ARCHIVOS_PRIVACIDAD, ids=lambda p: p.name)
def test_sin_filtraciones_de_privacidad(ruta: Path):
    texto = _texto(ruta)
    hallazgos = [p.pattern for p in _PATRONES_PROHIBIDOS if p.search(texto)]
    assert hallazgos == [], f"{ruta.name}: patrones prohibidos detectados {hallazgos}"
