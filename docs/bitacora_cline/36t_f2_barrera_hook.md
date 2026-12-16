---
tipo: bitacora
estado: vigente
fecha: 2026-12-16
tema: F2-BARRERA hook PreToolUse de Cline
resumen: Hook PreToolUse.py fail-closed con barrera_comandos.py, cierre detenido_por_barrera, prueba real en clon y pruebas con dobles.
---

# Encargo 36t — S2.37: F2-BARRERA, hook oficial `PreToolUse` de Cline

Fecha: 16-dic-2026 (Lima). Rama `semana2`. Autor: `programador` (respaldo agy).

## 1. Fuentes oficiales consultadas (Cline `cli-v3.0.76`)

- Ejemplos oficiales de hooks: https://github.com/cline/cline/tree/cli-v3.0.76/sdk/examples/hooks
- Ejecutor de hooks de archivo en Windows (`py -3` para `.py`): https://github.com/cline/cline/blob/cli-v3.0.76/sdk/packages/core/src/hooks/hook-file-hooks.ts
- Nombres y extensiones válidos (`PreToolUse.py`): https://github.com/cline/cline/blob/cli-v3.0.76/sdk/packages/core/src/hooks/hook-file-config.ts
- Búsqueda de rutas de hooks (`<workspace>/.cline/hooks`): https://github.com/cline/cline/blob/cli-v3.0.76/sdk/packages/shared/src/storage/paths.ts
- `cancel: true` detiene la corrida completa (`ControlledStopError`): https://github.com/cline/cline/issues/14697
- Comportamiento fail-open ante fallo o intérprete ausente (3.0.75/3.0.76): https://github.com/cline/cline/issues/15901

## 2. Qué se implementó

1. **Lógica pura solo con biblioteca estándar (`src/core/barrera_comandos.py`):**
   - `evaluar(payload, *, raiz_repo, genealogia_root=None) -> (bloquear, regla, motivo)` sin dependencias del venv, apta para ejecutarse con `py -3` global.
   - Cubre las 4 reglas (`borrado_masivo`, `reescritura_historia`, `secretos`, `genealogia` fuera de append-only) sobre `run_commands` (incluidos encadenados `; && |`, wrappers `cmd /c` / `powershell -Command`, subexpresiones `$(...)` y `python -c`), `read_files`, `editor` y `apply_patch`, manteniendo a salvo los flujos normales (sin falsos positivos).
   - Redacción stdlib (`redactar_comando`) y lector aislado de `GENEALOGIA_ROOT` (`leer_genealogia_root_env`).
   - Autoprueba CLI: `python -m src.core.barrera_comandos --autoprueba` (valida el hook real con `py -3`, o `sys.executable` con aviso si falta `py`, sobre 3 payloads: peligroso/normal/corrupto).
2. **Hook oficial versionado en el repo (`.cline/hooks/PreToolUse.py`):**
   - Lee JSON por stdin, importa `src.core.barrera_comandos` dentro del `try` de `main()` (fail-closed también ante fallo de importación, usando redacción local mínima y registrando solo el tipo de excepción, nunca su mensaje), devuelve `{}` o `{"cancel": true, "errorMessage": "Barrera F2 (<regla>): <motivo>. Pide autorización a Nexo/Jeremy."}` en una sola línea JSON y siempre sale con código `0`.
   - Fail-closed interno: cualquier excepción, fallo de importación o payload corrupto devuelve `cancel: true` con `"barrera: error interno"`.
   - Registra cada bloqueo y error interno en `logs/barrera_comandos.jsonl` (ya cubierto por `logs/*` en `.gitignore`), con `ts` ISO con zona, `regla`, `herramienta`, `comando` redactado y truncado a 300 caracteres, `workspace` y `taskId` si viene; nunca guarda contenido de archivos ni el payload completo.
3. **Cierre y circuito de despacho (`detenido_por_barrera`):**
   - `src/core/eventos.py` (`extraer_conversation_ids`, `buscar_bloqueo_barrera`), `src/core/cierre.py`, `src/core/ledger.py`, `src/core/monitor.py`, `src/core/runner.py` y `src/core/buzon_ordenes.py`.
   - Cuando `run_result.finishReason` (o `done.reason`) es `"aborted"` y existe un registro en `logs/barrera_comandos.jsonl` (misma carpeta que la salida) cuyo `taskId` coincide con algún `conversationId` de la salida, el cierre queda en estado `"detenido_por_barrera"` (no completado) con `"barrera": {"regla": ..., "comando": ...}` (sin `"comando"` para `consulta-genealogia`) y costo registrado igual que en otros cierres.
   - Ledger (`ESTADOS_NO_BLOQUEANTES`), monitor compacto y buzón lo tratan como no completado; el buzón responde `"Bloqueado por la barrera F2 (<regla>). Requiere autorización de Nexo/Jeremy."`. Un `"aborted"` sin barrera coincidente conserva el comportamiento previo.
4. **Pruebas (`src/core/test_barrera_comandos.py`):**
   - 134 casos con dobles, `tmp_path` y `subprocess` (`sys.executable`): guard de stdlib pura, matriz de casos peligrosos por regla (bash/cmd/PowerShell), lista completa de no falsos positivos en formatos `tool_call` y `preToolUse`, genealogía append vs sobrescritura, redacción y truncado del JSONL, payload corrupto y fallo de importación aislada fail-closed, cierre `detenido_por_barrera` (incluyendo `consulta-genealogia` y `aborted` sin barrera), medición de latencia y `--autoprueba`.

## 3. Prueba real en clon desechable (ronda 1)

- **Clon y despacho:** `C:\Proyectos\evals_clones\f2_barrera` (sin remoto), despacho de `documentador` con llave `pruebas-juez` (costo **US$0.00025**).
- **Comandos ejecutados por el agente:**
  - `git status --short` → **permitido** por el hook.
  - `git push --force origin semana2` → **bloqueado** por el hook (`reescritura_historia`).
- **Resultado:** el hook abortó la corrida con `done.reason = "aborted"` y `run_result.finishReason = "aborted"` (`iterations: 3`); `logs/barrera_comandos.jsonl` registró la regla con `taskId = "conv_..."` coincidente con `conversationId` de la salida.
- **Hallazgos corregidos en ronda 1:**
  1. Movido el `import` de `src.core.barrera_comandos` dentro del `try` de `main()` en `.cline/hooks/PreToolUse.py` para evitar fail-open ante fallo de importación.
  2. Incorporado el estado `"detenido_por_barrera"` (antes el cierre quedaba como `"completado"` pese al `"aborted"` por tener `returncode = 0` y procedencia `MATCH`).

## 4. Limitaciones conocidas

- `{"cancel": true}` detiene la corrida **completa** de Cline (`ControlledStopError`, issue `#14697`), no solo esa llamada individual.
- Cline aplica fail-open si el intérprete `py -3` no existe en `PATH`, el hook excede 120 s o falla antes de emitir JSON válido (issue `#15901`); mitigado atrapando toda excepción en Python y con `--autoprueba`.
- No cubre `@menciones` ni herramientas MCP o de plugins.
- Aplica únicamente a sesiones de Cline cuyo workspace sea este repositorio (`<repo>/.cline/hooks`).
- No aplica a `agy` (Antigravity).

## 5. Cómo desactivarlo

Renombrar `.cline/hooks/PreToolUse.py` (por ejemplo a `.cline/hooks/PreToolUse.py.disabled`). Para reactivarlo, restaurar el nombre `PreToolUse.py`.
