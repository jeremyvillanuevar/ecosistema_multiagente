"""Pausa por EMPATE de ruteo: se PREGUNTA el rol, no se adivina.

Decision del 26-dic-2026 (despacho `2b60d2dd`, 11:33 hora de Lima). El dictado genealogico de
Jeremy ("Para inscribir en genealogia: ...") dejo al enrutador con dos roles a 2.6% de distancia
(`admin-genealogia` 0.2659 vs `consulta-genealogia` 0.2592, ratio 1.03x frente al 1.15x exigido).
`aviso_fallback` existia, pero era un aviso POSTERIOR: el rol de respaldo ya estaba corriendo en
un dominio que no le corresponde cuando el usuario se enteraba, y el despacho termino en
`muerte_silenciosa_sin_done` (10 iteraciones, 183k tokens, costo no contabilizado).

Este modulo concentra la politica en un solo lugar para que las DOS vias de despacho (CLI
`delegacion --auto` y el servidor MCP `despachar_y_esperar`) no puedan divergir: si el ruteo
empata, no se lanza nada y se devuelve la pregunta al usuario con la propuesta del top-1.

Segundo motivo de pausa (misma decision, 26-dic-2026): el top-1 es un rol de SOLO LECTURA y hay
otro rol con escritura por encima del umbral. Ahi la propuesta que se devuelve NO es el top-1
(seria mandar una orden de escritura a un rol que no escribe): es el rol con escritura
(`Decision.propuesta`).
"""

from __future__ import annotations

import json
import sys

from src.core.enrutador import Decision, cargar_registro, parametros

# Texto del siguiente paso que se le muestra al orquestador (no ejecuta nada por su cuenta).
SIGUIENTE_PASO_CLI = (
    'python -m src.core.delegacion --agent <rol validado> --task "<la misma consulta>" '
    "--detach --espera 18"
)
SIGUIENTE_PASO_MCP = (
    "despachar_y_esperar con el rol validado por el usuario (parametro 'agent')"
)


def pregunta(decision: Decision, ratio: float | None = None) -> str:
    """Pregunta en lenguaje natural para que el orquestador la muestre al usuario."""
    if ratio is None:
        ratio = parametros(cargar_registro())["ratio"]
    rol_a, s_a = decision.ranking[0]
    rol_b, s_b = decision.ranking[1] if len(decision.ranking) > 1 else ("(sin segundo)", 0.0)
    propuesta = decision.propuesta or rol_a
    if decision.propuesta and decision.propuesta != rol_a:
        # Caso de CAPACIDAD: el top-1 no escribe. La propuesta NO es el top-1.
        return (
            f"El ruteo apunta a '{rol_a}' ({s_a:.3f}), que es un rol de SOLO LECTURA, y "
            f"'{decision.propuesta}' (con escritura) tambien supera el umbral "
            f"(segundo candidato: '{rol_b}' {s_b:.3f}). Para no mandar una orden de escritura a "
            f"un rol que no escribe, no se despacho nada. Propuesta: '{propuesta}'. "
            f"¿Confirmas '{propuesta}' o prefieres otro rol?"
        )
    margen = (s_a / s_b) if s_b else float("inf")
    return (
        f"El ruteo quedo EMPATADO: '{rol_a}' ({s_a:.3f}) y '{rol_b}' ({s_b:.3f}) estan a "
        f"{margen:.2f}x, por debajo del margen exigido {ratio:.2f}x. "
        f"Propuesta: despachar a '{propuesta}'. ¿Confirmas '{propuesta}' o prefieres otro rol?"
    )


def payload_pausa(decision: Decision, *, siguiente_paso: str = SIGUIENTE_PASO_CLI) -> dict:
    """Cuerpo JSON de la pausa (misma forma en la CLI y en el MCP)."""
    return {
        "requiere_validacion_usuario": True,
        "despacho": "omitido_por_validacion",
        "pregunta": pregunta(decision),
        "propuesta": decision.propuesta or decision.ranking[0][0],
        "siguiente_paso": siguiente_paso,
        "enrutamiento": decision.a_dict(),
    }


def anunciar(decision: Decision) -> None:
    """Aviso para el orquestador (stderr), en lugar del aviso de fallback."""
    print("VALIDACION REQUERIDA: " + pregunta(decision), file=sys.stderr)


def imprimir_pausa(decision: Decision, *, siguiente_paso: str = SIGUIENTE_PASO_CLI) -> None:
    """Imprime el JSON de la pausa en stdout (contrato de la CLI)."""
    print(
        json.dumps(
            payload_pausa(decision, siguiente_paso=siguiente_paso),
            ensure_ascii=False,
            indent=2,
        )
    )
