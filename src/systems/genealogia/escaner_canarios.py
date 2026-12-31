"""Escáner de canarios y patrones prohibidos sobre artefactos JSON exportados.

Recorre recursivamente claves y valores buscando tokens canario configurables
y patrones genéricos sensibles (rutas personales con ``Mi unidad``, rutas de
perfil de usuario de Windows y marcadores ``RESN privacy``).

Nunca imprime el valor completo encontrado: informa solo la ruta JSON y el
tipo de hallazgo.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

PATRONES_PROHIBIDOS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("ruta_mi_unidad", re.compile(r"[A-Za-z]:[\\/]+Mi\s+unidad\b", re.IGNORECASE)),
    ("ruta_perfil_windows", re.compile(r"[A-Za-z]:[\\/]+Users[\\/]+", re.IGNORECASE)),
    ("marcador_resn_privacy", re.compile(r"\bRESN\s+privacy\b", re.IGNORECASE)),
)


@dataclass(frozen=True)
class HallazgoCanario:
    ruta_json: str
    tipo: str
    ubicacion: str  # "clave" o "valor"


def _normalizar_canarios(canarios: Iterable[str] | None) -> list[str]:
    if not canarios:
        return []
    limpios: list[str] = []
    for token in canarios:
        t = token.strip()
        if t:
            limpios.append(t)
    return limpios


def _revisar_texto(
    texto: str,
    ruta_json: str,
    ubicacion: str,
    canarios: Sequence[str],
    hallazgos: list[HallazgoCanario],
) -> None:
    texto_lower = texto.lower()
    for token in canarios:
        if token.lower() in texto_lower:
            hallazgos.append(HallazgoCanario(ruta_json=ruta_json, tipo="canario", ubicacion=ubicacion))

    for nombre, patron in PATRONES_PROHIBIDOS:
        if patron.search(texto):
            hallazgos.append(HallazgoCanario(ruta_json=ruta_json, tipo=nombre, ubicacion=ubicacion))


def _recorrer(
    nodo: Any,
    ruta_json: str,
    canarios: Sequence[str],
    hallazgos: list[HallazgoCanario],
) -> None:
    if isinstance(nodo, dict):
        for clave, valor in nodo.items():
            clave_str = str(clave)
            ruta_clave = f"{ruta_json}.{clave_str}" if ruta_json else clave_str
            _revisar_texto(clave_str, ruta_clave, "clave", canarios, hallazgos)
            _recorrer(valor, ruta_clave, canarios, hallazgos)
    elif isinstance(nodo, list):
        for idx, item in enumerate(nodo):
            ruta_item = f"{ruta_json}[{idx}]"
            _recorrer(item, ruta_item, canarios, hallazgos)
    elif isinstance(nodo, str):
        _revisar_texto(nodo, ruta_json or "$", "valor", canarios, hallazgos)


def escanear_objeto(
    datos: Any,
    canarios: Iterable[str] | None = None,
) -> list[HallazgoCanario]:
    """Escanea una estructura Python ya deserializada desde JSON."""
    hallazgos: list[HallazgoCanario] = []
    _recorrer(datos, "$", _normalizar_canarios(canarios), hallazgos)
    return hallazgos


def escanear_texto_json(
    texto_json: str,
    canarios: Iterable[str] | None = None,
) -> list[HallazgoCanario]:
    """Escanea un texto JSON buscando canarios y patrones prohibidos."""
    datos = json.loads(texto_json)
    return escanear_objeto(datos, canarios=canarios)


def escanear_archivo_json(
    ruta: Path | str,
    canarios: Iterable[str] | None = None,
) -> list[HallazgoCanario]:
    """Escanea un archivo JSON en disco."""
    contenido = Path(ruta).read_text(encoding="utf-8")
    return escanear_texto_json(contenido, canarios=canarios)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Escanea un artefacto JSON en busca de tokens canario y patrones prohibidos.",
    )
    parser.add_argument("--json", dest="ruta_json", required=True, help="Ruta al archivo JSON exportado.")
    parser.add_argument(
        "--canario",
        dest="canarios",
        action="append",
        default=[],
        help="Token canario a buscar (puede repetirse).",
    )
    args = parser.parse_args(argv)

    try:
        hallazgos = escanear_archivo_json(args.ruta_json, canarios=args.canarios)
    except (OSError, json.JSONDecodeError) as exc:
        print(f"ERROR: no se pudo leer/parsear JSON ({type(exc).__name__})", file=sys.stderr)
        return 2

    if hallazgos:
        for h in hallazgos:
            print(f"HALLAZGO tipo={h.tipo} ubicacion={h.ubicacion} ruta={h.ruta_json}")
        return 1

    print("OK: sin hallazgos de canarios ni patrones prohibidos")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
