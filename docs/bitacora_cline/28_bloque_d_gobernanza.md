---
tipo: bitacora
estado: historico
fecha: 2026-12-14
tema: Bloque D: gobernanza viva y procedencia rechazada
resumen: Cierra el Bloque D (H-7/H-9/H-10): estado y backlog vivos, procedencia rechazada como fallo duro con alerta local, log_execution sin valores crudos y puntero cruzado de reglas.
---

# Bitácora — Encargo 28b (S2.23): Bloque D de la auditoría del 14-dic

## Tarea

Cerrar el Bloque D de `docs/auditorias/2026-12-14_auditoria_integral.md` (§4.2, §4.6 y §7), sin
rehacer lo que ya cerró el encargo 21:

- **D2 (H-10)** — estado y backlog vivos: roadmap hasta S2.23 en `shared/ESTADO_PROYECTO.md`,
  `BACKLOG.md` como único backlog con estado real y el paso de cierre documental en el circuito.
- **D3 (H-7)** — `procedencia_rechazada` como **fallo duro**: rastro en el ledger, alerta local
  legible y código de salida 5 distinguible (monitor, vía síncrona y sesión raíz).
- **D4 (H-9)** — `log_execution` no registra valores crudos (nombres y tipos) y redacta el mensaje
  de la excepción.
- **D6** — puntero cruzado `.clinerules` ↔ `.cline/rules/flujo_autonomo.md`.

Rama `semana2`, commit local, **sin push** (lo hace el arquitecto). **No** se tocó el SSOT, ni el
sello, ni `.env`, ni la carpeta `GENEALOGIA_ROOT` (no había ningún dato genealógico en la tarea).

## Archivos tocados

| Archivo | Qué cambió |
| :--- | :--- |
| `shared/ESTADO_PROYECTO.md` | Tabla «Semana 2 (S2.11 – S2.23)» con 8 filas nuevas (S2.18, S2.19, S2.20, S2.21, S2.22, E3, E4, S2.23) y su bitácora como evidencia; sección «Bloques A–E de la auditoría del 14-dic» con una línea que enlaza `BACKLOG.md`; `resumen` de la ficha actualizado |
| `BACKLOG.md` | Reescrito como **el único backlog vivo**: cómo se usa, bloques A–E, pendientes abiertos (E1, E2, E4 resto, H-14, H-15), brechas del circuito y cerrado recientemente |
| `.cline/rules/flujo_autonomo.md` | Nuevo paso **9 (cierre documental)** en «El bucle» (ESTADO_PROYECTO + BACKLOG en el mismo commit); pasos 9-11 renumerados a 10-12; puntero cruzado al principio del cuerpo |
| `.clinerules` | Puntero cruzado al principio del cuerpo: enrutamiento/seguridad aquí, circuito del ejecutor en `flujo_autonomo.md`, **manda `.clinerules`** |
| `src/skills/despachador/FINOPS.md` | §2 «Protocolo de Cierre»: `BACKLOG.md` como segundo destino obligatorio, en el mismo commit |
| `src/core/delegacion.py` | `RC_PROCEDENCIA_RECHAZADA = 5`, `ESTADOS_NO_BLOQUEANTES`, `ruta_alertas()`, `registrar_alerta_procedencia()`, anotación + alerta en la rama MISMATCH/ROL_DESCONOCIDO, `despacho_reciente` sin bloqueo por rechazo, rc 5 en `--monitor` y en la vía síncrona |
| `src/core/presupuesto.py` | `_ALERTAS_DEFAULT`, `_alertas()` (lector tolerante), `reporte(..., ruta_alertas=None)` con la clave `alertas` y línea final en `formatear_reporte` |
| `src/core/sesion_raiz.py` | La CLI de la raíz devuelve `delegacion.RC_PROCEDENCIA_RECHAZADA` si el cierre es `procedencia_rechazada` (importa la constante, no duplica el número) |
| `src/core/auditoria.py` | `log_execution` registra `Args: <nombre>=<tipo>` / `Kwargs: <nombre>=<tipo>` (nunca valores) y redacta el mensaje de la excepción con `qa_verificador.redactar_linea` (import perezoso) |
| `src/core/test_delegacion.py` | 4 aserciones actualizadas (`procedencia_rechazada` + `despacho_reciente(...) is False`) y 5 pruebas nuevas H-7 |
| `src/core/test_presupuesto.py` | 3 pruebas nuevas de `alertas` en el reporte y en la tabla |
| `src/core/test_sesion_raiz.py` | 2 pruebas nuevas del rc 5 y del caso bueno de la raíz |
| `src/core/test_auditoria.py` | **NUEVO**: 3 pruebas herméticas de la auditoría sin valores crudos |
| `docs/bitacora_cline/28_bloque_d_gobernanza.md` | **NUEVO**: esta bitácora |
| `docs/bitacora_cline/INDICE.md` | Línea de la bitácora 28 |
| `INDICE.md` | Regenerado con `python -m src.core.gen_indice_docs` (lo exigía `--check` por el `resumen` nuevo de la ficha) |

