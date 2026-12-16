"""Lector y validador de precios declarados en el SSOT (F6, P4).

Lee el bloque opcional ``_precios_modelos`` de ``src/core/config_roles_modelos.json``.
Funciona antes de que el SSOT incluya precios (devuelve catalogo vacio y ``--check``
informa "sin precios en el SSOT" con exit 0) y despues de su sellado (valida que cada
modelo usado por algun rol o tier tenga tarifa no negativa, fuente, fecha y bandera
``verificado`` booleana, saliendo con exit 2 ante cualquier invalidez).

Este modulo es informativo y de estimacion: el costo real del ledger y del control de
presupuesto sigue saliendo exclusivamente de ``usage`` (nunca se sustituye por tarifas).

Uso:
    python -m src.core.precios_ssot --listar
    python -m src.core.precios_ssot --check
"""

from __future__ import annotations

import argparse
import datetime
import json
import math
import re
import sys
from pathlib import Path
from typing import Any

from src.core.consola import habilitar_utf8

_ROOT = Path(__file__).resolve().parents[2]
RUTA_SSOT = _ROOT / "src" / "core" / "config_roles_modelos.json"

CLAVE_PRECIOS = "_precios_modelos"
CAMPOS_TARIFA = ("input", "cache", "output")
SIN_PRECIOS_MSG = "sin precios en el SSOT"

_PATRON_FECHA = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _es_numero_valido(valor: Any) -> bool:
    """True si ``valor`` es int/float finito (excluye bool) y >= 0."""
    if isinstance(valor, bool) or not isinstance(valor, (int, float)):
        return False
    return math.isfinite(valor) and valor >= 0


def _fecha_valida(valor: Any) -> bool:
    if not isinstance(valor, str) or not _PATRON_FECHA.fullmatch(valor):
        return False
    try:
        datetime.date(int(valor[:4]), int(valor[5:7]), int(valor[8:10]))
    except ValueError:
        return False
    return True


def _cargar_ssot(ruta_ssot: Path | str | None = None, ssot: dict | None = None) -> dict:
    if ssot is not None:
        return ssot
    ruta = Path(ruta_ssot) if ruta_ssot is not None else RUTA_SSOT
    return json.loads(ruta.read_text(encoding="utf-8"))


def _modelos_usados_ssot(ssot: dict) -> dict[str, set[str]]:
    """Devuelve {model: {provider, ...}} para todos los roles y tiers del SSOT."""
    usados: dict[str, set[str]] = {}
    for seccion in ("roles", "_tiers"):
        bloque = ssot.get(seccion)
        if not isinstance(bloque, dict):
            continue
        for dato in bloque.values():
            if not isinstance(dato, dict):
                continue
            model = dato.get("model")
            provider = dato.get("provider")
            if isinstance(model, str) and model.strip():
                usados.setdefault(model, set())
                if isinstance(provider, str) and provider.strip():
                    usados[model].add(provider)
    return usados


def _validar_tarifa(tarifa: Any, etiqueta: str) -> list[str]:
    if not isinstance(tarifa, dict):
        return [f"{etiqueta} debe ser un objeto con {', '.join(CAMPOS_TARIFA)}"]
    errores: list[str] = []
    for campo in CAMPOS_TARIFA:
        if campo not in tarifa:
            errores.append(f"{etiqueta} sin campo '{campo}'")
        elif not _es_numero_valido(tarifa[campo]):
            errores.append(f"{etiqueta}.{campo} debe ser un numero >= 0 (recibido: {tarifa[campo]!r})")
    return errores


def validar_precios(
    ruta_ssot: Path | str | None = None,
    *,
    ssot: dict | None = None,
) -> tuple[bool, dict[str, Any]]:
    """Valida el bloque ``_precios_modelos`` del SSOT.

    Devuelve ``(ok, detalle)``. Si el bloque no existe todavia, ``ok=True`` con
    ``estado="sin_precios"`` para no romper antes del sellado del SSOT.
    """
    datos = _cargar_ssot(ruta_ssot, ssot)
    if CLAVE_PRECIOS not in datos:
        return True, {
            "ok": True,
            "estado": "sin_precios",
            "mensaje": SIN_PRECIOS_MSG,
            "modelos": [],
            "errores": [],
        }

    bloque = datos[CLAVE_PRECIOS]
    if not isinstance(bloque, dict):
        return False, {
            "ok": False,
            "estado": "invalido",
            "mensaje": f"{CLAVE_PRECIOS} invalido",
            "modelos": [],
            "errores": [f"{CLAVE_PRECIOS} debe ser un objeto JSON"],
        }

    errores: list[str] = []
    usados = _modelos_usados_ssot(datos)

    for model in sorted(usados):
        if model not in bloque:
            errores.append(f"modelo usado en el SSOT sin precio declarado: {model}")

    for model, entrada in bloque.items():
        if not isinstance(model, str) or not model.strip():
            errores.append("clave de modelo vacia en _precios_modelos")
            continue
        if not isinstance(entrada, dict):
            errores.append(f"{model}: la entrada debe ser un objeto")
            continue

        provider = entrada.get("provider")
        if not isinstance(provider, str) or not provider.strip():
            errores.append(f"{model}: falta 'provider' o esta vacio")
        elif model in usados and usados[model] and provider not in usados[model]:
            esperados = ", ".join(sorted(usados[model]))
            errores.append(f"{model}: provider={provider!r} no coincide con el SSOT ({esperados})")

        if "usd_por_millon" not in entrada:
            errores.append(f"{model}: falta 'usd_por_millon'")
        else:
            errores.extend(_validar_tarifa(entrada["usd_por_millon"], f"{model}.usd_por_millon"))

        if "usd_por_millon_valle" in entrada and entrada["usd_por_millon_valle"] is not None:
            errores.extend(
                _validar_tarifa(entrada["usd_por_millon_valle"], f"{model}.usd_por_millon_valle")
            )

        fuente = entrada.get("fuente")
        if not isinstance(fuente, str) or not fuente.strip():
            errores.append(f"{model}: falta 'fuente' o esta vacia")

        fecha = entrada.get("fecha_verificacion")
        if not _fecha_valida(fecha):
            errores.append(
                f"{model}: 'fecha_verificacion' invalida ({fecha!r}; se espera AAAA-MM-DD)"
            )

        verificado = entrada.get("verificado")
        if not isinstance(verificado, bool):
            errores.append(f"{model}: 'verificado' debe ser booleano (true/false)")

        if "nota" in entrada and entrada["nota"] is not None and not isinstance(entrada["nota"], str):
            errores.append(f"{model}: 'nota' debe ser texto")

    ok = not errores
    return ok, {
        "ok": ok,
        "estado": "valido" if ok else "invalido",
        "mensaje": (
            f"Precios SSOT OK ({len(bloque)} modelo(s))."
            if ok
            else f"{len(errores)} error(es) en {CLAVE_PRECIOS}"
        ),
        "modelos": sorted(bloque),
        "errores": errores,
    }


