"""Lanzamiento del hijo (sincrono y `--detach`) y API de despacho de alto nivel.

Responsabilidad unica: construir el comando del rol con su modelo forzado, comprobar el
cortacircuito, el presupuesto y la idempotencia ANTES de lanzar, y ejecutar el hijo por los dos
caminos: el sincrono (bloquea y borra su directorio temporal) y el `--detach` (salida a
`logs/deleg_<tag>.out.json`, espera acotada y metadatos para cerrar el ciclo despues).

Esta separado porque es la unica pieza que crea procesos del despacho: asi el cierre, la espera y el
cortacircuito se pueden probar sin lanzar nada. Lo usan la fachada `delegacion` y, a traves de ella,
`sesion_raiz` y los evals.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from src.core import llaves_proposito, presupuesto
from src.core.auditoria import log_execution
from src.core.cierre import cerrar_despacho
from src.core.cortacircuito import (
    MAX_DEPTH,
    DelegacionBloqueadaError,
    entorno_hijo,
    profundidad_actual,
)
from src.core.eventos import _ruta_hermana
from src.core.gate_modelos import registrar_procedencia, verificar_procedencia
from src.core.ledger import (
    ESTADOS_COMPLETADOS,
    IDEMPOTENCIA_TTL_SEGUNDOS,
    anotar_despacho,
    clave_idempotencia,
    despacho_reciente,
    ruta_ledger,
    ruta_logs_delegacion,
)
from src.core.logging_config import get_logger
from src.core.monitor import _SIGUE_CORRIENDO, _esperar_hijo, _lanzar_vigilante
from src.core.roles_repo import (
    _con_nombre_operativo,
    construir_comando,
    normalizar_rol,
)

logger = get_logger("Delegacion")

# Raiz del proyecto (runner.py esta en src/core/)
_ROOT = Path(__file__).resolve().parents[2]


def _leer_si_existe(ruta, limite: int = 20000) -> str:
    """Lee un archivo de salida si existe (recortado); cadena vacia si aun no existe."""
    try:
        return Path(ruta).read_text(encoding="utf-8", errors="replace")[:limite]
    except OSError:
        return ""


def _escribir_meta(out_path, *, agent_id, provider, model, clave, panel, pid, tope_usd, flujo, max_iteraciones, sesion=None):
    """Escribe `deleg_<tag>.meta.json` junto a `out_path` para cerrar el ciclo."""
    meta = {
        "agent_id": agent_id,
        "provider": provider,
        "model": model,
        "clave": clave,
        "panel": str(panel),
        "pid": pid,
        "ts": time.time(),
        "tope_usd": tope_usd,
        "flujo": flujo,
        "max_iteraciones": max_iteraciones,
    }
    if sesion is not None:
        meta["sesion"] = sesion
    _ruta_hermana(out_path, "meta").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")


def _despachar_en_segundo_plano(
    agent_id, provider, model, prioridad, cmd, clave, panel, profundidad, espera, tope_usd=None,
    flujo=None, max_iteraciones=None, env=None, sesion=None, env_vigilante=None,
):
    """Lanza el hijo con salida a archivo y espera hasta `espera` segundos.

    - Si el hijo termina dentro de la ventana => resultado normal (rc + salida).
    - Si no => se deja corriendo y se devuelve `pid` + rutas para consultarlo.
      Se anota el despacho como "lanzado" (bloqueo corto; no impide reintentos).

    Topes (S2.21 y encargo 26): `meta.json` guarda `tope_usd`, `flujo` y `max_iteraciones`; tras
    lanzar el hijo se lanza el vigilante (`presupuesto vigilar`) y la espera comprueba el costo
    acumulado y las iteraciones en cada vuelta (doble seguro, idempotente con los marcadores
    `deleg_<tag>.tope.json` y `deleg_<tag>.iteraciones.json`).

    `env`/`sesion` (encargo 27) permiten reutilizar ESTE camino para la sesion raiz sin duplicarlo:
    la raiz pasa su entorno (sin `ECOSISTEMA_DELEGATION_*`) y `sesion="raiz"`, que se guarda en
    `meta.json` y viaja al cierre y al ledger (`--monitor`, `cerrar_despacho`, `presupuesto
    reporte` y la retencion tratan la raiz igual que un despacho). El system prompt de la raiz lo
    fija quien construye `cmd` (`sesion_raiz.construir_comando_raiz`, sin cortacircuito).

    `env_vigilante` (S2.31) permite dar al vigilante de presupuesto un entorno SIN la credencial
    del proposito de llaves (`llaves_proposito.sin_llave`); por defecto hereda el del hijo, como
    hasta ahora.

    Motivo: el shell del orquestador mata los comandos a ~30 s (medido en el encargo 27: 30 s); un
    despacho que invoca `cline-cli` (trabajo multi-paso) puede exceder ese limite. Asi no se pierde.
    """
    tag = (clave or clave_idempotencia(agent_id, cmd[-1]))[:12]
    base = ruta_logs_delegacion()
    base.mkdir(parents=True, exist_ok=True)
    out_path = base / f"deleg_{tag}.out.json"
    err_path = base / f"deleg_{tag}.err.txt"

    fo = open(out_path, "wb")  # noqa: SIM115 (el hijo hereda el handle; se cierra al terminar)
    fe = open(err_path, "wb")  # noqa: SIM115 (el hijo hereda el handle; se cierra al terminar)
    # Un reintento reutiliza el mismo tag: borra el cierre y los marcadores anteriores.
    _ruta_hermana(out_path, "cierre").unlink(missing_ok=True)
    _ruta_hermana(out_path, "tope").unlink(missing_ok=True)
    _ruta_hermana(out_path, "iteraciones").unlink(missing_ok=True)
    proc = subprocess.Popen(
        cmd,
        stdout=fo,
        stderr=fe,
        stdin=subprocess.DEVNULL,
        env=entorno_hijo(profundidad) if env is None else env,
        cwd=str(_ROOT),
    )
    if clave is not None:
        # Metadatos para cerrar el ciclo AUNQUE el hijo termine despues de la ventana de espera.
        _escribir_meta(
            out_path, agent_id=agent_id, provider=provider, model=model, clave=clave,
            panel=panel, pid=proc.pid, tope_usd=tope_usd, flujo=flujo,
            max_iteraciones=max_iteraciones, sesion=sesion,
        )
    if tope_usd is not None:
        _lanzar_vigilante(
            out_path, proc.pid, tope_usd, profundidad, max_iteraciones,
            env=env if env_vigilante is None else env_vigilante,
        )
    rc = _esperar_hijo(
        proc, out_path, tope_usd, espera,
        intervalo=presupuesto.intervalo_vigilancia(), max_iteraciones=max_iteraciones,
    )
    if rc is _SIGUE_CORRIENDO:
        # El hijo sigue corriendo: NO se cierran fo/fe (el hijo heredo los handles).
        if clave is not None:
            extra = {"tope_usd": tope_usd}
            if flujo:
                extra["flujo"] = flujo
            if sesion is not None:
                extra["sesion"] = sesion
            anotar_despacho(clave, panel, estado="lanzado", extra=extra)
        logger.info(
            f"Despacho '{agent_id}' sigue en segundo plano (pid={proc.pid}, salida={out_path.name})"
        )
        resultado = {
            "agent_id": agent_id,
            "provider": provider,
            "model": model,
            "prioridad": prioridad,
            "detached": True,
            "completado": False,
            "pid": proc.pid,
            "salida": str(out_path),
            "error": str(err_path),
            "clave": clave,
            "tope_usd": tope_usd,
            "flujo": flujo,
            "max_iteraciones": max_iteraciones,
        }
        if sesion is not None:
            resultado["sesion"] = sesion
        return resultado

    fo.close()
    fe.close()
    if rc != 0:
        logger.error(f"Fallo al generar '{agent_id}' | rc={rc} | error={err_path.name}")
    # Idempotencia: SOLO se marca COMPLETADO si el despacho tuvo exito y la procedencia real
    # (el objeto `model` del `run_result` o, en salidas antiguas, de un agent_event) no
    # contradice el modelo declarado. Ver cerrar_despacho.
    cierre = cerrar_despacho(out_path, returncode=rc) if clave is not None else None
    estado_cierre = cierre.get("estado") if cierre is not None else None
    rechazada = estado_cierre == "procedencia_rechazada"
    resultado = {
        "cierre": cierre,
        "agent_id": agent_id,
        "provider": provider,
        "model": model,
        "prioridad": prioridad,
        "detached": True,
        # True solo si el proceso termino con rc=0 Y el cierre no rechazo la procedencia.
        "completado": rc == 0 and (cierre is None or cierre["estado"] in ESTADOS_COMPLETADOS),
        "returncode": rc,
        "pid": proc.pid,
        "salida": str(out_path),
        "error": str(err_path),
        "clave": clave,
        "tope_usd": tope_usd,
        "flujo": flujo,
        "max_iteraciones": max_iteraciones,
        "stdout": "" if rechazada else _leer_si_existe(out_path),
        "stderr": _leer_si_existe(err_path),
    }
    if estado_cierre in ("procedencia_rechazada", "detenido_por_barrera"):
        resultado["estado"] = estado_cierre
    if sesion is not None:
        resultado["sesion"] = sesion
    return resultado


@log_execution
def lanzar_agente_rol(
    agent_id,
    task,
    timeout=0,
    json_output=True,
    dry_run=False,
    yolo=True,
    detach=False,
    espera=25,
    forzar=False,
    tope_usd=None,
    flujo=None,
    max_iteraciones=None,
    tope_flujo_usd=None,
    proposito=None,
):
    """Genera (spawn) un agente con el modelo EXACTO declarado en su SKILL.md.

    Es la via programatica real: invoca cline-cli.exe con --provider/--model/--system,
    de modo que cada rol corre SIEMPRE con su modelo optimo, sin depender de la UI.

    dry_run=True devuelve el comando construido sin ejecutarlo (para QA/tests).

    detach=True ejecuta el hijo en SEGUNDO PLANO con espera acotada (`espera` segundos):
    si el hijo termina dentro de la ventana se devuelve el resultado normal; si no, se
    devuelve su `pid` + las rutas de salida (`salida`/`error`) para consultarlo. Evita
    que el limite del shell (~30s) mate un despacho de larga duracion (timeout observado).

    Tope de costo (S2.21, H-5): `tope_usd` (default: config `tope_usd_por_despacho`) es el
    tope de ESTA corrida; `flujo` agrupa varias corridas con un tope acumulado
    (`tope_usd_por_flujo`, sobreescribible con `tope_flujo_usd`). Si el flujo ya gasto su
    tope, NO se lanza nada y se devuelve `bloqueado_por_presupuesto` (la CLI sale con rc 4).
    Tope efectivo = min(tope, saldo).

    Limite de iteraciones (encargo 26): `max_iteraciones` (default: config
    `max_iteraciones_por_despacho`) se cuenta sobre los eventos `iteration_start` del arbol y,
    al superarse, el hijo se detiene y el cierre queda `detenido_por_iteraciones`. Un valor
    `<= 0` DESACTIVA el freno (no se pasa limite). El resultado informa el limite efectivo.

    Proposito de llave (S2.31): `proposito` (o `ECOSISTEMA_PROPOSITO_LLAVE`, heredable) decide
    QUE llave usa el hijo. `diario` (defecto) deja la linea de comandos y el entorno EXACTAMENTE
    como antes; `pruebas-juez` agrega `--config <perfil>` y pone la llave del archivo de pruebas
    solo en el entorno del hijo (nunca en el comando, el ledger, los metadatos ni los logs).
    Fail-closed: proposito desconocido o llave ausente/vacia => no se lanza nada y el error
    nombra el proposito y la ruta, nunca el valor.
    """
    # Alias legado -> id del SSOT: `--agent rol-aula` y `--agent programador` son
    # el MISMO despacho (misma clave de idempotencia). Antes del cortacircuito y del ledger.
    agent_id = normalizar_rol(agent_id)
    # Proposito de llave ANTES de cualquier efecto: un proposito desconocido es error (fail-closed).
    proposito = llaves_proposito.resolver_proposito(proposito)
    profundidad = profundidad_actual()
    # Cortacircuito fail-closed: bloquea la re-entrada por encima de MAX_DEPTH.
    # dry_run no genera proceso, por lo que se permite inspeccionar el comando.
    if profundidad >= MAX_DEPTH and not dry_run:
        logger.error(
            f"Cortacircuito de delegacion: re-entrada bloqueada "
            f"(depth={profundidad} >= {MAX_DEPTH}) para '{agent_id}'"
        )
        raise DelegacionBloqueadaError(
            f"Delegacion bloqueada (fail-closed): profundidad {profundidad} >= {MAX_DEPTH}. "
            "Un agente terminal no puede re-delegar."
        )

    # Tope de costo (S2.21, H-5): fail-closed ANTES de lanzar. Sin `--flujo` solo se fija el
    # tope del despacho; con `--flujo` se comprueba el gasto acumulado del flujo y el tope
    # efectivo baja al saldo disponible. dry_run no lanza nada: no se comprueba.
    # `tope_flujo_usd` (encargo 26) sobreescribe `tope_usd_por_flujo` sin tocar la config.
    # Topes POR ROL (encargo 27): el defecto sale de `por_rol.<rol>` -> `_otros` -> global; las
    # CLI `--tope-usd`/`--max-iteraciones` siguen mandando cuando se indican.
    tope_efectivo = presupuesto.tope_por_despacho(agent_id) if tope_usd is None else float(tope_usd)
    tope_flujo = presupuesto.tope_por_flujo() if tope_flujo_usd is None else float(tope_flujo_usd)
    # Limite de iteraciones (encargo 26): `None` toma el del rol; `<= 0` desactiva el freno.
    limite_iter = presupuesto.max_iteraciones(agent_id) if max_iteraciones is None else int(max_iteraciones)
    if limite_iter <= 0:
        limite_iter = None
    if not dry_run and flujo:
        try:
            saldo = presupuesto.verificar_presupuesto(flujo, tope_flujo, ruta_ledger())
        except presupuesto.PresupuestoSobrepasadoError as exc:
            logger.error(f"Despacho bloqueado por presupuesto: {exc}")
            return _con_nombre_operativo(
                {
                    "agent_id": agent_id,
                    "bloqueado_por_presupuesto": True,
                    "flujo": flujo,
                    "tope_usd": tope_flujo,
                    "tope_flujo_usd": tope_flujo,
                    "max_iteraciones": limite_iter,
                    "motivo": str(exc),
                    "completado": False,
                },
                agent_id,
            )
        tope_efectivo = min(tope_efectivo, saldo)

    # Idempotencia: no repetir el MISMO despacho ya COMPLETADO dentro de la ventana TTL.
    # El registro se hace DESPUES de una ejecucion exitosa (mas abajo): un despacho
    # interrumpido (p.ej. timeout del shell) NO envenena el ledger y permite reintentar.
    # dry_run no aplica (no genera proceso ni efectos).
    clave = None
    panel = None
    if not dry_run:
        clave = clave_idempotencia(agent_id, task)
        panel = ruta_ledger()
        if not forzar and despacho_reciente(clave, panel):
            logger.info(
                f"Idempotencia: despacho omitido para '{agent_id}' "
                f"(clave={clave[:12]}...) dentro de {IDEMPOTENCIA_TTL_SEGUNDOS}s"
            )
            return _con_nombre_operativo(
                {
                    "agent_id": agent_id,
                    "omitido": True,
                    "motivo": "idempotencia",
                    "clave": clave,
                },
                agent_id,
            )

    cmd, provider, model, prioridad = construir_comando(agent_id, task, timeout, json_output, yolo)
    # Proposito de llave (S2.31): `diario` no toca el comando; `pruebas-juez` agrega --config.
    cmd = llaves_proposito.aplicar_a_comando(cmd, proposito)
    logger.info(
        f"Spawn '{agent_id}' | {provider}/{model} | prioridad={prioridad} "
        f"| depth={profundidad} | proposito={proposito} | dry_run={dry_run}"
    )

    # Gobernanza de modelos: registra la procedencia (declarado vs real forzado).
    # Aqui el modelo es forzado por construir_comando, por lo que debe dar MATCH.
    registrar_procedencia(verificar_procedencia(agent_id, model, provider))

    if dry_run:
        return _con_nombre_operativo(
            {
                "agent_id": agent_id,
                "provider": provider,
                "model": model,
                "prioridad": prioridad,
                "profundidad": profundidad,
                "dry_run": True,
                "tope_usd": tope_efectivo,
                "flujo": flujo,
                "max_iteraciones": limite_iter,
                "tope_flujo_usd": tope_flujo,
                "proposito": proposito,
                "comando": cmd,
            },
            agent_id,
        )

    # Modo segundo plano: evita que el limite del shell (~30s) mate el despacho.
    # El entorno del proposito se prepara ANTES de lanzar: si falta la llave, fail-closed.
    env = llaves_proposito.entorno_con_proposito(entorno_hijo(profundidad), proposito)
    env_vigilante = None
    if proposito != llaves_proposito.PROPOSITO_DIARIO:
        # El vigilante de presupuesto no necesita la credencial: se le da el entorno sin llave.
        env_vigilante = llaves_proposito.sin_llave(env)
    if detach:
        resultado = _despachar_en_segundo_plano(
            agent_id, provider, model, prioridad, cmd, clave, panel, profundidad, espera,
            tope_usd=tope_efectivo, flujo=flujo, max_iteraciones=limite_iter,
            env=env, env_vigilante=env_vigilante,
        )
        resultado["tope_usd"] = tope_efectivo
        resultado["max_iteraciones"] = limite_iter
        resultado["tope_flujo_usd"] = tope_flujo
        resultado["proposito"] = proposito
        return _con_nombre_operativo(resultado, agent_id)

    # Via sincrona (legado): bloquea hasta que el hijo termina, comprobando el costo contra el
    # tope en cada vuelta. La salida va a un directorio temporal (el tope se mide sobre el JSONL
    # incremental, igual que en --detach) que se borra al terminar.
    tmp = Path(tempfile.mkdtemp(prefix="ecosistema_deleg_sync_"))
    out_path = tmp / "deleg_sync.out.json"
    err_path = tmp / "deleg_sync.err.txt"
    vencido = False
    cierre = None
    try:
        with open(out_path, "wb") as fo, open(err_path, "wb") as fe:
            proc = subprocess.Popen(
                cmd,
                stdout=fo,
                stderr=fe,
                stdin=subprocess.DEVNULL,
                env=env,
                cwd=str(_ROOT),
            )
            rc = _esperar_hijo(
                proc, out_path, tope_efectivo, timeout,
                intervalo=presupuesto.intervalo_vigilancia(), max_iteraciones=limite_iter,
            )
            if rc is _SIGUE_CORRIENDO:
                # Regresion de 9c84b36: `subprocess.run(timeout=)` mataba al hijo al vencer la
                # espera; con Popen el hijo seguia vivo y el `finally` borraba su directorio de
                # salida (huerfano gastando sin tope ni registro). Se detiene el ARBOL antes de
                # cerrar los handles y de borrar `tmp`.
                vencido = True
                presupuesto.detener_proceso(proc.pid)
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    logger.error(
                        f"Despacho '{agent_id}' no murio 10 s tras detenerlo (pid={proc.pid})"
                    )
                rc = proc.returncode if proc.returncode is not None else -1
        stdout = _leer_si_existe(out_path)
        stderr = _leer_si_existe(err_path)
        costo = presupuesto.costo_acumulado(out_path)
        detenido = presupuesto.ruta_marcador(out_path).exists()
        detenido_iter = presupuesto.ruta_marcador_iteraciones(out_path).exists()
        extra = {"agent_id": agent_id, "totalCost": costo, "tope_usd": tope_efectivo}
        if flujo:
            extra["flujo"] = flujo
        if vencido:
            motivo = "tope" if detenido else ("iteraciones" if detenido_iter else "timeout")
            logger.error(
                f"Despacho '{agent_id}' detenido por {motivo} (sincrono): "
                f"arbol terminado, rc={rc}, costo US$ {costo:.6f}"
            )
        if detenido:
            logger.error(f"Despacho '{agent_id}' DETENIDO por tope (sincrono): US$ {costo:.6f}")
            if clave is not None:
                anotar_despacho(clave, panel, estado="detenido_por_tope", extra=extra)
        elif detenido_iter:
            logger.error(
                f"Despacho '{agent_id}' DETENIDO por iteraciones (sincrono): "
                f"{presupuesto.iteraciones_acumuladas(out_path)} (maximo {limite_iter})"
            )
            if clave is not None:
                anotar_despacho(clave, panel, estado="detenido_por_iteraciones", extra=extra)
        elif vencido:
            # Hijo interrumpido: NO se anota `completado` en el ledger (un despacho cortado no
            # debe envenenar la idempotencia; el reintento vuelve a ejecutarse).
            pass
        else:
            if rc != 0:
                logger.error(f"Fallo al generar '{agent_id}' | rc={rc} | stderr={stderr[:500]}")
            if clave is not None:
                # S2.34 (F1): la via sincrona valida la procedencia igual que --detach.
                _escribir_meta(
                    out_path, agent_id=agent_id, provider=provider, model=model, clave=clave,
                    panel=panel, pid=proc.pid, tope_usd=tope_efectivo, flujo=flujo,
                    max_iteraciones=limite_iter,
                )
                cierre = cerrar_despacho(out_path, returncode=rc, gracia=0.0)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    estado_cierre = cierre.get("estado") if cierre is not None else None
    rechazada = estado_cierre == "procedencia_rechazada"
    completado = (
        not detenido and not detenido_iter and not vencido and rc == 0
        and (cierre is None or cierre["estado"] in ESTADOS_COMPLETADOS)
    )
    resultado = {
        "agent_id": agent_id,
        "provider": provider,
        "model": model,
        "returncode": rc,
        "completado": completado,
        "detenido_por_tope": detenido,
        "detenido_por_iteraciones": detenido_iter,
        "costo_usd": costo,
        "tope_usd": tope_efectivo,
        "flujo": flujo,
        "max_iteraciones": limite_iter,
        "tope_flujo_usd": tope_flujo,
        "proposito": proposito,
        "stdout": "" if rechazada else stdout,
        "stderr": stderr,
    }
    if cierre is not None:
        resultado["cierre"] = cierre
    if detenido:
        resultado["estado"] = "detenido_por_tope"
    elif detenido_iter:
        resultado["estado"] = "detenido_por_iteraciones"
    elif vencido:
        resultado["timeout"] = True
        resultado["estado"] = "detenido_por_timeout"
    elif estado_cierre in ("procedencia_rechazada", "detenido_por_barrera"):
        resultado["estado"] = estado_cierre
    return _con_nombre_operativo(resultado, agent_id)
