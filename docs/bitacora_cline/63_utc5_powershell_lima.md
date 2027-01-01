---
tipo: bitacora
estado: vigente
fecha: 2027-01-01
tema: Correccion 5 UTC-5: fechas de PowerShell en Lima
resumen: Helper comun scripts/tiempo_lima.ps1 (Get-AhoraLima, Get-AhoraLimaIso con fallback UTC-5), migracion de scripts/*.ps1 a hora de Lima y Stopwatch, y pruebas con PowerShell.
---

# Corrección 5 de auditoría UTC-5 (fechas de PowerShell explícitamente en `America/Lima`)

- **Nivel:** 1 (scripts en `scripts/**`, pruebas en `src/core/test_*.py` y bitácora; encargo `logs/aula_tareas/utc5_fix5.md`).
- **Dueño:** `programador`.
- **Rama verificada:** `PER0`.
- **No se tocó:** `shared/db/**`, SSOT (`src/core/config_roles_modelos.json`, `src/core/ssot_gobernanza.json`), `docs/memoria/**`, `BACKLOG.md`, `src/core/presupuesto.py`, `.cline/**`, `INDICE.md` ni `docs/bitacora_cline/INDICE.md` (sin regenerar índices ni commit).

## 1. Cambios aplicados

1. **`scripts/tiempo_lima.ps1` (nuevo):**
   - `Get-ZonaLima`: resuelve `[TimeZoneInfo]::FindSystemTimeZoneById('SA Pacific Standard Time')` (Windows) o `'America/Lima'` (IANA), con fallback seguro a zona fija UTC-5 mediante `[TimeZoneInfo]::CreateCustomTimeZone(...)` si ninguna existe.
   - `Get-AhoraLima`: convierte `[DateTime]::UtcNow` (o un `-Instante` `[DateTime]` / `[DateTimeOffset]` existente) a `[DateTime]` en `America/Lima` usando `ConvertTimeFromUtc` / `ConvertTime`.
   - `Get-AhoraLimaIso`: devuelve fecha y hora en ISO-8601 con offset explícito `-05:00` (`yyyy-MM-ddTHH:mm:ss-05:00` con `InvariantCulture`), independiente de la zona horaria y configuración regional del sistema.

2. **`scripts/push_rama_pc.ps1`:**
   - Carga `. (Join-Path $PSScriptRoot 'tiempo_lima.ps1')`.
   - En `Escribir-Estado` (línea 65), reemplaza `ts = (Get-Date).ToString('o')` por `ts = Get-AhoraLimaIso`.

3. **`scripts/revisar_con_agy.ps1`:**
   - Carga `. (Join-Path $PSScriptRoot 'tiempo_lima.ps1')`.
   - Reemplaza `Get-Date -Format 's'` en la cabecera de revisión y en los estados de `-EnSegundoPlano` e `-Interno` por `Get-AhoraLimaIso` (`yyyy-MM-ddTHH:mm:ss-05:00`).
   - Sustituye las mediciones de duración en `Invoke-Revision` y `-Estado` (`Get-Date` restado) por `[System.Diagnostics.Stopwatch]::StartNew()`.

4. **Revisión del resto de `scripts/*.ps1`:**
   - `scripts/registrar_buzon_autoarranque.ps1`: carga `tiempo_lima.ps1` y formatea `$info.LastRunTime` y `$info.NextRunTime` en `Mostrar-Estado` mediante `Formatear-FechaTarea` (`Get-AhoraLimaIso -Instante $valor`, manejando `$null` y `[DateTime]::MinValue` sin alterar comportamiento fuera de fechas).
   - `scripts/sincronizar_pc.ps1` y `scripts/push_semana2.ps1`: revisados completos; no escriben ni muestran fechas de reloj del sistema (sin cambios).

5. **Pruebas Python actualizadas y nuevas:**
   - `src/core/test_push_rama_pc.py`: copia `tiempo_lima.ps1` en `_repo_temporal`; verifica en `test_push_rama_pc_desacoplado_escribe_estado` que `datos["ts"]` cumple `\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}-05:00`; añade `test_tiempo_lima_ps1_devuelve_offset_lima_y_fallback` (ejecuta PowerShell si está disponible y hace `skip` si no, validando `Get-AhoraLimaIso`, `Get-AhoraLima` con UTC de madrugada `2027-01-01T03:00:00Z` → `2026-12-31T22:00:00-05:00` y el fallback a UTC-5 fijo).
   - `src/core/test_push_semana2.py`: copia `tiempo_lima.ps1` junto a `push_rama_pc.ps1` en el repo temporal de prueba.
   - `src/core/test_revisor_agy.py`: verifica uso de `tiempo_lima.ps1`, `Get-AhoraLimaIso`, `Stopwatch` y ausencia de `Get-Date` en `scripts/revisar_con_agy.ps1`.
   - `src/core/test_buzon_autoarranque.py`: añade `test_fechas_de_estado_usan_tiempo_lima`.

## 2. Verificación (antes y después)

- **Línea base (antes):**
  - `.venv\Scripts\python.exe -m ruff check .` → `All checks passed!` (rc 0).
  - Suite base heredada de corrección 4 (`bitácora 62`): `2155 passed, 1 skipped` (rc 0).
- **Después de los cambios:**
  - `.venv\Scripts\python.exe -m ruff check .` → `All checks passed!` (rc 0).
  - Pruebas focalizadas (`test_push_rama_pc.py`, `test_push_semana2.py`, `test_revisor_agy.py`, `test_buzon_autoarranque.py`) → `36 passed in 43.97s` (rc 0).
  - Suite completa `.venv\Scripts\python.exe -m pytest -q` → `2157 passed, 1 skipped in 202.60s` (rc 0; +2 pruebas nuevas).
- **Revisión con `agy` / `audit_secrets` / commit:** no ejecutados por restricción explícita del encargo («No hagas commit») y lista blanca de comandos de esta sesión hoja (`pytest`, `ruff check` y `git` de solo lectura).
- **Dependencias nuevas:** ninguna.

## 3. Pendientes para Jeremy / sesión raíz

1. Regenerar índices (`gen_indice_docs` y `gen_indice_bitacora`), ejecutar compuertas de cierre (`audit_secrets`, `memoria_check`, `candado_ssot`, `politica_ramas`) y realizar el commit/push desde la sesión raíz.
