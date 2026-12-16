"""Resumen comparativo de evals agrupado por rol y modelo evaluado (S2.38, F3).

Lee archivos `resultados_*.json` generados por `src.systems.evals.ejecutar_evals`
(por rutas explicitas o mediante `--patron` restringido a `logs/evals`) y genera
una tabla Markdown con metricas de calidad, fallos, costos, duracion y cierres.

Privacidad y secretos: solo lee y agrega campos numericos y metadatos de estado;
nunca lee ni imprime textos de consultas, respuestas, justificaciones ni crudos.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from collections import defaultdict
from collections.abc import Sequence
from pathlib import Path

from src.core.consola import habilitar_utf8

RAIZ_PRINCIPAL = Path(__file__).resolve().parents[2]
RUTA_EVALS_DEFAULT = RAIZ_PRINCIPAL / "logs" / "evals"
PATRON_DEFAULT = "resultados_*.json"
SIN_DATO = "(sin dato)"
SIN_CIERRE = "(sin cierre)"

# Estados que no cuentan como fallo/timeout/sin_respuesta del caso evaluado.
_ESTADOS_SIN_INCIDENTE = frozenset({"ok", "omitido_por_tope", "sin_juicio_por_tope", "pendiente"})


class ErrorComparacion(ValueError):
    """Entrada invalida o inexistente al comparar resultados de evals."""


def _texto_limpio(valor: object) -> str:
    if not isinstance(valor, str):
        return ""
    return " ".join(valor.split())


def _celda(texto: str) -> str:
    return _texto_limpio(texto).replace("|", "\\|") or SIN_DATO


def _numero_opcional(valor: object) -> float | None:
    if isinstance(valor, bool) or not isinstance(valor, (int, float)):
        return None
    numero = float(valor)
    return numero if math.isfinite(numero) else None


def _numero(valor: object, defecto: float = 0.0) -> float:
    numero = _numero_opcional(valor)
    return defecto if numero is None else numero


def _validar_patron(patron: str) -> str:
    if not isinstance(patron, str) or not patron.strip():
        raise ErrorComparacion("El patron de --patron no puede estar vacio.")
    limpio = patron.strip()
    ruta_patron = Path(limpio)
    if (
        ruta_patron.is_absolute()
        or ":" in limpio
        or ".." in ruta_patron.parts
        or limpio.startswith(("/", "\\"))
    ):
        raise ErrorComparacion(
            f"Patron invalido {patron!r}: debe ser relativo dentro de logs/evals."
        )
    return limpio


def resolver_rutas(
    rutas: Sequence[str] | None = None,
    *,
    patron: str | None = None,
    dir_evals: Path | None = None,
) -> list[Path]:
    """Resuelve rutas explicitas y/o un patron dentro de `dir_evals`."""
    rutas_pos = list(rutas or [])
    seleccionadas: list[Path] = []
    vistas: set[Path] = set()

    def _agregar(ruta: Path) -> None:
        resuelta = ruta.resolve()
        if resuelta not in vistas:
            vistas.add(resuelta)
            seleccionadas.append(ruta)

    for texto in rutas_pos:
        ruta = Path(texto)
        if not ruta.is_file():
            raise ErrorComparacion(f"No existe el archivo de resultados: {ruta}")
        _agregar(ruta)

    patron_efectivo = patron if patron is not None else (PATRON_DEFAULT if not rutas_pos else None)
    if patron_efectivo is not None:
        patron_valido = _validar_patron(patron_efectivo)
        base_evals = Path(dir_evals or RUTA_EVALS_DEFAULT)
        if not base_evals.is_dir():
            raise ErrorComparacion(f"No existe el directorio de evals: {base_evals}")
        base_res = base_evals.resolve()
        for coincidencia in sorted(base_evals.glob(patron_valido)):
            if not coincidencia.is_file():
                continue
            if not coincidencia.resolve().is_relative_to(base_res):
                raise ErrorComparacion(f"Ruta fuera de {base_evals}: {coincidencia}")
            _agregar(coincidencia)

    if not seleccionadas:
        raise ErrorComparacion("No se encontraron archivos de resultados para comparar.")
    return seleccionadas


def _extraer_cierre_estado(caso: dict) -> str | None:
    estado = _texto_limpio(caso.get("cierre_estado"))
    if estado:
        return estado
    cierre = caso.get("cierre")
    if isinstance(cierre, dict):
        estado_cierre = _texto_limpio(cierre.get("estado"))
        if estado_cierre:
            return estado_cierre
    return None


def _sanitizar_caso(caso: dict) -> dict:
    """Extrae solo metricas y metadatos agregables; descarta textos de consulta/respuesta."""
    return {
        "rol": _texto_limpio(caso.get("rol_esperado")) or SIN_DATO,
        "modelo": _texto_limpio(caso.get("modelo_evaluado")) or SIN_DATO,
        "estado": _texto_limpio(caso.get("estado")),
        "puntaje": _numero_opcional(caso.get("puntaje")),
        "costo_agente_usd": _numero(caso.get("costo_agente_usd"), 0.0),
        "costo_juez_usd": _numero(caso.get("costo_juez_usd"), 0.0),
        "duracion_s": _numero_opcional(caso.get("duracion_s")),
        "cierre_estado": _extraer_cierre_estado(caso),
    }


def cargar_casos_resultados(rutas: Sequence[Path]) -> list[dict]:
    """Carga y sanitiza todos los casos de tarea desde los archivos JSON indicados."""
    casos: list[dict] = []
    for ruta in rutas:
        try:
            datos = json.loads(Path(ruta).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ErrorComparacion(
                f"No se pudo leer JSON valido en {ruta}: {type(exc).__name__}"
            ) from exc
        if not isinstance(datos, dict) or not isinstance(datos.get("tareas"), dict):
            raise ErrorComparacion(f"Formato invalido en {ruta}: falta el objeto 'tareas'.")
        lista = datos["tareas"].get("casos")
        if not isinstance(lista, list):
            raise ErrorComparacion(f"Formato invalido en {ruta}: falta la lista 'tareas.casos'.")
        for indice, item in enumerate(lista):
            if not isinstance(item, dict):
                raise ErrorComparacion(
                    f"Caso invalido en {ruta} (indice {indice}): se esperaba un objeto."
                )
            casos.append(_sanitizar_caso(item))
    return casos


def _agregar_grupo(casos: Sequence[dict]) -> dict:
    n_casos = len(casos)
    puntajes = [c["puntaje"] for c in casos if c["puntaje"] is not None]
    casos_con_puntaje = len(puntajes)
    puntaje_medio = round(sum(puntajes) / casos_con_puntaje, 2) if casos_con_puntaje else None

    fallos = 0
    timeouts = 0
    sin_respuesta = 0
    cierres_distintos: dict[str, int] = defaultdict(int)

    for caso in casos:
        estado = caso["estado"]
        if estado == "timeout":
            timeouts += 1
        elif estado == "sin_respuesta":
            sin_respuesta += 1
        elif estado not in _ESTADOS_SIN_INCIDENTE:
            fallos += 1

        cierre_estado = caso["cierre_estado"]
        if cierre_estado != "completado":
            clave_cierre = cierre_estado or SIN_CIERRE
            cierres_distintos[clave_cierre] += 1

    costo_agente_total = round(sum(c["costo_agente_usd"] for c in casos), 6)
    costo_agente_medio = round(costo_agente_total / n_casos, 6) if n_casos else 0.0
    costo_juez = round(sum(c["costo_juez_usd"] for c in casos), 6)

    duraciones = [c["duracion_s"] for c in casos if c["duracion_s"] is not None]
    duracion_media_s = round(sum(duraciones) / len(duraciones), 2) if duraciones else None

    return {
        "n_casos": n_casos,
        "casos_con_puntaje": casos_con_puntaje,
        "puntaje_medio": puntaje_medio,
        "fallos": fallos,
        "timeouts": timeouts,
        "sin_respuesta": sin_respuesta,
        "costo_agente_total_usd": costo_agente_total,
        "costo_agente_medio_usd": costo_agente_medio,
        "costo_juez_usd": costo_juez,
        "duracion_media_s": duracion_media_s,
        "cierres_distintos_completado": sum(cierres_distintos.values()),
        "detalle_cierres_distintos": dict(sorted(cierres_distintos.items())),
    }


def resumir_resultados(casos: Sequence[dict], *, archivos_leidos: int = 0) -> dict:
    """Agrupa por `(rol, modelo)` y por `modelo`, y calcula el gasto total."""
    grupos_rol_modelo: dict[tuple[str, str], list[dict]] = defaultdict(list)
    grupos_modelo: dict[str, list[dict]] = defaultdict(list)

    for caso in casos:
        grupos_rol_modelo[(caso["rol"], caso["modelo"])].append(caso)
        grupos_modelo[caso["modelo"]].append(caso)

    filas_rol_modelo = [
        {"rol": rol, "modelo": modelo, **_agregar_grupo(items)}
        for (rol, modelo), items in sorted(
            grupos_rol_modelo.items(),
            key=lambda kv: (kv[0][0] == SIN_DATO, kv[0][0], kv[0][1] == SIN_DATO, kv[0][1]),
        )
    ]
    totales_por_modelo = [
        {"modelo": modelo, **_agregar_grupo(items)}
        for modelo, items in sorted(
            grupos_modelo.items(),
            key=lambda kv: (kv[0] == SIN_DATO, kv[0]),
        )
    ]

    costo_agente_total = round(sum(c["costo_agente_usd"] for c in casos), 6)
    costo_juez_total = round(sum(c["costo_juez_usd"] for c in casos), 6)
    return {
        "por_rol_modelo": filas_rol_modelo,
        "totales_por_modelo": totales_por_modelo,
        "gasto_total": {
            "archivos_leidos": archivos_leidos,
            "n_casos": len(casos),
            "casos_con_puntaje": sum(1 for c in casos if c["puntaje"] is not None),
            "costo_agente_total_usd": costo_agente_total,
            "costo_juez_total_usd": costo_juez_total,
            "costo_total_usd": round(costo_agente_total + costo_juez_total, 6),
        },
    }


def _celdas_metricas(fila: dict) -> list[str]:
    puntaje = "-" if fila["puntaje_medio"] is None else f"{fila['puntaje_medio']:.2f}"
    incidentes = f"{fila['fallos']}/{fila['timeouts']}/{fila['sin_respuesta']}"
    duracion = "-" if fila["duracion_media_s"] is None else f"{fila['duracion_media_s']:.2f}"
    n_distintos = fila["cierres_distintos_completado"]
    if n_distintos == 0:
        cierres_txt = "0"
    else:
        detalle = ", ".join(f"{k}: {v}" for k, v in fila["detalle_cierres_distintos"].items())
        cierres_txt = f"{n_distintos} ({detalle})"
    return [
        str(fila["n_casos"]),
        str(fila["casos_con_puntaje"]),
        puntaje,
        incidentes,
        f"US$ {fila['costo_agente_total_usd']:.6f}",
        f"US$ {fila['costo_agente_medio_usd']:.6f}",
        f"US$ {fila['costo_juez_usd']:.6f}",
        duracion,
        _celda(cierres_txt),
    ]


def renderizar_markdown(resumen: dict) -> str:
    """Construye el reporte Markdown completo (tabla rol/modelo, totales por modelo y gasto)."""
    lineas = [
        "# Comparación de evals por rol y modelo",
        "",
        (
            "| rol | modelo | n casos | casos con puntaje | puntaje medio | "
            "fallos/timeouts/sin respuesta | costo agente total | "
            "costo agente medio por caso | costo juez | duración media (s) | "
            "cierres distintos de completado |"
        ),
        "| :--- | :--- | ---: | ---: | ---: | :---: | ---: | ---: | ---: | ---: | :--- |",
    ]
    for fila in resumen["por_rol_modelo"]:
        celdas = [_celda(fila["rol"]), _celda(fila["modelo"]), *_celdas_metricas(fila)]
        lineas.append("| " + " | ".join(celdas) + " |")

    lineas.extend(
        [
            "",
            "## Totales por modelo",
            "",
            (
                "| modelo | n casos | casos con puntaje | puntaje medio | "
                "fallos/timeouts/sin respuesta | costo agente total | "
                "costo agente medio por caso | costo juez | duración media (s) | "
                "cierres distintos de completado |"
            ),
            "| :--- | ---: | ---: | ---: | :---: | ---: | ---: | ---: | ---: | :--- |",
        ]
    )
    for fila in resumen["totales_por_modelo"]:
        celdas = [_celda(fila["modelo"]), *_celdas_metricas(fila)]
        lineas.append("| " + " | ".join(celdas) + " |")

    gasto = resumen["gasto_total"]
    lineas.extend(
        [
            "",
            "## Gasto total",
            "",
            f"- Archivos analizados: {gasto['archivos_leidos']}",
            f"- Casos totales: {gasto['n_casos']} (con puntaje: {gasto['casos_con_puntaje']})",
            f"- Costo agentes total: US$ {gasto['costo_agente_total_usd']:.6f}",
            f"- Costo juez total: US$ {gasto['costo_juez_total_usd']:.6f}",
            f"- **Gasto total: US$ {gasto['costo_total_usd']:.6f}**",
            "",
        ]
    )
    return "\n".join(lineas)


def comparar_archivos(
    rutas: Sequence[str] | None = None,
    *,
    patron: str | None = None,
    dir_evals: Path | None = None,
) -> tuple[dict, str]:
    """Carga rutas/patron, agrega resultados y devuelve `(resumen, markdown)`."""
    archivos = resolver_rutas(rutas, patron=patron, dir_evals=dir_evals)
    casos = cargar_casos_resultados(archivos)
    resumen = resumir_resultados(casos, archivos_leidos=len(archivos))
    return resumen, renderizar_markdown(resumen)


def main(argv: Sequence[str] | None = None, *, dir_evals: Path | None = None) -> int:
    """Entrada CLI del comparador de modelos sobre `resultados_*.json`."""
    habilitar_utf8()
    parser = argparse.ArgumentParser(
        description="Compara resultados de evals agrupando por rol_esperado y modelo_evaluado."
    )
    parser.add_argument(
        "rutas",
        nargs="*",
        help="Rutas explicitas a archivos resultados_*.json.",
    )
    parser.add_argument(
        "--patron",
        type=str,
        default=None,
        help="Patron glob dentro de logs/evals (por defecto resultados_*.json si no das rutas).",
    )
    parser.add_argument(
        "--salida",
        type=str,
        default=None,
        help="Archivo Markdown opcional donde guardar la tabla comparativa.",
    )
    args = parser.parse_args(argv)

    try:
        _resumen, markdown = comparar_archivos(
            args.rutas, patron=args.patron, dir_evals=dir_evals
        )
        if args.salida:
            destino = Path(args.salida)
            destino.parent.mkdir(parents=True, exist_ok=True)
            destino.write_text(markdown, encoding="utf-8")
    except (ErrorComparacion, OSError) as exc:
        print(f"ERROR al comparar resultados: {exc}", file=sys.stderr)
        return 1

    print(markdown, end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
