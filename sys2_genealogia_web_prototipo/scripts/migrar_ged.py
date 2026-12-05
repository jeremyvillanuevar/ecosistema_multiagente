import sqlite3
import sys
from pathlib import Path

# Configuración
DB_PATH = Path(r"C:\Proyectos\Ecosistema_Multiagente\shared\db\ecosistema.db")
GED_PATH = r"H:\Mi unidad\Genealogia_Villanueva\arbol_Villanueva_Rivera.ged"

def migrar_ged():
    if not Path(GED_PATH).exists():
        print(f"Error: Archivo no encontrado en {GED_PATH}")
        sys.exit(1)
        
    print(f"Leyendo archivo: {GED_PATH}")
    
    personas = []
    persona_actual = None
    
    with open(GED_PATH, "r", encoding="utf-8") as f:
        for linea in f:
            linea = linea.strip()
            if not linea: continue
            
            partes = linea.split(" ", 2)
            if len(partes) < 2: continue
            
            nivel = partes[0]
            
            if nivel == "0":
                # Formato: 0 @ID@ INDI
                if len(partes) >= 3 and partes[2] == "INDI":
                    if persona_actual:
                        personas.append(persona_actual)
                    persona_actual = {"id": partes[1].replace("@", ""), "nombre": "Desconocido", "eventos": ""}
                elif persona_actual:
                    # Fin de una persona
                    personas.append(persona_actual)
                    persona_actual = None
            elif persona_actual:
                etiqueta = partes[1]
                valor = partes[2] if len(partes) > 2 else ""
                
                if etiqueta == "NAME":
                    persona_actual["nombre"] = valor.replace("/", "")
                elif etiqueta == "BIRT":
                    if not persona_actual["eventos"]:
                        persona_actual["eventos"] = "Nacimiento"

        if persona_actual:
            personas.append(persona_actual)

    print(f"Personas encontradas: {len(personas)}")
    
    # Inserción en DB
    with sqlite3.connect(DB_PATH) as conn:
        cursor = conn.cursor()
        for p in personas:
            cursor.execute("INSERT OR REPLACE INTO personas (id, nombre, eventos) VALUES (?, ?, ?)", 
                           (p["id"], p["nombre"], p["eventos"]))
        conn.commit()
    print("Migración completada con éxito.")

if __name__ == "__main__":
    migrar_ged()
