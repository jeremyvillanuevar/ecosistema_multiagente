---
tipo: propuesta
estado: vigente
fecha: 2026-12-16
tema: Diagnostico y propuesta MENORES de auditoria y radar
resumen: Estado real comprobado de asistente-escritorio, _tiers, perfil cline-free/nemotron-3.5-super-vl y pendientes menores abiertos de la auditoria del 16-dic y del radar. Solo diagnostico y propuesta.
---

# Propuesta MENORES — Diagnóstico y opciones (16-dic-2026)

Estado: **propuesta para decisión de Jeremy**. No se modificó el SSOT (`src/core/config_roles_modelos.json`), su sello, la allowlist, ningún `SKILL.md` ni código de producción.

---

## 1. `asistente-escritorio` (`deepseek/deepseek-flash`)

### Estado real comprobado
- **SSOT y skill:** en `src/core/config_roles_modelos.json` (`roles.asistente-escritorio`) y `src/skills/asistente-escritorio/SKILL.md` figura con `provider = "deepseek"`, `model = "deepseek-flash"`, `prioridad = "low"` y `enrutable = true`. En `src/core/config_guardrails_llm.json` figura `"deepseek-flash": "deepseek"`, y en `src/core/config_presupuesto.json` (`por_rol`) tiene `tope_usd = 0.05`, `max_iteraciones = 60`.
- **Fallo de autenticación:** en `docs/archivo_despachos.md` (corrida del `2026-12-15 21:49 Lima`), el despacho terminó con `Authentication Fails (governor)` (`US$0.000000`, `0/0` tokens).
- **Bloqueo en el buzón (`roles_no_despachables`):** desde S2.32 (`docs/bitacora_cline/36i_buzon_fallback_y_respuestas.md`), `src/core/config_buzon.json` y `src/core/buzon_ordenes.py` listan `roles_no_despachables = ["asistente-escritorio"]` (fail-closed: si la lista se vacía o corrompe en JSON, vuelve al default en código). El buzón no lo despacha, pero el rol sigue en el SSOT como `enrutable: true` y carece de casos de tarea en el banco (`docs/propuesta_f3_modelos_por_rol.md`).

### Opciones
1. **Arreglar autenticación / alinear proveedor:** verificar y corregir `DEEPSEEK_API_KEY` (y validar el id real frente al catálogo de DeepSeek), o migrar el rol a OpenRouter (por ejemplo `openrouter/deepseek/deepseek-v4.1-flash`, como sugería P2 de la auditoría) y retirarlo de `roles_no_despachables` en `src/core/config_buzon.json`.
2. **Retirar el rol:** si no se va a usar ni evaluar en el banco, eliminarlo del SSOT (`config_roles_modelos.json`), `roles_operativos.json`, `config_presupuesto.json`, `config_buzon.json` y su `SKILL.md`, y regenerar `shared/REGISTRO_ROLES.md`.
- **Gobernanza:** cualquier cambio de modelo o retiro de rol del SSOT requiere decisión de Jeremy y ejecución mediante despacho autorizado a `arquitecto-ecosistema` con sellado `candado_ssot --sellar`.

---

## 2. Bloque `_tiers` en el SSOT (retirado en S2.41)

> **Estado actualizado (S2.41, 16-dic-2026):** Jeremy aprobó el retiro de `_tiers`. El bloque muerto fue retirado del SSOT por `arquitecto-ecosistema` despachado (sello `173ae9d7...`) y se eliminaron sus lectores (`roles_repo.catalogo_tiers`, `RouterLLM.call(tier=...)` ahora exige `model` fail-closed, y `precios_ssot._modelos_usados_ssot` lee solo `roles`), con pruebas y documentación alineadas en `docs/bitacora_cline/36x_s241_retiro_tiers.md`.

### Estado real comprobado (diagnóstico previo al retiro)
- En `src/core/config_roles_modelos.json`, los tres niveles (`low`, `mid`, `max`) apuntan al mismo destino: `openrouter` / `deepseek/deepseek-v4.1-flash`.
- **Consumidores reales en código (`git grep`):**
  - `src/core/roles_repo.py::catalogo_tiers()`: lee `_tiers` del SSOT (fail-closed: devuelve `{}` si no existe).
  - `src/core/guardrails_llm.py`: deriva `CONFIG_MODELOS = catalogo_tiers()` y lo consulta únicamente en `RouterLLM.call(..., tier="low", model=None)` cuando `model` es `None` (lanza `ValueError` si el tier no existe). El punto de entrada principal `llamar_llm_seguro(messages, model, timeout)` (usado por `enrutador.py` y `grafo_genealogia.py`) siempre pasa `model` explícito y no usa `_tiers`.
  - `src/core/precios_ssot.py`: valida precios declarados también para los modelos usados en `_tiers`.
  - **Candados en pruebas:** `src/core/test_arquitectura_router.py` (`assert "low" in CONFIG_MODELOS`) y `src/core/test_paridad_roles_modelos.py::test_los_tiers_no_cambiaron_y_el_guardrail_deriva_del_ssot` (fija los tres niveles exactos).

