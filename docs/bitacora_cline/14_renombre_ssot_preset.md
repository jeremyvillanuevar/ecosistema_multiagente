---
tipo: bitacora
estado: historico
fecha: 2026-12-12
tema: Encargo 14 (S2.10): renombre SSOT y preset
resumen: Renombre de roles en el SSOT, fusion del auditor y paso al preset de modelos.
---

# Bitácora — Encargo 14 (S2.10): renombre de roles en el SSOT, fusión del auditor y paso al preset

- **Fecha:** 12-dic-2026 (reanudada el 12-dic-2026)
- **Rama:** `semana2`
- **Modo:** camino directo, ejecutado como agente hoja. **Sin push** (lo hace Nexo tras sellar).
- **HEAD de partida:** `dc3a585`
- **Autorización:** la de Jeremy del 12-dic-2026, 22:56 Lima («séllalo»), limitada al diff propuesto en
  `docs/bitacora_cline/12_roles_skills_delegacion.md` («Pendiente para Jeremy (SSOT)»).

## Corte y reanudación (importante)

La primera sesión de este encargo fue **abortada externamente mientras sondeaba agy**, después de aplicar los
pasos A–D en el árbol de trabajo (sin commit). La reanudación **no rehízo lo hecho**: verificó `git status` y
`git diff --stat`, comprobó el contenido de cada cambio contra el encargo, completó lo que faltaba (ver
«Correcciones hechas»), obtuvo el resultado de la revisión de agy que la sesión cortada había lanzado, filtró los
hallazgos, corrió `audit_secrets` y cerró con **commit local**. No hubo cambios perdidos ni duplicados.

## Tarea

Renombrar de verdad los roles en el SSOT (claves de `config_roles_modelos.json` y carpetas `src/skills/`), fusionar
`rol-auditor-max` dentro del arquitecto, pasar los seis roles del mapa a `openrouter/@preset/ejecutor-cohere-fp8`,
dejar `consulta-genealogia` y `asistente-escritorio` con su modelo actual, actualizar código/pruebas/docs activos y
mantener los ids viejos como **alias legados**. El **sello del SSOT queda pendiente de Nexo**: no se ejecutó
`candado_ssot --sellar` ni se tocó `src/core/ssot_gobernanza.json`.

## Mapa aplicado

| Id viejo | Id nuevo (clave SSOT y carpeta) | Modelo final |
|---|---|---|
| `rol-admin` | `despachador` | `openrouter` / `@preset/ejecutor-cohere-fp8` |
| `rol-arquitecto` + `rol-auditor-max` | `arquitecto-ecosistema` | `openrouter` / `@preset/ejecutor-cohere-fp8` |
| `rol-aula` | `programador` | `openrouter` / `@preset/ejecutor-cohere-fp8` |
| `rol-escriba` | `documentador` | `openrouter` / `@preset/ejecutor-cohere-fp8` |
| `rol-investigador` | `investigador-ia` | `openrouter` / `@preset/ejecutor-cohere-fp8` |
| `rol-vigia` | `control-costos` | `openrouter` / `@preset/ejecutor-cohere-fp8` |
| `rol-genealogia` | `consulta-genealogia` | **sin cambio**: `openrouter` / `deepseek/deepseek-v4.1-flash` |
| `rol-ejecutor` | `asistente-escritorio` | **sin cambio**: `deepseek` / `deepseek-flash` |

Prioridades, `enrutable`, descripciones y ejemplos se conservaron; `despachador` sigue con `enrutable: false` y
`_enrutamiento.rol_fallback` pasó a `arquitecto-ecosistema`.

## Detalle de la fusión (`arquitecto-ecosistema`)

- Se tomó la entrada de `rol-arquitecto` (prioridad `max`) y se le **agregaron al final** los 6 `ejemplos` de
  `rol-auditor-max`, sin duplicados.
- `descripcion` extendida: «Arquitectura, estructura y gobernanza de código, incluida la auditoría de seguridad de
  agentes.» (texto que `gen_registro_roles` propagó a `shared/REGISTRO_ROLES.md`).
- La entrada `rol-auditor-max` se eliminó del SSOT y su carpeta con `git rm -r`.
- Su contenido útil se fusionó en `src/skills/arquitecto-ecosistema/SKILL.md` bajo
  `## Auditoría de seguridad (fusionado de rol-auditor-max, S2.10)`: misión, checklist (guardrails, inyección de
  prompts/escalada de permisos, fugas de secretos, llaves/`.env`, agentes autónomos) y restricciones. **Sin** el
  bloque «MODELO REQUERIDO» del auditor y sin secciones ya presentes.
- Genealogía intacta: en `consulta-genealogia` solo cambió el nombre de la carpeta (`git mv`) y las referencias de
  id/ruta; ni una regla, ni el modelo, ni el contenido de `ESPECIFICACION_DATOS.md`, `GUARDRAILS.md`, `ONTOLOGIA.md`
  y `OPERACIONES.md` (solo se renombró la carpeta).

