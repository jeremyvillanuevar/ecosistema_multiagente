"""CLI y bucle residente del buzon de ordenes (S2.30, parte 1 y 2).

Responsabilidad unica: sacar ordenes de la cola en disco (`buzon_cola`), decidir su rol y
despacharlas por la UNICA via legitima (`runner.lanzar_agente_rol`, que fija el modelo del rol),
esperar de forma acotada (`monitor.monitorizar_compacto`) y cerrarlas en la cola con su costo.
Desde la parte 2 (encargo 36c) ademas **lee las ordenes de Telegram** (long polling, sin puertos ni
webhook, via `buzon_telegram`) y **responde por el mismo bot**.

Que NO hace (a proposito):
- No ejecuta shell arbitrario: el unico destino de una orden es `lanzar_agente_rol` con un rol del
  SSOT (`normalizar_rol` valida y un id desconocido lanza `RolDesconocidoError`). El unico
  `subprocess` es el de `--desacoplado`, con una lista de argumentos construida por codigo.
- No fija `ECOSISTEMA_DELEGATION_DEPTH`: el despacho corre a profundidad 1 (hijo terminal). Por eso
  el bucle se NIEGA a arrancar con profundidad > 0 (fail-closed): `MAX_DEPTH = 1` y un hijo no puede
  re-delegar, asi que el buzon se lanza desde una consola local (o desde el Programador de tareas).
- No habla con chats ajenos: la allowlist vive en `buzon_telegram` (solo `TELEGRAM_CHAT_ID`) y una
  orden de Telegram no ejecuta nada que no quepa en un rol del SSOT.
- Desde S2.32 una orden cuyo enrutamiento cae en `fallback` SI se atiende: se despacha al
  `rol_fallback` del SSOT (arquitecto-ecosistema) y la respuesta empieza con
  `[asignada por fallback al <rol>]`. Sigue en cerrado todo lo que protege el gasto y el perimetro:
  rol explicito desconocido, profundidad no permitida, tope diario/flujo, `roles_no_despachables`
  y procedencia rechazada.

Codigos de salida: 0 correcto, 2 error de uso/estado, 3 ya hay otro proceso, 4 bloqueado por tope.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

from src.core import buzon_cola, buzon_telegram, presupuesto
from src.core.consola import habilitar_utf8
from src.core.cortacircuito import (
    MAX_DEPTH,
    DelegacionBloqueadaError,
    profundidad_actual,
)
from src.core.enrutador import METODO_FALLBACK, enrutar
from src.core.eventos import formatear_parcial
from src.core.logging_config import get_logger
from src.core.monitor import monitorizar_compacto, texto_final
from src.core.qa_verificador import redactar_linea
from src.core.roles_repo import RolDesconocidoError, normalizar_rol
from src.core.runner import lanzar_agente_rol

logger = get_logger("Buzon")


# Raiz del proyecto (buzon_ordenes.py esta en src/core/)
_ROOT = Path(__file__).resolve().parents[2]

# Codigos de salida del CLI (documentados en el docstring del modulo).
RC_OK = 0
RC_USO = 2
RC_OCUPADO = 3
RC_TOPE = 4

# Archivo de PID del proceso unico (ruta tambien por variable, para las pruebas y el arranque).
_ENV_PID = "ECOSISTEMA_BUZON_PID"
_PID_DEFAULT = _ROOT / "logs" / "buzon_ordenes.pid"

# Hilos de conversacion de Telegram (mapeo local message_id <-> orden_id y cadena de replies).
_ENV_HILOS = "ECOSISTEMA_BUZON_HILOS"
_HILOS_DEFAULT = _ROOT / "logs" / "buzon_hilos.json"
MAX_INTERCAMBIOS_HILO = 6
MAX_CHARS_CONTEXTO_HILO = 6000
MAX_CHARS_MENSAJE_HILO = 1500
MAX_REGISTROS_HILOS = 200
ENCABEZADO_CONTEXTO_HILO = "Contexto de la conversación previa:"

# Respuesta guardada en la cola: marca de truncado (cuenta DENTRO del limite de caracteres, para
# que el tope de guardado sea un techo real de lo que se escribe en disco).
MARCA_TRUNCADO = "…[truncado]"

# Detalles cortos y estables que se guardan en `ordenes.detalle` (nunca texto largo ni datos).
DETALLE_FALLBACK = "fallback_sin_rol"
DETALLE_FALLBACK_ASIGNADO = "fallback_asignado"
DETALLE_ROL_NO_DESPACHABLE = "rol_no_despachable"
DETALLE_TOPE_DIARIO = "tope_diario"
DETALLE_TOPE_FLUJO = "tope_flujo"
DETALLE_OMITIDO = "omitido"
DETALLE_SIN_CIERRE = "sin_cierre_en_espera"
DETALLE_CASCADA_EN_CURSO = "cascada_continuada"
DETALLE_SIMULADO = "simulado"
DETALLE_ROL_DESCONOCIDO = "rol_desconocido"
DETALLE_PROFUNDIDAD = "profundidad_no_permitida"
# Orden atendida por el orquestador determinista (`/flujo`, OPT-IN) y su rechazo por config.
DETALLE_FLUJO = "flujo"
DETALLE_FLUJO_DESACTIVADO = "flujo_desactivado"
# Orden atendida por el modo consejo de investigador-ia (`/consejo`, OPT-IN) y su rechazo por config.
DETALLE_CONSEJO = "consejo"
DETALLE_CONSEJO_DESACTIVADO = "consejo_desactivado"


# Marca que encabeza la respuesta de una orden despachada por FALLBACK (S2.32): Jeremy debe ver en
# el primer renglon que el rol no se infirio con seguridad y que la atendio el rol de respaldo.
PREFIJO_FALLBACK = "[asignada por fallback al {rol}]"


# Estados TERMINALES de fallo que devuelve el monitor (los escribe `cierre.py`): la orden se cierra
# como error con la causa real, nunca como "sigue en curso" (S2.30b: en la prueba de humo el
# despacho murio con "Authentication Fails (governor)" y la cola lo cerro como `sin_cierre_en_espera`).
ESTADOS_FALLIDOS = ("fallido", "procedencia_rechazada")

# Respuesta de una orden fallida cuando el monitor no trae ningun texto de causa.
RESPUESTA_FALLIDO = "Despacho fallido."
RESPUESTA_PROCEDENCIA_RECHAZADA = "Despacho rechazado por procedencia de modelo."

# Respuesta de una orden de genealogia: NADA del contenido sale de la maquina.
RESPUESTA_GENEALOGIA = "cerrado, ver localmente"

# Origen de las ordenes que llegan por Telegram (la columna `origen` es una etiqueta informativa).
ORIGEN_TELEGRAM = "telegram"

# Acuse inmediato al recibir un mensaje por Telegram (corto: el movil lo muestra entero).
ACUSE_RECIBIDO = "recibido, en cola"

# Rol que nunca devuelve contenido (ni a la cola ni al chat).
ROL_SIN_CONTENIDO = "consulta-genealogia"

# Prefijo explicito de rol en el texto: `/rol <id> <resto>` o `/rol@<bot> <id> <resto>`.
_PATRON_ROL = re.compile(r"^\s*/rol(?:@\S+)?\s+(\S+)\s*(.*)$", re.IGNORECASE | re.DOTALL)

# Prefijo OPT-IN del orquestador determinista: `/flujo <pedido>` o `/flujo@<bot> <pedido>`.
# Solo se atiende si `flujo_activo` esta encendido en `config_buzon.json` (apagado por defecto).
_PATRON_FLUJO = re.compile(r"^\s*/flujo(?:@\S+)?\b\s*(.*)$", re.IGNORECASE | re.DOTALL)

# Prefijo OPT-IN del modo consejo: `/consejo <pregunta>` o `/consejo@<bot> <pregunta>`.
# Solo se atiende si `consejo_activo` esta encendido en `config_buzon.json` (apagado por defecto).
_PATRON_CONSEJO = re.compile(r"^\s*/consejo(?:@\S+)?\b\s*(.*)$", re.IGNORECASE | re.DOTALL)


_CONFIG = Path(__file__).resolve().parent / "config_buzon.json"

# Defaults en el codigo: si `config_buzon.json` falta o trae basura, el buzon sigue con estos
# numeros (fail-soft) en vez de arrancar sin topes.
_DEFECTOS = {
    "tope_orden_usd": 0.05,
    "tope_diario_usd": 0.25,
    "flujo_diario": "buzon-{fecha}",
    "max_iteraciones_orden": 60,
    "intervalo_cola_s": 5.0,
    "espera_maxima_orden_s": 600.0,
    "intervalo_monitor_s": 2.0,
    # Respuesta (S2.32): el texto guardado en la cola admite varias partes de Telegram; lo que se
    # envia se parte en trozos de `max_largo_parte` (3900 < 4096, el limite de la Bot API) y como
    # mucho `max_partes_respuesta` partes. `max_largo_respuesta_guardada` es solo el techo de
    # seguridad de lo que se escribe en disco.
    "max_largo_respuesta_guardada": 20000,
    "max_largo_parte": 3900,
    "max_partes_respuesta": 5,
    # Roles del SSOT que el buzon NO despacha (mecanismo S2.32; vacio en S2.40 tras retirar
    # asistente-escritorio).
    "roles_no_despachables": [],
    # Telegram (parte 2): segundos de long polling por consulta, updates por consulta y el
    # interruptor que apaga el polling desde configuracion sin tocar codigo.
    "long_poll_s": 20.0,
    "limite_updates": 10,
    "telegram_activo": True,
    # Orquestador determinista (`/flujo`, ADR-002 punto 7): APAGADO por defecto y activado SOLO
    # por esta clave de configuracion (nunca por variable de entorno). Con `false`, una orden
    # `/flujo` se rechaza con un mensaje claro y NO se despacha nada.
    "flujo_activo": False,
    # Modo consejo (`/consejo`, CONSEJO-INVESTIGACION): APAGADO por defecto, opt-in en config_buzon.json.
    "consejo_activo": False,
}


def _numero(valor, defecto) -> float:
    """Convierte a float un valor de config; `defecto` si no es numerico (no se inventa nada)."""
    try:
        return float(valor)
    except (TypeError, ValueError):
        return float(defecto)


def _lista(valor, defecto) -> list:
    """Lista de textos no vacios de config; `defecto` si no es una lista usable.

    Se usa para `roles_no_despachables`: un valor ausente, vacio o con basura NO relaja la regla
    (se vuelve al default del codigo), para que un error de edicion no deje el buzon despachando
    un rol que hoy no puede autenticarse.
    """
    if isinstance(valor, str):
        valor = [valor]
    if not isinstance(valor, (list, tuple)):
        return list(defecto)
    # Solo cadenas: `str(None)`/`str(False)` serian textos "validos" y relajarian la regla.
    limpios = [item.strip() for item in valor if isinstance(item, str) and item.strip()]
    return limpios if limpios else list(defecto)



def _booleano(valor, defecto) -> bool:
    """Convierte a bool un valor de config (`true`/`1`/`si` y sus negaciones); si no, `defecto`."""
    if isinstance(valor, bool):
        return valor
    if isinstance(valor, str):
        texto = valor.strip().lower()
        if texto in ("1", "true", "si", "sí", "yes", "on"):
            return True
        if texto in ("0", "false", "no", "off"):
            return False
    return bool(defecto)


def cargar_config(ruta=None) -> dict:
    """Parametros del buzon (`config_buzon.json`) con defaults en el codigo, fail-soft.

    Un archivo ausente, ilegible o con un valor no numerico NO rompe el buzon: se usa el default
    del codigo para esa clave. Asi un error de edicion no deja al buzon sin tope de gasto.
    """
    archivo = _CONFIG if ruta is None else Path(ruta)
    try:
        cargado = json.loads(archivo.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        cargado = {}
    datos = cargado if isinstance(cargado, dict) else {}
    config = {}
    for clave, defecto in _DEFECTOS.items():
        if isinstance(defecto, bool):
            config[clave] = _booleano(datos.get(clave, defecto), defecto)
        elif isinstance(defecto, list):
            config[clave] = _lista(datos.get(clave, defecto), defecto)
        elif isinstance(defecto, str):
            valor = datos.get(clave, defecto)
            config[clave] = valor if isinstance(valor, str) and valor else defecto
        else:
            config[clave] = _numero(datos.get(clave, defecto), defecto)
    config["max_iteraciones_orden"] = int(config["max_iteraciones_orden"])
    config["max_largo_respuesta_guardada"] = int(config["max_largo_respuesta_guardada"])
    config["max_largo_parte"] = int(config["max_largo_parte"])
    config["max_partes_respuesta"] = int(config["max_partes_respuesta"])
    config["limite_updates"] = int(config["limite_updates"])
    return config



def flujo_del_dia(config=None, ahora=None) -> str:
    """Nombre del flujo diario (`buzon-<fecha de Lima>`): un flujo por dia, tope por flujo."""
    config = cargar_config() if config is None else config
    plantilla = config["flujo_diario"]
    try:
        return plantilla.format(fecha=buzon_cola.fecha_lima(ahora))
    except (KeyError, IndexError, ValueError):
        # Plantilla invalida en la config: se cae a la del codigo (no se despacha sin flujo).
        return _DEFECTOS["flujo_diario"].format(fecha=buzon_cola.fecha_lima(ahora))


# ------------------------------------------------------------------- lock de proceso unico


def ruta_pid() -> Path:
    """Ruta del archivo de PID (`ECOSISTEMA_BUZON_PID`, o `logs/buzon_ordenes.pid`).

    Resuelta en cada llamada: las pruebas la mandan a `tmp_path` y nunca escriben en `logs/`.
    """
    return Path(os.environ.get(_ENV_PID) or _PID_DEFAULT)


def leer_pid(ruta=None) -> int | None:
    """PID del bucle que dice tener el lock, o None si no hay archivo (o no es un entero)."""
    archivo = Path(ruta) if ruta is not None else ruta_pid()
    try:
        return int(archivo.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return None


def escribir_pid(pid, ruta=None) -> Path:
    """Escribe el PID propio en el archivo de lock (crea la carpeta si hace falta)."""
    archivo = Path(ruta) if ruta is not None else ruta_pid()
    archivo.parent.mkdir(parents=True, exist_ok=True)
    archivo.write_text(str(int(pid)), encoding="utf-8")
    return archivo


def borrar_pid(ruta=None) -> None:
    """Borra el archivo de PID (idempotente: si no existe, nada)."""
    archivo = Path(ruta) if ruta is not None else ruta_pid()
    try:
        archivo.unlink()
    except FileNotFoundError:
        pass


def adquirir_lock(ruta=None) -> dict:
    """Toma el lock de proceso unico. Devuelve `{ok, pid}` (pid = el que lo tiene).

    `presupuesto.pid_vivo` decide si el PID del archivo sigue vivo: si lo esta, NO se arranca
    (`ok=False`) y el llamador sale con rc 3. Un PID muerto (o un archivo corrupto) es un lock
    huerfano de un cierre abrupto y se reemplaza: negarse a arrancar para siempre seria peor.
    Se resuelve `pid_vivo` por atributo de modulo para que la prueba lo inyecte sin tocar procesos.
    """
    archivo = Path(ruta) if ruta is not None else ruta_pid()
    existente = leer_pid(archivo)
    if existente is not None and presupuesto.pid_vivo(existente):
        return {"ok": False, "pid": existente}
    propio = os.getpid()
    escribir_pid(propio, archivo)
    return {"ok": True, "pid": propio}


def liberar_lock(ruta=None) -> None:
    """Suelta el lock SOLO si el PID del archivo es el propio (no borra el de otro proceso)."""
    archivo = Path(ruta) if ruta is not None else ruta_pid()
    if leer_pid(archivo) == os.getpid():
        borrar_pid(archivo)


def _comando_iniciar(
    sin_telegram=False,
    una_pasada=False,
    simulado=False,
    intervalo=None,
) -> list[str]:
    """Lista de argumentos para RELANZAR el bucle (funcion pura: no ejecuta nada).

    `--desacoplado` NUNCA aparece: el hijo es el bucle normal, que adquiere el lock y escribe su
    propio PID. Tenerlo como funcion aparte permite probar `--desacoplado` sin lanzar procesos.
    """
    cmd = [sys.executable, "-m", "src.core.buzon_ordenes", "iniciar"]
    if sin_telegram:
        cmd.append("--sin-telegram")
    if una_pasada:
        cmd.append("--una-pasada")
    if simulado:
        cmd.append("--simulado")
    if intervalo is not None:
        cmd += ["--intervalo", str(intervalo)]
    return cmd


# ------------------------------------------------------------------- hilos de conversacion


def ruta_hilos() -> Path:
    """Ruta del JSON de hilos (`ECOSISTEMA_BUZON_HILOS`, o `logs/buzon_hilos.json`)."""
    return Path(os.environ.get(_ENV_HILOS) or _HILOS_DEFAULT)


def _cargar_hilos(ruta=None) -> dict:
    """Lee el mapeo de hilos desde disco (fail-soft: estructura vacia si falta o esta corrupto)."""
    archivo = Path(ruta) if ruta is not None else ruta_hilos()
    vacio = {"version": 1, "mensajes_bot": {}, "ordenes": {}}
    try:
        datos = json.loads(archivo.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return vacio
    if not isinstance(datos, dict):
        return vacio
    mensajes_bot = datos.get("mensajes_bot")
    ordenes = datos.get("ordenes")
    return {
        "version": 1,
        "mensajes_bot": dict(mensajes_bot) if isinstance(mensajes_bot, dict) else {},
        "ordenes": dict(ordenes) if isinstance(ordenes, dict) else {},
    }


def _orden_clave_num(clave: str) -> int:
    try:
        return int(clave)
    except (TypeError, ValueError):
        return 0


def _guardar_hilos(datos: dict, ruta=None, max_registros: int = MAX_REGISTROS_HILOS) -> None:
    """Guarda el mapeo de hilos acotado a los ultimos `max_registros` registros (escritura atomica)."""
    archivo = Path(ruta) if ruta is not None else ruta_hilos()
    ordenes = dict(datos.get("ordenes") or {})
    if max_registros > 0 and len(ordenes) > max_registros:
        claves_ordenadas = sorted(ordenes.keys(), key=_orden_clave_num)
        conservar = set(claves_ordenadas[-max_registros:])
        ordenes = {k: v for k, v in ordenes.items() if k in conservar}
    conservar_ids = set(ordenes.keys())
    mensajes_bot = {
        str(k): int(v)
        for k, v in (datos.get("mensajes_bot") or {}).items()
        if str(v) in conservar_ids
    }
    payload = {"version": 1, "mensajes_bot": mensajes_bot, "ordenes": ordenes}
    archivo.parent.mkdir(parents=True, exist_ok=True)
    temporal = archivo.with_suffix(archivo.suffix + ".tmp")
    temporal.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    temporal.replace(archivo)


def _sanear_texto_hilo(texto) -> str:
    """Redacta posibles secretos/token antes de persistir el texto de la conversacion local."""
    return redactar_linea(buzon_telegram.redactar_token(str(texto or "")).strip())


def _truncar_texto_hilo(texto, maximo: int) -> str:
    """Recorta `texto` a `maximo` caracteres incluyendo `MARCA_TRUNCADO`."""
    limpio = str(texto or "").strip()
    maximo = int(maximo or 0)
    if maximo > 0 and len(limpio) > maximo:
        corte = max(0, maximo - len(MARCA_TRUNCADO))
        return limpio[:corte] + MARCA_TRUNCADO
    return limpio


def buscar_orden_por_bot_msg(bot_message_id, ruta=None) -> int | None:
    """Id de la orden duena de `bot_message_id`, o None si no esta en el mapeo."""
    if bot_message_id is None or isinstance(bot_message_id, bool):
        return None
    datos = _cargar_hilos(ruta)
    valor = datos["mensajes_bot"].get(str(int(bot_message_id)))
    if valor is None:
        return None
    try:
        return int(valor)
    except (TypeError, ValueError):
        return None


def obtener_orden_hilo(orden_id, ruta=None) -> dict | None:
    """Registro de hilo de `orden_id`, o None si no existe."""
    if orden_id is None:
        return None
    datos = _cargar_hilos(ruta)
    registro = datos["ordenes"].get(str(int(orden_id)))
    return dict(registro) if isinstance(registro, dict) else None


def registrar_orden_hilo(
    orden_id,
    user_message_id=None,
    reply_to_message_id=None,
    parent_orden_id=None,
    texto_usuario="",
    bot_message_ids=None,
    ruta=None,
    max_registros: int = MAX_REGISTROS_HILOS,
) -> None:
    """Registra una orden entrante de Telegram y sus enlaces padre/bot en el archivo de hilos."""
    datos = _cargar_hilos(ruta)
    clave = str(int(orden_id))
    ids_bot = []
    for mid in bot_message_ids or []:
        if mid is not None and not isinstance(mid, bool):
            mid_int = int(mid)
            ids_bot.append(mid_int)
            datos["mensajes_bot"][str(mid_int)] = int(orden_id)
    datos["ordenes"][clave] = {
        "orden_id": int(orden_id),
        "user_message_id": int(user_message_id) if user_message_id is not None else None,
        "reply_to_message_id": (
            int(reply_to_message_id) if reply_to_message_id is not None else None
        ),
        "parent_orden_id": int(parent_orden_id) if parent_orden_id is not None else None,
        "bot_message_ids": ids_bot,
        "texto_usuario": _sanear_texto_hilo(texto_usuario),
        "respuesta_bot": "",
    }
    _guardar_hilos(datos, ruta=ruta, max_registros=max_registros)


def registrar_respuesta_hilo(
    orden_id,
    respuesta_bot=None,
    bot_message_ids=None,
    ruta=None,
    max_registros: int = MAX_REGISTROS_HILOS,
) -> None:
    """Actualiza la respuesta y los `message_id` del bot asociados a `orden_id`."""
    datos = _cargar_hilos(ruta)
    clave = str(int(orden_id))
    registro = datos["ordenes"].get(clave)
    if not isinstance(registro, dict):
        return
    if respuesta_bot is not None:
        registro["respuesta_bot"] = _sanear_texto_hilo(respuesta_bot)
    ids_actuales = list(registro.get("bot_message_ids") or [])
    for mid in bot_message_ids or []:
        if mid is not None and not isinstance(mid, bool):
            mid_int = int(mid)
            if mid_int not in ids_actuales:
                ids_actuales.append(mid_int)
            datos["mensajes_bot"][str(mid_int)] = int(orden_id)
    registro["bot_message_ids"] = ids_actuales
    datos["ordenes"][clave] = registro
    _guardar_hilos(datos, ruta=ruta, max_registros=max_registros)


def construir_contexto_hilo(
    orden_id,
    max_intercambios: int = MAX_INTERCAMBIOS_HILO,
    max_chars_total: int = MAX_CHARS_CONTEXTO_HILO,
    max_chars_mensaje: int = MAX_CHARS_MENSAJE_HILO,
    ruta=None,
) -> str:
    """Reconstruye el contexto previo (hasta `max_intercambios` intercambios) siguiendo padres.

    Devuelve cadena vacia si la orden no existe, no es reply a un mensaje conocido o no tiene
    intercambios previos. Si el texto total supera `max_chars_total`, recorta los intercambios mas
    antiguos primero.
    """
    if orden_id is None or max_intercambios <= 0 or max_chars_total <= 0:
        return ""
    datos = _cargar_hilos(ruta)
    ordenes = datos["ordenes"]
    actual = ordenes.get(str(int(orden_id)))
    if not isinstance(actual, dict):
        return ""
    padre_id = actual.get("parent_orden_id")
    if padre_id is None:
        return ""

    intercambios = []
    visitados = {int(orden_id)}
    while padre_id is not None and len(intercambios) < max_intercambios:
        try:
            pid = int(padre_id)
        except (TypeError, ValueError):
            break
        if pid in visitados:
            break
        visitados.add(pid)
        reg = ordenes.get(str(pid))
        if not isinstance(reg, dict):
            break
        usuario = _truncar_texto_hilo(reg.get("texto_usuario") or "", max_chars_mensaje)
        bot = _truncar_texto_hilo(reg.get("respuesta_bot") or "", max_chars_mensaje)
        if usuario or bot:
            intercambios.append((usuario, bot))
        padre_id = reg.get("parent_orden_id")

    if not intercambios:
        return ""
    intercambios.reverse()

    def _formatear(lista):
        bloques = [ENCABEZADO_CONTEXTO_HILO]
        for idx, (usuario, bot) in enumerate(lista, 1):
            lineas = [f"[{idx}]"]
            if usuario:
                lineas.append(f"Jeremy: {usuario}")
            if bot:
                lineas.append(f"Bot: {bot}")
            bloques.append("\n".join(lineas))
        return "\n".join(bloques)

    texto = _formatear(intercambios)
    while len(intercambios) > 1 and len(texto) > max_chars_total:
        intercambios.pop(0)
        texto = _formatear(intercambios)
    if len(texto) > max_chars_total:
        texto = _truncar_texto_hilo(texto, max_chars_total)
    return texto


def _anteponer_contexto_hilo(orden_id, texto: str, ruta=None) -> str:
    """Antepone el bloque de contexto previo a la tarea si la orden pertenece a un hilo."""
    contexto = construir_contexto_hilo(orden_id, ruta=ruta)
    if not contexto:
        return texto
    return f"{contexto}\n\nMensaje actual de Jeremy:\n{texto}"


# ------------------------------------------------------------------------------ rol y texto


def _rol_de_orden(orden, enrutar_fn=None) -> dict:
    """Resuelve `{rol, metodo, motivo, ranking, texto}` para una orden (sin despachar nada).

    Orden de precedencia (deliberado: lo explicito manda sobre lo inferido):
    1. `rol` de la propia orden (lo pone `encolar --rol`; en Telegram sera `/rol <id>`).
    2. Prefijo en el texto: `/rol <id> <resto>` (o `/rol@<bot> <id> <resto>`), que ademas RECORTA el
       prefijo para que el hijo no reciba la orden de enrutamiento como parte de la tarea.
    3. `enrutar(texto)` (SSOT semantico). Si devuelve `metodo == "fallback"`, el rol es el
       `rol_fallback` del SSOT (arquitecto-ecosistema): S2.32 lo DESPACHA igual, marcando la
       respuesta, porque Jeremy pidio que una consulta abierta no se quede sin atender; el
       llamador decide con `decision["metodo"]` si marca la orden como fallback.
    """
    enrutar_fn = enrutar if enrutar_fn is None else enrutar_fn
    texto = orden.get("texto") or ""
    if orden.get("rol"):
        return {
            "rol": normalizar_rol(orden["rol"]),
            "metodo": "explicito",
            "motivo": "rol de la orden",
            "ranking": [],
            "texto": texto,
        }
    coincidencia = _PATRON_ROL.match(texto)
    if coincidencia:
        return {
            "rol": normalizar_rol(coincidencia.group(1)),
            "metodo": "explicito",
            "motivo": "prefijo /rol",
            "ranking": [],
            "texto": (coincidencia.group(2) or "").strip(),
        }
    decision = enrutar_fn(texto)
    return {
        "rol": decision.rol,
        "metodo": decision.metodo,
        "motivo": decision.motivo,
        "ranking": list(decision.ranking),
        "texto": texto,
    }


def _texto_respuesta(texto, maximo) -> str:
    """Respuesta apta para la cola: redactada y truncada a `maximo` caracteres EN TOTAL.

    La marca de truncado cuenta dentro del limite (no lo desborda), para que el tope de guardado
    sea un techo real de lo que se escribe en disco.
    """
    limpio = redactar_linea((texto or "").strip())
    maximo = int(maximo or 0)
    if maximo > 0 and len(limpio) > maximo:
        corte = max(0, maximo - len(MARCA_TRUNCADO))
        limpio = limpio[:corte] + MARCA_TRUNCADO
    return limpio


def _respuesta_fallback(decision) -> str:
    """Pide el rol mostrando el top-3 del ranking (sin repetir el texto completo de la orden)."""
    opciones = ", ".join(rol for rol, _puntaje in decision["ranking"][:3]) or "sin candidatos"
    return (
        "No se pudo inferir el rol con seguridad (fail-closed): no se despacho nada. "
        f"Repite la orden indicando el rol, p.ej. '/rol documentador <texto>'. Candidatos: {opciones}."
    )


def _marcar_fallback(texto, rol, por_fallback, maximo=0) -> str:
    """Encabeza la respuesta con la marca de fallback cuando la orden se atendio por respaldo.

    Con `maximo` > 0 el resultado (marca incluida) nunca supera ese techo: se acorta el TEXTO,
    no la marca.
    """
    if not por_fallback:
        return texto
    marca = PREFIJO_FALLBACK.format(rol=rol)
    if not texto:
        return marca[:maximo] if maximo > 0 else marca
    maximo = int(maximo or 0)
    if maximo > 0 and len(marca) + 1 + len(texto) > maximo:
        disponible = maximo - len(marca) - 1
        if disponible <= 0:
            return marca[:maximo]
        texto = _texto_respuesta(texto, disponible)
    return f"{marca} {texto}" if texto else marca


def _respuesta_rol_no_despachable(rol, decision, por_fallback) -> str:
    """Explica por que no se despacha un rol de la lista `roles_no_despachables`."""
    if por_fallback:
        return (
            f"El rol de respaldo '{rol}' no se despacha por el buzon (su autenticacion no esta "
            f"disponible): no se despacho nada. {_respuesta_fallback(decision)}"
        )
    return (
        f"El rol '{rol}' no se despacha por el buzon (su autenticacion no esta disponible): no se "
        "despacho nada. Indica otro rol, p.ej. '/rol documentador <texto>'."
    )


def _respuesta_orden(rol, texto, config) -> str:
    """Respuesta que se guarda para una orden cerrada: genealogia NO devuelve contenido."""
    if rol == ROL_SIN_CONTENIDO:
        return RESPUESTA_GENEALOGIA
    return _texto_respuesta(texto, config["max_largo_respuesta_guardada"])


def _respuesta_detenido(rol, estado_monitor, monitor, config) -> str:
    """Respuesta legible para despachos detenidos por tiempo, iteraciones o tope, sin texto de genealogia."""
    if estado_monitor == "detenido_por_tiempo":
        motivo = "tiempo"
    elif estado_monitor == "detenido_por_iteraciones":
        motivo = "iteraciones"
    else:
        motivo = "tope"
    parcial = monitor.get("parcial")
    if rol == ROL_SIN_CONTENIDO:
        iters = parcial.get("iteraciones") if isinstance(parcial, dict) else None
        datos_seguros = {"iteraciones": iters} if isinstance(iters, int) else None
        return formatear_parcial(
            estado_monitor,
            datos_seguros,
            incluir_texto=False,
            max_largo=config["max_largo_respuesta_guardada"],
        )
    if isinstance(parcial, dict):
        return formatear_parcial(
            estado_monitor,
            parcial,
            incluir_texto=True,
            max_largo=config["max_largo_respuesta_guardada"],
        )
    resp = str(monitor.get("respuesta") or "").strip()
    if resp:
        if "INCOMPLETO:" not in resp:
            resp = f"INCOMPLETO: cortado por {motivo}\n{resp}"
        return _texto_respuesta(resp, config["max_largo_respuesta_guardada"])
    return f"INCOMPLETO: cortado por {motivo}."


def _respuesta_barrera(monitor) -> str:
    """Mensaje fijo cuando la barrera F2 detuvo el despacho (sin comando ni texto del hijo)."""
    barrera = monitor.get("barrera") if isinstance(monitor.get("barrera"), dict) else {}
    regla = str(barrera.get("regla") or monitor.get("regla") or "regla").strip() or "regla"
    return f"Bloqueado por la barrera F2 ({regla}). Requiere autorización de Nexo/Jeremy."


def _respuesta_fallo(rol, monitor, config) -> str:
    """Respuesta de una orden cuyo despacho FALLO: la causa REAL, redactada y truncada.

    La causa la escribe el monitor (`respuesta` = texto final del hijo, p. ej. el rechazo del
    proveedor; `motivo` como respaldo). Sin texto de causa se devuelve `RESPUESTA_FALLIDO` (o
    `RESPUESTA_PROCEDENCIA_RECHAZADA` si fue `procedencia_rechazada`): una orden fallida NUNCA se
    reporta como "sigue en curso". Para el rol de genealogia no se copia texto del hijo (misma
    regla que `_respuesta_orden`).
    """
    if rol == ROL_SIN_CONTENIDO:
        return RESPUESTA_FALLIDO
    causa = monitor.get("respuesta") or monitor.get("motivo") or ""
    if not causa and monitor.get("estado") == "procedencia_rechazada":
        return RESPUESTA_PROCEDENCIA_RECHAZADA
    return _texto_respuesta(causa, config["max_largo_respuesta_guardada"]) or RESPUESTA_FALLIDO


def _texto_completo(salida, monitor) -> str:
    """Texto final COMPLETO del hijo (su `out.json`), sin el recorte de 1200 del monitor compacto.

    El monitor acota su `respuesta` para que la linea JSON sea barata; aqui se lee el MISMO origen
    (ultimo `run_result.text`, respaldo `done.text`) sin ese recorte, que es lo que Jeremy pide ver
    por Telegram (S2.32). Si el archivo no existe, no se puede leer o no trae texto, se usa lo que
    trajo el monitor: obtener el texto completo NUNCA hace fallar el cierre de la orden.
    """
    if salida:
        try:
            completo = texto_final(salida)
        except Exception as exc:  # noqa: BLE001  leer la salida no puede tumbar el buzon
            logger.warning(f"Buzon: no se pudo leer el texto completo ({type(exc).__name__})")
            completo = None
        if completo:
            return completo
    return monitor.get("respuesta") or ""




def _esperar_orden(salida, clave, resultado, config, monitorear) -> dict:
    """Espera acotada del despacho (monitor compacto) o, si no hay salida, el propio resultado.

    Con `detach=True` el despacho devuelve `salida` (log JSONL del hijo) y `clave` (ledger): esos dos
    son los que necesita `monitorizar_compacto`. Un resultado sin ellos (un doble de prueba o un hijo
    que cerro dentro de la ventana) se interpreta tal cual, sin inventar un cierre.
    """
    if salida and clave:
        if monitorear is monitorizar_compacto:
            return monitorear(
                salida,
                max_espera=config["espera_maxima_orden_s"],
                intervalo=config["intervalo_monitor_s"],
                clave=clave,
                continuar_cascada=False,
            )
        return monitorear(
            salida,
            max_espera=config["espera_maxima_orden_s"],
            intervalo=config["intervalo_monitor_s"],
            clave=clave,
        )
    cierre_estado = (resultado.get("cierre") or {}).get("estado")
    estado = resultado.get("estado") or cierre_estado
    completado = bool(resultado.get("completado")) and estado not in (
        "procedencia_rechazada",
        "detenido_por_barrera",
    )
    if not estado:
        estado = "completado" if completado else "en_curso"
    respuesta = (
        ""
        if estado in ("procedencia_rechazada", "detenido_por_barrera")
        else (resultado.get("respuesta") or resultado.get("stdout") or "")
    )
    resp_mon = {
        "completado": completado,
        "estado": estado,
        "costo_usd": float(resultado.get("costo_usd") or 0.0),
        "respuesta": respuesta,
    }
    if isinstance((resultado.get("cierre") or {}).get("barrera"), dict):
        resp_mon["barrera"] = resultado["cierre"]["barrera"]
    elif isinstance(resultado.get("barrera"), dict):
        resp_mon["barrera"] = resultado["barrera"]
    return resp_mon


def _continuar_cascada_orden(salida, monitor, *, despachar) -> dict | None:
    """Si la orden detached fallo por causa reintentable, devuelve el siguiente despacho."""
    cascada_mon = monitor.get("cascada_continuada") or monitor.get("nuevo_despacho")
    if isinstance(cascada_mon, dict) and (
        cascada_mon.get("salida") or cascada_mon.get("completado")
    ):
        return dict(cascada_mon)
    if not salida:
        return None
    ruta = Path(str(salida))
    if not ruta.is_file():
        relativa = _ROOT / ruta
        if relativa.is_file():
            ruta = relativa
        else:
            return None
    from src.core.bolsas_motores import (
        cargar_contexto_cascada,
        continuar_cascada_detached,
    )

    if cargar_contexto_cascada(ruta) is None:
        return None
    lanzar_cont = None if despachar is lanzar_agente_rol else despachar
    cierre_arg = monitor.get("cierre") if isinstance(monitor.get("cierre"), dict) else None
    try:
        cont = continuar_cascada_detached(
            ruta,
            cierre=cierre_arg,
            lanzar_fn=lanzar_cont,
        )
    except Exception as exc:  # noqa: BLE001 - error de continuacion no puede tumbar el buzon
        logger.warning(f"Buzon: error al continuar cascada detached ({type(exc).__name__})")
        return None
    if cont.get("continuado") and isinstance(cont.get("nuevo_despacho"), dict):
        return dict(cont["nuevo_despacho"])
    return None


_MAX_SALTOS_CASCADA_BUZON = 6


def _pedido_flujo(orden) -> str | None:
    """Pedido de una orden `/flujo ...` (None si la orden NO usa ese prefijo explicito)."""
    coincidencia = _PATRON_FLUJO.match(orden.get("texto") or "")
    if not coincidencia:
        return None
    return (coincidencia.group(1) or "").strip()


def _procesar_orden_flujo(
    orden,
    pedido,
    *,
    config,
    ejecutar_flujo=None,
    ahora=None,
):
    """Atiende una orden `/flujo` con el orquestador determinista (OPT-IN, apagado por defecto).

    Frenos que se mantienen igual que en la via directa: tope diario del buzon y tope por orden
    (el flujo ademas trae sus propios topes: 5 pasos, 8 despachos y US$0.10). Si `flujo_activo`
    esta apagado, la orden se BLOQUEA con un mensaje claro: nunca se despacha el texto crudo.
    """
    orden_id = int(orden["id"])
    if not config.get("flujo_activo", False):
        logger.warning(f"Buzon: orden {orden_id} pide /flujo con el flujo desactivado")
        return buzon_cola.cerrar(
            orden_id,
            buzon_cola.BLOQUEADA,
            detalle=DETALLE_FLUJO_DESACTIVADO,
            respuesta=(
                "El orquestador de flujos esta desactivado (config_buzon.json: "
                'flujo_activo=false). No se despacho nada. Actívalo con "flujo_activo": true.'
            ),
            ahora=ahora,
        )
    if not pedido:
        return buzon_cola.cerrar(
            orden_id,
            buzon_cola.BLOQUEADA,
            detalle=DETALLE_FLUJO_DESACTIVADO,
            respuesta="La orden /flujo no trae pedido: escribe '/flujo <pedido>'. No se despacho.",
            ahora=ahora,
        )
    gasto = buzon_cola.gasto_del_dia(ahora=ahora)
    if gasto >= config["tope_diario_usd"]:
        logger.warning(f"Buzon: orden {orden_id} bloqueada por tope diario (US$ {gasto:.4f})")
        return buzon_cola.cerrar(
            orden_id,
            buzon_cola.BLOQUEADA,
            detalle=DETALLE_TOPE_DIARIO,
            respuesta=(
                f"Tope diario del buzon alcanzado (US$ {gasto:.2f} de "
                f"US$ {config['tope_diario_usd']:.2f}): no se despacho nada."
            ),
            ahora=ahora,
        )
    if ejecutar_flujo is None:
        # Import perezoso: la via directa del buzon NO carga el orquestador.
        from src.core.flujo import TOPE_USD_FLUJO
        from src.core.flujo import ejecutar as ejecutar_flujo

        tope = min(TOPE_USD_FLUJO, float(config["tope_orden_usd"]))
    else:
        tope = float(config["tope_orden_usd"])
    try:
        estado = ejecutar_flujo(pedido, tope_usd_total=tope)
    except Exception as exc:  # noqa: BLE001 - un flujo roto no puede tumbar el buzon
        logger.error(f"Buzon: el flujo de la orden {orden_id} fallo ({type(exc).__name__})")
        return buzon_cola.cerrar(
            orden_id,
            buzon_cola.ERROR,
            detalle=f"flujo_fallo:{type(exc).__name__}",
            respuesta="El orquestador de flujos fallo; revisa el log del ecosistema.",
            ahora=ahora,
        )
    texto = getattr(estado, "estado", "") or "error"
    costo = float(getattr(estado, "costo_usd", 0.0) or 0.0)
    detalle = f"{DETALLE_FLUJO}:{texto}"
    respuesta = _texto_respuesta(_informe_flujo(estado), config["max_largo_respuesta_guardada"])
    if texto == "completado":
        return buzon_cola.cerrar(
            orden_id,
            buzon_cola.CERRADA,
            detalle=detalle,
            respuesta=respuesta,
            costo_usd=costo,
            ahora=ahora,
        )
    return buzon_cola.cerrar(
        orden_id,
        buzon_cola.ERROR,
        detalle=detalle,
        respuesta=respuesta,
        costo_usd=costo,
        ahora=ahora,
    )


def _informe_flujo(estado) -> str:
    """Informe legible del flujo (delegado en `flujo.texto_informe`, con respaldo defensivo)."""
    try:
        from src.core.flujo import texto_informe

        return texto_informe(estado)
    except Exception:  # noqa: BLE001 - el informe nunca puede tumbar el cierre de la orden
        return f"flujo {getattr(estado, 'flujo_id', '?')}: {getattr(estado, 'estado', 'error')}"


def _pregunta_consejo(orden) -> str | None:
    """Pregunta de una orden `/consejo ...` (None si la orden NO usa ese prefijo explicito)."""
    coincidencia = _PATRON_CONSEJO.match(orden.get("texto") or "")
    if not coincidencia:
        return None
    return (coincidencia.group(1) or "").strip()


def _procesar_orden_consejo(
    orden,
    pregunta,
    *,
    config,
    ejecutar_consejo_fn=None,
    ahora=None,
):
    """Atiende una orden `/consejo` en modo consejo (OPT-IN, apagado por defecto)."""
    orden_id = int(orden["id"])
    if not config.get("consejo_activo", False):
        logger.warning(f"Buzon: orden {orden_id} pide /consejo con el consejo desactivado")
        return buzon_cola.cerrar(
            orden_id,
            buzon_cola.BLOQUEADA,
            detalle=DETALLE_CONSEJO_DESACTIVADO,
            respuesta=(
                "El modo consejo esta desactivado (config_buzon.json: "
                'consejo_activo=false). No se ejecuto nada. Activalo con "consejo_activo": true.'
            ),
            ahora=ahora,
        )
    if not pregunta:
        return buzon_cola.cerrar(
            orden_id,
            buzon_cola.BLOQUEADA,
            detalle=DETALLE_CONSEJO_DESACTIVADO,
            respuesta="La orden /consejo no trae pregunta: escribe '/consejo <pregunta>'.",
            ahora=ahora,
        )
    gasto = buzon_cola.gasto_del_dia(ahora=ahora)
    if gasto >= config["tope_diario_usd"]:
        logger.warning(f"Buzon: orden {orden_id} bloqueada por tope diario (US$ {gasto:.4f})")
        return buzon_cola.cerrar(
            orden_id,
            buzon_cola.BLOQUEADA,
            detalle=DETALLE_TOPE_DIARIO,
            respuesta=(
                f"Tope diario del buzon alcanzado (US$ {gasto:.2f} de "
                f"US$ {config['tope_diario_usd']:.2f}): no se ejecuto nada."
            ),
            ahora=ahora,
        )
    from src.core.consejo_investigacion import TOPE_USD_CONSEJO, formatear_informe

    tope = min(TOPE_USD_CONSEJO, float(config["tope_orden_usd"]))
    if ejecutar_consejo_fn is None:
        from src.core.consejo_investigacion import (
            ejecutar_consejo as ejecutar_consejo_fn,
        )

    try:
        resultado = ejecutar_consejo_fn(pregunta, tope_usd=tope)
    except Exception as exc:  # noqa: BLE001 - un consejo roto no puede tumbar el buzon
        logger.error(f"Buzon: el consejo de la orden {orden_id} fallo ({type(exc).__name__})")
        return buzon_cola.cerrar(
            orden_id,
            buzon_cola.ERROR,
            detalle=f"consejo_fallo:{type(exc).__name__}",
            respuesta="El modo consejo fallo; revisa el log del ecosistema.",
            ahora=ahora,
        )
    estado = str(resultado.get("estado") or "error")
    costo = float(resultado.get("costo_usd") or 0.0)
    respuesta = _texto_respuesta(formatear_informe(resultado), config["max_largo_respuesta_guardada"])
    estado_cola = buzon_cola.CERRADA if estado in ("completado", "parcial") else buzon_cola.ERROR
    return buzon_cola.cerrar(
        orden_id,
        estado_cola,
        detalle=f"{DETALLE_CONSEJO}:{estado}",
        respuesta=respuesta,
        costo_usd=costo,
        ahora=ahora,
    )


def _procesar_orden(
    orden,
    config=None,
    despachar=None,
    monitorear=None,
    enrutar_fn=None,
    ahora=None,
    ejecutar_flujo=None,
    ejecutar_consejo=None,
):
    """Atiende UNA orden ya tomada de la cola y devuelve su fila cerrada.

    Orden de comprobaciones (fail-closed; ninguna gasta dinero antes de decidir):
    0. Prefijo `/flujo` (o `/flujo@bot`): la orden se atiende con el orquestador determinista
       (`src/core/flujo.py`) SOLO si `flujo_activo` esta encendido en la configuracion; si esta
       apagado se bloquea con un mensaje claro y no se despacha nada. Cualquier otra orden sigue
       la via directa de siempre (pasos 1-4).
    1. Rol: explicito o `enrutar`. Si el enrutamiento cae en `fallback`, se despacha al rol de
       respaldo del SSOT (`arquitecto-ecosistema`) marcando la orden (S2.32): Jeremy pidio que una
       consulta abierta no se quede sin atender. Un rol de `roles_no_despachables` no se lanza.
    2. Tope diario: si el gasto del dia ya alcanzo `tope_diario_usd`, `bloqueada` (`tope_diario`) y
       no se despacha. El tope por orden viaja como `tope_usd` y el diario como `tope_flujo_usd` del
       flujo del dia: el mecanismo de topes que ya existe hace de segundo seguro.
    3. Despacho por `lanzar_agente_rol` (unico destino posible; nunca shell).
    4. Espera acotada y cierre con el costo REAL que reporta el monitor. Un estado terminal de fallo
       (`fallido`, `procedencia_rechazada`) cierra como `error` con esa causa real (S2.30b). Solo si
       la espera vence con el despacho aun en curso la orden queda `error`/`sin_cierre_en_espera`: el
       cierre real sigue en el ledger y no se inventa.

    La respuesta de una orden cerrada es el texto COMPLETO del hijo (su `out.json`), no el recorte
    de 1200 del monitor (S2.32); el truncado de seguridad queda en `max_largo_respuesta_guardada`.

    `despachar`, `monitorear` y `enrutar_fn` son inyectables: las pruebas los sustituyen por dobles
    (cero red, cero procesos, cero gasto).
    """
    config = cargar_config() if config is None else config
    despachar = lanzar_agente_rol if despachar is None else despachar
    monitorear = monitorizar_compacto if monitorear is None else monitorear
    orden_id = int(orden["id"])

    # OPT-IN del orquestador determinista: SOLO las ordenes que empiezan por `/flujo`. Cualquier
    # otra orden sigue exactamente la via directa de siempre (mismo rol, mismo despacho).
    pedido_flujo = _pedido_flujo(orden)
    if pedido_flujo is not None:
        return _procesar_orden_flujo(
            orden,
            pedido_flujo,
            config=config,
            ejecutar_flujo=ejecutar_flujo,
            ahora=ahora,
        )

    pregunta_consejo = _pregunta_consejo(orden)
    if pregunta_consejo is not None:
        return _procesar_orden_consejo(
            orden,
            pregunta_consejo,
            config=config,
            ejecutar_consejo_fn=ejecutar_consejo,
            ahora=ahora,
        )

    decision = _rol_de_orden(orden, enrutar_fn=enrutar_fn)
    por_fallback = decision["metodo"] == METODO_FALLBACK
    rol = decision["rol"]
    if por_fallback:
        logger.info(
            f"Buzon: orden {orden_id} asignada por fallback a '{rol}' ({decision['motivo']})"
        )
    if rol in config["roles_no_despachables"]:
        logger.warning(f"Buzon: orden {orden_id} resuelta al rol no despachable '{rol}'")
        return buzon_cola.cerrar(
            orden_id,
            buzon_cola.BLOQUEADA,
            detalle=DETALLE_FALLBACK if por_fallback else DETALLE_ROL_NO_DESPACHABLE,
            respuesta=_marcar_fallback(
                _respuesta_rol_no_despachable(rol, decision, por_fallback),
                rol,
                por_fallback,
                config["max_largo_respuesta_guardada"],
            ),
            ahora=ahora,
        )

    gasto = buzon_cola.gasto_del_dia(ahora=ahora)
    if gasto >= config["tope_diario_usd"]:
        logger.warning(f"Buzon: orden {orden_id} bloqueada por tope diario (US$ {gasto:.4f})")
        return buzon_cola.cerrar(
            orden_id,
            buzon_cola.BLOQUEADA,
            detalle=DETALLE_TOPE_DIARIO,
            respuesta=(
                f"Tope diario del buzon alcanzado (US$ {gasto:.2f} de "
                f"US$ {config['tope_diario_usd']:.2f}): no se despacho nada."
            ),
            ahora=ahora,
        )

    tarea = _anteponer_contexto_hilo(orden_id, decision["texto"])
    flujo = flujo_del_dia(config, ahora=ahora)
    try:
        resultado = despachar(
            rol,
            tarea,
            detach=True,
            espera=0,
            tope_usd=config["tope_orden_usd"],
            flujo=flujo,
            tope_flujo_usd=config["tope_diario_usd"],
            max_iteraciones=config["max_iteraciones_orden"],
        )
    except RolDesconocidoError:
        return buzon_cola.cerrar(
            orden_id,
            buzon_cola.ERROR,
            detalle=DETALLE_ROL_DESCONOCIDO,
            respuesta="El rol no esta registrado en el SSOT: no se despacho nada.",
            ahora=ahora,
        )
    except DelegacionBloqueadaError:
        return buzon_cola.cerrar(
            orden_id,
            buzon_cola.ERROR,
            detalle=DETALLE_PROFUNDIDAD,
            respuesta="Profundidad de delegacion no permitida: no se despacho nada.",
            ahora=ahora,
        )
    except Exception as exc:  # noqa: BLE001  un fallo del despacho no puede tumbar el bucle
        logger.error(f"Buzon: fallo al despachar la orden {orden_id}: {type(exc).__name__}")
        return buzon_cola.cerrar(
            orden_id,
            buzon_cola.ERROR,
            detalle=f"despacho_fallo:{type(exc).__name__}",
            respuesta="Fallo al despachar la orden; revisa el log del ecosistema.",
            ahora=ahora,
        )

    resultado = resultado if isinstance(resultado, dict) else {}
    if resultado.get("bloqueado_por_presupuesto"):
        return buzon_cola.cerrar(
            orden_id,
            buzon_cola.BLOQUEADA,
            detalle=DETALLE_TOPE_FLUJO,
            respuesta="Tope del flujo diario alcanzado: no se lanzo el despacho.",
            ahora=ahora,
        )
    if resultado.get("omitido"):
        return buzon_cola.cerrar(
            orden_id,
            buzon_cola.BLOQUEADA,
            detalle=DETALLE_OMITIDO,
            respuesta="Despacho omitido por idempotencia del ledger: no se lanzo ningun proceso.",
            ahora=ahora,
        )

    pid = resultado.get("pid")
    salida = resultado.get("salida")
    clave = resultado.get("clave")
    if pid is not None or salida is not None:
        buzon_cola.actualizar_en_curso(orden_id, pid=pid, salida=salida, ahora=ahora)
    costo = 0.0
    salidas_vistas: set[str] = set()
    saltos = 0
    while True:
        if salida is not None:
            salidas_vistas.add(str(salida))
        monitor = _esperar_orden(salida, clave, resultado, config, monitorear)
        costo += float(monitor.get("costo_usd") or 0.0)
        estado_monitor = str(monitor.get("estado") or "")
        if monitor.get("completado") and estado_monitor not in (
            "procedencia_rechazada",
            "detenido_por_barrera",
        ):
            texto = _texto_completo(salida or monitor.get("salida"), monitor)
            return buzon_cola.cerrar(
                orden_id,
                buzon_cola.CERRADA,
                detalle=DETALLE_FALLBACK_ASIGNADO if por_fallback else None,
                respuesta=_marcar_fallback(
                    _respuesta_orden(rol, texto, config),
                    rol,
                    por_fallback,
                    config["max_largo_respuesta_guardada"],
                ),
                costo_usd=costo,
                pid=pid,
                salida=salida,
                ahora=ahora,
            )

        if (
            saltos < _MAX_SALTOS_CASCADA_BUZON
            and estado_monitor
            not in (
                "en_curso",
                "sin_salida",
                "procedencia_rechazada",
                "detenido_por_barrera",
                "detenido_por_tope",
                "detenido_por_iteraciones",
                "detenido_por_tiempo",
            )
        ):
            nuevo = _continuar_cascada_orden(salida, monitor, despachar=despachar)
            if isinstance(nuevo, dict):
                nueva_salida = nuevo.get("salida")
                nuevo_pid = nuevo.get("pid")
                nueva_clave = nuevo.get("clave")
                if nueva_salida is None or str(nueva_salida) not in salidas_vistas:
                    saltos += 1
                    pid = nuevo_pid if nuevo_pid is not None else pid
                    salida = nueva_salida
                    clave = nueva_clave
                    resultado = nuevo
                    buzon_cola.actualizar_en_curso(
                        orden_id,
                        pid=pid,
                        salida=salida,
                        detalle=DETALLE_CASCADA_EN_CURSO,
                        costo_usd=costo,
                        ahora=ahora,
                    )
                    logger.info(
                        f"Buzon: orden {orden_id} continua cascada detached "
                        f"(salto={saltos}, pid={pid}, salida={salida})"
                    )
                    continue
        break
    if estado_monitor in ("detenido_por_tope", "detenido_por_iteraciones", "detenido_por_tiempo"):
        return buzon_cola.cerrar(
            orden_id,
            buzon_cola.ERROR,
            detalle=estado_monitor,
            respuesta=_marcar_fallback(
                _respuesta_detenido(rol, estado_monitor, monitor, config),
                rol,
                por_fallback,
                config["max_largo_respuesta_guardada"],
            ),
            costo_usd=costo,
            pid=pid,
            salida=salida,
            ahora=ahora,
        )
    if estado_monitor == "detenido_por_barrera":
        logger.warning(f"Buzon: orden {orden_id} detenida por barrera F2")
        return buzon_cola.cerrar(
            orden_id,
            buzon_cola.ERROR,
            detalle="detenido_por_barrera",
            respuesta=_marcar_fallback(
                _respuesta_barrera(monitor),
                rol,
                por_fallback,
                config["max_largo_respuesta_guardada"],
            ),
            costo_usd=costo,
            pid=pid,
            salida=salida,
            ahora=ahora,
        )
    if estado_monitor in ESTADOS_FALLIDOS:
        # S2.30b: un estado terminal de fallo NO es "sigue en curso". Se cierra como error con la
        # causa real que trae el monitor (redactada y truncada por `_respuesta_fallo`).
        logger.warning(f"Buzon: orden {orden_id} fallida ({estado_monitor})")
        return buzon_cola.cerrar(
            orden_id,
            buzon_cola.ERROR,
            detalle=estado_monitor,
            respuesta=_marcar_fallback(
                _respuesta_fallo(rol, monitor, config),
                rol,
                por_fallback,
                config["max_largo_respuesta_guardada"],
            ),
            costo_usd=costo,
            pid=pid,
            salida=salida,
            ahora=ahora,
        )
    logger.warning(f"Buzon: orden {orden_id} sin cierre dentro de la espera ({estado_monitor})")
    return buzon_cola.cerrar(
        orden_id,
        buzon_cola.ERROR,
        detalle=DETALLE_SIN_CIERRE,
        respuesta=_marcar_fallback(
            "La orden sigue en curso; el cierre real queda en el ledger.",
            rol,
            por_fallback,
            config["max_largo_respuesta_guardada"],
        ),
        costo_usd=costo,
        pid=pid,
        salida=salida,
        ahora=ahora,
    )


# ------------------------------------------------------------------- Telegram: entrada y avisos


def _telegram_activo(args, config) -> bool:
    """True si toca sondear Telegram: ni `--sin-telegram` ni `telegram_activo=false` en la config."""
    return bool(config["telegram_activo"]) and not bool(getattr(args, "sin_telegram", False))


def _pasada_telegram(
    offset=None,
    config=None,
    obtener=None,
    enviar_fn=None,
    desde=None,
    ahora=None,
) -> dict:
    """Una vuelta de long polling: leer, filtrar por allowlist, encolar y acusar.

    Devuelve `{ok, encoladas, offset}`. Reglas (fail-closed en todas):

    - **Idempotencia**: la clave es `tg:<update_id>` y `buzon_cola` la hace UNICA, asi que el mismo
      mensaje no se encola dos veces. Si `creada` es `False` NO se re-procesa y **tampoco se repite
      el acuse** (el dueno del chat ya lo recibio la primera vez).
    - **Acuse corto** al encolar de verdad («recibido, en cola»): confirma la recepcion sin gastar.
    - **`offset` = mayor `update_id` + 1**, recalculado en cada vuelta sobre TODOS los updates
      recibidos (tambien los de chats ajenos, que si no se volverian a pedir para siempre).
    - **`ok=False`** (red/HTTP/token) no mata el bucle: se devuelve el `offset` sin tocar y el
      llamador espera `intervalo_cola_s` antes de reintentar.
    - `desde` es el epoch del arranque: descarta ademas cualquier mensaje anterior (respaldo del
      descarte de backlog cuando `getUpdates` no pudo decir cual era el ultimo update).
    """
    config = cargar_config() if config is None else config
    obtener = buzon_telegram.obtener_updates if obtener is None else obtener
    updates, ok = obtener(
        offset=offset,
        timeout=config["long_poll_s"],
        limite=config["limite_updates"],
    )

    siguiente = offset
    if updates:
        ids = [
            int(update["update_id"])
            for update in updates
            if isinstance(update, dict) and update.get("update_id") is not None
        ]
        if ids:
            siguiente = max(ids) + 1
    if not ok:
        return {"ok": False, "encoladas": 0, "offset": siguiente}

    encoladas = 0
    for mensaje in buzon_telegram.mensajes_nuevos(updates, buzon_telegram.chat_id(), desde_ts=desde):
        resultado = buzon_cola.encolar(
            origen=ORIGEN_TELEGRAM,
            texto=mensaje["texto"],
            clave=f"tg:{mensaje['update_id']}",
            update_id=mensaje["update_id"],
            chat_id=mensaje["chat_id"],
            ahora=ahora,
        )
        if not resultado.get("creada"):
            logger.info(f"Buzon: update {mensaje['update_id']} ya estaba en la cola; sin acuse")
            continue
        encoladas += 1
        user_msg_id = mensaje.get("message_id")
        reply_to_id = mensaje.get("reply_to_message_id")
        parent_orden_id = (
            buscar_orden_por_bot_msg(reply_to_id) if reply_to_id is not None else None
        )
        _ok_acuse, acuse_msg_id = buzon_telegram.enviar_con_id(
            ACUSE_RECIBIDO,
            enviar_fn=enviar_fn,
            reply_to_message_id=user_msg_id,
        )
        orden = resultado.get("orden") or {}
        if orden.get("id") is not None:
            registrar_orden_hilo(
                orden["id"],
                user_message_id=user_msg_id,
                reply_to_message_id=reply_to_id,
                parent_orden_id=parent_orden_id,
                texto_usuario=mensaje["texto"],
                bot_message_ids=[acuse_msg_id] if acuse_msg_id is not None else None,
            )
    return {"ok": True, "encoladas": encoladas, "offset": siguiente}


def debe_notificar(orden) -> bool:
    """True si el cierre de esta orden debe avisarse por el bot.

    - Origen `telegram`: **siempre** (el dueno del chat espera la respuesta; la pidio por ahi).
    - Origen `cli`: solo con `--notificar`. Ese flag se guarda en la columna `chat_id` de la orden
      (la columna ya significa exactamente eso: a que chat hay que avisar); sin `--notificar` queda
      NULL y una orden de consola **nunca** escribe a Telegram.
    """
    if not orden:
        return False
    if str(orden.get("origen") or "") == ORIGEN_TELEGRAM:
        return True
    return bool(orden.get("chat_id"))


def _notificar_cierre(orden, config=None, enviar_fn=None) -> bool:
    """Manda al chat la respuesta COMPLETA de una orden cerrada, partida en varios mensajes.

    La `respuesta` guardada ya viene redactada (y acotada por `max_largo_respuesta_guardada`, un
    techo de seguridad, no el recorte de 900 de antes); `buzon_telegram.enviar_completo` vuelve a
    redactar el texto completo y lo parte en trozos de `max_largo_parte` (3900 < 4096) con un
    maximo de `max_partes_respuesta` partes, marcando el truncado si hiciera falta (S2.32). Para
    `consulta-genealogia` se fuerza «cerrado, ver localmente»: NINGUN contenido de genealogia sale
    de la maquina.
    """
    config = cargar_config() if config is None else config
    if not debe_notificar(orden):
        return False
    rol = orden.get("rol")
    if rol and normalizar_rol(rol) == ROL_SIN_CONTENIDO:
        texto = RESPUESTA_GENEALOGIA
    else:
        texto = orden.get("respuesta") or "orden cerrada sin respuesta"
    orden_id = orden.get("id")
    hilo = obtener_orden_hilo(orden_id) if orden_id is not None else None
    reply_to_id = hilo.get("user_message_id") if hilo else None
    ok, bot_msg_ids = buzon_telegram.enviar_completo_con_ids(
        texto,
        enviar_fn=enviar_fn,
        maximo=config["max_largo_parte"],
        partes_maximas=config["max_partes_respuesta"],
        reply_to_message_id=reply_to_id,
    )
    if orden_id is not None and (hilo is not None or bot_msg_ids):
        registrar_respuesta_hilo(orden_id, respuesta_bot=texto, bot_message_ids=bot_msg_ids)
    return ok


# ------------------------------------------------------------------------- bucle y comandos


def _pasada(
    config=None,
    despachar=None,
    monitorear=None,
    simulado=False,
    enrutar_fn=None,
    ahora=None,
    al_cerrar=None,
) -> dict:
    """Procesa las ordenes PENDIENTES de la cola (todas) y devuelve `{procesadas, bloqueadas_por_tope}`.

    Una pasada vacia no hace nada y cuesta cero. `simulado=True` cierra cada orden como `cerrada`
    con `detalle="simulado"` y costo 0 SIN llamar al despachador: es la via de humo a costo cero.
    `al_cerrar` (opcional) recibe cada fila cerrada: el bucle residente lo usa para responder por
    Telegram. Un aviso que falle se registra y NO interrumpe la cola.
    """
    config = cargar_config() if config is None else config
    procesadas = 0
    bloqueadas_por_tope = 0
    while True:
        orden = buzon_cola.tomar_siguiente(ahora=ahora)
        if orden is None:
            break
        if simulado:
            cerrada = buzon_cola.cerrar(
                orden["id"],
                buzon_cola.CERRADA,
                detalle=DETALLE_SIMULADO,
                respuesta="simulado: no se despacho nada",
                costo_usd=0.0,
                ahora=ahora,
            )
        else:
            cerrada = _procesar_orden(
                orden,
                config=config,
                despachar=despachar,
                monitorear=monitorear,
                enrutar_fn=enrutar_fn,
                ahora=ahora,
            )
        procesadas += 1
        if (cerrada or {}).get("detalle") in (DETALLE_TOPE_DIARIO, DETALLE_TOPE_FLUJO):
            bloqueadas_por_tope += 1
        if al_cerrar is not None and cerrada:
            try:
                al_cerrar(cerrada)
            except Exception as exc:  # noqa: BLE001  un aviso fallido no puede tumbar el bucle
                logger.error(
                    f"Buzon: fallo al avisar el cierre de la orden {cerrada.get('id')}: "
                    f"{type(exc).__name__}"
                )
    return {"procesadas": procesadas, "bloqueadas_por_tope": bloqueadas_por_tope}


def _iniciar(args, config=None) -> int:
    """Arranca el buzon: fail-closed por profundidad, lock de proceso unico y bucle.

    Orden de los frenos (ninguno se salta):
    1. Profundidad > 0 => rc 2. El buzon despacha a profundidad 1 y `MAX_DEPTH = 1`: un hijo no
       puede re-delegar, asi que solo se arranca desde una consola local.
    2. `--desacoplado`: relanza `_comando_iniciar(...)` sin `--desacoplado` y devuelve el PID. NO
       toma el lock: lo toma el hijo (si el padre lo tomara, el hijo se veria a si mismo ocupado).
    3. Lock: si el PID del archivo esta vivo, rc 3 sin procesar nada. Se libera en `finally`.
    """
    config = cargar_config() if config is None else config
    profundidad = profundidad_actual()
    if profundidad > 0:
        print(
            json.dumps(
                {
                    "arrancado": False,
                    "motivo": DETALLE_PROFUNDIDAD,
                    "profundidad": profundidad,
                    "max_depth": MAX_DEPTH,
                    "detalle": (
                        "El buzon debe lanzarse desde una consola local (profundidad 0): "
                        "un hijo no puede re-delegar (MAX_DEPTH=1)."
                    ),
                },
                ensure_ascii=False,
            )
        )
        return RC_USO

    if args.desacoplado:
        cmd = _comando_iniciar(
            sin_telegram=args.sin_telegram,
            una_pasada=args.una_pasada,
            simulado=args.simulado,
            intervalo=args.intervalo,
        )
        try:
            proceso = subprocess.Popen(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                cwd=str(_ROOT),
            )
        except OSError as exc:
            print(
                json.dumps(
                    {"desacoplado": False, "motivo": type(exc).__name__}, ensure_ascii=False
                )
            )
            return RC_USO
        print(json.dumps({"desacoplado": True, "pid": proceso.pid}, ensure_ascii=False))
        return RC_OK

    lock = adquirir_lock()
    if not lock["ok"]:
        print(
            json.dumps(
                {"arrancado": False, "motivo": "ya_hay_proceso", "pid": lock["pid"]},
                ensure_ascii=False,
            )
        )
        return RC_OCUPADO

    intervalo = float(args.intervalo) if args.intervalo is not None else config["intervalo_cola_s"]
    telegram = _telegram_activo(args, config)
    arranque = time.time()
    offset = None

    def _avisar(cerrada):
        """Responde por el bot al cerrar una orden que lo espera (origen telegram o --notificar)."""
        _notificar_cierre(cerrada, config=config)

    try:
        if telegram:
            # Al arrancar NO se ejecutan mensajes viejos: se pide el ultimo update y se sigue desde
            # ahi. Si la consulta falla, `mensajes_nuevos(..., desde_ts=arranque)` hace de respaldo.
            ultimo = buzon_telegram.descartar_backlog()
            offset = None if ultimo is None else int(ultimo) + 1
            logger.info(
                f"Buzon: Telegram activo (long polling {config['long_poll_s']}s, "
                f"limite {config['limite_updates']}, offset inicial {offset})"
            )
        if args.una_pasada:
            sondeo = (
                _pasada_telegram(offset, config=config, desde=arranque)
                if telegram
                else {"ok": True, "encoladas": 0, "offset": offset}
            )
            pasada = _pasada(config=config, simulado=args.simulado, al_cerrar=_avisar)
            print(
                json.dumps(
                    {
                        "arrancado": True,
                        "pid": lock["pid"],
                        "modo": "una_pasada",
                        "simulado": bool(args.simulado),
                        "telegram": {
                            "activo": telegram,
                            "ok": sondeo["ok"],
                            "encoladas": sondeo["encoladas"],
                            "offset": sondeo["offset"],
                        },
                        **pasada,
                    },
                    ensure_ascii=False,
                )
            )
            return RC_TOPE if pasada["bloqueadas_por_tope"] else RC_OK
        logger.info(f"Buzon: bucle residente iniciado (pid={lock['pid']}, intervalo={intervalo}s)")
        while True:
            if telegram:
                # Un fallo de red NO se lleva por delante la cola: se anota, se procesa lo que ya
                # estaba pendiente y se reintenta el sondeo tras el intervalo.
                sondeo = _pasada_telegram(offset, config=config, desde=arranque)
                offset = sondeo["offset"]
                if not sondeo["ok"]:
                    logger.warning("Buzon: sin respuesta de Telegram; se reintenta tras el intervalo")
            _pasada(config=config, simulado=args.simulado, al_cerrar=_avisar)
            time.sleep(intervalo)
    except KeyboardInterrupt:
        logger.info("Buzon: detenido por el usuario (Ctrl+C)")
        return RC_OK
    finally:
        liberar_lock()


def _detener() -> int:
    """Detiene el bucle residente: lee el PID, mata el arbol y borra el archivo de PID.

    Sin archivo de PID no es un error (`{"detenido": false, "motivo": "sin_pid"}`): el buzon puede
    no haber arrancado nunca. `presupuesto.detener_proceso` se resuelve por atributo de modulo para
    que la prueba lo inyecte sin matar procesos reales.
    """
    pid = leer_pid()
    if pid is None:
        print(json.dumps({"detenido": False, "motivo": "sin_pid"}, ensure_ascii=False))
        return RC_OK
    detenido = bool(presupuesto.detener_proceso(pid))
    borrar_pid()
    print(json.dumps({"detenido": detenido, "pid": pid}, ensure_ascii=False))
    return RC_OK


def _estado(indentado=False) -> int:
    """Estado del buzon: PID/vivo del proceso, cola, gasto del dia y si Telegram esta configurado.

    Del token y del chat solo salen BOOLEANOS: `estado` se imprime en consola y se pega en informes,
    asi que jamas puede llevar el token ni el chat id completos.
    """
    config = cargar_config()
    pid = leer_pid()
    vivo = bool(pid is not None and presupuesto.pid_vivo(pid))
    cola = buzon_cola.resumen()
    datos = {
        "pid": pid,
        "vivo": vivo,
        "pendientes": cola["pendientes"],
        "en_proceso": cola["en_proceso"],
        "gasto_dia_usd": cola["gasto_del_dia"],
        "tope_diario_usd": config["tope_diario_usd"],
        "ultima": cola["ultima"],
        "telegram": {
            "configurado": buzon_telegram.configurado(),
            "chat_configurado": buzon_telegram.chat_configurado(),
        },
    }
    print(json.dumps(datos, ensure_ascii=False, indent=2 if indentado else None))
    return RC_OK



def _encolar(args) -> int:
    """Encola una orden desde la consola e imprime `{creada, id, clave, estado}`.

    `--notificar` guarda en la orden el chat al que hay que avisar al cerrar (columna `chat_id`): es
    lo que distingue una orden de consola que quiere respuesta por Telegram de una que no. Sin
    `--notificar` la orden queda con `chat_id` NULL y **nunca** escribe a Telegram. Reencolar el
    mismo texto no duplica (idempotencia por clave).
    """
    texto = (args.texto or "").strip()
    if not texto:
        print(json.dumps({"creada": False, "motivo": "texto_vacio"}, ensure_ascii=False))
        return RC_USO
    chat_aviso = buzon_telegram.chat_id() if getattr(args, "notificar", False) else None
    if getattr(args, "notificar", False) and not chat_aviso:
        logger.warning(f"Buzon: --notificar sin {buzon_telegram.ENV_CHAT}; no habra aviso del cierre")
    resultado = buzon_cola.encolar(
        origen=args.origen,
        texto=texto,
        clave=args.clave,
        chat_id=chat_aviso,
        rol=args.rol,
        forzar=args.forzar,
    )

    orden = resultado.get("orden") or {}
    print(
        json.dumps(
            {
                "creada": bool(resultado.get("creada")),
                "id": orden.get("id"),
                "clave": orden.get("clave"),
                "estado": orden.get("estado"),
            },
            ensure_ascii=False,
        )
    )
    return RC_OK


def _construir_parser() -> argparse.ArgumentParser:
    """Parser con subcomandos `encolar`, `iniciar`, `detener` y `estado`."""
    parser = argparse.ArgumentParser(
        prog="buzon_ordenes",
        description="Buzon de ordenes: cola en disco, Telegram, despacho por rol y topes (S2.30).",

    )
    sub = parser.add_subparsers(dest="comando", required=True)

    p_encolar = sub.add_parser("encolar", help="Encola una orden (idempotente por clave)")
    p_encolar.add_argument("--texto", required=True, help="Texto de la orden")
    p_encolar.add_argument("--origen", default="cli", help="Origen de la orden (cli, nexo, ...)")
    p_encolar.add_argument("--rol", default=None, help="Rol del SSOT (si no, se enruta el texto)")
    p_encolar.add_argument("--clave", default=None, help="Clave idempotente (por defecto, derivada)")
    p_encolar.add_argument(
        "--forzar", action="store_true", help="Reabre una orden ya cerrada (nunca duplica)"
    )
    p_encolar.add_argument(
        "--notificar",
        action="store_true",
        help="Avisa del cierre por Telegram (guarda el chat en la orden)",
    )

    p_iniciar = sub.add_parser("iniciar", help="Procesa la cola (bucle residente salvo --una-pasada)")
    p_iniciar.add_argument(
        "--sin-telegram",
        action="store_true",
        help="Solo cola local: no sondea Telegram (util para la prueba de humo)",
    )

    p_iniciar.add_argument(
        "--una-pasada", action="store_true", help="Procesa lo pendiente y termina (modo de humo)"
    )
    p_iniciar.add_argument(
        "--simulado", action="store_true", help="No despacha: cierra las ordenes como simulado"
    )
    p_iniciar.add_argument(
        "--desacoplado", action="store_true", help="Relanza el bucle en segundo plano y sale"
    )
    p_iniciar.add_argument(
        "--intervalo", type=float, default=None, help="Segundos entre pasadas (por defecto, config)"
    )

    sub.add_parser("detener", help="Detiene el bucle residente (PID -> taskkill del arbol)")

    p_estado = sub.add_parser("estado", help="Estado del proceso y de la cola")
    p_estado.add_argument(
        "--json", action="store_true", help="JSON indentado (por defecto, una sola linea)"
    )
    return parser


def main(argv=None) -> int:
    """Punto de entrada del CLI: despacha el subcomando y devuelve su codigo de salida."""
    habilitar_utf8()
    parser = _construir_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:  # argparse sale con 2 ante un error de uso: se devuelve como rc
        return int(exc.code or RC_USO)
    if args.comando == "encolar":
        return _encolar(args)
    if args.comando == "iniciar":
        return _iniciar(args)
    if args.comando == "detener":
        return _detener()
    if args.comando == "estado":
        return _estado(indentado=args.json)
    return RC_USO


if __name__ == "__main__":
    sys.exit(main())


