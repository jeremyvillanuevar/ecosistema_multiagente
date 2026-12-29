"""Candado de skew CI/venv (H7) y de cobertura de tests (N7)."""
import configparser
import re
from pathlib import Path

import yaml

RAIZ = Path(__file__).resolve().parents[2]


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
    assert set(cfg["pytest"]["testpaths"].split()) == {"src"}


def test_pytest_ini_pone_la_raiz_en_pythonpath():
    # `pytest` a secas (como en CI) no agrega el CWD a sys.path: sin "." fallan los imports `src.core...`.
    cfg = configparser.ConfigParser()
    cfg.read(RAIZ / "pytest.ini", encoding="utf-8")
    assert "." in cfg["pytest"]["pythonpath"].split()


# --- S2.15 (H-1/A1): el CI debe correr en la rama de trabajo y con los gates del SSOT ---


def test_ci_dispara_en_main_y_ramas_pc_y_el_pr_en_main():
    ci = yaml.safe_load((RAIZ / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8"))
    # PyYAML lee la clave `on` como el booleano True.
    on = ci.get("on", ci.get(True))
    assert on is not None
    assert set(on["push"]["branches"]) == {"main", "YOSI", "PER0"}
    assert on["pull_request"]["branches"] == ["main"]


def test_ci_corre_ruff_pytest_y_los_gates_del_ssot():
    pasos = _pasos_ci()["steps"]
    comandos = " ".join(str(p.get("run", "")) for p in pasos)
    assert "ruff check ." in comandos
    assert "pytest" in comandos
    assert "src.core.candado_ssot --check" in comandos
    assert "src.core.gen_registro_roles --check" in comandos


# --- S2.16: el CI verifica el indice de documentos ---


def test_ci_corre_el_check_del_indice_de_documentos():
    comandos = " ".join(str(p.get("run", "")) for p in _pasos_ci()["steps"])
    assert "src.core.gen_indice_docs --check" in comandos


# --- MODO-NEXO-F1d: el CI verifica la memoria persistente ---


def test_ci_corre_el_check_de_memoria_persistente():
    comandos = " ".join(str(p.get("run", "")) for p in _pasos_ci()["steps"])
    assert "src.core.memoria_check --check" in comandos

