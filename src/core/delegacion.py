"""Fachada CLI del despacho de roles con modelo forzado.

Responsabilidad unica: ser el punto de entrada `python -m src.core.delegacion` y el unico nombre de
import estable para el resto del ecosistema. La CLI (`_main`) no tiene logica de despacho: resuelve
las opciones y delega en `runner` (lanzar), `monitor` (esperar) y `ledger` (idempotencia). Ademas
re-exporta TODO lo que el ecosistema importaba de este modulo, para que `sesion_raiz`, los evals y
las pruebas sigan funcionando sin cambios.

Esta particion (E1 del Bloque E) separo el codigo por responsabilidad: `roles_repo` (catalogo de
roles), `ledger` (idempotencia y estado), `eventos` (lectura del JSONL), `cortacircuito` (tope de
anidamiento), `cierre` (estado y procedencia), `monitor` (frenos y espera) y `runner` (lanzamiento).
Ninguno de ellos importa esta fachada: la dependencia va en un solo sentido.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from src.core import llaves_proposito
from src.core.cierre import (
    _cerrar_por_iteraciones,
    _cerrar_por_tope,
    _procedencia_del_cierre,
    _resultado_detenido,
    _tope_y_pid_de_meta,
    cerrar_despacho,
)
from src.core.consola import habilitar_utf8
from src.core.cortacircuito import (
    _ENV_PROFUNDIDAD,
    MAX_DEPTH,
    DelegacionBloqueadaError,
    entorno_hijo,
    profundidad_actual,
)
from src.core.eventos import (
    _TIPOS_EVENTO_DONE,
    _extras_de_tope,
    _iterar_eventos_jsonl,
    _ruta_hermana,
    _tag_desde_ruta,
    buscar_evento_done,
    buscar_modelo_despacho,
    buscar_run_result,
    extraer_metricas,
)
from src.core.gate_modelos import (
    extraer_modelo_agent_event,
    extraer_modelo_run_result,
    procedencia_por_corte,
    registrar_procedencia,
    verificar_procedencia,
    verificar_procedencia_evento,
)
from src.core.ledger import (
    _ENV_LEDGER,
    _ENV_LOGS_DIR,
    _LEDGER_DEFAULT,
    ESTADOS_COMPLETADOS,
    ESTADOS_NO_BLOQUEANTES,
    IDEMPOTENCIA_EN_VUELO_SEGUNDOS,
    IDEMPOTENCIA_TTL_SEGUNDOS,
    RC_PROCEDENCIA_RECHAZADA,
    anotar_despacho,
    clave_idempotencia,
    despacho_reciente,
    registrar_alerta_procedencia,
    ruta_alertas,
    ruta_ledger,
    ruta_logs_delegacion,
)
from src.core.logging_config import get_logger
from src.core.monitor import (
    _SIGUE_CORRIENDO,
    MAX_ESPERA_MONITOR,
    _esperar_hijo,
    _lanzar_vigilante,
    _max_espera_valida,
    _supera_iteraciones,
    _supera_tope,
    monitorizar_compacto,
    monitorizar_salida,
)
from src.core.roles_repo import (
    _CONFIG_ROLES,
    _GUARDRAIL_TERMINAL,
    _ROLES_OPERATIVOS,
    _SKILLS_DIR,
    RolDesconocidoError,
    _bloque_skills,
    _con_nombre_operativo,
    _ruta_cline_cli,
    cargar_alias_legados,
    cargar_config_roles,
    cargar_roles_operativos,
    cargar_system_prompt,
    construir_comando,
    nombre_operativo,
    normalizar_rol,
    resolver_modelo_rol,
    skills_de_rol,
)
from src.core.runner import (
    _despachar_en_segundo_plano,
    _leer_si_existe,
    lanzar_agente_rol,
)

# La fachada expone TODO lo que el ecosistema importaba de `src.core.delegacion` (sesion_raiz,
# evals, presupuesto y las pruebas). El orden es el que exige RUF022 (isort): no lo agrupes por
# modulo, se rompe el linter.
__all__ = [
    "ESTADOS_COMPLETADOS",
    "ESTADOS_NO_BLOQUEANTES",
    "IDEMPOTENCIA_EN_VUELO_SEGUNDOS",
    "IDEMPOTENCIA_TTL_SEGUNDOS",
    "MAX_DEPTH",
    "MAX_ESPERA_MONITOR",
    "RC_PROCEDENCIA_RECHAZADA",
    "_CONFIG_ROLES",
    "_ENV_LEDGER",
    "_ENV_LOGS_DIR",
    "_ENV_PROFUNDIDAD",
    "_GUARDRAIL_TERMINAL",
    "_LEDGER_DEFAULT",
    "_ROLES_OPERATIVOS",
    "_ROOT",
    "_SIGUE_CORRIENDO",
    "_SKILLS_DIR",
    "_TIPOS_EVENTO_DONE",
    "DelegacionBloqueadaError",
    "RolDesconocidoError",
    "_bloque_skills",
    "_cerrar_por_iteraciones",
    "_cerrar_por_tope",
    "_con_nombre_operativo",
    "_despachar_en_segundo_plano",
    "_esperar_hijo",
    "_extras_de_tope",
    "_iterar_eventos_jsonl",
    "_lanzar_vigilante",
    "_leer_si_existe",
    "_main",
    "_max_espera_valida",
    "_procedencia_del_cierre",
    "_resultado_detenido",
    "_ruta_cline_cli",
    "_ruta_hermana",
    "_supera_iteraciones",
    "_supera_tope",
    "_tag_desde_ruta",
    "_tope_y_pid_de_meta",
    "anotar_despacho",
    "buscar_evento_done",
    "buscar_modelo_despacho",
    "buscar_run_result",
    "cargar_alias_legados",
    "cargar_config_roles",
    "cargar_roles_operativos",
    "cargar_system_prompt",
    "cerrar_despacho",
    "clave_idempotencia",
    "construir_comando",
    "despacho_reciente",
    "entorno_hijo",
    "extraer_metricas",
    "extraer_modelo_agent_event",
    "extraer_modelo_run_result",
    "lanzar_agente_rol",
    "monitorizar_compacto",
    "monitorizar_salida",
    "nombre_operativo",
    "normalizar_rol",
    "procedencia_por_corte",
    "profundidad_actual",
    "registrar_alerta_procedencia",
    "registrar_procedencia",
    "resolver_modelo_rol",
    "ruta_alertas",
    "ruta_ledger",
    "ruta_logs_delegacion",
    "skills_de_rol",
    "verificar_procedencia",
    "verificar_procedencia_evento",
]

logger = get_logger("Delegacion")

# Raiz del proyecto (delegacion.py esta en src/core/)
_ROOT = Path(__file__).resolve().parents[2]
# rc propio de un fallo de llave/proposito (S2.31): 5 ya es `procedencia_rechazada`.
RC_LLAVE_PROPOSITO = 6


def _main(argv=None):
    """CLI: despacha un rol FORZANDO su modelo (provider/model) via cline-cli.

    Es la via que el orquestador DEBE usar en lugar de la herramienta de equipos
    integrada. Motivo (incidente session_1796575531144_tdfnn): el runtime de equipos
    hereda el modelo de la sesion padre y NO puede fijar el del rol; por eso
    `consulta-genealogia` corria en deepseek en vez de gemini-3.5-flash-lite.
    """
    import argparse

    habilitar_utf8()  # E/S en UTF-8: evita UnicodeEncodeError cp1252 al imprimir el JSON.

    parser = argparse.ArgumentParser(
        description="Despacho de roles con modelo forzado (gobernanza de modelos)."
    )
    grupo = parser.add_mutually_exclusive_group(required=False)
    grupo.add_argument("--agent", metavar="ROL", help="ID del rol (p.ej. consulta-genealogia)")
    grupo.add_argument(
        "--auto",
        action="store_true",
        help="Enrutamiento DINAMICO por significado (src/core/enrutador.py, SSOT): infiere el rol de --task",
    )
    grupo.add_argument(
        "--monitor",
        metavar="RUTA_SALIDA",
        help=(
            "Espera acotada: vigila la salida de un despacho --detach y sale EN CUANTO aparece el "
            "evento 'done' (evita el anti-bucle del arnes por comandos de shell repetidos)"
        ),
    )
    parser.add_argument("--task", metavar="TAREA", help="Tarea a delegar (obligatoria con --agent/--auto)")
    parser.add_argument(
        "--task-file",
        metavar="RUTA",
        default=None,
        help=(
            "Archivo con el encargo: la tarea pasa a ser 'Lee y ejecuta exactamente las instrucciones "
            "de <ruta absoluta>. Sigue el circuito de tu SKILL.md.' (excluyente con --task)"
        ),
    )
    parser.add_argument("--timeout", type=int, default=0, help="Timeout en segundos (0 = sin limite)")
    parser.add_argument("--dry-run", action="store_true", help="No ejecuta; imprime el comando construido")
    parser.add_argument("--act", action="store_true", help="Modo act (requiere aprobacion) en vez de yolo")
    parser.add_argument(
        "--force",
        action="store_true",
        help="ignora la idempotencia: despacha aunque el mismo despacho ya se haya completado hace menos de 300 s",
    )
    parser.add_argument(
        "--detach",
        action="store_true",
        help="Ejecuta en segundo plano (espera acotada) para no exceder el limite del shell (~30s)",
    )
    parser.add_argument(
        "--espera",
        type=int,
        default=25,
        help="Segundos maximos a esperar en modo --detach antes de dejarlo en segundo plano",
    )
    parser.add_argument(
        "--max-espera",
        type=_max_espera_valida,
        default=25.0,
        help=(
            "Segundos maximos que --monitor espera el evento 'done' antes de devolver un estado "
            f"(0..{MAX_ESPERA_MONITOR}; el shell del orquestador corta a ~30 s, ver la nota del "
            "monitor de espera larga)"
        ),
    )
    parser.add_argument(
        "--intervalo",
        type=float,
        default=2.0,
        help="Segundos entre sondeos del archivo de salida en modo --monitor",
    )
    parser.add_argument(
        "--clave",
        default=None,
        help="Clave de idempotencia del despacho vigilado (la devuelve --detach); si falta, se deriva de RUTA_SALIDA",
    )
    parser.add_argument(
        "--compacto",
        action="store_true",
        help=(
            "Con --monitor: imprime UNA linea JSON corta (estado, completado, iteraciones, costo_usd, "
            "segundos esperados, cierre y procedencia) en vez del JSON completo indentado"
        ),
    )
    parser.add_argument(
        "--tope-usd",
        type=float,
        default=None,
        metavar="USD",
        help="Tope de costo de ESTE despacho (default: tope_usd_por_despacho de config_presupuesto.json)",
    )
    parser.add_argument(
        "--flujo",
        default=None,
        metavar="ID",
        help="Flujo al que pertenece el despacho: su gasto acumulado no puede superar tope_usd_por_flujo",
    )
    parser.add_argument(
        "--max-iteraciones",
        type=int,
        default=None,
        metavar="N",
        help=(
            "Iteraciones maximas del arbol antes de detenerlo (default: max_iteraciones_por_despacho "
            "de config_presupuesto.json). Sobreescribe la config; <= 0 desactiva el freno"
        ),
    )
    parser.add_argument(
        "--tope-flujo-usd",
        type=float,
        default=None,
        metavar="USD",
        help=(
            "Tope acumulado del flujo (default: tope_usd_por_flujo de config_presupuesto.json). "
            "Sobreescribe la config sin editarla"
        ),
    )
    parser.add_argument(
        "--proposito",
        default=None,
        metavar="NOMBRE",
        help=(
            "Proposito de llave de OpenRouter (config_llaves.json): 'diario' (perfil por defecto, "
            f"sin cambios) o 'pruebas-juez' (llave de evals/juez). Default: ${llaves_proposito.ENV_PROPOSITO} "
            "heredada o 'diario'"
        ),
    )
    args = parser.parse_args(argv)

    # Modo monitor: NO despacha; vigila una salida ya lanzada y sale en cuanto aparece `done`.
    # Es la via que el orquestador DEBE usar para no repetir comandos de shell identicos.
    if args.monitor:
        if args.compacto:
            # Encargo 29: espera barata de UNA linea (el shell del orquestador corta a 30 s).
            compacto = monitorizar_compacto(
                args.monitor,
                max_espera=args.max_espera,
                intervalo=args.intervalo,
                clave=args.clave,
            )
            print(json.dumps(compacto, ensure_ascii=False))
            if compacto.get("estado") == "procedencia_rechazada":
                print(
                    "AVISO: procedencia rechazada en el despacho vigilado "
                    f"(clave={compacto.get('clave')}): {compacto.get('procedencia')}",
                    file=sys.stderr,
                )
                return RC_PROCEDENCIA_RECHAZADA
            return 0
        resultado = monitorizar_salida(
            args.monitor,
            max_espera=args.max_espera,
            intervalo=args.intervalo,
            clave=args.clave,
        )
        print(json.dumps(resultado, ensure_ascii=False, indent=2))
        # H-7: un cierre con procedencia rechazada es un FALLO DURO tambien en el monitor (antes
        # salia con 0 y el orquestador lo daba por bueno).
        if resultado.get("estado") == "procedencia_rechazada":
            print(
                "AVISO: procedencia rechazada en el despacho vigilado "
                f"(clave={resultado.get('clave')}): "
                f"{(resultado.get('cierre') or {}).get('procedencia')}",
                file=sys.stderr,
            )
            return RC_PROCEDENCIA_RECHAZADA
        return 0

    # Validacion de los modos de despacho (--agent / --auto).
    if not (args.agent or args.auto):
        parser.error("Debe indicar --agent, --auto o --monitor")
    # --task y --task-file son mutuamente excluyentes; el archivo debe existir.
    if args.task is not None and args.task_file is not None:
        parser.error("--task y --task-file son mutuamente excluyentes")
    if args.task_file is not None:
        if not args.task_file.strip():
            parser.error("--task-file: la ruta no puede estar vacia")
        if args.auto:
            # El enrutamiento por significado necesita la CONSULTA, no la ruta de un archivo:
            # con --task-file la tarea es una instruccion fija y el ruteo elegiria mal (fail-closed).
            parser.error("--task-file requiere --agent (con --auto la consulta no estaria en la tarea)")
        ruta_encargo = Path(args.task_file).resolve()
        if not ruta_encargo.is_file():
            parser.error(f"--task-file: no existe el archivo '{args.task_file}'")
        args.task = (
            f"Lee y ejecuta exactamente las instrucciones de {ruta_encargo}. "
            f"Tu directorio de trabajo es {_ROOT}. Usa rutas relativas o dentro de esa "
            "carpeta; no hagas cd a otra carpeta. "
            "Sigue el circuito de tu SKILL.md."
        )
    if not args.task:
        parser.error("--task o --task-file es obligatorio para --agent/--auto")

    agent_id = args.agent
    decision = None
    aviso_fallback = False
    if args.auto:
        # Enrutamiento por significado (no por palabra clave). Fail-closed: el enrutador
        # solo devuelve roles registrados y enrutables (o su rol_fallback); el despacho
        # sigue pasando por la via forzada (modelo del rol) y el cortacircuito.
        from src.core.enrutador import METODO_FALLBACK, enrutar

        decision = enrutar(args.task)
        agent_id = decision.rol
        logger.info(f"Auto-ruteo: '{agent_id}' ({decision.metodo}, conf={decision.confianza:.2f})")
        # B3 (H-3): un fallback NO es un ruteo por intencion. Se hace VISIBLE al usuario:
        # aviso en stderr + `"aviso_fallback": true` en el JSON, sin cambiar el despacho.
        aviso_fallback = decision.metodo == METODO_FALLBACK
        if aviso_fallback:
            logger.warning(
                f"Enrutamiento por fallback: rol={decision.rol} "
                f"conf={decision.confianza:.2f} motivo={decision.motivo}"
            )
            top3 = ", ".join(f"{rol}={puntaje:.3f}" for rol, puntaje in decision.ranking[:3])
            print(
                "AVISO: enrutamiento por fallback -> "
                f"{decision.rol} (confianza {decision.confianza:.2f}; "
                f"motivo: {decision.motivo}; top-3: {top3})",
                file=sys.stderr,
            )

    try:
        resultado = lanzar_agente_rol(
            agent_id,
            args.task,
            timeout=args.timeout,
            json_output=True,
            dry_run=args.dry_run,
            yolo=not args.act,
            detach=args.detach,
            espera=args.espera,
            forzar=args.force,
            tope_usd=args.tope_usd,
            flujo=args.flujo,
            max_iteraciones=args.max_iteraciones,
            tope_flujo_usd=args.tope_flujo_usd,
            proposito=args.proposito,
        )
    except (
        llaves_proposito.PropositoDesconocidoError,
        llaves_proposito.LlavePropositoError,
        llaves_proposito.ConfigLlavesError,
    ) as exc:
        # Fail-closed: no se lanzo nada. El mensaje nombra proposito y ruta, nunca el valor.
        print(f"ERROR de llave/proposito: {exc}", file=sys.stderr)
        return RC_LLAVE_PROPOSITO
    if decision is not None:
        resultado = {**resultado, "enrutamiento": decision.a_dict()}
        if aviso_fallback:
            resultado["aviso_fallback"] = True
    print(json.dumps(resultado, ensure_ascii=False, indent=2))
    # Presupuesto agotado (S2.21): no se lanzo nada; rc 4 lo distingue de un fallo del hijo.
    if resultado.get("bloqueado_por_presupuesto"):
        print(
            "AVISO: despacho bloqueado por presupuesto "
            f"(flujo={resultado.get('flujo')}): {resultado.get('motivo')}",
            file=sys.stderr,
        )
        return 4
    # Despacho omitido por idempotencia: NO es un exito silencioso (antes salia con 0).
    if resultado.get("omitido"):
        print(
            "AVISO: despacho omitido por idempotencia "
            f"(clave={resultado.get('clave')}); no se lanzo ningun proceso.",
            file=sys.stderr,
        )
        return 3
    # Procedencia rechazada (H-7): fallo duro con codigo propio, ANTES del rc del hijo (un
    # MISMATCH con rc 0 devolvia 0 y se presentaba como exito).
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
        return RC_PROCEDENCIA_RECHAZADA
    rc = resultado.get("returncode", 0)
    return 0 if rc == 0 else int(rc)


if __name__ == "__main__":
    sys.exit(_main())
