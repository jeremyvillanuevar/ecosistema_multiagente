---
tipo: bitacora
estado: historico
fecha: 2026-12-13
tema: Encargo 17 (S2.13): curador JSON y notificador
resumen: Curador que devuelve JSON (razonamiento apagado), notificador solo con relevantes y renombre neutro.
---

# Bitácora — Encargo 17 (S2.13): curador que sí devuelve JSON (razonamiento apagado), notificador solo con relevantes y renombre neutro de la etapa 1

- **Fecha:** 13-dic-2026
- **Rama:** `semana2`
- **Modo:** camino normal (delegación de un salto), **ejecutado como `programador` despachado por
  `src.core.delegacion`**. **Sin push** (lo hace la sesión raíz / Nexo con `scripts\push_semana2.ps1`).
- **HEAD de partida:** `e1d9a69`
- **Tarea:** `17_S2.13_radar_json_y_notificador.md` (fuera del repo).

## Tarea

1. **A.** `cliente_openrouter.chat`: parámetro opcional `extra: dict | None = None` mezclado en el cuerpo JSON.
2. **B.** `config_radar.json` → `curador`: `max_tokens: 400`, `reasoning: {"enabled": false}`,
   `response_format: {"type": "json_object"}` y la frase nueva del `_comentario`.
3. **C.** Etapa 1: `evaluar_item` manda `reasoning`/`response_format` de la config, degradación segura si el
   proveedor rechaza `response_format` (400 → un reintento sin él), parseo tolerante y registro de lo ilegible.
4. **D.** Renombre `etapa1_curador_bionic.py` → `etapa1_curador.py` (`git mv`) y todas las referencias activas.
5. **E.** Notificador: la consulta de `notificar_nuevos_reportes` filtra `relevante = 1`.
6. **F.** Pruebas nuevas (sin red, con `monkeypatch`) y `test_notificador_telegram.py`.
7. **G.** Esta bitácora y la línea de la 17 en `INDICE.md`.

## Archivos tocados (los de la lista del encargo)

| Archivo | Qué cambió |
|---|---|
| `src/systems/radar/cliente_openrouter.py` | `chat(..., extra: dict | None = None)`: `json={**cuerpo, **(extra or {})}`; sin `extra` el cuerpo es idéntico al de antes |
| `src/systems/radar/config_radar.json` | `curador`: `max_tokens` 300 → 400, `reasoning.enabled=false`, `response_format` `json_object`, frase nueva en `_comentario` |
| `src/systems/radar/etapa1_curador_bionic.py` → `etapa1_curador.py` | renombrado con `git mv`; `parsear_veredicto` quita cercas y devuelve `None` ante vacío/`None`; `_extra_curador`, `_evaluar_con_texto` (degradación 400 + costo acumulado), `_avisar_ilegible` (título, ~200 chars, tokens), `evaluar_item` como envoltorio de 3 elementos con `reasoning`/`response_format` opcionales |
| `src/systems/radar/ejecutar_radar.py` | solo el import (`from ...etapa1_curador import run_curator`) |
| `src/systems/radar/notificador_telegram.py` | solo la consulta: `... AND relevante = 1` |
| `src/systems/radar/test_etapa1_curador.py` | import al módulo nuevo; `_chat_fijo` captura `extra`; `max_tokens` esperado 300 → 400 (la config lo exige); +8 pruebas (ver abajo) |
| `src/systems/radar/test_etapa3_radar.py` | imports al módulo nuevo y la firma del `falso_chat` acepta `extra=None` (necesario: la etapa 1 ahora pasa ese kwarg) |
| `src/systems/radar/test_radar_rutas.py` | import y referencias al módulo nuevo |
| `src/systems/radar/test_notificador_telegram.py` | **nuevo**: 2 pruebas (solo relevantes / solo no relevantes no envía) |
| `src/core/test_guardrails_ecosistema.py` | solo la ruta en `test_auditoria_estatica_radar` |
| `.cline/skills/sqlite/SKILL.md` | solo el nombre del archivo renombrado |
| `src/core/docs/EVALUACION_SISTEMA_Y_MULTIPLEXER.md` | solo el nombre del archivo renombrado |
| `docs/bitacora_cline/INDICE.md` | línea de la bitácora 17 |
| `docs/bitacora_cline/17_radar_json_y_notificador.md` | esta bitácora (nueva) |

