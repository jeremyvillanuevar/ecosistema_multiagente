"""Pruebas unitarias de `src.core.memoria_consolidador` (MODO-NEXO-F1c)."""

from __future__ import annotations

import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.core import memoria_consolidador as mc
from src.systems.skillopt import lecciones as lec


def _proc(rc: int = 0, stdout: str = "", stderr: str = ""):
    return SimpleNamespace(returncode=rc, stdout=stdout, stderr=stderr)


def _es_git(cmd, *args: str) -> bool:
    """True si `cmd` es `git <args...>`, comparando el ejecutable por BASENAME.

    El binario ya no es el literal `"git"`: `src.core.git_bin` resuelve su RUTA absoluta
    (`C:\\Program Files\\Git\\cmd\\git.exe`) porque en este host `git` no esta en el PATH.
    Comparar `cmd[0] == "git"` daba fakes ciegos (los comandos de git caian en la rama del
    agente). Aqui se compara el nombre del ejecutable y los argumentos posicionales.
    """
    if not cmd or Path(str(cmd[0])).stem.lower() != "git":
        return False
    return list(cmd[1 : 1 + len(args)]) == list(args)


def test_recolectar_contexto_preserva_rutas_con_punto_y_filtra_db(tmp_path):
    llamadas: list[list[str]] = []

    def fake_run(cmd, **kwargs):
        llamadas.append(cmd)
        if _es_git(cmd, "log"):
            return _proc(0, "abc1234 S2.44 feat: algo\ndef5678 S2.43 docs: otro\n")
        if _es_git(cmd, "diff"):
            return _proc(0, "AGENTS.md\nshared/db/oculta.db\n")
        if _es_git(cmd, "status"):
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
    assert "- **Regla:**" in prompt
    assert "600 caracteres" in prompt
    assert "tope, NO longitud objetivo" in prompt
    assert "preferencias_globales.md" in prompt


def test_dry_run_no_lanza_agente_y_valida_memoria(tmp_path):
    comandos: list[list[str]] = []

    def fake_run(cmd, **kwargs):
        comandos.append(cmd)
        if _es_git(cmd):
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
    assert all(_es_git(cmd) for cmd in comandos)


def _preparar_hooks_agy(raiz):
    """Preparacion minima de agy (hooks + reglas): el pre-chequeo fail-closed debe pasarla."""
    (raiz / ".clinerules").write_text("# Reglas de prueba\n", encoding="utf-8")
    reglas = raiz / ".cline" / "rules"
    reglas.mkdir(parents=True, exist_ok=True)
    (reglas / "00-memoria.md").write_text("# Memoria\n", encoding="utf-8")
    (reglas / "flujo_autonomo.md").write_text("# Flujo\n", encoding="utf-8")
    hooks = raiz / ".agents" / "hooks"
    hooks.mkdir(parents=True, exist_ok=True)
    (hooks / "guard_agy.cmd").write_text("@echo off\n", encoding="utf-8")
    (hooks / "contexto_agy.cmd").write_text("@echo off\n", encoding="utf-8")
    (raiz / ".agents" / "hooks.json").write_text(
        json.dumps(
            {
                "barrera-f2-agy": {
                    "PreToolUse": [
                        {
                            "matcher": "*",
                            "hooks": [
                                {
                                    "type": "command",
                                    "command": "hooks\\guard_agy.cmd",
                                    "timeout": 15,
                                }
                            ],
                        }
                    ]
                },
                "contexto-workspace-agy": {
                    "SessionStart": [
                        {"type": "command", "command": "hooks\\contexto_agy.cmd", "timeout": 20}
                    ]
                },
            }
        ),
        encoding="utf-8",
    )
    return raiz


def test_ejecutor_agy_corre_agente_y_luego_memoria_check(tmp_path):
    orden: list[str] = []
    capturado: dict[str, object] = {}
    _preparar_hooks_agy(tmp_path)

    def fake_run(cmd, **kwargs):
        if _es_git(cmd):
            return _proc(0, "abc S2.44 commit\n")
        orden.append("agente")
        capturado["cmd"] = cmd
        capturado["env"] = kwargs.get("env") or {}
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
    cmd = capturado["cmd"]
    # Misma preparacion que un rol despachado: --settings, --mode y el rol en el entorno del hijo.
    assert "--settings" in cmd and "--mode" in cmd
    settings = json.loads(cmd[cmd.index("--settings") + 1])
    assert "write_file(.env)" in settings["permissions"]["deny"]
    assert capturado["env"]["ECOSISTEMA_ROL_ACTUAL"] == "documentador"
    prompt = cmd[cmd.index("-p") + 1]
    assert "## TAREA" in prompt and "CORTACIRCUITO DE DELEGACION" in prompt


