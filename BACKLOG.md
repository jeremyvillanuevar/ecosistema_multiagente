---
tipo: referencia
estado: vigente
fecha: 2026-12-16
tema: Backlog vivo del ecosistema (pendientes y bloques)
resumen: Backlog vivo unico: estado real de los bloques A-E de la auditoria, pendientes abiertos con su hallazgo y brechas conocidas del circuito.
---

# BACKLOG DEL ECOSISTEMA

## Cómo se usa

Este es el **único** sitio donde vive el estado de los pendientes. El roadmap ya cerrado está en
`shared/ESTADO_PROYECTO.md` y el detalle histórico (hallazgos, gravedad y contexto) en
`docs/auditorias/2026-12-14_auditoria_integral.md`. Cada fila se escribe `ID · qué · estado ·
evidencia`: si no hay archivo de bitácora en el repositorio, la fila no se marca como cerrada.

## Bloques A–E de la auditoría del 14-dic

| Bloque | Estado | Evidencia |
| :--- | :--- | :--- |
| A · perímetro de seguridad y calidad | **cerrado** | `docs/bitacora_cline/19_gates_seguridad.md` |
| B · rol correcto (H-3) | **cerrado** | `docs/bitacora_cline/23_bloque_b_ruteo.md` |
| C · costo con tope (H-5/H-6) | **cerrado** | `docs/bitacora_cline/24b_tope_costo_finops.md` |
| D · gobernanza y documentación | **cerrado** | `docs/bitacora_cline/21_documentacion_vigente.md` + `docs/bitacora_cline/28_bloque_d_gobernanza.md` |
| E · estructura | **cerrado**: E1, E2, E3 y E4 cerrados | `docs/bitacora_cline/30_bloque_e1_delegacion.md`, `docs/bitacora_cline/31_bloque_e2_registro_modelos.md`, `docs/bitacora_cline/25_retencion_logs.md`, `docs/bitacora_cline/26_costos_falsos_iteraciones.md` |

## Pendientes abiertos

| ID | Qué | Estado | Evidencia / hallazgo |
| :--- | :--- | :--- | :--- |
| E4 (resto) | Convención única de tests y `qa_verificador` sin rutas | **cerrado** | `docs/bitacora_cline/33_higiene_estructural.md` |
| H-14 | Código muerto: `ACCIONES_SISTEMA`, `config_app.AppSettings`, proxies vacíos (`broadcast_mensaje`, `enviar_mensaje_agente`, `delegar_tarea_run_task`), fixtures `dummy` | **cerrado** | `docs/bitacora_cline/33_higiene_estructural.md` |
| H-15 | Nombres que mienten: `llamar_bionic_seguro` invoca OpenRouter/DeepSeek; `src/systems/radar/SKILL.md` no es el skill del radar; `radar_pycache/` y el `.db` de prueba dentro del paquete | **cerrado** | `docs/bitacora_cline/33_higiene_estructural.md` |
| C3 (H-6) | El costo de los despachos no llegaba a `finops_log`: dos contabilidades que no se hablaban | **cerrado** | `src/core/finops_agentes.py` (tabla `finops_claves`, fail-soft, sin doble conteo en `presupuesto.reporte`) · `docs/bitacora_cline/34_c3_finops_y_purga.md` |
| H-12 (purga) | Purga segura de grupos `deleg_<tag>.*` sin `.cierre.json`: basura permanente en `logs/` | **cerrado** | `src/core/retencion_logs.py` (`--solo-sin-cierre`, antigüedad > 7 días **y** sin proceso vivo) · `docs/bitacora_cline/34_c3_finops_y_purga.md` |
| S2.29b | CI en verde (guardia de la base real determinista en CI) y archivo automático de despachos por versión con backfill único | **cerrado** | `src/core/archivo_despachos.py` · `docs/archivo_despachos.md` · `docs/bitacora_cline/35_ci_guardia_y_archivo_despachos.md` |
| S2.29c | Lecciones semánticas antes de la purga (un párrafo por versión, tope US$ 0,02, fail-closed, genealogía fuera) y backfill del 6-dic corregido a la etapa anterior (`MVP`) | **cerrado** | `src/core/lecciones_purga.py` · `src/core/retencion_logs.py` (`--solo-lecciones`) · `docs/archivo_despachos.md#mvp` · `docs/bitacora_cline/35c_lecciones_purga.md` |
| NAYF-20 | Buzón residente de órdenes (Telegram + CLI → despachador): long polling sin webhook, allowlist del chat, respuestas por el bot, autoarranque en el Programador de tareas y runbook | **hecho salvo la prueba de humo de Telegram** (la hace Nexo) | `src/core/buzon_ordenes.py` · `src/core/buzon_telegram.py` · `shared/RUNBOOK_BUZON_ORDENES.md` · `docs/bitacora_cline/36_buzon_ordenes.md` |
| NAYF-15 | Llaves de OpenRouter por propósito: el banco de evaluación, el juez y las pruebas de modelos en clones desechables no deben gastar la llave del trabajo diario | **cerrado** | `src/core/config_llaves.json` · `src/core/llaves_proposito.py` · `shared/RUNBOOK_LLAVES_POR_PROPOSITO.md` · `docs/bitacora_cline/36g_llaves_por_proposito.md` |
| NAYF-31 | Buzón: fallback al arquitecto en vez de bloquear, respuestas completas partidas por Telegram, exclusión de roles no despachables y ruteo de consultas abiertas | **cerrado** | `src/core/buzon_ordenes.py` · `src/core/buzon_telegram.py` · `src/core/enrutador.py` · `src/core/monitor.py` · `shared/RUNBOOK_BUZON_ORDENES.md` · `docs/bitacora_cline/36i_buzon_fallback_y_respuestas.md` |
| HEALTH-1 (heredado) | Health check manual: cinco comandos a mano y cuatro ledgers leídos a ojo para saber si el ecosistema está sano | **cerrado (FASE 0)** | `src/core/salud.py`: API `evaluar()` + CLI `python -m src.core.salud` con veredicto único `ok`/`degradado`/`critico`, tabla de chequeos con `rc`, hallazgos priorizados, `--json` y `--check`; solo lectura, sin red y sin software residente · `docs/bitacora_cline/39_salud_autodiagnostico.md` |
| F1-US0 (procedencia) | Un `MATCH` forzado parecía prueba: `logs/model_provenance.jsonl` mezclaba evidencia declarativa (`origen=forzado`, tautológica: 4253 `MATCH`) con verificada (`run_result`/`agent_event`: 133 `MATCH`) y el rol `despachador` tenía 315 `MATCH` y **0** verificados | **hecho** (19-dic-2026; quedan 6 roles sin evidencia verificada: `rol-genealogia`, `despachador`, `rol-aula`, `rol-admin`, `rol-arquitecto`, `rol-investigador`) | `src/core/procedencia_reporte.py` (CLI `python -m src.core.procedencia_reporte` con `--json`/`--check`, por rol, solo lectura, con redacción) · `src/core/test_procedencia_reporte.py` · `Procedencia.evidencia` + `gate_modelos.clasificar_evidencia` · `salud.leer_procedencia` separa las tres clases · `docs/bitacora_cline/40_f1_us0_procedencia_declarativa_vs_verificada.md` |


