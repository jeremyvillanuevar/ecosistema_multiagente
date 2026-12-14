---
tipo: bitacora
estado: historico
fecha: 2026-12-12
tema: Encargo 12 (S2.8): roles, skills y delegacion
resumen: Nombres de rol aprobados, varias skills por rol, delegacion como camino normal y guarda de push.
---

# Bitácora — Encargo 12 (S2.8): nombres de rol aprobados, varias skills por rol, delegación como camino normal y guarda de push

- **Fecha:** 12-dic-2026
- **Rama:** `semana2`
- **Modo:** camino directo (agente hoja con el bucle completo de `.cline/rules/flujo_autonomo.md`, versión anterior al cambio).
- **HEAD de partida:** `bc74461`

## Tarea
Cuatro cambios pedidos por Jeremy (nombres aprobados el 9-dic): (1) los roles se llaman por su **nombre operativo**,
(2) cada rol puede cargar **varias skills** de `.cline/skills/` bajo demanda, (3) con un encargo, la sesión raíz actúa
como **despachador liviano** y delega **un salto** al programador con `src.core.delegacion` (nuevo `--task-file`), y
(4) el push pasa por una **guarda dura** (`scripts/push_semana2.ps1`).

## Archivos
- `src/core/roles_operativos.json` (nuevo)
- `src/core/delegacion.py` (editado)
- `src/core/test_delegacion.py` (editado: solo se agregaron pruebas)
- `tests/test_roles_operativos.py` (nuevo, 5 pruebas)
- `scripts/push_semana2.ps1` (nuevo)
- `tests/test_push_semana2.py` (nuevo, 6 pruebas)
- `.cline/rules/flujo_autonomo.md` (editado: líneas 3-5 y paso 10 del bucle; nada más)
- `.clinerules` (editado: solo la lista «Protocolo de Roles»)
- `src/skills/rol-{admin,arquitecto,aula,escriba,investigador,vigia,genealogia,ejecutor}/SKILL.md` (editados, paso D)
- `docs/bitacora_cline/12_roles_skills_delegacion.md` (este archivo)

## Pruebas antes (línea base)
- `pytest -q`: **1 failed, 282 passed** — solo el fallo previo y ajeno del sello
  (`test_candado_ssot::test_ssot_vigente_coincide_con_el_sello_autorizado`). No se tocó.
- `ruff check .`: **All checks passed!**


## Mapa aplicado (Paso A)
`src/core/roles_operativos.json` es un archivo **nuevo y NO sellado**: el SSOT sigue siendo `config_roles_modelos.json`
y sus claves (`id_ssot`) **no se renombraron**.

| Nombre operativo | id_ssot (sin cambios) | Skills de `.cline/skills/` |
|---|---|---|
| `despachador` | `rol-admin` | cline-cli, agy-antigravity |
| `arquitecto-ecosistema` | `rol-arquitecto` | cline-cli, openrouter, python-pytest-ruff |
| `programador` | `rol-aula` | python-pytest-ruff, sqlite, openrouter, agy-antigravity, bionic-local |
| `documentador` | `rol-escriba` | cline-cli |
| `investigador-ia` | `rol-investigador` | openrouter, cline-cli |
| `control-costos` | `rol-vigia` | openrouter, sqlite, python-pytest-ruff |
| `consulta-genealogia` | `rol-genealogia` | sqlite |
| `asistente-escritorio` | `rol-ejecutor` | bionic-local |

`rol-auditor-max` **no tiene nombre nuevo propio** (su fusión en `arquitecto-ecosistema` exige quitarlo del SSOT):
queda fuera y se anota como pendiente.

## Qué cambió en `src/core/delegacion.py` (Paso B)
- `cargar_roles_operativos()`, `normalizar_rol()`, `nombre_operativo()`, `skills_de_rol()` (aceptan alias o id del SSOT).
  Un id desconocido se devuelve igual: `resolver_modelo_rol` sigue lanzando `RolDesconocidoError` (**sin fallback**).
- `construir_comando()` normaliza el rol y agrega, **después del SKILL.md y antes** del `_GUARDRAIL_TERMINAL`, un bloque
  **fijo** `## SKILLS DISPONIBLES (bajo demanda)` (texto estable: no rompe la caché del prompt).
- `lanzar_agente_rol()` normaliza **al inicio** (antes del cortacircuito, la idempotencia y el comando), así
  `--agent programador` y `--agent rol-aula` comparten la **misma clave de idempotencia**; el dict de salida lleva
  `nombre_operativo` cuando existe.
