---
tipo: bitacora
estado: vigente
fecha: 2026-12-31
tema: Punto 7 ADR-002 planificador de solo lectura y flujo
resumen: Implementacion de src/core/flujo.py (planificador read-only, compuerta determinista, pasos en serie, topes) con guard de agy y buzon /flujo opt-in.
---

# Punto 7 · Planificador de solo lectura y `flujo.py`

- **Nivel:** 1 (autónomo) · **Dueño:** `programador` (Aula) · **Rama:** `PER0`
- **Alcance:** punto 7 (`PLANIFICADOR`) del plan aprobado en `BACKLOG.md` (sesión del 31-dic-2026),
  adelantado antes del punto 3 (`MICRO-FLOWS-CHECKPOINT`).
- **No se tocó:** `src/core/config_roles_modelos.json` (SSOT) ni su sello, `barrera_comandos.py`,
  `delegacion.py`, `mcp_despacho.py`, `cortacircuito.py` (`MAX_DEPTH` sigue en 1), `.clinerules`,
  `.cline/**`, `docs/memoria/**`, `shared/db/**`, `AGENTS.md`.

## 1. Qué se construyó

`src/core/flujo.py` es un **orquestador determinista en Python** (no un agente) con CLI propia:

```
python -m src.core.flujo --pedido "..." [--dry-run] [--json] [--aprobar]
```

| Pieza | Qué hace |
| :--- | :--- |
| `ejecutar` | Snapshot de git → planificador → verificación de git → compuerta → aprobación → pasos en serie |
| `compuerta` | Valida el plan **antes** de gastar un despacho de paso (roles enrutables, ≤ 5 pasos, DAG sin ciclos, frontera de escritura, presupuesto) |
| `PlanEjecucion` / `PasoPlan` | Contrato Pydantic con `extra="forbid"`: `id`, `rol`, `tipo_tarea`, `encargo`, `depende_de`, `contexto_de`, `requiere_nivel_2` |
| `extraer_plan` | Lee el bloque `<<<SALIDA_ESTRUCTURADA>>>` del Punto 1; un plan inválido devuelve el motivo exacto para el reintento |
| `texto_informe` | Informe legible y redactado (B9) del estado del flujo |

**No se creó ningún rol nuevo en el SSOT.** El planificador es `arquitecto-ecosistema`
(`ROL_PLANIFICADOR`), un rol enrutable que ya existe, ejecutado en *modo planificador*: su encargo
lleva el contrato del plan y la orden explícita de no escribir, no ejecutar comandos y no despachar.

## 2. Cómo se garantiza que el planificador no escribe (dos capas)

1. **Denegación en el hook de agy (`guard_agy.py`).** `flujo.py` publica
   `ECOSISTEMA_MODO_PLANIFICADOR=1` en el entorno **solo** mientras crea el proceso del planificador
   (el hijo lo hereda en el `Popen`; se restaura al volver, respetando un valor previo). Con esa
   marca, `guard_agy.evaluar_llamada` deniega toda herramienta de escritura (`write_file`,
   `edit_file`, …) y todo `run_command` con la regla `modo_planificador`; la lectura sigue permitida.
   Es una variable **propia y distinta** de `ECOSISTEMA_DELEGATION_DEPTH`, que no se toca.
   La capa **solo agrega denegaciones**: no debilita ninguna regla previa del adaptador.
2. **Verificación posterior fail-closed (`_estado_git`).** Se compara `git status --porcelain -uall`
   más la huella SHA-256 de cada archivo ya modificado o no rastreado antes y después del
   planificador, excluyendo únicamente `docs/archivo_despachos.md` y `shared/ESTADO_PROYECTO.md`
   (contabilidad automática que escribe el despachador al archivar el cierre; `logs/` no se ignora
   en código). Si cambió cualquier otra ruta o el contenido de un archivo previamente modificado →
   estado `planificador_escribio` y **no se despacha ningún paso**. Si el estado de git o alguna
   huella no se puede leer → estado `error` (no se asume que no hubo escritura). Esta capa es la que
   cubre el camino de Cline, cuyo hook (`barrera_comandos.py`) no se puede editar en este encargo.

Si en el futuro hiciera falta un rol nuevo en el SSOT para el planificador, **no se crea aquí**: se
propone a Nexo (dueño del SSOT).

## 3. Ejecución, contexto y guardrails

