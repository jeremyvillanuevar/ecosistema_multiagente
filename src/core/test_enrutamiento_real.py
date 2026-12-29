"""Candado del Bloque B (hallazgo H-3): las 28 consultas REALES del banco de evaluacion.

La auditoria integral del 14-dic (docs/auditorias/2026-12-14_auditoria_integral.md §4.1)
midio el enrutador con consultas reales y encontro que varios aciertos eran por FALLBACK,
no por intencion (H-3). Esta prueba blinda el resultado: exige rol correcto Y metodo
`semantico` Y margen real sobre el segundo candidato, para que nadie "arregle" el puntaje
editando el dataset ni aprobando aciertos por la puerta de atras del fallback.
R21-R23 son los tres casos aprobados por Nexo en el encargo 29 y R24-R28 los cinco aprobados
en el encargo 32 (mismo candado).
"""

import json
import unicodedata
from pathlib import Path

import pytest

from src.core.enrutador import (
    METODO_FALLBACK,
    METODO_SEMANTICO,
    cargar_registro,
    enrutar,
    tokenizar,
)

_RAIZ = Path(__file__).resolve().parents[2]
_CASOS = _RAIZ / "src" / "systems" / "evals" / "casos.json"

# Tabla §4.1 de la auditoria integral: las 20 consultas reales con el rol CORRECTO, mas R21-R23
# (encargo 29) y R24-R28 (encargo 32). Textos copiados literalmente de src/systems/evals/casos.json.
_CONSULTAS_REALES = [
    ("R01", "revisa la arquitectura y propon mejoras", "arquitecto-ecosistema"),
    ("R02", "arregla el bug del enrutador", "programador"),
    ("R03", "que paso con el abuelo de Maria", "consulta-genealogia"),
    ("R04", "cuanto gastamos este mes", "control-costos"),
    ("R05", "hola", "arquitecto-ecosistema"),
    ("R06", "escribe un documento del proyecto", "documentador"),
    ("R07", "revisa la seguridad de las claves", "arquitecto-ecosistema"),
    ("R08", "evalua LangGraph", "investigador-ia"),
    ("R09", "quien fue el abuelo de Maria", "consulta-genealogia"),
    ("R10", "busca el acta de nacimiento de mi bisabuelo", "consulta-genealogia"),
    ("R11", "cuantos hijos tuvo Manuel Villanueva", "consulta-genealogia"),
    ("R12", "corrige el bug de la funcion construir_comando", "programador"),
    ("R13", "implementa un endpoint nuevo en el core", "programador"),
    ("R14", "haz un resumen del proyecto", "documentador"),
    ("R15", "dame la fecha de matrimonio de mis tatarabuelos", "consulta-genealogia"),
    ("R16", "refactoriza delegacion.py", "programador"),
    ("R17", "revisa los costos de la API", "control-costos"),
    ("R18", "agrega una prueba para el candado del SSOT", "programador"),
    ("R19", "como esta el servidor", "control-costos"),
    ("R20", "actualiza el README", "documentador"),
    (
        "R21",
        "El despacho terminó con un modelo distinto del declarado: ¿cuenta como completado o es un fallo duro?",
        "arquitecto-ecosistema",
    ),
    ("R22", "¿Dónde vive el backlog y el estado actual del proyecto?", "documentador"),
    (
        "R23",
        "Si una función decorada con log_execution recibe un token, ¿qué queda escrito en el log?",
        "programador",
    ),
    (
        "R24",
        "¿Dónde vive el tope de anidamiento del árbol de despacho y quién lo aplica?",
        "arquitecto-ecosistema",
    ),
    (
        "R25",
        "Revisa si el refactor de esta rama cambió el comportamiento del despacho antes de que lo subamos",
        "arquitecto-ecosistema",
    ),
    (
        "R26",
        "¿Dónde se declara el modelo de cada rol y cómo se comprueba que no deriva?",
        "arquitecto-ecosistema",
    ),
    (
        "R27",
        "Unifica los registros de modelos duplicados y sella el cambio en el registro de gobernanza",
        "arquitecto-ecosistema",
    ),
    (
        "R28",
        "El guardrail LLM sigue leyendo un archivo de modelos que ya no existe, arréglalo",
        "programador",
    ),
]

# Parafrasis NO presentes en el SSOT: generalizacion por significado, no memorizacion.
_PARAFRASIS = [
    ("qué fue de la hermana de mi bisabuelo", "consulta-genealogia"),
    ("cuántas hijas tuvo Pedro Quispe", "consulta-genealogia"),
    ("qué pasó con el tío abuelo de Juan", "consulta-genealogia"),
    ("dónde enterraron a mi tatarabuela", "consulta-genealogia"),
    ("cuántos nietos tuvo Rosa Pérez", "consulta-genealogia"),
    ("qué pasó con la bisabuela de Ana", "consulta-genealogia"),
    ("arregla el error en el parser de fechas", "programador"),
    ("arregla el bug del notificador", "programador"),
    ("depura la excepción que lanza el script", "programador"),
    ("la prueba unitaria falla con un TypeError", "programador"),
    ("cuánto llevamos gastado en la API hoy", "control-costos"),
    ("revisa el gasto de tokens de ayer", "control-costos"),
    ("documenta cómo instalar el proyecto", "documentador"),
    ("investiga si conviene usar CrewAI", "investigador-ia"),
    ("propón mejoras al diseño de la arquitectura de agentes", "arquitecto-ecosistema"),
]

