---
tipo: bitacora
estado: vigente
fecha: 2027-01-01
tema: Modo consejo de investigador-ia (CONSEJO-INVESTIGACION)
resumen: Implementa consejo_buscador, consejo_investigacion, annotations en guardrails_llm, delegacion en flujo.py, /consejo opt-in en buzon_ordenes y pruebas sin red.
---

# Bitácora 68 — Implementación de `CONSEJO-INVESTIGACION`

- **Nivel:** 1 (`programador`, código y pruebas en `src/core/`, bitácora en `docs/bitacora_cline/`).
- **Dueño:** `programador`.
- **Rama verificada:** `PER0`.
- **Encargo:** `logs/aula_tareas/consejo_impl.md` (fila `CONSEJO-INVESTIGACION` de `BACKLOG.md`).
- **Commit / push:** no realizados (según indicación explícita del encargo).

## 1. Archivos creados y modificados

- `src/core/consejo_buscador.py` (nuevo): Etapa 1 (buscador multi-motor).
  - Generación de 3–4 variantes de consulta con `agy` (`gemini-4-neon-low`, costo 0) y respaldo barato permitido (`google/gemini-3.5-flash-lite`) si `agy` falla; elige 3 variantes automáticamente cuando 4 variantes × motores pagados no caben en el tope US$0.05. El modelo generador solo produce variantes (no filtra, no resume ni ordena).
  - Consulta a todos los motores para cada variante: Google vía `agy` Gemini (gratis, solo lectura) y OpenRouter web plugin (`parallel` en modo `turbo`, `perplexity`, `exa`) pasando siempre por `src.core.guardrails_llm.llamar_llm_seguro` (cero clientes HTTP nuevos).
  - Extracción de URLs desde `message.annotations` (`url_citation`: `url`, `title`, `content`) y respaldo desde el texto sin inventar fuentes.
  - Deduplicación por URL normalizada en un pool común conservando `url`, `url_normalizada`, `titulo`, `extracto`, `motores`, `variantes` y `fuentes` (procedencia completa).
  - Control de presupuesto previo (`ControlPresupuesto`, thread-safe) con estimaciones por motor (`exa` US$0.007, `parallel` US$0.001, `perplexity` US$0.005 + tokens) y consolidación con `usage.cost` real cuando viene en la respuesta.
  - Tolerancia a fallos: un motor fallido se registra en `motores_fallidos` sin abortar el resto.
- `src/core/consejo_investigacion.py` (nuevo): Orquestador completo, Etapas 2 y 3, ledger, privacidad y CLI.
  - Etapa 2 (Consejo): 4 modelos de familias distintas en paralelo (`ThreadPoolExecutor`) y a ciegas (`gemini-4-neon-low` vía `agy`; `deepseek/deepseek-v4.1-flash`, `qwen/qwen4-35b-a3b` y `mistralai/mistral-nemo` vía OpenRouter), solo lectura, usando únicamente el pool. Cada respuesta se normaliza a `criterios`, `hechos` (verificados contra el pool), `conclusion` y `evidencia_insuficiente`. Si un modelo falla o es rechazado por la allowlist (`modelo_no_en_allowlist`), se registra en `modelos_fallidos` y continúa.
  - Etapa 3 (Sintetizador): `agy` `gemini-4-neon-xhigh` (gratis, solo lectura), sin opinar; compara respuestas, separa hechos con fuente de opiniones y entrega `sintesis`, `acuerdos`, `desacuerdos`, `afirmaciones_unicas`, `mejor_por_caso_de_uso` (obligatorio cuando no hay consenso) y `conclusiones_por_modelo`, con respaldo determinista si `agy` falla.
  - Tope duro US$0.05 contado en `logs/delegacion_idempotencia.jsonl` (solo metadatos: `rol=investigador-ia`, `modo=consejo`, `motor`, `modelo`, `costo_usd`, `etapa`, `estado`).
  - Privacidad: `logs/consejo/<consulta_id>.meta.json` (gitignored) escribe únicamente metadatos (motores, modelos, costos, conteos, fallos, tope); nunca pregunta, variantes, pool ni respuestas. El resultado completo se imprime por `stdout`.
  - CLI: `python -m src.core.consejo_investigacion "<pregunta>"` (`--tope-usd`, `--texto`).
