# Indice de documentos del Ecosistema Multiagente

> ARCHIVO GENERADO — NO EDITAR A MANO.
> Generado por `python -m src.core.gen_indice_docs`; verificar con `--check`.
> Regenerar tras cualquier cambio de documentos: `python -m src.core.gen_indice_docs`.

Total: 140 documentos con ficha, 37 excluidos de la ficha.

## Vigente

### norma

| Documento | Tema | Resumen |
| :--- | :--- | :--- |
| [.cline/rules/00-memoria.md](.cline/rules/00-memoria.md) | Protocolo de memoria persistente (Modo Nexo) | Regla de carga al inicio, consolidacion bajo demanda al cierre con memoria_consolidador, tope de 150 lineas y enforcement en barrera y CI. |
| [.cline/rules/flujo_autonomo.md](.cline/rules/flujo_autonomo.md) | Bucle autonomo de Cline (encargo, pruebas, push) | Reglas del flujo autonomo: leer encargo, implementar, pytest/ruff, revision con agy, commit y push con guarda a la rama de la PC (YOSI/PER0; semana2, PER1 y version-unificada son historicas). |
| [docs/CONVENCION_DOCUMENTOS.md](docs/CONVENCION_DOCUMENTOS.md) | Convencion de fichas e indice de documentos | Todo .md rastreado lleva ficha YAML; INDICE.md se genera con gen_indice_docs; exclusiones con motivo. |
| [docs/GOBIERNO_SKILLS.md](docs/GOBIERNO_SKILLS.md) | Gobierno de SKILL.md via SkillOpt (flujo y compuerta) | Un SKILL.md solo cambia por propuesta evaluada y aprobada; el sello de procedencia y la compuerta de CI cierran la edicion manual. |
| [docs/POLITICA_RAMAS.md](docs/POLITICA_RAMAS.md) | Politica de ramas por PC y relevo entre PCs | main es la unica rama principal; cada PC trabaja en su rama corta en mayusculas (YOSI, PER0); semana2, PER1 y version-unificada son historicas; relevo con sincronizar_pc.ps1. |
| [docs/memoria/archivo/README.md](docs/memoria/archivo/README.md) | Politica de archivo historico de memoria | Criterios y procedimiento para compactar decisiones historicas cuando INDICE.md se acerque a 150 lineas sin perder invariantes. |
| [docs/memoria/preferencias_globales.md](docs/memoria/preferencias_globales.md) | Preferencias globales de Jeremy (Modo Nexo) | Preferencias duraderas de comunicacion, autonomia, delegacion, FinOps y limites operativos locales aplicables en todas las sesiones. |
| [shared/PROTOCOLOS_OPERATIVOS.md](shared/PROTOCOLOS_OPERATIVOS.md) | Protocolos operativos del ecosistema | Protocolos reales: inicio con encargo e INDICE.md, despacho forzado, bitacora y QA, y cierre con push guardado en la rama de la PC y PR a main. |
| [shared/guardrails/GENEALOGIA.md](shared/guardrails/GENEALOGIA.md) | Guardrails de genealogia | Reglas inquebrantables del proyecto genealogico: sin FamilySearch, sin gen.py, backup y privacidad. |
| [src/skills/consulta-genealogia/GUARDRAILS.md](src/skills/consulta-genealogia/GUARDRAILS.md) | Guardrails del agente genealogista | Reglas de seguridad del rol genealogia: sin FamilySearch, sin gen.py y verificacion manual. |
| [src/skills/despachador/PROTOCOLOS.md](src/skills/despachador/PROTOCOLOS.md) | Protocolos del rol Admin | Reglas de despacho y operativa del rol despachador (identidad, arranque y desafio). |
| [src/systems/genealogia/roles/admin-genealogia.md](src/systems/genealogia/roles/admin-genealogia.md) | Playbook del rol admin-genealogia (escritor unico) | System prompt generico del administrador de respaldo y escritor unico de un workspace de genealogia, para Cline o agy; registrado en el SSOT sellado. |
| [src/systems/genealogia/roles/investigador-genealogia.md](src/systems/genealogia/roles/investigador-genealogia.md) | Playbook del rol investigador-genealogia | Playbook generico del motor investigador-genealogia con perfiles en ejecucion (--perfil), solo lectura sobre el arbol maestro y escalamiento a admin-genealogia. |

### referencia

