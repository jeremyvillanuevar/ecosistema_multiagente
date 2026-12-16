---
tipo: bitacora
estado: vigente
fecha: 2026-12-16
tema: S2.41: retiro de _tiers y lectores
resumen: Retiro del bloque muerto _tiers del SSOT por arquitecto-ecosistema (sello 173ae9d7), eliminacion de catalogo_tiers y tier= en RouterLLM.call (fail-closed), pruebas y docs S2.41.
---

# Bitácora — Encargo 36x (S2.41): retiro del bloque muerto `_tiers` del SSOT

- **Fecha:** 2026-12-16 (America/Lima)
- **Rama:** `semana2`
- **Aprobación:** Jeremy aprobó el 16-dic-2026 deprecar y retirar el bloque muerto `_tiers` del SSOT (`BACKLOG.md`, fila `MENORES`).

## 1. Parte A — Análisis previo (`36x-a`)

- Verificado en todo el repositorio que ningún llamador de producción invoca `RouterLLM.call` sin `model` explícito: tanto `src/core/enrutador.py` como `src/systems/genealogia/grafo_genealogia.py` y `src/core/lecciones_purga.py` pasan por `llamar_llm_seguro(..., model=..., timeout=...)`.
- El bloque `_tiers` (`low`, `mid`, `max` apuntando todos a `openrouter` / `deepseek/deepseek-v4.1-flash`) solo sostenía compatibilidad legada (`CONFIG_MODELOS` / `tier=`) y validación de precios en `precios_ssot.py`. Veredicto: **SEGURO** retirarlo sin alterar el enrutamiento ni los costos reales.

## 2. Parte B — Retiro en el SSOT por `arquitecto-ecosistema` despachado (`36x-b`)

- El hijo `arquitecto-ecosistema` despachado retiró `_tiers` y `_tiers_comentario` de `src/core/config_roles_modelos.json`, actualizó la frase final de `_comentario` y selló el cambio en `src/core/ssot_gobernanza.json` (sello `173ae9d77081e793d59205649c256f15799d2c8a96069e131027d9541ad81485`, `candado_ssot --check` `ok: true`).
- **Evidencia del despacho:** despacho `475cc17e1c2a` (`logs/deleg_475cc17e1c2a.out.json`), 10 iteraciones, costo `US$0.001810`, procedencia `MATCH`.

## 3. Parte C — Retiro de lectores, pruebas, documentación y cierre S2.41 (`36x-c`)

- **Código de producción:**
  - `src/core/roles_repo.py`: eliminada `catalogo_tiers()`.
  - `src/core/guardrails_llm.py`: retirados el import de `catalogo_tiers`, `CONFIG_MODELOS` y el parámetro `tier` + rama de resolución por tier en `RouterLLM.call`. Ahora `model` es obligatorio y fail-closed (`ValueError` si `None`, no `str`, vacío o fuera de la allowlist, antes de cualquier red); `llamar_llm_seguro` y el alias `llamar_bionic_seguro` conservan su firma y comportamiento.
  - `src/core/precios_ssot.py`: `_modelos_usados_ssot()` lee únicamente `"roles"` y se actualizaron los docstrings.
- **Pruebas:**
  - `src/core/test_arquitectura_router.py`: retirado `CONFIG_MODELOS` / assert `"low"`; añadidas pruebas fail-closed de `RouterLLM.call` sin `model` (`TypeError`), con `tier=...` (`TypeError`) y con `model` `None`/vacío/no `str`/no permitido (`ValueError`) con `requests.post` bloqueado vía `monkeypatch`.
  - `src/core/test_paridad_roles_modelos.py`: adaptada `test_todo_modelo_del_ssot_esta_en_la_allowlist` para validar solo `roles` (conservando coherencia de `provider`), eliminada `test_los_tiers_no_cambiaron_y_el_guardrail_deriva_del_ssot` y añadido candado para impedir que `"_tiers"` reaparezca en el SSOT.
  - `src/core/test_precios_ssot.py`: eliminado `_tiers` de `_ssot_base()` y adaptada la prueba de modelo sin precio para usar un rol.
  - `src/systems/evals/test_ejecutar_evals.py`: eliminado `_tiers` del clon falso y su aserción.
- **Documentación, archivo de despachos y estado:**
  - Actualizadas las referencias vigentes en `src/core/docs/ARQUITECTURA_GOBERNANZA_MODELOS.md`, `shared/GLOSARIO_MULTIAGENTE.md`, `docs/propuesta_menores.md` y la fila `MENORES` de `BACKLOG.md` (abierta solo por el perfil `cline-free/nemotron-3.5-super-vl` huérfano).
  - Reubicados los despachos en `docs/archivo_despachos.md` por desfase de `version_vigente`: `db133a4484fd` (36w-b) pasa de `#s2-39` a `#s2-40` y `475cc17e1c2a` (36x-b) pasa de `#s2-40` a `#s2-41`; actualizadas `Corridas` en `shared/ESTADO_PROYECTO.md` (`S2.39`: 0, `S2.40`: 1 / `US$0.0016`, `S2.41`: 1 / `US$0.0018`), añadida la fila `S2.41` y fijado `version_vigente = "S2.41"` en `src/core/config_archivo_despachos.json`.

## 4. Verificación

- `pytest` completo, `ruff check .`, `audit_secrets`, `candado_ssot --check` (`173ae9d7...`), `gen_registro_roles --check`, `gen_indice_docs --check`, `ejecutar_evals --solo-ruteo` (`28/28`) y `barrera_comandos --autoprueba` (`3/3`) ejecutados en verde tras los cambios.
