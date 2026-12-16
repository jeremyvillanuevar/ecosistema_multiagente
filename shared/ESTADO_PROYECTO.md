---
tipo: referencia
estado: vigente
fecha: 2026-12-16
tema: Estado del proyecto
resumen: Estado al 16-dic-2026: MVP en main, roadmap S2.11-S2.38 (F3 evals por modelo y comparador listos; corrida real pendiente) y bloques A-E cerrados.

---

# Estado del Proyecto - Ecosistema Multiagente (14/12/2026)

## Estado General
- **Capa 0 (Núcleo):** Operativa (`ecosistema.db`, `ejecutor_bionic.py`, Skills).
- **Sistema 1 (Fábrica Python):** Operativo.
- **Sistema 3 (Radar IA):** Validado en vivo (Telegram OK, tests 5/5, ruff OK).
- **Sistema 2 (Genealogía):** Etapa 3 implementada (SSOT de rutas por variable de entorno `.env` -> `GENEALOGIA_ROOT`, Guardrails estrictos, Bloqueo G2).
- **Incidentes:** Resolución de Timeout CPU y Bug de Modelo en Bionic.

## Roadmap
| Tarea | Estado | Evidencia |
| :--- | :--- | :--- |
| Configurar Admin | Finalizado | `SKILL.md` verificado |
| QA Transversal | Finalizado | `qa_verificador.py` exitoso |
| Genealogía 3 | Finalizado | SSOT por `.env` (`GENEALOGIA_ROOT`), Guardrails, Diagnóstico OK |
| Cortacircuito de despacho | Finalizado | Anti-spawn-storm: `delegacion.py` (depth + guardrail TERMINAL), `.clinerules` (vía forzada + trigger estrecho), tests en `test_delegacion.py` |
| Hardening de entorno/IO | Finalizado | SSOT venv = `.venv/` (migrado desde `local/`); UTF-8 en E/S: `src/core/consola.py` (`habilitar_utf8`) + `logging_config` (FileHandler UTF-8) + `entorno_hijo` (`PYTHONUTF8`). Elimina `UnicodeEncodeError` cp1252 al imprimir JSON de despacho |
| Robustez de despacho (timeout) | Finalizado | Idempotencia *record-on-success* + modo `--detach` (bounded-wait) en `delegacion.py`; tests en `test_delegacion.py`; dictamen en `docs/ARQUITECTURA_CIRCUITO_DELEGACION.md` §9 |
| MVP (etapa anterior a S2.11) | Finalizado | 8 despachos del 6-dic (anteriores al primer cierre S2.x) archivados en su etapa real (`docs/archivo_despachos.md#mvp`) | Corridas: 8 · US$1.0898 · ver docs/archivo_despachos.md#mvp |

### Semana 2 (S2.11 – S2.38)