## Decisión de alias (Paso C)

`src/core/roles_operativos.json` quedó con:

- `roles`: claves = ids nuevos, cada una con su lista de `skills` (se quitó `id_ssot`, ya no aplica).
- `alias_legados`: mapa de cada id viejo al nuevo, **incluido** `"rol-auditor-max": "arquitecto-ecosistema"`, porque
  bitácoras, docs históricos y el ledger de idempotencia usan los ids viejos.

`delegacion.normalizar_rol` devuelve el id nuevo para un id nuevo, traduce el alias legado y deja intacto un id
desconocido (que después falla con `RolDesconocidoError`, sin fallback silencioso); `skills_de_rol` acepta ambos.
`enrutador._FALLBACK_DEFECTO`, `ejecutor_bionic.SKILL_PATH` y `candado_ssot.ROL_DUENO_SSOT` apuntan a los ids nuevos.

## Modelos finales por rol (SSOT)

`despachador`, `arquitecto-ecosistema`, `programador`, `documentador`, `investigador-ia` y `control-costos` →
`openrouter` / `@preset/ejecutor-cohere-fp8` (agregado a `config_guardrails_llm.json["modelos"]` para que el guardrail
no lo bloquee fail-closed). `consulta-genealogia` → `openrouter` / `deepseek/deepseek-v4.1-flash`.
`asistente-escritorio` → `deepseek` / `deepseek-flash`.

## Lo que NO cambió

- **`_prioridades`**: el encargo prohíbe cambiarlo; se conservó tal cual (se restauró además su formato compacto
  original para no ensuciar el diff). Sigue apuntando a `deepseek/deepseek-v4.1-flash` en `low`/`mid`/`max`, lo que
  ya no coincide con los modelos por rol. **Pendiente para Jeremy** (agy lo señaló; ver tabla).
- **Docs históricos y bitácoras 09–13**, `DICTAMEN_ENRUTAMIENTO_session_1796589024471_3iomt.md`,
  `EVALUACION_SISTEMA_Y_MULTIPLEXER.md`, `PROMPT_INVESTIGACION_MULTIPLEXER.md`, `shared/RADAR_TECNOLOGICO.md`,
  `src/systems/radar/test_radar_tabla.py`: intactos (registro histórico).
- **`src/core/ssot_gobernanza.json`**: sin cambios (`git status` limpio para ese archivo).
- `MAX_DEPTH` / `ECOSISTEMA_DELEGATION_DEPTH`: sin tocar.


## Archivos

- SSOT y guardrail: `src/core/config_roles_modelos.json`, `src/core/config_guardrails_llm.json`
- Skills (con `git mv`): `src/skills/despachador/` (SKILL, FINOPS, PROTOCOLOS), `arquitecto-ecosistema/`,
  `programador/`, `documentador/`, `investigador-ia/`, `control-costos/`, `consulta-genealogia/` (5 archivos),
  `asistente-escritorio/`; `git rm` de `src/skills/rol-auditor-max/`
- Código: `src/core/roles_operativos.json`, `delegacion.py`, `enrutador.py`, `ejecutor_bionic.py`, `candado_ssot.py`
- Pruebas: `src/core/test_paridad_roles_modelos.py`, `test_enrutador.py`, `test_gate_modelos.py`,
  `test_delegacion.py`, `test_ejecutor_bionic.py`, `test_candado_ssot.py`, `src/systems/genealogia/test_config_ssot.py`,
  `tests/test_roles_operativos.py`
- Docs activos: `shared/REGISTRO_ROLES.md` (regenerado), `shared/ontologia_ecosistema.md`,
  `shared/RUNBOOK_PUBLICACION_GITHUB.md`, `shared/RUNBOOK_REDESPLIEGUE.md`, `.clinerules`,
  `src/core/docs/ARQUITECTURA_CIRCUITO_DELEGACION.md`, `ARQUITECTURA_ENRUTAMIENTO_DINAMICO.md`,
  `ARQUITECTURA_GOBERNANZA_MODELOS.md`, `src/systems/genealogia/docs/ARQUITECTURA_GRAFO.md`,
  `src/systems/genealogia/config.py` (solo textos/rutas)
- `docs/bitacora_cline/14_renombre_ssot_preset.md` (este archivo)

## Pruebas antes (línea base de la reanudación)

- `pytest -q`: **1 failed, 309 passed** — solo el fallo previo y ajeno del sello
  (`test_candado_ssot::test_ssot_vigente_coincide_con_el_sello_autorizado`). No se tocó.
- `ruff check .`: **All checks passed!**
- Nota: la sesión cortada no dejó registrada la línea base previa a los cambios; esta es la medida del árbol con
  los pasos A–D aplicados. El encargo ya declaraba esa falla como esperada y ajena.

