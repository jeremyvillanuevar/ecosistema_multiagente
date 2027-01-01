import subprocess
import sys
from pathlib import Path

import pytest


def test_qa_verificador_exists():
    assert Path("src/core/qa_verificador.py").exists()

def test_ruff_exec():
    # Verifica que ruff se puede ejecutar
    # Usamos sys.executable para ser agnósticos al entorno
    res = subprocess.run([sys.executable, "-m", "ruff", "--version"], check=False, capture_output=True, text=True)
    assert res.returncode == 0


# --- H8: el exit code de la suite debe reflejar el resultado real ---


class _Resultado:
    def __init__(self, returncode):
        self.returncode = returncode
        self.stdout = ""
        self.stderr = ""


def test_h8_suite_devuelve_0_si_todo_pasa(monkeypatch):
    from src.core import qa_verificador

    monkeypatch.setattr(qa_verificador.subprocess, "run", lambda *a, **k: _Resultado(0))
    assert qa_verificador.run_qa_suite() == 0


@pytest.mark.parametrize("codigos", [(1, 0), (0, 1), (2, 5)])
def test_h8_suite_devuelve_1_si_algun_comando_falla(monkeypatch, codigos):
    from src.core import qa_verificador

    pendientes = list(codigos)
    monkeypatch.setattr(qa_verificador.subprocess, "run", lambda *a, **k: _Resultado(pendientes.pop(0)))
    assert qa_verificador.run_qa_suite() == 1


def test_h8_suite_devuelve_1_si_el_comando_no_se_puede_ejecutar(monkeypatch):
    from src.core import qa_verificador

    def explota(*a, **k):
        raise OSError("no existe")

    monkeypatch.setattr(qa_verificador.subprocess, "run", explota)
    assert qa_verificador.run_qa_suite() == 1


def test_h8_main_propaga_el_exit_code(monkeypatch):
    from src.core import qa_verificador

    monkeypatch.setattr(qa_verificador, "run_qa_suite", lambda: 1)
    assert qa_verificador.main(["--qa-suite"]) == 1
    monkeypatch.setattr(qa_verificador, "run_qa_suite", lambda: 0)
    assert qa_verificador.main(["--qa-suite"]) == 0
    assert qa_verificador.main([]) == 0


def test_bionic_retirado_de_qa_verificador():
    from src.core import qa_verificador

    assert not hasattr(qa_verificador, "bionic_health")
    assert not hasattr(qa_verificador, "bionic_logs")
    with pytest.raises(SystemExit):
        qa_verificador.main(["--bionic-health"])
    with pytest.raises(SystemExit):
        qa_verificador.main(["--bionic-logs"])


# --- E4 (H-16): la suite de QA no lleva rutas fijas de tests ---


def test_e4_qa_suite_no_usa_rutas_fijas_de_tests(monkeypatch):
    from src.core import qa_verificador

    lanzados = []

    def captura(cmd, *a, **k):
        lanzados.append(list(cmd))
        return _Resultado(0)

    monkeypatch.setattr(qa_verificador.subprocess, "run", captura)
    assert qa_verificador.run_qa_suite() == 0
    assert lanzados == [
        [sys.executable, "-m", "ruff", "check", "."],
        [sys.executable, "-m", "pytest"],
    ]
