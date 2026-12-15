---
tipo: bitacora
estado: historico
fecha: 2026-12-14
tema: Encargo 24 (S2.20): procedencia desde run_result.model
resumen: El modelo se lee del run_result (primer nivel) y el cierre sin fuente queda como completado_no_verificado (anotado, nunca MATCH); se corrige la bitacora 23.
---

# Bitácora — Encargo 24 (S2.20): procedencia real del modelo (fin del «UNKNOWN») y corrección de la bitácora 23

- **Fecha:** 14-dic-2026
- **Rama:** `semana2`
- **Modo:** **camino directo** (autorizado en el encargo): agente hoja con el bucle de
  `.cline/rules/flujo_autonomo.md`, **con push** vía `scripts\push_semana2.ps1`.
- **HEAD de partida:** `b118871` (= `origin/semana2`).
- **Tarea:** `C:\Proyectos\encargos_cline\semana2\24_S2.20_procedencia_run_result.md`.

## Tarea

Todo despacho cerraba como `procedencia_rechazada / procedencia=UNKNOWN` y el ledger
(`logs/delegacion_idempotencia.jsonl`) nunca anotaba `completado`. Causa: el código solo buscaba el
objeto `model` dentro de eventos `agent_event`, y el docstring afirmaba que «`run_result` NO trae
modelo». **Ya no es cierto:** en cline-cli 3.0.76 (14-dic) ningún `agent_event` trae `model` y el
`run_result` sí lo trae, como objeto de primer nivel.

## Evidencia (leída de los logs reales, sin modificarlos)

Comprobado con Python sobre los 6 `logs/deleg_*.out.json` más recientes:

- Tipos de `agent_event` presentes: `iteration_start`, `content_start`, `content_update`,
  `content_end`, `usage`, `iteration_end`, `done`. **Ninguno** trae `model`.
- El `run_result` final sí trae `model` de primer nivel:
  - `deleg_1e676808a020`: `{"id": "@preset/ejecutor-cohere-fp8", "provider": "openrouter"}`
  - `deleg_1f15a2841a52`: `{"id": "deepseek/deepseek-v4.1-flash", "provider": "openrouter", "info": {...}}`
- Con el código nuevo, esas dos salidas reales dan **MATCH** con `origen=run_result` (ejecución de
  solo lectura sobre los logs; no se reescribió nada):
  ```
  logs/deleg_1e676808a020.out.json -> (('@preset/ejecutor-cohere-fp8', 'openrouter'), 'run_result') | veredicto= MATCH
  logs/deleg_1f15a2841a52.out.json -> (('deepseek/deepseek-v4.1-flash', 'openrouter'), 'run_result') | veredicto= MATCH
  ```

**Límite honesto:** `run_result.model` es lo que cline-cli **informa** haber usado (mismo nivel de
confianza que la fuente anterior, el `agent_event`). No prueba qué endpoint de OpenRouter respondió
ni qué modelo hay detrás de un `@preset` (`@preset/ejecutor-cohere-fp8` es un preset del proveedor).

## Archivos tocados

| Archivo | Qué cambia |
|---|---|
| `src/core/gate_modelos.py` | **Nueva** `extraer_modelo_run_result(obj)` (pura, solo primer nivel); `verificar_procedencia_evento` acepta `origen` y lo guarda en `Procedencia.origen`; docstrings corregidos |
| `src/core/delegacion.py` | `buscar_modelo_agent_event` → **`buscar_modelo_despacho`** (último `run_result` con modelo, origen `run_result`; si no, primer `agent_event`, origen `agent_event`); `cerrar_despacho` con el estado nuevo; `monitorizar_salida` y el modo `--detach` usan `ESTADOS_COMPLETADOS` |
| `src/core/test_gate_modelos.py` | 4 pruebas nuevas de `extraer_modelo_run_result` y del `origen` (las de `agent_event` se conservan) |
| `src/core/test_delegacion.py` | `_linea_run_result` acepta `modelo=(id, provider)` (forma real) y sin él reproduce la forma antigua; 3 pruebas nuevas (MATCH por `run_result`, MISMATCH por `run_result`, `run_result` manda sobre un `agent_event`); la de UNKNOWN pasa a esperar `completado_no_verificado`; la de detach sin modelo se ajusta al estado nuevo |
| `src/systems/evals/ejecutar_evals.py` | **Solo** `_CIERRES_NO_FALLIDOS`: agrega `completado_no_verificado` (si no, el banco contaría como fallo un despacho exitoso sin fuente de modelo) |
| `src/systems/evals/test_ejecutar_evals.py` | 1 prueba nueva: `completado_no_verificado` → rc 0 en `_rc_de_cierre` |
| `docs/bitacora_cline/23_bloque_b_ruteo.md` | **Solo** el punto C: actualización bajo «Pendiente de Nexo» (sin borrar el texto histórico) |
| `docs/bitacora_cline/24_procedencia_run_result.md` | Esta bitácora |
| `docs/bitacora_cline/INDICE.md` | Línea de la bitácora 24 |
| `INDICE.md` | **Generado** por `src.core.gen_indice_docs` (nunca a mano) |

