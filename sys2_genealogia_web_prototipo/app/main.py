import os
import sqlite3
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pathlib import Path

app = FastAPI()

# Restricción: Solo métodos GET permitidos globalmente
@app.middleware("http")
async def restrict_methods(request: Request, call_next):
    if request.method != "GET":
        raise HTTPException(status_code=405, detail="Método no permitido. Solo se permite lectura (GET).")
    return await call_next(request)

# Servir archivos estáticos
BASE_DIR = Path(__file__).resolve().parent
app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")

# Ruta a la DB central
DB_PATH = Path(__file__).resolve().parents[2] / "shared" / "db" / "ecosistema.db"

def get_db_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

@app.get("/api/personas")
async def get_personas():
    try:
        with get_db_connection() as conn:
            cursor = conn.execute("SELECT * FROM personas")
            rows = cursor.fetchall()
            return [dict(row) for row in rows]
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/personas/{id}")
async def get_persona(id: str):
    try:
        with get_db_connection() as conn:
            cursor = conn.execute("SELECT * FROM personas WHERE id = ?", (id,))
            row = cursor.fetchone()
            if row is None:
                raise HTTPException(status_code=404, detail="Persona no encontrada")
            return dict(row)
    except HTTPException as he:
        raise he
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/")
async def read_index():
    return FileResponse(BASE_DIR / "static/index.html")

