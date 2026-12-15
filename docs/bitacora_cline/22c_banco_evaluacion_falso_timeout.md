---
tipo: bitacora
estado: historico
fecha: 2026-12-14
tema: Encargo 22c (S2.18c): sin falso timeout en el banco
resumen: La vigilancia del banco se ancla en el archivo (done/run_result) y no en `completado`; el cierre procedencia_rechazada ya no produce un falso timeout de 600 s.
---

# Bitácora — Encargo 22c (S2.18c): el banco no debe esperar un `done` que ya llegó

- **Fecha:** 14-dic-2026
- **Rama:** `semana2`
- **Modo:** **camino directo** (autorizado por Jeremy en el encargo): agente hoja con el bucle
  completo de `.cline/rules/flujo_autonomo.md`, **incluido el push** con `scripts\push_semana2.ps1`.
- **HEAD de partida:** `51c864b` (= `origin/semana2`, commit de la tarea 22b; `main` en `f686641`)
- **Tarea:** `22c_S2.18c_banco_evaluacion_falso_timeout.md` (fuera del repo).

## Tarea

Corregir el falso `timeout` del banco: en la 2.ª corrida real (`ejecutar_evals --tareas 3`,
`logs/evals/resultados_20261214_190414.json`) T01 y T02 cerraron en 14 s y 26 s
(`iterations` 2 y 4, `durationMs` 14782 y 26109, costo real 0.00045 y 0.00108), pero el banco
las marcó `estado=timeout` tras **601 s**, sin juez ni puntaje.

## Causa confirmada (leyendo el código, sin adivinar)

- `src/core/delegacion.py:624` `monitorizar_salida`: cuando encuentra el evento `done` llama a
  `cerrar_despacho` y en la línea **663** fija
  `resultado["completado"] = cierre["estado"] == "completado"`. Con el cierre habitual de hoy
  (`procedencia_rechazada`, procedencia UNKNOWN) el monitor devuelve `completado=False`
  **aunque el `done` ya esté escrito** en el `out.json`.
- `src/systems/evals/ejecutar_evals.py:139` `_vigilar` (antes del cambio) solo miraba esa señal:
  `if estado.get("completado"): return False` (línea 148), y al no ponerse nunca en `True` con
  `procedencia_rechazada` seguía sondeando hasta `limite` (`timeout_agente_s` = 600 s) → caso
  `timeout`, sin juez y sin puntaje. Además malgastaba hasta 600 s por caso.

## Archivos tocados (los de la lista del encargo)

| Archivo | Qué cambia |
|---|---|
| `src/systems/evals/ejecutar_evals.py` | Nuevo `_hay_cierre(ruta)` (evento `done` **o** `run_result`); `_vigilar` sale en cuanto hay cierre y solo devuelve timeout si el límite se cumple **sin** `done`; `despachar_en_clon` usa `_hay_cierre` y re-chequea tras el límite (carrera) antes de marcar timeout y terminar el hijo |
| `src/systems/evals/test_ejecutar_evals.py` | 4 pruebas nuevas: (a) monitor sin `completado` con `done`+`procedencia_rechazada` no espera el límite y llega al juez; (b) sin `done` hasta el límite → `timeout`; (c) `done` justo en el límite → no es timeout; (d) `done` que aterriza tras el límite (carrera) → se captura |
| `shared/BANCO_EVALUACION.md` | Aclara que la vigilancia se ancla en el archivo y que `procedencia_rechazada` no impide capturar la respuesta |
| `docs/bitacora_cline/22c_banco_evaluacion_falso_timeout.md` | Esta bitácora |
| `docs/bitacora_cline/INDICE.md` | Línea de la bitácora 22c |
| `INDICE.md` | **generado** por `src.core.gen_indice_docs` (nunca a mano) |

No se tocaron `config_roles_modelos.json`, `ssot_gobernanza.json`, `src/core/*`,
`.env*`, `providers.json`, genealogía real, ni los `radar_*` sin rastrear.

