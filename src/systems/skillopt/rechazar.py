"""SkillOpt rechazar (S2.40): descarta/rechaza una propuesta pendiente sin tocar SKILL.md.

Uso:
    python -m src.systems.skillopt.rechazar --propuesta shared/skillopt/propuestas/<dir> --rechazado-por Jeremy|Nexo --motivo "..."

Exige revisor Jeremy o Nexo y motivo no vacio. Nunca modifica ningun SKILL.md ni hace commit.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

from src.core import roles_repo
from src.core.consola import habilitar_utf8
from src.systems.skillopt._validacion import (
    ErrorPropuesta,
    leer_aprobacion,
    leer_evaluacion,
    leer_rechazo,
    marcar_estado_resumen,
    resolver_rol_propuesta,
)
from src.systems.skillopt.lecciones import REVISORES_VALIDOS, ahora_lima_iso


def rechazar_propuesta(
    propuesta_dir: Path | str,
    *,
    rechazado_por: str | None,
    motivo: str | None,
    ahora: datetime | None = None,
) -> dict:
    """Registra el rechazo de una propuesta pendiente en `rechazo.json` y `resumen.md`."""
    if not rechazado_por or rechazado_por not in REVISORES_VALIDOS:
        raise ErrorPropuesta(
            "Se requiere --rechazado-por Jeremy o --rechazado-por Nexo. No se rechazo nada."
        )

    motivo_limpio = " ".join(str(motivo or "").split()).strip()
    if not motivo_limpio:
        raise ErrorPropuesta("Se requiere --motivo no vacio para rechazar la propuesta.")

    carpeta = Path(propuesta_dir)
    if not carpeta.is_dir():
        raise ErrorPropuesta(f"La carpeta de propuesta no existe: {carpeta}")

    if not (carpeta / "evaluacion.json").is_file() and not (carpeta / "SKILL.propuesto.md").is_file():
        raise ErrorPropuesta(f"La carpeta no contiene evaluacion.json ni SKILL.propuesto.md: {carpeta}")

    ya_aprobada = leer_aprobacion(carpeta)
    if ya_aprobada is not None:
        raise ErrorPropuesta(
            f"La propuesta ya fue aprobada previamente por {ya_aprobada.get('aprobado_por')} "
            f"el {ya_aprobada.get('fecha_aprobacion')}; no se puede rechazar."
        )

    ya_rechazada = leer_rechazo(carpeta)
    if ya_rechazada is not None:
        raise ErrorPropuesta(
            f"La propuesta ya fue rechazada previamente por {ya_rechazada.get('rechazado_por')} "
            f"el {ya_rechazada.get('fecha_rechazo')}."
        )

    evaluacion = leer_evaluacion(carpeta)
    rol = resolver_rol_propuesta(carpeta, evaluacion)
    rol_norm = roles_repo.normalizar_rol(rol)

    fecha_iso = ahora_lima_iso(ahora)
    rechazo = {
        "estado": "rechazada",
        "rol": rol_norm,
        "rechazado_por": rechazado_por,
        "fecha_rechazo": fecha_iso,
        "motivo": motivo_limpio,
    }
    (carpeta / "rechazo.json").write_text(
        json.dumps(rechazo, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    marcar_estado_resumen(
        carpeta / "resumen.md",
        f"- **Estado:** rechazada ({rechazado_por}, {fecha_iso}) — {motivo_limpio}",
    )
    return rechazo


def main(argv=None) -> int:
    habilitar_utf8()
    parser = argparse.ArgumentParser(
        prog="python -m src.systems.skillopt.rechazar",
        description="Rechaza/descarta una propuesta SkillOpt previa validacion de Jeremy o Nexo (sin tocar SKILL.md).",
    )
    parser.add_argument("--propuesta", required=True, help="Carpeta de la propuesta a rechazar.")
    parser.add_argument(
        "--rechazado-por",
        default=None,
        help="Obligatorio: Jeremy o Nexo. Sin esto no se modifica nada.",
    )
    parser.add_argument(
        "--motivo",
        default=None,
        help="Motivo obligatorio del rechazo/descarte.",
    )
    parser.add_argument("--json", action="store_true", help="Salida JSON.")
    args = parser.parse_args(argv)

    try:
        resultado = rechazar_propuesta(
            args.propuesta,
            rechazado_por=args.rechazado_por,
            motivo=args.motivo,
        )
    except (ErrorPropuesta, OSError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(resultado, ensure_ascii=False, indent=2))
    else:
        print(
            f"Rechazada propuesta para '{resultado['rol']}' "
            f"(por {resultado['rechazado_por']} el {resultado['fecha_rechazo']}): "
            f"{resultado['motivo']}. No se modifico ningun SKILL.md."
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
