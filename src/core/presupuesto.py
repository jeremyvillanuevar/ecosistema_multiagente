"""Frenos EJECUTABLES del despacho (tiempo, costo e iteraciones) y reporte FinOps unificado.

Motivacion (auditoria 14-dic, Bloque C):
    `delegacion.extraer_metricas` guardaba `totalCost` en el ledger... y nadie lo leia: el
    "tope de US$ 0.05" del flujo autonomo era una instruccion al LLM. Con `--detach` un hijo
    descontrolado gastaba sin freno (H-5). Ademas habia DOS contabilidades que no se hablaban:
    `finops_log` (SQLite: radar, genealogia) y el ledger JSONL de agentes (H-6).

Este modulo:
    - mide el costo real de un despacho leyendo su salida JSONL (`totalCost` acumulado por
      `agentId` en los eventos `usage`, con el `run_result.usage.totalCost` como cota inferior);
    - suma el gasto de un FLUJO (varias corridas) desde el ledger y bloquea el despacho si ya
      se alcanzo el tope (`PresupuestoSobrepasadoError`, fail-closed);
    - mide el TIEMPO transcurrido de un despacho desde el `ts` de su `deleg_<tag>.meta.json`
      (`minutos_desde_meta`): es el FRENO PRIMARIO (26-dic-2026). Si el meta no trae `ts` NO se
      frena y se avisa: nunca se inventa un inicio;
    - vigila un hijo en segundo plano y, si supera el tiempo, el tope o las iteraciones, detiene
      su arbol de procesos (`taskkill /T /F`) y deja el marcador correspondiente
      (`deleg_<tag>.tiempo.json`, `.tope.json`, `.iteraciones.json`), todos idempotentes;
    - concilia las dos fuentes de costo en UNA sola vista (`reporte`).

clic-cli 3.0.76 no tiene flag de tope de costo (revisado en `--help`): los frenos se hacen
cumplir desde FUERA, leyendo `totalCost`/`iteration_start`/el reloj y deteniendo el proceso. Como
el sondeo es periodico (`intervalo_vigilancia_s`, 2 s por defecto), el gasto o el tiempo pueden
pasarse por una iteracion entre dos sondeos: los frenos son frenos, no contadores exactos.

Solo stdlib en el nivel de modulo. Las funciones son puras o inyectables (`dormir`, `reloj`,
`pid_vivo`, `detener`, `ejecutar`, `ahora`) para que las pruebas sean hermeticas (sin red y sin
procesos reales).
"""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

from src.core import tiempo_lima
from src.core.tiempo_lima import ZONA_LIMA

_ROOT = Path(__file__).resolve().parents[2]
# Configuracion del tope (valores, sin secretos).
_CONFIG = Path(__file__).resolve().parent / "config_presupuesto.json"
# Ledger append-only de la capa de agentes (el mismo que escribe delegacion.py).
_LEDGER_DEFAULT = _ROOT / "logs" / "delegacion_idempotencia.jsonl"
# Alertas locales de procedencia rechazada (las escribe delegacion.registrar_alerta_procedencia).
# El lector vive AQUI y no en `delegacion` para no crear un ciclo de imports.
_ALERTAS_DEFAULT = _ROOT / "logs" / "alertas_despachos.jsonl"
# Base FinOps del ecosistema (radar + genealogia). SOLO LECTURA en este modulo.
_DB_DEFAULT = _ROOT / "shared" / "db" / "ecosistema.db"
_LIMA = ZONA_LIMA

_TOPE_DESPACHO_DEFAULT = 0.05
# Tope acumulado de un FLUJO (encargo 27): 0.20 = varias corridas de un mismo flujo (una sesion
# raiz + el salto al programador) sin que el tope por despacho se coma el presupuesto del flujo.
_TOPE_FLUJO_DEFAULT = 0.20
_INTERVALO_DEFAULT = 2.0
# Limite de iteraciones por despacho (encargo 26). Antes el freno era una frase en las reglas
# ("~25 iteraciones") que el LLM podia ignorar; ahora se cuenta y se hace cumplir igual que el
# costo. `<= 0` en la config o en el flag DESACTIVA el freno.
_MAX_ITERACIONES_DEFAULT = 40
# Limite de MINUTOS por despacho (26-dic-2026): el freno PRIMARIO. Se mide desde el `ts` del
# `deleg_<tag>.meta.json` (el lanzamiento), no desde que arranca el vigilante: un despacho que ya
# llevaba media hora cuando se lanzo el vigilante se corta en el primer sondeo. `<= 0` lo desactiva.
_MAX_MINUTOS_DEFAULT = 10
# Clave del bloque de topes por rol (encargo 27): `por_rol.<rol>` y, si el rol no tiene entrada,
# `por_rol._otros`; si tampoco hay `_otros`, el valor global de arriba.
_CLAVE_OTROS = "_otros"

_ESTADO_DETENIDO = "detenido_por_tope"
_ESTADO_DETENIDO_ITER = "detenido_por_iteraciones"
_ESTADO_DETENIDO_TIEMPO = "detenido_por_tiempo"
_ESTADO_LANZADO = "lanzado"



class PresupuestoSobrepasadoError(RuntimeError):
    """El gasto del flujo ya alcanzo su tope: el despacho se bloquea (fail-closed)."""


# --- Configuracion ------------------------------------------------------------------------


