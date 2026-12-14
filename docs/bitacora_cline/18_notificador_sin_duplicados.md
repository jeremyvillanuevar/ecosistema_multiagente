---
tipo: bitacora
estado: historico
fecha: 2026-12-13
tema: Encargo 18 (S2.14): notificador sin duplicados
resumen: Columna notificado en el notificador y analista sin razonamiento.
---

# Bitácora — Encargo 18 (S2.14): notificador sin duplicados (columna `notificado`) y analista sin razonamiento

- **Fecha:** 13-dic-2026
- **Rama:** `semana2`
- **Modo:** camino normal (delegación de un salto), **ejecutado como `programador` despachado por
  `src.core.delegacion`**. **Sin push** (lo hace Nexo con `scripts\push_semana2.ps1`).
- **HEAD de partida:** `d409d92`
- **Tarea:** `18_S2.14_notificador_sin_duplicados.md` (fuera del repo).

## Tarea

1. **A.** `esquema.py`: columna `notificado` (`TEXT`, anulable, sin DEFAULT) en `COLUMNAS_RADAR_VISTOS`.
2. **B.** `notificador_telegram.py`: `enviar_mensaje_telegram -> bool`; `notificar_nuevos_reportes` avisa los
   pendientes (`notificado IS NULL`, sin filtro de fecha) en lotes de 20 y marca solo los lotes entregados.
3. **C.** Analista: `reasoning.enabled=false` en `config_radar.json` y `extra` en la llamada; salida vacía no
   guarda reporte ni marca `analizado`, pero sí registra el costo.
4. **D.** Pruebas nuevas (sin red, `monkeypatch`, DB en `tmp_path`).
5. **E.** Esta bitácora y la línea de la 18 en `INDICE.md`.

## Archivos tocados (los de la lista del encargo)

| Archivo | Qué cambió |
|---|---|
| `src/systems/radar/esquema.py` | `COLUMNAS_RADAR_VISTOS["notificado"] = "TEXT"` (anulable, sin DEFAULT) + comentario |
| `src/systems/radar/notificador_telegram.py` | `enviar_mensaje_telegram -> bool` (True solo con respuesta sin error; nunca imprime token ni URL); `notificar_nuevos_reportes -> int` con `asegurar_columnas`, `WHERE relevante = 1 AND notificado IS NULL ORDER BY rowid`, lotes de 20, marca ISO de Lima solo tras envío aceptado y `break` si falla; `verificar_finops`, `run_notificador` y `main` intactos |
| `src/systems/radar/etapa2_analista_openrouter.py` | `_kwargs_modelo` (manda `extra={"reasoning": ...}` solo si la clave existe); `_avisar_salida_vacia` (`logger.warning` con título y `completion_tokens`/`reasoning_tokens`); el costo se registra en `finops_log` siempre y la salida vacía no guarda reporte ni marca `analizado = 1` |
| `src/systems/radar/config_radar.json` | `analista.reasoning = {"enabled": false}` (max_tokens sigue en 900, items_por_corrida en 5) + frase nueva del `_comentario` |
| `src/systems/radar/test_notificador_telegram.py` | 2 pruebas existentes conservadas (solo se ajustó el helper de envío falso, que ahora devuelve `True`) + 6 nuevas |
| `src/systems/radar/test_etapa2_analista.py` | +2 pruebas (`extra` con razonamiento apagado y `max_tokens` 900; salida vacía no guarda ni marca pero sí cobra) |
| `src/systems/radar/test_esquema.py` | **nuevo**: migración agrega `analizado`/`resumen`/`notificado`, idempotente, `notificado` anulable y `NULL` en filas viejas |
| `docs/bitacora_cline/INDICE.md` | línea de la bitácora 18 |
| `docs/bitacora_cline/18_notificador_sin_duplicados.md` | esta bitácora (nueva) |

No se tocaron `config_roles_modelos.json`, `ssot_gobernanza.json`, `test_candado_ssot.py`, `event_bus.py`,
`init_db.py`, `etapa1_curador.py`, `etapa4_compilador.py`, `cliente_openrouter.py`, `.env`, `providers.json`,
los 3 `radar_*` sin rastrear, `shared/db/`, `reportes/` ni las bitácoras 09–17.