| Documento | Tema | Resumen |
| :--- | :--- | :--- |
| [AGENTS.md](AGENTS.md) | Indice de arranque Modo Nexo para Cline y agy | Punto de entrada compacto que enlaza preferencias globales, memoria del proyecto, decisiones, reglas de workspace y compuerta de verificacion. |
| [BACKLOG.md](BACKLOG.md) | Backlog vivo del ecosistema (pendientes y bloques) | Backlog vivo unico: estado real de los bloques A-E de la auditoria, pendientes abiertos con su hallazgo y brechas conocidas del circuito. |
| [docs/archivo_despachos.md](docs/archivo_despachos.md) | Archivo de despachos por version | Una seccion por version del changelog, con una linea por despacho cerrado (fecha de Lima, rol, modelo, costo/tokens y respuesta redactada). |
| [docs/bitacora_cline/INDICE.md](docs/bitacora_cline/INDICE.md) | Indice de bitacoras de Cline | Indice GENERADO de las bitacoras de encargos en docs/bitacora_cline; se regenera con `python -m src.core.gen_indice_bitacora`. |
| [docs/investigacion/API_FAMILYSEARCH_EVALUACION.md](docs/investigacion/API_FAMILYSEARCH_EVALUACION.md) | API oficial de FamilySearch - expediente tecnico | Hechos verificados de la FamilySearch Developer Platform (OAuth 2.0/PKCE, User Tree vs Records, throttling), patron recomendado (§8) y puntos que solo el usuario puede verificar en el portal. |
| [docs/memoria/INDICE.md](docs/memoria/INDICE.md) | Indice de memoria persistente del proyecto | Indice compacto (<= 150 lineas) que separa preferencias globales de Jeremy, memoria del proyecto (ADR, rechazadas, correcciones) y archivo historico. |
| [docs/memoria/decisiones.md](docs/memoria/decisiones.md) | Registro de decisiones ADR, rechazadas y correcciones | Memoria estructurada del proyecto con entradas [ADR], [RECHAZADA] y [CORRECCION], incluyendo criterio de promocion a skill. |
| [docs/runbooks/RUNBOOK_USUARIO.md](docs/runbooks/RUNBOOK_USUARIO.md) | Runbook del usuario (desplegar, lanzar, vigilar y cerrar) | Guia canonica end-to-end para migrar o levantar el ecosistema en Windows, lanzar y vigilar encargos por MCP o CLI, leer codigos de salida y cerrar en la rama de la PC con PR a main. |
| [docs/skills_portados/revisar-google-sheet-via-csv.md](docs/skills_portados/revisar-google-sheet-via-csv.md) | Skill: revisar Google Sheets via CSV local | Patron FinOps para auditar Google Sheets exportando a CSV temporal, inspeccion ligera y calculos deterministas en Python, y lectura puntual de formulas. |
| [shared/BANCO_EVALUACION.md](shared/BANCO_EVALUACION.md) | Banco de evaluacion con juez (ruteo + tareas) | Capa 1 mide el ruteo real gratis; capa 2 despacha un rol en un clon desechable y lo juzga con Haiku bajo tope de costo. |
| [shared/ESTADO_PROYECTO.md](shared/ESTADO_PROYECTO.md) | Estado del proyecto | Estado al 20-dic-2026: MVP en main, roadmap S2.11-S2.45 (F3 cerrado con la compuerta del paso 0 positiva: el alias del preset se resuelve contra la API de OpenRouter) y bloques A-E cerrados. |
| [shared/GLOSARIO_MULTIAGENTE.md](shared/GLOSARIO_MULTIAGENTE.md) | Glosario de conceptos multiagente | Catalogo de patrones y antipatrones (drift, SSOT, etc.) con la ruta del codigo donde viven. |
| [shared/RUNBOOK_BUZON_ORDENES.md](shared/RUNBOOK_BUZON_ORDENES.md) | Runbook: buzon residente de ordenes (Telegram y consola) | Como se encolan, atienden y responden las ordenes por Telegram (long polling, replies e hilos) y por consola, con sus topes, tarea programada sin autoarranque controlada por relevo y diagnostico. |
| [shared/RUNBOOK_LLAVES_POR_PROPOSITO.md](shared/RUNBOOK_LLAVES_POR_PROPOSITO.md) | Llaves de OpenRouter por proposito (diario vs pruebas-juez) | Como elige el ecosistema la llave de OpenRouter de cada proceso (diario o pruebas-juez), que hace con el comando y el entorno, el fail-closed y como lanzar evals, juez y pruebas. |
| [shared/RUNBOOK_MODELO_SESION_RAIZ.md](shared/RUNBOOK_MODELO_SESION_RAIZ.md) | Modelo de la sesion raiz de Cline Desktop (preset fp8) | Como dejar la sesion raiz de Cline Desktop en @preset/ejecutor-cohere-fp8: donde vive el modelo, los pasos de la UI, la via sancionada que lo fuerza y como verificarlo sin tocar ~/.cline. |
| [shared/RUNBOOK_PUBLICACION_GITHUB.md](shared/RUNBOOK_PUBLICACION_GITHUB.md) | Runbook: publicacion en GitHub | Pasos para publicar el repositorio en GitHub sin filtrar secretos (auditoria de estado y checklist). |
| [shared/RUNBOOK_REDESPLIEGUE.md](shared/RUNBOOK_REDESPLIEGUE.md) | Runbook unico de despliegue en una PC nueva | Guia unica paso a paso para levantar Ecosistema_Multiagente en una PC Windows nueva (prerrequisitos, repo, .venv, .env, Cline y MCP, buzon Telegram opcional y verificacion final). |
| [shared/RUNBOOK_SKILLOPT.md](shared/RUNBOOK_SKILLOPT.md) | Runbook SkillOpt y juez agy seleccionable | Como importar y revisar lecciones, generar propuestas de SKILL.md evaluadas en clones, aplicarlas con aprobacion humana y usar el juez agy con calibracion Haiku. |
| [shared/ontologia_ecosistema.md](shared/ontologia_ecosistema.md) | Ontologia del ecosistema (registro de activos) | Registro de activos con rutas relativas y mapa de navegacion del ecosistema multiagente. |
| [src/core/docs/ARQUITECTURA_CIRCUITO_DELEGACION.md](src/core/docs/ARQUITECTURA_CIRCUITO_DELEGACION.md) | Arquitectura del circuito de delegacion | Enrutamiento mas cortacircuito anti-spawn: como se despacha un rol con su modelo forzado y sin re-entrada. |
| [src/core/docs/ARQUITECTURA_ENRUTAMIENTO_DINAMICO.md](src/core/docs/ARQUITECTURA_ENRUTAMIENTO_DINAMICO.md) | Enrutamiento dinamico intencion -> rol | Enrutamiento por significado contra la descripcion y ejemplos de cada rol del SSOT (fail-closed). |
| [src/core/docs/ARQUITECTURA_GOBERNANZA_MODELOS.md](src/core/docs/ARQUITECTURA_GOBERNANZA_MODELOS.md) | Gobernanza de modelos por rol | Circuito de procedencia del modelo por rol: SSOT, gate_modelos fail-closed y candado de paridad. |
| [src/skills/consulta-genealogia/ONTOLOGIA.md](src/skills/consulta-genealogia/ONTOLOGIA.md) | Ontologia del agente genealogista | Taxonomia de fuentes y definiciones tecnicas del rol genealogia. |
| [src/skills/despachador/FINOPS.md](src/skills/despachador/FINOPS.md) | FinOps y cierre del rol Admin | Criterios de recursos, presupuesto y entrega del rol despachador (Admin). |
| [src/systems/genealogia/ONTOLOGIA.md](src/systems/genealogia/ONTOLOGIA.md) | Ontologia y esquemas de genealogia | Taxonomia y esquemas tecnicos del sistema de genealogia (personas, certeza, ramas). |
| [src/systems/genealogia/OPERACIONES.md](src/systems/genealogia/OPERACIONES.md) | Operaciones del sistema de genealogia | Flujo de trabajo del agente genealogista y del sistema de genealogia (SSOT por GENEALOGIA_ROOT). |
| [src/systems/genealogia/docs/ARQUITECTURA_GRAFO.md](src/systems/genealogia/docs/ARQUITECTURA_GRAFO.md) | Arquitectura del grafo de genealogia | Circuito de pensamiento en LangGraph (StateGraph) del sistema de genealogia. |
| [src/systems/genealogia/skills/gobierno-genealogia-drive.md](src/systems/genealogia/skills/gobierno-genealogia-drive.md) | Skill: gobierno del workspace de genealogia | Reglas de entrada unica, lectura barata, escritor unico, niveles 1/2, conteos vivos en INDICE.md, MAX_PATH y privacidad para workspaces de genealogia. |
| [src/systems/genealogia/skills/identificacion-fotos-antiguas.md](src/systems/genealogia/skills/identificacion-fotos-antiguas.md) | Skill: identificacion de fotos antiguas | Protocolo de 5 pasos para fechar e identificar fotografias historicas con rigor visual, candidatos multi-rama, descartes justificados y privacidad. |
| [src/systems/genealogia/skills/investigacion-genealogia-brick-walls.md](src/systems/genealogia/skills/investigacion-genealogia-brick-walls.md) | Skill: resolucion de bloqueos genealogicos | Protocolo de 6 pasos ante bloqueos genealogicos (cosecha previa, linea de tiempo, variantes foneticas, jurisdicciones, Club FAN y evidencia negativa). |
| [src/systems/genealogia/skills/transcripcion-actas-autoauditoria.md](src/systems/genealogia/skills/transcripcion-actas-autoauditoria.md) | Skill: transcripcion literal y autoauditoria | Protocolo de 5 pasos para transcribir actas escaneadas con calibracion few-shot, notacion literal, segunda pasada de autoauditoria y separacion de hechos. |

