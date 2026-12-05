import subprocess
import sys
from pathlib import Path


def test_qa_verificador_exists():
    assert Path("src/core/qa_verificador.py").exists()

def test_ruff_exec():
    # Verifica que ruff se puede ejecutar
    # Usamos sys.executable para ser agnósticos al entorno
    res = subprocess.run([sys.executable, "-m", "ruff", "--version"], check=False, capture_output=True, text=True)
    assert res.returncode == 0
