import logging
import sys
from pathlib import Path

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
        
        # Handler para archivo
        file_handler = logging.FileHandler(LOG_FILE)
        file_handler.setFormatter(formatter)
        logger.addHandler(file_handler)
        
        # Handler para consola
        console_handler = logging.StreamHandler(sys.stdout)
        console_handler.setFormatter(formatter)
        logger.addHandler(console_handler)
        
    return logger
