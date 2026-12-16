"""Pruebas del logger central y de la rotacion sin ruido (E3, encargo 29).

La rotacion falla en Windows (`WinError 32`) cuando otro proceso del ecosistema tiene el log
abierto. Desde el encargo 29 el handler NO imprime nada por stderr en ese caso y NO reintenta la
rotacion en ese proceso: sigue escribiendo en append sin perder lineas. El aviso opcional solo se
enciende con `ECOSISTEMA_LOG_AVISO_ROTACION`.
"""

import logging
import logging.handlers
import os
from pathlib import Path

from src.core import logging_config
from src.core.logging_config import get_logger

logger = get_logger("test_logger")
logger.info("Verificación de sistema de logs exitosa.")

log_file_path = os.path.join("logs", "ecosistema.log")
if os.path.exists(log_file_path):
    print(f"ÉXITO: Archivo de log creado en: {log_file_path}")
else:
    print("ERROR: No se pudo crear el archivo de log.")


# --- Encargo 29: rotacion sin ruido y sin perder lineas ---------------------------------------


def _handler_de_prueba(ruta: Path, monkeypatch, *, backups="1"):
    """Handler de archivo con el minimo de rotacion (64 KiB) para dispararla con pocas lineas."""
    monkeypatch.setenv("ECOSISTEMA_LOG_MAX_BYTES", str(64 * 1024))
    monkeypatch.setenv("ECOSISTEMA_LOG_BACKUPS", backups)
    handler = logging_config.crear_handler_archivo(ruta)
    handler.setFormatter(logging.Formatter("%(message)s"))
    return handler


def _logger_con(handler, nombre: str):
    """Logger aislado con un solo handler (sin propagar a los handlers globales)."""
    log = logging.getLogger(nombre)
    log.handlers = [handler]
    log.setLevel(logging.INFO)
    log.propagate = False
    return log


def _escribir(log, n=80):
    for i in range(n):
        log.info(f"linea {i:03d} " + "x" * 1000)


def test_rollover_fallido_no_imprime_ni_reintenta_ni_pierde_lineas(tmp_path, monkeypatch, capsys):
    llamadas = []

    def falla(_self):
        llamadas.append(1)
        raise OSError("[WinError 32] El proceso no tiene acceso al archivo")

    monkeypatch.delenv("ECOSISTEMA_LOG_AVISO_ROTACION", raising=False)
    monkeypatch.setattr(logging.handlers.RotatingFileHandler, "doRollover", falla)
    ruta = tmp_path / "ecosistema.log"
    handler = _handler_de_prueba(ruta, monkeypatch)
    log = _logger_con(handler, "test_rotacion_sin_ruido")
    try:
        _escribir(log)
    finally:
        log.removeHandler(handler)
        handler.close()

    assert capsys.readouterr().err == ""  # ni un AVISO por stderr
    assert llamadas == [1]  # el rollover no se reintenta en este proceso
    lineas = ruta.read_text(encoding="utf-8").splitlines()
    assert len(lineas) == 80  # ninguna linea perdida (se siguio escribiendo en append)
    assert lineas[0].startswith("linea 000")
    assert lineas[-1].startswith("linea 079")


def test_rollover_fallido_avisa_una_sola_vez_si_se_activa_la_variable(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("ECOSISTEMA_LOG_AVISO_ROTACION", "1")

    def falla(_self):
        raise OSError("[WinError 32] El proceso no tiene acceso al archivo")

    monkeypatch.setattr(logging.handlers.RotatingFileHandler, "doRollover", falla)
    ruta = tmp_path / "ecosistema.log"
    handler = _handler_de_prueba(ruta, monkeypatch)
    log = _logger_con(handler, "test_rotacion_aviso")
    try:
        _escribir(log)
    finally:
        log.removeHandler(handler)
        handler.close()

    err = capsys.readouterr().err
    assert err.count("AVISO logging: no se pudo rotar") == 1
    assert "no se reintenta la rotacion" in err


def test_rollover_normal_sigue_rotando_y_no_pierde_lineas(tmp_path, monkeypatch):
    monkeypatch.delenv("ECOSISTEMA_LOG_AVISO_ROTACION", raising=False)
    ruta = tmp_path / "ecosistema.log"
    handler = _handler_de_prueba(ruta, monkeypatch)
    log = _logger_con(handler, "test_rotacion_normal")
    try:
        _escribir(log)
    finally:
        log.removeHandler(handler)
        handler.close()

    respaldo = ruta.with_name(ruta.name + ".1")
    assert respaldo.exists(), "el rollover normal debe seguir rotando"
    total = len(ruta.read_text(encoding="utf-8").splitlines()) + len(
        respaldo.read_text(encoding="utf-8").splitlines()
    )
    assert total == 80


def test_aviso_rotacion_habilitado_solo_con_la_variable(monkeypatch):
    monkeypatch.delenv("ECOSISTEMA_LOG_AVISO_ROTACION", raising=False)
    assert logging_config.aviso_rotacion_habilitado() is False
    for valor in ("1", "true", "YES", "on"):
        monkeypatch.setenv("ECOSISTEMA_LOG_AVISO_ROTACION", valor)
        assert logging_config.aviso_rotacion_habilitado() is True
    monkeypatch.setenv("ECOSISTEMA_LOG_AVISO_ROTACION", "0")
    assert logging_config.aviso_rotacion_habilitado() is False


def test_pytest_aisla_el_log_real_y_ruta_log_respeta_env(tmp_path, monkeypatch):
    log_real = (Path(__file__).resolve().parents[2] / "logs" / "ecosistema.log").resolve()
    assert logging_config.ruta_log().resolve() != log_real
    assert logging_config.LOG_FILE.resolve() != log_real

    destino_env = tmp_path / "custom" / "app.log"
    monkeypatch.setenv("ECOSISTEMA_LOG_FILE", str(destino_env))
    assert logging_config.ruta_log() == destino_env

    handler = logging_config.crear_handler_archivo()
    try:
        log = _logger_con(handler, "test_aislamiento_log_env")
        log.info("linea aislada en tmp_path")
    finally:
        log.removeHandler(handler)
        handler.close()

    assert destino_env.exists()
    assert "linea aislada en tmp_path" in destino_env.read_text(encoding="utf-8")
