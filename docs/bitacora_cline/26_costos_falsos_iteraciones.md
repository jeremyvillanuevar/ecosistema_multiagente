---
tipo: bitacora
estado: historico
fecha: 2026-12-14
tema: Encargo 26 (E4): costos falsos, iteraciones y tope de flujo
resumen: pytest ya no escribe en la base REAL (guardia en conftest.py + prueba guardiana), el limite de iteraciones es ejecutable (detenido_por_iteraciones) y --tope-flujo-usd sobreescribe el tope del flujo.
---

# Bitacora - Encargo 26 (Bloque E4): costos falsos, iteraciones y tope de flujo

- **Fecha:** 14-dic-2026
- **Rama:** `semana2`
- **Modo:** topologia **A** (aprobada por Jeremy el 14-dic-2026): el arquitecto raiz (profundidad 0)
  disena, despacha UN salto al programador (profundidad 1, **hoja**, no re-delega), revisa el
  resultado, corrige lo menor y sube el. `MAX_DEPTH = 1` sin cambios.
- **Encargo:** `encargos_cline/semana2/26_costos_falsos_iteraciones.md`.
- **Revision agy: omitida por indicacion del encargo.**
- **Sin push del agente:** el commit lo sube el arquitecto con el script del flujo.

## Tarea

`src/systems/genealogia/grafo_genealogia.py` tenia un mock que llamaba a `registrar_costo(...)` y
`registrar_costo` insertaba en la base **REAL** `shared/db/ecosistema.db` (tabla `finops_log`). El
camino lo ejecuta `test_grafo_genealogia.py::test_flujo_manuscrito_interrupcion` al reanudar el
`interrupt`: cada corrida de `pytest` agregaba una fila falsa de US$ 0,05. Medido al empezar el
encargo: **228 filas**, de ellas **203 de `AgenteTranscriptor` = US$ 10,15** en el mes, con la
alerta de Telegram de US$ 7 ya disparada por ruido. Objetivo: que ninguna corrida de pruebas pueda
escribir ahi (sin borrar filas: la limpieza la hace Nexo), y de paso hacer ejecutables el freno de
iteraciones y el tope del flujo por CLI.

## Diseno por bloque

### Bloque 1 - La base real deja de ser escribible desde las pruebas

| Pieza | Archivo | Que hace |
|---|---|---|
| Inyeccion de ruta | `src/core/init_db.py` | `init_db(ruta=None)`: `destino = DB_PATH if ruta is None else Path(ruta)`. `DB_PATH` no cambia. |
| Ruta resuelta por llamada | `src/systems/genealogia/grafo_genealogia.py` | `ruta_db_finops()` lee `ECOSISTEMA_DB_FINOPS` **en cada llamada** (asi `monkeypatch.setenv` funciona); `DB_FINOPS` sigue siendo el valor por defecto. |
| Esquema por ruta | idem | `_dbs_listas: set` sustituye al booleano global `_db_lista`: con una base temporal por prueba el booleano se saltaba la creacion del esquema y el INSERT fallaba con «no such table: finops_log». |
| Checkpoints | idem | `checkpoint_path` acepta `ECOSISTEMA_DB_CHECKPOINTS` (lectura al importar: la conexion es de modulo); en produccion no se define y se usa la base real. |
| Guardia | `conftest.py` (nuevo, raiz) | A nivel de **modulo**: redirige las dos bases a un temporal de sesion (`setdefault`, no pisa un override explicito), intercepta `sqlite3.connect` (normaliza texto, `Path` y URI; lanza `BaseDatosRealTocada` si el destino cae en `shared/db/`) y toma una huella `(mtime_ns, size, filas de finops_log)` de la base real antes/despues de la sesion. La huella se lee con el `connect` original y en solo lectura (`mode=ro`): nunca crea el archivo. |
| Prueba guardiana | `tests/test_db_real_guard.py` (nuevo) | 4 pruebas hermeticas: la guardia bloquea la base real (texto y URI), las rutas del grafo caen en el temporal, `registrar_costo` escribe ahi (1 fila, costo 0,01) y la huella de la base real no cambia al escribir. |
| Pruebas que ensuciaban | `test_grafo_genealogia.py`, `tests/test_transcripcion.py` | Los `.txt` de trabajo pasan a `tmp_path` con `thread_id` unico por corrida; el script a nivel de modulo se convierte en `test_admision_impreso(tmp_path)` (sin `print` ni efectos fuera del temporal). Los `.txt` rastreados no se tocaron. |

