"""Descomposicion determinista de un pedido en sub-tareas tipadas (sin modelos ni red).

Un pedido puede traer tareas de tipos distintos ("implementa X y ademas investiga Y"): aqui se
parte en clausulas, se clasifica cada una por senales (palabras/frases) y por la extension de las
rutas mencionadas, y se agrupan las clausulas del mismo tipo en una sub-tarea. El resultado lo
consume `guardrails_salida`/`flujo.py` para despachar cada sub-tarea con su propio guardrail.

Dos reglas de corte (ambas deterministas, sin modelos ni red):

1. Una clausula termina en salto de linea, `;`, viñeta, fin de frase o en un CONECTOR de secuencia
   o adicion (" y luego ", " y ademas ", ", y ", ...). Los conectores se reconocen sin acentos
   ("despues"/"después") y solo en su sentido de enlace: "despues de implementar" no corta.
2. Si una clausula ya cortada sigue teniendo senales de mas de un tipo, se emite UNA sub-tarea por
   tipo detectado, en el orden en que aparece la primera senal de cada tipo en el texto. "Claramente
   un solo tipo" = una sola familia de senales: no se inventan sub-tareas para tipos sin senal, y no
   se aplica ninguna regla de dominancia por puntaje (una senal minoritaria sigue siendo una tarea
   pedida). El texto completo de la clausula viaja en cada sub-tarea: truncarlo por posicion de
   senal produciria fragmentos sin contexto.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from src.core import fronteras_roles
from src.core.guardrails_contratos import (
    TIPOS_NO_PILOTO,
    TIPOS_PILOTO,
    ErrorTipoDesconocido,
    Subtarea,
    SubtareaDeclarada,
    _mensaje_no_piloto,
    _normalizar_tipo,
)

__all__ = ["CONECTORES", "SENALES", "descomponer_pedido"]


# --------------------------------------------------------------------------- descomposicion


#: Senales (palabras/frases) que clasifican una clausula del pedido por tipo de tarea.
SENALES: dict[str, tuple[str, ...]] = {
    "codigo": (
        "codigo", "implementa", "implementar", "implementacion", "refactor", "refactoriza",
        "bug", "pytest", "ruff", "test", "tests", "funcion", "modulo", "script", "corrige",
        "corregir", "clase", "endpoint", "cli", "commit", "parche", "hotfix",
    ),
    "investigacion": (
        "investiga", "investigar", "investigacion", "fuentes", "compara", "comparar", "evalua",
        "evaluar", "analiza", "analizar", "benchmark", "estado del arte", "documentacion oficial",
        "alternativas", "riesgos", "opciones", "busca informacion", "verifica en la web",
    ),
    "genealogia": (
        "genealogia", "genealogico", "ged", "gedcom", "arbol", "antepasado", "antepasados",
        "acta", "actas", "registro civil", "linaje", "partida", "bautismo", "matrimonio",
    ),
    "documentacion": (
        "documenta", "documentar", "documentacion", "readme", "bitacora", "guia", "manual",
        "runbook", "changelog",
    ),
    "arquitectura_ssot": (
        "arquitectura", "ssot", "gobernanza", "adr", "roles_modelos", "fronteras", "skill",
        "ontologia",
    ),
    "costos": (
        "costo", "costos", "presupuesto", "gasto", "finops", "cuota", "precio", "precios",
        "facturacion", "consumo",
    ),
}

#: Extensiones que delatan el tipo de una tarea por las rutas mencionadas en el pedido.
_EXTENSIONES_POR_TIPO: dict[str, tuple[str, ...]] = {
    "codigo": (".py", ".ps1", ".bat", ".cmd", ".json", ".yml", ".yaml", ".toml"),
    "genealogia": (".ged", ".gedcom", ".csv"),
    "documentacion": (".md", ".txt"),
}

#: Conectores de secuencia o adicion que tambien separan clausulas dentro de una misma frase.
#: Se comparan sin acentos y por el mas largo primero (" y luego " antes que " luego ").
CONECTORES: tuple[str, ...] = (
    " y por ultimo ",
    " por ultimo ",
    " y ademas ",
    " y tambien ",
    " y despues ",
    " y luego ",
    " ademas ",
    " tambien ",
    " despues ",
    " luego ",
    ", y ",
)

#: Separadores de clausulas dentro de un pedido.
_RE_CLAUSULAS = re.compile(r"[\n;•]+|(?<=[.!?])\s+")
_RE_LETRAS = "a-z0-9"


def _espacios_opcionales(espacios: str) -> str:
    """Espacios de un conector, opcionales: el conector tambien vale al inicio de la clausula."""
    if not espacios:
        return ""
    if espacios.strip():
        return re.escape(espacios)
    return re.escape(espacios[:-1]) + " ?"


def _patron_conectores() -> re.Pattern[str]:
    """Alternancia de CONECTORES normalizados (sin acentos y por el mas largo primero).

    - `despues` y `luego` solo cortan como enlace de secuencia: "despues de implementar" es una
      preposicion, no un conector, y no debe partir la clausula.
    - Los espacios del conector son opcionales, para que tambien corte al inicio de una clausula
      ("...; luego documenta ...").
    """
    partes: list[str] = []
    for conector in CONECTORES:
        normalizado = _normalizar_texto(conector)
        nucleo = normalizado.strip()
        prefijo = normalizado[: len(normalizado) - len(normalizado.lstrip())]
        sufijo = normalizado[len(normalizado.rstrip()) :]
        cuerpo = re.escape(nucleo)
        if nucleo in {"despues", "luego"}:
            cuerpo += rf"(?!\s+de(?![{_RE_LETRAS}]))"
        cuerpo += rf"(?![{_RE_LETRAS}])"
        partes.append(_espacios_opcionales(prefijo) + cuerpo + _espacios_opcionales(sufijo))
    return re.compile("|".join(partes))


def _normalizar_texto(texto: str) -> str:
    """Minusculas sin acentos, para comparar senales de forma estable."""
    descompuesto = unicodedata.normalize("NFKD", texto or "")
    return "".join(c for c in descompuesto if not unicodedata.combining(c)).lower()


_RE_CONECTORES = _patron_conectores()


def _normalizado_con_mapa(texto: str) -> tuple[str, list[int]]:
    """Texto normalizado y, por cada caracter normalizado, su indice en el texto ORIGINAL.

    Hace falta porque quitar los acentos (NFKD) cambia las longitudes: sin este mapa, cortar el
    texto normalizado devolveria indices que no sirven para recortar el pedido original.
    """
    piezas: list[str] = []
    indices: list[int] = []
    for indice, caracter in enumerate(texto or ""):
        for normalizado in _normalizar_texto(caracter):
            piezas.append(normalizado)
            indices.append(indice)
    return "".join(piezas), indices


def _limpiar_trozo(trozo: str) -> str:
    """Recorta espacios y la coma/punto y coma que quedo del conector (nunca un punto: '.ged')."""
    return re.sub(r"^[,;]+\s*", "", trozo.strip()).strip()


def _cortar_por_conectores(clausula: str) -> list[str]:
    """Parte una clausula por CONECTORES (sin acentos) conservando el texto original."""
    normalizado, mapa = _normalizado_con_mapa(clausula)
    trozos: list[str] = []
    inicio = 0
    for coincidencia in _RE_CONECTORES.finditer(normalizado):
        desde = mapa[coincidencia.start()]
        hasta = mapa[coincidencia.end() - 1] + 1
        trozos.append(clausula[inicio:desde])
        inicio = hasta
    trozos.append(clausula[inicio:])
    limpios = [_limpiar_trozo(trozo) for trozo in trozos]
    return [trozo for trozo in limpios if trozo]


def _clausulas(pedido: str) -> list[str]:
    """Parte el pedido en clausulas deterministas.

    Primero por saltos, `;`, viñetas y fin de frase; despues cada trozo por conectores de secuencia
    o adicion (" y luego ", " y ademas ", ", y ", ...).
    """
    clausulas: list[str] = []
    for trozo in _RE_CLAUSULAS.split(pedido or ""):
        limpio = trozo.strip()
        if limpio:
            clausulas.extend(_cortar_por_conectores(limpio))
    return clausulas


def _posicion_senal(texto_norm: str, senal: str) -> int | None:
    """Posicion de la primera aparicion de la senal como palabra/frase completa (None si no esta)."""
    patron = rf"(?<![{_RE_LETRAS}]){re.escape(_normalizar_texto(senal))}(?![{_RE_LETRAS}])"
    coincidencia = re.search(patron, texto_norm)
    return coincidencia.start() if coincidencia else None


def _tipos_de(clausula: str, archivos: Sequence[str]) -> list[str]:
    """Tipos detectados en una clausula, en el orden en que aparece su primera senal.

    El orden NO depende del puntaje (una senal aislada sigue siendo una tarea pedida): manda la
    posicion de la primera senal de cada tipo en el texto; los tipos que entran solo por la
    extension de una ruta mencionada van despues, en el orden del catalogo.
    """
    texto_norm = _normalizar_texto(clausula)
    catalogo = TIPOS_PILOTO + TIPOS_NO_PILOTO
    orden_catalogo = {tipo: i for i, tipo in enumerate(catalogo)}

    # (posicion, -aciertos, orden en catalogo, tipo)
    hallazgos: list[tuple[int, int, int, str]] = []
    for tipo, senales in SENALES.items():
        posiciones = [
            posicion
            for posicion in (_posicion_senal(texto_norm, senal) for senal in senales)
            if posicion is not None
        ]
        if posiciones:
            hallazgos.append((min(posiciones), -len(posiciones), orden_catalogo.get(tipo, 99), tipo))

    aciertos_por_extension: dict[str, int] = {}
    for ruta in archivos:
        extension = Path(ruta).suffix.lower()
        for tipo, extensiones in _EXTENSIONES_POR_TIPO.items():
            if extension in extensiones:
                aciertos_por_extension[tipo] = aciertos_por_extension.get(tipo, 0) + 1
    for tipo, aciertos in aciertos_por_extension.items():
        if any(hallazgo[3] == tipo for hallazgo in hallazgos):
            continue
        orden = orden_catalogo.get(tipo, 99)
        hallazgos.append((len(texto_norm) + orden, -aciertos, orden, tipo))

    hallazgos.sort()
    return [hallazgo[3] for hallazgo in hallazgos]


def _subtarea(tipo: str, encargo: str, archivos: Sequence[str]) -> Subtarea:
    """Construye la sub-tarea tipada; los tipos no piloto se marcan con su aviso."""
    normalizado = _normalizar_tipo(tipo)
    if normalizado in TIPOS_PILOTO:
        return Subtarea(tipo=normalizado, encargo=encargo, archivos=list(archivos))
    if normalizado in TIPOS_NO_PILOTO:
        return Subtarea(
            tipo=normalizado,
            encargo=encargo,
            archivos=list(archivos),
            piloto=False,
            aviso=_mensaje_no_piloto(normalizado),
        )
    raise ErrorTipoDesconocido(
        f"Tipo de tarea desconocido: '{tipo}'. Tipos piloto: {', '.join(TIPOS_PILOTO)}. "
        f"Reconocidos sin guardrails: {', '.join(TIPOS_NO_PILOTO)}."
    )


def _archivos_de(tipo: str, archivos: Sequence[str]) -> list[str]:
    """Archivos mencionados cuya extension corresponde al tipo de la sub-tarea."""
    extensiones = _EXTENSIONES_POR_TIPO.get(tipo, ())
    return [ruta for ruta in archivos if Path(ruta).suffix.lower() in extensiones]


def descomponer_pedido(
    pedido: str,
    *,
    subtareas: Sequence[Mapping[str, Any] | SubtareaDeclarada] | None = None,
) -> list[Subtarea]:
    """Divide un pedido en sub-tareas TIPADAS (codigo, investigacion, genealogia, ...).

    Dos vias, ambas deterministas y sin modelos:

    1. `subtareas` declaradas: se validan con `SubtareaDeclarada` (`extra="forbid"`) y cada
       `tipo` se valida contra el catalogo. Un tipo desconocido lanza `ErrorTipoDesconocido`;
       uno reconocido sin guardrails vuelve con `piloto=False` y su `aviso`.
    2. Reglas sobre el texto: se parte el pedido en clausulas (saltos, `;`, viñetas, fin de frase y
       CONECTORES de secuencia o adicion) y cada clausula se clasifica por senales (palabras/frases)
       y por la extension de las rutas mencionadas. Las clausulas de un mismo tipo se AGRUPAN en una
       sola sub-tarea (evita la sobre-descomposicion que encarece el despacho) y el orden es el de
       primera aparicion. Una clausula con senales de mas de un tipo produce una sub-tarea por tipo,
       en el orden en que aparece la primera senal de cada uno; el texto de la clausula viaja
       completo en cada sub-tarea. Si ninguna clausula se puede clasificar, lanza
       `ErrorTipoDesconocido` con el catalogo.
    """
    if subtareas is not None:
        salida: list[Subtarea] = []
        for cruda in subtareas:
            declarada = (
                cruda
                if isinstance(cruda, SubtareaDeclarada)
                else SubtareaDeclarada.model_validate(dict(cruda))
            )
            salida.append(_subtarea(declarada.tipo, declarada.encargo, declarada.archivos))
        if not salida:
            raise ErrorTipoDesconocido("La lista de subtareas declaradas esta vacia.")
        return salida

    clausulas = _clausulas(pedido)
    if not clausulas:
        raise ErrorTipoDesconocido("El pedido esta vacio: no hay tarea que clasificar.")

    orden: list[str] = []
    encargos: dict[str, list[str]] = {}
    archivos_por_tipo: dict[str, list[str]] = {}
    pendientes: list[str] = []

    for clausula in clausulas:
        archivos_clausula = fronteras_roles.rutas_mencionadas(clausula)
        tipos = _tipos_de(clausula, archivos_clausula)
        if not tipos:
            pendientes.append(clausula)
            continue
        texto_clausula = " ".join([*pendientes, clausula]) if pendientes else clausula
        pendientes = []
        for tipo in tipos:
            if tipo not in encargos:
                orden.append(tipo)
                encargos[tipo] = []
                archivos_por_tipo[tipo] = []
            encargos[tipo].append(texto_clausula)
            for ruta in _archivos_de(tipo, archivos_clausula):
                if ruta not in archivos_por_tipo[tipo]:
                    archivos_por_tipo[tipo].append(ruta)

    if not orden:
        raise ErrorTipoDesconocido(
            "No se pudo clasificar el pedido en ningun tipo de tarea conocido. "
            f"Tipos piloto: {', '.join(TIPOS_PILOTO)}. "
            f"Reconocidos sin guardrails: {', '.join(TIPOS_NO_PILOTO)}."
        )
    if pendientes:
        encargos[orden[-1]].append(" ".join(pendientes))

    return [
        _subtarea(tipo, " ".join(encargos[tipo]).strip(), archivos_por_tipo[tipo])
        for tipo in orden
    ]
