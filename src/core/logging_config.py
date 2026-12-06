import logging
import sys
from pathlib import Path

from src.core.consola import habilitar_utf8

# E/S en UTF-8 desde el arranque: evita UnicodeEncodeError cp1252 tanto en la consola
# (StreamHandler) como en el archivo. hardening centralizado (Windows).
habilitar_utf8()

# Configurar ruta de logs
LOG_DIR = Path(__file__).resolve().parents[2] / "logs"
LOG_DIR.mkdir(parents=True, exist_ok=True)
LOG_FILE = LOG_DIR / "ecosistema.log"

def get_logger(name: str):
    logger = logging.getLogger(name)
    if not logger.handlers:
        # Cambiado a DEBUG para mayor visibilidad
        logger.setLevel(logging.DEBUG)
        
        # Formato detallado para diagnostico
        formatter = logging.Formatter('%(asctime)s - %(name)s - %(levelname)s - %(message)s')
        
        # Handler para archivo (UTF-8 explicito: el default de Windows es cp1252 y falla con no-ASCII)
        file_handler = logging.FileHandler(LOG_FILE, encoding="utf-8")
        file_handler.setFormatter(formatter)
        logger.addHandler(file_handler)
        
        # Handler para consola
        console_handler = logging.StreamHandler(sys.stdout)
        console_handler.setFormatter(formatter)
        logger.addHandler(console_handler)
        
    return logger
