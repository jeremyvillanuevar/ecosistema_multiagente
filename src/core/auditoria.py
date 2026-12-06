import functools
import logging
from src.core.logging_config import get_logger
import traceback

logger = get_logger("Auditoria")

def log_execution(func):
    """Decorador para auditar la ejecución de funciones críticas en el Ecosistema."""
    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        logger.info(f"EJECUCION INICIADA: {func.__name__} | Args: {args} | Kwargs: {kwargs}")
        try:
            result = func(*args, **kwargs)
            logger.info(f"EJECUCION COMPLETADA: {func.__name__}")
            return result
        except Exception as e:
            logger.error(f"FALLO EN EJECUCION: {func.__name__} | Error: {str(e)}")
            logger.error(f"STACKTRACE: {traceback.format_exc()}")
            raise e
    return wrapper
