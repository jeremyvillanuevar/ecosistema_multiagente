---
tipo: bitacora
estado: historico
fecha: 2026-12-14
tema: Encargo 24b (S2.21): tope de costo y reporte FinOps
resumen: Tope de costo ejecutable por despacho y por flujo (vigilante, taskkill y estado detenido_por_tope) y reporte FinOps unificado de agentes + finops_log.
---

# Bitácora — Encargo 24b (S2.21, Bloque C): tope de costo ejecutable y reporte FinOps unificado (H-5/H-6)

- **Fecha:** 14-dic-2026
- **Rama:** `semana2`
- **Modo:** **camino directo** (autorizado en el encargo): agente hoja con el bucle completo de
  `.cline/rules/flujo_autonomo.md`, **incluido el push** vía `scripts\push_semana2.ps1`.
- **HEAD de partida:** `19966ab` (= `origin/semana2`).
- **Tarea:** `C:\Proyectos\encargos_cline\semana2\24b_S2.21_tope_costo_finops.md`.

## Tarea

Cerrar H-5 («el US$ 0.05 es texto; nadie lee `totalCost`») y H-6 («dos contabilidades sin
conciliar») de la auditoría del 14-dic: un tope de costo **ejecutable** por despacho y por flujo,
y **una sola vista** de `finops_log` (SQLite: radar, genealogía) + el ledger JSONL de agentes.

## Diseño

| Archivo | Qué hace |
|---|---|
| `src/core/config_presupuesto.json` (nuevo) | `tope_usd_por_despacho: 0.05`, `tope_usd_por_flujo: 0.05`, `intervalo_vigilancia_s: 2` |
| `src/core/presupuesto.py` (nuevo) | `costo_acumulado`, `gasto_flujo`, `verificar_presupuesto`, `PresupuestoSobrepasadoError`, `detener_proceso`, `pid_vivo`, `detener_por_tope`, `vigilar`, `reporte` + CLI `reporte`/`vigilar` |
| `src/core/delegacion.py` | flags `--tope-usd`/`--flujo`, bloqueo previo, vigilante en `--detach`, espera con sondeo de costo (detach y síncrono), cierre `detenido_por_tope`, `flujo`/`tope_usd` en `meta.json` y en el ledger |
| `src/core/test_presupuesto.py` (nuevo) | 20 pruebas herméticas del módulo |
| `src/core/test_delegacion.py` | 8 pruebas de integración (flujo agotado, tope efectivo, marcador, monitor) |
| `src/skills/despachador/SKILL.md` | 3 líneas: flags, estado `detenido_por_tope` y comando del reporte |

**Cómo se mide el costo.** La salida de cline-cli 3.0.76 (verificada en
`logs/deleg_1e676808a020.out.json`) trae, en cada evento `usage`, un `totalCost` **acumulado por
`agentId`**. `costo_acumulado` toma el **mayor** `totalCost` de cada `agentId`, los suma entre
agentes (los subagentes emiten los suyos con `parentAgentId`) y usa el
`run_result.usage.totalCost` si es mayor. Tolera líneas corruptas y archivo inexistente (0.0).
Sobre el log real: `costo_acumulado('logs/deleg_1e676808a020.out.json') = 0.000742995`, idéntico
al `totalCost` del `run_result` (comprobado en esta corrida).

**Cómo se hace cumplir el tope (tres capas, todas idempotentes por el marcador).**

1. **Antes de lanzar** (fail-closed): con `--flujo ID`, `verificar_presupuesto` suma el `totalCost`
   de las líneas del ledger con ese `flujo`. Si el gasto ya es `>=` el tope del flujo, **no se lanza
   nada**: el JSON sale con `"bloqueado_por_presupuesto": true` y la CLI devuelve **rc 4**.
   Tope efectivo del despacho = `min(--tope-usd, saldo del flujo)` (saldo redondeado a 6 decimales).
2. **Vigilante en segundo plano** (`--detach`): tras lanzar al hijo se lanza
   `python -m src.core.presupuesto vigilar --salida ... --pid ... --tope ...` con los mismos flags
   de creación que el hijo. Sondea cada ~2 s (`intervalo_vigilancia_s`) y, si el costo supera el
   tope, mata el **árbol** del proceso (`taskkill /PID <pid> /T /F`, lista de argumentos, sin
   `shell=True`) y escribe `deleg_<tag>.tope.json`
   (`{"estado":"detenido_por_tope","costo_usd","tope_usd","pid","ts"}`). Sale solo cuando el hijo
   termina (`done`/`run_result`) o cuando el pid ya no existe.
