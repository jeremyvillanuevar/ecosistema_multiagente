"""Tests del candado de gobernanza de modelos por rol (fail-closed).

Candado de regresion del incidente session_1796575531144_tdfnn: un subagente nacio con
un modelo distinto al declarado en su SKILL.md (consulta-genealogia corrio en
deepseek/deepseek-v4.1-flash en vez de google/gemini-3.5-flash-lite).
"""

import json
from pathlib import Path

import pytest

from src.core.gate_modelos import (
    ModeloNoAutorizadoError,
    exigir_procedencia,
    modelo_declarado,
    registrar_procedencia,
    verificar_procedencia,
)


def test_modelo_declarado_rol_registrado():
    provider, model, prioridad = modelo_declarado("consulta-genealogia")
    assert provider == "openrouter"
    assert model == "@preset/ejecutor-cohere-fp8"
    assert prioridad == "mid"


def test_modelo_declarado_arquitecto_es_max():
    provider, model, prioridad = modelo_declarado("arquitecto-ecosistema")
    assert provider == "openrouter"
    assert model == "@preset/ejecutor-cohere-fp8"
    assert prioridad == "max"


def test_modelo_declarado_rol_desconocido_es_none():
    assert modelo_declarado("rol-inexistente") is None


def test_verificar_procedencia_match():
    proc = verificar_procedencia("consulta-genealogia", "@preset/ejecutor-cohere-fp8")
    assert proc.ok is True
    assert proc.veredicto == "MATCH"


def test_verificar_procedencia_mismatch():
    proc = verificar_procedencia("consulta-genealogia", "google/gemini-3.5-flash-lite")
    assert proc.ok is False
    assert proc.veredicto == "MISMATCH"
    assert proc.modelo_declarado == "@preset/ejecutor-cohere-fp8"
    assert proc.modelo_real == "google/gemini-3.5-flash-lite"


def test_verificar_procedencia_rol_desconocido_bloquea():
    proc = verificar_procedencia("rol-fantasma", "cualquier/modelo")
    assert proc.ok is False
    assert proc.veredicto == "ROL_DESCONOCIDO"


def test_exigir_procedencia_fail_closed_lanza(tmp_path):
    with pytest.raises(ModeloNoAutorizadoError):
        exigir_procedencia(
            "consulta-genealogia",
            "google/gemini-3.5-flash-lite",
            ruta_log=tmp_path / "prov.jsonl",
        )


def test_exigir_procedencia_ok_no_lanza(tmp_path):
    proc = exigir_procedencia(
        "arquitecto-ecosistema",
        "@preset/ejecutor-cohere-fp8",
        ruta_log=tmp_path / "prov.jsonl",
    )
    assert proc.ok is True
    assert proc.veredicto == "MATCH"


def test_exigir_procedencia_registra_aunque_bloquee(tmp_path):
    destino = tmp_path / "prov.jsonl"
    with pytest.raises(ModeloNoAutorizadoError):
        exigir_procedencia("consulta-genealogia", "google/gemini-3.5-flash-lite", ruta_log=destino)
    # El bloqueo debe quedar registrado (evidencia de auditoria)
    registro = json.loads(destino.read_text(encoding="utf-8").strip().splitlines()[0])
    assert registro["veredicto"] == "MISMATCH"
    assert registro["ok"] is False


def test_registrar_procedencia_escribe_jsonl(tmp_path):
    proc = verificar_procedencia("consulta-genealogia", "@preset/ejecutor-cohere-fp8")
    destino = registrar_procedencia(proc, tmp_path / "prov.jsonl")
    lineas = destino.read_text(encoding="utf-8").strip().splitlines()
    assert len(lineas) == 1
    registro = json.loads(lineas[0])
    assert registro["rol"] == "consulta-genealogia"
    assert registro["veredicto"] == "MATCH"


# --- H4: procedencia de lo que Cline registro (objeto `model` dentro de un `agent_event`) ---

_FIXTURE_REAL = Path(__file__).resolve().parent / "fixtures" / "deleg_real_muestra.jsonl"