## Causa raíz (diagnosticada por Nexo, 13-dic, HEAD `d409d92`)

- **Duplicados:** `notificar_nuevos_reportes` leía `SELECT titulo FROM radar_vistos WHERE date(fecha_proceso) = ?
  AND relevante = 1` y **no dejaba constancia** de lo avisado. En la corrida real del 13-dic 17:59 repitió los 4
  títulos de la corrida anterior; con Telegram activo llegarían avisos repetidos en cada corrida.
- **Envío mudo:** `enviar_mensaje_telegram` no devolvía nada y se tragaba los errores (token/chat ausente, HTTP,
  excepción): imposible saber si el aviso salió.
- **Analista:** gastaba `max_tokens` (900) en razonamiento del mismo preset y podía devolver `content` vacío
  (diagnóstico de la tarea 17); y una respuesta vacía se guardaba como reporte verificado.

## Pruebas

| Momento | Comando | Resultado |
|---|---|---|
| Línea base (HEAD `d409d92`) | `& .venv\Scripts\python.exe -m pytest -q` | **329 passed**, 17 warnings (28,63 s) |
| Línea base | `& .venv\Scripts\python.exe -m ruff check .` | `All checks passed!` |
| Después | `& .venv\Scripts\python.exe -m pytest src/systems/radar -q` | **81 passed** (9,52 s) |
| Después | `& .venv\Scripts\python.exe -m pytest -q` | **340 passed**, 17 warnings (27,77 s) |
| Después | `& .venv\Scripts\python.exe -m ruff check .` | `All checks passed!` |

**Rondas de corrección: 1 de 2.** En la primera pasada del radar fallaron 2 pruebas:

1. `test_notificador_telegram.py::test_la_segunda_corrida_no_vuelve_a_avisar` — fallo de **mi prueba**: el helper
   `_pendientes` contaba también los no relevantes (que nunca se avisan). Se corrigió el helper a
   `relevante = 1 AND notificado IS NULL`.
2. `test_etapa3_radar.py::test_notificador_reportes` — fallo **real de mi cambio**: afirmaba
   `"Reportes nuevos hoy" in mensaje` y el encabezado que escribí (siguiendo el literal del punto B.2) era
   `Reportes nuevos:`. Ver «Decisiones»: se conservó el encabezado actual.

Ninguna prueba falló por el código del analista ni por la migración.

Nota de entorno: la suite completa supera el límite de 30 s de la herramienta de shell, así que se lanzó en
segundo plano (`Start-Process ... -RedirectStandardOutput`) y se leyó el archivo de salida. No es un cuelgue.

## Revisión con agy

**revisión agy: omitida por indicación del encargo (cuota).** La sección «Si eres el programador» del encargo 18
ordena expresamente no ejecutar `agy` ni `scripts\revisar_con_agy.ps1`. No se falsifica ninguna revisión.

| Hallazgo | Gravedad agy | Veredicto | Motivo | Acción |
|---|---|---|---|---|
| — | — | — | Sin revisión de agy (omitida por indicación del encargo) | — |


## Decisiones

- **Columna `notificado` con fecha de Lima.** `TEXT` anulable y **sin DEFAULT** (`NULL` = pendiente): así las
  filas viejas quedan pendientes y el primer aviso no se pierde. Al marcar se guarda
  `datetime.now(ZoneInfo("America/Lima")).isoformat(timespec="seconds")`, coherente con `timestamp_lima`.
- **Sin filtro por fecha.** Lo pendiente se avisa aunque sea de un día anterior; el estado lo lleva la columna, no
  la fecha. Efecto lateral bueno: si una corrida falla, el aviso no se pierde para siempre.
- **Lotes de 20.** Mensajes cortos y legibles; con más de un lote el encabezado lleva `(i/n)` y el formato por
  debajo es idéntico (`- título`).
