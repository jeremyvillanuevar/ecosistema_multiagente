"""S2.5: ayudas de scripts/revisar_con_agy.ps1. Nunca imprimen valores de secretos ni de .env.

Uso (desde la raiz del repo):
    python -m scripts.auditar_diff auditar <archivo.diff>   -> exit 1 si hay posibles secretos
    python -m scripts.auditar_diff excluir-genealogia       -> imprime la ruta relativa si
                                                               GENEALOGIA_ROOT esta dentro del repo
"""

import argparse
import os
import sys
from collections.abc import Mapping
from pathlib import Path

from dotenv import dotenv_values

from src.systems.radar.audit_secrets import SECRET_PATTERNS

RAIZ = Path(__file__).resolve().parents[1]


def lineas_con_secretos(texto: str) -> list[int]:
    """Numeros de linea (base 1) que coinciden con SECRET_PATTERNS. Nunca devuelve el valor."""
    return [
        i
        for i, linea in enumerate(texto.splitlines(), 1)
        if any(p.search(linea) for p in SECRET_PATTERNS)
    ]


def auditar_archivo(ruta: Path) -> list[int]:
    return lineas_con_secretos(ruta.read_text(encoding="utf-8-sig", errors="ignore"))


def genealogia_dentro_del_repo(raiz: Path = RAIZ, entorno: Mapping[str, str] | None = None) -> str | None:
    """Ruta relativa (posix) de GENEALOGIA_ROOT si esta DENTRO del repo; None si no existe o esta fuera.

    Lee solo ese nombre: del entorno y, si falta, de <raiz>/.env con python-dotenv. No imprime el valor.
    """
    entorno = os.environ if entorno is None else entorno
    valor = entorno.get("GENEALOGIA_ROOT") or dotenv_values(raiz / ".env").get("GENEALOGIA_ROOT")
    if not valor:
        return None
    try:
        relativa = Path(valor).resolve().relative_to(raiz.resolve()).as_posix()
    except (ValueError, OSError):
        return None
    return None if relativa in ("", ".") else relativa


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Ayudas de la revision con agy.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("auditar")
    a.add_argument("archivo")
    sub.add_parser("excluir-genealogia")
    args = ap.parse_args(argv)
    if args.cmd == "auditar":
        lineas = auditar_archivo(Path(args.archivo))
        if lineas:
            print("POSIBLE SECRETO en lineas del diff:", lineas)
            return 1
        print("Diff limpio")
        return 0
    ruta = genealogia_dentro_del_repo()
    if ruta:
        print(ruta)
    return 0


if __name__ == "__main__":
    sys.exit(main())
