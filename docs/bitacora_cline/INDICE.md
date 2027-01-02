---
tipo: referencia
estado: vigente
fecha: 2026-12-27
tema: Indice de bitacoras de Cline
resumen: Indice GENERADO de las bitacoras de encargos en docs/bitacora_cline; se regenera con `python -m src.core.gen_indice_bitacora`.
---

# Índice de bitácoras de Cline

> ARCHIVO GENERADO — NO EDITAR A MANO.
> Generado por `python -m src.core.gen_indice_bitacora`; verificar con `--check`.
> Regenerar tras añadir, renombrar o cerrar una bitácora: `python -m src.core.gen_indice_bitacora`.

Total: 79 bitácoras.

- `09_revisor_agy_y_reglas.md` — bitacora — Crea la auditoria de diff y la revision con agy, y deja las reglas del flujo autonomo (Etapa 1).
- `10_piloto_robustez_etapa4.md` — bitacora — Piloto del flujo autonomo: robustez de la etapa 4 del radar (compilador de propuestas).
- `11_skills_especialista.md` — bitacora — Seis skills cortos (uno por tecnologia) en .cline/skills con hechos verificados del repo.
- `12_roles_skills_delegacion.md` — bitacora — Nombres de rol aprobados, varias skills por rol, delegacion como camino normal y guarda de push.
- `13_humo_delegacion.md` — bitacora — Indice de bitacoras y prueba de humo del camino de delegacion.
- `14_renombre_ssot_preset.md` — bitacora — Renombre de roles en el SSOT, fusion del auditor y paso al preset de modelos.
- `15_aislamiento_hijo_gitignore_textos.md` — bitacora — Directorio de trabajo explicito del hijo, .gitignore de radar_* y textos del sello.
- `16_radar_etapa1_deepseek.md` — bitacora — La etapa 1 del radar pasa de Bionic a DeepSeek V4.1 Flash (OpenRouter), con tope compartido.
- `17_radar_json_y_notificador.md` — bitacora — Curador que devuelve JSON (razonamiento apagado), notificador solo con relevantes y renombre neutro.
- `18_notificador_sin_duplicados.md` — bitacora — Columna notificado en el notificador y analista sin razonamiento.
- `19_gates_seguridad.md` — bitacora — audit_secrets con exit real, CI en semana2, allowlist en clientes y --force en despachos.
- `20_indice_documentos.md` — bitacora — Fichas YAML para todo .md rastreado, INDICE.md generado sin modelo, --check en CI y push, y auditoria movida a docs/auditorias.
- `21_documentacion_vigente.md` — bitacora — Protocolos operativos reales (sin team_task ni CONTEXTO.md), estado S2.11-S2.17, documentos superados marcados y sin rutas de unidad a mano.
- `22_banco_evaluacion_juez.md` — bitacora — Banco a demanda: capa 1 de ruteo determinista (17/20 medido) y capa 2 con juez Haiku sobre clon desechable y tope de costo.
- `22b_banco_evaluacion_captura.md` — bitacora — El banco despacha con --detach/--monitor y captura texto, costo y cierre; sin respuesta o timeout no se juzgan ni puntúan.
- `22c_banco_evaluacion_falso_timeout.md` — bitacora — La vigilancia del banco se ancla en el archivo (done/run_result) y no en `completado`; el cierre procedencia_rechazada ya no produce un falso timeout de 600 s.
- `23_bloque_b_ruteo.md` — bitacora — Ejemplos de intención en el SSOT (programador, genealogía, arquitecto, documentador), prueba blindada de las 20 consultas reales y fallback visible en --auto: 20/20 con 1 fallback.
- `24_procedencia_run_result.md` — bitacora — El modelo se lee del run_result (primer nivel) y el cierre sin fuente queda como completado_no_verificado (anotado, nunca MATCH); se corrige la bitacora 23.
- `24b_tope_costo_finops.md` — bitacora — Tope de costo ejecutable por despacho y por flujo (vigilante, taskkill y estado detenido_por_tope) y reporte FinOps unificado de agentes + finops_log.
- `25_retencion_logs.md` — bitacora — Rotacion segura del log de la aplicacion y retencion opt-in de logs/ (deleg_* y backups .log.N) que nunca toca ledgers .jsonl, logs/evals/ ni despachos en curso; en seco por defecto.
- `26_costos_falsos_iteraciones.md` — bitacora — pytest ya no escribe en la base REAL (guardia en conftest.py + prueba guardiana), el limite de iteraciones es ejecutable (detenido_por_iteraciones) y --tope-flujo-usd sobreescribe el tope del flujo.
- `27_sesion_raiz_y_topes_por_rol.md` — bitacora — Lanzador oficial de la sesion raiz (topologia A) con sesion=raiz en meta/cierre/ledger, monitor de espera larga hasta 1200 s, topes por rol y procedencia no_verificado_por_corte.
- `28_bloque_d_gobernanza.md` — bitacora — Cierra el Bloque D (H-7/H-9/H-10): estado y backlog vivos, procedencia rechazada como fallo duro con alerta local, log_execution sin valores crudos y puntero cruzado de reglas.
- `29_esperas_baratas_y_push_desacoplado.md` — bitacora — S2.24 (encargo 29): monitor compacto de una linea, push desacoplado con archivo de estado, FinOps por sesion, log sin ruido y R21-R23/T06-T08 del banco (23/23 de ruteo).
- `30_bloque_e1_delegacion.md` — bitacora — "S2.25 (encargos 30b, 30c y 30d): refactor puro de delegacion.py (1747 -> 466 lineas) en siete modulos con fachada CLI; 604 -> 608 pruebas; revision del arquitecto y cierre en 30d."
- `31_bloque_e2_registro_modelos.md` — bitacora — "S2.26 (encargos 31b y 31c): fuera _prioridades y config_modelos.json; el guardrail deriva los tiers del SSOT (_tiers) y la paridad de allowlist/precios queda como candado."
- `32_compacto_respuesta_y_banco.md` — bitacora — "Encargo 32 (S2.27): el monitor compacto devuelve `respuesta` (texto final del hijo, truncado y redactado) cuando el hijo ya cerró, y el banco suma R24-R28 + T09-T10 con los candados en 28/28."
- `33_higiene_estructural.md` — bitacora — "Encargo 33 (S2.28): convención única de pruebas en src/**/test_*.py (E4/H-16), H-15 nombres que no mienten (llamar_llm_seguro con alias) y H-14 código muerto borrado."
- `34_c3_finops_y_purga.md` — bitacora — El cierre espeja el costo real del despacho en finops_log (sistema agentes, idempotente, fail-soft) sin doble conteo, y la retencion purga grupos sin cierre viejos y sin proceso vivo.
- `35_ci_guardia_y_archivo_despachos.md` — bitacora — Guardia de la base real determinista en CI y archivo automatico de despachos por version (docs/archivo_despachos.md, celda Corridas y backfill unico de 8 grupos del 6-dic).
- `35c_lecciones_purga.md` — bitacora — Paso semántico antes de purgar (un párrafo por versión con LLM, tope US$ 0,02, fail-closed), genealogía fuera, idempotencia por claves y backfill del 6-dic movido a la etapa anterior MVP.
- `36_buzon_ordenes.md` — bitacora — Parte 1 de S2.30: cola SQLite idempotente, CLI y despacho con topes. Parte 2: Telegram por long polling sin webhook, respuestas por el bot y autoarranque sin privilegios.
- `36g_llaves_por_proposito.md` — bitacora — Llaves de OpenRouter por proposito (diario y pruebas-juez): perfil de Cline por proposito, variable heredable, fail-closed sin llave, juez y evals con la llave de pruebas; FinOps suma todas.
- `36i_buzon_fallback_y_respuestas.md` — bitacora — El buzón despacha al arquitecto cuando el enrutador empata, responde con el texto completo del hijo partido en mensajes de 3900 y deja de lanzar asistente-escritorio.
- `36l_skillopt.md` — bitacora — Registro de lecciones revisadas en JSONL, ciclo SkillOpt (proponer, evaluar en clones, aplicar con aprobacion Jeremy/Nexo) y juez agy seleccionable con fallback y calibracion Haiku.
- `36p_f1_mismatch_aviso.md` — bitacora — Aviso fail-soft a Telegram ante procedencia_rechazada (sin secretos ni genealogia), corte en via sincrona y monitor compacto, aislamiento de logs en pytest y evidencia de pruebas.
- `36q_iter_raiz.md` — bitacora — Monitor --desacoplado/--estado en logs/deleg_<tag>.monitor.json, bloque parcial en cierres cortados (sin texto en consulta-genealogia), propuesta de skill y pruebas con dobles.
- `36r_f5_f6_por_rol_precios.md` — bitacora — por_rol explicito para los 8 roles con prueba de paridad y modulo src/core/precios_ssot.py para leer y validar _precios_modelos del SSOT.
- `36t_f2_barrera_hook.md` — bitacora — Hook PreToolUse.py fail-closed con barrera_comandos.py, cierre detenido_por_barrera, prueba real en clon y pruebas con dobles.
- `36u_f3_evals_modelo_rol.md` — bitacora — Opciones --ids/--modelo-rol/--etiqueta en ejecutar_evals (solo clon) y comparador comparar_modelos.py con tabla Markdown por rol y modelo.
- `36v_backlog_autocorregible_menores_heredados.md` — bitacora — Modulo stdlib src/core/backlog_revision.py (solo propuestas, lectura local, redaccion), diagnostico docs/propuesta_menores.md y registro de propuesta HEREDADOS en BACKLOG.md.
- `36w_s240_retiro_asistente_skillopt_heredados.md` — bitacora — Retiro de asistente-escritorio (SSOT sellado por arquitecto-ecosistema), limpieza de referencias y ejecutor_bionic, rechazo SkillOpt 20261216_0034_programador y cierre HEREDADOS.
- `36x_s241_retiro_tiers.md` — bitacora — Retiro del bloque muerto _tiers del SSOT por arquitecto-ecosistema (sello 173ae9d7), eliminacion de catalogo_tiers y tier= en RouterLLM.call (fail-closed), pruebas y docs S2.41.
- `36y_s242_regla_env_monitor_desacoplado.md` — bitacora — Regla .env en los 7 roles, RESTRICCION_ENV_TAREA idempotente en delegacion/sesion_raiz, alineacion al monitor desacoplado y pytest en segundo plano, y prueba en vivo OK.
- `38a_s244_modo_nexo_fase1.md` — bitacora — Implementacion del contrato Modo Nexo, memoria persistente versionada, consolidador bajo demanda, memoria_check en CI/push y evals deterministas de conducta.
- `38b_s245_puente_memoria_skillopt.md` — bitacora — Sincronizacion automatica en cierre de entregas desde docs/archivo_despachos.md y [CORRECCION] de docs/memoria/decisiones.md hacia shared/lecciones_revisadas.jsonl en estado pendiente.
- `38c_s246_fixes_prueba_desktop.md` — bitacora — Reglas raiz .clinerules (COR-008), ruta canonica ledgers y leer_ledger(), lock workspace, recuperacion muerte silenciosa sin fallback, --espera 18 y hora America/Lima.
- `39_salud_autodiagnostico.md` — bitacora — src/core/salud.py agrega en un solo veredicto los 6 chequeos existentes y la evidencia de logs/ (procedencia, alertas, idempotencia, muerte silenciosa, retencion), solo lectura, con --json y --check.
- `40_f1_us0_procedencia_declarativa_vs_verificada.md` — bitacora — Reporte de procedencia por rol que separa evidencia declarativa (origen forzado) de verificada (run_result/agent_event), campo evidencia en Procedencia y salud con la separacion.
- `41_f2_procedencia_sesion.md` — bitacora — Compuerta del paso 0 NEGATIVA medida: el payload del hook PreToolUse de Cline no trae el modelo ni el provider, asi que no se implemento el hook ni procedencia_sesion.py y F2 salta a F3.
- `42_f3_procedencia_openrouter.md` — bitacora — Compuerta del paso 0 positiva medida en vivo: el alias @preset/ejecutor-cohere-fp8 resuelve a deepseek/deepseek-v4.1-flash-1017 (Cohere, fp8); cliente inyectable, fail-closed y pruebas sin red.
- `43_matriz_roles.md` — bitacora — Decide quién escribe qué por rol en el SSOT, lo hace cumplir en el hook PreToolUse y en el enrutador, con pruebas positivas y negativas.
- `44_p1_p2_p3_lock_git_bin_finops.md` — bitacora — Cierra P1 (limite de 500 lineas), P2 (git por ruta) y P3 (FinOps degradado) con pruebas en tmp_path; sin commit por la politica de ramas en revision.
- `45_eventos_arbol_candado_api.md` — bitacora — Confirma con evidencia que el conversor legado esta roto y sin llamadores, propone el contrato de eventos con privacidad y disena el candado fail-closed por endpoint con topes duros. Nada de red.
- `46_skillopt_gobierno_ramas.md` — bitacora — SkillOpt se salta con ediciones manuales; se anade sello de procedencia y compuerta en CI, y se decide una rama por sesion con main como principal.
- `47_skills_500_runbook.md` — bitacora — Dictamen rol por rol de los 8 SKILL.md con correcciones aplicadas y selladas, reparto de autoridad SkillOpt/Jeremy, ubicación del runbook de usuario y arreglo del límite de 500 líneas del despacho.
- `48_despliegue_ambiente.md` — bitacora — Se añade `src/core/despliegue_ambiente.py` (check/aplicar idempotente del intérprete y de la entrada MCP `ecosistema-despacho`) y `autoApprove` con `despachar_y_esperar`; pruebas en tmp_path.
- `49_runbook_despliegue_mcp.md` — bitacora — Se añade la sección de despliegue en un ambiente nuevo (nueve pasos y fail-closed) y se deja la tool MCP como vía preferida de despacho, con la CLI como respaldo.
- `50_analisis_found.md` — bitacora — Analisis verificable del repo 0xBreadguy/found (MIT, Bun/TS/Svelte/MoonBit), contraste con el veredicto del 26-dic-2026 y patrones portables a Python.
- `51_a4_guard_nivel2_propuesta.md` — propuesta — Propuesta de diff para distinguir bloque Nivel 1 y prosa Nivel 2 en AGENTS.md y decisiones.md del workspace de genealogia sin tocar el SSOT en A4.
- `52_analisis_crewai.md` — bitacora — Analisis verificable de CrewAI (MIT, Python) frente al Ecosistema Multiagente: veredicto de no adopcion, patrones portables priorizados, ventajas propias y telemetria.
- `53_propuesta_patrones_validacion.md` — propuesta — Propuesta de siete mejoras (salida estructurada, contexto entre despachos, micro-flujos, memoria por rol, concurrencia, ADR-002 y agente jefe) enviada a validacion experta.
- `54_opinion_experto_patrones.md` — bitacora — Validacion de arquitecto-ecosistema sobre las propuestas inspiradas en CrewAI, con veredictos, riesgos y plan de implementacion.
- `55_hueco_fronteras_escritura_agy.md` — bitacora — El rol viaja siempre en el entorno del hijo (agy y cline) y el --settings de agy deja de conceder write_file(.) para derivar allow/deny literales del SSOT por rol, con pruebas.
- `56_hooks_agy_barrera.md` — bitacora — agy pasa por la barrera F2 via .agents/hooks.json (PreToolUse) y recibe el contexto de workspace via SessionStart; default-deny por rol, ruff check permitido y pre-chequeo fail-closed.
- `57_guardrails_salida.md` — bitacora — Punto 1 del plan ADR-002; cuatro modulos sin dependencias nuevas que separan lo declarado por el agente de lo verificado por Python (git diff, ruff, pytest, MD5), con reintento acotado.
- `58_contexto_despachos.md` — bitacora — Implementacion de src/core/contexto_despachos.py (biblioteca + CLI offline) con redaccion B9, topes duros, barrera de genealogia y delimitadores con nonce B6.
- `59_planificador_flujo.md` — bitacora — Implementacion de src/core/flujo.py (planificador read-only, compuerta determinista, pasos en serie, topes) con guard de agy y buzon /flujo opt-in.
- `60_agy_por_defecto_overrides_y_tiers.md` — bitacora — Paso 1 (bloqueo de overrides a Cline/OpenRouter y traza por intento) y Paso 2 (tiers low/mid/high, cascada por tier, grupo_cuota Gemini y corte de seguridad sin fallback).
- `61_utc5_finops_mes_lima.md` — bitacora — tiempo_lima.py normaliza los tres formatos de finops_log; consultas mensuales y escrituras en hora de Lima; pruebas de limites con reloj fijo.
- `62_utc5_logs_retencion_datetime.md` — bitacora — LimaFormatter en logging_config, --ahora de retencion en medianoche Lima, reemplazo de datetime.now() restantes en core/evals/pruebas y propuesta para PreToolUse.py.
- `63_utc5_powershell_lima.md` — bitacora — Helper comun scripts/tiempo_lima.ps1 (Get-AhoraLima, Get-AhoraLimaIso con fallback UTC-5), migracion de scripts/*.ps1 a hora de Lima y Stopwatch, y pruebas con PowerShell.
- `64_utc5_prueba_estatica.md` — bitacora — Prueba estatica AST y PowerShell en src/core/test_tiempo_estatico.py contra fechas fuera de Lima, con allowlist minima para PreToolUse.py (linea 56) y casos en memoria.
- `65_utc5_duplicados_zona_lima.md` — bitacora — Centraliza ZONA_LIMA en 5 modulos core, formatea mensajes visibles de breaker/MCP en hora de Lima, registra correccion 3 detenida y propone seccion para RUNBOOK_USUARIO.md.
- `66_agy_por_defecto_pasos3_4.md` — bitacora — Documenta cierres UTC-5 (17166b2), clasificacion de fallos en cascada (d8c55ef) y agy supervisado con Nivel 2 y allowlist MCP (de28dad).
- `67_agy_por_defecto_pasos5_6.md` — bitacora — Documenta pasos 5a (acdc980), 5b (e569119) y 6 (f42e93b) de agy por defecto, diagnostico de base_inexistente, enmienda de tiers (a6a69aa), cierre del ADR (400b2ea) y pendientes.
- `68_consejo_investigacion.md` — bitacora — Implementa consejo_buscador, consejo_investigacion, annotations en guardrails_llm, delegacion en flujo.py, /consejo opt-in en buzon_ordenes y pruebas sin red.
- `144_b144_parche_sin_rclone_y_reporte_local.md` — bitacora — El paso de gobierno del parche deja de depender de rclone (modo montaje) y el reporte de diferencias se escribe fuera de Drive cuando la raiz esta dentro del montaje.
- `145_mcp_evidencia_y_agy_path.md` — bitacora — El despacho sincrono (MCP) deja su evidencia en `logs/` como `--detach` y el resumen recupera `respuesta` y `ruta_cierre`; agy se resuelve igual en el script y en el despliegue, con PATH idempotente.