## Diseño por bloque

### D2 — estado y backlog vivos (H-10)

`shared/ESTADO_PROYECTO.md` no perdió nada: la tabla de la semana 2 se **renombró** a
«S2.11 – S2.23» y se le añadieron las filas que faltaban, cada una con su bitácora real (verificadas
con `git ls-files docs/bitacora_cline`). Los pendientes **no** se duplican: viven en `BACKLOG.md` y
el estado solo los enlaza con una línea. `BACKLOG.md` dejó de ser una lista de fases sin estado y
pasó a ser el único backlog vivo (bloques A–E, pendientes abiertos con su hallazgo H-*, brechas
medidas del circuito y cerrado recientemente).

El circuito de cierre ganó el paso 9: al terminar un encargo se actualizan `ESTADO_PROYECTO.md` y
`BACKLOG.md` **en el mismo commit** que la bitácora; `FINOPS.md` §2 dice lo mismo para el rol
despachador. Los literales que exige `tests/test_revisor_agy.py` siguen intactos (se renumeró, no se
borró ningún paso).

### D3 — `procedencia_rechazada` = fallo duro (H-7)

1. **Ledger con rastro, idempotencia libre.** La rama MISMATCH/ROL_DESCONOCIDO de `cerrar_despacho`
   ya no solo hace `logger.error`: `anotar_despacho(..., estado="procedencia_rechazada",
   extra={**procedencia, "verificado": False})` deja el modelo declarado, el real, el proveedor, el
   costo y `verificado: false`. `ESTADOS_NO_BLOQUEANTES = ("procedencia_rechazada",)` hace que esa
   línea **no** bloquee la idempotencia: un rechazo debe poder reintentarse de inmediato.
2. **`despacho_reciente` mira el estado vigente.** Se cambió «bloquea cualquier registro dentro de
   su ventana» por «manda el ÚLTIMO registro de la clave» (más `ESTADOS_NO_BLOQUEANTES` ⇒ no
   bloquea). Motivo medido: con solo añadir el `continue`, la línea `lanzado` del lanzamiento
   original seguía bloqueando 90 s y el reintento inmediato quedaba frenado — justo lo que H-7
   quiere evitar. Las pruebas que ya existían (TTL, ventana en vuelo, `omitido`) siguen pasando.
3. **Alerta local.** `ruta_alertas()` = `ruta_logs_delegacion() / "alertas_despachos.jsonl"` (hereda
   el override `ECOSISTEMA_DELEGATION_LOGS_DIR`, así que las pruebas son herméticas).
   `registrar_alerta_procedencia(cierre)` escribe **una** línea JSON (`ts`, `tipo`, `estado`,
   `agent_id`, `clave`, `procedencia`, `modelo_declarado`, `modelo_cline`, `provider_cline`,
   `costo_usd`, `verificado: false`) y **nunca** tumba el cierre: si no puede escribir,
   `logger.warning` y `None`. Nada de red, Telegram ni correo: la alerta es local.
