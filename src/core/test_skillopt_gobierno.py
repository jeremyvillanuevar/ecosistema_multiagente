"""Pruebas del gobierno de SKILL.md (sello de procedencia + compuerta de SkillOpt), sin red."""

from __future__ import annotations

import json

import pytest

from src.core import skillopt_gobierno as gob

BLOQUE_MODELO = (
    "## MODELO REQUERIDO (Directiva de Spawn)\n"
    "- **Modelo:** `openrouter/@preset/ejecutor-cohere-fp8`\n"
    "- **Prioridad:** `max`\n"
    "- **Justificación:** Prueba de gobierno.\n"
    "- **Regla:** PROHIBIDO `team_run_task`.\n"
)


def _skill(cuerpo: str = "Cuerpo con el relleno suficiente para pasar el minimo del validador.\n"):
    return "# Skill: Prueba\n**Rol:** `programador`.\n\n" + BLOQUE_MODELO + "\n" + cuerpo


def _leccion(**extra):
    base = {
        "id": "L001",
        "fecha": "2026-12-26T10:00:00-05:00",
        "fuente": "manual",
        "rol": None,
        "texto": "Leccion de prueba.",
        "estado": "pendiente",
        "revisor": None,
        "fecha_revision": None,
        "nota": None,
    }
    base.update(extra)
    return base


def _entorno(tmp_path, roles=("programador",), lecciones=None):
    dir_skills = tmp_path / "skills"
    for rol in roles:
        (dir_skills / rol).mkdir(parents=True, exist_ok=True)
        (dir_skills / rol / "SKILL.md").write_text(_skill(), encoding="utf-8")
    dir_propuestas = tmp_path / "propuestas"
    dir_propuestas.mkdir(exist_ok=True)
    registro = tmp_path / "lecciones.jsonl"
    items = lecciones if lecciones is not None else [_leccion()]
    registro.write_text(
        "\n".join(json.dumps(item, ensure_ascii=False) for item in items) + "\n", encoding="utf-8"
    )
    return {
        "dir_skills": dir_skills,
        "dir_propuestas": dir_propuestas,
        "registro": registro,
        "ruta_sello": tmp_path / "sello.json",
    }


