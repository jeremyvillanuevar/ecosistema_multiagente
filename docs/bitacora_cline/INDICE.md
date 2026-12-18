---
tipo: referencia
estado: vigente
fecha: 2026-12-14
tema: Indice de bitacoras de Cline
resumen: Indice manual de las bitacoras de encargos en docs/bitacora_cline (se mantiene a mano).
---

# Índice de bitácoras de Cline

- `09_revisor_agy_y_reglas.md` — Bitácora — Encargo 09 (S2.5): revisor con agy (script + auditoría de diff) y reglas del flujo autónomo (Etapa 1)
- `10_piloto_robustez_etapa4.md` — Bitácora — Encargo 10 (S2.6): piloto del flujo autónomo — robustez de la etapa 4 del radar
- `11_skills_especialista.md` — Bitácora — Encargo 11 (S2.7): skills cortos de especialista (uno por tecnología)
- `12_roles_skills_delegacion.md` — Bitácora — Encargo 12 (S2.8): nombres de rol aprobados, varias skills por rol, delegación como camino normal y guarda de push
- `13_humo_delegacion.md` — Bitácora — Encargo 13 (S2.9): índice de bitácoras y prueba de humo del camino de delegación
- `14_renombre_ssot_preset.md` — Bitácora — Encargo 14 (S2.10): renombre de roles en el SSOT, fusión del auditor y paso al preset
- `15_aislamiento_hijo_gitignore_textos.md` — Bitácora — Encargo 15 (S2.11): aislamiento del hijo (directorio de trabajo explícito), .gitignore de radar_* y textos del sello
- `16_radar_etapa1_deepseek.md` — Bitácora — Encargo 16 (S2.12): etapa 1 del radar sale de Bionic y pasa a DeepSeek V4.1 Flash (OpenRouter), tope compartido y salida con error
- `17_radar_json_y_notificador.md` — Bitácora — Encargo 17 (S2.13): curador que sí devuelve JSON (razonamiento apagado), notificador solo con relevantes y renombre neutro de la etapa 1
- `18_notificador_sin_duplicados.md` — Bitácora — Encargo 18 (S2.14): notificador sin duplicados (columna `notificado`) y analista sin razonamiento
- `19_gates_seguridad.md` — Bitácora — Encargo 19 (S2.15): compuertas de seguridad (audit_secrets con exit 1, CI en semana2, allowlist en clientes, `--force`)
- `20_indice_documentos.md` — Bitácora — Encargo 20 (S2.16): índice de documentos (fichas, `gen_indice_docs --check` en CI y push, auditoría movida a docs/auditorias)
- `21_documentacion_vigente.md` — Bitácora — Encargo 21 (S2.17): documentación vigente (protocolos operativos reales, estado S2.11-S2.17, documentos superados y sin `H:\` ni herramientas inexistentes)
- `22_banco_evaluacion_juez.md` — Bitácora — Encargo 22 (S2.18): banco de evaluación con juez (ruteo determinista 17/20, juez Haiku sobre clon desechable y tope de costo)
- `22b_banco_evaluacion_captura.md` — Bitácora — Encargo 22b (S2.18b): captura de la salida del despacho (`--detach`/`--monitor`), estados `sin_respuesta` y `timeout` sin juez ni puntaje falso
- `22c_banco_evaluacion_falso_timeout.md` — Bitácora — Encargo 22c (S2.18c): la vigilancia se ancla en el `done` del archivo, no en `completado`; `procedencia_rechazada` ya no produce un falso timeout
- `23_bloque_b_ruteo.md` — Bitácora — Encargo 23 (S2.19): Bloque B del ruteo (H-3): ejemplos de intención en el SSOT, prueba blindada de las 20 consultas reales y fallback visible en `--auto` (20/20, 1 acierto por fallback)
- `24_procedencia_run_result.md` — Bitácora — Encargo 24 (S2.20): procedencia real del modelo desde `run_result.model` (fin del `UNKNOWN`), estado `completado_no_verificado` y corrección de la bitácora 23
- `24b_tope_costo_finops.md` — Bitácora — Encargo 24b (S2.21): tope de costo ejecutable por despacho y por flujo (vigilante, `detenido_por_tope`) y reporte FinOps unificado de agentes + `finops_log`
- `25_retencion_logs.md` — Bitácora — Encargo 25 (E3): retención de logs (H-12) — rotación segura del log de la aplicación, retención opt-in de `deleg_*` y backups `.log.N` en seco por defecto, sin tocar ledgers `.jsonl`, `logs/evals/` ni despachos en curso
- `26_costos_falsos_iteraciones.md` — Bitácora — Encargo 26 (E4): costos falsos fuera de la base real (guardia de pytest), límite de iteraciones ejecutable y tope de flujo por CLI
- `27_sesion_raiz_y_topes_por_rol.md` — Bitácora — Encargo 27 (S2.22): lanzador de sesión raíz (topología A) por el camino del `--detach`, monitor de espera larga, topes por rol y procedencia `no_verificado_por_corte`
- `28_bloque_d_gobernanza.md` — Bitácora — Encargo 28b (S2.23): Bloque D (H-7/H-9/H-10): estado y backlog vivos, `procedencia_rechazada` como fallo duro con alerta local y rc 5, `log_execution` sin valores crudos y puntero cruzado de reglas
- `29_esperas_baratas_y_push_desacoplado.md` — Bitácora — Encargo 29 (S2.24): esperas baratas (`--monitor --compacto`, una línea JSON), push desacoplado con archivo de estado (`-Desacoplado`/`-Estado`), FinOps por sesión, rotación de log sin ruido y casos R21-R23/T06-T08 del banco (23/23 de ruteo)
- `30_bloque_e1_delegacion.md` — Bitácora — Encargo 30b (S2.25): Bloque E1a: `delegacion.py` (1747 lineas) se parte en `roles_repo` (catalogo de roles y comando del hijo), `ledger` (idempotencia y alertas) y `eventos` (salida JSONL y rutas hermanas), como refactor puro con pytest 604 passed, 1 skipped antes y despues
- `31_bloque_e2_registro_modelos.md` — Bitácora — Encargo 31c (S2.26): Bloque E2 (H-13): el SSOT es el único registro canónico de modelos — `catalogo_tiers()` deriva los tiers del bloque `_tiers`, `config_modelos.json` se borra y 5 pruebas de paridad (allowlist, precios del radar y valores efectivos fijados) cierran el bloque
- `32_compacto_respuesta_y_banco.md` — Bitácora — Encargo 32 (S2.27): el monitor compacto devuelve `respuesta` (texto final del hijo, último `run_result.text`, truncado a 1200 caracteres y redactado) cuando el hijo ya cerró, y el banco suma R24-R28 + T09-T10 con los candados en 28/28
- `33_higiene_estructural.md` — Bitácora — Encargo 33 (S2.28): higiene estructural — convención única de pruebas en `src/**/test_*.py` con `qa_verificador` sin rutas fijas (E4/H-16), nombres que no mienten (`llamar_llm_seguro` con alias deprecado, skill de auditoría de secretos en `.cline/skills/auditoria-secretos/`, `radar_pycache/` fuera y en `.gitignore`) y código muerto borrado (`ACCIONES_SISTEMA`, `config_app`, `broadcast_mensaje`, `enviar_mensaje_agente`, `delegar_tarea_run_task` y los fixtures `dummy`)
- `34_c3_finops_y_purga.md` — Bitácora — Encargo 34b (S2.29): C3 (H-6) y purga de despachos sin cierre (H-12) — el cierre espeja el costo real del despacho en `finops_log` (`sistema='agentes'`, candado `finops_claves`, fail-soft) sin doble conteo en el reporte, y la retención purga grupos sin cierre con más de 7 días y sin proceso vivo (`--solo-sin-cierre`, seco por defecto)
- 35_ci_guardia_y_archivo_despachos.md — Bitácora — Encargo 35b (S2.29b): CI en verde (guardia de la base real determinista en CI) y archivo automático de despachos por versión (secciones por versión, celda Corridas y backfill único de los 8 grupos del 6-dic)
- `35c_lecciones_purga.md` — Bitácora — Encargo 35c (S2.29c): lecciones semánticas antes de la purga (un párrafo por versión con LLM, tope US$ 0,02 y fail-closed, genealogía fuera, idempotencia por claves) y corrección del backfill del 6-dic (de S2.11 a la etapa anterior MVP)
- `36_buzon_ordenes.md` — Bitácora — Encargo 36b (S2.30, parte 1): núcleo del buzón de órdenes — cola SQLite idempotente (clave e `update_id`), CLI `encolar`/`iniciar`/`detener`/`estado`, despacho por `lanzar_agente_rol` con tope por orden (US$ 0,05) y diario (US$ 0,25), lock de PID, `--simulado` de costo cero y fail-closed de profundidad
- `36_buzon_ordenes.md` — Bitácora — Encargo 36c (S2.30, parte 2): Telegram por long polling sin webhook (allowlist del chat, descarte del backlog e idempotencia por `update_id`), respuestas por el bot (acuse y resultado, genealogía fuera) y autoarranque en el Programador de tareas sin privilegios
- `36_buzon_ordenes.md` — Bitácora — Encargo 36f (S2.30b): el buzón carga el `.env` de la raíz por sí mismo (perezoso, una sola vez, `override=False`, con apagador para las pruebas) y un despacho fallido se cierra como `error` con la causa real en vez de «sigue en curso»

- `36g_llaves_por_proposito.md` — Bitácora — Encargo 36g (S2.31): llaves de OpenRouter por propósito (perfil de Cline por propósito con `--config`, variable heredable `ECOSISTEMA_PROPOSITO_LLAVE`, fail-closed sin llave, juez y evals con la llave de pruebas y FinOps que sigue sumando todas las llaves)
- `36i_buzon_fallback_y_respuestas.md` — Bitácora — Encargo 36i (S2.32): el buzón despacha al arquitecto cuando el enrutador empata (marca de fallback y `detalle`), responde con el texto completo del hijo partido en mensajes de ≤3900 y no lanza `asistente-escritorio`; el ruteo ignora el ruido conversacional. Continuación 36j: índice de documentos en verde (resumen de la ficha de estado acortado) y reordenamiento del backlog pedido por Jeremy (SkillOpt primero con las lecciones revisadas como entrada, `BACKLOG-AUTOCORREGIBLE` al final)
- `36l_skillopt.md` — Bitácora — Encargo 36l (S2.33): registro de lecciones revisadas (JSONL), SkillOpt (`proponer`/`aplicar`/`listar`) evaluado en clones con aprobación Jeremy/Nexo y juez `agy` con calibración Haiku
- `36p_f1_mismatch_aviso.md` — Bitácora — Encargo 36p (S2.34): F1, aviso a Telegram por MISMATCH de modelo, corte en todas las vías, aislamiento del log en pytest y evidencia de consulta-genealogia
- `36q_iter_raiz.md` — Bitácora — Encargo 36q (S2.35): ITER-RAIZ, monitor desacoplado (`--desacoplado`/`--estado`), cierre parcial útil al cortar, propuesta de skill para `arquitecto-ecosistema` (sin aplicar) y pruebas con dobles
- `36r_f5_f6_por_rol_precios.md` — Bitácora — Encargo 36r (S2.36): F5-F6, `por_rol` para los 8 roles con prueba de paridad, módulo `src/core/precios_ssot.py` (lector/validador de `_precios_modelos` y pico/valle `deepseek-flash`) y pruebas con dobles
- `36t_f2_barrera_hook.md` — Bitácora — Encargo 36t (S2.37): F2-BARRERA, hook oficial `PreToolUse.py` fail-closed (`barrera_comandos.py`), estado `detenido_por_barrera`, prueba real en clon (US$0.00025) y pruebas con dobles
- `36u_f3_evals_modelo_rol.md` — Bitácora — Encargo 36u (S2.38): F3, evals por modelo en clon (`--ids`, `--modelo-rol`, `--etiqueta`) y comparador Markdown (`comparar_modelos.py`) con pruebas herméticas
- `36v_backlog_autocorregible_menores_heredados.md` — Bitácora — Encargo 36v (S2.39): revisión local de `BACKLOG.md` solo propuestas (`backlog_revision.py`, sin agenda automática), diagnóstico `MENORES` (`docs/propuesta_menores.md`) y propuesta `HEREDADOS`
- `36w_s240_retiro_asistente_skillopt_heredados.md` — Bitácora — Encargo 36w (S2.40): retiro de `asistente-escritorio` (SSOT sellado por arquitecto despachado y limpieza de `ejecutor_bionic`/configs/tests/docs), rechazo SkillOpt `20261216_0034_programador` y cierre `HEREDADOS`
- `36x_s241_retiro_tiers.md` — Bitácora — Encargo 36x (S2.41): retiro del bloque muerto `_tiers` del SSOT (sellado por `arquitecto-ecosistema`), retiro de `catalogo_tiers()` y `tier=` en `RouterLLM.call` (exige `model`, fail-closed), `precios_ssot` solo sobre `roles`, pruebas y documentación S2.41
- `38a_s244_modo_nexo_fase1.md` — Bitácora — Encargo 38a (S2.44): Modo Nexo Fase 1 (F1a–F1e): contrato permanente del arquitecto y `.clinerules`, memoria persistente versionada (`AGENTS.md`, `.cline/rules/00-memoria.md`, `docs/memoria/`), consolidador bajo demanda (`memoria_consolidador.py`), compuerta `memoria_check` en CI/push y evals deterministas de conducta (`conducta.py` + `casos_conducta.json`)
- `38b_s245_puente_memoria_skillopt.md` — Bitácora — Encargo 38b (S2.45): puente cierre de entregas (`memoria_consolidador.py` y `[CORRECCION]` en `docs/memoria/decisiones.md`) -> registro de lecciones SkillOpt (`shared/lecciones_revisadas.jsonl`) en estado `pendiente`, con `dry_run` estricto y pruebas unitarias herméticas