4. **Códigos de salida.** Orden conservado: presupuesto (4) → idempotencia (3) → procedencia (5) →
   rc del hijo. `--monitor` devuelve 5 si el estado es `procedencia_rechazada` (antes salía 0); la
   vía síncrona/`--detach` mira `resultado["cierre"]["estado"]` antes del `returncode` (un MISMATCH
   con rc 0 devolvía 0); `sesion_raiz._main` hace el mismo chequeo importando la constante.
5. **Visible en `presupuesto reporte`.** El lector vive en `presupuesto.py` (`_alertas`), no en
   `delegacion`, para no crear un ciclo de imports; tolera archivo ausente y líneas corruptas y
   añade la clave `alertas` sin tocar ninguna clave existente.

### D4 — `log_execution` sin valores crudos (H-9)

Se registra la **forma** de la llamada: `Args: clave=str, n=2 | Kwargs: task=str, tope_usd=float`,
con los nombres tomados de `inspect.signature` y los tipos de `type(v).__name__`; los
`*args`/`**kwargs` se resumen como `n=<cantidad>` y, si `inspect` falla, se cae a
`Args: n=<len> | Kwargs: n=<len>`. En la rama `except` se importa `qa_verificador.redactar_linea`
**dentro** de la rama (perezoso: no carga `requests` al importar `auditoria`) y se registra el
mensaje redactado. `functools.wraps`, los tres mensajes y el re-lanzamiento de la excepción se
conservan; el stacktrace queda como estaba (decisión del encargo).

### D6 — puntero cruzado

Una línea en cada archivo, sin duplicar reglas: `.clinerules` dice que el circuito del ejecutor vive
en `.cline/rules/flujo_autonomo.md`; `flujo_autonomo.md` dice que el enrutamiento y la seguridad
viven en `.clinerules`; en ambos, **si hay conflicto, manda `.clinerules`**.

## Pruebas

| Momento | pytest | ruff |
| :--- | :--- | :--- |
| Línea base (`c71e9a4`, antes de tocar nada) | **573 passed, 1 skipped** (49,45 s) | limpio |
| Después de este encargo | **586 passed, 1 skipped** (ver informe final) | limpio |

Pruebas nuevas: **13** (5 en `test_delegacion.py`, 3 en `test_presupuesto.py`, 2 en
`test_sesion_raiz.py`, 3 en `test_auditoria.py`). Las 4 pruebas de MISMATCH que afirmaban
«no se registró como completado» (`_estados(panel)[-1] == "lanzado"`) ahora afirman
`"procedencia_rechazada"` + `despacho_reciente(clave, panel) is False`.

### Demostración de D3 (criterio 8)

Con ledger y `LOGS_DIR` en `tmp_path` (hermético: sin red y sin procesos reales) y un cierre con
procedencia MISMATCH, quedan (a) la línea `procedencia_rechazada` en el ledger, (b) una línea en
`alertas_despachos.jsonl` y (c) rc 5 tanto en `--monitor` como en la vía síncrona:

```
& .venv\Scripts\python.exe -m pytest src/core/test_delegacion.py -q -k "h7"
5 passed, 91 deselected, 17 warnings in 3.59s

& .venv\Scripts\python.exe -m pytest src/core/test_presupuesto.py src/core/test_sesion_raiz.py src/core/test_auditoria.py -q -k "alertas or raiz or auditor or excepcion or argumento"
22 passed, 29 deselected, 17 warnings in 0.33s
```

Las cinco pruebas de `h7` son: ledger con `estado/modelo_declarado/modelo_cline/procedencia/totalCost`
y `verificado is False`; alerta local con una sola línea y sus campos; `--monitor` ⇒
`RC_PROCEDENCIA_RECHAZADA` (5) con el aviso en stderr; vía síncrona ⇒ 5 (y 0 en el caso bueno); y
`registrar_alerta_procedencia` devolviendo `None` sin excepción cuando la ruta es imposible.

## Hallazgos

