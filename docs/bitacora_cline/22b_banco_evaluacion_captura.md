---
tipo: bitacora
estado: historico
fecha: 2026-12-14
tema: Encargo 22b (S2.18b): captura de la salida del despacho
resumen: El banco despacha con --detach/--monitor y captura texto, costo y cierre; sin respuesta o timeout no se juzgan ni puntúan.
---

# Bitácora — Encargo 22b (S2.18b): captura de la salida del despacho en el banco

- **Fecha:** 14-dic-2026
- **Rama:** `semana2`
- **Modo:** **camino directo** (autorizado por Jeremy en el encargo): agente hoja con el bucle
  completo de `.cline/rules/flujo_autonomo.md`, **incluido el push** con `scripts\push_semana2.ps1`.
- **HEAD de partida:** `a5203b9` (= `origin/semana2`, commit de la tarea 22; `main` en `f686641`)
- **Tarea:** `22b_S2.18b_banco_evaluacion_captura.md` (fuera del repo).

## Tarea

Corregir los dos defectos que aparecieron en la primera corrida real del banco
(`ejecutar_evals --tareas 3`):

1. **Captura:** el despacho se hacía en primer plano (`--agent ... --timeout ... --force`) y
   `logs/deleg_<tag>.out.json` **solo lo escribe el modo `--detach`**. Resultado: texto vacío,
   costo 0, cierre `null` y rc 0; el juez recibió una respuesta vacía y puso 0 a los 3 casos
   (agente real: US$ 0; juez: US$ 0.0004).
2. **Respuesta vacía:** no debe llegar al juez. El caso queda `sin_respuesta` (sin llamada al
   juez, `puntaje: null`, contado aparte). Un 0 por «el banco no capturó nada» es un dato falso.

## Archivos tocados (los de la lista del encargo)

| Archivo | Qué cambia |
|---|---|
| `src/systems/evals/ejecutar_evals.py` | `comando_despacho` con `--detach --espera`, parseo del JSON de lanzamiento, vigilancia con `monitorizar_salida` hasta `done` o timeout, captura de texto/costo/cierre, estados `sin_respuesta` y `timeout`, totales y línea de consola |
| `src/systems/evals/clon.py` | `terminar_procesos_del_clon`: termina solo procesos cuyo `CommandLine` contenga la ruta del clon (excluye al propio PowerShell) antes de borrar el clon |
| `src/systems/evals/test_ejecutar_evals.py` | 9 pruebas nuevas: captura con `--detach`+monitor, salida inexistente, timeout con terminación, sin respuesta sin juez, promedio sin `null`, costo acumulado que detiene, clon borrado/principal intacto, parseo con logs |
| `shared/BANCO_EVALUACION.md` | Documenta el circuito de captura y los estados `sin_respuesta` y `timeout` |
| `docs/bitacora_cline/22b_banco_evaluacion_captura.md` | Esta bitácora |
| `docs/bitacora_cline/INDICE.md` | Línea de la bitácora 22b |
| `INDICE.md` | **generado** por `src.core.gen_indice_docs` (nunca a mano) |

No se tocaron `config_roles_modelos.json`, `ssot_gobernanza.json`, `src/core/delegacion.py`,
`.env*`, `providers.json`, genealogía real, ni los `radar_*` sin rastrear.

## Decisiones

- **`--detach` + monitor, no primer plano.** `--detach` es el único modo que escribe
  `deleg_<tag>.out.json`; si el hijo no termina dentro de `--espera 20`, se vigila con
  `monitorizar_salida` (la espera ocurre dentro de Python: una sola invocación, sin comandos
  de shell repetidos) hasta el evento `done` o el timeout del caso.
- **Parseo robusto del lanzamiento.** El CLI imprime el JSON con `indent=2` y los logs previos
  llevan llaves (kwargs del decorador de auditoría): se busca, de derecha a izquierda, el
  último objeto JSON completo que contenga `salida`. Si no aparece, se usa la salida más
  reciente del clon (`_ultima_salida`).
