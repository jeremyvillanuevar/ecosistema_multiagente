"""S2.2: reglas criticas que dejan de depender de la memoria del agente (blandas -> duras).

Cada prueba reemplaza una regla escrita en .clinerules / PROTOCOLOS_OPERATIVOS.md:
  1. Un rol desconocido FALLA; no cae en silencio al modelo mas caro.
  2. Cero secretos en archivos rastreados por git (sin imprimir el valor hallado).
  3. Cada SKILL.md con frontmatter cumple agentskills.io: name == carpeta.
"""

import re
from pathlib import Path

import pytest

from src.core.delegacion import (
    RolDesconocidoError,
    construir_comando,
    delegar_tarea_run_task,
    resolver_modelo_rol,
)
from src.systems.radar.audit_secrets import SECRET_PATTERNS, buscar_secretos

# --- 1. Rol desconocido: fail-closed ---

def test_resolver_modelo_rol_desconocido_falla():
    with pytest.raises(RolDesconocidoError, match="rol-inexistente"):
        resolver_modelo_rol("rol-inexistente")


def test_construir_comando_rol_desconocido_falla():
    with pytest.raises(RolDesconocidoError):
        construir_comando("rol-inexistente", "tarea")


def test_delegar_tarea_run_task_rol_desconocido_falla():
    with pytest.raises(RolDesconocidoError):
        delegar_tarea_run_task("rol-inexistente", "tarea")


_RAIZ = Path(__file__).resolve().parents[2]

# --- 2. Cero secretos en archivos rastreados ---

def test_los_patrones_detectan_formatos_de_clave_conocidos():
    # Las "claves" se arman por partes: este archivo no debe autodetectarse.
    falsas = [
        "sk-or-v1-" + "a1" * 16,
        "sk-" + "Ab3" * 12,
        'api_key = "' + "x" * 20 + '"',
    ]
    for falsa in falsas:
        assert any(p.search(falsa) for p in SECRET_PATTERNS), falsa[:8]


def test_buscar_secretos_no_devuelve_el_valor(tmp_path):
    archivo = tmp_path / "config.txt"
    archivo.write_text("ok\n" + "sk-or-v1-" + "b2" * 16 + "\n", encoding="utf-8")
    hallazgos = buscar_secretos(tmp_path, [archivo])
    assert hallazgos == [("config.txt", 2)]


def test_no_hay_secretos_en_archivos_rastreados():
    hallazgos = buscar_secretos(_RAIZ)
    assert hallazgos == [], (
        "Posibles secretos (archivo, linea): "
        + ", ".join(f"{r}:{n}" for r, n in hallazgos)
        + ". Muevelos a .env; no pegues el valor en el chat."
    )


_SKILLS_DIR = _RAIZ / "src" / "skills"
_PATRON_NAME_SPEC = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")

# --- 3. SKILL.md: name == carpeta (agentskills.io) ---

def _frontmatter(texto: str) -> dict[str, str] | None:
    lineas = texto.lstrip("\ufeff").splitlines()
    if not lineas or lineas[0].strip() != "---":
        return None
    datos: dict[str, str] = {}
    for linea in lineas[1:]:
        if linea.strip() == "---":
            return datos
        clave, sep, valor = linea.partition(":")
        if sep:
            datos[clave.strip()] = valor.strip()
    return None  # frontmatter sin cierre


def _skills_con_frontmatter():
    out = []
    for ruta in sorted(_SKILLS_DIR.glob("*/SKILL.md")):
        datos = _frontmatter(ruta.read_text(encoding="utf-8"))
        if datos is not None:
            out.append((ruta.parent.name, datos))
    return out


def test_hay_skills_con_frontmatter():
    assert _skills_con_frontmatter(), "ningun SKILL.md con frontmatter: la prueba no vigila nada"


@pytest.mark.parametrize(("carpeta", "datos"), _skills_con_frontmatter())
def test_skill_name_coincide_con_su_carpeta(carpeta, datos):
    nombre = datos.get("name", "")
    assert nombre == carpeta, f"{carpeta}/SKILL.md: name={nombre!r} debe ser {carpeta!r}"
    assert _PATRON_NAME_SPEC.match(nombre) and len(nombre) <= 64
    assert datos.get("description"), f"{carpeta}/SKILL.md: falta description"
