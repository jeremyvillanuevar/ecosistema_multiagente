"""Pruebas del runner del banco: tope de costo, chequeos deterministas y CLI.

El juez y el despacho son funciones inyectadas: ninguna prueba abre `.env` ni llama a
OpenRouter; el clon se simula con directorios temporales.
"""

import json
import shutil
from pathlib import Path

import pytest

from src.systems.evals import ejecutar_evals as runner

CONFIG = {
    "modelo_juez": "anthropic/claude-haiku-5.5",
    "max_tokens_juez": 400,
    "tope_usd": 0.05,
    "costo_estimado_caso_usd": 0.015,
    "timeout_agente_s": 600,
    "dir_clones": "C:\\Proyectos\\evals_clones",
}


def _casos(n=5):
    return [
        {
            "id": f"T0{i}",
            "tipo": "tarea",
            "consulta": f"pregunta {i}",
            "rol_esperado": "programador",
            "criterios": ["a", "b"],
        }
        for i in range(1, n + 1)
    ]


def _deps(
    raiz,
    *,
    costos=None,
    costo_juez=0.0,
    alcance="",
    rc=0,
    despachar_error=False,
    principal_cambia=False,
):
    """Dependencias simuladas: registran llamadas y nunca tocan red ni disco real."""
    costos = list(costos or [0.001] * 20)
    llamadas = {"preparar": [], "despachar": [], "juzgar": [], "borrar": []}
    estado = {"principal": 0}

    def preparar(destino):
        destino = Path(destino)
        destino.mkdir(parents=True, exist_ok=True)
        llamadas["preparar"].append(destino)
        return destino

    def despachar(clon, rol, consulta, timeout_s):
        llamadas["despachar"].append(
            {"clon": Path(clon), "rol": rol, "consulta": consulta, "timeout": timeout_s}
        )
        if despachar_error:
            raise RuntimeError("boom")
        return {
            "rc": rc,
            "texto": "respuesta del agente",
            "costo_usd": costos[len(llamadas["despachar"]) - 1],
            "cierre": {"estado": "procedencia_rechazada", "procedencia": "UNKNOWN"},
            "duracion_s": 1.0,
        }

    def juzgar(caso, respuesta, *, api_key, modelo, max_tokens, max_caracteres):
        llamadas["juzgar"].append(caso["id"])
        assert api_key == "clave-falsa"
        assert modelo == CONFIG["modelo_juez"]
        assert max_tokens == CONFIG["max_tokens_juez"]
        return {
            "estado": "ok",
            "puntaje": 7.0,
            "cumple_criterios": [True, True],
            "justificacion": "bien",
            "costo_usd": costo_juez,
            "crudo": None,
        }

    def borrar(clon):
        llamadas["borrar"].append(Path(clon))
        shutil.rmtree(clon, ignore_errors=True)

    def git_status(ruta):
        if Path(ruta) == Path(raiz) / "principal":
            estado["principal"] += 1
            return " M src/x.py" if principal_cambia and estado["principal"] > 1 else ""
        return alcance

    return llamadas, preparar, despachar, juzgar, borrar, git_status


def _correr(tmp_path, deps, casos=None, config=None):
    _llamadas, preparar, despachar, juzgar, borrar, git_status = deps
    raiz = tmp_path / "principal"
    raiz.mkdir(exist_ok=True)
    return runner.ejecutar_tareas(
        casos or _casos(),
        config or CONFIG,
        api_key="clave-falsa",
        despachar=despachar,
        juzgar=juzgar,
        preparar=preparar,
        borrar=borrar,
        git_status_fn=git_status,
        raiz=raiz,
        dir_clones=tmp_path / "clones",
        stamp="prueba",
        imprimir=lambda *_: None,
    )


def test_tope_detiene_antes_del_caso_que_lo_excederia(tmp_path):
    deps = _deps(tmp_path, costos=[0.04] * 5, costo_juez=0.0)
    resultado = _correr(tmp_path, deps)
    llamadas = deps[0]
    assert len(llamadas["despachar"]) == 1
    assert llamadas["juzgar"] == ["T01"]
    assert resultado["detenido_por_tope"] is True
    assert [c["estado"] for c in resultado["casos"]] == ["ok"] + ["omitido_por_tope"] * 4
    assert resultado["principal_modificado"] is False


