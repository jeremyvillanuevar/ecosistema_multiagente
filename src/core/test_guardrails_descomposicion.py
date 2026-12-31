"""Pruebas de la descomposicion determinista del pedido (conectores y clausulas multitipo).

Cubre el hueco encontrado por la raiz: un pedido mixto escrito en UNA sola frase solo producia la
sub-tarea del primer tipo porque el corte solo miraba saltos de linea, `;`, viñetas y fin de frase.
"""

from __future__ import annotations

import pytest

from src.core import guardrails_descomposicion as gd
from src.core import guardrails_salida as gs

# --------------------------------------------------------------------------- pedido mixto en una frase


def test_pedido_mixto_en_una_frase_produce_una_subtarea_por_tipo():
    """El caso reportado: codigo + investigacion + genealogia en una sola frase."""
    pedido = (
        "corrige el bug en src/core/x.py y luego investiga la libreria nueva "
        "y actualiza el arbol genealogico"
    )
    subtareas = gs.descomponer_pedido(pedido)

    assert [s.tipo for s in subtareas] == ["codigo", "investigacion", "genealogia"]
    assert all(s.piloto for s in subtareas)
    # Los archivos se reparten por extension: el .py solo viaja en la sub-tarea de codigo.
    assert subtareas[0].archivos == ["src/core/x.py"]
    assert subtareas[1].archivos == []
    assert subtareas[2].archivos == []


def test_pedido_de_codigo_y_documentacion_sin_conector_se_descompone():
    """Sin conector explicito: la clausula tiene senales de dos tipos y se emite una por tipo."""
    pedido = "implementa la funcion y documenta el cambio en el README"
    subtareas = gs.descomponer_pedido(pedido)

    assert [s.tipo for s in subtareas] == ["codigo", "documentacion"]
    assert subtareas[0].piloto is True
    assert subtareas[1].piloto is False
    assert "NO es piloto todavia" in (subtareas[1].aviso or "")


def test_conector_de_adicion_separa_y_respeta_el_orden_de_aparicion():
    """«investiga X y ademas corrige el bug» -> investigacion primero, codigo despues."""
    subtareas = gs.descomponer_pedido("investiga X y ademas corrige el bug")

    assert [s.tipo for s in subtareas] == ["investigacion", "codigo"]
    assert subtareas[0].encargo == "investiga X"
    assert subtareas[1].encargo == "corrige el bug"


# --------------------------------------------------------------------------- conectores


@pytest.mark.parametrize(
    "pedido",
    [
        "corrige el bug en src/core/x.py y despues investiga la libreria nueva",
        "corrige el bug en src/core/x.py y después investiga la libreria nueva",
        "corrige el bug en src/core/x.py y ademas investiga la libreria nueva",
        "corrige el bug en src/core/x.py y además investiga la libreria nueva",
        "corrige el bug en src/core/x.py y tambien investiga la libreria nueva",
        "corrige el bug en src/core/x.py y también investiga la libreria nueva",
        "corrige el bug en src/core/x.py y por ultimo investiga la libreria nueva",
        "corrige el bug en src/core/x.py y por último investiga la libreria nueva",
        "corrige el bug en src/core/x.py, y investiga la libreria nueva",
        "corrige el bug en src/core/x.py; luego investiga la libreria nueva",
        "corrige el bug en src/core/x.py. Luego investiga la libreria nueva",
    ],
)
def test_conectores_de_secuencia_y_adicion_cortan_con_y_sin_acentos(pedido: str):
    subtareas = gs.descomponer_pedido(pedido)

    assert [s.tipo for s in subtareas] == ["codigo", "investigacion"]
    assert "investiga la libreria nueva" in subtareas[1].encargo
    # El conector no queda pegado al encargo de la sub-tarea.
    assert not subtareas[1].encargo.lower().startswith(("luego", "y ", "por ", "despues", "ademas"))


def test_despues_de_no_es_un_conector_de_secuencia():
    """«despues de implementar» es preposicion: no debe partir la clausula."""
    clausulas = gd._clausulas("investiga despues de implementar el parche")

    assert clausulas == ["investiga despues de implementar el parche"]


# --------------------------------------------------------------------------- comportamiento previo


def test_pedido_de_un_solo_tipo_sigue_produciendo_una_subtarea():
    subtareas = gs.descomponer_pedido("Implementa el modulo src/core/x.py con pytest y ruff.")

    assert len(subtareas) == 1
    assert subtareas[0].tipo == "codigo"
    assert subtareas[0].archivos == ["src/core/x.py"]


def test_lista_declarada_se_respeta_tal_cual():
    subtareas = gs.descomponer_pedido(
        "corrige el bug y luego investiga X",
        subtareas=[{"tipo": "genealogia", "encargo": "revisa el .ged", "archivos": ["a.ged"]}],
    )

    assert [s.tipo for s in subtareas] == ["genealogia"]
    assert subtareas[0].archivos == ["a.ged"]


def test_pedido_sin_senales_es_error_claro():
    with pytest.raises(gs.ErrorTipoDesconocido):
        gs.descomponer_pedido("hola que tal")
