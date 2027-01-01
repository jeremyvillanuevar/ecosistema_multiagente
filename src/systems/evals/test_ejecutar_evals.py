"""Pruebas del runner del banco: tope de costo, chequeos deterministas y CLI.

El juez y el despacho son funciones inyectadas: ninguna prueba abre `.env` ni llama a
OpenRouter; el clon se simula con directorios temporales.
"""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from src.core import llaves_proposito
from src.systems.evals import ejecutar_evals as runner

CONFIG = {
    "modelo_juez": "google/gemini-3.5-flash-lite",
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
    estado=None,
    textos=None,
):
    """Dependencias simuladas: registran llamadas y nunca tocan red ni disco real."""
    costos = list(costos or [0.001] * 20)
    llamadas = {"preparar": [], "despachar": [], "juzgar": [], "borrar": []}
    estado_principal = {"principal": 0}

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
        indice = len(llamadas["despachar"]) - 1
        texto = textos[indice] if textos is not None else "respuesta del agente"
        return {
            "rc": rc,
            "estado": estado,
            "texto": texto,
            "costo_usd": costos[indice],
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
            estado_principal["principal"] += 1
            return (
                " M src/x.py"
                if principal_cambia and estado_principal["principal"] > 1
                else ""
            )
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
    assert config.get("juez") == "agy"
    assert config["modelo_juez"] == "google/gemini-3.5-flash-lite"
    assert "claude" not in config["modelo_juez"].lower()
    assert float(config["tope_usd"]) == pytest.approx(0.05)
    assert float(config["costo_estimado_caso_usd"]) > 0
    assert int(config["timeout_agente_s"]) > 0
    allowlist = json.loads(
        (Path(__file__).resolve().parents[2] / "core" / "config_guardrails_llm.json").read_text(
            encoding="utf-8"
        )
    )
    assert config["modelo_juez"] in allowlist["modelos"]


def test_juzgar_caso_con_juez_omitido_usa_agy_primero_y_bloquea_claude(tmp_path):
    cfg_sin_juez = {**CONFIG}
    llamadas_agy = []

    def fake_agy(caso, respuesta, *, modelo, max_caracteres):
        llamadas_agy.append(modelo)
        return {
            "estado": "ok",
            "puntaje": 8.0,
            "cumple_criterios": [True, True],
            "justificacion": "agy ok",
            "costo_usd": 0.0,
            "error": None,
            "crudo": None,
        }

    # Si se inyecta juzgar_agy (aun con 'juez' omitido y un mock de juzgar), NO fuerza OpenRouter.
    clave, cambios = runner._juzgar_caso(
        _casos(1)[0],
        {"texto": "respuesta del agente"},
        cfg_sin_juez,
        lambda *a, **k: pytest.fail("no debe forzar OpenRouter cuando hay juez agy"),
        None,
        6000,
        juzgar_agy=fake_agy,
    )
    assert clave is None
    assert llamadas_agy == ["gemini-4-neon-high"]
    assert cambios["estado"] == "ok"
    assert cambios["juez_usado"] == "agy"

    # En la rama legada sin juez_agy, un modelo Claude se rechaza fail-closed sin llamar al mock.
    _clave2, cambios_claude = runner._juzgar_caso(
        _casos(1)[0],
        {"texto": "respuesta"},
        {**CONFIG, "modelo_juez": "anthropic/claude-haiku-5.5"},
        lambda *a, **k: pytest.fail("no debe invocar modelo Claude"),
        "clave-falsa",
        6000,
    )
    assert cambios_claude["estado"] == "error_juez"
    assert "Claude" in cambios_claude["justificacion"]


# --- Tarea 22b: captura del despacho (--detach/--monitor), sin_respuesta y timeout ---


def _escribir_salida(clon, *, done=False, run_result=True, texto="", costo=0.003, tag="abc123"):
    """Escribe `logs/deleg_<tag>.out.json` (y su cierre) como lo haria `--detach`."""
    logs = Path(clon) / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    eventos = [
        {
            "type": "agent_event",
            "event": {"type": "model", "model": {"id": "modelo", "provider": "openrouter"}},
        },
    ]
    if done:
        eventos.append({"type": "agent_event", "event": {"type": "done", "text": texto}})
    if run_result:
        eventos.append(
            {"type": "run_result", "finishReason": "completed", "usage": {"totalCost": costo}}
        )
    out = logs / f"deleg_{tag}.out.json"
    out.write_text("\n".join(json.dumps(e) for e in eventos) + "\n", encoding="utf-8")
    (logs / f"deleg_{tag}.cierre.json").write_text(
        json.dumps({"estado": "procedencia_rechazada", "procedencia": "UNKNOWN"}),
        encoding="utf-8",
    )
    return out


def test_despachar_en_clon_usa_detach_monitoriza_y_captura(tmp_path):
    clon = tmp_path / "clon"
    clon.mkdir()
    registro = {}

    def ejecutar(cmd, **kwargs):
        registro["cmd"] = cmd
        registro["env"] = kwargs.get("env")
        out = _escribir_salida(clon, done=False, run_result=False)
        registro["out"] = out
        lanzamiento = {"completado": False, "salida": str(out), "clave": "abc123", "pid": 1}
        return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(lanzamiento), stderr="")

    llamadas_monitor = []

    def monitor(ruta, *, max_espera, intervalo, clave):
        llamadas_monitor.append({"ruta": ruta, "clave": clave})
        _escribir_salida(clon, done=True, texto="respuesta capturada", costo=0.004)
        return {"completado": True, "estado": "completado"}

    despacho = runner.despachar_en_clon(
        clon,
        "programador",
        "pregunta",
        30,
        python="py",
        ejecutar=ejecutar,
        monitor=monitor,
        terminar=lambda _clon: None,
    )
    assert "--detach" in registro["cmd"]
    assert "--espera" in registro["cmd"]
    assert "ECOSISTEMA_DELEGATION_DEPTH" not in registro["cmd"]
    assert "ECOSISTEMA_DELEGATION_DEPTH" not in registro["env"]
    assert llamadas_monitor and llamadas_monitor[0]["clave"] == "abc123"
    assert llamadas_monitor[0]["ruta"] == str(registro["out"])
    assert despacho["texto"] == "respuesta capturada"
    assert despacho["costo_usd"] == pytest.approx(0.004)
    assert despacho["cierre"]["estado"] == "procedencia_rechazada"
    assert despacho["rc"] == 0
    assert despacho["estado"] == "ok"


