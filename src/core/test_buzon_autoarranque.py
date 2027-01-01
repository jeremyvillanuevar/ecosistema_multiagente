"""Pruebas del script de autoarranque del buzón (encargo 36c, S2.30, parte 2).

Se comprueba **leyendo el `.ps1` como texto**: nada de ejecutarlo (registraría una tarea real en el
Programador de tareas del usuario). Sin red, sin procesos y sin privilegios.

Qué se exige al script: que registre y desregistre la tarea con nombre fijo, SIN disparador de
inicio de sesión (`-AtLogOn`) y SIN elevación (`-RunLevel Limited`), que lance `src.core.buzon_ordenes`
con el python del `.venv`, que resuelva la raíz del repo desde `$PSScriptRoot` (ninguna ruta absoluta
de otra máquina) y que no contenga nada de elevar privilegios ni de subir al repositorio.
"""

import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
SCRIPT = RAIZ / "scripts" / "registrar_buzon_autoarranque.ps1"

NOMBRE_TAREA = "EcosistemaBuzonOrdenes"


def _texto() -> str:
    """Contenido del script (una sola lectura por prueba: el archivo es pequeño)."""
    return SCRIPT.read_text(encoding="utf-8")


def test_el_script_existe_y_es_powershell():
    assert SCRIPT.is_file()
    assert _texto().lstrip().startswith("#")


def test_declara_las_tres_acciones_y_el_nombre_fijo_de_la_tarea():
    texto = _texto()

    for fragmento in ("-Registrar", "-Quitar", "-Estado"):
        assert fragmento in texto
    assert "[CmdletBinding()]" in texto
    assert f"'{NOMBRE_TAREA}'" in texto


def test_registra_y_desregistra_la_tarea():
    texto = _texto()

    assert "Register-ScheduledTask" in texto
    assert "Unregister-ScheduledTask" in texto
    assert "-Confirm:$false" in texto


def test_no_arranca_al_iniciar_sesion_y_sin_elevacion():
    texto = _texto()

    assert "AtLogOn" not in texto
    assert "-AtLogOn" not in texto
    assert "-Trigger" not in texto
    assert "-RunLevel Limited" in texto
    assert "Highest" not in texto


def test_lanza_el_bucle_del_buzon_con_el_python_del_venv():
    texto = _texto()

    assert "src.core.buzon_ordenes" in texto
    assert "iniciar" in texto
    assert ".venv" in texto
    assert "-WorkingDirectory" in texto


def test_resuelve_la_raiz_desde_el_propio_script_sin_rutas_absolutas():
    texto = _texto()

    assert "$PSScriptRoot" in texto
    # Ninguna ruta con letra de unidad (C:\, D:\...) escrita a mano en el script.
    assert re.search(r"[A-Za-z]:\\", texto) is None


def test_no_eleva_privilegios_ni_toca_el_repositorio():
    texto = _texto()

    assert "Start-Process -Verb RunAs" not in texto
    assert "git push" not in texto
    assert "git " not in texto


def test_el_nombre_de_la_tarea_es_unico_en_el_archivo():
    """Una sola definición del nombre: registrar dos veces REEMPLAZA, no crea una segunda tarea."""
    assert _texto().count(NOMBRE_TAREA) == 1


def test_fechas_de_estado_usan_tiempo_lima():
    texto = _texto()
    assert "tiempo_lima.ps1" in texto
    assert "Get-AhoraLimaIso" in texto
