"""SSOT (Single Source Of Truth) de la ruta de la fuente de verdad genealogica.

Regla de arquitectura (arquitecto-ecosistema, 14-nov-2026):
    La raiz del corpus genealogico se resuelve EXCLUSIVAMENTE desde la variable de
    entorno GENEALOGIA_ROOT (.env). Prohibido hardcodear unidades (G:, C:, H:) en
    codigo o documentacion: al migrar la carpeta (Drive -> disco local) solo cambia
    .env, nunca el codigo ni los SKILL.md.

Uso:
    from src.systems.genealogia.config import ruta_gedcom
    ged = ruta_gedcom()   # Path absoluto del GEDCOM protegido (solo lectura)
"""

import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

# Unico mecanismo permitido para localizar la raiz del corpus.
VARIABLE_ROOT = "GENEALOGIA_ROOT"
# Nombre del archivo protegido (fuente de verdad). No se edita sin HITL + backup.
NOMBRE_GEDCOM = "arbol_Villanueva_Rivera.ged"


def obtener_root() -> Path:
    """Devuelve la raiz del corpus genealogico leida de GENEALOGIA_ROOT.

    Falla ruidosamente si la variable no esta definida: es preferible un error
    explicito a que un agente "adivine" la ruta en tiempo de ejecucion (causa raiz
    del incidente session_1796575531144_tdfnn).
    """
    valor = os.getenv(VARIABLE_ROOT)
    if valor is None or not valor.strip():
        raise RuntimeError(
            f"Variable de entorno {VARIABLE_ROOT} no definida. "
            "Definala en .env (SSOT de la ruta del GEDCOM). "
            "No se admiten rutas hardcodeadas ni resolucion por rutas relativas."
        )
    return Path(valor.strip())


def root_actual() -> Path | None:
    """Version tolerante (no lanza): devuelve la raiz o None si no esta configurada.

    Pensada para diagnosticos y shims de compatibilidad; el codigo de negocio debe
    usar obtener_root()/ruta_gedcom() para que el fallo sea explicito.
    """
    valor = os.getenv(VARIABLE_ROOT)
    if valor is None or not valor.strip():
        return None
    return Path(valor.strip())


def ruta_gedcom() -> Path:
    """Ruta absoluta del GEDCOM fuente de verdad (archivo protegido, solo lectura)."""
    return obtener_root() / NOMBRE_GEDCOM