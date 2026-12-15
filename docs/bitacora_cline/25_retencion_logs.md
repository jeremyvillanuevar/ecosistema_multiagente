---
tipo: bitacora
estado: historico
fecha: 2026-12-14
tema: Encargo 25 (E3): retencion de logs (H-12)
resumen: Rotacion segura del log de la aplicacion y retencion opt-in de logs/ (deleg_* y backups .log.N) que nunca toca ledgers .jsonl, logs/evals/ ni despachos en curso; en seco por defecto.
---

# Bitacora - Encargo 25 (Bloque E3, H-12): retencion de logs

- **Fecha:** 14-dic-2026
- **Rama:** `semana2`
- **Modo:** agente hoja (arquitecto-ecosistema) con el bucle autonomo de `.cline/rules/flujo_autonomo.md`.
- **Tarea:** Bloque E3 de `docs/auditorias/2026-12-14_auditoria_integral.md`, hallazgo **H-12**
  ("`logs/` acumula 40+ archivos y ~40 MB; `ecosistema.log` 1,9 MB; sin rotacion ni purga").
- **Costo:** **US$ 0.00**. El unico despacho intentado fue bloqueado por el cortacircuito ANTES de
  invocar `cline-cli` (ver "Incidente de delegacion"): no hubo llamada a ningun modelo.

## Tarea

`logs/` crecia sin cota (en la corrida: **77 archivos, 39,2 MB**; `deleg_7b310eb11603.out.json`
de 7,2 MB, `ecosistema.log` de 3,4 MB). El `logging.FileHandler` de `src/core/logging_config.py`
no rotaba y nadie purgaba nunca las salidas `deleg_*`. Objetivo: una retencion **minima y
probada**, con purga real **opt-in y en seco por defecto**.

## Diseno (dos capas)

| Capa | Archivo | Que hace |
|---|---|---|
| 1. Rotacion en el origen | `src/core/logging_config.py` | `RotacionSegura(RotatingFileHandler)`: `maxBytes`/`backupCount` por defecto 4 MiB x 4 backups (techo ~20 MiB) y ajustables con `ECOSISTEMA_LOG_MAX_BYTES`/`ECOSISTEMA_LOG_BACKUPS`. Si el renombrado falla (Windows: otro proceso tiene el archivo abierto) **reabre en append y avisa una sola vez**: la rotacion nunca tumba ni silencia al que escribe. `get_logger` no cambia de firma; nuevo `crear_handler_archivo(ruta=None)` para pruebas. |
| 2. Retencion de artefactos | `src/core/retencion_logs.py` (nuevo) | `planificar()` **puro** (no toca el disco) y `aplicar()` como **unico** punto que borra. CLI: `python -m src.core.retencion_logs [--dir RUTA] [--aplicar] [--ahora AAAA-MM-DD] [--config RUTA] [--json]`, **seca por defecto**. |
| Parametros | `src/core/config_retencion_logs.json` (nuevo) | `dias_retencion_deleg: 7`, `max_grupos_deleg: 25`, `max_mb_deleg: 10`, `backups_ecosistema_log: 4`. |
| Pruebas | `src/core/test_retencion_logs.py` (nuevo) | 14 pruebas hermeticas (`tmp_path`, `ahora` inyectado, sin red ni procesos). |

### Reglas de la capa 2 (fail-closed: ante la duda, CONSERVAR)

1. **Allowlist estricta.** Solo se puede purgar `deleg_<tag>.{out.json,err.txt,meta.json,cierre.json,tope.json}`
   y `<nombre>.log.<N>`. Cualquier otro nombre (`radar_*`, `.db`, fixtures, `*.jsonl`) se conserva
   y se informa con su motivo. `aplicar()` revalida la allowlist por su cuenta: un plan fabricado a
   mano no puede borrar nada fuera de ella.
2. **Ledgers intocables.** Ningun `.jsonl` se borra, trunca ni rota: `delegacion_idempotencia.jsonl`
   (idempotencia + `totalCost` por flujo que leen `presupuesto.gasto_flujo` y el reporte FinOps),
   `model_provenance.jsonl` y `deleg_jeremy_retry_ledger.jsonl`. El costo y la idempotencia **no
   viven** en los `deleg_*` (FinOps lee solo el ledger JSONL y `finops_log`), asi que purgar
   salidas cerradas no pierde ni una linea de esas dos contabilidades.
3. **`logs/evals/` ni se enumera** (el banco de evaluacion del juez queda fuera del inventario).
4. **Despacho en curso = intocable.** Un grupo `deleg_<tag>.*` solo es purgable si existe
   `deleg_<tag>.cierre.json` (lo escribe `delegacion.cerrar_despacho`). Sin cierre se conserva
   siempre, aunque tenga 90 dias.
5. **Antiguedad conservadora:** se mide con el **archivo mas nuevo** del grupo (no el mas viejo) y
   por `mtime`; si un archivo no se puede leer, el grupo se conserva.
6. **Topes** despues de la edad: como maximo `max_grupos_deleg` grupos cerrados y `max_mb_deleg`
   de salidas de despacho; al excederse se purga **primero lo mas antiguo**.
7. **Backups `.log.N`:** se conservan los `backups_ecosistema_log` mas nuevos (indice menor); el
   `ecosistema.log` activo nunca se purga (lo rota la capa 1).

## Decisiones y por que

