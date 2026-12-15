"""CLI y bucle residente del buzon de ordenes (S2.30, parte 1: sin Telegram).

Responsabilidad unica: sacar ordenes de la cola en disco (`buzon_cola`), decidir su rol y
despacharlas por la UNICA via legitima (`runner.lanzar_agente_rol`, que fija el modelo del rol),
esperar de forma acotada (`monitor.monitorizar_compacto`) y cerrarlas en la cola con su costo.

Que NO hace (a proposito):
- No habla con Telegram: la parte 2 (encargo 36c) conecta el long polling y las respuestas por el
  bot. Aqui `--sin-telegram` es el unico modo real y `--notificar` se ACEPTA y se documenta pero no
  envia nada.
- No ejecuta shell arbitrario: el unico destino de una orden es `lanzar_agente_rol` con un rol del
  SSOT (`normalizar_rol` valida y un id desconocido lanza `RolDesconocidoError`). El unico
  `subprocess` es el de `--desacoplado`, con una lista de argumentos construida por codigo.
- No fija `ECOSISTEMA_DELEGATION_DEPTH`: el despacho corre a profundidad 1 (hijo terminal). Por eso
  el bucle se NIEGA a arrancar con profundidad > 0 (fail-closed): `MAX_DEPTH = 1` y un hijo no puede
  re-delegar, asi que el buzon se lanza desde una consola local.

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

from src.core import buzon_cola, presupuesto
from src.core.consola import habilitar_utf8
from src.core.cortacircuito import (
    MAX_DEPTH,
    DelegacionBloqueadaError,
    profundidad_actual,
)
from src.core.enrutador import METODO_FALLBACK, enrutar
from src.core.logging_config import get_logger
from src.core.monitor import monitorizar_compacto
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

# Respuesta guardada en la cola: marca de truncado (cuenta DENTRO del limite de caracteres, para
# que `max_largo_respuesta` sea un techo real de lo que se escribe en disco).
MARCA_TRUNCADO = "…[truncado]"

# Detalles cortos y estables que se guardan en `ordenes.detalle` (nunca texto largo ni datos).
DETALLE_FALLBACK = "fallback_sin_rol"
DETALLE_TOPE_DIARIO = "tope_diario"
DETALLE_TOPE_FLUJO = "tope_flujo"
DETALLE_OMITIDO = "omitido"
DETALLE_SIN_CIERRE = "sin_cierre_en_espera"
DETALLE_SIMULADO = "simulado"
DETALLE_ROL_DESCONOCIDO = "rol_desconocido"
DETALLE_PROFUNDIDAD = "profundidad_no_permitida"

# Respuesta de una orden de genealogia: NADA del contenido sale de la maquina.
RESPUESTA_GENEALOGIA = "cerrado, ver localmente"

# Prefijo explicito de rol en el texto: `/rol <id> <resto>` o `/rol@<bot> <id> <resto>`.
_PATRON_ROL = re.compile(r"^\s*/rol(?:@\S+)?\s+(\S+)\s*(.*)$", re.IGNORECASE | re.DOTALL)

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
    "max_largo_respuesta": 900,
}


def _numero(valor, defecto) -> float:
    """Convierte a float un valor de config; `defecto` si no es numerico (no se inventa nada)."""
    try:
        return float(valor)
    except (TypeError, ValueError):
        return float(defecto)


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
        if isinstance(defecto, str):
            valor = datos.get(clave, defecto)
            config[clave] = valor if isinstance(valor, str) and valor else defecto
        else:
            config[clave] = _numero(datos.get(clave, defecto), defecto)
    config["max_iteraciones_orden"] = int(config["max_iteraciones_orden"])
    config["max_largo_respuesta"] = int(config["max_largo_respuesta"])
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


# ------------------------------------------------------------------------------ rol y texto


def _rol_de_orden(orden, enrutar_fn=None) -> dict:
    """Resuelve `{rol, metodo, motivo, ranking, texto}` para una orden (sin despachar nada).

    Orden de precedencia (deliberado: lo explicito manda sobre lo inferido):
    1. `rol` de la propia orden (lo pone `encolar --rol`; en Telegram sera `/rol <id>`).
    2. Prefijo en el texto: `/rol <id> <resto>` (o `/rol@<bot> <id> <resto>`), que ademas RECORTA el
       prefijo para que el hijo no reciba la orden de enrutamiento como parte de la tarea.
    3. `enrutar(texto)` (SSOT semantico). Si devuelve `metodo == "fallback"` el llamador NO despacha
       (regla B3): el buzon nunca adivina un rol.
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

    La marca de truncado cuenta dentro del limite (no lo desborda), para que `max_largo_respuesta`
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


