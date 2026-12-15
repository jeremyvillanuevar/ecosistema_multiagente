---
tipo: bitacora
estado: vigente
fecha: 2026-12-15
tema: "S2.28: higiene estructural (E4/H-16, H-15 y H-14)"
resumen: "Encargo 33 (S2.28): convención única de pruebas en src/**/test_*.py (E4/H-16), H-15 nombres que no mienten (llamar_llm_seguro con alias) y H-14 código muerto borrado."
---

# Bitácora — Encargo 33 (S2.28): higiene estructural (E4/H-16, H-15 y H-14)

Esta bitácora cubre los **dos despachos** del encargo 33: **33b** (E4/H-16, §1b) y **33c**
(H-15 y H-14, §1 a §7). Las secciones §1–§7 son de 33c; §1b documenta 33b.

## 1b. Alcance E4/H-16 (despacho 33b): convención única de pruebas

**Decisión del arquitecto:** toda prueba vive dentro de `src/`, junto al paquete que prueba, con
nombre `test_*.py`; **`tests/` desaparece**. Mover la minoría (10 archivos frente a 36) es el menor
churn y el menor riesgo, y `pytest.ini` deja de declarar dos raíces. Las pruebas de gobernanza del
repositorio (CI, push, revisor de diff, roles, skills, logging) van a `src/core/`, que es el paquete
de gobernanza; las de genealogía a `src/systems/genealogia/`.

| Archivo | Qué se hizo |
| :--- | :--- |
| `tests/test_{arquitectura_router,ci_config,enrutamiento_real,logging,push_semana2,revisor_agy,roles_operativos,skills_especialista}.py` | `git mv` a `src/core/`; los seis que calculan la raíz con `Path(__file__).resolve().parents[1]` pasan a `parents[2]`. |
| `tests/test_db_real_guard.py`, `tests/test_transcripcion.py` | `git mv` a `src/systems/genealogia/` (no usan `Path(__file__)`; `conftest` se importa por `pythonpath`). |
| `pytest.ini` | `testpaths = src` (una sola raíz). |
| `src/core/qa_verificador.py` | `run_qa_suite()` sin rutas fijas: `ruff check .` y `pytest` con `cwd` = raíz del repo; mismos dos comandos y mismo contrato de código de salida. |
| `src/core/test_qa_verificador.py` | Nueva `test_e4_qa_suite_no_usa_rutas_fijas_de_tests`: fija los dos comandos exactos (invariante E4). |
| `src/core/test_ci_config.py` | `testpaths` pasa a `== {"src"}` (misma invariante: `pytest.ini` declara sus raíces; convención nueva). |
| `.clinerules`, `.cline/skills/python-pytest-ruff/SKILL.md`, `ruff.toml` | La convención documentada en una línea cada uno (el `ruff.toml`, solo el comentario). |

`git mv` conserva historia; la carpeta `tests/` quedó vacía y se borró del disco (nada rastreado).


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

### 8.1 Revisión (arquitecto-ecosistema, sesión raíz)

Revisado el diff completo de los dos commits (`8b8c3a0` = 33b, `b42e9ec` = 33c) contra el alcance
del encargo 33. Veredicto: **conforme**. Nada fuera de la lista cerrada; ni SSOT, ni sello, ni
`.env`, ni `logs/*` reales, ni genealogía real, ni agy.

- **E4/H-16 (33b):** los 10 `git mv` son renombres reales (git los detecta con `-M`), los índices de
  `Path(__file__)` están corregidos donde hacía falta y no se tocó ningún cuerpo de prueba salvo la
  aserción de `testpaths` (misma invariante, convención nueva). `qa_verificador` corre el repo
  completo desde la raíz y conserva el contrato de código de salida; la prueba nueva lo fija.
- **H-15 (33c):** el alias es asignación de módulo (`llamar_bionic_seguro = llamar_llm_seguro`), no
  un envoltorio: no hay copia de lógica ni segunda fuente de verdad, y la prueba nueva demuestra
  `is` + fail-closed. `radar_pycache/` fuera del disco y en `.gitignore`. Los fixtures `dummy`
  borrados con `git rm` (decisión mía, documentada en el encargo 33c: eran 5 bytes sin consumidor).
- **H-14 (33c):** los cinco símbolos muertos borrados de definición **y** de la fachada
  `delegacion.py` (`__all__` incluido), con `git grep` previo documentado en §3. La única prueba
  eliminada cubría un proxy que solo llamaba a `resolver_modelo_rol`, cuya invariante fail-closed
  sigue cubierta por otras dos pruebas: **no se perdió cobertura**.
