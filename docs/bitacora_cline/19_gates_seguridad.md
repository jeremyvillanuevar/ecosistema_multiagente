---
tipo: bitacora
estado: historico
fecha: 2026-12-14
tema: Encargo 19 (S2.15): compuertas de seguridad
resumen: audit_secrets con exit real, CI en semana2, allowlist en clientes y --force en despachos.
---

# Bitácora — Encargo 19 (S2.15): compuertas de seguridad (Bloque A de la auditoría del 14-dic)

- **Fecha:** 14-dic-2026
- **Rama:** `semana2`
- **Modo:** **camino directo** (autorizado por Jeremy en el encargo): agente hoja con el bucle completo
  de `.cline/rules/flujo_autonomo.md`, **incluido el push** con `scripts\push_semana2.ps1`.
- **HEAD de partida:** `ad3eeb2` (18_S2.14)
- **Tarea:** `19_S2.15_gates_seguridad.md` (fuera del repo).

## Tarea

Cerrar los puntos **A1–A4** del Bloque A de `docs/auditorias/2026-12-14_auditoria_integral.md`:

1. **A2 (H-2):** `audit_secrets` con código de salida real (1 si hay hallazgos, 0 si está limpio).
2. **A2 (H-2):** `run_security_audit` del analista trata el código ≠ 0 como fallo duro (excepción).
3. **A1 (H-1):** CI dispara también en `semana2` y corre los gates `candado_ssot --check` y
   `gen_registro_roles --check`; `push_semana2.ps1` corre pytest y ruff antes de subir.
4. **A3 (H-4):** allowlist de modelos aplicada **dentro** de `cliente_openrouter.chat` y
   `ejecutor_bionic.crear_cliente`.
5. **A4 (H-17):** `--force` para saltar la idempotencia de despachos.
6. Commit del informe de auditoría tal cual, bitácora e índice.

## Archivos tocados (los de la lista del encargo)

| Archivo | Qué cambió |
|---|---|
| `docs/auditorias/2026-12-14_auditoria_integral.md` | **nuevo, sin editar**: se commitea tal cual (informe de la auditoría) |
| `src/systems/radar/audit_secrets.py` | `import sys` y `sys.exit(1 if audit() else 0)` en `__main__`; se conserva `POSIBLE SECRETO ENCONTRADO: <ruta>:<línea>` y nunca se imprime el valor |
| `src/systems/radar/test_audit_secrets.py` | **nuevo**: `buscar_secretos`/`audit()` con patrón falso en `tmp_path`, proceso con exit 1 y sin el valor, carpeta limpia con exit 0 |
| `src/systems/radar/etapa2_analista_openrouter.py` | `run_security_audit`: con código ≠ 0 registra el detalle (solo archivo:línea) y lanza `RuntimeError`; ya no dice «finalizada correctamente» en ese caso |
| `src/systems/radar/test_etapa2_analista.py` | +3 pruebas (código 1 lanza y no registra éxito; código 0 registra éxito; `process_radar` con auditoría fallida no llama al modelo) y el modelo del entorno de una prueba existente pasa a uno permitido (`deepseek/deepseek-v4.1-flash`) |
| `src/systems/radar/cliente_openrouter.py` | `chat` resuelve `modelo or modelo_analista()` y llama `exigir_modelo_permitido(...)` **antes** de `requests.post` |
| `src/core/guardrails_llm.py` | función pública `exigir_modelo_permitido(model) -> None`; `RouterLLM.call` la usa (mismo mensaje y mismo orden, antes de la red) |
| `src/core/config_guardrails_llm.json` | `"gemma-4-e2b": "bionic"` (default local del backend bionic del ejecutor) |
| `src/core/ejecutor_bionic.py` | `crear_cliente` valida el modelo que va a devolver (`EJECUTOR_MODEL` en deepseek, `BIONIC_MODEL` en bionic) con `exigir_modelo_permitido` antes de construir el cliente |
| `src/core/test_ejecutor_bionic.py` | +2 pruebas (`EJECUTOR_MODEL=modelo/arbitrario` y `BIONIC_MODEL=modelo/arbitrario` lanzan `ValueError`); los defaults siguen pasando |
| `src/core/test_guardrails_ecosistema.py` | +4 pruebas: auditoría estática de los dos clientes y `chat` con modelo fuera de la allowlist (por argumento y por `OPENROUTER_ANALYST_MODEL`, sin red), más el preset que sí llega a `requests.post` |
| `src/core/delegacion.py` | `forzar: bool = False` en `lanzar_agente_rol` (con `forzar=True` no se consulta `despacho_reciente`), flag CLI `--force` y paso `forzar=args.force` |
| `src/core/test_delegacion.py` | +3 pruebas: con `forzar=True` se despacha aunque el ledger marque reciente (y `despacho_reciente` no se llama); sin `forzar` se omite; el parser acepta `--force` |
| `.github/workflows/ci.yml` | `on.push.branches: [ main, semana2 ]` (PR sigue en `main`) + pasos `candado_ssot --check` y `gen_registro_roles --check` tras pytest |
| `tests/test_ci_config.py` | +2 pruebas: ramas de push (`main` y `semana2`, contemplando que PyYAML lee `on` como `True`) y presencia de los pasos ruff/pytest/gates del SSOT |
| `scripts/push_semana2.ps1` | tras la auditoría de secretos y antes del árbol limpio: `pytest -q` y `ruff check .` con el intérprete del venv (aborta sin push si fallan); ayuda y mensaje final actualizados |
| `tests/test_push_semana2.py` | +2 pruebas de texto: contiene pytest y ruff, y el orden auditoría → pytest → ruff → `git status` → push |
| `docs/bitacora_cline/INDICE.md` | línea de la bitácora 19 |
| `docs/bitacora_cline/19_gates_seguridad.md` | esta bitácora (nueva) |

