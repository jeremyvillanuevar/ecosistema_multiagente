"""Cliente de Telegram del buzon de ordenes (S2.30, parte 2): long polling, allowlist y respuestas.

Responsabilidad unica: hablar con la Bot API de Telegram por **long polling** (`getUpdates`), sin
puertos abiertos y sin webhook, y mandar respuestas cortas por el mismo bot. NO sabe nada de la cola
ni de roles: `buzon_ordenes` lo usa y decide que se encola y que se responde.

Decisiones que se sostienen solas:

- **Long polling, no webhook.** Un webhook exige un puerto publico (y un certificado); el ecosistema
  corre en una maquina de escritorio. `getUpdates` con `timeout` mantiene la conexion abierta y
  devuelve los mensajes en cuanto llegan. Requisito duro: **no puede haber webhook configurado** (la
  Bot API responde error a `getUpdates` si lo hay); el runbook documenta `deleteWebhook`.
- **`offset` = mayor `update_id` recibido + 1.** Telegram confirma con eso: un update por debajo del
  `offset` se da por entregado. Se calcula sobre TODOS los updates recibidos (tambien los de chats no
  autorizados), porque si no el mismo mensaje ajeno se volveria a pedir en cada vuelta.
- **Backlog descartado al arrancar.** `offset=-1` + `limit=1` devuelve el ULTIMO update (doc de
  `getUpdates`): el bucle arranca en `ultimo + 1` y no ejecuta ordenes viejas que quedaron en el
  buzon de Telegram mientras el proceso estaba apagado.
- **Allowlist estricta.** Solo el chat de `TELEGRAM_CHAT_ID`. Un chat ajeno (o un update sin
  `message`/`text`) se IGNORA y se registra `chat no autorizado (id_hash=..., largo=...)`: nunca el
  texto del mensaje ajeno, que ademas no se guarda en ningun sitio.
- **Cero secretos en el registro.** El token viaja en el PATH de la URL de la Bot API, asi que los
  errores se registran por tipo (y codigo HTTP), **nunca** con el mensaje de la excepcion ni la URL;
  todo texto que se envia pasa por `redactar_linea` y por la redaccion del propio token.
- **Todo inyectable.** `get` y `enviar_fn` son parametros: las pruebas no tocan la red y no
  necesitan `requests` (el notificador del radar se importa DENTRO de la funcion que lo usa, para
  que importar este modulo no abra conexiones).

Variables de entorno (las mismas del radar, `src/systems/radar/notificador_telegram.py`):
`TELEGRAM_BOT_TOKEN` y `TELEGRAM_CHAT_ID`. Se leen con `os.getenv` en el momento de usarlas, nunca al
importar y nunca se imprimen.

**El `.env` de la raiz lo carga este modulo (S2.30b).** El buzon no importa al notificador del radar
al arrancar (solo al enviar), asi que sin esto `estado` decia `configurado: false` con un `.env`
correcto. La carga es **perezosa** (dentro de `token()`/`chat_id()`, jamas al importar), **una sola
vez** por ruta, con `override=False` (una variable ya presente en el entorno manda) y sin error si el
archivo falta. `ECOSISTEMA_BUZON_DOTENV` cambia la ruta y `ECOSISTEMA_BUZON_SIN_DOTENV` apaga la
carga: asi las pruebas no leen nunca el `.env` real.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path

from src.core.formato_telegram import partir_markdown_para_telegram
from src.core.logging_config import get_logger
from src.core.qa_verificador import redactar_linea

logger = get_logger("BuzonTelegram")

# Bot API. La URL completa se construye dentro de `obtener_updates` y NUNCA se registra: el token va
# en el path (`/bot<token>/...`).
API_BASE = "https://api.telegram.org"

# Variables de entorno (las mismas del radar: no se inventan nombres nuevos).
ENV_BOT = "TELEGRAM_BOT_TOKEN"
ENV_CHAT = "TELEGRAM_CHAT_ID"

# Carga del `.env` (S2.30b): ruta sustituible y apagador explicito para las pruebas.
ENV_DOTENV = "ECOSISTEMA_BUZON_DOTENV"
ENV_SIN_DOTENV = "ECOSISTEMA_BUZON_SIN_DOTENV"
_ROOT = Path(__file__).resolve().parents[2]
_DOTENV_DEFECTO = _ROOT / ".env"

# Ruta del `.env` ya cargado en este proceso (None = todavia no se cargo). La carga es perezosa y
# una sola vez por ruta: llamar a `token()` en cada vuelta del bucle no vuelve a leer el archivo.
_DOTENV_CARGADO = None

# Limites de la Bot API (`getUpdates`): `limit` va de 1 a 100 y `allowed_updates` filtra el tipo.
LIMITE_MIN = 1
LIMITE_MAX = 100
TIPOS_UPDATE = ("message",)

# Segundos extra del lado del cliente sobre el `timeout` del long polling: el servidor debe contestar
# primero; si no, el corte es del cliente y se reintenta en la vuelta siguiente.
MARGEN_TIMEOUT_S = 15

# Marca de truncado (mismo texto que `buzon_ordenes.MARCA_TRUNCADO`: aqui se repite para que
# `enviar` no dependa de `buzon_ordenes` y no haya importacion circular).
MARCA_TRUNCADO = "…[truncado]"

# Techo por defecto de UNA parte enviada (el valor real vive en `config_buzon.json`).
# Telegram rechaza los mensajes de mas de 4096 caracteres: 3900 deja aire para la numeracion.
MAX_LARGO_DEFECTO = 3900
# Limite duro de Telegram por mensaje: ninguna parte puede pasar de aqui, ni con un tope mayor.
LIMITE_TELEGRAM = 4096

# Partes maximas de una respuesta completa (configurable en `max_partes_respuesta`).
MAX_PARTES_DEFECTO = 5

_CONFIG = Path(__file__).resolve().parent / "config_buzon.json"

# `/rol <id> <resto>` o `/rol@<bot> <id> <resto>` (mismo patron que usa el buzon para recortarlo).
_PATRON_ROL = re.compile(r"^\s*/rol(?:@\S+)?\s+(\S+)\s*(.*)$", re.IGNORECASE | re.DOTALL)


# ------------------------------------------------------------------------------- configuracion


def _sin_dotenv() -> bool:
    """True si `ECOSISTEMA_BUZON_SIN_DOTENV` apaga la carga (lo usan las pruebas y el CI)."""
    valor = (os.getenv(ENV_SIN_DOTENV) or "").strip().lower()
    return valor in ("1", "true", "si", "sí", "yes", "on")


def ruta_dotenv() -> Path:
    """Ruta del `.env` que carga el buzon: `ECOSISTEMA_BUZON_DOTENV` o el de la raiz del repo."""
    valor = (os.getenv(ENV_DOTENV) or "").strip()
    return Path(valor) if valor else _DOTENV_DEFECTO


def cargar_dotenv(ruta=None) -> bool:
    """Carga el `.env` una sola vez (perezosa) y devuelve True si lo aplico.

    - **Perezosa**: se llama desde `token()`/`chat_id()`, nunca al importar el modulo, para que
      importar el cliente de Telegram no toque el entorno de nadie.
    - **`override=False`**: una variable ya presente en el entorno MANDA sobre el archivo (asi el
      Programador de tareas o una consola con la variable puesta no queda pisada por el `.env`).
    - **Fail-soft**: un archivo ausente, `python-dotenv` no instalado o un error de lectura no son
      errores; se registra el hecho (sin volcar ningun valor) y se sigue con el entorno tal cual.
    - **Sin secretos**: aqui no se imprime ni se registra ningun valor, solo el nombre del archivo.
    """
    global _DOTENV_CARGADO
    if _sin_dotenv():
        return False
    ruta = Path(ruta) if ruta is not None else ruta_dotenv()
    if _DOTENV_CARGADO == ruta:
        return False
    _DOTENV_CARGADO = ruta
    if not ruta.is_file():
        logger.info(f"Telegram: sin {ruta.name} en {ruta.parent} (se usa solo el entorno)")
        return False
    try:
        from dotenv import load_dotenv
    except ImportError:  # pragma: no cover - python-dotenv es dependencia declarada
        logger.warning("Telegram: python-dotenv no disponible; se usa solo el entorno")
        return False
    try:
        return bool(load_dotenv(ruta, override=False))
    except Exception as exc:  # noqa: BLE001  un .env ilegible no puede tumbar el buzon
        logger.warning(f"Telegram: no se pudo leer {ruta.name} ({type(exc).__name__})")
        return False


def token():
    """`TELEGRAM_BOT_TOKEN` o None. Se lee en cada llamada y NUNCA se registra ni se imprime."""
    cargar_dotenv()
    return os.getenv(ENV_BOT) or None


def chat_id():
    """`TELEGRAM_CHAT_ID` o None (el unico chat autorizado a dar ordenes al buzon)."""
    cargar_dotenv()
    return os.getenv(ENV_CHAT) or None


def configurado() -> bool:
    """True si hay token: sin el no se puede ni leer ni enviar nada."""
    return token() is not None


def chat_configurado() -> bool:
    """True si hay chat autorizado: sin el, todo mensaje entrante se ignora (fail-closed)."""
    return chat_id() is not None


def _normalizar_chat(valor) -> str:
    """Chat id comparable como TEXTO normalizado (`123` y `" 123 "` son el mismo chat)."""
    return "" if valor is None else str(valor).strip()


def hash_chat(valor) -> str:
    """Huella corta (sha256, 12 hex) de un chat: permite registrar el hecho sin publicar el id."""
    return hashlib.sha256(_normalizar_chat(valor).encode("utf-8", "replace")).hexdigest()[:12]


def redactar_token(texto) -> str:
    """Quita del texto cualquier aparicion literal del token configurado (defensa en profundidad)."""
    limpio = "" if texto is None else str(texto)
    clave = token()
    return limpio if not clave else limpio.replace(clave, "***")


def _redactar(texto) -> str:
    """Redaccion completa: el token literal fuera y los patrones `token=`/`key=` enmascarados."""
    return redactar_linea(redactar_token(texto))


def _leer_config(clave, defecto) -> int:
    """Entero positivo de `config_buzon.json` para `clave`, o `defecto` (fail-soft).

    Se lee aqui (y no desde `buzon_ordenes`) para que el envio sea autonomo y no haya importacion
    circular. Un archivo ausente, ilegible o un valor no numerico cae al default del codigo: enviar
    nunca se queda sin limite.
    """
    try:
        datos = json.loads(_CONFIG.read_text(encoding="utf-8"))
        valor = int(datos.get(clave, defecto))
    except (OSError, ValueError, TypeError, AttributeError):
        return defecto
    return valor if valor > 0 else defecto


def largo_parte_maximo() -> int:
    """Techo de caracteres de UNA parte enviada (`max_largo_parte`, por defecto 3900)."""
    return _leer_config("max_largo_parte", MAX_LARGO_DEFECTO)


def max_partes() -> int:
    """Partes maximas de una respuesta completa (`max_partes_respuesta`, por defecto 5)."""
    return _leer_config("max_partes_respuesta", MAX_PARTES_DEFECTO)


def largo_maximo() -> int:
    """Alias historico de `largo_parte_maximo` (el techo de un mensaje suelto del bot)."""
    return largo_parte_maximo()


def _recortar(texto, maximo) -> str:
    """Trunca a `maximo` caracteres EN TOTAL (la marca cuenta dentro del techo, no lo desborda)."""
    maximo = int(maximo or 0)
    if maximo <= 0 or len(texto) <= maximo:
        return texto
    return texto[: max(0, maximo - len(MARCA_TRUNCADO))] + MARCA_TRUNCADO


# --------------------------------------------------------------------------------- long polling


def _get_real(url, params=None, timeout=None):  # pragma: no cover - solo se usa con red real
    """`requests.get` importado aqui: importar el modulo no arrastra la libreria ni abre nada."""
    import requests

    return requests.get(url, params=params, timeout=timeout)


def obtener_updates(offset=None, timeout=20, limite=10, get=None):
    """Un ciclo de `getUpdates`. Devuelve `(updates, ok)`.

    `ok=False` ante cualquier fallo (token ausente, error HTTP, error de red, `ok=false` de la Bot
    API o `result` que no es lista): el bucle reintenta en la vuelta siguiente y NO muere. El motivo
    se registra por TIPO (y codigo HTTP), jamas con el texto de la excepcion: `requests` incluye la
    URL en sus mensajes y la URL lleva el token.

    `offset=None` deja que Telegram devuelva lo primero no confirmado; `offset=-1` (ver
    `descartar_backlog`) devuelve el ULTIMO update. `get` es inyectable: las pruebas no tocan red.
    """
    get = _get_real if get is None else get
    clave = token()
    if not clave:
        logger.warning(f"Telegram: falta {ENV_BOT}; no se consulta getUpdates")
        return ([], False)

    parametros = {
        "timeout": max(0, int(timeout)),
        "limit": max(LIMITE_MIN, min(LIMITE_MAX, int(limite))),
        "allowed_updates": json.dumps(list(TIPOS_UPDATE)),
    }
    if offset is not None:
        parametros["offset"] = int(offset)
    url = f"{API_BASE}/bot{clave}/getUpdates"

    try:
        respuesta = get(
            url, params=parametros, timeout=float(parametros["timeout"]) + MARGEN_TIMEOUT_S
        )
        respuesta.raise_for_status()
        datos = respuesta.json()
    except Exception as exc:  # noqa: BLE001  un fallo de red/HTTP no puede tumbar el buzon
        estado_http = getattr(getattr(exc, "response", None), "status_code", None)
        motivo = type(exc).__name__ if estado_http is None else f"{type(exc).__name__} {estado_http}"
        logger.warning(f"Telegram: fallo en getUpdates ({motivo}); se reintenta en la proxima vuelta")
        return ([], False)

    if not isinstance(datos, dict) or not datos.get("ok"):
        logger.warning("Telegram: getUpdates respondio ok=false")
        return ([], False)
    updates = datos.get("result")
    if not isinstance(updates, list):
        logger.warning("Telegram: getUpdates sin lista 'result'")
        return ([], False)
    return (updates, True)


def descartar_backlog(obtener=None):
    """`update_id` del ULTIMO mensaje pendiente, o None si no hay nada (o no se pudo consultar).

    `offset=-1` + `limit=1` es la forma documentada de pedir solo el ultimo update: el bucle arranca
    en `ultimo + 1` y **no procesa ordenes antiguas** que esperaban en el buzon de Telegram mientras
    el proceso estaba apagado. Si la consulta falla se devuelve None y el bucle arranca sin offset
    (el respaldo por `date` de `mensajes_nuevos` sigue descartando lo anterior al arranque).
    """
    obtener = obtener_updates if obtener is None else obtener
    updates, ok = obtener(offset=-1, timeout=0, limite=1)
    if not ok or not updates:
        return None
    ids = [
        int(update["update_id"])
        for update in updates
        if isinstance(update, dict) and update.get("update_id") is not None
    ]
    if not ids:
        return None
    ultimo = max(ids)
    logger.info(f"Telegram: backlog descartado (arranca en offset {ultimo + 1})")
    return ultimo


def mensajes_nuevos(updates, chat_id, desde_ts=None) -> list:
    """Mensajes de TEXTO del chat autorizado, como `[{update_id, chat_id, texto, date}]`.

    Filtros (fail-closed: lo que no encaja se descarta en silencio, salvo el chat ajeno, que se
    registra):

    1. Sin `message` o sin `text` (un sticker, una foto o un update de otro tipo) => se ignora.
    2. Chat distinto del autorizado, o allowlist vacia => se ignora y se registra
       `chat no autorizado (id_hash=<sha256 corto>, largo=<n>)`. **Nunca** el texto ajeno.
    3. `desde_ts` (epoch del arranque): un mensaje con `date` anterior se descarta. Es el respaldo
       del descarte de backlog cuando `getUpdates` no pudo decir cual era el ultimo update.
    """
    autorizado = _normalizar_chat(chat_id)
    mensajes = []
    for update in updates or []:
        if not isinstance(update, dict):
            continue
        update_id = update.get("update_id")
        if update_id is None:
            continue
        mensaje = update.get("message")
        if not isinstance(mensaje, dict):
            continue
        texto = mensaje.get("text")
        if not texto:
            continue
        chat = _normalizar_chat((mensaje.get("chat") or {}).get("id"))
        if not autorizado or chat != autorizado:
            logger.warning(
                f"Telegram: chat no autorizado (id_hash={hash_chat(chat)}, largo={len(str(texto))})"
            )
            continue
        fecha = int(mensaje.get("date") or 0)
        if desde_ts is not None and fecha < int(desde_ts):
            continue
        mensajes.append(
            {
                "update_id": int(update_id),
                "chat_id": chat,
                "texto": str(texto),
                "date": fecha,
            }
        )
    return mensajes


# ------------------------------------------------------------------------------------ respuestas


def _enviar_real(texto):  # pragma: no cover - solo se usa con red real
    """Envio real: el notificador del radar (mismas variables y mismo `sendMessage`).

    Se importa DENTRO de la funcion: `src.systems.radar.notificador_telegram` llama a `load_dotenv()`
    al importarse y este modulo debe poder importarse sin efectos de entorno.
    """
    from src.systems.radar.notificador_telegram import enviar_mensaje_telegram

    return enviar_mensaje_telegram(texto)


def _punto_de_corte(texto, presupuesto) -> int:
    """Indice donde cortar `texto` sin pasar de `presupuesto` (salto de linea > espacio > duro)."""
    ventana = texto[:presupuesto]
    # Un salto de linea muy temprano daria partes casi vacias (gastan `max_partes_respuesta`):
    # solo se corta ahi si aprovecha al menos la mitad del presupuesto.
    posicion = ventana.rfind("\n")
    if posicion > 0 and posicion >= presupuesto // 2:
        return posicion + 1  # el separador se queda al final de la parte
    posicion = ventana.rfind(" ")
    if posicion > 0:
        return posicion + 1
    return presupuesto


def _entero_positivo(valor, defecto) -> int:
    """Entero positivo de `valor`; `defecto` si es None, no numerico o no positivo."""
    if valor is None or isinstance(valor, bool):
        return int(defecto)
    try:
        numero = int(valor)
    except (TypeError, ValueError, OverflowError):
        return int(defecto)
    return numero if numero > 0 else int(defecto)


def partir_texto(texto, maximo=None, partes_maximas=None) -> list:
    """Parte `texto` en trozos de `maximo` caracteres (numerados `1/N` si hay mas de uno).

    Reglas (S2.32; Telegram rechaza mas de 4096 caracteres por mensaje):

    - El corte prefiere el ultimo SALTO DE LINEA, luego el ultimo ESPACIO, y solo si no hay,
      corta duro. Las partes se concatenan sin perder caracteres: el texto se puede reconstruir
      quitando la numeracion, asi que no se pierde contenido al dividir.
    - El presupuesto de cada parte descuenta la numeracion (`N/M `), de modo que NINGUNA parte
      supera `maximo`.
    - Si hicieran falta mas de `partes_maximas` partes, se envia ese maximo y la ULTIMA parte
      termina con la marca de truncado (`…[truncado]`), que cuenta dentro del limite.
    - Texto vacio => lista vacia (no hay nada que enviar).
    """
    maximo = _entero_positivo(maximo, largo_parte_maximo())
    partes_maximas = _entero_positivo(partes_maximas, max_partes())
    reserva = len(f"{partes_maximas}/{partes_maximas} ")
    # Se respeta el tope pedido (acotado al limite de Telegram); solo se garantiza el espacio
    # minimo para la numeracion y la marca de truncado.
    minimo = reserva + len(MARCA_TRUNCADO) + 1
    maximo = max(minimo, min(maximo, LIMITE_TELEGRAM))
    presupuesto = maximo - reserva
    resto = ("" if texto is None else str(texto)).strip()
    if not resto:
        return []
    partes = []
    while resto:
        if len(resto) <= presupuesto:
            partes.append(resto)
            break
        corte = _punto_de_corte(resto, presupuesto)
        partes.append(resto[:corte])
        resto = resto[corte:]
    if len(partes) > partes_maximas:
        partes = partes[:partes_maximas]
        ultima = partes[-1].rstrip()
        partes[-1] = ultima[: max(0, presupuesto - len(MARCA_TRUNCADO))].rstrip() + MARCA_TRUNCADO
    if len(partes) > 1:
        total = len(partes)
        partes = [f"{indice}/{total} {parte}" for indice, parte in enumerate(partes, 1)]
    return partes


def enviar(texto, enviar_fn=None, maximo=None) -> bool:
    """Envia una respuesta corta por el bot. Devuelve True solo si el envio se acepto.

    El texto se redacta (patrones de clave y el token literal), se formatea a HTML de Telegram sin
    dejar etiquetas abiertas si recorta a `maximo` (por defecto el de `config_buzon.json`) y se
    entrega a `enviar_fn` (por defecto el notificador del radar). Un fallo del envio devuelve False
    y se registra por tipo: el buzon no puede morir porque Telegram no conteste.
    """
    enviar_fn = _enviar_real if enviar_fn is None else enviar_fn
    maximo_ef = _entero_positivo(maximo, largo_parte_maximo())
    partes = partir_markdown_para_telegram(
        _redactar(texto),
        maximo=maximo_ef,
        partes_maximas=1,
        marca_truncado=MARCA_TRUNCADO,
    )
    limpio = partes[0] if partes else ""
    try:
        return bool(enviar_fn(limpio))
    except Exception as exc:  # noqa: BLE001  un aviso fallido no puede tumbar el buzon
        logger.warning(f"Telegram: fallo al enviar ({type(exc).__name__})")
        return False


def enviar_completo(texto, enviar_fn=None, maximo=None, partes_maximas=None) -> bool:
    """Envia el texto COMPLETO en HTML, partido en varios mensajes si hace falta (S2.32/NAYF-69).

    La redaccion (patrones de clave y token literal) se aplica sobre el texto COMPLETO antes de
    formatear y partir, de modo que ningun secreto puede quedar a caballo entre dos mensajes. Cada
    parte va en HTML balanceado en un mensaje distinto (numeradas `1/N` cuando hay varias) y el
    resultado es True solo si TODAS se aceptaron.
    """
    enviar_fn = _enviar_real if enviar_fn is None else enviar_fn
    partes = partir_markdown_para_telegram(
        _redactar(texto),
        maximo=_entero_positivo(maximo, largo_parte_maximo()),
        partes_maximas=_entero_positivo(partes_maximas, max_partes()),
        marca_truncado=MARCA_TRUNCADO,
    )
    if not partes:
        return False
    aceptadas = 0
    for indice, parte in enumerate(partes, 1):
        try:
            if enviar_fn(parte):
                aceptadas += 1
            else:
                logger.warning(f"Telegram: parte {indice}/{len(partes)} no aceptada")
        except Exception as exc:  # noqa: BLE001  un aviso fallido no puede tumbar el buzon
            logger.warning(
                f"Telegram: fallo al enviar la parte {indice}/{len(partes)} ({type(exc).__name__})"
            )
    return aceptadas == len(partes)



# ------------------------------------------------------------------------------- rol explicito


def roles_disponibles() -> set:
    """Ids de rol del registro operativo (los mismos que acepta `--agent`)."""
    from src.core.roles_repo import cargar_roles_operativos

    return set(cargar_roles_operativos())


def parsear_rol(texto, roles):
    """Separa `/rol <id> <resto>` en `(rol|None, resto_del_texto)`.

    Acepta `/rol@<bot> ...` (la forma que Telegram propone cuando el bot esta en un grupo) y solo
    devuelve rol si el id existe en `roles` (el registro del SSOT). Sin prefijo valido devuelve
    `(None, texto_completo)`: el buzon decidira por enrutamiento semantico y, si cae en fallback,
    pedira el rol sin despachar nada.
    """
    original = "" if texto is None else str(texto)
    coincidencia = _PATRON_ROL.match(original)
    if not coincidencia:
        return (None, original.strip())
    candidato = coincidencia.group(1)
    if candidato not in set(roles or ()):
        return (None, original.strip())
    return (candidato, (coincidencia.group(2) or "").strip())