def test_despachar_en_clon_sin_salida_es_sin_respuesta(tmp_path):
    clon = tmp_path / "clon"
    clon.mkdir()
    ruta_inexistente = clon / "logs" / "deleg_nada.out.json"

    def ejecutar(cmd, **kwargs):
        lanzamiento = {"completado": False, "salida": str(ruta_inexistente), "clave": "nada"}
        return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(lanzamiento), stderr="")

    despacho = runner.despachar_en_clon(
        clon,
        "programador",
        "pregunta",
        30,
        python="py",
        ejecutar=ejecutar,
        monitor=lambda *a, **k: {"completado": True, "estado": "completado"},
        terminar=lambda _clon: None,
    )
    assert despacho["texto"] == ""
    assert despacho["estado"] == "sin_respuesta"
    assert despacho["costo_usd"] == 0.0


def test_despachar_en_clon_timeout_termina_el_hijo_del_clon(tmp_path):
    clon = tmp_path / "clon"
    clon.mkdir()

    def ejecutar(cmd, **kwargs):
        out = _escribir_salida(clon, done=False, run_result=False, tag="t1")
        lanzamiento = {"completado": False, "salida": str(out), "clave": "t1"}
        return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(lanzamiento), stderr="")

    tiempos = iter([0.0, 0.0, 100.0, 100.0, 100.0])
    terminados = []
    despacho = runner.despachar_en_clon(
        clon,
        "programador",
        "pregunta",
        5,
        python="py",
        ejecutar=ejecutar,
        monitor=lambda *a, **k: {"completado": False, "estado": "en_curso"},
        terminar=terminados.append,
        reloj=lambda: next(tiempos),
    )
    assert despacho["estado"] == "timeout"
    assert despacho["rc"] is None
    assert terminados == [clon]


class _Reloj:
    """Reloj simulado: cada lectura avanza `paso` y se cuentan las lecturas (nunca duerme)."""

    def __init__(self, paso=2.0):
        self.paso = paso
        self.t = 0.0
        self.llamadas = 0

    def __call__(self):
        self.llamadas += 1
        ahora = self.t
        self.t += self.paso
        return ahora


def test_done_con_procedencia_rechazada_no_espera_al_limite_y_llega_al_juez(tmp_path):
    """(a) El monitor nunca dice `completado`, pero el `done` ya esta: no hay falso timeout."""
    reloj = _Reloj()
    sondeos = []
    terminados = []
    juzgados = []

    def ejecutar(cmd, **kwargs):
        out = _escribir_salida(kwargs["cwd"], done=False, run_result=False, tag="a1")
        lanzamiento = {"completado": False, "salida": str(out), "clave": "a1"}
        return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(lanzamiento), stderr="")

    def monitor(ruta, *, max_espera, intervalo, clave):
        sondeos.append(ruta)
        _escribir_salida(
            Path(ruta).parent.parent,
            done=True,
            texto="respuesta capturada",
            costo=0.00045,
            tag="a1",
        )
        return {"completado": False, "estado": "procedencia_rechazada"}

    def despachar(clon, rol, consulta, timeout_s):
        return runner.despachar_en_clon(
            clon,
            rol,
            consulta,
            timeout_s,
            python="py",
            ejecutar=ejecutar,
            monitor=monitor,
            terminar=terminados.append,
            intervalo=2.0,
            reloj=reloj,
        )

    def juzgar(caso, respuesta, *, api_key, modelo, max_tokens, max_caracteres):
        juzgados.append((caso["id"], respuesta))
        return {
            "estado": "ok",
            "puntaje": 10.0,
            "cumple_criterios": [True, True],
            "justificacion": "responde",
            "costo_usd": 0.0,
            "crudo": None,
        }

    raiz = tmp_path / "principal"
    raiz.mkdir()

    def preparar(destino):
        destino = Path(destino)
        destino.mkdir(parents=True, exist_ok=True)
        return destino

    resultado = runner.ejecutar_tareas(
        _casos(1),
        CONFIG,
        api_key="clave-falsa",
        despachar=despachar,
        juzgar=juzgar,
        preparar=preparar,
        borrar=lambda c: shutil.rmtree(c, ignore_errors=True),
        git_status_fn=lambda _ruta: "",
        raiz=raiz,
        dir_clones=tmp_path / "clones",
        stamp="prueba",
        imprimir=lambda *_: None,
    )
    caso = resultado["casos"][0]
    assert caso["estado"] == "ok"
    assert caso["puntaje"] == pytest.approx(10.0)
    assert juzgados == [("T01", "respuesta capturada")]
    assert caso["cierre"]["estado"] == "procedencia_rechazada"
    assert caso["costo_agente_usd"] == pytest.approx(0.00045)
    assert sondeos and terminados == []
    # El reloj no avanzo mas de un intervalo: inicio + limite + un unico sondeo.
    assert reloj.llamadas <= 3


def test_sin_done_hasta_el_limite_es_timeout(tmp_path):
    """(b) Sin `done` hasta el limite: timeout real, se termina el hijo y no hay texto."""
    clon = tmp_path / "clon"
    clon.mkdir()
    reloj = _Reloj(paso=2.5)
    sondeos = []
    terminados = []

    def ejecutar(cmd, **kwargs):
        out = _escribir_salida(clon, done=False, run_result=False, tag="b1")
        lanzamiento = {"completado": False, "salida": str(out), "clave": "b1"}
        return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(lanzamiento), stderr="")

    def monitor(ruta, *, max_espera, intervalo, clave):
        sondeos.append(ruta)
        return {"completado": False, "estado": "en_curso"}

    despacho = runner.despachar_en_clon(
        clon,
        "programador",
        "pregunta",
        5,
        python="py",
        ejecutar=ejecutar,
        monitor=monitor,
        terminar=terminados.append,
        intervalo=2.0,
        reloj=reloj,
    )
    assert despacho["estado"] == "timeout"
    assert despacho["rc"] is None
    assert despacho["texto"] == ""
    assert sondeos
    assert terminados == [clon]


