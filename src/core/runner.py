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

from src.core import bolsas_motores, llaves_proposito, presupuesto
from src.core.auditoria import log_execution
from src.core.cierre import cerrar_despacho
from src.core.cortacircuito import (
    MAX_DEPTH,
    DelegacionBloqueadaError,
    entorno_hijo,
    profundidad_actual,
)
from src.core.eventos import _ruta_hermana
from src.core.gate_modelos import registrar_procedencia
from src.core.ledger import (
    ESTADOS_COMPLETADOS,
    IDEMPOTENCIA_TTL_SEGUNDOS,
    adquirir_lock_workspace,
    anotar_despacho,
    clave_idempotencia,
    despacho_reciente,
    liberar_lock_workspace,
    recuperar_despacho_muerto,
    ruta_ledger,
    ruta_logs_delegacion,
    verificar_lock_workspace,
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


def _escribir_meta(
    out_path, *, agent_id, provider, model, clave, panel, pid, tope_usd, flujo, max_iteraciones,
    sesion=None, motor=None, bolsa_id=None, fallback_desde=None,
):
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
    if motor is not None:
        meta["motor"] = motor
    if bolsa_id is not None:
        meta["bolsa_id"] = bolsa_id
    if fallback_desde is not None:
        meta["fallback_desde"] = fallback_desde
    _ruta_hermana(out_path, "meta").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")


def _despachar_en_segundo_plano(
    agent_id, provider, model, prioridad, cmd, clave, panel, profundidad, espera, tope_usd=None,
    flujo=None, max_iteraciones=None, env=None, sesion=None, env_vigilante=None,
    motor=None, bolsa_id=None, fallback_desde=None,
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
    try:
        proc = subprocess.Popen(
            cmd, stdout=fo, stderr=fe, stdin=subprocess.DEVNULL,
            env=entorno_hijo(profundidad) if env is None else env, cwd=str(_ROOT),
        )
    except OSError as exc:
        fo.close()
        fe.close()
        if motor != "agy":
            raise
        return {
            "agent_id": agent_id, "provider": provider, "model": model, "prioridad": prioridad,
            "detached": True, "completado": False, "returncode": 127,
            "salida": str(out_path), "error": str(err_path), "clave": clave,
            "stdout": "", "stderr": str(exc),
        }
    if sesion != "raiz":
        adquirir_lock_workspace(pid=proc.pid, agent_id=agent_id, clave=clave, salida=out_path)
    sigue_corriendo = False
    try:
        if clave is not None:
            _escribir_meta(
                out_path, agent_id=agent_id, provider=provider, model=model, clave=clave,
                panel=panel, pid=proc.pid, tope_usd=tope_usd, flujo=flujo,
                max_iteraciones=max_iteraciones, sesion=sesion,
                motor=motor, bolsa_id=bolsa_id, fallback_desde=fallback_desde,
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
            sigue_corriendo = True
            if clave is not None:
                extra = {"tope_usd": tope_usd, "pid": proc.pid, "salida": str(out_path)}
                if flujo:
                    extra["flujo"] = flujo
                if sesion is not None:
                    extra["sesion"] = sesion
                anotar_despacho(clave, panel, estado="lanzado", extra=extra)
            logger.info(f"Despacho '{agent_id}' sigue en segundo plano (pid={proc.pid}, salida={out_path.name})")
            resultado = {
                "agent_id": agent_id, "provider": provider, "model": model, "prioridad": prioridad,
                "detached": True, "completado": False, "pid": proc.pid,
                "salida": str(out_path), "error": str(err_path), "clave": clave,
                "tope_usd": tope_usd, "flujo": flujo, "max_iteraciones": max_iteraciones,
            }
            if sesion is not None:
                resultado["sesion"] = sesion
            return resultado
    finally:
        if not sigue_corriendo and sesion != "raiz":
            liberar_lock_workspace(clave=clave, pid=proc.pid)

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
    espera=18,
    forzar=False,
    tope_usd=None,
    flujo=None,
    max_iteraciones=None,
    tope_flujo_usd=None,
    proposito=None,
    bolsa=None,
    modelo=None,
    politica=None,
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
        if not forzar:
            recuperar_despacho_muerto(clave, panel)
            if despacho_reciente(clave, panel):
                logger.info(
                    f"Idempotencia: despacho omitido para '{agent_id}' "
                    f"(clave={clave[:12]}...) dentro de {IDEMPOTENCIA_TTL_SEGUNDOS}s"
                )
                return _con_nombre_operativo(
                    {"agent_id": agent_id, "omitido": True, "motivo": "idempotencia", "clave": clave},
                    agent_id,
                )
        bloqueo_lock = verificar_lock_workspace()
        if bloqueo_lock is not None:
            logger.warning(bloqueo_lock["motivo"])
            return _con_nombre_operativo({**bloqueo_lock, "agent_id": agent_id, "clave": clave}, agent_id)

    bolsa_actual = bolsa
    modelo_actual = modelo
    bolsas_saltadas: list[str] = []
    motivos_saltos: list[str] = []

    while True:
        seleccion = bolsas_motores.resolver_motor_rol(
            agent_id,
            bolsa_override=bolsa_actual,
            modelo_override=modelo_actual,
            politica_override=politica,
            persistir_breaker=not dry_run,
        )
        provider = seleccion["provider"]
        model = seleccion["model"]
        prioridad = seleccion["prioridad"]
        motor_pub = "openrouter" if seleccion["motor"] == "cline" else seleccion["motor"]
        fallback_str = " -> ".join(bolsas_saltadas) if bolsas_saltadas else None

        cmd, env, env_vigilante = bolsas_motores.preparar_ejecucion(
            agent_id, task, seleccion,
            timeout=timeout, json_output=json_output, yolo=yolo,
            profundidad=profundidad, proposito=proposito,
            construir_cline_fn=construir_comando,
            aplicar_proposito_fn=llaves_proposito.aplicar_a_comando,
            entorno_proposito_fn=llaves_proposito.entorno_con_proposito,
            sin_llave_fn=llaves_proposito.sin_llave,
            proposito_diario=llaves_proposito.PROPOSITO_DIARIO,
            dry_run=dry_run,
        )
        logger.info(
            f"Spawn '{agent_id}' | {provider}/{model} | bolsa={seleccion['bolsa_id']} "
            f"| prioridad={prioridad} | depth={profundidad} | proposito={proposito} | dry_run={dry_run}"
        )
        bolsas_motores.registrar_procedencia_bolsa(seleccion, registrar_procedencia)

        if dry_run:
            return _con_nombre_operativo(
                bolsas_motores.resultado_dry_run(
                    seleccion, cmd, profundidad=profundidad, tope_efectivo=tope_efectivo,
                    flujo=flujo, limite_iter=limite_iter, tope_flujo=tope_flujo, proposito=proposito,
                ),
                agent_id,
            )

        if detach:
            resultado = _despachar_en_segundo_plano(
                agent_id, provider, model, prioridad, cmd, clave, panel, profundidad, espera,
                tope_usd=tope_efectivo, flujo=flujo, max_iteraciones=limite_iter,
                env=env, env_vigilante=env_vigilante,
                motor=motor_pub, bolsa_id=seleccion["bolsa_id"], fallback_desde=fallback_str,
            )
            resultado["tope_usd"] = tope_efectivo
            resultado["max_iteraciones"] = limite_iter
            resultado["tope_flujo_usd"] = tope_flujo
            resultado["proposito"] = proposito
        else:
            tmp = Path(tempfile.mkdtemp(prefix="ecosistema_deleg_sync_"))
            out_path = tmp / "deleg_sync.out.json"
            err_path = tmp / "deleg_sync.err.txt"
            vencido = False
            proc_pid = None
            rc = 0
            try:
                try:
                    with open(out_path, "wb") as fo, open(err_path, "wb") as fe:
                        proc = subprocess.Popen(
                            cmd, stdout=fo, stderr=fe, stdin=subprocess.DEVNULL, env=env, cwd=str(_ROOT),
                        )
                        proc_pid = proc.pid
                        adquirir_lock_workspace(pid=proc_pid, agent_id=agent_id, clave=clave, salida=out_path)
                        rc = _esperar_hijo(
                            proc, out_path, tope_efectivo, timeout,
                            intervalo=presupuesto.intervalo_vigilancia(), max_iteraciones=limite_iter,
                        )
                        if rc is _SIGUE_CORRIENDO:
                            vencido = True
                            presupuesto.detener_proceso(proc.pid)
                            try:
                                proc.wait(timeout=10)
                            except subprocess.TimeoutExpired:
                                logger.error(f"Despacho '{agent_id}' no murio 10 s tras detenerlo (pid={proc.pid})")
                            rc = proc.returncode if proc.returncode is not None else -1
                except OSError as exc:
                    if motor_pub != "agy":
                        raise
                    rc = 127
                    err_path.write_text(str(exc), encoding="utf-8")
                resultado = bolsas_motores.cerrar_y_armar_resultado_sync(
                    out_path, err_path, pid=proc_pid, rc=rc, vencido=vencido,
                    agent_id=agent_id, provider=provider, model=model, clave=clave, panel=panel,
                    tope_efectivo=tope_efectivo, flujo=flujo, limite_iter=limite_iter,
                    tope_flujo=tope_flujo, proposito=proposito, motor=motor_pub,
                    bolsa_id=seleccion["bolsa_id"], fallback_desde=fallback_str,
                    leer_fn=_leer_si_existe, escribir_meta_fn=_escribir_meta, cerrar_fn=cerrar_despacho,
                )
            finally:
                if proc_pid is not None:
                    liberar_lock_workspace(clave=clave, pid=proc_pid)
                shutil.rmtree(tmp, ignore_errors=True)

        debe_saltar, bolsas_saltadas, motivos_saltos = bolsas_motores.evaluar_fallback_tras_ejecucion(
            seleccion, resultado, bolsas_saltadas=bolsas_saltadas,
            motivos_saltos=motivos_saltos, politica=seleccion["politica"],
        )
        if debe_saltar:
            bolsa_actual = seleccion["candidatas_restantes"][0]
            modelo_actual = None
            continue
        return _con_nombre_operativo(
            bolsas_motores.enriquecer_resultado_bolsa(resultado, seleccion, bolsas_saltadas, motivos_saltos),
            agent_id,
        )