### bitacora

| Documento | Tema | Resumen |
| :--- | :--- | :--- |
| [docs/bitacora_cline/144_b144_parche_sin_rclone_y_reporte_local.md](docs/bitacora_cline/144_b144_parche_sin_rclone_y_reporte_local.md) | B-144 (parche sin rclone) y reporte de diferencias local | El paso de gobierno del parche deja de depender de rclone (modo montaje) y el reporte de diferencias se escribe fuera de Drive cuando la raiz esta dentro del montaje. |
| [docs/bitacora_cline/33_higiene_estructural.md](docs/bitacora_cline/33_higiene_estructural.md) | "S2.28: higiene estructural (E4/H-16, H-15 y H-14)" | "Encargo 33 (S2.28): convención única de pruebas en src/**/test_*.py (E4/H-16), H-15 nombres que no mienten (llamar_llm_seguro con alias) y H-14 código muerto borrado." |
| [docs/bitacora_cline/34_c3_finops_y_purga.md](docs/bitacora_cline/34_c3_finops_y_purga.md) | C3 finops de agentes y purga de despachos sin cierre | El cierre espeja el costo real del despacho en finops_log (sistema agentes, idempotente, fail-soft) sin doble conteo, y la retencion purga grupos sin cierre viejos y sin proceso vivo. |
| [docs/bitacora_cline/35_ci_guardia_y_archivo_despachos.md](docs/bitacora_cline/35_ci_guardia_y_archivo_despachos.md) | Encargo 35b (S2.29b): CI en verde y archivo de despachos | Guardia de la base real determinista en CI y archivo automatico de despachos por version (docs/archivo_despachos.md, celda Corridas y backfill unico de 8 grupos del 6-dic). |
| [docs/bitacora_cline/35c_lecciones_purga.md](docs/bitacora_cline/35c_lecciones_purga.md) | Encargo 35c (S2.29c): lecciones antes de la purga | Paso semántico antes de purgar (un párrafo por versión con LLM, tope US$ 0,02, fail-closed), genealogía fuera, idempotencia por claves y backfill del 6-dic movido a la etapa anterior MVP. |
| [docs/bitacora_cline/36_buzon_ordenes.md](docs/bitacora_cline/36_buzon_ordenes.md) | Buzón de órdenes: cola en disco, CLI y topes (S2.30) | Parte 1 de S2.30: cola SQLite idempotente, CLI y despacho con topes. Parte 2: Telegram por long polling sin webhook, respuestas por el bot y autoarranque sin privilegios. |
| [docs/bitacora_cline/36g_llaves_por_proposito.md](docs/bitacora_cline/36g_llaves_por_proposito.md) | Encargo 36g (S2.31) — llaves de OpenRouter por proposito | Llaves de OpenRouter por proposito (diario y pruebas-juez): perfil de Cline por proposito, variable heredable, fail-closed sin llave, juez y evals con la llave de pruebas; FinOps suma todas. |
| [docs/bitacora_cline/36i_buzon_fallback_y_respuestas.md](docs/bitacora_cline/36i_buzon_fallback_y_respuestas.md) | Encargo 36i (S2.32) — buzón: fallback al arquitecto | El buzón despacha al arquitecto cuando el enrutador empata, responde con el texto completo del hijo partido en mensajes de 3900 y deja de lanzar asistente-escritorio. |
| [docs/bitacora_cline/36l_skillopt.md](docs/bitacora_cline/36l_skillopt.md) | Encargo 36l (S2.33) — SkillOpt y lecciones revisadas | Registro de lecciones revisadas en JSONL, ciclo SkillOpt (proponer, evaluar en clones, aplicar con aprobacion Jeremy/Nexo) y juez agy seleccionable con fallback y calibracion Haiku. |
| [docs/bitacora_cline/36p_f1_mismatch_aviso.md](docs/bitacora_cline/36p_f1_mismatch_aviso.md) | Encargo 36p (S2.34) — F1, aviso MISMATCH por Telegram | Aviso fail-soft a Telegram ante procedencia_rechazada (sin secretos ni genealogia), corte en via sincrona y monitor compacto, aislamiento de logs en pytest y evidencia de pruebas. |
| [docs/bitacora_cline/36q_iter_raiz.md](docs/bitacora_cline/36q_iter_raiz.md) | ITER-RAIZ monitor desacoplado y cierre parcial | Monitor --desacoplado/--estado en logs/deleg_<tag>.monitor.json, bloque parcial en cierres cortados (sin texto en consulta-genealogia), propuesta de skill y pruebas con dobles. |
| [docs/bitacora_cline/36r_f5_f6_por_rol_precios.md](docs/bitacora_cline/36r_f5_f6_por_rol_precios.md) | F5-F6 por_rol 8/8 y lector de precios del SSOT | por_rol explicito para los 8 roles con prueba de paridad y modulo src/core/precios_ssot.py para leer y validar _precios_modelos del SSOT. |
| [docs/bitacora_cline/36t_f2_barrera_hook.md](docs/bitacora_cline/36t_f2_barrera_hook.md) | F2-BARRERA hook PreToolUse de Cline | Hook PreToolUse.py fail-closed con barrera_comandos.py, cierre detenido_por_barrera, prueba real en clon y pruebas con dobles. |
| [docs/bitacora_cline/36u_f3_evals_modelo_rol.md](docs/bitacora_cline/36u_f3_evals_modelo_rol.md) | F3 evals por modelo-rol y comparador | Opciones --ids/--modelo-rol/--etiqueta en ejecutar_evals (solo clon) y comparador comparar_modelos.py con tabla Markdown por rol y modelo. |
| [docs/bitacora_cline/36v_backlog_autocorregible_menores_heredados.md](docs/bitacora_cline/36v_backlog_autocorregible_menores_heredados.md) | Backlog autocorregible, diagnostico MENORES y HEREDADOS | Modulo stdlib src/core/backlog_revision.py (solo propuestas, lectura local, redaccion), diagnostico docs/propuesta_menores.md y registro de propuesta HEREDADOS en BACKLOG.md. |
| [docs/bitacora_cline/36w_s240_retiro_asistente_skillopt_heredados.md](docs/bitacora_cline/36w_s240_retiro_asistente_skillopt_heredados.md) | S2.40: retiro asistente-escritorio, SkillOpt y HEREDADOS | Retiro de asistente-escritorio (SSOT sellado por arquitecto-ecosistema), limpieza de referencias y ejecutor_bionic, rechazo SkillOpt 20261216_0034_programador y cierre HEREDADOS. |
| [docs/bitacora_cline/36x_s241_retiro_tiers.md](docs/bitacora_cline/36x_s241_retiro_tiers.md) | S2.41: retiro de _tiers y lectores | Retiro del bloque muerto _tiers del SSOT por arquitecto-ecosistema (sello 173ae9d7), eliminacion de catalogo_tiers y tier= en RouterLLM.call (fail-closed), pruebas y docs S2.41. |
| [docs/bitacora_cline/36y_s242_regla_env_monitor_desacoplado.md](docs/bitacora_cline/36y_s242_regla_env_monitor_desacoplado.md) | S2.42: regla .env, restriccion fija y monitor desacoplado | Regla .env en los 7 roles, RESTRICCION_ENV_TAREA idempotente en delegacion/sesion_raiz, alineacion al monitor desacoplado y pytest en segundo plano, y prueba en vivo OK. |
| [docs/bitacora_cline/38a_s244_modo_nexo_fase1.md](docs/bitacora_cline/38a_s244_modo_nexo_fase1.md) | S2.44: Modo Nexo Fase 1 (F1a-F1e) | Implementacion del contrato Modo Nexo, memoria persistente versionada, consolidador bajo demanda, memoria_check en CI/push y evals deterministas de conducta. |
| [docs/bitacora_cline/38b_s245_puente_memoria_skillopt.md](docs/bitacora_cline/38b_s245_puente_memoria_skillopt.md) | S2.45: Puente memoria_consolidador -> lecciones SkillOpt | Sincronizacion automatica en cierre de entregas desde docs/archivo_despachos.md y [CORRECCION] de docs/memoria/decisiones.md hacia shared/lecciones_revisadas.jsonl en estado pendiente. |
| [docs/bitacora_cline/38c_s246_fixes_prueba_desktop.md](docs/bitacora_cline/38c_s246_fixes_prueba_desktop.md) | S2.46: Fixes 5 hallazgos prueba en vivo Cline Desktop | Reglas raiz .clinerules (COR-008), ruta canonica ledgers y leer_ledger(), lock workspace, recuperacion muerte silenciosa sin fallback, --espera 18 y hora America/Lima. |
| [docs/bitacora_cline/39_salud_autodiagnostico.md](docs/bitacora_cline/39_salud_autodiagnostico.md) | FASE 0 autodiagnostico: verificador unificado de salud | src/core/salud.py agrega en un solo veredicto los 6 chequeos existentes y la evidencia de logs/ (procedencia, alertas, idempotencia, muerte silenciosa, retencion), solo lectura, con --json y --check. |
| [docs/bitacora_cline/40_f1_us0_procedencia_declarativa_vs_verificada.md](docs/bitacora_cline/40_f1_us0_procedencia_declarativa_vs_verificada.md) | F1 US0 procedencia declarativa vs verificada | Reporte de procedencia por rol que separa evidencia declarativa (origen forzado) de verificada (run_result/agent_event), campo evidencia en Procedencia y salud con la separacion. |
| [docs/bitacora_cline/41_f2_procedencia_sesion.md](docs/bitacora_cline/41_f2_procedencia_sesion.md) | F2 procedencia de la sesion de escritorio | Compuerta del paso 0 NEGATIVA medida: el payload del hook PreToolUse de Cline no trae el modelo ni el provider, asi que no se implemento el hook ni procedencia_sesion.py y F2 salta a F3. |
| [docs/bitacora_cline/42_f3_procedencia_openrouter.md](docs/bitacora_cline/42_f3_procedencia_openrouter.md) | F3 procedencia del modelo del lado de OpenRouter | Compuerta del paso 0 positiva medida en vivo: el alias @preset/ejecutor-cohere-fp8 resuelve a deepseek/deepseek-v4.1-flash-1017 (Cohere, fp8); cliente inyectable, fail-closed y pruebas sin red. |
| [docs/bitacora_cline/43_matriz_roles.md](docs/bitacora_cline/43_matriz_roles.md) | Matriz de competencias entre roles y su cumplimiento duro | Decide quién escribe qué por rol en el SSOT, lo hace cumplir en el hook PreToolUse y en el enrutador, con pruebas positivas y negativas. |
| [docs/bitacora_cline/45_eventos_arbol_candado_api.md](docs/bitacora_cline/45_eventos_arbol_candado_api.md) | Eventos del arbol, candado por endpoint y API | Confirma con evidencia que el conversor legado esta roto y sin llamadores, propone el contrato de eventos con privacidad y disena el candado fail-closed por endpoint con topes duros. Nada de red. |
| [docs/bitacora_cline/46_skillopt_gobierno_ramas.md](docs/bitacora_cline/46_skillopt_gobierno_ramas.md) | Gobierno de SKILL.md (SkillOpt) y politica de ramas | SkillOpt se salta con ediciones manuales; se anade sello de procedencia y compuerta en CI, y se decide una rama por sesion con main como principal. |
| [docs/bitacora_cline/50_analisis_found.md](docs/bitacora_cline/50_analisis_found.md) | Analisis completo y durable de 0xBreadguy/found | Analisis verificable del repo 0xBreadguy/found (MIT, Bun/TS/Svelte/MoonBit), contraste con el veredicto del 26-dic-2026 y patrones portables a Python. |
| [docs/bitacora_cline/52_analisis_crewai.md](docs/bitacora_cline/52_analisis_crewai.md) | Analisis comparativo de CrewAI frente al Ecosistema | Analisis verificable de CrewAI (MIT, Python) frente al Ecosistema Multiagente: veredicto de no adopcion, patrones portables priorizados, ventajas propias y telemetria. |
| [docs/bitacora_cline/54_opinion_experto_patrones.md](docs/bitacora_cline/54_opinion_experto_patrones.md) | Opinion experta sobre propuestas de patrones | Validacion de arquitecto-ecosistema sobre las propuestas inspiradas en CrewAI, con veredictos, riesgos y plan de implementacion. |
| [docs/bitacora_cline/55_hueco_fronteras_escritura_agy.md](docs/bitacora_cline/55_hueco_fronteras_escritura_agy.md) | Cierre del hueco de fronteras de escritura en los despachos | El rol viaja siempre en el entorno del hijo (agy y cline) y el --settings de agy deja de conceder write_file(.) para derivar allow/deny literales del SSOT por rol, con pruebas. |
| [docs/bitacora_cline/56_hooks_agy_barrera.md](docs/bitacora_cline/56_hooks_agy_barrera.md) | agy pasa por la barrera F2 mediante sus hooks nativos | agy pasa por la barrera F2 via .agents/hooks.json (PreToolUse) y recibe el contexto de workspace via SessionStart; default-deny por rol, ruff check permitido y pre-chequeo fail-closed. |
| [docs/bitacora_cline/57_guardrails_salida.md](docs/bitacora_cline/57_guardrails_salida.md) | salida estructurada y guardrails por tipo de tarea | Punto 1 del plan ADR-002; cuatro modulos sin dependencias nuevas que separan lo declarado por el agente de lo verificado por Python (git diff, ruff, pytest, MD5), con reintento acotado. |
| [docs/bitacora_cline/58_contexto_despachos.md](docs/bitacora_cline/58_contexto_despachos.md) | Punto 2 ADR-002 paso explicito de contexto entre despachos | Implementacion de src/core/contexto_despachos.py (biblioteca + CLI offline) con redaccion B9, topes duros, barrera de genealogia y delimitadores con nonce B6. |
| [docs/bitacora_cline/59_planificador_flujo.md](docs/bitacora_cline/59_planificador_flujo.md) | Punto 7 ADR-002 planificador de solo lectura y flujo | Implementacion de src/core/flujo.py (planificador read-only, compuerta determinista, pasos en serie, topes) con guard de agy y buzon /flujo opt-in. |
| [docs/bitacora_cline/60_agy_por_defecto_overrides_y_tiers.md](docs/bitacora_cline/60_agy_por_defecto_overrides_y_tiers.md) | Migracion agy por defecto: overrides y cascada por tiers | Paso 1 (bloqueo de overrides a Cline/OpenRouter y traza por intento) y Paso 2 (tiers low/mid/high, cascada por tier, grupo_cuota Gemini y corte de seguridad sin fallback). |
| [docs/bitacora_cline/61_utc5_finops_mes_lima.md](docs/bitacora_cline/61_utc5_finops_mes_lima.md) | Correcciones 1 y 2 de auditoria UTC-5: FinOps mensual Lima | tiempo_lima.py normaliza los tres formatos de finops_log; consultas mensuales y escrituras en hora de Lima; pruebas de limites con reloj fijo. |
| [docs/bitacora_cline/62_utc5_logs_retencion_datetime.md](docs/bitacora_cline/62_utc5_logs_retencion_datetime.md) | Correccion 4 UTC-5: logs, retencion y datetime.now() | LimaFormatter en logging_config, --ahora de retencion en medianoche Lima, reemplazo de datetime.now() restantes en core/evals/pruebas y propuesta para PreToolUse.py. |
| [docs/bitacora_cline/63_utc5_powershell_lima.md](docs/bitacora_cline/63_utc5_powershell_lima.md) | Correccion 5 UTC-5: fechas de PowerShell en Lima | Helper comun scripts/tiempo_lima.ps1 (Get-AhoraLima, Get-AhoraLimaIso con fallback UTC-5), migracion de scripts/*.ps1 a hora de Lima y Stopwatch, y pruebas con PowerShell. |
| [docs/bitacora_cline/64_utc5_prueba_estatica.md](docs/bitacora_cline/64_utc5_prueba_estatica.md) | Correccion 6 UTC-5: prueba estatica de fechas en Lima | Prueba estatica AST y PowerShell en src/core/test_tiempo_estatico.py contra fechas fuera de Lima, con allowlist minima para PreToolUse.py (linea 56) y casos en memoria. |
| [docs/bitacora_cline/65_utc5_duplicados_zona_lima.md](docs/bitacora_cline/65_utc5_duplicados_zona_lima.md) | Correccion 7 UTC-5: zona de Lima unica y mensajes visibles | Centraliza ZONA_LIMA en 5 modulos core, formatea mensajes visibles de breaker/MCP en hora de Lima, registra correccion 3 detenida y propone seccion para RUNBOOK_USUARIO.md. |
| [docs/bitacora_cline/66_agy_por_defecto_pasos3_4.md](docs/bitacora_cline/66_agy_por_defecto_pasos3_4.md) | Leftovers UTC-5 y pasos 3-4 de agy por defecto | Documenta cierres UTC-5 (17166b2), clasificacion de fallos en cascada (d8c55ef) y agy supervisado con Nivel 2 y allowlist MCP (de28dad). |
| [docs/bitacora_cline/67_agy_por_defecto_pasos5_6.md](docs/bitacora_cline/67_agy_por_defecto_pasos5_6.md) | Pasos 5 y 6 de agy por defecto y bug base_inexistente | Documenta pasos 5a (acdc980), 5b (e569119) y 6 (f42e93b) de agy por defecto, diagnostico de base_inexistente, enmienda de tiers (a6a69aa), cierre del ADR (400b2ea) y pendientes. |
| [docs/bitacora_cline/68_consejo_investigacion.md](docs/bitacora_cline/68_consejo_investigacion.md) | Modo consejo de investigador-ia (CONSEJO-INVESTIGACION) | Implementa consejo_buscador, consejo_investigacion, annotations en guardrails_llm, delegacion en flujo.py, /consejo opt-in en buzon_ordenes y pruebas sin red. |

### auditoria

| Documento | Tema | Resumen |
| :--- | :--- | :--- |
| [docs/auditorias/2026-12-16_auditoria_perfiles_cline.md](docs/auditorias/2026-12-16_auditoria_perfiles_cline.md) | Auditoria de perfiles de Cline y modelos por rol | Los perfiles de Cline son validos pero no optimos: el SSOT declara un alias @preset no auditable, 6 de 8 roles comparten modelo, _tiers es configuracion muerta y falta el candado de hooks. |
| [docs/auditorias/2026-12-16_sec_hooks_resumen.md](docs/auditorias/2026-12-16_sec_hooks_resumen.md) | SEC-HOOKS resumen de hooks.jsonl y dry-run | "Resumen semantico de hooks.jsonl del perfil de Cline y dry-run de redaccion de secretos (sin valores). Limpieza aplicada el 16-dic-2026 y verificada." |

### propuesta

| Documento | Tema | Resumen |
| :--- | :--- | :--- |
| [docs/bitacora_cline/51_a4_guard_nivel2_propuesta.md](docs/bitacora_cline/51_a4_guard_nivel2_propuesta.md) | Propuesta guard Nivel 2 para conteos en genealogia | Propuesta de diff para distinguir bloque Nivel 1 y prosa Nivel 2 en AGENTS.md y decisiones.md del workspace de genealogia sin tocar el SSOT en A4. |
| [docs/bitacora_cline/53_propuesta_patrones_validacion.md](docs/bitacora_cline/53_propuesta_patrones_validacion.md) | Propuesta de patrones (CrewAI) para validacion experta | Propuesta de siete mejoras (salida estructurada, contexto entre despachos, micro-flujos, memoria por rol, concurrencia, ADR-002 y agente jefe) enviada a validacion experta. |
| [docs/memoria/adr-010_propuesto_habilitacion_api_familysearch.md](docs/memoria/adr-010_propuesto_habilitacion_api_familysearch.md) | Borrador de ADR-010: API FamilySearch acotada | Borrador (estado propuesto) del ADR que habilitaria la API oficial de FamilySearch solo para el User Tree privado, con C1-C10 mapeadas, 13 artefactos y 8 pasos. No es decision tomada. |
| [docs/propuesta_canal_whatsapp.md](docs/propuesta_canal_whatsapp.md) | Plan de publicacion en un Canal de WhatsApp propio | Solo plan, sin codigo: post de texto y/o imagen a un Canal de WhatsApp; veredicto Canal-vs-API, decisiones Cloud API, tareas por fases, riesgos Meta y criterios de aceptacion. |
| [docs/propuesta_f3_modelos_por_rol.md](docs/propuesta_f3_modelos_por_rol.md) | Propuesta F3 modelos por rol según evals | Comparación F3 de 9 casos de tarea con el preset actual, deepseek-v4.1-flash y claude-haiku-5.5; recomendación de mantener el preset en los 5 roles evaluados. Pendiente de decisión de Jeremy. |
| [docs/propuesta_menores.md](docs/propuesta_menores.md) | Diagnostico y propuesta MENORES de auditoria y radar | Estado real comprobado de asistente-escritorio, _tiers, perfil cline-free/nemotron-3.5-super-vl y pendientes menores abiertos de la auditoria del 16-dic y del radar. Solo diagnostico y propuesta. |
| [docs/propuestas/skillopt_arquitecto_ecosistema_finops_higiene.md](docs/propuestas/skillopt_arquitecto_ecosistema_finops_higiene.md) | Propuesta SkillOpt: FinOps e higiene operativa | Propuesta para incorporar reglas de ingenieria FinOps e higiene de backlogs en arquitecto-ecosistema cuando se abra ventana de sellado del SSOT. |
| [docs/propuestas_skills/36q_arquitecto_esperas.md](docs/propuestas_skills/36q_arquitecto_esperas.md) | Propuesta skill arquitecto-ecosistema (esperas y lectura) | Propuesta (NO aplicada) para SKILL.md de arquitecto-ecosistema: monitor desacoplado/--estado, evitar relecturas, pytest con Start-Process y anotar avance antes de esperar. |
| [shared/skillopt/propuestas/20261216_0034_programador/resumen.md](shared/skillopt/propuestas/20261216_0034_programador/resumen.md) | Propuesta SkillOpt programador (20261216_0034) | SkillOpt programador: antes 9.0 -> despues 8.5 (US$ 0.0029). Pendiente. |
| [shared/skillopt/propuestas/20261223_1740_arquitecto-ecosistema/resumen.md](shared/skillopt/propuestas/20261223_1740_arquitecto-ecosistema/resumen.md) | Propuesta SkillOpt arquitecto-ecosistema (20261223_1740) | Propuesta manual dirigida (NO aplicada) para SKILL.md de arquitecto-ecosistema: proporcionalidad y anti-deriva (amenaza real, cruce con BACKLOG.md, deseado vs observado). Pendiente. |
| [shared/skillopt/propuestas/20261229_0100_arquitecto-ecosistema/resumen.md](shared/skillopt/propuestas/20261229_0100_arquitecto-ecosistema/resumen.md) | Propuesta SkillOpt arquitecto-ecosistema (20261229_0100) | Actualizacion minima de politica de ramas por PC (YOSI/PER0, historicas y push_rama_pc.ps1) en SKILL.md de arquitecto-ecosistema. APLICADA y aprobada por Jeremy el 29-dic-2026. |
| [shared/skillopt/propuestas/20261229_0101_despachador/resumen.md](shared/skillopt/propuestas/20261229_0101_despachador/resumen.md) | Propuesta SkillOpt despachador (20261229_0101) | Actualizacion minima de politica de ramas por PC (YOSI/PER0, historicas y push_rama_pc.ps1) en SKILL.md de despachador. APLICADA y aprobada por Jeremy el 29-dic-2026. |
| [shared/skillopt/propuestas/20261229_0102_programador/resumen.md](shared/skillopt/propuestas/20261229_0102_programador/resumen.md) | Propuesta SkillOpt programador (20261229_0102) | Actualizacion minima de politica de ramas por PC (YOSI/PER0, historicas y push_rama_pc.ps1) en SKILL.md de programador. APLICADA y aprobada por Jeremy el 29-dic-2026. |

## Historico

### referencia

| Documento | Tema | Resumen |
| :--- | :--- | :--- |
| [src/core/docs/EVALUACION_SISTEMA_Y_MULTIPLEXER.md](src/core/docs/EVALUACION_SISTEMA_Y_MULTIPLEXER.md) | Evaluacion del sistema y multiplexer | Evaluacion del sistema multiagente y analisis de si Cline funciona como multiplexer; estado superado. |

### bitacora

| Documento | Tema | Resumen |
| :--- | :--- | :--- |
| [docs/bitacora_cline/09_revisor_agy_y_reglas.md](docs/bitacora_cline/09_revisor_agy_y_reglas.md) | Encargo 09 (S2.5): revisor agy y reglas | Crea la auditoria de diff y la revision con agy, y deja las reglas del flujo autonomo (Etapa 1). |
| [docs/bitacora_cline/10_piloto_robustez_etapa4.md](docs/bitacora_cline/10_piloto_robustez_etapa4.md) | Encargo 10 (S2.6): robustez de la etapa 4 | Piloto del flujo autonomo: robustez de la etapa 4 del radar (compilador de propuestas). |
| [docs/bitacora_cline/11_skills_especialista.md](docs/bitacora_cline/11_skills_especialista.md) | Encargo 11 (S2.7): skills de especialista | Seis skills cortos (uno por tecnologia) en .cline/skills con hechos verificados del repo. |
| [docs/bitacora_cline/12_roles_skills_delegacion.md](docs/bitacora_cline/12_roles_skills_delegacion.md) | Encargo 12 (S2.8): roles, skills y delegacion | Nombres de rol aprobados, varias skills por rol, delegacion como camino normal y guarda de push. |
| [docs/bitacora_cline/13_humo_delegacion.md](docs/bitacora_cline/13_humo_delegacion.md) | Encargo 13 (S2.9): indice y humo de delegacion | Indice de bitacoras y prueba de humo del camino de delegacion. |
| [docs/bitacora_cline/145_mcp_evidencia_y_agy_path.md](docs/bitacora_cline/145_mcp_evidencia_y_agy_path.md) | Evidencia del despacho MCP y PATH de agy | El despacho sincrono (MCP) deja su evidencia en `logs/` como `--detach` y el resumen recupera `respuesta` y `ruta_cierre`; agy se resuelve igual en el script y en el despliegue, con PATH idempotente. |
| [docs/bitacora_cline/14_renombre_ssot_preset.md](docs/bitacora_cline/14_renombre_ssot_preset.md) | Encargo 14 (S2.10): renombre SSOT y preset | Renombre de roles en el SSOT, fusion del auditor y paso al preset de modelos. |
| [docs/bitacora_cline/15_aislamiento_hijo_gitignore_textos.md](docs/bitacora_cline/15_aislamiento_hijo_gitignore_textos.md) | Encargo 15 (S2.11): aislamiento del hijo | Directorio de trabajo explicito del hijo, .gitignore de radar_* y textos del sello. |
| [docs/bitacora_cline/16_radar_etapa1_deepseek.md](docs/bitacora_cline/16_radar_etapa1_deepseek.md) | Encargo 16 (S2.12): etapa 1 a DeepSeek | La etapa 1 del radar pasa de Bionic a DeepSeek V4.1 Flash (OpenRouter), con tope compartido. |
| [docs/bitacora_cline/17_radar_json_y_notificador.md](docs/bitacora_cline/17_radar_json_y_notificador.md) | Encargo 17 (S2.13): curador JSON y notificador | Curador que devuelve JSON (razonamiento apagado), notificador solo con relevantes y renombre neutro. |
| [docs/bitacora_cline/18_notificador_sin_duplicados.md](docs/bitacora_cline/18_notificador_sin_duplicados.md) | Encargo 18 (S2.14): notificador sin duplicados | Columna notificado en el notificador y analista sin razonamiento. |
| [docs/bitacora_cline/19_gates_seguridad.md](docs/bitacora_cline/19_gates_seguridad.md) | Encargo 19 (S2.15): compuertas de seguridad | audit_secrets con exit real, CI en semana2, allowlist en clientes y --force en despachos. |
| [docs/bitacora_cline/20_indice_documentos.md](docs/bitacora_cline/20_indice_documentos.md) | Encargo 20 (S2.16): indice de documentos | Fichas YAML para todo .md rastreado, INDICE.md generado sin modelo, --check en CI y push, y auditoria movida a docs/auditorias. |
| [docs/bitacora_cline/21_documentacion_vigente.md](docs/bitacora_cline/21_documentacion_vigente.md) | Encargo 21 (S2.17): documentacion vigente | Protocolos operativos reales (sin team_task ni CONTEXTO.md), estado S2.11-S2.17, documentos superados marcados y sin rutas de unidad a mano. |
| [docs/bitacora_cline/22_banco_evaluacion_juez.md](docs/bitacora_cline/22_banco_evaluacion_juez.md) | Encargo 22 (S2.18): banco de evaluacion con juez | Banco a demanda: capa 1 de ruteo determinista (17/20 medido) y capa 2 con juez Haiku sobre clon desechable y tope de costo. |
| [docs/bitacora_cline/22b_banco_evaluacion_captura.md](docs/bitacora_cline/22b_banco_evaluacion_captura.md) | Encargo 22b (S2.18b): captura de la salida del despacho | El banco despacha con --detach/--monitor y captura texto, costo y cierre; sin respuesta o timeout no se juzgan ni puntúan. |
| [docs/bitacora_cline/22c_banco_evaluacion_falso_timeout.md](docs/bitacora_cline/22c_banco_evaluacion_falso_timeout.md) | Encargo 22c (S2.18c): sin falso timeout en el banco | La vigilancia del banco se ancla en el archivo (done/run_result) y no en `completado`; el cierre procedencia_rechazada ya no produce un falso timeout de 600 s. |
| [docs/bitacora_cline/23_bloque_b_ruteo.md](docs/bitacora_cline/23_bloque_b_ruteo.md) | Encargo 23 (S2.19): Bloque B del ruteo (H-3) | Ejemplos de intención en el SSOT (programador, genealogía, arquitecto, documentador), prueba blindada de las 20 consultas reales y fallback visible en --auto: 20/20 con 1 fallback. |
| [docs/bitacora_cline/24_procedencia_run_result.md](docs/bitacora_cline/24_procedencia_run_result.md) | Encargo 24 (S2.20): procedencia desde run_result.model | El modelo se lee del run_result (primer nivel) y el cierre sin fuente queda como completado_no_verificado (anotado, nunca MATCH); se corrige la bitacora 23. |
| [docs/bitacora_cline/24b_tope_costo_finops.md](docs/bitacora_cline/24b_tope_costo_finops.md) | Encargo 24b (S2.21): tope de costo y reporte FinOps | Tope de costo ejecutable por despacho y por flujo (vigilante, taskkill y estado detenido_por_tope) y reporte FinOps unificado de agentes + finops_log. |
| [docs/bitacora_cline/25_retencion_logs.md](docs/bitacora_cline/25_retencion_logs.md) | Encargo 25 (E3): retencion de logs (H-12) | Rotacion segura del log de la aplicacion y retencion opt-in de logs/ (deleg_* y backups .log.N) que nunca toca ledgers .jsonl, logs/evals/ ni despachos en curso; en seco por defecto. |
| [docs/bitacora_cline/26_costos_falsos_iteraciones.md](docs/bitacora_cline/26_costos_falsos_iteraciones.md) | Encargo 26 (E4): costos falsos, iteraciones y tope de flujo | pytest ya no escribe en la base REAL (guardia en conftest.py + prueba guardiana), el limite de iteraciones es ejecutable (detenido_por_iteraciones) y --tope-flujo-usd sobreescribe el tope del flujo. |
| [docs/bitacora_cline/27_sesion_raiz_y_topes_por_rol.md](docs/bitacora_cline/27_sesion_raiz_y_topes_por_rol.md) | Encargo 27 (S2.22): sesion raiz y topes por rol | Lanzador oficial de la sesion raiz (topologia A) con sesion=raiz en meta/cierre/ledger, monitor de espera larga hasta 1200 s, topes por rol y procedencia no_verificado_por_corte. |
| [docs/bitacora_cline/28_bloque_d_gobernanza.md](docs/bitacora_cline/28_bloque_d_gobernanza.md) | Bloque D: gobernanza viva y procedencia rechazada | Cierra el Bloque D (H-7/H-9/H-10): estado y backlog vivos, procedencia rechazada como fallo duro con alerta local, log_execution sin valores crudos y puntero cruzado de reglas. |
| [docs/bitacora_cline/29_esperas_baratas_y_push_desacoplado.md](docs/bitacora_cline/29_esperas_baratas_y_push_desacoplado.md) | Esperas baratas, push desacoplado, FinOps y log sin ruido | S2.24 (encargo 29): monitor compacto de una linea, push desacoplado con archivo de estado, FinOps por sesion, log sin ruido y R21-R23/T06-T08 del banco (23/23 de ruteo). |
| [docs/bitacora_cline/30_bloque_e1_delegacion.md](docs/bitacora_cline/30_bloque_e1_delegacion.md) | "E1: partir delegacion.py en modulos con fachada CLI" | "S2.25 (encargos 30b, 30c y 30d): refactor puro de delegacion.py (1747 -> 466 lineas) en siete modulos con fachada CLI; 604 -> 608 pruebas; revision del arquitecto y cierre en 30d." |
| [docs/bitacora_cline/31_bloque_e2_registro_modelos.md](docs/bitacora_cline/31_bloque_e2_registro_modelos.md) | "E2: el SSOT es el unico registro de modelos" | "S2.26 (encargos 31b y 31c): fuera _prioridades y config_modelos.json; el guardrail deriva los tiers del SSOT (_tiers) y la paridad de allowlist/precios queda como candado." |
| [docs/bitacora_cline/32_compacto_respuesta_y_banco.md](docs/bitacora_cline/32_compacto_respuesta_y_banco.md) | "S2.27: texto final en el monitor compacto y banco ampliado" | "Encargo 32 (S2.27): el monitor compacto devuelve `respuesta` (texto final del hijo, truncado y redactado) cuando el hijo ya cerró, y el banco suma R24-R28 + T09-T10 con los candados en 28/28." |
| [docs/bitacora_cline/44_p1_p2_p3_lock_git_bin_finops.md](docs/bitacora_cline/44_p1_p2_p3_lock_git_bin_finops.md) | Cierre de P1, P2 (git por ruta) y P3 (FinOps degradado) | Cierra P1 (limite de 500 lineas), P2 (git por ruta) y P3 (FinOps degradado) con pruebas en tmp_path; sin commit por la politica de ramas en revision. |
| [docs/bitacora_cline/47_skills_500_runbook.md](docs/bitacora_cline/47_skills_500_runbook.md) | Revisión de los 8 SKILL.md, sello y límite de 500 líneas | Dictamen rol por rol de los 8 SKILL.md con correcciones aplicadas y selladas, reparto de autoridad SkillOpt/Jeremy, ubicación del runbook de usuario y arreglo del límite de 500 líneas del despacho. |
| [docs/bitacora_cline/48_despliegue_ambiente.md](docs/bitacora_cline/48_despliegue_ambiente.md) | Bootstrap de ambiente nuevo y autoApprove del MCP | Se añade `src/core/despliegue_ambiente.py` (check/aplicar idempotente del intérprete y de la entrada MCP `ecosistema-despacho`) y `autoApprove` con `despachar_y_esperar`; pruebas en tmp_path. |
| [docs/bitacora_cline/49_runbook_despliegue_mcp.md](docs/bitacora_cline/49_runbook_despliegue_mcp.md) | Runbook del usuario: despliegue y despacho por MCP | Se añade la sección de despliegue en un ambiente nuevo (nueve pasos y fail-closed) y se deja la tool MCP como vía preferida de despacho, con la CLI como respaldo. |

### auditoria

| Documento | Tema | Resumen |
| :--- | :--- | :--- |
| [docs/auditorias/2026-12-14_auditoria_integral.md](docs/auditorias/2026-12-14_auditoria_integral.md) | Auditoria integral del ecosistema (2026-12-14) | Auditoria de arquitectura, enrutamiento, delegacion, costos, seguridad, QA y documentacion; hallazgos H-1..H-17. |
| [src/core/docs/DICTAMEN_ENRUTAMIENTO_session_1796589024471_3iomt.md](src/core/docs/DICTAMEN_ENRUTAMIENTO_session_1796589024471_3iomt.md) | Dictamen: enrutamiento y delegacion | Auditoria de una sesion que rompio la separacion de responsabilidades (SSOT y SKILL.md editados por el orquestador). |

### propuesta

| Documento | Tema | Resumen |
| :--- | :--- | :--- |
| [src/core/docs/PROMPT_INVESTIGACION_MULTIPLEXER.md](src/core/docs/PROMPT_INVESTIGACION_MULTIPLEXER.md) | Prompt: investigacion del multiplexer optimo | Prompt autocontenido para un modelo mayor que investigue el multiplexer optimo (propuesta superada). |

## Excluidos de la ficha

| Documento | Motivo |
| :--- | :--- |
| `.cline/skills/agy-antigravity/SKILL.md` | frontmatter propio de la herramienta Cline (name == carpeta) |
| `.cline/skills/auditoria-secretos/SKILL.md` | frontmatter propio de la herramienta Cline (name == carpeta) |
| `.cline/skills/bionic-local/SKILL.md` | frontmatter propio de la herramienta Cline (name == carpeta) |
| `.cline/skills/cline-cli/SKILL.md` | frontmatter propio de la herramienta Cline (name == carpeta) |
| `.cline/skills/openrouter/SKILL.md` | frontmatter propio de la herramienta Cline (name == carpeta) |
| `.cline/skills/python-pytest-ruff/SKILL.md` | frontmatter propio de la herramienta Cline (name == carpeta) |
| `.cline/skills/sqlite/SKILL.md` | frontmatter propio de la herramienta Cline (name == carpeta) |
| `INDICE.md` | generado por src.core.gen_indice_docs; no se edita a mano |
| `README.md` | punto de entrada del repositorio; la tarea 20 indica no tocarlo |
| `shared/RADAR_TECNOLOGICO.md` | tabla editada y leida por la etapa 4 del radar (artefacto derivado) |
| `shared/REGISTRO_ROLES.md` | generado por src.core.gen_registro_roles (paridad exacta en test_paridad_roles_modelos) |
| `shared/skillopt/propuestas/20261216_0034_programador/SKILL.propuesto.md` | propuesta SkillOpt de SKILL.md (system prompt propuesto, sin ficha YAML) |
| `shared/skillopt/propuestas/20261223_1740_arquitecto-ecosistema/SKILL.propuesto.md` | propuesta SkillOpt de SKILL.md (system prompt propuesto, sin ficha YAML) |
| `shared/skillopt/propuestas/20261229_0100_arquitecto-ecosistema/SKILL.propuesto.md` | propuesta SkillOpt de SKILL.md (system prompt propuesto, sin ficha YAML) |
| `shared/skillopt/propuestas/20261229_0101_despachador/SKILL.propuesto.md` | propuesta SkillOpt de SKILL.md (system prompt propuesto, sin ficha YAML) |
| `shared/skillopt/propuestas/20261229_0102_programador/SKILL.propuesto.md` | propuesta SkillOpt de SKILL.md (system prompt propuesto, sin ficha YAML) |
| `src/skills/admin-genealogia/SKILL.md` | system prompt del rol (src.core.delegacion) |
| `src/skills/arquitecto-ecosistema/SKILL.md` | system prompt del rol (src.core.delegacion) |
| `src/skills/consulta-genealogia/ESPECIFICACION_DATOS.md` | leido como texto por test_config_ssot (candado genealogico) |
| `src/skills/consulta-genealogia/OPERACIONES.md` | leido como texto por test_config_ssot (candado genealogico) |
| `src/skills/consulta-genealogia/SKILL.md` | system prompt del rol; test_delegacion verifica su contenido embebido |
| `src/skills/control-costos/SKILL.md` | system prompt del rol (src.core.delegacion) |
| `src/skills/despachador/SKILL.md` | system prompt del rol (src.core.delegacion) |
| `src/skills/documentador/SKILL.md` | system prompt del rol (src.core.delegacion) |
| `src/skills/investigador-genealogia/SKILL.md` | system prompt del rol (src.core.delegacion) |
| `src/skills/investigador-ia/SKILL.md` | system prompt del rol (src.core.delegacion) |
| `src/skills/programador/SKILL.md` | system prompt del rol (src.core.delegacion) |
| `src/systems/genealogia/GUARDRAILS.md` | leido como texto por test_config_ssot (candado genealogico) |
| `src/systems/radar/SKILL_evaluar_herramienta_ia.md` | la etapa 1 del radar lo carga como prompt del modelo (cargar_skill) |
| `src/systems/radar/reportes/2026-11-22_clai2_bleeding.md` | reporte generado por la etapa 2 del radar |
| `src/systems/radar/reportes/2026-11-22_langgraph-prebuilt==1.1.3.md` | reporte generado por la etapa 2 del radar |
| `src/systems/radar/reportes/2026-11-22_langgraph==1.2.23.md` | reporte generado por la etapa 2 del radar |
| `src/systems/radar/reportes/2026-11-22_langgraph==1.2.24.md` | reporte generado por la etapa 2 del radar |
| `src/systems/radar/reportes/2026-11-22_test_item.md` | reporte generado por la etapa 2 del radar |
| `src/systems/radar/reportes/2026-11-22_v2.70.0_(2026-11-17).md` | reporte generado por la etapa 2 del radar |
| `src/systems/radar/reportes/2026-11-22_v2.71.0_(2026-11-18).md` | reporte generado por la etapa 2 del radar |
| `src/systems/radar/reportes/2026-11-23_test_item.md` | reporte generado por la etapa 2 del radar |
