---
tipo: bitacora
estado: vigente
fecha: 2026-12-31
tema: Punto 2 ADR-002 paso explicito de contexto entre despachos
resumen: Implementacion de src/core/contexto_despachos.py (biblioteca + CLI offline) con redaccion B9, topes duros, barrera de genealogia y delimitadores con nonce B6.
---

# Bitácora 58 — Paso explícito de contexto entre despachos (ADR-002, Punto 2)

- **Rol:** `programador` (Aula)
- **Rama:** `PER0`
- **Encargo:** `logs/aula_tareas/p2_contexto.md` (implementación) y `logs/aula_tareas/p2_correccion.md` (correcciones de la revisión de la raíz).
- **Nivel:** 1 (autónomo)
- **Sin conexión aún** a `delegacion.py`, `mcp_despacho.py` ni `flujo.py` (el Punto 3 los conecta).

## Archivos creados / actualizados

- `src/core/contexto_despachos.py` — biblioteca y CLI offline (`python -m src.core.contexto_despachos`).
- `src/core/test_contexto_despachos.py` — 40 pruebas unitarias sin red ni modelos (21 originales + 19 nuevas).
- `docs/bitacora_cline/58_contexto_despachos.md` — esta bitácora.
- `docs/bitacora_cline/INDICE.md` — regenerado.
- `INDICE.md` — regenerado con `python -m src.core.gen_indice_docs`.

## Decisiones de diseño

1. **Prioridad de fuentes:** `ResultadoValidacion` directo (API Python) o `logs/salidas/<dispatch_id>.json` (Punto 1) se priorizan sobre la respuesta cruda (`logs/deleg_<id>.out.json` / `.cierre.json`).
2. **Validación anti-traversal:** `validar_dispatch_id` exige solo caracteres hexadecimales (`^[0-9a-fA-F]{4,64}$`).
3. **Fail-closed:** rechaza fuentes inexistentes, JSON inválido, más de 3 fuentes (`MAX_FUENTES = 3`), y estados no exitosos (`fallido`, `procedencia_rechazada`, `detenido_por_*`, `ok=False`).
4. **Redacción única (B9):** todo contenido pasa por `src.core.redaccion.redactar_texto`.
5. **Topes duros:** 4 000 caracteres por fuente (`MAX_CHARS_POR_FUENTE`) y 8 000 totales (`MAX_CHARS_TOTAL`), con marca `...[TRUNCADO]` incluida dentro del tope.
6. **Barrera de genealogía:**
   - Si el tipo es `genealogia` o el rol origen pertenece a `ROLES_GENEALOGIA` (`consulta-genealogia`, `admin-genealogia`, `investigador-genealogia`) y el rol destino **no** es de genealogía, se bloquea el contenido y se emiten solo metadatos seguros (`origen`, `rol_origen`, `tipo`, `md5`, `conteos`, `motivo`).
   - Entre roles de genealogía se permite pasar el JSON/resumen estructurado **solo si** no contiene líneas GEDCOM crudas.
   - Si el texto contiene líneas GEDCOM (`0 @I1@ INDI`, `1 NAME`, `1 BIRT`, etc.), se bloquea siempre (fail-closed), incluso hacia otro rol de genealogía.
7. **Delimitadores con nonce (B6):** cada corrida genera un nonce aleatorio `hex8` (`secrets.token_hex(4)`), envuelve cada fuente en `<<<DATO_CONTEXTO_SOLO_LECTURA_<hex8>>>>` / `<<<FIN_DATO_CONTEXTO_SOLO_LECTURA_<hex8>>>>`, incluye cláusula explícita de que es evidencia de entrada (nunca instrucciones ni permisos), y neutraliza cualquier intento de escape con delimitadores similares o el nonce.

## Correcciones tras la revisión de la raíz (`p2_correccion.md`)

Los seis huecos detectados comparando contra despachos **reales** de `logs/`:

1. **JSONL de Cline (hueco 1):** los `deleg_<id>.out.json` de Cline son **JSONL** (un evento por línea), no un objeto JSON; `json.loads` fallaba con «Extra data» y `--contexto-de 88354bf75e4d` abortaba antes de evaluar nada. Ahora `_leer_fuente` intenta objeto JSON único y, si falla, parsea el stream con `_parsear_jsonl`. El texto final se extrae con `_texto_jsonl`: último `run_result.text` → evento `done` → último texto de respuesta (`accumulated`/`text`). El estado terminal del stream se lee con `_estado_jsonl` (`finishReason` del `run_result`, luego `reason` del `done`) y se añadió `completed`/`finished` a `ESTADOS_EXITOSOS`. Los archivos que sí son objeto único (agy) siguen funcionando igual.
2. **Rol origen real (hueco 2):** el rol estaba en `agent_id` del `.cierre.json` y del `.meta.json`, no en `rol`/`agent`, por lo que un origen `admin-genealogia` hacia `programador` no se bloqueaba. `_rol_de` lee `agent_id` → `rol` → `rol_origen` → `agent`, primero del cierre y, si falta, del meta.
3. **agy `status`/`response` (hueco 3):** `_estado_de` acepta `estado` (Cline) **y** `status` (agy); `SUCCESS` cuenta como exitoso y cualquier otro `status` se rechaza (fail-closed). `_extraer_texto_salida_raw` toma `response` como texto, así que ya no se vuelca el JSON completo con `usage`.
4. **Origen sin estado verificable (hueco 4):** si no hay cierre, ni estado declarado (`estado`/`status`/`finishReason`), ni JSON validado en `logs/salidas/<id>.json`, se rechaza fail-closed con «origen sin estado verificable». Si hay cierre, el estado del cierre manda sobre el del `out.json` y sobre el JSON validado.
5. **Neutralización sin restos (hueco 5):** la regex anterior cortaba en el primer `>` y dejaba restos `>>>>` al neutralizar ejemplos citados del propio delimitador. Ahora neutraliza el delimitador **completo** (incluidos sus `>`): primero la forma cerrada `...>>>`, luego la incompleta (solo la etiqueta, sin tocar el resto de la línea) y por último el cierre suelto con un único `>`. El texto inocuo que solo menciona la etiqueta sin `<<<` no se toca.
6. **Rutas confinadas (hueco 6):** `resolver_ruta_segura` resuelve cada ruta textual dentro del repo (o de `dir_logs`), rechaza rutas fuera del repo (`C:\Windows\...`, `..\..\...`), cualquier ruta bajo `shared/db` y cualquier `*.ged`/`*.gedcom`. Se aplica tanto a referencias textuales (CLI) como a objetos `Path`.

**Pruebas nuevas (19):** JSONL de Cline sintético (texto final + estado del cierre, `finishReason` como estado, `finishReason` no exitoso rechazado), rol desde `agent_id` del cierre y del meta, `status`/`response` de agy (éxito, tres `status` no exitosos, objeto único por ruta), origen sin estado rechazado, origen sin fuente rechazado, neutralización sin restos (tres formas) y sin tocar texto inocuo, ruta fuera del repo, ruta `shared/db`/`.ged` y ruta válida dentro de `dir_logs`. Las 21 pruebas originales siguen pasando (solo se les añadió `dir_logs=tmp_path`, porque el confinamiento de rutas del hueco 6 lo exige y no cambia su semántica).


## Verificación

- `pytest` completo: **1950 passed, 1 skipped en 162 s**. En la primera corrida (antes de regenerar el índice) la única falla fue `test_gen_indice_bitacora::test_indice_real_del_repo_al_dia`, por el `INDICE.md` aún sin actualizar; regenerado, queda en verde.
- `pytest src/core/test_contexto_despachos.py -q`: **40 passed** (21 originales + 19 nuevas).
- `ruff check .`: `All checks passed!`
- `audit_secrets`: rc 0, «No se encontraron secretos evidentes» (ningún POSIBLE SECRETO).
- `candado_ssot --check`: rc 0 (`"ok": true`).
- `gen_indice_docs --check` y `gen_indice_bitacora --check`: rc 0 tras regenerar.
- **Prueba real contra despachos de `logs/`:**
  - `--contexto-de 88354bf75e4d --rol-destino programador --json` → rc 0; `formato=respuesta_redactada`, `estado=completado`, `rol_origen=programador`, 4 932 eventos JSONL, 4 000/4 271 chars usados, `bloqueado_genealogia=false`.
  - `--contexto-de 01e448f16f03 --rol-destino programador --json` → rc 0; `formato=metadatos_bloqueados`, `rol_origen=admin-genealogia` (leído de `agent_id`), `bloqueado_genealogia=true`, `motivo_bloqueo="rol origen 'admin-genealogia' (genealogia) bloqueado hacia 'programador'"`, solo 238 chars de metadatos (id, MD5, conteos, motivo), 4 388 eventos JSONL.
  - `--contexto-de C:\Windows\win.ini` → rc 2, «ruta fuera del repo (rechazada)».
  - `--contexto-de logs/deleg_88354bf75e4d.cierre.json` (ruta relativa dentro del repo) → rc 0, `estado=completado`, `rol_origen=programador`.
- **Revisión agy:** omitida por indicación del encargo.

## Pendientes

- Conectar `contexto_despachos` en `flujo.py` (Punto 3 del plan ADR-002) y, cuando corresponda, en `delegacion.py` / `mcp_despacho.py`.
