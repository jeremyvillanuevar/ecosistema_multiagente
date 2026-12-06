import json
from pathlib import Path
import sys
sys.path.append(r"C:\Proyectos\Ecosistema_Multiagente")
from src.systems.genealogia.guardrails_genealogia import validar_ruta_lectura

# Configuración
RUTA_GEDCOM = Path(r"G:\Mi unidad\Desarrollo\Genealogia_Villanueva\arbol_Villanueva_Rivera.ged")
RUTA_SALIDA = Path(r"Reciclaje_Ecosistema\archivos_legacy\sys2_genealogia_web_prototipo\app\data\db.json")

def parsear_gedcom(ruta_ged):
    # Parser simplificado para GEDCOM (Líneas Nivel Tag Valor)
    datos = {"individuos": {}, "familias": []}
    individuo_actual = None
    
    with open(ruta_ged, 'r', encoding='utf-8') as f:
        for linea in f:
            partes = linea.strip().split(' ', 2)
            if len(partes) < 2: continue
            
            nivel, tag = partes[0], partes[1]
            valor = partes[2] if len(partes) > 2 else ""
            
            if tag == "INDI":
                individuo_actual = valor.replace('@', '')
                datos["individuos"][individuo_actual] = {"id": individuo_actual, "nombre": "", "eventos": []}
            elif individuo_actual and tag == "NAME":
                datos["individuos"][individuo_actual]["nombre"] = valor.replace('/', '').strip()
    
    return datos

def main():
    try:
        validar_ruta_lectura(RUTA_GEDCOM)
        print(f"Leyendo: {RUTA_GEDCOM}")
        
        datos = parsear_gedcom(RUTA_GEDCOM)
        
        # Guardar JSON
        RUTA_SALIDA.parent.mkdir(parents=True, exist_ok=True)
        with open(RUTA_SALIDA, 'w', encoding='utf-8') as f:
            json.dump(datos, f, indent=4, ensure_ascii=False)
            
        print(f"Éxito: Archivo transformado en {RUTA_SALIDA}")
        
    except Exception as e:
        print(f"Error en transformación: {e}")
        sys.exit(1)

if __name__ == "__main__":
    main()