def test_done_que_aparece_justo_en_el_limite_no_es_timeout(tmp_path):
    """(c) El `done` aparece en el ultimo sondeo, con el reloj ya en el limite: no es timeout."""
    clon = tmp_path / "clon"
    clon.mkdir()
    reloj = _Reloj(paso=2.0)
    terminados = []

    def ejecutar(cmd, **kwargs):
        out = _escribir_salida(clon, done=False, run_result=False, tag="c1")
        lanzamiento = {"completado": False, "salida": str(out), "clave": "c1"}
        return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(lanzamiento), stderr="")

    def monitor(ruta, *, max_espera, intervalo, clave):
        _escribir_salida(clon, done=True, texto="llego al limite", costo=0.002, tag="c1")
        return {"completado": False, "estado": "en_curso"}

    despacho = runner.despachar_en_clon(
        clon,
        "programador",
        "pregunta",
        4,
        python="py",
        ejecutar=ejecutar,
        monitor=monitor,
        terminar=terminados.append,
        intervalo=2.0,
        reloj=reloj,
    )
    # limite = 2.0 (2.a lectura) + 4 = 6.0; el sondeo que encuentra el `done` arranca en 4.0 y su
    # intervalo (2.0) lo deja justo en el limite: el caso no es timeout.
    limite = 2.0 + 4
    assert reloj.t + reloj.paso >= limite
    assert despacho["estado"] == "ok"
    assert despacho["texto"] == "llego al limite"
    assert despacho["costo_usd"] == pytest.approx(0.002)
    assert despacho["cierre"]["estado"] == "procedencia_rechazada"
    assert terminados == []


def test_done_que_aparece_tras_el_limite_no_es_timeout(tmp_path):
    """Carrera: el limite se cumple y el `done` aterriza justo despues: se captura, no es timeout."""
    clon = tmp_path / "clon"
    clon.mkdir()
    estado = {"t": 0.0, "llamadas": 0}
    terminados = []

    def reloj():
        estado["llamadas"] += 1
        if estado["llamadas"] == 3:
            _escribir_salida(clon, done=True, texto="done de ultima hora", costo=0.003, tag="d1")
            estado["t"] = 100.0
        return estado["t"]

    def ejecutar(cmd, **kwargs):
        out = _escribir_salida(clon, done=False, run_result=False, tag="d1")
        lanzamiento = {"completado": False, "salida": str(out), "clave": "d1"}
        return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(lanzamiento), stderr="")

    despacho = runner.despachar_en_clon(
        clon,
        "programador",
        "pregunta",
        5,
        python="py",
        ejecutar=ejecutar,
        monitor=lambda *a, **k: {"completado": False, "estado": "en_curso"},
        terminar=terminados.append,
        intervalo=2.0,
        reloj=reloj,
    )
    assert despacho["estado"] == "ok"
    assert despacho["texto"] == "done de ultima hora"
    assert despacho["costo_usd"] == pytest.approx(0.003)
    assert terminados == []



def test_respuesta_vacia_es_sin_respuesta_sin_juez_ni_puntaje(tmp_path):
    deps = _deps(tmp_path, textos=["   "], costos=[0.002])
    resultado = _correr(tmp_path, deps, casos=_casos(1))
    caso = resultado["casos"][0]
    assert caso["estado"] == "sin_respuesta"
    assert caso["puntaje"] is None
    assert deps[0]["juzgar"] == []
    assert resultado["sin_respuesta"] == 1
    assert resultado["puntaje_medio"] is None
    assert resultado["costo_agentes_usd"] == pytest.approx(0.002)


def test_timeout_no_llama_al_juez_ni_puntua(tmp_path):
    deps = _deps(tmp_path, estado="timeout", rc=None, costos=[0.002])
    resultado = _correr(tmp_path, deps, casos=_casos(1))
    caso = resultado["casos"][0]
    assert caso["estado"] == "timeout"
    assert caso["puntaje"] is None
    assert deps[0]["juzgar"] == []
    assert resultado["timeout"] == 1
    assert resultado["costo_agentes_usd"] == pytest.approx(0.002)


def test_puntaje_medio_excluye_sin_respuesta_y_la_cuenta_aparte(tmp_path):
    deps = _deps(tmp_path, textos=["", "respuesta"], costos=[0.001, 0.001])
    resultado = _correr(tmp_path, deps, casos=_casos(2))
    estados = [c["estado"] for c in resultado["casos"]]
    assert estados == ["sin_respuesta", "ok"]
    assert deps[0]["juzgar"] == ["T02"]
    assert resultado["puntaje_medio"] == pytest.approx(7.0)
    assert resultado["sin_respuesta"] == 1


def test_costo_del_agente_se_acumula_y_detiene_antes_del_siguiente(tmp_path):
    config = {**CONFIG, "costo_estimado_caso_usd": 0.01}
    deps = _deps(tmp_path, textos=["", ""], costos=[0.03, 0.03])
    resultado = _correr(tmp_path, deps, casos=_casos(3), config=config)
    estados = [c["estado"] for c in resultado["casos"]]
    assert estados == ["sin_respuesta", "sin_respuesta", "omitido_por_tope"]
    assert resultado["detenido_por_tope"] is True
    assert resultado["costo_agentes_usd"] == pytest.approx(0.06)
    assert len(deps[0]["despachar"]) == 2


def test_principal_intacto_y_clon_borrado_con_excepcion(tmp_path):
    deps = _deps(tmp_path, despachar_error=True)
    resultado = _correr(tmp_path, deps, casos=_casos(1))
    assert resultado["principal_modificado"] is False
    assert len(deps[0]["borrar"]) == 1
    assert not deps[0]["borrar"][0].exists()



def test_json_del_lanzamiento_ignora_logs_con_llaves_y_usa_el_json_final():
    lanzamiento = {"completado": False, "salida": "C:/clon/logs/deleg_x.out.json", "clave": "x"}
    salida = (
        "2026-12-14 - Delegacion - INFO - EJECUCION INICIADA: lanzar_agente_rol | "
        "Kwargs: {'detach': True}\n" + json.dumps(lanzamiento, indent=2)
    )
    datos = runner._json_del_lanzamiento(salida)
    assert datos["salida"] == "C:/clon/logs/deleg_x.out.json"
    assert datos["clave"] == "x"
    assert runner._json_del_lanzamiento("sin json") == {}