- `src/core/guardrails_llm.py` (editado): `_resultado` ahora preserva `annotations` (`choices[0].message.annotations`) para exponer `url_citation` de OpenRouter sin abrir otro cliente.
- `src/core/flujo.py` (editado): expone la delegación delgada `ejecutar_consejo(pregunta, **kwargs)` sin reescribir `flujo.py`.
- `src/core/buzon_ordenes.py` (editado): soporte opt-in `/consejo <pregunta>` controlado por `consejo_activo` (por defecto `False` en `_DEFECTOS`, espejo exacto de `flujo_activo`).
- `src/core/test_consejo_investigacion.py` (nuevo): pruebas unitarias con motores simulados, sin red y costo US$0.

## 2. Bloqueos de frontera reportados (sin forzar)

1. **`src/core/config_guardrails_llm.json` (fuera de frontera de `programador`):** `qwen/qwen4-35b-a3b` y `mistralai/mistral-nemo` aún no figuran en la allowlist JSON. No se editó ese archivo; `consejo_investigacion.py` ya queda preparado para invocarlos y, mientras no estén en la allowlist, captura `ValueError("Modelo no permitido...")` como `modelo_no_en_allowlist` y continúa con el resto del consejo.
2. **`src/core/config_buzon.json` (fuera de frontera de `programador`):** no se editó el JSON. `buzon_ordenes.py` lee `consejo_activo` con valor por defecto `False` cuando la clave no existe en `config_buzon.json`.

## 3. Verificación y QA

- `ruff check .`: **0 errores** (`All checks passed!`).
- `python -m src.systems.radar.audit_secrets`: **rc 0**, sin secretos evidentes.
- `python -m src.core.candado_ssot --check`: **ok** (`coincide con el sello autorizado`).
- `python -m src.core.memoria_check --check`: **ok**.
- Línea base (`pytest -q` antes de los cambios): **2316 passed, 1 skipped**.
- `pytest` focalizado (`test_consejo_investigacion.py`, `test_sin_llamadas_directas_motor.py`, `test_guardrails_ecosistema.py`, `test_flujo.py`, `test_buzon_ordenes.py`): **169 passed**.
- `pytest -q` completo tras la implementación: **2325 passed, 1 skipped** (1 fallo inicial en ficha de esta bitácora por longitud de `tema`/`resumen`, corregido y re-verificado).
- Revisión con `agy`: omitida (esta sesión corre directamente sobre `agy` y el encargo no solicita commit/push).
- Dependencias nuevas: ninguna.
- Archivos no tocados: `BACKLOG.md`, `shared/db/**`, `.env`, SSOT (`config_roles_modelos.json`), `docs/memoria/decisiones.md`.

## 4. Ajuste del 1-ene-2027 (decisiones de Jeremy, 11:07 y 11:08 PM)