### Qué implicaría borrarlo o diferenciarlo
- **Diferenciarlo (P3):** asignar modelos distintos a `low`/`mid`/`max` en el SSOT si se va a usar `RouterLLM.call(tier=...)`, asegurando su presencia en `config_guardrails_llm.json` y `_precios_modelos`, actualizando `test_paridad_roles_modelos.py` y sellando el SSOT vía `arquitecto-ecosistema` despachado.
- **Borrarlo:** al no usarse en la vía principal (`llamar_llm_seguro` exige `model`), eliminar `_tiers` implicaría hacer `model` obligatorio en `RouterLLM.call` (o retirar `tier`), quitar `catalogo_tiers()` / `CONFIG_MODELOS` de `roles_repo.py` y `guardrails_llm.py`, ajustar `precios_ssot.py` y actualizar `test_arquitectura_router.py` y `test_paridad_roles_modelos.py`, además de editar y sellar el SSOT vía `arquitecto-ecosistema` despachado.

---

## 3. Perfil huérfano `cline-free/nemotron-3.5-super-vl`

### Estado real comprobado (`git grep`)
- Las búsquedas `git grep -n "nemotron"` y `git grep -n "cline-free"` encuentran coincidencias **únicamente en documentación** (`BACKLOG.md` y `docs/auditorias/2026-12-16_auditoria_perfiles_cline.md`).
- **No está en el repositorio:** no figura en `src/core/config_roles_modelos.json`, ni en `src/core/config_guardrails_llm.json`, ni en `src/core/config_llaves.json`, ni en ningún módulo Python.
- Existe solo en el perfil local del usuario fuera del repositorio (`~/.cline/data/settings/providers.json`, entrada `cline`, sin uso desde el 2026-12-06 según la auditoría del 16-dic).

### Propuesta
- Decidir en el entorno local del usuario si se elimina esa entrada huérfana de `providers.json` o se documenta explícitamente como respaldo manual externo (si algún día se invocara vía ecosistema exigiría alta en `config_guardrails_llm.json`). No requiere cambios en el repositorio.

---

## 4. Menores abiertos de la auditoría (`2026-12-16`) y menores del radar

### Contexto: qué ya quedó resuelto tras `docs/auditorias/2026-12-16_auditoria_perfiles_cline.md`
- `SEC-HOOKS` (limpieza de `~/.cline/data/logs/hooks.jsonl`, PR #23, `docs/auditorias/2026-12-16_sec_hooks_resumen.md`).
- `F1` aviso + corte en todas las vías (`docs/bitacora_cline/36p_f1_mismatch_aviso.md`).
- `F2-BARRERA` hook `PreToolUse.py` + `barrera_comandos.py` (`docs/bitacora_cline/36t_f2_barrera_hook.md`).
- `F5-F6` `por_rol` 8/8 y `_precios_modelos` en el SSOT (`docs/bitacora_cline/36r_f5_f6_por_rol_precios.md`).
- `F3` / P2 evaluación comparativa lista en `docs/propuesta_f3_modelos_por_rol.md` (pendiente de decisión de Jeremy).

### Qué sigue abierto (con evidencia)
1. **Mezcla del namespace `radar` en el reporte FinOps (F6 / P4):** en `src/core/presupuesto.py` (`_filas_finops` y `reporte`), los registros de `finops_log` generados por el radar (`src/systems/radar/etapa1_curador.py` con `sistema='sys3_radar_ia'`, `agente='curador'` y `src/systems/radar/etapa2_analista_openrouter.py` con `sistema='radar'`, `agente='analista'`) se agrupan dentro de `totales.por_rol` junto con los roles de agentes (`programador`, `arquitecto-ecosistema`, etc.). Tampoco hay un bloque separado por `sistema` en `formatear_reporte`.
2. **Residuos menores en el paquete `src/systems/radar/`:**
   - `src/systems/radar/test_ecosistema.db` permanece en el disco dentro del paquete (no rastreado por `git ls-files`, ignorado por `*.db` en `.gitignore`; ya anotado como ruido pendiente en `docs/bitacora_cline/33_higiene_estructural.md`).
   - `src/systems/radar/SKILL_evaluar_herramienta_ia.md` conserva la primera línea `# BORRADOR - criterio del curador del Radar (revisar y reemplazar por el criterio real de Jeremy)`.
3. **Endurecimiento pendiente del perfil local de Cline (F2 / P5):**
   - `telemetryOptOut=false` y `tools.web_search.enabled=true` en `~/.cline/data/settings/global-settings.json` (fuera del repo; pendiente decisión explícita).
   - Rotación/retención periódica de `~/.cline/data/logs/hooks.jsonl`: la limpieza puntual de secretos se aplicó en `SEC-HOOKS`, pero Cline continúa registrando entradas y salidas completas de herramientas (~98 MiB medidos) sin rotación automática.
4. **Resolución opaca de `@preset/ejecutor-cohere-fp8` (F1 / P1):** el corte y el aviso por Telegram ante MISMATCH están hechos, pero el SSOT sigue sin campo `"modelo_efectivo"` que permita verificar si OpenRouter cambia detrás del alias el modelo efectivo servido.
5. **Tope de flujo `0.20` (F5 / P6):** `src/core/config_presupuesto.json` fija `tope_usd_por_flujo: 0.20` (igual a `0.08` raíz + `0.12` programador); P6 proponía subirlo a `0.25` si se desea holgura para raíz + 2 saltos (actualmente `_comentario` documenta el diseño de `0.08 + 0.12`).
6. **Deriva menor de formato de identificador (F7):** en `SKILL.md` se escribe `provider/model` unido y en el SSOT separado; es cosmético y ya está vigilado por `src/core/test_paridad_roles_modelos.py`.
