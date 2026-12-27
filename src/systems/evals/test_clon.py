"""Pruebas del aislamiento del clon y de la lectura del despacho (sin red, sin Cline)."""

import json
import subprocess
from pathlib import Path

import pytest

from src.core import git_bin, llaves_proposito
from src.systems.evals import clon as clon_mod
from src.systems.evals import ejecutar_evals as runner


def _git(*args: str) -> list[str]:
    """Comando `git` con el binario resuelto por RUTA (`src.core.git_bin`).

    En este host `git` no esta en el PATH: `subprocess` con el literal `["git", ...]` lanzaba
    `FileNotFoundError [WinError 2]`. Se usa el MISMO resolutor que el codigo de produccion,
    asi la prueba ejercita la ruta real sin duplicar la logica de busqueda.
    """
    return git_bin.comando_git(*args)


def _es_git(cmd, *args: str) -> bool:
    """True si `cmd` es `git <args...>`, comparando el ejecutable por BASENAME (`git.exe`)."""
    if not cmd or Path(str(cmd[0])).stem.lower() != "git":
        return False
    return list(cmd[1 : 1 + len(args)]) == list(args)


def test_clon_real_sin_remoto_y_borrado(tmp_path):
    origen = tmp_path / "origen"
    origen.mkdir()
    assert clon_mod.sh(_git("init", "-q"), cwd=origen)[0] == 0
    (origen / "archivo.txt").write_text("contenido", encoding="utf-8")
    assert clon_mod.sh(_git("add", "archivo.txt"), cwd=origen)[0] == 0
    commit = _git(
        "-c",
        "user.name=prueba",
        "-c",
        "user.email=noreply@local",
        "commit",
        "-q",
        "-m",
        "inicial",
    )
    assert clon_mod.sh(commit, cwd=origen)[0] == 0

    clon = clon_mod.preparar_clon(tmp_path / "clon", origen=origen)
    assert clon.exists()
    assert clon_mod.sh(_git("remote"), cwd=clon)[1].strip() == ""
    exclude = (clon / ".git" / "info" / "exclude").read_text(encoding="utf-8")
    assert ".venv" in exclude and "logs/" in exclude
    assert clon_mod.git_status(clon) == ""

    clon_mod.borrar_clon(clon)
    assert not clon.exists()


def test_preparar_clon_rechaza_si_queda_origin(tmp_path):
    def fake(cmd, *, cwd=None, timeout=600, env=None):
        if _es_git(cmd, "clone"):
            (Path(cmd[-1]) / ".git" / "info").mkdir(parents=True)
            return 0, ""
        if _es_git(cmd, "remote", "remove"):
            return 0, ""
        if _es_git(cmd, "remote"):
            return 0, "origin\n"
        return 0, ""

    with pytest.raises(clon_mod.ClonError, match="remotos"):
        clon_mod.preparar_clon(tmp_path / "clon", origen=tmp_path, ejecutar=fake)


def test_verificar_sin_remoto_detecta_origin(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    assert clon_mod.sh(_git("init", "-q"), cwd=repo)[0] == 0
    assert (
        clon_mod.sh(_git("remote", "add", "origin", "https://invalido.local/x.git"), cwd=repo)[0]
        == 0
    )
    with pytest.raises(clon_mod.ClonError):
        clon_mod.verificar_sin_remoto(repo)


def test_env_limpio_quita_variables_de_delegacion():
    base = {
        "ECOSISTEMA_DELEGATION_DEPTH": "1",
        "ECOSISTEMA_DELEGATION_LOGS_DIR": "x",
        "ECOSISTEMA_DELEGATION_LEDGER": "y",
        "OTRA": "z",
    }
    entorno = clon_mod.env_limpio(base)
    assert "ECOSISTEMA_DELEGATION_DEPTH" not in entorno
    assert "ECOSISTEMA_DELEGATION_LOGS_DIR" not in entorno
    assert "ECOSISTEMA_DELEGATION_LEDGER" not in entorno
    assert entorno["OTRA"] == "z"
    assert entorno["PYTHONUTF8"] == "1"


def test_env_limpio_marca_el_proposito_de_llave():
    entorno = clon_mod.env_limpio({"OTRA": "z"}, proposito=llaves_proposito.PROPOSITO_PRUEBAS_JUEZ)
    assert entorno[llaves_proposito.ENV_PROPOSITO] == llaves_proposito.PROPOSITO_PRUEBAS_JUEZ
    assert entorno["OTRA"] == "z"


def test_env_limpio_sin_proposito_no_marca_nada():
    entorno = clon_mod.env_limpio({"OTRA": "z"})
    assert llaves_proposito.ENV_PROPOSITO not in entorno


def test_despachar_en_clon_propaga_el_proposito_de_pruebas(tmp_path):
    clon = tmp_path / "clon"
    clon.mkdir()
    capturado = {}

    def ejecutar(cmd, **kwargs):
        capturado["cmd"] = cmd
        capturado["env"] = kwargs.get("env")
        return subprocess.CompletedProcess(args=cmd, returncode=1, stdout="", stderr="")

    runner.despachar_en_clon(clon, "programador", "consulta", 5, ejecutar=ejecutar, espera_s=1)

    assert capturado["env"][llaves_proposito.ENV_PROPOSITO] == llaves_proposito.PROPOSITO_PRUEBAS_JUEZ
    indice = capturado["cmd"].index("--proposito")
    assert capturado["cmd"][indice + 1] == llaves_proposito.PROPOSITO_PRUEBAS_JUEZ

    clon = tmp_path / "clon"
    logs = clon / "logs"
    logs.mkdir(parents=True)
    eventos = [
        {
            "type": "agent_event",
            "event": {"type": "done", "text": "respuesta final", "reason": "completed"},
        },
        {
            "type": "run_result",
            "finishReason": "completed",
            "usage": {"totalCost": 0.0123, "inputTokens": 100, "outputTokens": 10},
        },
    ]
    (logs / "deleg_abc123.out.json").write_text(
        "\n".join(json.dumps(evento) for evento in eventos), encoding="utf-8"
    )
    (logs / "deleg_abc123.cierre.json").write_text(
        json.dumps({"estado": "procedencia_rechazada"}), encoding="utf-8"
    )
    comandos = []

    def ejecutar(cmd, **kwargs):
        comandos.append(cmd)
        return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="", stderr="")

    resultado = runner.despachar_en_clon(
        clon, "programador", "consulta de prueba", 600, ejecutar=ejecutar
    )
    assert resultado["rc"] == 0
    assert resultado["texto"] == "respuesta final"
    assert resultado["costo_usd"] == pytest.approx(0.0123)
    assert resultado["cierre"]["estado"] == "procedencia_rechazada"
    assert comandos[0][1:4] == ["-m", "src.core.delegacion", "--agent"]
    assert comandos[0][4] == "programador"
    assert "--force" in comandos[0]
    assert "--timeout" in comandos[0]


def test_despachar_en_clon_sin_salida_no_inventa_costo(tmp_path):
    clon = tmp_path / "clon"
    clon.mkdir()

    def ejecutar(cmd, **kwargs):
        return subprocess.CompletedProcess(args=cmd, returncode=1, stdout="", stderr="fallo")

    resultado = runner.despachar_en_clon(clon, "programador", "consulta", 60, ejecutar=ejecutar)
    assert resultado["rc"] == 1
    assert resultado["texto"] == ""
    assert resultado["costo_usd"] == 0.0
    assert resultado["cierre"] is None
