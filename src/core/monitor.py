"""Frenos ejecutables del despacho, espera del hijo y modo `--monitor`.

Responsabilidad unica: comprobar desde FUERA del hijo que el arbol no se pase del tope de costo ni
del limite de iteraciones (dejando los marcadores `deleg_<tag>.tope.json` y
`deleg_<tag>.iteraciones.json`, idempotentes entre el vigilante y las cuatro vias de espera), lanzar
el proceso vigilante de `presupuesto vigilar` y esperar al hijo de forma ACOTADA.

El modo `--monitor` existe porque el orquestador no debe vigilar repitiendo comandos de shell
identicos: el guard anti-bucle del arnes los corta. Aqui la espera ocurre DENTRO de Python, en una
sola invocacion, y sale en cuanto aparece el evento `done` del hijo.

Esta separado del lanzamiento porque la espera y los frenos son ortogonales a construir el comando:
lo usan `runner` (espera del `--detach` y via sincrona) y la fachada `delegacion` (`--monitor`).
"""

from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

from src.core import presupuesto
from src.core.cierre import _resultado_detenido, _tope_y_pid_de_meta, cerrar_despacho
from src.core.cortacircuito import entorno_hijo
from src.core.eventos import (
    _tag_desde_ruta,
    buscar_evento_done,
    buscar_run_result,
    extraer_resumen_parcial,
    formatear_parcial,
)
from src.core.ledger import ESTADOS_COMPLETADOS
from src.core.logging_config import get_logger
from src.core.qa_verificador import redactar_linea

logger = get_logger("Delegacion")

# Raiz del proyecto (monitor.py esta en src/core/)
_ROOT = Path(__file__).resolve().parents[2]


# --- Tope de costo EJECUTABLE por despacho (S2.21, H-5) ---
# cline-cli 3.0.76 no tiene flag de tope: se hace cumplir desde FUERA. El vigilante (proceso
# aparte, `presupuesto vigilar`) y la espera del despacho comprueban el `totalCost` acumulado
# contra el tope y detienen el arbol del hijo. El marcador `deleg_<tag>.tope.json` los hace
# idempotentes entre si (solo el primero mata).
# Encargo 26: el freno de ITERACIONES deja de ser una frase de las reglas y se vuelve ejecutable
# por las mismas cuatro vias (vigilante, espera del --detach, --monitor y via sincrona), con su
# propio marcador `deleg_<tag>.iteraciones.json` y el estado `detenido_por_iteraciones`.
_SIGUE_CORRIENDO = object()

# Gracia tras vencer la ventana de `--detach --espera N` (27-dic-2026): el hijo puede cerrar JUSTO
# despues (medido: `agy-gemini` fallo con `acciones_denegadas_headless` a los 18,5 s con `--espera 18`,
# 0,5 s tarde). Sin gracia el resultado salia sin `returncode`, la cascada de bolsas se suprimia y el
# despacho quedaba `fallido` con costo 0 (`logs/desp_arq2.out.txt`). 1,0 s = doble del retraso medido,
# y deja el `--detach --espera 18` muy por debajo del corte de ~30 s del shell.
GRACIA_CIERRE_VENTANA = 1.0


def _supera_tope(ruta_salida, tope_usd, pid) -> bool:
    """True si el costo acumulado ya supera el tope (deja el marcador y detiene el arbol)."""
    if tope_usd is None:
        return False
    if presupuesto.ruta_marcador(ruta_salida).exists():
        return True
    costo = presupuesto.costo_acumulado(ruta_salida)
    if costo <= tope_usd:
        return False
    logger.warning(f"Tope de costo superado: US$ {costo:.6f} > US$ {tope_usd:.6f} (pid={pid})")
    presupuesto.detener_por_tope(
        ruta_salida, pid, costo, tope_usd, detener=presupuesto.detener_proceso
    )
    return True