def test_ejecutor_agy_no_se_lanza_sin_la_preparacion_de_hooks(tmp_path):
    """Fail-closed: sin hooks ni reglas no se lanza agy (correria sin barrera F2 ni contexto)."""
    with pytest.raises(mc.contexto_workspace.HooksAgyError):
        mc.construir_comando_ejecutor(
            "agy", "prompt", raiz=tmp_path, agy_bin="agy-falso.exe"
        )



def test_ejecutor_cline_usa_construir_comando_sin_tocar_depth(tmp_path, monkeypatch):
    monkeypatch.delenv("ECOSISTEMA_DELEGATION_DEPTH", raising=False)
    capturado: dict[str, object] = {}

    def fake_construir(rol, task, **kw):
        capturado["rol"] = rol
        capturado["task"] = task
        return (["cline-cli-falso", "--model", "m", task], "openrouter", "m", "low")

    monkeypatch.setattr(mc.roles_repo, "construir_comando", fake_construir)

    def fake_run(cmd, **kwargs):
        if _es_git(cmd):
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
    _preparar_hooks_agy(tmp_path)


    def fake_run(cmd, **kwargs):
        if _es_git(cmd):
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


def _preparar_repo_memoria_falso(tmp_path):
    (tmp_path / "docs" / "memoria").mkdir(parents=True, exist_ok=True)
    (tmp_path / "docs" / "memoria" / "decisiones.md").write_text(
        "### [CORRECCION] COR-001 · No preguntar si sigo\n"
        "- **Corrección:** ejecutar de corrido dentro del alcance.\n\n"
        "### [CORRECCION] COR-002 · Responder en el chat\n"
        "- **Corrección:** veredicto primero.\n",
        encoding="utf-8",
    )
    skill_md = tmp_path / "src" / "skills" / "programador" / "SKILL.md"
    skill_md.parent.mkdir(parents=True, exist_ok=True)
    skill_md.write_text("# Skill intacto\n", encoding="utf-8")
    return tmp_path / "shared" / "lecciones_revisadas.jsonl", skill_md


def test_consolidar_memoria_dry_run_reporta_lecciones_sin_escribir(tmp_path):
    registro, skill_md = _preparar_repo_memoria_falso(tmp_path)

    res = mc.consolidar_memoria(
        raiz=tmp_path,
        resumen="Dry run con puente SkillOpt",
        dry_run=True,
        ejecutar=lambda *a, **kw: _proc(0, ""),
        verificar_fn=lambda _r: (True, []),
    )

    assert res["ok"] is True
    assert res["lecciones_skillopt"]["dry_run"] is True
    assert res["lecciones_skillopt"]["nuevas_detectadas"] == 2
    assert res["lecciones_skillopt"]["importadas"] == 0
    assert not registro.exists()
    assert skill_md.read_text(encoding="utf-8") == "# Skill intacto\n"


def test_consolidar_memoria_sincroniza_pendientes_e_idempotente(tmp_path):
    registro, skill_md = _preparar_repo_memoria_falso(tmp_path)
    _preparar_hooks_agy(tmp_path)


    def fake_run(cmd, **kwargs):
        if _es_git(cmd):
            return _proc(0, "")
        return _proc(0, "ok")

    res1 = mc.consolidar_memoria(
        raiz=tmp_path,
        ejecutor="agy",
        dry_run=False,
        ejecutar=fake_run,
        verificar_fn=lambda _r: (True, []),
        agy_bin="agy.exe",
    )
    assert res1["ok"] is True
    assert res1["lecciones_skillopt"]["importadas"] == 2
    cargadas = lec.cargar_lecciones(registro)
    assert len(cargadas) == 2
    assert all(item["estado"] == "pendiente" for item in cargadas)
    assert all(item["revisor"] is None for item in cargadas)
    assert skill_md.read_text(encoding="utf-8") == "# Skill intacto\n"

    res2 = mc.consolidar_memoria(
        raiz=tmp_path,
        ejecutor="agy",
        dry_run=False,
        ejecutar=fake_run,
        verificar_fn=lambda _r: (True, []),
        agy_bin="agy.exe",
    )
    assert res2["ok"] is True
    assert res2["lecciones_skillopt"]["importadas"] == 0
    assert res2["lecciones_skillopt"]["omitidas_duplicadas"] == 2
    assert len(lec.cargar_lecciones(registro)) == 2