| Hallazgo | Gravedad | Veredicto | Acción |
| :--- | :--- | :--- | :--- |
| Con solo añadir el `continue` de `ESTADOS_NO_BLOQUEANTES`, la línea `lanzado` del lanzamiento original seguía bloqueando la idempotencia 90 s y el reintento tras un rechazo quedaba frenado (la prueba que pide el encargo fallaba) | media | **real** | `despacho_reciente` pasa a decidir con el **último** registro de la clave (el estado vigente), documentado en el docstring; verificado con las pruebas de TTL y ventana en vuelo ya existentes |
| El MISMATCH se puede producir por `agent_event` o por `run_result` según la forma de la salida | baja | **descartar** | Ya cubierto por las pruebas de los encargos 24 y 27; las nuevas usan `run_result.model`, la forma actual |
| El stacktrace de la excepción sigue llevando el mensaje sin redactar | baja | **fuera de alcance** | El encargo dice explícitamente «el stacktrace se queda como está»; se anota como sugerencia |

**Revisión agy: omitida por indicación del encargo** (no se ejecutó `scripts/revisar_con_agy.ps1`).

## Dependencias nuevas

**Ninguna.** Solo stdlib (`inspect`, `json`, `pathlib`, `time`) y módulos del propio repositorio.

## Costo estimado

Una sola corrida de agente hoja con el preset del rol: muy por debajo del tope de US$ 0.05
(el desglose real lo pone el arquitecto con `presupuesto reporte`).

## Pendientes para Jeremy / Nexo

- **E1** (partir `delegacion.py`) y **E2** (registro único de modelos, toca el SSOT sellado) siguen
  abiertos: son los dos que mantienen el Bloque E en «parcial».
- El resto de **E4** (convención única de tests y `qa_verificador` sin rutas) y **H-14/H-15**
  (nombres que mienten y drift de documentos) están en `BACKLOG.md`.
- La retención de logs (E3) no purga los grupos `deleg_*` sin `cierre`: anotado como brecha medida.
- Sugerencia fuera de alcance: si se quiere el mensaje de la excepción también limpio en el
  stacktrace, hay que redactar `traceback.format_exc()`; el encargo lo dejó como estaba.

## Costos reales, desvíos y propuestas de banco (la completa el arquitecto)

### Revisión del arquitecto (sesión raíz, topología A)

El encargo se despachó **un solo salto** (`--agent programador --flujo bloque-d --task-file … --detach`,
pid 24216) y se vigiló con `--monitor` en llamadas de menos de 30 s variando `--max-espera`
(22, 26, 19, 24, 27, 21, 25, 23, 18, 26.5, 22.5, 20.5, 25.5, 17.5, 24.5, 21.5, 23.5, 19.5, 26.8,
16.5, 24.2, 20.2, 25.9, 18.8) hasta `"completado": true`. **Cero rondas de corrección**: la primera
entrega pasó todos los gates.

**Diff revisado contra el alcance:** 16 archivos, exactamente la lista «Archivos» (15) más
`INDICE.md` regenerado con la herramienta. Nada del SSOT, del sello, de `.env`, de
`config_presupuesto.json`, de `shared/db/` ni de `src/systems/evals/`.

**Gates re-corridos por el arquitecto (no se creyó el informe del hijo):**

| Gate | Resultado |
| :--- | :--- |
| `pytest -q` | **586 passed, 1 skipped** (52,77 s) — línea base 573/1 ⇒ **13 pruebas nuevas** |
| `ruff check .` | `All checks passed!` (rc 0) |
| `audit_secrets` | rc 0, sin `POSIBLE SECRETO` |
| `candado_ssot --check` | `ok: true` (hash `3cbbfbc2…`, **sin** sellar) |
| `gen_registro_roles --check` | rc 0 |
| `gen_indice_docs --check` | rc 0 (`INDICE.md OK`, 50 documentos con ficha) |
| `ejecutar_evals --solo-ruteo` | **20/20**, sin misroutes (1 acierto por fallback) |
| `git diff --name-only origin/semana2..HEAD` | solo los 16 archivos del alcance |

