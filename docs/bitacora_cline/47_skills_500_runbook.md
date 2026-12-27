---
tipo: bitacora
estado: historico
fecha: 2026-12-26
tema: Revisión de los 8 SKILL.md, sello y límite de 500 líneas
resumen: Dictamen rol por rol de los 8 SKILL.md con correcciones aplicadas y selladas, reparto de autoridad SkillOpt/Jeremy, ubicación del runbook de usuario y arreglo del límite de 500 líneas del despacho.
---

# 47 — SKILLs, runbook de usuario y la regla de las 500 líneas

**Rol:** `arquitecto-ecosistema`. **Nivel:** 2 en las escrituras de `SKILL.md`/gobernanza
(aprobado por Jeremy en el propio encargo: `--aprobado-por Jeremy`); Nivel 1 en `src/core/**`.
**Encargo:** `logs/encargo_skills_500_runbook.md`. **Sin push** (la línea es `PER1`).

## A) Veredicto de los 8 `SKILL.md`

| Rol | Veredicto | Qué se corrigió |
| :--- | :--- | :--- |
| `despachador` | **corregido** | El cierre mandaba a verificar contra `origin/semana2` y a subir con `scripts/push_semana2.ps1`, que publica en la rama **congelada**. Ahora: verificación con `git diff --name-only` y cierre **sin push** en `PER1`, con el push parametrizado pendiente de `programador`. Añadido `Nivel 2` (ninguno) y `Dueño`. |
| `arquitecto-ecosistema` | **OK** (con el cambio previo aprobado) | `PER1` como rama de trabajo y `semana2` intocable: coherente con `docs/POLITICA_RAMAS.md`. Añadidos `Nivel 2` (lista del SSOT) y `Dueño`. |
| `programador` | **corregido** | El circuito del ejecutor exigía la rama `semana2` (congelada) ⇒ el rol se detenía en el paso 1 en esta PC. Ahora `PER1`/`sesion/<slug>`. El cierre decía "sin push: lo hace la sesión raíz con `push_semana2.ps1`" ⇒ ahora commit local y push a `PER1` pendiente de este rol. Añadidos `Nivel 2` (ninguno) y `Dueño`. |
| `documentador` | **corregido** | El documento describía a un **ingeniero de genealogía** (`sys2_genealogia/`, GEDCOM 5.5.1), no al dueño de `docs/**` y runbooks. Reescritos identidad, foco y justificación; la sección `### Restricciones` estaba **vacía**; la ruta `sys2_genealogia/guardrails_genealogia.py` **no existe** (la real es `src/systems/genealogia/guardrails_genealogia.py`). Añadido `Nivel 2`: `shared/PROTOCOLOS_OPERATIVOS.md`. |
| `control-costos` | **corregido** | Citaba `sys2_genealogia/guardrails_genealogia.py` (ruta inexistente). Añadidos `Nivel 2` (ninguno) y `Dueño`. |
| `investigador-ia` | **corregido** | Reportaba "al Admin": ahora nombra el rol del SSOT (`despachador`). Añadidos `Nivel 2` (ninguno) y `Dueño`. Es el único con frontmatter, y se respeta. |
| `consulta-genealogia` | **corregido** | Su índice listaba `SKILL.md` como si viviera en `src/systems/genealogia/` (ahí no está). Ahora cita la ruta real. Añadidos `Nivel 2` (ninguno: `solo_lectura`) y `Dueño`. |
| `admin-genealogia` | **OK** (con el cambio previo aprobado) | La tabla "Separación de roles" nombraba un rol **inexistente** (`investigador-genealogia`) y **duplicaba** la matriz. Sustituida por un puntero a `shared/REGISTRO_ROLES.md` + el rol real (`consulta-genealogia`). Añadidos `Nivel 2` (`*.ged`, `*.gedcom`, con los conteos derivados como Nivel 1) y `Dueño`. |

Chequeos comunes que pasaron los 8: modelo y prioridad de ADR-001 (`@preset/ejecutor-cohere-fp8`,
`max` en `despachador`/`arquitecto`, `mid` en el resto), frontera propia apuntando a la matriz
única, reglas duras (secretos, shell, git), agente hoja sin re-delegar, y ningún `SKILL.md`
promete algo que el código no tenga.

## B) Los tres fuera de flujo: aprobados y sellados (no van a SkillOpt)

Los tres cambios son decisiones de gobernanza verificables, no conductas medibles: se aprueban y
se sellan como `manual:` (tabla y criterio de derivación en `docs/GOBIERNO_SKILLS.md` §6-§7).
Reparto de autoridad, en una línea: **SkillOpt es el vehículo** (lección → propuesta → banco
antes/después) y **la aprobación es de Jeremy/Nexo** (`REVISORES_VALIDOS` en
`src/systems/skillopt/lecciones.py`); el sello lo **firma el dueño del `SKILL.md`** con la
aprobación ya dada. Las cuatro correcciones nuevas quedan registradas como lecciones `pendiente`
(L018-L021) para que SkillOpt las vea.

## C) Dónde vive el runbook del usuario

**Decisión:** un runbook **por repositorio**, en `docs/`, nunca en `shared/` y nunca en el
arranque.

| Repo | Ruta | Quién lo escribe |
| :--- | :--- | :--- |
| `Ecosistema_Multiagente` | `docs/runbooks/RUNBOOK_USUARIO.md` | `documentador` (dueño de `docs/**` y runbooks) |
| `genealogia-familiar` | `docs/runbooks/RUNBOOK_USUARIO.md` | `documentador`, con el visto bueno de `admin-genealogia` (es su workspace) |