def test_rc_de_cierre_completado_no_verificado_no_es_fallo():
    """S2.20: exito SIN fuente de modelo (`completado_no_verificado`) no es fallo del caso.

    Antes ese cierre era `procedencia_rechazada`; si el banco lo contara como fallo, todo
    despacho sin modelo en la salida bajaria el puntaje por un pendiente de observabilidad.
    """
    assert runner._rc_de_cierre({"estado": "completado_no_verificado", "procedencia": "UNKNOWN"}, None, 1) == 0
    assert runner._rc_de_cierre({"estado": "completado", "procedencia": "MATCH"}, None, 1) == 0
    assert runner._rc_de_cierre({"estado": "fallido"}, None, 0) == 1


# --- Proposito de llave del banco (S2.31) ---


def test_comando_despacho_usa_el_proposito_de_pruebas_juez():
    """Los casos de tarea corren con la llave de pruebas-juez, no con la del trabajo diario."""
    cmd = runner.comando_despacho("python", "programador", "consulta", 600, 20)
    indice = cmd.index("--proposito")
    assert cmd[indice + 1] == llaves_proposito.PROPOSITO_PRUEBAS_JUEZ


def test_solo_ruteo_no_toca_la_llave(monkeypatch):
    """`--solo-ruteo` es gratis: no resuelve el proposito ni lee el archivo de llaves."""
    monkeypatch.setenv("USERPROFILE", "ruta-que-no-existe")
    monkeypatch.delenv(llaves_proposito.ENV_PROPOSITO, raising=False)
    assert runner.main(["--solo-ruteo"]) == 0


# --- Juez agy + calibracion + hook_clon (S2.33) ---


def test_ejecutar_tareas_con_juez_agy_y_calibracion(tmp_path):
    cfg = {
        **CONFIG,
        "juez": "agy",
        "modelo_juez_agy": "gemini-4-neon-high",
        "muestra_calibracion": 0.1,
    }
    deps = _deps(tmp_path, costos=[0.001] * 3)
    llamadas, preparar, despachar, _juzgar_old, borrar, git_status = deps

    def juzgar_agy_fake(caso, respuesta, *, modelo, max_caracteres):
        assert modelo == "gemini-4-neon-high"
        return {
            "estado": "ok",
            "puntaje": 8.5,
            "cumple_criterios": [True, True],
            "justificacion": "juez agy",
            "costo_usd": 0.0,
            "error": None,
            "crudo": None,
        }

    def juzgar_or_fake(caso, respuesta, *, api_key, modelo, max_tokens, max_caracteres):
        llamadas["juzgar"].append(caso["id"])
        return {
            "estado": "ok",
            "puntaje": 7.5,
            "cumple_criterios": [True, False],
            "justificacion": "calibracion",
            "costo_usd": 0.001,
            "error": None,
            "crudo": None,
        }

    raiz = tmp_path / "principal"
    raiz.mkdir()
    resultado = runner.ejecutar_tareas(
        _casos(3),
        cfg,
        api_key="clave-falsa",
        despachar=despachar,
        juzgar=juzgar_or_fake,
        juzgar_agy=juzgar_agy_fake,
        preparar=preparar,
        borrar=borrar,
        git_status_fn=git_status,
        raiz=raiz,
        dir_clones=tmp_path / "clones",
        stamp="cal",
        imprimir=lambda *_: None,
    )
    assert resultado["puntaje_medio"] == pytest.approx(8.5)
    assert all(c["juez_usado"] == "agy" for c in resultado["casos"])
    # Con 3 casos y muestra_calibracion=0.1, al menos 1 caso se calibra con Haiku
    assert len(llamadas["juzgar"]) == 1
    assert resultado["calibracion"]["n"] == 1
    assert resultado["calibracion"]["diferencia_media_abs"] == pytest.approx(1.0)


def test_hook_clon_modifica_sin_disparar_alcance_violado(tmp_path):
    cfg = {**CONFIG, "juez": "agy", "muestra_calibracion": 0.0}
    raiz = tmp_path / "principal"
    raiz.mkdir()

    def preparar(destino):
        d = Path(destino)
        d.mkdir(parents=True, exist_ok=True)
        return d

    def hook(clon, _caso):
        (Path(clon) / "SKILL.md").write_text("nuevo", encoding="utf-8")

    def git_status(ruta):
        if Path(ruta) == raiz:
            return ""
        return " M SKILL.md" if (Path(ruta) / "SKILL.md").exists() else ""

    res = runner.ejecutar_tareas(
        _casos(1),
        cfg,
        despachar=lambda *a: {"rc": 0, "estado": "ok", "texto": "ok", "costo_usd": 0.001, "duracion_s": 1.0},
        juzgar_agy=lambda *a, **k: {"estado": "ok", "puntaje": 9.0, "cumple_criterios": [True, True], "justificacion": "ok", "costo_usd": 0.0},
        preparar=preparar,
        borrar=lambda c: shutil.rmtree(c, ignore_errors=True),
        hook_clon=hook,
        git_status_fn=git_status,
        raiz=raiz,
        dir_clones=tmp_path / "clones",
        stamp="hook",
        imprimir=lambda *_: None,
    )
    assert res["casos"][0]["estado"] == "ok"
    assert res["casos"][0]["puntaje"] == pytest.approx(9.0)


# --- Alcance por archivo: cierre automatico, hook_clon y violaciones (36m) ---


def test_cierre_automatico_ignorado_sin_hook(tmp_path):
    from src.core import archivo_despachos

    rutas_cierre = archivo_despachos.rutas_cierre_relativas()
    assert rutas_cierre == (
        archivo_despachos.RUTA_ARCHIVO_REL,
        archivo_despachos.RUTA_CHANGELOG_REL,
    )
    salida_cierre = "\n".join(f" M {r}" for r in rutas_cierre)
    deps = _deps(tmp_path, alcance=salida_cierre, costos=[0.001])
    res = _correr(tmp_path, deps, casos=_casos(1))
    assert res["casos"][0]["estado"] == "ok"
    assert deps[0]["juzgar"] == ["T01"]


