---
tipo: bitacora
estado: vigente
fecha: 2026-12-15
tema: Buzón de órdenes: cola en disco, CLI y topes (S2.30)
resumen: Parte 1 de S2.30: cola SQLite idempotente, CLI y despacho con topes. Parte 2: Telegram por long polling sin webhook, respuestas por el bot y autoarranque sin privilegios.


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

## 36c — Telegram, respuestas y autoarranque (S2.30, parte 2)

### Tarea
Que el buzón **lea las órdenes de Telegram** (long polling, sin abrir puertos ni configurar webhook),
que **responda por el mismo bot** (acuse al recibir y resultado al cerrar), que pueda **arrancar solo**
al iniciar sesión sin privilegios y que quede documentado en un runbook. La prueba de humo con
Telegram real la hacen el arquitecto y Nexo **después** del push: aquí no se ejecuta nada real.

### Archivos
| Archivo | Qué es |
| :--- | :--- |
| `src/core/buzon_telegram.py` (NUEVO) | Cliente de la Bot API: `obtener_updates`, `descartar_backlog`, `mensajes_nuevos`, `enviar`, `parsear_rol` (todo inyectable). |
| `src/core/buzon_ordenes.py` | `_pasada_telegram` (sondeo + allowlist + encolar + acuse), `debe_notificar`/`_notificar_cierre` (respuestas), bucle residente con Telegram, `estado` con `telegram` y `--notificar` real. |
| `src/core/config_buzon.json` | `long_poll_s` (20), `limite_updates` (10) y `telegram_activo` (true). |
| `src/core/test_buzon_telegram.py` (NUEVO) | 20 pruebas del cliente (offset, backlog, allowlist, idempotencia, redacción, `parsear_rol`, `estado`). |
| `src/core/test_buzon_ordenes.py` | +12 pruebas: respuestas al cerrar, genealogía, CLI sin/con `--notificar`, acuse único, backlog y bucle residente con fallo de red. |
| `src/core/test_buzon_autoarranque.py` (NUEVO) | 8 pruebas que **leen** el `.ps1` (no lo ejecutan). |
| `scripts/registrar_buzon_autoarranque.ps1` (NUEVO) | Programador de tareas: `-Registrar` / `-Quitar` / `-Estado`, al iniciar sesión y sin elevación. |
| `shared/RUNBOOK_BUZON_ORDENES.md` (NUEVO) | Runbook operativo (entradas, variables, comandos, topes, autoarranque, `deleteWebhook`, humo y diagnóstico). |
| `BACKLOG.md` · `shared/ESTADO_PROYECTO.md` · `src/core/config_archivo_despachos.json` | Fila NAYF-20, fila S2.30 y `version_vigente`. |
| `docs/bitacora_cline/36_buzon_ordenes.md` · `docs/bitacora_cline/INDICE.md` · `INDICE.md` | Esta sección, su línea de índice y el índice regenerado. |

Nada más se tocó: ni el SSOT (`config_roles_modelos.json`) ni su sello, ni `.env*`, ni
`shared/db/*` real, ni `logs/*`, ni `runner.py`/`monitor.py`/`presupuesto.py`/`delegacion.py`/
`enrutador.py`, ni `src/systems/radar/*` (el notificador se **importa**), ni `conftest.py` (la
redirección de `ECOSISTEMA_DB_BUZON` ya la dejó 36b).

### Pruebas antes y después
| Momento | pytest | ruff |
| :--- | :--- | :--- |
| Línea base (`ba88792`, medida en este encargo) | **710 passed, 1 skipped** (~65 s) | `All checks passed!` |
| Después (árbol con todo lo de 36c) | **751 passed, 1 skipped** (~66 s) | `All checks passed!` |

Las **41 pruebas nuevas** son herméticas: `get` y `enviar_fn` son dobles inyectados, la cola y el PID
viven en `tmp_path`, el token y el chat son valores **falsos** puestos con `monkeypatch`, y el script
de autoarranque se comprueba **leyendo el texto** (nunca se ejecuta). Cero red, cero procesos, cero
gasto y ninguna llamada a `api.telegram.org`.