Por qué no en `shared/`: ahí viven los runbooks de **operación del ecosistema** que ambos repos
necesitan (llaves, protocolos); un runbook de usuario es documentación descriptiva de un repo y su
sitio es el `docs/` de ese repo. Por qué no en `AGENTS.md`: el arranque tiene tope (≤ 120 líneas) y
el runbook no es requisito de arranque — el agente descubrió el flag nuevo con `--help`, no lo
necesitó.

**Enlace (una línea, no un bloque):** en el §1 de cada `AGENTS.md`,
`- **Runbook del usuario:** [docs/runbooks/RUNBOOK_USUARIO.md](docs/runbooks/RUNBOOK_USUARIO.md)`.
**Mantenimiento:** lo actualiza `documentador` cuando cambie un flag o un paso, con la compuerta
`gen_indice_docs --check` (el documento lleva frontmatter con `resumen` para su ficha) y
`memoria_check --check`. El runbook **no** se cita desde los `SKILL.md`: el agente usa `--help`.

**Estado:** encargo redactado y **no ejecutado** (esta sesión es agente hoja: no despacha, y
`docs/**` no es mi frontera). El encargo completo, listo para despachar a `documentador`, está en
`logs/encargo_runbook_usuario.md`. Guion: (1) qué es el ecosistema y qué rol hace
qué, con puntero a `shared/REGISTRO_ROLES.md`; (2) cómo se lanza un encargo (`sesion_raiz` o
`delegacion --agent|--auto --task-file`, `--detach --espera 18`) y cómo se vigila (`--monitor
--desacoplado` / `--estado`); (3) qué significa cada código de salida (2, 3, 4, 5, 6, 7, 8);
(4) dónde quedan los rastros (`logs/deleg_*`, ledger, procedencia); (5) cómo se cierra (`PER1`,
commit por nombre, compuerta, sin push a `semana2`).

## D) La regla de las 500 líneas

1. **Qué es `delegacion.py`:** la fachada CLI del despacho (resuelve opciones y delega en
   `runner`, `monitor`, `ledger`). **Por qué el límite:** una fachada que crece está guardando
   lógica que debería estar en un módulo testeable por separado.
2. **Por qué se rompió:** el refactor de otra sesión añadió cinco módulos pero dejó el parseo de
   frenos y el **aviso de override** dentro de la fachada, que llegó a **507** líneas; y
   `frenos_cli.avisar_override_minutos` ya existía, duplicado en línea.
3. **Arreglo aplicado** (`src/core/**`, mi frontera): la fachada invoca
   `frenos_cli.avisar_override_minutos` (una copia menos) y el bloque de opciones de
   motor/llave/flujo se movió a `src/core/cli_opciones.py`. `delegacion.py`: **486 líneas**.
4. **Cobertura:** la prueba cubre ahora los **15 módulos** del despacho (los 8 previos + los 5
   nuevos + `monitor_desacoplado` + `cli_opciones`) y falla si un módulo de la lista desaparece.
5. **Mensaje:** el `assert` nombra **quién mueve el código** (`arquitecto-ecosistema` decide el
   reparto, `programador` implementa) y advierte que pasar código a un módulo nuevo sin adelgazar
   el de origen no arregla nada.

**No commiteado a propósito:** `src/core/delegacion.py` y `src/core/test_delegacion.py` (y por
tanto `src/core/cli_opciones.py`) quedan **aplicados en el árbol** porque esos dos archivos ya
traen 18 y 76 líneas del refactor de otra sesión: commitearlos por nombre arrastraría trabajo
ajeno, que el encargo prohíbe. El arreglo viaja con el commit de ese refactor.

## Compuerta (evidencia)

| Comando | Resultado |
| :--- | :--- |
| `python -m src.core.skillopt_gobierno --check` | **RC 0** — «Gobierno de SKILL.md OK (8 roles con procedencia)» |
| `pytest -q src/core/test_delegacion.py` | **107 passed** (incluye el límite de 500 líneas con los 15 módulos) |
| `pytest -q` (suite completa) | **1355 passed, 10 skipped** (73 s) |
| `ruff check .` | **All checks passed** |
| `qa_verificador --qa-suite` | **RC 0** (ruff exit 0 + pytest exit 0; 1355 passed, 10 skipped) |
| `gen_registro_roles --check` / `gen_indice_docs --check` / `memoria_check --check` | RC 0 los tres |
| `candado_ssot --check` | RC 0 (SSOT intacto: no se tocó) |
| `audit_secrets` | RC 0 (sin secretos) |
| `politica_ramas --check` | **RC 2** — el árbol tiene 60+ cambios sin commitear **de otra sesión**; no se commitean (prohibido por el encargo). Los míos van por nombre. |

## Pendientes (dueño)

1. `programador`: commitear el refactor del despacho **con** el arreglo de la fachada ya aplicado
   y `cli_opciones.py`; añadir `skillopt_gobierno --check` y `politica_ramas --check` a la
   compuerta de `scripts/push_semana2.ps1` y parametrizar el push a `PER1`.
2. `documentador`: escribir los dos `RUNBOOK_USUARIO.md` (§C) y añadir la línea de enlace en cada
   `AGENTS.md` (el de este repo está modificado por otra sesión: el enlace entra en su commit).
3. `arquitecto-ecosistema`: al abrir la próxima ventana de SSOT, añadir `docs/GOBIERNO_SKILLS.md`
   al `nivel_2_en` de este rol (hoy la norma se escribe aquí por encargo explícito, pero la matriz
   no lo declara) y revisar si la prosa Nivel 2 de `admin-genealogia` sobre `AGENTS.md`/
   `decisiones.md` del workspace de genealogía debe figurar en su `escribe_en`.