def test_cierre_automatico_ignorado_con_hook(tmp_path):
    from src.core import archivo_despachos

    cfg = {**CONFIG, "juez": "agy", "muestra_calibracion": 0.0}
    raiz = tmp_path / "principal"
    raiz.mkdir()
    rutas_cierre = archivo_despachos.rutas_cierre_relativas()
    skill_rel = "src/skills/programador/SKILL.md"
    estado_clones: dict[Path, list[str]] = {}

    def preparar(destino):
        d = Path(destino)
        d.mkdir(parents=True, exist_ok=True)
        estado_clones[d] = []
        return d

    def hook(clon, _caso):
        destino = Path(clon) / skill_rel
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_text("skill propuesto", encoding="utf-8")
        estado_clones[Path(clon)].append(f" M {skill_rel}")

    def despachar(clon, _rol, _consulta, _timeout):
        # El cierre automatico escribe sus dos archivos dentro del clon durante el despacho.
        for rel in rutas_cierre:
            p = Path(clon) / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("actualizado por cierre", encoding="utf-8")
            estado_clones[Path(clon)].append(f" M {rel}")
        return {"rc": 0, "estado": "ok", "texto": "ok", "costo_usd": 0.001, "duracion_s": 1.0}

    def git_status(ruta):
        if Path(ruta) == raiz:
            return ""
        return "\n".join(estado_clones.get(Path(ruta), []))

    res = runner.ejecutar_tareas(
        _casos(1),
        cfg,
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
        hook_clon=hook,
        git_status_fn=git_status,
        raiz=raiz,
        dir_clones=tmp_path / "clones",
        stamp="cierre_hook",
        imprimir=lambda *_: None,
    )
    assert res["casos"][0]["estado"] == "ok"
    assert res["casos"][0]["puntaje"] == pytest.approx(9.0)


def test_hook_skill_inyectado_y_editado_por_agente_es_violacion(tmp_path):
    cfg = {**CONFIG, "juez": "agy", "muestra_calibracion": 0.0}
    raiz = tmp_path / "principal"
    raiz.mkdir()
    skill_rel = "src/skills/programador/SKILL.md"
    juzgados = []

    def preparar(destino):
        d = Path(destino)
        d.mkdir(parents=True, exist_ok=True)
        return d

    def hook(clon, _caso):
        destino = Path(clon) / skill_rel
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_text("skill inyectado por hook", encoding="utf-8")

    def despachar(clon, _rol, _consulta, _timeout):
        # El agente edita el SKILL.md que inyecto el hook: git status reporta la misma ruta,
        # pero su contenido cambio.
        (Path(clon) / skill_rel).write_text("skill alterado por agente", encoding="utf-8")
        return {"rc": 0, "estado": "ok", "texto": "ok", "costo_usd": 0.001, "duracion_s": 1.0}

    def git_status(ruta):
        if Path(ruta) == raiz:
            return ""
        return f" M {skill_rel}" if (Path(ruta) / skill_rel).exists() else ""

    res = runner.ejecutar_tareas(
        _casos(1),
        cfg,
        despachar=despachar,
        juzgar_agy=lambda *a, **k: juzgados.append(a) or {},
        preparar=preparar,
        borrar=lambda c: shutil.rmtree(c, ignore_errors=True),
        hook_clon=hook,
        git_status_fn=git_status,
        raiz=raiz,
        dir_clones=tmp_path / "clones",
        stamp="hook_edit",
        imprimir=lambda *_: None,
    )
    assert res["casos"][0]["estado"] == "alcance_violado"
    assert res["casos"][0]["puntaje"] == 0.0
    assert skill_rel in res["casos"][0]["justificacion"]
    assert juzgados == []


def test_cierre_mas_otro_archivo_modificado_es_violacion(tmp_path):
    from src.core import archivo_despachos

    rutas_cierre = archivo_despachos.rutas_cierre_relativas()
    salida = "\n".join([*(f" M {r}" for r in rutas_cierre), " M src/core/delegacion.py"])
    deps = _deps(tmp_path, alcance=salida, costos=[0.001])
    res = _correr(tmp_path, deps, casos=_casos(1))
    assert res["casos"][0]["estado"] == "alcance_violado"
    assert res["casos"][0]["puntaje"] == 0.0
    assert "src/core/delegacion.py" in res["casos"][0]["justificacion"]
    assert "docs/archivo_despachos.md" not in res["casos"][0]["justificacion"]
    assert deps[0]["juzgar"] == []


def test_normalizar_ruta_git_no_borra_puntos_de_dotfiles(tmp_path):
    assert runner._normalizar_ruta_git(".gitignore") == ".gitignore"
    assert runner._normalizar_ruta_git("./.env") == ".env"
    assert runner._normalizar_ruta_git("././.cline/rules/regla.md") == ".cline/rules/regla.md"
    assert runner._normalizar_ruta_git('".cline/rules/regla.md"') == ".cline/rules/regla.md"

    clon = tmp_path / "clon"
    regla = clon / ".cline" / "rules" / "regla.md"
    regla.parent.mkdir(parents=True, exist_ok=True)
    regla.write_text("original", encoding="utf-8")
    huellas = {".cline/rules/regla.md": runner._huella_ruta_clon(clon, ".cline/rules/regla.md")}
    assert huellas[".cline/rules/regla.md"] is not None
    # Si no cambia, no viola
    assert runner._violaciones_alcance(clon, " M ./.cline/rules/regla.md", set(), huellas) == []
    # Si cambia el dotfile, detecta violacion
    regla.write_text("alterado", encoding="utf-8")
    assert runner._violaciones_alcance(clon, " M .cline/rules/regla.md", set(), huellas) == [
        ".cline/rules/regla.md"
    ]


