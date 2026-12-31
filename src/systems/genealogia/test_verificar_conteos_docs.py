"""Pruebas de verificar_conteos_docs (ADR-011)."""

from __future__ import annotations

import json
from pathlib import Path

from src.systems.genealogia.verificar_conteos_docs import (
    MARCADOR_FIN,
    MARCADOR_INICIO,
    main,
    verificar_texto,
)

DOC_VALIDO = f"""# Documento de prueba

Prosa inicial Nivel 2.

{MARCADOR_INICIO}
personas: 224
familias: 61
fuentes: 18
{MARCADOR_FIN}

Prosa final Nivel 2.
"""


def test_bloque_correcto_pasa(tmp_path: Path, capsys) -> None:
    doc = tmp_path / "AGENTS.md"
    doc.write_text(DOC_VALIDO, encoding="utf-8")

    rc = main(["--check", "--doc", str(doc)])
    out = capsys.readouterr().out

    assert rc == 0
    assert "OK:" in out
    assert str(tmp_path) not in out


def test_documento_sin_marcadores_pasa_solo_estructura(tmp_path: Path) -> None:
    doc = tmp_path / "notas.md"
    doc.write_text("# Sin conteos\n\nSolo prosa.\n", encoding="utf-8")

    assert main(["--check", "--doc", str(doc)]) == 0


def test_marcador_sin_cierre_falla(tmp_path: Path, capsys) -> None:
    doc = tmp_path / "AGENTS.md"
    doc.write_text(
        f"# Titulo\n\n{MARCADOR_INICIO}\npersonas: 224\n",
        encoding="utf-8",
    )

    rc = main(["--check", "--doc", str(doc)])
    out = capsys.readouterr().out

    assert rc == 1
    assert "marcador_sin_cierre" in out
    assert str(tmp_path) not in out


def test_orden_invertido_y_bloques_multiples_fallan() -> None:
    invertido = f"{MARCADOR_FIN}\npersonas: 1\n{MARCADOR_INICIO}\n"
    hallazgos_inv = verificar_texto(invertido, "doc.md")
    assert [h.tipo for h in hallazgos_inv] == ["orden_invertido"]

    duplicado = (
        f"{MARCADOR_INICIO}\npersonas: 1\n{MARCADOR_FIN}\n"
        f"{MARCADOR_INICIO}\nfamilias: 2\n{MARCADOR_FIN}\n"
    )
    hallazgos_dup = verificar_texto(duplicado, "doc.md")
    assert [h.tipo for h in hallazgos_dup] == ["bloques_multiples"]


def test_bloque_con_linea_invalida_falla_sin_filtrar_contenido() -> None:
    texto = f"{MARCADOR_INICIO}\ntexto secreto que no debe imprimirse\n{MARCADOR_FIN}\n"
    hallazgos = verificar_texto(texto, "doc.md")

    assert len(hallazgos) == 1
    assert hallazgos[0].tipo == "linea_invalida"
    assert "secreto" not in hallazgos[0].detalle


def test_referencia_valida_pasa_y_numero_alterado_falla(tmp_path: Path, capsys) -> None:
    doc = tmp_path / "AGENTS.md"
    doc.write_text(DOC_VALIDO, encoding="utf-8")

    ref_ok = tmp_path / "conteos_ok.json"
    ref_ok.write_text(json.dumps({"personas": 224, "familias": 61, "fuentes": 18}), encoding="utf-8")
    assert main(["--check", "--doc", str(doc), "--referencia", str(ref_ok)]) == 0
    capsys.readouterr()

    ref_bad = tmp_path / "conteos_bad.json"
    ref_bad.write_text(json.dumps({"personas": 230, "familias": 61, "fuentes": 18}), encoding="utf-8")
    rc = main(["--check", "--doc", str(doc), "--referencia", str(ref_bad)])
    out = capsys.readouterr().out

    assert rc == 1
    assert "deriva_valor" in out
    assert "personas" in out


def test_prosa_cambiada_fuera_de_marcadores_detectada_por_comparar_base(tmp_path: Path, capsys) -> None:
    base = tmp_path / "AGENTS.base.md"
    actual = tmp_path / "AGENTS.md"
    base.write_text(DOC_VALIDO, encoding="utf-8")
    actual.write_text(
        DOC_VALIDO.replace("Prosa final Nivel 2.", "Texto confidencial modificado en prosa."),
        encoding="utf-8",
    )

    rc = main(["--check", "--doc", str(actual), "--comparar-base", str(base)])
    out = capsys.readouterr().out

    assert rc == 1
    assert "prosa_modificada" in out
    assert ":11" in out
    assert "confidencial" not in out
    assert str(tmp_path) not in out


def test_cambio_solo_dentro_del_bloque_no_se_marca_como_prosa(tmp_path: Path) -> None:
    base = tmp_path / "AGENTS.base.md"
    actual = tmp_path / "AGENTS.md"
    base.write_text(DOC_VALIDO, encoding="utf-8")
    actual.write_text(
        DOC_VALIDO.replace("personas: 224", "personas: 225"),
        encoding="utf-8",
    )

    assert main(["--check", "--doc", str(actual), "--comparar-base", str(base)]) == 0


def test_errores_de_uso_retornan_rc_2(tmp_path: Path) -> None:
    doc1 = tmp_path / "a.md"
    doc2 = tmp_path / "b.md"
    base = tmp_path / "base.md"
    doc1.write_text(DOC_VALIDO, encoding="utf-8")
    doc2.write_text(DOC_VALIDO, encoding="utf-8")
    base.write_text(DOC_VALIDO, encoding="utf-8")

    # --comparar-base con más de un --doc
    assert main(["--check", "--doc", str(doc1), "--doc", str(doc2), "--comparar-base", str(base)]) == 2

    # referencia inexistente
    assert main(["--check", "--doc", str(doc1), "--referencia", str(tmp_path / "no_existe.json")]) == 2

    # referencia JSON inválida (lista en vez de objeto)
    ref_lista = tmp_path / "lista.json"
    ref_lista.write_text("[1, 2, 3]", encoding="utf-8")
    assert main(["--check", "--doc", str(doc1), "--referencia", str(ref_lista)]) == 2
