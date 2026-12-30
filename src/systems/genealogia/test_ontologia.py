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


@pytest.mark.parametrize("tipo", ["BIRT", "CHR", "BAPM", "DEAT", "BURI", "OCCU", "RESI", "MARR"])
def test_tipos_evento_ampliados_aceptados(tipo: str):
    fuente = FuenteDocumental(dgs="123", imagen="img1", parroquia_o_registro="Parroquia A", categoria=CategoriaFuente.IMPRESO, sha256="abc")
    ev = EventoGenealogico(tipo=tipo, fecha_gedcom="1850", lugar="Pueblo Ejemplo", fuente=fuente, certeza=Certeza.PROBABLE)
    assert ev.tipo == tipo
    assert ev.anio == 1850
    assert ev.sin_anio is False


def test_tipo_evento_desconocido_rechazado():
    fuente = FuenteDocumental(dgs="123", imagen="img1", parroquia_o_registro="Parroquia A", categoria=CategoriaFuente.IMPRESO, sha256="abc")
    with pytest.raises(ValidationError):
        EventoGenealogico(tipo="DESCONOCIDO", fecha_gedcom="1850", lugar="Pueblo Ejemplo", fuente=fuente, certeza=Certeza.DUDA)


@pytest.mark.parametrize(
    ("fecha_gedcom", "anio", "anio_max", "difusa", "sin_anio"),
    [
        ("ABT 1850", 1850, None, True, False),
        ("BEF 1900", 1900, None, True, False),
        ("BET 1850 AND 1855", 1850, 1855, True, False),
        ("12 MAY", None, None, False, True),
        ("", None, None, False, True),
    ],
)
def test_fechas_difusas_y_sin_anio(
    fecha_gedcom: str,
    anio: int | None,
    anio_max: int | None,
    difusa: bool,
    sin_anio: bool,
):
    fuente = FuenteDocumental(dgs="123", imagen="img1", parroquia_o_registro="Parroquia A", categoria=CategoriaFuente.MANUSCRITO, sha256="abc")
    ev = EventoGenealogico(tipo="BIRT", fecha_gedcom=fecha_gedcom, lugar="Pueblo Ejemplo", fuente=fuente, certeza=Certeza.DUDA)
    assert ev.fecha_gedcom == fecha_gedcom
    assert ev.fecha_iso is None
    assert ev.anio == anio
    assert ev.anio_max == anio_max
    assert ev.fecha_difusa is difusa
    assert ev.sin_anio is sin_anio


def test_cronologia_omite_comparacion_si_fecha_no_comparable():
    fuente = FuenteDocumental(dgs="123", imagen="img1", parroquia_o_registro="Parroquia A", categoria=CategoriaFuente.MANUSCRITO, sha256="abc")
    e_birt = EventoGenealogico(tipo="BIRT", fecha_gedcom="ABT 1850", lugar="Pueblo Ejemplo", fuente=fuente, certeza=Certeza.DUDA)
    e_deat = EventoGenealogico(tipo="DEAT", fecha_iso=date(1910, 5, 1), fecha_gedcom="1 MAY 1910", lugar="Pueblo Ejemplo", fuente=fuente, certeza=Certeza.PROBABLE)
    persona = Persona(id_temporal="I001", nombres="Ana", apellido_paterno="Ejemplo", apellido_materno="Prueba", sexo="F", rama="materna", certeza=Certeza.PROBABLE)

    propuesta = PropuestaActa(
        protagonista=persona,
        eventos=[e_birt, e_deat],
        nombre_archivo_propuesto="Ana_Acta_1910-05-01_Pueblo_DGS123_img.jpg",
        homonimos_alertados=False,
    )
    assert len(propuesta.eventos) == 2
