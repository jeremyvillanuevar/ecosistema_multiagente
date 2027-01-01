"""Pruebas de `scripts/push_rama_pc.ps1` y `scripts/sincronizar_pc.ps1` (sin red)."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import time
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[2]
PUSH_PC = RAIZ / "scripts" / "push_rama_pc.ps1"
SYNC_PC = RAIZ / "scripts" / "sincronizar_pc.ps1"
TIEMPO_LIMA_PS1 = RAIZ / "scripts" / "tiempo_lima.ps1"


def _shell():
    for exe in ("pwsh", "powershell"):
        ruta = shutil.which(exe)
        if ruta:
            return ruta
    return None


def _repo_temporal(tmp_path: Path, rama: str):
    git = shutil.which("git")
    shell = _shell()
    if git is None or shell is None:
        return None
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
    subprocess.run([git, "checkout", "-q", "-B", rama], cwd=repo, check=True, capture_output=True)
    shutil.copyfile(PUSH_PC, repo / "scripts" / "push_rama_pc.ps1")
    shutil.copyfile(SYNC_PC, repo / "scripts" / "sincronizar_pc.ps1")
    shutil.copyfile(TIEMPO_LIMA_PS1, repo / "scripts" / "tiempo_lima.ps1")
    return repo, git, shell


def _ejecutar(shell: str, script: Path, repo: Path, *banderas: str):
    return subprocess.run(
        [shell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script), *banderas],
        cwd=repo,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
        timeout=90,
    )


def test_push_rama_pc_sin_banderas_peligrosas_y_con_compuertas():
    texto = PUSH_PC.read_text(encoding="utf-8")
    assert "git push -u origin $rama" in texto
    for prohibido in ("--force", "-f ", "force-with-lease", "--delete", "--tags"):
        assert prohibido not in texto, f"no debe contener {prohibido!r}"
    for marca in ("semana2", "PER1", "version-unificada", "main"):
        assert marca in texto
    assert "logs\\push_rama_pc.estado.json" in texto
    assert "$args.Count -gt 0" in texto
    orden = [
        "& git branch --show-current",
        "& $py -m src.systems.radar.audit_secrets",
        "& $py -m src.core.gen_indice_docs --check",
        "& $py -m src.core.gen_indice_bitacora --check",
        "& $py -m src.core.memoria_check --check",
        "& $py -m pytest -q",
        "& $py -m ruff check .",
        "& git status --porcelain --untracked-files=no",
        "& git push -u origin $rama",
    ]
    posiciones = [texto.index(c) for c in orden]
    assert posiciones == sorted(posiciones), posiciones


@pytest.mark.parametrize("rama", ["main", "semana2", "PER1", "version-unificada", "feat/tarea"])
def test_push_rama_pc_rechaza_main_historicas_y_tareas(tmp_path, rama):
    entorno = _repo_temporal(tmp_path, rama)
    if entorno is None:
        pytest.skip("no hay git ni PowerShell disponibles en esta maquina")
    repo, _git, shell = entorno

    proc = _ejecutar(shell, repo / "scripts" / "push_rama_pc.ps1", repo, "-SoloVerificar")
    assert proc.returncode != 0, proc.stdout
    assert "ABORTADO" in proc.stdout


def test_push_rama_pc_en_rama_pc_pasa_validacion_de_rama_y_exige_venv(tmp_path):
    entorno = _repo_temporal(tmp_path, "YOSI")
    if entorno is None:
        pytest.skip("no hay git ni PowerShell disponibles en esta maquina")
    repo, _git, shell = entorno

    proc = _ejecutar(shell, repo / "scripts" / "push_rama_pc.ps1", repo, "-SoloVerificar")
    assert proc.returncode != 0
    assert "ABORTADO" in proc.stdout
    assert "interprete" in proc.stdout


def test_push_rama_pc_desacoplado_escribe_estado(tmp_path):
    entorno = _repo_temporal(tmp_path, "PER1")
    if entorno is None:
        pytest.skip("no hay git ni PowerShell disponibles en esta maquina")
    repo, _git, shell = entorno

    proc = _ejecutar(shell, repo / "scripts" / "push_rama_pc.ps1", repo, "-Desacoplado")
    assert proc.returncode == 0, proc.stdout
    estado = repo / "logs" / "push_rama_pc.estado.json"
    assert str(estado) in proc.stdout
    datos = None
    limite = time.time() + 60
    while time.time() < limite:
        if estado.exists():
            try:
                datos = json.loads(estado.read_text(encoding="utf-8-sig"))
            except json.JSONDecodeError:
                datos = None
            if datos and datos.get("fase") in ("abortado", "fin"):
                break
        time.sleep(0.25)
    assert datos is not None
    assert datos["fase"] == "abortado"
    assert datos["rc"] == 1
    assert "historica" in datos["mensaje"]
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}-05:00", datos["ts"]), datos["ts"]


def test_sincronizar_pc_texto_cumple_reglas():
    texto = SYNC_PC.read_text(encoding="utf-8")
    assert "[switch]$Inicio" in texto
    assert "[switch]$Cierre" in texto
    assert "EcosistemaBuzonOrdenes" in texto
    assert "git fetch origin" in texto
    assert "git merge --no-edit origin/main" in texto
    assert "push_rama_pc.ps1" in texto
    assert "gh pr list --head $rama --base main" in texto
    assert "gh pr create --base main --head $rama" in texto
    assert "gh pr merge" not in texto.replace("gh pr merge --merge", "")
    for prohibido in ("--force", "reset --hard"):
        assert prohibido not in texto
    for check in (
        "src.systems.radar.audit_secrets",
        "src.core.gen_indice_docs",
        "src.core.memoria_check",
        "src.core.candado_ssot",
        "src.core.skillopt_gobierno",
        "src.core.politica_ramas",
    ):
        assert check in texto


def test_sincronizar_pc_gestiona_bot_telegram():
    texto = SYNC_PC.read_text(encoding="utf-8")
    assert "$NombreTareaBot = 'EcosistemaBuzonOrdenes'" in texto
    assert "Enable-ScheduledTask -TaskName $NombreTareaBot" in texto
    assert "Start-ScheduledTask -TaskName $NombreTareaBot" in texto
    assert "Stop-ScheduledTask -TaskName $NombreTareaBot" in texto
    assert "Disable-ScheduledTask -TaskName $NombreTareaBot" in texto
    assert "src.core.buzon_ordenes detener" in texto
    assert "$null -eq $tarea" in texto
    # -Inicio habilita e inicia; -Cierre detiene y deshabilita tras el push y PR.
    bloque_inicio = texto.split("if ($Inicio)", 1)[1].split("if ($Cierre)", 1)[0]
    bloque_cierre = texto.split("if ($Cierre)", 1)[1]
    assert "Habilitar-E-Iniciar-Bot" in bloque_inicio
    assert "Detener-Y-Deshabilitar-Bot $py" in bloque_cierre
    assert bloque_cierre.index("push_rama_pc.ps1") < bloque_cierre.index("Detener-Y-Deshabilitar-Bot $py")


@pytest.mark.parametrize("rama", ["main", "semana2", "PER1", "version-unificada"])
def test_sincronizar_pc_rechaza_main_e_historicas(tmp_path, rama):
    entorno = _repo_temporal(tmp_path, rama)
    if entorno is None:
        pytest.skip("no hay git ni PowerShell disponibles en esta maquina")
    repo, _git, shell = entorno

    proc = _ejecutar(shell, repo / "scripts" / "sincronizar_pc.ps1", repo, "-Inicio")
    assert proc.returncode != 0
    assert "ABORTADO" in proc.stdout


def test_sincronizar_pc_inicio_aborta_con_arbol_sucio(tmp_path):
    entorno = _repo_temporal(tmp_path, "YOSI")
    if entorno is None:
        pytest.skip("no hay git ni PowerShell disponibles en esta maquina")
    repo, _git, shell = entorno
    (repo / "leeme.txt").write_text("cambio sin commit", encoding="utf-8")

    proc = _ejecutar(shell, repo / "scripts" / "sincronizar_pc.ps1", repo, "-Inicio")
    assert proc.returncode != 0
    assert "cambios rastreados sin commit" in proc.stdout


def test_tiempo_lima_ps1_devuelve_offset_lima_y_fallback():
    shell = _shell()
    if shell is None:
        pytest.skip("no hay PowerShell disponible en esta maquina")
    assert TIEMPO_LIMA_PS1.is_file(), "falta scripts/tiempo_lima.ps1"
    ruta_ps1 = str(TIEMPO_LIMA_PS1).replace("'", "''")
    comando = (
        f". '{ruta_ps1}'; "
        "$isoAhora = Get-AhoraLimaIso; "
        "$utc = [DateTime]::new(2027, 1, 1, 3, 0, 0, [DateTimeKind]::Utc); "
        "$limaDt = Get-AhoraLima -Instante $utc; "
        "$limaIso = Get-AhoraLimaIso -Instante $utc; "
        "$tzFallback = Get-ZonaLima -IdsZona @('ZonaInexistente/UTC5Test'); "
        "$fallbackIso = Get-AhoraLimaIso -Instante $utc -Zona $tzFallback; "
        "@{ "
        "iso_ahora = $isoAhora; "
        "dt_tipo = $limaDt.GetType().FullName; "
        "dt_fmt = $limaDt.ToString('yyyy-MM-dd HH:mm:ss', [Globalization.CultureInfo]::InvariantCulture); "
        "lima_iso = $limaIso; "
        "fallback_iso = $fallbackIso "
        "} | ConvertTo-Json -Compress"
    )
    proc = subprocess.run(
        [shell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", comando],
        cwd=RAIZ,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
        timeout=30,
    )
    assert proc.returncode == 0, proc.stderr or proc.stdout
    datos = json.loads(proc.stdout.strip())
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}-05:00", datos["iso_ahora"]), datos
    assert datos["dt_tipo"] == "System.DateTime"
    assert datos["dt_fmt"] == "2026-12-31 22:00:00"
    assert datos["lima_iso"] == "2026-12-31T22:00:00-05:00"
    assert datos["fallback_iso"] == "2026-12-31T22:00:00-05:00"
