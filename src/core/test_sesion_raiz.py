"""Pruebas hermeticas del lanzador de la sesion raiz (topologia A, encargo 27 / S2.22).

Sin red y sin procesos reales: `subprocess.Popen` se sustituye por un falso que escribe un JSONL
de mentira (evento `done` + `run_result` con el modelo del SSOT) y devuelve rc=0. El ledger y el
directorio de logs se redirigen a `tmp_path` con las variables del proyecto.
"""

import json
import os
import sys
from pathlib import Path

import pytest

from src.core import delegacion, presupuesto, sesion_raiz
from src.core.sesion_raiz import (
    SesionRaizBloqueadaError,
    construir_comando_raiz,
    entorno_raiz,
    lanzar_sesion_raiz,
    system_prompt_raiz,
)

_MODELO_ARQUITECTO = "@preset/ejecutor-cohere-fp8"


@pytest.fixture(autouse=True)
def _entorno_aislado(monkeypatch, tmp_path):
    """Ledger, logs y procedencia dentro de `tmp_path`; sin cortacircuito en el entorno."""
    monkeypatch.setenv("ECOSISTEMA_DELEGATION_LEDGER", str(tmp_path / "ledger.jsonl"))
    monkeypatch.setenv("ECOSISTEMA_DELEGATION_LOGS_DIR", str(tmp_path))
    monkeypatch.delenv("ECOSISTEMA_DELEGATION_DEPTH", raising=False)
    monkeypatch.setattr("src.core.gate_modelos._LOG_PROCEDENCIA", tmp_path / "prov.jsonl")
    monkeypatch.setattr("src.core.delegacion.registrar_procedencia", lambda *a, **k: None)


class _ProcFalso:
    """Proceso falso: `wait` termina de inmediato con el returncode indicado."""

    def __init__(self, pid, rc=0):
        self.pid = pid
        self.returncode = None
        self._rc = rc

    def wait(self, timeout=None):
        self.returncode = self._rc
        return self._rc


def _jsonl_raiz(total=0.01):
    """Salida JSONL falsa con la forma real: `done` + `run_result` (modelo y usage)."""
    usage = {"inputTokens": 1000, "outputTokens": 100, "cacheReadTokens": 0, "totalCost": total}
    run_result = {
        "type": "run_result",
        "finishReason": "completed",
        "iterations": 10,
        "usage": usage,
        "model": {"id": _MODELO_ARQUITECTO, "provider": "openrouter"},
    }
    done = {"type": "agent_event", "event": {"type": "done", "reason": "completed"}}
    return (json.dumps(done) + "\n" + json.dumps(run_result) + "\n").encode()


def _popen_falso(llamadas, salida=None):
    """Popen falso: el hijo escribe la salida; el vigilante (`sys.executable`) solo se registra."""
    salida = _jsonl_raiz() if salida is None else salida

    def popen(cmd, **kwargs):
        llamadas.append({"cmd": cmd, "kwargs": kwargs})
        if cmd[0] == sys.executable:  # `presupuesto vigilar`
            return _ProcFalso(9999)
        handle = kwargs.get("stdout")
        if handle is not None and salida is not None:
            handle.write(salida)
            handle.flush()
        return _ProcFalso(4242)

    return popen


# --- Fail-closed por profundidad -----------------------------------------------------------


def test_profundidad_uno_rechaza_abrir_una_raiz(monkeypatch):
    monkeypatch.setenv("ECOSISTEMA_DELEGATION_DEPTH", "1")
    with pytest.raises(SesionRaizBloqueadaError):
        lanzar_sesion_raiz("arquitecto-ecosistema", "tarea", dry_run=True)
    with pytest.raises(SesionRaizBloqueadaError):
        lanzar_sesion_raiz("arquitecto-ecosistema", "tarea")


def test_cli_devuelve_2_si_la_profundidad_no_es_cero(monkeypatch, capsys):
    monkeypatch.setenv("ECOSISTEMA_DELEGATION_DEPTH", "1")
    rc = sesion_raiz._main(["--rol", "arquitecto-ecosistema", "--task", "x", "--dry-run"])
    capturado = capsys.readouterr()
    assert rc == 2
    assert "ERROR" in capturado.err
    assert "profundidad 1" in capturado.err


# --- Entorno y system prompt de la raiz ----------------------------------------------------


def test_entorno_raiz_elimina_el_cortacircuito_aunque_el_padre_lo_tenga(monkeypatch):
    monkeypatch.setenv("ECOSISTEMA_DELEGATION_DEPTH", "1")
    monkeypatch.setenv("ECOSISTEMA_DELEGATION_LEDGER", "x.jsonl")
    monkeypatch.setenv("ECOSISTEMA_DELEGATION_LOGS_DIR", "logs")
    monkeypatch.setenv("ECOSISTEMA_DELEGATION_OTRA", "cualquiera")

    env = entorno_raiz()

    assert not [k for k in env if k.startswith("ECOSISTEMA_DELEGATION")]
    assert env["PYTHONUTF8"] == "1"
    # El resto del entorno (PATH y compania) se conserva: solo se quita el cortacircuito.
    assert env.get("PATH") == os.environ.get("PATH")