| Decision | Alternativa descartada | Motivo |
|---|---|---|
| Rotacion en `logging_config` + modulo de retencion aparte | Solo `--limpiar-logs` dentro de `delegacion.py` | H-12 tiene dos causas distintas: el log de la app (crece por escritura) y las salidas de despacho (crecen por archivos). Rotar resuelve la primera **para siempre**; purgar resuelve la segunda. Meter la purga en `delegacion.py` habria acoplado el ciclo de vida de los despachos a una tarea de mantenimiento. |
| `--aplicar` como unico opt-in; seco por defecto | Borrar al superar un umbral en cada arranque | Una purga automatica en un proceso que arranca muchas veces es un borrado silencioso. En seco por defecto, el operador ve el plan (y sus motivos) antes de autorizar. |
| Agrupar por `tag` y purgar el grupo completo | Borrar archivo por archivo por antiguedad | Borrar un `.out.json` y dejar su `.cierre.json` (o al reves) deja grupos huerfanos e ilegibles. El grupo es la unidad atomica del despacho. |
| `.cierre.json` como unico test de "cerrado" | `mtime`/edad | Es la senal real que escribe `cerrar_despacho`; la edad no distingue un despacho lento de uno terminado. |
| Techo de log 4 MiB x 4 backups | 1 MiB x 5 | Con 1-2 MiB el `ecosistema.log` vivo (3,4 MB) habria rotado **durante esta misma corrida**. 4 MiB deja margen, acota el crecimiento (~20 MiB) y evita mutar el log vivo mientras se auditaba. |
| Reabrir en `append` si falla el renombrado | Dejar que la excepcion suba | En Windows varios procesos del ecosistema escriben el mismo archivo; perder el log por un `PermissionError` de rotacion es peor que no rotar. |

## Incidente de delegacion (obligatorio de registrar)

La tarea pedia delegar la implementacion al rol `programador`:

```powershell
& .venv\Scripts\python.exe -m src.core.delegacion --agent programador --task "<diseno>" --flujo bloque-e-logs --tope-usd 0.03 --detach --espera 20
```

**Resultado: bloqueado por el cortacircuito** (`DelegacionBloqueadaError`: *"profundidad 1 >= 1. Un
agente terminal no puede re-delegar"*). Esta sesion ya corria como agente hijo
(`ECOSISTEMA_DELEGATION_DEPTH=1`), asi que `MAX_DEPTH=1` la bloqueo **antes** de invocar
`cline-cli`: no se lanzo ningun hijo y no hubo gasto. **No** se manipulo
`ECOSISTEMA_DELEGATION_DEPTH`. Siguiendo la instruccion del encargo ("si el cortacircuito lo
bloquea, implementalo tu mismo y anotalo"), la implementacion, las pruebas y la documentacion se
hicieron en esta misma sesion.

## Verificacion (evidencia)

| Comprobacion | Resultado |
|---|---|
| `pytest -q src/core/test_retencion_logs.py` | **14 passed** |
| `pytest -q` (suite completa) | **529 passed, 1 skipped** en 52 s |
| `ruff check .` | **All checks passed!** |
| Plan en seco sobre `logs/` real | 74 archivos: **24 purgables (12,91 MB)** / 50 conservados (26,50 MB); **10 grupos sin cierre** intactos; `ecosistema.log`, los 3 `.jsonl` y `evals/` conservados |
| Nada borrado en esta corrida | `logs/` sigue con **74 archivos / 41,1 MB**; `ecosistema.log` sin rotar (3,5 MB < 4 MiB); no existe ningun `.log.N` |
| `gen_indice_docs --check` | OK (ficha de esta bitacora + `INDICE.md` regenerado) |

Plan en seco real (extracto): los 24 purgables son grupos **cerrados** (1,2 a 2,0 dias) que exceden
el tope de 10 MB; entre ellos los dos mayores del directorio (7,2 MB y 3,4 MB).

## Limitaciones conocidas (declaradas, no ocultas)

1. **Grupos sin cierre de corridas interrumpidas** (10 en esta corrida, ~11 MB): el diseno **no**
   los toca porque no hay `.cierre.json` (restriccion dura del encargo). La via correcta es
   cerrarlos primero (`delegacion.cerrar_despacho` / `--monitor`), y a partir de ahi la retencion
   los purga por edad. Los que no tienen `meta.json` (formato antiguo) no se pueden cerrar y solo
   se reportan.
2. **El tope de MB puede adelantar la purga** de un grupo cerrado mas joven que los 7 dias: es
   deliberado (es un techo de espacio, no solo de edad) y el motivo del plan lo dice con la
   antiguedad exacta. Los grupos en curso no consumen ese presupuesto porque nunca se purgan.
3. La retencion **no se ejecuta sola**: no hay tarea programada. Decidir cuando purgar es del
   operador (`--aplicar`), por diseno (restriccion 5 del encargo).

## Comandos

```powershell
# Ver el plan (NO borra nada)
& .venv\Scripts\python.exe -m src.core.retencion_logs

# Purga real (opt-in explicito)
& .venv\Scripts\python.exe -m src.core.retencion_logs --aplicar

# Ajustar el techo del log de la aplicacion (sin tocar codigo)
$env:ECOSISTEMA_LOG_MAX_BYTES = 2097152; $env:ECOSISTEMA_LOG_BACKUPS = 5
```

## Archivos tocados

- `src/core/logging_config.py` (rotacion segura)
- `src/core/retencion_logs.py` (nuevo)
- `src/core/config_retencion_logs.json` (nuevo)
- `src/core/test_retencion_logs.py` (nuevo, 14 pruebas)
- `docs/bitacora_cline/25_retencion_logs.md` (este archivo), `docs/bitacora_cline/INDICE.md`, `INDICE.md`
