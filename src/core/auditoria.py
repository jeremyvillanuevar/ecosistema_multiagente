"""Auditoria de funciones criticas SIN registrar valores crudos (H-9, Bloque D4).

Motivacion (auditoria 14-dic, Bloque D): `log_execution` interpolaba `args` y `kwargs` completos.
Si una funcion decorada recibia un token o una clave, el secreto acababa escrito en
`logs/ecosistema.log` (lo señalo la evaluacion del 6-dic). Ahora solo se registran **nombres y
tipos**; el mensaje de una excepcion pasa por `qa_verificador.redactar_linea` antes de registrarse.
"""

import functools
import inspect
import traceback

from src.core.logging_config import get_logger

logger = get_logger("Auditoria")


def _resumen_llamada(func, args, kwargs) -> str:
    """`Args: <nombre>=<tipo>, ... | Kwargs: <nombre>=<tipo>, ...` — nunca los valores.

    Los `*args`/`**kwargs` se resumen como `n=<cantidad>`: sus claves y valores los elige quien
    llama y no aportan nada al rastro de auditoria. Si `inspect.signature` falla (builtins,
    funciones envoltorio), se cae a `Args: n=<len> | Kwargs: n=<len>`.
    """
    try:
        parametros = list(inspect.signature(func).parameters.values())
    except (TypeError, ValueError):
        return f"Args: n={len(args)} | Kwargs: n={len(kwargs)}"
    nombres = [
        p.name
        for p in parametros
        if p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
    ]
    toma_kwargs = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in parametros)

    partes_args = [f"{nombres[i]}={type(v).__name__}" for i, v in enumerate(args) if i < len(nombres)]
    if len(args) > len(nombres):
        partes_args.append(f"n={len(args) - len(nombres)}")  # *args

    if toma_kwargs:
        partes_kwargs = [f"n={len(kwargs)}"]
    else:
        partes_kwargs = [f"{nombre}={type(valor).__name__}" for nombre, valor in kwargs.items()]

    return (
        f"Args: {', '.join(partes_args) if partes_args else '()'} | "
        f"Kwargs: {', '.join(partes_kwargs) if partes_kwargs else '()'}"
    )


def log_execution(func):
    """Decorador para auditar la ejecución de funciones críticas en el Ecosistema.

    Registra la FORMA de la llamada (nombres y tipos), nunca los valores: un token pasado como
    argumento ya no termina en el log. La excepcion se re-lanza como siempre.
    """

    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        logger.info(f"EJECUCION INICIADA: {func.__name__} | {_resumen_llamada(func, args, kwargs)}")
        try:
            result = func(*args, **kwargs)
            logger.info(f"EJECUCION COMPLETADA: {func.__name__}")
            return result
        except Exception as e:
            # Import perezoso: `qa_verificador` arrastra `requests`; no se carga al importar esto.
            from src.core.qa_verificador import redactar_linea

            logger.error(f"FALLO EN EJECUCION: {func.__name__} | Error: {redactar_linea(str(e))}")
            logger.error(f"STACKTRACE: {traceback.format_exc()}")
            raise

    return wrapper

