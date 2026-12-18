"""Pruebas hermeticas de lock de concurrencia, muerte silenciosa, leer_ledger y --espera 18."""

from __future__ import annotations

import inspect
import json
import subprocess
import time

from src.core import delegacion, ledger, presupuesto, runner, sesion_raiz


class _PopenFalso:
    """Proceso falso para aislar pruebas sin lanzar cline-cli."""

    def __init__(self, pid=5151, returncode=0, expira=False):
        self.pid = pid
        self.returncode = None
        self._rc = returncode
        self._expira = expira

    def wait(self, timeout=None):
        if self._expira:
            raise subprocess.TimeoutExpired(cmd="cline-cli", timeout=timeout)
        self.returncode = self._rc
        return self._rc


def _aislar(monkeypatch, tmp_path):
    panel = tmp_path / "ledger.jsonl"
    logs_dir = tmp_path / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("ECOSISTEMA_DELEGATION_LEDGER", str(panel))
    monkeypatch.setenv("ECOSISTEMA_DELEGATION_LOGS_DIR", str(logs_dir))
    monkeypatch.delenv("ECOSISTEMA_DELEGATION_DEPTH", raising=False)
    monkeypatch.setattr("src.core.cierre.registrar_procedencia", lambda *a, **k: None)
    monkeypatch.setattr("src.core.runner.registrar_procedencia", lambda *a, **k: None)
    return panel, logs_dir


def test_leer_ledger_seguro_sin_archivo_y_con_lineas(tmp_path):
    panel = tmp_path / "no_existe.jsonl"
    assert ledger.leer_ledger(panel) == []

    panel.write_text('{"clave":"a","estado":"completado"}\n{corrupta\n["lista"]\n', encoding="utf-8")
    assert ledger.leer_ledger(panel) == [{"clave": "a", "estado": "completado"}]


def test_espera_default_es_18(monkeypatch, tmp_path):
    assert inspect.signature(runner.lanzar_agente_rol).parameters["espera"].default == 18
    assert sesion_raiz.ESPERA_DEFAULT == 18

    _aislar(monkeypatch, tmp_path)
    capturado = {}

    def _falso(agent_id, task, **kwargs):
        capturado["espera"] = kwargs["espera"]
        return {"agent_id": agent_id, "dry_run": True}

    monkeypatch.setattr(delegacion, "lanzar_agente_rol", _falso)
    rc = delegacion._main(["--agent", "programador", "--task", "hola", "--dry-run"])
    assert rc == 0
    assert capturado["espera"] == 18


def test_lock_concurrente_bloquea_fail_closed_con_pid_vivo(monkeypatch, tmp_path, capsys):
    _panel, logs_dir = _aislar(monkeypatch, tmp_path)
    salida_activa = logs_dir / "deleg_prev.out.json"
    ledger.adquirir_lock_workspace(
        pid=98765, agent_id="programador", clave="clave_prev", salida=salida_activa
    )
    monkeypatch.setattr(presupuesto, "pid_vivo", lambda pid: int(pid) == 98765)
    monkeypatch.setattr(
        "src.core.runner.subprocess.Popen",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("no debe lanzar Popen")),
    )

    res = delegacion.lanzar_agente_rol("arquitecto-ecosistema", "otra tarea", dry_run=False, detach=True)
    assert res["completado"] is False
    assert res["bloqueado_por_concurrencia"] is True
    assert res["pid_activo"] == 98765
    assert res["agent_id_activo"] == "programador"
    assert res["salida_activa"] == str(salida_activa)
    assert "98765" in res["motivo"]

    rc = delegacion._main(["--agent", "arquitecto-ecosistema", "--task", "otra tarea", "--detach"])
    err = capsys.readouterr().err
    assert rc == delegacion.RC_CONCURRENCIA
    assert "concurrencia" in err


