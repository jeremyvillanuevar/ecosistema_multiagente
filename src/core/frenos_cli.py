"""Argumentos y avisos de los frenos del despacho (tiempo, costo e iteraciones).

Se extrajo de `delegacion` el 26-dic-2026 para devolver `delegacion.py` por debajo del limite de
500 lineas del repo, igual que `proceso_hijo` se extrajo de `runner`: la CLI conserva EXACTAMENTE
los mismos flags y el aviso de override sigue viviendo en la misma ruta de despacho.

Por que existe el aviso: `--max-iteraciones 90/110/45` se uso para apartarse del valor del rol sin
que quedara rastro en ningun lado, y el freno real del despacho terminaba siendo otro. Ahora, cuando
`--max-minutos` se aparta del valor del rol, queda un `logger.warning` con el valor pedido y el del
rol: el override se puede usar, pero nunca en silencio.

No lee `.env`, no lanza procesos y no escribe nada: solo construye argumentos y avisa.
"""

from __future__ import annotations

from src.core import presupuesto
from src.core.logging_config import get_logger

logger = get_logger("Delegacion")


def agregar_args_frenos(parser) -> None:
    """Agrega `--max-iteraciones` (red alta) y `--max-minutos` (freno primario) al parser.

    Un valor `<= 0` DESACTIVA el freno correspondiente; `None` (sin flag) toma el valor del rol.
    """
    parser.add_argument(
        "--max-iteraciones", type=int, default=None, metavar="N",
        help="Iteraciones maximas del arbol (<= 0 desactiva el freno)",
    )
    parser.add_argument(
        "--max-minutos", type=float, default=None, metavar="MIN",
        help=(
            "Minutos maximos del despacho (freno primario; default: por_rol.<rol>.max_minutos; "
            "<= 0 desactiva el freno)"
        ),
    )


def avisar_override_minutos(agent_id, valor, normalizar_rol) -> None:
    """`logger.warning` si `--max-minutos` se aparta del valor del rol (nunca en silencio).

    `normalizar_rol` se inyecta (es de `roles_repo`) para no duplicar la tabla de alias legados.
    Un `valor` None (flag ausente) no avisa: no hay override que revisar.
    """
    if valor is None:
        return
    del_rol = presupuesto.max_minutos(normalizar_rol(agent_id))
    if float(valor) != float(del_rol):
        logger.warning(
            f"--max-minutos {float(valor):g} se aparta del valor del rol "
            f"'{agent_id}' ({float(del_rol):g} min en config_presupuesto.json)"
        )
