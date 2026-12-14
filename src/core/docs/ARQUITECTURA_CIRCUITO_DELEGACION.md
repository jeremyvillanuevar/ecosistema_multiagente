---
tipo: referencia
estado: vigente
fecha: 2026-12-12
tema: Arquitectura del circuito de delegacion
resumen: Enrutamiento mas cortacircuito anti-spawn: como se despacha un rol con su modelo forzado y sin re-entrada.
---

# Arquitectura del Circuito de Despacho (Enrutamiento + Cortacircuito)

> Autor: `arquitecto-ecosistema`. Fecha: 2026-12-06.
> Origen: dictamen sobre el síntoma "crea varios agentes para una pregunta sencilla".
> SSOT del circuito: `.clinerules` (router) + `src/core/delegacion.py` (spawn forzado).
> Candado de regresion: `src/core/test_delegacion.py`.

## 1. El sintoma

Una consulta de una sola linea dispara **varios agentes**. Evidencia en
`logs/model_provenance.jsonl`: 21 spawns de `consulta-genealogia` en ~52 min, con rafagas de
7-22 s. El modelo NO es la causa (20 `MATCH` vs 2 `MISMATCH`).

## 2. Causa raiz (control de flujo, no del modelo)

1. **Gobernanza doble contradictoria.** El hijo corre con `--cwd=_ROOT` y `--system=SKILL.md`.
   Como `--cwd=_ROOT`, el hijo **re-lee `.clinerules`** (regla router "ante genealogia: delegar").
   El `SKILL.md` dice "trabaja"; `.clinerules` decia "delega". Sin tope de profundidad => re-entrada.
2. **La regla router apuntaba a la via PROHIBIDA.** `.clinerules` decia "invoca la herramienta de
   delegacion" (= `team_run_task`), que hereda el modelo del padre => los 2 `MISMATCH` (deepseek).

## 3. Diagrama del circuito (inicio -> hasta donde llega cada nodo)

```mermaid
flowchart TD
    U([Usuario: pregunta]) --> R["Cline/Router<br/>lee .clinerules (alcance WORKSPACE)"]
    R -->|"meta/arquitectura"| SELF["Responde SIN spawn"]
    R -->|"dominio genealogico"| D{"Via de despacho"}
    D -->|"PROHIBIDA: team_run_task / spawn_agent"| X1["Hijo HEREDA modelo del padre => MISMATCH"]
    D -->|"CORRECTA: python -m src.core.delegacion"| OK["Fuerza deepseek-v4.1-flash => MATCH"]
    OK --> SPAWN["subprocess.run(cline-cli)<br/>--cwd=_ROOT  --system=SKILL.md+GUARDRAIL  -y<br/>env: DEPTH+1"]
    SPAWN --> CHILD["HIJO = agente TERMINAL (hoja)"]
    CHILD --> BRK{"Cortacircuito<br/>depth >= MAX_DEPTH?"}
    BRK -->|"si (re-delega)"| STOP["BLOQUEADO fail-closed<br/>DelegacionBloqueadaError"]
    BRK -->|"no"| WORK["Ejecuta su tarea y termina"]
    X1 --> LOG["logs/model_provenance.jsonl"]
    STOP --> LOG
    OK --> LOG
```

## 4. Alcance por nodo ("hasta donde puede llegar")

| Nodo | Lee | Decide | Limite duro |
| :--- | :--- | :--- | :--- |
| Router/Admin | `.clinerules` | clasifica y delega | No produce respuesta de dominio |
| `delegacion.py` | `config_roles_modelos.json` + `SKILL.md` | fija provider/model/system + inyecta guardrail | 1 spawn; bloquea re-entrada |
| `consulta-genealogia` | `$GENEALOGIA_ROOT/arbol.ged` | interpreta datos | Solo su SSOT; no toca otros bots |
| `gate_modelos` | registro + modelo real | MATCH/MISMATCH | escribe `model_provenance.jsonl` |
| `guardrails_genealogia` | `config_guardrails.json` | permite/bloquea rutas | escritura solo en `Bitacora_y_Pendientes/Cline/` |

## 5. Patrones de auditoria aplicados

- **Fail-closed guard** (ya existia en modelos) + **Circuit breaker / depth cap** (NUEVO):
  `MAX_DEPTH=1`, `ECOSISTEMA_DELEGATION_DEPTH`, `DelegacionBloqueadaError`.