def _supera_iteraciones(ruta_salida, maximo, pid) -> bool:
    """True si el arbol ya supero `maximo` iteraciones (deja el marcador y detiene el arbol).

    Espejo de `_supera_tope`: `maximo` falsy (None o 0) desactiva el freno y, si el marcador ya
    existe, devuelve True sin volver a matar (idempotente con el vigilante y el monitor).
    `detener_proceso` se resuelve EN LA LLAMADA (no en el `def`) para que las pruebas lo puedan
    monkeypatchear: asi nunca se mata un proceso real.
    """
    if not maximo:
        return False
    if presupuesto.ruta_marcador_iteraciones(ruta_salida).exists():
        return True
    iteraciones = presupuesto.iteraciones_acumuladas(ruta_salida)
    if iteraciones <= maximo:
        return False
    logger.warning(f"Limite de iteraciones superado: {iteraciones} > {maximo} (pid={pid})")
    presupuesto.detener_por_iteraciones(
        ruta_salida, pid, iteraciones, maximo, detener=presupuesto.detener_proceso
    )
    return True


def _supera_tiempo(ruta_salida, max_minutos, pid, inicio=None) -> bool:
    """True si el despacho ya supero `max_minutos` (deja el marcador de tiempo y detiene el arbol).

    Espejo de `_supera_iteraciones` para el FRENO PRIMARIO (26-dic-2026): `max_minutos` falsy
    (None o 0) desactiva el freno y, si el marcador ya existe, devuelve True sin volver a matar
    (idempotente con el vigilante y el monitor).

    Los minutos salen del `ts` del `.meta.json` (`presupuesto.minutos_desde_meta`). `inicio` es un
    `time.monotonic()` opcional: la via SINCRONA todavia no tiene `.meta.json` (se escribe al
    cerrar), asi que `_esperar_hijo` aporta su propio reloj y se toma el mayor de los dos. Sin
    ninguna de las dos fuentes NO se frena (nunca se inventa el inicio).
    `detener_proceso` se resuelve EN LA LLAMADA (no en el `def`) para que las pruebas lo puedan
    monkeypatchear: asi nunca se mata un proceso real.
    """
    if not max_minutos:
        return False
    if presupuesto.ruta_marcador_tiempo(ruta_salida).exists():
        return True
    minutos = presupuesto.minutos_desde_meta(ruta_salida)
    if inicio is not None:
        propios = (time.monotonic() - inicio) / 60.0
        minutos = propios if minutos is None else max(minutos, propios)
    if minutos is None or minutos <= float(max_minutos):
        return False
    logger.warning(
        f"Limite de tiempo superado: {minutos:.1f} min > {float(max_minutos):g} min (pid={pid})"
    )
    presupuesto.detener_por_tiempo(
        ruta_salida, pid, minutos, max_minutos, detener=presupuesto.detener_proceso
    )
    return True


def _esperar_hijo(
    proc, ruta_salida, tope_usd, espera, intervalo=2.0, max_iteraciones=None, max_minutos=None,
    gracia_cierre=0.0,
):
    """Espera al hijo en tramos de `intervalo`, comprobando el tiempo, el costo y las iteraciones.

    `espera` falsy = sin limite (modo sincrono): bloquea hasta que el hijo termine.
    Devuelve el returncode, o `_SIGUE_CORRIENDO` si vencio la ventana (o no murio tras el freno).

    `gracia_cierre` (27-dic-2026, solo `--detach`): al vencer la ventana el hijo puede cerrar unas
    decimas despues (medido: agy fallo a los 18,5 s con `--espera 18`); si se indica, se re-chequea
    el proceso y se le da esa gracia (`_esperar_cierre_en_gracia`) antes de declararlo en curso.
    El modo sincrono no la usa (0): tras vencer su ventana el hijo se mata, no se espera.

    El freno por TIEMPO lleva su PROPIO `time.monotonic()`: es la unica via que tambien cubre el
    despacho SINCRONO, que no tiene `.meta.json` hasta que cierra (`_supera_tiempo` toma el mayor
    entre esos minutos y los del meta).
    """
    inicio = time.monotonic()
    while True:
        restante = None if not espera else espera - (time.monotonic() - inicio)
        if restante is not None and restante <= 0:
            # Carrera del 27-dic-2026: el hijo puede haber cerrado JUSTO al vencer la ventana (agy
            # fallo a los 18,5 s con `--espera 18`). Antes se devolvia `_SIGUE_CORRIENDO` sin mirar
            # el proceso: el resultado salia sin `returncode` y la cascada de bolsas se quedaba en
            # `fallido` con costo 0. Se re-chequea y, si el llamador lo pide, se concede la gracia.
            codigo = proc.poll()
            if codigo is None and gracia_cierre:
                codigo = _esperar_cierre_en_gracia(proc, gracia=gracia_cierre)
            return _SIGUE_CORRIENDO if codigo is None else codigo
        try:
            return proc.wait(timeout=intervalo if restante is None else min(intervalo, restante))
        except subprocess.TimeoutExpired:
            if _supera_tope(ruta_salida, tope_usd, proc.pid):
                try:
                    return proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    return _SIGUE_CORRIENDO
            if _supera_iteraciones(ruta_salida, max_iteraciones, proc.pid):
                try:
                    return proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    return _SIGUE_CORRIENDO
            if _supera_tiempo(ruta_salida, max_minutos, proc.pid, inicio=inicio):
                try:
                    return proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    return _SIGUE_CORRIENDO
            time.sleep(0.05)  # solo relevante con procesos falsos (wait real ya espero)


