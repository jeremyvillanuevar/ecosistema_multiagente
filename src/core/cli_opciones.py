"""Opciones de la CLI de despacho que NO son frenos ni enrutamiento (motor, llave y flujo).

Se extrajeron de `delegacion` el 26-dic-2026 por la misma razon que `frenos_cli`: la fachada CLI
resuelve opciones y delega, no acumula construccion de argumentos. El limite de 500 lineas
(`src/core/test_delegacion.py::test_ningun_modulo_del_despacho_supera_500_lineas`) marco el
sintoma: el refactor de otra sesion agrego modulos nuevos pero dejo el bloque de opciones dentro
de la fachada, que crecio a 507 lineas.

Reparto de responsabilidades de los argumentos:

- `frenos_cli.agregar_args_frenos`: tiempo e iteraciones (`--max-iteraciones`, `--max-minutos`).
- `agregar_args_flujo_costo`: el freno de costo ACUMULADO del flujo (`--tope-flujo-usd`), que no
  es por despacho (eso es `--tope-usd`, en la fachada).
- `agregar_args_motor`: seleccion de llave y de motor (`--proposito`, `--bolsa`, `--modelo`,
  `--politica`), que solo elige con QUE se ejecuta, no COMO se despacha.

No lee `.env`, no lanza procesos y no escribe nada: solo agrega argumentos a un parser.
"""

from __future__ import annotations

from src.core import llaves_proposito


def agregar_args_flujo_costo(parser) -> None:
    """Agrega `--tope-flujo-usd`: tope acumulado del flujo (rc 4 si ya lo agoto)."""
    parser.add_argument(
        "--tope-flujo-usd", type=float, default=None, metavar="USD", help="Tope acumulado del flujo"
    )


def agregar_args_motor(parser) -> None:
    """Agrega las opciones de llave (`--proposito`) y de bolsa/motor (`--bolsa`, `--modelo`, `--politica`)."""
    parser.add_argument(
        "--proposito",
        default=None,
        metavar="NOMBRE",
        help=(
            "Proposito de llave de OpenRouter (config_llaves.json): 'diario' (perfil por defecto, "
            f"sin cambios) o 'pruebas-juez' (llave de evals/juez). Default: ${llaves_proposito.ENV_PROPOSITO} "
            "heredada o 'diario'"
        ),
    )
    parser.add_argument("--bolsa", default=None, metavar="ID", help="Bolsa de motor/cuota a usar (override).")
    parser.add_argument("--modelo", default=None, metavar="SLUG", help="Slug de modelo dentro de la bolsa.")
    parser.add_argument(
        "--politica", default=None, choices=("cascada", "solo-bolsa", "openrouter"),
        help="Politica de seleccion de bolsa/motor.",
    )
    parser.add_argument(
        "--motivo-override",
        default=None,
        metavar="MOTIVO",
        help=(
            "Motivo aprobado (>= 5 caracteres) requerido para overrides que arrancan en "
            "Cline/OpenRouter (o define ECOSISTEMA_MOTIVO_OVERRIDE)."
        ),
    )