def test_consolidar_memoria_no_escribe_lecciones_si_memoria_check_falla(tmp_path):
    registro, _skill_md = _preparar_repo_memoria_falso(tmp_path)
    _preparar_hooks_agy(tmp_path)
    estados = iter([(True, []), (False, ["fallo memoria_check"])])

    def fake_run(cmd, **kwargs):
        if _es_git(cmd):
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
    assert res["lecciones_skillopt"] == {"omitida": True, "motivo": "consolidacion_no_ok"}
    assert not registro.exists()


def test_cli_dry_run_imprime_resumen_lecciones_skillopt(tmp_path, monkeypatch, capsys):
    _preparar_repo_memoria_falso(tmp_path)
    monkeypatch.setattr(mc, "verificar_memoria", lambda _r: (True, []))
    monkeypatch.setattr(mc.subprocess, "run", lambda *a, **kw: _proc(0, ""))

    rc = mc.main(["--dry-run", "--resumen", "Cli resumen", "--raiz", str(tmp_path)])
    salida = capsys.readouterr().out
    assert rc == 0
    assert "SkillOpt lecciones (dry-run): nuevas_detectadas=2 | duplicadas=0 | total_actual=0 (sin escribir)" in salida


def test_ejecutor_agy_aisla_openrouter_y_registra_en_ledger(tmp_path, monkeypatch):
    from src.core import ledger

    _preparar_hooks_agy(tmp_path)
    panel = tmp_path / "ledger_consolidacion.jsonl"
    monkeypatch.setenv("OPENROUTER_API_KEY", "clave-falsa-no-debe-pasar")
    monkeypatch.setenv("ECOSISTEMA_PROPOSITO_LLAVE", "diario")
    capturado: dict[str, object] = {}

    def fake_run(cmd, **kwargs):
        if _es_git(cmd):
            return _proc(0, "abc123 commit\n")
        capturado["env"] = dict(kwargs.get("env") or {})
        return _proc(0, "Consolidacion OK")

    res = mc.consolidar_memoria(
        raiz=tmp_path,
        resumen="Cierre Paso 5b",
        ejecutor="agy",
        dry_run=False,
        ejecutar=fake_run,
        verificar_fn=lambda _r: (True, []),
        agy_bin="agy-falso.exe",
        panel=panel,
    )

    assert res["ok"] is True
    assert res["motor"] == "agy"
    assert res["ledger_clave"]
    # entorno_sin_openrouter elimina cualquier llave OpenRouter y el proposito heredado.
    assert "OPENROUTER_API_KEY" not in capturado["env"]
    assert "ECOSISTEMA_PROPOSITO_LLAVE" not in capturado["env"]
    assert capturado["env"]["ECOSISTEMA_ROL_ACTUAL"] == "documentador"

    registros = ledger.leer_ledger(panel)
    assert len(registros) == 1
    reg = registros[0]
    assert reg["clave"] == res["ledger_clave"]
    assert reg["estado"] == "completado"
    assert reg["origen"] == "memoria_consolidador"
    assert reg["agent_id"] == "documentador"
    assert reg["motor"] == "agy"
    assert reg["costo_usd"] == 0.0
    assert reg["check_ok"] is True


def test_ejecutor_agy_fallido_se_registra_en_ledger_y_dry_run_no_escribe_ledger(tmp_path):
    from src.core import ledger

    _preparar_hooks_agy(tmp_path)
    panel = tmp_path / "ledger_fallo.jsonl"

    res_dry = mc.consolidar_memoria(
        raiz=tmp_path,
        resumen="Solo dry run",
        dry_run=True,
        ejecutar=lambda *a, **k: _proc(0, ""),
        verificar_fn=lambda _r: (True, []),
        panel=panel,
    )
    assert res_dry["ok"] is True
    assert not panel.exists()

    def fake_run_fail(cmd, **kwargs):
        if _es_git(cmd):
            return _proc(0, "")
        return _proc(2, "", "fallo interno")

    res_fail = mc.consolidar_memoria(
        raiz=tmp_path,
        resumen="Cierre fallido",
        ejecutor="agy",
        dry_run=False,
        ejecutar=fake_run_fail,
        verificar_fn=lambda _r: (True, []),
        agy_bin="agy-falso.exe",
        panel=panel,
    )
    assert res_fail["ok"] is False
    registros = ledger.leer_ledger(panel)
    assert len(registros) == 1
    assert registros[0]["estado"] == "fallido"
    assert registros[0]["rc"] == 2
    assert registros[0]["motor"] == "agy"