def _propuesta(
    entorno,
    nombre="20261216_0034_programador",
    rol="programador",
    texto=None,
    aprobada=True,
    rechazada=False,
    aprobado_por="Jeremy",
    motivo="descartada",
):
    carpeta = entorno["dir_propuestas"] / nombre
    carpeta.mkdir(parents=True, exist_ok=True)
    (carpeta / "evaluacion.json").write_text(
        json.dumps({"rol": rol, "recomendacion": "aprobar"}, ensure_ascii=False), encoding="utf-8"
    )
    (carpeta / "SKILL.propuesto.md").write_text(texto or _skill(), encoding="utf-8")
    if aprobada:
        (carpeta / "aprobacion.json").write_text(
            json.dumps(
                {
                    "estado": "aprobada",
                    "rol": rol,
                    "aprobado_por": aprobado_por,
                    "fecha_aprobacion": "2026-12-16T15:00:00-05:00",
                    "destino": f"src/skills/{rol}/SKILL.md",
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
    if rechazada:
        (carpeta / "rechazo.json").write_text(
            json.dumps(
                {
                    "estado": "rechazada",
                    "rol": rol,
                    "rechazado_por": "Jeremy",
                    "fecha_rechazo": "2026-12-16T15:02:00-05:00",
                    "motivo": motivo,
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
    return carpeta


def _verificar(entorno):
    return gob.verificar(
        dir_skills=entorno["dir_skills"],
        ruta_sello=entorno["ruta_sello"],
        dir_propuestas=entorno["dir_propuestas"],
        registro=entorno["registro"],
    )


def test_check_sin_sello_reporta_skill_sin_procedencia(tmp_path):
    resultado = _verificar(_entorno(tmp_path))
    assert resultado["ok"] is False
    assert resultado["roles"]["programador"]["estado"] == "sin_procedencia"
    assert any("fuera del flujo SkillOpt" in fallo for fallo in resultado["fallos"])


def test_check_con_sello_correcto_pasa(tmp_path):
    entorno = _entorno(tmp_path)
    gob.sellar(
        ["programador"],
        origen="manual:matriz-competencias-a55b004",
        aprobado_por="Jeremy",
        nota="registro retroactivo",
        dir_skills=entorno["dir_skills"],
        ruta_sello=entorno["ruta_sello"],
    )
    resultado = _verificar(entorno)
    assert resultado["ok"] is True, resultado["fallos"]
    assert resultado["roles"]["programador"]["estado"] == "sellado"


def test_skill_editado_despues_de_sellar_falla(tmp_path):
    entorno = _entorno(tmp_path)
    gob.sellar(
        None,
        origen="manual:matriz-competencias-a55b004",
        aprobado_por="Jeremy",
        dir_skills=entorno["dir_skills"],
        ruta_sello=entorno["ruta_sello"],
    )
    (entorno["dir_skills"] / "programador" / "SKILL.md").write_text(
        _skill("Cuerpo editado a mano despues del sello.\n"), encoding="utf-8"
    )
    resultado = _verificar(entorno)
    assert resultado["ok"] is False
    assert resultado["roles"]["programador"]["estado"] == "sin_procedencia"


def test_skill_que_coincide_con_propuesta_aprobada_pasa_sin_sello(tmp_path):
    entorno = _entorno(tmp_path)
    _propuesta(entorno)
    resultado = _verificar(entorno)
    assert resultado["ok"] is True, resultado["fallos"]
    assert resultado["roles"]["programador"]["estado"].startswith("propuesta_aprobada:")


def test_propuesta_aprobada_con_otro_contenido_no_cubre_la_edicion(tmp_path):
    entorno = _entorno(tmp_path)
    _propuesta(entorno, texto=_skill("Otro contenido aprobado, distinto del vigente.\n"))
    resultado = _verificar(entorno)
    assert resultado["ok"] is False
    assert resultado["roles"]["programador"]["estado"] == "sin_procedencia"


def test_sellar_manual_sin_aprobado_por_bloquea(tmp_path):
    entorno = _entorno(tmp_path)
    with pytest.raises(gob.ErrorSello):
        gob.sellar(
            None,
            origen="manual:matriz-competencias-a55b004",
            dir_skills=entorno["dir_skills"],
            ruta_sello=entorno["ruta_sello"],
        )
    assert not entorno["ruta_sello"].exists()


def test_sellar_con_origen_invalido_bloquea(tmp_path):
    entorno = _entorno(tmp_path)
    with pytest.raises(gob.ErrorSello):
        gob.sellar(
            None,
            origen="porque-si",
            aprobado_por="Jeremy",
            dir_skills=entorno["dir_skills"],
            ruta_sello=entorno["ruta_sello"],
        )


def test_sellar_skillopt_exige_propuesta_aprobada(tmp_path):
    entorno = _entorno(tmp_path)
    _propuesta(entorno, aprobada=False)
    with pytest.raises(gob.ErrorSello):
        gob.sellar(
            None,
            origen="skillopt:20261216_0034_programador",
            dir_skills=entorno["dir_skills"],
            ruta_sello=entorno["ruta_sello"],
            dir_propuestas=entorno["dir_propuestas"],
        )


def test_sellar_skillopt_valida_que_el_contenido_sea_el_aprobado(tmp_path):
    entorno = _entorno(tmp_path)
    _propuesta(entorno, texto=_skill("Contenido aprobado que no es el vigente.\n"))
    with pytest.raises(gob.ErrorSello):
        gob.sellar(
            None,
            origen="skillopt:20261216_0034_programador",
            dir_skills=entorno["dir_skills"],
            ruta_sello=entorno["ruta_sello"],
            dir_propuestas=entorno["dir_propuestas"],
        )


def test_sellar_skillopt_ok_y_check_en_verde(tmp_path):
    entorno = _entorno(tmp_path)
    _propuesta(entorno)
    resultado = gob.sellar(
        None,
        origen="skillopt:20261216_0034_programador",
        dir_skills=entorno["dir_skills"],
        ruta_sello=entorno["ruta_sello"],
        dir_propuestas=entorno["dir_propuestas"],
    )
    assert resultado["sellados"] == ["programador"]
    assert _verificar(entorno)["ok"] is True


def test_check_detecta_contrato_roto(tmp_path):
    entorno = _entorno(tmp_path)
    (entorno["dir_skills"] / "programador" / "SKILL.md").write_text(
        "# Skill sin bloque de modelo\n\nRelleno suficiente para no fallar por tamano minimo.\n",
        encoding="utf-8",
    )
    resultado = _verificar(entorno)
    assert resultado["ok"] is False
    assert any("MODELO REQUERIDO" in fallo for fallo in resultado["fallos"])


def test_check_detecta_sello_huerfano(tmp_path):
    entorno = _entorno(tmp_path, roles=("programador", "despachador"))
    gob.sellar(
        None,
        origen="manual:alta-de-roles",
        aprobado_por="Nexo",
        dir_skills=entorno["dir_skills"],
        ruta_sello=entorno["ruta_sello"],
    )
    (entorno["dir_skills"] / "despachador" / "SKILL.md").unlink()
    resultado = _verificar(entorno)
    assert resultado["ok"] is False
    assert any("huerfano" in fallo for fallo in resultado["fallos"])


def test_check_detecta_propuesta_aprobada_y_rechazada(tmp_path):
    entorno = _entorno(tmp_path)
    _propuesta(entorno, aprobada=True, rechazada=True)
    resultado = _verificar(entorno)
    assert any("aprobada y rechazada" in fallo for fallo in resultado["fallos"])


def test_check_detecta_rechazo_sin_motivo(tmp_path):
    entorno = _entorno(tmp_path)
    _propuesta(entorno, aprobada=False, rechazada=True, motivo="   ")
    resultado = _verificar(entorno)
    assert any("rechazada sin motivo" in fallo for fallo in resultado["fallos"])


def test_check_detecta_leccion_pendiente_con_revisor(tmp_path):
    entorno = _entorno(tmp_path, lecciones=[_leccion(revisor="Jeremy")])
    resultado = _verificar(entorno)
    assert any("pendiente con revisor" in fallo for fallo in resultado["fallos"])


def test_check_detecta_aprobada_sin_fecha_de_revision(tmp_path):
    entorno = _entorno(
        tmp_path, lecciones=[_leccion(estado="aprobada", revisor="Nexo", fecha_revision=None)]
    )
    resultado = _verificar(entorno)
    assert any("sin fecha_revision" in fallo for fallo in resultado["fallos"])


def test_check_detecta_id_duplicado(tmp_path):
    entorno = _entorno(tmp_path, lecciones=[_leccion(), _leccion()])
    resultado = _verificar(entorno)
    assert any("id duplicado" in fallo for fallo in resultado["fallos"])


def test_sellar_con_ref_certifica_el_contenido_commiteado(tmp_path, monkeypatch):
    entorno = _entorno(tmp_path)
    monkeypatch.setattr(gob, "_contenido_en_ref", lambda rol, ref, *_a: _skill())
    gob.sellar(
        None,
        origen="manual:matriz-competencias-a55b004",
        aprobado_por="Jeremy",
        git_ref="HEAD",
        dir_skills=entorno["dir_skills"],
        ruta_sello=entorno["ruta_sello"],
    )
    sello = gob.cargar_sello(entorno["ruta_sello"])
    assert sello["roles"]["programador"]["ref"] == "HEAD"
    assert _verificar(entorno)["ok"] is True


def test_sellar_con_ref_bloquea_si_el_commiteado_rompe_el_contrato(tmp_path, monkeypatch):
    entorno = _entorno(tmp_path)
    monkeypatch.setattr(gob, "_contenido_en_ref", lambda rol, ref, *_a: "# sin bloque de modelo\n")
    with pytest.raises(gob.ErrorSello):
        gob.sellar(
            None,
            origen="manual:matriz-competencias-a55b004",
            aprobado_por="Jeremy",
            git_ref="HEAD",
            dir_skills=entorno["dir_skills"],
            ruta_sello=entorno["ruta_sello"],
        )
    assert not entorno["ruta_sello"].exists()


def test_sellar_con_ref_sin_git_falla_en_cerrado(tmp_path, monkeypatch):
    entorno = _entorno(tmp_path)
    monkeypatch.setattr(gob, "resolver_git", lambda *_a, **_k: None)
    with pytest.raises(gob.ErrorSello):
        gob.sellar(
            None,
            origen="manual:matriz-competencias-a55b004",
            aprobado_por="Jeremy",
            git_ref="HEAD",
            dir_skills=entorno["dir_skills"],
            ruta_sello=entorno["ruta_sello"],
        )


def test_cli_sellar_sin_aprobado_por_falla_en_cerrado():
    assert gob.main(["--sellar", "--todos", "--origen", "manual:x"]) == 2


def test_cli_sellar_sin_rol_ni_todos_devuelve_error():
    assert gob.main(["--sellar", "--origen", "manual:x", "--aprobado-por", "Jeremy"]) == 1
