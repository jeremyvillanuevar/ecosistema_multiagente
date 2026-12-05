import pytest
from pathlib import Path
from src.systems.genealogia.guardrails_genealogia import (
    validar_comando_o_script, validar_ruta_lectura, validar_ruta_escritura, 
    validar_sin_datos_sensibles_gedcom, validar_formato_norma6
)

def test_bloqueo_gen_py():
    with pytest.raises(ValueError):
        validar_comando_o_script("python gen.py")

def test_bloqueo_fs():
    with pytest.raises(ValueError):
        validar_comando_o_script("acceder a familysearch.org")

def test_acceso_gdoc():
    with pytest.raises(PermissionError):
        validar_ruta_lectura("H:/test.gdoc")

def test_escritura_permitida():
    assert validar_ruta_escritura("Bitacora_y_Pendientes/Cline/test.txt") is True

def test_escritura_bloqueada():
    with pytest.raises(PermissionError):
        validar_ruta_escritura("H:/arbol.ged", aprobacion_hitl=False)

def test_norma6():
    with pytest.raises(ValueError):
        validar_formato_norma6("Sin cabecera")

def test_norma6_valida():
    validar_formato_norma6("=== NOTA DE ESTRUCTURA ===\ncontenido")
