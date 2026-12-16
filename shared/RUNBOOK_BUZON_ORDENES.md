---
tipo: referencia
estado: vigente
fecha: 2026-12-15
tema: Runbook: buzon residente de ordenes (Telegram y consola)
resumen: Como se encolan, atienden y responden las ordenes por Telegram (long polling) y por consola, con sus topes, el autoarranque y el diagnostico.

---

# RUNBOOK · Buzón residente de órdenes (Telegram + CLI)

> Ver también: `shared/PROTOCOLOS_OPERATIVOS.md` §5 (entorno/shell), `shared/RUNBOOK_REDESPLIEGUE.md`
> y `docs/bitacora_cline/36_buzon_ordenes.md` (decisiones de diseño de las dos partes).

## 1. Qué es y qué no hace

Dos entradas, **una sola cola** en `shared/db/buzon_ordenes.db`:

| Entrada | Cómo llega | Qué hace el buzón |
| :--- | :--- | :--- |
| **Telegram** | Long polling (`getUpdates`), sin puertos y sin webhook | Filtra por allowlist, encola con clave `tg:<update_id>`, acusa («recibido, en cola») y responde al cerrar |
| **CLI local** | `buzon_ordenes encolar --texto "..."` | Encola con clave derivada del texto (idempotente) y no escribe a Telegram salvo `--notificar` |

Cada orden se despacha por la **única vía legítima** (`runner.lanzar_agente_rol`, que fija el modelo
del rol) y se cierra en la cola con su costo real.

**No hace** (a propósito):

- **No ejecuta shell**: el único destino de una orden es un rol del SSOT; un id desconocido o un
  enrutamiento sin confianza (fallback) no despacha nada.
- **No ejecuta órdenes antiguas**: al arrancar descarta el backlog (`offset=-1` ⇒ último update) y
  arranca en `último + 1`. Un mensaje que quedó esperando con el proceso apagado **no** se ejecuta.
- **No responde a chats ajenos**: solo el chat de `TELEGRAM_CHAT_ID`; cualquier otro se ignora y se
  registra `chat no autorizado (id_hash=..., largo=...)`, nunca el texto ajeno.

## 2. Variables de entorno

| Variable | Obligatoria | Para qué |
| :--- | :--- | :--- |
| `TELEGRAM_BOT_TOKEN` | Sí (para Telegram) | Token del bot. **Las mismas variables que el radar**; nunca se imprime ni se escribe en archivos |
| `TELEGRAM_CHAT_ID` | Sí (para Telegram) | Único chat autorizado (allowlist estricta) |
| `ECOSISTEMA_DB_BUZON` | No | Ruta de la cola (por defecto `shared/db/buzon_ordenes.db`) |
| `ECOSISTEMA_BUZON_PID` | No | Archivo de PID del proceso único (por defecto `logs/buzon_ordenes.pid`) |
| `ECOSISTEMA_BUZON_DOTENV` | No | Ruta del `.env` que carga el buzón (por defecto, el `.env` de la raíz del repo) |
| `ECOSISTEMA_BUZON_SIN_DOTENV` | No | Con `1`/`true`/`si` **apaga** la carga del `.env`: solo cuenta el entorno del proceso (lo usan las pruebas y el CI) |

**Cómo se leen las variables (S2.30b).** `TELEGRAM_BOT_TOKEN` y `TELEGRAM_CHAT_ID` se leen con
`os.getenv` **en el momento de usarlas** y el buzón carga él mismo el `.env` de la raíz del repo
(`python-dotenv`, dependencia ya declarada) de forma **perezosa y una sola vez**, dentro de
`buzon_telegram.token()`/`chat_id()`: no al importar el módulo y sin depender del notificador del
radar (que solo carga el `.env` al enviar, y por eso `estado` decía `configurado: false` con un
`.env` correcto). La carga usa `override=False`: **una variable ya presente en el entorno manda**
sobre el archivo. Si el `.env` no existe no hay error (se sigue solo con el entorno).

Sin `TELEGRAM_BOT_TOKEN`/`TELEGRAM_CHAT_ID` el buzón sigue funcionando **solo por consola**:
`estado` lo dice con booleanos (`telegram.configurado`, `telegram.chat_configurado`).

## 3. Comandos

```powershell
# Encolar una orden desde la consola
& .venv\Scripts\python.exe -m src.core.buzon_ordenes encolar --texto "revisa el backlog" --origen nexo
# ... y pedir que el cierre se avise por Telegram (guarda el chat en la orden)
& .venv\Scripts\python.exe -m src.core.buzon_ordenes encolar --texto "revisa el backlog" --notificar

# Bucle residente: Telegram + cola local
& .venv\Scripts\python.exe -m src.core.buzon_ordenes iniciar
#   --sin-telegram   no sondea Telegram (solo cola local)
#   --una-pasada     procesa lo pendiente y termina (modo de humo)
#   --simulado       no despacha: cierra las órdenes como «simulado», costo 0
#   --desacoplado    relanza el bucle en segundo plano y devuelve el PID

# Estado y parada
& .venv\Scripts\python.exe -m src.core.buzon_ordenes estado
& .venv\Scripts\python.exe -m src.core.buzon_ordenes detener
```

