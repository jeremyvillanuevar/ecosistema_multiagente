"""Pruebas del rol `admin-genealogia` (playbook + propuesta de alta en el SSOT).

El rol YA esta registrado en el SSOT sellado (src/core/config_roles_modelos.json). Estas pruebas fijan:
    - el contenido minimo del playbook y su ficha YAML (gen_indice_docs);
    - que el SSOT sigue sellado y que la entrada registrada sea coherente (SKILL.md + playbook);
    - que la propuesta JSON es valida y su modelo esta en la allowlist LLM;
    - que los archivos nuevos del rol no contienen datos familiares ni rutas personales.
"""

from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path

import pytest

from src.core import candado_ssot
from src.core.gen_indice_docs import _parsear_ficha, _validar_ficha

_RAIZ_REPO = Path(__file__).resolve().parents[3]
_DIR_ROLES = Path(__file__).resolve().parent / "roles"
_ROL = "admin-genealogia"
_PLAYBOOK = _DIR_ROLES / f"{_ROL}.md"
_PROPUESTA = _DIR_ROLES / f"{_ROL}_ssot_propuesto.json"
_SKILL = _RAIZ_REPO / "src" / "skills" / _ROL / "SKILL.md"
_GUARDRAILS = _RAIZ_REPO / "src" / "core" / "config_guardrails_llm.json"

_TERMINOS_PLAYBOOK = (
    "GENEALOGIA_DIR",
    "GENEALOGIA_REPO_DIR",
    "AGENTS.md",
    "decisiones.md",
    "INDICE.md",
    "aplicar_parche_ged.py",
    "backlog_maestro.py",
    "generar_gobierno_drive.py",
    "validar.py",
    "BACKLOG_MAESTRO.csv",
    "Nivel 1",
    "Nivel 2",
    "MAX_PATH",
    "RESN",
    "investigador-genealogia",
    "escritor unico",
)


def _sin_tildes(texto: str) -> str:
    """Quita diacriticos para comparar sin depender de tildes."""
    descompuesto = unicodedata.normalize("NFKD", texto)
    return "".join(c for c in descompuesto if not unicodedata.combining(c))


def _texto(ruta: Path) -> str:
    return ruta.read_text(encoding="utf-8")


def _propuesta() -> dict:
    return json.loads(_texto(_PROPUESTA))


def _modelo_playbook() -> str:
    m = re.search(r"- \*\*Modelo:\*\* `([^`]+)`", _texto(_PLAYBOOK))
    assert m, "El playbook debe declarar '- **Modelo:** `<provider>/<modelo>`'"
    return m.group(1)


# --- Playbook -----------------------------------------------------------------


def test_playbook_existe_con_ficha_valida():
    assert _PLAYBOOK.is_file(), f"Falta el playbook {_PLAYBOOK}"
    datos, error = _parsear_ficha(_texto(_PLAYBOOK))
    assert error is None, error
    assert datos is not None, "El playbook debe empezar con ficha YAML (---)"
    assert _validar_ficha(datos, set()) == []
    assert datos["tipo"] == "norma"
    assert datos["estado"] == "vigente"


@pytest.mark.parametrize("termino", _TERMINOS_PLAYBOOK)
def test_playbook_menciona_termino_obligatorio(termino):
    assert _sin_tildes(termino) in _sin_tildes(_texto(_PLAYBOOK))


def test_playbook_declara_prioridad_mid():
    assert re.search(r"- \*\*Prioridad:\*\* `mid`", _texto(_PLAYBOOK))


# --- SSOT sellado y alta futura coherente -------------------------------------


def test_ssot_sigue_sellado():
    ok, detalle = candado_ssot.verificar()
    assert ok, detalle


def test_registro_en_ssot_es_coherente():
    """Sin alta: el rol no esta en el SSOT ni tiene SKILL.md (paridad skills<->SSOT).

    Con alta (via autorizada): exige SKILL.md y que la entrada coincida con la propuesta.
    Asi la prueba no bloquea el registro futuro del rol.
    """
    roles = json.loads(_texto(candado_ssot.RUTA_SSOT))["roles"]
    if _ROL in roles:
        assert _SKILL.is_file(), "Rol registrado en el SSOT sin src/skills/<rol>/SKILL.md"
        entrada = roles[_ROL]
        assert f"{entrada['provider']}/{entrada['model']}" == _modelo_playbook()
    else:
        assert not _SKILL.exists(), "SKILL.md sin alta en el SSOT rompe la paridad"


# --- Propuesta JSON -------------------------------------------------------------


def test_propuesta_es_valida():
    datos = _propuesta()
    assert set(datos) == {"_nota", _ROL}
    nota = datos["_nota"]
    for fragmento in ("NO APLICADA", "arquitecto-ecosistema", "--sellar", "SKILL.md"):
        assert fragmento in nota
    entrada = datos[_ROL]
    assert entrada["provider"] == "openrouter"
    assert entrada["model"] == "@preset/ejecutor-cohere-fp8"
    assert entrada["prioridad"] == "mid"
    assert entrada["enrutable"] is True
    assert entrada["descripcion"].strip()
    ejemplos = entrada["ejemplos"]
    assert 6 <= len(ejemplos) <= 8
    assert all(isinstance(e, str) and e.strip() for e in ejemplos)
    assert len(set(ejemplos)) == len(ejemplos)


