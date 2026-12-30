"""Regla D1 de privacidad (fail-closed como marca, sin eliminación).

Toda persona sin eventos BIRT, CHR, BAPM ni DEAT se marca como privada
(`privado: True`) con motivo explícito. D1 solo añade la marca y nunca relaja
una marca previa (p. ej. `privado: True`, `oculta_por_privacidad: True` o
`RESN privacy`). La marca no borra ni altera datos: solo oculta el registro
en la proyección ``"publico"``, salvo que exista un override explícito
aprobado (`revision_publicar: True`). En registros con ``RESN privacy``,
publicar requiere además confirmación explícita (`revision_confirmar_resn: True`).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from copy import deepcopy
from typing import Any

ALCANCES_VALIDOS = frozenset({"local", "familiar", "publico"})
EVENTOS_FECHA_VITAL = frozenset({"BIRT", "CHR", "BAPM", "DEAT"})
MOTIVO_SIN_FECHAS_D1 = "d1_sin_fechas_birt_chr_bapm_deat"

_CLAVES_FECHA_DIRECTAS = (
    "BIRT",
    "CHR",
    "BAPM",
    "DEAT",
    "birt",
    "chr",
    "bapm",
    "deat",
    "fecha_nacimiento",
    "fecha_bautismo",
    "fecha_defuncion",
)


def _valor_presente(valor: Any) -> bool:
    if valor is None:
        return False
    if isinstance(valor, bool):
        return valor
    if isinstance(valor, str):
        return bool(valor.strip())
    if isinstance(valor, (list, tuple, set, dict)):
        return bool(valor)
    return True


def _tiene_fecha_vital(persona: Mapping[str, Any]) -> bool:
    for clave in _CLAVES_FECHA_DIRECTAS:
        if _valor_presente(persona.get(clave)):
            return True

    eventos = persona.get("eventos")
    if isinstance(eventos, Iterable) and not isinstance(eventos, (str, bytes, Mapping)):
        for evento in eventos:
            tipo: Any = None
            if isinstance(evento, Mapping):
                tipo = evento.get("tipo")
            else:
                tipo = getattr(evento, "tipo", None)
            if isinstance(tipo, str) and tipo.upper() in EVENTOS_FECHA_VITAL:
                return True

    return False


def _tiene_resn_privacy(persona: Mapping[str, Any]) -> bool:
    if persona.get("resn_privacy") is True:
        return True

    for clave in ("resn", "RESN"):
        valor = persona.get(clave)
        if isinstance(valor, str) and "privacy" in valor.lower():
            return True
        if (
            isinstance(valor, Iterable)
            and not isinstance(valor, (str, bytes, Mapping))
            and any(isinstance(item, str) and "privacy" in item.lower() for item in valor)
        ):
            return True

    return False


def _marca_privada_previa(persona: Mapping[str, Any]) -> bool:
    return (
        persona.get("privado") is True
        or persona.get("oculta_por_privacidad") is True
        or _tiene_resn_privacy(persona)
    )


def _visible_en_publico(persona: Mapping[str, Any]) -> bool:
    if not persona["privado"]:
        return True
    if persona.get("revision_publicar") is not True:
        return False
    if _tiene_resn_privacy(persona):
        return persona.get("revision_confirmar_resn") is True
    return True


def marcar_privacidad(persona: Mapping[str, Any]) -> dict[str, Any]:
    """Devuelve una copia de ``persona`` con marca de privacidad D1 y motivo.

    Nunca elimina campos, no modifica el diccionario original ni relaja una
    marca de privacidad previa.
    """
    copia: dict[str, Any] = deepcopy(dict(persona))

    if _tiene_resn_privacy(copia):
        copia["privado"] = True
        copia["visibilidad"] = "privada"
        copia["motivo_privacidad"] = copia.get("motivo_privacidad") or "resn_privacy"
        return copia

    if _marca_privada_previa(copia):
        copia["privado"] = True
        copia["visibilidad"] = "privada"
        copia["motivo_privacidad"] = copia.get("motivo_privacidad") or "marca_previa"
        return copia

    if _tiene_fecha_vital(copia):
        copia["privado"] = False
        copia["visibilidad"] = "publica"
        copia["motivo_privacidad"] = None
    else:
        copia["privado"] = True
        copia["visibilidad"] = "privada"
        copia["motivo_privacidad"] = MOTIVO_SIN_FECHAS_D1

    return copia


def proyectar(
    personas: Iterable[Mapping[str, Any]],
    alcance: str,
) -> list[dict[str, Any]]:
    """Proyecta personas según el ``alcance`` solicitado.

    - ``"local"`` y ``"familiar"``: devuelve TODAS las personas (con su marca).
    - ``"publico"``: excluye las marcadas privadas salvo ``revision_publicar: True``.
      Si la persona tiene ``RESN privacy``, exige además ``revision_confirmar_resn: True``.
    - Cualquier alcance desconocido se trata como ``"publico"`` (fail-closed).
    """
    alcance_efectivo = alcance if alcance in ALCANCES_VALIDOS else "publico"
    marcadas = [marcar_privacidad(p) for p in personas]

    if alcance_efectivo in {"local", "familiar"}:
        return marcadas

    return [p for p in marcadas if _visible_en_publico(p)]