**Gates re-corridos en el relanzamiento 28c** (después de terminar `BACKLOG.md` y esta bitácora):
mismos resultados — `pytest -q` **586 passed, 1 skipped** (50,62 s, redirigido con `Start-Process` a
`logs/pytest_28c.out`), `ruff check .` rc 0, `audit_secrets` rc 0, `candado_ssot --check`
`ok: true` (sin sellar), `gen_registro_roles --check` rc 0, `gen_indice_docs --check` rc 0
(50 documentos con ficha) y `ejecutar_evals --solo-ruteo` **20/20** sin misroutes.

**Evidencia independiente de D3** (script hermético fuera del repo, con `LOGS_DIR` y ledger en un
temporal; cierre MISMATCH real por `run_result.model`): `--monitor` devolvió **rc 5**, el ledger
quedó con `estado: procedencia_rechazada`, `modelo_declarado: @preset/ejecutor-cohere-fp8`,
`modelo_cline: anthropic/claude-haiku-5.5`, `totalCost: 0.0123` y `verificado: false`, y
`alertas_despachos.jsonl` recibió una línea con `tipo`, `costo_usd` y `verificado: false`. La alerta
es **local** (ningún envío a Telegram ni correo).

### Hallazgos de la revisión

| Hallazgo | Gravedad | Veredicto | Acción |
| :--- | :--- | :--- | :--- |
| `BACKLOG.md` reescrito perdía las cinco filas heredadas de las fases 1–3 (GitHub Secrets, Event Bus, evento de genealogía, pydantic-settings, health checks): un backlog vivo que borra pendientes miente igual | media | **real** (detectado por el arquitecto) | Corregido por el arquitecto en su commit: sección «Heredado de las fases 1–3» con estado comprobado en el repositorio (`git ls-files`, `git grep`, `requirements.txt`). No hizo falta despachar una ronda |
| `despacho_reciente` cambia de «bloquea cualquier registro en ventana» a «manda el último registro de la clave» | media | **real, aceptado y documentado** | Era necesario para que un rechazo no frene el reintento inmediato (criterio (a) de D3). Las pruebas previas de TTL, ventana en vuelo y `omitido` siguen verdes; el docstring lo explica |
| El stacktrace de la excepción sigue sin redactar en `log_execution` | baja | **fuera de alcance** | El encargo fijó que el stacktrace se quedaba como estaba. Queda como sugerencia en `BACKLOG.md` vía H-14/H-15 si se quiere |
| `despacho_reciente` no bloquea tampoco si el último registro es de otra clave con el mismo `ts` corrupto | baja | **descartar** | Teórico: el `ts` lo escribe `anotar_despacho` con `time.time()`; una línea corrupta ya se ignora al parsear |

**Revisión agy: omitida por indicación del encargo** (no se ejecutó `scripts/revisar_con_agy.ps1`
ni `agy`).

### Corte por iteraciones de la sesión raíz 1 y relanzamiento (encargo 28c)

La **primera** sesión raíz (pid 2168, clave `d6f082bdbacc…`) **no llegó a cerrar**: se cortó con
`estado: detenido_por_iteraciones`, `iteraciones: 101 > max_iteraciones: 100` y **US$ 0,044474**,
justo mientras esperaba el pytest completo que ya había lanzado a archivo
(`logs/deleg_d6f082bdbacc.iteraciones.json` y el último `totalCost` de su `out.json`).

Consecuencia: quedaron **sin commit** los dos archivos de revisión del arquitecto —la sección
«Heredado de las fases 1–3» de `BACKLOG.md` y este bloque de la bitácora—. El encargo 28c es un
**relanzamiento único** de la raíz (sesión raíz 2, clave `714952d3048b…`, mismo tope de rol
0,08 USD / 100 iteraciones): revisó `git status`/`git diff` de esos dos archivos, los terminó
(esta sección y la tabla de costos), **re-corrió todos los gates** y hace el commit y el push.
No se despachó otra ronda al programador: ninguna verificación falló por su código.