- **Contexto entre pasos:** antes de cada paso (salvo el primero) se antepone el bloque delimitado de
  los pasos de `contexto_de` (o del paso anterior) construido con
  `contexto_despachos.construir_contexto` (topes 4 000/8 000, máximo 3 fuentes, genealogía bloqueada
  hacia otros dominios, delimitadores con nonce). Si el contexto no se puede construir, el paso corre
  **sin** contexto: nunca se pasa texto crudo.
- **Guardrails del Punto 1:** los pasos `codigo`, `investigacion` y `genealogia` se validan con
  `guardrails_salida.validar_salida`; los tipos no piloto (`documentacion`, `arquitectura_ssot`,
  `costos`) se registran como `sin guardrail de hechos` **sin fingir verificación**.
- **Reintentos:** 1 reintento local por paso con el motivo exacto como feedback; si vuelve a fallar,
  **1 sola** intervención de recuperación del planificador en todo el flujo con enum cerrado
  (`reintentar_con_ajuste` | `reasignar_rol` | `detener_y_escalar`). Una respuesta fuera del contrato
  se interpreta como `detener_y_escalar` (fail-closed). Después de la recuperación, si vuelve a
  fallar: `paso_fallido`.
- **Serie:** los pasos se ejecutan **siempre** en serie (`SERIE_SIEMPRE = True`), también los de
  genealogía; hay prueba explícita de que nunca hay dos despachos solapados.

## 4. Topes duros (ADR-002, estándar aprobado por Jeremy)

| Tope | Valor | Estado al superarlo |
| :--- | :--- | :--- |
| Pasos | 5 | `tope_pasos` (un plan de 6 se rechaza antes, como `plan_invalido`) |
| Despachos totales (planificador + pasos + reintentos + recuperación) | 8 | `tope_despachos` |
| Dinero acumulado (motores de pago) | US$ 0.10 | `tope_usd` |

Estados finales: `completado`, `plan_invalido`, `requiere_aprobacion`, `paso_fallido`, `tope_pasos`,
`tope_despachos`, `tope_usd`, `detenido_por_recuperacion`, `planificador_escribio`, `error`, y
`dry_run` para la vista previa sin despachos.

## 5. Aprobación explícita (`--aprobar`)

La compuerta devuelve `requiere_aprobacion` (y **no** ejecuta nada) si algún paso declara
`requiere_nivel_2`, si un paso de genealogía pide escribir (verbo de escritura o ruta `.ged`), o si
el plan tiene más de 3 pasos. Con `--aprobar` se ejecuta y el motivo queda registrado como
`aprobado explícitamente`.

## 6. Buzón de Telegram: `/flujo` es OPT-IN y está APAGADO por defecto

- Una orden que empieza por `/flujo` (o `/flujo@bot`) se atiende con `flujo.py` **solo** si
  `config_buzon.json` trae `"flujo_activo": true`. La clave vive en la configuración, **nunca** en una
  variable de entorno, y su valor por defecto en código es `false`.
- Cualquier otra orden sigue **exactamente** la vía directa actual (mismo rol, mismo despacho, mismos
  topes). El bloqueo terminal de los hijos normales no cambia.
- Con el flujo apagado, una orden `/flujo` se cierra como `bloqueada` con detalle
  `flujo_desactivado`: nunca se despacha el texto crudo a un rol.
- Los topes diarios del buzón se mantienen: se comprueba `gasto_del_dia` antes de arrancar el flujo y
  el tope del flujo baja al `tope_orden_usd` si es menor.

**Cómo activarlo:** `"flujo_activo": true` en `src/core/config_buzon.json` (decisión de Jeremy) y
reiniciar el buzón. Para probarlo sin Telegram: `python -m src.core.flujo --pedido "..." --dry-run`.

## 7. Punto de extensión para el punto 3

`ejecutar(..., registrar_checkpoint=...)` recibe un callback con el estado ya serializado y redactado
(se invoca tras el plan y tras cada paso). Hoy el defecto es un **no-op** (`_sin_checkpoint`): **no**
se escriben checkpoints en `logs/flujos/` todavía. El punto 3 sustituirá ese no-op por el escritor
real sin tocar la lógica de ejecución.

## 8. Pruebas (`src/core/test_flujo.py`, 40 casos, sin red ni procesos)