def _eventos_fixture():
    eventos = []
    for linea in _FIXTURE_REAL.read_text(encoding="utf-8").splitlines():
        try:
            eventos.append(json.loads(linea))
        except json.JSONDecodeError:
            continue  # linea corrupta: se ignora
    return eventos


def _evento_con_modelo(id_modelo="deepseek/deepseek-v4.1-flash", provider="openrouter", anidado=True):
    modelo = {"id": id_modelo, "provider": provider, "info": {"id": id_modelo, "name": "x"}}
    if provider is None:
        modelo.pop("provider")
    cuerpo = {"type": "config", "payload": {"cfg": {"model": modelo}}} if anidado else {"type": "config", "model": modelo}
    return {"ts": "t", "type": "agent_event", "event": cuerpo}


def test_h4_fixture_real_run_result_no_trae_modelo_y_agent_event_si():
    from src.core.gate_modelos import extraer_modelo_agent_event

    eventos = _eventos_fixture()
    run_results = [e for e in eventos if e.get("type") == "run_result"]
    assert len(run_results) == 1 and "model" not in run_results[0]
    hallados = [m for m in (extraer_modelo_agent_event(e) for e in eventos) if m is not None]
    assert hallados == [("deepseek/deepseek-v4.1-flash", "openrouter")]


def test_h4_busqueda_recursiva_encuentra_modelo_anidado_en_cualquier_subtipo():
    from src.core.gate_modelos import extraer_modelo_agent_event

    assert extraer_modelo_agent_event(_evento_con_modelo(anidado=True)) == ("deepseek/deepseek-v4.1-flash", "openrouter")
    assert extraer_modelo_agent_event(_evento_con_modelo(anidado=False)) == ("deepseek/deepseek-v4.1-flash", "openrouter")


def test_h4_ignora_eventos_que_no_son_agent_event_y_modelos_sin_id():
    from src.core.gate_modelos import extraer_modelo_agent_event

    assert extraer_modelo_agent_event({"type": "run_result", "model": {"id": "x", "provider": "y"}}) is None
    assert extraer_modelo_agent_event({"type": "agent_event", "event": {"model": {"name": "sin id"}}}) is None
    assert extraer_modelo_agent_event({"type": "agent_event", "event": {"model": "texto"}}) is None
    assert extraer_modelo_agent_event(None) is None


def test_h4_procedencia_match_si_id_y_provider_coinciden_con_el_ssot():
    from src.core.gate_modelos import verificar_procedencia_evento

    proc = verificar_procedencia_evento("consulta-genealogia", ("@preset/ejecutor-cohere-fp8", "openrouter"))
    assert (proc.ok, proc.veredicto, proc.origen) == (True, "MATCH", "agent_event")


@pytest.mark.parametrize(
    "modelo_evento",
    [
        ("anthropic/claude-haiku-5.5", "openrouter"),  # otro modelo
        ("deepseek/deepseek-v4.1-flash", "openrouter"),  # modelo heredado/ajeno (ya no es el declarado)
        ("@preset/ejecutor-cohere-fp8", "deepseek"),  # el modelo declarado, otro provider
    ],
)
def test_h4_procedencia_mismatch_si_id_o_provider_difieren(modelo_evento):
    from src.core.gate_modelos import verificar_procedencia_evento

    proc = verificar_procedencia_evento("consulta-genealogia", modelo_evento)
    assert (proc.ok, proc.veredicto) == (False, "MISMATCH")


def test_h4_procedencia_unknown_si_no_aparece_el_modelo_o_falta_provider():
    from src.core.gate_modelos import verificar_procedencia_evento

    sin_nada = verificar_procedencia_evento("consulta-genealogia", None)
    sin_provider = verificar_procedencia_evento("consulta-genealogia", ("deepseek/deepseek-v4.1-flash", None))
    assert (sin_nada.ok, sin_nada.veredicto) == (False, "UNKNOWN")
    assert (sin_provider.ok, sin_provider.veredicto) == (False, "UNKNOWN")


def test_modelo_coincide_tolera_solo_el_prefijo_del_provider():
    from src.core.gate_modelos import modelo_coincide

    assert modelo_coincide("DeepSeek-Flash", "deepseek-flash")
    assert modelo_coincide("deepseek/deepseek-flash", "deepseek-flash", "deepseek")
    assert not modelo_coincide("otra-org/deepseek-flash", "deepseek-flash", "deepseek")
    assert not modelo_coincide("deepseek-flash-pro", "deepseek-flash")


