"""Lanzador oficial de la SESION RAIZ (topologia A, encargo 27 / S2.22).

Topologia A (aprobada por Jeremy el 14-dic-2026): `arquitecto-ecosistema` corre como sesion
RAIZ (profundidad 0) y delega **un** salto a `programador` (hoja, profundidad 1). Hasta el
encargo 26 esa raiz se lanzaba con un script temporal fuera del repo: no aparecia en el ledger
ni en `python -m src.core.presupuesto reporte` y no tenia tope ejecutable (Nexo vigilaba a mano).

Este modulo formaliza ese lanzamiento reutilizando el camino de `delegacion --detach`:

- System prompt = SKILL.md del rol + bloque de skills, **SIN** `_GUARDRAIL_TERMINAL`: la raiz
  no es un agente hoja y debe poder delegar un salto (el hijo si recibe el cortacircuito).
- Modelo y proveedor salen SIEMPRE de `resolver_modelo_rol` (nunca de la CLI) y viajan con
  `--model` explicito.
- El entorno del proceso raiz ELIMINA toda variable `ECOSISTEMA_DELEGATION_*` y nunca la fija:
  la raiz es profundidad 0 por construccion (`PYTHONUTF8=1` para la consola cp1252).
- Fail-closed: si la profundidad actual no es 0 (somos un hijo), no se abre una raiz.
- La raiz escribe `logs/deleg_<tag>.out.json/.meta.json` (meta con `"sesion": "raiz"`), lanza el
  MISMO vigilante de costo e iteraciones y su cierre anota en el ledger costo, procedencia,
  estado y `sesion`: `--monitor`, `cerrar_despacho`, `presupuesto reporte` y la retencion la
  tratan igual que a un despacho.
- Topes por rol (`config_presupuesto.json`, bloque `por_rol`) y tope de flujo antes de lanzar,
  igual que `delegacion`; `--tope-usd`, `--max-iteraciones` y `--tope-flujo-usd` mandan.

Solo stdlib. Las pruebas son hermeticas: `subprocess.Popen` se sustituye por un falso y el
entorno de logs/ledger se redirige con `ECOSISTEMA_DELEGATION_LOGS_DIR`/`_LEDGER`.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from src.core import delegacion, llaves_proposito, presupuesto
from src.core.consola import habilitar_utf8
from src.core.logging_config import get_logger

logger = get_logger("SesionRaiz")

# Marca que viaja en `meta.json`, en el cierre y en el ledger para distinguir la raiz.
SESION_RAIZ = "raiz"
# Valores por defecto del lanzador (el timeout largo es el del cline-cli de la raiz).
TIMEOUT_DEFAULT = 2400
ESPERA_DEFAULT = 18
# Prefijo de las variables del cortacircuito: la raiz NO las hereda ni las fija.
_PREFIJO_DEPTH = "ECOSISTEMA_DELEGATION"


class SesionRaizBloqueadaError(RuntimeError):
    """Se intento abrir una sesion raiz desde un agente hijo (profundidad != 0), fail-closed."""


def entorno_raiz() -> dict:
    """Entorno del proceso raiz: SIN ninguna variable `ECOSISTEMA_DELEGATION_*`.

    La profundidad 0 de la raiz no se "hereda": se construye borrando el cortacircuito del
    entorno, de modo que un orquestador que a su vez corria con la variable puesta no convierta
    a la raiz en un hijo. `PYTHONUTF8=1` evita el `UnicodeEncodeError` cp1252 de Windows.
    """
    env = {k: v for k, v in os.environ.items() if not k.startswith(_PREFIJO_DEPTH)}
    env["PYTHONUTF8"] = "1"
    return env


def system_prompt_raiz(agent_id) -> str:
    """System prompt de la raiz: SKILL.md + bloque de skills, SIN el cortacircuito terminal."""
    rol = delegacion.normalizar_rol(agent_id)
    return delegacion.cargar_system_prompt(rol) + delegacion._bloque_skills(rol)


ROL_ARQUITECTO = "arquitecto-ecosistema"
ROLES_PLANIFICACION = frozenset(
    {
        "arquitecto-ecosistema",
        "despachador",
        "investigador-ia",
        "documentador",
        "control-costos",
        "consulta-genealogia",
    }
)


def _bloque_iter_raiz(limite_iter: int | None) -> str:
    """Bloque breve y fijo agregado al prompt de tarea para `arquitecto-ecosistema` raiz."""
    if limite_iter is not None:
        cabecera = f"[S2.35 ITER-RAIZ] Tienes un maximo de {limite_iter} iteraciones."
        cierre_parcial = (
            f"Si te acercas a {limite_iter - 10} iteraciones"
            if limite_iter > 10
            else f"Si te acercas a {limite_iter} iteraciones"
        )
    else:
        cabecera = "[S2.35 ITER-RAIZ] Sesion sin limite fijo de iteraciones."
        cierre_parcial = "Antes de cerrar o si la sesion se alarga"
    return (
        f"{cabecera} Cada llamada a --monitor cuenta como una iteracion aunque el hijo siga en curso. "
        'Para esperar a un hijo despachado con --detach: lanza UNA vez & .venv\\Scripts\\python.exe '
        '-m src.core.delegacion --monitor "<salida>" --compacto --desacoplado --espera-total 1500 '
        "(vuelve enseguida) y mientras tanto avanza trabajo util; consulta con "
        '& .venv\\Scripts\\python.exe -m src.core.delegacion --monitor "<salida>" --estado '
        r"o Get-Content logs\deleg_<tag>.monitor.json. No repitas --monitor bloqueante en bucle. "
        "No releas archivos ya leidos. Lanza pytest con Start-Process y lee solo el resumen final. "
        f"{cierre_parcial}, deja por escrito un resultado parcial util (hecho, pendiente, siguiente paso) "
        "antes de seguir."
    )


def _tarea_raiz_con_instrucciones(rol: str, task: str, limite_iter: int | None) -> str:
    """Agrega ITER-RAIZ (arquitecto) y la restriccion .env (roles de planificacion)."""
    if rol == ROL_ARQUITECTO:
        bloque = _bloque_iter_raiz(limite_iter)
        base = (task or "").rstrip()
        resultado = f"{base}\n\n{bloque}" if base else bloque
        return delegacion.agregar_restriccion_env(resultado)
    if rol in ROLES_PLANIFICACION:
        return delegacion.agregar_restriccion_env(task)
    return task


def construir_comando_raiz(agent_id, task, timeout=TIMEOUT_DEFAULT, json_output=True):
    """(cmd, provider, model, prioridad) de la raiz, con `--model` explicito del SSOT.

    Mismo esqueleto que `delegacion.construir_comando` (yolo `-y`, `--json`, `--cwd`), pero sin
    `_GUARDRAIL_TERMINAL`: la raiz SI puede delegar un salto. El modelo nunca se toma de la CLI.
    """
    rol = delegacion.normalizar_rol(agent_id)
    provider, model, prioridad = delegacion.resolver_modelo_rol(rol)
    cmd = [
        delegacion._ruta_cline_cli(),
        "--provider", provider,
        "--model", model,
        "--system", system_prompt_raiz(rol),
        "--cwd", str(delegacion._ROOT),
        "-y",
        "--json",
    ]
    if timeout:
        cmd += ["--timeout", str(int(timeout))]
    cmd.append(task)
    return cmd, provider, model, prioridad


def lanzar_sesion_raiz(
    agent_id,
    task,
    *,
    tope_usd=None,
    max_iteraciones=None,
    max_minutos=None,
    flujo=None,
    tope_flujo_usd=None,
    timeout=TIMEOUT_DEFAULT,
    espera=ESPERA_DEFAULT,
    dry_run=False,
    proposito=None,
):
    """Lanza la sesion raiz en segundo plano por el MISMO camino que `delegacion --detach`.

    Devuelve el JSON del despacho (`pid`, `salida`, `clave`, `tope_usd`, `max_iteraciones`,
    `max_minutos`, `flujo`, `sesion`, `proposito`) o, con `dry_run=True`, el comando construido sin
    lanzar nada.

    Fail-closed: `profundidad_actual() != 0` => `SesionRaizBloqueadaError` (ni siquiera en
    dry-run: un hijo no puede abrir una raiz). Con `flujo`, el tope del flujo se verifica ANTES
    de lanzar (igual que delegacion) y el tope efectivo baja al saldo disponible.

    `proposito` (S2.31): proposito de llave (`diario` por defecto, o el heredado por
    `ECOSISTEMA_PROPOSITO_LLAVE`). `pruebas-juez` agrega `--config <perfil>` y pone la llave del
    archivo de pruebas solo en el entorno de la raiz; si falta, no se lanza nada.
    """
    rol = delegacion.normalizar_rol(agent_id)
    proposito = llaves_proposito.resolver_proposito(proposito)
    profundidad = delegacion.profundidad_actual()
    if profundidad != 0:
        logger.error(
            f"Sesion raiz bloqueada: profundidad {profundidad} != 0 para '{rol}' "
            "(un agente hijo no puede abrir una raiz)"
        )
        raise SesionRaizBloqueadaError(
            f"Sesion raiz bloqueada (fail-closed): profundidad {profundidad} != 0. "
            "Solo el orquestador de nivel raiz puede abrir una sesion raiz."
        )

    tope_efectivo = presupuesto.tope_por_despacho(rol) if tope_usd is None else float(tope_usd)
    tope_flujo = presupuesto.tope_por_flujo() if tope_flujo_usd is None else float(tope_flujo_usd)
    limite_iter = presupuesto.max_iteraciones(rol) if max_iteraciones is None else int(max_iteraciones)
    if limite_iter <= 0:
        limite_iter = None
    # Freno primario por TIEMPO (26-dic-2026): el de la raiz (por_rol.arquitecto-ecosistema).
    limite_min = presupuesto.max_minutos(rol) if max_minutos is None else float(max_minutos)
    if limite_min <= 0:
        limite_min = None
    task_efectiva = _tarea_raiz_con_instrucciones(rol, task, limite_iter)

    cmd, provider, model, prioridad = construir_comando_raiz(rol, task_efectiva, timeout)
    cmd = llaves_proposito.aplicar_a_comando(cmd, proposito)

    base = {
        "agent_id": rol,
        "sesion": SESION_RAIZ,
        "provider": provider,
        "model": model,
        "prioridad": prioridad,
        "profundidad": profundidad,
        "tope_usd": tope_efectivo,
        "flujo": flujo,
        "max_iteraciones": limite_iter,
        "max_minutos": limite_min,
        "tope_flujo_usd": tope_flujo,
        "proposito": proposito,
    }
    logger.info(
        f"Sesion raiz '{rol}' | {provider}/{model} | tope={tope_efectivo} "
        f"| max_iteraciones={limite_iter} | max_minutos={limite_min} | proposito={proposito} "
        f"| dry_run={dry_run}"
    )
    # Gobernanza de modelos: el modelo es forzado por el lanzador, por lo que debe dar MATCH.
    delegacion.registrar_procedencia(delegacion.verificar_procedencia(rol, model, provider))

    if dry_run:
        return {**base, "dry_run": True, "comando": cmd}

    if flujo:
        try:
            saldo = presupuesto.verificar_presupuesto(flujo, tope_flujo, delegacion.ruta_ledger())
        except presupuesto.PresupuestoSobrepasadoError as exc:
            logger.error(f"Sesion raiz bloqueada por presupuesto: {exc}")
            return {
                **base,
                "bloqueado_por_presupuesto": True,
                "motivo": str(exc),
                "completado": False,
            }
        tope_efectivo = min(tope_efectivo, saldo)

    clave = delegacion.clave_idempotencia(rol, task_efectiva)
    # Entorno del proposito ANTES de lanzar: si la llave falta, fail-closed sin proceso.
    env_raiz = llaves_proposito.entorno_con_proposito(entorno_raiz(), proposito)
    env_vigilante = None
    if proposito != llaves_proposito.PROPOSITO_DIARIO:
        env_vigilante = llaves_proposito.sin_llave(env_raiz)
    resultado = delegacion._despachar_en_segundo_plano(
        rol, provider, model, prioridad, cmd, clave, delegacion.ruta_ledger(), 0, espera,
        tope_usd=tope_efectivo, flujo=flujo, max_iteraciones=limite_iter,
        env=env_raiz, sesion=SESION_RAIZ, env_vigilante=env_vigilante,
        max_minutos=limite_min,
    )
    resultado["tope_usd"] = tope_efectivo
    resultado["max_iteraciones"] = limite_iter
    resultado["max_minutos"] = limite_min
    resultado["tope_flujo_usd"] = tope_flujo
    return resultado


def _main(argv=None):
    """CLI: `python -m src.core.sesion_raiz --rol <rol> --task|--task-file ...`.

    Salida JSON como la de `delegacion --detach`. Codigos: 0 exito (o dry-run), 2 sesion raiz
    bloqueada por profundidad o argumentos invalidos, 3 despacho omitido por idempotencia
    (no aplica aqui), 4 presupuesto del flujo agotado (no se lanzo nada), rc del hijo si fallo.
    """
    habilitar_utf8()  # UTF-8 en consola cp1252 de Windows

    parser = argparse.ArgumentParser(
        prog="python -m src.core.sesion_raiz",
        description=(
            "Lanzador oficial de la sesion raiz (topologia A): rol del SSOT a profundidad 0, "
            "con modelo forzado, tope de costo e iteraciones del rol y ledger igual que un despacho."
        ),
    )
    parser.add_argument("--rol", required=True, metavar="ROL", help="Rol del SSOT que corre como raiz")
    grupo = parser.add_mutually_exclusive_group(required=True)
    grupo.add_argument("--task", metavar="TAREA", help="Tarea/encargo de la raiz")
    grupo.add_argument("--task-file", metavar="RUTA", help="Archivo con el encargo (excluyente con --task)")
    parser.add_argument(
        "--tope-usd", type=float, default=None, metavar="USD",
        help="Tope de costo de la raiz (default: por_rol.<rol> de config_presupuesto.json)",
    )
    parser.add_argument(
        "--max-iteraciones", type=int, default=None, metavar="N",
        help="Iteraciones maximas del arbol (default: por_rol.<rol>; <= 0 desactiva el freno)",
    )
    parser.add_argument(
        "--max-minutos", type=float, default=None, metavar="MIN",
        help=(
            "Minutos maximos de la raiz (freno primario; default: por_rol.<rol>.max_minutos; "
            "<= 0 desactiva el freno)"
        ),
    )
    parser.add_argument(
        "--flujo", default=None, metavar="ID",
        help="Flujo al que pertenece la raiz: su gasto acumulado no puede superar el tope del flujo",
    )
    parser.add_argument(
        "--tope-flujo-usd", type=float, default=None, metavar="USD",
        help="Tope acumulado del flujo (default: tope_usd_por_flujo de config_presupuesto.json)",
    )
    parser.add_argument(
        "--timeout", type=int, default=TIMEOUT_DEFAULT,
        help=f"Timeout de cline-cli en segundos (default {TIMEOUT_DEFAULT})",
    )
    parser.add_argument(
        "--espera", type=float, default=ESPERA_DEFAULT,
        help=f"Segundos maximos a esperar antes de dejarla en segundo plano (default {ESPERA_DEFAULT})",
    )
    parser.add_argument("--dry-run", action="store_true", help="No ejecuta; imprime el comando construido")
    parser.add_argument(
        "--proposito",
        default=None,
        metavar="NOMBRE",
        help=(
            "Proposito de llave de OpenRouter (config_llaves.json): 'diario' (perfil por defecto) "
            f"o 'pruebas-juez' (llave de evals/juez). Default: ${llaves_proposito.ENV_PROPOSITO} "
            "heredada o 'diario'"
        ),
    )
    args = parser.parse_args(argv)

    task = args.task
    if args.task_file is not None:
        if not args.task_file.strip():
            parser.error("--task-file: la ruta no puede estar vacia")
        ruta_encargo = Path(args.task_file).resolve()
        if not ruta_encargo.is_file():
            parser.error(f"--task-file: no existe el archivo '{args.task_file}'")
        task = (
            f"Lee y ejecuta exactamente las instrucciones de {ruta_encargo}. "
            f"Tu directorio de trabajo es {delegacion._ROOT}. Usa rutas relativas o dentro de esa "
            "carpeta; no hagas cd a otra carpeta. "
            "Sigue el circuito de tu SKILL.md."
        )

    try:
        resultado = lanzar_sesion_raiz(
            args.rol,
            task,
            tope_usd=args.tope_usd,
            max_iteraciones=args.max_iteraciones,
            max_minutos=args.max_minutos,
            flujo=args.flujo,
            tope_flujo_usd=args.tope_flujo_usd,
            timeout=args.timeout,
            espera=args.espera,
            dry_run=args.dry_run,
            proposito=args.proposito,
        )
    except SesionRaizBloqueadaError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    except (
        llaves_proposito.PropositoDesconocidoError,
        llaves_proposito.LlavePropositoError,
        llaves_proposito.ConfigLlavesError,
    ) as exc:
        # Fail-closed (S2.31): no se lanzo nada; el mensaje nunca lleva el valor de la llave.
        print(f"ERROR de llave/proposito: {exc}", file=sys.stderr)
        return delegacion.RC_LLAVE_PROPOSITO

    print(json.dumps(resultado, ensure_ascii=False, indent=2))
    if resultado.get("bloqueado_por_presupuesto"):
        print(
            "AVISO: sesion raiz bloqueada por presupuesto "
            f"(flujo={resultado.get('flujo')}): {resultado.get('motivo')}",
            file=sys.stderr,
        )
        return 4
    if resultado.get("dry_run"):
        return 0
    # Procedencia rechazada (H-7): fallo duro con el MISMO codigo que la delegacion (se importa
    # la constante, no se duplica el numero).
    cierre = resultado.get("cierre") or {}
    if (
        cierre.get("estado") == "procedencia_rechazada"
        or resultado.get("estado") == "procedencia_rechazada"
    ):
        print(
            "AVISO: procedencia rechazada "
            f"(rol={cierre.get('agent_id') or resultado.get('agent_id')}, "
            f"clave={cierre.get('clave') or resultado.get('clave')}): "
            f"{cierre.get('procedencia') or 'MISMATCH'}",
            file=sys.stderr,
        )
        return delegacion.RC_PROCEDENCIA_RECHAZADA
    rc = resultado.get("returncode", 0)
    return 0 if rc == 0 else int(rc)


if __name__ == "__main__":
    sys.exit(_main())