def test_main_usa_juez_default_agy_si_config_omite_juez(monkeypatch, tmp_path):
    from src.systems.evals import juez as juez_mod

    cfg_sin_juez = {k: v for k, v in CONFIG.items()}
    monkeypatch.setattr(runner, "cargar_config", lambda: dict(cfg_sin_juez))
    monkeypatch.setattr(runner, "cargar_casos", lambda: _casos(1))
    monkeypatch.setattr(runner, "evaluar_ruteo", lambda _c: {
        "aciertos": 1, "total": 1, "exactitud": 1.0, "misroutes": [], "aciertos_por_fallback": 0
    })
    monkeypatch.setattr(runner, "_imprimir_ruteo", lambda *a, **k: None)
    monkeypatch.setattr(runner, "ejecutar_tareas", lambda *a, **k: {
        "casos": [],
        "tope_usd": 0.05,
        "detenido_por_tope": False,
        "principal_modificado": False,
        "costo_agentes_usd": 0.0,
        "costo_juez_usd": 0.0,
        "costo_total_usd": 0.0,
        "sin_respuesta": 0,
        "timeout": 0,
        "puntaje_medio": None,
        "calibracion": None,
    })
    guardados = {}
    monkeypatch.setattr(
        runner,
        "_guardar_resultados",
        lambda datos, *a, **k: guardados.update(datos) or (tmp_path / "r.json"),
    )
    monkeypatch.setattr(runner, "_commit_actual", lambda: "abc1234")
    monkeypatch.delenv("ECOSISTEMA_DELEGATION_DEPTH", raising=False)

    assert runner.main(["--tareas", "1"]) == 0
    assert guardados["cabecera"]["juez"] == juez_mod.JUEZ_DEFAULT == "agy"


# --- Evals con --ids, --modelo-rol y --etiqueta (S2.38 / 36u-a) ---


def _crear_clon_falso_ssot(clon: Path, *, con_provider: bool = True) -> tuple[Path, Path]:
    """Crea SSOT y allowlist falsos dentro de un clon temporal."""
    prog = {"model": "@preset/ejecutor-cohere-fp8", "prioridad": "mid", "enrutable": True}
    if con_provider:
        prog["provider"] = "openrouter"
    ssot = {
        "roles": {
            "programador": prog,
            "documentador": {
                "provider": "openrouter",
                "model": "@preset/ejecutor-cohere-fp8",
                "prioridad": "mid",
            },
            "consulta-genealogia": {
                "provider": "openrouter",
                "model": "deepseek/deepseek-v4.1-flash",
                "prioridad": "mid",
            },
        },
    }
    allowlist = {
        "timeout_minimo": 5,
        "modelos": {
            "@preset/ejecutor-cohere-fp8": "openrouter",
            "deepseek-flash": "deepseek",
        },
    }
    ruta_ssot = clon / "src" / "core" / "config_roles_modelos.json"
    ruta_allow = clon / "src" / "core" / "config_guardrails_llm.json"
    ruta_ssot.parent.mkdir(parents=True, exist_ok=True)
    ruta_ssot.write_text(json.dumps(ssot, ensure_ascii=False, indent=4) + "\n", encoding="utf-8")
    ruta_allow.write_text(
        json.dumps(allowlist, ensure_ascii=False, indent=4) + "\n", encoding="utf-8"
    )
    return ruta_ssot, ruta_allow


def _parchear_main_sin_gasto(monkeypatch, tmp_path, casos, *, config=None, capturar=None):
    cfg = dict(config or {**CONFIG, "dir_clones": str(tmp_path / "clones")})
    monkeypatch.setattr(runner, "cargar_config", lambda: dict(cfg))
    monkeypatch.setattr(runner, "cargar_casos", lambda: list(casos))
    monkeypatch.setattr(
        runner,
        "evaluar_ruteo",
        lambda _c: {
            "aciertos": 1,
            "total": 1,
            "exactitud": 1.0,
            "misroutes": [],
            "aciertos_por_fallback": 0,
        },
    )
    monkeypatch.setattr(runner, "_imprimir_ruteo", lambda *a, **k: None)
    monkeypatch.setattr(runner, "_commit_actual", lambda: "abc1234")
    monkeypatch.delenv("ECOSISTEMA_DELEGATION_DEPTH", raising=False)

    def fake_ejecutar(tareas_sel, _cfg, **kwargs):
        if capturar is not None:
            capturar["tareas"] = tareas_sel
            capturar["hook_clon"] = kwargs.get("hook_clon")
        return {
            "casos": [],
            "tope_usd": cfg["tope_usd"],
            "detenido_por_tope": False,
            "principal_modificado": False,
            "costo_agentes_usd": 0.0,
            "costo_juez_usd": 0.0,
            "costo_total_usd": 0.0,
            "sin_respuesta": 0,
            "timeout": 0,
            "puntaje_medio": None,
            "calibracion": None,
        }

    guardados = {}
    monkeypatch.setattr(runner, "ejecutar_tareas", fake_ejecutar)
    monkeypatch.setattr(
        runner,
        "_guardar_resultados",
        lambda datos, *a, **k: guardados.update(datos) or (tmp_path / "r.json"),
    )
    return guardados


def test_seleccionar_casos_por_ids_filtra_ordena_y_valida():
    casos = [
        {"id": "R01", "tipo": "ruteo", "consulta": "r", "rol_esperado": "programador"},
        *_casos(4),
    ]
    seleccion = runner.seleccionar_casos_por_ids(casos, "T04, T01, T03")
    assert [c["id"] for c in seleccion] == ["T04", "T01", "T03"]

    with pytest.raises(runner.ErrorConfiguracion, match="inexistente"):
        runner.seleccionar_casos_por_ids(casos, "T01,T99")
    with pytest.raises(runner.ErrorConfiguracion, match="tarea"):
        runner.seleccionar_casos_por_ids(casos, "R01")
    with pytest.raises(runner.ErrorConfiguracion, match="repetido"):
        runner.seleccionar_casos_por_ids(casos, "T01,T01")
    with pytest.raises(runner.ErrorConfiguracion):
        runner.seleccionar_casos_por_ids(casos, "")
    with pytest.raises(runner.ErrorConfiguracion):
        runner.seleccionar_casos_por_ids(casos, "T01,,T02")


def test_cli_ids_manda_sobre_tareas_y_guarda_cabecera(monkeypatch, tmp_path):
    casos = _casos(5)
    captura = {}
    guardados = _parchear_main_sin_gasto(monkeypatch, tmp_path, casos, capturar=captura)

    rc = runner.main(
        [
            "--tareas",
            "1",
            "--ids",
            "T05,T02",
            "--modelo-rol",
            "qwen/qwen3-coder:free",
            "--etiqueta",
            "exp_qwen-01",
        ]
    )
    assert rc == 0
    assert [c["id"] for c in captura["tareas"]] == ["T05", "T02"]
    assert callable(captura["hook_clon"])
    assert guardados["cabecera"]["modelo_rol"] == "qwen/qwen3-coder:free"
    assert guardados["cabecera"]["ids"] == ["T05", "T02"]
    assert guardados["cabecera"]["etiqueta"] == "exp_qwen-01"


