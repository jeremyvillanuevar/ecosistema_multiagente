"""S2.2: reglas criticas que dejan de depender de la memoria del agente (blandas -> duras).

Cada prueba reemplaza una regla escrita en .clinerules / PROTOCOLOS_OPERATIVOS.md:
  1. Un rol desconocido FALLA; no cae en silencio al modelo mas caro.
  2. Cero secretos en archivos rastreados por git (sin imprimir el valor hallado).
  3. Cada SKILL.md con frontmatter cumple agentskills.io: name == carpeta.
"""

import pytest

from src.core.delegacion import (
    RolDesconocidoError,
    construir_comando,
    delegar_tarea_run_task,
    resolver_modelo_rol,
)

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
