---
tipo: bitacora
estado: vigente
fecha: 2026-12-31
tema: Migracion agy por defecto: overrides y cascada por tiers
resumen: Paso 1 (bloqueo de overrides a Cline/OpenRouter y traza por intento) y Paso 2 (tiers low/mid/high, cascada por tier, grupo_cuota Gemini y corte de seguridad sin fallback).
---

# Migración `agy` por defecto · Paso 1 (bloqueo de overrides) y Paso 2 (cascada por tiers `low`/`mid`/`high`)

- **Nivel:** 1 (implementación del código y configuración de bolsas tras la aprobación explícita de Jeremy el 31-dic-2026; el SSOT `src/core/config_roles_modelos.json` y el ADR en `docs/memoria/decisiones.md` ya fueron sellados en `a0d56a0`).
- **Dueños:** Paso 1 `programador` (commit `d6d0636`); Paso 2a SSOT/ADR `arquitecto-ecosistema` (commit `a0d56a0`, sello `632fed99456b...`); Paso 2b cascada por tiers `arquitecto-ecosistema` (este encargo, `logs/aula_tareas/paso2b_tiers.md`).
- **No se tocó en Paso 2b:** `src/core/config_roles_modelos.json` ni `src/core/ssot_gobernanza.json`, `docs/memoria/decisiones.md`, `src/systems/radar/*`, `shared/db/**`.

## 1. Paso 1 · Bloqueo por defecto de overrides a Cline/OpenRouter y traza por intento (commit `d6d0636`)

- **Motivación FinOps:** `agy` corre bajo suscripción (US$0 por despacho), mientras que un override directo a Cline/OpenRouter (`--politica openrouter`, `--bolsa openrouter`, `solo-bolsa` sobre `openrouter`, `bolsa_forzada`, `ECOSISTEMA_POLITICA_MOTOR=openrouter`) facturaba en OpenRouter sin dejar rastro explícito en el ledger.
- **Compuerta fail-closed (`bolsas_motores.validar_override_motor`):** todo arranque directo en motor `cline` / `openrouter` lanza `OverrideMotorBloqueadoError` salvo excepción aprobada con `--motivo-override` o `ECOSISTEMA_MOTIVO_OVERRIDE` (>= 5 caracteres tras colapsar espacios; saneado con `redactar_linea`, truncado a 200 caracteres y registrado con `WARNING`).
- **Trazabilidad por intento (`intentos_motor`):** se persisten `politica`, `motor`, `bolsa_id`, `model`, `motivo_clasificado` (`cascada_default`, `override_agy`, `override_excepcion`, `fallback_cuota`, `fallback_breaker`, `fallback_auth`, `fallback_binario`, `fallback_validacion`, `fallback_headless`, `fallback_error_motor`), `motivo_override`, `fallback_desde` e `intentos_motor` en selección, runner, ledger (`delegacion_idempotencia.jsonl`), `.meta.json`, `.cierre.json`, CLI (`delegacion`) y servidor MCP (`despachar_y_esperar`, `despachar_async`).

## 2. Paso 2a · Tiers `low`/`mid`/`high` en el SSOT sellado y ADR (commit `a0d56a0`)

El SSOT `src/core/config_roles_modelos.json` incorporó el campo declarativo `"tier"` en los 9 roles (sin alterar `model` ni `prioridad`) y fue resellado vía `candado_ssot` (`632fed99456b...`), registrando el ADR en `docs/memoria/decisiones.md`:

| Tier | Roles | Cascada aprobada `(bolsa_id, model)` |
| :--- | :--- | :--- |
| `high` | `arquitecto-ecosistema`, `despachador` | 1. `agy-gemini` (`gemini-4-neon-xhigh`) → 2. `agy-claude` (`claude-opus-5-5-medium`) *(Claude **solo** en `high`; sin OpenRouter)* |
| `mid` | `programador`, `investigador-ia`, `admin-genealogia`, `investigador-genealogia` | 1. `agy-gemini` (`gemini-4-neon-medium`) → 2. `agy-gemini` (`gemini-4-neon-high`) → 3. `agy-gemini` (`gemini-4-neon-xhigh`) *(sin Claude ni OpenRouter)* |
| `low` | `documentador`, `control-costos`, `consulta-genealogia` | 1. `agy-gemini` (`gemini-4-neon-low`) → 2. `agy-gemini` (`gemini-4-neon-medium`) → 3. `openrouter` (`@preset/ejecutor-cohere-fp8` del SSOT) *(sin Claude)* |

## 3. Paso 2b · Implementación de cascada por tiers, cuota compartida y corte de seguridad

1. **`src/core/config_bolsas_motores.json`:**
   - Se agregó `"cascada_por_tier"` con la secuencia exacta para `low`, `mid` y `high`.
   - Se actualizaron los defaults de `agy-gemini`: `"modelo_default": "gemini-4-neon-medium"` y `"modelos_por_rol"` (`arquitecto-ecosistema`, `despachador` → `gemini-4-neon-xhigh`; `documentador`, `control-costos`, `consulta-genealogia` → `gemini-4-neon-low`).
2. **`src/core/roles_repo.py`:**
   - Se agregó `TIERS_VALIDOS = ("low", "mid", "high")` y `resolver_tier_rol(agent_id: str) -> str`: normaliza alias legados, valida fail-closed contra el SSOT (`RolDesconocidoError` si el rol no existe, `ValueError` si el tier no es válido) y, para SSOT sintéticos de tests sin campo `tier`, deriva `"high"` si `prioridad == "max"` y `"mid"` en otro caso.
   - Se eliminó un `return` duplicado muerto en `_serializar_settings_agy`, manteniendo el módulo bajo el límite de 500 líneas (`492` líneas).
