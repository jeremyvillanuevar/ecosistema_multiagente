"""Pruebas unitarias para despachar_async, estado_despacho y CandadoInstanciaMCP."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from src.core import mcp_despacho


def _llamar_tool(name: str, arguments: dict | None = None, req_id: int = 1) -> dict:
    resp = mcp_despacho.procesar_mensaje(
        {
            "jsonrpc": "2.0",
            "id": req_id,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments if arguments is not None else {}},
        }
    )
    assert resp is not None
    return resp


def _esperar_pid_muerto(pid: int, timeout_s: float = 5.0) -> None:
    limite = time.monotonic() + timeout_s
    while time.monotonic() < limite:
        if not mcp_despacho._pid_vivo(pid):
            return
        time.sleep(0.05)


def test_despachar_async_valida_argumentos():
    r = _llamar_tool("despachar_async", {"task": "   "})
    assert r["result"]["isError"] is True
    assert r["result"]["structuredContent"]["estado"] == "error"

    r2 = _llamar_tool("despachar_async", {"task": "hola", "timeout_s": 0})
    assert r2["result"]["isError"] is True

    r3 = _llamar_tool("despachar_async", {"task": "hola", "politica": "invalida"})
    assert r3["result"]["isError"] is True


def test_despachar_async_lanza_sin_bloquear_y_guarda_meta(monkeypatch, tmp_path):
    async_dir = tmp_path / "despachos_async"
    monkeypatch.setenv(mcp_despacho.ENV_DIR_DESPACHOS_ASYNC, str(async_dir))
    monkeypatch.setattr(
        mcp_despacho,
        "_comando_delegacion",
        lambda agent, params: [sys.executable, "-c", "import time; time.sleep(0.5); print('listo')"],
    )

    inicio = time.monotonic()
    resp = _llamar_tool(
        "despachar_async",
        {"agent": "programador", "task": "tarea async", "bolsa": "agy-gemini", "modelo": "gemini-helium-low", "timeout_s": 60},
    )
    duracion = time.monotonic() - inicio
    assert duracion < 1.5
    assert resp["result"]["isError"] is False

    sc = resp["result"]["structuredContent"]
    assert sc["estado"] == "en_curso"
    assert sc["agent"] == "programador"
    assert sc["bolsa"] == "agy-gemini"
    assert isinstance(sc["pid"], int) and sc["pid"] > 0
    dispatch_id = sc["dispatch_id"]
    assert Path(sc["log_path"]) == async_dir / dispatch_id / "stdout.log"

    meta_path = async_dir / dispatch_id / "meta.json"
    assert meta_path.is_file()
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    assert meta["dispatch_id"] == dispatch_id
    assert meta["pid"] == sc["pid"]
    assert meta["agent"] == "programador"
    assert meta["bolsa"] == "agy-gemini"
    assert meta["modelo"] == "gemini-helium-low"
    assert meta["estado"] == "en_curso"
    assert meta["timeout_s"] == 60
    assert Path(meta["log_stdout"]).name == "stdout.log"
    assert Path(meta["log_stderr"]).name == "stderr.log"

    # Mientras corre: estado en_curso
    est = _llamar_tool("estado_despacho", {"dispatch_id": dispatch_id})
    assert est["result"]["isError"] is False
    assert est["result"]["structuredContent"]["estado"] == "en_curso"
    assert est["result"]["structuredContent"]["elapsed_s"] >= 0.0

    # Esperar y limpiar proceso hijo
    proc = mcp_despacho._PROCESOS_ASYNC.get(dispatch_id)
    if proc is not None:
        proc.wait(timeout=5)
        mcp_despacho._PROCESOS_ASYNC.pop(dispatch_id, None)


def test_estado_despacho_desconocido_e_invalido(monkeypatch, tmp_path):
    monkeypatch.setenv(mcp_despacho.ENV_DIR_DESPACHOS_ASYNC, str(tmp_path))

    r_inexistente = _llamar_tool("estado_despacho", {"dispatch_id": "20261227_000000_deadbeef"})
    assert r_inexistente["result"]["isError"] is True
    assert r_inexistente["result"]["structuredContent"]["estado"] == "desconocido"

    r_invalido = _llamar_tool("estado_despacho", {"dispatch_id": "../escape"})
    assert r_invalido["result"]["isError"] is True
    assert r_invalido["result"]["structuredContent"]["estado"] == "desconocido"


def test_estado_despacho_completado_con_jsonl_agy_y_traza(monkeypatch, tmp_path):
    monkeypatch.setenv(mcp_despacho.ENV_DIR_DESPACHOS_ASYNC, str(tmp_path))
    dispatch_id = "20261227_150000_abcd1234"
    carpeta = tmp_path / dispatch_id
    carpeta.mkdir(parents=True)
    log_out = carpeta / "stdout.log"
    log_err = carpeta / "stderr.log"
    traza = [{"bolsa": "agy-gemini", "ok": True, "motivo": "ok"}]
    jsonl = "\n".join(
        [
            json.dumps({"event": {"type": "content_start", "contentType": "text", "agentId": "a1", "accumulated": "Parcial"}}),
            json.dumps({"event": {"type": "content_update", "contentType": "text", "agentId": "a1", "accumulated": "Respuesta final agy JSONL"}}),
            json.dumps({"traza_validacion_cascada": traza}),
        ]
    )
    log_out.write_text(jsonl + "\n", encoding="utf-8")
    log_err.write_text("", encoding="utf-8")
    meta = {
        "dispatch_id": dispatch_id,
        "pid": 999999,
        "agent": "programador",
        "bolsa": "agy-gemini",
        "modelo": "gemini-helium-low",
        "estado": "en_curso",
        "started_epoch": time.time() - 5.0,
        "timeout_s": 120,
        "log_stdout": str(log_out),
        "log_stderr": str(log_err),
    }
    (carpeta / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
    monkeypatch.setattr(mcp_despacho, "_proceso_coincide", lambda pid, creado: False)

    resp = _llamar_tool("estado_despacho", {"dispatch_id": dispatch_id})
    assert resp["result"]["isError"] is False
    sc = resp["result"]["structuredContent"]
    assert sc["estado"] == "completado"
    assert sc["completado"] is True
    assert sc["respuesta"] == "Respuesta final agy JSONL"
    assert sc["traza_validacion"] == traza
    assert sc["log_path"] == str(log_out)
    assert sc["elapsed_s"] >= 0.0


def test_estado_despacho_fallido(monkeypatch, tmp_path):
    monkeypatch.setenv(mcp_despacho.ENV_DIR_DESPACHOS_ASYNC, str(tmp_path))
    dispatch_id = "20261227_150001_fail0001"
    carpeta = tmp_path / dispatch_id
    carpeta.mkdir(parents=True)
    log_out = carpeta / "stdout.log"
    log_err = carpeta / "stderr.log"
    log_out.write_text("", encoding="utf-8")
    log_err.write_text("boom en ejecucion", encoding="utf-8")
    meta = {
        "dispatch_id": dispatch_id,
        "pid": 999998,
        "agent": "programador",
        "bolsa": "openrouter",
        "estado": "en_curso",
        "started_epoch": time.time() - 3.0,
        "timeout_s": 60,
        "log_stdout": str(log_out),
        "log_stderr": str(log_err),
    }
    (carpeta / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
    monkeypatch.setattr(mcp_despacho, "_proceso_coincide", lambda pid, creado: False)

    resp = _llamar_tool("estado_despacho", {"dispatch_id": dispatch_id})
    assert resp["result"]["isError"] is True
    sc = resp["result"]["structuredContent"]
    assert sc["estado"] == "fallido"
    assert sc["completado"] is False
    assert "boom en ejecucion" in sc["motivo_fallo"]


def test_estado_despacho_timeout_termina_proceso(monkeypatch, tmp_path):
    monkeypatch.setenv(mcp_despacho.ENV_DIR_DESPACHOS_ASYNC, str(tmp_path))
    dispatch_id = "20261227_150002_time0001"
    carpeta = tmp_path / dispatch_id
    carpeta.mkdir(parents=True)
    log_out = carpeta / "stdout.log"
    log_err = carpeta / "stderr.log"
    log_out.write_text("", encoding="utf-8")
    log_err.write_text("", encoding="utf-8")

    proc = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(30)"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        **mcp_despacho._kwargs_segundo_plano(),
    )
    try:
        meta = {
            "dispatch_id": dispatch_id,
            "pid": proc.pid,
            "pid_creado_epoch": mcp_despacho._creacion_proceso(proc.pid),
            "agent": "programador",
            "bolsa": "agy-gemini",
            "estado": "en_curso",
            "started_epoch": time.time() - 10.0,
            "timeout_s": 1,
            "margen_timeout_s": 0,
            "log_stdout": str(log_out),
            "log_stderr": str(log_err),
        }
        (carpeta / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
        mcp_despacho._PROCESOS_ASYNC[dispatch_id] = proc

        resp = _llamar_tool("estado_despacho", {"dispatch_id": dispatch_id})
        assert resp["result"]["isError"] is True
        sc = resp["result"]["structuredContent"]
        assert sc["estado"] == "timeout"
        assert sc["completado"] is False
        assert "timeout_s=1" in sc["motivo_fallo"]
        _esperar_pid_muerto(proc.pid)
        assert not mcp_despacho._pid_vivo(proc.pid)
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)
        mcp_despacho._PROCESOS_ASYNC.pop(dispatch_id, None)


def test_candado_instancia_mcp_pid_vivo_bloquea_y_libera(tmp_path):
    lock_path = tmp_path / "mcp_despacho.lock.json"
    # Simula otra instancia viva usando un pid real distinto al nuestro
    proc = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(30)"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        lock_path.write_text(
            json.dumps(
                {
                    "pid": proc.pid,
                    "creado_epoch": mcp_despacho._creacion_proceso(proc.pid),
                    "started_at": "2026-12-27T15:00:00+00:00",
                }
            ),
            encoding="utf-8",
        )
        candado = mcp_despacho.CandadoInstanciaMCP(lock_path)
        with pytest.raises(mcp_despacho.InstanciaDuplicadaError):
            candado.adquirir()

        # servir_con_candado falla limpiamente con codigo estructurado sin tocar el lock
        err = io.StringIO()
        rc = mcp_despacho.servir_con_candado(lock_path, stderr=err)
        assert rc == mcp_despacho.RC_INSTANCIA_DUPLICADA
        aviso = json.loads(err.getvalue().strip())
        assert aviso["evento"] == "mcp_instancia_duplicada"
        assert aviso["codigo"] == mcp_despacho.CODIGO_INSTANCIA_DUPLICADA
        assert aviso["pid_existente"] == proc.pid
        assert aviso["ts"].endswith("-05:00")
        assert datetime.fromisoformat(aviso["ts"]).utcoffset() == timedelta(hours=-5)
        assert lock_path.is_file()
    finally:
        proc.terminate()
        proc.wait(timeout=5)


def test_candado_instancia_mcp_limpia_pid_stale_y_libera_al_salir(tmp_path):
    lock_path = tmp_path / "mcp_despacho.lock.json"
    # Proceso que muere inmediatamente para obtener un PID stale real
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait(timeout=5)
    _esperar_pid_muerto(proc.pid)
    lock_path.write_text(json.dumps({"pid": proc.pid, "started_at": "2026-12-27T14:00:00+00:00"}), encoding="utf-8")

    with mcp_despacho.CandadoInstanciaMCP(lock_path) as candado:
        assert candado.adquirido is True
        info = json.loads(lock_path.read_text(encoding="utf-8"))
        assert info["pid"] == os.getpid()

    # Al salir del context manager se libera automaticamente
    assert not lock_path.exists()
