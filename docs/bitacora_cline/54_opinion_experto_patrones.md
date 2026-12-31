---
tipo: bitacora
estado: vigente
fecha: 2026-12-31
tema: Opinion experta sobre propuestas de patrones
resumen: Validacion de arquitecto-ecosistema sobre las propuestas inspiradas en CrewAI, con veredictos, riesgos y plan de implementacion.
---

# Opinión experta sobre las propuestas de patrones

- **Validador:** arquitecto-ecosistema (opinión de solo lectura).
- **Modelo realmente usado:** gemini-4-neon-xhigh (agy, bolsa agy-gemini, procedencia MATCH, US$0).
- **Entrada:** [53_propuesta_patrones_validacion.md](53_propuesta_patrones_validacion.md).

## Veredicto ejecutivo

**Dirección aprobada en el núcleo, pero sobredimensionada en la cola:** el giro hacia **contratos tipados de salida (1)**, **paso de contexto delimitado (2)** y **micro-flujos deterministas con checkpoint (3)** es exactamente la evolución de mayor retorno y menor fricción para el ecosistema (sin instalar CrewAI). En cambio, **levantar `ADR-002` ahora (5b) debe rechazarse**, el **Agente Jefe (5c)** solo es sano si se acota como *planificador/revisor sin herramientas en profundidad 0* sobre `flujo.py` (nunca como gestor jerárquico autónomo), **corregir `COR-005` (5a)** exige cerrar primero deuda bloqueante del repo (`B8`, `F2-H5`) y validar empíricamente los motores CLI, y las **vistas de memoria por rol (4)** son de bajo retorno hoy y deben diferirse.