def test_modelo_propuesto_en_allowlist_y_coincide_con_playbook():
    entrada = _propuesta()[_ROL]
    allowlist = json.loads(_texto(_GUARDRAILS))["modelos"]
    assert allowlist.get(entrada["model"]) == entrada["provider"]
    assert f"{entrada['provider']}/{entrada['model']}" == _modelo_playbook()


# --- Anti-drift playbook <-> SKILL.md <-> SSOT ---------------------------------

_INVARIANTES_ALINEACION = (
    "<!-- conteos:auto:inicio -->",
    "<!-- conteos:auto:fin -->",
    "AGENTS.md",
    "decisiones.md",
    "INDICE.md",
    "generar_gobierno_drive.py",
    "consulta-genealogia",
    "shared/REGISTRO_ROLES.md",
    "ADR-011",
)

_SCRIPTS_ESPERADOS = (
    "aplicar_parche_ged.py",
    "backlog_maestro.py",
    "generar_gobierno_drive.py",
    "validar.py",
)

_PATRON_SOLO_EN_INDICE = re.compile(
    r"solo[\s*_`]+en[\s*_`]+indice\.md",
    re.IGNORECASE,
)


def _seccion_markdown(texto: str, titulo: str) -> str:
    """Devuelve el cuerpo de una seccion '## <titulo>' hasta el siguiente '## '."""
    patron = re.compile(
        rf"^##\s+{re.escape(titulo)}\s*$(.*?)(?=^##\s+|\Z)",
        re.MULTILINE | re.DOTALL,
    )
    m = patron.search(texto)
    assert m, f"No se encontro la seccion '## {titulo}'"
    return m.group(1)


def _extraer_modelo_prioridad(texto: str) -> tuple[str, str]:
    m_modelo = re.search(r"-\s*\*\*Modelo:\*\*\s*`([^`]+)`", texto)
    m_prio = re.search(r"-\s*\*\*Prioridad:\*\*\s*`([^`]+)`", texto)
    assert m_modelo, "Falta '- **Modelo:** `<provider>/<modelo>`'"
    assert m_prio, "Falta '- **Prioridad:** `<prioridad>`'"
    return m_modelo.group(1), m_prio.group(1)


@pytest.mark.parametrize("invariante", _INVARIANTES_ALINEACION)
def test_playbook_contiene_invariante_alineacion(invariante):
    assert _sin_tildes(invariante).lower() in _sin_tildes(_texto(_PLAYBOOK)).lower()


def test_playbook_no_reintroduce_solo_en_indice():
    normalizado = _sin_tildes(_texto(_PLAYBOOK))
    assert not _PATRON_SOLO_EN_INDICE.search(normalizado), (
        "El playbook no debe afirmar que los conteos viven 'solo en INDICE.md'"
    )


def test_playbook_mantiene_paridad_scripts_con_skill():
    seccion_skill = _seccion_markdown(_texto(_SKILL), "Scripts deterministas primero")
    scripts_skill = set(re.findall(r"\b[a-zA-Z0-9_]+\.py\b", seccion_skill))
    assert set(_SCRIPTS_ESPERADOS).issubset(scripts_skill), (
        f"La SKILL no lista todos los scripts esperados: {sorted(scripts_skill)}"
    )
    texto_playbook = _texto(_PLAYBOOK)
    faltantes = sorted(s for s in scripts_skill if s not in texto_playbook)
    assert faltantes == [], f"Scripts de la SKILL ausentes en el playbook: {faltantes}"


def test_paridad_modelo_y_prioridad_playbook_skill_ssot():
    modelo_playbook, prio_playbook = _extraer_modelo_prioridad(_texto(_PLAYBOOK))
    modelo_skill, prio_skill = _extraer_modelo_prioridad(_texto(_SKILL))
    roles = json.loads(_texto(candado_ssot.RUTA_SSOT))["roles"]
    assert _ROL in roles, f"El rol {_ROL} debe estar en el SSOT"
    entrada = roles[_ROL]
    modelo_ssot = f"{entrada['provider']}/{entrada['model']}"
    prio_ssot = entrada["prioridad"]

    assert modelo_playbook == modelo_skill == modelo_ssot
    assert prio_playbook == prio_skill == prio_ssot


# --- Privacidad -----------------------------------------------------------------

# Terminos armados por partes para que esta prueba no se autodetecte.
_APELLIDOS = ("Villa" + "nueva", "Riv" + "era")
_PATRONES_PROHIBIDOS = (
    re.compile("|".join(re.escape(a) for a in _APELLIDOS), re.IGNORECASE),
    re.compile(re.escape("Mi" + " " + "unidad"), re.IGNORECASE),
    re.compile(re.escape("My" + " " + "Drive"), re.IGNORECASE),
    re.compile(re.escape("drive" + ".google"), re.IGNORECASE),
    re.compile(re.escape("docs" + ".google"), re.IGNORECASE),
    # Rutas de unidad de disco (letra + dos puntos + separador).
    re.compile(r"(?<![A-Za-z0-9])[A-Za-z]:" + r"[\\/]"),
    # Carpetas personales de usuario.
    re.compile(r"[\\/]" + "Users" + r"[\\/]", re.IGNORECASE),
)


@pytest.mark.parametrize(
    "ruta", [_PLAYBOOK, _PROPUESTA, Path(__file__).resolve()], ids=lambda p: p.name
)
def test_archivos_del_rol_sin_datos_privados(ruta):
    texto = _texto(ruta)
    hallazgos = [p.pattern for p in _PATRONES_PROHIBIDOS if p.search(texto)]
    assert hallazgos == [], f"{ruta.name}: patrones prohibidos {hallazgos}"
