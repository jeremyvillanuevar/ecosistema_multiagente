---
tipo: bitacora
estado: vigente
fecha: 2026-12-26
tema: Gobierno de SKILL.md (SkillOpt) y politica de ramas
resumen: SkillOpt se salta con ediciones manuales; se anade sello de procedencia y compuerta en CI, y se decide una rama por sesion con main como principal.
---

# Encargo `skillopt_ramas`: gobierno de SKILLs (SkillOpt) y política de ramas

- **Nivel:** 2 en `.cline/rules/**` (aprobado explícitamente por el encargo de Jeremy, que nombra
  ese archivo como sitio correcto de la regla); Nivel 1 en el resto (`src/core/**`,
  `docs/**`, `.github/**`).
- **Dueño:** `arquitecto-ecosistema` (no delegado: agente terminal).
- **Fecha (Lima):** 26-dic-2026.
- **Revisión agy:** omitida: el encargo fija su propia compuerta de evidencia y no la incluye.

## 1. Pregunta A — SkillOpt y los `SKILL.md`

### Cómo se gobierna hoy (evidencia de código)

| Punto | Archivo:línea |
| :--- | :--- |
| Lección nace `pendiente` con `revisor: null` | `src/systems/skillopt/lecciones.py:411-424` |
| Solo `Jeremy\|Nexo` revisan, y solo a `aprobada\|descartada` | `lecciones.py:461-468` (`REVISORES_VALIDOS` en `:34`) |
| `proponer` junta SKILL vigente + lecciones **aprobadas** + evals | `proponer.py:683-687`, `lecciones_aprobadas_para_rol` en `lecciones.py:487-497` |
| `proponer` valida el documento con el validador | `proponer.py:694-696` |
| Propuesta en estado "pendiente de aprobación" con `sha256_skill_base` | `proponer.py:743-758`, `:784-791` |
| `aplicar` exige `--aprobado-por Jeremy\|Nexo` | `aplicar.py:42-45` |
| `aplicar` exige que el `SKILL.md` vigente no haya cambiado (`sha256_skill_base`) | `aplicar.py:81-94` |
| `aplicar` revalida el contrato antes de escribir | `aplicar.py:97-101` |
| `rechazar` exige revisor + motivo no vacío | `rechazar.py:38-45` |
| El candado real es el validador (MODELO REQUERIDO idéntico, frontmatter, sin secretos, sin unidades) | `_validacion.py:121-185` |

### Veredicto A

1. **Editar un `SKILL.md` a mano salta SkillOpt por completo.** La matriz (`a55b004`) omitió la
   lección revisada, la propuesta evaluada antes/después, el `--aprobado-por` y la evidencia en
   `shared/skillopt/propuestas/`. `aplicar.py` valida el contrato, pero **solo cuando se le
   llama**: una edición directa no pasa por ahí.
2. **No desincronizó las lecciones**: las 17 lecciones siguen `pendiente` con `revisor: null`
   (16 `pendiente` + `L001` `aprobada`; el encargo decía 17 pendientes, el dato exacto es
   16+1). El daño real es la **falta de procedencia**: hoy nadie puede responder "quién aprobó
   este texto y con qué evidencia".
3. **Compuerta que faltaba (implementada):** `python -m src.core.skillopt_gobierno --check`.
   Verifica (a) que cada `SKILL.md` cumple el contrato del validador, (b) que tiene
   procedencia —sello vigente **o** coincidencia exacta con el `SKILL.propuesto.md` de una
   propuesta aprobada del mismo rol—, (c) sellos huérfanos, (d) coherencia de propuestas
   (nunca aprobada y rechazada a la vez; aprobación con revisor y fecha; rechazo con motivo) y
   (e) coherencia de lecciones (ids `L<nnn>` únicos, `pendiente` sin revisor, revisada con
   revisor + `fecha_revision`). Exit 2 fail-closed. Cableada en `.github/workflows/ci.yml`.
   **No** se cableó en `scripts/push_semana2.ps1` porque esa ruta está fuera de la frontera de
   este rol (`programador`); queda el pendiente con el comando exacto.
4. **Remediación retroactiva (hecha, sin reescribir historia ni borrar lecciones):** sello de
   procedencia declarada del contenido commiteado en `HEAD` (`a55b004`) para los 8 `SKILL.md`,
   con `--origen manual:matriz-competencias-a55b004 --aprobado-por Jeremy`, en
   `src/core/skills_gobernanza.json`.
5. **Hallazgo del árbol (no se toca):** 3 `SKILL.md` (`admin-genealogia`, `arquitecto-ecosistema`,
   `despachador`) tienen ediciones **sin commitear** de una sesión anterior. El sello certifica
   lo commiteado (lo que verifica el CI); por eso `--check` local los marca hoy como "sin
   procedencia". Es el comportamiento buscado: una edición no declarada deja la compuerta roja.
   Remedio cuando su autor las commitee:
   `--sellar --todos --ref HEAD --origen manual:<referencia> --aprobado-por Jeremy`.

