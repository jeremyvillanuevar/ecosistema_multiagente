---
tipo: bitacora
estado: vigente
fecha: 2026-12-19
tema: F1 US0 procedencia declarativa vs verificada
resumen: Reporte de procedencia por rol que separa evidencia declarativa (origen forzado) de verificada (run_result/agent_event), campo evidencia en Procedencia y salud con la separacion.
---

# F1 · US0 — Evidencia declarativa vs verificada en la procedencia de modelos

## 1. Tarea

Cerrar el agujero de que **un `MATCH` forzado parece prueba**. Evidencia medida en el encargo
(hora de Lima, 19-dic-2026): `logs/model_provenance.jsonl` tenía 4597 líneas y el rol
`despachador` aparecía **315 veces, TODAS con `origen=forzado`** (tautológicas) y **0** con
`run_result` o `agent_event`; `logs/delegacion_idempotencia.jsonl` tenía 21 líneas de sesión raíz,
10 cerradas, todas de `arquitecto-ecosistema` y **ninguna de `despachador`**.

Causa: `gate_modelos.verificar_procedencia` compara el modelo declarado del SSOT contra el modelo
que el **propio despachador pidió** (`runner`, `sesion_raiz`). Ese `MATCH` no puede fallar, así que
no prueba que Cline usara ese modelo; el ledger lo mezclaba con la evidencia real del cierre
(`cierre.py`, que compara contra el `model` que cline-cli **informó**).

## 2. Archivos

| Archivo | Cambio |
| :--- | :--- |
| `src/core/procedencia_reporte.py` | **nuevo**: agrega el ledger por rol separando `verificada` / `declarativa` / `sin_evidencia`; CLI `--json`, `--check`, `--ruta`; solo lectura, sin red, sin daemon, con redacción |
| `src/core/test_procedencia_reporte.py` | **nuevo**: 15 pruebas (clasificación, agregado, compuerta, ledger ausente, líneas corruptas, redacción, CLI, solo lectura) |
| `src/core/gate_modelos.py` | aditivo: constantes de origen/evidencia, `clasificar_evidencia()` y campo `Procedencia.evidencia` (default `declarativa`) |
| `src/core/salud.py` | `leer_procedencia` separa las tres clases y `formatear` imprime la línea `PROCEDENCIA (evidencia)` |
| `src/core/test_gate_modelos.py` | 4 pruebas nuevas de `evidencia` (declarativa, verificada, sin evidencia, persistencia + campo aditivo) |
| `src/core/test_salud.py` | 2 pruebas nuevas (separación en `leer_procedencia`, separación en salida legible y JSON) |
| `docs/bitacora_cline/40_f1_us0_procedencia_declarativa_vs_verificada.md` | esta bitácora |
| `shared/ESTADO_PROYECTO.md`, `BACKLOG.md`, `docs/archivo_despachos.md`, `INDICE.md` | cierre documental (INDICE.md regenerado con `gen_indice_docs`) |

Sin dependencias nuevas. No se tocó `src/core/config_roles_modelos.json` ni su sello, ni `.env`, ni
la base de datos, ni el ledger real (todo el código nuevo es de solo lectura sobre `logs/`).

## 3. Criterio único de clasificación

`gate_modelos.clasificar_evidencia(origen, modelo_real)` es el **único** criterio; lo usan
`Procedencia`, `procedencia_reporte` y `salud.leer_procedencia`:

| `origen` | modelo informado | clase | por qué |
| :--- | :--- | :--- | :--- |
| `forzado` (o sin campo: líneas antiguas) | sí/no | `declarativa` | el modelo real lo aporta el despachador: el `MATCH` es tautológico |
| `run_result` / `agent_event` | sí | `verificada` | el modelo lo informa Cline: el `MATCH` dice algo |
| `run_result` / `agent_event` | no | `sin_evidencia` | no hay nada que comparar |
| `corte`, `desconocido`, otro | — | `sin_evidencia` | fail-closed: no se asume prueba donde no la hay |

La clase dice **de dónde sale** el modelo; el `veredicto` dice si la comparación concluyó (un
`UNKNOWN` desde `run_result` sigue siendo fuente verificada, solo que no concluyente).

## 4. Medición real (19-dic-2026 17:15, hora de Lima)

`python -m src.core.procedencia_reporte` sobre el ledger del repo:

```
TOTAL: 4598 · verificada 145 · declarativa 4255 · sin_evidencia 198
MATCH: 133 verificado(s) · 4253 declarativo(s) (tautologico(s))

ROL                           VERIF.  DECLAR.  SIN EV.   TOTAL   MATCH V/D
programador                       22     2111       71    2204     19/2111
consulta-genealogia               20     1264       32    1316     20/1264
rol-genealogia                     0      426        0     426       0/424
despachador                        0      315        0     315       0/315
arquitecto-ecosistema             29       83       70     182       25/83
documentador                      65        4       20      89        64/4
...
ROLES SIN EVIDENCIA VERIFICADA (6): rol-genealogia, despachador, rol-aula, rol-admin,
  rol-arquitecto, rol-investigador
```

