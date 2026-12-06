import json
from pathlib import Path
from typing import List, Union

from src.systems.genealogia.config import root_actual

# Cargar configuración
config_path = Path(__file__).parent.parent.parent / "core" / "config_guardrails.json"
with open(config_path, "r") as f:
    CONFIG_GUARDRAILS = json.load(f)

# DEPRECATED: no hardcodear la unidad. La raiz se resuelve desde GENEALOGIA_ROOT (.env)
# via src/systems/genealogia/config.py. Se mantiene el nombre por compatibilidad.
RUTA_DRIVE_RAIZ = root_actual()
ZONA_ESCRITURA_LIBRE = "Bitacora_y_Pendientes/Cline"
EXTENSIONES_BLOQUEADAS = {".gdoc", ".gsheet"}

def validar_comando_o_script(texto: str):
    bloqueos = ["gen.py", "gen_copia.py", "familysearch.org"]
    if any(b in texto.lower() for b in bloqueos):
        raise ValueError(f"Comando prohibido detectado en: {texto}")

def validar_ruta_lectura(ruta: Union[Path, str]):
    p = Path(ruta)
    if p.suffix.lower() in EXTENSIONES_BLOQUEADAS:
        raise PermissionError(f"Acceso prohibido a archivo: {ruta}. Use contraparte .txt")

def validar_ruta_escritura(ruta: Union[Path, str], aprobacion_hitl: bool = False, backup_en_antiguo_verificado: bool = False):
    p = Path(ruta)
    # Bloqueo total zonas protegidas desde configuración
    zonas_protegidas = CONFIG_GUARDRAILS["zonas_protegidas"]
    
    if any(z.lower() in str(p).lower() for z in zonas_protegidas):
        raise PermissionError(f"Zona protegida: {ruta}")
    
    # Escritura libre solo en Cline
    ruta_str = str(p).replace("\\", "/")
    if ZONA_ESCRITURA_LIBRE.lower() in ruta_str.lower():
        return True
        
    # Archivos protegidos requieren HITL + Backup
    if not (aprobacion_hitl and backup_en_antiguo_verificado):
        raise PermissionError(f"Escritura en archivo protegido requiere HITL y Backup: {ruta}")

def validar_sin_datos_sensibles_gedcom(texto: str):
    # Regla: No DNI o libreta
    sensibles = ["DNI", "Libreta electoral"]
    for s in sensibles:
        if s in texto:
            raise ValueError(f"Dato sensible prohibido: {s}")

def validar_formato_norma6(texto: str):
    if not texto.strip().startswith("=== NOTA DE ESTRUCTURA ==="):
        raise ValueError("Archivo no sigue Norma 6 (Falta bloque inicial)")

def generar_nombre_backup_antiguo(ruta_archivo: Path, timestamp: str = None) -> Path:
    # Genera ruta en Antiguo
    return Path("Antiguo") / f"{ruta_archivo.stem}_antes_cambio_{timestamp}{ruta_archivo.suffix}"