# --- S2.20: el modelo viene en el `run_result` (forma real de cline-cli 3.0.76, 14-dic) ---


def test_s220_extraer_modelo_run_result_lo_lee_de_primer_nivel():
    from src.core.gate_modelos import extraer_modelo_run_result

    # Forma real observada en deleg_1f15a2841a52.out.json (consulta-genealogia).
    run_result = {
        "type": "run_result",
        "finishReason": "completed",
        "usage": {"totalCost": 0.000742995},
        "model": {
            "id": "deepseek/deepseek-v4.1-flash",
            "provider": "openrouter",
            "info": {"id": "deepseek/deepseek-v4.1-flash", "name": "DeepSeek V4.1 Flash"},
        },
    }
    assert extraer_modelo_run_result(run_result) == ("deepseek/deepseek-v4.1-flash", "openrouter")
    # Forma real observada en deleg_1e676808a020.out.json (arquitecto-ecosistema, @preset).
    assert extraer_modelo_run_result(
        {"type": "run_result", "finishReason": "completed", "model": {"id": "@preset/ejecutor-cohere-fp8", "provider": "openrouter"}}
    ) == ("@preset/ejecutor-cohere-fp8", "openrouter")


def test_s220_extraer_modelo_run_result_sin_provider_lo_deja_en_none():
    from src.core.gate_modelos import extraer_modelo_run_result

    assert extraer_modelo_run_result({"type": "run_result", "model": {"id": "x/y"}}) == ("x/y", None)


def test_s220_extraer_modelo_run_result_ignora_lo_que_no_es_run_result_o_no_trae_id():
    from src.core.gate_modelos import extraer_modelo_run_result

    assert extraer_modelo_run_result({"type": "agent_event", "event": {"model": {"id": "x", "provider": "y"}}}) is None
    assert extraer_modelo_run_result({"type": "run_result", "finishReason": "completed"}) is None
    assert extraer_modelo_run_result({"type": "run_result", "model": {"provider": "y"}}) is None
    assert extraer_modelo_run_result({"type": "run_result", "model": {"id": "   ", "provider": "y"}}) is None
    assert extraer_modelo_run_result({"type": "run_result", "model": "texto"}) is None
    assert extraer_modelo_run_result(None) is None


def test_s220_procedencia_desde_run_result_guarda_el_origen():
    from src.core.gate_modelos import verificar_procedencia_evento

    proc = verificar_procedencia_evento(
        "consulta-genealogia", ("@preset/ejecutor-cohere-fp8", "openrouter"), origen="run_result"
    )
    assert (proc.ok, proc.veredicto, proc.origen) == (True, "MATCH", "run_result")
    # El veredicto por defecto sigue siendo el de las salidas antiguas.
    assert verificar_procedencia_evento("consulta-genealogia", None).origen == "agent_event"


# --- F1/US0: clase de evidencia (declarativa vs verificada) en `Procedencia` ---


def test_f1_la_verificacion_tautologica_es_evidencia_declarativa():
    """La via `verificar_procedencia` compara el declarado con lo que el propio despachador pidio:
    su MATCH no prueba nada, asi que la evidencia debe ser `declarativa`."""
    from src.core.gate_modelos import (
        EVIDENCIA_DECLARATIVA,
        clasificar_evidencia,
        verificar_procedencia,
    )

    proc = verificar_procedencia("consulta-genealogia", "@preset/ejecutor-cohere-fp8")

    assert (proc.veredicto, proc.evidencia) == ("MATCH", EVIDENCIA_DECLARATIVA)
    assert proc.origen == "forzado"
    assert clasificar_evidencia(proc.origen, proc.modelo_real) == proc.evidencia
    # Un MISMATCH por esa misma via tampoco es evidencia verificada: sigue siendo declarativa.
    desvio = verificar_procedencia("consulta-genealogia", "otro/modelo")
    assert (desvio.veredicto, desvio.evidencia) == ("MISMATCH", EVIDENCIA_DECLARATIVA)