def _respuesta_orden(rol, texto, config) -> str:
    """Respuesta que se guarda para una orden cerrada: genealogia NO devuelve contenido."""
    if rol == "consulta-genealogia":
        return RESPUESTA_GENEALOGIA
    return _texto_respuesta(texto, config["max_largo_respuesta"])


def _esperar_orden(salida, clave, resultado, config, monitorear) -> dict:
    """Espera acotada del despacho (monitor compacto) o, si no hay salida, el propio resultado.

    Con `detach=True` el despacho devuelve `salida` (log JSONL del hijo) y `clave` (ledger): esos dos
    son los que necesita `monitorizar_compacto`. Un resultado sin ellos (un doble de prueba o un hijo
    que cerro dentro de la ventana) se interpreta tal cual, sin inventar un cierre.
    """
    if salida and clave:
        return monitorear(
            salida,
            max_espera=config["espera_maxima_orden_s"],
            intervalo=config["intervalo_monitor_s"],
            clave=clave,
        )
    completado = bool(resultado.get("completado"))
    return {
        "completado": completado,
        "estado": resultado.get("estado") or ("completado" if completado else "en_curso"),
        "costo_usd": float(resultado.get("costo_usd") or 0.0),
        "respuesta": resultado.get("respuesta") or resultado.get("stdout") or "",
    }