## Decisiones

- **La vigilancia se ancla en el archivo, no en `completado`.** `_hay_cierre(ruta)` comprueba
  `buscar_evento_done(ruta) is not None` (que ya usa el `run_result` como respaldo) **o**
  `buscar_run_result(ruta) is not None`. `completado` del monitor sigue valiendo como señal
  adicional, pero no es la única.
- **Timeout real solo si el límite se cumple sin cierre.** Si al llegar al límite existe el
  `done` (carrera), el caso **no** es timeout: se toma texto, costo y cierre como cualquier otro.
- **No se toca `src/core/delegacion.py`** (lo prohíbe el encargo): el monitor sigue devolviendo
  `completado=False` con `procedencia_rechazada`; el banco deja de depender de esa señal.
- **Pruebas herméticas:** monitor, despacho y reloj simulados (`_Reloj` avanza al leerse y cuenta
  las lecturas); sin red, sin Cline y sin clon real. En (a) se verifica que el reloj no consume
  más de un intervalo (inicio + límite + un sondeo) y que el caso llega al juez con el texto.

## Pruebas

| Momento | Comando | Resultado |
|---|---|---|
| Línea base (HEAD `51c864b`) | `& .venv\Scripts\python.exe -m pytest -q` | **436 passed**, 17 warnings |
| Línea base | `& .venv\Scripts\python.exe -m ruff check .` | `All checks passed!` |
| Después | `& .venv\Scripts\python.exe -m pytest -q` | **440 passed**, 17 warnings |
| Después | `& .venv\Scripts\python.exe -m ruff check .` | `All checks passed!` |
| Humo capa 1 (gratis) | `& .venv\Scripts\python.exe -m src.systems.evals.ejecutar_evals --solo-ruteo` | 17/20 (exactitud 0.850); misroutes R02, R03, R11 |

Rondas de corrección: una, en la prueba (c) (la aserción del reloj no describía bien el sondeo
que encuentra el `done`). No se tocó ninguna prueba existente. No se corrió `--tareas` con dinero
(el encargo lo prohíbe): solo `--solo-ruteo`.

## Revisión con agy

**revisión agy: omitida por indicación del encargo (sin revisión agy).** El encargo 22c ordena
expresamente no correr `agy` ni `scripts\revisar_con_agy.ps1`. No se falsifica ninguna revisión.

| Hallazgo | Gravedad agy | Veredicto | Motivo | Acción |
|---|---|---|---|---|
| — | — | — | Sin revisión de agy (omitida por indicación del encargo) | — |

## Pendientes para Jeremy / Nexo

- **Corrida real pendiente:** validado con monitor y despacho simulados; la próxima corrida con
  dinero (`--tareas 3`) la hace Nexo y debe mostrar T01/T02 `ok` con juez y puntaje, sin esperar
  los 600 s.
- **Procedencia `UNKNOWN`:** los despachos reales siguen cerrando con
  `procedencia_rechazada / UNKNOWN` (pendiente conocido); ya no bloquea la captura.

## Dependencias nuevas

Ninguna. Solo biblioteca estándar y módulos existentes (`buscar_evento_done`,
`buscar_run_result` de `src.core.delegacion`).

## Costo estimado

Corrida acotada sin llamadas al juez ni despachos reales (solo `--solo-ruteo`): por debajo del
tope de US$ 0.06 del encargo.

  `done` (carrera), el caso **no** es timeout: se toma texto, costo y cierre como cualquier otro.
- **No se toca `src/core/delegacion.py`** (lo prohíbe el encargo): el monitor sigue devolviendo
  `completado=False` con `procedencia_rechazada`; el banco deja de depender de esa señal.
- **Pruebas herméticas:** monitor, despacho y reloj simulados (`_Reloj` avanza al leerse y cuenta
  las lecturas); sin red, sin Cline y sin clon real. En (a) se verifica que el reloj no consume
  más de un intervalo (inicio + límite + un sondeo) y que el caso llega al juez con el texto.
