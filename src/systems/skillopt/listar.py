"""SkillOpt listar (S2.33): lista propuestas generadas y su estado.

Uso:
    python -m src.systems.skillopt.listar
    python -m src.systems.skillopt.listar --estado pendiente|aprobada|rechazada --json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from src.core.consola import habilitar_utf8
from src.systems.skillopt._validacion import (
    DIR_PROPUESTAS,
    leer_aprobacion,
    leer_rechazo,
)


def listar_propuestas(
    *,
    dir_propuestas: Path | None = None,
    estado: str | None = None,
) -> list[dict]:
    """Devuelve las propuestas en `shared/skillopt/propuestas/` con su estado y metricas."""
    base = Path(dir_propuestas or DIR_PROPUESTAS)
    if not base.exists():
        return []
    salida: list[dict] = []
    for carpeta in sorted(p for p in base.iterdir() if p.is_dir()):
        ev_path = carpeta / "evaluacion.json"
        if not ev_path.exists() and not (carpeta / "SKILL.propuesto.md").exists():
            continue
        ev: dict = {}
        if ev_path.exists():
            try:
                ev = json.loads(ev_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                ev = {}
        aprob = leer_aprobacion(carpeta)
        rechazo = leer_rechazo(carpeta) if not aprob else None
        if aprob:
            estado_actual = "aprobada"
        elif rechazo:
            estado_actual = "rechazada"
        else:
            estado_actual = "pendiente"
        if estado is not None and estado_actual != estado:
            continue
        res = ev.get("resumen") or {}
        salida.append(
            {
                "nombre": carpeta.name,
                "ruta": str(carpeta),
                "rol": ev.get("rol") or (aprob or {}).get("rol") or (rechazo or {}).get("rol"),
                "fecha": ev.get("fecha"),
                "estado": estado_actual,
                "aprobado_por": (aprob or {}).get("aprobado_por"),
                "fecha_aprobacion": (aprob or {}).get("fecha_aprobacion"),
                "rechazado_por": (rechazo or {}).get("rechazado_por"),
                "fecha_rechazo": (rechazo or {}).get("fecha_rechazo"),
                "motivo_rechazo": (rechazo or {}).get("motivo"),
                "modelo_agy": ev.get("modelo_agy"),
                "recomendacion": ev.get("recomendacion"),
                "puntaje_antes": res.get("puntaje_medio_antes"),
                "puntaje_despues": res.get("puntaje_medio_despues"),
                "costo_total_usd": res.get("costo_total_usd", 0.0),
            }
        )
    return salida


def _formatear(propuestas: list[dict]) -> str:
    if not propuestas:
        return "(sin propuestas de SkillOpt)"
    lineas = []
    for p in propuestas:
        if p["estado"] == "aprobada":
            detalle = f" por {p['aprobado_por']} ({p['fecha_aprobacion']})"
        elif p["estado"] == "rechazada":
            motivo = f": {p['motivo_rechazo']}" if p.get("motivo_rechazo") else ""
            detalle = f" por {p['rechazado_por']} ({p['fecha_rechazo']}){motivo}"
        else:
            detalle = ""
        notas = (
            f"{p['puntaje_antes']} -> {p['puntaje_despues']}"
            if p["puntaje_antes"] is not None or p["puntaje_despues"] is not None
            else "sin evaluar"
        )
        lineas.append(
            f"{p['nombre']} | rol={p['rol'] or '?'} | estado={p['estado']}{detalle} | "
            f"puntaje={notas} | US$ {float(p['costo_total_usd'] or 0.0):.4f}"
        )
    return "\n".join(lineas)


def main(argv=None) -> int:
    habilitar_utf8()
    parser = argparse.ArgumentParser(
        prog="python -m src.systems.skillopt.listar",
        description="Lista las propuestas de mejora de SkillOpt y su estado.",
    )
    parser.add_argument(
        "--estado",
        default=None,
        choices=("pendiente", "aprobada", "rechazada"),
        help="Filtrar por estado.",
    )
    parser.add_argument("--dir", default=None, help="Carpeta alternativa de propuestas.")
    parser.add_argument("--json", action="store_true", help="Salida JSON.")
    args = parser.parse_args(argv)

    propuestas = listar_propuestas(
        dir_propuestas=Path(args.dir) if args.dir else None,
        estado=args.estado,
    )
    if args.json:
        print(json.dumps(propuestas, ensure_ascii=False, indent=2))
    else:
        print(_formatear(propuestas))
    return 0


if __name__ == "__main__":
    sys.exit(main())