3. **Doble seguro en la espera**: la espera acotada del `--detach` y `monitorizar_salida` comprueban
   `costo_acumulado` contra el `tope_usd` de `meta.json` en cada vuelta; si el marcador ya existe,
   **no se vuelve a matar** (idempotencia) y el cierre es `detenido_por_tope`.

`cerrar_despacho` cierra un despacho detenido como `detenido_por_tope` **aunque no haya
`run_result`**: anota en el ledger `totalCost = costo_acumulado` (los `usage` ya emitidos), `flujo`
y `agent_id`, y `monitorizar_salida` devuelve `completado: false` con ese estado. La lógica de
procedencia de la tarea 24 no cambia.

**Límites (honestos).**

- El tope se aplica **por sondeo** (~2 s): el gasto puede pasarse por el costo de una iteración.
  Es un freno, no un contador exacto. Bajar `intervalo_vigilancia_s` reduce el exceso y sube el
  coste de disco.
- `taskkill /T` mata el árbol del proceso, pero un nieto que se haya desprendido (nuevo grupo de
  procesos) puede sobrevivir.
- `costo_acumulado` mide lo que el CLI **informa** (`totalCost`); si el proveedor no lo informa,
  el costo se ve como 0 y el tope no salta (el reporte lo muestra como «sin costo registrado»).
- El tope por flujo depende de que los despachos del flujo se cierren (línea con `totalCost` en el
  ledger); un despacho interrumpido antes de cerrar no suma hasta que se cierre.

## Pruebas

| Momento | Comando | Resultado |
|---|---|---|
| Línea base (14-dic, `19966ab`) | `pytest -q` | **489 passed, 1 skipped** (el encargo decía 481; el HEAD actual ya tenía 489, todo en verde) |
| Línea base | `ruff check .` | limpio |
| Tras los cambios | `pytest -q` | **514 passed, 1 skipped** (+25: 17 de `test_presupuesto.py` y 8 de integración en `test_delegacion.py`) |
| Tras los cambios | `ruff check .` | limpio |
| SSOT | `candado_ssot --check` | `ok: true`, rc 0 (no se selló nada) |
| Auditoría de secretos | `audit_secrets` | sin `POSIBLE SECRETO` |

Cambio de diseño en las pruebas: el modo **síncrono** ya no usa `subprocess.run` (necesita vigilar el
costo durante la espera), así que las 6 pruebas que lo simulaban ahora parchean
`subprocess.Popen` con `_PopenFalso`. Las pruebas siguen siendo herméticas (`tmp_path`, sin red, sin
procesos reales: `taskkill` siempre inyectado).

## Reporte real (solo lectura, datos reales del ecosistema)

`python -m src.core.presupuesto reporte` (14-dic):

```
Periodo: (inicio) .. (hoy) | filas con costo: 216 | total: US$ 9.552632
Por fuente:  finops_log  US$ 9.552632
Por dia (Lima, UTC-5): 2026-12-06 1.85 | 2026-12-09 0.05 | 2026-12-12 2.90 | 2026-12-13 1.852538 | 2026-12-14 2.900095
Por rol: AgenteTranscriptor 9.55 | analista 0.001822 | curador 0.000810
Por modelo: openrouter-gpt-4o 9.55 | @preset/ejecutor-cohere-fp8 0.002632
Lineas del ledger sin costo registrado: 4
finops_log: shared/db/ecosistema.db (leida en solo lectura)
```

Hallazgo honesto: **hoy la fuente `agentes` está vacía** porque el ledger real
(`logs/delegacion_idempotencia.jsonl`, 23 líneas) no tiene **ningún** cierre con `totalCost`: 2
líneas antiguas sin `estado`, 2 `completado` sin métricas y 19 `lanzado`. Las 4 «sin costo
registrado» son esas. Desde ahora, cada despacho cerrado (o detenido por tope) deja su `totalCost`
y el reporte lo sumará en la fuente `agentes`. No se reescribió el ledger real.

## Revisión con agy

**revisión agy: omitida por indicación del encargo (cuota).** No se ejecutó `agy` ni
`scripts\revisar_con_agy.ps1`; no se falsifica ninguna revisión.

| Hallazgo | Gravedad agy | Veredicto | Motivo | Acción |
|---|---|---|---|---|
| — | — | — | Sin revisión de agy (omitida por indicación del encargo) | — |

## Correcciones hechas durante la corrida

- El primer intento de adaptar `test_delegacion.py` con `Get-Content | Set-Content` de PowerShell
  corrompió la codificación UTF-8 del archivo (mojibake): se restauró con `git checkout --` y las
  sustituciones se rehicieron con Python leyendo/escribiendo en UTF-8.
