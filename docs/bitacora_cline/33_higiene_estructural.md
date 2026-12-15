---
tipo: bitacora
estado: vigente
fecha: 2026-12-15
tema: "S2.28: higiene estructural (H-15 y H-14)"
resumen: "Encargo 33c (S2.28): H-15 nombres que no mienten (`llamar_llm_seguro` con alias) y H-14 código muerto borrado (`ACCIONES_SISTEMA`, `config_app`, proxies vacíos, fixtures `dummy`)."
---

# Bitácora — Encargo 33c (S2.28): higiene estructural (H-15 y H-14)

## 1. Tarea

Cerrar la higiene estructural de la auditoría del 14-dic dentro del alcance del encargo 33c:

- **H-15 · nombres que mienten** (§4.6): `llamar_bionic_seguro` → `llamar_llm_seguro` con alias
  deprecado; `src/systems/radar/SKILL.md` → `.cline/skills/auditoria-secretos/SKILL.md`;
  `src/systems/radar/radar_pycache/` fuera del disco y de la vista de git; fixtures `dummy`
  rastreados y sin consumidor.
- **H-14 · código muerto** (§6): `ACCIONES_SISTEMA`, `config_app`, `broadcast_mensaje`,
  `enviar_mensaje_agente` y `delegar_tarea_run_task`.
- **Documentación de cierre** (§7, E3/E4): `BACKLOG.md`, `shared/ESTADO_PROYECTO.md`,
  `docs/bitacora_cline/INDICE.md` y `INDICE.md` regenerado con la herramienta.

**Fuera de alcance (no se tocó):** E4/H-16 (ya hecho en 33b), C3 y la purga de logs (encargo 34),
`_prioridades`/`config_modelos.json` (E2, cerrado en 31), SSOT y su sello, topes, modelos, banco.

> **Nota de nomenclatura:** el `BACKLOG.md` traía las etiquetas **cruzadas** respecto de la
> auditoría (llamaba «H-14» a los nombres que mienten y «H-15» a los documentos superados). Aquí
> se siguió la numeración de la **auditoría** (H-15 = nombres que mienten, H-14 = código muerto) y
> se corrigieron las dos filas del backlog al cerrarlas.

## 2. Tabla de hallazgos

| Hallazgo | Origen | Veredicto | Qué se hizo |
| :--- | :--- | :--- | :--- |
| H-16 / E4 (convención única de pruebas, `qa_verificador` sin rutas fijas) | §7 | **Ya cerrado en 33b** | No se rehizo |
| H-15.1 · `llamar_bionic_seguro` invoca OpenRouter y DeepSeek | §4.6 | **Real** | Renombrada a `llamar_llm_seguro` + alias `llamar_bionic_seguro = llamar_llm_seguro` |
| H-15.2 · `src/systems/radar/SKILL.md` no es el skill del radar | §4.6 | **Real** | `git mv` a `.cline/skills/auditoria-secretos/SKILL.md` con frontmatter de la herramienta Cline |
| H-15.3 · `src/systems/radar/radar_pycache/` dentro del paquete | §4.6 | **Real** (sin rastrear) | Borrado del disco y `radar_pycache/` añadido a `.gitignore` |
| H-15.4 · `impreso_test.txt` y `manuscrito_test.txt` (5 bytes, `dummy`) | §4.6 | **Real, muertos** | `git rm` de los dos fixtures rastreados |
| H-14.1 · `ACCIONES_SISTEMA` definido y nunca leído | §6 | **Real** | Borrado con su comentario |
| H-14.2 · `config_app.AppSettings`/`settings` sin importadores | §6 | **Real** | `git rm src/core/config_app.py` |
| H-14.3 · `broadcast_mensaje` y `enviar_mensaje_agente` vacíos | §6 | **Real** | Borrados de `runner.py`, del import y del `__all__` de la fachada |
| H-14.4 · `delegar_tarea_run_task` («solo lo usan las pruebas») | §6 | **Real** | Borrado de `runner.py`, de la fachada y de `test_reglas_duras.py` |
| `pydantic-settings` queda sin consumidor tras borrar `config_app.py` | Derivado | **Real, fuera de alcance** | No se toca `requirements*.txt` (prohibido); queda como pendiente |


## 3. Verificación previa al borrado (`git grep`)

Regla de oro del encargo: **verifica antes de borrar**. Salida resumida de cada comprobación
*previa* a la edición:

| Símbolo | `git grep` previo | Conclusión |
| :--- | :--- | :--- |
| `ACCIONES_SISTEMA` | `src/core/ejecutor_bionic.py:21` (comentario) y `:22` (definición) + `docs/auditorias/…`, `src/core/docs/EVALUACION…` | Solo la definición en código → **borrar** |
| `broadcast_mensaje` | `src/core/runner.py:460` (def.), `src/core/delegacion.py:107` (import) y `:158` (`__all__`) + docs | Solo fachada → **borrar de ambos** |
| `enviar_mensaje_agente` | `src/core/runner.py:466` (def.), `src/core/delegacion.py:109` (import) y `:172` (`__all__`) + docs | Solo fachada → **borrar de ambos** |
| `delegar_tarea_run_task` | `src/core/runner.py:449` (def.), `src/core/delegacion.py:108`/`:169`, `src/core/test_reglas_duras.py:17`/`:34-36` + docs | Def. + fachada + su prueba → **borrar las tres** |
| `config_app` | `docs/auditorias/…`, `docs/bitacora_cline/11…`, `src/core/docs/EVALUACION…` | Ningún importador → `git rm` |
| `llamar_bionic_seguro` | `guardrails_llm.py:142` (def.), `enrutador.py:236/239/249`, `grafo_genealogia.py:31/130`, `test_guardrails_ecosistema.py` (9 usos) + docs vivos e históricos | Consumidores reales en 3 archivos de código → **renombrar y ajustar**, no borrar |
| `impreso_test` / `manuscrito_test` | `test_grafo_genealogia.py:24/41` (los escribe en `tmp_path`), docs | Sin consumidor de los fixtures rastreados → `git rm` |
| `radar/SKILL.md` | `BACKLOG.md:33`, `INDICE.md:42`, `docs/auditorias/…`, `docs/bitacora_cline/20…`, `src/core/docs/EVALUACION…` | Referencias documentales → mover y actualizar las vivas |
| `radar_pycache` (rastreo) | `git ls-files src/systems/radar/radar_pycache` → **vacío** | No rastreado → borrar del disco + `.gitignore` |

## 4. Archivos tocados

| Archivo | Qué se hizo |
| :--- | :--- |
| `src/core/guardrails_llm.py` | `llamar_bionic_seguro` → `llamar_llm_seguro`; docstring reescrito (OpenRouter/DeepSeek/Bionic); alias `llamar_bionic_seguro = llamar_llm_seguro` con comentario de una línea («alias deprecado»). Se quitaron los comentarios del wrapper viejo. Sin cambios de comportamiento. |
| `src/core/enrutador.py` | Import y llamada al nombre nuevo; docstring del clasificador actualizado. |
| `src/systems/genealogia/grafo_genealogia.py` | Import y llamada al nombre nuevo. |
| `src/core/test_guardrails_ecosistema.py` | Import y 9 llamadas al nombre nuevo; `test_auditoria_estatica_genealogia` y `test_auditoria_estatica_radar` pasan a la aserción sobre `llamar_llm_seguro` (**misma invariante**); nueva prueba del alias. |
| `src/core/runner.py` | Borrados `delegar_tarea_run_task`, `broadcast_mensaje` y `enviar_mensaje_agente` (con su cabecera de sección); import `resolver_modelo_rol` eliminado (quedó sin uso); docstring sin la mención a «los proxies legados de la API de equipos». `log_execution` **se conserva** (sigue usándose en `lanzar_agente_rol`). |
| `src/core/delegacion.py` | Import y `__all__` sin los tres nombres borrados. |
| `src/core/test_reglas_duras.py` | Import sin `delegar_tarea_run_task`; eliminada `test_delegar_tarea_run_task_rol_desconocido_falla`. |
| `src/core/ejecutor_bionic.py` | Borrado `ACCIONES_SISTEMA` con su comentario y el `# ... (rest of file)`. `sys` sigue usándose (`sys.argv`). |
| `src/core/gen_indice_docs.py` | Nueva entrada en `EXCLUSIONES`: `.cline/skills/auditoria-secretos/SKILL.md` con el mismo motivo que las otras seis. |
| `src/core/config_app.py` | **Borrado** (`git rm`). |
| `src/systems/genealogia/impreso_test.txt`, `manuscrito_test.txt` | **Borrados** (`git rm`): fixtures de 5 bytes con `dummy` y sin consumidor. |
| `src/systems/radar/SKILL.md` → `.cline/skills/auditoria-secretos/SKILL.md` | **Movido** con `git mv`; cuerpo conservado (descripción, uso, reglas, mantenimiento) y frontmatter sustituido por `name`/`description` en español. Se añadió una nota de una línea explicando el origen del archivo. |
| `.gitignore` | Entrada `radar_pycache/` junto a `__pycache__/`. |
| `.cline/skills/bionic-local/SKILL.md` | Línea 13: nombre nuevo + alias deprecado; se mantiene la excepción de `ejecutor_bionic.py`. |
| `shared/ontologia_ecosistema.md` | §4: el guardrail se llama `llamar_llm_seguro` (alias deprecado anotado) y sirve a cualquier LLM, no solo Bionic. |
| `src/skills/documentador/SKILL.md` | Línea 33: nombre nuevo + alias deprecado. |
| `src/core/config_guardrails_llm.json` | **Solo** el `_comentario`; ni modelos ni `timeout_minimo` cambiados. |
| `BACKLOG.md` | Filas E4, H-14 y H-15 a **cerrado** con evidencia; rutas `tests/…` corregidas a `src/core/…`; entrada S2.28 en «Cerrado recientemente». |
| `shared/ESTADO_PROYECTO.md` | Fila **S2.28** en el roadmap, rango `S2.11 – S2.28`, resumen de la ficha. `S2.11` y `S2.17` siguen presentes. |
| `docs/bitacora_cline/33_higiene_estructural.md` | **Nuevo** (este archivo). |
| `docs/bitacora_cline/INDICE.md` | Línea nueva para la bitácora 33. |
| `INDICE.md` | Regenerado con `python -m src.core.gen_indice_docs` (nunca a mano). |


