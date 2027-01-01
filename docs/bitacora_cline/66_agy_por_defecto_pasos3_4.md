---
tipo: bitacora
estado: vigente
fecha: 2027-01-01
tema: Leftovers UTC-5 y pasos 3-4 de agy por defecto
resumen: Documenta cierres UTC-5 (17166b2), clasificacion de fallos en cascada (d8c55ef) y agy supervisado con Nivel 2 y allowlist MCP (de28dad).
---

# Bitácora 66 — Leftovers UTC-5 y Pasos 3 y 4 de migración «agy por defecto»

- **Nivel:** 1 (bitácora en `docs/bitacora_cline/`; encargo `logs/aula_tareas/paso4c_bitacora66.md`).
- **Dueño:** `programador`.
- **Rama verificada:** `PER0`.
- **Archivo creado:** únicamente `docs/bitacora_cline/66_agy_por_defecto_pasos3_4.md` (sin modificar código, índices ni realizar commit).

## 1. Pendientes previos cerrados (commit `17166b2`, 2027-01-01 14:29 Lima)

- `src/core/presupuesto.py`: `_fecha_lima_de_texto` ahora utiliza `tiempo_lima.parsear_timestamp_finops` para mapear los 3 formatos de timestamp almacenados en `finops_log` a fecha y mes en hora de Lima (`America/Lima`, UTC-5), sin tocar ninguna base de datos; se agregaron pruebas unitarias en `src/core/test_presupuesto.py`.
- `src/core/test_huerfanos_despacho.py`: deflake de `test_check_devuelve_rc_1_con_huerfano_y_rc_0_sin_el` y `test_la_cli_no_escribe_sin_cerrar`, inyectando `_pid_vivo_por_defecto` mediante `monkeypatch` en lugar de depender de PIDs reales del sistema (`1212`/`1313`).
- `docs/runbooks/RUNBOOK_USUARIO.md`: tildes corregidas en la sección `Fechas y horas (America/Lima, UTC-5)`.

## 2. Paso 3 de migración «agy por defecto» — Clasificación de fallos (commit `d8c55ef`, 2027-01-01 15:05 Lima)

- Se extrajo la lógica de clasificación a `src/core/clasificacion_fallos.py` (re-exportada desde `src/core/bolsas_motores.py`) y se integró en `src/core/bolsas_motores.py`, `src/core/runner.py`, `src/core/cierre.py` y `src/core/ledger.py`.
- Se implementaron **7 categorías de fallo** con registro explícito de `motivo_clasificado` en `intentos_motor` y en el ledger:
  1. **`agy usage` con timeout o JSON inválido:** 1 reintento y mantiene las bolsas `agy` disponibles (`cuota_no_verificada`).
  2. **Salida vacía o parse error:** rescate por extracción local y, si no alcanza, 1 reintento con otro modelo Gemini.
  3. **Red / 5xx / 429 puntual con cuota restante:** backoff inyectable y 1 reintento en `agy` sin bloquear el grupo de cuota.
  4. **Timeout:** inspección del diff (`git status --porcelain`); 1 reintento continuando si el estado es claro, o detener y escalar si es ambiguo.
  5. **Comando denegado por capacidad:** conserva el resultado si está completo; si no, 1 reintento con otro Gemini pasando la lista de comandos permitidos; solo después cae a Cline si el tier lo permite (nunca en `mid`/`high`).
  6. **Barrera de seguridad, secretos, procedencia o topes:** detener y escalar; **NUNCA** cambiar de motor.
  7. **Auth o binario ausente:** escalar de inmediato.
- Pruebas unitarias con motores simulados (costo US$ 0) agregadas en `src/core/test_bolsas_motores.py` y `src/core/test_cascada_validacion.py`.

## 3. Paso 4 de migración «agy por defecto» — `agy` supervisado (commit `de28dad`, 2027-01-01 15:25 Lima)

- Cambios en `src/core/guard_agy.py`, `src/core/politica_escritura_agy.py`, `src/core/bolsas_motores.py` y `src/core/config_bolsas_motores.json`:
  - **Escritura Nivel 2 por aprobación:** permitida únicamente cuando existe aprobación registrada por `(despacho_id, rol, ruta)` en `logs/aprobaciones_nivel2.json`, sin modificar la matriz `nivel_2_en` ni el SSOT.
  - **Comandos de lectura adicionales:** `Get-ChildItem` (y cmdlets de lectura anclados, retirando `Get-Date`), `git ls-files`/`rev-parse`, y módulos Python de solo lectura (`gen_indice_docs --check`, `memoria_check --check`, `candado_ssot --check`, `audit_secrets`, `huerfanos_despacho --check`).
  - **Allowlist explícita de herramientas MCP:** controlada por `MCP_HERRAMIENTAS_PERMITIDAS` / `ECOSISTEMA_AGY_MCP_ALLOWLIST`.
  - **Deny permanente:** bloqueo fijo de `.agents/**`, `shared/db/**`, `.git/**`, `.env*` y subagentes nativos (`invoke_subagent`, `define_subagent`).
  - **Paridad de `permisos_headless_agy`:** reglas en `src/core/config_bolsas_motores.json` ancladas con `^...$`, prohibiendo encadenado y redirecciones (`;`, `&`, `|`, `>`, `<`, `` ` ``, saltos de línea) y retirando `Get-Date`, en paridad con `src/core/guard_agy.py`.
- Pruebas unitarias agregadas en `src/core/test_guard_agy.py` y `src/core/test_fronteras_escritura_agy.py`.

## 4. Nota de gobernanza y pendientes

- `docs/memoria/decisiones.md` está protegido en Nivel 2 y **no se modificó**.
- No se tocó `shared/db/**` ni el SSOT (`src/core/config_roles_modelos.json`).
- Quedan pendientes los **Pasos 5 y 6** de la migración «agy por defecto».

## 5. Verificación de esta bitácora

- Rama y directorio verificados: `PER0` en `C:/Proyectos/Ecosistema_Multiagente`.
- Compuertas ejecutadas en modo lectura tras crear el archivo: `ruff check .`, `audit_secrets`, `memoria_check --check`, `candado_ssot --check` y `pytest` focalizado sobre generación de índice de documentos (`test_gen_indice_docs.py`).
- **Pendiente para sesión raíz:** regenerar `INDICE.md` (`gen_indice_docs`), actualizar `shared/ESTADO_PROYECTO.md` / `BACKLOG.md` si corresponde y realizar commit/push en `PER0`.
- **Dependencias nuevas:** ninguna.