- `_supera_tope` pasa `detener=presupuesto.detener_proceso` en la **llamada** (no como default
  enlazado en la definición): así las pruebas pueden inyectar el `taskkill` falso con `monkeypatch`.

## Dependencias nuevas

Ninguna. Solo biblioteca estándar (`json`, `sqlite3`, `subprocess`, `ctypes`, `tempfile`, `shutil`).

## Costo estimado

Sin despachos reales ni llamadas de red (solo `pytest`, `ruff`, `candado_ssot --check`,
`presupuesto reporte`, `gen_indice_docs` y la auditoría de secretos). Estimación gruesa por volumen
de contexto: **< US$ 0.10**, dentro del tope del encargo; no hay contador fiable en esta corrida.

## Pendientes para Jeremy / Nexo

- El tope del **flujo** exige disciplina: usar el mismo `--flujo ID` en todas las corridas de una
  misma tarea larga (p. ej. `--flujo encargo-24c`).
- Si se quiere bajar el exceso del sondeo, `intervalo_vigilancia_s: 1` (más lecturas de disco).
- Sigue pendiente el **C3** de la auditoría en su forma literal (que `cerrar_despacho` escriba
  también en `finops_log` con `sistema='agentes'`): este encargo pidió **solo lectura** de la base,
  así que el reporte une las dos fuentes sin duplicar filas. Si se escribe en `finops_log`, el
  reporte contaría dos veces el mismo costo: habría que decidir una sola fuente de verdad.
- El ledger real no tiene cierres con métricas: conviene correr `--monitor` (o el cierre del
  `--detach`) tras cada despacho para que la fuente `agentes` empiece a poblarse.

## Corrección 24c (S2.21b): la vía síncrona no deja hijos huérfanos al vencer el timeout

- **Fecha:** 14-dic-2026 · **Rama:** `semana2` · **HEAD de partida:** `9c84b36` (= `origin/semana2`).
- **Tarea:** `C:\Proyectos\encargos_cline\semana2\24c_S2.21b_sincrono_sin_huerfanos.md`
  (camino directo, agente hoja, con push; sin despachos reales ni `taskkill` reales en pruebas).

### Problema (revisión de Nexo del commit `9c84b36`)

La vía síncrona de `lanzar_agente_rol` pasó de `subprocess.run(..., timeout=...)` (que **mataba**
al hijo al vencer la espera) a `Popen` + `_esperar_hijo(...)`. Si vencía `timeout` (o el hijo no
moría 5 s después de superar el tope), `_esperar_hijo` devolvía `_SIGUE_CORRIENDO`, el código hacía
`rc = proc.returncode` (`None`) y el `finally` borraba el directorio temporal **con el hijo aún
vivo** escribiendo en él: hijo huérfano gastando, sin tope ni registro.

### Corrección (`src/core/delegacion.py`, solo la vía síncrona)

Si `_esperar_hijo` devuelve `_SIGUE_CORRIENDO`:

1. `presupuesto.detener_proceso(proc.pid)` detiene el **árbol** del hijo (`taskkill /T /F`).
2. `proc.wait(timeout=10)`; si aún así expira (`TimeoutExpired`) se registra `logger.error`.
3. `rc = proc.returncode` si ya lo hay, o `-1` si no.
4. `logger.error` con «timeout» — o «tope» si existe el marcador `*.tope.json`.
5. El resultado trae `"timeout": true` y `estado = "detenido_por_timeout"`; el ledger **no** anota
   `completado` (un despacho cortado no envenena la idempotencia; el reintento vuelve a correr).

Con el marcador de tope presente el comportamiento previo se conserva (`detenido_por_tope` en el
ledger) y no se marca `timeout`.

### Pruebas

| Momento | `pytest -q` | `ruff check .` |
|---|---|---|
| Línea base (`9c84b36`) | 514 passed, 1 skipped (43.89 s) | limpio |
| Tras el cambio | **515 passed, 1 skipped** (51.42 s) | limpio |

Prueba nueva en `src/core/test_delegacion.py`:
`test_sincrono_vencido_detiene_el_arbol_y_no_anota_completado` — `Popen` falso cuyo `wait` siempre
lanza `TimeoutExpired` hasta que `detener_proceso` (sustituido con `monkeypatch`) lo marca; con
`timeout=1` comprueba que `detener_proceso` se llama **una vez** con el pid, que el resultado trae
`"timeout": true` y `returncode` entero, que el log de error dice «timeout» y que el ledger no
tiene `completado`.

### Revisión con agy

**revisión agy: omitida por indicación del encargo.** No se ejecutó `agy` ni
`scripts\revisar_con_agy.ps1`; no se falsifica ninguna revisión.

### Dependencias nuevas

Ninguna.

