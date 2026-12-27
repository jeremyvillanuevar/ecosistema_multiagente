"""Generador/verificador del indice de bitacoras (`docs/bitacora_cline/INDICE.md`).

Por que existe (anti-drift): el indice de bitacoras se mantenia A MANO y su ultimo commit era
el 38c (25-dic-2026), asi que las bitacoras 39-49 y 144 nunca aparecieron en el.
`gen_indice_docs` no lo cubre porque solo escribe el `INDICE.md` de la RAIZ. Este modulo aplica
el MISMO contrato a la carpeta de bitacoras: lee la FICHA YAML de cada `docs/bitacora_cline/*.md`
y renderiza el indice de forma determinista, sin red, sin modelo y sin `git` (asi tambien ve las
bitacoras que aun no estan rastreadas, que es justo cuando mas falta hace).

Uso:
    python -m src.core.gen_indice_bitacora           # genera/reescribe docs/bitacora_cline/INDICE.md
    python -m src.core.gen_indice_bitacora --check   # verifica (rc 1 si hay desfase o ficha invalida)
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

# Se reusa el parser/validador de fichas del indice raiz: un solo formato de ficha en el repo.
from src.core import gen_indice_docs as indice_docs

_RAIZ = Path(__file__).resolve().parents[2]
_CARPETA = Path("docs") / "bitacora_cline"
_NOMBRE_DESTINO = "INDICE.md"

# Topes de la ficha (los mismos que valida `gen_indice_docs._validar_ficha`).
_MAX_TEMA = 60
_MAX_RESUMEN = 200

# Ficha del propio indice: constante del generador (no se lee del archivo) para que `--check`
# detecte cualquier edicion a mano. `tipo: referencia` porque no es una bitacora de encargo.
_FICHA_DESTINO = (
    "---\n"
    "tipo: referencia\n"
    "estado: vigente\n"
    "fecha: 2026-12-27\n"
    "tema: Indice de bitacoras de Cline\n"
    "resumen: Indice GENERADO de las bitacoras de encargos en docs/bitacora_cline; se regenera con "
    "`python -m src.core.gen_indice_bitacora`.\n"
    "---\n"
)

_MAX_DESFASES = 40


def _clave_orden(nombre: str):
    """Clave de orden natural por el prefijo numerico: `144` va despues de `49` y `22b` tras `22`."""
    coincidencia = re.match(r"(\d+)(.*)", nombre)
    if not coincidencia:
        return (float("inf"), nombre.lower())
    return (int(coincidencia.group(1)), coincidencia.group(2).lower())


def listar_bitacoras(carpeta: Path) -> list[Path]:
    """Bitacoras (`*.md`) de la carpeta, en orden natural y sin el propio indice generado."""
    if not carpeta.is_dir():
        return []
    return sorted(
        (ruta for ruta in carpeta.glob("*.md") if ruta.name != _NOMBRE_DESTINO),
        key=lambda ruta: _clave_orden(ruta.name),
    )



def _validar(datos: dict[str, str]) -> list[str]:
    """Problemas de una ficha de bitacora (lista vacia = valida).

    Mismo formato que el indice raiz: `tipo` en `TIPOS`, `estado` en `ESTADOS`, `fecha`
    YYYY-MM-DD, `tema` no vacio y <= 60, `resumen` no vacio y <= 200. No se comprueba
    `reemplazado_por` (una bitacora no reemplaza a otra; para eso esta el indice raiz).
    """
    errores: list[str] = []
    tipo = datos.get("tipo", "")
    if tipo not in indice_docs.TIPOS:
        errores.append(f"tipo invalido {tipo!r} (validos: {', '.join(indice_docs.TIPOS)})")
    estado = datos.get("estado", "")
    if estado not in indice_docs.ESTADOS:
        errores.append(f"estado invalido {estado!r} (validos: {', '.join(indice_docs.ESTADOS)})")
    if not indice_docs._fecha_valida(datos.get("fecha", "")):
        errores.append(f"fecha invalida {datos.get('fecha', '')!r} (se espera YYYY-MM-DD)")
    tema = datos.get("tema", "")
    if not tema:
        errores.append("falta 'tema' o esta vacio")
    elif len(tema) > _MAX_TEMA:
        errores.append(f"'tema' supera {_MAX_TEMA} caracteres ({len(tema)})")
    resumen = datos.get("resumen", "")
    if not resumen:
        errores.append("falta 'resumen' o esta vacio")
    elif len(resumen) > _MAX_RESUMEN:
        errores.append(f"'resumen' supera {_MAX_RESUMEN} caracteres ({len(resumen)})")
    return errores


def _leer_entradas(carpeta: Path) -> tuple[list[dict[str, str]], list[str]]:
    """Devuelve (entradas, errores).

    `entradas` son las fichas VALIDAS en orden de archivo; `errores` acumula una linea por
    ficha ausente, malformada o invalida. Una ficha invalida NO aborta el resto: se sigue
    leyendo para reportar todas de una vez.
    """
    entradas: list[dict[str, str]] = []
    errores: list[str] = []
    for ruta in listar_bitacoras(carpeta):
        datos, error = indice_docs._parsear_ficha(ruta.read_text(encoding="utf-8"))
        if error:
            errores.append(f"{ruta.name}: ficha malformada: {error}")
            continue
        if datos is None:
            errores.append(
                f"{ruta.name}: falta la ficha (cabecera --- con tipo, estado, fecha, tema, resumen)"
            )
            continue
        problemas = _validar(datos)
        errores.extend(f"{ruta.name}: {problema}" for problema in problemas)
        if not problemas:
            entradas.append(
                {"archivo": ruta.name, "tipo": datos["tipo"], "resumen": datos["resumen"]}
            )
    return entradas, errores


def _celda(texto: str) -> str:
    """Una linea limpia por entrada (sin saltos ni espacios sobrantes)."""
    return " ".join(texto.split())


def render(entradas: list[dict[str, str]]) -> str:
    """Contenido de `INDICE.md`. Determinista: sin fecha de ejecucion ni rutas absolutas."""
    lineas = [
        *_FICHA_DESTINO.splitlines(),
        "",
        "# Índice de bitácoras de Cline",
        "",
        "> ARCHIVO GENERADO — NO EDITAR A MANO.",
        "> Generado por `python -m src.core.gen_indice_bitacora`; verificar con `--check`.",
        "> Regenerar tras añadir, renombrar o cerrar una bitácora: `python -m src.core.gen_indice_bitacora`.",
        "",
        f"Total: {len(entradas)} bitácoras.",
        "",
    ]
    for entrada in entradas:
        lineas.append(
            f"- `{entrada['archivo']}` — {_celda(entrada['tipo'])} — {_celda(entrada['resumen'])}"
        )
    lineas.append("")
    return "\n".join(lineas)


def _desfases(actual: str, esperado: str) -> list[str]:
    """Lineas que faltan en el archivo y lineas que le sobran (comparacion sin orden)."""
    lineas_actuales = set(actual.splitlines())
    lineas_esperadas = set(esperado.splitlines())
    faltan = [f"falta: {linea}" for linea in esperado.splitlines() if linea not in lineas_actuales]
    sobran = [f"sobra: {linea}" for linea in actual.splitlines() if linea not in lineas_esperadas]
    return faltan + sobran


def _imprimir_errores(errores: list[str]) -> None:
    for error in errores:
        print(error)


def generar(carpeta: Path) -> int:
    """Escribe `INDICE.md` en la carpeta. rc 1 (sin escribir) si alguna ficha es invalida."""
    entradas, errores = _leer_entradas(carpeta)
    if errores:
        _imprimir_errores(errores)
        print(f"No se genero {_NOMBRE_DESTINO}: corrige las fichas primero.")
        return 1
    destino = carpeta / _NOMBRE_DESTINO
    destino.write_text(render(entradas), encoding="utf-8", newline="\n")
    print(f"Generado {destino} ({len(entradas)} bitacoras).")
    return 0


def verificar(carpeta: Path) -> int:
    """Comprueba fichas e `INDICE.md` sin escribir. rc 1 y lista de desfases si no esta al dia."""
    entradas, errores = _leer_entradas(carpeta)
    if errores:
        _imprimir_errores(errores)
        print(f"{len(errores)} problema(s) en las fichas de bitacoras.")
        return 1
    destino = carpeta / _NOMBRE_DESTINO
    actual = indice_docs._normalizar(destino.read_text(encoding="utf-8")) if destino.exists() else ""
    desfases = _desfases(actual, render(entradas))
    if desfases:
        for desfase in desfases[:_MAX_DESFASES]:
            print(desfase)
        if len(desfases) > _MAX_DESFASES:
            print(f"... y {len(desfases) - _MAX_DESFASES} desfase(s) mas")
        print(f"{_NOMBRE_DESTINO} DESACTUALIZADO: corre `python -m src.core.gen_indice_bitacora`.")
        return 1
    print(f"{_NOMBRE_DESTINO} OK ({len(entradas)} bitacoras).")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Genera/verifica docs/bitacora_cline/INDICE.md a partir de las fichas de las bitacoras."
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="No escribe; verifica el indice (exit 1 si hay desfase o ficha invalida).",
    )
    args = parser.parse_args(argv)
    carpeta = _RAIZ / _CARPETA
    if not carpeta.is_dir():
        print(f"No existe la carpeta de bitacoras: {carpeta}")
        return 1
    if args.check:
        return verificar(carpeta)
    return generar(carpeta)


if __name__ == "__main__":
    sys.exit(main())
