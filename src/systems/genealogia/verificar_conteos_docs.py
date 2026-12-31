"""Verificador de bloques de conteos automáticos y cambios de prosa (ADR-011).

Valida documentos Markdown que contienen un bloque delimitado por:
    <!-- conteos:auto:inicio -->
    ... líneas clave: valor ...
    <!-- conteos:auto:fin -->

Modos de uso:
    python -m src.systems.genealogia.verificar_conteos_docs --check --doc AGENTS.md
    python -m src.systems.genealogia.verificar_conteos_docs --check --doc AGENTS.md --referencia conteos.json
    python -m src.systems.genealogia.verificar_conteos_docs --check --doc AGENTS.md --comparar-base AGENTS.base.md

Códigos de salida:
    0  OK (estructura válida, sin deriva ni cambios de prosa).
    1  Deriva de valores, estructura inválida o cambio de prosa detectado.
    2  Error de uso (argumentos inválidos, referencia o base no legibles).

Por privacidad e higiene, nunca imprime rutas absolutas personales ni el
contenido textual de la prosa fuera de los marcadores.
"""

from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

MARCADOR_INICIO = "<!-- conteos:auto:inicio -->"
MARCADOR_FIN = "<!-- conteos:auto:fin -->"

_RE_CLAVE_VALOR = re.compile(
    r"^(?:[-*]\s+)?(?:\*\*)?([A-Za-z0-9_.\-]+)(?:\*\*)?\s*:\s*(.+?)\s*$"
)


@dataclass(frozen=True)
class HallazgoDoc:
    """Incidencia detectada en un documento."""

    doc: str
    tipo: str
    detalle: str
    linea: int | None = None


@dataclass(frozen=True)
class SegmentosDoc:
    """Partición de un documento en prosa antes, bloque de conteos y prosa después."""

    tiene_bloque: bool
    inicio_linea: int | None
    fin_linea: int | None
    antes: tuple[tuple[int, str], ...]
    bloque: tuple[tuple[int, str], ...]
    despues: tuple[tuple[int, str], ...]
    valores: dict[str, str] = field(default_factory=dict)


def nombre_seguro(ruta: Path | str) -> str:
    """Devuelve una etiqueta corta sin rutas absolutas personales."""
    p = Path(ruta)
    if not p.is_absolute():
        return str(p).replace("\\", "/")
    try:
        rel = p.resolve().relative_to(Path.cwd().resolve())
        return str(rel).replace("\\", "/")
    except ValueError:
        return p.name


def _normalizar_valor(valor: Any) -> str:
    if isinstance(valor, bool):
        return "true" if valor else "false"
    return str(valor).strip()


def _parsear_bloque(
    doc_label: str,
    lineas_bloque: Sequence[tuple[int, str]],
) -> tuple[dict[str, str], list[HallazgoDoc]]:
    """Extrae pares clave:valor del bloque y valida coherencia básica."""
    valores: dict[str, str] = {}
    hallazgos: list[HallazgoDoc] = []
    lineas_utiles = [(num, txt) for num, txt in lineas_bloque if txt.strip()]

    if not lineas_utiles:
        hallazgos.append(
            HallazgoDoc(
                doc=doc_label,
                tipo="bloque_vacio",
                detalle="el bloque de conteos no contiene líneas clave: valor",
            )
        )
        return valores, hallazgos

    for num, txt in lineas_utiles:
        match = _RE_CLAVE_VALOR.match(txt.strip())
        if not match:
            hallazgos.append(
                HallazgoDoc(
                    doc=doc_label,
                    tipo="linea_invalida",
                    detalle="línea dentro del bloque sin formato clave: valor",
                    linea=num,
                )
            )
            continue
        clave, valor = match.group(1), match.group(2).strip()
        if clave in valores:
            hallazgos.append(
                HallazgoDoc(
                    doc=doc_label,
                    tipo="clave_duplicada",
                    detalle=f"clave duplicada '{clave}'",
                    linea=num,
                )
            )
            continue
        valores[clave] = valor

    return valores, hallazgos


