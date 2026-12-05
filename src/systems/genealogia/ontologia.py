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

class EventoGenealogico(BaseModel):
    tipo: Literal["BIRT", "BAPM", "MARR", "DEAT"]
    fecha_iso: date
    fecha_gedcom: str
    lugar: str
    fuente: FuenteDocumental
    certeza: Certeza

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
        eventos_ordenados = sorted(self.eventos, key=lambda e: e.fecha_iso)
        
        # Validar defunción vs nacimiento
        eventos_birt = [e for e in eventos_ordenados if e.tipo == "BIRT"]
        eventos_deat = [e for e in eventos_ordenados if e.tipo == "DEAT"]
        
        if (eventos_birt and eventos_deat) and (eventos_deat[0].fecha_iso < eventos_birt[0].fecha_iso):
            raise ValueError("Cronología inválida: La defunción no puede ser anterior al nacimiento.")
        
        return self

def marcar_inferencia_ia(certeza: Certeza, es_ia: bool = True):
    if es_ia and certeza == Certeza.PROBADO:
        raise ValueError("Una propuesta generada por IA no puede tener certeza PROBADO (QUAY 3).")
