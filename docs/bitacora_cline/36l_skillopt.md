---
tipo: bitacora
estado: vigente
fecha: 2026-12-16
tema: Encargo 36l (S2.33) — SkillOpt y lecciones revisadas
resumen: Registro de lecciones revisadas en JSONL, ciclo SkillOpt (proponer, evaluar en clones, aplicar con aprobacion Jeremy/Nexo) y juez agy seleccionable con fallback y calibracion Haiku.
---

# Encargo 36l — S2.33: SkillOpt y registro de lecciones revisadas

Fecha: 16-dic-2026 (Lima). Rama `semana2`. Autor: `programador` (respaldo agy).
Directorio de trabajo: `C:\Proyectos\Ecosistema_Multiagente`.

## 1. Objetivo

Cerrar la prioridad `SKILLOPT (b)` aprobada por Jeremy:
1. Registro humano de lecciones revisadas (`shared/lecciones_revisadas.jsonl`) alimentado por `lecciones_purga` y notas manuales/evals, con revisión exclusiva de `Jeremy` o `Nexo` y filtrado genealógico.
2. Ciclo SkillOpt (`proponer`, `aplicar`, `listar`) para generar propuestas de mejora de `src/skills/<rol>/SKILL.md` con `agy`, evaluar antes vs después en clones desechables sin modificar el SSOT ni `MODELO REQUERIDO`, y exigir aprobación explícita para aplicar.
3. Juez `agy` seleccionable en `src/systems/evals/` con fallback a OpenRouter Haiku y calibración determinista sobre una muestra (`muestra_calibracion`).

## 2. Qué se construyó

### 2.1 Registro de lecciones (`src/systems/skillopt/lecciones.py`)
- Archivo `shared/lecciones_revisadas.jsonl` con campos `id`, `fecha` (Lima ISO), `fuente`, `rol`, `texto`, `estado` (`pendiente`/`aprobada`/`descartada`), `revisor` (`Jeremy`/`Nexo`/`null`), `fecha_revision` y `nota`.
- CLI `importar` (lee bloques `### Lecciones (IA, revisar)` de `docs/archivo_despachos.md`, idempotente), `agregar`, `listar` (`--estado`, `--rol`) y `revisar` (solo `Jeremy` o `Nexo`).
- Filtrado de secretos (`redactar_linea`) y contenido genealógico (`[omitido: contenido genealogico]`). Solo las lecciones `aprobada` (no omitidas) alimentan SkillOpt.

### 2.2 SkillOpt (`src/systems/skillopt/_validacion.py`, `proponer.py`, `aplicar.py`, `listar.py`)
- `proponer`: junta `SKILL.md` actual, lecciones aprobadas y último resultado en `logs/evals/`, llama a `agy --model gemini-4-hydrogen-high --mode plan --sandbox --print-timeout 10m --output-format text -p` en carpeta temporal y valida tamaño, frontmatter, prohibición de `team_run_task` y preservación exacta de `## MODELO REQUERIDO (Directiva de Spawn)`.
- Evalúa antes vs después en clones desechables reutilizando `ejecutar_evals.ejecutar_tareas` mediante el nuevo hook `hook_clon` (que escribe `SKILL.propuesto.md` dentro del clon sin disparar falso `alcance_violado`) y respeta `--tope-usd` (default `0.10`).
- Guarda `SKILL.propuesto.md`, `cambios.diff`, `evaluacion.json` y `resumen.md` (con ficha YAML) en `shared/skillopt/propuestas/<AAAAMMDD_HHMM>_<rol>/`.
- `aplicar` exige `--aprobado-por Jeremy|Nexo`, re-valida `MODELO REQUERIDO`, copia el `SKILL.md`, marca la aprobación y no hace commit. `listar` muestra las propuestas y su estado.
- `src/core/gen_indice_docs.py` excluye por patrón `shared/skillopt/propuestas/*/SKILL.propuesto.md` para no romper `--check` si se versionan propuestas.

### 2.3 Juez agy seleccionable (`src/systems/evals/config_evals.json`, `juez.py`, `ejecutar_evals.py`)
- `config_evals.json` agrega `"juez": "agy"`, `"modelo_juez_agy": "gemini-4-neon-high"` y `"muestra_calibracion": 0.1`, manteniendo `"modelo_juez": "anthropic/claude-haiku-5.5"`.
- `juzgar_agy` invoca `agy --mode plan --sandbox --print-timeout 5m --output-format json --json-schema ...` en carpeta temporal; ante cualquier fallo cae a OpenRouter Haiku (`juzgar_seleccionable`) registrando `juez_usado` y `fallback_juez`.
- `seleccionar_muestra_calibracion` elige determinísticamente ~10 % (≥ 1) para doble juicio con Haiku y registra la diferencia.

## 3. Verificación

Todas las pruebas unitarias corrieron con dobles/mocks y `tmp_path`, sin red ni llamadas reales a `agy`/OpenRouter/Cline.
- `pytest` completo (vía `Start-Process` -> `logs/agy_pytest_36l.txt`).
- `ruff check .`, `audit_secrets`, `candado_ssot --check`, `gen_registro_roles --check`, `gen_indice_docs --check`, `ejecutar_evals --solo-ruteo` (28/28).
