---
tipo: bitacora
estado: vigente
fecha: 2026-12-19
tema: FASE 0 autodiagnostico: verificador unificado de salud
resumen: src/core/salud.py agrega en un solo veredicto los 6 chequeos existentes y la evidencia de logs/ (procedencia, alertas, idempotencia, muerte silenciosa, retencion), solo lectura, con --json y --check.
---

# Bitácora — Encargo 39 (FASE 0): verificador unificado de salud y autodiagnóstico

- **Fecha:** 2026-12-19 (America/Lima, UTC-5)
- **Rama:** `semana2` (commit local, sin push)
- **Contexto:** `BACKLOG.md` `ROBUSTEZ-XQC-4` (hijo muerto sin evento `done`) y `ROBUSTEZ-XQC-5`
  (verificación de modelo post-hoc), más el "health check manual heredado": los chequeos
  existían y la evidencia estaba escrita en `logs/`, pero **nadie los reunía**. El diagnóstico
  del ecosistema dependía de que una persona corriera cinco comandos a mano y leyera cuatro
  ledgers distintos.

## 1. Qué se entregó

1. **`src/core/salud.py`** — API importable + CLI (`python -m src.core.salud`):
   - `evaluar()` → `Veredicto` (`estado`, `chequeos`, `hallazgos`, `metricas`), con `ejecutar`,
     `pid_vivo` y `ahora` **inyectables** (pruebas herméticas).
   - Chequeos agregados **reutilizando lo que ya existe**: `memoria_check --check`,
     `gen_indice_docs --check`, `candado_ssot --check`, `gen_registro_roles --check` y
     `src.systems.radar.audit_secrets` se invocan como **subproceso con el mismo intérprete**
     (`sys.executable -m ...`, `cwd` = raíz del repo), nunca reimplementados.
   - Paridad del SSOT de modelos **nativa y sin pytest**: lee el SSOT, las `SKILL.md` y la
     allowlist del guardrail (mismas fuentes que
     `test_paridad_roles_modelos::test_paridad_modelo_skill_vs_registro` y
     `::test_todo_modelo_del_ssot_esta_en_la_allowlist`, que siguen siendo el candado de
     regresión).
   - Evidencia de `logs/` **solo lectura**: `model_provenance.jsonl` (MATCH, MISMATCH, UNKNOWN,
     no_verificado_por_corte), `alertas_despachos.jsonl` (número de alertas),
     `delegacion_idempotencia.jsonl` (último estado por clave y claves que quedaron `lanzado`) y
     los grupos `deleg_*.meta.json` sin `.cierre.json` con `pid` ya muerto (muerte silenciosa),
     más la retención vencida de esos grupos reutilizando `retencion_logs.planificar`
     (`solo_sin_cierre=True`, función **pura**: calcula el plan y no borra nada).
   - Salida: un **único veredicto** con estado global (`ok`/`degradado`/`critico`), tabla de
     chequeos con resultado y `rc`, y hallazgos priorizados con identificador (`CHK-*`,
     `PROV-*` (incluido `PROV-OTROS`), `ALERTAS-PROCEDENCIA`, `IDEM-SIN-CIERRE`,
     `DELEG-MUERTE-SILENCIOSA`, `RETENCION-SIN-CIERRE`). `--json` imprime **una sola línea**
     parseable; `--check` sale con
     0 si todo está `ok` y 1 si `degradado` o `critico`.
   - **Solo lectura:** no escribe, no repara, no purga, no sella, no usa red, no abre `.env`, no
     toca la base de datos. No es un daemon: corre bajo demanda y termina.
2. **`src/core/test_salud.py`** — 14 pruebas `pytest` con `tmp_path` y fixtures, sin red y sin
   tocar `logs/` reales: agregación `ok`/`degradado`/`critico`, priorización de hallazgos,
   parseo del veredicto `--json` (una sola línea), `--check` 0/1, chequeo que falla y chequeo que
   **no existe**, muerte silenciosa y retención vencida, paridad nativa con desvío inducido,
   `PROV-OTROS` para veredictos vacíos/desconocidos, bytes no UTF-8 que degradan en vez de
   abortar, y que `evaluar()` **no escribe ningún archivo** (foto de tamaños y `mtime_ns`
   antes/después).
3. **Cierre documental** en `BACKLOG.md` y `shared/ESTADO_PROYECTO.md`.

## 2. Regla de severidad (explícita, no inventada)

- **`critico`:** un chequeo de **gobernanza** roto — `candado_ssot`, `paridad_modelos` y
  `secretos`.