def test_system_prompt_de_la_raiz_no_lleva_el_cortacircuito_terminal():
    system = system_prompt_raiz("arquitecto-ecosistema")
    assert "Skill: Arquitecto" in system
    assert "## SKILLS DISPONIBLES (bajo demanda)" in system
    assert "CORTACIRCUITO DE DELEGACION" not in system
    assert "PROHIBIDO delegar" not in system
    # El hijo SI lo lleva (la raiz delega un salto; el programador es hoja).
    cmd_hijo, _p, _m, _prio = delegacion.construir_comando("programador", "tarea")
    assert "CORTACIRCUITO DE DELEGACION" in cmd_hijo[cmd_hijo.index("--system") + 1]


def test_comando_raiz_lleva_el_modelo_y_provider_del_ssot():
    cmd, provider, model, prioridad = construir_comando_raiz("arquitecto-ecosistema", "tarea")
    assert (provider, model) == ("openrouter", _MODELO_ARQUITECTO)
    assert prioridad == "max"
    assert cmd[cmd.index("--provider") + 1] == provider
    assert cmd[cmd.index("--model") + 1] == model
    assert cmd[cmd.index("--cwd") + 1] == str(delegacion._ROOT)
    assert cmd[cmd.index("--timeout") + 1] == "2400"
    assert "-y" in cmd and "--json" in cmd
    assert cmd[-1] == "tarea"


def test_alias_legado_se_normaliza_al_rol_del_ssot():
    cmd, provider, model, _prio = construir_comando_raiz("rol-arquitecto", "tarea")
    assert (provider, model) == ("openrouter", _MODELO_ARQUITECTO)
    assert "Skill: Arquitecto" in cmd[cmd.index("--system") + 1]


# --- Dry run -------------------------------------------------------------------------------


def test_dry_run_devuelve_el_comando_sin_lanzar_nada(monkeypatch):
    monkeypatch.setattr(
        "src.core.runner.subprocess.Popen",
        lambda *_a, **_k: pytest.fail("--dry-run no debe lanzar ningun proceso"),
    )
    resultado = lanzar_sesion_raiz("arquitecto-ecosistema", "tarea", dry_run=True)
    assert resultado["dry_run"] is True
    assert resultado["sesion"] == "raiz"
    assert resultado["tope_usd"] == pytest.approx(0.12)
    assert resultado["max_iteraciones"] == 220
    assert resultado["max_minutos"] == pytest.approx(15.0)
    assert resultado["comando"][resultado["comando"].index("--model") + 1] == _MODELO_ARQUITECTO


def test_cli_dry_run_imprime_el_comando(capsys):
    rc = sesion_raiz._main(["--rol", "arquitecto-ecosistema", "--task", "x", "--dry-run"])
    datos = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert datos["dry_run"] is True
    assert datos["sesion"] == "raiz"
    assert "--model" in datos["comando"]


def test_cli_task_file_arma_la_tarea_con_la_ruta_absoluta(tmp_path, capsys):
    encargo = tmp_path / "encargo.md"
    encargo.write_text("# encargo\n", encoding="utf-8")
    rc = sesion_raiz._main(
        ["--rol", "arquitecto-ecosistema", "--task-file", str(encargo), "--dry-run"]
    )
    datos = json.loads(capsys.readouterr().out)
    tarea = datos["comando"][-1]
    assert rc == 0
    assert tarea.startswith("Lee y ejecuta exactamente las instrucciones de ")
    assert str(encargo.resolve()) in tarea
    assert f"Tu directorio de trabajo es {delegacion._ROOT}." in tarea


def test_task_y_task_file_juntos_son_error(tmp_path):
    encargo = tmp_path / "encargo.md"
    encargo.write_text("x", encoding="utf-8")
    with pytest.raises(SystemExit):
        sesion_raiz._main(
            ["--rol", "arquitecto-ecosistema", "--task", "x", "--task-file", str(encargo), "--dry-run"]
        )


# --- Lanzamiento real (con Popen falso): meta, vigilante, cierre, ledger y reporte ----------


