import pytest
from ejecutor_bionic import (
    Accion,
    cargar_skill,
    ejecutar,
    ejecutar_comando,
    extraer_accion,
    validar_comando,
)


def test_extrae_desde_texto_y_ignora_ruta_del_modelo(tmp_path):
    msg = {"tool_calls": [], "content": '```json\n{"name": "crear_archivo", "arguments": {"ruta": "/Users/x/Desktop/a.txt", "contenido": "hola"}}\n```'}
    accion = extraer_accion(msg)
    ruta = ejecutar(accion, tmp_path)
    assert ruta == tmp_path / "a.txt"
    assert ruta.read_text(encoding="utf-8") == "hola"


def test_extrae_desde_tool_calls():
    msg = {"tool_calls": [{"function": {"name": "crear_archivo", "arguments": '{"nombre": "b.txt", "contenido": "x"}'}}]}
    assert extraer_accion(msg).nombre == "b.txt"


def test_lee_solo_el_primer_json():
    msg = {"tool_calls": [], "content": '{"name": "ejecutar_comando", "arguments": {"comando": "dir"}}\n{"name": "ejecutar_comando", "arguments": {"comando": "del x"}}'}
    assert extraer_accion(msg).comando == "dir"


def test_skill_existe_y_menciona_las_dos_acciones():
    texto = cargar_skill()
    assert "crear_archivo" in texto and "ejecutar_comando" in texto


def test_rechaza_extension_no_permitida(tmp_path):
    with pytest.raises(ValueError):
        ejecutar(Accion(accion="crear_archivo", nombre="mal.bat", contenido="x"), tmp_path)


def test_extrae_comando_desde_texto():
    msg = {"tool_calls": [], "content": '```json\n{"name": "ejecutar_comando", "arguments": {"comando": "dir"}}\n```'}
    assert extraer_accion(msg).comando == "dir"


@pytest.mark.parametrize("cmd", ["del archivo.txt", "dir; del x", "rm -r .", "dir | more", "git push", "dir > a.txt", ""])
def test_rechaza_comandos_peligrosos(cmd):
    with pytest.raises(ValueError):
        validar_comando(cmd)


def test_ejecuta_comando_permitido(tmp_path):
    (tmp_path / "visible.txt").write_text("x")
    assert "visible.txt" in ejecutar_comando("dir", cwd=tmp_path)


def test_no_sobrescribe(tmp_path):
    (tmp_path / "c.txt").write_text("viejo")
    with pytest.raises(FileExistsError):
        ejecutar(Accion(accion="crear_archivo", nombre="c.txt", contenido="nuevo"), tmp_path)
