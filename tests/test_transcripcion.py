from src.systems.genealogia.grafo_genealogia import admision, State
from pathlib import Path
import os

# Mockear el archivo de entrada
os.makedirs("src/systems/genealogia/evals", exist_ok=True)
archivo_test = "src/systems/genealogia/evals/EJEMPLO_impreso_1955.txt"
with open(archivo_test, "w", encoding="utf-8") as f:
    f.write("ACTA DE NACIMIENTO: Juan Perez, nacido el 10 de octubre de 1955 en Lima, hijo de Luis Perez y Maria Gomez.")

state = {"input_file": archivo_test}
resultado = admision(state)
print(f"Resultado admision: {resultado['raw_text'][:250]}")
