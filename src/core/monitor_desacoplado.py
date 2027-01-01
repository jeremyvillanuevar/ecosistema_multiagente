"""Monitor desacoplado en segundo plano y consulta barata `--estado` (S2.35).

Responsabilidad unica: lanzar el vigilante desacoplado (`--monitor <salida> --desacoplado`),
esperar hasta que el hijo cierre/corte/venza `--espera-total` escribiendo de forma atomica la
linea compacta en `deleg_<tag>.monitor.json`, y consultar ese archivo (`--estado`) sin gastar
esperas repetidas en la sesion raiz.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from src.core.eventos import _ruta_hermana, _tag_desde_ruta
from src.core.monitor import monitorizar_compacto, monitorizar_salida

_ROOT = Path(__file__).resolve().parents[2]
ESPERA_TOTAL_MONITOR_DEFAULT = 1500.0


def _espera_total_valida(valor):
    """`--espera-total` del monitor desacoplado: segundos >= 0 (tipo de argparse)."""
    try:
        segundos = float(valor)
    except (TypeError, ValueError):
        raise argparse.ArgumentTypeError(
            f"--espera-total: '{valor}' no es un numero de segundos"
        ) from None
    if segundos < 0:
        raise argparse.ArgumentTypeError(f"--espera-total: {segundos:g} s no puede ser negativo")
    return segundos


def ruta_monitor(ruta_salida) -> Path:
    """`deleg_<tag>.out.json` -> `deleg_<tag>.monitor.json` (o `<nombre>.monitor.json`)."""
    hermana = _ruta_hermana(ruta_salida, "monitor")
    if hermana is not None:
        return hermana
    ruta = Path(ruta_salida)
    return ruta.with_name(f"{ruta.name}.monitor.json")


def escribir_monitor_atomico(ruta_destino, datos: dict) -> Path:
    """Escribe una linea JSON UTF-8 sin BOM de forma atomica (archivo temporal + os.replace)."""
    destino = Path(ruta_destino)
    destino.parent.mkdir(parents=True, exist_ok=True)
    tmp = destino.with_name(f".{destino.name}.{os.getpid()}.tmp")
    contenido = json.dumps(datos, ensure_ascii=False) + "\n"
    try:
        tmp.write_text(contenido, encoding="utf-8", newline="\n")
        os.replace(tmp, destino)
    finally:
        if tmp.exists():
            tmp.unlink(missing_ok=True)
    return destino


def leer_estado_monitor(ruta_salida) -> dict:
    """Lee la ultima linea JSON de `deleg_<tag>.monitor.json` o devuelve `{"estado": "en_curso"}`."""
    destino = ruta_monitor(ruta_salida)
    try:
        lineas = [ln.strip() for ln in destino.read_text(encoding="utf-8").splitlines() if ln.strip()]
    except OSError:
        return {"estado": "en_curso"}
    if not lineas:
        return {"estado": "en_curso"}
    try:
        datos = json.loads(lineas[-1])
    except json.JSONDecodeError:
        return {"estado": "en_curso"}
    return datos if isinstance(datos, dict) else {"estado": "en_curso"}


def lanzar_monitor_desacoplado(
    ruta_salida,
    *,
    espera_total: float = ESPERA_TOTAL_MONITOR_DEFAULT,
    intervalo: float = 2.0,
    clave=None,
    popen=None,
) -> dict:
    """Lanza el trabajador de monitor en segundo plano y devuelve de inmediato el estado inicial."""
    ruta = Path(ruta_salida)
    clave_ef = clave if clave is not None else _tag_desde_ruta(ruta)
    destino = ruta_monitor(ruta)
    escribir_monitor_atomico(
        destino,
        {"estado": "en_curso", "completado": False, "clave": clave_ef, "salida": str(ruta)},
    )
    cmd = [
        sys.executable, "-m", "src.core.delegacion",
        "--monitor", str(ruta),
        "--monitor-trabajador",
        "--espera-total", str(float(espera_total)),
        "--intervalo", str(float(intervalo)),
    ]
    if clave_ef is not None:
        cmd += ["--clave", str(clave_ef)]
    kwargs = {
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "cwd": str(_ROOT),
        "close_fds": True,
    }
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(
            subprocess, "CREATE_NEW_PROCESS_GROUP", 0
        )
    proc = (subprocess.Popen if popen is None else popen)(cmd, **kwargs)
    return {
        "estado": "en_curso",
        "desacoplado": True,
        "pid_vigilante": getattr(proc, "pid", None),
        "monitor": str(destino),
        "salida": str(ruta),
        "clave": clave_ef,
        "espera_total": float(espera_total),
    }


def ejecutar_monitor_trabajador(
    ruta_salida,
    *,
    espera_total: float = ESPERA_TOTAL_MONITOR_DEFAULT,
    intervalo: float = 2.0,
    clave=None,
    dormir=None,
    reloj=None,
) -> dict:
    """Espera hasta cierre/corte/vencimiento de `espera_total` y escribe el compacto atomico.

    Si el despacho detached cierra fallido y la cascada lanza el siguiente intento, sigue
    esperando el nuevo despacho dentro de la misma ventana `espera_total`.
    """
    reloj_fn = time.monotonic if reloj is None else reloj
    inicio = reloj_fn()
    espera_lim = max(0.0, float(espera_total))
    ruta_actual = ruta_salida
    clave_actual = clave
    vistos: set[str] = set()
    while True:
        vistos.add(str(ruta_actual))
        restante = max(0.0, espera_lim - max(0.0, reloj_fn() - inicio))
        resumen = monitorizar_compacto(
            ruta_actual,
            max_espera=restante,
            intervalo=intervalo,
            clave=clave_actual,
            dormir=dormir,
            reloj=reloj,
        )
        cascada = resumen.get("cascada_continuada")
        if (
            not resumen.get("completado")
            and isinstance(cascada, dict)
            and cascada.get("salida")
            and str(cascada["salida"]) not in vistos
            and len(vistos) < 6
        ):
            ruta_actual = cascada["salida"]
            clave_actual = cascada.get("clave")
            escribir_monitor_atomico(
                ruta_monitor(ruta_salida),
                {
                    "estado": "en_curso",
                    "completado": False,
                    "clave": clave_actual,
                    "salida": str(ruta_actual),
                    "cascada_continuada": cascada,
                },
            )
            continue
        break
    escribir_monitor_atomico(ruta_monitor(ruta_salida), resumen)
    return resumen


def _imprimir_y_estado(datos: dict, procedencia: str | None, rc_procedencia: int, *, indentado: bool) -> int:
    """Imprime el JSON de monitor y devuelve `rc_procedencia` si la procedencia fue rechazada."""
    print(json.dumps(datos, ensure_ascii=False, indent=2 if indentado else None))
    if datos.get("estado") == "procedencia_rechazada":
        print(
            "AVISO: procedencia rechazada en el despacho vigilado "
            f"(clave={datos.get('clave')}): {procedencia}",
            file=sys.stderr,
        )
        return rc_procedencia
    return 0


def despachar_cli_monitor(args, *, rc_procedencia: int = 5) -> int:
    """Despacha los submodos de `--monitor` (normal, compacto, desacoplado, estado, trabajador)."""
    if getattr(args, "estado", False):
        datos = leer_estado_monitor(args.monitor)
        return _imprimir_y_estado(datos, datos.get("procedencia"), rc_procedencia, indentado=False)
    if getattr(args, "monitor_trabajador", False):
        resumen = ejecutar_monitor_trabajador(
            args.monitor,
            espera_total=args.espera_total,
            intervalo=args.intervalo,
            clave=args.clave,
        )
        return rc_procedencia if resumen.get("estado") == "procedencia_rechazada" else 0
    if getattr(args, "desacoplado", False):
        aviso = lanzar_monitor_desacoplado(
            args.monitor,
            espera_total=args.espera_total,
            intervalo=args.intervalo,
            clave=args.clave,
        )
        print(json.dumps(aviso, ensure_ascii=False))
        return 0
    if args.compacto:
        compacto = monitorizar_compacto(
            args.monitor,
            max_espera=args.max_espera,
            intervalo=args.intervalo,
            clave=args.clave,
        )
        return _imprimir_y_estado(compacto, compacto.get("procedencia"), rc_procedencia, indentado=False)
    resultado = monitorizar_salida(
        args.monitor,
        max_espera=args.max_espera,
        intervalo=args.intervalo,
        clave=args.clave,
    )
    proc = (resultado.get("cierre") or {}).get("procedencia")
    return _imprimir_y_estado(resultado, proc, rc_procedencia, indentado=True)