No se tocaron `config_roles_modelos.json`, `ssot_gobernanza.json`, `test_candado_ssot.py`, `event_bus.py`,
`guardrails_llm.py`, `etapa2_analista_openrouter.py`, `etapa4_compilador.py`, `.env`, `providers.json`, los 3
`radar_*` sin rastrear, `shared/db/`, `reportes/` ni las bitácoras históricas 09–16.


## Causa raíz (diagnosticada por Nexo, 13-dic, HEAD `e1d9a69`)

En la corrida real del 13-dic 16:54 (Lima), **3 de 8 respuestas del curador salieron ilegibles**. Reproducido
por Nexo (US$ 0.0003, sin escribir en la base): el modelo (DeepSeek vía el preset `@preset/ejecutor-cohere-fp8`)
gastaba **todos** los `max_tokens` (300) en razonamiento (`reasoning_tokens: 300`, `completion_tokens: 300`) y
devolvía `content` **vacío**; no había texto que parsear. Los tokens de razonamiento cuentan dentro de
`max_tokens` y el parámetro `reasoning` del cuerpo lo controla. Prueba de Nexo con el mismo preset y
`max_tokens=300`: `{"reasoning": {"enabled": false}}` → `finish_reason: stop`, `reasoning_tokens: 0`, ~55 tokens
de salida, JSON legible 2 de 2, ~US$ 0.00002 por llamada; con `{"effort": "none"}` igual; y con
`response_format: {"type": "json_object"}` también (el preset acepta ambos). Hallazgo adicional: el notificador
leía `SELECT titulo FROM radar_vistos WHERE date(fecha_proceso) = ?` sin filtrar `relevante`, así que desde la
tarea 16 (que guarda también los no relevantes con `relevante = 0`) habría avisado de ellos.

## Pruebas

| Momento | Comando | Resultado |
|---|---|---|
| Línea base (HEAD `e1d9a69`) | `& .venv\Scripts\python.exe -m pytest -q` | **319 passed**, 17 warnings (19,22 s) |
| Línea base | `& .venv\Scripts\python.exe -m ruff check .` | `All checks passed!` |
| Después | `& .venv\Scripts\python.exe -m pytest -q` | **329 passed**, 17 warnings (23,21 s) |
| Después | `& .venv\Scripts\python.exe -m ruff check .` | `All checks passed!` |

**Rondas de corrección: 1 de 2.** La primera pasada de `ruff` marcó `RUF059` en la prueba nueva
(`usage`/`costo` desempaquetados y no usados): se renombraron a `_usage`/`_costo`. Segunda pasada: limpio.
Ninguna prueba falló por los cambios (no hubo que corregir código de producción).

Nota de entorno: el primer intento de la suite completa superó el límite de 30 s de la herramienta de shell
(quedó en 91 %); se aisló por directorios (`src/core` 207, radar 70, resto de `src/systems` 17, `tests` 35 —
todos verdes) y la corrida completa posterior terminó en **23,21 s / 329 passed**. No era un cuelgue: era el
tope de tiempo de la herramienta más procesos `pytest` residuales de intentos previos.

## Revisión con agy

**revisión agy: omitida por indicación del encargo (cuota).** La sección «Si eres el programador» del encargo 17
ordena expresamente no ejecutar `agy` ni `scripts\revisar_con_agy.ps1`. No se falsifica ninguna revisión.

| Hallazgo | Gravedad agy | Veredicto | Motivo | Acción |
|---|---|---|---|---|
| — | — | — | Sin revisión de agy (omitida por indicación del encargo) | — |

## Decisiones

- **Razonamiento apagado** (`reasoning.enabled = false`) en la etapa 1: es el arreglo principal y el más barato
  (la salida es un JSON de ~60 tokens). `max_tokens` sube a 400 solo como margen.