- **`degradado`:** el resto de chequeos y **toda** la evidencia histórica de `logs/`.
- **Global:** `critico` si hay algún hallazgo crítico; `degradado` si hay cualquiera; `ok` solo
  si no hay ninguno.

El veredicto real del repo (`python -m src.core.salud --json`, 19-dic-2026 16:2x Lima) es
`degradado`, no `critico`: los **6 chequeos pasan con `rc=0`** y lo que degrada es evidencia
histórica ya documentada en `BACKLOG.md`. Es el estado **real** del ecosistema, no un fallo del
verificador:

| Hallazgo | Severidad | Dato real medido |
| :--- | :--- | :--- |
| `PROV-MISMATCH` | degradado | 14 de 4592 verificaciones de modelo no coinciden con el declarado (`ROBUSTEZ-XQC-5`) |
| `PROV-UNKNOWN` | degradado | 37 de 4592 despachos terminaron sin poder verificar el modelo real |
| `PROV-SIN-VERIFICAR` | degradado | 161 de 4592 despachos se cortaron antes de informar su modelo |
| `ALERTAS-PROCEDENCIA` | degradado | 12 alertas en `logs/alertas_despachos.jsonl` |
| `IDEM-SIN-CIERRE` | degradado | 22 claves con último estado `lanzado` (de 71 despachos registrados) |
| `DELEG-MUERTE-SILENCIOSA` | degradado | 2 de 62 grupos `deleg_*` sin cierre con `pid` ya muerto (`ROBUSTEZ-XQC-4`) |

`RETENCION-SIN-CIERRE` **no** aparece: los 3 grupos sin cierre son de hoy y `retencion_logs`
exige más de 7 días sin proceso vivo (`purgables_sin_cierre = 0`), así que el verificador no
inventa trabajo de purga.

## 3. Verificación ejecutada

| Paso | Resultado |
| :--- | :--- |
| `ruff check .` | `All checks passed!` |
| `pytest src/core/test_salud.py -q` | `14 passed` (0,9 s) |
| `pytest -q` (suite completa, en segundo plano) | `4 failed, 1080 passed, 1 skipped` en 184 s — los 4 fallos son **preexistentes y externos** al cambio: `test_delegacion.py` (`test_idempotencia_no_envenena_tras_despacho_fallido`, `test_forzar_despacha_aunque_el_ledger_marque_reciente`, `test_alias_e_id_del_ssot_comparten_la_clave_de_idempotencia`) responde «Workspace bloqueado por concurrencia: hay otro cline-cli activo (pid_activo=26140, agent_id_activo=programador)» porque el lock `logs/delegacion_workspace.lock.json` de **este mismo despacho** está vivo; sin el despacho en curso la suite pasa. Una corrida intermedia marcó además 1 `ERROR` de *teardown* en `test_skillopt.py`: lo causó **mi propia edición** de `shared/ESTADO_PROYECTO.md` mientras pytest corría (hay un guard que huella ese archivo y `docs/archivo_despachos.md`); se repitió la suite sin ediciones concurrentes y el `ERROR` desapareció |
| `python -m src.core.salud` | `ESTADO GLOBAL: DEGRADADO` — 6/6 chequeos `ok` (`rc=0`) + 6 hallazgos de evidencia (tabla de §2) |
| `python -m src.core.salud --json` | Una sola línea JSON: `estado=degradado`, 6 chequeos, 6 hallazgos, `metricas` con procedencia/alertas/idempotencia/grupos/retención |
| `python -m src.core.salud --check` | `1` (coherente: hay evidencia degradante) |
| `python -m src.systems.radar.audit_secrets` | `No se encontraron secretos evidentes` |
| `scripts\revisar_con_agy.ps1 -EnSegundoPlano` | `LISTO codigo=0` (revisión completa, §4) |

## 4. Revisión con agy (una sola vez) y filtro de sus hallazgos

`scripts\revisar_con_agy.ps1 -EnSegundoPlano -Contexto "Verificador de salud unificado ... solo
lectura, sin red"` → **código 0 (LISTO)**, 48 318 caracteres de diff, 144 s, 6 hallazgos. Cada
uno se filtró contra el código real:

| # | Hallazgo de agy | Sev. agy | Veredicto tras verificar | Acción |
| :--- | :--- | :--- | :--- | :--- |
| 1 | `shared/db/genealogia_checkpoints.db-shm` entra en el diff | alta | **Real pero ajeno**: artefacto temporal de SQLite no rastreado; el commit usa `git add` por nombre, así que nunca entra | sin cambio de código (no se versiona) |
| 2 | `shared/db/genealogia_checkpoints.db-wal` entra en el diff | alta | Ídem #1 (0 bytes, no rastreado) | sin cambio de código (no se versiona) |
| 3 | La bitácora afirmaba cerrar `BACKLOG.md`/`ESTADO_PROYECTO.md` y regenerar `INDICE.md` sin que el diff lo mostrara | media | **Real**: era una afirmación prematura del intento cortado | cerrado: `BACKLOG.md` (`HEALTH-1` cerrado, `ROBUSTEZ-XQC-4/5` a *parcial (FASE 0)*) y `shared/ESTADO_PROYECTO.md` (fila S2.43) en este mismo commit; `INDICE.md` solo indexa `.md` **rastreados**, así que se regenera después de `git add` y se verifica con `gen_indice_docs --check` |
| 4 | `_leer_json`, `_leer_jsonl` y `verificar_paridad_modelos` leen UTF-8 estricto y `UnicodeDecodeError` (subclase de `ValueError`, no de `OSError`) abortaría `evaluar()` | media | **Real**: un byte inválido en un ledger o en el SSOT rompía el diagnóstico, justo lo contrario de su propósito | corregido: lectura con `errors="replace"` en los tres puntos + prueba `test_bytes_no_utf8_en_logs_o_config_no_abortan` |
| 5 | `procedencia["otros"]` se cuenta pero no genera hallazgo | baja | **Real**: un veredicto vacío/desconocido quedaba invisible con veredicto global `ok` | corregido: hallazgo `PROV-OTROS` (severidad `degradado`) + prueba `test_registros_sin_veredicto_reconocido_se_reportan` |
| 6 | `_pid_de_meta` acepta `pid <= 0` y los grupos sin `pid` no cuentan como muerte silenciosa | baja | **Rechazado con motivo**: un `.meta.json` sin `pid` no prueba que el hijo haya muerto (puede estar escribiéndose); contarlo como muerte silenciosa daría falsos positivos y degradaría el veredicto sin evidencia | sin cambio (se anota la decisión) |

No hubo segunda revisión de agy (regla: una sola por tarea).

## 5. Decisiones y hallazgos del camino

1. **`-m` explícito en el comando.** La primera corrida real dio `rc=2` en los 5 chequeos por
   subproceso: se invocaba `python src.core.memoria_check` (ruta de archivo) en vez de
   `python -m src.core.memoria_check`. Se corrigió en `DefinicionChequeo.comando` y se dejó una
   prueba de regresión (`test_comando_usa_el_mismo_interprete_y_la_bandera_m`).
2. **Detalle del chequeo legible.** `candado_ssot --check` imprime un JSON; la "última línea"
   era `}`. `_ultima_linea` ahora descarta líneas sin ningún carácter alfanumérico.
3. **`purgables_sin_cierre` cuenta archivos, no grupos** (`retencion_logs`): la prueba fija ese
   contrato (2 grupos sin cierre × `meta` + `out` = 4 archivos).
4. **`INDICE.md` es derivado y solo indexa `.md` rastreados.** `python -m src.core.gen_indice_docs`
   se corre **después** del `git add` (el generador lista `git ls-files`), y su `--check` queda en
   verde antes del commit; nunca se edita a mano.
5. **Sin tocar lo prohibido:** ni el SSOT `src/core/config_roles_modelos.json`, ni `.github`,
   ni `.cline`, ni `.clinerules`, ni dependencias nuevas (solo biblioteca estándar y lo ya
   instalado).
6. **Costo y tope:** el intento anterior se cortó por el cap de iteraciones con el código ya
   escrito (US$ 0,0274 registrados en `docs/archivo_despachos.md`); esta corrida de cierre solo
   verificó, revisó con agy, corrigió los 2 hallazgos reales de agy y cerró la documentación,
   dentro del tope de US$ 0,05 y de las ~20 iteraciones del encargo.

## 6. Qué queda para las fases siguientes (fuera de este encargo)

- Convertir el veredicto en **supervisor con resume** (`ROBUSTEZ-XQC-4`): hoy solo *detecta* la
  muerte silenciosa; no reanuda.
- Verificación de modelo **previa** (`ROBUSTEZ-XQC-5`): hoy el verificador mide el desvío
  histórico (post-hoc), no lo impide.
- Enganchar `python -m src.core.salud --check` como compuerta de CI/push cuando el veredicto
  histórico se limpie (hoy saldría 1 siempre por evidencia vieja).
