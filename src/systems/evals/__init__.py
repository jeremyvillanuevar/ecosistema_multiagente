"""Banco de evaluacion del ecosistema (S2.18).

Herramienta a demanda (no es un rol del SSOT ni un skill de cada tarea):
- Capa 1 (`ruteo.py`): ruteo determinista con el enrutador real. Gratis.
- Capa 2 (`juez.py`): UNA llamada a un juez LLM de otra familia por caso de tarea.
- `clon.py`: clon desechable sin remoto donde corre el agente real.
- `ejecutar_evals.py`: CLI (`--solo-ruteo`, `--tareas N`) con tope de costo.

El banco MIDE; no arregla. Los misroutes conocidos (H-3) se reportan, no se ocultan.
"""

__all__ = ["casos", "clon", "comparar_modelos", "ejecutar_evals", "juez", "ruteo"]
