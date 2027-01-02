---
tipo: bitacora
estado: vigente
fecha: 2027-01-01
tema: Pasos 5 y 6 de agy por defecto y bug base_inexistente
resumen: Documenta pasos 5a (acdc980), 5b (e569119) y 6 (f42e93b) de agy por defecto, diagnostico de base_inexistente, enmienda de tiers (a6a69aa), cierre del ADR (400b2ea) y pendientes.
---

# Bitácora 67 — Pasos 5 y 6 de migración «agy por defecto» y diagnóstico `base_inexistente`

- **Nivel:** 1 (documentación en `docs/bitacora_cline/`; encargo `logs/aula_tareas/bitacora67_backlog.md`).
- **Dueño:** `programador` (bitácora); `despachador` (actualización de `BACKLOG.md`).
- **Rama verificada:** `PER0`.
- **Alcance:** solo documentación (sin cambios de código, sin tocar `docs/memoria/decisiones.md`, `shared/db` ni SSOT, y sin commit ni push).

## 1. Paso 5a — Adaptador `agy` solo lectura, retiro de Bionic y migración de enrutador/grafo (commit `acdc980`, 2027-01-01 16:00 Lima)

- Se incorporó el adaptador `agy` de solo lectura en `src/core/guardrails_llm.py` y `src/core/config_guardrails_llm.json`.
- Se retiró **Bionic** del código activo y de las configuraciones (`src/core/config_guardrails.json`, `src/core/qa_verificador.py`, `src/core/roles_operativos.json` y pruebas asociadas).
- `src/core/enrutador.py` y `src/systems/genealogia/grafo_genealogia.py` pasaron a usar **`agy` primero**, con **OpenRouter** como respaldo normal.
- En el grafo de genealogía se envía únicamente lo mínimo necesario y no se escriben datos familiares en logs.

## 2. Paso 5b — Migración de radar, lecciones, juez/evals y consolidación de memoria a `agy` primero (commit `e569119`, 2027-01-01 16:14 Lima)

- Migrados a **`agy` primero** (con respaldo controlado):
  - **Radar:** `src/systems/radar/cliente_openrouter.py`, `src/systems/radar/etapa1_curador.py`, `src/systems/radar/etapa2_analista_openrouter.py` y `src/systems/radar/etapa4_compilador.py`.
  - **Lecciones de purga:** `src/core/lecciones_purga.py`.
  - **Juez y evaluaciones:** `src/systems/evals/juez.py` y `src/systems/evals/ejecutar_evals.py`.
  - **Consolidación de memoria:** `src/core/memoria_consolidador.py`.
- Se agregó la prueba estática `src/core/test_sin_llamadas_directas_motor.py` para impedir nuevas llamadas directas a motores fuera del enrutamiento centralizado.

## 3. Paso 6 — Despachos detached con continuación de cascada y salida JSON de `agy` como `done` (commit `f42e93b`, 2027-01-01 18:31 Lima)

- La salida JSON única de `agy` en modo detached se reconoce como `done` y **ya no se marca `muerte_silenciosa_sin_done`** cuando es válida; si la salida está vacía, truncada o contiene error sigue clasificándose como fallo.
- Los despachos detached persisten `deleg_<tag>.cascada.json` y continúan la cascada automáticamente al cerrar con un fallo reintentable desde:
  - cierre y monitor (`src/core/cierre.py`, `src/core/monitor.py`, `src/core/monitor_desacoplado.py`),
  - flujos (`src/core/flujo.py`), y
  - buzón (`src/core/buzon_ordenes.py`, `src/core/buzon_cola.py`).
- **Cortes sin fallback a Cline:** barrera de seguridad y topes **no** continúan a Cline. La cuota Gemini agotada en `mid` detenía y escalaba en el paso 6; la enmienda del 1-ene-2027 (sección 5) la hace saltar a `claude-sonnet-5-5-low`, y solo se detiene si Claude también está agotado.
- **Módulos nuevos:** `src/core/cascada_detached.py`, `src/core/cierre_cortes.py` y `src/core/frenos_ejecucion.py`.
- **Pruebas:** 12 pruebas agregadas en `src/core/test_cascada_detached.py`.

## 4. Diagnóstico del bug `base_inexistente`

