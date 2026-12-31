"""Prueba anti-resurreccion para FS-05: conversor_ged_json.py retirado."""

from __future__ import annotations

import ast
import subprocess
from pathlib import Path

RAIZ_REPO = Path(__file__).resolve().parents[3]
RUTA_CONVERSOR = RAIZ_REPO / "src" / "systems" / "genealogia" / "conversor_ged_json.py"
ESTE_ARCHIVO = Path(__file__).resolve()


def _archivos_py_rastreados() -> list[Path]:
    resultado = subprocess.run(
        ["git", "ls-files", "--", "src/", "scripts/"],
        cwd=RAIZ_REPO,
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    archivos: list[Path] = []
    for linea in resultado.stdout.splitlines():
        if not linea.endswith(".py"):
            continue
        ruta = (RAIZ_REPO / linea).resolve()
        if ruta == ESTE_ARCHIVO or not ruta.is_file():
            continue
        archivos.append(ruta)
    return archivos


def _buscar_referencias_prohibidas(ruta: Path) -> list[str]:
    arbol = ast.parse(ruta.read_text(encoding="utf-8"), filename=str(ruta))
    rel = ruta.relative_to(RAIZ_REPO).as_posix()
    hallazgos: list[str] = []

    for nodo in ast.walk(arbol):
        if isinstance(nodo, ast.Import):
            for alias in nodo.names:
                if "conversor_ged_json" in alias.name.split("."):
                    hallazgos.append(f"{rel}:{nodo.lineno}: import {alias.name}")
        elif isinstance(nodo, ast.ImportFrom):
            modulo = nodo.module or ""
            if "conversor_ged_json" in modulo.split("."):
                hallazgos.append(f"{rel}:{nodo.lineno}: from {modulo} import ...")
            for alias in nodo.names:
                if alias.name in {"conversor_ged_json", "parsear_gedcom"}:
                    hallazgos.append(f"{rel}:{nodo.lineno}: import {alias.name}")
        elif isinstance(nodo, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if nodo.name == "parsear_gedcom":
                hallazgos.append(f"{rel}:{nodo.lineno}: def {nodo.name}")
        elif isinstance(nodo, ast.Name) and nodo.id == "parsear_gedcom":
            hallazgos.append(f"{rel}:{nodo.lineno}: uso de {nodo.id}")
        elif isinstance(nodo, ast.Attribute) and nodo.attr == "parsear_gedcom":
            hallazgos.append(f"{rel}:{nodo.lineno}: atributo .{nodo.attr}")

    return hallazgos


def test_conversor_ged_json_no_existe() -> None:
    assert not RUTA_CONVERSOR.exists(), (
        f"Archivo retirado en FS-05 volvio a existir: {RUTA_CONVERSOR.relative_to(RAIZ_REPO)}"
    )


def test_sin_referencias_a_conversor_ni_parsear_gedcom() -> None:
    hallazgos: list[str] = []
    for ruta in _archivos_py_rastreados():
        hallazgos.extend(_buscar_referencias_prohibidas(ruta))

    assert not hallazgos, (
        "Se encontraron referencias a conversor_ged_json/parsear_gedcom (FS-05):\n"
        + "\n".join(hallazgos)
    )
