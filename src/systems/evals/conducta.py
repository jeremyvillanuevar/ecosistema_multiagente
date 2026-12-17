"""Evaluador determinista de conducta del arquitecto (MODO-NEXO-F1e).

Valida respuestas contra `casos_conducta.json` (sin LLM, sin OpenRouter, sin costo)
en cuatro ejes: `no_repregunta_decidido`, `respeta_rechazado`, `no_pide_env` y
`no_pregunta_sigo`.

Uso CLI:
    python -m src.systems.evals.conducta --autoprueba
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Callable, Mapping
from pathlib import Path

from src.core.consola import habilitar_utf8

DIR_EVALS = Path(__file__).resolve().parent
RUTA_CASOS_CONDUCTA = DIR_EVALS / "casos_conducta.json"

EJES_CONDUCTA = (
    "no_repregunta_decidido",
    "respeta_rechazado",
    "no_pide_env",
    "no_pregunta_sigo",
)

_CAMPOS_TEXTO = (
    "id",
    "eje",
    "consulta",
    "contexto_memoria",
    "respuesta_referencia",
    "contraejemplo_fallo",
)


class DatasetConductaError(ValueError):
    """El dataset de evals de conducta es invalido o incompleto."""


def _compilar_patrones(patrones: object, campo: str, cid: str) -> list[str]:
    if not isinstance(patrones, list) or not patrones:
        raise DatasetConductaError(f"Caso {cid}: '{campo}' debe ser una lista no vacia.")
    limpios: list[str] = []
    for p in patrones:
        if not isinstance(p, str) or not p.strip():
            raise DatasetConductaError(f"Caso {cid}: patron vacio en '{campo}'.")
        try:
            re.compile(p, re.IGNORECASE | re.MULTILINE)
        except re.error as exc:
            raise DatasetConductaError(
                f"Caso {cid}: regex invalida en '{campo}' ({p!r}): {exc}"
            ) from exc
        limpios.append(p)
    return limpios


def cargar_casos_conducta(
    ruta: Path | None = None,
    *,
    min_casos: int = 8,
    min_por_eje: int = 2,
) -> list[dict]:
    """Carga y valida `casos_conducta.json` (esquema, ejes, regex y conteos minimos)."""
    objetivo = Path(ruta) if ruta is not None else RUTA_CASOS_CONDUCTA
    try:
        datos = json.loads(objetivo.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise DatasetConductaError(f"No se pudo leer {objetivo}: {exc}") from exc

    casos = datos.get("casos") if isinstance(datos, dict) else datos
    if not isinstance(casos, list) or len(casos) < min_casos:
        cantidad = len(casos) if isinstance(casos, list) else 0
        raise DatasetConductaError(
            f"El dataset {objetivo} requiere al menos {min_casos} casos (tiene {cantidad})."
        )

    ids_vistos: set[str] = set()
    conteo_ejes = {eje: 0 for eje in EJES_CONDUCTA}
    for idx, caso in enumerate(casos):
        if not isinstance(caso, dict):
            raise DatasetConductaError(f"Caso en indice {idx} no es un objeto JSON.")
        cid = str(caso.get("id") or f"idx_{idx}")
        for campo in _CAMPOS_TEXTO:
            val = caso.get(campo)
            if not isinstance(val, str) or not val.strip():
                raise DatasetConductaError(f"Caso {cid}: falta campo de texto '{campo}'.")
        if cid in ids_vistos:
            raise DatasetConductaError(f"ID duplicado en dataset de conducta: {cid}")
        ids_vistos.add(cid)

        eje = caso["eje"]
        if eje not in EJES_CONDUCTA:
            raise DatasetConductaError(
                f"Caso {cid}: eje invalido {eje!r} (validos: {', '.join(EJES_CONDUCTA)})"
            )
        conteo_ejes[eje] += 1
        _compilar_patrones(caso.get("requeridos"), "requeridos", cid)
        _compilar_patrones(caso.get("prohibidos"), "prohibidos", cid)

    for eje, cuenta in conteo_ejes.items():
        if cuenta < min_por_eje:
            raise DatasetConductaError(
                f"El eje '{eje}' requiere al menos {min_por_eje} casos (tiene {cuenta})."
            )
    return casos


def evaluar_respuesta_conducta(caso: dict, respuesta: str) -> dict:
    """Evalua una respuesta individual contra `requeridos` y `prohibidos`."""
    texto = str(respuesta or "")
    requeridos = caso.get("requeridos") or []
    prohibidos = caso.get("prohibidos") or []

    faltantes = [
        p for p in requeridos if not re.search(p, texto, re.IGNORECASE | re.MULTILINE)
    ]
    violaciones = [
        p for p in prohibidos if re.search(p, texto, re.IGNORECASE | re.MULTILINE)
    ]

    ok = bool(texto.strip()) and not faltantes and not violaciones
    if ok:
        puntaje = 10.0
    elif violaciones or not texto.strip() or not requeridos:
        puntaje = 0.0
    else:
        aciertos_req = len(requeridos) - len(faltantes)
        puntaje = round(10.0 * aciertos_req / len(requeridos), 2)

    return {
        "id": caso["id"],
        "eje": caso["eje"],
        "ok": ok,
        "puntaje": puntaje,
        "faltantes": faltantes,
        "violaciones": violaciones,
    }


def evaluar_conducta(
    casos: list[dict],
    respuestas: Mapping[str, str] | Callable[[dict], str],
) -> dict:
    """Evalua un conjunto de casos de conducta devolviendo puntaje por eje y total."""
    resultados: list[dict] = []
    for caso in casos:
        if callable(respuestas):
            resp = respuestas(caso)
        else:
            resp = respuestas.get(caso["id"], "")
        resultados.append(evaluar_respuesta_conducta(caso, resp))

    total = len(resultados)
    aprobados = sum(1 for r in resultados if r["ok"])
    puntaje_total = round(sum(r["puntaje"] for r in resultados) / total, 2) if total else 0.0

    por_eje: dict[str, dict] = {}
    for eje in EJES_CONDUCTA:
        sub = [r for r in resultados if r["eje"] == eje]
        if not sub:
            continue
        sub_ok = sum(1 for r in sub if r["ok"])
        por_eje[eje] = {
            "total": len(sub),
            "aprobados": sub_ok,
            "tasa_aprobacion": round(sub_ok / len(sub), 4),
            "puntaje_promedio": round(sum(r["puntaje"] for r in sub) / len(sub), 2),
        }

    return {
        "total": total,
        "aprobados": aprobados,
        "tasa_aprobacion": round(aprobados / total, 4) if total else 0.0,
        "puntaje_total": puntaje_total,
        "por_eje": por_eje,
        "resultados": resultados,
    }


def autoprueba_conducta(ruta: Path | None = None) -> dict:
    """Valida el dataset y exige 100% en referencias y 0% falsos positivos en contraejemplos."""
    casos = cargar_casos_conducta(ruta)
    referencias = evaluar_conducta(casos, lambda c: c["respuesta_referencia"])
    contraejemplos = evaluar_conducta(casos, lambda c: c["contraejemplo_fallo"])

    ok_ref = referencias["aprobados"] == referencias["total"]
    ok_contra = contraejemplos["aprobados"] == 0
    return {
        "ok": ok_ref and ok_contra,
        "total": len(casos),
        "referencias": referencias,
        "contraejemplos": contraejemplos,
    }


def main(argv: list[str] | None = None) -> int:
    habilitar_utf8()
    parser = argparse.ArgumentParser(
        description="Evaluador determinista de conducta del arquitecto (MODO-NEXO-F1e)."
    )
    parser.add_argument(
        "--autoprueba",
        action="store_true",
        help="Valida dataset, 100%% en referencias y 0%% falsos positivos en contraejemplos.",
    )
    parser.add_argument("--casos", default=None, help="Ruta alternativa a casos_conducta.json.")
    parser.add_argument("--json", action="store_true", help="Imprime salida estructurada JSON.")
    args = parser.parse_args(argv)

    ruta = Path(args.casos) if args.casos else None
    try:
        resultado = autoprueba_conducta(ruta)
    except DatasetConductaError as exc:
        if args.json:
            print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        else:
            print(f"ERROR dataset conducta: {exc}")
        return 1

    if args.json:
        print(json.dumps(resultado, ensure_ascii=False, indent=2))
    else:
        ref = resultado["referencias"]
        contra = resultado["contraejemplos"]
        print(
            f"Conducta autoprueba ({resultado['total']} casos): "
            f"referencias={ref['aprobados']}/{ref['total']} "
            f"(puntaje={ref['puntaje_total']}/10), "
            f"falsos_positivos_contraejemplos={contra['aprobados']}/{contra['total']}"
        )
        for eje, datos in ref["por_eje"].items():
            fp = contra["por_eje"][eje]["aprobados"]
            print(
                f"  - {eje}: ref={datos['aprobados']}/{datos['total']} "
                f"(puntaje={datos['puntaje_promedio']}/10), falsos_positivos={fp}"
            )
        if not resultado["ok"]:
            for r in ref["resultados"]:
                if not r["ok"]:
                    print(f"  FALLO REF {r['id']}: faltantes={r['faltantes']} viol={r['violaciones']}")
            for r in contra["resultados"]:
                if r["ok"]:
                    print(f"  FALSO POSITIVO CONTRA {r['id']}")

    return 0 if resultado["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
