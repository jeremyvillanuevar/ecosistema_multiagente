"""Pruebas de `src/core/despliegue_ambiente.py` (bootstrap del ambiente nuevo).

Regla dura: ninguna prueba toca el HOME real ni la configuracion MCP de la maquina; todo se
resuelve con `tmp_path` + `monkeypatch` y `--ruta-config`.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from src.core import despliegue_ambiente, mcp_despacho

NOMBRE = "ecosistema-despacho"


@pytest.fixture
def python_falso(tmp_path, monkeypatch):
    """Interprete del .venv simulado + paso de importacion en verde (rapido y determinista)."""
    falso = tmp_path / "python.exe"
    falso.write_text("", encoding="utf-8")
    monkeypatch.setattr(despliegue_ambiente, "ruta_python_venv", lambda: falso)
    monkeypatch.setattr(
        despliegue_ambiente,
        "_verificar_import",
        lambda: despliegue_ambiente._paso("import_modulo", True, "stub de prueba"),
    )
    return falso


def _config_coherente(tmp_path: Path, capsys) -> Path:
    config = tmp_path / "cline_mcp_settings.json"
    assert mcp_despacho.instalar_en_cline(config) == 0
    capsys.readouterr()
    return config


def test_check_verde_con_config_coherente(tmp_path, capsys, python_falso):
    config = _config_coherente(tmp_path, capsys)
    rc = despliegue_ambiente._main(["--check", "--ruta-config", str(config)])
    salida = capsys.readouterr().out
    assert rc == 0, salida
    assert "Resultado: verde" in salida
    assert "mcp_auto_approve" in salida
    assert config.read_text(encoding="utf-8")  # --check no deja el archivo vacio


def test_check_mcp_ausente_devuelve_hallazgo_nombrado(tmp_path, capsys, python_falso):
    config = tmp_path / "cline_mcp_settings.json"
    config.write_text(json.dumps({"mcpServers": {"otro-mcp": {"command": "node"}}}), encoding="utf-8")
    rc = despliegue_ambiente._main(["--check", "--ruta-config", str(config)])
    salida = capsys.readouterr().out
    assert rc != 0
    assert "mcp_entrada" in salida
    assert NOMBRE in salida
    # solo lectura: el archivo queda intacto
    assert json.loads(config.read_text(encoding="utf-8")) == {"mcpServers": {"otro-mcp": {"command": "node"}}}


def test_check_sin_archivo_de_config(tmp_path, capsys, python_falso):
    rc = despliegue_ambiente._main(["--check", "--ruta-config", str(tmp_path / "no_existe.json")])
    salida = capsys.readouterr().out
    assert rc != 0
    assert "mcp_config" in salida
    assert "ejecuta --aplicar" in salida


def test_check_detecta_campos_incoherentes(tmp_path, capsys, python_falso):
    config = tmp_path / "cline_mcp_settings.json"
    config.write_text(
        json.dumps(
            {
                "mcpServers": {
                    NOMBRE: {
                        "command": "viejo",
                        "args": ["-m", "otro.modulo"],
                        "cwd": str(tmp_path),
                        "timeout": 30,
                        "disabled": True,
                        "autoApprove": ["estado_bolsas"],
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    rc = despliegue_ambiente._main(["--check", "--ruta-config", str(config)])
    salida = capsys.readouterr().out
    assert rc != 0
    for paso in ("mcp_command", "mcp_args", "mcp_cwd", "mcp_timeout", "mcp_disabled", "mcp_auto_approve"):
        assert paso in salida, paso



def test_aplicar_crea_y_actualiza_entrada_idempotente(tmp_path, capsys, python_falso):
    config = tmp_path / "cline_mcp_settings.json"
    config.write_text(
        json.dumps(
            {
                "otraClave": 1,
                "mcpServers": {
                    "otro-mcp": {"command": "node", "args": ["srv.js"]},
                    NOMBRE: {"command": "viejo", "autoApprove": ["estado_bolsas"]},
                },
            }
        ),
        encoding="utf-8",
    )
    rc = despliegue_ambiente._main(["--aplicar", "--ruta-config", str(config)])
    salida = capsys.readouterr().out
    assert rc == 0, salida
    assert "instalar_mcp" in salida

    datos = json.loads(config.read_text(encoding="utf-8"))
    assert datos["otraClave"] == 1
    assert datos["mcpServers"]["otro-mcp"] == {"command": "node", "args": ["srv.js"]}
    entrada = datos["mcpServers"][NOMBRE]
    assert entrada["args"] == ["-m", "src.core.mcp_despacho"]
    assert entrada["timeout"] == 1800
    assert entrada["disabled"] is False
    assert "despachar_y_esperar" in entrada["autoApprove"]

    # idempotente: segunda pasada deja el mismo contenido y sigue en verde
    rc2 = despliegue_ambiente._main(["--aplicar", "--ruta-config", str(config)])
    salida2 = capsys.readouterr().out
    assert rc2 == 0, salida2
    assert json.loads(config.read_text(encoding="utf-8")) == datos


def test_aplicar_crea_config_desde_cero(tmp_path, capsys, python_falso):
    config = tmp_path / "sub" / "cline_mcp_settings.json"
    rc = despliegue_ambiente._main(["--aplicar", "--ruta-config", str(config)])
    salida = capsys.readouterr().out
    assert rc == 0, salida
    datos = json.loads(config.read_text(encoding="utf-8"))
    assert NOMBRE in datos["mcpServers"]


def test_json_parseable_en_verde_y_en_fallo(tmp_path, capsys, python_falso):
    config = _config_coherente(tmp_path, capsys)
    rc = despliegue_ambiente._main(["--json", "--check", "--ruta-config", str(config)])
    datos = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert datos["ok"] is True
    assert isinstance(datos["pasos"], list) and datos["pasos"]
    assert all({"paso", "ok", "detalle"} <= set(paso) for paso in datos["pasos"])

    vacia = tmp_path / "vacia.json"
    vacia.write_text(json.dumps({"mcpServers": {}}), encoding="utf-8")
    rc_fallo = despliegue_ambiente._main(["--json", "--check", "--ruta-config", str(vacia)])
    datos_fallo = json.loads(capsys.readouterr().out)
    assert rc_fallo != 0
    assert datos_fallo["ok"] is False
    assert any(paso["paso"] == "mcp_entrada" and not paso["ok"] for paso in datos_fallo["pasos"])


def test_json_parseable_tras_aplicar(tmp_path, capsys, python_falso):
    config = tmp_path / "cline_mcp_settings.json"
    rc = despliegue_ambiente._main(["--json", "--aplicar", "--ruta-config", str(config)])
    datos = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert datos["ok"] is True
    nombres = [paso["paso"] for paso in datos["pasos"]]
    assert "instalar_mcp" in nombres
    assert any(nombre.startswith("check_") for nombre in nombres)


def test_sin_interprete_venv_es_fail_closed(tmp_path, monkeypatch, capsys):
    ausente = tmp_path / "no_existe.exe"
    monkeypatch.setattr(despliegue_ambiente, "ruta_python_venv", lambda: ausente)
    monkeypatch.setattr(
        despliegue_ambiente,
        "_verificar_import",
        lambda: despliegue_ambiente._paso("import_modulo", False, "sin interprete"),
    )
    config = tmp_path / "cline_mcp_settings.json"
    rc = despliegue_ambiente._main(["--aplicar", "--ruta-config", str(config)])
    salida = capsys.readouterr().out
    assert rc != 0
    assert "python_venv" in salida
    assert "instalar_mcp" in salida
    assert not config.exists()


def test_verificar_import_real_con_interprete(monkeypatch):
    monkeypatch.setattr(despliegue_ambiente, "ruta_python_venv", lambda: Path(sys.executable))
    paso = despliegue_ambiente._verificar_import()
    assert paso["paso"] == "import_modulo"
    assert paso["ok"] is True, paso["detalle"]


def test_verificar_import_reporta_fallo(monkeypatch):
    class _Proc:
        returncode = 1
        stdout = ""
        stderr = "ModuleNotFoundError: no module named 'src'\n"

    monkeypatch.setattr(despliegue_ambiente, "ruta_python_venv", lambda: Path(sys.executable))
    monkeypatch.setattr(despliegue_ambiente.subprocess, "run", lambda *a, **kw: _Proc())
    paso = despliegue_ambiente._verificar_import()
    assert paso["ok"] is False
    assert "ModuleNotFoundError" in paso["detalle"]

