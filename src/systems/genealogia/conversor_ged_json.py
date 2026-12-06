import json
import sys
from pathlib import Path

from src.systems.genealogia.config import ruta_gedcom
from src.systems.genealogia.guardrails_genealogia import validar_ruta_lectura

# Configuración
# El GEDCOM NO se hardcodea: se resuelve desde GENEALOGIA_ROOT (.env) via config.py.
# Rutas ancladas a la raiz del repo (no dependen del CWD del proceso).
_RAIZ_REPO = Path(__file__).resolve().parents[3]
RUTA_SALIDA = _RAIZ_REPO / "Reciclaje_Ecosistema" / "archivos_legacy" / "sys2_genealogia_web_prototipo" / "app" / "data" / "db.json"

def parsear_gedcom(ruta_ged):
    # Parser simplificado para GEDCOM (Líneas Nivel Tag Valor)
    datos = {"individuos": {}, "familias": []}
    individuo_actual = None
    
    with open(ruta_ged, 'r', encoding='utf-8') as f:
        for linea in f:
            partes = linea.strip().split(' ', 2)
            if len(partes) < 2: continue
            
            _nivel, tag = partes[0], partes[1]
            valor = partes[2] if len(partes) > 2 else ""
            
            if tag == "INDI":
                individuo_actual = valor.replace('@', '')
                datos["individuos"][individuo_actual] = {"id": individuo_actual, "nombre": "", "eventos": []}
            elif individuo_actual and tag == "NAME":
                datos["individuos"][individuo_actual]["nombre"] = valor.replace('/', '').strip()
    
    return datos

def main():
    try:
        ruta_ged = ruta_gedcom()
        validar_ruta_lectura(ruta_ged)
        print(f"Leyendo: {ruta_ged}")

        datos = parsear_gedcom(ruta_ged)
        
        # Guardar JSON
        RUTA_SALIDA.parent.mkdir(parents=True, exist_ok=True)
        with open(RUTA_SALIDA, 'w', encoding='utf-8') as f:
            json.dump(datos, f, indent=4, ensure_ascii=False)
            
        print(f"Éxito: Archivo transformado en {RUTA_SALIDA}")
        
    except Exception as e:  # noqa: BLE001 - CLI: cualquier fallo se reporta y se sale con código 1
        print(f"Error en transformación: {e}")
        sys.exit(1)

if __name__ == "__main__":
    main()
