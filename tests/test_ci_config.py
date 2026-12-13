"""Candado de skew CI/venv (H7) y de cobertura de tests (N7)."""
import configparser
import re
from pathlib import Path

import yaml

RAIZ = Path(__file__).resolve().parents[1]


def _pasos_ci():
    ci = yaml.safe_load((RAIZ / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8"))
    return ci["jobs"]["test"]


def test_ci_usa_la_misma_version_de_python_que_ruff():
    objetivo = re.search(r'target-version\s*=\s*"py(\d)(\d+)"', (RAIZ / "ruff.toml").read_text(encoding="utf-8"))
    esperado = f"{objetivo.group(1)}.{objetivo.group(2)}"  # py314 -> 3.14
    versiones = [
        str(p["with"]["python-version"])
        for p in _pasos_ci()["steps"]
        if str(p.get("uses", "")).startswith("actions/setup-python")
    ]
    assert versiones == [esperado]


def test_ci_corre_en_windows_con_acciones_v4_v5():
    job = _pasos_ci()
    assert job["runs-on"] == "windows-latest"
    usos = [p["uses"] for p in job["steps"] if "uses" in p]
    assert "actions/checkout@v4" in usos
    assert "actions/setup-python@v5" in usos


def test_pytest_ini_incluye_tests_y_src():
    cfg = configparser.ConfigParser()
    cfg.read(RAIZ / "pytest.ini", encoding="utf-8")
    assert set(cfg["pytest"]["testpaths"].split()) == {"src", "tests"}


def test_pytest_ini_pone_la_raiz_en_pythonpath():
    # `pytest` a secas (como en CI) no agrega el CWD a sys.path: sin "." fallan los imports `src.core...`.
    cfg = configparser.ConfigParser()
    cfg.read(RAIZ / "pytest.ini", encoding="utf-8")
    assert "." in cfg["pytest"]["pythonpath"].split()