def analizar_estructura(texto: str, doc_label: str) -> tuple[SegmentosDoc, list[HallazgoDoc]]:
    """Valida balance y orden de marcadores y separa prosa de bloque automático."""
    lineas = texto.splitlines()
    hallazgos: list[HallazgoDoc] = []
    inicios: list[int] = []
    fins: list[int] = []

    for idx, linea in enumerate(lineas, start=1):
        cuenta_ini = linea.count(MARCADOR_INICIO)
        cuenta_fin = linea.count(MARCADOR_FIN)
        if cuenta_ini:
            inicios.extend([idx] * cuenta_ini)
        if cuenta_fin:
            fins.extend([idx] * cuenta_fin)

    if not inicios and not fins:
        antes = tuple((i, txt) for i, txt in enumerate(lineas, start=1))
        return (
            SegmentosDoc(
                tiene_bloque=False,
                inicio_linea=None,
                fin_linea=None,
                antes=antes,
                bloque=(),
                despues=(),
            ),
            hallazgos,
        )

    if len(inicios) > 1 or len(fins) > 1:
        hallazgos.append(
            HallazgoDoc(
                doc=doc_label,
                tipo="bloques_multiples",
                detalle=(
                    f"se permite a lo sumo un bloque por documento "
                    f"(inicio={len(inicios)}, fin={len(fins)})"
                ),
                linea=inicios[1] if len(inicios) > 1 else fins[1],
            )
        )
        return (
            SegmentosDoc(False, None, None, (), (), ()),
            hallazgos,
        )

    if len(inicios) == 1 and not fins:
        hallazgos.append(
            HallazgoDoc(
                doc=doc_label,
                tipo="marcador_sin_cierre",
                detalle=f"falta marcador de cierre {MARCADOR_FIN}",
                linea=inicios[0],
            )
        )
        return (
            SegmentosDoc(False, inicios[0], None, (), (), ()),
            hallazgos,
        )

    if not inicios and len(fins) == 1:
        hallazgos.append(
            HallazgoDoc(
                doc=doc_label,
                tipo="marcador_sin_apertura",
                detalle=f"falta marcador de inicio {MARCADOR_INICIO}",
                linea=fins[0],
            )
        )
        return (
            SegmentosDoc(False, None, fins[0], (), (), ()),
            hallazgos,
        )

    ini = inicios[0]
    fin = fins[0]
    if ini > fin:
        hallazgos.append(
            HallazgoDoc(
                doc=doc_label,
                tipo="orden_invertido",
                detalle="el marcador de fin aparece antes del marcador de inicio",
                linea=fin,
            )
        )
        return (
            SegmentosDoc(False, ini, fin, (), (), ()),
            hallazgos,
        )

    if ini == fin:
        linea_mismo = lineas[ini - 1]
        if linea_mismo.find(MARCADOR_INICIO) > linea_mismo.find(MARCADOR_FIN):
            hallazgos.append(
                HallazgoDoc(
                    doc=doc_label,
                    tipo="orden_invertido",
                    detalle="el marcador de fin aparece antes del marcador de inicio en la misma línea",
                    linea=ini,
                )
            )
            return (
                SegmentosDoc(False, ini, fin, (), (), ()),
                hallazgos,
            )

    antes = tuple((i, lineas[i - 1]) for i in range(1, ini))
    bloque = tuple((i, lineas[i - 1]) for i in range(ini + 1, fin))
    despues = tuple((i, lineas[i - 1]) for i in range(fin + 1, len(lineas) + 1))

    valores, hallazgos_bloque = _parsear_bloque(doc_label, bloque)
    hallazgos.extend(hallazgos_bloque)

    return (
        SegmentosDoc(
            tiene_bloque=True,
            inicio_linea=ini,
            fin_linea=fin,
            antes=antes,
            bloque=bloque,
            despues=despues,
            valores=valores,
        ),
        hallazgos,
    )


