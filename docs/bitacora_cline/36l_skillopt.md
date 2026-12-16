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

## Ronda 1 (36m)

Corrección del chequeo de alcance en `ejecutar_evals` y de recomendaciones en `SkillOpt proponer` tras los falsos `alcance_violado` observados en la corrida real de 16-dic:

1. **Rutas del cierre automático (`src/core/archivo_despachos.py`):** se definieron las constantes únicas `RUTA_ARCHIVO_REL` (`docs/archivo_despachos.md`) y `RUTA_CHANGELOG_REL` (`shared/ESTADO_PROYECTO.md`) y el helper `rutas_cierre_relativas(raiz)` que lee `config_archivo_despachos.json` (con respaldo a esas constantes).
2. **Chequeo de alcance por archivo (`src/systems/evals/clon.py`, `src/systems/evals/ejecutar_evals.py`):**
   - `clon.git_status` usa `git status --porcelain` preservando el prefijo de estado.
   - `ejecutar_tareas` compara el conjunto de rutas de `git status --porcelain` ignorando las rutas escritas por el cierre automático (`archivo_despachos.rutas_cierre_relativas(clon)`).
   - Con `hook_clon`, guarda la huella SHA-256 de las rutas modificadas por el hook antes del despacho y las ignora solo si su contenido sigue idéntico después; si el agente edita o revierte el `SKILL.md` inyectado, o toca cualquier otro archivo, sigue marcando `alcance_violado`.
3. **Recomendación y promedios en `SkillOpt proponer` (`src/systems/skillopt/proponer.py`):**
   - Los promedios y deltas se calculan únicamente con pares válidos (`estado == "ok"` en `antes` y en `despues`), sin contaminarlos con ceros de fallos o `alcance_violado`.
   - Si algún caso no tiene `estado == "ok"` en alguna variante, la recomendación es `no concluyente` indicando qué casos fallaron y por qué, y `resumen.md` lo explica explícitamente.
4. **Pruebas y verificación:** agregadas pruebas con dobles en `src/systems/evals/test_ejecutar_evals.py` y `src/systems/skillopt/test_skillopt.py` para cierre automático ignorado (con y sin hook), edición de `SKILL.md` inyectado, modificación de otro archivo y recomendación `no concluyente`. Verificación completa ejecutada tras los cambios (`pytest` -> `logs/agy_pytest_36m.txt`, `ruff check .`, `audit_secrets`, `candado_ssot --check`, `gen_registro_roles --check`, `gen_indice_docs --check` y `ejecutar_evals --solo-ruteo`).

## Ronda 2 (36n)

Atención a los 10 hallazgos de la revisión oficial `agy` (`%TEMP%\agy_review\revision_agy.txt`):