def test_lanzar_escribe_meta_con_sesion_raiz_y_los_topes_del_rol(monkeypatch, tmp_path):
    panel = tmp_path / "ledger.jsonl"
    llamadas = []
    monkeypatch.setattr("src.core.runner.subprocess.Popen", _popen_falso(llamadas))

    resultado = lanzar_sesion_raiz("arquitecto-ecosistema", "encargo de prueba", espera=1)

    assert resultado["sesion"] == "raiz"
    assert resultado["pid"] == 4242
    assert resultado["tope_usd"] == pytest.approx(0.12)  # por_rol.arquitecto-ecosistema
    assert resultado["max_iteraciones"] == 220
    assert resultado["max_minutos"] == pytest.approx(15.0)
    assert resultado["completado"] is True
    salida = Path(resultado["salida"])
    meta = json.loads(
        salida.with_name(salida.name.replace(".out.json", ".meta.json")).read_text(encoding="utf-8")
    )
    assert meta["sesion"] == "raiz"
    assert meta["agent_id"] == "arquitecto-ecosistema"
    assert meta["tope_usd"] == pytest.approx(0.12)
    assert meta["max_iteraciones"] == 220
    assert meta["max_minutos"] == pytest.approx(15.0)

    # El entorno del hijo NO lleva el cortacircuito (aunque el padre lo tuviera puesto).
    env_hijo = llamadas[0]["kwargs"]["env"]
    assert not [k for k in env_hijo if k.startswith("ECOSISTEMA_DELEGATION")]
    assert env_hijo["PYTHONUTF8"] == "1"
    # Se lanzo el MISMO vigilante de presupuesto, con los topes del rol.
    vigilante = llamadas[1]["cmd"]
    assert vigilante[0] == sys.executable
    assert any("src.core.presupuesto" == parte for parte in vigilante)
    assert "vigilar" in vigilante
    assert vigilante[vigilante.index("--tope") + 1] == "0.12"
    assert vigilante[vigilante.index("--max-iteraciones") + 1] == "220"
    # El freno primario (tiempo) viaja al vigilante como --max-minutos.
    assert vigilante[vigilante.index("--max-minutos") + 1] == "15.0"

    # El cierre anota en el ledger el costo, la procedencia, el estado y `sesion`.
    cierre = resultado["cierre"]
    assert cierre["estado"] == "completado"
    assert cierre["procedencia"] == "MATCH"
    assert cierre["sesion"] == "raiz"
    assert cierre["totalCost"] == pytest.approx(0.01)
    linea = json.loads(panel.read_text(encoding="utf-8").strip().splitlines()[-1])
    assert linea["estado"] == "completado"
    assert linea["sesion"] == "raiz"
    assert linea["agent_id"] == "arquitecto-ecosistema"
    assert linea["totalCost"] == pytest.approx(0.01)


def test_la_raiz_aparece_en_el_reporte_finops_y_el_monitor_la_cierra(monkeypatch, tmp_path):
    panel = tmp_path / "ledger.jsonl"
    monkeypatch.setattr("src.core.runner.subprocess.Popen", _popen_falso([]))

    resultado = lanzar_sesion_raiz("arquitecto-ecosistema", "encargo de prueba", espera=1)

    datos = presupuesto.reporte(panel, tmp_path / "no_existe.db")
    assert datos["totales"]["por_rol"].get("arquitecto-ecosistema") == pytest.approx(0.01)
    assert datos["totales"]["por_fuente"]["agentes"] == pytest.approx(0.01)

    # `--monitor` la trata igual que a un despacho (cierre cacheado con sesion raiz).
    monitor = delegacion.monitorizar_salida(resultado["salida"], max_espera=1, intervalo=0.01)
    assert monitor["completado"] is True
    assert monitor["cierre"]["sesion"] == "raiz"


def test_la_raiz_informa_el_limite_y_el_tope_por_parametro(monkeypatch):
    monkeypatch.setattr("src.core.runner.subprocess.Popen", _popen_falso([]))
    resultado = lanzar_sesion_raiz(
        "programador", "encargo", espera=1, tope_usd=0.03, max_iteraciones=7
    )
    assert resultado["tope_usd"] == pytest.approx(0.03)
    assert resultado["max_iteraciones"] == 7


def test_flujo_agotado_bloquea_la_raiz_sin_lanzar_nada(monkeypatch, tmp_path):
    panel = tmp_path / "ledger.jsonl"
    panel.write_text(
        json.dumps({"clave": "previa", "flujo": "f", "estado": "completado", "totalCost": 0.35}) + "\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(
        "src.core.delegacion._despachar_en_segundo_plano",
        lambda *_a, **_k: pytest.fail("el flujo agoto su tope: no debe lanzarse nada"),
    )

    resultado = lanzar_sesion_raiz("arquitecto-ecosistema", "encargo", flujo="f")

    assert resultado["bloqueado_por_presupuesto"] is True
    assert resultado["completado"] is False
    assert resultado["sesion"] == "raiz"
    assert "f" in resultado["motivo"]


# --- H-7 (Bloque D3.3): la raiz tambien sale con 5 si la procedencia se rechaza --------------


