"""Generador de shared/REGISTRO_ROLES.md a partir del SSOT (config_roles_modelos.json).

Por que existe (anti-drift): el registro de roles se declaraba a mano en
`shared/REGISTRO_ROLES.md` ADEMAS de en `config_roles_modelos.json`, y ambos podian
divergir (paso: el .md tenia 7 roles y el registro 9). Aqui el .md se considera un
ARTEFACTO DERIVADO: se regenera desde el SSOT y nunca se edita a mano.

Uso:
    python -m src.core.gen_registro_roles           # regenera el archivo
    python -m src.core.gen_registro_roles --check    # verifica (exit 2 si esta desactualizado)
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from src.core.fronteras_roles import matriz
from src.core.gate_modelos import cargar_registro

_ROOT = Path(__file__).resolve().parents[2]
_DESTINO = _ROOT / "shared" / "REGISTRO_ROLES.md"

_ENCABEZADO = (
    "# Registro de Roles del Ecosistema\n"
    "\n"
    "> ARCHIVO GENERADO — NO EDITAR A MANO.\n"
    "> Fuente de verdad (SSOT): `src/core/config_roles_modelos.json`.\n"
    "> Regenerar: `python -m src.core.gen_registro_roles`  |  Verificar (CI): `--check`.\n"
    "\n"
    "Este archivo define los roles disponibles para la delegación de tareas.\n"
    "\n"
)

_ENCABEZADO_FRONTERAS = (
    "\n"
    "## Fronteras de escritura (matriz rol × puede / no puede)\n"
    "\n"
    "> **Una sola fuente de verdad:** el SSOT declara por rol `dominio`, `solo_lectura`,\n"
    "> `escribe_en`, `no_escribe_en` y `nivel_2_en`; esta tabla es su RENDER. Cada `SKILL.md` declara solo su\n"
    "> propia frontera y apunta aquí: no se duplica la matriz.\n"
    "> `Nivel 2` = globs cuya escritura exige aprobación explícita de Jeremy en el encargo (ADR-011);\n"
    "> `—` significa que todo lo que ese rol escribe es Nivel 1.\n"
    "> Cumplimiento duro: `src/core/fronteras_roles.py` (guard del hook `PreToolUse` y regla del\n"
    "> enrutador). Candado: `src/core/test_fronteras_roles.py`.\n"
    "\n"
    "| Rol | Dominio | Solo lectura | Escribe en | Prohibido escribir en | Nivel 2 (requiere aprobación) |\n"
    "| :--- | :--- | :--- | :--- | :--- | :--- |\n"
)


def _celdas(globs) -> str:
    """Lista de globs -> celdas markdown (`—` si está vacía)."""
    valores = [f"`{g}`" for g in globs]
    return ", ".join(valores) if valores else "—"


def render() -> str:
    """Devuelve el contenido de REGISTRO_ROLES.md derivado del SSOT."""
    roles = cargar_registro().get("roles", {})
    partes = [_ENCABEZADO, "| ID Rol | Descripción | Ubicación |\n", "| :--- | :--- | :--- |\n"]
    for rol in sorted(roles):
        descripcion = roles[rol].get("descripcion", "")
        partes.append(f"| `{rol}` | {descripcion} | `./src/skills/{rol}/` |\n")
    partes.append(_ENCABEZADO_FRONTERAS)
    for frontera in matriz():
        partes.append(
            f"| `{frontera.rol}` | `{frontera.dominio or '—'}` | "
            f"{'sí' if frontera.solo_lectura else 'no'} | "
            f"{_celdas(frontera.escribe_en)} | {_celdas(frontera.no_escribe_en)} | "
            f"{_celdas(frontera.nivel_2_en)} |\n"
        )
    return "".join(partes)


def _normalizar(texto: str) -> str:
    """Normaliza fin de linea (CRLF/LF) y salto final para comparar sin ruido."""
    return texto.replace("\r\n", "\n").rstrip("\n") + "\n"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Genera/verifica shared/REGISTRO_ROLES.md (SSOT).")
    parser.add_argument(
        "--check",
        action="store_true",
        help="No escribe; verifica que el archivo este actualizado (exit 2 si no).",
    )
    args = parser.parse_args(argv)

    contenido = render()
    if args.check:
        actual = _DESTINO.read_text(encoding="utf-8") if _DESTINO.exists() else ""
        if _normalizar(actual) != _normalizar(contenido):
            print(
                "REGISTRO_ROLES.md DESACTUALIZADO respecto al SSOT. "
                "Regenerar: python -m src.core.gen_registro_roles"
            )
            return 2
        print("REGISTRO_ROLES.md OK (coincide con el SSOT).")
        return 0

    _DESTINO.write_text(contenido, encoding="utf-8")
    print(f"Generado: {_DESTINO}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