- **Encargo:** `logs/aula_tareas/consejo_ajuste.md` (sin consulta real, sin instalar ni probar herramientas externas, sin commit ni push).
- **Cambios en código (`src/core/`):**
  - `src/core/consejo_investigacion.py`:
    - **Configuración declarativa en JSON:** se elimina la lista hardcodeada de miembros y sintetizador en Python; `cargar_config_consejo(ruta)` carga y valida `src/core/config_consejo_investigacion.json` (fail-closed si falta o si algún miembro/sintetizador intenta desactivar `solo_lectura` o habilitar fallback a OpenRouter para `agy`/`agy-claude`).
    - **6 miembros de empresas distintas (en JSON):** `gemini-helium-low` (`agy` con búsqueda Google), `claude-sonnet-5-5-low` (`agy-claude`, esfuerzo bajo, gratis por suscripción), `openai/gpt-5-nano`, `deepseek/deepseek-v4.1-flash`, `qwen/qwen4-35b-a3b` y `mistralai/mistral-nemo` (OpenRouter).
    - **Omisión de `claude-sonnet-5-5-low` sin fallback:** si la cuota `agy-claude` está agotada (por `verificar_cuota_bolsa` previo o por error de cuota en ejecución), el miembro se omite (`estado=omitido_cuota`, `modelos_omitidos`), nunca cae a OpenRouter Haiku ni cambia de esfuerzo, y la síntesis lo menciona explícitamente.
    - **Sintetizador tier `mid` con respaldo configurable:** lee `sintetizador.modelo` (`gemini-helium-medium`) y `sintetizador.respaldo` (`gemini-4-neon-high`) desde el JSON; se retira `gemini-4-neon-xhigh`. Si falla el primario intenta el respaldo y, si ambos fallan, aplica la síntesis determinista.
    - **Tope duro US$0.10:** `TOPE_USD_CONSEJO = 0.10` contado en `logs/delegacion_idempotencia.jsonl`; aborta llamadas pagadas restantes si se superaría y reporta `estado=parcial` (`motivo=tope_usd`).
    - **Solo lectura estricto:** `_validar_invocacion_solo_lectura` impide `tools`, `tool_choice`, `functions`, `function_call` o `extra` en miembros y sintetizador; los prompts prohíben instalar, probar o registrarse en herramientas o tocar archivos.
  - `src/core/consejo_buscador.py`: `MODELO_AGY_BUSCADOR = "gemini-helium-low"` y tope por defecto `0.10` en `ControlPresupuesto`.
  - `src/core/guardrails_llm.py`: `RouterLLM.call` enruta `provider in ("agy", "agy-claude")` por `_call_agy_solo_lectura` (`--mode plan --sandbox` y denylist sin escritura ni comandos). Sin clientes HTTP nuevos.
  - `src/core/test_consejo_investigacion.py`: 13 pruebas unitarias (sin red, costo US$0) cubriendo los 6 miembros desde JSON, sintetizador `gemini-helium-medium` con respaldo `gemini-4-neon-high`, tope `0.10`, omisión de `claude-sonnet-5-5-low` sin cuota y sin fallback a OpenRouter con mención en la síntesis, y solo lectura extremo a extremo (`agy`/`agy-claude` y OpenRouter).
- **Bloqueos de frontera reportados (sin forzar escritura en JSON):**
  1. **`src/core/config_consejo_investigacion.json` (crear, dueño `arquitecto-ecosistema`):** fuera de la frontera de `programador` (`src/**/*.py`). `cargar_config_consejo()` ya apunta a esa ruta y falla en cerrado hasta que se cree el JSON con los 6 miembros, sintetizador `gemini-helium-medium` + respaldo `gemini-4-neon-high` y `tope_usd: 0.10`.
  2. **`src/core/config_guardrails_llm.json` (editar, dueño `arquitecto-ecosistema`):** faltan en la allowlist `gemini-helium-low` (`agy`), `gemini-helium-medium` (`agy`), `claude-sonnet-5-5-low` (`agy-claude`), `openai/gpt-5-nano` (`openrouter`), `qwen/qwen4-35b-a3b` (`openrouter`) y `mistralai/mistral-nemo` (`openrouter`). No se editó.
- **Verificación y QA del ajuste:**
  - `pytest -q src/core/test_consejo_investigacion.py`: **13 passed**.
  - `pytest -q` completo: **2329 passed, 1 skipped**.
  - `ruff check .`: **All checks passed!**.
  - `python -m src.systems.radar.audit_secrets`: **rc 0** (sin secretos evidentes).
  - Sin consulta real ejecutada, sin commit ni push.
