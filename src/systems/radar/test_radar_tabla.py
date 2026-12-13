import pytest

from src.systems.radar.radar_tabla import Delta, aplicar_delta, leer_tabla

TABLA = """
# RADAR TECNOLÓGICO DEL ECOSISTEMA
*Archivo mantenido proactivamente por rol-investigador.*

| Tecnología | Categoría | Estado | Impacto | Notas |
| :--- | :--- | :--- | :--- | :--- |
| LangGraph | Orquestación Agente | En Evaluación | Muy Alto | Grafos con estado. |
| MCP | Integración | Adoptado | Muy Alto | Estándar. |

---
*Última actualización proactiva: 05/12/2026*"""


def _d(**kw):
    base = {"tipo": "cambio_estado", "tecnologia": "LangGraph", "estado": "Adoptado", "razon": "release estable"}
    return Delta(**{**base, **kw})


def test_leer_tabla_respeta_encabezado_y_pie():
    t = leer_tabla(TABLA)
    assert t.columnas == ["Tecnología", "Categoría", "Estado", "Impacto", "Notas"]
    assert [f["Tecnología"] for f in t.filas] == ["LangGraph", "MCP"]
    assert t.despues[-1].startswith("*Última actualización")


def test_cambio_de_estado_mueve_la_fila_vieja_al_historial_y_cita_la_fuente():
    nuevo, hist = aplicar_delta(TABLA, _d(), reporte="2026-12-12_langgraph_1.3.md", fecha="2026-12-12")
    t = leer_tabla(nuevo)
    fila = next(f for f in t.filas if f["Tecnología"] == "LangGraph")
    assert fila["Estado"] == "Adoptado"
    assert fila["Fuente"] == "2026-12-12_langgraph_1.3.md" and fila["Fecha"] == "2026-12-12"
    assert next(f for f in t.filas if f["Tecnología"] == "MCP")["Fuente"] == "—"  # fila no tocada
    assert "En Evaluación" in hist and hist.startswith("| 2026-12-12 | 2026-12-12_langgraph_1.3.md | cambio_estado")
    assert "*Última actualización: 12/12/2026 (etapa 4, aprobada por Jeremy)*" in nuevo
    assert nuevo.count("Última actualización") == 1


def test_nota_agrega_sin_pisar_y_nueva_fila_no_genera_historial():
    nuevo, hist = aplicar_delta(TABLA, _d(tipo="nota", estado=None, notas="v1.3 sale en enero."), reporte="r.md", fecha="2026-12-12")
    assert "Grafos con estado. v1.3 sale en enero." in nuevo and hist
    fila_nueva = Delta(tipo="nueva_fila", tecnologia="Cline", categoria="Agente CLI", estado="En Evaluación",
                       impacto="Alto", notas="Ejecutor local.", razon="nuevo")
    nuevo2, hist2 = aplicar_delta(TABLA, fila_nueva, reporte="r2.md", fecha="2026-12-12")
    assert hist2 is None and "| Cline | Agente CLI | En Evaluación | Alto | Ejecutor local. | r2.md | 2026-12-12 |" in nuevo2


@pytest.mark.parametrize("delta", [
    {"tipo": "nueva_fila", "tecnologia": "langgraph", "categoria": "x", "estado": "Adoptado", "impacto": "Alto", "notas": "n"},
    {"tipo": "cambio_estado", "tecnologia": "NoExiste", "estado": "Adoptado"},
    {"tipo": "cambio_estado", "tecnologia": "MCP", "estado": "Inventado"},
    {"tipo": "nota", "tecnologia": "MCP"},
])
def test_deltas_invalidos_se_rechazan_sin_tocar_la_tabla(delta):
    with pytest.raises(ValueError):
        aplicar_delta(TABLA, Delta(razon="r", **delta), reporte="r.md", fecha="2026-12-12")


def test_el_texto_original_no_cambia_si_el_delta_falla():
    antes = TABLA
    with pytest.raises(ValueError):
        aplicar_delta(TABLA, _d(tecnologia="NoExiste"), reporte="r.md", fecha="2026-12-12")
    assert TABLA == antes
