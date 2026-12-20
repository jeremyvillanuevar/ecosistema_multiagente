"""Cierre del ciclo de un despacho: exito, procedencia del modelo y anotacion en el ledger.

Responsabilidad unica: dado el archivo de salida de un hijo (`deleg_<tag>.out.json`) y sus rutas
hermanas, decidir en que estado quedo el despacho (`completado`, `completado_no_verificado`,
`procedencia_rechazada`, `fallido`, `detenido_por_tope`, `detenido_por_iteraciones`,
`detenido_por_barrera`), verificar la
procedencia del modelo (el declarado en el SSOT frente al que Cline informo de verdad) y anotar el
resultado en el ledger para que la idempotencia funcione. Es idempotente: la primera llamada escribe
`deleg_<tag>.cierre.json` y las siguientes devuelven ese mismo contenido.

Esta separado del lanzamiento porque el cierre llega DESPUES (el hijo puede terminar fuera de la
ventana de espera) y lo consultan tres caminos: el `--detach`, el `--monitor` y la retencion. Lo usan
`monitor`, `runner` y la fachada `delegacion`.

C3 (H-6): ademas espeja el costo real del despacho en `finops_log` (`sistema='agentes'`), de forma
fail-soft y sin cambiar el contenido del `deleg_<tag>.cierre.json`.
"""

from __future__ import annotations

import html
import json
import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from src.core import (
    archivo_despachos,
    bolsas_motores,
    buzon_telegram,
    finops_agentes,
    presupuesto,
)
from src.core.eventos import (
    _extras_de_tope,
    _ruta_hermana,
    buscar_bloqueo_barrera,
    buscar_evento_done,
    buscar_modelo_despacho,
    buscar_run_result,
    extraer_metricas,
    extraer_resumen_parcial,
)
from src.core.gate_modelos import (
    procedencia_por_corte,
    registrar_procedencia,
    verificar_procedencia_evento,
)
from src.core.ledger import (
    anotar_despacho,
    liberar_lock_workspace,
    registrar_alerta_procedencia,
)
from src.core.logging_config import get_logger

logger = get_logger("Delegacion")

ENV_AVISO_MISMATCH = "ECOSISTEMA_AVISO_MISMATCH"
_VALORES_DESACTIVADO = ("0", "false", "no", "off")
ZONA_LIMA = timezone(timedelta(hours=-5))


def aviso_mismatch_habilitado() -> bool:
    """True salvo que `ECOSISTEMA_AVISO_MISMATCH` apague el aviso (`0`/`false`/`no`/`off`)."""
    valor = (os.environ.get(ENV_AVISO_MISMATCH) or "").strip().lower()
    return valor not in _VALORES_DESACTIVADO


def _hora_lima(ahora=None) -> str:
    """`AAAA-MM-DD HH:MM (Lima)` para el aviso corto."""
    if ahora is None:
        momento = datetime.now(ZONA_LIMA)
    elif isinstance(ahora, datetime):
        momento = ahora if ahora.tzinfo is not None else ahora.replace(tzinfo=ZONA_LIMA)
        momento = momento.astimezone(ZONA_LIMA)
    else:
        momento = datetime.fromtimestamp(float(ahora), ZONA_LIMA)
    return momento.strftime("%Y-%m-%d %H:%M") + " (Lima)"


def _costo_texto(cierre) -> str:
    """Formatea `US$X.XXXXXX` si el costo es numerico; si no, `no conocido`."""
    valor = cierre.get("costo_usd")
    if valor is None:
        valor = cierre.get("totalCost")
    if isinstance(valor, bool) or valor is None:
        return "no conocido"
    try:
        return f"US${float(valor):.6f}"
    except (TypeError, ValueError):
        return "no conocido"


