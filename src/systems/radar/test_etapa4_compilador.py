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


def _agy_falla(*_args, **_kwargs):
    raise FileNotFoundError("agy no disponible en prueba")


def test_proponer_funciona_con_agy_primero_sin_openrouter_api_key(radar, monkeypatch):
    (radar / "reportes" / "r.md").write_text(REPORTE_OK, encoding="utf-8")
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    llamadas_agy = []

    def fake_agy(messages, **kwargs):
        llamadas_agy.append(messages)
        return {"content": json.dumps(DELTA), "provider": "agy", "usage": {}}

    monkeypatch.setattr(e4.cliente_openrouter, "llamar_llm_agy_primero", fake_agy)
    res = e4.proponer(hoy="2026-12-12")
    assert len(llamadas_agy) == 1
    assert res["propuestas"] == 1
    assert res["costo_usd"] == 0.0


def test_sin_clave_falla_si_agy_falla_y_no_llama_red(radar, monkeypatch):
    (radar / "reportes" / "r.md").write_text(REPORTE_OK, encoding="utf-8")
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.setattr(e4.cliente_openrouter, "llamar_llm_agy_primero", _agy_falla)
    with pytest.raises(RuntimeError, match="OPENROUTER_API_KEY"):
        e4.proponer(hoy="2026-12-12")


def test_proponer_hace_fallback_a_openrouter_si_agy_falla(radar, monkeypatch):
    (radar / "reportes" / "r.md").write_text(REPORTE_OK, encoding="utf-8")
    monkeypatch.setattr(e4.cliente_openrouter, "llamar_llm_agy_primero", _agy_falla)

    class Resp:
        status_code = 200
        text = ""

        def json(self):
            return {
                "choices": [{"message": {"content": json.dumps(DELTA)}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5, "cost": 0.0005},
            }

    llamadas_or = []
    monkeypatch.setattr(
        e4.cliente_openrouter.requests,
        "post",
        lambda *a, **k: llamadas_or.append(k["json"]) or Resp(),
    )
    res = e4.proponer(hoy="2026-12-12")
    assert len(llamadas_or) == 1
    assert res["propuestas"] == 1
    assert res["costo_usd"] == pytest.approx(0.0005)


# ---- S2.6 (piloto del flujo autonomo): robustez de la etapa 4 ----
def _leer(ruta):
    return json.loads(ruta.read_text(encoding="utf-8"))


def test_parsear_deltas_tolera_corchetes_antes_del_json():
    texto = "Segun [1] y [LangGraph](http://x) propongo:\n```json\n" + json.dumps(DELTA) + "\n```"
    validos, errores = e4.parsear_deltas(texto)
    assert len(validos) == 1 and errores == []


def test_extraer_arreglo_vacio_ilegible_y_solo_corchetes_sueltos():
    assert e4.parsear_deltas("Nada que cambiar: []") == ([], [])
    assert e4.extraer_arreglo("[1, 2] y luego []") == []
    assert e4.extraer_arreglo("no hay nada") is None
    validos, errores = e4.parsear_deltas("[Nota] sin json")
    assert validos == [] and errores


def test_si_chat_falla_se_conserva_lo_ya_procesado(radar):
    (radar / "reportes" / "1.md").write_text(REPORTE_OK, encoding="utf-8")
    (radar / "reportes" / "2.md").write_text(REPORTE_OK.replace("1.3", "1.4"), encoding="utf-8")
    llamadas = []

    def chat_que_falla(messages, *, api_key, max_tokens):
        llamadas.append(1)
        if len(llamadas) == 2:
            raise ConnectionError("sin red")
        return json.dumps(DELTA), {}, 0.0003

    with pytest.raises(ConnectionError):
        e4.proponer(chat=chat_que_falla, hoy="2026-12-12")
    estado = _leer(radar / "estado.json")
    assert estado["reportes"]["1.md"]["resultado"] == "leido" and "2.md" not in estado["reportes"]
    assert len(_leer(radar / "prop.json")) == 1
    segunda = []
    e4.proponer(chat=_chat("[]", registro=segunda), hoy="2026-12-12")
    assert len(segunda) == 1  # solo el reporte que fallo; el primero no se vuelve a pagar


def test_sin_clave_conserva_lo_omitido(radar, monkeypatch):
    (radar / "reportes" / "a_legado.md").write_text("Texto sin cabecera", encoding="utf-8")
    (radar / "reportes" / "b.md").write_text(REPORTE_OK, encoding="utf-8")
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.setattr(e4.cliente_openrouter, "llamar_llm_agy_primero", _agy_falla)
    with pytest.raises(RuntimeError, match="OPENROUTER_API_KEY"):
        e4.proponer(hoy="2026-12-12")
    assert _leer(radar / "estado.json")["reportes"]["a_legado.md"]["resultado"] == "omitido"


def test_respuesta_ilegible_se_reintenta_hasta_el_limite(radar):
    (radar / "reportes" / "r.md").write_text(REPORTE_OK, encoding="utf-8")
    llamadas = []
    for intento in range(1, e4.MAX_INTENTOS + 1):
        res = e4.proponer(chat=_chat("no es json", registro=llamadas), hoy="2026-12-12")
        info = _leer(radar / "estado.json")["reportes"]["r.md"]
        assert info["resultado"] == "error" and info["intentos"] == intento
        assert res["propuestas"] == 0 and res["errores"]
    e4.proponer(chat=_chat("no es json", registro=llamadas), hoy="2026-12-12")
    assert len(llamadas) == e4.MAX_INTENTOS  # al llegar al limite deja de reintentar (y de cobrar)


def test_ilegible_y_luego_legible_queda_leido_con_el_conteo_real(radar):
    (radar / "reportes" / "r.md").write_text(REPORTE_OK, encoding="utf-8")
    e4.proponer(chat=_chat("no es json"), hoy="2026-12-12")
    invalido = {"tipo": "cambio_estado", "tecnologia": "Nada", "estado": "Adoptado", "razon": "x"}
    res = e4.proponer(chat=_chat(json.dumps(DELTA + [invalido])), hoy="2026-12-12")
    info = _leer(radar / "estado.json")["reportes"]["r.md"]
    assert res["propuestas"] == 1 and info["resultado"] == "leido"
    assert info["propuestas"] == 1  # cuenta solo las que pasaron validar_delta (no len(deltas))


def test_arreglo_vacio_solo_cuenta_si_es_json_suelto():
    # JSON truncado por MAX_TOKENS: el [] de un campo no es la respuesta del modelo
    assert e4.extraer_arreglo('```json\n[{"tipo": "cambio_estado", "campo": []') is None
    assert e4.extraer_arreglo('["ver []"]') is None  # [] dentro de una cadena
    assert e4.extraer_arreglo("Checklist:\n- [ ] pendiente") is None  # checklist Markdown
    assert e4.extraer_arreglo("Nada que cambiar:\n[]") == []  # [] suelto si es legible


def test_ilegible_no_cuenta_como_leido_en_el_resumen(radar):
    (radar / "reportes" / "r.md").write_text(REPORTE_OK, encoding="utf-8")
    res = e4.proponer(chat=_chat("no es json"), hoy="2026-12-12")
    assert (res["leidos"], res["propuestas"]) == (0, 0) and res["errores"]
    assert _leer(radar / "estado.json")["reportes"]["r.md"]["resultado"] == "error"
    res = e4.proponer(chat=_chat("[]"), hoy="2026-12-12")
    assert (res["leidos"], res["propuestas"]) == (1, 0)

