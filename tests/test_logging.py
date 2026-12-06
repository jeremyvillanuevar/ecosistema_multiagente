import os

from src.core.logging_config import get_logger

logger = get_logger("test_logger")
logger.info("Verificación de sistema de logs exitosa.")

log_file_path = os.path.join("logs", "ecosistema.log")
if os.path.exists(log_file_path):
    print(f"ÉXITO: Archivo de log creado en: {log_file_path}")
else:
    print("ERROR: No se pudo crear el archivo de log.")