No se tocaron `config_roles_modelos.json`, `ssot_gobernanza.json`, `test_candado_ssot.py`, `event_bus.py`,
`init_db.py`, `config_modelos.json`, `auditoria.py`, `.env`, `providers.json`, `shared/db/`,
`src/systems/radar/reportes/`, los `radar_*` sin rastrear, los Bloques B–E ni las bitácoras 09–18.

## Causa raíz (auditoría del 14-dic, HEAD `ad3eeb2`)

- **H-2 / A2:** `audit_secrets.py` terminaba **siempre** con código 0 (el `__main__` solo llamaba
  `audit()`, sin `sys.exit`). `push_semana2.ps1` se salvaba por su `-match 'POSIBLE SECRETO'`, pero
  `etapa2_analista_openrouter.run_security_audit` decidía **por el código de salida**: nunca detectaba
  nada y además registraba «Auditoría de seguridad finalizada correctamente».
- **H-1 / A1:** `.github/workflows/ci.yml` solo disparaba en `main`; el trabajo real vive en `semana2`.
  `push_semana2.ps1` no corría pytest ni ruff: el último gate antes de publicar era la memoria del agente.
- **H-4 / A3:** la allowlist (`config_guardrails_llm.json` → `MODELOS_PERMITIDOS`) solo se aplicaba en
  `RouterLLM.call`. `cliente_openrouter.chat` aceptaba cualquier modelo (incluido `OPENROUTER_ANALYST_MODEL`
  arbitrario) y `ejecutor_bionic.crear_cliente` aceptaba `EJECUTOR_MODEL` libre (SDK `openai`).
- **H-17 / A4:** `delegacion.py` omitía un despacho idéntico dentro de 300 s (`despacho_reciente`, exit 3)
  sin forma de forzarlo.

## Pruebas

| Momento | Comando | Resultado |
|---|---|---|
| Línea base (HEAD `ad3eeb2`) | `& .venv\Scripts\python.exe -m pytest -q` | **340 passed**, 17 warnings (28,26 s) |
| Línea base | `& .venv\Scripts\python.exe -m ruff check .` | `All checks passed!` |
| Después | `& .venv\Scripts\python.exe -m pytest -q` | **359 passed**, 17 warnings (20,22 s) |
| Después | `& .venv\Scripts\python.exe -m ruff check .` | `All checks passed!` |

**Rondas de corrección: 1 de 2.** La primera pasada de ruff marcó 3 avisos en mis propias pruebas
(`SIM117` en `test_etapa2_analista.py`, `RUF100` por un `noqa` innecesario y `I001` de orden de imports):
se corrigieron sin tocar aserciones. Ninguna prueba falló por el código de producción.

Nota de entorno: la suite completa supera el límite de 30 s de la herramienta de shell, así que se lanzó en
segundo plano (`Start-Process ... -RedirectStandardOutput`) y se leyó el archivo de salida. No es un cuelgue.

## Revisión con agy

**revisión agy: omitida por indicación del encargo (cuota).** El encargo 19 ordena expresamente no ejecutar
`agy` ni `scripts\revisar_con_agy.ps1`. No se falsifica ninguna revisión.

