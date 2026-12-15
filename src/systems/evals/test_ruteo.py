"""Pruebas de la capa 1 del banco: dataset y ruteo determinista (sin red)."""

import pytest

from src.core.enrutador import Decision
from src.systems.evals.ruteo import (
    cargar_casos,
    casos_de,
    evaluar_ruteo,
    roles_del_ssot,
)

CLAUSULA = "Solo lectura: no crees, edites ni borres archivos; responde en menos de 15 líneas."


def _decision(rol, metodo="semantico", confianza=0.5):
    return Decision(rol=rol, metodo=metodo, confianza=confianza, motivo="prueba", ranking=[])


def test_dataset_integro():
    casos = cargar_casos()
    ruteo = casos_de(casos, "ruteo")
    tareas = casos_de(casos, "tarea")
    assert len(ruteo) == 28  # R01-R20 (auditoria) + R21-R23 (encargo 29) + R24-R28 (encargo 32)
    assert len(tareas) == 10  # T01-T10
    ids = [c["id"] for c in casos]
    assert len(ids) == len(set(ids))
    roles = roles_del_ssot()
    for caso in casos:
        assert caso["tipo"] in ("ruteo", "tarea")
        assert caso["consulta"].strip()
        assert caso["rol_esperado"] in roles, caso["id"]
    for tarea in tareas:
        assert tarea["criterios"], tarea["id"]
        assert 3 <= len(tarea["criterios"]) <= 5, tarea["id"]
        assert tarea["consulta"].endswith(CLAUSULA), tarea["id"]
        assert tarea.get("respuesta_referencia"), tarea["id"]
    assert [t["id"] for t in tareas] == [f"T{i:02d}" for i in range(1, len(tareas) + 1)]


def test_evaluar_ruteo_totales_y_misroutes():
    casos = [
        {"id": "R01", "tipo": "ruteo", "consulta": "a", "rol_esperado": "programador"},
        {"id": "R02", "tipo": "ruteo", "consulta": "b", "rol_esperado": "control-costos"},
        {"id": "R03", "tipo": "ruteo", "consulta": "c", "rol_esperado": "arquitecto-ecosistema"},
        {"id": "T01", "tipo": "tarea", "consulta": "d", "rol_esperado": "programador"},
    ]
    respuestas = {
        "a": _decision("programador"),
        "b": _decision("arquitecto-ecosistema", "fallback", 0.1),
        "c": _decision("arquitecto-ecosistema", "fallback", 0.1),
    }
    resultado = evaluar_ruteo(casos, enrutar=lambda consulta: respuestas[consulta])
    assert resultado["total"] == 3
    assert resultado["aciertos"] == 2
    assert resultado["exactitud"] == pytest.approx(0.6667, abs=1e-3)
    assert [m["id"] for m in resultado["misroutes"]] == ["R02"]
    assert resultado["misroutes"][0]["esperado"] == "control-costos"
    assert resultado["misroutes"][0]["obtenido"] == "arquitecto-ecosistema"
    assert resultado["misroutes"][0]["metodo"] == "fallback"
    assert resultado["aciertos_por_fallback"] == 1


def test_evaluar_ruteo_sin_casos():
    resultado = evaluar_ruteo([], enrutar=lambda consulta: _decision("programador"))
    assert resultado["total"] == 0
    assert resultado["exactitud"] == 0.0
    assert resultado["misroutes"] == []


def test_ruteo_real_no_tiene_misroutes():
    # B2 (Bloque B de la auditoria, H-3) corrigio el enrutador: ya no quedan misroutes.
    # El unico acierto por fallback debe ser R05 «hola» (un saludo no tiene tarea de dominio).
    resultado = evaluar_ruteo(cargar_casos())
    assert resultado["total"] == 28
    assert resultado["exactitud"] == 1.0
    assert resultado["misroutes"] == []
    assert resultado["aciertos_por_fallback"] == 1
