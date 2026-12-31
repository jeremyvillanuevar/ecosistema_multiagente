"""Contratos de la salida estructurada: tipos de tarea, errores y esquemas Pydantic.

Modulo sin dependencias del ecosistema (solo `pydantic`, ya instalado): lo importan el validador
(`guardrails_salida`), los guardrails de hechos (`guardrails_hechos`) y el descomponedor
(`guardrails_descomposicion`). Todos los esquemas usan `extra="forbid"`: un campo extra es un
fallo de formato, nunca se ignora en silencio.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

#: Tipos de tarea con guardrails implementados (los 3 pilotos aprobados por Jeremy).
TIPOS_PILOTO = ("codigo", "investigacion", "genealogia")
#: Tipos reconocidos pero NO pilotos todavia: se avisa con un mensaje claro, no se validan.
TIPOS_NO_PILOTO = ("documentacion", "arquitectura_ssot", "costos")

#: Delimitadores del bloque de salida estructurada al final de la respuesta de un CLI agentico.
DELIMITADOR_INICIO = "<<<SALIDA_ESTRUCTURADA>>>"
DELIMITADOR_FIN = "<<<FIN_SALIDA_ESTRUCTURADA>>>"

#: Tope de intentos TOTALES para un despacho CLI (1 original + 1 correccion).
MAX_INTENTOS_CLI = 2
#: Tope del motivo de fallo que se devuelve al modelo como feedback (caracteres).
MAX_MOTIVO = 1200

__all__ = [
    "DELIMITADOR_FIN",
    "DELIMITADOR_INICIO",
    "ESQUEMAS",
    "MAX_INTENTOS_CLI",
    "MAX_MOTIVO",
    "TIPOS_NO_PILOTO",
    "TIPOS_PILOTO",
    "ErrorTipoDesconocido",
    "ErrorTipoNoPiloto",
    "SalidaCodigo",
    "SalidaGenealogia",
    "SalidaInvestigacion",
    "Subtarea",
    "SubtareaDeclarada",
]


# --------------------------------------------------------------------------- errores


class ErrorTipoDesconocido(ValueError):
    """El tipo de tarea pedido no existe en el catalogo (ni piloto ni no-piloto)."""


class ErrorTipoNoPiloto(ValueError):
    """El tipo existe pero todavia no tiene guardrails (no es piloto)."""


def _mensaje_no_piloto(tipo: str) -> str:
    """Mensaje unico para un tipo reconocido sin guardrails todavia."""
    return (
        f"El tipo '{tipo}' esta reconocido pero NO es piloto todavia: los guardrails "
        f"implementados son {', '.join(TIPOS_PILOTO)}. Se implementara en la segunda tanda "
        f"del plan (documentacion, arquitectura_ssot, costos)."
    )


def _normalizar_tipo(tipo: str) -> str:
    """Normaliza el id de tipo (`Codigo`, `arquitectura ssot` -> `codigo`, `arquitectura_ssot`)."""
    return (tipo or "").strip().lower().replace("-", "_").replace(" ", "_")


def _validar_tipo(tipo: str) -> str:
    """Normaliza y valida el tipo de tarea (`ErrorTipoDesconocido`/`ErrorTipoNoPiloto`)."""
    normalizado = _normalizar_tipo(tipo)
    if normalizado in TIPOS_PILOTO:
        return normalizado
    if normalizado in TIPOS_NO_PILOTO:
        raise ErrorTipoNoPiloto(_mensaje_no_piloto(normalizado))
    raise ErrorTipoDesconocido(
        f"Tipo de tarea desconocido: '{tipo}'. Tipos piloto: {', '.join(TIPOS_PILOTO)}. "
        f"Reconocidos sin guardrails: {', '.join(TIPOS_NO_PILOTO)}."
    )


# --------------------------------------------------------------------------- esquemas


class _Esquema(BaseModel):
    """Base de todos los contratos de salida: campos extra prohibidos."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class SalidaCodigo(_Esquema):
    """Lo que declara un despacho de CODIGO (los hechos los verifica Python)."""

    resumen: str = Field(min_length=1)
    #: Rutas que el agente dice haber modificado. Se contrastan con `git diff`.
    archivos_tocados: list[str] = Field(default_factory=list)
    #: DECLARADO: si no coincide con el resultado real de ruff/pytest, es un fallo.
    pruebas_ok: bool | None = None
    notas: str | None = None


class SalidaInvestigacion(_Esquema):
    """Lo que declara un despacho de INVESTIGACION."""

    resumen: str = Field(min_length=1)
    #: Rutas del repo o URLs: cada fuente debe existir o tener formato de URL valido.
    fuentes: list[str] = Field(default_factory=list)
    #: Archivos que el agente dice haber ESCRITO (notas); deben estar entre los cambios reales.
    archivos_tocados: list[str] = Field(default_factory=list)


class SalidaGenealogia(_Esquema):
    """Lo que declara un despacho de GENEALOGIA (el MD5 lo calcula Python, no el agente)."""

    resumen: str = Field(min_length=1)
    #: Rutas `.ged`/`.gedcom` involucradas. Solo se calcula su hash: nunca su contenido.
    archivos_ged: list[str] = Field(default_factory=list)
    #: DECLARADO: `{ruta: md5}`. Si no coincide con el MD5 calculado, es un fallo.
    md5_declarados: dict[str, str] = Field(default_factory=dict)


ESQUEMAS: dict[str, type[_Esquema]] = {
    "codigo": SalidaCodigo,
    "investigacion": SalidaInvestigacion,
    "genealogia": SalidaGenealogia,
}


class SubtareaDeclarada(BaseModel):
    """Sub-tarea tal como la declara quien descompone (entrada, validada por esquema)."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    tipo: str = Field(min_length=1)
    encargo: str = Field(min_length=1)
    archivos: list[str] = Field(default_factory=list)


class Subtarea(_Esquema):
    """Sub-tarea ya tipada y clasificada (salida de `descomponer_pedido`)."""

    tipo: str
    encargo: str
    archivos: list[str] = Field(default_factory=list)
    #: True si el tipo tiene guardrails implementados hoy.
    piloto: bool = True
    #: Aviso legible cuando el tipo no es piloto (None si lo es).
    aviso: str | None = None