def _esperar_cierre_en_gracia(proc, gracia=GRACIA_CIERRE_VENTANA, intervalo=0.1):
    """Espera hasta `gracia` segundos a que el hijo cierre JUSTO despues de vencer la ventana.

    Carrera del 27-dic-2026 (`logs/desp_arq2.out.txt` vs `logs/desp_prog2.out.txt`): con
    `--detach --espera 18` el hijo de `agy-gemini` fallo con `acciones_denegadas_headless` a los
    18,5 s. La ventana ya habia vencido, `_esperar_hijo` devolvio `_SIGUE_CORRIENDO`, el resultado
    salio SIN `returncode` y `bolsas_motores.evaluar_fallback_tras_ejecucion` suprimio la cascada
    (un hijo que "sigue corriendo" no puede saltar de bolsa): el despacho quedo `fallido` con
    costo 0 y la bolsa siguiente nunca se intento.

    Esta espera CORTA y ACOTADA convierte ese "casi terminado" en su cierre real, para que la
    cascada decida con el resultado verdadero. Devuelve el `returncode` si el hijo cerro dentro de
    la gracia, o `_SIGUE_CORRIENDO` si sigue vivo (el despacho se deja en segundo plano, como antes).
    """
    if not gracia or float(gracia) <= 0:
        codigo = proc.poll()
        return _SIGUE_CORRIENDO if codigo is None else codigo
    intervalo = max(0.01, float(intervalo))
    fin = time.monotonic() + float(gracia)
    while True:
        codigo = proc.poll()
        if codigo is not None:
            return codigo
        restante = fin - time.monotonic()
        if restante <= 0:
            return _SIGUE_CORRIENDO
        try:
            return proc.wait(timeout=min(intervalo, restante))
        except subprocess.TimeoutExpired:
            continue


def _lanzar_vigilante(
    ruta_salida, pid, tope_usd, profundidad, max_iteraciones=None, env=None, max_minutos=None
):
    """Lanza `python -m src.core.presupuesto vigilar` en segundo plano (muere con el hijo).

    `env` permite pasar el entorno de una SESION RAIZ (`sesion_raiz.entorno_raiz()`, sin
    `ECOSISTEMA_DELEGATION_*`); por defecto se usa el del hijo (profundidad incrementada).
    `max_minutos` viaja como `--max-minutos` (freno primario; el vigilante lo mide desde el `ts`
    del `.meta.json`).
    """
    cmd = [
        sys.executable, "-m", "src.core.presupuesto", "vigilar",
        "--salida", str(ruta_salida),
        "--pid", str(pid),
        "--tope", str(tope_usd),
        "--intervalo", str(presupuesto.intervalo_vigilancia()),
    ]
    if max_iteraciones:
        cmd += ["--max-iteraciones", str(int(max_iteraciones))]
    if max_minutos:
        cmd += ["--max-minutos", str(float(max_minutos))]

    try:
        return subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env=entorno_hijo(profundidad) if env is None else env,
            cwd=str(_ROOT),
        )
    except OSError as exc:  # el tope se sigue vigilando desde la espera del despacho
        logger.warning(f"No se pudo lanzar el vigilante de presupuesto: {exc}")
        return None