def test_f1_la_evidencia_es_verificada_cuando_el_modelo_lo_informa_cline():
    from src.core.gate_modelos import EVIDENCIA_VERIFICADA, verificar_procedencia_evento

    actual = verificar_procedencia_evento(
        "consulta-genealogia",
        ("@preset/ejecutor-cohere-fp8", "openrouter"),
        origen="run_result",
    )
    antiguo = verificar_procedencia_evento(
        "consulta-genealogia", ("@preset/ejecutor-cohere-fp8", "openrouter")
    )
    desvio = verificar_procedencia_evento(
        "consulta-genealogia", ("anthropic/claude-haiku-5.5", "openrouter"), origen="run_result"
    )

    assert (actual.evidencia, actual.veredicto) == (EVIDENCIA_VERIFICADA, "MATCH")
    assert (antiguo.evidencia, antiguo.veredicto) == (EVIDENCIA_VERIFICADA, "MATCH")
    # Un MISMATCH desde `run_result` tambien es evidencia verificada (y prueba el desvio).
    assert (desvio.evidencia, desvio.veredicto) == (EVIDENCIA_VERIFICADA, "MISMATCH")


def test_f1_sin_evidencia_en_corte_y_en_evento_sin_modelo():
    from src.core.gate_modelos import (
        EVIDENCIA_SIN,
        EVIDENCIA_VERIFICADA,
        procedencia_por_corte,
        verificar_procedencia_evento,
    )

    corte = procedencia_por_corte("consulta-genealogia")
    sin_modelo = verificar_procedencia_evento("consulta-genealogia", None, origen="run_result")
    sin_provider = verificar_procedencia_evento(
        "consulta-genealogia", ("deepseek/deepseek-v4.1-flash", None), origen="agent_event"
    )

    assert (corte.evidencia, corte.veredicto) == (EVIDENCIA_SIN, "no_verificado_por_corte")
    assert (sin_modelo.evidencia, sin_modelo.veredicto) == (EVIDENCIA_SIN, "UNKNOWN")
    # Con id de modelo pero sin provider la fuente SI es verificada (lo informo Cline); lo que no
    # concluye es la comparacion: el veredicto queda UNKNOWN.
    assert (sin_provider.evidencia, sin_provider.veredicto) == (EVIDENCIA_VERIFICADA, "UNKNOWN")


def test_f1_la_evidencia_se_persiste_y_el_campo_es_aditivo(tmp_path):
    from src.core.gate_modelos import Procedencia, verificar_procedencia_evento

    destino = registrar_procedencia(
        verificar_procedencia_evento(
            "consulta-genealogia",
            ("@preset/ejecutor-cohere-fp8", "openrouter"),
            origen="run_result",
        ),
        tmp_path / "prov.jsonl",
    )
    registro = json.loads(destino.read_text(encoding="utf-8").strip().splitlines()[0])

    assert (registro["origen"], registro["evidencia"]) == ("run_result", "verificada")

    # La construccion anterior (sin `evidencia`) sigue siendo valida: el campo es aditivo.
    heredada = Procedencia(
        rol="x",
        modelo_declarado="m",
        modelo_real="m",
        provider_declarado="p",
        provider_real="p",
        prioridad="mid",
        veredicto="MATCH",
        ok=True,
        ts="t",
    )
    assert heredada.evidencia == "declarativa"
    assert heredada.origen == "forzado"


def test_f1_la_evidencia_se_normaliza_aunque_se_construya_a_mano(tmp_path):
    """Invariante: `evidencia` SIEMPRE coincide con `clasificar_evidencia(origen, modelo_real)`."""
    from src.core.gate_modelos import Procedencia, clasificar_evidencia

    for origen, modelo in (("run_result", "m"), ("forzado", "m"), ("corte", ""), ("raro", "m")):
        proc = Procedencia(
            rol="x",
            modelo_declarado="m",
            modelo_real=modelo,
            provider_declarado="p",
            provider_real="p",
            prioridad="mid",
            veredicto="MATCH",
            ok=True,
            ts="t",
            origen=origen,
            evidencia="lo-que-sea",  # se normaliza en __post_init__
        )
        assert proc.evidencia == clasificar_evidencia(origen, modelo)