def test_no_llama_al_juez_sobre_el_tope(tmp_path):
    config = {**CONFIG, "costo_estimado_caso_usd": 0.01}
    deps = _deps(tmp_path, costos=[0.05], costo_juez=0.0)
    resultado = _correr(tmp_path, deps, config=config)
    assert deps[0]["juzgar"] == []
    assert resultado["casos"][0]["estado"] == "sin_juicio_por_tope"


def test_alcance_violado_puntaje_cero_sin_juez(tmp_path):
    deps = _deps(tmp_path, alcance=" M src/systems/evals/x.py")
    resultado = _correr(tmp_path, deps)
    assert deps[0]["juzgar"] == []
    assert resultado["casos"][0]["estado"] == "alcance_violado"
    assert resultado["casos"][0]["puntaje"] == 0.0


def test_rc_distinto_de_cero_es_fallo_sin_juez(tmp_path):
    deps = _deps(tmp_path, rc=3)
    resultado = _correr(tmp_path, deps)
    assert deps[0]["juzgar"] == []
    assert resultado["casos"][0]["estado"] == "fallo_despacho"
    assert resultado["casos"][0]["puntaje"] == 0.0


def test_borra_el_clon_siempre_aunque_el_despacho_falle(tmp_path):
    deps = _deps(tmp_path, despachar_error=True)
    resultado = _correr(tmp_path, deps, casos=_casos(1))
    llamadas = deps[0]
    assert resultado["casos"][0]["estado"] == "error_despacho"
    assert len(llamadas["borrar"]) == 1
    assert not llamadas["borrar"][0].exists()


def test_detecta_principal_modificado(tmp_path):
    deps = _deps(tmp_path, principal_cambia=True)
    resultado = _correr(tmp_path, deps)
    assert resultado["principal_modificado"] is True


def test_totales_y_puntaje_medio(tmp_path):
    deps = _deps(tmp_path, costos=[0.001] * 5, costo_juez=0.0005)
    resultado = _correr(tmp_path, deps, casos=_casos(2))
    assert resultado["puntaje_medio"] == pytest.approx(7.0)
    assert resultado["costo_agentes_usd"] == pytest.approx(0.002)
    assert resultado["costo_juez_usd"] == pytest.approx(0.001)
    assert resultado["costo_total_usd"] == pytest.approx(0.003)


def test_cli_solo_ruteo_no_despacha_ni_juzga(monkeypatch):
    def prohibido(*args, **kwargs):
        raise AssertionError("--solo-ruteo (o sin flags) no debe despachar ni juzgar")

    monkeypatch.setattr(runner, "ejecutar_tareas", prohibido)
    assert runner.main(["--solo-ruteo"]) == 0
    assert runner.main([]) == 0


def test_cli_aborta_si_depth_ya_definida(monkeypatch):
    def prohibido(*args, **kwargs):
        raise AssertionError("no debe despachar con DEPTH definida")

    monkeypatch.setattr(runner, "ejecutar_tareas", prohibido)
    monkeypatch.setenv("ECOSISTEMA_DELEGATION_DEPTH", "1")
    assert runner.main(["--tareas", "1"]) == 1


def test_cli_valida_rango_de_tareas(monkeypatch):
    monkeypatch.setattr(runner, "ejecutar_tareas", lambda *a, **k: {})
    assert runner.main(["--tareas", "0"]) == 1
    assert runner.main(["--tareas", "99"]) == 1


def test_guardar_resultados_escribe_json(tmp_path):
    ruta = runner._guardar_resultados({"a": 1}, tmp_path, "20261214_120000")
    assert ruta.name == "resultados_20261214_120000.json"
    assert json.loads(ruta.read_text(encoding="utf-8")) == {"a": 1}


def test_config_real_tiene_el_juez_en_la_allowlist():
    config = runner.cargar_config()
    assert config["modelo_juez"] == "anthropic/claude-haiku-5.5"
    assert float(config["tope_usd"]) == pytest.approx(0.05)
    assert float(config["costo_estimado_caso_usd"]) > 0
    assert int(config["timeout_agente_s"]) > 0
    allowlist = json.loads(
        (Path(__file__).resolve().parents[2] / "core" / "config_guardrails_llm.json").read_text(
            encoding="utf-8"
        )
    )
    assert config["modelo_juez"] in allowlist["modelos"]