- **Extra del arquitecto (no del programador):** `shared/RUNBOOK_PUBLICACION_GITHUB.md:24` y
  `shared/RUNBOOK_REDESPLIEGUE.md:26` listaban `tests/` como carpeta del repo; corregidas a `src/`
  (drift documental del propio E4).

### 8.2 Verificación del cierre (medida por el arquitecto, no reportada por el hijo)

| Comprobación | Resultado |
| :--- | :--- |
| `pytest -q` | **624 passed, 1 skipped** (60,9 s) — igual que la línea base tras 33b, y ≥ 623/1 de partida |
| `ruff check .` | `All checks passed!` |
| `python -m src.core.qa_verificador --qa-suite` | exit **0** (sin rutas fijas) |
| `python -m src.systems.radar.audit_secrets` | `No se encontraron secretos evidentes` (rc 0) |
| `python -m src.core.candado_ssot --check` | `"ok": true` — *coincide con el sello autorizado* (no se selló) |
| `python -m src.core.gen_registro_roles --check` | `REGISTRO_ROLES.md OK (coincide con el SSOT)` |
| `python -m src.core.gen_indice_docs --check` | `INDICE.md OK (54 documentos con ficha, 31 excluidos)` |
| `python -m src.systems.evals.ejecutar_evals --solo-ruteo` | **28/28** (exactitud 1.000; 1 acierto por fallback; sin misroutes) |
| `git grep 'tests/'` | solo documentos históricos (bitácoras, auditoría, `EVALUACION_SISTEMA_Y_MULTIPLEXER.md`) |
| `git grep 'ACCIONES_SISTEMA\|broadcast_mensaje\|enviar_mensaje_agente\|delegar_tarea_run_task\|config_app'` | solo documentos históricos |
| `git grep 'llamar_bionic_seguro'` | alias en `guardrails_llm.py`, su prueba, y menciones históricas/documentales |

Sobre el «625» del criterio de aceptación de 33c: el cálculo del encargo no descontaba la prueba
eliminada del proxy borrado; el neto real es **+1 −1 = 0** y se cumple «mismo número o más». La
observación del hijo (§6) es correcta.

### 8.3 Costos reales e iteraciones

| Sesión | Rol | Encargo | Costo real | Iteraciones | Cierre |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `deleg_5d6f90951e17` | programador | 33b (E4/H-16) | **US$ 0,007709** | 45 | `completado` + MATCH (`8b8c3a0`) |
| `deleg_0bbf7c554b9d` | programador | 33c (H-15 + H-14) | **US$ 0,035584** | 91 | `completado` + MATCH (`b42e9ec`) |
| `deleg_78c6be23e9b5` | arquitecto-ecosistema (raíz 1) | 33 | **US$ 0,049100** | 101 / 100 | **cortada** por iteraciones (`detenido_por_iteraciones`) |
| `deleg_0bca95a8c3f0` | arquitecto-ecosistema (raíz 2) | 33d (cierre) | **US$ ~0,030** (estimada; la fija el ledger, tope 0,08) | ~35 / 60 | este commit + push |

- Flujo `backlog-f1`: **US$ 0,043293** de programador contra un tope de 0,13 ⇒ **33 %**.
- Raíces: **US$ 0,0491 + ~0,030 ≈ 0,079** para los dos intentos de cierre (el corte se pagó dos veces;
  la causa fue la revisión documento a documento de la sesión 1, no el código).
- Tasa de caché del hijo largo: 97,5 % (`0bbf7c554b9d`), 96,5 % (`5d6f90951e17`).
- Cero rondas de corrección en los dos despachos: ambos cerraron con la suite en verde a la primera.

### 8.4 Propuestas de casos de banco (pendientes de aprobación de Nexo; no se agregaron)

1. **B-E4-01 · Invariante de convención única de pruebas:** `pytest.ini` declara `testpaths` sin
   `tests`, no existe la carpeta `tests/` en la raíz y todo `test_*.py` rastreado vive bajo `src/`.
   Cubre la regresión «alguien vuelve a crear `tests/`» (hoy solo lo vigila `test_ci_config`).
2. **B-E4-02 · `qa_verificador` sin rutas:** ya cubierto por
   `test_e4_qa_suite_no_usa_rutas_fijas_de_tests`; se propone **graduarlo al banco** como caso de
   regresión de arquitectura (no repetirlo como prueba suelta).
