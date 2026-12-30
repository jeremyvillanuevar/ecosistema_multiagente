from src.systems.genealogia.privacidad_d1 import (
    MOTIVO_SIN_FECHAS_D1,
    marcar_privacidad,
    proyectar,
)


def test_persona_sin_fechas_se_marca_privada_sin_borrar_datos():
    original = {"id": "I001", "nombre": "Ana Ejemplo", "nota": "Dato ficticio"}
    marcada = marcar_privacidad(original)

    assert marcada["privado"] is True
    assert marcada["visibilidad"] == "privada"
    assert marcada["motivo_privacidad"] == MOTIVO_SIN_FECHAS_D1
    assert marcada["id"] == "I001"
    assert marcada["nombre"] == "Ana Ejemplo"
    assert marcada["nota"] == "Dato ficticio"
    # No muta el diccionario original
    assert "privado" not in original


def test_persona_con_birt_chr_bapm_o_deat_no_se_marca_por_d1():
    casos = [
        {"id": "I001", "nombre": "Ana Ejemplo", "eventos": [{"tipo": "BIRT", "fecha_gedcom": "1880"}]},
        {"id": "I002", "nombre": "Beto Ejemplo", "eventos": [{"tipo": "CHR", "fecha_gedcom": "1881"}]},
        {"id": "I003", "nombre": "Cora Ejemplo", "eventos": [{"tipo": "BAPM", "fecha_gedcom": "1882"}]},
        {"id": "I004", "nombre": "Diego Ejemplo", "eventos": [{"tipo": "DEAT", "fecha_gedcom": "1950"}]},
        {"id": "I005", "nombre": "Eva Ejemplo", "BIRT": "10 MAY 1890"},
        {"id": "I006", "nombre": "Faro Ejemplo", "CHR": "1892"},
        {"id": "I007", "nombre": "Gala Ejemplo", "DEAT": "1960"},
    ]
    for p in casos:
        res = marcar_privacidad(p)
        assert res["privado"] is False, p["id"]
        assert res["visibilidad"] == "publica"
        assert res["motivo_privacidad"] is None


def test_persona_con_solo_occu_o_resi_sigue_marcada_por_d1():
    persona = {
        "id": "I010",
        "nombre": "Hugo Ejemplo",
        "eventos": [{"tipo": "OCCU", "fecha_gedcom": "1920"}, {"tipo": "RESI", "fecha_gedcom": "1925"}],
    }
    res = marcar_privacidad(persona)
    assert res["privado"] is True
    assert res["motivo_privacidad"] == MOTIVO_SIN_FECHAS_D1


def test_proyectar_local_y_familiar_conservan_todas():
    personas = [
        {"id": "I001", "nombre": "Ana Ejemplo"},
        {"id": "I002", "nombre": "Beto Ejemplo", "eventos": [{"tipo": "BIRT", "fecha_gedcom": "1900"}]},
    ]
    for alcance in ("local", "familiar"):
        res = proyectar(personas, alcance)
        assert [p["id"] for p in res] == ["I001", "I002"]
        assert res[0]["privado"] is True
        assert res[1]["privado"] is False


def test_proyectar_publico_excluye_marcadas_y_respeta_override():
    personas = [
        {"id": "I001", "nombre": "Ana Ejemplo"},
        {"id": "I002", "nombre": "Beto Ejemplo", "eventos": [{"tipo": "BIRT", "fecha_gedcom": "1900"}]},
        {"id": "I003", "nombre": "Cora Ejemplo", "revision_publicar": True},
    ]
    res = proyectar(personas, "publico")
    assert [p["id"] for p in res] == ["I002", "I003"]


def test_proyectar_alcance_invalido_es_fail_closed_como_publico():
    personas = [
        {"id": "I001", "nombre": "Ana Ejemplo"},
        {"id": "I002", "nombre": "Beto Ejemplo", "eventos": [{"tipo": "DEAT", "fecha_gedcom": "1950"}]},
    ]
    res = proyectar(personas, "cualquiera_invalido")
    assert [p["id"] for p in res] == ["I002"]


def test_persona_con_birt_y_resn_privacy_sigue_privada_y_oculta_en_publico():
    personas = [
        {
            "id": "I020",
            "nombre": "Iris Ejemplo",
            "eventos": [{"tipo": "BIRT", "fecha_gedcom": "1910"}],
            "resn": "privacy",
        },
        {
            "id": "I021",
            "nombre": "Juan Ejemplo",
            "BIRT": "1912",
            "resn_privacy": True,
        },
    ]
    for p in personas:
        res = marcar_privacidad(p)
        assert res["privado"] is True, p["id"]
        assert res["visibilidad"] == "privada", p["id"]
        assert res["motivo_privacidad"] == "resn_privacy", p["id"]

    assert proyectar(personas, "publico") == []
    assert [p["id"] for p in proyectar(personas, "local")] == ["I020", "I021"]
    assert [p["id"] for p in proyectar(personas, "familiar")] == ["I020", "I021"]


def test_persona_con_privado_previo_y_deat_conserva_marca_y_motivo():
    persona = {
        "id": "I030",
        "nombre": "Kira Ejemplo",
        "DEAT": "1980",
        "privado": True,
        "motivo_privacidad": "regla_previa",
    }
    res = marcar_privacidad(persona)
    assert res["privado"] is True
    assert res["visibilidad"] == "privada"
    assert res["motivo_privacidad"] == "regla_previa"

    persona_sin_motivo = {
        "id": "I031",
        "nombre": "Leo Ejemplo",
        "DEAT": "1981",
        "oculta_por_privacidad": True,
    }
    res2 = marcar_privacidad(persona_sin_motivo)
    assert res2["privado"] is True
    assert res2["visibilidad"] == "privada"
    assert res2["motivo_privacidad"] == "marca_previa"

    assert proyectar([persona, persona_sin_motivo], "publico") == []
    assert len(proyectar([persona, persona_sin_motivo], "local")) == 2
    assert len(proyectar([persona, persona_sin_motivo], "familiar")) == 2


def test_resn_con_revision_publicar_exige_confirmacion_adicional():
    sin_confirmacion = {
        "id": "I040",
        "nombre": "Mora Ejemplo",
        "BIRT": "1920",
        "resn": "RESN privacy",
        "revision_publicar": True,
    }
    con_confirmacion = {
        "id": "I041",
        "nombre": "Nilo Ejemplo",
        "BIRT": "1921",
        "resn_privacy": True,
        "revision_publicar": True,
        "revision_confirmar_resn": True,
    }
    assert [p["id"] for p in proyectar([sin_confirmacion, con_confirmacion], "publico")] == ["I041"]
    assert [p["id"] for p in proyectar([sin_confirmacion, con_confirmacion], "local")] == ["I040", "I041"]
    assert [p["id"] for p in proyectar([sin_confirmacion, con_confirmacion], "familiar")] == ["I040", "I041"]