# --- Monitoreo acotado de un despacho en segundo plano (anti-bucle del arnes) ---
# El orquestador NO debe vigilar un despacho --detach repitiendo comandos de shell IDENTICOS
# (Start-Sleep + tail/Get-Content): el guard anti-bucle del arnes los corta y pide intervencion
# del usuario. Este modo hace la espera DENTRO de Python (una sola invocacion) y sale EN CUANTO
# aparece el evento `done` del hijo.

# Espera maxima de UNA llamada al monitor (encargo 27). El sondeo ocurre DENTRO de Python, asi que
# una espera larga no necesita comandos de shell repetidos (que el arnes corta a las 5 llamadas
# identicas). Medido en el encargo 27: la herramienta de comandos del orquestador corta a 30 s, por
# eso la recomendacion operativa es quedarse por debajo de ese corte; 1200 s es el techo duro.
MAX_ESPERA_MONITOR = 1200
_ESTADOS_CORTADOS = ("detenido_por_iteraciones", "detenido_por_tope", "detenido_por_tiempo")

# Texto final del hijo en el compacto (encargo 32): la raiz gastaba una iteracion extra leyendo
# el log con `Get-Content -Tail 40` despues de un `--monitor --compacto` que ya decia `completado`.
# El compacto trae ahora `respuesta`, acotada para no romper la linea JSON barata: 1200 caracteres
# con marca de truncado y redactada con `qa_verificador.redactar_linea` (cero claves en el chat).
MAX_RESPUESTA_COMPACTA = 1200
_MARCA_TRUNCADO = "…[truncado]"


def _respuesta_final(ruta_salida, maximo=MAX_RESPUESTA_COMPACTA):
    """Texto final del hijo, acotado a `maximo` (None = sin recorte) y redactado.

    Fuente fiable: el `text` del ULTIMO `run_result` (cierre del proceso, lo que el hijo entrego
    de verdad); si esa salida antigua no trae `text`, se usa el `texto` del evento `done`
    (`buscar_evento_done` ya prioriza `done` y cae al `run_result` como respaldo).
    Se recorta a `maximo` caracteres (con `_MARCA_TRUNCADO`; `None`/0 = sin recorte, para el buzon
    de ordenes, que necesita el texto COMPLETO para partirlo en varios mensajes de Telegram) y se
    pasa por `redactar_linea` para que ningun token/clave acabe en la linea del monitor.
    """
    run_result = buscar_run_result(ruta_salida)
    texto = run_result.get("text") if isinstance(run_result, dict) else None
    if not texto:
        evento = buscar_evento_done(ruta_salida)
        texto = (evento or {}).get("texto")
    texto = (texto or "").strip()
    if not texto:
        return None
    if maximo and len(texto) > int(maximo):
        texto = texto[: int(maximo)] + _MARCA_TRUNCADO
    return redactar_linea(texto)


def texto_final(ruta_salida, maximo=None):
    """Texto final COMPLETO del hijo (sin el recorte de 1200 del monitor compacto).

    Mismo origen que `_respuesta_final` (`run_result.text`, respaldo `done.text`), redactado y sin
    tope por defecto. Lo usa el buzon de ordenes para responder por Telegram lo que el hijo dijo de
    verdad, partido en varios mensajes (S2.32). Devuelve None si el archivo no existe o no trae
    texto: quien llama decide el respaldo.
    """
    return _respuesta_final(ruta_salida, maximo=maximo)



def _max_espera_valida(valor):
    """`--max-espera` del monitor: segundos en 0..MAX_ESPERA_MONITOR (tipo de argparse).

    Un valor fuera de rango se rechaza con un error claro en vez de esperar de menos en silencio.
    """
    import argparse

    try:
        segundos = float(valor)
    except (TypeError, ValueError):
        raise argparse.ArgumentTypeError(
            f"--max-espera: '{valor}' no es un numero de segundos"
        ) from None
    if segundos < 0 or segundos > MAX_ESPERA_MONITOR:
        raise argparse.ArgumentTypeError(
            f"--max-espera: {segundos:g} s fuera de rango (0..{MAX_ESPERA_MONITOR} s)"
        )
    return segundos


