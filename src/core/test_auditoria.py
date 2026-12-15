"""Pruebas hermeticas de la auditoria sin valores crudos (H-9, Bloque D4).

Nada de logging global ni de archivos reales: `auditoria.logger` se sustituye por un logger
falso que acumula los mensajes en una lista. Las claves de las pruebas son FALSAS y se arman
por partes (formato inventado, nunca el de un proveedor real).
"""

import pytest

from src.core import auditoria


class _LoggerFalso:
    """Logger de mentira: acumula (nivel, mensaje) en memoria."""

    def __init__(self):
        self.mensajes = []

    def info(self, mensaje):
        self.mensajes.append(("info", mensaje))

    def error(self, mensaje):
        self.mensajes.append(("error", mensaje))

    def warning(self, mensaje):
        self.mensajes.append(("warning", mensaje))

    def texto(self):
        return "\n".join(mensaje for _nivel, mensaje in self.mensajes)


@pytest.fixture
def logger_falso(monkeypatch):
    falso = _LoggerFalso()
    monkeypatch.setattr(auditoria, "logger", falso)
    return falso


def test_no_filtra_el_valor_de_un_argumento(logger_falso):
    clave_falsa = "clave-" + "falsa" + "-" + "1234567890"

    @auditoria.log_execution
    def guardar(clave):
        return clave

    assert guardar(clave_falsa) == clave_falsa  # el valor de retorno queda intacto

    texto = logger_falso.texto()
    assert clave_falsa not in texto  # el VALOR no aparece
    assert "guardar" in texto  # el nombre de la funcion si
    assert "clave=str" in texto  # y el nombre del parametro con su tipo
    assert "EJECUCION INICIADA" in texto and "EJECUCION COMPLETADA" in texto


def test_con_args_kwargs_y_metodos_no_vuelca_valores_ni_falla(logger_falso):
    @auditoria.log_execution
    def variadica(*args, **kwargs):
        return len(args) + len(kwargs)

    assert variadica("falso-a", "falso-b", extra="falso-c") == 3
    texto = logger_falso.texto()
    assert "falso-" not in texto  # ni los valores posicionales ni los de **kwargs
    assert "n=2" in texto and "n=1" in texto  # *args y **kwargs resumidos por cantidad

    class Servicio:
        @auditoria.log_execution
        def procesar(self, dato):
            return dato

    assert Servicio().procesar("falso-d") == "falso-d"
    texto_metodo = logger_falso.texto()
    assert "falso-d" not in texto_metodo
    assert "procesar" in texto_metodo and "dato=str" in texto_metodo


def test_el_mensaje_de_la_excepcion_se_registra_redactado(logger_falso):
    @auditoria.log_execution
    def falla():
        raise ValueError("token=" + "abcdef123456" + " no valido")

    with pytest.raises(ValueError):
        falla()

    fallo = next(
        mensaje
        for nivel, mensaje in logger_falso.mensajes
        if nivel == "error" and mensaje.startswith("FALLO EN EJECUCION")
    )
    assert "token=***" in fallo  # `redactar_linea` limpio el mensaje
    assert "abcdef123456" not in fallo
    assert "falla" in fallo
