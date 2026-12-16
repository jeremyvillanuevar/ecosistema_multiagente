---
tipo: bitacora
estado: vigente
fecha: 2026-12-16
tema: Backlog autocorregible, diagnostico MENORES y HEREDADOS
resumen: Modulo stdlib src/core/backlog_revision.py (solo propuestas, lectura local, redaccion), diagnostico docs/propuesta_menores.md y registro de propuesta HEREDADOS en BACKLOG.md.
---

# Encargo 36v — S2.39: backlog autocorregible (solo propuestas), diagnóstico de MENORES y propuesta HEREDADOS

Fecha: 16-dic-2026 (Lima). Rama `semana2`. Autor: `programador` (respaldo agy).
Directorio de trabajo: `C:\Proyectos\Ecosistema_Multiagente`.

## 1. Alcance y reglas duras cumplidas

- No se modificaron `src/core/config_roles_modelos.json` (SSOT), su sello (`candado_ssot`), `config_guardrails_llm.json`, ningún `SKILL.md` ni `shared/skillopt/`.
- No se abrieron `.env` ni `providers.json`, no se lanzaron despachos pagados, no se llamó a Telegram ni se instalaron tareas programadas o software residente.
- Sin `commit` ni `push`.

## 2. Parte 1 — `src/core/backlog_revision.py` (solo propuestas)

- **Implementación stdlib pura (`src/core/backlog_revision.py`):**
  - Extrae las filas `(id, descripción, estado, evidencia)` de las tablas con estado de `BACKLOG.md`.
  - Contrasta cada fila exclusivamente contra evidencia local, sin red y sin costo:
    - `docs/bitacora_cline/*.md` (nombres de archivo citados y menciones por identificador).
    - `shared/ESTADO_PROYECTO.md` (coincidencia de estado por identificador o bitácora compartida).
    - `logs/evals/resultados_*.json` (**solo conteos y fechas**; nunca consultas, respuestas ni justificaciones).
    - `logs/delegacion_idempotencia.jsonl` (**solo conteos por rol y estado** si existe).
    - Existencia en disco de las rutas citadas en la columna de evidencia (descartando URLs, placeholders con `*`/`<...>` y `.env`).
  - Emite **solo propuestas** (`mantener`, `proponer cerrar`, `revisar estado`, `evidencia faltante`) con motivo y evidencia encontrada. Nunca modifica `BACKLOG.md` ni ningún archivo versionado (`--dry-run` activo por defecto e inmutable).
  - Salida Markdown en `logs/backlog_revision/propuesta_<AAAAMMDD_HHMMSS>.md` (ruta configurable con `--salida`) y resumen por `stdout` (con opción `--json`).
  - Redacta patrones que parezcan secretos (`sk-or-v1-...`, `sk-...`, `ghp_...`, `github_pat_...`, `bot...`, `Bearer ...`, `KEY=/TOKEN=/SECRET=/PASSWORD=...` y tokens alfanuméricos largos) en todas las salidas.
- **Periodicidad manual (sin agenda automática):** este módulo **no crea tareas programadas ni demonios**. La revisión periódica de `BACKLOG.md` se lanza a mano cuando haga falta (`& .venv\Scripts\python.exe -m src.core.backlog_revision`) o la agenda Jeremy directamente en su equipo.
- **Pruebas (`src/core/test_backlog_revision.py`):** 6 pruebas herméticas con `tmp_path` y dobles (guard de stdlib pura, parseo de tablas de 3 y 4 columnas, detección de rutas faltantes y verificación de que `BACKLOG.md` no cambia, contraste contra bitácoras/estado/evals/idempotencia solo con conteos, redacción de secretos en stdout/JSON/Markdown y filtrado de placeholders/URLs/`.env`).

## 3. Parte 2 — Diagnóstico `MENORES` (`docs/propuesta_menores.md`)

- Ficha `tipo: propuesta` con el estado real comprobado (sin cambios de código ni SSOT):
  - `asistente-escritorio` (`deepseek/deepseek-flash`, auth rota; bloqueado en el buzón vía `roles_no_despachables`; opciones de arreglar auth/migrar o retirar el rol vía `arquitecto-ecosistema` + decisión de Jeremy).
  - `_tiers` (los tres niveles apuntan a `deepseek/deepseek-v4.1-flash`; consumidores reales `roles_repo.catalogo_tiers`, `guardrails_llm.RouterLLM.call(tier=...)` cuando `model is None`, `precios_ssot.py` y candados en `test_arquitectura_router.py` / `test_paridad_roles_modelos.py`, frente a `llamar_llm_seguro` que exige `model`; implicaciones de borrar o diferenciar).
  - Perfil `cline-free/nemotron-3.5-super-vl`: `git grep` confirma que no está en código ni configuración del repo, solo en `BACKLOG.md`, la auditoría del 16-dic y `~/.cline/data/settings/providers.json` del usuario.
  - Menores abiertos de `docs/auditorias/2026-12-16_auditoria_perfiles_cline.md` y del radar (mezcla del namespace `radar` `curador`/`analista` en `presupuesto.py`, `src/systems/radar/test_ecosistema.db` sin rastrear, borrador en `SKILL_evaluar_herramienta_ia.md`, `telemetryOptOut`/`web_search`/rotación de `hooks.jsonl`, `modelo_efectivo` en preset y `tope_usd_por_flujo: 0.20`).

## 4. Partes 3 y 4 — `BACKLOG.md` y documentación

- `BACKLOG.md`:
  - `HEREDADOS` pasa a `**propuesta registrada, pendiente de aprobación de Jeremy** (cerrar GitHub Secrets y pydantic-settings como «no aplica por ahora»)` sin alterar el estado abierto de las dos filas heredadas.
  - `BACKLOG-AUTOCORREGIBLE` pasa a `**implementado (solo propuestas; revisión manual, sin agenda automática)**`.
  - `SKILLOPT (b)` conserva `**en curso (implementado; falta la primera propuesta aprobada)**`.
- Actualizados `shared/RUNBOOK_SKILLOPT.md` (nota de revisión manual de backlog), `docs/bitacora_cline/INDICE.md`, `shared/ESTADO_PROYECTO.md` (`S2.39`), `src/core/config_archivo_despachos.json` (`version_vigente: S2.39`) e `INDICE.md` regenerado con `gen_indice_docs`.

## 5. Uso rápido de `backlog_revision`

```powershell
# Revisión en solo lectura (escribe logs/backlog_revision/propuesta_<AAAAMMDD_HHMMSS>.md)
& .venv\Scripts\python.exe -m src.core.backlog_revision

# Salida JSON por stdout o ruta explícita
& .venv\Scripts\python.exe -m src.core.backlog_revision --json
& .venv\Scripts\python.exe -m src.core.backlog_revision --salida logs/backlog_revision/revision.md
```
