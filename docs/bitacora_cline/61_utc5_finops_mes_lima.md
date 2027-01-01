---
tipo: bitacora
estado: vigente
fecha: 2026-12-31
tema: Correcciones 1 y 2 de auditoria UTC-5: FinOps mensual Lima
resumen: tiempo_lima.py normaliza los tres formatos de finops_log; consultas mensuales y escrituras en hora de Lima; pruebas de limites con reloj fijo.
---

# Correcciones 1 y 2 de auditoría UTC-5 (FinOps mensual en `America/Lima`)

- **Nivel:** 1 (código de `src/core/`, `src/systems/`, pruebas y bitácora; encargo `logs/aula_tareas/utc5_fix12.md`).
- **Dueño:** `programador`.
- **No se tocó:** `shared/db/**`, SSOT (`src/core/config_roles_modelos.json`, `src/core/ssot_gobernanza.json`), `docs/memoria/**`, `BACKLOG.md`, `INDICE.md` (sin regenerar índices ni migrar filas existentes, sin commit).

## 1. Problema corregido

`finops_log.timestamp_lima` convivía con tres formatos distintos:
1. ISO Lima con offset `-05:00` (curador, cierre de despachos, purga).
2. UTC sin offset con espacio `AAAA-MM-DD HH:MM:SS` (`CURRENT_TIMESTAMP` del analista del radar).
3. Hora local sin offset con `T` (`datetime.now().isoformat()` del grafo de genealogía y de pruebas).

Las consultas mensuales en SQLite usaban `strftime('%Y-%m', timestamp_lima) = strftime('%Y-%m', 'now')` y `date(timestamp_lima) >= date('now', 'start of month')`. Como `strftime()`/`date()` de SQLite convierten a UTC cualquier fecha con offset y `'now'` es UTC, entre las 19:00 y las 23:59 (Lima) del último día de cada mes las consultas comparaban contra el mes siguiente (evidenciado en vivo en la línea base de `pytest` ejecutada el 2026-12-31 23:49 Lima / 2027-01-01 04:49 UTC, donde falló `test_notificador_finops_alert`).

## 2. Cambios aplicados

1. **`src/core/tiempo_lima.py`** (conservando intacta la API previa: `resolver_zona_lima`, `ZONA_LIMA`, `ahora_lima`, `hoy_lima_iso`, `hoy_lima_dmy`):
   - `iso_lima(ahora=None)`: devuelve ISO-8601 en Lima con precisión de segundos y offset `-05:00`.
   - `mes_lima(ahora=None)`: devuelve `YYYY-MM` en Lima.
   - `rango_mes_lima(ahora=None)`: devuelve `(inicio_mes_iso, inicio_mes_siguiente_iso)` con offset `-05:00` (límite superior exclusivo).
   - `parsear(texto, *, si_naive)`: parsea ISO con `T` o espacio, offset o `Z`, aplica `si_naive` cuando falta zona y convierte a Lima.
   - `parsear_timestamp_finops(texto, sistema=None, agente=None)`: normaliza a Lima los tres formatos (offset/`Z` → Lima; naive con espacio → UTC → Lima; naive con `T` → Lima) y devuelve `None` ante texto inválido o `None` sin romper consultas.
   - `mes_finops_lima(texto, sistema=None, agente=None)`: devuelve `YYYY-MM` en Lima del timestamp normalizado o `None`.
   - `formatear_lima(valor)`: formatea como `YYYY-MM-DD HH:MM:SS (Lima)`.
   - `registrar_funciones_sqlite(conn)`: registra `mes_finops_lima(timestamp, sistema, agente)` en SQLite (`deterministic=True` con respaldo si la conexión no admite el argumento).

