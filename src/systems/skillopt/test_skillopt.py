"""Pruebas unitarias de SkillOpt (proponer, aplicar, listar) con dobles y tmp_path (sin red)."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from src.core import gen_indice_docs
from src.systems.evals import ejecutar_evals as runner
from src.systems.evals import juez as juez_mod
from src.systems.skillopt import _validacion as val
from src.systems.skillopt import aplicar, lecciones, listar, proponer, rechazar

BLOQUE_MODELO_PROG = (
    "## MODELO REQUERIDO (Directiva de Spawn)\n"
    "- **Modelo:** `openrouter/@preset/ejecutor-cohere-fp8`\n"
    "- **Prioridad:** `mid`\n"
    "- **Justificación:** Desarrollo Python y QA.\n"
    "- **Regla:** Despachar este rol SIEMPRE por la via que FUERZA el modelo. "
    "PROHIBIDO `team_run_task`."
)

SKILL_ACTUAL_PROG = (
    "# Skill: Aula\n"
    "**Rol:** `programador`.\n\n"
    + BLOQUE_MODELO_PROG
    + "\n\nRol: Ingeniera Python senior.\n\n### Foco\n- Pruebas con pytest.\n"
)

SKILL_PROPUESTO_VALIDO = (
    "# Skill: Aula\n"
    "**Rol:** `programador`.\n\n"
    + BLOQUE_MODELO_PROG
    + "\n\nRol: Ingeniera Python senior.\n\n### Foco\n"
    "- Pruebas con pytest y ruff.\n"
    "- Citar archivos y lineas exactas en respuestas de solo lectura.\n"
)


def _preparar_entorno_skill(tmp_path):
    dir_skills = tmp_path / "skills"
    (dir_skills / "programador").mkdir(parents=True)
    (dir_skills / "programador" / "SKILL.md").write_text(SKILL_ACTUAL_PROG, encoding="utf-8")

    registro = tmp_path / "lecciones.jsonl"
    item = lecciones.agregar_leccion(
        "Citar siempre archivo y codigo de salida.", rol="programador", registro=registro
    )
    lecciones.revisar_leccion(item["id"], estado="aprobada", revisor="Jeremy", registro=registro)
    pendiente = lecciones.agregar_leccion(
        "Leccion pendiente que no debe entrar.", rol="programador", registro=registro
    )

    dir_logs = tmp_path / "logs_evals"
    dir_logs.mkdir()
    (dir_logs / "resultados_20261215_120000.json").write_text(
        json.dumps(
            {
                "tareas": {
                    "casos": [
                        {
                            "id": "T01",
                            "rol_esperado": "programador",
                            "estado": "ok",
                            "puntaje": 6.0,
                            "cumple_criterios": [True, False],
                            "justificacion": "Falto citar codigo de salida.",
                        }
                    ]
                }
            }
        ),
        encoding="utf-8",
    )

    dir_propuestas = tmp_path / "propuestas"
    return {
        "dir_skills": dir_skills,
        "registro": registro,
        "dir_logs": dir_logs,
        "dir_propuestas": dir_propuestas,
        "aprobada_id": item["id"],
        "pendiente_id": pendiente["id"],
    }


def _casos_prueba():
    return [
        {
            "id": "T01",
            "tipo": "tarea",
            "consulta": "Explica audit_secrets",
            "rol_esperado": "programador",
            "criterios": ["c1", "c2"],
        },
        {
            "id": "T08",
            "tipo": "tarea",
            "consulta": "Explica log_execution",
            "rol_esperado": "programador",
            "criterios": ["c1", "c2"],
        },
    ]


def _config_evals(tope=0.10):
    return {
        "juez": "agy",
        "modelo_juez_agy": "gemini-4-neon-high",
        "muestra_calibracion": 0.5,
        "modelo_juez": "anthropic/claude-haiku-5.5",
        "max_tokens_juez": 400,
        "tope_usd": tope,
        "costo_estimado_caso_usd": 0.015,
        "timeout_agente_s": 60,
        "max_caracteres_respuesta": 6000,
        "dir_clones": "unused",
    }


def _simular_agy_y_llave(monkeypatch, *, clave: str = "clave-falsa") -> None:
    """Aisla SkillOpt de `agy` instalado y del archivo de llaves real (CI sin agy ni secretos)."""
    monkeypatch.setattr(juez_mod, "encontrar_agy", lambda: "agy")
    monkeypatch.setattr(juez_mod, "obtener_api_key", lambda *_a, **_k: clave)
    monkeypatch.setattr(runner, "obtener_api_key", lambda *_a, **_k: clave)


def test_proponer_con_agy_simulado_evaluacion_y_archivos(tmp_path, monkeypatch):
    env = _preparar_entorno_skill(tmp_path)
    llamadas_agy = []

    def fake_agy_run(cmd, **kwargs):
        llamadas_agy.append({"cmd": cmd, "cwd": Path(kwargs["cwd"])})
        assert "--mode" in cmd and cmd[cmd.index("--mode") + 1] == "plan"
        assert "--sandbox" in cmd
        assert "--print-timeout" in cmd and cmd[cmd.index("--print-timeout") + 1] == "10m"
        assert "--output-format" in cmd and cmd[cmd.index("--output-format") + 1] == "text"
        # cwd debe ser una carpeta temporal fuera del repo
        assert Path(kwargs["cwd"]).resolve() != val.RAIZ_REPO.resolve()
        prompt = cmd[cmd.index("-p") + 1]
        assert "Citar siempre archivo y codigo de salida." in prompt
        assert "Leccion pendiente que no debe entrar." not in prompt
        return subprocess.CompletedProcess(
            cmd, 0, stdout="```markdown\n" + SKILL_PROPUESTO_VALIDO + "```", stderr=""
        )

    lecturas_skill_en_clon = []

    def preparar(destino):
        d = Path(destino)
        skill = d / "src" / "skills" / "programador" / "SKILL.md"
        skill.parent.mkdir(parents=True, exist_ok=True)
        skill.write_text(SKILL_ACTUAL_PROG, encoding="utf-8")
        return d

    def despachar(clon, rol, consulta, timeout_s):
        contenido = (Path(clon) / "src" / "skills" / rol / "SKILL.md").read_text(encoding="utf-8")
        es_propuesto = "Citar archivos y lineas exactas" in contenido
        lecturas_skill_en_clon.append((consulta, es_propuesto))
        return {
            "rc": 0,
            "estado": "ok",
            "texto": "respuesta mejorada" if es_propuesto else "respuesta base",
            "costo_usd": 0.004,
            "cierre": {"estado": "completado"},
            "duracion_s": 1.0,
        }

    def juzgar_agy(caso, respuesta, *, modelo, max_caracteres):
        puntaje = 9.0 if "mejorada" in respuesta else 6.0
        cumple = [True, True] if "mejorada" in respuesta else [True, False]
        return {
            "estado": "ok",
            "puntaje": puntaje,
            "cumple_criterios": cumple,
            "justificacion": "evaluado con agy",
            "costo_usd": 0.0,
            "error": None,
            "crudo": None,
        }

    def juzgar_or(caso, respuesta, *, api_key, modelo, max_tokens, max_caracteres):
        return {
            "estado": "ok",
            "puntaje": 8.0 if "mejorada" in respuesta else 6.0,
            "cumple_criterios": [True, True],
            "justificacion": "calibracion haiku",
            "costo_usd": 0.001,
            "error": None,
            "crudo": None,
        }

    raiz_falsa = tmp_path / "repo_falso"
    raiz_falsa.mkdir()

    # Simular encontrar_agy y obtener_api_key (juez + ejecutar_evals) para no depender de agy ni llaves reales
    _simular_agy_y_llave(monkeypatch, clave="clave-falsa-calibracion")
    res = proponer.proponer_mejora(
        "programador",
        tope_usd=0.10,
        dir_skills=env["dir_skills"],
        dir_propuestas=env["dir_propuestas"],
        dir_logs_evals=env["dir_logs"],
        ruta_registro=env["registro"],
        casos=_casos_prueba(),
        config_evals=_config_evals(0.10),
        ejecutar_agy_fn=fake_agy_run,
        despachar=despachar,
        juzgar=juzgar_or,
        juzgar_agy=juzgar_agy,
        preparar=preparar,
        borrar=lambda c: shutil.rmtree(c, ignore_errors=True),
        git_status_fn=lambda _p: "",
        raiz=raiz_falsa,
        dir_clones=tmp_path / "clones",
        imprimir=lambda *_: None,
    )

    assert len(llamadas_agy) == 1
    # Cada caso corrio dos veces: una sin propuesta y otra con propuesta
    assert lecturas_skill_en_clon == [
        ("Explica audit_secrets", False),
        ("Explica audit_secrets", True),
        ("Explica log_execution", False),
        ("Explica log_execution", True),
    ]

    prop_dir = Path(res["propuesta_dir"])
    assert (prop_dir / "SKILL.propuesto.md").is_file()
    diff_txt = (prop_dir / "cambios.diff").read_text(encoding="utf-8")
    assert "+- Citar archivos y lineas exactas" in diff_txt
    ev = json.loads((prop_dir / "evaluacion.json").read_text(encoding="utf-8"))
    assert ev["resumen"]["puntaje_medio_antes"] == 6.0
    assert ev["resumen"]["puntaje_medio_despues"] == 9.0
    assert ev["resumen"]["delta_medio"] == 3.0
    assert ev["resumen"]["calibracion"]["n"] >= 1

    resumen_txt = (prop_dir / "resumen.md").read_text(encoding="utf-8")
    assert "pendiente de aprobación" in resumen_txt
    # Ficha YAML valida para gen_indice_docs
    datos_ficha, err_ficha = gen_indice_docs._parsear_ficha(resumen_txt)
    assert err_ficha is None and datos_ficha is not None
    assert gen_indice_docs._validar_ficha(datos_ficha, set()) == []
    # El SKILL.md real del repo/tmp no se modifico automaticamente
    assert (env["dir_skills"] / "programador" / "SKILL.md").read_text(encoding="utf-8") == SKILL_ACTUAL_PROG


def test_proponer_rechaza_si_cambia_modelo_requerido(tmp_path):
    env = _preparar_entorno_skill(tmp_path)
    propuesta_invalida = SKILL_PROPUESTO_VALIDO.replace(
        "openrouter/@preset/ejecutor-cohere-fp8", "anthropic/claude-opus-5.5"
    )
    with pytest.raises(val.ErrorPropuesta, match="MODELO REQUERIDO"):
        proponer.proponer_mejora(
            "programador",
            sin_evaluar=True,
            dir_skills=env["dir_skills"],
            dir_propuestas=env["dir_propuestas"],
            dir_logs_evals=env["dir_logs"],
            ruta_registro=env["registro"],
            casos=_casos_prueba(),
            config_evals=_config_evals(),
            generar_fn=lambda _p, _m: propuesta_invalida,
        )
    assert not env["dir_propuestas"].exists() or list(env["dir_propuestas"].iterdir()) == []


def test_proponer_respeta_tope_de_costo(tmp_path):
    env = _preparar_entorno_skill(tmp_path)
    despachos = []

    def preparar(destino):
        d = Path(destino)
        d.mkdir(parents=True, exist_ok=True)
        return d

    def despachar(clon, rol, consulta, timeout_s):
        despachos.append(consulta)
        return {"rc": 0, "estado": "ok", "texto": "ok", "costo_usd": 0.025, "duracion_s": 1.0}

    def juzgar_agy(caso, respuesta, *, modelo, max_caracteres):
        return {"estado": "ok", "puntaje": 7.0, "cumple_criterios": [True, True], "justificacion": "ok", "costo_usd": 0.0}

    res = proponer.proponer_mejora(
        "programador",
        tope_usd=0.03,
        dir_skills=env["dir_skills"],
        dir_propuestas=env["dir_propuestas"],
        dir_logs_evals=env["dir_logs"],
        ruta_registro=env["registro"],
        casos=_casos_prueba(),
        config_evals={**_config_evals(0.03), "muestra_calibracion": 0.0},
        generar_fn=lambda _p, _m: SKILL_PROPUESTO_VALIDO,
        despachar=despachar,
        juzgar_agy=juzgar_agy,
        preparar=preparar,
        borrar=lambda c: shutil.rmtree(c, ignore_errors=True),
        git_status_fn=lambda _p: "",
        raiz=tmp_path,
        dir_clones=tmp_path / "clones",
        imprimir=lambda *_: None,
    )
    # Solo alcanza para el baseline de T01 (0.025); luego 0.025 + 0.015 > 0.03 => se detiene
    assert len(despachos) == 1
    assert res["resumen"]["detenido_por_tope"] is True


def test_aplicar_exige_aprobado_por_y_valida_modelo_requerido(tmp_path):
    env = _preparar_entorno_skill(tmp_path)
    res = proponer.proponer_mejora(
        "programador",
        sin_evaluar=True,
        dir_skills=env["dir_skills"],
        dir_propuestas=env["dir_propuestas"],
        dir_logs_evals=env["dir_logs"],
        ruta_registro=env["registro"],
        casos=[],
        config_evals=_config_evals(),
        generar_fn=lambda _p, _m: SKILL_PROPUESTO_VALIDO,
    )
    prop_dir = Path(res["propuesta_dir"])

    # Sin --aprobado-por no hace nada
    with pytest.raises(val.ErrorPropuesta, match="Jeremy"):
        aplicar.aplicar_propuesta(prop_dir, aprobado_por=None, dir_skills=env["dir_skills"])
    assert (env["dir_skills"] / "programador" / "SKILL.md").read_text(encoding="utf-8") == SKILL_ACTUAL_PROG
    assert not (prop_dir / "aprobacion.json").exists()

    # Con revisor no autorizado tampoco hace nada
    with pytest.raises(val.ErrorPropuesta, match="Jeremy"):
        aplicar.aplicar_propuesta(prop_dir, aprobado_por="Cline", dir_skills=env["dir_skills"])
    assert not (prop_dir / "aprobacion.json").exists()

    # Listar muestra pendiente antes de aprobar
    pendientes = listar.listar_propuestas(dir_propuestas=env["dir_propuestas"], estado="pendiente")
    assert len(pendientes) == 1 and pendientes[0]["estado"] == "pendiente"

    # Aplicar con Nexo
    aprob = aplicar.aplicar_propuesta(prop_dir, aprobado_por="Nexo", dir_skills=env["dir_skills"])
    assert aprob["aprobado_por"] == "Nexo"
    assert (env["dir_skills"] / "programador" / "SKILL.md").read_text(encoding="utf-8") == SKILL_PROPUESTO_VALIDO
    assert (prop_dir / "aprobacion.json").is_file()
    assert "aprobada (Nexo," in (prop_dir / "resumen.md").read_text(encoding="utf-8")

    aprobadas = listar.listar_propuestas(dir_propuestas=env["dir_propuestas"], estado="aprobada")
    assert len(aprobadas) == 1 and aprobadas[0]["aprobado_por"] == "Nexo"


def test_aplicar_rechaza_si_propuesta_fue_alterada_en_modelo_requerido(tmp_path):
    env = _preparar_entorno_skill(tmp_path)
    res = proponer.proponer_mejora(
        "programador",
        sin_evaluar=True,
        dir_skills=env["dir_skills"],
        dir_propuestas=env["dir_propuestas"],
        dir_logs_evals=env["dir_logs"],
        ruta_registro=env["registro"],
        casos=[],
        config_evals=_config_evals(),
        generar_fn=lambda _p, _m: SKILL_PROPUESTO_VALIDO,
    )
    prop_dir = Path(res["propuesta_dir"])
    (prop_dir / "SKILL.propuesto.md").write_text(
        SKILL_PROPUESTO_VALIDO.replace("mid", "max"), encoding="utf-8"
    )
    with pytest.raises(val.ErrorPropuesta, match="MODELO REQUERIDO"):
        aplicar.aplicar_propuesta(prop_dir, aprobado_por="Jeremy", dir_skills=env["dir_skills"])
    assert (env["dir_skills"] / "programador" / "SKILL.md").read_text(encoding="utf-8") == SKILL_ACTUAL_PROG


def test_cli_aplicar_sin_aprobado_por_no_aplica_nada(tmp_path):
    env = _preparar_entorno_skill(tmp_path)
    res = proponer.proponer_mejora(
        "programador",
        sin_evaluar=True,
        dir_skills=env["dir_skills"],
        dir_propuestas=env["dir_propuestas"],
        dir_logs_evals=env["dir_logs"],
        ruta_registro=env["registro"],
        casos=[],
        config_evals=_config_evals(),
        generar_fn=lambda _p, _m: SKILL_PROPUESTO_VALIDO,
    )
    prop_dir = Path(res["propuesta_dir"])
    assert aplicar.main(["--propuesta", str(prop_dir)]) == 1
    assert not (prop_dir / "aprobacion.json").exists()


def test_proponer_recomendacion_no_concluyente_sin_promediar_ceros(tmp_path):
    env = _preparar_entorno_skill(tmp_path)

    def preparar(destino):
        d = Path(destino)
        skill = d / "src" / "skills" / "programador" / "SKILL.md"
        skill.parent.mkdir(parents=True, exist_ok=True)
        skill.write_text(SKILL_ACTUAL_PROG, encoding="utf-8")
        return d

    # Escenario del incidente: T01 falla en 'despues' (alcance_violado) y T08 falla en 'antes'
    def despachar(clon, _rol, _consulta, _timeout):
        nombre = Path(clon).name
        if "_p0" in nombre or "_a1" in nombre:
            extra = Path(clon) / "src" / "otra_cosa.py"
            extra.parent.mkdir(parents=True, exist_ok=True)
            extra.write_text("tocado por el agente", encoding="utf-8")
        return {"rc": 0, "estado": "ok", "texto": "respuesta", "costo_usd": 0.001, "duracion_s": 1.0}

    def git_status(ruta):
        if Path(ruta) == tmp_path:
            return ""
        return " M src/otra_cosa.py" if (Path(ruta) / "src" / "otra_cosa.py").exists() else ""

    res = proponer.proponer_mejora(
        "programador",
        tope_usd=0.10,
        dir_skills=env["dir_skills"],
        dir_propuestas=env["dir_propuestas"],
        dir_logs_evals=env["dir_logs"],
        ruta_registro=env["registro"],
        casos=_casos_prueba(),
        config_evals={**_config_evals(0.10), "muestra_calibracion": 0.0},
        generar_fn=lambda _p, _m: SKILL_PROPUESTO_VALIDO,
        despachar=despachar,
        juzgar_agy=lambda *a, **k: {
            "estado": "ok",
            "puntaje": 9.0,
            "cumple_criterios": [True, True],
            "justificacion": "ok",
            "costo_usd": 0.0,
        },
        preparar=preparar,
        borrar=lambda c: shutil.rmtree(c, ignore_errors=True),
        git_status_fn=git_status,
        raiz=tmp_path,
        dir_clones=tmp_path / "clones",
        imprimir=lambda *_: None,
    )
    assert res["recomendacion"].startswith("no concluyente")
    assert "T01" in res["recomendacion"]
    assert "T08" in res["recomendacion"]
    assert "alcance_violado" in res["recomendacion"]
    assert res["resumen"]["casos_evaluados"] == 0
    assert res["resumen"]["puntaje_medio_antes"] is None
    assert res["resumen"]["puntaje_medio_despues"] is None
    assert res["resumen"]["delta_medio"] is None

    prop_dir = Path(res["propuesta_dir"])
    resumen_txt = (prop_dir / "resumen.md").read_text(encoding="utf-8")
    assert "no concluyente" in resumen_txt
    assert "solo pares válidos" in resumen_txt
    assert "Casos no concluyentes" in resumen_txt
    datos_ficha, err_ficha = gen_indice_docs._parsear_ficha(resumen_txt)
    assert err_ficha is None and datos_ficha is not None
    assert gen_indice_docs._validar_ficha(datos_ficha, set()) == []


def test_proponer_promedia_solo_pares_validos_si_hay_un_caso_no_concluyente(tmp_path):
    env = _preparar_entorno_skill(tmp_path)

    def preparar(destino):
        d = Path(destino)
        skill = d / "src" / "skills" / "programador" / "SKILL.md"
        skill.parent.mkdir(parents=True, exist_ok=True)
        skill.write_text(SKILL_ACTUAL_PROG, encoding="utf-8")
        return d

    def despachar(clon, rol, _consulta, _timeout):
        contenido = (Path(clon) / "src" / "skills" / rol / "SKILL.md").read_text(encoding="utf-8")
        es_propuesto = "Citar archivos y lineas exactas" in contenido
        if "_p1" in Path(clon).name:
            extra = Path(clon) / "src" / "extra.py"
            extra.parent.mkdir(parents=True, exist_ok=True)
            extra.write_text("tocado por el agente", encoding="utf-8")
        return {
            "rc": 0,
            "estado": "ok",
            "texto": "mejorada" if es_propuesto else "base",
            "costo_usd": 0.001,
            "duracion_s": 1.0,
        }

    def git_status(ruta):
        # T08 despues viola alcance; T01 pasa en ambas variantes
        if Path(ruta) == tmp_path:
            return ""
        return " M src/extra.py" if (Path(ruta) / "src" / "extra.py").exists() else ""

    def juzgar_agy(caso, respuesta, *, modelo, max_caracteres):
        if caso["id"] == "T08":
            # T08 antes saca 10.0; no debe entrar al promedio porque T08 despues fallo
            return {
                "estado": "ok",
                "puntaje": 10.0,
                "cumple_criterios": [True, True],
                "justificacion": "ok",
                "costo_usd": 0.0,
            }
        return {
            "estado": "ok",
            "puntaje": 9.0 if respuesta == "mejorada" else 6.0,
            "cumple_criterios": [True, True],
            "justificacion": "ok",
            "costo_usd": 0.0,
        }

    res = proponer.proponer_mejora(
        "programador",
        tope_usd=0.10,
        dir_skills=env["dir_skills"],
        dir_propuestas=env["dir_propuestas"],
        dir_logs_evals=env["dir_logs"],
        ruta_registro=env["registro"],
        casos=_casos_prueba(),
        config_evals={**_config_evals(0.10), "muestra_calibracion": 0.0},
        generar_fn=lambda _p, _m: SKILL_PROPUESTO_VALIDO,
        despachar=despachar,
        juzgar_agy=juzgar_agy,
        preparar=preparar,
        borrar=lambda c: shutil.rmtree(c, ignore_errors=True),
        git_status_fn=git_status,
        raiz=tmp_path,
        dir_clones=tmp_path / "clones",
        imprimir=lambda *_: None,
    )
    assert res["recomendacion"].startswith("no concluyente")
    assert "T08" in res["recomendacion"]
    assert "T01" not in res["recomendacion"]
    # Promedio solo con el par valido (T01: 6.0 -> 9.0), excluyendo T08 (10.0 -> 0.0)
    assert res["resumen"]["casos_evaluados"] == 1
    assert res["resumen"]["puntaje_medio_antes"] == 6.0
    assert res["resumen"]["puntaje_medio_despues"] == 9.0
    assert res["resumen"]["delta_medio"] == 3.0


def test_proponer_pares_con_jueces_distintos_son_no_concluyentes_y_muestran_ambos(
    tmp_path, monkeypatch
):
    env = _preparar_entorno_skill(tmp_path)

    def preparar(destino):
        d = Path(destino)
        skill = d / "src" / "skills" / "programador" / "SKILL.md"
        skill.parent.mkdir(parents=True, exist_ok=True)
        skill.write_text(SKILL_ACTUAL_PROG, encoding="utf-8")
        return d

    def despachar(clon, rol, _consulta, _timeout):
        contenido = (Path(clon) / "src" / "skills" / rol / "SKILL.md").read_text(encoding="utf-8")
        es_propuesto = "Citar archivos y lineas exactas" in contenido
        return {
            "rc": 0,
            "estado": "ok",
            "texto": "mejorada" if es_propuesto else "base",
            "costo_usd": 0.001,
            "duracion_s": 1.0,
        }

    # En T01: antes usa agy (6.0), despues cae a fallback Haiku (9.0) -> jueces distintos!
    # En T08: ambos usan agy (6.0 -> 8.0) -> unico par valido.
    def juzgar_agy(caso, respuesta, *, modelo, max_caracteres):
        if caso["id"] == "T01" and respuesta == "mejorada":
            return {
                "estado": "error_juez",
                "puntaje": None,
                "cumple_criterios": [],
                "justificacion": "",
                "costo_usd": 0.0,
                "error": "agy sin cuota",
                "crudo": None,
            }
        return {
            "estado": "ok",
            "puntaje": 8.0 if respuesta == "mejorada" else 6.0,
            "cumple_criterios": [True, True],
            "justificacion": "ok agy",
            "costo_usd": 0.0,
            "error": None,
            "crudo": None,
        }

    def juzgar_or(caso, respuesta, *, api_key, modelo, max_tokens, max_caracteres):
        return {
            "estado": "ok",
            "puntaje": 9.0,
            "cumple_criterios": [True, True],
            "justificacion": "fallback haiku",
            "costo_usd": 0.001,
            "error": None,
            "crudo": None,
        }

    _simular_agy_y_llave(monkeypatch, clave="clave-falsa")
    res = proponer.proponer_mejora(
        "programador",
        tope_usd=0.10,
        dir_skills=env["dir_skills"],
        dir_propuestas=env["dir_propuestas"],
        dir_logs_evals=env["dir_logs"],
        ruta_registro=env["registro"],
        casos=_casos_prueba(),
        config_evals={**_config_evals(0.10), "muestra_calibracion": 0.0},
        generar_fn=lambda _p, _m: SKILL_PROPUESTO_VALIDO,
        despachar=despachar,
        juzgar=juzgar_or,
        juzgar_agy=juzgar_agy,
        preparar=preparar,
        borrar=lambda c: shutil.rmtree(c, ignore_errors=True),
        git_status_fn=lambda _p: "",
        raiz=tmp_path,
        dir_clones=tmp_path / "clones",
        imprimir=lambda *_: None,
    )

    assert res["recomendacion"].startswith("no concluyente")
    assert "T01" in res["recomendacion"]
    assert "jueces distintos" in res["recomendacion"]
    # Solo T08 entra al promedio (6.0 -> 8.0)
    assert res["resumen"]["casos_evaluados"] == 1
    assert res["resumen"]["puntaje_medio_antes"] == 6.0
    assert res["resumen"]["puntaje_medio_despues"] == 8.0
    assert res["resumen"]["delta_medio"] == 2.0

    prop_dir = Path(res["propuesta_dir"])
    ev = json.loads((prop_dir / "evaluacion.json").read_text(encoding="utf-8"))
    assert ev["casos"][0]["delta_puntaje"] is None
    assert ev["casos"][1]["delta_puntaje"] == 2.0

    resumen_txt = (prop_dir / "resumen.md").read_text(encoding="utf-8")
    assert "agy:gemini-4-neon-high / openrouter:anthropic/claude-haiku-5.5" in resumen_txt
    # Frontmatter con comillas JSON validas aun con ": " en recomendacion
    datos_ficha, err_ficha = gen_indice_docs._parsear_ficha(resumen_txt)
    assert err_ficha is None and datos_ficha is not None
    assert datos_ficha["tema"].startswith('"') and datos_ficha["resumen"].startswith('"')
    assert json.loads(datos_ficha["resumen"]).startswith("Propuesta SkillOpt para programador")
    assert gen_indice_docs._validar_ficha(datos_ficha, set()) == []


def test_aplicar_rechaza_si_skill_base_cambio_desde_propuesta(tmp_path):
    env = _preparar_entorno_skill(tmp_path)
    res = proponer.proponer_mejora(
        "programador",
        sin_evaluar=True,
        dir_skills=env["dir_skills"],
        dir_propuestas=env["dir_propuestas"],
        dir_logs_evals=env["dir_logs"],
        ruta_registro=env["registro"],
        casos=[],
        config_evals=_config_evals(),
        generar_fn=lambda _p, _m: SKILL_PROPUESTO_VALIDO,
    )
    prop_dir = Path(res["propuesta_dir"])
    ev = json.loads((prop_dir / "evaluacion.json").read_text(encoding="utf-8"))
    assert ev["sha256_skill_base"] == val.sha256_texto(SKILL_ACTUAL_PROG)

    # Alguien edita el SKILL.md actual despues de proponer (conservando MODELO REQUERIDO)
    skill_editado = SKILL_ACTUAL_PROG + "\n- Regla manual agregada luego.\n"
    (env["dir_skills"] / "programador" / "SKILL.md").write_text(skill_editado, encoding="utf-8")

    with pytest.raises(val.ErrorPropuesta, match="cambio desde que se genero"):
        aplicar.aplicar_propuesta(prop_dir, aprobado_por="Jeremy", dir_skills=env["dir_skills"])
    assert (env["dir_skills"] / "programador" / "SKILL.md").read_text(encoding="utf-8") == skill_editado
    assert not (prop_dir / "aprobacion.json").exists()


def test_aplicar_rechaza_si_falta_sha256_skill_base(tmp_path):
    env = _preparar_entorno_skill(tmp_path)
    res = proponer.proponer_mejora(
        "programador",
        sin_evaluar=True,
        dir_skills=env["dir_skills"],
        dir_propuestas=env["dir_propuestas"],
        dir_logs_evals=env["dir_logs"],
        ruta_registro=env["registro"],
        casos=[],
        config_evals=_config_evals(),
        generar_fn=lambda _p, _m: SKILL_PROPUESTO_VALIDO,
    )
    prop_dir = Path(res["propuesta_dir"])
    ev_path = prop_dir / "evaluacion.json"
    ev = json.loads(ev_path.read_text(encoding="utf-8"))
    ev.pop("sha256_skill_base", None)
    ev_path.write_text(json.dumps(ev, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    with pytest.raises(val.ErrorPropuesta, match="Regenera la propuesta"):
        aplicar.aplicar_propuesta(prop_dir, aprobado_por="Jeremy", dir_skills=env["dir_skills"])
    assert (env["dir_skills"] / "programador" / "SKILL.md").read_text(encoding="utf-8") == SKILL_ACTUAL_PROG
    assert not (prop_dir / "aprobacion.json").exists()
    assert "pendiente de aprobación" in (prop_dir / "resumen.md").read_text(encoding="utf-8")

    ev_path.unlink()
    with pytest.raises(val.ErrorPropuesta, match="Regenera la propuesta"):
        aplicar.aplicar_propuesta(prop_dir, aprobado_por="Nexo", dir_skills=env["dir_skills"])
    assert (env["dir_skills"] / "programador" / "SKILL.md").read_text(encoding="utf-8") == SKILL_ACTUAL_PROG
    assert not (prop_dir / "aprobacion.json").exists()


def test_validacion_rechaza_doble_cabecera_o_directiva_modelo_extra():
    doble_cabecera = (
        SKILL_PROPUESTO_VALIDO
        + "\n## MODELO REQUERIDO (copia falsa)\n- **Modelo:** `otro/modelo`\n"
    )
    errs1 = val.validar_skill_propuesto(SKILL_ACTUAL_PROG, doble_cabecera, "programador")
    assert any("mas de una cabecera" in e for e in errs1)

    directiva_tras_linea_en_blanco = SKILL_PROPUESTO_VALIDO.replace(
        "Rol: Ingeniera Python senior.",
        "- **Modelo:** `otro/modelo`\n\nRol: Ingeniera Python senior.",
    )
    errs2 = val.validar_skill_propuesto(
        SKILL_ACTUAL_PROG, directiva_tras_linea_en_blanco, "programador"
    )
    assert errs2

    directiva_al_final = SKILL_PROPUESTO_VALIDO + "\n- **Regla:** otra regla inventada\n"
    errs3 = val.validar_skill_propuesto(SKILL_ACTUAL_PROG, directiva_al_final, "programador")
    assert any("directiva de modelo fuera" in e for e in errs3)


def test_proponer_valida_entradas_antes_de_llamar_agy(tmp_path):
    env = _preparar_entorno_skill(tmp_path)
    llamadas = []

    def agy_prohibido(_prompt, _modelo):
        llamadas.append(1)
        return SKILL_PROPUESTO_VALIDO

    # 1) --casos < 1 falla sin llamar a agy
    with pytest.raises(val.ErrorPropuesta, match="--casos debe ser >= 1"):
        proponer.proponer_mejora(
            "programador",
            n_casos=0,
            dir_skills=env["dir_skills"],
            dir_propuestas=env["dir_propuestas"],
            dir_logs_evals=env["dir_logs"],
            ruta_registro=env["registro"],
            casos=_casos_prueba(),
            config_evals=_config_evals(),
            generar_fn=agy_prohibido,
        )
    assert llamadas == []

    # 2) SKILL.md actual sin MODELO REQUERIDO falla sin llamar a agy
    (env["dir_skills"] / "programador" / "SKILL.md").write_text(
        "# Skill sin directiva\n" + ("x" * 100), encoding="utf-8"
    )
    with pytest.raises(val.ErrorPropuesta, match="MODELO REQUERIDO"):
        proponer.proponer_mejora(
            "programador",
            dir_skills=env["dir_skills"],
            dir_propuestas=env["dir_propuestas"],
            dir_logs_evals=env["dir_logs"],
            ruta_registro=env["registro"],
            casos=_casos_prueba(),
            config_evals=_config_evals(),
            generar_fn=agy_prohibido,
        )
    assert llamadas == []


def test_rechazar_propuesta_y_fail_closed_con_aplicar(tmp_path):
    env = _preparar_entorno_skill(tmp_path)
    res = proponer.proponer_mejora(
        "programador",
        sin_evaluar=True,
        dir_skills=env["dir_skills"],
        dir_propuestas=env["dir_propuestas"],
        dir_logs_evals=env["dir_logs"],
        ruta_registro=env["registro"],
        casos=[],
        config_evals=_config_evals(),
        generar_fn=lambda _p, _m: SKILL_PROPUESTO_VALIDO,
    )
    prop_dir = Path(res["propuesta_dir"])

    # Exige revisor valido y motivo no vacio
    with pytest.raises(val.ErrorPropuesta, match="Jeremy"):
        rechazar.rechazar_propuesta(prop_dir, rechazado_por=None, motivo="regresion")
    with pytest.raises(val.ErrorPropuesta, match="motivo"):
        rechazar.rechazar_propuesta(prop_dir, rechazado_por="Jeremy", motivo="   ")
    assert not (prop_dir / "rechazo.json").exists()

    # Rechazo valido por Jeremy
    datos_rechazo = rechazar.rechazar_propuesta(
        prop_dir,
        rechazado_por="Jeremy",
        motivo="empeora puntaje 9.0->8.5",
    )
    assert datos_rechazo["estado"] == "rechazada"
    assert datos_rechazo["rechazado_por"] == "Jeremy"
    assert (prop_dir / "rechazo.json").is_file()
    resumen_txt = (prop_dir / "resumen.md").read_text(encoding="utf-8")
    assert "- **Estado:** rechazada (Jeremy," in resumen_txt
    assert "empeora puntaje 9.0->8.5" in resumen_txt
    # No modifica SKILL.md
    assert (env["dir_skills"] / "programador" / "SKILL.md").read_text(encoding="utf-8") == SKILL_ACTUAL_PROG

    # listar muestra estado=rechazada y filtra por --estado rechazada
    rechazadas = listar.listar_propuestas(dir_propuestas=env["dir_propuestas"], estado="rechazada")
    assert len(rechazadas) == 1
    assert rechazadas[0]["estado"] == "rechazada"
    assert rechazadas[0]["rechazado_por"] == "Jeremy"
    assert listar.listar_propuestas(dir_propuestas=env["dir_propuestas"], estado="pendiente") == []
    assert "estado=rechazada por Jeremy" in listar._formatear(rechazadas)

    # No se puede aplicar una propuesta ya rechazada ni rechazar dos veces
    with pytest.raises(val.ErrorPropuesta, match="rechazada previamente"):
        aplicar.aplicar_propuesta(prop_dir, aprobado_por="Jeremy", dir_skills=env["dir_skills"])
    with pytest.raises(val.ErrorPropuesta, match="rechazada previamente"):
        rechazar.rechazar_propuesta(prop_dir, rechazado_por="Nexo", motivo="otro")
    assert (env["dir_skills"] / "programador" / "SKILL.md").read_text(encoding="utf-8") == SKILL_ACTUAL_PROG


def test_no_se_puede_rechazar_propuesta_ya_aprobada(tmp_path):
    env = _preparar_entorno_skill(tmp_path)
    res = proponer.proponer_mejora(
        "programador",
        sin_evaluar=True,
        dir_skills=env["dir_skills"],
        dir_propuestas=env["dir_propuestas"],
        dir_logs_evals=env["dir_logs"],
        ruta_registro=env["registro"],
        casos=[],
        config_evals=_config_evals(),
        generar_fn=lambda _p, _m: SKILL_PROPUESTO_VALIDO,
    )
    prop_dir = Path(res["propuesta_dir"])
    aplicar.aplicar_propuesta(prop_dir, aprobado_por="Nexo", dir_skills=env["dir_skills"])

    with pytest.raises(val.ErrorPropuesta, match="aprobada previamente"):
        rechazar.rechazar_propuesta(prop_dir, rechazado_por="Jeremy", motivo="tarde")
    assert not (prop_dir / "rechazo.json").exists()


