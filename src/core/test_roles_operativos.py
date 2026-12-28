"""Pruebas del mapa de roles definitivos y de las skills por rol (encargo 14, S2.10).

Solo leen archivos: sin red, sin base de datos y sin ejecutar la CLI.
"""

from __future__ import annotations

import json
from pathlib import Path

from src.core.delegacion import resolver_modelo_rol

RAIZ = Path(__file__).resolve().parents[2]
ROLES_OPERATIVOS = RAIZ / "src" / "core" / "roles_operativos.json"
CONFIG_ROLES = RAIZ / "src" / "core" / "config_roles_modelos.json"
SKILLS_ROL = RAIZ / "src" / "skills"
SKILLS_ESPECIALISTA = RAIZ / ".cline" / "skills"

# Mapa aprobado por Jeremy el 9-dic-2026 (aplicado el 12-dic; asistente-escritorio retirado en S2.40;
# admin-genealogia dado de alta en el SSOT por la via autorizada de arquitecto-ecosistema;
# investigador-genealogia dado de alta el 27-dic-2026 por la misma via: 8 -> 9 roles).
NOMBRES = [
    "despachador",
    "arquitecto-ecosistema",
    "programador",
    "documentador",
    "investigador-ia",
    "control-costos",
    "consulta-genealogia",
    "admin-genealogia",
    "investigador-genealogia",
]

PRESET = "@preset/ejecutor-cohere-fp8"
# Los nueve roles del mapa declaran el preset (ADR-001: el preset es el modelo de ejecucion
# unico del ecosistema; la excepcion de genealogia se cerro el 26-dic-2026).
ROLES_PRESET = [
    "despachador",
    "arquitecto-ecosistema",
    "programador",
    "documentador",
    "investigador-ia",
    "control-costos",
    "consulta-genealogia",
    "admin-genealogia",
    "investigador-genealogia",
]


def _roles() -> dict:
    return json.loads(ROLES_OPERATIVOS.read_text(encoding="utf-8"))["roles"]


def _alias() -> dict:
    return json.loads(ROLES_OPERATIVOS.read_text(encoding="utf-8")).get("alias_legados", {})


def _roles_ssot() -> dict:
    return json.loads(CONFIG_ROLES.read_text(encoding="utf-8"))["roles"]


def test_hay_exactamente_los_nueve_roles_definitivos():
    assert list(_roles()) == NOMBRES


def test_claves_de_roles_operativos_son_exactamente_las_del_ssot():
    assert set(_roles()) == set(_roles_ssot())


def test_cada_rol_tiene_su_skill_en_src_skills():
    for nombre in _roles():
        skill = SKILLS_ROL / nombre / "SKILL.md"
        assert skill.is_file(), f"{nombre}: falta src/skills/{nombre}/SKILL.md"


def test_cada_skill_listada_existe_en_cline_skills():
    for nombre, entrada in _roles().items():
        for skill in entrada.get("skills", []):
            ruta = SKILLS_ESPECIALISTA / skill / "SKILL.md"
            assert ruta.is_file(), (
                f"{nombre}: la skill '{skill}' no existe (falta .cline/skills/{skill}/SKILL.md)"
            )


def test_cada_rol_tiene_al_menos_una_skill_y_ninguna_repetida():
    for nombre, entrada in _roles().items():
        skills = entrada.get("skills", [])
        assert skills, f"{nombre}: debe declarar al menos una skill de .cline/skills/"
        assert len(skills) == len(set(skills)), f"{nombre}: tiene skills repetidas: {skills}"


def test_cada_alias_legado_apunta_a_una_clave_del_ssot():
    ssot = set(_roles_ssot())
    for viejo, nuevo in _alias().items():
        assert nuevo in ssot, f"alias '{viejo}' apunta a '{nuevo}', ausente del SSOT"
        assert viejo not in ssot, f"alias '{viejo}' no deberia ser una clave del SSOT"
    # Los ids viejos de la flota anterior quedan cubiertos.
    assert "rol-auditor-max" in _alias()
    assert _alias()["rol-auditor-max"] == "arquitecto-ecosistema"


def test_consulta_genealogia_usa_el_preset():
    rol_ssot = _roles_ssot()["consulta-genealogia"]
    assert resolver_modelo_rol("consulta-genealogia") == (
        rol_ssot["provider"],
        rol_ssot["model"],
        rol_ssot.get("prioridad", "mid"),
    )
    assert rol_ssot["provider"] == "openrouter"
    assert rol_ssot["model"] == PRESET


def test_los_ocho_roles_del_mapa_usan_el_preset():
    for nombre in ROLES_PRESET:
        provider, model, _prioridad = resolver_modelo_rol(nombre)
        assert (provider, model) == ("openrouter", PRESET), f"{nombre} -> {provider}/{model}"

