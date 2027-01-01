---
tipo: bitacora
estado: vigente
fecha: 2027-01-01
tema: Correccion 6 UTC-5: prueba estatica de fechas en Lima
resumen: Prueba estatica AST y PowerShell en src/core/test_tiempo_estatico.py contra fechas fuera de Lima, con allowlist minima para PreToolUse.py (linea 56) y casos en memoria.
---

# Corrección 6 de auditoría UTC-5 (prueba estática contra fechas fuera de `America/Lima`)

- **Nivel:** 1 (prueba estática en `src/core/test_tiempo_estatico.py` y bitácora; encargo `logs/aula_tareas/utc5_fix6.md`).
- **Dueño:** `programador`.
- **Rama verificada:** `PER0`.
- **No se tocó:** `shared/db/**`, SSOT (`src/core/config_roles_modelos.json`, `src/core/ssot_gobernanza.json`), `docs/memoria/**`, `BACKLOG.md`, `src/core/presupuesto.py`, `.cline/**`, `.github/workflows/ci.yml`, `INDICE.md` ni `docs/bitacora_cline/INDICE.md` (sin regenerar índices ni commit).

## 1. Cambios aplicados

1. **`src/core/test_tiempo_estatico.py` (nuevo):**
   - **Cobertura Python (AST):** recorre `src/`, `.cline/`, los `.py` de la raíz y `conftest.py`, incluidas las pruebas (201 archivos `.py` reales en el repo). Única excepción de módulo: `src/core/tiempo_lima.py`.
   - **Resolución de alias y ámbitos:** resuelve `import datetime as dt`, `from datetime import datetime as d`, `from datetime import date as dd`, `import time as t`, `from time import localtime as lt, strftime as sf, ctime as ct`, imports locales dentro de funciones y reasignaciones simples (`ref = dt.datetime`), respetando sombreado de parámetros y variables locales.
   - **Patrones Python prohibidos:**
     - `datetime.now()` y `datetime.today()` sin zona horaria (incluidos `None` y `tz=None`), `date.today()`, `utcnow()` y `utcfromtimestamp()`;
     - `fromtimestamp()` sin zona horaria (incluido `date.fromtimestamp()`), `.astimezone()` sin argumentos (o con `None`/`tz=None`), `time.localtime()`, `time.strftime()` y `time.ctime()`;
     - cadenas SQL (literales, f-strings, concatenaciones con `+`/`+=`, `sep.join([...])` y argumentos directos de `.execute`/`.executemany`/`.executescript`): `CURRENT_TIMESTAMP`, `CURRENT_DATE`, `CURRENT_TIME`, `'now'` y `'localtime'`.
   - **Patrones Python permitidos:** `datetime.now(tz)`, `datetime.now(timezone.utc)` / `UTC`, `datetime.fromtimestamp(ts, tz)`, `.astimezone(tz)`, `dt_obj.strftime(...)`, `time.time()` y `time.monotonic()`.
   - **Cobertura PowerShell (`scripts/*.ps1`):** recorre `scripts/*.ps1` excluyendo `scripts/tiempo_lima.ps1` (5 scripts reales), elimina comentarios (`#` y `<# ... #>`) preservando números de línea y falla si aparece `Get-Date` usado para escribir o mostrar fechas.
   - **Reporte y allowlist mínima:** cada violación se reporta con formato `archivo:linea [regla] detalle`.
     - `ALLOWLIST_PYTHON`: únicamente `.cline/hooks/PreToolUse.py:56` (`datetime.now` y `astimezone`), con comentario indicando que está pendiente por quedar fuera de la frontera de escritura de `programador` (`.cline/**`; parche de 3 líneas propuesto en bitácora 62).
     - `ALLOWLIST_PS1`: vacía (`{}`).
   - **Hallazgos en el repositorio real:** no apareció ninguna otra violación en producción, pruebas ni `scripts/*.ps1` (todos los usos de `fromtimestamp` ya pasan zona horaria explícita y no hay SQL con `CURRENT_TIMESTAMP`/`'now'`/`'localtime'` ni `Get-Date` en `scripts/*.ps1` fuera de `tiempo_lima.ps1`).
   - **Casos en memoria y `tmp_path`:** 7 pruebas unitarias verifican la detección de cada patrón prohibido (Python, alias, SQL y PowerShell), la aceptación de los patrones permitidos, el filtrado exacto de la allowlist por `(archivo, linea, regla)` y la exclusión exclusiva de `src/core/tiempo_lima.py` y `scripts/tiempo_lima.ps1`.
   - **Integración en pytest y CI:** al vivir en `src/core/test_tiempo_estatico.py`, se recolecta automáticamente con `pytest` (`pytest.ini`: `testpaths = src`, `python_files = test_*.py`) y corre en `.github/workflows/ci.yml` sin modificar el workflow.

## 2. Verificación (antes y después)

- **Línea base (antes):**
  - `.venv\Scripts\python.exe -m ruff check .` → `All checks passed!` (rc 0).
  - `.venv\Scripts\python.exe -m pytest -q` → `2157 passed, 1 skipped in 207.96s` (rc 0).
- **Después de los cambios:**
  - `.venv\Scripts\python.exe -m ruff check .` → `All checks passed!` (rc 0).
  - `.venv\Scripts\python.exe -m pytest -v src/core/test_tiempo_estatico.py` → `9 passed in 6.35s` (rc 0).
  - Suite completa `.venv\Scripts\python.exe -m pytest -q` → `2166 passed, 1 skipped in 221.62s` (rc 0; +9 pruebas nuevas).
- **Revisión con `agy` / `audit_secrets` / commit:** no ejecutados por restricción explícita del encargo («No hagas commit») y lista blanca de comandos de esta sesión hoja (`pytest`, `ruff check` y `git` de solo lectura).
- **Dependencias nuevas:** ninguna.

## 3. Pendientes para Jeremy / sesión raíz

1. Aplicar el parche pendiente en `.cline/hooks/PreToolUse.py:56` (fuera de la frontera de escritura de `programador`) y luego retirar las dos entradas de `ALLOWLIST_PYTHON` en `src/core/test_tiempo_estatico.py`.
2. Regenerar índices (`gen_indice_docs` y `gen_indice_bitacora`), ejecutar compuertas de cierre (`audit_secrets`, `memoria_check`, `candado_ssot`, `politica_ramas`) y realizar el commit/push desde la sesión raíz.