def test_lock_huerfano_con_pid_muerto_cierra_fallido_y_permite_despachar(monkeypatch, tmp_path):
    panel, logs_dir = _aislar(monkeypatch, tmp_path)
    salida_vieja = logs_dir / "deleg_muerta.out.json"
    salida_vieja.write_text("", encoding="utf-8")
    meta_vieja = logs_dir / "deleg_muerta.meta.json"
    meta_vieja.write_text(
        json.dumps(
            {
                "agent_id": "programador",
                "model": "@preset/ejecutor-cohere-fp8",
                "clave": "clave_muerta",
                "panel": str(panel),
                "pid": 22222,
            }
        ),
        encoding="utf-8",
    )
    ledger.adquirir_lock_workspace(
        pid=22222, agent_id="programador", clave="clave_muerta", salida=salida_vieja
    )
    monkeypatch.setattr(presupuesto, "pid_vivo", lambda _pid: False)
    monkeypatch.setattr(
        "src.core.runner.subprocess.Popen",
        lambda *a, **k: _PopenFalso(pid=33333, returncode=0),
    )

    res = delegacion.lanzar_agente_rol("programador", "nueva tarea", dry_run=False, detach=True, espera=1)
    assert res.get("bloqueado_por_concurrencia") is not True
    assert res["returncode"] == 0
    assert not ledger.ruta_lock_workspace().exists()

    cierre_viejo = json.loads((logs_dir / "deleg_muerta.cierre.json").read_text(encoding="utf-8"))
    assert cierre_viejo["estado"] == "fallido"
    assert cierre_viejo["motivo"] == "muerte_silenciosa_sin_done"
    registros = ledger.leer_ledger(panel)
    assert any(r.get("clave") == "clave_muerta" and r.get("estado") == "fallido" for r in registros)


def test_muerte_silenciosa_en_idempotencia_cierra_y_permite_reintento_sin_force(monkeypatch, tmp_path):
    panel, _logs_dir = _aislar(monkeypatch, tmp_path)
    tarea = "reparar reporte"
    clave = ledger.clave_idempotencia("programador", tarea)

    # Primer lanzamiento queda en segundo plano (`estado="lanzado"` con pid y salida + lock).
    monkeypatch.setattr(
        "src.core.runner.subprocess.Popen",
        lambda *a, **k: _PopenFalso(pid=44444, expira=True),
    )
    primero = delegacion.lanzar_agente_rol("programador", tarea, dry_run=False, detach=True, espera=0.05)
    assert primero["completado"] is False
    assert primero["pid"] == 44444
    assert ledger.ruta_lock_workspace().exists()
    ultimo_lanzado = ledger.leer_ledger(panel)[-1]
    assert ultimo_lanzado["estado"] == "lanzado"
    assert ultimo_lanzado["pid"] == 44444
    assert ultimo_lanzado["salida"] == primero["salida"]

    # El hijo muere en silencio sin `.cierre.json` ni evento `done`.
    monkeypatch.setattr(presupuesto, "pid_vivo", lambda _pid: False)
    monkeypatch.setattr(
        "src.core.runner.subprocess.Popen",
        lambda *a, **k: _PopenFalso(pid=55555, returncode=0),
    )

    # Reintento inmediato con el MISMO prompt y rol, SIN --force y SIN fallback.
    reintento = delegacion.lanzar_agente_rol("programador", tarea, dry_run=False, detach=True, espera=1)
    assert reintento.get("omitido") is not True
    assert reintento.get("bloqueado_por_concurrencia") is not True
    assert reintento["pid"] == 55555
    assert reintento["returncode"] == 0

    estados_clave = [r["estado"] for r in ledger.leer_ledger(panel) if r.get("clave") == clave]
    assert estados_clave[0] == "lanzado"
    assert "fallido" in estados_clave
    assert "fallido" in ledger.ESTADOS_NO_BLOQUEANTES
    assert not ledger.ruta_lock_workspace().exists()


def test_compatibilidad_lanzado_sin_pid_sigue_bloqueando_en_ventana(tmp_path):
    panel = tmp_path / "ledger.jsonl"
    clave = ledger.clave_idempotencia("programador", "sin pid")
    panel.write_text(
        json.dumps({"clave": clave, "ts": time.time(), "estado": "lanzado"}) + "\n",
        encoding="utf-8",
    )
    assert ledger.recuperar_despacho_muerto(clave, panel) is False
    assert ledger.despacho_reciente(clave, panel) is True