| Tarea | Estado | Evidencia | Corridas |
| :--- | :--- | :--- | :--- |
| S2.11 Reanudación y aislamiento del hijo | Finalizado | Directorio de trabajo explícito del hijo, `.gitignore` de `radar_*` y textos del sello (`docs/bitacora_cline/15_aislamiento_hijo_gitignore_textos.md`) | Corridas: 0 · US$0.0000 · ver docs/archivo_despachos.md#s2-11 |
| S2.12 Radar etapa 1 en DeepSeek | Finalizado | Etapa 1 vía el preset de OpenRouter (DeepSeek V4.1 Flash) con tope compartido (`docs/bitacora_cline/16_radar_etapa1_deepseek.md`) | Corridas: 0 · US$0.0000 · ver docs/archivo_despachos.md#s2-12 |
| S2.13 Curador JSON y notificador | Finalizado | Curador sin razonamiento con JSON legible; notificador solo con relevantes (`docs/bitacora_cline/17_radar_json_y_notificador.md`) | Corridas: 0 · US$0.0000 · ver docs/archivo_despachos.md#s2-13 |
| S2.14 Notificador sin duplicados | Finalizado | Columna `notificado` en el notificador y analista sin razonamiento (`docs/bitacora_cline/18_notificador_sin_duplicados.md`) | Corridas: 0 · US$0.0000 · ver docs/archivo_despachos.md#s2-14 |
| S2.15 Compuertas de seguridad (Bloque A) | Finalizado | `audit_secrets` con exit 1, CI también en `semana2`, push con pytest/ruff, allowlist en clientes y `--force` que solo salta el aviso de despacho reciente (`docs/bitacora_cline/19_gates_seguridad.md`) | Corridas: 0 · US$0.0000 · ver docs/archivo_despachos.md#s2-15 |
| S2.16 Índice de documentos | Finalizado | Fichas YAML, `gen_indice_docs` y el informe movido a `docs/auditorias/` (`docs/bitacora_cline/20_indice_documentos.md`) | Corridas: 0 · US$0.0000 · ver docs/archivo_despachos.md#s2-16 |
| S2.17 Documentación vigente | Finalizado | Protocolos operativos reales, estado S2.11-S2.17, documentos superados marcados y sin rutas de unidad ni herramientas inexistentes (`docs/bitacora_cline/21_documentacion_vigente.md`) | Corridas: 0 · US$0.0000 · ver docs/archivo_despachos.md#s2-17 |
| S2.18 Banco de evaluación con juez | Finalizado | Ruteo determinista, juez Haiku sobre clon desechable y tope de costo; captura de salida y estados `sin_respuesta`/`timeout` sin puntaje falso (`docs/bitacora_cline/22_banco_evaluacion_juez.md`, `docs/bitacora_cline/22b_banco_evaluacion_captura.md`, `docs/bitacora_cline/22c_banco_evaluacion_falso_timeout.md`) | Corridas: 0 · US$0.0000 · ver docs/archivo_despachos.md#s2-18 |
| S2.19 Bloque B del ruteo (H-3) | Finalizado | Ejemplos de intención en el SSOT, prueba blindada de las 20 consultas reales y fallback visible en `--auto` (20/20) (`docs/bitacora_cline/23_bloque_b_ruteo.md`) | Corridas: 0 · US$0.0000 · ver docs/archivo_despachos.md#s2-19 |
| S2.20 Procedencia real desde `run_result.model` | Finalizado | Fin del `UNKNOWN` en la forma actual de la salida, estado `completado_no_verificado` y corrección de la bitácora 23 (`docs/bitacora_cline/24_procedencia_run_result.md`) | Corridas: 0 · US$0.0000 · ver docs/archivo_despachos.md#s2-20 |
| S2.21 Tope de costo ejecutable y reporte FinOps unificado | Finalizado | Vigilante del tope por despacho y por flujo (`detenido_por_tope`) y una sola vista de agentes + `finops_log` (`docs/bitacora_cline/24b_tope_costo_finops.md`) | Corridas: 0 · US$0.0000 · ver docs/archivo_despachos.md#s2-21 |
| S2.22 Lanzador de sesión raíz, monitor de espera larga y topes por rol | Finalizado | Topología A por el camino del `--detach`, monitor de espera larga, topes `por_rol` y procedencia `no_verificado_por_corte` (`docs/bitacora_cline/27_sesion_raiz_y_topes_por_rol.md`) | Corridas: 0 · US$0.0000 · ver docs/archivo_despachos.md#s2-22 |
| E3 Retención de logs (H-12) | Finalizado | Rotación segura del log de la aplicación, retención opt-in de `deleg_*` y backups `.log.N` en seco por defecto (`docs/bitacora_cline/25_retencion_logs.md`) | |
| E4 Costos falsos fuera de la base real, límite de iteraciones y tope de flujo por CLI | Finalizado | Guardia de pytest contra costos inventados, `max_iteraciones_por_despacho` ejecutable y tope de flujo sobreescribible desde la CLI (`docs/bitacora_cline/26_costos_falsos_iteraciones.md`) | |
| S2.23 Bloque D (gobernanza y documentación) | Finalizado | Estado y backlog vivos, `procedencia_rechazada` como fallo duro con alerta local, `log_execution` sin valores crudos y puntero cruzado de reglas (`docs/bitacora_cline/28_bloque_d_gobernanza.md`) | Corridas: 0 · US$0.0000 · ver docs/archivo_despachos.md#s2-23 |
| S2.24 Esperas baratas, push desacoplado, FinOps por sesión, log sin ruido y 3 casos de banco | Finalizado | `--monitor --compacto` (una línea JSON), `scripts/push_semana2.ps1 -Desacoplado`/`-Estado` con estado por fase, bloque «Por sesión» en `presupuesto reporte`, rotación de log sin AVISOS por `WinError 32` y banco con R21-R23 + T06-T08 (23/23 de ruteo) (`docs/bitacora_cline/29_esperas_baratas_y_push_desacoplado.md`) | Corridas: 0 · US$0.0000 · ver docs/archivo_despachos.md#s2-24 |
| S2.25 Bloque E1: `delegacion.py` partido en módulos con fachada CLI | Finalizado | `roles_repo` + `ledger` + `eventos` (E1a) y `cortacircuito` + `cierre` + `monitor` + `runner` con `delegacion.py` como fachada CLI (E1b), sin cambios de comportamiento (`docs/bitacora_cline/30_bloque_e1_delegacion.md`) | Corridas: 0 · US$0.0000 · ver docs/archivo_despachos.md#s2-25 |
| S2.26 Bloque E2: un solo registro de modelos | Finalizado | SSOT único (fuera `_prioridades`, bloque `_tiers` canónico), el guardrail deriva los tiers del SSOT, `config_modelos.json` eliminado y paridad de allowlist/precios como candado (`docs/bitacora_cline/31_bloque_e2_registro_modelos.md`) | Corridas: 0 · US$0.0000 · ver docs/archivo_despachos.md#s2-26 |
| S2.27 Texto final en el monitor compacto y 7 casos de banco | Finalizado | `--monitor --compacto` devuelve `respuesta` (texto final del hijo, truncado a 1200 caracteres y redactado) cuando el hijo ya cerró; banco con R24-R28 + T09-T10 y candados de ruteo en 28 (`docs/bitacora_cline/32_compacto_respuesta_y_banco.md`) | Corridas: 0 · US$0.0000 · ver docs/archivo_despachos.md#s2-27 |
| S2.28 Higiene estructural (E4/H-16, H-14, H-15) | Finalizado | Convención única de pruebas en `src/**/test_*.py`, `qa_verificador` sin rutas fijas, `llamar_llm_seguro` con alias deprecado `llamar_bionic_seguro`, skill de auditoría de secretos en `.cline/skills/auditoria-secretos/` y código muerto borrado (`ACCIONES_SISTEMA`, `config_app`, proxies vacíos, fixtures `dummy`) (`docs/bitacora_cline/33_higiene_estructural.md`) | Corridas: 0 · US$0.0000 · ver docs/archivo_despachos.md#s2-28 |
| S2.29 Costos de agentes en `finops_log` (C3) y purga segura de despachos sin cierre | Finalizado | El cierre espeja el costo real en `finops_log` (`sistema='agentes'`, candado `finops_claves`, fail-soft, sin doble conteo en el reporte) y la retención purga grupos sin cierre con más de 7 días y sin proceso vivo (`--solo-sin-cierre`, seco por defecto) (`docs/bitacora_cline/34_c3_finops_y_purga.md`) — actualizado 2026-12-15; S2.29b: CI en verde (guardia de la base real determinista en CI) y archivo automático de despachos por versión con backfill único (`docs/archivo_despachos.md`, `docs/bitacora_cline/35_ci_guardia_y_archivo_despachos.md`); S2.29c: lecciones semánticas antes de la purga (un párrafo por versión con LLM, tope US$ 0,02, fail-closed y genealogía fuera; `--solo-lecciones`) y backfill del 6-dic corregido a la etapa anterior `MVP` (`src/core/lecciones_purga.py`, `docs/bitacora_cline/35c_lecciones_purga.md`) | Corridas: 0 · US$0.0000 · ver docs/archivo_despachos.md#s2-29 |
| S2.30 Buzón residente de órdenes (Telegram + CLI) | Finalizado salvo la prueba de humo de Telegram (la hace Nexo) | Cola en disco idempotente (`buzon_cola`), CLI `encolar`/`iniciar`/`detener`/`estado`, despacho por `lanzar_agente_rol` con tope por orden (US$ 0,05) y diario (US$ 0,25), lock de PID y fail-closed de profundidad; en la parte 2, long polling `getUpdates` sin puertos ni webhook, allowlist del chat, descarte del backlog, respuestas por el bot (`buzon_telegram`) y autoarranque sin privilegios (`scripts/registrar_buzon_autoarranque.ps1`) (`docs/bitacora_cline/36_buzon_ordenes.md`, `shared/RUNBOOK_BUZON_ORDENES.md`) | Corridas: 11 · US$0.2288 · ver docs/archivo_despachos.md#s2-30 |
| S2.31 Llaves de OpenRouter por propósito (NAYF-15) | Finalizado | Dos propósitos en `src/core/config_llaves.json` (`diario` = perfil por defecto, sin cambios; `pruebas-juez` = perfil `.cline-perfiles\pruebas-juez` y llave `.cline-keys\pruebas-juez.env`, rutas relativas a `%USERPROFILE%`): `--proposito` / `ECOSISTEMA_PROPOSITO_LLAVE` agregan `--config <perfil>` y ponen la llave solo en el entorno del hijo (fuera `CLINE_PROVIDER_SETTINGS_PATH`/`CLINE_DIR`), fail-closed sin llave (rc 6), el juez y el banco usan la llave de pruebas y FinOps sigue sumando todas las llaves (`src/core/llaves_proposito.py`, `shared/RUNBOOK_LLAVES_POR_PROPOSITO.md`, `docs/bitacora_cline/36g_llaves_por_proposito.md`) | Corridas: 2 · US$0.0636 · ver docs/archivo_despachos.md#s2-31 |
| S2.32 Buzón: fallback al arquitecto, respuestas completas y roles no despachables (NAYF-31) | Finalizado | Una orden sin rol seguro ya no se bloquea: se despacha al `rol_fallback` del SSOT y la respuesta empieza con `[asignada por fallback al arquitecto-ecosistema]` (`detalle = fallback_asignado`, sin columna nueva); la respuesta es el texto COMPLETO del `out.json` del hijo (no el recorte de 1200 del monitor) y se envía por Telegram partida en mensajes de ≤ 3900 caracteres, máximo 5 partes (`max_largo_parte`, `max_partes_respuesta`), con redacción previa y la regla de genealogía intacta; `roles_no_despachables` deja fuera `asistente-escritorio` mientras falle su auth DeepSeek; y el ruteo ignora el ruido conversacional («disculpa», «consulta», «puedes», «favor»), que causaba el empate `consulta`/`consumo` (`src/core/buzon_ordenes.py`, `src/core/buzon_telegram.py`, `src/core/enrutador.py`, `src/core/monitor.py`, `shared/RUNBOOK_BUZON_ORDENES.md`, `docs/bitacora_cline/36i_buzon_fallback_y_respuestas.md`) | Corridas: 4 · US$0.0697 · ver docs/archivo_despachos.md#s2-32 |
| S2.33 SkillOpt, lecciones revisadas y juez agy seleccionable | En curso (implementado; falta primera propuesta aprobada) | Registro `shared/lecciones_revisadas.jsonl` (`importar`/`agregar`/`listar`/`revisar` solo Jeremy o Nexo, sin genealogía); ciclo SkillOpt (`proponer` con `agy` sin tocar `MODELO REQUERIDO`, evaluación antes/después en clones con `hook_clon` y tope US$ 0.10, `aplicar` solo con `--aprobado-por Jeremy | Corridas: 2 · US$0.0012 · ver docs/archivo_despachos.md#s2-33 | Corridas: 0 · US$0.0000 · ver docs/archivo_despachos.md#s2-33 |
| S2.34 F1: aviso Telegram por MISMATCH y log aislado | Finalizado | Aviso fail-soft a Telegram en `procedencia_rechazada` (`ECOSISTEMA_AVISO_MISMATCH`, campo `aviso_telegram` en alerta local, sin secretos ni genealogía), corte duro en vía síncrona y monitor compacto, aislamiento de `logs/ecosistema.log` en `pytest` y verificación de `consulta-genealogia` (1120 MATCH, 0 MISMATCH reales) (`docs/bitacora_cline/36p_f1_mismatch_aviso.md`) | Corridas: 0 · US$0.0000 · ver docs/archivo_despachos.md#s2-34 |
| S2.35 ITER-RAIZ: monitor desacoplado y cierre parcial | En curso (cierre parcial y monitor desacoplado hechos; propuesta de skill pendiente de aprobación de Nexo) | `--monitor --compacto --desacoplado` / `--estado` con `deleg_<tag>.monitor.json` atómico (`src/core/monitor_desacoplado.py`), bloque `parcial` en `detenido_por_iteraciones`/`detenido_por_tope` (`cierre.py`, `eventos.py`, `monitor.py`, `buzon_ordenes.py`, sin texto en `consulta-genealogia`), propuesta `docs/propuestas_skills/36q_arquitecto_esperas.md` sin aplicar y bitácora (`docs/bitacora_cline/36q_iter_raiz.md`) | Corridas: 0 · US$0.0000 · ver docs/archivo_despachos.md#s2-35 |
| S2.36 F5-F6: por_rol 8/8 y lector de precios del SSOT | En curso (por_rol 8/8 y lector hechos; falta editar y sellar el SSOT vía arquitecto-ecosistema) | `src/core/config_presupuesto.json` (`por_rol` con los 8 roles + `_otros` y paridad en `test_presupuesto.py`), `src/core/precios_ssot.py` (`cargar_precios`, `precio_modelo`, `costo_estimado`, `--listar`, `--check`), pruebas con dobles y bitácora (`docs/bitacora_cline/36r_f5_f6_por_rol_precios.md`) | Corridas: 1 · US$0.0019 · ver docs/archivo_despachos.md#s2-36 |
| S2.37 F2-BARRERA: hook PreToolUse de Cline | En curso (hook implementado; falta prueba real en clon) | Hook `.cline/hooks/PreToolUse.py` + lógica stdlib `src/core/barrera_comandos.py` (4 reglas, redacción JSONL, fail-closed, `--autoprueba`), 130 pruebas con dobles y bitácora (`docs/bitacora_cline/36t_f2_barrera_hook.md`) | Corridas: 0 · US$0.0000 |
| S2.38 F3: evals por modelo y comparador | En curso (evals por modelo listas; comparación real pendiente) | `--ids`, `--modelo-rol` (solo en clon, excluye `consulta-genealogia`), `--etiqueta`, `modelo_evaluado`/`cierre_estado`/`procedencia_veredicto` en `src/systems/evals/ejecutar_evals.py`, `src/systems/evals/comparar_modelos.py`, pruebas y bitácora (`docs/bitacora_cline/36u_f3_evals_modelo_rol.md`) | Corridas: 6 · US$0.0121 · ver docs/archivo_despachos.md#s2-38 |

## Bloques A–E de la auditoría del 14-dic

| Bloque | Estado real | Evidencia |
| :--- | :--- | :--- |
| A · perímetro de seguridad y calidad | Cerrado en S2.15 | `docs/bitacora_cline/19_gates_seguridad.md` |
| B · rol correcto (H-3) | Cerrado en S2.19 | `docs/bitacora_cline/23_bloque_b_ruteo.md` |
| C · costo con tope (H-5/H-6) | Cerrado en S2.21 | `docs/bitacora_cline/24b_tope_costo_finops.md` |
| D · gobernanza y documentación | Cerrado con este encargo (S2.23) | `docs/bitacora_cline/21_documentacion_vigente.md` + `docs/bitacora_cline/28_bloque_d_gobernanza.md` |
| E · estructura | **cerrado**: E1, E2, E3 y E4 | `docs/bitacora_cline/30_bloque_e1_delegacion.md`, `docs/bitacora_cline/31_bloque_e2_registro_modelos.md`, `docs/bitacora_cline/25_retencion_logs.md`, `docs/bitacora_cline/26_costos_falsos_iteraciones.md` |

El detalle de los pendientes (el resto de E4, H-14 y H-15) vive en `BACKLOG.md`: este documento no lo duplica.

## Hitos
- **MVP en `main` (14-dic-2026):** PR #1 (merge `3c498be`, Bloque A de seguridad) y PR #2 (merge `5ed8cd6`, índice de documentos).

*Última actualización: 2026-12-16.*