No se tocaron el SSOT (`config_roles_modelos.json`, `ssot_gobernanza.json`) ni su sello,
`test_candado_ssot.py`, `.env*`, `providers.json`, `shared/db/`, `logs/` (solo lectura), datos
genealógicos ni los `radar_*` sin rastrear.

## Diseño del cambio

1. **Fuente de procedencia.** `extraer_modelo_run_result` no busca recursivamente: el campo es de
   primer nivel. Devuelve `(id, provider o None)` solo si `type == "run_result"` y `model` es un dict
   con `id` str no vacío.
2. **`buscar_modelo_despacho(ruta) -> ((id, provider), origen) | None`.** Primero el **último**
   `run_result` con modelo (origen `run_result`); si no hay, el **primer** `agent_event` con modelo
   (origen `agent_event`, compatibilidad). Si conviven las dos fuentes gana el `run_result`: un
   MISMATCH ahí no se tapa con un `agent_event` que coincida (probado).
3. **Estados del cierre** (`cerrar_despacho`):
   - `MATCH` + éxito → `completado`, ledger con `verificado: true` y `origen_procedencia`.
   - `MISMATCH` (o `ROL_DESCONOCIDO`) → `procedencia_rechazada`, **sin** línea completado (no se relajó).
   - `UNKNOWN` + éxito → **`completado_no_verificado`**: **sí** se anota en el ledger (la idempotencia
     funciona) con `procedencia: "UNKNOWN"` y `verificado: false`, y `logger.warning` explícito. Nunca
     se presenta como MATCH.
   - `UNKNOWN` sin éxito → `fallido` (no se anota).
4. **`ESTADOS_COMPLETADOS = ("completado", "completado_no_verificado")`** gobierna `monitorizar_salida`
   y el `completado` del modo `--detach`.
5. `Procedencia.origen` queda en `logs/model_provenance.jsonl` (`run_result`, `agent_event` o
   `desconocido` si no hubo ninguna fuente).

## Pruebas

| Momento | Comando | Resultado |
|---|---|---|
| Línea base (HEAD `b118871`) | `& .venv\Scripts\python.exe -m pytest -q` | **481 passed, 1 skipped**, 17 warnings (37.63 s) |
| Línea base | `& .venv\Scripts\python.exe -m ruff check .` | `All checks passed!` |
| Después (dirigidas) | `... -m pytest src/core/test_gate_modelos.py src/core/test_delegacion.py src/systems/evals/test_ejecutar_evals.py src/systems/evals/test_clon.py -q` | **123 passed** |
| Después | `... -m pytest -q` | **489 passed, 1 skipped**, 17 warnings (34.18 s) |
| Después | `... -m ruff check .` | `All checks passed!` |
| Después | `... -m src.core.candado_ssot --check` | rc 0 |
| Después | `... -m src.systems.radar.audit_secrets` | limpio (sin `POSIBLE SECRETO`) |

Rondas de corrección: una (la prueba de detach sin modelo esperaba `completado=False`; el estado
nuevo anota el cierre, así que se ajustó a `completado_no_verificado` + `verificado: false`,
conservando la aserción de que la procedencia NO es MATCH).

Las pruebas son herméticas: fixtures JSONL en `tmp_path` con la **forma** real (sin red, sin
`logs/` reales). No se re-cerraron en seco los logs reales (fuera del alcance).

## Revisión con agy

**revisión agy: omitida por indicación del encargo (cuota).** No se ejecutó `agy` ni
`scripts\revisar_con_agy.ps1`; no se falsifica ninguna revisión.

| Hallazgo | Gravedad agy | Veredicto | Motivo | Acción |
|---|---|---|---|---|
| — | — | — | Sin revisión de agy (omitida por indicación del encargo) | — |

## Dependencias nuevas

Ninguna. Solo biblioteca estándar y módulos existentes.

## Costo estimado

Sin despachos reales ni llamadas de red (solo `pytest`, `ruff`, `candado_ssot --check`,
`gen_indice_docs` y la auditoría de secretos): muy por debajo del tope de US$ 0.08 del encargo.

## Pendientes para Jeremy / Nexo

- Los despachos reales deberían cerrar ya en `completado` (MATCH) o, si el CLI no informa el modelo,
  en `completado_no_verificado` (anotado y visible), nunca en `procedencia_rechazada / UNKNOWN`.
- **Límite del `@preset`:** `arquitecto-ecosistema` informa `@preset/ejecutor-cohere-fp8`; eso es lo
  que dice el CLI, no la garantía de qué modelo del proveedor respondió. Si se quiere probar el
  endpoint real, hace falta un id de generación del proveedor (hoy no aparece en la salida).
- El `completado_no_verificado` también se considera no-fallido en el banco de evaluación (S2.18).

