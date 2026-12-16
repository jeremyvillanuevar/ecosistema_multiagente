---
tipo: bitacora
estado: vigente
fecha: 2026-12-16
tema: Encargo 36p (S2.34) — F1, aviso MISMATCH por Telegram
resumen: Aviso fail-soft a Telegram ante procedencia_rechazada (sin secretos ni genealogia), corte en via sincrona y monitor compacto, aislamiento de logs en pytest y evidencia de pruebas.
---

# Encargo 36p — S2.34: F1, aviso a Jeremy cuando un despacho termina en MISMATCH de modelo

Fecha: 16-dic-2026 (Lima). Rama `semana2`. Autor: `programador` (respaldo agy).
Directorio de trabajo: `C:\Proyectos\Ecosistema_Multiagente`.

## 1. Diagnóstico verificado

1. **Corte actual ante MISMATCH:** `src/core/cierre.py` ya marcaba `procedencia_rechazada`, `verificado=false`, anotaba en el ledger sin bloquear idempotencia y devolvía `RC_PROCEDENCIA_RECHAZADA` (5) en `delegacion.py` (`--monitor` y CLI) y `sesion_raiz.py`, cerrando también en error desde `buzon_ordenes.py`.
2. **Brechas encontradas en el circuito:**
   - El aviso era solo local (`src/core/ledger.py::registrar_alerta_procedencia` escribía `logs/alertas_despachos.jsonl` sin enviar a Telegram).
   - `src/core/monitor.py::monitorizar_compacto` seguía copiando `_respuesta_final(ruta_salida)` al campo `respuesta` incluso en `procedencia_rechazada`, lo que podía entregar el texto del hijo al orquestador o al buzón.
   - `src/core/runner.py` en la vía síncrona (`detach=False`) no evaluaba la procedencia de `out_path`, anotando `completado` en el ledger y devolviendo `rc=0` con `stdout` intacto ante un `MISMATCH`.
   - `src/core/runner.py::_despachar_en_segundo_plano` entregaba `stdout` del archivo aunque el cierre fuera `procedencia_rechazada`.
3. **Evidencia sobre bloqueos de `consulta-genealogia`:**
   - En `logs/model_provenance.jsonl` hay **1120** `MATCH` (`deepseek/deepseek-v4.1-flash` → `deepseek/deepseek-v4.1-flash`, `origen='forzado'`), **1** `UNKNOWN` (`origen='agent_event'`) y **0 `MISMATCH` reales**.
   - Las entradas `Bloqueo de modelo (fail-closed): ... consulta-genealogia ... real='google/gemini-3.5-flash-lite'` y `Procedencia rechazada para 'consulta-genealogia': MISMATCH real='anthropic/claude-haiku-5.5'` en `logs/ecosistema.log` (incluidas las del 15-dic 23:49 y 16-dic 01:16 / 01:34–01:35) provenían de pruebas unitarias (`src/core/test_gate_modelos.py` y `src/core/test_delegacion.py`) que escribían al log real mediante `logging_config.get_logger`.

## 2. Qué se construyó

1. **Aviso Telegram fail-soft (`src/core/cierre.py`, `src/core/ledger.py`):**
   - `notificar_procedencia_rechazada` y `formatear_aviso_procedencia` envían un aviso corto por `buzon_telegram.enviar` (que delega en `src.systems.radar.notificador_telegram.enviar_mensaje_telegram`) cuando el cierre marca `procedencia_rechazada` (`MISMATCH` o `ROL_DESCONOCIDO`).
   - Contenido del aviso: rol, veredicto, modelo declarado, modelo real (y provider), costo si se conoce, clave corta (12 chars) y hora Lima. Nunca incluye la tarea ni la respuesta del hijo (ni datos genealógicos ni secretos).
   - Fail-soft: ante falta de configuración, `False` o excepción, registra `logger.warning` sin tumbar el cierre y anota `aviso_telegram: enviado | fallido | desactivado` en `alertas_despachos.jsonl` y en el cierre.
   - Idempotente: el cierre existente (`deleg_<tag>.cierre.json`) no reenvía.
   - Interruptor `ECOSISTEMA_AVISO_MISMATCH` (`0`/`false`/`no`/`off` desactiva) y parámetro inyectable `enviar_fn`.
2. **Endurecimiento de todas las vías (`monitor.py`, `runner.py`, `buzon_ordenes.py`, `delegacion.py`, `sesion_raiz.py`):**
   - `monitorizar_compacto` omite `respuesta` cuando `estado == "procedencia_rechazada"`.
   - `runner._despachar_en_segundo_plano` vacía `stdout`, fija `completado=False` y `estado="procedencia_rechazada"`; la vía síncrona (`detach=False`) ahora escribe `meta.json` temporal y ejecuta `cerrar_despacho` antes de borrar `tmp`, devolviendo `RC_PROCEDENCIA_RECHAZADA` (5) en CLI.
   - `buzon_ordenes` refuerza `_esperar_orden`, `_procesar_orden` y `_respuesta_fallo` (`RESPUESTA_PROCEDENCIA_RECHAZADA`) para nunca entregar texto del hijo en `procedencia_rechazada`.
3. **Aislamiento de logs y Telegram en `pytest` (`src/core/logging_config.py`, `conftest.py`):**
   - `logging_config` soporta `ECOSISTEMA_LOG_FILE` / `ECOSISTEMA_LOG_DIR` (`ruta_log()`).
   - `conftest.py` redirige los logs de sesión a un temporal (`_TMP_LOGS`) y fuerza `ECOSISTEMA_AVISO_MISMATCH="0"` y `ECOSISTEMA_BUZON_SIN_DOTENV="1"` por defecto.
4. **Pruebas y docs:** nuevas pruebas en `src/core/test_cierre_aviso.py` y `src/core/test_logging.py` con dobles y `tmp_path`.