- **Provenance logging** (`model_provenance.jsonl`).
- **Config-drift / SSOT parity test** (`test_paridad_roles_modelos.py`).
- **Four-eyes / separation of duties** (declara el `SKILL.md`, verifica `gate_modelos`).
- **Idempotencia de circuito**: el guardrail TERMINAL + `depth` evitan la re-delegacion.

## 6. Invariantes (candados automaticos)

1. `test_delegacion.py::test_cortacircuito_bloquea_reentrada` — un hijo no re-delega.
2. `test_delegacion.py::test_clinerules_apunta_a_la_via_forzada_y_prohibe_team_tools` —
   la regla router usa la via forzada y prohibe las herramientas de equipos.
3. `test_delegacion.py::test_guardrail_terminal_inyectado_en_system_prompt` — el hijo es TERMINAL.

## 7. Hardening de entorno / E-S (2026-12-06)

Dos defectos de **ENTORNO** (no del circuito ni del modelo) que rompian el despacho; el circuito
(profundidad, idempotencia, modelo forzado) era correcto:

1. **Venv SSOT.** El entorno virtual del proyecto se estandariza en `.venv/` (antes vivia en
   `local/`, aunque `pyvenv.cfg` ya declaraba `.venv`). `.\.venv\Scripts\python.exe ...` resuelve
   de nuevo; `.gitignore` y `ruff.toml` ya excluyen `.venv/`.
2. **E-S UTF-8.** `print(json.dumps(..., ensure_ascii=False))` (CLI de despacho/gobernanza) y el
   `FileHandler` de logs reventaban en consola cp1252:
   `UnicodeEncodeError: 'charmap' codec can't encode character '\ufffd'`. Se fija UTF-8 en
   `src/core/consola.py::habilitar_utf8()` (invocado por ambos CLI y por `logging_config`),
   `FileHandler(..., encoding="utf-8")` y `PYTHONUTF8`/`PYTHONIOENCODING` en `entorno_hijo()`.

> Diagnostico arquitecto: **no era el modelo** (el spawn loguea `MATCH`). Era I/O del proceso.
> Candado de regresion: `test_consola.py` + `test_delegacion.py::test_entorno_hijo_fuerza_utf8`.

## 8. Invariante adicional

- `test_consola.py` — `habilitar_utf8()` es seguro con/sin `reconfigure` y deja la E-S en UTF-8.

> Regla operativa: despachar un rol **solo** por `python -m src.core.delegacion --agent ...`
> y **solo** ante intencion de dominio. Nunca por `team_run_task`/`spawn_agent`.

## 9. Incidente "timeout" (2026-12-06) — ejecucion del despacho, no el modelo

Sintoma: el orquestador respondio que el despacho **"tuvo timeout"** y no produjo respuesta.
Evidencia: en `session_1796586952522_zn48h` el resultado de la herramienta fue
`Command failed: Command timed out after 30000ms`; en `logs/ecosistema.log` el reintento
respondio `Idempotencia: despacho omitido ... dentro de 300s`.

Causa raiz (dos defectos de **EJECUCION**, no del circuito ni del modelo — el spawn loguea
`MATCH`):

1. **Despacho sincrono vs. limite del shell (~30s).** El router corria
   `python -m src.core.delegacion ...`, que hace `subprocess.run(cline-cli, timeout=0)`.
   El hijo (gemini-3.5-flash-lite, trabajo multi-paso) tarda >30s => el shell lo mata.
2. **Idempotencia registrada ANTES de ejecutar.** `anotar_despacho()` se llamaba antes de
   `subprocess.run()`; un despacho interrumpido dejaba la clave "reciente" => **todos** los
   reintentos dentro de 300s se omitian ("despacho omitido"). El ledger quedaba **envenenado**.

Efecto neto: el hijo se mataba **y** los reintentos se suprimian => ninguna respuesta.

### Correccion (patron: record-on-success + bounded-wait background)

