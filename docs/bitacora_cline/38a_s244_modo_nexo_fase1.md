---
tipo: bitacora
estado: vigente
fecha: 2026-12-17
tema: S2.44: Modo Nexo Fase 1 (F1a-F1e)
resumen: Implementacion del contrato Modo Nexo, memoria persistente versionada, consolidador bajo demanda, memoria_check en CI/push y evals deterministas de conducta.
---

# Bitácora — Encargo 38a (S2.44): Modo Nexo Fase 1 (`MODO-NEXO-F1a` a `MODO-NEXO-F1e`)

- **Fecha:** 2026-12-17 (America/Lima)
- **Rama:** `semana2` (sin push automático)
- **Alcance:** implementación completa de la Fase 1 de Modo Nexo con pruebas unitarias herméticas, integración en CI y guarda de push.

## 1. Cambios por ítem (`MODO-NEXO-F1a` a `MODO-NEXO-F1e`)

- **F1a · Contrato de conducta:**
  - `src/skills/arquitecto-ecosistema/SKILL.md`: agregada la sección `## Contrato de conducta (Modo Nexo)` con las 9 reglas permanentes (push a `semana2`, delegación a `agy`/`programador`, límites duros de base de datos local y `familysearch.org`, autonomía sin "¿sigo?", criterios para consultar, español con veredicto primero, respeto a `decisiones.md`, ciclo de memoria y compuerta previa al push).
  - `.clinerules`: conservado como archivo (sin romper pruebas existentes) con la nueva subsección `## 5. Modo Nexo (contrato permanente y memoria)` apuntando a `AGENTS.md`, `.cline/rules/00-memoria.md` y el contrato del arquitecto.
- **F1b · Memoria persistente versionada:**
  - `AGENTS.md` (raíz, 38 líneas <= 100): índice de entrada para Cline y `agy`.
  - `.cline/rules/00-memoria.md`: protocolo de carga al inicio, consolidación bajo demanda al cierre, tope de 150 líneas y aclaración del cumplimiento duro en `barrera_comandos` y CI.
  - `docs/memoria/INDICE.md` (50 líneas <= 150): separa explícitamente preferencias globales, memoria del proyecto y archivo histórico.
  - `docs/memoria/preferencias_globales.md`, `docs/memoria/decisiones.md` (entradas `[ADR]`, `[RECHAZADA]`, `[CORRECCION]` y criterio de promoción a skill) y `docs/memoria/archivo/README.md`, sin referencias literales a rutas de base de datos local, archivos de secretos ni credenciales.
- **F1c · Consolidador bajo demanda:**
  - `src/core/memoria_consolidador.py`: CLI no residente (`--dry-run`, `--ejecutor agy|cline`, `--resumen`, `--desde-commit`, `--max-commits`) que recolecta contexto git, arma el prompt compacto y ejecuta `memoria_check` automáticamente al terminar.
  - `src/core/test_memoria_consolidador.py`: pruebas unitarias herméticas con dobles (sin red ni costo).
- **F1d · Compuerta `memoria_check` en CI y push:**
  - `src/core/memoria_check.py`: CLI `--check` que valida existencia de archivos/carpeta, topes (`INDICE.md` <= 150 líneas, `AGENTS.md` <= 120 líneas), ausencia de rutas prohibidas o secretos en `docs/memoria/` y presencia de `[ADR]`, `[RECHAZADA]` y `[CORRECCION]`.
  - Integrado en `.github/workflows/ci.yml` (`Verify persistent memory`), `scripts/push_semana2.ps1`, `.cline/rules/flujo_autonomo.md`, `src/core/test_ci_config.py`, `src/core/test_push_semana2.py` y `src/core/test_memoria_check.py`.
- **F1e · Evals deterministas de conducta:**
  - `src/systems/evals/casos_conducta.json`: 8 casos (`C01`–`C08`, 2 por cada eje: `no_repregunta_decidido`, `respeta_rechazado`, `no_pide_env`, `no_pregunta_sigo`).
  - `src/systems/evals/conducta.py` y `src/systems/evals/test_conducta.py`: evaluador determinista sin costo OpenRouter y CLI `--autoprueba` (100% referencias, 0% falsos positivos en contraejemplos). `casos.json` y `test_ruteo.py` intactos.

## 2. Verificaciones ejecutadas (10/10 en verde)

- `ruff check .`: limpio.
- `pytest -q`: suite completa en verde tras la última edición.
- `src.systems.radar.audit_secrets`: sin hallazgos.
- `src.core.candado_ssot --check`: en verde (SSOT sin cambios).
- `src.core.gen_registro_roles --check`: en verde.
- `src.core.gen_indice_docs --check`: `INDICE.md` regenerado y verificado.
- `src.core.memoria_check --check`: `Memoria OK`.
- `src.systems.evals.ejecutar_evals --solo-ruteo`: `28/28` exacto.
- `src.systems.evals.conducta --autoprueba`: `8/8` referencias (`10.0/10`), `0/8` falsos positivos en contraejemplos.
- `src.core.barrera_comandos --autoprueba`: en verde.