Plan válido ejecutado en orden; modo planificador publicado y restaurado; `--dry-run` sin despachos;
pedido vacío; plan de 6 pasos rechazado; rol inexistente y rol no enrutable (`despachador`); ciclo;
campo extra (`extra="forbid"`); dependencia inexistente; tipo fuera del catálogo; escritura fuera de la
frontera del rol; reintento de formato y luego `plan_invalido`; plan válido tras un fallo de formato;
tipo no piloto sin guardrail de hechos; contexto delimitado entre pasos; genealogía bloqueada hacia
otro dominio; contexto no construible → paso sin contexto; fallo → reintento → recuperación →
detención; recuperación con ajuste que vuelve a fallar; reasignación a rol inválido; tope de 8
despachos; tope de US$ 0.10; despacho sin saldo; Nivel 2 requiere aprobación y con `--aprobar` se
ejecuta; más de 3 pasos; genealogía con escritura; planificador que escribió; git ilegible;
`logs/` no cuenta como escritura; genealogía en serie; guard de agy con y sin la marca; guardrails
reales del Punto 1; buzón por vía directa, `/flujo`, `/flujo@bot`, flujo apagado y
`flujo_activo` no activable por entorno.

## 9. Limitaciones y pendientes

- **Sin síntesis final** del planificador: el flujo devuelve el informe determinista de los pasos
  (la síntesis con 1 llamada extra queda para cuando Jeremy la priorice; hoy ahorra un despacho).
- **Sin checkpoint en disco** (punto 3) y sin reanudación desde el paso fallido.
- **Secuencial puro:** no hay paralelismo ni `git worktree` (eso es `COR-005` fase 5a-II).
- **La capa 1 solo cubre agy.** En Cline el planificador queda protegido por la verificación posterior
  (capa 2), que rechaza el plan pero no impide el intento de escritura.
- El planificador es un rol de propósito general en modo restringido: si se promueve a «modo jefe»
  hace falta un ADR nuevo con los topes del punto 6 (decisión de Jeremy).

## 10. Correcciones tras la revisión de la raíz (31-dic-2026)

1. **Lectura del texto completo sin truncado de 1 200 caracteres (`src/core/flujo.py`):**
   - Antes `_despachar_y_esperar` leía `monitor.get("respuesta")`, que `monitorizar_compacto` recorta
     a `MAX_RESPUESTA_COMPACTA = 1200`: un plan o salida de paso más larga perdía el bloque
     `<<<SALIDA_ESTRUCTURADA>>>` final y fallaba la validación.
   - Ahora `_texto_completo` lee la salida íntegra mediante `src.core.monitor.texto_final(ruta)` (sin
     recorte y redactada) cuando `completado` es `True` —compatible con JSONL de Cline (`run_result`
     / `done`) y JSON único de `agy` (`status` / `response`)—, respaldando en
     `monitor.get("respuesta")` si no hay archivo en disco. Un despacho `procedencia_rechazada` o
     detenido nunca lee la salida cruda de disco.
   - Pruebas agregadas en `src/core/test_flujo.py`: respuestas de > 1 200 caracteres tanto en JSONL de
     Cline como en JSON de `agy` (planificador y paso piloto con guardrails reales) + contraprueba de
     `procedencia_rechazada`.
2. **Contexto entre pasos con `dispatch_id` / `previo.salida` (`src/core/flujo.py`):**
   - Antes `_fuentes_de_contexto` pasaba `previo.salida` como ruta cruda cuando `previo.validacion` era
     `None` (pasos no piloto), lo que hacía que `contexto_despachos.construir_contexto` tomara
     `_resolver_desde_ruta` sin leer `deleg_<tag>.cierre.json`, `.meta.json` (`agent_id`) ni
     `salidas/<tag>.json`, y fallara si `dir_logs` difería de `logs/`. Además ignoraba
     `previo.dispatch_id` cuando no había `previo.salida`.
   - Ahora `_referencia_contexto` extrae el tag hexadecimal de `deleg_<tag>.out.json` (12 chars en
     despachos reales, frente a la clave SHA-256 de 64 chars) para que `construir_contexto` resuelva
     cierre, meta, `agent_id` (barrera de genealogía) y salida validada; conserva la ruta literal si
     el archivo tiene nombre no estándar o vive en otra subcarpeta, y respalda en `previo.dispatch_id`
     (incluyendo prefijo de 12 hex) si falta `previo.salida`.
   - Pruebas agregadas en `src/core/test_flujo.py`: paso no piloto Cline JSONL con clave de 64 hex y
     evidencia `deleg_<12hex>.out.json`; paso no piloto `agy` con `agent_id` de genealogía en
     `.cierre.json` bloqueado hacia `programador`; evidencia con ruta personalizada; paso con solo
     `dispatch_id` (64 hex).