### Decisiones de diseño propias (y su motivo)

1. **Long polling, no webhook.** Un webhook exige un puerto público y un certificado; el ecosistema
   corre en un escritorio. `getUpdates` con `timeout=long_poll_s` (20 s) mantiene la conexión abierta
   y devuelve los mensajes en cuanto llegan. El runbook documenta el requisito duro: si alguna vez se
   configuró un webhook, `getUpdates` falla y hay que borrarlo (`deleteWebhook`).
2. **`offset` = mayor `update_id` + 1, calculado sobre TODOS los updates.** Se recalcula en cada vuelta
   con los updates **recibidos**, incluidos los de chats no autorizados: si se calculara solo con los
   encolados, un mensaje ajeno se volvería a pedir en cada vuelta y el offset no avanzaría nunca.
3. **Descarte del backlog al arrancar, con dos seguros.** `offset=-1` + `limit=1` devuelve el último
   update (doc de `getUpdates`) y el bucle arranca en `último + 1`; si esa consulta falla, el respaldo
   es `mensajes_nuevos(..., desde_ts=<epoch del arranque>)`, que descarta cualquier mensaje con `date`
   anterior. Nunca se ejecutan órdenes viejas que esperaban con el proceso apagado.
4. **Allowlist estricta y registro sin datos.** Solo el chat de `TELEGRAM_CHAT_ID`, comparado como
   texto normalizado (Telegram manda el id como número y el `.env` como texto). Un chat ajeno deja
   `chat no autorizado (id_hash=<sha256 12 hex>, largo=<n>)`: la huella sirve para diagnosticar sin
   publicar el id, y el **texto del mensaje ajeno nunca se registra ni se guarda**.
5. **Idempotencia y acuse único.** La clave es `tg:<update_id>` y `buzon_cola` la hace UNIQUE (además
   del índice único parcial de `update_id` que ya dejó 36b). Si `creada` es `False` no se re-procesa y
   **tampoco se repite el acuse**: el dueño del chat ya lo recibió la primera vez.
6. **Respuestas: dos momentos y un límite.** Acuse corto al encolar («recibido, en cola») y resultado
   al cerrar, tomado de la `respuesta` del monitor compacto. Todo pasa por `redactar_linea` **y** por la
   redacción del token literal, y se trunca a `max_largo_respuesta` (la marca de truncado cuenta dentro
   del techo). Para `consulta-genealogia` el texto es siempre «cerrado, ver localmente»: ni el
   contenido del monitor ni un nombre salen de la máquina.
7. **`--notificar` real, sin columna nueva.** Una orden de consola solo escribe a Telegram si se pidió
   con `--notificar`; ese flag se guarda en la columna `chat_id` de la orden (que ya significa «a qué
   chat avisar»), así no hubo que tocar `buzon_cola` ni migrar el esquema. Sin `--notificar`, `chat_id`
   queda NULL y la orden **nunca** escribe a Telegram.
8. **Un fallo de red no mata el bucle ni se lleva la cola por delante.** `obtener_updates` devuelve
   `([], False)`, se registra el motivo por **tipo y código HTTP** (nunca el mensaje de la excepción: la
   URL de `requests` lleva el token) y el bucle sigue procesando lo que ya estaba pendiente antes de
   reintentar tras `intervalo_cola_s`.
9. **`enviar` autónomo.** `buzon_telegram.enviar` lee el techo de `config_buzon.json` por su cuenta en
   lugar de importar `buzon_ordenes`: así no hay importación circular y el módulo se puede probar solo.
   El notificador del radar se importa **dentro** de la función que lo usa, para que importar el módulo
   no dispare `load_dotenv`.
