"""Pruebas unitarias del registro de lecciones revisadas (S2.33, tmp_path, sin red)."""

from __future__ import annotations

import json

import pytest

from src.core import archivo_despachos
from src.systems.skillopt import lecciones as lec


def _archivo_despachos_falso(tmp_path, *, texto_mvp: str, texto_s230: str | None = None):
    ruta = tmp_path / "archivo_despachos.md"
    partes = [
        '<a id="mvp"></a>',
        "## MVP (etapa anterior a S2.11)",
        "",
        "### Lecciones (IA, revisar)",
        "",
        "<!-- lecciones claves=abc123 -->",
        (
            "_Inferencia de un modelo (`@preset/ejecutor-cohere-fp8`) a partir del extracto de las "
            "corridas; no esta verificada: revisala antes de confiar en ella._ " + texto_mvp
        ),
        "",
    ]
    if texto_s230 is not None:
        partes.extend(
            [
                '<a id="s2-30"></a>',
                "## S2.30 Buzon",
                "",
                "### Lecciones (IA, revisar)",
                "",
                "<!-- lecciones claves=def456 -->",
                texto_s230,
                "",
            ]
        )
    ruta.write_text("\n".join(partes), encoding="utf-8")
    return ruta


def test_importar_es_idempotente_y_filtra_genealogia(tmp_path):
    registro = tmp_path / "lecciones.jsonl"
    archivo = _archivo_despachos_falso(
        tmp_path,
        texto_mvp="Fallos de escapado en PowerShell al pasar rutas.",
        texto_s230="El bisabuelo Manuel Villanueva nacio en 1885 segun el GEDCOM.",
    )

    r1 = lec.importar_lecciones(archivo_despachos_ruta=archivo, registro=registro)
    assert r1["importadas"] == 2
    assert r1["omitidas_duplicadas"] == 0

    # Segunda importacion: no duplica aunque una ya se aprobara
    lec.revisar_leccion("L001", estado="aprobada", revisor="Jeremy", registro=registro)
    r2 = lec.importar_lecciones(archivo_despachos_ruta=archivo, registro=registro)
    assert r2["importadas"] == 0
    assert r2["omitidas_duplicadas"] == 2

    items = lec.cargar_lecciones(registro)
    assert len(items) == 2
    assert items[0]["fuente"] == "lecciones_purga:MVP"
    assert items[0]["estado"] == "aprobada"
    assert "Inferencia de un modelo" not in items[0]["texto"]
    # Genealogia filtrada con el marcador canonico y sin apellidos/fechas historicas
    assert items[1]["texto"] == archivo_despachos.OMITIDO
    contenido = registro.read_text(encoding="utf-8")
    assert "Villanueva" not in contenido
    assert "1885" not in contenido


def test_agregar_filtros_y_solo_aprobadas_para_rol(tmp_path):
    registro = tmp_path / "lecciones.jsonl"
    l1 = lec.agregar_leccion(
        "Citar lineas exactas de pytest.", rol="programador", fuente="manual", registro=registro
    )
    l2 = lec.agregar_leccion(
        "Siempre responder en espanol.", rol=None, fuente="evals:res_1.json", registro=registro
    )
    l3 = lec.agregar_leccion(
        "No inventar rutas en Windows.", rol="documentador", fuente="manual", registro=registro
    )
    l4 = lec.agregar_leccion(
        "Datos de mi abuelo Rivera en FamilySearch.", rol="programador", registro=registro
    )
    assert l4["texto"] == archivo_despachos.OMITIDO

    lec.revisar_leccion(l1["id"], estado="aprobada", revisor="Jeremy", registro=registro)
    lec.revisar_leccion(l2["id"], estado="aprobada", revisor="Nexo", nota="ok", registro=registro)
    lec.revisar_leccion(l3["id"], estado="aprobada", revisor="Jeremy", registro=registro)
    lec.revisar_leccion(l4["id"], estado="aprobada", revisor="Nexo", registro=registro)

    assert len(lec.listar_lecciones(estado="aprobada", registro=registro)) == 4
    assert len(lec.listar_lecciones(rol="programador", registro=registro)) == 2
    assert len(lec.listar_lecciones(rol="general", registro=registro)) == 1

    # Solo aprobadas del rol + generales (excluye otro rol y excluye marcador omitido)
    para_prog = lec.lecciones_aprobadas_para_rol("programador", registro=registro)
    assert [x["id"] for x in para_prog] == [l1["id"], l2["id"]]


def test_revisar_solo_permite_jeremy_o_nexo(tmp_path):
    registro = tmp_path / "lecciones.jsonl"
    item = lec.agregar_leccion("Usar rutas relativas.", rol="programador", registro=registro)

    with pytest.raises(lec.ErrorLecciones, match="Jeremy o Nexo"):
        lec.revisar_leccion(item["id"], estado="aprobada", revisor="Cline", registro=registro)

    with pytest.raises(lec.ErrorLecciones, match="Jeremy o Nexo"):
        lec.revisar_leccion(item["id"], estado="descartada", revisor="agy", registro=registro)

    assert lec.cargar_lecciones(registro)[0]["estado"] == "pendiente"


def test_cli_flujo_completo(tmp_path, capsys):
    registro = tmp_path / "lecciones.jsonl"
    archivo = _archivo_despachos_falso(tmp_path, texto_mvp="Evitar comillas simples rotas.")
    assert lec.main(["importar", "--archivo", str(archivo), "--registro", str(registro)]) == 0
    assert lec.main(["agregar", "--rol", "programador", "--texto", "Correr ruff.", "--registro", str(registro)]) == 0
    assert lec.main(["revisar", "--id", "L002", "--estado", "aprobada", "--revisor", "Nexo", "--registro", str(registro)]) == 0
    capsys.readouterr()
    assert lec.main(["listar", "--estado", "aprobada", "--json", "--registro", str(registro)]) == 0

    salida = json.loads(capsys.readouterr().out)
    assert [x["id"] for x in salida] == ["L002"]


def test_cli_rechaza_revisor_invalido_con_rc1(tmp_path):
    registro = tmp_path / "lecciones.jsonl"
    lec.agregar_leccion("Leccion de prueba.", registro=registro)
    rc = lec.main(
        ["revisar", "--id", "L001", "--estado", "aprobada", "--revisor", "otro", "--registro", str(registro)]
    )
    assert rc == 1
