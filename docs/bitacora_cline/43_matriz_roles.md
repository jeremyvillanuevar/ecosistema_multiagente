---
tipo: bitacora
estado: vigente
fecha: 2026-12-26
tema: Matriz de competencias entre roles y su cumplimiento duro
resumen: Decide quién escribe qué por rol en el SSOT, lo hace cumplir en el hook PreToolUse y en el enrutador, con pruebas positivas y negativas.
---

# 43 · Matriz de competencias entre roles (quién escribe qué) + cumplimiento duro

**Encargo:** `logs/encargo_matriz_roles.md` (Jeremy, 26-dic-2026, hora de Lima).
**Rol:** `arquitecto-ecosistema` (agente terminal, sin delegación).

## Tarea

El 26-dic-2026 el trabajo de programación de dos encargos lo hizo `admin-genealogia`
(`4773b46` y `61c3f3f`, sobre `herramientas_datos/*.py` y sus pruebas) porque ninguna regla
impedía a un rol editar código de un repo que no es el suyo. Objetivo: **una** fuente de verdad
de la matriz rol × puede/no puede escribir, y cumplimiento **duro** (no solo memoria) en el
enrutador y en el ejecutor, con pruebas de cada frontera.

## Decisiones (una por punto, sin menús)

1. **Código de `herramientas_datos/` (repo de genealogía):** opción **A**. `programador` es el
   único que escribe código; `admin-genealogia` **propone** el cambio (con el diff) y ejecuta los
   scripts ya aprobados. Motivo: el rol que ejecuta el script que muta la fuente de verdad no
   puede ser también el que escribe ese script (bucle de auto-modificación sin revisión
   independiente, el mismo patrón que el candado del SSOT prohíbe en modelos).
   **Commits `4773b46` y `61c3f3f`: se aceptan** (no había regla y sus pruebas pasan), quedan bajo
   la propiedad de `programador`, que los **re-revisa**; no se reescribe historia.
2. **Código de este ecosistema:** escritura **compartida con límite**. `programador` implementa
   todo `src/**` y `scripts/**`; `arquitecto-ecosistema` es dueño de `src/core/**` (núcleo de
   gobernanza) y de los artefactos de gobernanza (SSOT y su sello, `.clinerules`, reglas, SKILLs,
   ontología, memoria). Arquitectura decide; gobernanza la escribe el arquitecto; la
   implementación es de `programador`.
3. **Datos:** solo `admin-genealogia` (`.ged`, derivados, `BACKLOG_MAESTRO.csv`).
   `consulta-genealogia` es `solo_lectura`.
4. **Documentación:** `documentador` es el único escritor de `docs/` y runbooks (los dos repos).
   Cada rol escribe **su** bitácora de sesión como evidencia.
5. **Memoria y gobernanza:** `arquitecto-ecosistema` (incluye el SSOT, que solo se sella por la
   vía de despacho autorizada).

## Implementación

| Archivo | Cambio |
| :--- | :--- |
| `src/core/config_roles_modelos.json` | `dominio`, `solo_lectura`, `escribe_en`, `no_escribe_en` por rol + `_fronteras_comentario`. Sellado con `candado_ssot --sellar`. |
| `src/core/fronteras_roles.py` | **Nuevo.** Única implementación de la matriz: matching de globs por sufijo, `evaluar_escritura`, `roles_capaces`, `problemas`, CLI `--check`/`--rol`. |
| `src/core/barrera_comandos.py` | Regla `frontera_roles`: bloquea `editor`, `apply_patch` y escrituras de shell (`Set-Content`, `Out-File`, `Copy-Item`, `>`/`>>`) fuera de frontera y **nombra el rol correcto**. |
| `src/core/enrutador.py` | Regla de FRONTERA: una orden de ESCRITURA que nombra archivos ajenos no se despacha (`requiere_validacion_usuario` + `propuesta` = rol capaz). |
| `src/core/cortacircuito.py`, `src/core/runner.py` | `entorno_hijo(profundidad, rol=...)` publica `ECOSISTEMA_ROL_ACTUAL` para que el hook sepa quién edita. |
| `src/core/gen_registro_roles.py` | Renderiza la matriz en `shared/REGISTRO_ROLES.md` (artefacto derivado, sin tabla duplicada). |
| `src/skills/*/SKILL.md` (8) | Cada rol declara **solo su** frontera y apunta a la matriz. |
| `.clinerules`, `AGENTS.md` | Enlace a la matriz sin inflar el arranque (AGENTS.md 39/120 líneas; INDICE 62/150). |
| `src/core/test_fronteras_roles.py` | **Nuevo.** 45 pruebas: coherencia, positivas (sin falsos positivos), negativas (el incidente), guard del hook, regla del enrutador. |

