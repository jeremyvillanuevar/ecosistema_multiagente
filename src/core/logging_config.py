import logging
import logging.handlers
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

from src.core.consola import habilitar_utf8
from src.core.tiempo_lima import ahora_lima

# E/S en UTF-8 desde el arranque: evita UnicodeEncodeError cp1252 tanto en la consola
# (StreamHandler) como en el archivo. hardening centralizado (Windows).
habilitar_utf8()

# Configurar ruta de logs (override por env para aislar pruebas/entornos)
_ROOT = Path(__file__).resolve().parents[2]
_LOG_DIR_DEFAULT = _ROOT / "logs"
_ENV_LOG_DIR = "ECOSISTEMA_LOG_DIR"
_ENV_LOG_FILE = "ECOSISTEMA_LOG_FILE"


def _resolver_ruta_log() -> tuple[Path, Path]:
    """Devuelve `(carpeta, archivo)` del log usando entorno si existe, o `logs/ecosistema.log`."""
    archivo_env = (os.environ.get(_ENV_LOG_FILE) or "").strip()
    if archivo_env:
        archivo = Path(archivo_env)
        return archivo.parent, archivo
    dir_env = (os.environ.get(_ENV_LOG_DIR) or "").strip()
    carpeta = Path(dir_env) if dir_env else _LOG_DIR_DEFAULT
    return carpeta, carpeta / "ecosistema.log"


LOG_DIR, LOG_FILE = _resolver_ruta_log()
LOG_DIR.mkdir(parents=True, exist_ok=True)


def ruta_log() -> Path:
    """Ruta efectiva del log de la aplicacion (`ECOSISTEMA_LOG_FILE` > `ECOSISTEMA_LOG_DIR` > default)."""
    return _resolver_ruta_log()[1]

# --- Rotacion (auditoria 14-dic, H-12) ------------------------------------------------------
# Antes: `logging.FileHandler` SIN rotacion => `logs/ecosistema.log` crecia sin cota (3,4 MB y
# subiendo). Ahora el archivo rota por tamano y el techo es explicito:
#   MAX_BYTES * (BACKUPS + 1)  =  4 MiB * 5  =  20 MiB  (por defecto)
# Ajustable sin tocar codigo: ECOSISTEMA_LOG_MAX_BYTES y ECOSISTEMA_LOG_BACKUPS.
#
# Encargo 29 (log sin ruido): en Windows el renombrado falla (`WinError 32`) cuando otro proceso
# del ecosistema tiene `ecosistema.log` abierto. El handler ya no imprime NADA por stderr en ese
# caso (cada lanzamiento de `sesion_raiz`/`delegacion` escupia el mismo AVISO dos veces) y NO
# reintenta el rollover en ese proceso: marca el handler y sigue escribiendo en append, sin perder
# lineas. El aviso opcional se enciende solo con la variable de entorno explicita
# `ECOSISTEMA_LOG_AVISO_ROTACION` (1/true/yes/on); por defecto esta apagado.
MAX_BYTES_DEFAULT = 4 * 1024 * 1024
BACKUPS_DEFAULT = 4
_ENV_AVISO_ROTACION = "ECOSISTEMA_LOG_AVISO_ROTACION"


def aviso_rotacion_habilitado() -> bool:
    """True solo si `ECOSISTEMA_LOG_AVISO_ROTACION` vale 1/true/yes/on (por defecto, silencio)."""
    return os.environ.get(_ENV_AVISO_ROTACION, "").strip().lower() in ("1", "true", "yes", "on")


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
    reabre el archivo en modo append. La rotacion es una mejora de espacio: nunca debe tumbar
    al proceso que escribe.

    Encargo 29: si el renombrado falla, el handler se marca y **no vuelve a intentar** la
    rotacion en ese proceso (el estandar reintenta en cada `emit` mientras el archivo siga
    sobre el tamano y eso multiplicaba el ruido) y **no imprime nada por stderr** salvo que se
    active `ECOSISTEMA_LOG_AVISO_ROTACION`. Las lineas se siguen escribiendo en append.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._rotacion_fallida = False

    def doRollover(self):
        if self._rotacion_fallida:
            # Ya fallo una vez: seguir en append sin reintentar (ni avisar otra vez).
            return
        try:
            super().doRollover()
        except OSError as exc:
            self._rotacion_fallida = True
            self._reabrir()
            if aviso_rotacion_habilitado():
                print(
                    f"AVISO logging: no se pudo rotar {self.baseFilename} ({exc}); "
                    "se sigue escribiendo en el mismo archivo (no se reintenta la rotacion)",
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
    destino = Path(ruta) if ruta is not None else ruta_log()
    destino.parent.mkdir(parents=True, exist_ok=True)
    return RotacionSegura(destino, maxBytes=max_bytes(), backupCount=backups(), encoding="utf-8")


class LimaFormatter(logging.Formatter):
    """`logging.Formatter` que formatea `asctime` siempre en `America/Lima` (UTC-5) con offset."""

    def formatTime(self, record: logging.LogRecord, datefmt: str | None = None) -> str:
        momento = ahora_lima(datetime.fromtimestamp(record.created, tz=UTC))
        if datefmt:
            return momento.strftime(datefmt)
        return momento.isoformat(sep=" ", timespec="seconds")


def get_logger(name: str):
    logger = logging.getLogger(name)
    if not logger.handlers:
        # Cambiado a DEBUG para mayor visibilidad
        logger.setLevel(logging.DEBUG)

        # Formato detallado para diagnostico (siempre en America/Lima con offset -05:00)
        formatter = LimaFormatter('%(asctime)s - %(name)s - %(levelname)s - %(message)s')

        # Handler para archivo (rotacion acotada; UTF-8 para no-ASCII)
        file_handler = crear_handler_archivo()
        file_handler.setFormatter(formatter)
        logger.addHandler(file_handler)

        # Handler para consola
        console_handler = logging.StreamHandler(sys.stdout)
        console_handler.setFormatter(formatter)
        logger.addHandler(console_handler)

    return logger

