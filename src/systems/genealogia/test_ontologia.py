from datetime import date

import pytest
from pydantic import ValidationError

from src.systems.genealogia.ontologia import (
    CategoriaFuente,
    Certeza,
    EventoGenealogico,
    FuenteDocumental,
    Persona,
    PropuestaActa,
    marcar_inferencia_ia,
)


def test_validar_inferencia_ia():
    # Debería fallar si es IA y tiene certeza PROBADO
    with pytest.raises(ValueError, match="Una propuesta generada por IA no puede tener certeza PROBADO"):
        marcar_inferencia_ia(Certeza.PROBADO, es_ia=True)
    
    # Debería pasar si no es IA
    marcar_inferencia_ia(Certeza.PROBADO, es_ia=False)

def test_cronologia_invalida():
    fuente = FuenteDocumental(dgs="123", imagen="img1", parroquia_o_registro="Parroquia A", categoria=CategoriaFuente.IMPRESO, sha256="abc")
    
    e_birt = EventoGenealogico(tipo="BIRT", fecha_iso=date(2000, 1, 1), fecha_gedcom="1 JAN 2000", lugar="Lugar", fuente=fuente, certeza=Certeza.PROBADO)
    e_deat = EventoGenealogico(tipo="DEAT", fecha_iso=date(1999, 1, 1), fecha_gedcom="1 JAN 1999", lugar="Lugar", fuente=fuente, certeza=Certeza.PROBADO)
    
    persona = Persona(id_temporal="1", nombres="Juan", apellido_paterno="Perez", apellido_materno="Gomez", sexo="M", rama="paterna", certeza=Certeza.PROBADO)
    
    with pytest.raises(ValidationError, match="Cronología inválida"):
        PropuestaActa(protagonista=persona, eventos=[e_birt, e_deat], nombre_archivo_propuesto="Juan_Acta_2020-01-01_Lugar_DGS123_img.jpg", homonimos_alertados=False)

def test_nombre_archivo_invalido():
    fuente = FuenteDocumental(dgs="123", imagen="img1", parroquia_o_registro="Parroquia A", categoria=CategoriaFuente.IMPRESO, sha256="abc")
    e_birt = EventoGenealogico(tipo="BIRT", fecha_iso=date(2000, 1, 1), fecha_gedcom="1 JAN 2000", lugar="Lugar", fuente=fuente, certeza=Certeza.PROBADO)
    persona = Persona(id_temporal="1", nombres="Juan", apellido_paterno="Perez", apellido_materno="Gomez", sexo="M", rama="paterna", certeza=Certeza.PROBADO)
    
    with pytest.raises(ValidationError, match="El nombre del archivo no cumple el formato esperado"):
        PropuestaActa(protagonista=persona, eventos=[e_birt], nombre_archivo_propuesto="mal_formato.txt", homonimos_alertados=False)
