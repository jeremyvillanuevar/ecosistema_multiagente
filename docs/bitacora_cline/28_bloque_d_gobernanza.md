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