3. **`src/core/bolsas_motores.py`:**
   - **Cascada por tier (`_pasos_candidatos`, `resolver_motor_rol`):** resuelve `tier = roles_repo.resolver_tier_rol(rol_norm)` y lo expone en `seleccion["tier"]`, `resultado_dry_run`, `intentos_motor` y `enriquecer_resultado_bolsa`. Cuando `politica == "cascada"`, `bolsa_override is None`, `bolsa_forzada is None` y existe `cascada_por_tier[tier]`, construye los pasos candidatos `(bolsa_id, modelo_paso)` desde `cascada_por_tier[tier]`; si la configuración no declara `cascada_por_tier`, preserva la compatibilidad previa con `orden_cascada`. Respeta `modelo_override` sobre el primer paso elegible de esa bolsa sin sobrescribir pasos posteriores ni forzar modelos `agy` sobre `openrouter`.
   - **Identidad por intento `(bolsa_id, model)`:** `estado_fb` ahora rastrea `pasos_intentados` / `pasos_excluidos` (junto con `pasos_restantes` en `seleccion`, manteniendo `candidatas_restantes` compatible como lista de bolsas), habilitando múltiples intentos en `agy-gemini` (`low -> medium` en `low`; `medium -> high -> xhigh` en `mid`) sin bucles repetidos.
   - **Cuota compartida `grupo_cuota == "Gemini Models"`:** ante agotamiento real de cuota (piso de reserva, `429`, `resource_exhausted`, `quota`, breaker activo en la bolsa o en cualquier otra bolsa del mismo `grupo_cuota`), excluye la bolsa completa y todo paso que comparta `grupo_cuota`:
     - `low`: salta el 2.º Gemini y pasa directo a `openrouter`.
     - `mid`: corta de inmediato (`BolsaNoDisponibleError` en pre-chequeo o `cascada_detenida_por = "cuota_grupo_agotada:Gemini Models"` en runtime) sin rotar Gemini, sin Claude y sin OpenRouter.
     - `high`: salta directo a `agy-claude` (`claude-opus-5-5-medium`).
     Ante fallos de validación o salida vacía (`respuesta_vacia_agy`, sin denegación de seguridad ni freno), excluye únicamente `(bolsa_id, model)` y avanza al siguiente paso del tier sin activar el circuit breaker.
   - **Denegación de seguridad nunca cae a Cline/OpenRouter (`_detectar_denegacion_seguridad`, `_motivo_corte_cascada`, `evaluar_fallback_tras_ejecucion`):** cualquier señal de `detenido_por_barrera`, `procedencia_rechazada`, `acciones_denegadas_headless` / `denied_actions`, `Permission denied` / `Matches user-configured deny rule`, bloqueo de `guard_agy` (`Barrera F2 agy`) o denegación de escritura Nivel 2 corta la cascada de inmediato en el intento 1, incluso en tier `low`.

## 4. Pruebas y verificación (motores mockeados, costo US$0)

Archivos de prueba actualizados y ampliados:
- `src/core/test_bolsas_motores.py`: `resolver_tier_rol` (9 roles reales, alias, SSOT sintético y errores), matriz completa de los 9 roles × tier verificando el orden exacto `(bolsa_id, model)` y que `agy-claude` solo existe en `high`, `modelo_override` en primer paso elegible, `low` validación (`neon-low -> neon-medium -> openrouter`) vs cuota agotada (`neon-low -> openrouter`), `mid` validación (`medium -> high -> xhigh` y parada sin Claude/OpenRouter) vs cuota agotada (corte inmediato), `high` (`neon-xhigh -> claude-opus-5-5-medium` sin OpenRouter), cuota compartida `grupo_cuota == "Gemini Models"` entre bolsas, todas las variantes de denegación de seguridad en `low` sin caer a Cline/OpenRouter, bloqueo de overrides a OpenRouter sin `motivo_override` en los tres tiers, y actualización de pruebas legacy preservando cobertura de `orden_cascada` sin `cascada_por_tier`.
- `src/core/test_cascada_validacion.py`: validación de `cascada_por_tier` en config real, detección de denegaciones de seguridad en `validar_resultado_bolsa`, corte inmediato ante seguridad en tier `low` (`detenido_por_barrera`, `procedencia_rechazada`, `acciones_denegadas_headless`, `Permission denied`, Nivel 2), e identidad `(bolsa_id, model)` con escalado `medium -> high -> xhigh` y corte por `grupo_cuota` ante `429`.

Resultados de verificación:
- `.venv\Scripts\python.exe -m pytest -q src/core/test_bolsas_motores.py src/core/test_cascada_validacion.py src/core/test_delegacion.py src/core/test_mcp_despacho.py src/core/test_salud.py`: **218 passed** (línea base previa: 198 passed; +20 casos nuevos, 0 fallos).
- `.venv\Scripts\python.exe -m pytest -q src/core/test_candado_ssot.py src/core/test_paridad_roles_modelos.py src/core/test_memoria_consolidador.py src/core/test_guard_agy.py`: **182 passed**.
- `.venv\Scripts\python.exe -m pytest -q src/core/test_flujo.py`: **72 passed**.
- `.venv\Scripts\python.exe -m ruff check src/core/`: **0 errores (`All checks passed!`)**.

## 5. Pendientes para cierre en sesión raíz

- Hacer `git add` por nombre de los archivos tocados, regenerar `INDICE.md` (`python -m src.core.gen_indice_docs`) para incluir esta bitácora y validar `--check` antes del commit y push.
- Ejecutar consolidación de memoria bajo demanda (`memoria_consolidador`) al cerrar la entrega.
