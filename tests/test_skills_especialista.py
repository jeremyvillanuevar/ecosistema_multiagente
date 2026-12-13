"""Pruebas de los skills de especialista en `.cline/skills/` (encargo 11, paso C).

Solo leen archivos: sin red, sin base de datos, sin ejecutar la CLI.
"""

from __future__ import annotations

import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
SKILLS = RAIZ / ".cline" / "skills"
REGLAS = RAIZ / ".cline" / "rules"
NOMBRES = [
    "python-pytest-ruff",
    "openrouter",
    "bionic-local",
    "agy-antigravity",
    "cline-cli",
    "sqlite",
]
URL = re.compile(r"https?://[^\s)`]+", re.IGNORECASE)
LOCALHOST = re.compile(r"http://localhost(?::\d+)?(?:[/?#]|$)", re.IGNORECASE)


def _ruta(nombre: str) -> Path:
    return SKILLS / nombre / "SKILL.md"


def _texto(nombre: str) -> str:
    return _ruta(nombre).read_text(encoding="utf-8")


def _frontmatter(nombre: str) -> dict[str, str]:
    """Devuelve los campos del frontmatter simple (clave: valor) del skill."""
    texto = _texto(nombre)
    coincidencia = re.match(r"\A---\n(.*?)\n---\n", texto, re.DOTALL)
    assert coincidencia, f"{nombre}: el SKILL.md no empieza con frontmatter '---'"
    campos: dict[str, str] = {}
    for linea in coincidencia.group(1).splitlines():
        clave, _, valor = linea.partition(":")
        campos[clave.strip()] = valor.strip()
    return campos


def test_existen_los_seis_skills():
    for nombre in NOMBRES:
        assert _ruta(nombre).is_file(), f"falta .cline/skills/{nombre}/SKILL.md"


def test_frontmatter_coherente():
    for nombre in NOMBRES:
        campos = _frontmatter(nombre)
        assert campos.get("name") == nombre, (
            f"{nombre}: 'name' debe ser igual al nombre de la carpeta, "
            f"pero es {campos.get('name')!r}"
        )
        descripcion = campos.get("description", "")
        assert descripcion, f"{nombre}: 'description' ausente o vacía"
        assert len(descripcion) <= 1024, (
            f"{nombre}: 'description' mide {len(descripcion)} caracteres (máximo 1024)"
        )


def test_maximo_sesenta_lineas():
    for nombre in NOMBRES:
        lineas = len(_texto(nombre).splitlines())
        assert lineas <= 60, f"{nombre}: tiene {lineas} líneas (máximo 60)"


def test_fuentes_por_skill():
    for nombre in NOMBRES:
        texto = _texto(nombre)
        urls = URL.findall(texto)
        http_externo = [
            url
            for url in urls
            if url.lower().startswith("http://") and not LOCALHOST.match(url)
        ]
        assert not http_externo, (
            f"{nombre}: usa http:// externo; solo se permite https:// "
            f"(o http://localhost): {http_externo}"
        )
        if nombre == "bionic-local":
            assert "src/" in texto or "shared/" in texto, (
                "bionic-local: sin documentación externa, debe citar al menos "
                "una ruta del repo (src/ o shared/)"
            )
        else:
            assert any(url.lower().startswith("https://") for url in urls), (
                f"{nombre}: no contiene ninguna URL https:// de fuente"
            )


def test_skills_fuera_de_rules_y_clinerules_sigue_siendo_archivo():
    intrusos = sorted(REGLAS.rglob("SKILL.md")) if REGLAS.is_dir() else []
    assert not intrusos, (
        "hay SKILL.md bajo .cline/rules/ (deben vivir en .cline/skills/): "
        f"{[str(p) for p in intrusos]}"
    )
    assert (RAIZ / ".clinerules").is_file(), (
        ".clinerules debe seguir siendo un archivo, no una carpeta"
    )


def test_flujo_autonomo_nombra_los_seis_skills():
    texto = (REGLAS / "flujo_autonomo.md").read_text(encoding="utf-8")
    for nombre in NOMBRES:
        assert nombre in texto, f"flujo_autonomo.md no nombra el skill {nombre}"