- `--task-file RUTA` (excluyente con `--task`; el archivo debe existir) arma la tarea
  `Lee y ejecuta exactamente las instrucciones de <ruta absoluta>. Sigue el circuito de tu SKILL.md.`
- **Despacho omitido:** si el resultado trae `"omitido": True`, imprime el JSON, escribe el aviso en **stderr**
  (`AVISO: despacho omitido por idempotencia ...`) y sale con **código 3** (antes salía 0 sin avisar).
- No se tocaron `MAX_DEPTH`, el guardrail terminal, el monitor ni la procedencia.

## Reglas y skills (Pasos D y E)
- Los 8 SKILL de rol llevan una línea `**Nombre operativo:** ...` bajo el título; no se cambió el bloque
  «MODELO REQUERIDO» (la paridad lo exige) ni el `name:` del frontmatter.
- `rol-aula` (programador) ganó la sección «Circuito del ejecutor» (rama, alcance, pruebas, agy una vez, secretos,
  bitácora + commit local **sin push**, tope y prohibición de re-delegar).
- `rol-admin` (despachador) ganó «Modo encargo (despachador liviano)»: un salto con `--task-file`, `--monitor`,
  verificación y `push_semana2.ps1`.
- `.cline/rules/flujo_autonomo.md`: las líneas 3-5 ahora describen el **camino normal de un salto** (raíz = despachador
  liviano; hijo = agente hoja sin push; excepción = camino directo). El paso 10 usa la guarda. **Nada más cambió**
  (la sección de skills y la de «Etapa 2» quedan igual). Se conserva la frase literal `git push origin semana2` dentro
  del paso 10 para no romper `tests/test_revisor_agy.py` (archivo fuera del alcance de este encargo).
- `.clinerules`: solo la lista «Protocolo de Roles» (nombres operativos + su id del SSOT).

## Guarda de push (Paso F)
`scripts/push_semana2.ps1` sube **siempre** `origin semana2` y aborta con código 1 si: sobran argumentos, la rama actual
no es `semana2`, falta `.venv\Scripts\python.exe`, la auditoría de secretos sale ≠ 0 o imprime `POSIBLE SECRETO`, o hay
cambios rastreados sin commit. `-SoloVerificar` hace todo y no sube. No hay banderas libres ni reescritura de historia.

## Pruebas después
- `pytest -q`: **1 failed, 306 passed** — el mismo fallo previo del sello y **24 pruebas nuevas en verde**.
- `ruff check .`: **All checks passed!**
- `audit_secrets`: sin `POSIBLE SECRETO`.
- Aceptación: `--agent programador --dry-run` muestra el comando de `rol-aula` (mismo `--provider/--model`), con el
  bloque de skills, y `--agent despachador --dry-run` el de `rol-admin` (verificado a mano y en las pruebas).

## Pendiente para Jeremy (SSOT) — diff propuesto, NO aplicado
El SSOT sellado (`src/core/config_roles_modelos.json`, sello en `src/core/ssot_gobernanza.json`) no se toca en esta
tarea. Dos cambios quedan propuestos para que los haga el arquitecto y los selle Jeremy:

**(1) Modelo de los roles al preset probado por Nexo (`@preset/ejecutor-cohere-fp8`), excepto `rol-genealogia`.**
Roles que hoy usan `deepseek/deepseek-v4.1-flash`: `rol-admin`, `rol-arquitecto`, `rol-auditor-max`, `rol-aula`,
`rol-escriba`, `rol-investigador`, `rol-vigia`. `rol-ejecutor` usa `deepseek/deepseek-flash` (API directa) y no entra.
```diff
--- a/src/core/config_roles_modelos.json
+++ b/src/core/config_roles_modelos.json
@@ "roles": {
-    "rol-admin":      { "provider": "openrouter", "model": "deepseek/deepseek-v4.1-flash", ... }
-    "rol-arquitecto": { "provider": "openrouter", "model": "deepseek/deepseek-v4.1-flash", ... }
-    "rol-auditor-max":{ "provider": "openrouter", "model": "deepseek/deepseek-v4.1-flash", ... }
-    "rol-aula":       { "provider": "openrouter", "model": "deepseek/deepseek-v4.1-flash", ... }
-    "rol-escriba":    { "provider": "openrouter", "model": "deepseek/deepseek-v4.1-flash", ... }
-    "rol-investigador":{ "provider": "openrouter", "model": "deepseek/deepseek-v4.1-flash", ... }
-    "rol-vigia":      { "provider": "openrouter", "model": "deepseek/deepseek-v4.1-flash", ... }
+    "rol-admin":      { "provider": "openrouter", "model": "@preset/ejecutor-cohere-fp8", ... }
+    "rol-arquitecto": { "provider": "openrouter", "model": "@preset/ejecutor-cohere-fp8", ... }
+    "rol-auditor-max":{ "provider": "openrouter", "model": "@preset/ejecutor-cohere-fp8", ... }
+    "rol-aula":       { "provider": "openrouter", "model": "@preset/ejecutor-cohere-fp8", ... }
+    "rol-escriba":    { "provider": "openrouter", "model": "@preset/ejecutor-cohere-fp8", ... }
+    "rol-investigador":{ "provider": "openrouter", "model": "@preset/ejecutor-cohere-fp8", ... }
+    "rol-vigia":      { "provider": "openrouter", "model": "@preset/ejecutor-cohere-fp8", ... }
```
El **mismo** cambio va en el bloque «MODELO REQUERIDO» de esos 7 SKILL (`- **Modelo:** \`openrouter/deepseek/deepseek-v4.1-flash\``
→ `- **Modelo:** \`openrouter/@preset/ejecutor-cohere-fp8\``), porque `test_paridad_roles_modelos` exige que coincidan.
Además falta la entrada del preset en `src/core/config_guardrails_llm.json["modelos"]` (hoy tiene
`qwen2.5-coder-7b-instruct`, `openai/gpt-4o-mini`, `anthropic/claude-haiku-5.5`, `anthropic/claude-sonnet-5.5`,
`google/gemini-3.5-flash-lite`, `deepseek/deepseek-v4.1-flash`, `deepseek-flash`): sin ella el guardrail lo bloquea
fail-closed.

**(2) Renombrar claves del SSOT y carpetas de `src/skills/` a los nombres operativos y fusionar `rol-auditor-max`.**
```diff
- claves de "roles" y carpetas src/skills/rol-*: rol-admin -> despachador, rol-arquitecto -> arquitecto-ecosistema,
-   rol-aula -> programador, rol-escriba -> documentador, rol-investigador -> investigador-ia, rol-vigia -> control-costos,
-   rol-genealogia -> consulta-genealogia, rol-ejecutor -> asistente-escritorio
- eliminar rol-auditor-max (fusionado en arquitecto-ecosistema)
+ (mismo contenido, sin `id_ssot` en roles_operativos.json: pasarian a ser los nombres definitivos)
```
Ambos van por la vía del arquitecto y el sello de Jeremy. **Nada de esto se aplicó aquí.**

## Nota sobre la aceptación
La aceptación pide «carpetas `src/skills/rol-*` sin cambios». Se cumple en el sentido de **no renombrar, agregar ni
quitar carpetas**: los únicos cambios dentro de ellas son las líneas del paso D (nombre operativo y las dos secciones
nuevas), que el propio encargo ordena. `config_roles_modelos.json` y `ssot_gobernanza.json` quedan **intactos**.

## Revisión con agy
- **Código:** 0 (LISTO). **Duración:** 185 s. **Cuota:** Gemini 99%→98% semanal; Claude/GPT sin uso.
- **Hallazgos:** 2 (ninguno alto).

| Hallazgo | Gravedad agy | Veredicto | Motivo | Acción |
|---|---|---|---|---|
| `--task-file` se acepta junto con `--auto`, pero la tarea pasa a ser una instrucción fija con la ruta: el enrutador por significado no tiene la consulta real y elegiría el rol mal | media | **Real** | Ocurre con una entrada plausible (`--auto --task-file encargo.md`): el ruteo se haría sobre un texto fijo, en silencio | Corregido: `--task-file` exige `--agent` (`parser.error`, fail-closed) + prueba `test_task_file_con_auto_es_error` |
| La exclusión mutua `--task`/`--task-file` usa verdad booleana: `--task ""` o `--task-file ""` la evaden y `--task-file ""` da un mensaje genérico | baja | **Real** | Reproducible, aunque no pierde datos ni corrompe estado | Corregido: comparaciones con `is not None` y rechazo explícito de la ruta vacía + prueba `test_task_file_con_ruta_vacia_es_error` |

Descartados: ninguno. Fuera de alcance: ninguno.


## Dependencias nuevas
Ninguna. No se tocó `requirements*.txt`.

## Costo estimado
Corrida directa con el modelo del preset de la sesión; por debajo del tope excepcional de US$ 0.15 de esta tarea.