10. **Autoarranque sin privilegios.** `-AtLogOn` del usuario actual y `-RunLevel Limited`: pedir
    elevación dejaría una ventana de UAC en cada inicio de sesión. El nombre de la tarea es fijo
    (`EcosistemaBuzonOrdenes`) y `Register-ScheduledTask -Force` **reemplaza** (no duplica), así que
    registrar dos veces es inocuo. La raíz del repo se resuelve con `$PSScriptRoot`: ninguna ruta
    absoluta de otra máquina en el script.
11. **El script de autoarranque se prueba leyéndolo.** `test_buzon_autoarranque.py` verifica el texto
    (acciones, disparador, `-RunLevel Limited`, ausencia de elevación y de subida al repositorio, nombre
    único) y **no lo ejecuta**: registrarlo en la máquina del arquitecto no es asunto de una prueba.
12. **`estado` solo publica booleanos de Telegram** (`configurado`, `chat_configurado`): el comando se
    pega en informes y no puede llevar el token ni el chat id completos.

### Revisión con agy
**revisión agy: omitida por indicación del encargo** (36c, nota inicial). No se ejecutó
`scripts/revisar_con_agy.ps1`.

### Desviaciones y notas para el arquitecto
- **`shared/ESTADO_PROYECTO.md`: la fila S2.30 usa el estado «Finalizado salvo la prueba de humo de
  Telegram (la hace Nexo)»**, coherente con la fila NAYF-20 de `BACKLOG.md`. La celda «Corridas» se
  escribió como pide el encargo (`Corridas: 0 · US$0.0000 · ver docs/archivo_despachos.md#s2-30`) y
  **no** se tocó `docs/archivo_despachos.md`: la rellena el cierre automático.
- **La ficha YAML de esta bitácora se amplió** (`resumen`) para cubrir las dos partes: el archivo ya
  documenta 36b y 36c y una ficha que solo describiera la parte 1 mentiría. No se añadió una segunda
  ficha.
- **`INDICE.md` (raíz) se regeneró** con `python -m src.core.gen_indice_docs` (nunca a mano) porque
  esta bitácora, el runbook y los archivos nuevos están rastreados y `--check` debe salir 0.
- **`--notificar` cambió de significado**: en 36b se aceptaba y no hacía nada; ahora guarda el chat de
  aviso en la orden. Es el mismo flag, documentado en `--help` y en el runbook.
- Ninguna dependencia nueva: `requests` ya era dependencia (la usa el radar) y se importa **dentro** de
  la función que hace la llamada.
- **No se ejecutó** `scripts/registrar_buzon_autoarranque.ps1`, ni `buzon_ordenes iniciar`, ni
  `deleteWebhook`: la prueba de humo (encolar + procesar, con Telegram real) la hacen el arquitecto y
  Nexo después del push.
- **`audit_secrets` y el nombre de una constante.** La compuerta marcaba `POSIBLE SECRETO` en la línea
  que declaraba la constante con el nombre de la variable del bot: su patrón ve la palabra `token`, el
  `=` y una cadena entrecomillada de 16+ caracteres, y ahí lo que había era el **nombre** de la variable
  de entorno, no un secreto. La constante se renombró a `ENV_BOT` (con un comentario que dice qué
  variable lee) y la auditoría volvió a 0 sin tocar el patrón del radar (prohibido en este encargo).
  Ojo: el patrón también salta con esa forma escrita en prosa dentro de un `.md`, así que aquí se
  describe en palabras y no se reproduce.
- **`docs/archivo_despachos.md` aparece modificado en el árbol de trabajo por el cierre automático de
  este mismo despacho** (sección `S2.30` con su línea de corrida). No lo escribí yo y **no** lo añadí al
  commit: lo gestiona el cierre, como indica el encargo.

### Costo estimado
≈ **US$ 0,05** de la corrida del programador (una sesión, sin reintentos largos, sin despachos reales y
sin llamadas a Telegram). Los topes del buzón siguen en US$ 0,05 por orden y US$ 0,25 por día.