def formatear_aviso_procedencia(cierre, ahora=None) -> str:
    """Aviso corto para Telegram ante `procedencia_rechazada` (sin secretos ni genealogia).

    Solo incluye metadatos operativos: rol, veredicto, modelo declarado, modelo real (con
    provider si existe), costo si se conoce, clave corta del despacho y hora de Lima. Jamas
    incluye la tarea ni la respuesta del hijo.
    """
    datos = cierre or {}
    rol = html.escape(str(datos.get("agent_id") or "desconocido"), quote=False)
    veredicto = html.escape(str(datos.get("procedencia") or "MISMATCH"), quote=False)
    declarado = html.escape(str(datos.get("modelo_declarado") or "no registrado"), quote=False)
    real = html.escape(str(datos.get("modelo_cline") or "no registrado"), quote=False)
    provider = str(datos.get("provider_cline") or "").strip()
    real_con_prov = f"{real} ({html.escape(provider, quote=False)})" if provider else real
    clave_corta = html.escape(str(datos.get("clave") or "")[:12] or "sin-clave", quote=False)
    return (
        f"ALERTA {veredicto} DE MODELO (procedencia_rechazada)\n"
        f"Rol: {rol}\n"
        f"Declarado: {declarado}\n"
        f"Real: {real_con_prov}\n"
        f"Costo: {_costo_texto(datos)}\n"
        f"Despacho: {clave_corta}\n"
        f"Hora Lima: {_hora_lima(ahora)}"
    )


def notificar_procedencia_rechazada(cierre, enviar_fn=None, ahora=None) -> str:
    """Envia aviso corto por Telegram si hay rechazo de procedencia. Fail-soft.

    Devuelve `"enviado"`, `"fallido"` o `"desactivado"`. Nunca lanza ni tumba el cierre.
    """
    if not aviso_mismatch_habilitado():
        return "desactivado"
    datos = cierre or {}
    rol = datos.get("agent_id")
    clave_corta = str(datos.get("clave") or "")[:12]
    try:
        mensaje = formatear_aviso_procedencia(datos, ahora=ahora)
        if enviar_fn is None and not (buzon_telegram.configurado() and buzon_telegram.chat_configurado()):
            logger.warning(
                "Aviso Telegram por procedencia rechazada no enviado: falta configuracion "
                f"(rol={rol}, clave={clave_corta})"
            )
            return "fallido"
        if buzon_telegram.enviar(mensaje, enviar_fn=enviar_fn):
            return "enviado"
        logger.warning(f"Aviso Telegram por procedencia rechazada fallido (rol={rol}, clave={clave_corta})")
        return "fallido"
    except Exception as exc:  # noqa: BLE001 - fail-soft: un fallo de aviso nunca tumba el cierre
        logger.warning(f"Fallo inesperado en aviso Telegram de procedencia ({type(exc).__name__})")
        return "fallido"


def _archivar_en_archivo(cierre, ruta_salida):
    """S2.29b: agrega la linea del despacho a `docs/archivo_despachos.md` (fail-soft).

    Es un efecto lateral del cierre, igual que el espejo de `finops_log`: si el archivo no se
    puede escribir, se avisa con `logger.warning` y el cierre sigue con su resultado intacto.
    """
    try:
        return archivo_despachos.registrar_cierre(cierre, ruta_salida)
    except Exception as exc:  # noqa: BLE001 - fail-soft: el archivo nunca tumba un cierre
        logger.warning(
            f"No se pudo archivar el despacho '{cierre.get('clave')}' en "
            f"docs/archivo_despachos.md: {exc}"
        )
        return None


def _registrar_en_finops(cierre, metricas):
    """C3: espeja el costo del despacho en finops_log (sistema='agentes'). Fail-soft.

    Es un efecto lateral del cierre: no anade campos al `cierre` ni cambia el orden de escritura
    del `.cierre.json`. Si no hay costo (o la base falla), `finops_agentes` devuelve `None` y el
    cierre continua igual.
    """
    costo = cierre.get("costo_usd")
    if costo is None:
        costo = cierre.get("totalCost")
    datos = metricas or {}
    return finops_agentes.registrar_costo_despacho(
        clave=cierre.get("clave"),
        agente=cierre.get("agent_id"),
        modelo=cierre.get("modelo_cline") or cierre.get("modelo_declarado") or "desconocido",
        tokens_in=datos.get("inputTokens"),
        tokens_out=datos.get("outputTokens"),
        costo_usd=costo,
    )