def comparar_con_referencia(
    segmentos: SegmentosDoc,
    referencia: dict[str, Any],
    doc_label: str,
) -> list[HallazgoDoc]:
    """Compara los valores del bloque automático contra los conteos esperados."""
    hallazgos: list[HallazgoDoc] = []
    if not segmentos.tiene_bloque:
        hallazgos.append(
            HallazgoDoc(
                doc=doc_label,
                tipo="sin_bloque",
                detalle="se esperaba un bloque de conteos para comparar con la referencia",
            )
        )
        return hallazgos

    for clave, valor_esperado in referencia.items():
        clave_str = str(clave)
        if clave_str not in segmentos.valores:
            hallazgos.append(
                HallazgoDoc(
                    doc=doc_label,
                    tipo="clave_faltante",
                    detalle=f"falta clave esperada '{clave_str}'",
                )
            )
            continue
        actual_norm = _normalizar_valor(segmentos.valores[clave_str])
        esperado_norm = _normalizar_valor(valor_esperado)
        if actual_norm != esperado_norm:
            hallazgos.append(
                HallazgoDoc(
                    doc=doc_label,
                    tipo="deriva_valor",
                    detalle=(
                        f"clave '{clave_str}' difiere de la referencia "
                        f"(actual={actual_norm}, esperado={esperado_norm})"
                    ),
                )
            )

    claves_ref = {str(k) for k in referencia}
    for clave in sorted(segmentos.valores):
        if clave not in claves_ref:
            hallazgos.append(
                HallazgoDoc(
                    doc=doc_label,
                    tipo="clave_extra",
                    detalle=f"clave no presente en referencia '{clave}'",
                )
            )

    return hallazgos


def _rango_lineas(nums: Sequence[int]) -> str:
    if not nums:
        return "?"
    if len(nums) == 1:
        return str(nums[0])
    return f"{nums[0]}-{nums[-1]}"


def _diff_segmento_prosa(
    base_seg: Sequence[tuple[int, str]],
    actual_seg: Sequence[tuple[int, str]],
    doc_label: str,
) -> list[HallazgoDoc]:
    """Reporta solo números de línea donde cambió la prosa, nunca su contenido."""
    hallazgos: list[HallazgoDoc] = []
    base_textos = [txt for _, txt in base_seg]
    actual_textos = [txt for _, txt in actual_seg]
    matcher = difflib.SequenceMatcher(None, base_textos, actual_textos)

    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        if tag == "delete":
            nums_base = [base_seg[k][0] for k in range(i1, i2)]
            hallazgos.append(
                HallazgoDoc(
                    doc=doc_label,
                    tipo="prosa_modificada",
                    detalle=f"prosa eliminada (líneas base {_rango_lineas(nums_base)})",
                    linea=nums_base[0] if nums_base else None,
                )
            )
        elif tag == "insert":
            nums_act = [actual_seg[k][0] for k in range(j1, j2)]
            hallazgos.append(
                HallazgoDoc(
                    doc=doc_label,
                    tipo="prosa_modificada",
                    detalle=f"prosa añadida (líneas {_rango_lineas(nums_act)})",
                    linea=nums_act[0] if nums_act else None,
                )
            )
        else:  # replace
            nums_act = [actual_seg[k][0] for k in range(j1, j2)]
            nums_base = [base_seg[k][0] for k in range(i1, i2)]
            hallazgos.append(
                HallazgoDoc(
                    doc=doc_label,
                    tipo="prosa_modificada",
                    detalle=(
                        f"prosa modificada (líneas {_rango_lineas(nums_act)}, "
                        f"base {_rango_lineas(nums_base)})"
                    ),
                    linea=nums_act[0] if nums_act else None,
                )
            )

    return hallazgos


def comparar_prosa_con_base(
    actual_seg: SegmentosDoc,
    base_seg: SegmentosDoc,
    doc_label: str,
) -> list[HallazgoDoc]:
    """Falla si cambió texto fuera de los marcadores de conteos automáticos."""
    if actual_seg.tiene_bloque != base_seg.tiene_bloque:
        return [
            HallazgoDoc(
                doc=doc_label,
                tipo="estructura_bloque_distinta",
                detalle="la presencia del bloque de conteos difiere respecto a la versión base",
                linea=actual_seg.inicio_linea or base_seg.inicio_linea,
            )
        ]

    hallazgos: list[HallazgoDoc] = []
    hallazgos.extend(_diff_segmento_prosa(base_seg.antes, actual_seg.antes, doc_label))
    hallazgos.extend(_diff_segmento_prosa(base_seg.despues, actual_seg.despues, doc_label))
    return hallazgos


