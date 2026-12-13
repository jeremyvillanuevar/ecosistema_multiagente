import hashlib
import json
from pathlib import Path

import pytest

from src.systems.radar import etapa4_compilador as e4

TABLA = """# RADAR
| Tecnología | Categoría | Estado | Impacto | Notas |
| :--- | :--- | :--- | :--- | :--- |
| LangGraph | Orquestación Agente | En Evaluación | Muy Alto | Grafos con estado. |

---
*Última actualización proactiva: 05/12/2026*
"""
REPORTE_OK = "---\ntitulo: LangGraph 1.3\nfuente: http://x\nfecha: 2026-12-12\nestado_fuente: verificado\nmodelo: m\n---\nLangGraph 1.3 es estable."
DELTA = [{"tipo": "cambio_estado", "tecnologia": "LangGraph", "estado": "Adoptado", "razon": "release estable"}]


@pytest.fixture
def radar(tmp_path, monkeypatch):
    (tmp_path / "reportes").mkdir()
    (tmp_path / "RADAR_TECNOLOGICO.md").write_text(TABLA, encoding="utf-8")
    for nombre, valor in {
        "REPORT_DIR": tmp_path / "reportes", "TABLA_MD": tmp_path / "RADAR_TECNOLOGICO.md",
        "HISTORIAL_MD": tmp_path / "RADAR_HISTORIAL.md", "ESTADO_JSON": tmp_path / "estado.json",
        "PROPUESTAS_JSON": tmp_path / "prop.json", "PROPUESTAS_MD": tmp_path / "prop.md",
    }.items():
        monkeypatch.setattr(e4, nombre, valor)
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")

    def _sin_red(*args, **kwargs):
        raise AssertionError("las pruebas no pueden usar la red")

    monkeypatch.setattr(e4.cliente_openrouter.requests, "post", _sin_red)
    return tmp_path


def _chat(respuesta, costo=0.0003, registro=None):
    def chat(messages, *, api_key, max_tokens):
        if registro is not None:
            registro.append(messages)
        return respuesta, {}, costo
    return chat


def _sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def test_proponer_no_toca_la_tabla_y_escribe_propuestas(radar):
    (radar / "reportes" / "2026-12-12_langgraph.md").write_text(REPORTE_OK, encoding="utf-8")
    antes = _sha(radar / "RADAR_TECNOLOGICO.md")
    res = e4.proponer(chat=_chat(json.dumps(DELTA)), hoy="2026-12-12")
    assert res["propuestas"] == 1 and _sha(radar / "RADAR_TECNOLOGICO.md") == antes
    assert "P-20261212-001" in (radar / "prop.md").read_text(encoding="utf-8")


def test_solo_lee_reportes_nuevos_y_omite_los_legado(radar):
    (radar / "reportes" / "a_legado.md").write_text("Texto sin cabecera", encoding="utf-8")
    (radar / "reportes" / "b_vacio.md").write_text("", encoding="utf-8")
    (radar / "reportes" / "c_ok.md").write_text(REPORTE_OK, encoding="utf-8")
    llamadas = []
    res = e4.proponer(chat=_chat("[]", registro=llamadas), hoy="2026-12-12")
    assert (res["omitidos"], res["leidos"], len(llamadas)) == (1, 1, 1)
    llamadas.clear()
    e4.proponer(chat=_chat("[]", registro=llamadas), hoy="2026-12-12")
    assert llamadas == []  # segunda corrida: nada nuevo, cero costo


def test_prompt_pone_la_tabla_en_el_prefijo_estable(radar):
    (radar / "reportes" / "1.md").write_text(REPORTE_OK, encoding="utf-8")
    (radar / "reportes" / "2.md").write_text(REPORTE_OK.replace("1.3", "1.4"), encoding="utf-8")
    llamadas = []
    e4.proponer(chat=_chat("[]", registro=llamadas), hoy="2026-12-12")
    assert llamadas[0][0] == llamadas[1][0]  # system identico: cache
    assert "| LangGraph |" in llamadas[0][0]["content"] and "REPORTE:" in llamadas[0][1]["content"]
    assert "LangGraph 1.3" not in llamadas[0][0]["content"]


@pytest.mark.parametrize("salida", ["no es json", "[{\"tipo\": \"borrar\"}]", "[{\"tipo\":\"cambio_estado\",\"tecnologia\":\"Nada\",\"estado\":\"Adoptado\",\"razon\":\"x\"}]"])
def test_respuestas_malas_no_rompen_ni_crean_propuestas(radar, salida):
    (radar / "reportes" / "r.md").write_text(REPORTE_OK, encoding="utf-8")
    res = e4.proponer(chat=_chat(salida), hoy="2026-12-12")
    assert res["propuestas"] == 0 and res["errores"]


def test_aprobar_aplica_con_fuente_y_mueve_lo_reemplazado_al_historial(radar):
    (radar / "reportes" / "r.md").write_text(REPORTE_OK, encoding="utf-8")
    e4.proponer(chat=_chat(json.dumps(DELTA)), hoy="2026-12-12")
    res = e4.resolver(["P-20261212-001"], False, True, hoy="2026-12-12")
    assert res["aplicadas"] == ["P-20261212-001"]
    tabla = (radar / "RADAR_TECNOLOGICO.md").read_text(encoding="utf-8")
    assert "| LangGraph | Orquestación Agente | Adoptado | Muy Alto | Grafos con estado. | r.md | 2026-12-12 |" in tabla
    historial = (radar / "RADAR_HISTORIAL.md").read_text(encoding="utf-8")
    assert "En Evaluación" in historial and historial.startswith("# HISTORIAL")
    assert e4.resolver(["P-20261212-001"], False, True, hoy="2026-12-12")["aplicadas"] == []  # no se reaplica


def test_descartar_no_toca_la_tabla(radar):
    (radar / "reportes" / "r.md").write_text(REPORTE_OK, encoding="utf-8")
    e4.proponer(chat=_chat(json.dumps(DELTA)), hoy="2026-12-12")
    antes = _sha(radar / "RADAR_TECNOLOGICO.md")
    assert e4.resolver(None, True, False)["descartadas"] == ["P-20261212-001"]
    assert _sha(radar / "RADAR_TECNOLOGICO.md") == antes


def test_tope_de_costo_por_corrida(radar):
    for i in range(3):
        (radar / "reportes" / f"{i}.md").write_text(REPORTE_OK.replace("1.3", str(i)), encoding="utf-8")
    llamadas = []
    e4.proponer(chat=_chat("[]", costo=0.06, registro=llamadas), hoy="2026-12-12")
    assert len(llamadas) == 1


def test_etapa4_es_bajo_demanda_sin_bus_ni_bucles():
    texto = Path(e4.__file__).read_text(encoding="utf-8")
    assert "bus.subscribe" not in texto and "while True" not in texto and "threading" not in texto


def test_sin_clave_falla_antes_de_llamar_al_modelo(radar, monkeypatch):
    (radar / "reportes" / "r.md").write_text(REPORTE_OK, encoding="utf-8")
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    llamadas = []
    with pytest.raises(RuntimeError, match="OPENROUTER_API_KEY"):
        e4.proponer(chat=_chat("[]", registro=llamadas), hoy="2026-12-12")
    assert llamadas == []