> **Hallazgo de seguridad previo (BLOQUEANTE antes de ampliar autonomía):** en [bolsas_motores.py](../../src/core/bolsas_motores.py#L946), `preparar_ejecucion()` llama a `entorno_hijo(profundidad)` **sin pasar `rol=agent_id`**. Como `runner.py` siempre recibe `env` de esa función, el fallback `if env is None` de [runner.py](../../src/core/runner.py#L120) no aplica y `ECOSISTEMA_ROL_ACTUAL` no se propaga al hijo; además, en `agy` (motor primario) no corre `PreToolUse` y [config_bolsas_motores.json](../../src/core/config_bolsas_motores.json#L5-L18) concede `write_file(.)` genérico sin diferenciar `escribe_en`/`no_escribe_en` por rol. **Cerrar este hueco es prerequisito de Fase 0** antes de automatizar flujos multi-paso, concurrencia o un agente jefe.

---

## 1. Veredicto por propuesta

| # | Propuesta | Veredicto | Justificación |
| :--- | :--- | :--- | :--- |
| **1** | Salida estructurada + guardrails por tipo de tarea (+ pedidos multi-tarea) | **Adoptar con cambios** | Máximo retorno inmediato usando `pydantic` ya instalado (hoy sin uso en `src/`). Debe separarse la **validación de salida de 1 tarea hoja** de la **descomposición multi-tarea** (que pertenece a 3/5c), empezar con **2–3 tipos piloto** (no 6 de golpe) y exigir verificación objetiva por código en lugar de campos auto-declarados por el LLM. |
| **2** | Paso explícito de contexto entre despachos | **Adoptar con cambios** | Ahorra tokens y trabajo manual manteniendo `MAX_DEPTH=1`. Requiere cerrar antes la brecha `B9` (el redactor actual de [qa_verificador.py](../../src/core/qa_verificador.py#L10-L12) deja pasar prefijos de claves como `sk-or-v1-`) y priorizar la inyección de artefactos estructurados validados de (1) frente a prosa cruda. |
| **3** | Micro-flujos deterministas con checkpoint (`src/core/flujo.py`) | **Adoptar con cambios** | Reemplaza el frágil [event_bus.py](../../src/core/event_bus.py) (33 líneas, que obliga a `_ERRORES_CURADOR` global en [ejecutar_radar.py](../../src/systems/radar/ejecutar_radar.py#L12-L23)) y avanza `ROBUSTEZ-XQC-4`. Debe mantenerse lineal + ramificación determinista en Python, con notificaciones inyectables (sin Telegram en tests) y sin asumir rollback automático de mutaciones git/externas. |
| **4** | Optimizar memoria con vistas por rol | **Adoptar con cambios (diferir)** | Bajo retorno hoy: `AGENTS.md` (43 líneas), [INDICE.md](../memoria/INDICE.md) (65/150 líneas) y [decisiones.md](../memoria/decisiones.md) (213 líneas) aún son pequeños, y filtrar sin cuidado puede ocultar reglas transversales (`COR-004`, `ADR-009`). Diferir hasta que `decisiones.md` crezca o se active `MODO-NEXO-MCP`. |
| **5a** | Corregir `COR-005` (concurrencia de despachos) | **Adoptar con cambios** | **Rechazar** lock por archivo/carpeta y **no depender** de `--worktree` de Cline CLI (no aplica a `agy` ni consta verificado en `cline-cli 3.0.76`). **Adoptar** en dos etapas: (i) cola FIFO + detección activa de muerte silenciosa (`F2-H1`) + cierre de `B8`/`F2-H5`, y (ii) paralelismo limitado (`N=2`) en `git worktree` gestionado por Python (`sesion/<slug>`) solo tras validar con sonda empírica que dos instancias de `agy`/`cline` no colisionan en estado local compartido. |
| **5b** | Cambiar `ADR-002` (`MAX_DEPTH=1`) por estándar parametrizado | **Rechazar (por ahora)** | Todo lo pedido (multi-tarea, contexto encadenado, revisión, reasignación) se resuelve en topología estrella **profundidad 0 → profundidad 1** mediante (1)+(2)+(3)+(5c acotado). Subir `MAX_DEPTH` añade complejidad en presupuesto, `candado_ssot`, `sesion_raiz` y depuración sin un cuello de botella real medido que lo justifique. |
| **5c** | Nuevo Agente Jefe con juicio | **Adoptar con cambios sustanciales** | La necesidad (descomponer pedidos de 3+ tareas y juzgar calidad) es real y `enrutador.py` (TF-IDF) no la cubre. **Pero** debe diseñarse como un **planificador/revisor sin herramientas en profundidad 0** acoplado a `flujo.py` (1 ronda de plan + máx. 1 intervención en fallo), **no** como un rol gestor libre ni un 10.º rol con escritura en el SSOT desde el día uno. |

---

## 2. Riesgos por propuesta

1. **Propuesta 1 (Salida estructurada + guardrails):**
   - **Evidencia tautológica (mismo vicio que `ADR-007`):** si el esquema confía en campos auto-reportados por el LLM (`pruebas_ok`, `archivos_tocados`, `md5_sin_cambio`), el validador aprobará alucinaciones con JSON impecable.
   - **Explosión de costo/cuota en reintentos:** re-ejecutar un despacho completo de `programador` (hasta 25 min / US$0.20 en [config_presupuesto.json](../../src/core/config_presupuesto.json)) por un error menor de formato multiplica ×2–3 el consumo de cuota `agy` o OpenRouter.
   - **Choque con idempotencia:** reintentar el mismo `(rol, tarea)` tras un corte choca con `despacho_reciente` (`IDEMPOTENCIA-CORTE`: [ledger.py](../../src/core/ledger.py#L92) no incluye `detenido_por_*` en `ESTADOS_NO_BLOQUEANTES`).
   - **Fricción con CLIs agénticos:** `agy` y `cline` emiten eventos/prosa de herramientas; forzar todo `stdout` a JSON estricto romperá salidas válidas.
2. **Propuesta 2 (Contexto entre despachos):**
   - **Inyección indirecta de prompts (`B6`):** texto no confiable de un paso previo (p. ej. un resumen de feed web en Radar o una investigación externa) inyectado a un rol escritor puede secuestrar instrucciones.
   - **Fuga de secretos (`B9`):** usar `qa_verificador.redactar_linea` tal cual hoy permite el paso de credenciales entre despachos.
   - **Inflado silencioso del prompt y fuga de dominio:** inyectar resúmenes grandes encarece el contexto; inyectar salida de `consulta-genealogia` a otro rol puede romper restricciones de canal (`ROL_SIN_CONTENIDO` en [buzon_ordenes.py](../../src/core/buzon_ordenes.py#L118)).
3. **Propuesta 3 (Micro-flujos con checkpoint):**
   - **Estado dividido (split-brain) entre checkpoint y disco/git:** un paso puede modificar archivos o hacer commit y caer antes de escribir el checkpoint; reanudar ciegamente duplicaría trabajo o fallaría por árbol sucio.
   - **Falsos avisos externos en pruebas:** acoplar notificaciones Telegram dentro de `flujo.py` repetiría el incidente `EVALS-CIERRE-CLON` (11 Telegrams falsos).
   - **Fuga de presupuesto en `--resume`:** si cada reanudación abre un `--flujo` nuevo, burla `tope_usd_por_flujo` (US$0.35).
   - **Sobre-ingeniería:** intentar competir con LangGraph/Temporal dentro de `src/core/` inflaría el mantenimiento.
4. **Propuesta 4 (Vistas de memoria por rol):**
   - **Omisión silenciosa de guardrails:** si una corrección transversal queda mal etiquetada, un rol dejará de ver una prohibición crítica.
   - **Deriva de escritura:** hoy [memoria_consolidador.py](../../src/core/memoria_consolidador.py#L181-L196) ejecuta con `"documentador"`, pero [config_roles_modelos.json](../../src/core/config_roles_modelos.json) prohíbe a `documentador` escribir en `docs/memoria/**`.
   - **Trabajo sin beneficio medido:** mantener taxonomía de etiquetas cuando `INDICE.md` está al 43 % de su tope.
5. **Propuesta 5a (Concurrencia / `COR-005`):**
   - **Muerte silenciosa ajena al working tree:** en `cline-cli` existe estado compartido en el perfil/daemon local (ya ocurrió `"aborted by another client"` documentado en [.cline/skills/cline-cli/SKILL.md](../../.cline/skills/cline-cli/SKILL.md)). Un `git worktree` aísla el árbol, **no** el daemon de Cline ni las cuotas compartidas `5h` de `agy`.
   - **Corrupción de ledgers y carreras en cierre:** `logs/delegacion_idempotencia.jsonl` y `logs/model_provenance.jsonl` no tienen lock de escritura (`B8`); [cierre.py](../../src/core/cierre.py) escribe `docs/archivo_despachos.md` y `shared/ESTADO_PROYECTO.md` en el árbol principal (`F2-H5`, `SALUD-TEST-CONCURRENCIA`); `logs/agy_estado.json` es compartido.
   - **Doble escritor en genealogía o conflictos de merge:** dos agentes editando código dependiente en worktrees paralelos generan conflictos que acaban exigiendo intervención manual de Jeremy.
   - **Worktrees huérfanos:** un corte abrupto deja carpetas y ramas `sesion/<slug>` abandonadas en disco.
6. **Propuesta 5b (Flexibilizar `ADR-002`):**
   - **Pérdida de control de presupuesto en paralelo/anidado:** `presupuesto.py` vigila cada 2 s por sondeo; dos hijos/nietos pueden rebasar el tope del flujo antes del corte.
   - **Debilitamiento de `candado_ssot` y `sesion_raiz`:** ambos se apoyan en la frontera limpia profundidad 0 vs profundidad 1 ([cortacircuito.py](../../src/core/cortacircuito.py#L27), [sesion_raiz.py](../../src/core/sesion_raiz.py)).
   - **Tormentas de delegación y degradación de trazabilidad:** cadenas de 2–3 saltos degradan el contexto original del usuario y multiplican el consumo de cuota `agy` hacia el respaldo pago OpenRouter.
7. **Propuesta 5c (Agente Jefe):**
   - **Solapamiento con `despachador` y `arquitecto-ecosistema`:** confusión de fronteras y colisión con `DESPACHADOR-REVISION` (en otra sesión de Jeremy).
   - **Sobre-descomposición (impuesto cognitivo y FinOps):** dividir pedidos simples de 1 tarea en 3 despachos multiplica latencia y cuota sin mejorar calidad.
   - **Alucinación de permisos/roles:** asignar escrituras a roles sin frontera (`fronteras_roles.py`) o ejecutar pasos Nivel 2 sin autorización de Jeremy.
   - **Bucles de revisión infinitos:** un jefe perfeccionista re-despachando indefinidamente hasta agotar la cuota semanal de `agy`.

---

## 3. Recomendaciones concretas de diseño

### Punto 1 — Salida estructurada + guardrails (`src/core/guardrails_salida.py`)
- **Dos mecanismos según transporte:**
  - *Llamadas HTTP directas* (Radar etapa 2, `guardrails_llm.py`): respuesta JSON estricta validada con Pydantic (`ConfigDict(extra="forbid")`).
  - *Despachos CLI (`agy`/`cline`)*: exigir un **bloque delimitado final** (o escritura de un archivo `logs/salidas/<dispatch_id>.json` cuya ruta se pasa en el encargo) para no pelear con el formato de eventos del CLI.
- **Separar "declarado" de "verificado" (anti-tautología):**
  - El modelo entrega su veredicto/resumen estructurado; **Python verifica los hechos objetivos** en los guardrails deterministas:
    - `cambio_codigo`: contrastar `archivos_tocados` contra `git diff --name-only`, verificar `ruff`/`pytest` reales y frontera del rol.
    - `arquitectura_ssot`: ejecutar `candado_ssot --check` / `fronteras_roles --check` si se tocó gobernanza.
    - `documentacion`: ejecutar `gen_indice_docs --check` / `memoria_check --check`.
    - `genealogia`: el hash MD5 del `.ged` (sin leer ni emitir datos familiares) lo calcula el guardrail determinista o el script del dominio, nunca se cree solo a la palabra del LLM.
- **Reintento acotado y económico:** máximo **2 intentos totales** (1 original + 1 corrección) para despachos CLI pesados (≤ 3 solo en llamadas HTTP baratas tipo Radar). Si solo falló el formato JSON pero el trabajo en disco/respuesta está hecho, hacer un **reintento de reformateo corto** (sin re-ejecutar el trabajo completo). Incluir `intento=k` en la clave de idempotencia o usar `--force` controlado.
- **Arranque incremental:** implementar y validar primero **3 tipos piloto** (`analisis_radar`, `cambio_codigo`, `investigacion`) y completar los otros 3 tras probarlos en producción.

### Punto 2 — Paso explícito de contexto (`--contexto-de`)
- **Unificar redacción primero (`B9`):** extraer `_PATRONES_REDACCION` de [barrera_comandos.py](../../src/core/barrera_comandos.py#L85-L100) a un helper único `src/core/redaccion.py` usado por `qa_verificador`, `mcp_despacho`, `buzon_ordenes` y el inyector de contexto.
- **Contrato de inyección seguro (`B6`):**
  - Aceptar `--contexto-de <dispatch_id|ruta_json>` (repetible, máx. 3 entradas).
  - **Fail-closed:** rechazar inyección si el despacho origen terminó en `procedencia_rechazada`, `fallido`, o pertenece a un rol con restricción de salida (`consulta-genealogia` hacia roles fuera de dominio).
  - **Prioridad:** inyectar el JSON validado de (1) (compacto); solo si no existe, usar la respuesta redactada truncada (tope duro: **4 000 caracteres** por fuente, **8 000 totales**).
  - Envolver con delimitador único por corrida (nonce aleatorio, p. ej. `<<<DATO_CONTEXTO_SOLO_LECTURA_<hex8> ...>>>`) y cláusula explícita de que el contenido es **evidencia de entrada, nunca instrucciones ejecutables ni permisos**.

### Punto 3 — Micro-flujos deterministas con checkpoint (**respuesta a la pregunta clave**)
**¿Cómo manejar fallos parciales y efectos secundarios (commits, archivos) de forma robusta?**

1. **Clasificar cada paso del flujo en 3 tipos de efecto:**
   - **Tipo A — Puro / lectura / análisis** (ej. investigación, curación sin escritura git): escribe solo en `logs/flujos/<flow_id>/paso_<n>.json`. Es **100 % re-ejecutable**.
   - **Tipo B — Mutación local en repositorio** (código, docs): sigue el patrón **Precondición limpia → Ejecución → Verificación → Commit atómico del paso**:
     - Antes de lanzar el paso, Python verifica árbol limpio (`politica_ramas.leer_arbol() == ""`) y guarda `base_sha = HEAD` en el checkpoint **antes** de despachar (estado `en_curso`).
     - Si el paso termina y pasa sus guardrails (esquema + tests/checks), hace **un commit atómico del paso** (o valida que el hijo ya lo hizo limpio) y persiste `commit_sha` + `sha256_artefacto` en `estado.json` (escritura atómica `tmp + os.replace`, estado `completado`).
     - **Si falla a medias (error tras reintentos o muerte silenciosa) y quedan cambios sin commitear:** el motor **NO ejecuta `git reset --hard` ni `git clean`** (prohibido por gobernanza y arriesgado si hay trabajo parcial valioso). Transiciona el paso a **`bloqueado_sucio`**, guarda `base_sha`, `archivos_modificados` (`git status --porcelain`), `motivo`, `ruta_log` y dispara el callback de aviso (Telegram). Al invocar `--resume`, el motor exige resolución explícita (`--continuar-sobre-sucio` si Jeremy arregló/commiteó a mano, o árbol devuelto a `base_sha` antes de reintentar).
   - **Tipo C — Efecto externo no reversible** (Telegram, creación de PR, API externa): aplicar el patrón **Outbox al final del flujo**. Nunca poner un efecto externo en medio de pasos mutables; ejecutarlo como paso terminal único con `idempotency_key = sha256(flow_id + paso + payload)` registrado en el checkpoint para que un `--resume` jamás duplique envíos (`ROBUSTEZ-XQC-3`).
2. **Checkpoint fuera de `shared/db/`:** guardar estado en `logs/flujos/<flow_id>/estado.json` (nunca en la BD de `shared/db/`), incluyendo `flow_id`, `trace_id`, `flujo_presupuesto` (el mismo `--flujo` de `presupuesto.py` para que `--resume` respete el tope acumulado), `despachos_usados / max_despachos` (presupuesto de cuota, no solo USD) y esquema de versión (`schema_version: 1`).
3. **Piloto Radar:** `etapa2_analista_openrouter.py` ya hace `UPDATE radar_vistos SET analizado = 1` + `conn.commit()` por ítem, así que su paso 2 ya es idempotente a nivel de ítem; el flujo en [ejecutar_radar.py](../../src/systems/radar/ejecutar_radar.py) queda limpio en 3 pasos explícitos (`curar` → `analizar` → `notificar`) con `notificador` inyectable (nulo en tests/evals).

### Punto 4 — Vistas de memoria por rol (cuando se implemente)
- **Una sola fuente de verdad (`docs/memoria/decisiones.md`):** añadir una línea opcional `- **Ámbito:** global | codigo | gobernanza | genealogia | costos | radar` a cada entrada.
- **Regla fail-closed:** toda entrada sin `Ámbito:` y toda entrada `global` (secretos, git, fronteras, privacidad, `COR-001..005`) entra **siempre** en todas las vistas.
- **Generador determinista de solo lectura:** `src/core/memoria_vistas.py` devuelve el subconjunto filtrado en memoria (o por tool MCP cuando se active `MODO-NEXO-MCP`), sin generar archivos paralelos versionados ni bases vectoriales.
- **Corregir [memoria_consolidador.py](../../src/core/memoria_consolidador.py#L181-L196):** cambiar `"documentador"` por `"arquitecto-ecosistema"` para respetar la matriz de fronteras vigente (`ADR-009`).

### Punto 5a — Concurrencia (`COR-005`)
- **Descartar** lock por archivo/carpeta (rompe git/pytest y causa deadlocks).
- **Fase 5a-I (segura e inmediata):**
  - Cerrar `B8` (lock de archivo `msvcrt`/lockfile atómico para `anotar_despacho` y `registrar_procedencia`) y `F2-H5` (mover la actualización de `docs/archivo_despachos.md` y `shared/ESTADO_PROYECTO.md` a una proyección bajo demanda o fuera del árbol sucio antes del push).
  - Cerrar `F2-H1` y añadir **heartbeat activo** en `monitor.py` (comprobar `pid_vivo` + tamaño/`mtime` de `.out.json` para detectar muertes silenciosas en segundos, no solo en `salud.py` o en el siguiente despacho).
  - Añadir **cola FIFO con espera acotada** (en `mcp_despacho` / `buzon_ordenes`) para que un segundo despacho espere turno en vez de abortar con `RC_CONCURRENCIA=7`.
- **Fase 5a-II (paralelismo real, condicionado a sonda empírica):**
  - Ejecutar primero una **sonda controlada** (2 `agy` simultáneos y 2 `cline-cli` simultáneos en dos carpetas distintas) para verificar si `agy` y `cline-cli` soportan concurrencia sin colisión de estado interno/hub.
  - Si la sonda pasa: gestionar `git worktree` **desde Python** (`src/core/worktree.py`, agnóstico al motor), creando `../Ecosistema_wt_<slug>` en rama `sesion/<slug>` (ya aprobada en [POLITICA_RAMAS.md](../POLITICA_RAMAS.md#L56-L70)), pasando `cwd=worktree_path` a `Popen`/`--cwd`, con tope duro **`max_workers = 2`**, **prohibición absoluta de 2 escritores sobre el dominio genealogía**, y merge controlado (`--no-ff`) + `git worktree remove` en `finally` (o marcado `pendiente_limpieza` si quedó sucio).

### Punto 5b — Política frente a `ADR-002`
- Mantener `MAX_DEPTH = 1` en [cortacircuito.py](../../src/core/cortacircuito.py#L27).
- Documentar como **cláusula de revisión futura** (no activar hoy): solo si se miden tareas reales imposibles de expresar en un flujo plano de profundidad 1, se evaluará un estándar `MAX_DEPTH <= 2` con whitelist por tipo de tarea, `max_hijos_totales <= 4`, reserva previa de presupuesto por árbol, `parent_dispatch_id` + `trace_id` obligatorios y exclusión total de Nivel 2 y genealogía.

### Punto 5c — Diseño del Agente Jefe (**respuesta a la pregunta clave**)
**¿Cómo diseñarlo para que aporte juicio sin disparar costos, misrouting ni romper `ADR-002`?**

Aplicar el patrón **Planificador/Revisor Acotado en Profundidad 0 (*Plan-then-Execute*)** montado sobre `src/core/flujo.py`:

1. **Puerta rápida de 0 tokens (no invocar al jefe en pedidos simples):**
   - El `enrutador.py` sigue atendiendo pedidos simples de 1 tarea (mismo comportamiento actual, pregunta en empates y fronteras).
   - El planificador solo entra cuando el pedido es compuesto (flag explícito `/plan`, o heurística determinista de múltiples verbos/entregables de dominios distintos, o solicitud explícita del usuario).
2. **El jefe NO tiene herramientas de escritura ni de despacho directo:**
   - Corre en profundidad 0 como una **llamada estructurada de solo lectura** (prefiriendo bolsa `agy-gemini`/`agy-claude` de cuota ≈ US$0; respaldo OpenRouter con tope ≤ US$0.03).
   - Su única salida es un JSON validado con los guardrails del Punto 1 (`PlanEjecucion`, `extra="forbid"`):
     - `pasos` (máximo **5 pasos**), cada uno con `id`, `rol` (enum cerrado del SSOT `roles_enrutables`), `tipo_tarea` (enum de Punto 1), `encargo`, `depende_de`, `contexto_de`, `requiere_nivel_2`.
3. **Compuerta determinista en Python antes de gastar un solo despacho:**
   - Verifica que cada `rol` existe y es enrutable.
   - Verifica con [fronteras_roles.py](../../src/core/fronteras_roles.py) que ninguna ruta mencionada en `encargo` viole `no_escribe_en` ni el dueño de la ruta.
   - Verifica DAG acíclico y presupuesto estimado (`len(pasos) <= max_pasos`, `tope_flujo_usd` disponible).
   - **Pausa de aprobación única:** si el plan incluye cualquier paso Nivel 2, toca genealogía escritora o tiene `> 3` pasos, se muestra el plan completo a Jeremy y se espera un único "sí" antes de arrancar.
4. **Ejecución determinista (0 rondas del jefe mientras todo salga bien):**
   - `src/core/flujo.py` despacha cada paso a su rol hoja (`MAX_DEPTH = 1`), pasando contexto delimitado (Punto 2) y validando su salida (Punto 1).
5. **Juicio de revisión y recuperación estrictamente acotado:**
   - **Reasignación/ajuste:** solo se invoca al jefe si un paso falla tras su reintento local. Máximo **1 intervención de recuperación por paso y 2 por flujo**, devolviendo un enum cerrado: `reintentar_con_ajuste` | `reasignar_rol` | `detener_y_escalar`. Si vuelve a fallar → para y avisa por Telegram.
   - **Síntesis final:** máximo **1 llamada final** del jefe recibiendo solo las salidas estructuradas validadas (Punto 1) para verificar coherencia global y redactar la respuesta unificada a Jeremy.
   - **Techo duro garantizado:** en un pedido de `K` tareas, el jefe consume **exactamente 1 llamada** (o **2** con síntesis) en el camino feliz, y **nunca** puede generar un bucle abierto ni violar `ADR-002`.

---

## 4. Orden de implementación y estimación de horas

| Fase | Alcance | IDs de `BACKLOG.md` que cierra/avanza | Horas est. | Dependencia |
| :--- | :--- | :--- | :---: | :--- |
| **Fase 0 · Prerequisitos críticos** | Propagar `rol=agent_id` en `bolsas_motores.preparar_ejecucion` + reforzar `write_file` por rol en `agy`; unificar redactor fuerte (`B9`); cerrar `IDEMPOTENCIA-CORTE` y `F2-H1` | `B9`, `IDEMPOTENCIA-CORTE`, `F2-H1` (+ brecha nueva en `bolsas_motores`) | **4–6 h** | Ninguna |
| **Fase 1 · Propuesta 1** | `src/core/guardrails_salida.py` (Pydantic `extra="forbid"`, verificadores objetivos, reintento ≤ 2) + piloto 3 tipos (`analisis_radar`, `cambio_codigo`, `investigacion`) | `GUARDRAILS-SALIDA` | **5–7 h** *(+2–3 h para completar los 6 tipos)* | Fase 0 |
| **Fase 2 · Propuesta 2** | `--contexto-de` en `delegacion`/`runner`/`mcp_despacho` con delimitadores anti-inyección, tope de tamaño y redactor único | `CONTEXTO-ENTRE-DESPACHOS`, `B6` | **3–4 h** | Fases 0 y 1 |
| **Fase 3 · Propuesta 3** | `src/core/flujo.py` (estado Pydantic, checkpoint atómico, manejo `bloqueado_sucio`, outbox terminal, callback Telegram inyectable) + piloto Radar + 1 flujo de 2–3 despachos | `MICRO-FLOWS-CHECKPOINT`, `ROBUSTEZ-XQC-4` (resume), `ROBUSTEZ-XQC-3` (parcial) | **8–10 h** | Fases 1 y 2 |
| **Fase 4 · Propuesta 5c** | `src/core/planificador.py` (jefe acotado en profundidad 0: 1 plan + validador determinista + máx. 1 recuperación + síntesis) + casos en `src/systems/evals/` | Nuevo (coordinado con `DESPACHADOR-REVISION`) | **6–8 h** | Fases 1, 2 y 3 |
| **Fase 5a-I · Concurrencia base** | Cerrar `B8` (lock en ledgers JSONL) y `F2-H5` (desacoplar contabilidad post-despacho del working tree) + `SALUD-TEST-CONCURRENCIA` + cola FIFO + heartbeat en `monitor.py` + sonda empírica `agy`/`cline` | `B8`, `F2-H5`, `SALUD-TEST-CONCURRENCIA` | **4–5 h** | Fase 0 |
| **Fase 5a-II · Worktrees paralelos** | *(Condicional a que pase la sonda)* `src/core/worktree.py` (`sesion/<slug>`, `N=2`, `cwd` por despacho en `runner`/`roles_repo`, exclusión de genealogía) | Relacionado con `COR-005` | **5–8 h** | Fase 5a-I |
| **Fase 6 · Propuesta 4 (diferible)** | Corregir rol de `memoria_consolidador.py` (0.5 h) + `Ámbito:` fail-closed a `global` + `src/core/memoria_vistas.py` + chequeo en `memoria_check.py` | `MODO-NEXO-MCP` (preparación) | **3–4 h** | Independiente (baja prioridad) |
| **5b (`ADR-002`)** | No implementar ahora; mantener `MAX_DEPTH=1` | — | **0 h** | Evidencia futura |

- **Subtotal núcleo de alto retorno (Fases 0–3):** **20–27 h**.
- **Con Planificador/Jefe acotado (Fases 0–4):** **26–35 h**.
- **Suite completa con worktrees y vistas de memoria:** **38–52 h**.
*(Nota: frente a las ~12–16 h estimadas en [52_analisis_crewai.md](52_analisis_crewai.md) solo para 3 prototipos base, estas cifras reflejan el costo real incluyendo los prerequisitos de seguridad, los 6 esquemas verificados, tests herméticos y el planificador).*

---

## 5. Qué falta en la propuesta

1. **Cruce con `BACKLOG.md` y prerequisitos reales del código:** la propuesta no mapea los ítems bloqueantes ya abiertos (`B6`, `B8`, `B9`, `F2-H1`, `F2-H5`, `IDEMPOTENCIA-CORTE`, `SALUD-TEST-CONCURRENCIA`, `EVALS-CIERRE-CLON`, `ESTADO-RUNTIME`, `DESPACHADOR-REVISION`) ni el hueco recién detectado en [bolsas_motores.py](../../src/core/bolsas_motores.py#L946) (`ECOSISTEMA_ROL_ACTUAL` no propagado).
2. **Presupuesto de cuota (llamadas/reintentos), no solo de USD:** como `agy` cuesta ≈ US$0 en dinero pero tiene cuotas `5h`/`weekly` con piso del 10 %, reintentos + planificador + paralelismo pueden agotar la suscripción y forzar el fallback pago a OpenRouter. Falta un tope duro de **`max_despachos_por_flujo`** (p. ej. 8–10 incluidos reintentos).
3. **Política de aprobación humana (Nivel 2) dentro de flujos compuestos:** falta definir que si un plan multi-paso toca archivos Nivel 2 (`config_roles_modelos.json`, `SKILL.md`, `decisiones.md`, `*.ged`), la aprobación se solicita **antes de iniciar** (o pausa el checkpoint en `esperando_aprobacion`), nunca se auto-aprueba por orden del Agente Jefe.
4. **Correlación transversal (`trace_id`):** al pasar de despachos sueltos a flujos de 3+ pasos con reintentos y contexto encadenado, hace falta un `trace_id` único (ya previsto en `ESTADO-RUNTIME`) que una `flujo` → `despachos` → `model_provenance` → `finops_log` → `archivo_despachos`.
5. **Banco de pruebas/evals de regresión antes de activar el Agente Jefe:** falta definir criterios cuantitativos de aceptación (tasa de falsa descomposición en pedidos simples = 0 %, rechazo 100 % de violaciones de frontera en planes generados, inyección `B6` bloqueada, `--resume` tras fallo en paso 2 sin duplicar paso 1).
6. **Impacto en `ENV-1` / limpieza de `requirements.txt`:** al confirmar `src/core/flujo.py` en Python puro, falta decidir el retiro de `langgraph` y sus 4 dependencias muertas (hallazgo de [52_analisis_crewai.md](52_analisis_crewai.md)).
7. **Incoherencia en `memoria_consolidador.py`:** falta alinear su rol ejecutor (`documentador` → `arquitecto-ecosistema`) con la matriz de fronteras de `ADR-009`.

---

## 6. Opiniones específicas

### 6.1 Sobre el Agente Jefe (5c)
- **El problema que identifica Jeremy es real:** un clasificador TF-IDF ([enrutador.py](../../src/core/enrutador.py)) es excelente para asignar 1 consulta a 1 rol a 0 tokens, pero es estructuralmente incapaz de descomponer un pedido compuesto de 3 tareas heterogéneas, ordenar dependencias o juzgar semánticamente si la entrega completa responde al objetivo.
- **El peligro está en copiar el `manager_agent` conversacional de CrewAI:** darle un bucle abierto con delegación libre reproduce todos los fallos conocidos de los gestores jerárquicos (costo impredecible, misrouting, bucles de "rehaz esto" y confusión con `despachador` y `arquitecto-ecosistema`).
- **Mi postura:** **sí al juicio, no al jefe autónomo.** Diseñarlo como un **planificador/revisor sin herramientas y de rondas acotadas (1 plan + máx. 1 recuperación + 1 síntesis)** ejecutado por `src/core/flujo.py` en profundidad 0, y validado determinísticamente por `fronteras_roles.py` y los esquemas del Punto 1.
- **Sobre crear un rol nuevo en el SSOT:** **no crear todavía un 10.º rol.** Arrancar como módulo/perfil interno `solo_lectura` (`src/core/planificador.py`) —o modo planificador de `arquitecto-ecosistema`— y solo promoverlo a rol formal del SSOT (Nivel 2 + candado + `SKILL.md` + evals) después de 2–3 semanas de uso real si demuestra requerir identidad y reglas diferenciadas de `arquitecto-ecosistema` y `despachador` (además de esperar el cierre de `DESPACHADOR-REVISION`).

### 6.2 Sobre cambiar `COR-005` y `ADR-002`
Es fundamental **no meter ambos en el mismo saco**, porque son de naturaleza completamente distinta:

- **Cambiar `COR-005` (limitación técnica) → SÍ vale la pena trabajarlo, pero con disciplina empírica y por fases.**
  - `COR-005` nació como medida defensiva ante una limitación real (dos `cline-cli` colisionando en un mismo workspace). Querer corregir la causa técnica en vez de esquivarla para siempre es buena ingeniería.
  - **Sin embargo, no se elimina por decreto:** primero hay que cerrar las causas reales de carrera en nuestro propio código (`B8` en ledgers JSONL, `F2-H5` en `cierre.py`, `cwd` fijo a `_ROOT` en `runner.py`/`roles_repo.py`), luego verificar con **sonda medida en este Windows** que `agy` (motor primario) y `cline-cli` soportan 2 procesos simultáneos en `git worktree` distintos sin muerte silenciosa del cliente/daemon. Mientras la sonda no pase en un motor, ese motor sigue en cola serializada FIFO (mejor que fallar con `RC_CONCURRENCIA=7`). Y el dominio de genealogía (`.ged`) debe quedar **permanentemente excluido** del paralelismo de escritores.
- **Cambiar `ADR-002` (`MAX_DEPTH=1`, regla de gobernanza) → NO cambiarlo ahora.**
  - `ADR-002` no es un bug técnico: es el **principal cortafuegos de previsibilidad, presupuesto y auditabilidad** del ecosistema.
  - En un ecosistema personal de un solo dueño, **profundidad 1 con orquestación determinista en profundidad 0** (`Planificador` → `flujo.py` → agentes hoja con contexto encadenado y worktrees opcionales) entrega prácticamente el 100 % del beneficio de un sistema multi-paso con una fracción mínima de la complejidad.
  - Levantar `MAX_DEPTH` antes de agotar lo que permite `flujo.py` + `Planificador` en profundidad 0 violaría el criterio de proporcionalidad (añadiría alto riesgo operativo para resolver un problema todavía no medido). Solo reabrir `ADR-002` si en producción aparece un patrón real que no quepa en profundidad 1.

---

## 7. Opinión general sobre la dirección

La dirección general es **sana, madura y muy bien orientada**: rechazar la adopción de CrewAI como dependencia ([52_analisis_crewai.md](52_analisis_crewai.md)) y portar sus mejores ideas deterministas a Python puro protege exactamente lo que hace valioso a este ecosistema (motores CLI de suscripción ≈ US$0, SSOT sellado, fronteras duras y memoria auditable en git).

El único riesgo estratégico en [53_propuesta_patrones_validacion.md](53_propuesta_patrones_validacion.md) es **intentar abrir los 7 frentes a la vez**, mezclando mejoras de altísimo retorno y baja fricción (**1, 2 y 3**) con frentes de alta complejidad operativa (**5a paralelo y 5b**) y optimizaciones prematuras (**4**).

**Ruta recomendada en una frase:** cerrar primero la **Fase 0** (propagación de `ECOSISTEMA_ROL_ACTUAL` + `B9` + `IDEMPOTENCIA-CORTE`/`F2-H1`), construir el triángulo de oro **(1) Guardrails de salida → (2) Contexto delimitado → (3) Micro-flujos con checkpoint**, montar encima **(5c) el Planificador acotado en profundidad 0** sin tocar `ADR-002`, y solo después abordar **(5a) cola FIFO + worktrees validados por sonda** y dejar **(4)** para cuando la memoria realmente pese.
