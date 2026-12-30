from __future__ import annotations

import re
from datetime import date
from enum import Enum
from typing import Literal

from pydantic import BaseModel, field_validator, model_validator


# Constantes y Tipos
class Certeza(str, Enum):
    PROBADO = ""   # QUAY 3
    PROBABLE = "!" # QUAY 2
    DUDA = "?"     # QUAY 1

class CategoriaFuente(str, Enum):
    IMPRESO = "impreso"
    MANUSCRITO = "manuscrito"
    TRADICION_ORAL = "tradicion_oral"

class FuenteDocumental(BaseModel):
    dgs: str
    imagen: str
    parroquia_o_registro: str
    categoria: CategoriaFuente
    sha256: str

class Persona(BaseModel):
    id_temporal: str
    nombres: str
    apellido_paterno: str
    apellido_materno: str
    sexo: Literal["M", "F", "O"]
    rama: Literal["paterna", "materna", "ambas", "desconocida"]
    certeza: Certeza

TipoEvento = Literal["BIRT", "CHR", "BAPM", "DEAT", "BURI", "OCCU", "RESI", "MARR"]

_RE_BET = re.compile(r"^\s*(?:BET|FROM)\b.*?(\d{4}).*?\b(?:AND|TO)\b.*?(\d{4})", re.IGNORECASE)
_RE_DIFUSA = re.compile(r"^\s*(?:ABT|EST|CAL|BEF|AFT|INT)\b", re.IGNORECASE)
_RE_ANIO = re.compile(r"\b(\d{4})\b")


class EventoGenealogico(BaseModel):
    tipo: TipoEvento
    fecha_gedcom: str
    lugar: str
    fuente: FuenteDocumental
    certeza: Certeza
    fecha_iso: date | None = None
    anio: int | None = None
    anio_max: int | None = None
    fecha_difusa: bool = False
    sin_anio: bool = False

    @model_validator(mode="after")
    def analizar_fecha_gedcom(self) -> EventoGenealogico:
        texto = (self.fecha_gedcom or "").strip()

        if self.fecha_iso is not None:
            if self.anio is None:
                self.anio = self.fecha_iso.year
            return self

        m_bet = _RE_BET.search(texto)
        if m_bet:
            self.fecha_difusa = True
            if self.anio is None:
                self.anio = int(m_bet.group(1))
            if self.anio_max is None:
                self.anio_max = int(m_bet.group(2))
            self.sin_anio = False
            return self

        anios = _RE_ANIO.findall(texto)
        if _RE_DIFUSA.search(texto):
            self.fecha_difusa = True
        if anios:
            if self.anio is None:
                self.anio = int(anios[0])
            self.sin_anio = False
        else:
            self.sin_anio = True

        return self

    @property
    def quay(self) -> int:
        if self.certeza == Certeza.PROBADO: return 3
        if self.certeza == Certeza.PROBABLE: return 2
        return 1

class PropuestaActa(BaseModel):
    protagonista: Persona
    eventos: list[EventoGenealogico]
    nombre_archivo_propuesto: str
    homonimos_alertados: bool
    pregunta_para_jeremy: str | None = None

    @field_validator("nombre_archivo_propuesto")
    @classmethod
    def validar_nombre_archivo(cls, v: str) -> str:
        # Formato: Persona_Documento_AAAA-MM-DD_Lugar_DGS_img.ext
        regex = r"^[A-Za-z]+_[A-Za-z]+_\d{4}-\d{2}-\d{2}_[A-Za-z]+_[A-Za-z0-9]+_img\.[a-z]+$"
        if not re.match(regex, v):
            raise ValueError("El nombre del archivo no cumple el formato esperado.")
        return v

    @model_validator(mode="after")
    def validar_cronologia(self) -> PropuestaActa:
        # Solo compara defunción vs nacimiento cuando ambas fechas son comparables (fecha_iso definida)
        eventos_birt = [e for e in self.eventos if e.tipo == "BIRT" and e.fecha_iso is not None]
        eventos_deat = [e for e in self.eventos if e.tipo == "DEAT" and e.fecha_iso is not None]

        if eventos_birt and eventos_deat:
            primer_birt = min(eventos_birt, key=lambda e: e.fecha_iso)  # type: ignore[arg-type, return-value]
            primer_deat = min(eventos_deat, key=lambda e: e.fecha_iso)  # type: ignore[arg-type, return-value]
            if primer_deat.fecha_iso < primer_birt.fecha_iso:  # type: ignore[operator]
                raise ValueError("Cronología inválida: La defunción no puede ser anterior al nacimiento.")

        return self

def marcar_inferencia_ia(certeza: Certeza, es_ia: bool = True):
    if es_ia and certeza == Certeza.PROBADO:
        raise ValueError("Una propuesta generada por IA no puede tener certeza PROBADO (QUAY 3).")
