import argparse
import os
import subprocess
import sys
from pathlib import Path

import requests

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

def bionic_logs(ruta_logs: str):
    log_dir = Path(ruta_logs)
    if not log_dir.exists():
        print(f"Directorio de logs no encontrado: {ruta_logs}")
        return
    
    archivos = sorted(log_dir.glob("*.log"), key=os.path.getmtime, reverse=True)
    if not archivos:
        print("No se encontraron archivos de log en la carpeta.")
        return
    
    archivo = archivos[0]
    print(f"--- Últimas 30 líneas de: {archivo.name} ---")
    try:
        with open(archivo, "r", encoding="utf-8") as f:
            lineas = f.readlines()
            for linea in lineas[-30:]:
                linea_limpia = redactar_linea(linea.strip())
                if any(keyword in linea_limpia.lower() for keyword in ["error", "exception", "failed", "abort"]):
                    print(f"[!] {linea_limpia}")
                else:
                    print(linea_limpia)
    except OSError as e:
        print(f"Error leyendo logs: {e}")

def bionic_health():
    try:
        r = requests.get("http://localhost:1235/v1/models", timeout=3)
        if r.status_code == 200:
            print("Bionic Salud: OK. Modelos disponibles:", [m['id'] for m in r.json().get('data', [])])
        else:
            print(f"Bionic Salud: Fallo ({r.status_code})")
    except requests.RequestException:
        print("Bionic Salud: NO RESPONDE (¿está encendido?)")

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
    parser.add_argument("--bionic-logs", action="store_true")
    parser.add_argument("--bionic-health", action="store_true")
    parser.add_argument("--qa-suite", action="store_true")
    args = parser.parse_args(argv)

    codigo = 0
    # Orden forzado: Logs siempre antes de Health
    if args.bionic_logs:
        log_path = os.environ.get("BIONIC_LOG_PATH")
        if log_path:
            bionic_logs(log_path)
        else:
            print("Defina BIONIC_LOG_PATH (.env) con la carpeta de logs de Bionic.")
    if args.bionic_health:
        bionic_health()
    if args.qa_suite:
        codigo = run_qa_suite()
    return codigo


if __name__ == "__main__":
    sys.exit(main())
