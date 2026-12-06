import hashlib

from src.systems.genealogia.config import obtener_root
from src.systems.genealogia.guardrails_genealogia import validar_ruta_lectura


def get_hash(file_path):
    return hashlib.md5(file_path.read_bytes()).hexdigest()

def run_diagnostic():
    # Raiz resuelta desde GENEALOGIA_ROOT (.env): unica fuente de la ruta (SSOT).
    ROOT = obtener_root()

    # 1. Bitacora LEEME
    leeme = ROOT / "Bitacora_y_Pendientes" / "Admin" / "00_LEEME.txt"
    try:
        validar_ruta_lectura(leeme)
        print(f"LEEME: {leeme.exists()}")
    except Exception as e:  # noqa: BLE001 - diagnóstico: reporta el fallo, no lo propaga
        print(f"LEEME Error: {e}")

    # 2. GEDCOM
    ged = ROOT / "arbol_Villanueva_Rivera.ged"
    try:
        validar_ruta_lectura(ged)
        content = ged.read_text(encoding='utf-8')
        indi = content.count("0 @I")
        fam = content.count("0 @F")
        sour = content.count("0 @S")
        print(f"GEDCOM: INDI={indi}, FAM={fam}, SOUR={sour}, HASH={get_hash(ged)}")
    except Exception as e:  # noqa: BLE001 - diagnóstico: reporta el fallo, no lo propaga
        print(f"GEDCOM Error: {e}")

    # 3. Fichas
    fichas = ROOT / "Bitacora_y_Pendientes" / "Admin" / "FICHAS_GRUPO_FAMILIAR.txt"
    # (Simplified: just checking existence for now as per instructions)
    print(f"FICHAS: {fichas.exists()}")

    # 4. Script integridad
    script = ROOT / "Bitacora_y_Pendientes" / "Admin" / "generar_fichas_e_indice.py"
    try:
        validar_ruta_lectura(script)
        code = script.read_text(encoding='utf-8')
        is_linux = "/workspace/" in code
        print(f"SCRIPT_LINUX_REF: {is_linux}")
    except Exception as e:  # noqa: BLE001 - diagnóstico: reporta el fallo, no lo propaga
        print(f"SCRIPT Error: {e}")

if __name__ == "__main__":
    run_diagnostic()
