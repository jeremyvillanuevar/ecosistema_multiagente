"""Manifiesto determinista para exportaciones genealógicas.

Calcula hashes del GEDCOM fuente y del JSON exportado serializado de forma
canónica, junto con conteos de personas, familias, eventos por tipo y
personas marcadas privadas por la regla D1. Sin timestamps ni rutas absolutas.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from pathlib import Path
from typing import Any

from src.systems.genealogia.privacidad_d1 import marcar_privacidad


def serializar_canonico(datos: Any) -> bytes:
    """Serializa un objeto JSON de forma determinista (UTF-8, claves ordenadas)."""
    return json.dumps(
        datos,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")


def _contar_eventos_por_tipo(datos_json: Any) -> dict[str, int]:
    contador: Counter[str] = Counter()
    if not isinstance(datos_json, dict):
        return {}

    eventos_raiz = datos_json.get("eventos")
    if isinstance(eventos_raiz, list):
        for ev in eventos_raiz:
            if isinstance(ev, dict) and isinstance(ev.get("tipo"), str):
                contador[ev["tipo"]] += 1

    personas = datos_json.get("personas")
    if isinstance(personas, list):
        for persona in personas:
            if not isinstance(persona, dict):
                continue
            eventos_persona = persona.get("eventos")
            if isinstance(eventos_persona, list):
                for ev in eventos_persona:
                    if isinstance(ev, dict) and isinstance(ev.get("tipo"), str):
                        contador[ev["tipo"]] += 1

    return {clave: contador[clave] for clave in sorted(contador)}


def generar_manifiesto(ged_bytes: bytes, datos_json: Any) -> dict[str, Any]:
    """Construye el manifiesto determinista en memoria (sin I/O)."""
    ged_sha256 = hashlib.sha256(ged_bytes).hexdigest()
    ged_md5 = hashlib.md5(ged_bytes, usedforsecurity=False).hexdigest()
    canonico_json = serializar_canonico(datos_json)
    hash_revision = hashlib.sha256(canonico_json).hexdigest()

    personas = datos_json.get("personas", []) if isinstance(datos_json, dict) else []
    familias = datos_json.get("familias", []) if isinstance(datos_json, dict) else []

    if not isinstance(personas, list):
        personas = []
    if not isinstance(familias, list):
        familias = []

    privadas_d1 = sum(
        1
        for p in personas
        if isinstance(p, dict) and marcar_privacidad(p)["privado"] is True
    )

    return {
        "conteos": {
            "eventos_por_tipo": _contar_eventos_por_tipo(datos_json),
            "familias": len(familias),
            "personas": len(personas),
            "personas_privadas_d1": privadas_d1,
        },
        "ged_md5": ged_md5,
        "ged_sha256": ged_sha256,
        "hash_revision": hash_revision,
    }


def serializar_manifiesto(manifiesto: dict[str, Any]) -> bytes:
    """Serializa el manifiesto de forma canónica (determinista byte a byte)."""
    return serializar_canonico(manifiesto)


def generar_manifiesto_desde_archivos(
    ruta_ged: Path | str,
    ruta_json: Path | str,
) -> dict[str, Any]:
    """Lee el GEDCOM y el JSON exportado y genera el manifiesto determinista."""
    ged_bytes = Path(ruta_ged).read_bytes()
    datos_json = json.loads(Path(ruta_json).read_text(encoding="utf-8"))
    return generar_manifiesto(ged_bytes, datos_json)
