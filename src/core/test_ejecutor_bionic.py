import shutil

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


@pytest.mark.skipif(shutil.which("powershell") is None, reason="requiere Windows PowerShell (CI usa windows-latest)")
def test_ejecuta_comando_permitido(tmp_path):
    (tmp_path / "visible.txt").write_text("x")
    assert "visible.txt" in ejecutar_comando("dir", cwd=tmp_path)


def test_no_sobrescribe(tmp_path):
    (tmp_path / "c.txt").write_text("viejo")
    with pytest.raises(FileExistsError):
        ejecutar(Accion(accion="crear_archivo", nombre="c.txt", contenido="nuevo"), tmp_path)


# --- N1: plantillas fijas, sin argumentos ni -Command libre ---


@pytest.mark.parametrize(
    "cmd",
    [
        "pip install requests",
        "pytest",
        "ruff check .",
        "dir (Get-Date)",
        "ls @(1)",
        "dir {1}",
        "dir a,b",
        "dir -Recurse",
        "git status --short",
        "git push",
        "Get-ChildItem\nRemove-Item x",
        "dir 'x'",
        "dir \"x\"",
    ],
)
def test_n1_rechaza_inyeccion_y_argumentos(cmd):
    with pytest.raises(ValueError):
        validar_comando(cmd)


@pytest.mark.parametrize("cmd", ["dir", "DIR", "  dir  ", "Get-ChildItem", "git status", "whoami", "Get-Date"])
def test_n1_acepta_solo_comandos_exactos(cmd):
    assert validar_comando(cmd)


def test_n1_pip_y_pytest_ya_no_estan_permitidos():
    from ejecutor_bionic import COMANDOS_PERMITIDOS

    assert not {"pip", "pytest", "ruff"} & set(COMANDOS_PERMITIDOS)


def test_n1_ejecutar_usa_argv_fijo_sin_texto_del_modelo(monkeypatch):
    capturado = {}

    class _R:
        stdout, stderr = "ok", ""

    def _falso(argv, **kw):
        capturado["argv"] = argv
        return _R()

    monkeypatch.setattr("ejecutor_bionic.subprocess.run", _falso)
    assert ejecutar_comando("  DIR ") == "ok"
    assert capturado["argv"] == ["powershell", "-NoProfile", "-NonInteractive", "-Command", "Get-ChildItem"]


# --- Backend DeepSeek directo (asistente-escritorio) ---


def test_ejecutor_modelo_por_defecto_coincide_con_el_ssot():
    from ejecutor_bionic import MODELO_DEEPSEEK

    from src.core.gate_modelos import modelo_declarado

    assert modelo_declarado("asistente-escritorio") == ("deepseek", MODELO_DEEPSEEK, "low")


def test_crear_cliente_deepseek_exige_clave(monkeypatch):
    from ejecutor_bionic import crear_cliente

    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    monkeypatch.delenv("EJECUTOR_BACKEND", raising=False)
    with pytest.raises(ValueError, match="DEEPSEEK_API_KEY"):
        crear_cliente()


def test_crear_cliente_deepseek_por_defecto(monkeypatch):
    from ejecutor_bionic import DEEPSEEK_BASE_URL, MODELO_DEEPSEEK, crear_cliente

    monkeypatch.setenv("DEEPSEEK_API_KEY", "k-test")
    monkeypatch.delenv("EJECUTOR_BACKEND", raising=False)
    monkeypatch.delenv("EJECUTOR_MODEL", raising=False)
    cliente, modelo, extra = crear_cliente()
    assert modelo == MODELO_DEEPSEEK == "deepseek-flash"
    assert extra == {"thinking": {"type": "disabled"}}
    assert str(cliente.base_url).rstrip("/") == DEEPSEEK_BASE_URL


def test_crear_cliente_bionic_es_opcional_y_no_pide_clave_deepseek(monkeypatch):
    from ejecutor_bionic import crear_cliente

    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    monkeypatch.setenv("EJECUTOR_BACKEND", "bionic")
    monkeypatch.delenv("BIONIC_MODEL", raising=False)
    cliente, modelo, extra = crear_cliente()
    assert modelo == "gemma-4-e2b"
    assert extra is None
    assert "localhost:1235" in str(cliente.base_url)


def test_crear_cliente_backend_desconocido(monkeypatch):
    from ejecutor_bionic import crear_cliente

    with pytest.raises(ValueError, match="desconocido"):
        crear_cliente("otro")


def test_pedir_accion_envia_modelo_y_extra_body():
    from types import SimpleNamespace

    from ejecutor_bionic import pedir_accion

    capturado = {}

    class _Msg:
        def model_dump(self):
            return {"tool_calls": [], "content": '{"name": "ejecutar_comando", "arguments": {"comando": "dir"}}'}

    def create(**kwargs):
        capturado.update(kwargs)
        return SimpleNamespace(choices=[SimpleNamespace(message=_Msg())])

    cliente = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    accion = pedir_accion(cliente, "lista", "deepseek-flash", {"thinking": {"type": "disabled"}})
    assert accion.comando == "dir"
    assert capturado["model"] == "deepseek-flash"
    assert capturado["extra_body"] == {"thinking": {"type": "disabled"}}


# --- S2.15 (H-4/A3): crear_cliente aplica la allowlist antes de construir el cliente ---


def test_crear_cliente_rechaza_ejecutor_model_fuera_de_la_allowlist(monkeypatch):
    from ejecutor_bionic import crear_cliente

    monkeypatch.setenv("DEEPSEEK_API_KEY", "k-test")
    monkeypatch.setenv("EJECUTOR_BACKEND", "deepseek")
    monkeypatch.setenv("EJECUTOR_MODEL", "modelo/arbitrario")
    with pytest.raises(ValueError, match="Modelo no permitido"):
        crear_cliente()


def test_crear_cliente_bionic_rechaza_un_modelo_fuera_de_la_allowlist(monkeypatch):
    from ejecutor_bionic import crear_cliente

    monkeypatch.setenv("EJECUTOR_BACKEND", "bionic")
    monkeypatch.setenv("BIONIC_MODEL", "modelo/arbitrario")
    with pytest.raises(ValueError, match="Modelo no permitido"):
        crear_cliente()
