"""CLI del banco de evaluacion (S2.18).

Uso:
    python -m src.systems.evals.ejecutar_evals --solo-ruteo
    python -m src.systems.evals.ejecutar_evals --tareas 3 [--tope 0.05]

Capa 1 (ruteo) es determinista y gratis. Capa 2 despacha el rol real en un clon
desechable y lo juzga con UNA llamada a un modelo de otra familia. Nunca se gasta sin
`--tareas`; el tope se respeta antes de lanzar cada caso y antes de cada juez.
Salida: 0 corrida terminada, 2 el repo principal cambio, 1 error de uso/configuracion.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

from src.core.consola import habilitar_utf8
from src.core.delegacion import buscar_evento_done, buscar_run_result, extraer_metricas
from src.systems.evals import clon as clon_mod
from src.systems.evals.juez import juzgar as juzgar_real
from src.systems.evals.juez import obtener_api_key
from src.systems.evals.ruteo import RUTA_CONFIG, cargar_casos, casos_de, evaluar_ruteo

RAIZ_PRINCIPAL = clon_mod.RAIZ_PRINCIPAL
RUTA_RESULTADOS = RAIZ_PRINCIPAL / "logs" / "evals"
_CLAVES_CONFIG = (
    "modelo_juez",
    "max_tokens_juez",
    "tope_usd",
    "costo_estimado_caso_usd",
    "timeout_agente_s",
    "dir_clones",
)


class ErrorConfiguracion(RuntimeError):
    """Configuracion del banco invalida (fail-closed, sin gastar)."""


def cargar_config(ruta: Path | None = None) -> dict:
    """Lee `config_evals.json` y exige las claves minimas (nada cableado en el codigo)."""
    with open(ruta or RUTA_CONFIG, encoding="utf-8") as f:
        config = json.load(f)
    faltan = [clave for clave in _CLAVES_CONFIG if clave not in config]
    if faltan:
        raise ErrorConfiguracion(f"config_evals.json sin claves obligatorias: {', '.join(faltan)}")
    return config


def _ultima_salida(clon: Path) -> Path | None:
    """Ultimo `deleg_<tag>.out.json` del clon (el despacho escribe uno por caso)."""
    salidas = sorted(
        (clon / "logs").glob("deleg_*.out.json"), key=lambda p: p.stat().st_mtime
    )
    return salidas[-1] if salidas else None


def _leer_cierre(ruta_salida: Path) -> dict | None:
    """Cierre del despacho (`deleg_<tag>.cierre.json`), o None si aun no se escribio."""
    ruta = ruta_salida.with_name(ruta_salida.name.replace(".out.json", ".cierre.json"))
    try:
        return json.loads(ruta.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def despachar_en_clon(
    clon,
    rol: str,
    consulta: str,
    timeout_s: int,
    *,
    python: str | None = None,
    ejecutar=subprocess.run,
) -> dict:
    """Despacha el rol real dentro del clon y devuelve rc, texto final, costo y cierre.

    Usa la via forzada (`src.core.delegacion --agent <rol> --force`): el hijo corre con el
    modelo del rol y escribe `logs/deleg_<tag>.out.json` DENTRO del clon. `--force` salta
    la idempotencia (el banco quiere medir cada caso, no omitirlo).
    """
    cmd = [
        python or sys.executable,
        "-m",
        "src.core.delegacion",
        "--agent",
        rol,
        "--task",
        consulta,
        "--timeout",
        str(timeout_s),
        "--force",
    ]
    inicio = time.monotonic()
    try:
        proc = ejecutar(
            cmd,
            cwd=str(clon),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_s + 120,
            env=clon_mod.env_limpio(),
            check=False,
        )
        rc = proc.returncode
        salida = (proc.stdout or "") + (proc.stderr or "")
    except subprocess.TimeoutExpired as exc:
        rc = -1
        salida = f"timeout del despacho: {exc}"
    duracion = round(time.monotonic() - inicio, 1)
    out = _ultima_salida(Path(clon))
    texto, cierre, costo = "", None, 0.0
    if out is not None:
        evento = buscar_evento_done(out) or {}
        texto = evento.get("texto") or ""
        cierre = _leer_cierre(out)
        costo = float(extraer_metricas(buscar_run_result(out)).get("totalCost") or 0.0)
    return {
        "rc": rc,
        "texto": texto,
        "costo_usd": costo,
        "cierre": cierre,
        "duracion_s": duracion,
        "salida": salida[-2000:],
    }


def _resultado_base(caso: dict, **extra) -> dict:
    """Ficha de resultado de un caso de tarea (todas las claves siempre presentes)."""
    base = {
        "id": caso["id"],
        "tipo": caso["tipo"],
        "consulta": caso["consulta"],
        "rol_esperado": caso["rol_esperado"],
        "estado": "pendiente",
        "puntaje": None,
        "cumple_criterios": None,
        "justificacion": "",
        "cierre": None,
        "rc": None,
        "costo_agente_usd": 0.0,
        "costo_juez_usd": 0.0,
        "duracion_s": None,
        "crudo": None,
    }
    base.update(extra)
    return base


def _juicio_error(exc: Exception) -> dict:
    return {
        "estado": "error_juez",
        "puntaje": None,
        "cumple_criterios": [],
        "justificacion": "",
        "costo_usd": 0.0,
        "error": f"{type(exc).__name__}: {exc}",
        "crudo": None,
    }


def _linea_tarea(resultado: dict) -> str:
    puntaje = resultado.get("puntaje")
    puntaje_txt = "-" if puntaje is None else f"{puntaje:g}"
    return (
        f"{resultado['id']} {resultado['rol_esperado']} | estado={resultado['estado']} "
        f"| puntaje={puntaje_txt} | {resultado['justificacion'][:120]}"
    )


def _api_key_vigente(api_key: str | None) -> str:
    """Clave del juez: la inyectada o la del entorno/.env (nunca se imprime)."""
    if api_key:
        return api_key
    try:
        return obtener_api_key()
    except RuntimeError as exc:
        raise ErrorConfiguracion(str(exc)) from exc


def _juzgar_caso(caso, despacho, config, juzgar, api_key, max_caracteres) -> tuple[str, dict]:
    """Resuelve la clave (lazy), llama al juez y devuelve (clave, cambios del resultado)."""
    clave = _api_key_vigente(api_key)
    try:
        juicio = juzgar(
            caso,
            despacho.get("texto") or "",
            api_key=clave,
            modelo=config["modelo_juez"],
            max_tokens=int(config["max_tokens_juez"]),
            max_caracteres=max_caracteres,
        )
    except Exception as exc:  # noqa: BLE001  el juez nunca rompe la corrida
        juicio = _juicio_error(exc)
    return clave, {
        "estado": juicio.get("estado") or "error_juez",
        "puntaje": juicio.get("puntaje"),
        "cumple_criterios": juicio.get("cumple_criterios"),
        "justificacion": (juicio.get("justificacion") or juicio.get("error") or "")[:400],
        "costo_juez_usd": round(float(juicio.get("costo_usd") or 0.0), 6),
        "crudo": juicio.get("crudo"),
    }


def ejecutar_tareas(
    casos: list[dict],
    config: dict,
    *,
    api_key: str | None = None,
    despachar=despachar_en_clon,
    juzgar=juzgar_real,
    preparar=clon_mod.preparar_clon,
    borrar=clon_mod.borrar_clon,
    git_status_fn=None,
    raiz: Path | None = None,
    dir_clones: Path | None = None,
    stamp: str | None = None,
    imprimir=print,
) -> dict:
    """Corre los casos de tarea (clon + despacho + chequeos + juez) respetando el tope.

    Todo lo caro es inyectable (`despachar`, `juzgar`, `preparar`, `borrar`,
    `git_status_fn`): las pruebas corren sin red, sin Cline y sin clon real.
    """
    raiz = Path(raiz or RAIZ_PRINCIPAL)
    git_status_fn = git_status_fn or clon_mod.git_status
    tareas = casos_de(casos, "tarea")
    tope = float(config["tope_usd"])
    estimado = float(config["costo_estimado_caso_usd"])
    timeout_s = int(config["timeout_agente_s"])
    max_caracteres = int(config.get("max_caracteres_respuesta", 6000))
    stamp = stamp or datetime.now().strftime("%Y%m%d_%H%M%S")
    base_clones = Path(dir_clones or config["dir_clones"])

    principal_antes = git_status_fn(raiz)
    acumulado = 0.0
    detenido = False
    resultados: list[dict] = []

    for caso in tareas:
        if detenido or acumulado + estimado > tope:
            detenido = True
            resultados.append(
                _resultado_base(
                    caso,
                    estado="omitido_por_tope",
                    justificacion="No se corrio: el tope de costo esta alcanzado.",
                )
            )
            continue
        clon = None
        try:
            clon = preparar(base_clones / f"{caso['id']}_{stamp}")
            try:
                despacho = despachar(clon, caso["rol_esperado"], caso["consulta"], timeout_s)
            except Exception as exc:  # noqa: BLE001  un despacho roto no tumba la corrida
                resultado = _resultado_base(
                    caso,
                    estado="error_despacho",
                    puntaje=0.0,
                    justificacion=f"El despacho fallo: {type(exc).__name__}: {exc}",
                )
                resultados.append(resultado)
                imprimir(_linea_tarea(resultado))
                continue
            alcance = git_status_fn(clon)
            costo_agente = float(despacho.get("costo_usd") or 0.0)
            acumulado += costo_agente
            resultado = _resultado_base(
                caso,
                rc=despacho.get("rc"),
                cierre=despacho.get("cierre"),
                costo_agente_usd=round(costo_agente, 6),
                duracion_s=despacho.get("duracion_s"),
            )
            if despacho.get("rc") != 0:
                resultado.update(
                    estado="fallo_despacho",
                    puntaje=0.0,
                    justificacion="El despacho termino con rc distinto de 0; no pasa al juez.",
                )
            elif alcance:
                resultado.update(
                    estado="alcance_violado",
                    puntaje=0.0,
                    justificacion=f"El agente modifico archivos en el clon: {alcance[:300]}",
                )
            elif acumulado >= tope:
                resultado.update(
                    estado="sin_juicio_por_tope",
                    justificacion="Tope de costo alcanzado: no se llama al juez.",
                )
            else:
                api_key, cambios = _juzgar_caso(
                    caso, despacho, config, juzgar, api_key, max_caracteres
                )
                resultado.update(cambios)
                acumulado += float(cambios.get("costo_juez_usd") or 0.0)
            resultados.append(resultado)
            imprimir(_linea_tarea(resultado))
        finally:
            if clon is not None:
                borrar(clon)

    principal_despues = git_status_fn(raiz)
    puntajes = [r["puntaje"] for r in resultados if r.get("puntaje") is not None]
    costo_agentes = sum(float(r.get("costo_agente_usd") or 0.0) for r in resultados)
    costo_juez = sum(float(r.get("costo_juez_usd") or 0.0) for r in resultados)
    return {
        "casos": resultados,
        "tope_usd": tope,
        "detenido_por_tope": detenido,
        "principal_modificado": principal_antes != principal_despues,
        "costo_agentes_usd": round(costo_agentes, 6),
        "costo_juez_usd": round(costo_juez, 6),
        "costo_total_usd": round(costo_agentes + costo_juez, 6),
        "puntaje_medio": round(sum(puntajes) / len(puntajes), 2) if puntajes else None,
    }


def _imprimir_ruteo(ruteo: dict, imprimir=print) -> None:
    imprimir(
        f"Capa 1 (ruteo, sin costo): {ruteo['aciertos']}/{ruteo['total']} aciertos "
        f"(exactitud {ruteo['exactitud']:.3f}); "
        f"{ruteo['aciertos_por_fallback']} acierto(s) por fallback"
    )
    if ruteo["misroutes"]:
        imprimir("Misroutes:")
        for m in ruteo["misroutes"]:
            imprimir(
                f"  {m['id']} '{m['consulta']}': esperado {m['esperado']}, "
                f"obtenido {m['obtenido']} ({m['metodo']}, conf={m['confianza']:.3f})"
            )
    else:
        imprimir("Misroutes: ninguno")


def _guardar_resultados(datos: dict, dir_resultados: Path | None = None, stamp: str | None = None) -> Path:
    """Escribe `logs/evals/resultados_<AAAAMMDD_HHMMSS>.json` (no se versiona)."""
    destino = Path(dir_resultados or RUTA_RESULTADOS)
    destino.mkdir(parents=True, exist_ok=True)
    stamp = stamp or datetime.now().strftime("%Y%m%d_%H%M%S")
    ruta = destino / f"resultados_{stamp}.json"
    ruta.write_text(json.dumps(datos, ensure_ascii=False, indent=2), encoding="utf-8")
    return ruta


def _commit_actual(raiz=RAIZ_PRINCIPAL) -> str:
    rc, salida = clon_mod.sh(["git", "rev-parse", "--short", "HEAD"], cwd=raiz)
    return salida.strip() if rc == 0 else "desconocido"


def _imprimir_totales(tareas: dict, ruta: Path | None, imprimir=print) -> None:
    medio = tareas["puntaje_medio"]
    imprimir(
        f"Tareas: puntaje medio {medio if medio is not None else 'sin puntajes'} | "
        f"agentes US$ {tareas['costo_agentes_usd']:.4f} + juez US$ {tareas['costo_juez_usd']:.4f} "
        f"= US$ {tareas['costo_total_usd']:.4f} (tope US$ {tareas['tope_usd']:.4f})"
    )
    if tareas["detenido_por_tope"]:
        imprimir("AVISO: la corrida se detuvo por el tope de costo.")
    if tareas["principal_modificado"]:
        imprimir("ERROR: el git status del repo principal cambio durante la corrida.")
    if ruta is not None:
        imprimir(f"Resultados: {ruta}")


def _correr_ruteo(casos: list[dict]) -> int:
    ruteo = evaluar_ruteo(casos)
    _imprimir_ruteo(ruteo)
    return 0


def main(argv=None) -> int:
    """Entrada del CLI. Sin `--tareas` (o con `--solo-ruteo`) nunca se gasta dinero."""
    habilitar_utf8()
    parser = argparse.ArgumentParser(
        description="Banco de evaluacion del ecosistema (ruteo determinista + juez LLM)."
    )
    parser.add_argument(
        "--solo-ruteo", action="store_true", help="Solo capa 1 (gratis): exactitud y misroutes."
    )
    parser.add_argument(
        "--tareas",
        type=int,
        metavar="N",
        help="Corre el ruteo y los primeros N casos de tipo tarea (gasta dinero).",
    )
    parser.add_argument(
        "--tope", type=float, metavar="USD", help="Sobreescribe tope_usd de config_evals.json."
    )
    args = parser.parse_args(argv)

    try:
        config = cargar_config()
        if args.tope is not None:
            config["tope_usd"] = float(args.tope)
        casos = cargar_casos()
    except (OSError, ValueError, ErrorConfiguracion) as exc:
        print(f"ERROR de configuracion: {exc}", file=sys.stderr)
        return 1

    print(f"Tope vigente: US$ {config['tope_usd']:.4f} | juez: {config['modelo_juez']}")

    if args.tareas is None:
        if not args.solo_ruteo:
            print("Sin --tareas se corre solo el ruteo: nunca se gasta sin pedirlo.")
        return _correr_ruteo(casos)
    if args.solo_ruteo:
        print("AVISO: --solo-ruteo tiene prioridad; no se gastara nada.", file=sys.stderr)
        return _correr_ruteo(casos)
    tareas = casos_de(casos, "tarea")
    if not 1 <= args.tareas <= len(tareas):
        print(f"ERROR: --tareas debe estar entre 1 y {len(tareas)}.", file=sys.stderr)
        return 1
    if os.environ.get("ECOSISTEMA_DELEGATION_DEPTH"):
        print(
            "ERROR: ECOSISTEMA_DELEGATION_DEPTH ya esta definida en el entorno; el banco "
            "despacha con profundidad 0 y no la modifica. Abortado sin gastar.",
            file=sys.stderr,
        )
        return 1

    print(f"Tope vigente: US$ {config['tope_usd']:.4f} | juez: {config['modelo_juez']}")
    ruteo = evaluar_ruteo(casos)
    _imprimir_ruteo(ruteo)
    try:
        resultado = ejecutar_tareas(tareas[: args.tareas], config)
    except (ErrorConfiguracion, clon_mod.ClonError) as exc:
        print(f"ERROR de configuracion: {exc}", file=sys.stderr)
        return 1

    datos = {
        "cabecera": {
            "fecha": datetime.now().isoformat(timespec="seconds"),
            "commit": _commit_actual(),
            "tope_usd": resultado["tope_usd"],
            "modelo_juez": config["modelo_juez"],
        },
        "ruteo": {
            clave: ruteo[clave]
            for clave in ("aciertos", "total", "exactitud", "misroutes", "aciertos_por_fallback")
        },
        "tareas": resultado,
    }
    ruta = _guardar_resultados(datos)
    _imprimir_totales(resultado, ruta)
    if resultado["principal_modificado"]:
        print(
            "ERROR: el repo principal cambio durante la corrida; revisa git status.",
            file=sys.stderr,
        )
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())



