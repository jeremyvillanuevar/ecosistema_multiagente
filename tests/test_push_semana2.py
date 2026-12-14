"""S2.8: pruebas de la guarda de push `scripts/push_semana2.ps1`.

Sin red: la guarda solo se ejecuta en repos temporales donde aborta antes de subir nada.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
SCRIPT = RAIZ / "scripts" / "push_semana2.ps1"


def _texto() -> str:
    return SCRIPT.read_text(encoding="utf-8")


def test_el_script_existe():
    assert SCRIPT.is_file(), "falta scripts/push_semana2.ps1"


def test_sube_solo_origin_semana2_sin_banderas_peligrosas():
    texto = _texto()
    assert "git push origin semana2" in texto
    for prohibido in ("--force", "-f ", "force-with-lease", " main", "--delete", "--tags"):
        assert prohibido not in texto, f"el script no debe contener {prohibido!r}"


def test_verifica_la_rama_y_llama_a_la_auditoria_de_secretos():
    texto = _texto()
    assert "git branch --show-current" in texto
    assert "'semana2'" in texto
    assert "src.systems.radar.audit_secrets" in texto
    assert "POSIBLE SECRETO" in texto
    assert "git status --porcelain --untracked-files=no" in texto


def test_no_acepta_rama_por_parametro_y_permite_solo_verificar():
    texto = _texto()
    assert "SoloVerificar" in texto
    assert "$args.Count -gt 0" in texto
    # La rama destino esta fijada en el script, no la elige quien lo llama.
    assert "$RamaEsperada = 'semana2'" in texto


def _shell():
    for exe in ("pwsh", "powershell"):
        ruta = shutil.which(exe)
        if ruta:
            return ruta
    return None


def _repo_temporal(tmp_path: Path):
    """Repo git temporal con un commit; devuelve (raiz, git) o None si no se puede."""
    git = shutil.which("git")
    shell = _shell()
    if git is None or shell is None:
        return None
    repo = tmp_path / "repo"
    (repo / "scripts").mkdir(parents=True)
    (repo / "leeme.txt").write_text("x", encoding="utf-8")
    try:
        subprocess.run([git, "init", "-q"], cwd=repo, check=True, capture_output=True)
        subprocess.run([git, "add", "leeme.txt"], cwd=repo, check=True, capture_output=True)
        subprocess.run(
            [git, "-c", "user.name=prueba", "-c", "user.email=prueba@local", "commit", "-q", "-m", "inicio"],
            cwd=repo,
            check=True,
            capture_output=True,
        )
    except (OSError, subprocess.CalledProcessError):
        return None
    return repo, git, shell


def _ejecutar(shell: str, repo: Path):
    return subprocess.run(
        [shell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(repo / "scripts" / "push_semana2.ps1"), "-SoloVerificar"],
        cwd=repo,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


def test_solo_verificar_aborta_si_la_rama_no_es_semana2(tmp_path):
    entorno = _repo_temporal(tmp_path)
    if entorno is None:
        pytest.skip("no hay git ni PowerShell disponibles en esta maquina")
    repo, git, shell = entorno
    rama = subprocess.run(
        [git, "branch", "--show-current"], cwd=repo, capture_output=True, text=True, check=True
    ).stdout.strip()
    if rama == "semana2":
        pytest.skip("la rama por defecto de git ya es semana2 en esta maquina")
    shutil.copyfile(SCRIPT, repo / "scripts" / "push_semana2.ps1")

    proc = _ejecutar(shell, repo)
    assert proc.returncode != 0, proc.stdout
    assert "ABORTADO" in proc.stdout
    assert "semana2" in proc.stdout


def test_solo_verificar_en_semana2_aborta_si_falta_el_interprete(tmp_path):
    entorno = _repo_temporal(tmp_path)
    if entorno is None:
        pytest.skip("no hay git ni PowerShell disponibles en esta maquina")
    repo, git, shell = entorno
    try:
        subprocess.run([git, "checkout", "-q", "-b", "semana2"], cwd=repo, check=True, capture_output=True)
    except subprocess.CalledProcessError:
        pytest.skip("no se pudo crear la rama semana2 en el repo temporal")
    shutil.copyfile(SCRIPT, repo / "scripts" / "push_semana2.ps1")

    proc = _ejecutar(shell, repo)
    assert proc.returncode != 0, proc.stdout
    assert "ABORTADO" in proc.stdout
    assert "interprete" in proc.stdout


# --- S2.15 (H-1): el push corre pytest y ruff antes de subir ---


def test_corre_pytest_y_ruff_antes_de_subir():
    texto = _texto()
    assert "-m pytest -q" in texto
    assert "-m ruff check ." in texto


def test_el_orden_es_auditoria_pytest_ruff_estado_y_push():
    texto = _texto()
    orden = [
        "& $py -m src.systems.radar.audit_secrets",
        "& $py -m pytest -q",
        "& $py -m ruff check .",
        "& git status --porcelain --untracked-files=no",
        "& git push origin semana2",
    ]
    posiciones = [texto.index(c) for c in orden]
    assert posiciones == sorted(posiciones), posiciones


# --- S2.16: el push verifica el indice de documentos antes de pytest ---


def test_el_indice_se_verifica_antes_de_pytest_y_del_push():
    texto = _texto()
    orden = [
        "& $py -m src.systems.radar.audit_secrets",
        "& $py -m src.core.gen_indice_docs --check",
        "& $py -m pytest -q",
        "& $py -m ruff check .",
        "& git status --porcelain --untracked-files=no",
        "& git push origin semana2",
    ]
    posiciones = [texto.index(c) for c in orden]
    assert posiciones == sorted(posiciones), posiciones