### Prioridad aprobada por Jeremy (auditoría de perfiles del 16-dic)

Orden aprobado y **actualizado por pedido de Jeremy del 15-dic 23:11** (SkillOpt como primera prioridad con
el registro de lecciones revisadas como su entrada, y el backlog autocorregible al final de los
prioritarios); la fuente de cada fila es `docs/auditorias/2026-12-16_auditoria_perfiles_cline.md`.

| ID | Qué | Estado | Evidencia / hallazgo |
| :--- | :--- | :--- | :--- |
| SKILLOPT (b) | SkillOpt, con el registro de lecciones revisadas como entrada: las lecciones de `lecciones_purga` y los puntajes del banco/juez alimentan propuestas de cambio a los `SKILL.md`; los cambios a skills los aprueban solo Jeremy o Nexo; evals y juez con la llave `pruebas-juez` | **en curso (implementado; propuesta 20261216_0034_programador descartada por empeorar 9.0→8.5, Jeremy 16-dic-2026; esperando una propuesta que mejore)** | `src/systems/skillopt/`, `src/systems/evals/`, `shared/lecciones_revisadas.jsonl`, `shared/RUNBOOK_SKILLOPT.md`, `docs/bitacora_cline/36l_skillopt.md`, `docs/bitacora_cline/36w_s240_retiro_asistente_skillopt_heredados.md` |
| SEC-HOOKS | Revisión de secretos en `~/.cline/data/logs/hooks.jsonl`: el log guarda en claro entradas y salidas completas de cada herramienta (17 856 líneas medidas) | **cerrado** (limpieza aplicada y verificada el 16-dic-2026, PR #23) | F2 de la auditoría del 16-dic: cualquier secreto que pase por un comando queda escrito en el perfil del usuario |
| F1 | Verificabilidad del modelo cobrado: un MISMATCH (el rol declaró `@preset/ejecutor-cohere-fp8` y Cline cobró `anthropic/claude-haiku-5.5`, US$ 0.02) debe **cortar y alertar**, no solo registrarse | **hecho** (corte ya existente + aviso por Telegram; los bloqueos de genealogía eran de pruebas) | `src/core/cierre.py` · `src/core/ledger.py` · `src/core/monitor.py` · `src/core/runner.py` · `docs/bitacora_cline/36p_f1_mismatch_aviso.md`; en `logs/model_provenance.jsonl` `consulta-genealogia` tiene 1120 MATCH y 0 MISMATCH reales |
| ITER-RAIZ | El arquitecto raíz llega a 100 iteraciones: revisar el tope y el patrón de trabajo que las consume | **hecho** (PR #25; propuesta de skill 36q no aplicada por redundante con el bloque de la tarea) | F7/P7 de la auditoría: monitor desacoplado (`--desacoplado`/`--estado`), cierre parcial útil (`detenido_por_iteraciones`/`detenido_por_tope`) y propuesta `docs/propuestas_skills/36q_arquitecto_esperas.md` (`docs/bitacora_cline/36q_iter_raiz.md`) |
| F5-F6 | Presupuesto `por_rol` para los 8 roles (hoy 2 de 8; el resto hereda `_otros` 0.05/60) y precios por modelo en el SSOT (el `_comentario` los promete y no existen) | **hecho** (por_rol 8/8 con prueba de paridad; precios de los 3 modelos en el SSOT, añadidos y sellados por arquitecto-ecosistema despachado, encargo 36s) | F5, F6, P4 y P6 de la auditoría; `src/core/config_presupuesto.json`, `src/core/precios_ssot.py`, `docs/bitacora_cline/36r_f5_f6_por_rol_precios.md`; exige edición y sello del SSOT (`arquitecto-ecosistema` despachado) |
| F2-BARRERA | Barrera **previa** a la ejecución de comandos: la CLI no tiene allowlist, `--auto-approve` es `true` por defecto y no hay hook `PreToolUse` (verificar primero los hooks oficiales de Cline) | **hecho** (hook oficial PreToolUse de Cline en .cline/hooks/PreToolUse.py, fail-closed; probado en clon sin remoto con 2 corridas reales, US$0.00088; nuevo cierre detenido_por_barrera) | F2 y P5 de la auditoría: `.cline/hooks/PreToolUse.py`, `src/core/barrera_comandos.py`, `src/core/test_barrera_comandos.py`, `docs/bitacora_cline/36t_f2_barrera_hook.md` |
| F3 | Diferenciación real de modelo por rol basada en evals (con la llave `pruebas-juez`) en vez de la escalera nominal de `prioridad` | **propuesta lista, pendiente de decisión de Jeremy** (comparación 9 casos x 3 modelos: se recomienda mantener el preset; SSOT sin cambios; docs/propuesta_f3_modelos_por_rol.md) | F3 y P2 de la auditoría: 6 de 8 roles comparten modelo y el 99.99% del gasto va a uno solo; `src/systems/evals/ejecutar_evals.py`, `src/systems/evals/comparar_modelos.py`, `docs/bitacora_cline/36u_f3_evals_modelo_rol.md` |
| MENORES | Retiro de `asistente-escritorio`; configuración muerta (`_tiers` con los tres niveles al mismo modelo, perfil `cline-free/nemotron-3.5-super-vl` huérfano); menores del radar | **abierto** (`asistente-escritorio` retirado en S2.40 y `_tiers` retirado en S2.41 con aprobación de Jeremy 16-dic-2026 y SSOT sellado por `arquitecto-ecosistema` despachado; sigue abierta solo por el perfil `cline-free/nemotron-3.5-super-vl` huérfano, pendiente de decisión) | F4 y F7 de la auditoría, P3 y P5; `docs/propuesta_menores.md`, `docs/bitacora_cline/36w_s240_retiro_asistente_skillopt_heredados.md`, `docs/bitacora_cline/36x_s241_retiro_tiers.md` |
| HEREDADOS | Proponer cerrar «GitHub Secrets» y «pydantic-settings» como **«no aplica por ahora»**; dejar los health checks previos al final; el evento `NUEVA_GENEALOGIA_DETECTADA` depende de Admin | **hecho** (GitHub Secrets y pydantic-settings cerrados como «no aplica por ahora», aprobado por Jeremy 16-dic-2026; health checks al final; evento de genealogía depende de Admin) | Filas de «Heredado de las fases 1–3» de este mismo archivo |
| BACKLOG-AUTOCORREGIBLE | Backlog autocorregible: un rol (arquitecto) revisa periódicamente `BACKLOG.md` contra el ledger, evals y bitácoras y **propone** reordenar, cerrar o agregar ítems; Jeremy o Nexo aprueban. Depende de SkillOpt | **implementado (solo propuestas; revisión manual, sin agenda automática)** | `src/core/backlog_revision.py` · `src/core/test_backlog_revision.py` · `docs/bitacora_cline/36v_backlog_autocorregible_menores_heredados.md` |
| EVALS-CIERRE-CLON | Cierre de despachos de clones de evals desde el proceso principal: cuando un despacho de un clone de evals (`C:\Proyectos\evals_clones`) dura más que la espera `--detach` de 20 s, `ejecutar_evals` lo cierra desde el proceso principal con `monitorizar_salida` y `cerrar_despacho`, cargados del repo principal. Efectos: (a) escribe en el repo principal (`finops_log`, `docs/archivo_despachos.md` y `shared/ESTADO_PROYECTO.md`), lo que hizo fallar la línea base de F3 `f3_actual` con exit 2, «el repo principal cambio durante la corrida»; (b) compara el modelo real contra el SSOT principal y no contra el del clone, por lo que las corridas con modelo alternativo quedan como `procedencia_rechazada`/MISMATCH falsos; (c) envió 11 avisos falsos de Telegram el 16-dic-2026 entre las 10:35 y las 10:57 (hora de Lima), registrados en `logs/alertas_despachos.jsonl`; Jeremy confirmó que le llegaron. Corrección esperada: el cierre debe ejecutarse en el contexto del clone, con su SSOT y sus logs, sin escrituras en el repo principal ni avisos de Telegram durante las evals. No es para implementar ahora: solo queda registrado | **abierto** (pendiente; no implementar ahora) | Origen: S2.38 F3 (PR #28 y #29). Lo pidió Jeremy el 16-dic-2026 · `src/systems/evals/ejecutar_evals.py` · `logs/alertas_despachos.jsonl` · `docs/propuesta_f3_modelos_por_rol.md` |

### Modo Nexo: arquitecto de Cline como asistente senior consistente (pedido de Jeremy, 17-dic-2026)

Plan por fases para que el arquitecto de Cline siga las reglas permanentes, recuerde decisiones entre sesiones y verifique antes de cada push; registrado solo como backlog, nada implementado.

| ID | Qué | Estado | Evidencia / hallazgo |
| :--- | :--- | :--- | :--- |
| MODO-NEXO-F1a | Contrato de conducta "modo Nexo" en la skill del arquitecto y en `.clinerules`: reglas permanentes (push solo a `semana2`, merge solo con CI en verde, nunca editar código a mano, no tocar `shared/db/` ni FamilySearch, no preguntar "¿sigo?" dentro del alcance acordado, preguntar solo por costos o riesgos nuevos, responder en español con el veredicto primero) | **hecho** (17-dic-2026) | `src/skills/arquitecto-ecosistema/SKILL.md` (`## Contrato de conducta (Modo Nexo)`), `.clinerules`, `docs/bitacora_cline/38a_s244_modo_nexo_fase1.md` |
| MODO-NEXO-F1b | Memoria persistente en archivos versionados: `AGENTS.md` en la raíz (índice corto; lo leen Cline y agy), `.cline/rules/00-memoria.md` (leer la memoria al empezar y actualizarla al cerrar cada entrega), `docs/memoria/INDICE.md` (≤ 150 líneas), `docs/memoria/preferencias_globales.md`, `docs/memoria/decisiones.md` (estilo ADR con `[ADR]`, `[RECHAZADA]`, `[CORRECCION]`) y `docs/memoria/archivo/`. Nota: reevaluación hecha; no se adoptan servicios cloud (Mem0, Zep, Letta, supermemory, Basic Memory Cloud) por costo, auditabilidad y lock-in | **hecho** (17-dic-2026) | `AGENTS.md`, `.cline/rules/00-memoria.md`, `docs/memoria/INDICE.md`, `docs/memoria/preferencias_globales.md`, `docs/memoria/decisiones.md`, `docs/memoria/archivo/README.md`, `docs/bitacora_cline/38a_s244_modo_nexo_fase1.md` |
| MODO-NEXO-F1c | Consolidación de la memoria al cerrar cada entrega, con un agente disparado en ese momento (no un proceso residente) | **hecho** (17-dic-2026) | `src/core/memoria_consolidador.py`, `src/core/test_memoria_consolidador.py`, `.cline/rules/00-memoria.md`, `src/skills/arquitecto-ecosistema/SKILL.md`, `docs/bitacora_cline/38a_s244_modo_nexo_fase1.md` |
| MODO-NEXO-F1d | Compuerta de verificación obligatoria antes de cada push dentro del contrato, y nuevo `--check` de memoria en CI (tope de tamaño del índice; sin referencias a `shared/db/` ni a `.env`) | **hecho** (17-dic-2026) | `src/core/memoria_check.py`, `src/core/test_memoria_check.py`, `.github/workflows/ci.yml`, `scripts/push_semana2.ps1`, `src/core/test_ci_config.py`, `src/core/test_push_semana2.py`, `.cline/rules/flujo_autonomo.md`, `docs/bitacora_cline/38a_s244_modo_nexo_fase1.md` |
| MODO-NEXO-F1e | Evals de conducta del arquitecto: no repregunta lo ya decidido, respeta lo rechazado, no pide `.env` sin necesidad y no pregunta "¿sigo?" | **hecho** (17-dic-2026) | `src/systems/evals/casos_conducta.json`, `src/systems/evals/conducta.py`, `src/systems/evals/test_conducta.py`, `docs/bitacora_cline/38a_s244_modo_nexo_fase1.md` |
| MODO-NEXO-F2 | Probar un modelo más fuerte solo para el rol arquitecto, comparado con los evals de conducta. Requiere aprobación de costo de Jeremy; afecta la decisión F3 | **pendiente** | Pedido de Jeremy 17-dic-2026 · análisis de Nexo · depende de MODO-NEXO-F1e |
| MODO-NEXO-F3 | Disparadores con n8n o el hub de Telegram para despertar al arquitecto. Es software residente: requiere aprobación de Jeremy | **pendiente** | Pedido de Jeremy 17-dic-2026 · análisis de Nexo · depende de las fases 1 y 2 |
| MODO-NEXO-MCP | Más adelante (diferido; ya existe el servidor MCP operativo `MCP-DESPACHO-ASYNC` en `src/core/mcp_despacho.py`): evaluar sumar herramientas de búsqueda de memoria si los archivos crecen demasiado (alternativas de motor detrás de MCP: **BD vectorial**, **BD de grafos**, **SQLite FTS5** o **Markdown indexado**) | **pendiente (en backlog)** | Pedido de Jeremy 17-dic-2026 · ratificado 23-dic-2026 («ponlo en backlog por que ya tenemos mcp») · reutilizar `src/core/mcp_despacho.py` si se activa |
| MCP-DESPACHO-ASYNC | Servidor MCP local liviano en Python puro (JSON-RPC sobre stdio, ~100 líneas, sin dependencias nuevas) con la herramienta `despachar_y_esperar`, que envuelve `src/core/delegacion.py` conservando SSOT, locks, idempotencia y topes FinOps, registrado en `~/.cline/data/settings/cline_mcp_settings.json` con `"timeout": 1800`–`3600` s (soportado por Cline Desktop 0.0.52; cubre el 100 % de los 47 despachos reales, cuyo máximo es 23 min), para que la sesión raíz espere el resultado del hijo en una sola llamada MCP con la espera en Python a 0 tokens en vez de sondear `--monitor --estado` cada ~6 s. Prioridad: **alta**. Impacto FinOps: elimina los sondeos del LLM durante la espera; en la sesión del 20-dic-2026 habría ahorrado ~US$0.098 (37 % del costo de la sesión) | **hecho** (20-dic-2026) | Pedido de Jeremy 20-dic-2026 («ok pon en backlog lo del mcp») · diagnóstico de Nexo sobre el costo de los sondeos del monitor · relacionado con `MODO-NEXO-MCP` · implementado 20-dic-2026 en `src/core/mcp_despacho.py` (tools `despachar_y_esperar` y `estado_bolsas`, `--imprimir-config-cline` / `--instalar-cline`) |
| ESTADO-RUNTIME | Fachada determinista de observabilidad `src/core/estado_runtime.py` que separa `deseado` (SSOT y configuración: `config_roles_modelos.json`, topes, docs) vs. `observado` (modelo real de la sesión raíz según `metadata.model`/`modelInfo`, gasto real del día y del mes, PIDs y locks activos, rama y working tree), expuesta como CLI hoy y como recurso/tool MCP más adelante, combinada con inyección y validación determinista mediante hooks nativos de Cline Desktop (`UserPromptSubmit`/`TaskStart`/`PreToolUse`) y una sola invariante epistémica universal: nunca reportar estado deseado como observado; todo dato vivo sale de `estado_runtime` o se declara no verificado, eliminando los parches ad-hoc en `.clinerules`. Requiere verificar primero qué hooks soporta Cline Desktop 0.0.52. Prioridad: **alta** | **pendiente** | Pedido de Jeremy 20-dic-2026 («oks me parece bien lo del estado runtime guardalo en backlog») · diagnóstico de Nexo del 20-dic-2026: la sesión `uwr5u` no recibía el nombre de su modelo en el prompt de sistema y los campos `model` vs. `metadata.model` se contradecían tras cambiar de modelo en caliente; Cline a veces verificaba y a veces no (cumplimiento probabilístico por reglas en prosa). Misma raíz en otras decisiones operativas (cierre de memoria, rutas de ledgers, resultados asumidos sin verificar) · relacionado con `MCP-DESPACHO-ASYNC` y `MODO-NEXO-MCP` |

### Robustez para autonomía tipo xQc (evaluación del 17-dic-2026)

| ID | Qué | Estado | Evidencia / hallazgo |
| :--- | :--- | :--- | :--- |
| ROBUSTEZ-XQC-1 | Compuerta por acción: aprobación por acción antes de efectos externos irreversibles. Hoy la autonomía es total dentro del rol y la única barrera es la lista de comandos prohibidos | **abierto** | `src/core/roles_repo.py:207-210`, `src/core/delegacion.py:426`, `src/core/barrera_comandos.py:24-27` |
| ROBUSTEZ-XQC-2 | Sandbox y política de egreso: aislar el hijo y decidir red y destinos permitidos. Hoy `barrera_comandos.evaluar` permite POST a api.x.com, `browser_action`, checkout de compra y DM de Telegram, y bloquea `.env` y `rm -rf` | **abierto** | `src/core/barrera_comandos.py` (`evaluar`) |
| ROBUSTEZ-XQC-3 | Idempotencia de efectos externos: no repetir acciones ya aplicadas fuera del repo. La idempotencia actual es del despacho, no del efecto | **abierto** | `src/core/delegacion.py` (idempotencia del despacho, no del efecto) |
| ROBUSTEZ-XQC-4 | Supervisor con resume: detectar hijo muerto sin evento `done` y reanudar desde el último punto con aviso | **parcial (FASE 0: detección)** — falta reanudar | **FASE 0:** `src/core/salud.py` detecta la muerte silenciosa en el veredicto único (hallazgo `DELEG-MUERTE-SILENCIOSA`: grupos `deleg_*` sin `.cierre.json` cuyo `pid` del `.meta.json` ya no está vivo; `python -m src.core.salud --check`) — `docs/bitacora_cline/39_salud_autodiagnostico.md` · Caso real del 17-dic-2026 22:00: el hijo del arquitecto murió en silencio, sin `done` y sin `stderr`, y solo se recuperó reintentando tras la ventana de 90 s · **Caso medido en F2 (19-dic-2026):** `deleg_4b577a676e4a` cerró `fallido`/`muerte_silenciosa_sin_done` con **US$0.05642** y 110 iteraciones, y **no dejó línea** en `docs/archivo_despachos.md` ni asiento de costo (ver `F2-H1`) |
| ROBUSTEZ-XQC-5 | Verificación de modelo PREVIA y no post-hoc | **parcial (FASE 0: medición agregada)** — falta la verificación previa | **FASE 0:** `src/core/salud.py` agrega el desvío histórico (`PROV-MISMATCH`, `PROV-UNKNOWN`, `PROV-SIN-VERIFICAR`, `PROV-OTROS`) en el mismo veredicto único — `docs/bitacora_cline/39_salud_autodiagnostico.md` · `logs/model_provenance.jsonl`: 4373 MATCH, 14 MISMATCH, 37 UNKNOWN y 160 `no_verificado_por_corte`, y 12 alertas con el costo ya gastado; B2 en `src/core/runner.py:344-346`, `src/core/cierre.py:360-396` y `src/core/gate_modelos.py:127-129` |

Veredicto de la evaluación: **NO ROBUSTO** para la clase de tarea xQc y **robusto en su perímetro real** (tareas de repositorio, un solo salto y presupuesto de centavos). Otras brechas documentadas y no priorizadas: **B3** misroute silencioso (`src/core/enrutador.py:44-47` y `202-240`; 3 consultas tipo xQc dieron `arquitecto-ecosistema` 0.3384 frente a `control-costos` 0.3158 sin `aviso_fallback`), **B6** inyección de prompts sin separar dato de instrucción, **B8** sin lock en el ledger ni backoff ante 402/429/502/503, **B9** redacción débil en el canal de respuesta (`src/core/monitor.py:169-189`; `qa_verificador.redactar_linea` deja pasar una clave `sk-or-v1`). Fuente: evaluación de robustez del 17-dic-2026 por los roles `investigador-ia` y `arquitecto-ecosistema` (claves `08a6c8e9710d` y `68033b188d42`) y `docs/auditorias/2026-12-14_auditoria_integral.md`.

### Hallazgos de F2 · compuerta de procedencia de la sesión (19-dic-2026)

Jeremy mandó estos cuatro al backlog al cerrar F2. El primero **amplía `ROBUSTEZ-XQC-4`**; los
otros tres son hallazgos del mismo cierre, no del encargo.

| ID | Qué | Estado | Evidencia / hallazgo |
| :--- | :--- | :--- | :--- |
| F2-H1 | Contabilidad del despacho muerto: un hijo que muere sin evento `done` (p. ej. `4b577a676e4a`, US$0.0564) no deja línea en `docs/archivo_despachos.md` ni coste en el ledger → **ampliar `ROBUSTEZ-XQC-4`** | **abierto** | `logs/deleg_4b577a676e4a.cierre.json` (`estado: fallido`, `motivo: muerte_silenciosa_sin_done`, rol `programador`) y `logs/deleg_4b577a676e4a.monitor.json` (`costo_usd: 0.05642`, 110 iteraciones, `estado: en_curso` obsoleto); `4b577a676e4a` en `docs/archivo_despachos.md` → **0** coincidencias. Medido el 19-dic-2026 en F2 |
| F2-H2 | `src/core/config_archivo_despachos.json` sigue con `version_vigente = "S2.42"` aunque `docs/archivo_despachos.md` ya tiene S2.43–S2.45: el cierre de cada despacho apunta a una sección anterior a la vigente | **cerrado** (23-dic-2026) | Actualizado `version_vigente` de `"S2.42"` a `"S2.45"` en `src/core/config_archivo_despachos.json` (coincide con la última entrada `S2.45` en `shared/ESTADO_PROYECTO.md` y `docs/archivo_despachos.md`) |
| F2-H3 | `shared/db/` aparece sin rastrear por los sidecar de SQLite (`-shm`/`-wal`): `.gitignore` cubre `*.db` y `shared/db/*.db`, pero no `*.db-shm`/`*.db-wal` | **cerrado** (23-dic-2026) | Añadidos `*.db-shm` y `*.db-wal` en `.gitignore`; `git status` ya no lista `shared/db/` |
| F2-H4 | El cierre de memoria con `--ejecutor agy` caducó a los 300 s: repetirlo cuando agy esté disponible para sincronizar `shared/lecciones_revisadas.jsonl` | **abierto** | `python -m src.core.memoria_consolidador --ejecutor agy` agotó los 300 s en el cierre de S2.43; las lecciones quedaron sin sincronizar |
| F2-H5 | El **cierre automático de cada despacho** toca `docs/archivo_despachos.md` y `shared/ESTADO_PROYECTO.md` **después** del commit del hijo, así que la compuerta `scripts/push_semana2.ps1` aborta con «hay cambios rastreados sin commit» y la sesión raíz necesita un commit extra de contabilidad para poder subir. Evaluar que ese cierre entre en el commit de la entrega o que la compuerta lo tolere explícitamente | **abierto** | Medido en F2 (19-dic-2026): `deleg_9a3df10abbe9`, US$0.024896, S2.42 `Corridas 11 → 12`; reconfirmado en F3 (20-dic-2026) |

### F3 · procedencia del lado de OpenRouter (20-dic-2026)

El alias `@preset/<slug>` deja de ser opaco: la API de OpenRouter dice qué modelo hay detrás.
Detalle y evidencia en `docs/bitacora_cline/42_f3_procedencia_openrouter.md`.

| ID | Qué | Estado | Evidencia / hallazgo |
| :--- | :--- | :--- | :--- |
| F3-US0 | ¿Qué modelo se cobra detrás de `@preset/ejecutor-cohere-fp8`? Ninguna fuente del repo lo podía decir (F2 demostró que el hook no trae el modelo) | **hecho** (20-dic-2026) | `src/core/procedencia_openrouter.py` (cliente inyectable, fail-closed, `--modelo`/`--generacion`/`--json`/`--check`) · `src/core/test_procedencia_openrouter.py` (56 pruebas sin red) · `procedencia_reporte --modelo-real` · medido en vivo: el alias apunta a `deepseek/deepseek-v4.1-flash-1017`, proveedor solo `Cohere`, `fp8`, `allow_fallbacks: false`; costo de la compuerta US$0.00000171 |
| F3-H1 | El sufijo de fecha del modelo difiere entre fuentes: el preset dice `deepseek/deepseek-v4.1-flash-1017` y el registro de la generación `deepseek/deepseek-v4.1-flash-20261017`. Comparar por igualdad exacta dará MISMATCH falsos | **abierto** | Medido el 20-dic-2026 (`GET /api/v1/presets/ejecutor-cohere-fp8` frente a `GET /api/v1/generation?id=gen-1797729777-lDewyVfaOjQc9UTPO30z`) |
| F3-H2 | `GET /api/v1/generation?id=` no es consistente al instante: 404 en la consulta inmediata y 200 unos 12 s después. Quien use esa vía debe reintentar o aceptar `sin_evidencia` | **abierto** | Medido el 20-dic-2026 con el mismo id (404 → 200) |
| F3-H3 | `guardrails_llm._resultado` descarta `data["id"]` (el id de generación): la vía «generación → modelo servido» no se puede usar desde `llamar_llm_seguro` sin tocar ese módulo | **abierto** | `src/core/guardrails_llm.py` (`_resultado`) frente al contrato medido de `/api/v1/generation` |
| F3-H4 | La resolución por OpenRouter **no se registra** en `logs/model_provenance.jsonl` porque `gate_modelos.clasificar_evidencia` no conoce un `origen` nuevo (`openrouter`) y lo contaría como `sin_evidencia`. Falta añadir ese origen para que el ledger acepte la fuente | **abierto** | `src/core/gate_modelos.py` (`clasificar_evidencia`); decisión y motivo en `docs/bitacora_cline/42_f3_procedencia_openrouter.md` §6 |

### Optimizaciones con estándares de la industria (revisión del 23-dic-2026)

Tres patrones estándar relacionados **ya están registrados** en filas existentes, así que no se duplican aquí: `F2-H5` (12-Factor: separar el estado de runtime del árbol git mediante ledger append-only + proyección bajo demanda de `archivo_despachos.md` y `ESTADO_PROYECTO.md`), `ESTADO-RUNTIME` (Desired vs. Observed State, ampliable con un `trace_id` de correlación transversal `buzon_ordenes` → `delegacion` → `model_provenance` → `finops_log`) y `EVALS-CIERRE-CLON` (Hermetic Test Sandbox con inyección nula de Telegram).

| ID | Qué | Estado | Evidencia / hallazgo |
| :--- | :--- | :--- | :--- |
| LECCIONES-WRITE-TIME | Resumen en escritura (*write-time summarization*) para el puente memoria → `SkillOpt`: que `memoria_consolidador.py` escriba un campo corto `Regla:` con **tope máximo de 600 caracteres** (lo más concisa posible, sin obligar a rellenar hasta 600) separado del contexto histórico en `docs/memoria/decisiones.md`; que `src/systems/skillopt/lecciones.py` extraiga preferentemente `Regla:` y use corte limpio por fin de oración/palabra como respaldo (nunca a mitad de un comando como `--cac…`); y completar `L011` (`COR-010`) y `L012` (`COR-011`) | **hecho** (23-dic-2026) | Pedido de Jeremy 23-dic-2026 (tope máximo 600 caracteres, no objetivo obligatorio) · `src/systems/skillopt/lecciones.py` (`MAX_TEXTO_LECCION = 600`), `src/core/memoria_consolidador.py`, `src/core/memoria_check.py`, `docs/memoria/decisiones.md`, `shared/lecciones_revisadas.jsonl` (`L011`/`L012` completas sin truncar), `src/systems/skillopt/test_lecciones.py` |
| RADAR-ROUTER-BOLSAS | Conectar el Radar (`src/systems/radar/etapa2_analista_openrouter.py` / `cliente_openrouter.py`) al router compartido `src/core/bolsas_motores.py` (`agy-gemini` → `agy-claude` → `openrouter`) para aprovechar cuota gratuita de `agy` antes de gastar OpenRouter, y aplicar esquema/extensión `.md` uniforme a los reportes en `src/systems/radar/reportes/` | **pendiente** | Pedido de Jeremy 23-dic-2026 · `src/systems/radar/etapa2_analista_openrouter.py`, `src/core/bolsas_motores.py`, `src/systems/radar/reportes/` (archivos sin `.md`) |
| CONFIG-SCHEMA-CI | Validación estructural *fail-fast* para los 10 `src/core/config_*.json` en una sola suite en CI (esquema único de tipos, claves requeridas y detección de entradas huérfanas antes de runtime) | **pendiente** | Pedido de Jeremy 23-dic-2026 · 10 JSON en `src/core/config_*.json` y `src/core/roles_operativos.json` con validaciones dispersas |
| MODULARIDAD-ARCHIVOS-1000 | Partir progresivamente en submódulos los archivos > 1000 líneas (`bolsas_motores.py` 1560, `barrera_comandos.py` 1215, `buzon_ordenes.py` 1204, `archivo_despachos.py` 1119, `ejecutar_evals.py` 1082) siguiendo el patrón del Bloque E1, para reducir consumo de tokens y riesgo al editar. Prioridad: **baja (higiene)** | **pendiente** | Pedido de Jeremy 23-dic-2026 · conteo medido el 23-dic-2026 en `src/core/` y `src/systems/evals/` |

## Brechas conocidas del circuito


| Brecha | Dato medido |
| :--- | :--- |
| Corte de ~30 s del shell de Cline | **Sin ajuste oficial** (issue abierto github.com/cline/cline#13246 y #10549: `createShellTool`/`createShellExecutor` usan 30 000 ms y parchear el bundle NO se hace). El corte es **por llamada**, no por comando (encargo 29: dos comandos de 18 s en una misma llamada se cortaron a los 30 s). Mitigado por el monitor compacto (`--monitor --compacto --max-espera 25`, una línea JSON) y el push desacoplado (`scripts\push_semana2.ps1 -Desacoplado` + `-Estado`); pytest se lanza con `Start-Process` y se lee solo el resumen final (`docs/bitacora_cline/29_esperas_baratas_y_push_desacoplado.md`) |
| Topes de iteración escritos en el prompt no obedecidos | El modelo no respeta frases del tipo «~25 iteraciones»; el freno real es `max_iteraciones_por_despacho` (encargo 26) |
| Retención sin purga de grupos sin cierre | **Resuelto en S2.29**: los grupos `deleg_*` sin `.cierre.json` se purgan si superan `dias_retencion_sin_cierre` (7) **y** su `pid` del `.meta.json` ya no está vivo (`python -m src.core.retencion_logs --solo-sin-cierre`, seco por defecto) — `docs/bitacora_cline/34_c3_finops_y_purga.md` |

## Cerrado en S2.24 (encargo 29)

| Ítem | Evidencia |
| :--- | :--- |
| Esperas baratas: `--monitor --compacto` (una línea JSON con estado, completado, iteraciones, costo, segundos, cierre y procedencia) | `src/core/delegacion.py`, `src/core/test_delegacion.py`, `docs/bitacora_cline/29_esperas_baratas_y_push_desacoplado.md` |
| Push usable desde Cline: `-Desacoplado` relanza el mismo script y devuelve `logs/push_semana2.estado.json`; `-Estado` lo imprime | `scripts/push_semana2.ps1`, `src/core/test_push_semana2.py` |
| Ruido del log de rotación (dos AVISOS por lanzamiento con `WinError 32`) | `src/core/logging_config.py`, `src/core/test_logging.py` |
| FinOps por sesión: bloque «Por sesión» (`raiz` / `despacho` / `finops_log`) en tabla y `--json` | `src/core/presupuesto.py`, `src/core/test_presupuesto.py` |
| Banco de evaluación: R21-R23 de ruteo y T06-T08 de tarea (23/23) | `src/systems/evals/casos.json`, `src/systems/evals/test_ruteo.py`, `src/core/test_enrutamiento_real.py` |

## Heredado de las fases 1–3 (antes de la auditoría)

Estas filas venían de la versión anterior de este archivo. Se conservan aquí, con su estado real
comprobado en el repositorio (no se borran: un backlog vivo que pierde pendientes miente igual).

| Ítem | Estado | Evidencia |
| :--- | :--- | :--- |
| Migración a GitHub | hecho | rama `semana2` y `main` con PR #1 y #2 (`shared/ESTADO_PROYECTO.md`, Hitos) |
| CI/CD con GitHub Actions (ruff y pytest) | hecho | `.github/workflows/ci.yml`, corre en `main` y `semana2` (S2.15) |
| Gestión de secretos con GitHub Secrets | no aplica por ahora (aprobado por Jeremy 16-dic-2026) | no hay workflow que consuma secretos; los valores viven en `.env`, que nunca se sube |
| Event Bus | hecho | `src/core/event_bus.py` |
| Evento `NUEVA_GENEALOGIA_DETECTADA` | **abierto** — depende de Admin | no aparece en `src/` (`git grep`) |
| Configuración dinámica con pydantic-settings | no aplica por ahora (aprobado por Jeremy 16-dic-2026) | `pydantic` está instalado; la migración de JSON a variables de entorno no se hizo |
| Logger centralizado | hecho | `src/core/logging_config.py` con rotación acotada (E3, encargo 25) |
| Health checks previos a la ejecución | parcial (al final, ver HEREDADOS) | `src/core/qa_verificador.py::bionic_health` existe, pero es manual: no hay autodiagnóstico previo automático |

## Cerrado recientemente

- S2.34 · F1 · aviso a Telegram cuando un despacho cierra en `procedencia_rechazada` (`MISMATCH` / `ROL_DESCONOCIDO`, fail-soft, idempotente, interruptor `ECOSISTEMA_AVISO_MISMATCH`, sin secretos ni genealogía), corte endurecido en vía síncrona y monitor compacto, aislamiento de `logs/ecosistema.log` en `pytest` y confirmación de que los bloqueos de `consulta-genealogia` venían de pruebas (1120 MATCH y 0 MISMATCH reales) → `docs/bitacora_cline/36p_f1_mismatch_aviso.md`
- S2.32 · NAYF-31 · buzón de órdenes: una consulta abierta ya no se queda sin atender (fallback al
  arquitecto, marcado en la respuesta), la respuesta enviada por Telegram es el texto **completo**
  del hijo partido en mensajes de ≤ 3900 caracteres, `asistente-escritorio` deja de despacharse
  mientras su autenticación falle y el ruteo ignora el ruido conversacional («disculpa», «consulta»,
  «puedes»), que era la causa del empate → `docs/bitacora_cline/36i_buzon_fallback_y_respuestas.md`
- S2.31 · NAYF-15 · llaves de OpenRouter por propósito: `diario` (perfil por defecto, sin cambios)
  y `pruebas-juez` (perfil por propósito con `--config` y llave solo en el entorno del hijo,
  fail-closed si falta); el juez y el banco usan la llave de pruebas y FinOps sigue sumando todas
  las llaves → `shared/RUNBOOK_LLAVES_POR_PROPOSITO.md`
- NAYF-20 · buzón residente de órdenes (Telegram + CLI → despachador): long polling sin puertos ni
  webhook, allowlist del chat, descarte del backlog, respuestas por el bot y autoarranque en el
  Programador de tareas sin privilegios (falta la prueba de humo de Telegram real, que hace Nexo) →
  `shared/RUNBOOK_BUZON_ORDENES.md`
- S2.29 · C3 (H-6) y purga de despachos sin cierre (H-12): el cierre espeja el costo real del despacho en `finops_log` (`sistema='agentes'`, candado `finops_claves`, fail-soft) sin doble conteo en `presupuesto.reporte`, y la retención purga grupos sin cierre antiguos y sin proceso vivo (`--solo-sin-cierre`, seco por defecto) → `docs/bitacora_cline/34_c3_finops_y_purga.md`

- S2.28 · higiene estructural: convención única de pruebas en `src/`, `qa_verificador` sin rutas fijas, `llamar_llm_seguro` con alias, skill de auditoría de secretos en `.cline/skills/` y código muerto fuera (E4/H-16, H-14, H-15) → `docs/bitacora_cline/33_higiene_estructural.md`
- S2.27 · texto final en el monitor compacto y 7 casos de banco aprobados (R24-R28, T09-T10) → `docs/bitacora_cline/32_compacto_respuesta_y_banco.md`
- S2.26 · Bloque E2 (H-13): un solo registro de modelos → `docs/bitacora_cline/31_bloque_e2_registro_modelos.md`
- S2.25 · Bloque E1: `delegacion.py` partido en módulos con fachada CLI (`roles_repo`, `ledger`, `eventos`, `cortacircuito`, `cierre`, `monitor`, `runner`) → `docs/bitacora_cline/30_bloque_e1_delegacion.md`
- S2.23 · Bloque D (gobernanza y documentación) → `docs/bitacora_cline/28_bloque_d_gobernanza.md`
- S2.22 · lanzador de sesión raíz, monitor de espera larga y topes por rol → `docs/bitacora_cline/27_sesion_raiz_y_topes_por_rol.md`
- E4 · costos falsos fuera de la base real, límite de iteraciones y tope de flujo por CLI → `docs/bitacora_cline/26_costos_falsos_iteraciones.md`
- E3 · retención de logs (H-12) → `docs/bitacora_cline/25_retencion_logs.md`
- S2.21 · tope de costo ejecutable y reporte FinOps unificado → `docs/bitacora_cline/24b_tope_costo_finops.md`
- S2.20 · procedencia real desde `run_result.model` → `docs/bitacora_cline/24_procedencia_run_result.md`