- **`response_format` con degradación segura**: si el proveedor responde `OpenRouter 400` al evaluar un ítem, se
  reintenta **una sola vez** la misma evaluación sin `response_format` (conservando `reasoning`) y se registra un
  `logger.warning` de degradación. Cualquier otro error (500, etc.) se propaga como antes y **no** reintenta.
  El costo de las llamadas pagadas se acumula; el 400 no se cobra, así que queda el de la llamada buena.
- **`evaluar_item` conserva su contrato de 3 elementos** (`veredicto | None, usage, costo`). El texto crudo y el
  parseo viven en `_evaluar_con_texto` (interno, devuelve 4); `evaluar_item` es el envoltorio que loguea el aviso
  de lo ilegible (`respuesta vacía` o los primeros ~200 caracteres en `repr`, más `completion_tokens` y
  `reasoning_tokens` si vienen). Nunca se loguea la clave ni cabeceras.
- **`reasoning`/`response_format` se resuelven dentro de `evaluar_item`** (`_extra_curador`): si no se pasan, se
  toman de `config["curador"]` y, si la clave falta, **no se mandan**. Se hizo así para no cambiar la forma en que
  `main()` llama a `evaluar_item` (hay pruebas que lo monkeypatchean con la firma anterior).
- **Renombre hecho**: quedó trivial y limpio. Tras `git mv`, `git grep -n "etapa1_curador_bionic"` solo aparece en
  las bitácoras históricas 11 y 16 (no editadas). Ninguna referencia activa quedó fuera de la lista del encargo.
- **Ajuste mínimo fuera de lo literal del punto D**: en `test_etapa3_radar.py` el `falso_chat` de
  `test_evaluar_manda_el_resumen_al_modelo` necesitó aceptar `extra=None` (la etapa 1 ahora pasa ese kwarg). No se
  debilitó ni borró ninguna aserción; el archivo ya estaba en la lista «Archivos» del encargo.

## Chequeos de aceptación

- `git grep -n "etapa1_curador_bionic"` → solo `docs/bitacora_cline/11_skills_especialista.md` y
  `docs/bitacora_cline/16_radar_etapa1_deepseek.md` (históricas).
- `& .venv\Scripts\python.exe -m src.systems.radar.audit_secrets` → «No se encontraron secretos evidentes»
  (sin `POSIBLE SECRETO`).
- `& .venv\Scripts\python.exe -m src.core.candado_ssot --check` → `"ok": true`, «coincide con el sello autorizado».
- `src/core/config_roles_modelos.json` y `src/core/ssot_gobernanza.json` sin cambios (no aparecen en `git status`).
- Ninguna prueba usa red: `requests.post` se monkeypatchea en la prueba del cliente, `cliente_openrouter.chat` en
  el resto, feeds y skill fijos, `enviar_mensaje_telegram` falso y DB en `tmp_path`. **No se ejecutó el radar real**.
- Las pruebas de la suite crean bases locales en `shared/db/` (incluidos `*-wal`/`*-shm` sin ignorar): quedan sin
  rastrear y **no se agregaron** al commit.

## Dependencias nuevas

Ninguna. No se tocó `requirements*.txt`.

## Costo estimado

Corrida acotada (12 archivos + 2 documentos, sin rondas de corrección de código). Muy por debajo del tope de
US$ 0.05 del encargo.

## Pendientes para Jeremy / Nexo

- **Push:** no se hizo (agente hoja). Lo hace la sesión raíz / Nexo con `scripts\push_semana2.ps1` tras verificar.
- **Corrida real del radar:** la hace **Nexo** después de este commit (aquí está prohibido correr `ejecutar_radar`
  fuera de pytest).
- **Etapa 2 (analista) tampoco apaga el razonamiento:** hoy le alcanza con 900 tokens, pero apagarlo la abarataría
  y la haría más predecible. Merece un encargo aparte (no se tocó `etapa2_analista_openrouter.py`).
- **Merge `semana2` → `main`:** es de Jeremy; ninguna corrida automática lo hace.
- **`.gitignore`:** los `*-wal` / `*-shm` de SQLite en `shared/db/` no están ignorados y ensucian `git status`
  (los crean las pruebas). Sugerencia para otro encargo: añadirlos al `.gitignore`.

