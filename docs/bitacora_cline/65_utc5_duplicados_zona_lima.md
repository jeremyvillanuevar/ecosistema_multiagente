---
tipo: bitacora
estado: vigente
fecha: 2027-01-01
tema: Correccion 7 UTC-5: zona de Lima unica y mensajes visibles
resumen: Centraliza ZONA_LIMA en 5 modulos core, formatea mensajes visibles de breaker/MCP en hora de Lima, registra correccion 3 detenida y propone seccion para RUNBOOK_USUARIO.md.
---

# Corrección 7 de auditoría UTC-5 (duplicados de zona de Lima y mensajes UTC visibles)

- **Nivel:** 1 (código en `src/core/`, pruebas y bitácora; encargo `logs/aula_tareas/utc5_fix7.md`).
- **Dueño:** `programador`.
- **Rama verificada:** `PER0`.
- **No se tocó:** `shared/db/**`, SSOT (`src/core/config_roles_modelos.json`, `src/core/ssot_gobernanza.json`), `.cline/**`, `BACKLOG.md`, `docs/memoria/**`, `docs/decisiones.md`, `src/core/guard_agy.py`, `src/core/contexto_agy.py`, `src/core/presupuesto.py::_fecha_lima_de_texto`, metadatos técnicos en UTC (`started_at`/`finished_at`, ledger, sellos), `INDICE.md` ni `docs/bitacora_cline/INDICE.md` (sin regenerar índices ni commit).

## 1. Cambios aplicados

1. **Eliminación de definiciones duplicadas de zona UTC-5 (reemplazadas por `src.core.tiempo_lima.ZONA_LIMA`, sin imports circulares):**
   - `src/core/archivo_despachos.py`: importa `ZONA_LIMA` desde `src.core.tiempo_lima` y retira el import sin uso `timezone` (se conserva `timedelta`, usado en `_commits_cercanos`).
   - `src/core/aviso_procedencia.py`: importa `ZONA_LIMA` desde `src.core.tiempo_lima` y retira `timedelta` y `timezone`.
   - `src/core/buzon_cola.py`: importa `ZONA_LIMA` desde `src.core.tiempo_lima` y retira `timedelta` y `timezone`.
   - `src/core/finops_agentes.py`: importa `ZONA_LIMA` desde `src.core.tiempo_lima` y retira `timedelta` y `timezone`.
   - `src/core/presupuesto.py`: importa `ZONA_LIMA` desde `src.core.tiempo_lima`, define `_LIMA = ZONA_LIMA` y retira `timedelta` y `timezone`. No se tocó `_fecha_lima_de_texto`.
   - `src/systems/radar/notificador_telegram.py`: verificado sin cambios necesarios; ya importaba `ZONA_LIMA` desde `src.core.tiempo_lima` y no usaba `ZoneInfo` directo.
   - `src/core/guard_agy.py` y `src/core/contexto_agy.py`: sin cambios (se conservan intactos los fallbacks deliberados de `_iso_lima_seguro`).

2. **Mensajes UTC visibles para personas convertidos a `America/Lima` (UTC-5):**
   - `src/core/bolsas_motores.py`: el motivo de descarte por breaker (`circuit_breaker:<motivo> (hasta ...)`) formatea `bloqueada_hasta_utc` en hora de Lima con `formatear_hora_lima(...)`, conservando intacto el almacenamiento interno UTC (`bloqueada_hasta_utc`, `actualizado_utc`).
   - `src/core/mcp_despacho.py`: en `servir_con_candado`, el campo `ts` del aviso JSON de instancia duplicada emitido en `stderr` usa `iso_lima()` (ISO-8601 con `-05:00`) sin modificar ninguna otra clave ni los metadatos técnicos UTC (`started_at`/`finished_at`).