def monitorizar_salida(ruta_salida, max_espera=25, intervalo=2.0, clave=None, dormir=None, reloj=None):
    """Espera ACOTADAMENTE a que el hijo termine; sale EN CUANTO aparece su evento `done`.

    Sustituye la vigilancia del orquestador por `Start-Sleep` + `tail` repetidos: esos comandos
    IDENTICOS disparan el guard anti-bucle del arnes, que corta la corrida y pide intervencion
    del usuario. Aqui la espera ocurre DENTRO de Python, en una sola invocacion.

    Devuelve un dict:
      - completado=True  -> evento `done` presente: incluye `evento` (con `evento.texto`). Con
        `cierre`, True solo si el estado del cierre esta en ESTADOS_COMPLETADOS (procedencia
        verificada o completado sin verificar).
      - completado=False -> `estado` = "en_curso" (aun corre), "sin_salida" (no existe el
        archivo todavia), "detenido_por_tope", "detenido_por_iteraciones" o
        "detenido_por_tiempo": incluye `salida` y `clave` para volver a monitorear.

    Topes (S2.21, encargo 26 y 26-dic-2026): en cada vuelta se comprueban el `costo_acumulado` y
    las `iteraciones_acumuladas` contra el `tope_usd` y el `max_iteraciones` de `meta.json` (doble
    seguro con el vigilante; idempotente por los marcadores). Si cualquiera de los TRES marcadores
    ya existe (tope, iteraciones o tiempo), el despacho se cierra con su estado aunque el `done`
    haya llegado. El freno por tiempo lo aplica el vigilante/la espera (aqui solo se LEE su
    marcador, para no duplicar la decision).

    `clave`: clave de idempotencia del despacho (la devuelve el modo --detach). Si no se indica,
    se deriva el tag de la propia RUTA_SALIDA (`deleg_<tag>.out.json`).
    `dormir`/`reloj` son inyectables para un test hermetico (por defecto time.sleep/monotonic).
    """
    dormir = time.sleep if dormir is None else dormir
    reloj = time.monotonic if reloj is None else reloj

    ruta = Path(ruta_salida)
    clave = clave if clave is not None else _tag_desde_ruta(ruta)
    max_espera = max(0.0, float(max_espera))
    intervalo = max(0.05, float(intervalo))
    inicio = reloj()
    tope_usd, max_iteraciones, pid = _tope_y_pid_de_meta(ruta)

    while True:
        if (
            presupuesto.ruta_marcador(ruta).exists()
            or presupuesto.ruta_marcador_iteraciones(ruta).exists()
            or presupuesto.ruta_marcador_tiempo(ruta).exists()
        ):
            if presupuesto.ruta_marcador(ruta).exists():
                estado = "detenido_por_tope"
            elif presupuesto.ruta_marcador_iteraciones(ruta).exists():
                estado = "detenido_por_iteraciones"
            else:
                estado = "detenido_por_tiempo"
            return _resultado_detenido(ruta, clave, dormir, reloj, estado=estado)
        evento = buscar_evento_done(ruta)
        if evento is not None:
            resultado = {
                "completado": True,
                "estado": "completado",
                "salida": str(ruta),
                "clave": clave,
                "evento": evento,
            }
            cierre = cerrar_despacho(ruta, dormir=dormir, reloj=reloj)
            if cierre is not None:
                resultado["cierre"] = cierre
                resultado["estado"] = cierre["estado"]
                resultado["completado"] = cierre["estado"] in ESTADOS_COMPLETADOS
            return resultado
        if _supera_tope(ruta, tope_usd, pid):
            return _resultado_detenido(ruta, clave, dormir, reloj)
        if _supera_iteraciones(ruta, max_iteraciones, pid):
            return _resultado_detenido(ruta, clave, dormir, reloj, estado="detenido_por_iteraciones")
        transcurrido = reloj() - inicio
        if transcurrido >= max_espera:
            return {
                "completado": False,
                "estado": "en_curso" if ruta.exists() else "sin_salida",
                "salida": str(ruta),
                "clave": clave,
                "segundos_esperados": round(transcurrido, 1),
            }
        dormir(min(intervalo, max_espera - transcurrido))


