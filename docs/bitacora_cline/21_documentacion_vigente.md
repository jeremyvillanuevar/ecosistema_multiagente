---
tipo: bitacora
estado: historico
fecha: 2026-12-14
tema: Encargo 21 (S2.17): documentacion vigente
resumen: Protocolos operativos reales (sin team_task ni CONTEXTO.md), estado S2.11-S2.17, documentos superados marcados y sin rutas de unidad a mano.
---

# Bitácora — Encargo 21 (S2.17): documentación vigente (Bloque D de la auditoría del 14-dic)

- **Fecha:** 14-dic-2026
- **Rama:** `semana2`
- **Modo:** **camino directo** (autorizado por Jeremy en el encargo): agente hoja con el bucle completo
  de `.cline/rules/flujo_autonomo.md`, **incluido el push** con `scripts\push_semana2.ps1`.
- **HEAD de partida:** `5ed8cd6` (merge del PR #2 a `main`, con `semana2` al día)
- **Tarea:** `21_S2.17_documentacion_vigente.md` (fuera del repo).

## Tarea

Cerrar lo que `docs/auditorias/2026-12-14_auditoria_integral.md` marca como documentación que
miente o que manda lo que no existe:

1. **H-8:** `shared/PROTOCOLOS_OPERATIVOS.md` §1–§4 ordena `team_task`, `team_mission_log` y
   `CONTEXTO.md`, que no existen en el repo y que `.clinerules` prohíbe; varios `SKILL.md`
   mandan «seguir obligatoriamente» ese documento.
2. **H-10:** drift de documentos vivos (`ESTADO_PROYECTO.md` sin S2.11–S2.17,
   `EVALUACION_SISTEMA_Y_MULTIPLEXER.md` superado y sin nota).
3. **H-18:** ruta de unidad `H:\` escrita a mano en skills.

Solo documentación y una prueba nueva: **cero cambios de comportamiento del código**.

## Archivos tocados (los de la lista del encargo)

| Archivo | Qué cambió |
|---|---|
| `shared/PROTOCOLOS_OPERATIVOS.md` | §1–§4 reescritos a la vía real; ficha a `vigente`/2026-12-14 sin la nota de «desactualizado». §5–§7 y el pie, intactos |
| `src/skills/control-costos/SKILL.md` | solo la línea 17 (`H:\` → `GENEALOGIA_ROOT`) |
| `src/skills/documentador/SKILL.md` | solo la línea 34 (`H:\` → `GENEALOGIA_ROOT`) |
| `src/skills/despachador/FINOPS.md` | solo la línea 25 (`H:\` → `GENEALOGIA_ROOT`) |
| `shared/RADAR_TECNOLOGICO.md` | solo la línea 9 (afirmación falsa de `team_task` → vía real `src.core.delegacion`) |
| `shared/ESTADO_PROYECTO.md` | cabecera y «última actualización» al 14-dic, roadmap S2.11–S2.17 y hito del MVP en `main`; ficha `referencia`/`vigente` |
| `src/core/docs/EVALUACION_SISTEMA_Y_MULTIPLEXER.md` | ficha: `reemplazado_por` + nota de supersesión de una línea. Cuerpo intacto |
| `src/core/test_docs_vigentes.py` | **nuevo**: 5 pruebas (unidad a mano, herramientas inexistentes, `team_run_task` como prohibición, roadmap de la semana 2) |
| `INDICE.md` | **generado** por `src.core.gen_indice_docs` (nunca a mano) |
| `docs/bitacora_cline/INDICE.md` | línea de la bitácora 21 |
| `docs/bitacora_cline/21_documentacion_vigente.md` | esta bitácora (nueva) |

No se tocaron `config_roles_modelos.json`, `ssot_gobernanza.json`, `test_candado_ssot.py`,
`shared/REGISTRO_ROLES.md`, `.clinerules`, `providers.json`, `.env*`, `shared/db/`, los `radar_*`
sin rastrear, `.cline/skills/`, ni ningún dato o documento genealógico real.

## §1–§4: qué se quitó y con qué se sustituyó

Antes de borrar se confirmó con `git grep` que `team_task`, `team_mission_log` y `CONTEXTO.md` no
existen como herramienta ni archivo (solo aparecían en la orden obsoleta, en el informe de auditoría
y en la bitácora 20). Se conservaron **títulos y numeración 1–4** (se citan por número) y la
operación descrita se leyó en `.cline/rules/flujo_autonomo.md`, `.clinerules`,
`delegacion.py --help`, `shared/ontologia_ecosistema.md`, `shared/REGISTRO_ROLES.md` y
`docs/CONVENCION_DOCUMENTOS.md`.

| Sección | Se quitó | Se puso (vía real) |
|---|---|---|
| §1 Inicio | `team_task list --status=pending` (l. 14) y leer `CONTEXTO.md` de `sys1`/`sys2`/`sys3` (l. 15) | leer el encargo y el `INDICE.md` de la raíz; cargar `ontologia_ecosistema.md` y `REGISTRO_ROLES.md`; confirmar rama `semana2`; validar workspace y anotar línea base pytest/ruff; despacho de **un** salto con `--agent <rol> --task-file ... --detach --espera 20` vigilado con `--monitor` (MAX_DEPTH 1, nunca fijar `ECOSISTEMA_DELEGATION_DEPTH`; prohibido `team_run_task`/`team_spawn_teammate`) |
| §2 Auditoría y desafío | — | **sin cambios** (válido y no depende de herramientas inexistentes) |
| §3 Comunicación | `team_mission_log` (l. 26) y el `qa_verificador` como único QA | bitácora del encargo `docs/bitacora_cline/NN_*.md` con ficha (salida del despacho en `logs/`); QA con `pytest`, `ruff`, `audit_secrets` (rc 0, sin `POSIBLE SECRETO`), `candado_ssot --check`, `gen_registro_roles --check`, `gen_indice_docs --check` y, si toca código, `src/core/qa_verificador.py` (**sí existe**: `git ls-files` lo lista, así que la línea se queda) |
| §4 Cierre | `team_task complete --taskId=ID` (l. 31) | commit con el autor fijo y solo archivos por nombre; subida **única** con `scripts\push_semana2.ps1` a `semana2` (compuertas: auditoría de secretos → índice → pytest → ruff), nunca `main` ni `--force`; el SSOT solo se resella por la vía del `arquitecto-ecosistema`; merge a `main` por PR con el CI en verde; workspace ordenado |

## Coincidencias de `team_task` / `team_mission_log` / `CONTEXTO.md` (archivo:línea → decisión)

| Archivo:línea | Cadena | Decisión |
|---|---|---|
| `shared/PROTOCOLOS_OPERATIVOS.md:14` | `team_task list --status=pending` | **orden obsoleta** → reescrita (§1) |
| `shared/PROTOCOLOS_OPERATIVOS.md:15` | `CONTEXTO.md` de `sys1`/`sys2`/`sys3` | **orden obsoleta** → reescrita (§1) |
| `shared/PROTOCOLOS_OPERATIVOS.md:26` | `team_mission_log` | **orden obsoleta** → reescrita (§3) |
| `shared/PROTOCOLOS_OPERATIVOS.md:31` | `team_task complete --taskId=ID` | **orden obsoleta** → reescrita (§4) |
| `shared/RADAR_TECNOLOGICO.md:9` | «integración nativa con nuestra arquitectura `team_task`» | **afirmación falsa** → vía real de despacho forzado (`src.core.delegacion`); resto de la fila intacto |
| `docs/auditorias/2026-12-14_auditoria_integral.md:133,335,336` | `team_task`, `team_mission_log`, `CONTEXTO.md` | **descripción histórica** del hallazgo H-8 → se queda |
| `docs/bitacora_cline/20_indice_documentos.md:56,98,132,168` | `team_task`, `PROTOCOLOS_OPERATIVOS` | **descripción histórica** → se queda |

Menciones a `PROTOCOLOS_OPERATIVOS.md` revisadas además con `git grep -n PROTOCOLOS_OPERATIVOS`:

- Órdenes «seguir obligatoriamente `shared/PROTOCOLOS_OPERATIVOS.md`»: `control-costos/SKILL.md:27`,
  `documentador/SKILL.md:27`, `investigador-ia/SKILL.md:32`, `programador/SKILL.md:28`. **Se dejan**:
  tras reescribir §1–§4 la orden ya es correcta (el encargo lo indica expresamente).
- Citas **solo de §5** (shell), que no se toca: `arquitecto-ecosistema/SKILL.md:24`,
  `consulta-genealogia/SKILL.md:38`, `control-costos/SKILL.md:28`, `despachador/SKILL.md:43`,
  `documentador/SKILL.md:28`, `investigador-ia/SKILL.md:33`, `programador/SKILL.md:29`,
  `.clinerules:66`. Intactas.
- Referencias de contexto: `GLOSARIO_MULTIAGENTE.md:13`, `RUNBOOK_PUBLICACION_GITHUB.md:12`,
  `RUNBOOK_REDESPLIEGUE.md:13`, `src/core/test_reglas_duras.py:3`. Intactas.
- Las menciones a `team_run_task` de los `SKILL.md` (línea 8 de cada rol) son **prohibiciones
  legítimas**: se quedan y las exigen `test_paridad_roles_modelos` y `test_delegacion`.

## SKILL.md / FINOPS.md editados (archivo:línea, antes → después)

| Archivo:línea | Antes | Después |
|---|---|---|
| `src/skills/control-costos/SKILL.md:17` | Verificar bloqueos G2 y escrituras en `H:\` mediante `sys2_genealogia/guardrails_genealogia.py` | Verificar bloqueos G2 y escrituras en la zona de genealogía definida en `GENEALOGIA_ROOT` (`.env`) mediante `sys2_genealogia/guardrails_genealogia.py` |
| `src/skills/documentador/SKILL.md:34` | `- **H:\ Drive:**` Toda operación pasa por `sys2_genealogia/guardrails_genealogia.py` | `- **Zona de genealogía (`GENEALOGIA_ROOT` en `.env`):**` Toda operación pasa por `sys2_genealogia/guardrails_genealogia.py` |
| `src/skills/despachador/FINOPS.md:25` | `- **Zona de escritura H:\:**` Solo `Bitacora_y_Pendientes\Cline\` | `- **Zona de escritura en la zona de genealogía definida en `GENEALOGIA_ROOT` (`.env`):**` Solo `Bitacora_y_Pendientes\Cline\` |

El resto de cada línea se conserva (reglas de fondo: solo lectura/escritura autorizada, bloqueos G2).

## Pruebas

| Momento | Comando | Resultado |
|---|---|---|
| Línea base (HEAD `5ed8cd6`) | `& .venv\Scripts\python.exe -m pytest -q` | **378 passed**, 17 warnings (19,28 s) |
| Línea base | `& .venv\Scripts\python.exe -m ruff check .` | `All checks passed!` |
| Después | `& .venv\Scripts\python.exe -m pytest -q` | **383 passed**, 17 warnings (27,66 s) |
| Después | `& .venv\Scripts\python.exe -m ruff check .` | `All checks passed!` |
| Índice | `& .venv\Scripts\python.exe -m src.core.gen_indice_docs --check` | `INDICE.md OK` (rc 0) |

**Rondas de corrección:** una sola, y no fue por el código de producción: `test_repo_real_check_rc0`
de `test_gen_indice_docs` falló porque el `INDICE.md` aún no se había regenerado; se corrió
`python -m src.core.gen_indice_docs` y la suite quedó en verde.

Nota de entorno: la suite completa supera el límite de 30 s de la herramienta de shell, así que se
lanzó en segundo plano (`Start-Process ... -RedirectStandardOutput`) y se leyó el archivo de salida.

## Revisión con agy

**revisión agy: omitida por indicación del encargo (cuota).** El encargo 21 ordena expresamente no
ejecutar `agy` ni `scripts\revisar_con_agy.ps1`. No se falsifica ninguna revisión.

| Hallazgo | Gravedad agy | Veredicto | Motivo | Acción |
|---|---|---|---|---|
| — | — | — | Sin revisión de agy (omitida por indicación del encargo) | — |


## Decisiones

- **§2 no se toca.** El protocolo de auditoría y desafío no depende de herramientas inexistentes y
  el encargo pide conservarlo tal cual.
- **Las órdenes «seguir obligatoriamente `PROTOCOLOS_OPERATIVOS.md`» se dejan.** Tras reescribir
  §1–§4 la orden ya manda la operación real; cambiarlas habría sido ruido y el encargo lo prohíbe.
- **`EVALUACION_SISTEMA_Y_MULTIPLEXER.md` con `estado: historico` + `reemplazado_por`.** El
  validador de `gen_indice_docs` acepta `reemplazado_por` con `historico` (solo lo exige con
  `reemplazado`), así que se conserva el estado histórico y se añade la ruta del informe; la nota de
  supersesión va justo después de la ficha y no se borra nada del cuerpo.
- **Ningún otro documento se marca como superado.** Se revisaron las fichas del `INDICE.md`:
  `BACKLOG.md` (sin estado real) y `PROMPT_INVESTIGACION_MULTIPLEXER.md` (propuesta superada) no
  tienen un documento que los sustituya con claridad; ante la duda, no se marcan (criterio del
  encargo).
- **La prueba nueva arma sus literales por partes** (`"team_" + "task"`, `"team_run" + "_task"`, etc.)
  para no autodetectarse como infractora ni chocar con las pruebas que leen los `SKILL.md`.
- **Una sola excepción documentada de «letra de unidad».** `arquitecto-ecosistema/SKILL.md:40` pide
  «migrar a una ruta local `C:\`» si el proyecto corre desde red o nube: es un ejemplo genérico que
  ya existía (no una ruta de datos ni personal) y está fuera de las líneas que el encargo autoriza
  tocar, así que la prueba lo permite **solo con ese texto exacto** y se anota aquí.
- **`src/skills/consulta-genealogia/OPERACIONES.md:24`** conserva una ruta absoluta
  (`C:\Proyectos\...\sys2_genealogia_web_prototipo`). No es
  `SKILL.md`/`FINOPS.md`/`PROTOCOLOS_OPERATIVOS.md` (fuera del alcance de la prueba y de la lista de
  archivos): se anota como pendiente.

## Pendientes para Jeremy / Nexo

- **La ruta `sys2_genealogia/guardrails_genealogia.py` que citan las tres líneas no existe en el
  repo.** La real es `src/systems/genealogia/guardrails_genealogia.py` (y la ontología ya la usa).
  El encargo ordena **no cambiarla** si no existe: queda como pendiente.
- **`src/skills/consulta-genealogia/OPERACIONES.md:24`** sigue con una ruta absoluta de unidad
  (`C:\...`), fuera de la lista de archivos de esta tarea.
- **El contenido de `BACKLOG.md` sigue sin estado real** (H-10 parcial).
- **`despachador/FINOPS.md` §2 exige actualizar `ESTADO_PROYECTO.md` al cerrar cada ciclo** y no
  está en un circuito automático: esta vez se actualizó a mano.
- **Merge `semana2` → `main`:** por PR con el CI en verde; el paso de S2.17 a `main` se registra en
  el siguiente ciclo (aquí no se afirma).

## Dependencias nuevas

Ninguna. Solo biblioteca estándar (`re`, `shutil`, `subprocess`, `pathlib`) y `git ls-files`.

## Costo estimado

Corrida acotada (1 prueba nueva, 7 documentos, índice, suite completa y push). Por debajo del tope de
US$ 0.10 de este encargo.