def _procedencia_del_cierre(ruta_salida, meta):
    """Procedencia del cierre de un despacho CORTADO (tope o iteraciones).

    Encargo 27: si NINGUNA fuente trae el modelo (el hijo fue matado antes de emitir su
    `run_result`), el cierre queda `no_verificado_por_corte` con el `modelo_declarado` del SSOT y
    `modelo_cline` vacio: nunca MATCH y nunca el UNKNOWN generico de un despacho que si termino.
    Si llego el modelo (p. ej. un `run_result`), se aplica el veredicto normal de la tarea 24.
    """
    modelo_despacho = buscar_modelo_despacho(ruta_salida)
    if modelo_despacho is None:
        return procedencia_por_corte(meta["agent_id"])
    modelo_evento, origen = modelo_despacho
    return verificar_procedencia_evento(meta["agent_id"], modelo_evento, origen=origen)


def _barrera_si_aborted(ruta_salida, run_result, done, agent_id) -> dict | None:
    """Devuelve `{"regla": ..., "comando": ...}` si `aborted` coincide con un bloqueo en barrera_comandos.jsonl."""
    aborted = (
        (isinstance(run_result, dict) and run_result.get("finishReason") == "aborted")
        or (isinstance(done, dict) and done.get("reason") == "aborted")
    )
    if not aborted:
        return None
    bloqueo = buscar_bloqueo_barrera(ruta_salida)
    if bloqueo is None:
        return None
    datos = {"regla": bloqueo["regla"]}
    if _permite_texto_parcial(agent_id):
        datos["comando"] = bloqueo.get("comando", "")
    return datos


def _permite_texto_parcial(agent_id: str | None) -> bool:
    """True salvo para `consulta-genealogia` (nunca se copia texto del hijo)."""
    rol = str(agent_id or "").strip().lower()
    return rol not in ("consulta-genealogia", "rol-genealogista")


def _finalizar_cierre_detenido(ruta_salida, meta, ruta_cierre, estado, cierre, metricas):
    """Persiste el cierre detenido en el ledger, finops_log, `.cierre.json` y archivo de despachos."""
    anotar_despacho(meta["clave"], Path(meta["panel"]), estado=estado, extra={**cierre, "verificado": False})
    _registrar_en_finops(cierre, metricas)  # C3: espejo fail-soft en finops_log
    ruta_cierre.write_text(json.dumps(cierre, ensure_ascii=False, indent=2), encoding="utf-8")
    _archivar_en_archivo(cierre, ruta_salida)  # S2.29b: linea en docs/archivo_despachos.md
    liberar_lock_workspace(clave=meta.get("clave"), pid=meta.get("pid"))
    return cierre


def _cierre_cortado_comun(ruta_salida, meta, estado, costo, num_iteraciones, **campos_extra):
    """Construye el cierre comun para despachos cortados por tope o iteraciones."""
    proc = _procedencia_del_cierre(ruta_salida, meta)
    registrar_procedencia(proc)
    metricas = extraer_metricas(buscar_run_result(ruta_salida))
    metricas["totalCost"] = round(float(costo), 9)
    parcial = extraer_resumen_parcial(
        ruta_salida, iteraciones=int(num_iteraciones), incluir_texto=_permite_texto_parcial(meta.get("agent_id")),
    )
    cierre = {
        "estado": estado,
        "agent_id": meta["agent_id"],
        "clave": meta["clave"],
        **_extras_de_tope(meta),
        **campos_extra,
        "costo_usd": round(float(costo), 9),
        "modelo_declarado": proc.modelo_declarado,
        "modelo_cline": proc.modelo_real or None,
        "provider_cline": proc.provider_real,
        "procedencia": proc.veredicto,
        "origen_procedencia": proc.origen,
        "verificado": False,
        **metricas,
        "parcial": parcial,
    }
    return cierre, metricas