3. **B-H14-01 · Cero símbolos muertos en la fachada:** ninguna prueba ni módulo referencia
   `broadcast_mensaje`, `enviar_mensaje_agente`, `delegar_tarea_run_task`, `ACCIONES_SISTEMA` ni
   `config_app` (el `git grep` de hoy es manual; convertirlo en prueba evita que reaparezcan).
4. **B-H15-01 · El alias no puede divergir:** `llamar_bionic_seguro is llamar_llm_seguro` y ambos
   fail-closed (ya existe como prueba en `test_guardrails_ecosistema.py`); propuesto al banco como
   caso de «alias deprecado que se reimplementa y se salta la allowlist».
5. **B-SKILL-01 · Skills de `.cline/skills/` todos vigilados:** incluir `auditoria-secretos` en la
   lista `NOMBRES` de `src/core/test_skills_especialista.py` (quedó fuera de la lista cerrada del
   encargo; hoy su frontmatter y su tope de líneas no están vigilados como los otros seis).

### 8.5 Pendientes que quedan para Jeremy / próximos encargos

- `pydantic-settings` sin consumidor tras borrar `config_app.py` (decidir retirada en
  `requirements.txt`; el encargo prohibía tocarlo).
- `src/systems/radar/test_ecosistema.db` sigue en el disco (ignorado por `*.db`; es ruido de árbol
  de E3, no de este encargo).
- `src/core/ejecutor_bionic.py.tmp` sigue en el árbol (ruido de árbol, E3/encargo 34).
- Revisión agy: **omitida por indicación del encargo** en los dos despachos.

### 8.6 Corte de la raíz 1 y relanzamiento (encargo 33d)

La primera sesión raíz (`deleg_78c6be23e9b5`) revisó los dos commits, escribió §8 y las correcciones
documentales de §8.1, pero **se cortó en la iteración 101** (tope 100) antes de commitear: los cinco
archivos quedaron modificados y sin commit (`INDICE.md`, `docs/bitacora_cline/33_higiene_estructural.md`,
`docs/bitacora_cline/INDICE.md`, `shared/RUNBOOK_PUBLICACION_GITHUB.md`, `shared/RUNBOOK_REDESPLIEGUE.md`).
Causa: revisión documento a documento en vez de `git diff --stat` + diff acotado. No fue falla del código.

El relanzamiento (encargo 33d, `deleg_0bca95a8c3f0`, tope 0,08 / 60 iteraciones) **revisó el diff de los
cinco archivos, lo completó y re-midió todo una sola vez**:

| Comprobación (medida en 33d) | Resultado |
| :--- | :--- |
| `pytest -q` | **624 passed, 1 skipped** (59,47 s) — idéntico a §8.2 y ≥ 623/1 de partida |
| `ruff check .` | `All checks passed!` |
| `python -m src.systems.radar.audit_secrets` | rc **0**, `No se encontraron secretos evidentes` |
| `python -m src.core.candado_ssot --check` | `"ok": true`, `coincide con el sello autorizado` (rc 0; **no se selló**) |
| `python -m src.core.gen_registro_roles --check` | `REGISTRO_ROLES.md OK` |
| `python -m src.core.gen_indice_docs --check` | `INDICE.md OK (54 documentos con ficha, 31 excluidos)` |
| `python -m src.systems.evals.ejecutar_evals --solo-ruteo` | **28/28** (exactitud 1.000; 1 fallback; sin misroutes) |

Los dos runbooks citaban `tests/` como carpeta del repo (drift del propio E4) y quedan corregidos a
`src/`, con la nota de la convención en el de redespliegue. Sin PR, sin tocar el SSOT y sin cambios de
código: el relanzamiento es **solo documental**.

### 8.7 Incidente de autoría en el commit de cierre (transparencia)

El commit `4ad3b85` (cierre 33d) salió con el autor del `git config` **local** del repo
(`Ecosistema Multiagente <ecosistema@multiagente.local>`) en lugar del autor fijo
`Cline (agente IA de Jeremy Villanueva) <noreply@local>`: la sesión raíz 2 no heredó el override que sí
usaron 33b/33c y los encargos anteriores. El commit ya estaba subido a `origin/semana2` cuando se
detectó, y corregirlo exigiría reescribir historia publicada (`--force`), **prohibido** por las reglas
duras; por eso se deja tal cual, documentado aquí, y este commit de corrección va con el autor fijo
vía `git -c user.name=... -c user.email=...` (verificado con `git log --format='%an <%ae>'`).
Sin efecto sobre el contenido: los cinco archivos son idénticos a los revisados en §8.6.