| Defecto | Correccion |
| :--- | :--- |
| Idempotencia antes de ejecutar | El ledger solo marca `estado="completado"` **tras exito** (`rc==0`). Un despacho fallido/interrumpido no se registra => permite reintentar. |
| Bloqueo de 300s tras un fallo | `despacho_reciente` distingue `estado="completado"` (TTL 300s) de `"lanzado"` (ventana corta `IDEMPOTENCIA_EN_VUELO_SEGUNDOS=90`). |
| Sync > limite del shell | Nuevo modo `--detach --espera N`: lanza el hijo en segundo plano (salida a `logs/deleg_<clave>.out.json`), espera acotada; si no termina, devuelve `pid` + `salida` para consultarlo. |

```mermaid
flowchart TD
    R([Router: dominio genealogico]) --> CMD["python -m src.core.delegacion --agent ... --detach --espera 25"]
    CMD --> CHK{"despacho_reciente?<br/>(solo COMPLETADO bloquea)"}
    CHK -->|si| OMIT["omitido: idempotencia"]
    CHK -->|no| POPEN["Popen(cline-cli) -> logs/deleg_<clave>.out.json"]
    POPEN --> W{"termina <= espera?"}
    W -->|si| DONE["completado: true (+ salida)<br/>anotar estado=completado"]
    W -->|no| BG["completado: false (pid + salida)<br/>anotar estado=lanzado (bloqueo corto)"]
    BG --> POLL["Router: Start-Sleep + re-lee 'salida'"]
    DONE --> ANS["Respuesta final"]
    POLL --> ANS
```

> Invariantes de regresion: `test_delegacion.py::test_idempotencia_no_envenena_tras_despacho_fallido`,
> `::test_despacho_reciente_ignora_lanzado_tras_ventana`,
> `::test_lanzar_agente_rol_detach_completado`,
> `::test_lanzar_agente_rol_detach_sigue_en_segundo_plano`.

## 10. Incidente "anti-bucle del arnes" (2026-12-06) — vigilancia del despacho, no el modelo

Sintoma: al vigilar un despacho `--detach`, el orquestador repetia el **mismo** comando de shell
(`Start-Sleep` + `tail`/`Get-Content` del archivo de salida). El **guard anti-bucle del arnes**
detecta llamadas identicas y **corta la corrida pidiendo intervencion del usuario**.

Causa raiz: la espera se delegaba al **shell** (comandos repetidos), no al circuito. Cada sondeo
era una llamada nueva e identica; el arnes la interpreta como bucle.

### Correccion (patron: bounded-wait en proceso, no en shell)

Nuevo modo `--monitor` en `src/core/delegacion.py`: una **sola** invocacion que hace la espera
DENTRO de Python y sale **EN CUANTO** aparece el evento `done` del hijo.

```mermaid
flowchart TD
    R([Router]) --> SPAWN["python -m src.core.delegacion --agent ... --detach --espera 25"]
    SPAWN --> Q{"completado?"}
    Q -->|si| ANS["Respuesta final"]
    Q -->|no| MON["python -m src.core.delegacion --monitor '<salida>' --max-espera 25"]
    MON --> W{"evento done en la salida?"}
    W -->|si| ANS
    W -->|no (agoto max-espera)| EST["completado: false + estado (en_curso|<br/>sin_salida) + salida + clave"]
    EST --> MON
```

| Elemento | Detalle |
| :--- | :--- |
| Deteccion de fin | `buscar_evento_done(ruta)`: prioriza `event.type=="done"`; respaldo `run_result.finishReason`. Tolera lineas JSON parciales/corruptas. |
| Espera acotada | `monitorizar_salida(ruta, max_espera, intervalo)` — sale al primer `done`; si agota `max_espera`, devuelve `estado` = `en_curso` (existe el archivo) / `sin_salida` (aun no existe). |
| CLI | `--monitor RUTA_SALIDA [--max-espera N] [--intervalo S]` (mutuamente excluyente con `--agent`/`--auto`). |
| Anti-bucle | La espera es **una** llamada de shell; el sondeo vive en el proceso => el guard del arnes no la corta. |

> Invariantes de regresion: `test_delegacion.py::test_buscar_evento_done_evento_explicito`,
> `::test_monitorizar_salida_sale_en_cuanto_aparece_done`,
> `::test_monitorizar_salida_agota_espera_y_reporta_estado`,
> `::test_main_monitor_imprime_resultado_final`,
> `::test_clinerules_usa_monitor_y_prohibe_vigilancia_repetida`.