## 2. Pregunta B — rama principal y política

**Rama principal: `main`.** Medido hoy: `origin/HEAD -> origin/main`; `main` es el único destino
de PR (36 merges de PR); `semana2` acumuló 20 commits sin PR desde el último merge (#39) y
`AGENTS.md` ya la declaró intocable desde esta PC; `PER1` = `semana2` + 6 commits y es la línea
de esta PC.

| Decisión | Por qué (una línea) |
| :--- | :--- |
| **Una rama por sesión** (`sesion/<AAAA-MM-DD>-<slug>`), nunca por tarea | Dos sesiones son dos escritores; las ramas por tarea (`feat/*`) desaparecieron cuando otra sesión renombró a `PER1` mientras corrían. |
| **`git worktree` por sesión** como mecanismo anti-pisada | El lock serializa despachos, no el árbol: hoy conviven 60+ archivos modificados y una carpeta `docs/investigacion/` de otra sesión en el mismo directorio. |
| **Un commit, un trabajo** | `a55b004` mezcló enrutamiento y matriz: no se puede revertir ni revisar uno sin el otro. |
| **Base `PER1`; merge `--no-ff` a `PER1`; `PER1` → `main` por PR** | `semana2` no se puede publicar desde aquí; `--no-ff` conserva el límite de la sesión. |
| **`semana2` congelada** (no se trabaja, publica, mergea ni renombra) | Ya está contenida en `main`; usarla como base reintroduce 20 commits sin PR y tres "principales". |
| **Árbol limpio al cerrar** (`politica_ramas --check`) | Es la precondición que evita que el siguiente encargo herede trabajo ajeno sin commitear. |
| **Transición: cerrar en `PER1` sin cambiar `HEAD`** | `git switch` en un árbol compartido mueve el `HEAD` de *ambas* sesiones y arrastra sus cambios; es la acción menos invasiva hoy. |

Política completa y comandos propuestos (push de `PER1`, PR a `main`, etiqueta de archivo de
`semana2`): [docs/POLITICA_RAMAS.md](../POLITICA_RAMAS.md). **Nada de eso se ejecutó**: no hubo
push, ni borrado de ramas, ni reescritura de historia.

## 3. Archivos

| Archivo | Qué |
| :--- | :--- |
| `src/core/skillopt_gobierno.py` (nuevo) | `--check` / `--sellar` del gobierno de `SKILL.md` |
| `src/core/skills_gobernanza.json` (nuevo) | Sello de procedencia de los 8 `SKILL.md` (artefacto derivado) |
| `src/core/politica_ramas.py` (nuevo) | `--check` de la política de ramas (nombre, congelada, árbol limpio) |
| `src/core/test_skillopt_gobierno.py`, `src/core/test_politica_ramas.py` (nuevos) | 36 pruebas |
| `.github/workflows/ci.yml` | Paso "Verify SKILL.md governance (SkillOpt)" |
| `.cline/rules/flujo_autonomo.md` | Regla de rama reescrita (política única) + regla de `SKILL.md` + enlaces |
| `docs/POLITICA_RAMAS.md`, `docs/GOBIERNO_SKILLS.md` (nuevos) | Doctrina y flujo de punta a punta |
| `INDICE.md` | Regenerado con `gen_indice_docs` |

## 4. Pruebas y compuerta

| Comando | Antes | Después |
| :--- | :--- | :--- |
| `pytest -q` | 1 failed, 1318 passed, 10 skipped | ver cierre abajo |
| `ruff check .` | limpio | ver cierre abajo |
| `pytest src/core/test_politica_ramas.py src/core/test_skillopt_gobierno.py -q` | — | 36 passed |
| `skillopt_gobierno --check` | (no existía) | ver cierre abajo |
| `politica_ramas --check` | (no existía) | rc 2: 64 cambios sin commitear de dos sesiones (el hallazgo que motiva la política) |

**Fallo de línea base ajeno a este encargo:** `src/core/test_delegacion.py::test_ningun_modulo_del_despacho_supera_500_lineas`
falla porque `src/core/delegacion.py` tiene **507 líneas** en el árbol (trabajo sin commitear de
la otra sesión). No se toca: no es de este encargo y el archivo es de su autor.

## 5. Pendientes para Jeremy (requieren su OK)

1. **Publicar `PER1` y abrir el PR a `main`** (`git push -u origin PER1`; `gh pr create --base main`).
2. **Etiquetar `semana2` como archivada** (sin borrar nada) después del PR.
3. **Commitear o descartar** los 3 `SKILL.md` con ediciones sin commitear (de otra sesión) y
   volver a sellar (`--sellar --todos --ref HEAD ...`).
4. **Delegar a `programador`**: cablear `politica_ramas --check` y `skillopt_gobierno --check`
   en `scripts/push_semana2.ps1` y parametrizar el push a `PER1` (hoy apunta a `semana2`).
5. **Memoria:** registrar la política de ramas como `[ADR]` en `docs/memoria/decisiones.md`
   (Nivel 2: no se tocó en esta entrega).