## 5. Pruebas tocadas y por qué no se debilitó ninguna

| Prueba | Cambio | Invariante que protege |
| :--- | :--- | :--- |
| `test_auditoria_estatica_genealogia` | `"llamar_bionic_seguro" in content` → `"llamar_llm_seguro" in content` | **La misma**: genealogía sigue invocando el LLM por el guardrail y no por `requests.post` (esa aserción se conserva). Solo cambia el nombre esperado. |
| `test_auditoria_estatica_radar` | `"llamar_bionic_seguro" not in content` → `"llamar_llm_seguro" not in content` | **La misma**: la etapa 1 no habla con el guardrail local, usa `cliente_openrouter`. |
| `test_h15_el_alias_deprecado_sigue_siendo_el_guardrail` (**nueva**) | Añadida | El alias es **la misma función** (`is`) y **sigue fail-closed**: un modelo fuera de la allowlist lanza `ValueError`. Un consumidor externo viejo no puede saltarse el guardrail. |
| `test_delegar_tarea_run_task_rol_desconocido_falla` | **Eliminada** | La invariante fail-closed **no se pierde**: `test_resolver_modelo_rol_desconocido_falla` y `test_construir_comando_rol_desconocido_falla` cubren el mismo camino (la función borrada era un proxy que solo llamaba a `resolver_modelo_rol`). |

Ninguna prueba se relajó: dos aserciones se trasladaron al nombre nuevo (misma invariante) y la
única eliminada era un duplicado de cobertura de una función que ya no existe.

## 6. Números finales

| Medición | Antes | Después |
| :--- | :--- | :--- |
| `pytest -q` | 624 passed, 1 skipped | **624 passed, 1 skipped** (+1 prueba del alias, −1 prueba de la función borrada) |
| `ruff check .` | All checks passed! | **All checks passed!** |
| `candado_ssot --check` | OK | OK (no se selló) |
| `gen_registro_roles --check` / `gen_indice_docs --check` | OK | OK |
| `audit_secrets` | sin hallazgos | sin hallazgos |

> **Sobre el «625» del encargo:** el criterio de aceptación esperaba `625 passed` (624 + 1 del
> alias). El resultado real es **624**: la cuenta del encargo no restó la prueba eliminada en el
> punto 8 (`test_delegar_tarea_run_task_rol_desconocido_falla`, −1). Neto: +1 −1 = 0, así que
> **624 = línea base**, que es lo que exige el criterio («mismo número o más»). Verificado por
> recolección: `test_h15_el_alias_deprecado_sigue_siendo_el_guardrail` **aparece** y
> `test_delegar_tarea_run_task_rol_desconocido_falla` **ya no existe**.

**Revisión agy: omitida por indicación del encargo** (el preámbulo de la tarea 33c la excluye).

## 7. Pendientes para Jeremy

- `pydantic-settings` queda **sin consumidor** al borrar `src/core/config_app.py`. No se tocó
  `requirements*.txt` (prohibido por el encargo): decidir si se retira la dependencia.
- `src/systems/radar/test_ecosistema.db` sigue **en el disco** dentro del paquete (fuera del alcance
  de este encargo). Comprobado: **no está rastreado** (`git ls-files` vacío) y ya lo ignora
  `.gitignore:30` (`*.db`), así que no se colará en un commit; solo molesta en el árbol de trabajo.
- Las menciones históricas a los nombres viejos (`docs/auditorias/2026-12-14_auditoria_integral.md`,
  `src/core/docs/EVALUACION_SISTEMA_Y_MULTIPLEXER.md`,
  `src/systems/genealogia/docs/ARQUITECTURA_GRAFO.md` y las bitácoras 11, 16, 30 y 31) se dejan
  **intactas** a propósito: son registros de lo ocurrido.
- `src/core/test_skills_especialista.py` mantiene la lista `NOMBRES` con los **seis** skills
  previos; el nuevo `.cline/skills/auditoria-secretos/` no está en esa lista (el archivo no figura
  en la lista cerrada de este encargo). Queda como propuesta: incluirlo allí para que su
  frontmatter y su tope de líneas queden vigilados como los demás.

## 8. Revisión del arquitecto, costos reales y propuestas de banco

_(Sección vacía: la completa el arquitecto.)_