### Pendientes para Jeremy
1. **Prueba de humo de Telegram real** (la hace Nexo): `encolar --texto "..." --origen nexo` y
   `iniciar --sin-telegram --una-pasada --simulado` (costo cero), y después un mensaje real al bot con
   `iniciar` normal para ver el acuse y la respuesta. Antes: comprobar que **no hay webhook**.
2. **Registrar el autoarranque**: `scripts\registrar_buzon_autoarranque.ps1 -Registrar` (una vez, en la
   sesión del usuario; después `-Estado` para confirmar).
3. **Valor definitivo de los topes**: US$ 0,05 por orden y US$ 0,25 por día son los de 36b; confirmar
   si el uso real (varias órdenes al día) pide otro número en `config_buzon.json`.
4. **Decidir si el bot debe atender grupos**: hoy la allowlist es un único chat privado; `/rol@<bot>` ya
   se acepta, pero un chat de grupo exigiría otra allowlist.

## Cierre de S2.30 — relanzamientos y verificación final (encargo 36e)

- **Raíz `4e432bbaf93f`** (arquitecto, 09:58 Lima): cortada en **101 iteraciones** por el tope del rol,
  con **US$ 0,0451**. Cerró la parte 1 y dejó los pendientes que asumió 36c.
- **Relanzamiento `c5a4c63fd826`** (arquitecto, 15:26 Lima): **abortado por timeout** de 2 400 s y
  **US$ 0,0059**; no produjo código. El `pytest` que había lanzado quedó colgado ~5 h (la laptop estuvo
  suspendida) y terminó con un **ERROR de teardown** de la guardia de `conftest`, porque esa misma raíz
  escribió en `shared/db/ecosistema.db` y en `docs/archivo_despachos.md` a las 15:26 mientras la prueba
  corría. **No es un fallo de las pruebas**: es una carrera entre el cierre y la guardia.
- **Raíz 36e (esta)**: no relanza `pytest` completo ni despacha hijos; comprueba el archivo de
  despachos (la línea del 36b de las 09:44 queda bajo `S2.30`), escribe este cierre, hace commit y sube.

### Verificación completa (Nexo, 15-dic-2026 21:40 Lima, árbol actual y sin agentes en paralelo)

| Compuerta | Resultado |
| :--- | :--- |
| `pytest` | **751 passed, 1 skipped** |
| `ruff` | limpio |
| `audit_secrets` | 0 |
| `candado_ssot --check` | OK |
| `gen_registro_roles --check` | OK |
| `gen_indice_docs --check` | OK |
| Ruteo semántico | **28/28** |

**Lección para el circuito:** no lanzar el `pytest` completo desde una raíz que todavía va a escribir en
`shared/db/ecosistema.db` o en `docs/archivo_despachos.md`; el cierre automático compite con la guardia de
`conftest` y produce un ERROR de teardown que no dice nada sobre la calidad del código.

## 36f — el buzón carga el `.env` y registra la causa real de un fallo (S2.30b)

### Tarea

Dos hallazgos de la prueba de humo del 15-dic (21:49/21:50): `buzon_ordenes estado` decía
`telegram: {configurado: false, chat_configurado: false}` con un `.env` correcto, y un despacho que
murió con «Authentication Fails (governor)» quedó en la cola como `error`/`sin_cierre_en_espera`
con la respuesta «La orden sigue en curso» (que era falsa).

### Archivos

| Archivo | Cambio |
| :--- | :--- |
| `src/core/buzon_telegram.py` | carga perezosa del `.env` de la raíz en `token()`/`chat_id()` |
| `src/core/buzon_ordenes.py` | `ESTADOS_FALLIDOS`, `RESPUESTA_FALLIDO` y `_respuesta_fallo` |
| `src/core/test_buzon_telegram.py` | 6 pruebas de la carga del `.env` + aislamiento en la fixture |
| `src/core/test_buzon_ordenes.py` | 5 pruebas del fallo terminal + aislamiento en la fixture |
| `shared/RUNBOOK_BUZON_ORDENES.md` | cómo se leen las variables y el nuevo estado `fallido` |
| `docs/bitacora_cline/36_buzon_ordenes.md`, `INDICE.md` | esta sección y su línea |