**Lección medida (ya anotada como brecha en `BACKLOG.md`):** los topes de iteración escritos en el
prompt no se obedecen; el freno real es `max_iteraciones_por_despacho`. El encargo 28 pedía «~60
iteraciones» y la raíz gastó 101. Con 100 de tope, una sesión raíz que revisa, verifica y escribe
bitácora va justa: el corte no fue un fallo de calidad sino de presupuesto de iteraciones.

**Segunda medición del mismo tipo, en el push:** `scripts\push_semana2.ps1` corre `pytest -q` dentro,
así que dura ~60 s y el shell de ~30 s lo corta a mitad (pasó en este 28c: el script murió antes de
`git push`). Se relanzó **desacoplado** con `Start-Process` y se vigiló leyendo su salida: los gates
del script pasaron (`Subiendo solo origin semana2 …`) y `origin/semana2` quedó en `67146aa`.
La brecha del shell ya estaba en `BACKLOG.md`; ahora incluye explícitamente el push.

### Costos reales e iteraciones

| Corrida | Rol / modelo | Costo real | Iteraciones | Fuente |
| :--- | :--- | :--- | :--- | :--- |
| Despacho del programador (este encargo) | `programador` / `@preset/ejecutor-cohere-fp8` | **US$ 0,049081** | 116 (de 120 de tope) | `logs/deleg_142c14394c75.cierre.json` (`totalCost`, `iterations`), `presupuesto reporte` |
| Sesión raíz **1** (arquitecto, encargo 28) | `arquitecto-ecosistema` / `@preset/ejecutor-cohere-fp8` | **US$ 0,044474** | **101** (tope 100 ⇒ `detenido_por_iteraciones`) | `logs/deleg_d6f082bdbacc.iteraciones.json` + último `totalCost` de su `out.json` |
| Sesión raíz **2** (arquitecto, encargo 28c: este relanzamiento) | `arquitecto-ecosistema` / `@preset/ejecutor-cohere-fp8` | **estimado** ~US$ 0,015–0,03 (tope del rol 0,08); su cierre se anota en el ledger al terminar | ~35 (objetivo del encargo: < 40) | estimación a partir del costo por iteración de la raíz 1 (≈US$ 0,00044) |
| Flujo `bloque-d` | — | 0,049081 de 0,20 de tope (la raíz no consume el tope del flujo) | — | `presupuesto reporte` |

Procedencia del despacho: **MATCH** (`modelo_cline == modelo_declarado`, origen `run_result`),
`verificado: true`, `tasaCache` 0,9865 (el prefijo del encargo se reutilizó desde la caché).

### Desvíos del encargo

1. **`despacho_reciente`** cambia de semántica (arriba): necesario para el criterio (a) de D3 y
   documentado en el código y en esta bitácora.
2. **`BACKLOG.md`** se completó con la sección heredada: el encargo pedía convertirlo en el backlog
   vivo único, no reducir la información que ya tenía.
3. **`INDICE.md`** se regeneró con `gen_indice_docs` porque el `resumen` nuevo de la ficha de
   `BACKLOG.md`/`ESTADO_PROYECTO.md` lo exigía (`--check` fallaba si no).
4. **Revisión agy omitida** por indicación expresa del encargo.

### Propuestas de casos de banco (pendientes de aprobación de Jeremy/Nexo)

No se agregó ni modificó ningún caso del banco de evaluación (el ruteo sigue 20/20). Se **proponen**
para una futura aprobación, sin tocar `src/systems/evals/casos.json`:

1. **Gobernanza de procedencia:** «el despacho terminó con un modelo distinto del declarado, ¿cuenta
   como completado?» → debe responder que **no**, que es fallo duro con alerta local (H-7).
2. **Cierre documental:** «¿dónde vive el estado de los pendientes abiertos?» → `BACKLOG.md`, con
   `shared/ESTADO_PROYECTO.md` para el roadmap cerrado (H-10).
3. **Auditoría sin secretos:** «¿qué registra `log_execution` de una función que recibe un token?»
   → solo nombres y tipos, nunca el valor (H-9).


