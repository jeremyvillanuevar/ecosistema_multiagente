"""Pruebas de las rutas portables de las CLI (`CLINE_CLI_PATH`, `AGY_CLI_PATH`).

Todo es hermetico: nunca se lee ni se escribe el `.env` real del repo (se aisla `roles_repo._ROOT`
con `monkeypatch` y se usan archivos temporales). Se comprueba: valores por defecto, expansion de
variables, precedencia entorno/.env, fallback al PATH y que los tres localizadores de `agy`
comparten la misma resolucion.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from src.core import despliegue_ambiente, memoria_consolidador, roles_repo
from src.systems.evals import juez


@pytest.fixture
def repo_aislado(tmp_path, monkeypatch):
    """`_ROOT` del repo apunta a un temporal sin `.env` y sin las claves en el entorno."""
    monkeypatch.setattr(roles_repo, "_ROOT", tmp_path)
    monkeypatch.delenv(roles_repo.CLAVE_CLINE_CLI_PATH, raising=False)
    monkeypatch.delenv(roles_repo.CLAVE_AGY_CLI_PATH, raising=False)
    return tmp_path


def _crear_ejecutable(ruta: Path) -> Path:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text("", encoding="utf-8")
    return ruta


def test_valores_por_defecto_portables_y_expandidos(repo_aislado):
    assert roles_repo.CLINE_CLI_PATH_DEFECTO == r"%LOCALAPPDATA%\Cline\cline-cli.exe"
    assert roles_repo.AGY_CLI_PATH_DEFECTO == r"%LOCALAPPDATA%\agy\bin\agy.exe"

    cline = roles_repo.valor_ruta_cli(roles_repo.CLAVE_CLINE_CLI_PATH, roles_repo.CLINE_CLI_PATH_DEFECTO)
    agy = roles_repo.valor_ruta_cli(roles_repo.CLAVE_AGY_CLI_PATH, roles_repo.AGY_CLI_PATH_DEFECTO)
    assert cline == os.path.expandvars(roles_repo.CLINE_CLI_PATH_DEFECTO)
    assert agy == os.path.expandvars(roles_repo.AGY_CLI_PATH_DEFECTO)


def test_expansion_de_variables_del_entorno(repo_aislado, monkeypatch):
    base = str(repo_aislado / "AppData" / "Local")
    monkeypatch.setenv("LOCALAPPDATA", base)
    agy = roles_repo.valor_ruta_cli(roles_repo.CLAVE_AGY_CLI_PATH, roles_repo.AGY_CLI_PATH_DEFECTO)
    assert agy == os.path.expandvars(roles_repo.AGY_CLI_PATH_DEFECTO)
    assert agy == base + r"\agy\bin\agy.exe"


def test_precedencia_entorno_sobre_dotenv(repo_aislado, monkeypatch):
    ruta_env = repo_aislado / ".env"
    ruta_env.write_text("AGY_CLI_PATH=C:\\DesdeDotenv\\agy.exe\n", encoding="utf-8")
    monkeypatch.setenv(roles_repo.CLAVE_AGY_CLI_PATH, "C:\\DesdeEntorno\\agy.exe")
    valor = roles_repo.valor_ruta_cli(
        roles_repo.CLAVE_AGY_CLI_PATH, roles_repo.AGY_CLI_PATH_DEFECTO, ruta_env
    )
    assert valor == "C:\\DesdeEntorno\\agy.exe"


def test_dotenv_se_usa_cuando_el_entorno_esta_vacio(repo_aislado):
    ruta_env = repo_aislado / ".env"
    ruta_env.write_text(
        "# comentario\nOTRA_CLAVE=no-leer\nAGY_CLI_PATH=\"C:\\Herramientas\\agy.exe\"\n",
        encoding="utf-8",
    )
    valor = roles_repo.valor_ruta_cli(
        roles_repo.CLAVE_AGY_CLI_PATH, roles_repo.AGY_CLI_PATH_DEFECTO, ruta_env
    )
    assert valor == "C:\\Herramientas\\agy.exe"


def test_resolver_ejecutable_prioriza_archivo_y_cae_al_path(repo_aislado, monkeypatch):
    exe = _crear_ejecutable(repo_aislado / "bin" / "agy.exe")
    monkeypatch.setenv(roles_repo.CLAVE_AGY_CLI_PATH, str(exe))
    assert (
        roles_repo._resolver_ejecutable_cli(
            roles_repo.CLAVE_AGY_CLI_PATH, roles_repo.AGY_CLI_PATH_DEFECTO, "agy"
        )
        == str(exe)
    )

    monkeypatch.setenv(roles_repo.CLAVE_AGY_CLI_PATH, str(repo_aislado / "no_existe" / "agy.exe"))
    llamadas: list[str] = []

    def _which(nombre: str) -> str:
        llamadas.append(nombre)
        return "C:\\Path\\agy.exe"

    monkeypatch.setattr(roles_repo.shutil, "which", _which)
    assert (
        roles_repo._resolver_ejecutable_cli(
            roles_repo.CLAVE_AGY_CLI_PATH, roles_repo.AGY_CLI_PATH_DEFECTO, "agy"
        )
        == "C:\\Path\\agy.exe"
    )
    assert llamadas == ["agy"]


def test_encontrar_agy_cae_al_path_sin_archivo_configurado(repo_aislado, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(repo_aislado / "vacio"))
    monkeypatch.setattr(roles_repo.shutil, "which", lambda nombre: "/path/agy" if nombre == "agy" else None)
    assert roles_repo.encontrar_agy() == "/path/agy"


def test_todos_los_localizadores_de_agy_respetan_agy_cli_path(repo_aislado, monkeypatch):
    exe = _crear_ejecutable(repo_aislado / "bin" / "agy.exe")
    monkeypatch.setenv(roles_repo.CLAVE_AGY_CLI_PATH, str(exe))

    assert roles_repo.encontrar_agy() == str(exe)
    assert memoria_consolidador.encontrar_agy() == str(exe)
    assert juez.encontrar_agy() == str(exe)
    assert despliegue_ambiente.ruta_agy_esperada() == exe