def verificar_texto(
    texto: str,
    doc_label: str,
    *,
    referencia: dict[str, Any] | None = None,
    texto_base: str | None = None,
) -> list[HallazgoDoc]:
    """Ejecuta todas las validaciones solicitadas sobre un texto Markdown."""
    segmentos, hallazgos = analizar_estructura(texto, doc_label)
    if hallazgos:
        return hallazgos

    if referencia is not None:
        hallazgos.extend(comparar_con_referencia(segmentos, referencia, doc_label))

    if texto_base is not None:
        base_seg, base_hallazgos = analizar_estructura(texto_base, f"{doc_label} (base)")
        if base_hallazgos:
            hallazgos.extend(base_hallazgos)
        else:
            hallazgos.extend(comparar_prosa_con_base(segmentos, base_seg, doc_label))

    return hallazgos


def _cargar_referencia(ruta: Path) -> dict[str, Any]:
    if not ruta.is_file():
        raise ValueError(f"referencia no encontrada: {nombre_seguro(ruta)}")
    try:
        datos = json.loads(ruta.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"referencia JSON inválida ({nombre_seguro(ruta)}): {type(exc).__name__}") from exc
    if not isinstance(datos, dict):
        raise TypeError(f"la referencia JSON debe ser un objeto clave/valor: {nombre_seguro(ruta)}")
    return datos


def _construir_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Valida bloques <!-- conteos:auto:inicio/fin --> y protege la prosa Nivel 2.",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Ejecuta la verificación en modo solo lectura.",
    )
    parser.add_argument(
        "--doc",
        dest="docs",
        action="append",
        required=True,
        help="Ruta al documento Markdown a verificar (repetible).",
    )
    parser.add_argument(
        "--referencia",
        default=None,
        help="Ruta a un JSON con los conteos esperados.",
    )
    parser.add_argument(
        "--comparar-base",
        dest="comparar_base",
        default=None,
        help="Ruta a una versión previa del documento para detectar edición de prosa Nivel 2.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = _construir_parser()
    args = parser.parse_args(argv)

    if args.comparar_base and len(args.docs) != 1:
        print("Error de uso: --comparar-base solo puede usarse con un único --doc.", file=sys.stderr)
        return 2

    referencia: dict[str, Any] | None = None
    if args.referencia:
        try:
            referencia = _cargar_referencia(Path(args.referencia))
        except (ValueError, TypeError) as exc:
            print(f"Error de uso: {exc}", file=sys.stderr)
            return 2

    texto_base: str | None = None
    if args.comparar_base:
        ruta_base = Path(args.comparar_base)
        if not ruta_base.is_file():
            print(f"Error de uso: archivo base no encontrado: {nombre_seguro(ruta_base)}", file=sys.stderr)
            return 2
        try:
            texto_base = ruta_base.read_text(encoding="utf-8")
        except OSError as exc:
            print(f"Error de uso: no se pudo leer archivo base ({type(exc).__name__}).", file=sys.stderr)
            return 2

    todos: list[HallazgoDoc] = []
    for doc_str in args.docs:
        ruta_doc = Path(doc_str)
        label = nombre_seguro(ruta_doc)
        if not ruta_doc.is_file():
            todos.append(HallazgoDoc(doc=label, tipo="archivo_no_encontrado", detalle="el documento no existe"))
            continue
        try:
            texto = ruta_doc.read_text(encoding="utf-8")
        except OSError as exc:
            todos.append(HallazgoDoc(doc=label, tipo="error_lectura", detalle=type(exc).__name__))
            continue
        todos.extend(
            verificar_texto(
                texto,
                label,
                referencia=referencia,
                texto_base=texto_base,
            )
        )

    if todos:
        for h in todos:
            ubicacion = f":{h.linea}" if h.linea is not None else ""
            print(f"FALLO [{h.tipo}] {h.doc}{ubicacion}: {h.detalle}")
        return 1

    print(f"OK: {len(args.docs)} documento(s) verificado(s) sin deriva ni cambios de prosa.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