def monitorizar_compacto(ruta_salida, max_espera=25, intervalo=2.0, clave=None, dormir=None, reloj=None):
    """Monitor de UNA linea JSON (`--monitor --compacto`): esperas baratas del orquestador.

    Encargo 29: el shell del orquestador corta la LLAMADA a los 30 s (medido: dos comandos de
    18 s encadenados en una llamada se cortaron a los 30 s), asi que cada llamada debe costar
    poco y devolver lo justo. Este modo hace la misma espera acotada que `monitorizar_salida`
    (sale EN CUANTO el hijo cierra) pero imprime un solo objeto corto, sin el JSON indentado ni
    el evento crudo del hijo:

      estado, completado, clave, iteraciones, costo_usd (acumulados del hijo, leidos con
      `presupuesto.iteraciones_acumuladas`/`presupuesto.costo_acumulado`), segundos_esperados,
      salida (para volver a vigilar) y, si el despacho cerro, `cierre` (estado del cierre) y
      `procedencia`.

    Encargo 32: si el hijo YA CERRO (evento `done` o cierre escrito), la linea incluye ademas
    `respuesta` = su texto final (ver `_respuesta_final`: ultimo `run_result.text`, respaldo
    `done.text`), truncado a `MAX_RESPUESTA_COMPACTA` caracteres con marca y redactado con
    `redactar_linea`. Asi la raiz no gasta una iteracion extra leyendo el log. Sin hijo cerrado
    no hay `respuesta`.

    `dormir`/`reloj` son inyectables para que las pruebas sean hermeticas. El modo sin
    `--compacto` de `--monitor` no cambia.
    """
    reloj = time.monotonic if reloj is None else reloj
    inicio = reloj()
    resultado = monitorizar_salida(
        ruta_salida,
        max_espera=max_espera,
        intervalo=intervalo,
        clave=clave,
        dormir=dormir,
        reloj=reloj,
    )
    transcurrido = round(max(0.0, reloj() - inicio), 1)
    cierre = resultado.get("cierre") or {}
    costo = presupuesto.costo_acumulado(ruta_salida)
    if costo <= 0:
        # Hijo matado antes de emitir `usage`: el costo real queda en el marcador/cierre.
        costo = float(cierre.get("costo_usd") or cierre.get("totalCost") or 0.0)
    resumen = {
        "estado": resultado.get("estado"),
        "completado": bool(resultado.get("completado")),
        "clave": resultado.get("clave"),
        "iteraciones": presupuesto.iteraciones_acumuladas(ruta_salida),
        "costo_usd": round(float(costo), 6),
        "segundos_esperados": transcurrido,
        "salida": str(ruta_salida),
        "cierre": cierre.get("estado"),
        "procedencia": cierre.get("procedencia"),
    }
    # Encargo 32: el hijo ya cerro (done o cierre escrito) => la linea trae su texto final.
    # S2.34 (F1): si la procedencia fue rechazada (MISMATCH / ROL_DESCONOCIDO), jamas se entrega
    # el texto del hijo como respuesta valida.
    estado_res = resultado.get("estado")
    if estado_res in _ESTADOS_CORTADOS:
        agent_id = cierre.get("agent_id") if isinstance(cierre, dict) else None
        incluir_texto = str(agent_id or "").strip().lower() not in (
            "consulta-genealogia",
            "rol-genealogista",
        )
        parcial = cierre.get("parcial") if isinstance(cierre, dict) else None
        if not isinstance(parcial, dict):
            parcial = extraer_resumen_parcial(
                ruta_salida,
                iteraciones=resumen["iteraciones"],
                incluir_texto=incluir_texto,
            )
        elif not incluir_texto:
            parcial = {**parcial, "ultimo_texto": None}
        resumen["incompleto"] = True
        resumen["parcial"] = parcial
        resumen["respuesta"] = formatear_parcial(
            estado_res,
            parcial,
            incluir_texto=incluir_texto,
            max_largo=MAX_RESPUESTA_COMPACTA,
        )
    elif estado_res == "detenido_por_barrera":
        barrera = cierre.get("barrera") if isinstance(cierre, dict) and isinstance(cierre.get("barrera"), dict) else {}
        regla = str(barrera.get("regla") or "regla").strip() or "regla"
        if barrera:
            resumen["barrera"] = barrera
        resumen["respuesta"] = (
            f"Bloqueado por la barrera F2 ({regla}). Requiere autorización de Nexo/Jeremy."
        )
    elif (
        (resultado.get("evento") is not None or resultado.get("cierre") is not None)
        and estado_res != "procedencia_rechazada"
    ):
        respuesta = _respuesta_final(ruta_salida)
        if respuesta:
            resumen["respuesta"] = respuesta
    return resumen