El comportamiento real del modulo de genealogia **no cambia**: sin las variables de entorno, las
rutas por defecto son las mismas de siempre.

### Bloque 2 - Limite de iteraciones ejecutable

- `config_presupuesto.json`: `max_iteraciones_por_despacho: 40` (`<= 0` desactiva el freno) y el
  `_comentario` ampliado; ninguna clave existente se toco.
- `presupuesto.py`: `max_iteraciones()`, `iteraciones_acumuladas()` (cuenta los `agent_event` con
  `event.type == "iteration_start"` de todo el arbol y usa `run_result.iterations` como **cota
  inferior**, igual que `costo_acumulado` con `totalCost`), `ruta_marcador_iteraciones()`
  (`deleg_<tag>.iteraciones.json`), `detener_por_iteraciones()` (**idempotente**: si el marcador
  existe no vuelve a matar) y `vigilar(..., max_iteraciones=...)` con el orden: marcador, cierre,
  costo, iteraciones, vencimiento. El dict de retorno informa `iteraciones`, `max_iteraciones` y
  `detenido_por_iteraciones` en **todas** las ramas.
- `delegacion.py`: `_supera_iteraciones()` (espejo de `_supera_tope`, con `detener_proceso`
  resuelto en la llamada para que las pruebas lo monkeypatcheen), `_esperar_hijo`, `_lanzar_vigilante`
  (`--max-iteraciones`), `_despachar_en_segundo_plano` (guarda el limite en `meta.json` y borra el
  marcador en un reintento), `cerrar_despacho` llama a `_cerrar_por_iteraciones` (gemela de
  `_cerrar_por_tope`: estado `detenido_por_iteraciones`, `verificado: false`, linea en el ledger) y
  `monitorizar_salida` (`_tope_y_pid_de_meta` devuelve `(tope_usd, max_iteraciones, pid)`).
  `ESTADOS_COMPLETADOS` no cambia: un despacho detenido no es `completado`.
- CLI: `--max-iteraciones N` en `delegacion` y en `presupuesto vigilar`.

### Bloque 3 - `--tope-flujo-usd`

`lanzar_agente_rol(..., tope_flujo_usd=None)`: `tope_flujo = presupuesto.tope_por_flujo() if
tope_flujo_usd is None else float(tope_flujo_usd)`; ese valor alimenta
`verificar_presupuesto(flujo, tope_flujo, ruta_ledger())` y es el que informa el resultado bloqueado
(`tope_usd`). El tope efectivo del despacho sigue siendo `min(tope_despacho, saldo)`. `_main`
expone `--tope-flujo-usd USD`. `tope_por_flujo(config)` no cambio.

### Bloque 4 - Topologia A documentada

`src/skills/despachador/SKILL.md` (seccion final) y `.cline/rules/flujo_autonomo.md` (dentro de
«Camino normal»): profundidad 0 = arquitecto, profundidad 1 = programador hoja, `MAX_DEPTH = 1` sin
cambios. Solo cuerpo; las fichas YAML no se tocaron.

## Pruebas antes/despues

| Medicion | Antes (`eb8caf7`) | Despues |
|---|---|---|
| `pytest -q` | 529 passed, 1 skipped (~42 s) | **549 passed, 1 skipped** (46,20 s) |
| `ruff check .` | limpio | limpio |

**+20 pruebas** (15 funciones nuevas en `test_presupuesto.py`/`test_delegacion.py`, 4 en
`test_db_real_guard.py` y el script convertido de `tests/test_transcripcion.py`).

## Evidencia de la base REAL (`finops_log`)

- Al empezar el encargo: **228 filas** (203 `AgenteTranscriptor` = US$ 10,15 en el mes).
- Antes de la corrida de verificacion: **230 filas** (`AgenteTranscriptor` 205, `analista` 7,
  `curador` 18). Las 2 filas de mas las agregaron las iteraciones del propio despacho del
  programador **antes** de que existiera la guardia; no se borro nada.
- Despues de la corrida completa de `pytest` (549 pruebas): **230 filas**. El numero **no se movio**:
  la guardia cumple. Antes subia +1 por corrida.
- La limpieza de las 205 filas falsas queda para Nexo (prohibido borrar filas en este encargo).

## Que hizo el programador y que lo detuvo