def test_cli_ids_sin_tareas_funciona_y_sin_ids_deja_cabecera_none(monkeypatch, tmp_path):
    casos = _casos(3)
    captura = {}
    guardados = _parchear_main_sin_gasto(monkeypatch, tmp_path, casos, capturar=captura)

    assert runner.main(["--ids", "T03,T01"]) == 0
    assert [c["id"] for c in captura["tareas"]] == ["T03", "T01"]
    assert guardados["cabecera"]["ids"] == ["T03", "T01"]
    assert guardados["cabecera"]["modelo_rol"] is None
    assert guardados["cabecera"]["etiqueta"] is None

    guardados.clear()
    assert runner.main(["--tareas", "2"]) == 0
    assert [c["id"] for c in captura["tareas"]] == ["T01", "T02"]
    assert guardados["cabecera"]["ids"] is None


def test_cli_opciones_nuevas_sin_tareas_ni_ids_fallan_sin_gastar(monkeypatch, tmp_path):
    casos = _casos(2)
    _parchear_main_sin_gasto(monkeypatch, tmp_path, casos)

    def prohibido(*_a, **_k):
        raise AssertionError("no debe ejecutar tareas")

    monkeypatch.setattr(runner, "ejecutar_tareas", prohibido)
    assert runner.main(["--modelo-rol", "deepseek/deepseek-v4.1-flash"]) == 1
    assert runner.main(["--etiqueta", "prueba_1"]) == 1
    assert runner.main(["--solo-ruteo", "--modelo-rol", "deepseek/deepseek-v4.1-flash"]) == 1
    assert runner.main(["--ids", "T01", "--etiqueta", "mala etiqueta!"]) == 1
    assert runner.main(["--ids", "T01", "--modelo-rol", "modelo con espacios"]) == 1


def test_cli_rechaza_consulta_genealogia_con_modelo_rol_sin_gastar(monkeypatch, tmp_path):
    casos = [
        {"id": "T01", "tipo": "tarea", "consulta": "p1", "rol_esperado": "programador"},
        {"id": "T03", "tipo": "tarea", "consulta": "g1", "rol_esperado": "consulta-genealogia"},
    ]
    _parchear_main_sin_gasto(monkeypatch, tmp_path, casos)

    def prohibido(*_a, **_k):
        raise AssertionError("no debe ejecutar tareas con consulta-genealogia")

    monkeypatch.setattr(runner, "ejecutar_tareas", prohibido)
    assert runner.main(["--ids", "T01,T03", "--modelo-rol", "qwen/qwen3-coder:free"]) == 1


def test_hook_modelo_rol_reescribe_solo_rol_allowlist_y_es_idempotente(tmp_path):
    dir_clones = tmp_path / "clones"
    clon = dir_clones / "T01_stamp"
    ruta_ssot, ruta_allow = _crear_clon_falso_ssot(clon)
    caso = {"id": "T01", "tipo": "tarea", "rol_esperado": "programador"}
    modelo = "qwen/qwen3-coder:free"
    hook = runner.crear_hook_modelo_rol(modelo, dir_clones=dir_clones, raiz=tmp_path / "principal")

    hook(clon, caso)
    ssot_1 = ruta_ssot.read_text(encoding="utf-8")
    allow_1 = ruta_allow.read_text(encoding="utf-8")

    datos_ssot = json.loads(ssot_1)
    assert datos_ssot["roles"]["programador"]["model"] == modelo
    assert datos_ssot["roles"]["programador"]["provider"] == "openrouter"
    assert datos_ssot["roles"]["programador"]["prioridad"] == "mid"
    assert datos_ssot["roles"]["documentador"]["model"] == "@preset/ejecutor-cohere-fp8"
    assert datos_ssot["roles"]["consulta-genealogia"]["model"] == "deepseek/deepseek-v4.1-flash"

    datos_allow = json.loads(allow_1)
    assert datos_allow["modelos"][modelo] == "openrouter"
    assert datos_allow["modelos"]["deepseek-flash"] == "deepseek"

    # Idempotente: segunda ejecucion deja archivos identicos.
    hook(clon, caso)
    assert ruta_ssot.read_text(encoding="utf-8") == ssot_1
    assert ruta_allow.read_text(encoding="utf-8") == allow_1


def test_hook_modelo_rol_no_agrega_provider_si_rol_no_lo_tiene(tmp_path):
    dir_clones = tmp_path / "clones"
    clon = dir_clones / "T01_sin_prov"
    ruta_ssot, _ = _crear_clon_falso_ssot(clon, con_provider=False)
    hook = runner.crear_hook_modelo_rol(
        "deepseek/deepseek-v4.1-flash", dir_clones=dir_clones, raiz=tmp_path / "principal"
    )
    hook(clon, {"id": "T01", "tipo": "tarea", "rol_esperado": "programador"})
    rol_cfg = json.loads(ruta_ssot.read_text(encoding="utf-8"))["roles"]["programador"]
    assert rol_cfg["model"] == "deepseek/deepseek-v4.1-flash"
    assert "provider" not in rol_cfg