3. **Pruebas nuevas y ajustadas:**
   - `src/core/test_bolsas_motores.py`: en `test_circuit_breaker_activacion_persistencia_y_expiracion` se verifica que el motivo del descarte muestre `(hasta 2026-12-20 13:30:00 (Lima))` y no `18:30:00Z`, manteniendo `bloqueada_hasta_utc` en UTC.
   - `src/core/test_mcp_despacho_async.py`: en `test_candado_instancia_mcp_pid_vivo_bloquea_y_libera` se verifica que `aviso["ts"]` termine en `-05:00`, tenga offset UTC-5 y conserve las claves esperadas (`evento`, `codigo`, `pid_existente`).
   - `src/core/test_tiempo_lima.py`: nueva prueba `test_modulos_reutilizan_zona_lima_central` que comprueba identidad (`is tiempo_lima.ZONA_LIMA`) en los 6 módulos sin imports circulares.

## 2. Estado de la corrección 3 (detenida)

La **corrección 3** (migración de filas antiguas de `finops_log` y ajuste de lectura histórica en `src/core/presupuesto.py`, incluido `_fecha_lima_de_texto`) quedó **detenida** porque la base FinOps vive en `shared/db/ecosistema.db`, carpeta protegida que no se toca en estos encargos, y además hoy ese archivo no existe en `PER0`.

## 3. Fuera de frontera del rol (propuesta para `docs/runbooks/RUNBOOK_USUARIO.md`)

`docs/runbooks/RUNBOOK_USUARIO.md` pertenece a `docs/**` (dueño: `documentador` según `shared/REGISTRO_ROLES.md` y `src/core/fronteras_roles.py`), fuera de la frontera de escritura de `programador` (`src/**/*.py`, `scripts/**`, `herramientas_datos/**`, `tests/**`, `docs/bitacora_cline/**`, `logs/**`). No se intentó evadir el control; se deja la sección propuesta lista para que `documentador` (o la sesión raíz) la incorpore antes de `## 7. Mantenimiento de este runbook`:

```markdown
## Fechas y horas (America/Lima, UTC-5)

Toda fecha u hora escrita o mostrada por el ecosistema usa hora de Lima (`America/Lima`, UTC-5)
a través del helper central `src/core/tiempo_lima.py` (Python) y `scripts/tiempo_lima.ps1`
(PowerShell). Los metadatos técnicos internos en UTC (p. ej. timestamps de almacenamiento de
despachos o sellos internos) solo se convierten a Lima al mostrarse a personas.

La prueba estática `src/core/test_tiempo_estatico.py` verifica esta regla automáticamente en CI
(`pytest`) sobre todo el código Python y `scripts/*.ps1`.
```

## 4. Verificación (antes y después)

- **Línea base (antes):**
  - `.venv\Scripts\python.exe -m ruff check .` → `All checks passed!` (rc 0).
  - `.venv\Scripts\python.exe -m pytest -q` → `2166 passed, 1 skipped in 212.53s` (rc 0).
- **Después de los cambios:**
  - `.venv\Scripts\python.exe -m ruff check .` → `All checks passed!` (rc 0).
  - Pruebas focalizadas (11 archivos, incluido `src/core/test_tiempo_estatico.py`) → `213 passed in 26.43s` (rc 0).
  - Suite completa `.venv\Scripts\python.exe -m pytest -q` → `2167 passed, 1 skipped in 206.12s` (rc 0; +1 prueba nueva y aserciones ampliadas).
- **Revisión con `agy` / `audit_secrets` / commit:** no ejecutados por restricción explícita del encargo («No hagas commit») y lista blanca de comandos de esta sesión hoja (`pytest`, `ruff check` y `git` de solo lectura).
- **Dependencias nuevas:** ninguna.

## 5. Pendientes para Jeremy / sesión raíz

1. Incorporar la sección «Fechas y horas (America/Lima, UTC-5)» propuesta arriba en `docs/runbooks/RUNBOOK_USUARIO.md` vía `documentador` (fuera de frontera de `programador`).
2. Regenerar índices (`gen_indice_docs` y `gen_indice_bitacora`), ejecutar compuertas de cierre (`audit_secrets`, `memoria_check`, `candado_ssot`, `politica_ramas`) y realizar commit/push desde la sesión raíz.