## Pruebas después

- `pytest -q`: **1 failed, 309 passed** — idéntico; la única falla sigue siendo la del sello, que **Nexo** debe
  resolver al sellar. Ninguna otra prueba falla.
- `ruff check .`: **All checks passed!**
- `audit_secrets`: «No se encontraron secretos evidentes» (exit 0); sin `POSIBLE SECRETO`.
- Aceptación ejecutada:
  - `--agent programador --task "x" --dry-run` → `openrouter` / `@preset/ejecutor-cohere-fp8` y system prompt de
    `src/skills/programador/`.
  - `--agent rol-aula --task "x" --dry-run` → **idéntico** a `programador` (alias legado).
  - `--agent consulta-genealogia --task "x" --dry-run` → `openrouter` / `deepseek/deepseek-v4.1-flash`.
  - `git ls-files src/skills`: sin carpetas `rol-*`.
  - `git grep -n "rol-"`: solo en docs históricos, bitácoras, `alias_legados`, `ssot_gobernanza.json` (sello viejo,
    pendiente de Nexo) y pruebas de compatibilidad/desconocidos.

## Revisión con agy

- **Código:** 0 (LISTO). **Duración:** 178 s. **Diff revisado:** 109 674 caracteres (cambios contra `origin/semana2`,
  incluidos los no commiteados). **Cuota:** Gemini semanal 98 %, 5 h 93 % → 91 %; Claude/GPT 100 % (sin cambio).
- Lanzada por la sesión cortada; la reanudación solo consultó `-Estado` (no se pidió una segunda revisión).

| Hallazgo | Gravedad agy | Veredicto | Motivo | Acción |
|---|---|---|---|---|
| `test_paridad_roles_modelos.py:33`: `_PATRON_ROL` demasiado amplio; capturaría cualquier palabra entre backticks | media | **Real** (robustez de prueba) | La prueba pasaba, pero cualquier backtick en minúsculas del `.md` rompería la paridad | Patrón anclado a la 1.ª columna de la tabla; la aserción no se debilitó |
| `arquitecto-ecosistema/SKILL.md:19`: la regla de alcance («solo arquitectura o estructura») contradice la sección de auditoría de seguridad fusionada | media | **Real** | Con la fusión, el rol debe poder auditar seguridad; la regla se lo prohibía | Regla ampliada a «arquitectura, estructura o auditoría de seguridad de agentes» |
| `config_roles_modelos.json:16-23`: `_prioridades` desincronizado con los modelos por rol | baja | **Fuera de alcance** | El encargo prohíbe explícitamente cambiar `_prioridades` y pide anotarlo como pendiente | No se tocó (solo se restauró su formato compacto); anotado como pendiente |
| `despachador/SKILL.md:8`: la `Justificación` sigue citando DeepSeek con el modelo ya en el preset | baja | **Real** | El bloque «MODELO REQUERIDO» debe coincidir con el SSOT; la justificación lo contradecía | Justificación actualizada al preset |
| `programador/SKILL.md:7`: idem | baja | **Real** | Idem | Justificación actualizada al preset |

## Correcciones hechas (esta reanudación)

1. `programador/SKILL.md` y `despachador/SKILL.md`: `Justificación` alineada con `@preset/ejecutor-cohere-fp8`.
2. `arquitecto-ecosistema/SKILL.md`: regla de alcance ampliada para incluir la auditoría de seguridad fusionada.
3. `test_paridad_roles_modelos.py`: `_PATRON_ROL` anclado a la primera columna de la tabla (más estricto, no más laxo).
4. `config_roles_modelos.json`: `_prioridades` restaurado a su formato compacto original (contenido idéntico).

## Dependencias nuevas

Ninguna. No se tocó `requirements*.txt`.

## Costo estimado

Corrida larga (renombre en ~40 archivos) dentro de la excepción del encargo (tope US$ 0.25). La revisión de agy no
tuvo costo monetario medido para el proyecto (consumo de cuota Gemini: ~2 % de la ventana de 5 h). Por debajo del tope.

## Pendientes para Jeremy / Nexo

- **Sellar el SSOT**: `python -m src.core.candado_ssot --sellar --rol arquitecto-ecosistema --task "..."` por la vía
  autorizada (Nexo, no esta corrida). Mientras no se selle, `test_ssot_vigente_coincide_con_el_sello_autorizado`
  seguirá fallando, como estaba previsto. **Actualización 13-dic:** sellado en `eb3de90`; el test ya pasa.
- **`_prioridades`** sigue en `deepseek/deepseek-v4.1-flash` (prohibido cambiarlo en este encargo).
- **`docs/bitacora_cline/INDICE.md`** no lista esta bitácora 14: el encargo no incluye ese archivo en su lista.
  Agregarla cuando corresponda.