1. **Paridad de juez por par en SkillOpt (`src/systems/skillopt/proponer.py`):** `_es_par_valido` exige que `antes` y `despues` compartan `juez_usado` y `modelo_juez_usado`. Si difieren (p. ej. fallback a Haiku en una sola variante), el caso se marca como `no concluyente` (`jueces distintos`), se excluye de promedios/deltas y la tabla de `resumen.md` muestra ambos jueces (`antes / después`).
2. **Aislamiento de excepciones en `juzgar_seleccionable` (`src/systems/evals/juez.py`):** cada llamada a `juzgar_agy_fn` y `juzgar_openrouter_fn` se envuelve vía `_llamar_juez_seguro` (`try/except Exception`): fallo de `agy` dispara fallback a Haiku; fallo en calibración conserva el veredicto de `agy` y registra `estado: error_juez` en `calibracion`; fallo de ambos devuelve `error_juez` sin abortar la corrida.
3. **Normalización de rutas sin dañar dotfiles (`src/systems/evals/ejecutar_evals.py`, `src/core/archivo_despachos.py`):** reemplazado `.lstrip("./")` en `_normalizar_ruta_git` y `rutas_cierre_relativas` por eliminación explícita de prefijos `"./"` y `"/"` sin borrar puntos iniciales de archivos/carpetas ocultas (`.gitignore`, `.env`, `.cline/...`).
4. **Constante única `JUEZ_DEFAULT = "agy"` (`src/systems/evals/juez.py`):** reutilizada en `juzgar_seleccionable`, `ejecutar_evals.main` y `proponer_mejora` para que los metadatos coincidan siempre con el juez real ejecutado.
5. **Hash base del `SKILL.md` en `proponer` y `aplicar` (`src/systems/skillopt/_validacion.py`, `proponer.py`, `aplicar.py`):** `proponer` guarda `sha256_skill_base` en `evaluacion.json`; `aplicar_propuesta` rechaza con `ErrorPropuesta` si el `SKILL.md` vigente ya no coincide con ese hash (sin flag de forzar).
6. **Validación anti-duplicados de `MODELO REQUERIDO` (`src/systems/skillopt/_validacion.py`):** verificado contra los 8 `src/skills/*/SKILL.md`: 7 de 8 roles colocan su cuerpo editable (`Rol:`, `### Foco`, instrucciones) entre `## MODELO REQUERIDO` y el siguiente encabezado `##`, por lo que comparar literalmente hasta el siguiente `##` bloquearía ediciones válidas (incluido `test_skillopt.py`). En su lugar, `validar_skill_propuesto` rechaza borradores con más de una cabecera `MODELO REQUERIDO`, captura viñetas/continuaciones bajo el bloque incluso tras líneas en blanco y rechaza cualquier directiva (`- **Modelo:**`, `- **Prioridad:**`, `- **Justificación:**`, `- **Regla:**`) fuera del bloque.
7. **Frontmatter YAML entrecomillado en `resumen.md` (`src/systems/skillopt/proponer.py`):** `tema` y `resumen` se serializan con `json.dumps(..., ensure_ascii=False)` ajustados a 60 y 200 caracteres respectivamente, evitando YAML inválido por `": "` y manteniendo compatibilidad con `gen_indice_docs`.
8. **Validaciones previas antes de llamar a `agy` (`src/systems/skillopt/proponer.py`):** `proponer_mejora` valida `--casos >= 1`, la existencia de `MODELO REQUERIDO` en el `SKILL.md` actual y carga `config_evals` y `casos` antes de invocar `generar_skill_con_agy`.
9. **Prompts largos en `ejecutar_agy` (`src/systems/evals/juez.py`):** si `len(prompt) > 7000` (`MAX_PROMPT_CLI_CHARS`), el prompt completo se escribe en `prompt_agy.txt` dentro del `tmpdir` (`cwd` de `agy`) y `-p` recibe una instrucción breve para leer ese archivo.
10. **Pruebas y verificación:** agregadas pruebas con dobles en `src/systems/skillopt/test_skillopt.py`, `src/systems/evals/test_juez.py`, `src/systems/evals/test_ejecutar_evals.py` y `src/core/test_archivo_despachos.py`, regenerado `INDICE.md` y corrida la verificación completa (`logs/agy_pytest_36n.txt`).

## Arreglo CI (36o)

Corrección de fallos en CI (sin `agy` instalado ni archivo real de llaves `pruebas-juez.env`) y endurecimiento de `aplicar`:

1. **Independencia de `agy` y llaves en `src/systems/skillopt/test_skillopt.py`:**
   - `test_proponer_con_agy_simulado_evaluacion_y_archivos` fallaba en `src/systems/evals/juez.py` (`FileNotFoundError`) porque `proponer_mejora` -> `generar_skill_con_agy` -> `ejecutar_agy` llamaba a `encontrar_agy()` antes de invocar el doble `fake_agy_run`. Se añadió `monkeypatch` de `juez.encontrar_agy`.
   - `test_proponer_pares_con_jueces_distintos_son_no_concluyentes_y_muestran_ambos` (y la calibración de `test_proponer_con_agy_simulado_evaluacion_y_archivos`) fallaba con `LlavePropositoError` porque las pruebas parcheaban solo `juez.obtener_api_key`, pero `ejecutar_evals` había importado `obtener_api_key` por nombre y seguía pasando la referencia real a `juzgar_seleccionable`. Se consolidó el helper `_simular_agy_y_llave(monkeypatch, ...)` que parchea `juez.encontrar_agy`, `juez.obtener_api_key` y `ejecutar_evals.obtener_api_key` sin alterar producción.
2. **Hash base obligatorio en `src/systems/skillopt/aplicar.py`:**
   - `aplicar_propuesta` ahora exige que `evaluacion.json` incluya un `sha256_skill_base` válido; si falta (p. ej. propuestas previas a 36n como `20261216_0034_programador`) o falta `evaluacion.json`, rechaza con `ErrorPropuesta` pidiendo regenerar la propuesta y sin modificar archivos. Se agregó `test_aplicar_rechaza_si_falta_sha256_skill_base`.
3. **Verificación:** corrida completa de `pytest` tanto en sesión normal como en sesión simulada de CI (`LOCALAPPDATA` y `USERPROFILE` en carpeta temporal vacía, `PATH` sin entradas de `agy`, `Get-Command agy` sin resultados y variables `OPENROUTER_API_KEY` eliminadas), además de `ruff check .`, `audit_secrets`, `candado_ssot --check`, `gen_registro_roles --check`, `gen_indice_docs --check` y `ejecutar_evals --solo-ruteo` (28/28).