| Hallazgo | Gravedad agy | Veredicto | Motivo | Acción |
|---|---|---|---|---|
| — | — | — | Sin revisión de agy (omitida por indicación del encargo) | — |

## Decisiones

- **Excepción en `run_security_audit` en vez de retorno booleano.** `process_radar` ya la llama antes de
  procesar; lanzar `RuntimeError` garantiza que **no se haga ninguna llamada a OpenRouter** si la auditoría
  falla. El mensaje es «Auditoría de secretos falló (código N): no se procesa el radar» y el detalle
  registrado solo trae archivo:línea (la auditoría nunca imprime el valor).
- **`gemma-4-e2b` agregado a la allowlist.** Es el modelo por defecto del backend bionic local del ejecutor
  (sin costo) y no figuraba en `config_guardrails_llm.json`. Se añadió como `"gemma-4-e2b": "bionic"` y la
  prueba de paridad existente (todo modelo de rol debe estar en la allowlist) sigue pasando: no se tocó el
  SSOT ni sus pruebas, y **no hizo falta** dejar el backend bionic sin validar.
- **`--force` salta solo la idempotencia.** Con `forzar=True` no se consulta `despacho_reciente`; el
  cortacircuito de profundidad, el registro en el ledger tras éxito y la procedencia quedan idénticos. El
  código de salida 3 del caso normal no cambia. El flag se pasa también por el camino `--detach` (que
  consulta la misma idempotencia en `lanzar_agente_rol`).
- **Allowlist dentro de los clientes, fail-closed y antes de la red.** `exigir_modelo_permitido` es la única
  fuente del mensaje `Modelo no permitido: {model}`; `RouterLLM.call`, `cliente_openrouter.chat` y
  `ejecutor_bionic.crear_cliente` la usan. En el ejecutor la validación ocurre antes de construir el cliente
  `OpenAI`; en deepseek se conserva primero el chequeo de `DEEPSEEK_API_KEY` (mensaje y prueba existentes).
- **Prueba existente ajustada, no debilitada.** `test_variable_de_entorno_sobrescribe_el_modelo` usaba
  `@preset/otro` (fuera de la allowlist); ahora usa `deepseek/deepseek-v4.1-flash`, que también difiere del
  default, así que sigue probando que la variable de entorno sobrescribe el modelo de la config.
- **`push_semana2.ps1`: pytest y ruff después de los secretos y antes del árbol limpio**, con el intérprete
  del venv (`$py`). Si cualquiera falla, `Fallar` aborta con código 1 y **sin push**. Se mantienen el código
  de la auditoría, el `-match 'POSIBLE SECRETO'` y `-SoloVerificar` (que ahora también corre pytest y ruff).
  Se evitó en textos y comentarios cualquier cadena prohibida por `tests/test_push_semana2.py`.

## Chequeos de aceptación

- `& .venv\Scripts\python.exe -m src.systems.radar.audit_secrets` → rc 0, sin `POSIBLE SECRETO`.
- `& .venv\Scripts\python.exe -m src.core.candado_ssot --check` → `ok: true` (rc 0; no se selló nada).
- `& .venv\Scripts\python.exe -m src.core.gen_registro_roles --check` → `REGISTRO_ROLES.md OK` (rc 0).
- Un modelo fuera de la allowlist es rechazado por las tres vías: guardrail (`RouterLLM.call`),
  `cliente_openrouter.chat` (por argumento y por `OPENROUTER_ANALYST_MODEL`) y `ejecutor_bionic.crear_cliente`
  (deepseek y bionic), todo con `ValueError` y sin llamar a la red.
- `config_roles_modelos.json` y `ssot_gobernanza.json` sin cambios.
- Ninguna prueba usa red; no se corrió el radar real ni un push de prueba.

## Dependencias nuevas

Ninguna. No se tocó `requirements*.txt`.

## Costo estimado

Corrida acotada (16 archivos de código/pruebas + 3 documentos, una sola ronda de corrección de lint).
Por debajo del tope de US$ 0.10 de este encargo.

## Pendientes para Jeremy / Nexo

- **CI nuevo sin probar en GitHub desde aquí.** El workflow corre al subir a `semana2`; si algo falla allí
  (p. ej. el paso del sello), se verá en la pestaña Actions y habrá que ajustarlo en otro encargo.
- **H-9 (`log_execution` registra `args`/`kwargs`), Bloques B–E y el resto del informe** quedan fuera de
  esta tarea, tal como indica el encargo.
- **Merge `semana2` → `main`:** es de Jeremy; ninguna corrida automática lo hace.


