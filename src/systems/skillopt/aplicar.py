"""SkillOpt aplicar (S2.33): unico camino para aplicar una propuesta aprobada por Jeremy o Nexo.

Uso:
    python -m src.systems.skillopt.aplicar --propuesta shared/skillopt/propuestas/<dir> --aprobado-por Jeremy|Nexo

Sin `--aprobado-por` no hace nada. Nunca hace commit ni sella el SSOT.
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
    DIR_SKILLS,
    ErrorPropuesta,
    leer_aprobacion,
    leer_evaluacion,
    leer_rechazo,
    marcar_estado_resumen,
    normalizar_lf,
    resolver_rol_propuesta,
    sha256_texto,
    validar_skill_propuesto,
)
from src.systems.skillopt.lecciones import REVISORES_VALIDOS, ahora_lima_iso


def aplicar_propuesta(
    propuesta_dir: Path | str,
    *,
    aprobado_por: str | None,
    dir_skills: Path | None = None,
    ahora: datetime | None = None,
) -> dict:
    """Valida y aplica una propuesta aprobada por Jeremy o Nexo. No hace commit."""
    if not aprobado_por or aprobado_por not in REVISORES_VALIDOS:
        raise ErrorPropuesta(
            "Se requiere --aprobado-por Jeremy o --aprobado-por Nexo. No se aplico ningun cambio."
        )

    carpeta = Path(propuesta_dir)
    if not carpeta.is_dir():
        raise ErrorPropuesta(f"La carpeta de propuesta no existe: {carpeta}")

    propuesto_path = carpeta / "SKILL.propuesto.md"
    if not propuesto_path.is_file():
        raise ErrorPropuesta(f"Falta SKILL.propuesto.md en {carpeta}")

    ya_aprobada = leer_aprobacion(carpeta)
    if ya_aprobada is not None:
        raise ErrorPropuesta(
            f"La propuesta ya fue aprobada previamente por {ya_aprobada.get('aprobado_por')} "
            f"el {ya_aprobada.get('fecha_aprobacion')}."
        )

    ya_rechazada = leer_rechazo(carpeta)
    if ya_rechazada is not None:
        raise ErrorPropuesta(
            f"La propuesta fue rechazada previamente por {ya_rechazada.get('rechazado_por')} "
            f"el {ya_rechazada.get('fecha_rechazo')} ({ya_rechazada.get('motivo')}). "
            "No se puede aplicar."
        )

    evaluacion = leer_evaluacion(carpeta)
    rol = resolver_rol_propuesta(carpeta, evaluacion)
    rol_norm = roles_repo.normalizar_rol(rol)
    if rol_norm not in roles_repo.cargar_roles_operativos():
        raise ErrorPropuesta(f"Rol desconocido en la propuesta: {rol!r}")

    destino = Path(dir_skills or DIR_SKILLS) / rol_norm / "SKILL.md"
    if not destino.is_file():
        raise ErrorPropuesta(f"No existe el SKILL.md actual del rol: {destino}")

    skill_actual = normalizar_lf(destino.read_text(encoding="utf-8"))
    sha_base = (evaluacion or {}).get("sha256_skill_base")
    if not isinstance(sha_base, str) or not sha_base.strip():
        raise ErrorPropuesta(
            f"La propuesta en {carpeta} no incluye 'sha256_skill_base' en evaluacion.json "
            "(propuesta anterior o incompleta). Regenera la propuesta antes de aplicar; "
            "no se modifico nada."
        )
    sha_vigente = sha256_texto(skill_actual)
    if sha_vigente != sha_base:
        raise ErrorPropuesta(
            f"El SKILL.md vigente de {rol_norm!r} cambio desde que se genero la propuesta "
            f"(base {sha_base[:12]}, vigente {sha_vigente[:12]}). "
            "Genera una nueva propuesta antes de aplicar; no se modifico nada."
        )
    skill_propuesto = normalizar_lf(propuesto_path.read_text(encoding="utf-8"))

    errores = validar_skill_propuesto(skill_actual, skill_propuesto, rol_norm)
    if errores:
        raise ErrorPropuesta(
            "Validacion fallida antes de aplicar (no se modifico nada): " + "; ".join(errores)
        )

    destino.write_text(skill_propuesto, encoding="utf-8", newline="\n")

    fecha_iso = ahora_lima_iso(ahora)
    aprobacion = {
        "estado": "aprobada",
        "rol": rol_norm,
        "aprobado_por": aprobado_por,
        "fecha_aprobacion": fecha_iso,
        "destino": f"src/skills/{rol_norm}/SKILL.md",
    }
    (carpeta / "aprobacion.json").write_text(
        json.dumps(aprobacion, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    marcar_estado_resumen(
        carpeta / "resumen.md",
        f"- **Estado:** aprobada ({aprobado_por}, {fecha_iso})",
    )
    return aprobacion


def main(argv=None) -> int:
    habilitar_utf8()
    parser = argparse.ArgumentParser(
        prog="python -m src.systems.skillopt.aplicar",
        description="Aplica una propuesta SkillOpt previa aprobacion de Jeremy o Nexo (sin commit).",
    )
    parser.add_argument("--propuesta", required=True, help="Carpeta de la propuesta a aplicar.")
    parser.add_argument(
        "--aprobado-por",
        default=None,
        help="Obligatorio: Jeremy o Nexo. Sin esto no se aplica nada.",
    )
    parser.add_argument("--json", action="store_true", help="Salida JSON.")
    args = parser.parse_args(argv)

    try:
        resultado = aplicar_propuesta(args.propuesta, aprobado_por=args.aprobado_por)
    except (ErrorPropuesta, OSError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(resultado, ensure_ascii=False, indent=2))
    else:
        print(
            f"Aplicada propuesta para '{resultado['rol']}' en {resultado['destino']} "
            f"(aprobado por {resultado['aprobado_por']} el {resultado['fecha_aprobacion']}).\n"
            "No se realizo commit ni se toco el SSOT (MODELO REQUERIDO conservado). "
            "Si el SSOT cambiara en otra tarea, el sellado corresponde solo al arquitecto "
            "(python -m src.core.delegacion --agent arquitecto-ecosistema ...)."
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