## Tabla final (rol × puede / no puede)

| Rol | Escribe (resumen) | No escribe (resumen) |
| :--- | :--- | :--- |
| `despachador` | archivo de despachos, estado del proyecto, `BACKLOG.md`, `logs/**` | código, `herramientas_datos/**`, `*.ged`, memoria, base local |
| `arquitecto-ecosistema` | `src/core/**`, reglas, `AGENTS.md`, SKILLs, ontología, `docs/memoria/**`, bitácoras, `logs/**` | `herramientas_datos/**`, `*.ged`, `BACKLOG_MAESTRO.csv`, `src/systems/**`, `scripts/**`, base local |
| `programador` | `src/**/*.py`, `scripts/**`, `herramientas_datos/**`, `tests/**`, bitácoras, `logs/**` | SSOT y sello, reglas, SKILLs, ontología, memoria, `*.ged`, backlog maestro, base local |
| `documentador` | `docs/**`, `shared/*.md`, `README.md`, `logs/**` | `docs/memoria/**`, código, `herramientas_datos/**`, `*.ged`, base local |
| `investigador-ia` | `docs/investigacion/**`, bitácoras, radar, `logs/**` | código, `herramientas_datos/**`, `*.ged`, memoria, base local |
| `control-costos` | `docs/auditorias/**`, bitácoras, radar, reportes del radar, `logs/**` | código, `herramientas_datos/**`, `*.ged`, memoria, base local |
| `consulta-genealogia` | solo `logs/**` (solo lectura del dominio) | `*.ged`, backlog maestro, `herramientas_datos/**`, `*.py`, `src/**`, `docs/**`, base local |
| `admin-genealogia` | `*.ged`, `*.gedcom`, backlog maestro, índices/manifiestos, bitácoras, `logs/**` | **`herramientas_datos/**` y `*.py`** (es de `programador`), `tests/**`, `src/**`, memoria, base local |

## Pruebas

- Línea base (antes): `4 failed, 1264 passed, 1 skipped` — los 4 fallos son de idempotencia en
  `src/core/test_delegacion.py` y **preexisten** a este encargo. `ruff check .` limpio, SSOT
  sellado, `gen_indice_docs --check` y `memoria_check --check` en verde.
- Nuevas: `src/core/test_fronteras_roles.py` (45 casos) en verde.
- Regresión de enrutamiento: `src/core/test_enrutador.py` en verde (golden + leave-one-out).
- Salida final completa en el informe del encargo (pytest, ruff, `qa_verificador`,
  `gen_indice_docs --check`, `memoria_check --check`, `audit_secrets`, `candado_ssot --check`,
  `fronteras_roles --check`, `gen_registro_roles --check`).

## Revisión con agy

**Omitida**: el encargo es de arquitectura y no incluye el paso 4 del flujo del ejecutor (que
aplica a los despachos de `programador`). No se falsifica ninguna revisión.

## Dependencias nuevas

Ninguna.

## Pendientes para Jeremy

- `programador` debe **re-revisar** `4773b46` y `61c3f3f` (retro-auditoría de código ya aceptado).
- El límite `arquitecto-ecosistema` → `src/systems/**`/`scripts/**` puede resultar estrecho si el
  arquitecto necesita tocar código de sistemas: hoy la vía es proponer y despachar a `programador`.
- Los despachos lanzados **antes** de este cambio no llevan `ECOSISTEMA_ROL_ACTUAL`: la frontera se
  aplica desde el siguiente despacho.