2. **Consultas mensuales corregidas juntas:**
   - `src/systems/radar/notificador_telegram.py`: `verificar_finops(ahora=None)` registra `mes_finops_lima` y consulta `SELECT COALESCE(SUM(costo_usd), 0) FROM finops_log WHERE mes_finops_lima(timestamp_lima, sistema, agente) = ?` con `mes_lima(ahora)` (usando `contextlib.closing` para cerrar la conexión SQLite y reutilizando `ZONA_LIMA` del helper central).
   - `src/systems/radar/etapa2_analista_openrouter.py`: `get_cost_summary(conn, ahora=None)` usa la misma función SQL y `mes_lima(ahora)` (la igualdad de mes excluye tanto meses pasados como meses futuros).

3. **Escrituras normalizadas a ISO Lima con `-05:00`:**
   - `src/systems/radar/etapa2_analista_openrouter.py`: el `INSERT` en `finops_log` reemplaza `CURRENT_TIMESTAMP` (UTC) por el parámetro `iso_lima()`.
   - `src/systems/genealogia/grafo_genealogia.py`: `registrar_costo` reemplaza `datetime.now().isoformat()` por `iso_lima()` y elimina el import sin uso de `datetime`.

4. **Pruebas:**
   - `src/systems/radar/test_etapa3_radar.py`: `test_notificador_finops_alert` fija `ahora` e inserta timestamp determinista `"2026-12-31T21:30:00-05:00"`.
   - `src/core/test_tiempo_lima.py`: pruebas unitarias de `iso_lima`, `mes_lima`, `rango_mes_lima`, `parsear`, `parsear_timestamp_finops`, `mes_finops_lima`, `formatear_lima` y `registrar_funciones_sqlite`.
   - `src/systems/radar/test_finops_mes_lima.py` (nuevo): pruebas de límites con reloj inyectado (en zona Lima y en UTC) para `verificar_finops` y `get_cost_summary` con los tres formatos almacenados, mes futuro excluido, filas corruptas toleradas, envío/omisión de alerta Telegram según umbral y pruebas de escritura con `-05:00` para el analista y `grafo_genealogia.registrar_costo` en bases temporales.

## 3. Verificación (antes y después)

- **Línea base (antes):**
  - `.venv\Scripts\python.exe -m ruff check .` → `All checks passed!` (rc 0).
  - `.venv\Scripts\python.exe -m pytest -q` → `1 failed, 2129 passed, 1 skipped` (falló `src/systems/radar/test_etapa3_radar.py::test_notificador_finops_alert` al correr el 2026-12-31 23:49 Lima / 2027-01-01 04:49 UTC por el bug corregido).
- **Después de los cambios:**
  - `.venv\Scripts\python.exe -m ruff check .` → `All checks passed!` (rc 0).
  - Pruebas dirigidas (`test_tiempo_lima.py`, `test_etapa2_analista.py`, `test_etapa3_radar.py`, `test_finops_mes_lima.py`, `test_grafo_genealogia.py`) → `47 passed` (rc 0).
  - Suite completa `.venv\Scripts\python.exe -m pytest -q` → `2150 passed, 1 skipped` (rc 0; +20 pruebas nuevas y el fallo previo resuelto).
- **Revisión con `agy` / `audit_secrets` / commit:** no ejecutados por restricción explícita del encargo («No hagas commit») y límites del sandbox de comandos de esta sesión hoja (`pytest`, `ruff check` y `git` de solo lectura).
- **Dependencias nuevas:** ninguna.

## 4. Pendientes (correcciones 3 a 7 y cierre en sesión raíz)

Quedan pendientes fuera de este encargo las **correcciones 3 a 7** de la auditoría UTC-5:
- **3.** Lectura histórica en `src/core/presupuesto.py` y decisión sobre si migrar o mantener filas históricas en `finops_log`.
- **4.** Logs y llamadas restantes a `datetime.now()` sin zona horaria.
- **5.** Scripts de PowerShell (estandarización de fechas/horas en UTC-5).
- **6.** Prueba estática para evitar regresiones con `CURRENT_TIMESTAMP`, `strftime`/`date` de SQLite sobre `timestamp_lima` o `datetime.now()` naive.
- **7.** Limpieza de definiciones duplicadas de zona Lima y actualización de documentación/índices (`INDICE.md`, `ESTADO_PROYECTO.md`, `BACKLOG.md`).
