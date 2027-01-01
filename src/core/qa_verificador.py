import argparse
import subprocess
import sys
from pathlib import Path

from src.core.redaccion import redactar_texto


def redactar_linea(linea: str) -> str:
    """Redacta posibles tokens/keys en una linea.

    Delegacion pura en `src.core.redaccion.redactar_texto` (fuente unica de patrones desde B9): esta
    funcion se conserva como punto de entrada porque es el canal de respuesta de `monitor`,
    `mcp_despacho`, el buzon de Telegram y las bitacoras. A diferencia de la version anterior, ahora
    tapa `sk-or-v1-...`, `ghp_...`, `Bearer ...`, `bot<id>:<token>`, valores entrecomillados con
    espacios y los valores literales de secretos del entorno/`.env`, sin colapsar saltos de linea.
    """
    return redactar_texto(linea)


def run_qa_suite() -> int:
    """Corre ruff y pytest. Devuelve 0 solo si TODOS los comandos terminan con exit code 0."""
    print("--- QA SUITE ---")
    # Usamos sys.executable para asegurar que usamos el mismo entorno donde corre este script
    python_exe = sys.executable
    # E4: sin rutas fijas de tests; se corre desde la raiz del repo (este archivo vive en src/core/).
    raiz = Path(__file__).resolve().parents[2]

    cmds = [
        [python_exe, "-m", "ruff", "check", "."],
        [python_exe, "-m", "pytest"]
    ]

    fallos = 0
    for cmd in cmds:
        print(f"Ejecutando: {' '.join(cmd)}")
        try:
            res = subprocess.run(cmd, check=False, capture_output=True, text=True, cwd=raiz)
            print(f"Exit Code: {res.returncode}")
            # Resumen de salida, controlando longitud
            if res.stdout:
                print("stdout:", res.stdout[-500:])
            if res.stderr:
                print("stderr:", res.stderr[-500:])
            if res.returncode != 0:
                fallos += 1
        except (OSError, subprocess.SubprocessError) as e:
            print(f"Error al ejecutar comando {cmd}: {e}")
            fallos += 1
    return 1 if fallos else 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--qa-suite", action="store_true")
    args = parser.parse_args(argv)

    codigo = 0
    if args.qa_suite:
        codigo = run_qa_suite()
    return codigo


if __name__ == "__main__":
    sys.exit(main())
