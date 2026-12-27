"""Pruebas de `src.core.gen_indice_bitacora` (indice de bitacoras). Sin red ni `docs/` real.

Todo se escribe en `tmp_path`: el indice real solo se toca en la prueba de integracion final,
que lo verifica con `--check` (nunca lo reescribe).
"""

from __future__ import annotations

from src.core import gen_indice_bitacora as g


def _ficha(tipo="bitacora", estado="vigente", fecha="2026-12-14", tema="Tema de prueba", resumen="Resumen de prueba."):
    return (
        "---\n"
        f"tipo: {tipo}\n"
        f"estado: {estado}\n"
        f"fecha: {fecha}\n"
        f"tema: {tema}\n"
        f"resumen: {resumen}\n"
        "---\n"
        "# Bitacora\n\nCuerpo.\n"
    )


def _escribir(carpeta, nombre, contenido):
    ruta = carpeta / nombre
    ruta.write_text(contenido, encoding="utf-8")
    return ruta


def test_genera_y_verifica_en_verde(tmp_path, capsys):
    _escribir(tmp_path, "09_primera.md", _ficha(resumen="Primera bitacora."))
    _escribir(tmp_path, "10_segunda.md", _ficha(resumen="Segunda bitacora."))

    assert g.generar(tmp_path) == 0
    indice = (tmp_path / "INDICE.md").read_text(encoding="utf-8")
    assert "09_primera.md" in indice
    assert "10_segunda.md" in indice
    assert "Total: 2 bitácoras." in indice
    # La ficha del propio indice se conserva y ya no dice "a mano".
    assert "tipo: referencia" in indice
    assert "GENERADO" in indice
    assert "python -m src.core.gen_indice_bitacora" in indice

    assert g.verificar(tmp_path) == 0
    assert "OK" in capsys.readouterr().out


def test_render_es_determinista_y_ordenado_por_numero(tmp_path):
    _escribir(tmp_path, "144_b144.md", _ficha(resumen="B144."))
    _escribir(tmp_path, "09_nueve.md", _ficha(resumen="Nueve."))
    _escribir(tmp_path, "10_diez.md", _ficha(resumen="Diez."))

    entradas, errores = g._leer_entradas(tmp_path)
    assert errores == []
    assert [e["archivo"] for e in entradas] == ["09_nueve.md", "10_diez.md", "144_b144.md"]
    primero = g.render(entradas)
    segundo = g.render(entradas)
    assert primero == segundo
    assert primero.index("09_nueve.md") < primero.index("10_diez.md") < primero.index("144_b144.md")


def test_el_indice_generado_no_se_lista_como_bitacora(tmp_path):
    _escribir(tmp_path, "09_primera.md", _ficha())
    (tmp_path / "INDICE.md").write_text("# viejo\n", encoding="utf-8")

    nombres = [ruta.name for ruta in g.listar_bitacoras(tmp_path)]
    assert nombres == ["09_primera.md"]


def test_check_detecta_una_bitacora_nueva(tmp_path, capsys):
    _escribir(tmp_path, "09_primera.md", _ficha())
    assert g.generar(tmp_path) == 0
    assert g.verificar(tmp_path) == 0

    _escribir(tmp_path, "10_recien_llegada.md", _ficha(resumen="Recien llegada."))
    assert g.verificar(tmp_path) == 1
    salida = capsys.readouterr().out
    assert "DESACTUALIZADO" in salida
    assert "10_recien_llegada.md" in salida
    # `--check` nunca reescribe.
    assert "10_recien_llegada.md" not in (tmp_path / "INDICE.md").read_text(encoding="utf-8")


def test_check_detecta_un_renombrado(tmp_path, capsys):
    _escribir(tmp_path, "09_primera.md", _ficha())
    assert g.generar(tmp_path) == 0

    (tmp_path / "09_primera.md").rename(tmp_path / "09_primera_renombrada.md")
    assert g.verificar(tmp_path) == 1
    salida = capsys.readouterr().out
    assert "09_primera_renombrada.md" in salida
    assert "09_primera.md" in salida


def test_fichas_invalidas_se_reportan_todas_sin_abortar(tmp_path, capsys):
    _escribir(tmp_path, "09_valida.md", _ficha())
    _escribir(tmp_path, "10_resumen_largo.md", _ficha(resumen="x" * 201))
    _escribir(tmp_path, "11_tipo_raro.md", _ficha(tipo="inventado"))
    _escribir(tmp_path, "12_sin_ficha.md", "# Sin ficha\n\ncuerpo\n")

    assert g.verificar(tmp_path) == 1
    salida = capsys.readouterr().out
    # Las cuatro se reportan: una ficha invalida no aborta el recorrido.
    assert "10_resumen_largo.md" in salida
    assert "'resumen' supera 200 caracteres (201)" in salida
    assert "11_tipo_raro.md" in salida
    assert "tipo invalido 'inventado'" in salida
    assert "12_sin_ficha.md" in salida
    assert "falta la ficha" in salida
    assert "09_valida.md" not in salida
    assert "problema(s) en las fichas" in salida

    # Generar con fichas invalidas no escribe el indice.
    assert g.generar(tmp_path) == 1
    assert not (tmp_path / "INDICE.md").exists()


def test_estado_y_tema_invalidos_tambien_fallan(tmp_path, capsys):
    _escribir(tmp_path, "09_estado.md", _ficha(estado="cerrada"))
    _escribir(tmp_path, "10_tema.md", _ficha(tema="t" * 61))
    _escribir(tmp_path, "11_fecha.md", _ficha(fecha="2026-13-40"))

    assert g.verificar(tmp_path) == 1
    salida = capsys.readouterr().out
    assert "estado invalido 'cerrada'" in salida
    assert "'tema' supera 60 caracteres (61)" in salida
    assert "fecha invalida '2026-13-40'" in salida


def test_check_sin_indice_previo_falla(tmp_path, capsys):
    _escribir(tmp_path, "09_primera.md", _ficha())
    assert g.verificar(tmp_path) == 1
    assert "DESACTUALIZADO" in capsys.readouterr().out


def test_carpeta_inexistente_no_lista_nada(tmp_path):
    assert g.listar_bitacoras(tmp_path / "no_existe") == []


def test_indice_real_del_repo_al_dia():
    """Integracion: el `INDICE.md` de bitacoras versionado debe estar generado y con fichas validas."""
    assert g.main(["--check"]) == 0
