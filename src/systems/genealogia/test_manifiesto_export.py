import hashlib
import json
from pathlib import Path

from src.systems.genealogia.manifiesto_export import (
    generar_manifiesto,
    generar_manifiesto_desde_archivos,
    serializar_canonico,
    serializar_manifiesto,
)

GED_FICTICIO = (
    b"0 HEAD\n"
    b"1 CHAR UTF-8\n"
    b"0 @I001@ INDI\n"
    b"1 NAME Ana /Ejemplo/\n"
    b"1 BIRT\n"
    b"2 DATE 10 MAY 1880\n"
    b"0 @I002@ INDI\n"
    b"1 NAME Beto /Ejemplo/\n"
    b"0 @F001@ FAM\n"
    b"1 WIFE @I001@\n"
    b"0 TRLR\n"
)


def _export_ficticio() -> dict:
    return {
        "personas": [
            {
                "id": "I001",
                "nombre": "Ana Ejemplo",
                "eventos": [{"tipo": "BIRT", "fecha_gedcom": "10 MAY 1880"}],
            },
            {
                "id": "I002",
                "nombre": "Beto Ejemplo",
                "eventos": [],
            },
        ],
        "familias": [{"id": "F001", "miembros": ["I001"]}],
    }


def test_manifiesto_determinista_bytes_identicos(tmp_path: Path):
    ruta_ged = tmp_path / "fixture.ged"
    ruta_json = tmp_path / "export.json"
    ruta_ged.write_bytes(GED_FICTICIO)
    ruta_json.write_text(json.dumps(_export_ficticio(), ensure_ascii=False), encoding="utf-8")

    b1 = serializar_manifiesto(generar_manifiesto_desde_archivos(ruta_ged, ruta_json))
    b2 = serializar_manifiesto(generar_manifiesto_desde_archivos(ruta_ged, ruta_json))
    assert b1 == b2

    texto = b1.decode("utf-8")
    assert str(tmp_path) not in texto
    assert "timestamp" not in texto.lower()


def test_hashes_coinciden_con_hashlib_y_conteos():
    export = _export_ficticio()
    manifiesto = generar_manifiesto(GED_FICTICIO, export)

    assert manifiesto["ged_sha256"] == hashlib.sha256(GED_FICTICIO).hexdigest()
    assert manifiesto["ged_md5"] == hashlib.md5(GED_FICTICIO, usedforsecurity=False).hexdigest()
    assert manifiesto["hash_revision"] == hashlib.sha256(serializar_canonico(export)).hexdigest()

    assert manifiesto["conteos"]["personas"] == 2
    assert manifiesto["conteos"]["familias"] == 1
    assert manifiesto["conteos"]["eventos_por_tipo"] == {"BIRT": 1}
    assert manifiesto["conteos"]["personas_privadas_d1"] == 1


def test_cambiar_un_byte_cambia_hashes():
    export = _export_ficticio()
    m1 = generar_manifiesto(GED_FICTICIO, export)
    m2 = generar_manifiesto(GED_FICTICIO + b" ", export)

    assert m1["ged_sha256"] != m2["ged_sha256"]
    assert m1["ged_md5"] != m2["ged_md5"]

    export_mod = _export_ficticio()
    export_mod["personas"][1]["nombre"] = "Beto Modificado"
    m3 = generar_manifiesto(GED_FICTICIO, export_mod)
    assert m1["hash_revision"] != m3["hash_revision"]
