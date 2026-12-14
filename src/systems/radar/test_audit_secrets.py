"""S2.15 (H-2): la auditoría de secretos debe poder fallar (código 1) sin imprimir el valor.

Las claves falsas se arman en tiempo de ejecución (por partes) para que este propio archivo
no dispare la auditoría de secretos del repositorio.
"""

import logging
import os
import subprocess
import sys
from pathlib import Path

from src.systems.radar import audit_secrets

RAIZ = Path(__file__).resolve().parents[3]


def _clave_falsa() -> str:
    return "A1b2" * 6


def _linea_falsa() -> str:
    return "api_" + "key = '" + _clave_falsa() + "'"


def _ejecutar(raiz: Path) -> subprocess.CompletedProcess:
    entorno = {**os.environ, "PYTHONPATH": str(RAIZ)}
    return subprocess.run(
        [sys.executable, "-m", "src.systems.radar.audit_secrets"],
        cwd=raiz,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=entorno,
        check=False,
    )


def test_buscar_secretos_halla_el_patron_falso_y_audit_devuelve_true(tmp_path, monkeypatch, caplog):
    archivo = tmp_path / "config.txt"
    archivo.write_text(_linea_falsa() + "\n", encoding="utf-8")

    assert audit_secrets.buscar_secretos(tmp_path, [archivo]) == [("config.txt", 1)]

    monkeypatch.chdir(tmp_path)
    with caplog.at_level(logging.WARNING):
        assert audit_secrets.audit() is True
    assert "POSIBLE SECRETO ENCONTRADO: config.txt:1" in caplog.text
    assert _clave_falsa() not in caplog.text  # nunca se imprime el valor


def test_proceso_con_patron_falso_sale_con_codigo_1_sin_imprimir_el_valor(tmp_path):
    (tmp_path / "config.txt").write_text(_linea_falsa() + "\n", encoding="utf-8")

    proc = _ejecutar(tmp_path)
    salida = proc.stdout + proc.stderr

    assert proc.returncode == 1, salida
    assert "POSIBLE SECRETO" in salida
    assert _clave_falsa() not in salida


def test_proceso_en_carpeta_limpia_sale_con_codigo_0(tmp_path):
    proc = _ejecutar(tmp_path)
    assert proc.returncode == 0, proc.stdout + proc.stderr