def _procesar_orden(
    orden,
    config=None,
    despachar=None,
    monitorear=None,
    enrutar_fn=None,
    ahora=None,
):
    """Atiende UNA orden ya tomada de la cola y devuelve su fila cerrada.

    Orden de comprobaciones (fail-closed; ninguna gasta dinero antes de decidir):
    1. Rol: explicito o `enrutar`; si el enrutamiento cae en `fallback`, la orden queda `bloqueada`
       (`fallback_sin_rol`) y NO se despacha (regla B3).
    2. Tope diario: si el gasto del dia ya alcanzo `tope_diario_usd`, `bloqueada` (`tope_diario`) y
       no se despacha. El tope por orden viaja como `tope_usd` y el diario como `tope_flujo_usd` del
       flujo del dia: el mecanismo de topes que ya existe hace de segundo seguro.
    3. Despacho por `lanzar_agente_rol` (unico destino posible; nunca shell).
    4. Espera acotada y cierre con el costo REAL que reporta el monitor. Si la espera vence, la orden
       queda `error`/`sin_cierre_en_espera`: el cierre real sigue en el ledger y no se inventa.

    `despachar`, `monitorear` y `enrutar_fn` son inyectables: las pruebas los sustituyen por dobles
    (cero red, cero procesos, cero gasto).
    """
    config = cargar_config() if config is None else config
    despachar = lanzar_agente_rol if despachar is None else despachar
    monitorear = monitorizar_compacto if monitorear is None else monitorear
    orden_id = int(orden["id"])

    decision = _rol_de_orden(orden, enrutar_fn=enrutar_fn)
    if decision["metodo"] == METODO_FALLBACK:
        logger.warning(f"Buzon: orden {orden_id} sin rol seguro (fallback); no se despacha")
        return buzon_cola.cerrar(
            orden_id,
            buzon_cola.BLOQUEADA,
            detalle=DETALLE_FALLBACK,
            respuesta=_respuesta_fallback(decision),
            ahora=ahora,
        )
    rol = decision["rol"]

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

    flujo = flujo_del_dia(config, ahora=ahora)
    try:
        resultado = despachar(
            rol,
            decision["texto"],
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
    monitor = _esperar_orden(salida, resultado.get("clave"), resultado, config, monitorear)
    costo = float(monitor.get("costo_usd") or 0.0)
    if monitor.get("completado"):
        return buzon_cola.cerrar(
            orden_id,
            buzon_cola.CERRADA,
            respuesta=_respuesta_orden(rol, monitor.get("respuesta"), config),
            costo_usd=costo,
            pid=pid,
            salida=salida,
            ahora=ahora,
        )
    estado_monitor = str(monitor.get("estado") or "")
    if estado_monitor in ("detenido_por_tope", "detenido_por_iteraciones"):
        return buzon_cola.cerrar(
            orden_id,
            buzon_cola.ERROR,
            detalle=estado_monitor,
            respuesta=f"Despacho detenido por {estado_monitor.replace('detenido_por_', '')}.",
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
        respuesta="La orden sigue en curso; el cierre real queda en el ledger.",
        costo_usd=costo,
        pid=pid,
        salida=salida,
        ahora=ahora,
    )


# ------------------------------------------------------------------------- bucle y comandos


def _pasada(
    config=None,
    despachar=None,
    monitorear=None,
    simulado=False,
    enrutar_fn=None,
    ahora=None,
) -> dict:
    """Procesa las ordenes PENDIENTES de la cola (todas) y devuelve `{procesadas, bloqueadas_por_tope}`.

    Una pasada vacia no hace nada y cuesta cero. `simulado=True` cierra cada orden como `cerrada`
    con `detalle="simulado"` y costo 0 SIN llamar al despachador: es la via de humo a costo cero.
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
    try:
        if args.una_pasada:
            pasada = _pasada(config=config, simulado=args.simulado)
            print(
                json.dumps(
                    {
                        "arrancado": True,
                        "pid": lock["pid"],
                        "modo": "una_pasada",
                        "simulado": bool(args.simulado),
                        **pasada,
                    },
                    ensure_ascii=False,
                )
            )
            return RC_TOPE if pasada["bloqueadas_por_tope"] else RC_OK
        logger.info(f"Buzon: bucle residente iniciado (pid={lock['pid']}, intervalo={intervalo}s)")
        while True:
            _pasada(config=config, simulado=args.simulado)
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
    """Estado del buzon: PID/vivo del proceso, cola y gasto del dia frente al tope diario."""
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
    }
    print(json.dumps(datos, ensure_ascii=False, indent=2 if indentado else None))
    return RC_OK


def _encolar(args) -> int:
    """Encola una orden desde la consola e imprime `{creada, id, clave, estado}`.

    `--notificar` se ACEPTA y se documenta, pero en esta parte no envia nada: la parte 2 (encargo
    36c) lo conecta al bot de Telegram. Reencolar el mismo texto no duplica (idempotencia por clave).
    """
    texto = (args.texto or "").strip()
    if not texto:
        print(json.dumps({"creada": False, "motivo": "texto_vacio"}, ensure_ascii=False))
        return RC_USO
    resultado = buzon_cola.encolar(
        origen=args.origen,
        texto=texto,
        clave=args.clave,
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
        description="Buzon de ordenes: cola en disco, despacho por rol y topes (S2.30, parte 1).",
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
        help="(parte 2) avisar del cierre por Telegram; aqui se acepta y NO envia nada",
    )

    p_iniciar = sub.add_parser("iniciar", help="Procesa la cola (bucle residente salvo --una-pasada)")
    p_iniciar.add_argument(
        "--sin-telegram", action="store_true", help="Solo cola local (en la parte 1 es el unico modo)"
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


