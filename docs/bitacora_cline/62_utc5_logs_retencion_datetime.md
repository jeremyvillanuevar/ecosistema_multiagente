---
tipo: bitacora
estado: vigente
fecha: 2027-01-01
tema: Correccion 4 UTC-5: logs, retencion y datetime.now()
resumen: LimaFormatter en logging_config, --ahora de retencion en medianoche Lima, reemplazo de datetime.now() restantes en core/evals/pruebas y propuesta para PreToolUse.py.
---

# Corrección 4 de auditoría UTC-5 (logs, retención y `datetime.now()` restantes)

- **Nivel:** 1 (código de `src/core/`, `src/systems/`, pruebas y bitácora; encargo `logs/aula_tareas/utc5_fix4.md`).
- **Dueño:** `programador`.
- **Rama verificada:** `PER0`.
- **No se tocó:** `shared/db/**`, SSOT (`src/core/config_roles_modelos.json`, `src/core/ssot_gobernanza.json`), `docs/memoria/**`, `BACKLOG.md`, `src/core/presupuesto.py`, `INDICE.md` (sin regenerar índices ni commit).

## 1. Cambios aplicados

1. **`src/core/logging_config.py`**:
   - Se incorporó `LimaFormatter(logging.Formatter)` cuya `formatTime` convierte `record.created` desde UTC a `America/Lima` mediante `src.core.tiempo_lima.ahora_lima` e incluye el offset `-05:00` (`YYYY-MM-DD HH:MM:SS-05:00`, respetando `datefmt` si se indica).
   - `get_logger` asigna `LimaFormatter` tanto al `file_handler` (`RotacionSegura`, sin cambios en la rotación) como al `console_handler`.

2. **`src/core/retencion_logs.py`**:
   - `_fecha_a_epoch` interpreta `AAAA-MM-DD` como medianoche en `America/Lima` (`ZONA_LIMA`) en lugar de UTC, manteniendo intactos los epochs numéricos.
   - Se actualizaron el docstring de `_fecha_a_epoch` y la ayuda CLI de `--ahora`.

3. **Reemplazo de `datetime.now()` / `datetime.now().astimezone()` restantes**:
   - `src/core/contexto_agy.py`: `registrar_fallo` usa `_iso_lima_seguro()` (`tiempo_lima.iso_lima()` con fallback local stdlib a `UTC-5` fijo `-05:00` si falla el import).
   - `src/core/guard_agy.py`: `_registrar_evento` usa `_iso_lima_seguro()` (`from src.core import tiempo_lima` -> `tiempo_lima.iso_lima()`, respetando `_LOCALES_PERMITIDOS` del candado stdlib, con fallback local a `UTC-5` fijo `-05:00`).
   - `src/core/mcp_despacho.py`: `_nuevo_dispatch_id` y el backup de `instalar_en_cline` usan `ahora_lima().strftime('%Y%m%d_%H%M%S')`.
   - `src/systems/evals/ejecutar_evals.py`: los sellos `stamp` de `ejecutar_tareas` y `_guardar_resultados` usan `ahora_lima().strftime("%Y%m%d_%H%M%S")`, y `cabecera["fecha"]` usa `iso_lima()` (con offset `-05:00`).
   - `src/systems/radar/test_etapa3_radar.py` y `src/systems/radar/test_notificador_telegram.py`: se reemplazó `datetime.now().strftime(...)` por `iso_lima()`.

4. **Pruebas nuevas y ampliadas (todas con `tmp_path`, sin tocar `shared/db`)**:
   - `src/core/test_retencion_logs.py`: `test_lima_formatter_muestra_hora_lima_con_offset_desde_utc` (verifica `LimaFormatter` con `LogRecord.created` fijo en UTC y `TZ=UTC`, `datefmt` personalizado y escritura real de `get_logger` con `-05:00`) y `test_fecha_a_epoch_interpreta_medianoche_lima_y_conserva_epoch_numerico` (`2026-12-31` == `2026-12-31T00:00:00-05:00`, epoch numérico igual y `ValueError` en fecha inválida).
   - `src/core/test_contexto_workspace.py`: `test_registrar_fallo_escribe_timestamp_lima_con_offset`.
   - `src/core/test_guard_agy.py`: verificación de `registro["ts"].endswith("-05:00")` en `test_el_log_del_bloqueo_es_jsonl_redactado`.
   - `src/core/test_mcp_despacho.py`: `test_sellos_dispatch_id_y_backup_usan_hora_lima`.
   - `src/systems/evals/test_ejecutar_evals.py`: `test_evals_stamp_y_cabecera_fecha_usan_lima_con_offset`.

## 2. Fuera de frontera del rol (propuesta pendiente para `.cline/hooks/PreToolUse.py`)

`.cline/hooks/PreToolUse.py` no está dentro del `escribe_en` del rol `programador` en `src/core/config_roles_modelos.json` (`shared/REGISTRO_ROLES.md`: `src/**/*.py`, `scripts/**`, `herramientas_datos/**`, `tests/**`, `docs/bitacora_cline/**`, `logs/**`) y la barrera `guard_agy.py` aplica *default-deny* a toda escritura fuera de la frontera del rol (de hecho ningún rol del SSOT tiene `.cline/hooks/**` en `escribe_en`). No se intentó evadir el control; se deja la propuesta mínima (100% stdlib, compatible con `py -3`, con `test_solo_biblioteca_estandar_en_barrera_y_hook`, con `test_hook_fail_closed_si_import_falla` y sin latencia extra) para que Jeremy o Nexo la apliquen:

- En `.cline/hooks/PreToolUse.py`:
  1. Cambiar `from datetime import datetime` por `from datetime import datetime, timedelta, timezone`.
  2. Definir `_ZONA_LIMA_FIJA = timezone(timedelta(hours=-5))`.
  3. En `_registrar_evento` (línea 56), cambiar `"ts": datetime.now().astimezone().isoformat(),` por `"ts": datetime.now(_ZONA_LIMA_FIJA).isoformat(timespec="seconds"),`.

## 3. Verificación (antes y después)

- **Línea base (antes):**
  - `.venv\Scripts\python.exe -m ruff check .` → `All checks passed!` (rc 0).
  - `.venv\Scripts\python.exe -m pytest -q` → `2150 passed, 1 skipped` (rc 0).
- **Después de los cambios:**
  - `.venv\Scripts\python.exe -m ruff check .` → `All checks passed!` (rc 0).
  - Pruebas de `src/core/test_retencion_logs.py` → `24 passed` (rc 0).
  - Suite completa `.venv\Scripts\python.exe -m pytest -q` → `2155 passed, 1 skipped` (rc 0; +5 pruebas nuevas).
- **Revisión con `agy` / `audit_secrets` / commit:** no ejecutados por restricción explícita del encargo («No hagas commit») y lista blanca de comandos de esta sesión hoja (`pytest`, `ruff check` y `git` de solo lectura).
- **Dependencias nuevas:** ninguna.

## 4. Pendientes para Jeremy / sesión raíz

1. Aplicar el parche de 3 líneas propuesto arriba en `.cline/hooks/PreToolUse.py` (fuera de la frontera de escritura de `programador`) y verificar `src/core/test_barrera_comandos.py`.
2. Regenerar índices (`gen_indice_docs`), correr compuertas de cierre (`audit_secrets`, `memoria_check`, `candado_ssot`, `politica_ramas`) y hacer commit/push desde la sesión raíz.