def test_hook_modelo_rol_rechaza_rutas_inseguras_modelos_invalidos_y_genealogia(tmp_path):
    dir_clones = tmp_path / "clones"
    raiz = tmp_path / "principal"
    clon_valido = dir_clones / "T01_ok"
    ruta_ssot, ruta_allow = _crear_clon_falso_ssot(clon_valido)
    ssot_antes = ruta_ssot.read_text(encoding="utf-8")
    allow_antes = ruta_allow.read_text(encoding="utf-8")
    caso_prog = {"id": "T01", "tipo": "tarea", "rol_esperado": "programador"}
    caso_gen = {"id": "T03", "tipo": "tarea", "rol_esperado": "consulta-genealogia"}

    # Modelos invalidos
    for malo in ("", "con espacios", "org/mod..1", "org\\mod", "-malo", "a/b/c", "ok/m\n"):
        with pytest.raises(runner.ErrorConfiguracion):
            runner.crear_hook_modelo_rol(malo, dir_clones=dir_clones, raiz=raiz)

    hook = runner.crear_hook_modelo_rol(
        "qwen/qwen3-coder:free", dir_clones=dir_clones, raiz=raiz
    )

    # Rechaza consulta-genealogia sin tocar archivos del clon
    with pytest.raises(runner.ErrorConfiguracion, match="consulta-genealogia"):
        hook(clon_valido, caso_gen)
    assert ruta_ssot.read_text(encoding="utf-8") == ssot_antes
    assert ruta_allow.read_text(encoding="utf-8") == allow_antes

    # Rechaza raiz principal (real y simulada)
    with pytest.raises(runner.ErrorConfiguracion):
        hook(runner.RAIZ_PRINCIPAL, caso_prog)
    _crear_clon_falso_ssot(raiz)
    with pytest.raises(runner.ErrorConfiguracion):
        hook(raiz, caso_prog)

    # Rechaza ruta fuera de dir_clones y dir_clones mismo
    fuera = tmp_path / "otro" / "clon"
    ruta_ssot_fuera, _ = _crear_clon_falso_ssot(fuera)
    ssot_fuera_antes = ruta_ssot_fuera.read_text(encoding="utf-8")
    with pytest.raises(runner.ErrorConfiguracion):
        hook(fuera, caso_prog)
    assert ruta_ssot_fuera.read_text(encoding="utf-8") == ssot_fuera_antes

    with pytest.raises(runner.ErrorConfiguracion):
        hook(dir_clones, caso_prog)


def test_resultados_guardan_modelo_evaluado_cierre_procedencia_y_linea(tmp_path):
    dir_clones = tmp_path / "clones"
    raiz = tmp_path / "principal"
    _crear_clon_falso_ssot(raiz)
    modelo_alt = "qwen/qwen3-coder:free"
    impresos: list[str] = []

    def preparar(destino):
        d = Path(destino)
        _crear_clon_falso_ssot(d)
        return d

    def despachar(_clon, _rol, _consulta, _timeout):
        return {
            "rc": 0,
            "estado": "ok",
            "texto": "respuesta",
            "costo_usd": 0.001,
            "cierre": {"estado": "procedencia_rechazada", "procedencia": "UNKNOWN"},
            "duracion_s": 1.2,
        }

    def git_status(ruta):
        if Path(ruta) == raiz:
            return ""
        return (
            " M src/core/config_roles_modelos.json\n"
            " M src/core/config_guardrails_llm.json"
        )

    hook = runner.crear_hook_modelo_rol(modelo_alt, dir_clones=dir_clones, raiz=raiz)
    res_con_hook = runner.ejecutar_tareas(
        _casos(1),
        {**CONFIG, "juez": "agy", "muestra_calibracion": 0.0},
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
        hook_clon=hook,
        git_status_fn=git_status,
        raiz=raiz,
        dir_clones=dir_clones,
        stamp="con_hook",
        imprimir=impresos.append,
    )
    caso_hook = res_con_hook["casos"][0]
    assert caso_hook["estado"] == "ok"
    assert caso_hook["modelo_evaluado"] == modelo_alt
    assert caso_hook["cierre_estado"] == "procedencia_rechazada"
    assert caso_hook["procedencia_veredicto"] == "UNKNOWN"
    assert f"modelo={modelo_alt}" in impresos[0]

    impresos.clear()
    res_sin_hook = runner.ejecutar_tareas(
        _casos(1),
        {**CONFIG, "juez": "agy", "muestra_calibracion": 0.0},
        despachar=lambda *a: {
            "rc": 0,
            "estado": "ok",
            "texto": "respuesta",
            "costo_usd": 0.001,
            "cierre": {"estado": "completado", "procedencia": "MATCH"},
            "duracion_s": 1.0,
        },
        juzgar_agy=lambda *a, **k: {
            "estado": "ok",
            "puntaje": 8.0,
            "cumple_criterios": [True, True],
            "justificacion": "ok",
            "costo_usd": 0.0,
        },
        preparar=preparar,
        borrar=lambda c: shutil.rmtree(c, ignore_errors=True),
        git_status_fn=lambda _r: "",
        raiz=raiz,
        dir_clones=dir_clones,
        stamp="sin_hook",
        imprimir=impresos.append,
    )
    caso_sin = res_sin_hook["casos"][0]
    assert caso_sin["modelo_evaluado"] == "@preset/ejecutor-cohere-fp8"
    assert caso_sin["cierre_estado"] == "completado"
    assert caso_sin["procedencia_veredicto"] == "MATCH"
    assert "modelo=@preset/ejecutor-cohere-fp8" in impresos[0]


def test_evals_stamp_y_cabecera_fecha_usan_lima_con_offset(tmp_path, monkeypatch):
    from datetime import UTC, datetime, timedelta

    from src.core.tiempo_lima import ahora_lima

    # 2027-01-01 03:15:30 UTC = 2026-12-31 22:15:30 America/Lima
    fijo_lima = ahora_lima(datetime(2027, 1, 1, 3, 15, 30, tzinfo=UTC))
    monkeypatch.setattr(runner, "ahora_lima", lambda: fijo_lima)

    ruta = runner._guardar_resultados({"ok": True}, tmp_path)
    assert ruta.name == "resultados_20261231_221530.json"

    deps = _deps(tmp_path, costos=[0.001])
    llamadas, preparar, despachar, juzgar, borrar, git_status = deps
    raiz = tmp_path / "principal"
    raiz.mkdir()
    runner.ejecutar_tareas(
        _casos(1),
        CONFIG,
        api_key="clave-falsa",
        despachar=despachar,
        juzgar=juzgar,
        preparar=preparar,
        borrar=borrar,
        git_status_fn=git_status,
        raiz=raiz,
        dir_clones=tmp_path / "clones",
        stamp=None,
        imprimir=lambda *_: None,
    )
    assert llamadas["preparar"][0].name == "T01_20261231_221530"

    guardados = _parchear_main_sin_gasto(monkeypatch, tmp_path, _casos(1))
    assert runner.main(["--tareas", "1"]) == 0
    fecha = guardados["cabecera"]["fecha"]
    assert fecha.endswith("-05:00")
    assert datetime.fromisoformat(fecha).utcoffset() == timedelta(hours=-5)


