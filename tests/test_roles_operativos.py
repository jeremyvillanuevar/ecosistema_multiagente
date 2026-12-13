"""Pruebas del mapa de nombres operativos y de las skills por rol (encargo 12, pasos A y C).

Solo leen archivos: sin red, sin base de datos y sin ejecutar la CLI.
"""

from __future__ import annotations

import json
from pathlib import Path

from src.core.delegacion import resolver_modelo_rol

RAIZ = Path(__file__).resolve().parents[1]
ROLES_OPERATIVOS = RAIZ / "src" / "core" / "roles_operativos.json"
CONFIG_ROLES = RAIZ / "src" / "core" / "config_roles_modelos.json"
SKILLS_ROL = RAIZ / "src" / "skills"
SKILLS_ESPECIALISTA = RAIZ / ".cline" / "skills"

# Mapa aprobado por Jeremy el 9-dic-2026, en el orden de la tabla del encargo.
NOMBRES = [
    "despachador",
    "arquitecto-ecosistema",
    "programador",
    "documentador",
    "investigador-ia",
    "control-costos",
    "consulta-genealogia",
    "asistente-escritorio",
]


def _roles() -> dict:
    return json.loads(ROLES_OPERATIVOS.read_text(encoding="utf-8"))["roles"]


def _roles_ssot() -> dict:
    return json.loads(CONFIG_ROLES.read_text(encoding="utf-8"))["roles"]


def test_hay_exactamente_los_ocho_nombres_operativos():
    assert list(_roles()) == NOMBRES


def test_cada_id_ssot_existe_con_su_skill_y_no_se_repite():
    roles = _roles()
    ssot = _roles_ssot()
    for nombre, entrada in roles.items():
        id_ssot = entrada["id_ssot"]
        assert id_ssot in ssot, f"{nombre}: id_ssot '{id_ssot}' no esta en config_roles_modelos.json"
        skill = SKILLS_ROL / id_ssot / "SKILL.md"
        assert skill.is_file(), f"{nombre}: falta src/skills/{id_ssot}/SKILL.md"
    ids = [entrada["id_ssot"] for entrada in roles.values()]
    assert len(ids) == len(set(ids)), f"dos nombres operativos apuntan al mismo id del SSOT: {ids}"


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


def test_consulta_genealogia_apunta_a_rol_genealogia_sin_cambiar_su_modelo():
    entrada = _roles()["consulta-genealogia"]
    assert entrada["id_ssot"] == "rol-genealogia"
    rol_ssot = _roles_ssot()["rol-genealogia"]
    assert resolver_modelo_rol("rol-genealogia") == (
        rol_ssot["provider"],
        rol_ssot["model"],
        rol_ssot.get("prioridad", "mid"),
    )
