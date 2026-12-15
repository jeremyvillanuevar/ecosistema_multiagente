import logging
import logging.handlers
import os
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

# --- Rotacion (auditoria 14-dic, H-12) ------------------------------------------------------
# Antes: `logging.FileHandler` SIN rotacion => `logs/ecosistema.log` crecia sin cota (3,4 MB y
# subiendo). Ahora el archivo rota por tamano y el techo es explicito:
#   MAX_BYTES * (BACKUPS + 1)  =  4 MiB * 5  =  20 MiB  (por defecto)
# Ajustable sin tocar codigo: ECOSISTEMA_LOG_MAX_BYTES y ECOSISTEMA_LOG_BACKUPS.
MAX_BYTES_DEFAULT = 4 * 1024 * 1024
BACKUPS_DEFAULT = 4


def max_bytes() -> int:
    """Bytes por archivo antes de rotar (`ECOSISTEMA_LOG_MAX_BYTES`, minimo 64 KiB)."""
    try:
        return max(64 * 1024, int(os.environ.get("ECOSISTEMA_LOG_MAX_BYTES", MAX_BYTES_DEFAULT)))
    except ValueError:
        return MAX_BYTES_DEFAULT


def backups() -> int:
    """Numero de backups conservados (`ECOSISTEMA_LOG_BACKUPS`, minimo 1)."""
    try:
        return max(1, int(os.environ.get("ECOSISTEMA_LOG_BACKUPS", BACKUPS_DEFAULT)))
    except ValueError:
        return BACKUPS_DEFAULT


class RotacionSegura(logging.handlers.RotatingFileHandler):
    """`RotatingFileHandler` que no pierde lineas si el renombrado falla.

    En Windows el renombrado falla con `PermissionError` cuando OTRO proceso del ecosistema
    (un despacho `--detach`, un hijo de cline-cli) mantiene `ecosistema.log` abierto. El
    handler estandar deja entonces el stream cerrado y el log se pierde en silencio; aqui se
    reabre el archivo en modo append y se avisa UNA sola vez por stderr. La rotacion es una
    mejora de espacio: nunca debe tumbar al proceso que escribe.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._aviso_rotacion = False

    def doRollover(self):
        try:
            super().doRollover()
        except OSError as exc:
            self._reabrir()
            if not self._aviso_rotacion:
                self._aviso_rotacion = True
                print(
                    f"AVISO logging: no se pudo rotar {self.baseFilename} ({exc}); "
                    "se sigue escribiendo en el mismo archivo",
                    file=sys.stderr,
                )

    def _reabrir(self):
        """Reabre el stream si la rotacion fallida lo dejo cerrado (modo append)."""
        if self.stream is not None:
            return
        try:
            self.stream = self._open()
        except OSError:
            self.stream = None


def crear_handler_archivo(ruta=None) -> logging.Handler:
    """Handler de archivo con rotacion acotada (UTF-8 explicito: el default de Windows es cp1252)."""
    destino = Path(ruta) if ruta is not None else LOG_FILE
    return RotacionSegura(destino, maxBytes=max_bytes(), backupCount=backups(), encoding="utf-8")


def get_logger(name: str):
    logger = logging.getLogger(name)
    if not logger.handlers:
        # Cambiado a DEBUG para mayor visibilidad
        logger.setLevel(logging.DEBUG)

        # Formato detallado para diagnostico
        formatter = logging.Formatter('%(asctime)s - %(name)s - %(levelname)s - %(message)s')

        # Handler para archivo (rotacion acotada; UTF-8 para no-ASCII)
        file_handler = crear_handler_archivo()
        file_handler.setFormatter(formatter)
        logger.addHandler(file_handler)

        # Handler para consola
        console_handler = logging.StreamHandler(sys.stdout)
        console_handler.setFormatter(formatter)
        logger.addHandler(console_handler)

    return logger

