"""Pruebas del envoltorio heredado `scripts/push_semana2.ps1` (delega en `push_rama_pc.ps1`)."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[2]
SCRIPT = RAIZ / "scripts" / "push_semana2.ps1"
DESTINO = RAIZ / "scripts" / "push_rama_pc.ps1"
TIEMPO_LIMA_PS1 = RAIZ / "scripts" / "tiempo_lima.ps1"


def _texto() -> str:
    return SCRIPT.read_text(encoding="utf-8")


def _shell():
    for exe in ("pwsh", "powershell"):
        ruta = shutil.which(exe)
        if ruta:
            return ruta
    return None


def test_el_script_existe_y_delega_en_push_rama_pc():
    assert SCRIPT.is_file(), "falta scripts/push_semana2.ps1"
    texto = _texto()
    assert "push_rama_pc.ps1" in texto
    assert "git push origin semana2" not in texto
    assert "$LASTEXITCODE" in texto
    for param in ("SoloVerificar", "Desacoplado", "Estado", "Trabajador"):
        assert f"[switch]${param}" in texto
    for prohibido in ("--force", "-f ", "force-with-lease", "--delete", "--tags"):
        assert prohibido not in texto, f"el script no debe contener {prohibido!r}"


def test_push_semana2_reenvia_abortado_desde_push_rama_pc(tmp_path):
    git = shutil.which("git")
    shell = _shell()
    if git is None or shell is None:
        pytest.skip("no hay git ni PowerShell disponibles en esta maquina")
    repo = tmp_path / "repo"
    (repo / "scripts").mkdir(parents=True)
    (repo / "leeme.txt").write_text("x", encoding="utf-8")
    subprocess.run([git, "init", "-q"], cwd=repo, check=True, capture_output=True)
    subprocess.run([git, "add", "leeme.txt"], cwd=repo, check=True, capture_output=True)
    subprocess.run(
        [git, "-c", "user.name=prueba", "-c", "user.email=prueba@local", "commit", "-q", "-m", "inicio"],
        cwd=repo,
        check=True,
        capture_output=True,
    )
    subprocess.run([git, "checkout", "-q", "-b", "semana2"], cwd=repo, check=True, capture_output=True)
    shutil.copyfile(SCRIPT, repo / "scripts" / "push_semana2.ps1")
    shutil.copyfile(DESTINO, repo / "scripts" / "push_rama_pc.ps1")
    shutil.copyfile(TIEMPO_LIMA_PS1, repo / "scripts" / "tiempo_lima.ps1")

    proc = subprocess.run(
        [
            shell,
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(repo / "scripts" / "push_semana2.ps1"),
            "-SoloVerificar",
        ],
        cwd=repo,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    assert proc.returncode != 0
    assert "delegando" in proc.stdout
    assert "ABORTADO" in proc.stdout
    assert "historica" in proc.stdout