def _cerrar_por_tope(ruta_salida, meta, ruta_cierre, ruta_tope):
    """Cierre de un despacho DETENIDO por tope: estado `detenido_por_tope` y costo real."""
    try:
        marcador = json.loads(ruta_tope.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        marcador = {}
    costo = presupuesto.costo_acumulado(ruta_salida) or float(marcador.get("costo_usd") or 0.0)
    iteraciones = presupuesto.iteraciones_acumuladas(ruta_salida)
    cierre, metricas = _cierre_cortado_comun(ruta_salida, meta, "detenido_por_tope", costo, iteraciones)
    logger.warning(
        f"Despacho '{meta['agent_id']}' DETENIDO por tope: US$ {costo:.6f} "
        f"(tope {marcador.get('tope_usd', meta.get('tope_usd'))})"
    )
    return _finalizar_cierre_detenido(ruta_salida, meta, ruta_cierre, "detenido_por_tope", cierre, metricas)


def _cerrar_por_iteraciones(ruta_salida, meta, ruta_cierre, ruta_iteraciones):
    """Cierre de un despacho DETENIDO por iteraciones: estado `detenido_por_iteraciones`."""
    try:
        marcador = json.loads(ruta_iteraciones.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        marcador = {}
    costo = presupuesto.costo_acumulado(ruta_salida)
    iteraciones = marcador.get("iteraciones")
    if not isinstance(iteraciones, int) or isinstance(iteraciones, bool):
        iteraciones = presupuesto.iteraciones_acumuladas(ruta_salida)
    maximo = marcador.get("max_iteraciones", meta.get("max_iteraciones"))
    cierre, metricas = _cierre_cortado_comun(
        ruta_salida, meta, "detenido_por_iteraciones", costo, iteraciones, iteraciones=int(iteraciones), max_iteraciones=maximo
    )
    logger.warning(
        f"Despacho '{meta['agent_id']}' DETENIDO por iteraciones: {cierre['iteraciones']} (maximo {maximo})"
    )
    return _finalizar_cierre_detenido(ruta_salida, meta, ruta_cierre, "detenido_por_iteraciones", cierre, metricas)


def cerrar_despacho(
    ruta_salida, returncode=None, gracia=5.0, dormir=None, reloj=None, enviar_fn=None
):
    """Cierra el ciclo de un despacho en segundo plano (N4), valida la procedencia (H4) y
    registra las metricas de uso/costo en el ledger.

    - Lee `deleg_<tag>.meta.json` (escrito al lanzar). Sin meta (despacho antiguo) => None.
    - `run_result` llega DESPUES de `done` y es el que trae `model` (y `usage`): espera hasta
      `gracia` segundos a que aparezca, salvo que se sepa que el proceso ya termino.
      La fuente del modelo la decide `buscar_modelo_despacho` (run_result; agent_event de respaldo).
    - Exito: returncode == 0 si se conoce; si no, run_result.finishReason == "completed"
      (o, sin run_result, done.reason == "completed").
    - Procedencia (model.id y model.provider informados por Cline vs SSOT):
      * MATCH + exito   => "completado" (ledger con verificado=true y origen_procedencia);
      * MISMATCH        => "procedencia_rechazada" (NO se anota completado);
      * UNKNOWN + exito => "completado_no_verificado": SI se anota en el ledger (la idempotencia
        funciona) con procedencia UNKNOWN y verificado=false, y se avisa con `logger.warning`.
        Nunca se presenta como MATCH.
    - Ledger: la linea "completado" lleva ademas las metricas de `extraer_metricas` y la procedencia.
    - Idempotente: la primera llamada escribe `deleg_<tag>.cierre.json` y las siguientes lo devuelven.
    """
    dormir = time.sleep if dormir is None else dormir
    reloj = time.monotonic if reloj is None else reloj
    ruta_meta = _ruta_hermana(ruta_salida, "meta")
    ruta_cierre = _ruta_hermana(ruta_salida, "cierre")
    if ruta_meta is None or not ruta_meta.exists():
        return None
    if ruta_cierre.exists():
        try:
            cierre_cache = json.loads(ruta_cierre.read_text(encoding="utf-8"))
            liberar_lock_workspace(clave=cierre_cache.get("clave"))
            return cierre_cache
        except (OSError, json.JSONDecodeError):
            pass  # cierre corrupto: se recalcula
    meta = json.loads(ruta_meta.read_text(encoding="utf-8"))

    # Tope de costo (S2.21): si el vigilante dejo el marcador, el cierre es "detenido_por_tope"
    # aunque no haya `run_result` (el hijo fue matado). Idempotente via `deleg_<tag>.cierre.json`.
    ruta_tope = _ruta_hermana(ruta_salida, "tope")
    if ruta_tope is not None and ruta_tope.exists():
        return _cerrar_por_tope(ruta_salida, meta, ruta_cierre, ruta_tope)

    # Limite de iteraciones (encargo 26): mismo mecanismo con su propio marcador.
    ruta_iteraciones = _ruta_hermana(ruta_salida, "iteraciones")
    if ruta_iteraciones is not None and ruta_iteraciones.exists():
        return _cerrar_por_iteraciones(ruta_salida, meta, ruta_cierre, ruta_iteraciones)

    if meta.get("motor") == "agy":
        return bolsas_motores.ejecutar_cierre_agy(
            ruta_salida, meta, ruta_cierre, returncode=returncode,
            registrar_fn=registrar_procedencia, anotar_fn=anotar_despacho,
            finops_fn=_registrar_en_finops, archivar_fn=_archivar_en_archivo,
            liberar_lock_fn=liberar_lock_workspace,
        )

    inicio = reloj()
    run_result = buscar_run_result(ruta_salida)
    modelo_despacho = buscar_modelo_despacho(ruta_salida)
    # `done` llega ANTES que `run_result`: se espera (hasta `gracia`) a que aparezca `run_result`
    # (trae `usage` y `model`) salvo que se sepa que el proceso ya termino.
    while reloj() - inicio < gracia:
        if returncode is not None or run_result is not None:
            break  # el proceso ya termino: no llegara nada mas
        dormir(0.2)
        run_result = buscar_run_result(ruta_salida)
        modelo_despacho = buscar_modelo_despacho(ruta_salida)

    done = buscar_evento_done(ruta_salida)
    if returncode is not None:
        exito = returncode == 0
    elif run_result is not None:
        exito = run_result.get("finishReason") == "completed"
    else:
        exito = done is not None and done.get("reason") == "completed"
    barrera_cierre = _barrera_si_aborted(ruta_salida, run_result, done, meta.get("agent_id"))

    modelo_evento, origen = modelo_despacho if modelo_despacho is not None else (None, "desconocido")
    proc = verificar_procedencia_evento(meta["agent_id"], modelo_evento, origen=origen)
    registrar_procedencia(proc)
    metricas = extraer_metricas(run_result)
    extras_tope = _extras_de_tope(meta)
    traza = bolsas_motores.trazabilidad_cierre_cline(meta, metricas)
    procedencia = {
        "agent_id": meta["agent_id"],
        "modelo_declarado": proc.modelo_declarado,
        "modelo_cline": proc.modelo_real or None,
        "provider_cline": proc.provider_real,
        "procedencia": proc.veredicto,
        "origen_procedencia": proc.origen,
        **traza,
        **metricas,
        **extras_tope,
    }
    aviso_telegram = None
    if proc.veredicto in ("MISMATCH", "ROL_DESCONOCIDO"):
        estado = "procedencia_rechazada"
        verificado = False
        logger.error(f"Procedencia rechazada para '{meta['agent_id']}': {proc.veredicto} real={proc.modelo_real!r}")
        # H-7: el rechazo es un FALLO DURO, no un aviso. Se anota en el ledger (modelo declarado,
        # modelo real, costo y verificado=false) para que quede rastro y se deja una alerta local
        # legible. `ESTADOS_NO_BLOQUEANTES` hace que esa linea NO bloquee la idempotencia.
        anotar_despacho(meta["clave"], Path(meta["panel"]), estado=estado, extra={**procedencia, "verificado": False})
        alerta = {
            "estado": estado,
            "agent_id": meta["agent_id"],
            "clave": meta["clave"],
            **procedencia,
            "verificado": False,
        }
        aviso_telegram = notificar_procedencia_rechazada(alerta, enviar_fn=enviar_fn)
        alerta["aviso_telegram"] = aviso_telegram
        registrar_alerta_procedencia(alerta)
    elif barrera_cierre is not None:
        estado, verificado = "detenido_por_barrera", False
        logger.warning(f"Despacho '{meta['agent_id']}' DETENIDO por barrera F2 ({barrera_cierre['regla']})")
        anotar_despacho(
            meta["clave"], Path(meta["panel"]), estado=estado,
            extra={**procedencia, "barrera": barrera_cierre, "verificado": False},
        )
    elif proc.veredicto == "UNKNOWN" and exito:
        # Exito del hijo SIN fuente de modelo: se anota (idempotencia) pero NUNCA como MATCH.
        estado = "completado_no_verificado"
        verificado = False
        logger.warning(
            f"Despacho '{meta['agent_id']}' completado SIN verificar el modelo "
            f"(procedencia=UNKNOWN, origen={proc.origen}): declarado={proc.modelo_declarado!r}"
        )
        anotar_despacho(meta["clave"], Path(meta["panel"]), estado=estado, extra={**procedencia, "verificado": False})
    elif exito:
        estado = "completado"
        verificado = True
        anotar_despacho(meta["clave"], Path(meta["panel"]), estado=estado, extra={**procedencia, "verificado": True})
    else:
        estado = "fallido"
        verificado = False

    cierre = {
        "estado": estado,
        "agent_id": meta["agent_id"],
        "clave": meta["clave"],
        **traza,
        **extras_tope,
        "modelo_declarado": proc.modelo_declarado,
        "modelo_cline": proc.modelo_real or None,
        "provider_cline": proc.provider_real,
        "procedencia": proc.veredicto,
        "origen_procedencia": proc.origen,
        "verificado": verificado,
        **metricas,
    }
    if barrera_cierre is not None:
        cierre["barrera"] = barrera_cierre
    if aviso_telegram is not None:
        cierre["aviso_telegram"] = aviso_telegram
    _registrar_en_finops(cierre, metricas)  # C3: espejo fail-soft en finops_log
    ruta_cierre.write_text(json.dumps(cierre, ensure_ascii=False, indent=2), encoding="utf-8")
    _archivar_en_archivo(cierre, ruta_salida)  # S2.29b: linea en docs/archivo_despachos.md
    liberar_lock_workspace(clave=meta.get("clave"), pid=meta.get("pid"))
    return cierre


def _tope_y_pid_de_meta(ruta_salida):
    """(tope_usd, max_iteraciones, pid) del `deleg_<tag>.meta.json`; (None, None, None) si no hay."""
    ruta_meta = _ruta_hermana(ruta_salida, "meta")
    if ruta_meta is None or not ruta_meta.exists():
        return None, None, None
    try:
        meta = json.loads(ruta_meta.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None, None, None
    tope = meta.get("tope_usd")
    maximo = meta.get("max_iteraciones")
    return (
        float(tope) if isinstance(tope, (int, float)) and not isinstance(tope, bool) else None,
        int(maximo) if isinstance(maximo, int) and not isinstance(maximo, bool) else None,
        meta.get("pid"),
    )


def _resultado_detenido(ruta, clave, dormir, reloj, estado="detenido_por_tope"):
    """Resultado del monitor cuando el despacho fue detenido (cierra y anota el ledger).

    `estado` es el freno que actuo (`detenido_por_tope` o `detenido_por_iteraciones`); si el
    cierre existe, manda el estado REAL que quedo en `deleg_<tag>.cierre.json`.
    """
    resultado = {"completado": False, "estado": estado, "salida": str(ruta), "clave": clave}
    cierre = cerrar_despacho(ruta, dormir=dormir, reloj=reloj)
    if cierre is not None:
        resultado["cierre"] = cierre
        resultado["estado"] = cierre["estado"]
        resultado["costo_usd"] = cierre.get("costo_usd", cierre.get("totalCost"))
    return resultado
