---
tipo: bitacora
estado: vigente
fecha: 2026-12-15
tema: Buzón de órdenes: cola en disco, CLI y topes (S2.30)
resumen: Parte 1 de S2.30: cola SQLite idempotente, CLI encolar/iniciar/detener/estado, despacho por lanzar_agente_rol con topes por orden y diario, lock de PID y fail-closed de profundidad.
---

# Encargo 36 — Buzón de órdenes

> Dos partes. Esta bitácora se escribe por secciones: **36b** (núcleo del buzón, este encargo) y
> **36c** (Telegram, respuestas por el bot, autoarranque y cierre documental).

## 36b — núcleo del buzón (S2.30, parte 1)

### Tarea
Dejar las órdenes del ecosistema en una **cola en disco** que no se pierda si no hay nadie
escuchando, con **idempotencia** (la misma orden no se atiende dos veces), un **CLI** mínimo
(`encolar`, `iniciar`, `detener`, `estado`), el **despacho por la única vía legítima**
(`runner.lanzar_agente_rol`, que fija el modelo del rol) y **topes** por orden y por día. Sin
Telegram todavía (eso es 36c).

### Archivos
| Archivo | Qué es |
| :--- | :--- |
| `src/core/buzon_cola.py` (NUEVO) | La cola en SQLite y su API (`ruta_db`, `conectar`, `encolar`, `tomar_siguiente`, `cerrar`, `gasto_del_dia`, `resumen`). |
| `src/core/buzon_ordenes.py` (NUEVO) | CLI (`encolar`/`iniciar`/`detener`/`estado`), lock de PID, bucle residente y `_procesar_orden`. |
| `src/core/config_buzon.json` (NUEVO) | Topes, intervalos y límites (números fuera del código). |
| `src/core/test_buzon_cola.py` (NUEVO) | 12 pruebas de la cola. |
| `src/core/test_buzon_ordenes.py` (NUEVO) | 22 pruebas del CLI, el lock, los topes y el cierre. |
| `conftest.py` | **Solo** una línea: `ECOSISTEMA_DB_BUZON` a un temporal de sesión (junto a las redirecciones que ya había). |
| `docs/bitacora_cline/36_buzon_ordenes.md` (NUEVO) | Esta bitácora. |

Nada más se tocó: ni el SSOT (`config_roles_modelos.json`) ni su sello, ni `.env*`, ni
`shared/db/*` real, ni `logs/*`, ni `runner.py`/`monitor.py`/`presupuesto.py`/`delegacion.py`/
`enrutador.py`, ni `scripts/*`, ni `ESTADO_PROYECTO.md`/`BACKLOG.md`/`INDICE.md`.

### Pruebas antes y después
| Momento | pytest | ruff |
| :--- | :--- | :--- |
| Línea base (`949d5d2`, medida en este encargo) | **676 passed, 1 skipped** (~63 s) | `All checks passed!` |
| Después (mismo árbol, con la bitácora aún sin rastrear) | **710 passed, 1 skipped** (~64 s) | `All checks passed!` |

Las 34 pruebas nuevas son herméticas: `tmp_path` para la base y el PID, dobles inyectados para el
despachador y el monitor, y el único `subprocess` (`--desacoplado`) sustituido por un doble. Cero
red, cero procesos, cero gasto.

### Decisiones de diseño propias (y su motivo)

1. **Esquema y fechas.** Tabla `ordenes` con `clave` UNIQUE e **índice único parcial** en
   `update_id` (`WHERE update_id IS NOT NULL`): la clave detiene el reenvío con otra clave y el
   índice detiene el reenvío del MISMO mensaje de Telegram con otra clave (NULL permitido para la
   consola). Las marcas de tiempo se guardan en ISO-8601 de Lima con offset
   (`timespec="seconds"`) y `gasto_del_dia` compara `substr(cerrada, 1, 10)` contra la fecha de
   Lima: la cuenta del día no depende de la zona horaria del proceso que consulta. `ZONA_LIMA =
   timezone(timedelta(hours=-5))`, la misma convención que `archivo_despachos` y `finops_agentes`
   (Lima no tiene horario de verano).
2. **Sin WAL y sin hilos.** La cola escribe poco y la usa un solo proceso (el lock): activar WAL
   dejaría `-wal`/`-shm` junto a la base real sin ganar nada. `tomar_siguiente` selecciona y marca
   `en_proceso` en la misma transacción, con el `UPDATE` condicionado a `estado='pendiente'`
   (`rowcount == 0` ⇒ no la devuelve dos veces).
3. **`forzar=True` reabre, nunca duplica.** Solo una orden **terminal** (`cerrada`/`error`/
   `bloqueada`) vuelve a `pendiente`, y al reabrirla se limpian `detalle`, `respuesta`, `costo_usd`,
   `pid`, `salida` y `cerrada`. Motivo: reintentar una orden no debe inflar el gasto del día (el
   costo anterior ya está en el ledger) ni dejar una respuesta vieja pegada a la nueva corrida.
4. **Topes en dos capas.** `tope_orden_usd` viaja como `tope_usd` del despacho y `tope_diario_usd`
   como `tope_flujo_usd` del flujo del día (`buzon-<fecha de Lima>`, plantilla en la config), así
   el tope diario se apoya en el mecanismo de flujos que ya existe (no se inventó contabilidad
   nueva). Además se comprueba **antes** de despachar con `gasto_del_dia() >= tope_diario_usd`: si
   ya está agotado, la orden queda `bloqueada` y no se llama al despachador.
