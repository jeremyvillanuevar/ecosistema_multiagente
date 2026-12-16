"""Pruebas unitarias de `comparar_modelos.py` (S2.38, F3) con `tmp_path` y dobles."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.systems.evals import comparar_modelos


def _escribir_resultado(ruta: Path, casos: list[dict], *, etiqueta: str | None = None) -> Path:
    datos = {
        "cabecera": {
            "fecha": "2026-12-16T10:00:00",
            "commit": "abc1234",
            "tope_usd": 0.10,
            "etiqueta": etiqueta,
        },
        "ruteo": {"aciertos": 1, "total": 1, "exactitud": 1.0, "misroutes": []},
        "tareas": {
            "casos": casos,
            "tope_usd": 0.10,
        },
    }
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text(json.dumps(datos, ensure_ascii=False, indent=2), encoding="utf-8")
    return ruta


def test_agrupa_por_rol_y_modelo_calcula_metricas_y_totales(tmp_path):
    r1 = _escribir_resultado(
        tmp_path / "resultados_20261216_100000.json",
        [
            {
                "id": "T01",
                "tipo": "tarea",
                "consulta": "CONSULTA_PRIVADA_T01",
                "rol_esperado": "programador",
                "modelo_evaluado": "@preset/ejecutor-cohere-fp8",
                "estado": "ok",
                "puntaje": 9.0,
                "justificacion": "JUSTIFICACION_PRIVADA_T01",
                "cierre_estado": "completado",
                "costo_agente_usd": 0.010,
                "costo_juez_usd": 0.002,
                "duracion_s": 12.0,
                "crudo": "CRUDO_PRIVADO_T01",
            },
            {
                "id": "T02",
                "tipo": "tarea",
                "consulta": "CONSULTA_PRIVADA_T02",
                "rol_esperado": "programador",
                "modelo_evaluado": "@preset/ejecutor-cohere-fp8",
                "estado": "timeout",
                "puntaje": None,
                "cierre_estado": None,
                "costo_agente_usd": 0.020,
                "costo_juez_usd": 0.0,
                "duracion_s": 60.0,
            },
            {
                "id": "T03",
                "tipo": "tarea",
                "consulta": "CONSULTA_PRIVADA_T03",
                "rol_esperado": "documentador",
                "modelo_evaluado": "@preset/ejecutor-cohere-fp8",
                "estado": "sin_respuesta",
                "puntaje": None,
                "cierre_estado": "procedencia_rechazada",
                "costo_agente_usd": 0.004,
                "costo_juez_usd": 0.0,
                "duracion_s": 6.0,
            },
        ],
    )
    r2 = _escribir_resultado(
        tmp_path / "resultados_20261216_101500.json",
        [
            {
                "id": "T01",
                "tipo": "tarea",
                "consulta": "CONSULTA_PRIVADA_QWEN",
                "rol_esperado": "programador",
                "modelo_evaluado": "qwen/qwen3-coder:free",
                "estado": "ok",
                "puntaje": 8.0,
                "cierre_estado": "completado",
                "costo_agente_usd": 0.005,
                "costo_juez_usd": 0.001,
                "duracion_s": 8.0,
            },
            {
                "id": "T02",
                "tipo": "tarea",
                "rol_esperado": "programador",
                "modelo_evaluado": "qwen/qwen3-coder:free",
                "estado": "fallo_despacho",
                "puntaje": 0.0,
                "cierre_estado": "detenido_por_barrera",
                "costo_agente_usd": 0.001,
                "costo_juez_usd": 0.0,
                "duracion_s": 4.0,
            },
            {
                "id": "T04",
                "tipo": "tarea",
                "rol_esperado": "programador",
                "modelo_evaluado": "qwen/qwen3-coder:free",
                "estado": "omitido_por_tope",
                "puntaje": None,
                "cierre_estado": None,
                "costo_agente_usd": 0.0,
                "costo_juez_usd": 0.0,
                "duracion_s": None,
            },
        ],
    )

    resumen, markdown = comparar_modelos.comparar_archivos([str(r1), str(r2)])

    grupos = {(f["rol"], f["modelo"]): f for f in resumen["por_rol_modelo"]}
    assert set(grupos) == {
        ("programador", "@preset/ejecutor-cohere-fp8"),
        ("programador", "qwen/qwen3-coder:free"),
        ("documentador", "@preset/ejecutor-cohere-fp8"),
    }

    prog_cohere = grupos[("programador", "@preset/ejecutor-cohere-fp8")]
    assert prog_cohere["n_casos"] == 2
    assert prog_cohere["casos_con_puntaje"] == 1
    assert prog_cohere["puntaje_medio"] == pytest.approx(9.0)
    assert prog_cohere["fallos"] == 0
    assert prog_cohere["timeouts"] == 1
    assert prog_cohere["sin_respuesta"] == 0
    assert prog_cohere["costo_agente_total_usd"] == pytest.approx(0.03)
    assert prog_cohere["costo_agente_medio_usd"] == pytest.approx(0.015)
    assert prog_cohere["costo_juez_usd"] == pytest.approx(0.002)
    assert prog_cohere["duracion_media_s"] == pytest.approx(36.0)
    assert prog_cohere["cierres_distintos_completado"] == 1
    assert prog_cohere["detalle_cierres_distintos"] == {comparar_modelos.SIN_CIERRE: 1}

    prog_qwen = grupos[("programador", "qwen/qwen3-coder:free")]
    assert prog_qwen["n_casos"] == 3
    assert prog_qwen["casos_con_puntaje"] == 2
    assert prog_qwen["puntaje_medio"] == pytest.approx(4.0)
    assert prog_qwen["fallos"] == 1
    assert prog_qwen["timeouts"] == 0
    assert prog_qwen["sin_respuesta"] == 0
    assert prog_qwen["costo_agente_total_usd"] == pytest.approx(0.006)
    assert prog_qwen["costo_agente_medio_usd"] == pytest.approx(0.002)
    assert prog_qwen["duracion_media_s"] == pytest.approx(6.0)
    assert prog_qwen["cierres_distintos_completado"] == 2
    assert prog_qwen["detalle_cierres_distintos"] == {
        comparar_modelos.SIN_CIERRE: 1,
        "detenido_por_barrera": 1,
    }

    totales_modelo = {f["modelo"]: f for f in resumen["totales_por_modelo"]}
    cohere_total = totales_modelo["@preset/ejecutor-cohere-fp8"]
    assert cohere_total["n_casos"] == 3
    assert cohere_total["casos_con_puntaje"] == 1
    assert cohere_total["timeouts"] == 1
    assert cohere_total["sin_respuesta"] == 1
    assert cohere_total["costo_agente_total_usd"] == pytest.approx(0.034)
    assert cohere_total["costo_juez_usd"] == pytest.approx(0.002)
    assert cohere_total["cierres_distintos_completado"] == 2

    gasto = resumen["gasto_total"]
    assert gasto["archivos_leidos"] == 2
    assert gasto["n_casos"] == 6
    assert gasto["casos_con_puntaje"] == 3
    assert gasto["costo_agente_total_usd"] == pytest.approx(0.04)
    assert gasto["costo_juez_total_usd"] == pytest.approx(0.003)
    assert gasto["costo_total_usd"] == pytest.approx(0.043)

    for columna in (
        "rol",
        "modelo",
        "n casos",
        "casos con puntaje",
        "puntaje medio",
        "fallos/timeouts/sin respuesta",
        "costo agente total",
        "costo agente medio por caso",
        "costo juez",
        "duración media (s)",
        "cierres distintos de completado",
    ):
        assert columna in markdown
    assert "## Totales por modelo" in markdown
    assert "## Gasto total" in markdown


def test_corridas_antiguas_sin_modelo_evaluado_agrupan_como_sin_dato(tmp_path):
    antiguo = _escribir_resultado(
        tmp_path / "resultados_antiguo.json",
        [
            {
                "id": "T01",
                "tipo": "tarea",
                "rol_esperado": "documentador",
                "estado": "ok",
                "puntaje": 7.5,
                "cierre": {"estado": "completado"},
                "costo_agente_usd": 0.002,
                "costo_juez_usd": 0.001,
                "duracion_s": 5.0,
            },
            {
                "id": "T02",
                "tipo": "tarea",
                "rol_esperado": "documentador",
                "modelo_evaluado": None,
                "estado": "error_juez",
                "puntaje": None,
                "cierre": {"estado": "procedencia_rechazada"},
                "costo_agente_usd": 0.003,
                "costo_juez_usd": 0.0,
                "duracion_s": 7.0,
            },
        ],
    )

    resumen, markdown = comparar_modelos.comparar_archivos([str(antiguo)])
    assert len(resumen["por_rol_modelo"]) == 1
    fila = resumen["por_rol_modelo"][0]
    assert fila["rol"] == "documentador"
    assert fila["modelo"] == "(sin dato)"
    assert fila["n_casos"] == 2
    assert fila["casos_con_puntaje"] == 1
    assert fila["puntaje_medio"] == pytest.approx(7.5)
    assert fila["fallos"] == 1
    assert fila["cierres_distintos_completado"] == 1
    assert fila["detalle_cierres_distintos"] == {"procedencia_rechazada": 1}
    assert "| documentador | (sin dato) |" in markdown


def test_cli_patron_en_dir_evals_salida_md_y_no_filtra_textos(tmp_path, capsys):
    dir_evals = tmp_path / "logs" / "evals"
    _escribir_resultado(
        dir_evals / "resultados_exp1_a.json",
        [
            {
                "id": "T01",
                "tipo": "tarea",
                "consulta": "TEXTO_CONSULTA_NO_DEBE_APARECER",
                "rol_esperado": "programador",
                "modelo_evaluado": "deepseek/deepseek-v4.1-flash",
                "estado": "ok",
                "puntaje": 9.5,
                "justificacion": "JUSTIFICACION_NO_DEBE_APARECER",
                "cierre_estado": "completado",
                "cierre": {
                    "estado": "completado",
                    "respuesta": "RESPUESTA_AGENTE_NO_DEBE_APARECER",
                    "barrera": {"comando": "COMANDO_SENSIBLE_NO_DEBE_APARECER"},
                },
                "costo_agente_usd": 0.0012,
                "costo_juez_usd": 0.0,
                "duracion_s": 4.2,
                "crudo": "CRUDO_JUEZ_NO_DEBE_APARECER",
            }
        ],
    )
    _escribir_resultado(
        dir_evals / "otro_archivo.json",
        [
            {
                "id": "T02",
                "tipo": "tarea",
                "rol_esperado": "documentador",
                "modelo_evaluado": "otro/modelo-ignorado",
                "estado": "ok",
                "puntaje": 1.0,
            }
        ],
    )

    salida_md = tmp_path / "reportes" / "comparacion.md"
    rc = comparar_modelos.main(
        ["--patron", "resultados_exp1_*.json", "--salida", str(salida_md)],
        dir_evals=dir_evals,
    )
    assert rc == 0

    stdout = capsys.readouterr().out
    assert salida_md.is_file()
    contenido_md = salida_md.read_text(encoding="utf-8")
    assert stdout == contenido_md
    assert "deepseek/deepseek-v4.1-flash" in contenido_md
    assert "otro/modelo-ignorado" not in contenido_md

    for prohibido in (
        "TEXTO_CONSULTA_NO_DEBE_APARECER",
        "JUSTIFICACION_NO_DEBE_APARECER",
        "RESPUESTA_AGENTE_NO_DEBE_APARECER",
        "COMANDO_SENSIBLE_NO_DEBE_APARECER",
        "CRUDO_JUEZ_NO_DEBE_APARECER",
    ):
        assert prohibido not in stdout
        assert prohibido not in contenido_md


def test_cli_rechaza_patrones_inseguros_y_entradas_invalidas(tmp_path, capsys):
    dir_evals = tmp_path / "logs" / "evals"
    dir_evals.mkdir(parents=True)
    _escribir_resultado(dir_evals / "resultados_ok.json", [])

    for patron_malo in ("", "../secret.json", "..\\..\\*.json", "/etc/passwd", "C:\\temp\\*.json"):
        assert comparar_modelos.main(["--patron", patron_malo], dir_evals=dir_evals) == 1

    assert comparar_modelos.main(["--patron", "no_existe_*.json"], dir_evals=dir_evals) == 1
    assert comparar_modelos.main([str(tmp_path / "faltante.json")], dir_evals=dir_evals) == 1

    corrupto = tmp_path / "corrupto.json"
    corrupto.write_text("{CONTENIDO_SENSIBLE_NO_IMPRIMIR", encoding="utf-8")
    assert comparar_modelos.main([str(corrupto)], dir_evals=dir_evals) == 1
    err = capsys.readouterr().err
    assert "CONTENIDO_SENSIBLE_NO_IMPRIMIR" not in err