def cargar_config(ruta=None) -> dict:
    """Config del tope (`config_presupuesto.json`); dict vacio si falta o esta corrupto."""
    archivo = _CONFIG if ruta is None else Path(ruta)
    try:
        datos = json.loads(archivo.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return datos if isinstance(datos, dict) else {}


def _numero(valor, defecto: float) -> float:
    """Convierte a float un valor de config; `defecto` si no es numerico (no se inventa)."""
    try:
        return float(valor)
    except (TypeError, ValueError):
        return defecto


def _avisar(mensaje: str) -> None:
    """`logger.warning` del logger de delegacion, importado AQUI (el modulo es stdlib-only).

    El import diferido evita un ciclo (`logging_config` -> `consola`) y mantiene la promesa del
    docstring: importar `presupuesto` no arrastra la configuracion de logging del ecosistema.
    """
    try:
        from src.core.logging_config import get_logger

        get_logger("Delegacion").warning(mensaje)
    except Exception:  # noqa: BLE001 - un aviso NUNCA puede tumbar el freno ni el despacho
        return



def _entrada_por_rol(rol, cfg: dict) -> dict:
    """Entrada `por_rol` del rol: `por_rol.<rol>` -> `por_rol._otros` -> {} (sin bloque).

    `rol` debe ser el id del SSOT (`delegacion.normalizar_rol` traduce los alias legados antes
    de llamar aqui). Un rol desconocido o ausente del bloque cae a `_otros`, nunca a un valor
    inventado: si tampoco hay `_otros`, se usan los valores globales de la config.
    """
    por_rol = cfg.get("por_rol")
    if not isinstance(por_rol, dict):
        return {}
    entrada = por_rol.get(rol) if isinstance(rol, str) else None
    if not isinstance(entrada, dict):
        entrada = por_rol.get(_CLAVE_OTROS)
    return entrada if isinstance(entrada, dict) else {}


def tope_por_despacho(rol=None, config=None) -> float:
    """Tope por defecto de UN despacho del rol (`--tope-usd` lo sobreescribe).

    Resolucion (encargo 27): `por_rol.<rol>.tope_usd` -> `por_rol._otros.tope_usd` ->
    `tope_usd_por_despacho` -> defecto del codigo. `rol=None` resuelve por `_otros`.
    """
    cfg = cargar_config() if config is None else config
    entrada = _entrada_por_rol(rol, cfg)
    if "tope_usd" in entrada:
        return _numero(entrada["tope_usd"], _TOPE_DESPACHO_DEFAULT)
    return _numero(cfg.get("tope_usd_por_despacho"), _TOPE_DESPACHO_DEFAULT)


def tope_por_flujo(config=None) -> float:
    """Tope acumulado de un FLUJO (varias corridas de `--flujo ID`)."""
    cfg = cargar_config() if config is None else config
    return _numero(cfg.get("tope_usd_por_flujo"), _TOPE_FLUJO_DEFAULT)


def intervalo_vigilancia(config=None) -> float:
    """Segundos entre sondeos del vigilante (>= 0.05 para no martillear el disco)."""
    cfg = cargar_config() if config is None else config
    return max(0.05, _numero(cfg.get("intervalo_vigilancia_s"), _INTERVALO_DEFAULT))


def max_iteraciones(rol=None, config=None) -> int:
    """Iteraciones maximas por despacho del rol (`--max-iteraciones` lo sobreescribe; `<= 0` no frena).

    Resolucion (encargo 27): `por_rol.<rol>.max_iteraciones` -> `por_rol._otros.max_iteraciones`
    -> `max_iteraciones_por_despacho` -> defecto del codigo. `rol=None` resuelve por `_otros`.
    """
    cfg = cargar_config() if config is None else config
    entrada = _entrada_por_rol(rol, cfg)
    if "max_iteraciones" in entrada:
        return int(_numero(entrada["max_iteraciones"], _MAX_ITERACIONES_DEFAULT))
    return int(_numero(cfg.get("max_iteraciones_por_despacho"), _MAX_ITERACIONES_DEFAULT))


def max_minutos(rol=None, config=None) -> float:
    """Minutos maximos por despacho del rol (`--max-minutos` lo sobreescribe; `<= 0` no frena).

    Gemela de `max_iteraciones` (26-dic-2026, freno PRIMARIO): la MISMA cadena de resolucion
    `por_rol.<rol>.max_minutos` -> `por_rol._otros.max_minutos` -> `max_minutos_por_despacho` ->
    defecto del codigo. `rol=None` resuelve por `_otros`. Nunca se inventa un valor: un dato no
    numerico cae al defecto.
    """
    cfg = cargar_config() if config is None else config
    entrada = _entrada_por_rol(rol, cfg)
    if "max_minutos" in entrada:
        return _numero(entrada["max_minutos"], _MAX_MINUTOS_DEFAULT)
    return _numero(cfg.get("max_minutos_por_despacho"), _MAX_MINUTOS_DEFAULT)




# --- Lectura tolerante de JSONL -----------------------------------------------------------


def _iterar_jsonl(ruta):
    """Genera los objetos JSON de un archivo JSONL; ignora lineas vacias o corruptas.

    La salida del hijo se escribe de forma incremental (la ultima linea puede estar a medias)
    y el ledger es append-only: ambos se leen con tolerancia. Archivo inexistente => nada.
    """
    try:
        with open(ruta, encoding="utf-8", errors="replace") as f:
            for linea in f:
                linea = linea.strip()
                if not linea:
                    continue
                try:
                    yield json.loads(linea)
                except json.JSONDecodeError:
                    continue
    except OSError:
        return


def _a_float(valor):
    """float(valor) si es un numero real; None en otro caso (bool incluido: no es un costo)."""
    if isinstance(valor, bool) or not isinstance(valor, (int, float)):
        return None
    return float(valor)


# --- Costo de un despacho -----------------------------------------------------------------


def costo_acumulado(ruta_salida) -> float:
    """Costo real (US$) de un despacho, leido de su salida JSONL de cline-cli.

    Forma real de la salida (cline-cli 3.0.76): cada evento `usage` trae `totalCost`
    ACUMULADO por `agentId` (y los subagentes emiten los suyos con `parentAgentId`). Por eso
    se toma, para cada `agentId`, el MAYOR `totalCost` de sus eventos y se suman entre agentes;
    si el `run_result.usage.totalCost` final es mayor, manda ese (cierre del proceso).

    Tolerante a lineas corruptas y a archivo inexistente (0.0).
    """
    por_agente: dict[str, float] = {}
    total_run_result = 0.0
    for obj in _iterar_jsonl(ruta_salida):
        if not isinstance(obj, dict):
            continue
        if obj.get("type") == "run_result":
            uso = obj.get("usage")
            costo = _a_float(uso.get("totalCost")) if isinstance(uso, dict) else None
            if costo is not None:
                total_run_result = max(total_run_result, costo)
            continue
        evento = obj.get("event")
        if not isinstance(evento, dict) or evento.get("type") != "usage":
            continue
        costo = _a_float(evento.get("totalCost"))
        if costo is None:
            continue
        agente = str(evento.get("agentId") or "__sin_agent_id__")
        por_agente[agente] = max(por_agente.get(agente, 0.0), costo)
    return round(max(sum(por_agente.values()), total_run_result), 9)


def iteraciones_acumuladas(ruta_salida) -> int:
    """Iteraciones del ARBOL de un despacho, contadas en su salida JSONL de cline-cli.

    Se cuentan TODOS los eventos `agent_event` cuyo `event.type` es `iteration_start` (los
    subagentes emiten los suyos): la suma es el trabajo total del arbol. El
    `run_result.iterations` del cierre se usa como COTA INFERIOR (`max`), igual que
    `costo_acumulado` hace con `totalCost`: si la salida no trae los eventos (o llego truncada)
    el cierre sigue informando las iteraciones reales.

    Tolerante a lineas corruptas y a archivo inexistente (0).
    """
    contadas = 0
    total_run_result = 0
    for obj in _iterar_jsonl(ruta_salida):
        if not isinstance(obj, dict):
            continue
        if obj.get("type") == "run_result":
            valor = obj.get("iterations")
            if isinstance(valor, int) and not isinstance(valor, bool):
                total_run_result = max(total_run_result, valor)
            continue
        evento = obj.get("event")
        if isinstance(evento, dict) and evento.get("type") == "iteration_start":
            contadas += 1
    return max(contadas, total_run_result)


def _hay_cierre(ruta_salida) -> bool:
    """True si la salida ya trae el `done` del agente o el `run_result` de cierre."""
    for obj in _iterar_jsonl(ruta_salida):
        if not isinstance(obj, dict):
            continue
        if obj.get("type") == "run_result":
            return True
        evento = obj.get("event")
        if isinstance(evento, dict) and evento.get("type") == "done":
            return True
    return False


# --- Gasto de un flujo (varias corridas) ---------------------------------------------------


def gasto_flujo(flujo, ruta_ledger=None) -> float:
    """Suma el `totalCost` de las lineas del ledger cuyo `flujo` coincide (0.0 si no hay)."""
    if not flujo:
        return 0.0
    ruta = _LEDGER_DEFAULT if ruta_ledger is None else Path(ruta_ledger)
    total = 0.0
    for obj in _iterar_jsonl(ruta):
        if not isinstance(obj, dict) or obj.get("flujo") != flujo:
            continue
        costo = _a_float(obj.get("totalCost"))
        if costo is not None:
            total += costo
    return round(total, 9)


def verificar_presupuesto(flujo, tope_flujo, ruta_ledger=None) -> float:
    """Verifica el tope del flujo ANTES de lanzar; devuelve el saldo disponible.

    Lanza `PresupuestoSobrepasadoError` si el gasto ya es `>=` el tope (fail-closed: sin
    presupuesto no se lanza nada). El saldo se redondea a 6 decimales para que
    `min(tope, saldo)` no arrastre el ruido binario del float (0.05 - 0.02 = 0.030000000000000002).
    """
    tope = _numero(tope_flujo, _TOPE_FLUJO_DEFAULT)
    gasto = gasto_flujo(flujo, ruta_ledger)
    if gasto >= tope:
        raise PresupuestoSobrepasadoError(
            f"Presupuesto agotado para el flujo '{flujo}': "
            f"gastado US$ {gasto:.4f} >= tope US$ {tope:.4f}"
        )
    return round(tope - gasto, 6)


# --- Detencion del proceso y marcador de tope ----------------------------------------------


def ruta_marcador(ruta_salida) -> Path:
    """`deleg_<tag>.out.json` -> `deleg_<tag>.tope.json` (junto a la salida del despacho).

    Para cualquier otra ruta se agrega el sufijo: `<nombre>.tope.json`.
    """
    ruta = Path(ruta_salida)
    nombre = ruta.name
    prefijo, sufijo = "deleg_", ".out.json"
    if nombre.startswith(prefijo) and nombre.endswith(sufijo):
        tag = nombre[len(prefijo):-len(sufijo)]
        return ruta.with_name(f"deleg_{tag}.tope.json")
    return ruta.with_name(f"{nombre}.tope.json")


def ruta_marcador_iteraciones(ruta_salida) -> Path:
    """`deleg_<tag>.out.json` -> `deleg_<tag>.iteraciones.json` (junto a la salida del despacho).

    Para cualquier otra ruta se agrega el sufijo: `<nombre>.iteraciones.json`. Es la gemela de
    `ruta_marcador` (marcador de tope de costo).
    """
    ruta = Path(ruta_salida)
    nombre = ruta.name
    prefijo, sufijo = "deleg_", ".out.json"
    if nombre.startswith(prefijo) and nombre.endswith(sufijo):
        tag = nombre[len(prefijo):-len(sufijo)]
        return ruta.with_name(f"deleg_{tag}.iteraciones.json")
    return ruta.with_name(f"{nombre}.iteraciones.json")


def ruta_marcador_tiempo(ruta_salida) -> Path:
    """`deleg_<tag>.out.json` -> `deleg_<tag>.tiempo.json` (junto a la salida del despacho).

    Para cualquier otra ruta se agrega el sufijo: `<nombre>.tiempo.json`. Tercera gemela de
    `ruta_marcador`: deja constancia de que el corte fue por TIEMPO (freno primario).
    """
    ruta = Path(ruta_salida)
    nombre = ruta.name
    prefijo, sufijo = "deleg_", ".out.json"
    if nombre.startswith(prefijo) and nombre.endswith(sufijo):
        tag = nombre[len(prefijo):-len(sufijo)]
        return ruta.with_name(f"deleg_{tag}.tiempo.json")
    return ruta.with_name(f"{nombre}.tiempo.json")


def ruta_meta(ruta_salida) -> Path:
    """`deleg_<tag>.out.json` -> `deleg_<tag>.meta.json` (o `<nombre>.meta.json`).

    El `.meta.json` es la UNICA fuente del inicio del despacho (`ts`): sin el no se puede medir el
    tiempo y el freno por tiempo no actua (nunca se inventa un arranque).
    """
    ruta = Path(ruta_salida)
    nombre = ruta.name
    prefijo, sufijo = "deleg_", ".out.json"
    if nombre.startswith(prefijo) and nombre.endswith(sufijo):
        tag = nombre[len(prefijo):-len(sufijo)]
        return ruta.with_name(f"deleg_{tag}.meta.json")
    return ruta.with_name(f"{nombre}.meta.json")


def minutos_desde_meta(ruta_salida, ahora=None):
    """Minutos transcurridos desde el `ts` del `deleg_<tag>.meta.json`; `None` si no se puede.

    Freno por TIEMPO (26-dic-2026). Devuelve `None` (y avisa) cuando el `.meta.json` no existe, no
    se puede leer o no trae un `ts` numerico: en ese caso quien llama NO frena, porque inventar un
    inicio cortaria despachos legitimos. `ahora` es inyectable (epoch en segundos) para las pruebas.
    """
    archivo = ruta_meta(ruta_salida)
    try:
        meta = json.loads(archivo.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        _avisar(
            f"No se pudo medir el tiempo de '{Path(ruta_salida).name}': no hay "
            f"'{archivo.name}' legible; el freno por tiempo NO actua."
        )
        return None
    ts = meta.get("ts") if isinstance(meta, dict) else None
    if isinstance(ts, bool) or not isinstance(ts, (int, float)):
        _avisar(
            f"No se pudo medir el tiempo de '{Path(ruta_salida).name}': '{archivo.name}' no trae "
            "'ts'; el freno por tiempo NO actua (no se inventa el inicio)."
        )
        return None
    referencia = time.time() if ahora is None else float(ahora)
    return max(0.0, (referencia - float(ts)) / 60.0)



def detener_proceso(pid, ejecutar=subprocess.run) -> bool:
    """Mata el ARBOL del proceso (`taskkill /PID <pid> /T /F`). True si el comando tuvo exito.

    Lista de argumentos y sin `shell=True`: el pid es un entero, no hay texto que interpretar.
    """
    try:
        proceso = ejecutar(
            ["taskkill", "/PID", str(int(pid)), "/T", "/F"],
            capture_output=True,
            text=True,
            check=False,
        )
    except (OSError, ValueError):
        return False
    return getattr(proceso, "returncode", 1) == 0


def _pid_vivo_windows(pid: int) -> bool:
    """True si el pid existe y sigue activo (Win32: OpenProcess + GetExitCodeProcess)."""
    import ctypes
    from ctypes import wintypes

    process_query_limited_information = 0x1000
    still_active = 259
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    handle = kernel32.OpenProcess(process_query_limited_information, False, pid)
    if not handle:
        return False
    try:
        codigo = wintypes.DWORD()
        if not kernel32.GetExitCodeProcess(handle, ctypes.byref(codigo)):
            return False
        return codigo.value == still_active
    finally:
        kernel32.CloseHandle(handle)


def pid_vivo(pid) -> bool:
    """True si el proceso sigue vivo. Inyectable en `vigilar` (las pruebas no matan nada)."""
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False
    if os.name == "nt":
        return _pid_vivo_windows(pid)
    try:
        os.kill(pid, 0)  # signal 0: solo comprueba existencia (POSIX)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def detener_por_tope(ruta_salida, pid, costo, tope, detener=detener_proceso) -> dict:
    """Detiene el arbol del proceso y deja el marcador `deleg_<tag>.tope.json`.

    Idempotente: si el marcador ya existe se devuelve TAL CUAL y NO se vuelve a matar (el
    vigilante y la espera del despacho pueden coincidir; solo el primero actua).

    Marcador: `{"estado": "detenido_por_tope", "costo_usd", "tope_usd", "pid", "ts"}`.
    """
    marcador = ruta_marcador(ruta_salida)
    if marcador.exists():
        try:
            return json.loads(marcador.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            pass  # marcador corrupto: se reescribe
    if pid is not None:
        detener(pid)
    datos = {
        "estado": _ESTADO_DETENIDO,
        "costo_usd": round(float(costo), 9),
        "tope_usd": float(tope),
        "pid": int(pid) if pid is not None else None,
        "ts": time.time(),
    }
    marcador.parent.mkdir(parents=True, exist_ok=True)
    marcador.write_text(json.dumps(datos, ensure_ascii=False, indent=2), encoding="utf-8")
    return datos


def detener_por_iteraciones(ruta_salida, pid, iteraciones, maximo, detener=detener_proceso) -> dict:
    """Detiene el arbol del proceso y deja el marcador `deleg_<tag>.iteraciones.json`.

    Idempotente: si el marcador ya existe se devuelve TAL CUAL y NO se vuelve a matar (el
    vigilante, la espera del despacho y el monitor pueden coincidir; solo el primero actua).

    Marcador: `{"estado": "detenido_por_iteraciones", "iteraciones", "max_iteraciones", "pid", "ts"}`.
    """
    marcador = ruta_marcador_iteraciones(ruta_salida)
    if marcador.exists():
        try:
            return json.loads(marcador.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            pass  # marcador corrupto: se reescribe
    if pid is not None:
        detener(pid)
    datos = {
        "estado": _ESTADO_DETENIDO_ITER,
        "iteraciones": int(iteraciones),
        "max_iteraciones": int(maximo),
        "pid": int(pid) if pid is not None else None,
        "ts": time.time(),
    }
    marcador.parent.mkdir(parents=True, exist_ok=True)
    marcador.write_text(json.dumps(datos, ensure_ascii=False, indent=2), encoding="utf-8")
    return datos


def detener_por_tiempo(ruta_salida, pid, minutos, maximo, detener=detener_proceso) -> dict:
    """Detiene el arbol del proceso y deja el marcador `deleg_<tag>.tiempo.json`.

    Freno PRIMARIO (26-dic-2026). Idempotente: si el marcador ya existe se devuelve TAL CUAL y NO
    se vuelve a matar (el vigilante, la espera del despacho y el monitor pueden coincidir; solo el
    primero actua).

    Marcador: `{"estado": "detenido_por_tiempo", "minutos", "max_minutos", "pid", "ts"}`.
    """
    marcador = ruta_marcador_tiempo(ruta_salida)
    if marcador.exists():
        try:
            return json.loads(marcador.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            pass  # marcador corrupto: se reescribe
    if pid is not None:
        detener(pid)
    datos = {
        "estado": _ESTADO_DETENIDO_TIEMPO,
        "minutos": round(float(minutos), 3),
        "max_minutos": float(maximo),
        "pid": int(pid) if pid is not None else None,
        "ts": time.time(),
    }
    marcador.parent.mkdir(parents=True, exist_ok=True)
    marcador.write_text(json.dumps(datos, ensure_ascii=False, indent=2), encoding="utf-8")
    return datos

def vigilar(

    ruta_salida,
    pid,
    tope,
    *,
    intervalo=2.0,
    max_segundos=None,
    max_iteraciones=None,
    max_minutos=None,
    dormir=time.sleep,
    reloj=time.monotonic,
    pid_vivo=pid_vivo,
    detener=detener_proceso,
) -> dict:
    """Vigila un despacho y lo DETIENE si se pasa de TIEMPO, de costo o de iteraciones.

    Sale cuando: (a) ya existe un marcador de tiempo, de tope o de iteraciones (detenido), (b) la
    salida ya trae `done`/`run_result` o el pid ya no existe (termino solo), (c) se supero
    `max_minutos` (FRENO PRIMARIO, medido desde el `ts` del `.meta.json`; sin `ts` no frena), (d) se
    supero el tope de costo, (e) se supero `max_iteraciones` (solo si `maximo > 0`; `0` o negativo
    desactiva el freno) o (f) vencio `max_segundos`. Si el marcador ya existe, devuelve ese estado
    sin volver a matar (idempotente).

    `max_segundos` es la VENTANA DE OBSERVACION del vigilante (cuando debe devolver el control),
    no un freno: al vencer devuelve `en_curso` y el hijo sigue vivo.

    Devuelve siempre `iteraciones`, `max_iteraciones`, `max_minutos`, `detenido_por_tiempo`,
    `detenido_por_iteraciones` y `detenido_por_tope` para que quien lo lea (CLI, `_esperar_hijo`,
    el monitor) sepa cual de los tres frenos actuo.

    `dormir`/`reloj`/`pid_vivo`/`detener` son inyectables: las pruebas usan un JSONL que crece
    y fakes, nunca procesos reales.
    """
    ruta = Path(ruta_salida)
    marcador = ruta_marcador(ruta)
    marcador_iter = ruta_marcador_iteraciones(ruta)
    marcador_tiempo = ruta_marcador_tiempo(ruta)
    tope = float(tope)
    maximo = int(max_iteraciones) if max_iteraciones is not None else 0
    max_min = float(max_minutos) if max_minutos is not None else 0.0
    intervalo = max(0.05, float(intervalo))
    inicio = reloj()

    while True:
        if marcador.exists() or marcador_iter.exists() or marcador_tiempo.exists():
            if marcador.exists():
                estado, cual = _ESTADO_DETENIDO, marcador
            elif marcador_iter.exists():
                estado, cual = _ESTADO_DETENIDO_ITER, marcador_iter
            else:
                estado, cual = _ESTADO_DETENIDO_TIEMPO, marcador_tiempo
            return {
                "estado": estado,
                "detenido_por_tope": estado == _ESTADO_DETENIDO,
                "detenido_por_iteraciones": estado == _ESTADO_DETENIDO_ITER,
                "detenido_por_tiempo": estado == _ESTADO_DETENIDO_TIEMPO,
                "salida": str(ruta),
                "pid": pid,
                "marcador": str(cual),
                "costo_usd": costo_acumulado(ruta),
                "tope_usd": tope,
                "iteraciones": iteraciones_acumuladas(ruta),
                "max_iteraciones": maximo,
                "max_minutos": max_min,
            }
        if _hay_cierre(ruta) or (pid is not None and not pid_vivo(pid)):
            return {
                "estado": "terminado",
                "detenido_por_tope": False,
                "detenido_por_iteraciones": False,
                "detenido_por_tiempo": False,
                "salida": str(ruta),
                "pid": pid,
                "costo_usd": costo_acumulado(ruta),
                "tope_usd": tope,
                "iteraciones": iteraciones_acumuladas(ruta),
                "max_iteraciones": maximo,
                "max_minutos": max_min,
            }

        costo = costo_acumulado(ruta)
        if costo > tope:
            datos = detener_por_tope(ruta, pid, costo, tope, detener=detener)
            return {
                "estado": _ESTADO_DETENIDO,
                "detenido_por_tope": True,
                "detenido_por_iteraciones": False,
                "detenido_por_tiempo": False,
                "salida": str(ruta),
                "pid": pid,
                "marcador": str(marcador),
                "costo_usd": datos.get("costo_usd", costo),
                "tope_usd": tope,
                "iteraciones": iteraciones_acumuladas(ruta),
                "max_iteraciones": maximo,
                "max_minutos": max_min,
            }
        iteraciones = iteraciones_acumuladas(ruta)
        if maximo > 0 and iteraciones > maximo:
            datos = detener_por_iteraciones(ruta, pid, iteraciones, maximo, detener=detener)
            return {
                "estado": _ESTADO_DETENIDO_ITER,
                "detenido_por_tope": False,
                "detenido_por_iteraciones": True,
                "detenido_por_tiempo": False,
                "salida": str(ruta),
                "pid": pid,
                "marcador": str(marcador_iter),
                "costo_usd": costo,
                "tope_usd": tope,
                "iteraciones": datos.get("iteraciones", iteraciones),
                "max_iteraciones": maximo,
                "max_minutos": max_min,
            }
        # FRENO PRIMARIO: minutos desde el `ts` del `.meta.json` (sin `ts` no se frena, solo avisa).
        minutos = minutos_desde_meta(ruta)
        if max_min > 0 and minutos is not None and minutos >= max_min:
            datos = detener_por_tiempo(ruta, pid, minutos, max_min, detener=detener)
            return {
                "estado": _ESTADO_DETENIDO_TIEMPO,
                "detenido_por_tope": False,
                "detenido_por_iteraciones": False,
                "detenido_por_tiempo": True,
                "salida": str(ruta),
                "pid": pid,
                "marcador": str(marcador_tiempo),
                "costo_usd": costo,
                "tope_usd": tope,
                "iteraciones": iteraciones,
                "max_iteraciones": maximo,
                "max_minutos": max_min,
                "minutos": datos.get("minutos", minutos),
            }
        transcurrido = reloj() - inicio
        if max_segundos is not None and transcurrido >= max_segundos:
            return {
                "estado": "en_curso",
                "detenido_por_tope": False,
                "detenido_por_iteraciones": False,
                "detenido_por_tiempo": False,
                "salida": str(ruta),
                "pid": pid,
                "costo_usd": costo,
                "tope_usd": tope,
                "iteraciones": iteraciones,
                "max_iteraciones": maximo,
                "max_minutos": max_min,
                "segundos_esperados": round(transcurrido, 1),
            }

        espera = intervalo if max_segundos is None else min(intervalo, max(0.0, max_segundos - transcurrido))
        if espera <= 0:
            continue  # el reloj ya marco el vencimiento: se devuelve "en_curso" arriba
        dormir(espera)


# --- Reporte FinOps unificado (H-6) --------------------------------------------------------


def _fecha_lima_desde_ts(ts):
    """Fecha (YYYY-MM-DD) en Lima (UTC-5) de un `ts` epoch del ledger; None si no es valido."""
    try:
        return datetime.fromtimestamp(float(ts), tz=_LIMA).date().isoformat()
    except (TypeError, ValueError, OSError, OverflowError):
        return None


def _fecha_lima_de_texto(texto, sistema=None, agente=None):
    """Fecha (YYYY-MM-DD) en Lima (UTC-5) de un `timestamp_lima` de `finops_log`; None si no se puede parsear."""
    dt = tiempo_lima.parsear_timestamp_finops(texto, sistema=sistema, agente=agente)
    if dt is None:
        return None
    return dt.date().isoformat()


def _sesion_de_ledger(obj) -> str:
    """Sesion de una linea del ledger: `raiz` (la sesion raiz) o `despacho` (cualquier hijo).

    Encargo 29 (FinOps por sesion): `sesion_raiz`/`delegacion` escriben `sesion: "raiz"` en las
    lineas de la raiz; el resto de agentes (los despachos de un salto) no llevan ese campo y se
    cuentan como `despacho`. `finops_log` es su propio grupo (otra contabilidad).
    """
    if isinstance(obj, dict) and obj.get("sesion") == "raiz":
        return "raiz"
    return "despacho"


def _filas_agentes(ruta_ledger):
    """Filas normalizadas del ledger de agentes + cuantas lineas NO tienen costo registrado."""
    filas = []
    sin_costo = 0
    for obj in _iterar_jsonl(ruta_ledger):
        if not isinstance(obj, dict):
            continue
        costo = _a_float(obj.get("totalCost"))
        if costo is None:
            # Despacho en vuelo o cierre sin metricas: no suma, pero se informa aparte.
            if obj.get("estado") != _ESTADO_LANZADO:
                sin_costo += 1
            continue
        filas.append(
            {
                "fecha_lima": _fecha_lima_desde_ts(obj.get("ts")),
                "fuente": "agentes",
                "sistema": "agentes",
                "sesion": _sesion_de_ledger(obj),
                "rol": obj.get("agent_id") or obj.get("nombre_operativo") or "desconocido",
                "modelo": obj.get("modelo_cline") or obj.get("modelo_declarado") or "desconocido",
                "costo_usd": round(costo, 9),
            }
        )
    return filas, sin_costo


def _filas_finops(ruta_db):
    """Filas normalizadas de `finops_log` (SQLite en SOLO LECTURA) + estado de la fuente.

    Invariante C3: las filas `sistema='agentes'` son el MISMO dinero que el ledger de agentes (el
    cierre las espeja), asi que aqui se DESCARTAN y solo se cuentan en
    `estado["filas_agentes_excluidas"]`: el total del reporte no cambia por tener el espejo.
    """
    ruta = _DB_DEFAULT if ruta_db is None else Path(ruta_db)
    estado = {
        "ruta": str(ruta),
        "disponible": False,
        "motivo": None,
        "filas_agentes_excluidas": 0,
    }
    if not ruta.exists():
        estado["motivo"] = "el archivo no existe"
        return [], estado
    try:
        conexion = sqlite3.connect(f"{ruta.resolve().as_uri()}?mode=ro", uri=True, timeout=5)
    except sqlite3.Error as exc:
        estado["motivo"] = f"no se pudo abrir en solo lectura: {exc}"
        return [], estado
    try:
        crudas = conexion.execute(
            "SELECT timestamp_lima, sistema, agente, modelo, costo_usd FROM finops_log"
        ).fetchall()
    except sqlite3.Error as exc:
        estado["motivo"] = f"finops_log no legible: {exc}"
        return [], estado
    finally:
        conexion.close()
    filas = []
    agentes_excluidas = 0
    for timestamp_lima, sistema, agente, modelo, costo_usd in crudas:
        if (sistema or "").strip().lower() == "agentes":
            agentes_excluidas += 1  # ya contada en el ledger de agentes (C3): no se suma dos veces
            continue
        filas.append(
            {
                "fecha_lima": _fecha_lima_de_texto(
                    timestamp_lima, sistema=sistema, agente=agente
                ),
                "fuente": "finops_log",
                "sistema": sistema or "finops_log",
                "sesion": "finops_log",
                "rol": agente or "desconocido",
                "modelo": modelo or "desconocido",
                "costo_usd": round(_a_float(costo_usd) or 0.0, 9),
            }
        )
    estado["disponible"] = True
    estado["filas_agentes_excluidas"] = agentes_excluidas
    return filas, estado


def _sumar(filas, clave) -> dict:
    """Totales (US$, 6 decimales) agrupados por `clave`, ordenados por nombre."""
    totales: dict[str, float] = {}
    for fila in filas:
        grupo = fila.get(clave) or "desconocido"
        totales[grupo] = totales.get(grupo, 0.0) + fila["costo_usd"]
    return {grupo: round(total, 6) for grupo, total in sorted(totales.items())}


def reporte(ruta_ledger=None, ruta_db=None, desde=None, hasta=None, ruta_alertas=None) -> dict:
    """UNA sola vista de las dos contabilidades de costo (agentes + `finops_log`).

    Filas normalizadas `{fecha_lima, fuente ("agentes"|"finops_log"), sistema, sesion, rol, modelo,
    costo_usd}` y totales por dia, por rol, por modelo, por fuente, **por sesion** y general.

    - Agentes: ledger JSONL; `rol` = `agent_id`, `modelo` = `modelo_cline` o `modelo_declarado`
      y la fecha sale del `ts` epoch convertido a Lima (UTC-5). `sesion` (encargo 29) separa
      `raiz` (lineas con `sesion: "raiz"`, escritas por la sesion raiz) de `despacho` (el resto
      de agentes); `finops_log` es su propio grupo.
    - `finops_log`: SQLite abierto con URI `mode=ro` (nunca escribe); `rol` = `agente`.
      Si la base no existe o no se puede leer, el reporte lo dice y sigue.
      Las filas `sistema='agentes'` (espejo del ledger, C3) se excluyen y se cuentan aparte en
      `db["filas_agentes_excluidas"]`: el total general NO cambia por tener el espejo.
    - `desde`/`hasta` (YYYY-MM-DD) filtran por `fecha_lima`, ambos inclusive.
    - Las lineas del ledger sin `totalCost` no suman y se cuentan en `sin_costo_registrado`.
    - `ruta_alertas` (nuevo, al final para no romper llamadas): archivo de alertas locales de
      procedencia rechazada; su resumen viaja en la clave `alertas`.
    """
    filas_agentes, sin_costo = _filas_agentes(_LEDGER_DEFAULT if ruta_ledger is None else Path(ruta_ledger))
    filas_finops, estado_db = _filas_finops(ruta_db)
    filas = filas_agentes + filas_finops
    if desde:
        filas = [f for f in filas if (f["fecha_lima"] or "") >= desde]
    if hasta:
        filas = [f for f in filas if (f["fecha_lima"] or "") <= hasta]
    return {
        "desde": desde,
        "hasta": hasta,
        "filas": filas,
        "n_filas": len(filas),
        "totales": {
            "por_dia": _sumar(filas, "fecha_lima"),
            "por_rol": _sumar(filas, "rol"),
            "por_modelo": _sumar(filas, "modelo"),
            "por_fuente": _sumar(filas, "fuente"),
            "por_sesion": _sumar(filas, "sesion"),
            "general": round(sum(f["costo_usd"] for f in filas), 6),
        },
        "sin_costo_registrado": sin_costo,
        "db": estado_db,
        "alertas": _alertas(ruta_alertas),
    }


def _alertas(ruta) -> dict:
    """Resumen de solo lectura de `alertas_despachos.jsonl` (procedencia rechazada).

    Tolerante por diseno: archivo ausente => `disponible: False`; lineas corruptas se ignoran.
    Devuelve `{ruta, disponible, n, por_estado, ultima_ts}`.
    """
    destino = Path(_ALERTAS_DEFAULT if ruta is None else ruta)
    vacio = {"ruta": str(destino), "disponible": False, "n": 0, "por_estado": {}, "ultima_ts": None}
    if not destino.exists():
        return vacio
    por_estado: dict[str, int] = {}
    total = 0
    ultima = None
    try:
        with open(destino, encoding="utf-8") as f:
            for linea in f:
                try:
                    registro = json.loads(linea)
                except json.JSONDecodeError:
                    continue
                if not isinstance(registro, dict):
                    continue
                total += 1
                estado = registro.get("estado") or "desconocido"
                por_estado[estado] = por_estado.get(estado, 0) + 1
                ts = registro.get("ts")
                if isinstance(ts, (int, float)) and not isinstance(ts, bool):
                    ultima = ts if ultima is None else max(ultima, ts)
    except OSError:
        return vacio
    return {
        "ruta": str(destino),
        "disponible": True,
        "n": total,
        "por_estado": dict(sorted(por_estado.items())),
        "ultima_ts": ultima,
    }


# --- CLI -----------------------------------------------------------------------------------


def _bloque(titulo, totales, ancho=38) -> list[str]:
    """Lineas de un bloque de totales (`titulo:` + una linea por grupo)."""
    if not totales:
        return [f"{titulo}: (sin filas)"]
    lineas = [f"{titulo}:"]
    lineas += [f"  {grupo:<{ancho}} US$ {total:.6f}" for grupo, total in totales.items()]
    return lineas


def formatear_reporte(datos) -> str:
    """Tabla de texto del reporte (por defecto en la CLI; `--json` da el dict crudo)."""
    desde = datos.get("desde") or "(inicio)"
    hasta = datos.get("hasta") or "(hoy)"
    lineas = [
        "Reporte FinOps unificado (agentes + finops_log)",
        (
            f"Periodo: {desde} .. {hasta} | filas con costo: {datos['n_filas']} "
            f"| total: US$ {datos['totales']['general']:.6f}"
        ),
        "",
    ]
    lineas += _bloque("Por fuente", datos["totales"]["por_fuente"])
    lineas.append("")
    lineas += _bloque("Por sesion (raiz | despacho | finops_log)", datos["totales"]["por_sesion"])
    lineas.append("")
    lineas += _bloque("Por dia (Lima, UTC-5)", datos["totales"]["por_dia"])
    lineas.append("")
    lineas += _bloque("Por rol", datos["totales"]["por_rol"])
    lineas.append("")
    lineas += _bloque("Por modelo", datos["totales"]["por_modelo"])
    lineas.append("")
    lineas.append(f"Lineas del ledger sin costo registrado: {datos['sin_costo_registrado']}")
    db = datos.get("db") or {}
    if db.get("disponible"):
        lineas.append(f"finops_log: {db.get('ruta')} (leida en solo lectura)")
        lineas.append(
            "filas de finops_log con sistema='agentes' ya contadas en el ledger de agentes: "
            f"{db.get('filas_agentes_excluidas', 0)} (no se suman)"
        )
    else:
        lineas.append(
            f"finops_log: NO disponible ({db.get('motivo')}); "
            "el reporte continua solo con el ledger de agentes"
        )
    alertas = datos.get("alertas") or {}
    if alertas.get("disponible"):
        lineas.append(
            f"Alertas locales (procedencia rechazada): {alertas.get('n')} | {alertas.get('ruta')}"
        )
    else:
        lineas.append(f"Alertas locales: no hay archivo en {alertas.get('ruta')}")
    return "\n".join(lineas)


def _main(argv=None):
    """CLI: `reporte` (tabla/JSON de las dos fuentes) y `vigilar` (tope de un despacho)."""
    from src.core.consola import habilitar_utf8

    habilitar_utf8()  # UTF-8 en consola cp1252 de Windows

    parser = argparse.ArgumentParser(
        prog="python -m src.core.presupuesto",
        description="Tope de costo ejecutable y reporte FinOps unificado (S2.21).",
    )
    sub = parser.add_subparsers(dest="comando", required=True)

    rep = sub.add_parser("reporte", help="Totales de las dos contabilidades (agentes + finops_log)")
    rep.add_argument("--desde", metavar="AAAA-MM-DD", default=None, help="Fecha inicial (inclusive)")
    rep.add_argument("--hasta", metavar="AAAA-MM-DD", default=None, help="Fecha final (inclusive)")
    rep.add_argument("--json", action="store_true", help="Salida JSON (por defecto, tabla de texto)")
    rep.add_argument("--ledger", metavar="RUTA", default=None, help="Ledger de agentes (JSONL)")
    rep.add_argument("--db", metavar="RUTA", default=None, help="Base con finops_log (solo lectura)")

    vig = sub.add_parser("vigilar", help="Vigila un despacho y lo detiene si supera el tope")
    vig.add_argument("--salida", metavar="RUTA", required=True, help="Salida JSONL del hijo")
    vig.add_argument("--pid", type=int, required=True, help="PID del hijo (se mata su arbol)")
    vig.add_argument("--tope", type=float, required=True, help="Tope del despacho en US$")
    vig.add_argument(
        "--max-iteraciones",
        type=int,
        default=None,
        metavar="N",
        help=(
            "Iteraciones maximas del arbol antes de detenerlo "
            "(default: max_iteraciones_por_despacho de config_presupuesto.json; <= 0 no frena)"
        ),
    )
    vig.add_argument(
        "--max-minutos",
        type=float,
        default=None,
        metavar="MIN",
        help=(
            "Minutos maximos del despacho antes de detenerlo, contados desde el `ts` de su "
            "meta.json (default: max_minutos_por_despacho de config_presupuesto.json; <= 0 no frena)"
        ),
    )

    vig.add_argument("--intervalo", type=float, default=None, help="Segundos entre sondeos")
    vig.add_argument("--max-espera", type=float, default=None, help="Salir tras N segundos")

    args = parser.parse_args(argv)

    if args.comando == "reporte":
        datos = reporte(args.ledger, args.db, desde=args.desde, hasta=args.hasta)
        if args.json:
            print(json.dumps(datos, ensure_ascii=False, indent=2))
        else:
            print(formatear_reporte(datos))
        return 0

    intervalo = args.intervalo if args.intervalo is not None else intervalo_vigilancia()
    maximo = args.max_iteraciones if args.max_iteraciones is not None else max_iteraciones()
    max_min = args.max_minutos if args.max_minutos is not None else max_minutos()
    resultado = vigilar(
        args.salida,
        args.pid,
        args.tope,
        intervalo=intervalo,
        max_segundos=args.max_espera,
        max_iteraciones=maximo,
        max_minutos=max_min,
    )
    print(json.dumps(resultado, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(_main())