- En los **9 cierres** con fallback desde `agy-gemini` aparece `finops_motivo`: `"base_inexistente: ...shared/db/ecosistema.db"`, únicamente porque el espejo FinOps es fail-soft y la base SQLite local no existe.
- El **motivo real** del fallback registrado en el ledger es `acciones_denegadas_headless` en los 9 casos.
- La ausencia de la base **no dispara cambio de motor** ni error de cascada.
- **Decisión de Jeremy:** tratar la base como opcional; si falta, se omite el espejo con nota, sin fallback y sin error de cascada. Ese ya es el comportamiento implementado en `src/core/finops_agentes.py::espejar_costo_despacho`.
- No se tocó `shared/db`.

## 5. Enmienda de cascada por tiers (1-ene-2027) y cierre del ADR

Jeremy aprobó la enmienda en el chat (hora Lima):
- 18:40: "si suena bien en high agregame sonnet dependiendo cual es mas grande en mid agrega los claude lows"
- 18:43: "por favor aprueba el cambio"

Modelos Claude que `agy` expone en PER0: `claude-sonnet-5-5-low`, `claude-sonnet-5-5-medium`, `claude-sonnet-5-5-high`, `claude-opus-5-5-low`, `claude-opus-5-5-medium`. No hay Haiku; el Claude low más pequeño es `claude-sonnet-5-5-low`.

Orden vigente en `src/core/config_bolsas_motores.json` → `cascada_por_tier` (commit `a6a69aa`, despacho `arquitecto-ecosistema` por `agy`):
- `low`: sin cambios (`gemini-4-neon-low` → `gemini-4-neon-medium` → OpenRouter).
- `mid`: `gemini-4-neon-medium` → `gemini-4-neon-high` → `gemini-4-neon-xhigh` → `agy-claude` `claude-sonnet-5-5-low`. Reemplaza «si Gemini se agota, se bloquea». Sigue sin OpenRouter.
- `high`: `gemini-4-neon-xhigh` → `agy-claude` `claude-sonnet-5-5-medium` → `agy-claude` `claude-opus-5-5-medium` (Sonnet antes que Opus). Sin OpenRouter.

Dónde vive el orden: `cascada_por_tier` en `src/core/config_bolsas_motores.json`. `src/core/bolsas_motores.py` lo lee en `_pasos_candidatos` y no fija esos slugs por tier. El SSOT `src/core/config_roles_modelos.json` solo declara el `tier` de cada rol; no se cambió ni se reselló. Hay slugs Gemini fijos fuera de ese orden: el respaldo `"gemini-4-neon-medium"` si la config no declara modelo, y la lista `preferidos` del reintento por capacidad incompleta.

Los Claude comparten `grupo_cuota` `"Claude and GPT models"`: si Sonnet agota esa cuota, la cascada no prueba Opus. Una denegación de seguridad sigue sin cambiar de motor. El caso de capacidad incompleta en `mid` (allowlist de comandos de `agy`, idéntica en `agy-claude`) reintenta un Gemini y escala, sin pasar a Claude.

El ADR de `docs/memoria/decisiones.md` quedó **aprobado e implementado** (commit `400b2ea`), con la enmienda y los commits `a0d56a0`, `c8769fa`, `d8c55ef`, `de28dad`, `acdc980`, `e569119`, `f42e93b` y `a6a69aa`. La aprobación Nivel 2 se registró en `logs/aprobaciones_nivel2.json` (ignorado por git) para la terna `(despacho_id, arquitecto-ecosistema, docs/memoria/decisiones.md)`. El primer intento fue denegado porque `runner.py` no pasa `despacho_id=clave` a `preparar_ejecucion`; el segundo se hizo con `ECOSISTEMA_DESPACHO_ID` igual a la clave del despacho, que es el valor que el mecanismo ya lee. No se usó Cline.

## 6. Pendientes abiertos

- `src/systems/evals/config_evals.json` sigue con `modelo_juez: "anthropic/claude-haiku-5.5"` porque ningún rol lo incluye en `escribe_en` (hueco de frontera de escritura).
- `src/core/sesion_raiz.py` no se migró a `agy` en esta corrida.
- `runner.py` no propaga la clave del despacho como `despacho_id`, así que una aprobación Nivel 2 registrada no llega al hijo `agy` salvo que se defina `ECOSISTEMA_DESPACHO_ID` antes del despacho.

## 7. Propuesta de actualización para `BACKLOG.md` (dueño: `despachador`)

El intento de edición directa sobre `BACKLOG.md` fue bloqueado por la barrera de fronteras (`Barrera F2 agy (frontera_roles)`: `'programador'` no escribe en `BACKLOG.md`; el rol propietario en el SSOT es `despachador`). Se deja la propuesta lista para que `despachador` (o la sesión raíz) la aplique:

### 7.1 Actualización de la fila `BOLSAS-TIERS-LMH`

```markdown
| BOLSAS-TIERS-LMH | **Migración «agy por defecto» (aprobada por Jeremy el 31-dic-2026) — Pasos 1 a 6 hechos en `PER0`:** **Paso 1 (`d6d0636`):** bloqueo por defecto de overrides directos a Cline/OpenRouter (`--politica openrouter`, `--bolsa openrouter`, `solo-bolsa` sobre `openrouter`, `bolsa_forzada`, `ECOSISTEMA_POLITICA_MOTOR`) salvo excepción aprobada con `--motivo-override` / `ECOSISTEMA_MOTIVO_OVERRIDE`, y registro por intento (`politica`, `motor`, `bolsa_id`, `model`, `motivo_clasificado`, `intentos_motor`). **Paso 2 (`c8769fa`):** tiers `low`/`mid`/`high` en el SSOT sellado (9 roles mapeados) y cascada por tier en `config_bolsas_motores.json` / `bolsas_motores.py` (`low`: Gemini low → 1 reintento Gemini → OpenRouter barato; `mid`: Gemini medium → high → xhigh, sin Claude ni OpenRouter, bloquea si Gemini se agota; `high`: Gemini xhigh → Claude opus, Claude solo en `high`; cuota compartida `"Gemini Models"` sin rotación ante agotamiento real; denegación de seguridad nunca cae a Cline). **Paso 3 (`d8c55ef`):** clasificación de los 7 tipos de fallo en `src/core/clasificacion_fallos.py`, `bolsas_motores.py`, `runner.py`, `cierre.py` y `ledger.py`, con registro de `motivo_clasificado` en ledger y pruebas simuladas. **Paso 4 (`de28dad`):** `agy` supervisado en `guard_agy.py`, `politica_escritura_agy.py` y `config_bolsas_motores.json` (Nivel 2 solo con aprobación por despacho+rol+ruta, allowlist explícita MCP, comandos de lectura anclados sin `Get-Date`, deny permanente de `.agents/**` y subagentes nativos, paridad `--settings`). **Paso 5a (`acdc980`):** adaptador `agy` solo lectura en `guardrails_llm.py` / `config_guardrails_llm.json`, retiro de Bionic del código activo y configs, y migración de `enrutador.py` y `grafo_genealogia.py` a `agy` primero con OpenRouter como respaldo normal. **Paso 5b (`e569119`):** migración de radar (`cliente_openrouter`, `etapa1`, `etapa2`, `etapa4`), `lecciones_purga`, juez/`ejecutar_evals` y `memoria_consolidador` a `agy` primero + prueba estática `test_sin_llamadas_directas_motor.py`. **Paso 6 (`f42e93b`):** salida JSON única de `agy` detached reconocida como `done` (no `muerte_silenciosa_sin_done` si es válida), continuación de cascada vía `deleg_<tag>.cascada.json` desde cierre/monitor, flujo y buzón (barrera de seguridad, tope y cuota `mid` agotada no continúan a Cline), módulos nuevos `cascada_detached.py`, `cierre_cortes.py`, `frenos_ejecucion.py` y 12 pruebas en `test_cascada_detached.py`. **Diagnóstico `base_inexistente`:** la base ausente solo omite el espejo FinOps fail-soft (`espejar_costo_despacho`), sin disparar cambio de motor; los 9 fallbacks fueron por `acciones_denegadas_headless`. **Pendientes:** `src/systems/evals/config_evals.json` sigue con `modelo_juez` `anthropic/claude-haiku-5.5` (hueco de frontera: ningún rol lo tiene en `escribe_en`); `sesion_raiz.py` no se migró a `agy` en esta corrida; `docs/memoria/decisiones.md` sigue sin marcar el ADR de cascada por tiers como «aprobado e implementado» mientras no exista `logs/aprobaciones_nivel2.json` | **hecho en `PER0` (Pasos 1 a 6 hechos; 3 pendientes acotados)** | `src/core/config_roles_modelos.json` · `src/core/config_bolsas_motores.json` · `src/core/bolsas_motores.py` · `src/core/clasificacion_fallos.py` · `src/core/guard_agy.py` · `src/core/politica_escritura_agy.py` · `src/core/guardrails_llm.py` · `src/core/cascada_detached.py` · `src/core/cierre_cortes.py` · `src/core/frenos_ejecucion.py` · `src/core/test_sin_llamadas_directas_motor.py` · `src/core/test_cascada_detached.py` · `docs/bitacora_cline/60_agy_por_defecto_overrides_y_tiers.md` · `docs/bitacora_cline/66_agy_por_defecto_pasos3_4.md` · `docs/bitacora_cline/67_agy_por_defecto_pasos5_6.md` · commits `d6d0636`, `c8769fa`, `d8c55ef`, `de28dad`, `acdc980`, `e569119`, `f42e93b` |
```

### 7.2 Filas nuevas propuestas (solo texto, sin implementar)

```markdown
| OBSERVABILIDAD-MODELOS | **Fase 1:** resumen de texto por CLI (sin TUI ni UI) leyendo el ledger, sin dependencias pesadas: costo por motor/modelo/rol/tier, tasa de fallback y `motivo_clasificado`, latencia y cuota Gemini. **Fase 2:** exportar solo metadatos desde `cierre.py` a Langfuse cloud (plan gratuito): modelo, tokens, costo, tiempo y resultado — **NUNCA** prompts ni respuestas. Langfuse (gratuito, solo metadatos) es el reemplazo planificado de `shared/db` como almacén FinOps, por preferencia de Jeremy (no implementar Langfuse ahora). **Prerrequisito:** cada cierre debe registrar siempre `rol`, `tier`, `motor` y `modelo` (hoy 25 cierres antiguos no tienen `motor` y ninguno tiene el campo `rol`, aunque sí `agent_id`) | **aprobado por Jeremy como mejora planificada, no activa** | Encargo `logs/aula_tareas/bitacora67_backlog.md` (1-ene-2027) · `src/core/cierre.py` · `logs/delegacion_idempotencia.jsonl` |
| CONSEJO-INVESTIGACION | Modo «consejo» de `investigador-ia`, sin rol nuevo y sin subagentes (`MAX_DEPTH=1`), orquestado en Python por `flujo.py`. Se hace después de `agy`-por-defecto y de `OBSERVABILIDAD-MODELOS`. **1) Buscador:** un paso Python consulta todos los motores (Google vía `agy` Gemini, gratis; OpenRouter `web_search` con Exa, Parallel y Perplexity); un modelo barato solo genera 3–4 variantes de consulta y no filtra, resume ni ordena; los resultados se deduplican por URL en un pool común de evidencia conservando fuente y motor. **2) Consejo:** 3–4 modelos baratos de familias distintas (Gemini vía `agy`; DeepSeek, Qwen y Mistral vía OpenRouter) responden a ciegas y en paralelo, solo lectura, usando solo ese pool; cada uno entrega criterios, hechos con citas y conclusión, y marca evidencia insuficiente. **3) Sintetizador:** `agy` `gemini-4-neon-xhigh` (gratis); no opina: compara, separa hechos con fuente de opiniones, y muestra acuerdos, desacuerdos y afirmaciones de un solo modelo; si no hay consenso sobre «cuál es el mejor», entrega la mejor opción por caso de uso. **Tope:** US$0.05 por consulta, contado en el ledger. Pueden pasar datos de genealogía, pero nada va al repo ni a los logs | **mejora planificada, aprobada por Jeremy el 1-ene-2027** (después de `agy`-por-defecto y `OBSERVABILIDAD-MODELOS`) | Encargo `logs/aula_tareas/bitacora67_backlog.md` (1-ene-2027) · `src/core/flujo.py` · `src/skills/investigador-ia/SKILL.md` |
```

## 8. Verificación de esta bitácora

- Rama verificada: `PER0` (`C:/Proyectos/Ecosistema_Multiagente`).
- Archivos de esta bitácora: `docs/bitacora_cline/67_agy_por_defecto_pasos5_6.md` y su entrada en `docs/bitacora_cline/INDICE.md`.
- Compuertas ejecutadas en modo lectura tras escribir la bitácora: `ruff check .`, `audit_secrets`, `memoria_check --check`, `candado_ssot --check` y `pytest` focalizado sobre generación de índice de documentos (`src/core/test_gen_indice_docs.py`).
- **Nota:** la propuesta de la sección 7 ya está aplicada en `BACKLOG.md`, con la enmienda de tiers y el cierre del ADR. Los índices se regeneraron antes del commit.
- **Restricciones:** al crear la bitácora no se tocó `shared/db` ni el SSOT. El ADR se cerró después, en el commit `400b2ea`, por la vía Nivel 2 aprobada por Jeremy.
- **Dependencias nuevas:** ninguna.
