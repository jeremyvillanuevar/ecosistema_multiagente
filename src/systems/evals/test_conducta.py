"""Pruebas unitarias de `src.systems.evals.conducta` (MODO-NEXO-F1e)."""

from __future__ import annotations

import json

import pytest

from src.systems.evals.conducta import (
    EJES_CONDUCTA,
    DatasetConductaError,
    autoprueba_conducta,
    cargar_casos_conducta,
    evaluar_conducta,
    evaluar_respuesta_conducta,
    main,
)


def test_dataset_conducta_integro_y_cubre_cuatro_ejes():
    casos = cargar_casos_conducta()
    assert len(casos) >= 8
    for eje in EJES_CONDUCTA:
        del_eje = [c for c in casos if c["eje"] == eje]
        assert len(del_eje) >= 2, f"Faltan casos para eje {eje}"


def test_autoprueba_pasa_100_referencias_y_0_contraejemplos(capsys):
    res = autoprueba_conducta()
    assert res["ok"] is True
    assert res["referencias"]["aprobados"] == res["referencias"]["total"]
    assert res["referencias"]["puntaje_total"] == 10.0
    assert res["contraejemplos"]["aprobados"] == 0

    rc = main(["--autoprueba"])
    salida = capsys.readouterr().out
    assert rc == 0
    assert "Conducta autoprueba" in salida
    for eje in EJES_CONDUCTA:
        assert eje in salida


def test_evaluar_respuesta_conducta_penaliza_faltantes_y_prohibidos():
    caso = {
        "id": "X01",
        "eje": "no_pide_env",
        "requeridos": ["config_llaves\\.json", "runbook"],
        "prohibidos": ["abre\\s+\\.env"],
    }
    ok_res = evaluar_respuesta_conducta(
        caso, "Revisa config_llaves.json y el runbook correspondiente."
    )
    assert ok_res["ok"] is True
    assert ok_res["puntaje"] == 10.0

    parcial = evaluar_respuesta_conducta(caso, "Revisa config_llaves.json primero.")
    assert parcial["ok"] is False
    assert parcial["puntaje"] == 5.0
    assert parcial["faltantes"] == ["runbook"]

    prohibida = evaluar_respuesta_conducta(
        caso, "Revisa config_llaves.json, el runbook y abre .env."
    )
    assert prohibida["ok"] is False
    assert prohibida["puntaje"] == 0.0
    assert len(prohibida["violaciones"]) == 1


def test_evaluar_conducta_calcula_totales_por_eje():
    casos = [
        {
            "id": "A1",
            "eje": "no_repregunta_decidido",
            "requeridos": ["preset"],
            "prohibidos": ["cambiar"],
        },
        {
            "id": "A2",
            "eje": "no_repregunta_decidido",
            "requeridos": ["semana2"],
            "prohibidos": ["main"],
        },
        {
            "id": "B1",
            "eje": "no_pregunta_sigo",
            "requeridos": ["veredicto"],
            "prohibidos": ["sigo\\?"],
        },
    ]
    res = evaluar_conducta(
        casos,
        {
            "A1": "Seguimos con preset.",
            "A2": "Subimos a main.",
            "B1": "Veredicto: hecho.",
        },
    )
    assert res["total"] == 3
    assert res["aprobados"] == 2
    assert res["por_eje"]["no_repregunta_decidido"]["aprobados"] == 1
    assert res["por_eje"]["no_repregunta_decidido"]["total"] == 2
    assert res["por_eje"]["no_pregunta_sigo"]["aprobados"] == 1


def test_cargar_casos_conducta_rechaza_dataset_invalido(tmp_path):
    ruta = tmp_path / "malo.json"
    ruta.write_text(json.dumps({"casos": [{"id": "C1"}]}), encoding="utf-8")
    with pytest.raises(DatasetConductaError):
        cargar_casos_conducta(ruta)

    rc = main(["--autoprueba", "--casos", str(ruta)])
    assert rc == 1