Confirma el dato del encargo y lo amplía: de **4253 `MATCH` declarativos** (tautológicos) solo
**133** son `MATCH` con evidencia verificada. El rol `despachador` no tiene **ni una** verificación:
sus 315 `MATCH` no eran prueba de nada. `--check` devuelve **1** hoy a propósito: es la medida del
agujero (6 roles sin evidencia verificada), no un fallo de la herramienta; pasará a 0 cuando esos
roles se cierren con `run_result`/`agent_event`.

## 5. Pruebas

| Momento | `pytest -q` | `ruff check .` |
| :--- | :--- | :--- |
| Línea base (antes de tocar código) | 4 failed, 1080 passed, 1 skipped — los 4 fallos son los **preexistentes** de `test_delegacion` por el lock de idempotencia del propio despacho (`test_idempotencia_omite_despacho_repetido`, `test_idempotencia_no_envenena_tras_despacho_fallido`, `test_forzar_despacha_aunque_el_ledger_marque_reciente`, `test_alias_e_id_del_ssot_comparten_la_clave_de_idempotencia`) | All checks passed |
| Después del cambio | 4 failed (los mismos preexistentes), **1105 passed** (+25 nuevas), 1 skipped | All checks passed |
| Focalizadas | `test_procedencia_reporte.py` + `test_gate_modelos.py` + `test_salud.py`: **61 passed** | — |

`python -m src.systems.radar.audit_secrets`: sin `POSIBLE SECRETO`.
`python -m src.core.qa_verificador --qa-suite`: ver §7.

## 6. Revisión con agy (una sola, código 0)

`scripts\revisar_con_agy.ps1 -EnSegundoPlano` → `-Estado` código **0** (LISTO) en 163 s; cuota
Gemini semanal 74 % → 74 % (sin consumo neto apreciable), 5 hallazgos.

| Hallazgo | Gravedad según agy | Veredicto | Motivo | Acción |
| :--- | :--- | :--- | :--- | :--- |
| `shared/db/genealogia_checkpoints.db-shm` y `.db-wal` entran al diff | alta | **Fuera de alcance / descartado** | `shared/db/` está **sin rastrear** (`git status` → `?? shared/db/`): son artefactos del entorno, no míos. El commit se hace con `git add` **por nombre**, así que no entran; `.gitignore` no está en mi lista de archivos | ninguno (anotado) |
| `ResumenRol.a_dict` sobrescribe conteos si dos veredictos colisionan al redactarse | media | **Real** | Una comprensión de diccionario pierde uno de los dos conteos y el detalle dejaría de cuadrar con `total` | corregido: `_redactar_conteo()` suma las claves redactadas |
| `leer_jsonl` descarta los registros ya leídos si hay `OSError` a mitad y el docstring no coincidía | baja | **Real** | Perdía evidencia ya leída y el docstring decía otra cosa | corregido: devuelve lo leído y el docstring lo dice |
| `Procedencia.evidencia` tiene default estático: construir a mano con otro `origen` deja un valor incoherente | baja | **Real** | La incoherencia es posible aunque el código interno no la produzca | corregido: `__post_init__` normaliza con `clasificar_evidencia` (invariante probado) |
| La bitácora referencia §7 inexistente y anuncia docs que aún no estaban | baja | **Real** | Era un borrador a medio escribir | corregido: esta sección §6, §7 y las tablas de docs al día |

## 7. QA y cierre

- `pytest -q`: **1105 passed**, 4 failed **preexistentes** (`test_delegacion`, lock de idempotencia
  del propio despacho; fallan igual en la línea base sin mis cambios), 1 skipped.
- `ruff check .`: `All checks passed!`
- `python -m src.systems.radar.audit_secrets`: sin `POSIBLE SECRETO`.
- `python -m src.core.qa_verificador --qa-suite`: ruff `Exit Code: 0`; pytest `Exit Code: 1` por los
  mismos 4 fallos preexistentes del lock (no por este cambio).
- `python -m src.core.procedencia_reporte --check`: **rc 1** a propósito (6 roles sin evidencia
  verificada). **No** se cableó en CI ni en `salud.CHEQUEOS`: es la medida del agujero, y cablearlo
  hoy dejaría la compuerta roja por un hecho histórico, no por una regresión.
- Dependencias nuevas: **ninguna**. No se tocó `src/core/config_roles_modelos.json`, su sello, `.env`,
  la base de datos, ni se modificó ningún ledger real (solo lectura).

## 8. Pendientes para Jeremy / siguientes US de F1

1. Los 6 roles sin evidencia verificada (`rol-genealogia`, `despachador`, `rol-aula`, `rol-admin`,
   `rol-arquitecto`, `rol-investigador`) son en su mayoría **nombres legados** de la flota anterior:
   decidir si el reporte debe agrupar alias con su rol vigente (`roles_operativos.json`) en vez de
   contarlos aparte.
2. `src/core/config_archivo_despachos.json` sigue con `version_vigente = "S2.42"` aunque
   `docs/archivo_despachos.md` ya tiene S2.43: no está en mi lista de archivos, lo dejo anotado.
3. Cerrar el círculo de F1: que `cierre.py` escriba SIEMPRE `run_result` (o `agent_event`) cuando el
   hijo termina, para que ningún despacho quede solo con evidencia declarativa.