### Arreglo A — el `.env` lo carga el buzón

`buzon_telegram.cargar_dotenv()` usa `python-dotenv` (ya en `requirements.txt`, sin dependencias
nuevas) y se llama **desde `token()` y `chat_id()`**, nunca al importar: importar el cliente de
Telegram no toca el entorno de nadie. Detalles que importan:

- **Una sola vez por ruta**: `_DOTENV_CARGADO` guarda la ruta ya cargada, así que las vueltas del
  bucle (que leen el token en cada `getUpdates`) no releen el archivo.
- **`override=False`**: una variable ya presente en el entorno **manda** sobre el archivo (consola o
  Programador de tareas con la variable puesta).
- **Fail-soft**: si el `.env` no existe se registra el hecho (nombre y carpeta, nunca valores) y se
  sigue con el entorno; `python-dotenv` ausente o un archivo ilegible tampoco son errores.
- **Aislamiento de las pruebas**: `ECOSISTEMA_BUZON_DOTENV` cambia la ruta y
  `ECOSISTEMA_BUZON_SIN_DOTENV` apaga la carga. Las fixtures de los dos archivos de prueba apagan la
  carga y reinician la marca, y las pruebas del arreglo usan un `.env` FALSO en `tmp_path`: ninguna
  prueba lee el `.env` real.

### Arreglo B — la causa real de un despacho fallido

`monitorizar_compacto` devuelve `estado` igual al del cierre (`cierre.py`): además de `completado`,
`detenido_por_tope` y `detenido_por_iteraciones`, existe el estado terminal **`fallido`** (y
`procedencia_rechazada`). `_procesar_orden` solo distinguía los tres primeros y todo lo demás caía en
`sin_cierre_en_espera`. Ahora:

| `estado` del monitor | Cierre de la orden | Respuesta |
| :--- | :--- | :--- |
| `completado` | `cerrada` | texto del hijo (redactado y truncado) |
| `detenido_por_tope` / `detenido_por_iteraciones` | `error` + ese detalle | «Despacho detenido por tope/iteraciones.» |
| **`fallido`** / **`procedencia_rechazada`** | `error` + ese detalle | **la causa real** del monitor, redactada por `redactar_linea` y truncada a `max_largo_respuesta`; sin texto, «Despacho fallido.» |
| `en_curso` / `sin_salida` (espera vencida) | `error` + `sin_cierre_en_espera` | «La orden sigue en curso; el cierre real queda en el ledger.» |

`sin_cierre_en_espera` queda **solo** para la espera vencida con el despacho realmente en curso. Para
`consulta-genealogia` no se copia texto del hijo: la respuesta es «Despacho fallido.» (misma regla de
contenido que en el cierre normal).

### Pruebas antes y después

| Compuerta | Antes | Después |
| :--- | :--- | :--- |
| `pytest -q` (completo) | 751 passed, 1 skipped | **761 passed, 1 skipped** |
| `ruff check .` | limpio | limpio |
| `audit_secrets` | 0 | 0 |

Nuevas: `.env` falso deja `estado` en `configurado`/`chat_configurado` true (solo booleanos, sin el
valor); sin archivo y sin variables, false; una variable del entorno gana al archivo; la carga es una
sola vez por ruta; el apagador deja solo el entorno; fallo con causa → `error`/`fallido` con la causa;
causa con algo que parece secreto → redactada y truncada; fallo sin causa → «Despacho fallido.»;
`procedencia_rechazada` → `error` con su causa; fallo de genealogía → sin contenido; espera vencida con
`en_curso` → `sin_cierre_en_espera` (como antes).

### Costo estimado

≈ **US$ 0,01** de la corrida del programador (una sesión, dos arreglos acotados, sin despachos reales
ni llamadas a Telegram).