El programador (profundidad 1, hoja) implemento los cuatro bloques y dejo el arbol de trabajo con
los cambios **sin commit**: exactamente los 12 archivos modificados y 2 nuevos de la lista del
encargo, mas la linea de la bitacora 26 en `docs/bitacora_cline/INDICE.md`. **No escribio la
bitacora 26** (el INDICE ya la citaba: deuda documental).

Lo detuvo el **tope de costo** del despacho, no el trabajo: `logs/deleg_7de70a3e0a04.tope.json` y
`deleg_7de70a3e0a04.cierre.json` quedaron en `estado: detenido_por_tope`, `costo_usd: 0.05014761`
frente a un tope de **US$ 0,05** (0,15 % de exceso: el costo de una iteracion entre dos sondeos),
`procedencia: UNKNOWN` / `verificado: false` (el hijo fue matado antes del `run_result`). Medido con
el codigo nuevo sobre su propia salida: **84 eventos `iteration_start`** y US$ 0,05014761.

## Parada por la guardia anti-bucle

El arquitecto (sesion raiz) habia despachado con `--detach` y quedo vigilando con `--monitor`.
Repitio **5 veces seguidas el mismo `--monitor`** (mismos argumentos) y la guardia anti-bucle del
arnes corto la sesion con «Detected 5 consecutive identical calls to run_commands». El programador
siguio solo y lo detuvo el tope. Leccion operativa: la espera se hace con **una** invocacion de
`--monitor` (o variando sus argumentos) y, si hay que insistir, se varia la llamada; nunca se
repiten comandos identicos. El tope del flujo quedo agotado, asi que **no se volvio a despachar**:
el arquitecto cerro el trabajo el mismo.

## Que corrijo el arquitecto (cambios minimos)

1. **Bitacora 26** (este archivo): no existia y el INDICE ya la citaba.
2. **`docs/bitacora_cline/INDICE.md`**: la linea de la 26 habia quedado separada de la lista por una
   linea en blanco (rompia el listado); se unio a la lista, sin cambiar su texto.
3. **`INDICE.md` de la raiz**: regenerado con `python -m src.core.gen_indice_docs` para que la ficha
   de la bitacora 26 quede registrada (artefacto derivado, no se edita a mano).

No se reescribio ninguna decision de diseno del programador: los cuatro bloques estaban completos y
las pruebas pasaban. Sin SSOT, sin `.env`, sin `providers.json`, sin escribir en `shared/db`, sin
datos genealogicos.

## Hallazgos

- La guardia de `conftest.py` es **fail-closed** por construccion: cualquier `sqlite3.connect` que
  resuelva dentro de `shared/db/` aborta la prueba con un mensaje que dice que hacer.
- `test_guardrails_ecosistema.py` no llama a `registrar_costo` (como anticipaba el encargo): la
  guardia no lo delata y no hubo que tocarlo.
- `src/systems/genealogia/impreso_test.txt` y `manuscrito_test.txt` siguen rastreados y sin
  modificar: las pruebas ya no escriben ahi.
- El freno de iteraciones y el de costo comparten el patron de marcador: son idempotentes entre si y
  con el monitor, asi que nunca se mata dos veces al mismo arbol.

## Dependencias nuevas

**Ninguna.** Solo biblioteca estandar (`sqlite3`, `tempfile`, `shutil`, `os`, `pathlib`).

## Costos

- Despacho al programador (flujo `bloque-costos-falsos`): **US$ 0,05014761**, detenido por el tope de
  US$ 0,05 a las 84 iteraciones contadas.
- Cierre y correcciones del arquitecto en la sesion raiz: dentro del presupuesto de US$ 0,07 fijado
  para esta sesion; sin despachos nuevos (tope del flujo agotado).

## Pendientes para Jeremy / Nexo

1. **Nexo:** limpiar las filas falsas de `finops_log` (205 de `AgenteTranscriptor`, US$ 10,15) y
   revisar el umbral de la alerta de Telegram tras la limpieza. No se borro ninguna fila aqui.
2. **Jeremy:** decidir si `max_iteraciones_por_despacho = 40` es el valor definitivo; el flag
   `--max-iteraciones` permite bajarlo por despacho sin tocar la config.
3. **Futuro:** el CI tambien queda cubierto por `conftest.py`, pero conviene un job que corra solo
   `tests/test_db_real_guard.py` como smoke de la guardia.