Códigos de salida: `0` correcto, `2` uso/estado, `3` ya hay otro proceso (PID vivo), `4` bloqueado
por tope.

## 4. Topes

| Tope | Valor | Dónde |
| :--- | :--- | :--- |
| Por orden | **US$ 0,05** | `src/core/config_buzon.json` → `tope_orden_usd` |
| Diario del buzón | **US$ 0,25** | `src/core/config_buzon.json` → `tope_diario_usd` |
| Flujo diario | `buzon-<fecha de Lima>` | `config_buzon.json` → `flujo_diario` |

El tope por orden viaja como `tope_usd` del despacho y el diario como `tope_flujo_usd` del flujo del
día; además se comprueba **antes** de despachar (`buzon_cola.gasto_del_dia`). Si ya está agotado, la
orden queda `bloqueada` y no se llama al despachador.

## 5. Autoarranque (Programador de tareas)

```powershell
scripts\registrar_buzon_autoarranque.ps1 -Registrar   # por defecto; idempotente (-Force)
scripts\registrar_buzon_autoarranque.ps1 -Estado
scripts\registrar_buzon_autoarranque.ps1 -Quitar
```

- Nombre de tarea fijo: **`EcosistemaBuzonOrdenes`** (registrar dos veces **reemplaza**, no duplica).
- Disparador **al iniciar sesión el usuario actual**, `-RunLevel Limited` (**sin** privilegios
  elevados), `-WorkingDirectory` en la raíz del repo y el python del `.venv`.
- El buzón debe arrancar a **profundidad 0** (consola local o Programador de tareas), nunca como hijo
  de un despacho: con `ECOSISTEMA_DELEGATION_DEPTH > 0` se niega a arrancar (rc 2).

## 6. Requisito de Telegram: sin webhook

`getUpdates` **no funciona si el bot tiene un webhook configurado**. Si alguna vez se configuró uno,
hay que borrarlo una sola vez (el token va en la variable de entorno de la sesión, **nunca** escrito
en el comando):

```powershell
# Con TELEGRAM_BOT_TOKEN ya cargado en el entorno de la sesión:
Invoke-RestMethod "https://api.telegram.org/bot$env:TELEGRAM_BOT_TOKEN/deleteWebhook"
```

Sin puertos abiertos, sin `setWebhook` y sin certificados: el proceso **sale a buscar** los mensajes
(long polling con `long_poll_s`, 20 s por consulta).

## 7. Prueba de humo a costo cero

```powershell
& .venv\Scripts\python.exe -m src.core.buzon_ordenes encolar --texto "prueba de humo" --origen nexo
& .venv\Scripts\python.exe -m src.core.buzon_ordenes iniciar --sin-telegram --una-pasada --simulado
& .venv\Scripts\python.exe -m src.core.buzon_ordenes estado
```

Debe encolar (`creada: true`), cerrar la orden como `cerrada`/`simulado` con costo `0.0` y dejar
`pendientes: 0`. **No gasta nada**: `--simulado` no llama al despachador.

## 8. Si algo falla

1. `estado`: PID y si está vivo, pendientes, en proceso, gasto del día frente al tope y si Telegram
   está configurado (solo booleanos: nunca el token ni el chat id completos).
2. `detener` y volver a `iniciar`: un PID muerto deja un lock huérfano que se reemplaza solo, pero dos
   procesos a la vez no (el segundo sale con rc 3).
3. Revisar `logs/ecosistema.log` (los logs **no se versionan**): el buzón registra cada fallo de
   `getUpdates` por **tipo y código HTTP**, nunca con la URL (lleva el token) ni con el texto de los
   mensajes ajenos.
4. Si Telegram no responde, el bucle **no muere**: anota el fallo, procesa lo que ya estaba en la cola
   y reintenta tras `intervalo_cola_s`.
5. Si una orden quedó `error`/`sin_cierre_en_espera`, la espera venció con el despacho **aún en
   curso**: el cierre real sigue en el ledger y el buzón no inventa el resultado.
6. Si una orden quedó `error`/`fallido` (o `procedencia_rechazada`), el despacho **sí terminó mal**:
   la respuesta guarda la causa real que reportó el monitor, redactada y truncada (p. ej. un rechazo
   del proveedor). Ya no se reporta como «sigue en curso» (S2.30b).