def test_cli_de_la_raiz_sale_con_5_si_la_procedencia_se_rechaza(monkeypatch, capsys):
    monkeypatch.setattr(
        sesion_raiz,
        "lanzar_sesion_raiz",
        lambda *a, **k: {
            "agent_id": "arquitecto-ecosistema",
            "cierre": {"estado": "procedencia_rechazada", "procedencia": "MISMATCH"},
            "returncode": 0,
        },
    )
    rc = sesion_raiz._main(["--rol", "arquitecto-ecosistema", "--task", "x"])
    capturado = capsys.readouterr()
    assert rc == delegacion.RC_PROCEDENCIA_RECHAZADA == 5
    assert "AVISO: procedencia rechazada" in capturado.err


def test_cli_de_la_raiz_sigue_saliendo_con_0_cuando_el_cierre_es_bueno(monkeypatch):
    monkeypatch.setattr(
        sesion_raiz,
        "lanzar_sesion_raiz",
        lambda *a, **k: {
            "agent_id": "arquitecto-ecosistema",
            "cierre": {"estado": "completado", "procedencia": "MATCH"},
            "returncode": 0,
        },
    )
    assert sesion_raiz._main(["--rol", "arquitecto-ecosistema", "--task", "x"]) == 0


# --- Bloque ITER-RAIZ en el prompt de tarea (S2.35, solo arquitecto-ecosistema) --------------


def test_arquitecto_raiz_recibe_bloque_iter_raiz_con_n_efectivo_y_conserva_tarea_task(capsys):
    tarea_orig = "Diseña e implementa la fase siguiente."
    rc = sesion_raiz._main(["--rol", "arquitecto-ecosistema", "--task", tarea_orig, "--dry-run"])
    datos = json.loads(capsys.readouterr().out)
    cmd = datos["comando"]
    prompt_tarea = cmd[-1]
    system = cmd[cmd.index("--system") + 1]

    assert rc == 0
    assert prompt_tarea.startswith(tarea_orig)
    assert "[S2.35 ITER-RAIZ] Tienes un maximo de 220 iteraciones." in prompt_tarea
    assert "Si te acercas a 210 iteraciones" in prompt_tarea
    assert "--desacoplado" in prompt_tarea
    assert "--estado" in prompt_tarea
    assert prompt_tarea.endswith(delegacion.RESTRICCION_ENV_TAREA)
    assert prompt_tarea.count(delegacion.RESTRICCION_ENV_TAREA) == 1
    assert "[S2.35 ITER-RAIZ]" not in system


def test_arquitecto_raiz_task_file_y_max_iteraciones_personalizado(tmp_path, capsys):
    encargo = tmp_path / "encargo_36q.md"
    encargo.write_text("# Encargo\n", encoding="utf-8")
    rc = sesion_raiz._main(
        [
            "--rol", "arquitecto-ecosistema",
            "--task-file", str(encargo),
            "--max-iteraciones", "40",
            "--dry-run",
        ]
    )
    datos = json.loads(capsys.readouterr().out)
    prompt_tarea = datos["comando"][-1]

    assert rc == 0
    assert prompt_tarea.startswith("Lee y ejecuta exactamente las instrucciones de ")
    assert str(encargo.resolve()) in prompt_tarea
    assert "[S2.35 ITER-RAIZ] Tienes un maximo de 40 iteraciones." in prompt_tarea
    assert "Si te acercas a 30 iteraciones" in prompt_tarea
    assert "--desacoplado" in prompt_tarea


def test_otro_rol_raiz_no_recibe_bloque_iter_raiz(tmp_path, capsys):
    tarea_orig = "Implementa el modulo X."
    rc1 = sesion_raiz._main(["--rol", "programador", "--task", tarea_orig, "--dry-run"])
    datos1 = json.loads(capsys.readouterr().out)
    assert rc1 == 0
    assert datos1["comando"][-1] == tarea_orig
    assert "[S2.35 ITER-RAIZ]" not in datos1["comando"][-1]

    encargo = tmp_path / "encargo_prog.md"
    encargo.write_text("# Encargo\n", encoding="utf-8")
    rc2 = sesion_raiz._main(["--rol", "programador", "--task-file", str(encargo), "--dry-run"])
    datos2 = json.loads(capsys.readouterr().out)
    assert rc2 == 0
    assert "[S2.35 ITER-RAIZ]" not in datos2["comando"][-1]


def test_arquitecto_raiz_sin_limite_iteraciones_mantiene_bloque_valido():
    res = lanzar_sesion_raiz(
        "arquitecto-ecosistema", "tarea sin limite", max_iteraciones=0, dry_run=True
    )
    prompt_tarea = res["comando"][-1]
    assert res["max_iteraciones"] is None
    assert prompt_tarea.startswith("tarea sin limite")
    assert "[S2.35 ITER-RAIZ]" in prompt_tarea
    assert "--desacoplado" in prompt_tarea
