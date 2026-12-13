"""Candado de procedencia del SSOT de roles/modelos (fail-closed).

Motivacion (dictamen `session_1796589024471_3iomt`): el orquestador raiz edito
`src/core/config_roles_modelos.json` (el SSOT de la gobernanza de modelos) DIRECTAMENTE,
sin pasar por la via de despacho autorizada
(`python -m src.core.delegacion --agent arquitecto-ecosistema --task ...`). Ese patron de
self-modification elude el control de gobernanza de forma repetible.

Este candado lo DETECTA sin ser una tabla de palabras ni un candado criptografico:
el SSOT se "sella" con el hash de su contenido + la procedencia del despacho que lo
autorizo. Cualquier edicion fuera de la via autorizada deja el sello obsoleto y el
candado falla (test/CLI), forzando a RE-AUTORIZAR el cambio por el rol dueno del SSOT.

Via autorizada = proceso HIJO de `delegacion` (profundidad >= 1; ver
`delegacion.entorno_hijo`). El orquestador raiz (profundidad 0) NO puede sellar: solo
`arquitecto-ecosistema`, despachado, sella. Asi el sello solo avanza por la via permitida.

Uso:
    python -m src.core.candado_ssot --check    # exit 2 si el SSOT derivo del sello
    python -m src.core.candado_ssot --sellar --rol arquitecto-ecosistema --task "..."  # via autorizada
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

from src.core.consola import habilitar_utf8
from src.core.delegacion import profundidad_actual
from src.core.logging_config import get_logger

logger = get_logger("CandadoSSOT")

_ROOT = Path(__file__).resolve().parents[2]
# SSOT de la gobernanza de modelos/roles (fuente de verdad del enrutamiento y de los modelos).
RUTA_SSOT = _ROOT / "src" / "core" / "config_roles_modelos.json"
# Sello de procedencia (artefacto derivado del SSOT; lo escribe SOLO la via autorizada).
RUTA_SELLO = _ROOT / "src" / "core" / "ssot_gobernanza.json"
# Rol dueno unico del SSOT (unico autorizado a sellarlo).
ROL_DUENO_SSOT = "arquitecto-ecosistema"

_COMENTARIO_SELLO = (
    "Sello de procedencia del SSOT (src/core/config_roles_modelos.json). "
    "ARTEFACTO DERIVADO: lo escribe solo la via de despacho autorizada "
    "(python -m src.core.delegacion --agent arquitecto-ecosistema --task ...). "
    "Candado: src/core/test_candado_ssot.py + python -m src.core.candado_ssot --check."
)


class SsotFueraDeViaError(RuntimeError):
    """Intento de sellar el SSOT fuera de la via de despacho autorizada (fail-closed)."""


def hash_ssot(ruta: Path | str | None = None) -> str:
    """SHA-256 del SSOT con fin de linea normalizado (CRLF/LF => LF)."""
    datos = Path(ruta or RUTA_SSOT).read_bytes().replace(b"\r\n", b"\n")
    return hashlib.sha256(datos).hexdigest()


@dataclass(frozen=True)
class Sello:
    """Procedencia del SSOT sellado: hash + despacho autorizado que lo aprobo."""

    hash: str
    rol: str
    task: str
    ts: str


def cargar_sello(ruta: Path | str | None = None) -> dict:
    """Lee el sello; dict vacio si aun no existe (el candado lo reporta como no sellado)."""
    destino = Path(ruta or RUTA_SELLO)
    if not destino.exists():
        return {}
    try:
        return json.loads(destino.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def verificar(
    ruta_ssot: Path | str | None = None, ruta_sello: Path | str | None = None
) -> tuple[bool, dict]:
    """(ok, detalle): True si el SSOT actual coincide con el hash sellado por la via autorizada."""
    sello = cargar_sello(ruta_sello)
    actual = hash_ssot(ruta_ssot)
    esperado = sello.get("hash")
    ok = bool(esperado) and actual == esperado
    if ok:
        motivo = "coincide con el sello autorizado"
    elif not esperado:
        motivo = "SSOT sin sello autorizado"
    else:
        motivo = "edicion del SSOT fuera de la via de despacho autorizada"
    return ok, {
        "ok": ok,
        "motivo": motivo,
        "hash_actual": actual,
        "hash_sellado": esperado,
        "procedencia": sello.get("procedencia"),
    }


def sellar(
    rol: str,
    task: str,
    *,
    ruta_ssot: Path | str | None = None,
    ruta_sello: Path | str | None = None,
    profundidad: int | None = None,
) -> dict:
    """Sella el SSOT (hash + procedencia). SOLO desde la via de despacho autorizada.

    Fail-closed:
        - profundidad < 1  => el orquestador raiz no sella (self-modification prohibida).
        - rol != arquitecto-ecosistema => solo el dueno del SSOT lo autoriza.
    """
    prof = profundidad_actual() if profundidad is None else profundidad
    if prof < 1:
        raise SsotFueraDeViaError(
            "Sellado del SSOT bloqueado (fail-closed): el orquestador raiz (profundidad 0) "
            "no puede sellar el SSOT. Usa la via de despacho autorizada: "
            'python -m src.core.delegacion --agent arquitecto-ecosistema --task "..."'
        )
    if rol != ROL_DUENO_SSOT:
        raise SsotFueraDeViaError(
            f"Solo '{ROL_DUENO_SSOT}' (dueno del SSOT) puede sellarlo; recibido '{rol}'."
        )

    sello = Sello(
        hash=hash_ssot(ruta_ssot),
        rol=rol,
        task=task,
        ts=datetime.now(UTC).isoformat(),
    )
    destino = Path(ruta_sello or RUTA_SELLO)
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(
        json.dumps(
            {
                "_comentario": _COMENTARIO_SELLO,
                "hash": sello.hash,
                "procedencia": {"rol": sello.rol, "task": sello.task, "ts": sello.ts},
            },
            ensure_ascii=False,
            indent=4,
        )
        + "\n",
        encoding="utf-8",
    )
    logger.info(f"SSOT sellado por '{rol}' (hash={sello.hash[:12]}...).")
    return asdict(sello)


def _main(argv=None) -> int:
    """CLI: --check verifica el sello; --sellar sella (solo desde la via autorizada)."""
    habilitar_utf8()

    parser = argparse.ArgumentParser(
        description="Candado de procedencia del SSOT de roles/modelos."
    )
    grupo = parser.add_mutually_exclusive_group(required=True)
    grupo.add_argument(
        "--check",
        action="store_true",
        help="Verifica que el SSOT coincide con el sello autorizado (exit 2 si no).",
    )
    grupo.add_argument(
        "--sellar",
        action="store_true",
        help="Sella el SSOT (solo desde la via de despacho autorizada).",
    )
    parser.add_argument("--rol", default=ROL_DUENO_SSOT, help="Rol que autoriza el sellado.")
    parser.add_argument("--task", default="", help="Tarea del despacho autorizado (traza).")
    args = parser.parse_args(argv)

    if args.check:
        ok, detalle = verificar()
        print(json.dumps(detalle, ensure_ascii=False, indent=2))
        if not ok:
            print(
                "SSOT modificado fuera de la via de despacho autorizada. Re-autorizar: "
                'python -m src.core.delegacion --agent arquitecto-ecosistema --task "..."'
            )
            return 2
        return 0

    try:
        print(json.dumps(sellar(args.rol, args.task), ensure_ascii=False, indent=2))
    except SsotFueraDeViaError as exc:
        print(f"BLOQUEADO: {exc}")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(_main())