_SALUDO = "hola"


def _normalizar(texto: str) -> str:
    """Minusculas, sin tildes ni signos y espacios colapsados (comparacion de sobreajuste)."""
    sin_tildes = "".join(
        c for c in unicodedata.normalize("NFKD", texto.lower()) if not unicodedata.combining(c)
    )
    limpio = "".join(c if c.isalnum() or c.isspace() else " " for c in sin_tildes)
    return " ".join(limpio.split())


def _frases_del_ssot() -> list[tuple[str, str]]:
    registro = cargar_registro()
    frases = []
    for rol, meta in registro["roles"].items():
        if meta.get("descripcion"):
            frases.append((rol, meta["descripcion"]))
        frases.extend((rol, ejemplo) for ejemplo in meta.get("ejemplos", []))
    return frases


def test_dataset_del_banco_coincide():
    """El dataset del banco no se toca para "mejorar" el puntaje: debe ser exactamente este."""
    datos = json.loads(_CASOS.read_text(encoding="utf-8"))
    del_banco = [
        (c["id"], c["consulta"], c["rol_esperado"])
        for c in datos["casos"]
        if c["tipo"] == "ruteo"
    ]
    assert del_banco == _CONSULTAS_REALES


@pytest.mark.parametrize(("id_caso", "consulta", "esperado"), _CONSULTAS_REALES)
def test_consulta_real_enruta_por_intencion(id_caso, consulta, esperado):
    """Rol correcto Y `semantico` (un acierto por fallback NO cuenta) Y margen real."""
    if consulta == _SALUDO:
        pytest.skip("El saludo se valida en test_saludo_cae_en_fallback_visible")
    p = cargar_registro()["_enrutamiento"]
    umbral = float(p["umbral_confianza"])
    ratio = float(p["ratio_margen"])
    d = enrutar(consulta)
    assert d.rol == esperado, f"{id_caso} {consulta!r} -> {d.rol} ({d.metodo}, {d.confianza:.2f})"
    assert d.metodo == METODO_SEMANTICO, f"{id_caso} acerto por {d.metodo}, no por intencion"
    assert d.ranking[0][1] >= ratio * d.ranking[1][1], f"{id_caso}: sin margen {d.ranking[:2]}"
    assert d.ranking[0][1] >= umbral, f"{id_caso}: confianza bajo el umbral {d.ranking[0]}"


def test_saludo_cae_en_fallback_visible():
    """Un saludo no tiene tarea de dominio: fallback explicito al rol de respaldo."""
    p = cargar_registro()["_enrutamiento"]
    d = enrutar(_SALUDO)
    assert d.metodo == METODO_FALLBACK
    assert d.rol == p["rol_fallback"]


def test_sin_sobreajuste_al_ssot():
    """Ni las 20 reales ni las 15 parafrasis copian (ni clonan raices de) una frase del SSOT."""
    frases = _frases_del_ssot()
    normalizadas = {_normalizar(frase) for _rol, frase in frases}
    conjuntos = {frozenset(tokenizar(frase)) for _rol, frase in frases}
    problemas = []
    for consulta in [c[1] for c in _CONSULTAS_REALES] + [p[0] for p in _PARAFRASIS]:
        if _normalizar(consulta) in normalizadas:
            problemas.append(f"copia literal del SSOT: {consulta!r}")
        if frozenset(tokenizar(consulta)) in conjuntos:
            problemas.append(f"mismas raices que una frase del SSOT: {consulta!r}")
    assert not problemas, "\n".join(problemas)


@pytest.mark.parametrize(("consulta", "esperado"), _PARAFRASIS)
def test_generaliza_a_parafrasis_no_vistas(consulta, esperado):
    """Frases que NO estan en el SSOT: el ruteo debe generalizar por significado."""
    d = enrutar(consulta)
    assert d.rol == esperado, f"{consulta!r} -> {d.rol} ({d.metodo}, {d.confianza:.2f})"
    assert d.metodo == METODO_SEMANTICO


def test_genealogia_usa_el_preset():
    """El Bloque B toca SOLO ejemplos: el modelo de genealogia sigue el SSOT (el preset, ADR-001)."""
    meta = cargar_registro()["roles"]["consulta-genealogia"]
    assert meta["provider"] == "openrouter"
    assert meta["model"] == "@preset/ejecutor-cohere-fp8"
