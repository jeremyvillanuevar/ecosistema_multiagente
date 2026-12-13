import logging
import re
from pathlib import Path

# Configuración
SEARCH_PATHS = [Path(".")]
IGNORE_DIRS = {".venv", ".git", "__pycache__", "shared/db", "src/systems/radar/reportes"}
# Patrones simples para buscar posibles secretos
SECRET_PATTERNS = [
    re.compile(r"(?i)(api[_-]?key|secret|token|password|auth[_-]?token)[\s:=]+['\"]([a-zA-Z0-9_\-\.]{16,})['\"]"),
]

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

def audit():
    found_secrets = False
    for path in Path(".").rglob("*"):
        if any(ignore in path.as_posix() for ignore in IGNORE_DIRS):  # as_posix: en Windows str(path) usa "\\"
            continue
        
        if path.is_file() and path.suffix not in [".db", ".log", ".pyc"]:
            try:
                with open(path, "r", encoding="utf-8", errors="ignore") as f:
                    for i, line in enumerate(f, 1):
                        for pattern in SECRET_PATTERNS:
                            if pattern.search(line):
                                logger.warning(f"POSIBLE SECRETO ENCONTRADO: {path}:{i}")
                                found_secrets = True
            except Exception as e:  # noqa: BLE001 - auditoría: un archivo ilegible no debe abortar el barrido
                logger.error(f"Error leyendo {path}: {e}")
    
    if not found_secrets:
        logger.info("Auditoría completada: No se encontraron secretos evidentes.")

if __name__ == "__main__":
    audit()