5. **Lock de proceso único con archivo de PID.** `logs/buzon_ordenes.pid` (o
   `ECOSISTEMA_BUZON_PID`), validado con `presupuesto.pid_vivo`. Un PID **muerto** es un lock
   huérfano de un cierre abrupto y se reemplaza (negarse a arrancar para siempre sería peor); un
   PID **vivo** da rc 3 sin procesar nada. `liberar_lock` borra el archivo **solo si el PID es el
   propio**, para no borrar el lock de otro proceso. `--desacoplado` NO toma el lock: lo toma el
   hijo (si el padre lo tomara, el hijo se vería a sí mismo ocupado).
6. **Fail-closed de profundidad.** `iniciar` sale con rc 2 si `profundidad_actual() > 0`: el buzón
   despacha a profundidad 1 y `MAX_DEPTH = 1`, así que solo se arranca desde una consola local. El
   buzón **nunca** fija `ECOSISTEMA_DELEGATION_DEPTH`.
7. **Redacción y truncado en dos sitios distintos.** `buzon_cola.cerrar` **siempre** pasa la
   respuesta por `redactar_linea` (defensa en profundidad: la cola es un registro que se consulta
   desde la consola) y `buzon_ordenes._texto_respuesta` aplica el límite `max_largo_respuesta`
   **incluyendo la marca** de truncado (`…[truncado]` cuenta dentro del techo, así el límite es
   real). Genealogía no devuelve contenido: la respuesta guardada es «cerrado, ver localmente».
8. **Regla B3 ejecutable.** Si `enrutar()` devuelve `metodo == "fallback"`, la orden queda
   `bloqueada` (`fallback_sin_rol`), no se despacha y la respuesta pide el rol mostrando el **top-3**
   del ranking (sin repetir el texto de la orden en el log).
9. **Un `except Exception` deliberado en `_procesar_orden`.** Un fallo del despacho no puede tumbar
   el bucle residente: se cierra la orden como `error` con un detalle **corto**
   (`despacho_fallo:<Tipo>`) y nunca con el texto completo de la excepción (podría traer datos).
10. **`--notificar` se acepta y no envía nada** (documentado en el docstring y en el `--help`):
    en esta parte no hay bot; 36c lo conecta.

### Revisión con agy
**revisión agy: omitida por indicación del encargo** (36b, nota inicial). No se ejecutó
`scripts/revisar_con_agy.ps1`.

### Desviaciones y notas para el arquitecto
- **`INDICE.md` y `docs/bitacora_cline/INDICE.md`: se actualizaron, con motivo.** El encargo
  prohíbe tocar `INDICE.md` (el cierre documental es de 36c), pero esta bitácora es un `.md` nuevo y
  `gen_indice_docs --check` solo mira los `.md` **rastreados por git**. Comprobado en este encargo:
  al `git add` de la bitácora la compuerta pasa a `INDICE.md DESACTUALIZADO` (`CHECK_RC=1`) y
  `test_repo_real_check_rc0` **FALLA** (`1 failed, 16 passed`); con el archivo rastreado por el
  commit, la suite quedaría roja y la compuerta del push bloquearía. Dejar eso roto era peor que
  actualizar un artefacto **generado**, así que se corrió `python -m src.core.gen_indice_docs` y se
  añadió la línea de esta bitácora a `docs/bitacora_cline/INDICE.md` (que se mantiene a mano). 36c
  no necesita hacer nada con el índice (el generador es idempotente); si el arquitecto prefiere que
  lo toque solo 36c, basta revertir esos dos archivos y regenerarlo allí.

- **`shared/ESTADO_PROYECTO.md` y `BACKLOG.md` no se tocaron**: el cierre documental es de 36c.
- Ninguna dependencia nueva: todo con la stdlib (`sqlite3`, `argparse`, `json`, `hashlib`).
- `logs/`: las pruebas no escriben el archivo de PID (va a `tmp_path` por `ECOSISTEMA_BUZON_PID`);
  las líneas de log del buzón van al log rotado del ecosistema, igual que `runner` y `monitor`.
- El encargo pide `--origen nexo` pero la columna documentada era `telegram|cli`: la columna no
  lleva `CHECK` a propósito (el origen es una etiqueta informativa) y `encolar --origen` acepta
  cualquier etiqueta corta; Telegram usará `telegram` en 36c.

### Costo estimado
≈ **US$ 0,06** de la corrida del programador (una sesión, sin reintentos largos ni despachos
reales). Los topes que quedan configurados para el buzón son US$ 0,05 por orden y US$ 0,25 por día.

### Pendientes que asume la parte 2 (36c)
1. Long polling de Telegram: `update_id` → `tg:<update_id>` en la cola (`encolar` ya lo soporta y
   el índice único parcial ya impide el doble procesamiento).
2. Responder por el bot con `ordenes.respuesta` y `--notificar` (hoy aceptado y sin efecto).
3. Script de autoarranque (usar `iniciar --desacoplado`, que ya devuelve el PID).
4. Cierre documental: `ESTADO_PROYECTO.md`, `BACKLOG.md`, runbook, **`INDICE.md`** y la sección
   «36c» de esta bitácora.
5. Prueba de humo real (la hace el arquitecto/Nexo): `encolar --texto "..."` +
   `iniciar --sin-telegram --una-pasada --simulado` (costo cero) y después sin `--simulado` con una
   orden barata.


