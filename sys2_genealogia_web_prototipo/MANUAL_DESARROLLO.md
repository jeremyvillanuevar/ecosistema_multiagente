# MANUAL_DESARROLLO.md - Sistema Genealogía Web Prototipo

Este documento guía a los desarrolladores en el mantenimiento y extensión del prototipo web de genealogía.

## 1. Arquitectura del Proyecto
El proyecto sigue una arquitectura minimalista basada en FastAPI para la exposición de datos genealógicos.

- **Estructura de Carpetas:**
  - `app/`: Contiene el código fuente de la aplicación.
    - `main.py`: Punto de entrada de la API.
    - `data/`: Contiene `db.json`, la fuente de datos actual para el prototipo.
    - `static/`: Contiene los archivos frontend (HTML/JS/CSS).
  - `tests/`: Contiene la suite de pruebas automatizadas.
  - `.venv/`: Entorno virtual de Python.

## 2. Instrucciones para correr la API
Para ejecutar el servidor de desarrollo localmente:

1. Activa el entorno virtual:
   ```powershell
   .\.venv\Scripts\Activate.ps1
   ```
2. Inicia el servidor con uvicorn:
   ```powershell
   uvicorn app.main:app --reload
   ```
3. Accede a `http://127.0.0.1:8000` en tu navegador.

*Nota: Por seguridad, la API solo permite métodos `GET` mediante un middleware en `main.py`.*

## 3. Flujo de actualización de datos
El prototipo consume un archivo JSON local (`app/data/db.json`).

1. La fuente de verdad para los datos genealógicos es el archivo GEDCOM ubicado en `H:\Mi unidad\Genealogia_Villanueva\arbol_Villanueva_Rivera.ged`.
2. Los scripts de sincronización (ubicados en `sys2_genealogia/`) procesan este GEDCOM.
3. Tras procesar, el resultado debe volcarse en `app/data/db.json` para que la API pueda servir la información.

## 4. Suite de Pruebas (Pytest)
Es obligatorio ejecutar las pruebas antes de subir cualquier cambio.

1. Asegúrate de estar dentro del entorno virtual.
2. Ejecuta:
   ```powershell
   pytest
   ```
   *Esto ejecutará todos los archivos `test_*.py` dentro de la carpeta `tests/`.*

## 5. Estándares de Calidad (Ruff)
Mantenemos el código limpio y conforme a las mejores prácticas de Python utilizando `ruff`.

1. Para verificar errores de estilo y lógica:
   ```powershell
   ruff check .
   ```
2. Para aplicar correcciones automáticas sugeridas:
   ```powershell
   ruff check . --fix
   ```
   
*Recuerda: Cualquier cambio debe pasar `ruff` y `pytest` antes de ser considerado "Listo para Integración".*
