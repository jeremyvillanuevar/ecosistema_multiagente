import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

# Obtener la ruta desde .env, con fallback a una ruta por defecto o error
GENEALOGIA_ROOT = Path(os.getenv("GENEALOGIA_ROOT", "G:\Mi unidad\Desarrollo\Genealogia_Villanueva"))