3. **Alineación de `pytest` / `ruff check` entre `--settings` y `guard_agy.py`:**
   - **Pruebas ampliadas en `src/core/test_guard_agy.py`:** se cubren `pytest`, `pytest.exe`,
     `.venv/Scripts/pytest.exe`, `python.exe -m pytest`, `py -m pytest`,
     `.venv/Scripts/python.exe -m pytest`, `./.venv/Scripts/python.exe -m pytest`, las variantes
     análogas de `ruff check`, y las formas peligrosas (`cmd /c pytest -q`,
     `cmd /c .venv\Scripts\python.exe -m pytest -q`, `pytest; Remove-Item x`, `python -m http.server`,
     `py -m http.server`).
   - **Propuesta al dueño (`arquitecto-ecosistema`, Nivel 1) para `src/core/config_bolsas_motores.json`:**
     `src/core/config_bolsas_motores.json` cae fuera de la frontera de escritura de `programador`
     (`src/**/*.py`, `shared/REGISTRO_ROLES.md`; cumplimiento duro en `guard_agy.py` y
     `politica_escritura_agy.py`). Se propone a `arquitecto-ecosistema` reemplazar la regla 1 de
     `permisos_headless_agy.permissions.allow` por tres reglas ancladas (`^...$`, sin metacaracteres
     de shell ni `command(*)`) y añadir la denegación de flags de escritura de `ruff check` en
     `permissions.deny`:

     ```json
     "allow": [
       "command(regex:^(?:(?:(?:\\.[/\\\\])?\\.venv[/\\\\]Scripts[/\\\\])?pytest(?:\\.exe)?|(?:(?:\\.[/\\\\])?\\.venv[/\\\\]Scripts[/\\\\]python(?:3(?:\\.\\d+)?)?(?:\\.exe)?|python(?:3(?:\\.\\d+)?)?(?:\\.exe)?|py(?:\\.exe)?(?:\\s+-[23](?:\\.\\d+)?)?)\\s+-m\\s+pytest)(?:\\s+[^\\r\\n;&|><`%^!$]+)?$)",
       "command(regex:^(?:(?:(?:\\.[/\\\\])?\\.venv[/\\\\]Scripts[/\\\\])?ruff(?:\\.exe)?|(?:(?:\\.[/\\\\])?\\.venv[/\\\\]Scripts[/\\\\]python(?:3(?:\\.\\d+)?)?(?:\\.exe)?|python(?:3(?:\\.\\d+)?)?(?:\\.exe)?|py(?:\\.exe)?(?:\\s+-[23](?:\\.\\d+)?)?)\\s+-m\\s+ruff)\\s+check(?:\\s+[^\\r\\n;&|><`%^!$]+)?$)",
       "command(regex:^(?:\\.[/\\\\])?\\.venv[/\\\\]Scripts[/\\\\]python\\.exe\\s+-m\\s+(?:src\\.core\\.[a-z_]+|src\\.systems\\.radar\\.audit_secrets)(?:\\s+[^\\r\\n;&|><`%^!$]+)?$)"
     ]
     ```

     y en `permissions.deny`:

     ```json
     "command(regex:.*\\bruff\\s+check\\b.*(--fix|--fix-only|--unsafe-fixes|--add-noqa|--output-file).*)"
     ```

     Tras aplicar el JSON, añadir en `test_guard_agy.py` la prueba de paridad `settings` ↔ `guard_agy`
     sobre el conjunto permitido y el conjunto peligroso.
   - **Aplicado por `arquitecto-ecosistema` (31-dic-2026, Nivel 1, encargo `logs/aula_tareas/settings_pytest.md`):**
     se reemplazó la regla 1 de `permisos_headless_agy.permissions.allow` en
     `src/core/config_bolsas_motores.json` por las tres reglas ancladas (`^...$`) para `pytest`,
     `ruff check` y `-m src.core.<modulo>` / `-m src.systems.radar.audit_secrets`, y se añadió la
     regla `deny` de flags de escritura de `ruff check`, incorporando tres correcciones tras la
     revisión crítica de la propuesta:
     1. Reemplazo de `\s+` por `[ \t]+` en las tres reglas `allow` (en regex `\s` incluye `\r`/`\n`,
        por lo que `pytest\ngit push` o `ruff\ncheck .` habría pasado la regla propuesta).
     2. Inclusión de `(?:\.exe)?` y delimitador `\s(--fix|...)(?:=|\s|$)` en la regla `deny` de
        `ruff check` (la propuesta `\\bruff\\s+check\\b` no bloqueaba `ruff.exe check --fix .` ni
        `.venv\Scripts\ruff.exe check --fix .`).
     3. Uso de `[/\\]+` en rutas `.venv/Scripts/` para cubrir rutas con barras dobles y se mantuvo
        intacto el resto de `allow`/`deny`.
     Se agregaron las pruebas de paridad `settings` ↔ `guard_agy` en `src/core/test_guard_agy.py`
     (`test_paridad_settings_y_guard_agy_comandos_permitidos`,
     `test_paridad_settings_y_guard_agy_comandos_peligrosos` y
     `test_settings_conserva_modulos_core_y_audit_secrets_sin_encadenar`). Nota: la evaluación en
     vivo contra el binario `agy` no se ejecutó en esta sesión hoja (bloqueada por `guard_agy.py`);
     los patrones usan exclusivamente sintaxis estándar RE2/ECMAScript/Python sin lookarounds.
4. **Falso positivo `planificador_escribio` por contabilidad automática y huella de archivos ya
   modificados (`src/core/flujo.py`, encargo `logs/aula_tareas/plan_git_fp.md`):**
   - En la prueba real, `archivo_despachos.registrar_cierre` actualizó automáticamente
     `docs/archivo_despachos.md` y `shared/ESTADO_PROYECTO.md` al cerrar el despacho del
     planificador, disparando un falso positivo `planificador_escribio` pese a un plan válido.
   - `_normalizar_estado_git` excluye ahora **únicamente** `RUTAS_CONTABILIDAD_IGNORADAS`
     (`docs/archivo_despachos.md` y `shared/ESTADO_PROYECTO.md`, sin excluir borrados `D` ni
     renombres `->`) y **deja de ignorar `logs/`** (los artefactos de runtime ya están en
     `.gitignore`, mientras cualquier entrada en `logs/` que reporte git sí dispara rechazo).
   - `_foto_estado_git` / `_estado_git` (`git -c core.quotepath=false status --porcelain -uall`)
     añaden la huella SHA-256 corta de cada archivo sucio no excluido antes y después del
     planificador (fail-closed si falla la lectura; `.env`/`.env.*` salvo `.env.example` usan
     metadatos sin abrir contenido), detectando escrituras adicionales sobre archivos que ya
     estaban modificados antes de arrancar. `ejecutar` normaliza siempre ambos extremos antes de
     comparar.
   - Pruebas agregadas en `src/core/test_flujo.py` (54 casos en total): cambios solo en las dos
     rutas de contabilidad no disparan `planificador_escribio`; cambio en otro archivo junto con
     contabilidad sí; cambio en `logs/` sí; archivo previamente modificado cuyo contenido cambia sí
     (y sin cambio de contenido completa); borrado/renombre de ruta de contabilidad sí; fallo de
     huella es fail-closed.
5. **Contrato de salida en pasos piloto y extracción robusta por líneas propias (`src/core/flujo.py`,
   encargo `logs/aula_tareas/plan_contrato_paso.md`):**
   - En el smoke real (`flujo 1e10c4ecf779`), un plan válido de 1 paso (`arquitecto-ecosistema`,
     tipo `investigacion`) terminó en `detenido_por_recuperacion` por tres causas encadenadas:
     (1) el paso piloto no recibía el contrato de salida del Punto 1 en su tarea y respondió en
     markdown sin bloque (`logs/deleg_e505534d24b1.out.json`); (2) el reintento devolvió JSON puro
     válido de `SalidaInvestigacion`, pero su `resumen` mencionaba
     `<<<SALIDA_ESTRUCTURADA>>>/<<<FIN_SALIDA_ESTRUCTURADA>>>` y `rfind` lo rompió extrayendo `"/"`
     (`logs/deleg_0b10c12efa70.out.json`); (3) la recuperación trajo un bloque válido pero su
     `ajuste` mencionaba los delimitadores literales y falló igual con `JSONDecodeError`
     (`logs/deleg_6f93c7a3582b.out.json`).
   - **Contrato en pasos piloto (`CONTRATOS_SALIDA_PILOTO`, `contrato_salida_paso`):** para
     `codigo` (`SalidaCodigo`), `investigacion` (`SalidaInvestigacion`) y `genealogia`
     (`SalidaGenealogia`), `_ejecutar_paso` agrega al final de la tarea del paso, del reintento
     local y del reintento de recuperación el contrato exacto del esquema (campos permitidos y
     `extra="forbid"`), pidiendo solo el JSON dentro de `<<<SALIDA_ESTRUCTURADA>>>` ...
     `<<<FIN_SALIDA_ESTRUCTURADA>>>` con cada delimitador solo en su propia línea. Tipos no piloto
     (`documentacion`, `arquitectura_ssot`, `costos`): sin cambio.
   - **Extracción robusta propia (`extraer_bloque_estructurado` y `_validar_salida_paso`, sin tocar
     `guardrails_salida.py`):** se usa en plan (`extraer_plan`), pasos piloto
     (`_validar_salida_paso`) y recuperación (`_pedir_recuperacion`). Reconoce delimitadores solo
     cuando ocupan su propia línea (`linea.strip() == delimitador`), toma el último bloque si hay
     varios, y acepta JSON puro solo si no hay bloque en líneas propias y el texto completo (sin
     espacios ni BOM) es un objeto JSON válido. Al delegar el objeto JSON a
     `guardrails_salida.validar_salida`, escapa `<`/`>` como `\u003c`/`\u003e` para que el `rfind`
     interno de `guardrails_salida.py` no rompa menciones literales dentro de strings (el parser
     JSON restaura el texto original exacto).
   - **Pruebas agregadas en `src/core/test_flujo.py`:** verificación con las tres respuestas reales
     redactadas del smoke `1e10c4ecf779` (extracción unitaria, reintento local con JSON puro y
     recuperación del planificador completando el flujo), múltiples bloques en líneas propias,
     planes con delimitadores en línea, y presencia/ausencia del contrato exacto para todos los
     tipos piloto y no piloto (en tarea inicial y reintento).
6. **Línea base del árbol por paso y `md5_antes` en genealogía (`src/core/flujo.py`, encargo
   `logs/aula_tareas/plan_baseline.md`):**
   - En el segundo smoke real (`flujo ab1451d860bd`), el paso `p1` (`investigacion`, solo lectura)
     entregó el bloque estructurado correcto, pero el guardrail del Punto 1 falló con
     `cambios_fuera_de_permitido` listando archivos ya sucios antes del flujo (trabajo sin commit
     de la sesión) y las dos rutas de contabilidad automática del despachador
     (`docs/archivo_despachos.md`, `shared/ESTADO_PROYECTO.md`), porque `_verificar_paso` dejaba
     `Contexto.cambiados=None` y `guardrails_hechos.py` consultaba todo `git diff` del árbol.
   - **Foto antes/después de cada paso (`_archivos_cambiados_entre_fotos`, `_intentar_paso`, sin
     editar `guardrails_hechos.py`):** antes de cada paso se toma la foto del árbol reutilizando
     `observador` (`git -c core.quotepath=false status --porcelain -uall` + huella SHA-256 corta
     por archivo sucio). Tras cada intento del paso se toma la foto posterior y se calculan
     únicamente las rutas cambiadas **durante** el paso (nuevos sucios, sucios cuya huella o estado
     git cambió, o archivos que dejaron de estar sucios), excluyendo `RUTAS_CONTABILIDAD_IGNORADAS`
     (`docs/archivo_despachos.md` y `shared/ESTADO_PROYECTO.md`, sin excluir borrados `D` ni
     renombres `->`). Esa lista se pasa al guardrail en `Contexto(cambiados=...)`, evitando
     consultar git global y detectando cualquier escritura real del paso. Si falla la toma de la
     foto antes o después del paso → **fail-closed** (`ESTADO_ERROR`).
   - **Genealogía (`_preparar_md5_antes_paso`, `_tomar_md5_antes_genealogia`):** para pasos de
     tipo `genealogia` donde aplica `requiere_sin_cambios` (p. ej. `consulta-genealogia` o paso sin
     escritura/Nivel 2), se toma `md5_antes` antes del paso (solo hashes MD5 de los `.ged`/`.gedcom`
     existentes del encargo y del SSOT resuelto vía `src.systems.genealogia.config`, sin abrir ni
     registrar contenido) y se inyecta en `Contexto.md5_antes`.
   - **Pruebas agregadas en `src/core/test_flujo.py`:** cálculo unitario del diff entre fotos;
     árbol con cambios previos + paso de investigación sin escrituras (pasa); paso que modifica un
     archivo previamente sucio, crea uno nuevo o limpia uno previo durante su ejecución (falla);
     contabilidad automática durante el paso (no falla); fallo de foto antes/después del paso
     (fail-closed `ESTADO_ERROR`); y paso de genealogía tomando `md5_antes` automáticamente (pasa
     sin cambios y falla si muta el `.ged`).