- **Marcar solo tras envío aceptado.** `enviar_mensaje_telegram` devuelve `True` únicamente si Telegram respondió
  sin error. Si devuelve `False` no se marca nada y **se corta** el envío de los lotes restantes en esa corrida
  (evita ráfagas de fallos y deja todo pendiente para el siguiente intento).
- **Razonamiento apagado en el analista** (`reasoning.enabled=false`): mismo arreglo que el curador en la tarea 17;
  el `max_tokens` (900, sin cambios) se usa en el informe. `extra` se manda **solo si la clave existe** en la
  config, para que una config sin `reasoning` se comporte como antes.
- **Salida vacía = no guardar y reintentar.** Si `content` viene vacío o solo espacios: no se escribe reporte, no se
  marca `analizado = 1` y se emite `logger.warning` con el título y `completion_tokens`/`reasoning_tokens`. El costo
  **sí** se registra en `finops_log` (la llamada se pagó) y suma al tope de la corrida. Nunca se loguea la clave ni
  cabeceras.
- **Encabezado del aviso: se conserva el actual (`Reportes nuevos hoy:`), no el literal del punto B.2.** El encargo
  citaba `🚀 <b>Radar de IA: Reportes nuevos:</b>`, pero `test_etapa3_radar.py::test_notificador_reportes` afirma
  `"Reportes nuevos hoy" in mensaje` y ese archivo **no está en la lista «Archivos»** (la lista dice «estos; nada
  más» y la aceptación exige `git diff --name-only` = solo esos archivos). Editar esa prueba habría roto el criterio
  de alcance; dejar el encabezado sin «hoy» habría roto «pytest todo en verde». Se conservó el formato actual —lo
  que el propio encargo llama «formato actual»— y se anota aquí para que Nexo decida (ver pendientes). El resto del
  punto B.2 se cumple al pie de la letra.
- **`verificar_finops` no se tocó**: sigue avisando en cada corrida mientras el gasto del mes supere el umbral (sin
  marca de «ya avisado»), tal como pedía el encargo.


## Chequeos de aceptación

- `git diff --name-only origin/semana2..HEAD` → solo los 9 archivos de la lista.
- `src/core/config_roles_modelos.json` y `src/core/ssot_gobernanza.json` sin cambios (no aparecen en `git status`).
- `& .venv\Scripts\python.exe -m src.systems.radar.audit_secrets` → sin `POSIBLE SECRETO`.
- `& .venv\Scripts\python.exe -m src.core.candado_ssot --check` → en verde (no se selló nada).
- Ninguna prueba usa red: `enviar_mensaje_telegram` falso o `requests.post` falso, `cliente_openrouter.chat`
  monkeypatcheado, `run_security_audit` neutralizado y DB en `tmp_path`. **No se ejecutó el radar real.**

## Dependencias nuevas

Ninguna. No se tocó `requirements*.txt`. `zoneinfo` es de la biblioteca estándar (Python ≥ 3.9).

## Costo estimado

Corrida acotada (7 archivos de código/pruebas + 2 documentos, una sola ronda de corrección). Muy por debajo del tope
de US$ 0.05 del encargo.

## Pendientes para Jeremy / Nexo

- **Push:** no se hizo (agente hoja). Lo hace Nexo con `scripts\push_semana2.ps1` tras verificar.
- **Corrida real doble del radar:** la hace **Nexo** después de este commit (aquí está prohibido correr
  `ejecutar_radar` fuera de pytest). Es la que confirma que la segunda corrida no repite avisos.
- **Encabezado del aviso:** si Nexo prefiere `Reportes nuevos:` (sin «hoy», más exacto ahora que no hay filtro de
  fecha), hay que ajustar la aserción de `src/systems/radar/test_etapa3_radar.py` en un encargo que lo incluya.
- **`verificar_finops` sigue avisando en cada corrida** mientras el gasto del mes supere el umbral (sin marca de «ya
  avisado»): merece su propia marca en otro encargo.
- **Merge `semana2` → `main`:** es de Jeremy; ninguna corrida automática lo hace.

