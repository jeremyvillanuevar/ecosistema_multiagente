---
tipo: referencia
estado: vigente
fecha: 2026-12-14
tema: Estado del proyecto
resumen: Estado del ecosistema al 14-dic-2026: MVP en main, roadmap S2.11-S2.17 y capas operativas verificadas.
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

### Semana 2 (S2.11 – S2.17)

| Tarea | Estado | Evidencia |
| :--- | :--- | :--- |
| S2.11 Reanudación y aislamiento del hijo | Finalizado | Directorio de trabajo explícito del hijo, `.gitignore` de `radar_*` y textos del sello (`docs/bitacora_cline/15_aislamiento_hijo_gitignore_textos.md`) |
| S2.12 Radar etapa 1 en DeepSeek | Finalizado | Etapa 1 vía el preset de OpenRouter (DeepSeek V4.1 Flash) con tope compartido (`docs/bitacora_cline/16_radar_etapa1_deepseek.md`) |
| S2.13 Curador JSON y notificador | Finalizado | Curador sin razonamiento con JSON legible; notificador solo con relevantes (`docs/bitacora_cline/17_radar_json_y_notificador.md`) |
| S2.14 Notificador sin duplicados | Finalizado | Columna `notificado` en el notificador y analista sin razonamiento (`docs/bitacora_cline/18_notificador_sin_duplicados.md`) |
| S2.15 Compuertas de seguridad (Bloque A) | Finalizado | `audit_secrets` con exit 1, CI también en `semana2`, push con pytest/ruff, allowlist en clientes y `--force` que solo salta el aviso de despacho reciente (`docs/bitacora_cline/19_gates_seguridad.md`) |
| S2.16 Índice de documentos | Finalizado | Fichas YAML, `gen_indice_docs` y el informe movido a `docs/auditorias/` (`docs/bitacora_cline/20_indice_documentos.md`) |
| S2.17 Documentación vigente | Finalizado | Protocolos operativos reales, estado S2.11-S2.17, documentos superados marcados y sin rutas de unidad ni herramientas inexistentes (`docs/bitacora_cline/21_documentacion_vigente.md`) |

## Hitos
- **MVP en `main` (14-dic-2026):** PR #1 (merge `3c498be`, Bloque A de seguridad) y PR #2 (merge `5ed8cd6`, índice de documentos).

*Última actualización: 2026-12-14.*
