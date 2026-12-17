"""Pruebas unitarias de `src.core.memoria_consolidador` (MODO-NEXO-F1c)."""

from __future__ import annotations

import json
import os
from types import SimpleNamespace

import pytest

from src.core import memoria_consolidador as mc


def _proc(rc: int = 0, stdout: str = "", stderr: str = ""):
    return SimpleNamespace(returncode=rc, stdout=stdout, stderr=stderr)


def test_recolectar_contexto_preserva_rutas_con_punto_y_filtra_db(tmp_path):
    llamadas: list[list[str]] = []

    def fake_run(cmd, **kwargs):
        llamadas.append(cmd)
        if cmd[:2] == ["git", "log"]:
            return _proc(0, "abc1234 S2.44 feat: algo\ndef5678 S2.43 docs: otro\n")
        if cmd[:2] == ["git", "diff"]:
            return _proc(0, "AGENTS.md\nshared/db/oculta.db\n")
        if cmd[:2] == ["git", "status"]:
            # La primera linea empieza con espacio (' M .clinerules') para probar que no se recorta.
            return _proc(0, " M .clinerules\n?? docs/memoria/INDICE.md\n?? shared/db/tmp.db\n")
        return _proc(0, "")

    ctx = mc.recolectar_contexto(
        tmp_path,
        resumen="Cierre F1",
        desde_commit="HEAD~2",
        ejecutar=fake_run,
        verificar_fn=lambda _r: (True, []),
    )

    assert ctx["commits"] == ["abc1234 S2.44 feat: algo", "def5678 S2.43 docs: otro"]
    assert ctx["archivos_cambiados"] == [
        "AGENTS.md",
        ".clinerules",
        "docs/memoria/INDICE.md",
    ]
    assert ctx["resumen"] == "Cierre F1"
    assert any("HEAD~2..HEAD" in " ".join(c) for c in llamadas)


def test_construir_prompt_incluye_reglas_y_contexto():
    prompt = mc.construir_prompt_consolidacion(
        {
            "commits": ["1111111 S2.44 cierre"],
            "archivos_cambiados": ["AGENTS.md", "docs/memoria/decisiones.md"],
            "resumen": "Entrega F1",
            "estado_memoria": {"ok": True, "fallos": []},
        }
    )
    assert "Entrega F1" in prompt
    assert "1111111 S2.44 cierre" in prompt
    assert "AGENTS.md" in prompt
    assert "<= 150 lineas" in prompt
    assert "[ADR]" in prompt
    assert "[RECHAZADA]" in prompt
    assert "[CORRECCION]" in prompt
    assert "preferencias_globales.md" in prompt


def test_dry_run_no_lanza_agente_y_valida_memoria(tmp_path):
    comandos: list[list[str]] = []

    def fake_run(cmd, **kwargs):
        comandos.append(cmd)
        if cmd[0] == "git":
            return _proc(0, "")
        raise AssertionError(f"No debio ejecutarse agente en dry-run: {cmd}")

    res = mc.consolidar_memoria(
        raiz=tmp_path,
        resumen="Solo prueba seca",
        dry_run=True,
        ejecutar=fake_run,
        verificar_fn=lambda _r: (True, []),
    )

    assert res["ok"] is True
    assert res["dry_run"] is True
    assert res["rc_agente"] is None
    assert res["check_ok"] is True
    assert all(cmd[0] == "git" for cmd in comandos)


def test_ejecutor_agy_corre_agente_y_luego_memoria_check(tmp_path):
    orden: list[str] = []

    def fake_run(cmd, **kwargs):
        if cmd[0] == "git":
            return _proc(0, "abc S2.44 commit\n")
        orden.append("agente")
        assert cmd[0] == "agy-falso.exe"
        assert "-p" in cmd
        return _proc(0, "Memoria actualizada.")

    def fake_check(_raiz):
        orden.append("check")
        return True, []

    res = mc.consolidar_memoria(
        raiz=tmp_path,
        resumen="Cierre real simulado",
        ejecutor="agy",
        dry_run=False,
        ejecutar=fake_run,
        verificar_fn=fake_check,
        agy_bin="agy-falso.exe",
    )

    assert res["ok"] is True
    assert res["rc_agente"] == 0
    assert res["check_ok"] is True
    assert orden == ["check", "agente", "check"]


def test_ejecutor_cline_usa_construir_comando_sin_tocar_depth(tmp_path, monkeypatch):
    monkeypatch.delenv("ECOSISTEMA_DELEGATION_DEPTH", raising=False)
    capturado: dict[str, object] = {}

    def fake_construir(rol, task, **kw):
        capturado["rol"] = rol
        capturado["task"] = task
        return (["cline-cli-falso", "--model", "m", task], "openrouter", "m", "low")

    monkeypatch.setattr(mc.roles_repo, "construir_comando", fake_construir)

    def fake_run(cmd, **kwargs):
        if cmd[0] == "git":
            return _proc(0, "")
        capturado["cmd"] = cmd
        return _proc(0, "OK")

    res = mc.consolidar_memoria(
        raiz=tmp_path,
        resumen="Cierre con cline",
        ejecutor="cline",
        dry_run=False,
        ejecutar=fake_run,
        verificar_fn=lambda _r: (True, []),
    )

    assert res["ok"] is True
    assert capturado["rol"] == "documentador"
    assert "ECOSISTEMA_DELEGATION_DEPTH" not in os.environ


def test_falla_si_memoria_check_falla_tras_consolidar(tmp_path):
    estados = iter([(True, []), (False, ["docs/memoria/INDICE.md supera el tope"])])

    def fake_run(cmd, **kwargs):
        if cmd[0] == "git":
            return _proc(0, "")
        return _proc(0, "ok")

    res = mc.consolidar_memoria(
        raiz=tmp_path,
        ejecutor="agy",
        dry_run=False,
        ejecutar=fake_run,
        verificar_fn=lambda _r: next(estados),
        agy_bin="agy.exe",
    )

    assert res["ok"] is False
    assert res["check_ok"] is False
    assert res["fallos"] == ["docs/memoria/INDICE.md supera el tope"]


def test_cli_dry_run_json_y_error_si_falta_agy(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(mc, "verificar_memoria", lambda _r: (True, []))
    monkeypatch.setattr(
        mc.subprocess,
        "run",
        lambda *a, **kw: _proc(0, ""),
    )

    rc_ok = mc.main(["--dry-run", "--resumen", "Cli test", "--raiz", str(tmp_path), "--json"])
    datos = json.loads(capsys.readouterr().out)
    assert rc_ok == 0
    assert datos["ok"] is True
    assert datos["dry_run"] is True

    monkeypatch.setattr(mc, "encontrar_agy", lambda: None)
    rc_err = mc.main(["--ejecutor", "agy", "--raiz", str(tmp_path)])
    err_out = capsys.readouterr().out
    assert rc_err == 1
    assert "ERROR" in err_out

    with pytest.raises(ValueError):
        mc.consolidar_memoria(raiz=tmp_path, ejecutor="desconocido")