- **rc del caso manda por el cierre.** `completado` y `procedencia_rechazada` cuentan como
  rc 0 (la procedencia rechazada es un pendiente conocido y no un fallo del caso); `fallido`
  da rc 1. Sin cierre, manda `done.reason` o el rc del lanzamiento.
- **Respuesta vacía o inexistente → `sin_respuesta`.** No hay llamada al juez, `puntaje: null`
  (excluido del promedio) y se cuenta en los totales (`sin_respuesta`).
- **Timeout → `timeout`.** Sin juez ni puntaje. Antes de borrar el clon se termina el hijo
  (`terminar_procesos_del_clon`): filtra por la ruta del clon en `CommandLine`, excluye al
  PowerShell de la consulta y nunca toca la app de Cline ni otros procesos.
- **Costo del agente:** se lee de `run_result.usage.totalCost` y se suma al acumulado que
  gobierna el tope (ahora sí hay salida que capturar). El clon se borra siempre en `finally`
  y el `git status` del principal se compara antes/después.
- **Sin `ECOSISTEMA_DELEGATION_DEPTH`:** el hijo corre con `env_limpio()` y el comando no fija
  la variable (una prueba lo verifica en comando y entorno).


## Pruebas

| Momento | Comando | Resultado |
|---|---|---|
| Línea base (HEAD `a5203b9`) | `& .venv\Scripts\python.exe -m pytest -q` | **427 passed**, 17 warnings |
| Línea base | `& .venv\Scripts\python.exe -m ruff check .` | `All checks passed!` |
| Después | `& .venv\Scripts\python.exe -m pytest -q` | **436 passed**, 17 warnings |
| Después | `& .venv\Scripts\python.exe -m ruff check .` | `All checks passed!` |
| Humo capa 1 (gratis) | `& .venv\Scripts\python.exe -m src.systems.evals.ejecutar_evals --solo-ruteo` | 17/20 (exactitud 0.850); misroutes R02, R03, R11 |

Rondas de corrección: una, en las pruebas nuevas (el fake de salida escribía `run_result`,
que `buscar_evento_done` usa como respaldo y saltaba el monitor; se separó `run_result=False`
para simular al hijo aún corriendo). No se tocó ninguna prueba existente.

No se corrió `--tareas` con dinero (el encargo lo prohíbe): solo `--solo-ruteo`.

## Revisión con agy

**revisión agy: omitida por indicación del encargo (sin revisión agy).** El encargo 22b ordena
expresamente no correr `agy` ni `scripts\revisar_con_agy.ps1`. No se falsifica ninguna revisión.

| Hallazgo | Gravedad agy | Veredicto | Motivo | Acción |
|---|---|---|---|---|
| — | — | — | Sin revisión de agy (omitida por indicación del encargo) | — |

## Pendientes para Jeremy / Nexo

- **Corrida real pendiente:** la captura corregida se validó con despacho simulado; la primera
  corrida con dinero (`--tareas 3`) la hace Nexo y debe mostrar texto, costo y cierre reales.
- **Procedencia `UNKNOWN`:** los despachos reales siguen cerrando con
  `procedencia_rechazada / UNKNOWN` (pendiente conocido). No es fallo del caso: se registra en
  `cierre` y el texto se juzga igual si existe.
- **`error_despacho` conserva `puntaje: 0.0`** (excepción del propio despacho, no respuesta
  vacía): si se prefiere `null` como en `sin_respuesta`, es un cambio de una línea en una
  tarea futura.

## Dependencias nuevas

Ninguna. Solo biblioteca estándar (`json`, `subprocess`, `time`, `pathlib`) y módulos
existentes (`src.core.delegacion.monitorizar_salida`, `src.systems.evals.clon`).

## Costo estimado

Corrida acotada sin llamadas al juez ni despachos reales (solo `--solo-ruteo`): por debajo del
tope de US$ 0.08 del encargo.