def cargar_precios(
    ruta_ssot: Path | str | None = None,
    *,
    ssot: dict | None = None,
) -> dict[str, dict[str, Any]]:
    """Devuelve el mapa ``{model: entrada}`` de ``_precios_modelos``, o ``{}`` si aun no existe."""
    datos = _cargar_ssot(ruta_ssot, ssot)
    bloque = datos.get(CLAVE_PRECIOS)
    if bloque is None:
        return {}
    if not isinstance(bloque, dict):
        raise TypeError(f"{CLAVE_PRECIOS} debe ser un objeto JSON")
    return dict(bloque)


def precio_modelo(
    model: str,
    *,
    valle: bool = False,
    ruta_ssot: Path | str | None = None,
    ssot: dict | None = None,
) -> dict[str, Any] | None:
    """Devuelve la entrada de precio del modelo desde el SSOT, o ``None`` si no existe.

    Si ``valle=True`` y el modelo declara ``usd_por_millon_valle`` (caso ``deepseek-flash``),
    la copia devuelta expone esa tarifa en ``usd_por_millon``.
    """
    entrada = cargar_precios(ruta_ssot, ssot=ssot).get(model)
    if not isinstance(entrada, dict):
        return None
    if valle and isinstance(entrada.get("usd_por_millon_valle"), dict):
        return {**entrada, "usd_por_millon": dict(entrada["usd_por_millon_valle"])}
    return dict(entrada)


def costo_estimado(
    model: str,
    tokens_input: float = 0,
    tokens_cache: float = 0,
    tokens_output: float = 0,
    *,
    valle: bool = False,
    ruta_ssot: Path | str | None = None,
    ssot: dict | None = None,
) -> float | None:
    """Calcula el costo estimado en USD para un volumen de tokens, o ``None`` si no hay precio."""
    for nombre, cantidad in (
        ("tokens_input", tokens_input),
        ("tokens_cache", tokens_cache),
        ("tokens_output", tokens_output),
    ):
        if isinstance(cantidad, bool) or not isinstance(cantidad, (int, float)) or cantidad < 0:
            raise ValueError(f"{nombre} debe ser un numero >= 0 (recibido: {cantidad!r})")

    entrada = precio_modelo(model, valle=valle, ruta_ssot=ruta_ssot, ssot=ssot)
    if entrada is None:
        return None
    tarifa = entrada.get("usd_por_millon")
    if not isinstance(tarifa, dict):
        return None
    return (
        tokens_input * float(tarifa["input"])
        + tokens_cache * float(tarifa["cache"])
        + tokens_output * float(tarifa["output"])
    ) / 1_000_000.0


def _formato_tarifa(tarifa: dict[str, Any]) -> str:
    return (
        f"in={tarifa.get('input')} cache={tarifa.get('cache')} out={tarifa.get('output')} USD/1M"
    )


def _main(argv: list[str] | None = None) -> int:
    habilitar_utf8()

    parser = argparse.ArgumentParser(
        description="Lector y validador de precios de modelos del SSOT."
    )
    grupo = parser.add_mutually_exclusive_group(required=True)
    grupo.add_argument(
        "--listar",
        action="store_true",
        help="Lista los precios declarados en _precios_modelos.",
    )
    grupo.add_argument(
        "--check",
        action="store_true",
        help="Valida _precios_modelos (exit 0 si valido o sin bloque; exit 2 si invalido).",
    )
    args = parser.parse_args(argv)

    if args.check:
        ok, detalle = validar_precios()
        print(detalle["mensaje"])
        for error in detalle["errores"]:
            print(f" - {error}")
        return 0 if ok else 2

    precios = cargar_precios()
    if not precios:
        print(SIN_PRECIOS_MSG)
        return 0

    for model in sorted(precios):
        entrada = precios[model]
        estado = "verificado" if entrada.get("verificado") else "no verificado"
        linea = (
            f"{model} [{entrada.get('provider', '?')}] "
            f"{_formato_tarifa(entrada.get('usd_por_millon', {}))} "
            f"({estado}, {entrada.get('fecha_verificacion', '?')})"
        )
        if isinstance(entrada.get("usd_por_millon_valle"), dict):
            linea += f" | valle: {_formato_tarifa(entrada['usd_por_millon_valle'])}"
        print(linea)
    return 0


if __name__ == "__main__":
    sys.exit(_main())
