"""Test de gobernanza del circuito de localizacion del GEDCOM (SSOT).

Regla de arquitectura (arquitecto-ecosistema, 14-nov-2026):
    La raiz del corpus genealogico se resuelve SOLO desde la variable de entorno
    GENEALOGIA_ROOT (.env). Prohibido hardcodear unidades de disco en codigo o
    documentacion, y prohibida la ruta relativa `../Genealogia_Villanueva/...`
    (apunta a una carpeta inexistente: verificado 14-nov-2026).

Estos tests son el candado de regresion del incidente session_1796575531144_tdfnn.
"""

import re
from pathlib import Path

import pytest

from src.systems.genealogia.config import (
    NOMBRE_GEDCOM,
    VARIABLE_ROOT,
    obtener_root,
    root_actual,
    ruta_gedcom,
)

_RAIZ_REPO = Path(__file__).resolve().parents[3]

# Documentos de gobernanza que fijan la ruta de la fuente de verdad.
_DOCS_GOBERNANZA = (
    "shared/ontologia_ecosistema.md",
    "src/skills/consulta-genealogia/SKILL.md",
    "src/skills/consulta-genealogia/ESPECIFICACION_DATOS.md",
    "src/skills/consulta-genealogia/OPERACIONES.md",
    "src/skills/arquitecto-ecosistema/SKILL.md",
    "src/systems/genealogia/GUARDRAILS.md",
)


def test_ruta_gedcom_se_resuelve_desde_la_variable_de_entorno(monkeypatch, tmp_path):
    monkeypatch.setenv(VARIABLE_ROOT, str(tmp_path))
    assert ruta_gedcom() == tmp_path / NOMBRE_GEDCOM


def test_root_actual_no_lanza_sin_variable(monkeypatch):
    monkeypatch.delenv(VARIABLE_ROOT, raising=False)
    assert root_actual() is None


def test_obtener_root_falla_ruidosamente_sin_variable(monkeypatch):
    monkeypatch.delenv(VARIABLE_ROOT, raising=False)
    with pytest.raises(RuntimeError, match=VARIABLE_ROOT):
        obtener_root()


def test_sin_rutas_de_unidad_hardcodeadas():
    """Candado 1: ninguna unidad de disco hardcodeada en codigo ni en docs."""
    # El literal se compone por partes para que este archivo no se autodetecte.
    unidad = "Mi" + " " + "unidad"
    patron = re.compile(r"[A-Za-z]:[\\/]{1,2}" + re.escape(unidad))

    objetivos = [p for p in (_RAIZ_REPO / "src").rglob("*") if p.suffix in {".py", ".md"}]
    objetivos += [p for p in (_RAIZ_REPO / "shared").rglob("*.md") if p.is_file()]

    infractores = [
        str(p.relative_to(_RAIZ_REPO))
        for p in objetivos
        if patron.search(p.read_text(encoding="utf-8", errors="ignore"))
    ]
    assert infractores == [], f"Rutas hardcodeadas detectadas: {infractores}"


def test_sin_ruta_relativa_rota_en_docs_de_gobernanza():
    """Candado 2: la ruta relativa `../Genealogia_Villanueva/...` no existe en disco."""
    patron = re.compile(r"\.\./Genealogia_Villanueva")
    infractores = [
        doc
        for doc in _DOCS_GOBERNANZA
        if patron.search((_RAIZ_REPO / doc).read_text(encoding="utf-8", errors="ignore"))
    ]
    assert infractores == [], f"Ruta relativa inexistente todavia documentada: {infractores}"
