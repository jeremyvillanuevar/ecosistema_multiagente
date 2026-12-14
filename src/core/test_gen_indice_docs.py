"""Pruebas de src.core.gen_indice_docs (indice de documentos). Sin red ni git real."""

from __future__ import annotations

import shutil

import pytest

from src.core import gen_indice_docs as g


def _ficha(tipo="referencia", estado="vigente", fecha="2026-12-14", tema="Tema de prueba", resumen="Resumen de prueba.", extra=""):
    return (
        "---\n"
        f"tipo: {tipo}\n"
        f"estado: {estado}\n"
        f"fecha: {fecha}\n"
        f"tema: {tema}\n"
        f"resumen: {resumen}\n"
        f"{extra}"
        "---\n"
        "# Titulo\n\nCuerpo del documento.\n"
    )


def _escribir(raiz, ruta, contenido):
    p = raiz / ruta
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(contenido, encoding="utf-8")
    return p


def test_ficha_valida_genera_y_verifica(tmp_path):
    _escribir(tmp_path, "a.md", _ficha())
    assert g.generar(tmp_path, ["a.md"], exclusiones={}) == 0
    indice = (tmp_path / "INDICE.md").read_text(encoding="utf-8")
    assert "a.md" in indice
    assert "Tema de prueba" in indice
    assert g.verificar(tmp_path, ["a.md"], exclusiones={}) == 0


def test_falta_de_ficha_falla(tmp_path, capsys):
    _escribir(tmp_path, "sin_ficha.md", "# Sin ficha\n\ncuerpo\n")
    assert g.verificar(tmp_path, ["sin_ficha.md"], exclusiones={}) == 1
    salida = capsys.readouterr().out
    assert "sin_ficha.md" in salida
    assert "falta la ficha" in salida


@pytest.mark.parametrize(
    "campo,valor",
    [("tipo", "inventado"), ("estado", "caducado"), ("fecha", "2026-13-40")],
)
def test_campos_invalidos_fallan(tmp_path, capsys, campo, valor):
    kwargs = {campo: valor}
    _escribir(tmp_path, "a.md", _ficha(**kwargs))
    assert g.verificar(tmp_path, ["a.md"], exclusiones={}) == 1
    assert campo in capsys.readouterr().out


def test_reemplazado_sin_reemplazado_por_falla(tmp_path, capsys):
    _escribir(tmp_path, "a.md", _ficha(estado="reemplazado"))
    assert g.verificar(tmp_path, ["a.md"], exclusiones={}) == 1
    assert "reemplazado_por" in capsys.readouterr().out


def test_reemplazado_por_inexistente_falla(tmp_path, capsys):
    _escribir(tmp_path, "a.md", _ficha(estado="reemplazado", extra="reemplazado_por: no/existe.md\n"))
    assert g.verificar(tmp_path, ["a.md"], exclusiones={}) == 1
    assert "no/existe.md" in capsys.readouterr().out


def test_reemplazado_por_valido_pasa(tmp_path):
    _escribir(tmp_path, "nuevo.md", _ficha())
    _escribir(tmp_path, "viejo.md", _ficha(estado="reemplazado", extra="reemplazado_por: nuevo.md\n"))
    assert g.generar(tmp_path, ["nuevo.md", "viejo.md"], exclusiones={}) == 0
    indice = (tmp_path / "INDICE.md").read_text(encoding="utf-8")
    assert "Reemplazado por" in indice
    assert "nuevo.md" in indice


def test_clave_desconocida_permitida(tmp_path):
    _escribir(tmp_path, "a.md", _ficha(extra="clave_rara: cualquier cosa\n"))
    assert g.generar(tmp_path, ["a.md"], exclusiones={}) == 0
    assert g.verificar(tmp_path, ["a.md"], exclusiones={}) == 0


def test_ficha_convive_con_otro_frontmatter(tmp_path):
    _escribir(tmp_path, "a.md", _ficha(extra="name: skill-x\ndescription: otra herramienta\n"))
    assert g.generar(tmp_path, ["a.md"], exclusiones={}) == 0
    assert g.verificar(tmp_path, ["a.md"], exclusiones={}) == 0


def test_md_ausente_del_indice_falla(tmp_path, capsys):
    _escribir(tmp_path, "a.md", _ficha())
    assert g.generar(tmp_path, ["a.md"], exclusiones={}) == 0
    _escribir(tmp_path, "b.md", _ficha())
    assert g.verificar(tmp_path, ["a.md", "b.md"], exclusiones={}) == 1
    assert "DESACTUALIZADO" in capsys.readouterr().out


def test_indice_desactualizado_falla(tmp_path, capsys):
    _escribir(tmp_path, "a.md", _ficha())
    assert g.generar(tmp_path, ["a.md"], exclusiones={}) == 0
    _escribir(tmp_path, "a.md", _ficha(tema="Otro tema"))
    assert g.verificar(tmp_path, ["a.md"], exclusiones={}) == 1
    assert "DESACTUALIZADO" in capsys.readouterr().out


def test_exclusion_de_archivo_inexistente_falla(tmp_path, capsys):
    _escribir(tmp_path, "a.md", _ficha())
    assert g.verificar(tmp_path, ["a.md"], exclusiones={"fantasma.md": "no existe"}) == 1
    assert "fantasma.md" in capsys.readouterr().out


def test_excluido_aparece_en_su_seccion(tmp_path):
    _escribir(tmp_path, "a.md", _ficha())
    _escribir(tmp_path, "generado.md", "# Generado\n")
    assert g.generar(tmp_path, ["a.md", "generado.md"], exclusiones={"generado.md": "es generado"}) == 0
    indice = (tmp_path / "INDICE.md").read_text(encoding="utf-8")
    assert "Excluidos de la ficha" in indice
    assert "generado.md" in indice
    assert "es generado" in indice


def test_generacion_determinista(tmp_path):
    _escribir(tmp_path, "b.md", _ficha(tema="B", resumen="doc b"))
    _escribir(tmp_path, "a.md", _ficha(tema="A", resumen="doc a"))
    assert g.generar(tmp_path, ["b.md", "a.md"], exclusiones={}) == 0
    primero = (tmp_path / "INDICE.md").read_text(encoding="utf-8")
    assert g.generar(tmp_path, ["a.md", "b.md"], exclusiones={}) == 0
    segundo = (tmp_path / "INDICE.md").read_text(encoding="utf-8")
    assert primero == segundo


def test_crlf_igual_que_lf(tmp_path):
    _escribir(tmp_path, "a.md", _ficha().replace("\n", "\r\n"))
    assert g.generar(tmp_path, ["a.md"], exclusiones={}) == 0
    con_crlf = (tmp_path / "INDICE.md").read_text(encoding="utf-8")
    _escribir(tmp_path, "a.md", _ficha())
    assert g.generar(tmp_path, ["a.md"], exclusiones={}) == 0
    con_lf = (tmp_path / "INDICE.md").read_text(encoding="utf-8")
    assert con_crlf == con_lf


@pytest.mark.skipif(shutil.which("git") is None, reason="git no disponible")
def test_repo_real_check_rc0():
    # Integracion: el repo real debe tener fichas validas e INDICE.md al dia.
    assert g.main(["--check"]) == 0

