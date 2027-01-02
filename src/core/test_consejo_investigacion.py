"""Pruebas unitarias del modo consejo de `investigador-ia` (CONSEJO-INVESTIGACION).

Todas las pruebas usan motores simulados, sin red y con costo US$0.
"""

from __future__ import annotations

import json
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from src.core import (
    buzon_cola,
    buzon_ordenes,
    consejo_buscador,
    consejo_investigacion,
    flujo,
    guardrails_llm,
)


def _config_consejo_seis_miembros() -> dict[str, Any]:
    """Configuracion canonica de 6 miembros de empresas distintas + sintetizador mid con respaldo."""
    return {
        "tope_usd": 0.10,
        "buscador": {
            "modelo_agy": "gemini-helium-low",
            "motores": [
                "google_agy",
                "openrouter_parallel",
                "openrouter_perplexity",
                "openrouter_exa",
            ],
        },
        "miembros": [
            {
                "empresa": "Google",
                "familia": "gemini",
                "modelo": "gemini-helium-low",
                "motor": "agy",
                "bolsa": "agy-gemini",
                "busqueda_google": True,
                "solo_lectura": True,
                "costo_estimado": 0.0,
                "permitir_fallback_openrouter": False,
            },
            {
                "empresa": "Anthropic",
                "familia": "claude",
                "modelo": "claude-sonnet-5-5-low",
                "motor": "agy-claude",
                "bolsa": "agy-claude",
                "solo_lectura": True,
                "costo_estimado": 0.0,
                "permitir_fallback_openrouter": False,
                "omitir_si_cuota_agotada": True,
            },
            {
                "empresa": "OpenAI",
                "familia": "openai",
                "modelo": "openai/gpt-5-nano",
                "motor": "openrouter",
                "solo_lectura": True,
                "costo_estimado": 0.0015,
            },
            {
                "empresa": "DeepSeek",
                "familia": "deepseek",
                "modelo": "@preset/ejecutor-cohere-fp8",
                "motor": "openrouter",
                "solo_lectura": True,
                "costo_estimado": 0.0015,
            },
            {
                "empresa": "Alibaba",
                "familia": "qwen",
                "modelo": "qwen/qwen4-35b-a3b",
                "motor": "openrouter",
                "solo_lectura": True,
                "costo_estimado": 0.0015,
            },
            {
                "empresa": "Mistral",
                "familia": "mistral",
                "modelo": "mistralai/mistral-nemo",
                "motor": "openrouter",
                "solo_lectura": True,
                "costo_estimado": 0.0015,
            },
        ],
        "sintetizador": {
            "tier": "mid",
            "motor": "agy",
            "modelo": "gemini-helium-medium",
            "respaldo": {
                "motor": "agy",
                "modelo": "gemini-4-neon-high",
            },
            "solo_lectura": True,
        },
    }


def _escribir_config(tmp_path: Path, datos: dict[str, Any] | None = None) -> Path:
    ruta = tmp_path / "config_consejo_investigacion.json"
    ruta.write_text(
        json.dumps(datos or _config_consejo_seis_miembros(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return ruta


def test_deduplicacion_url_conserva_motores_y_variantes():
    registros = [
        {
            "url": "https://Ejemplo.org/guia/?utm_source=x&b=2&a=1#sec",
            "titulo": "",
            "extracto": "corto",
            "motor": "google_agy",
            "variante": "v1",
        },
        {
            "url": "https://ejemplo.org/guia?a=1&b=2&fbclid=abc",
            "titulo": "Guia Oficial",
            "extracto": "extracto mucho mas informativo sobre el tema",
            "motor": "openrouter_parallel",
            "variante": "v2",
        },
        {
            "url": "https://ejemplo.org/guia/?a=1&b=2",
            "titulo": "Otro titulo",
            "extracto": "breve",
            "motor": "openrouter_exa",
            "variante": "v1",
        },
        {
            "url": "https://otra.example/doc",
            "titulo": "Doc 2",
            "extracto": "texto 2",
            "motor": "openrouter_perplexity",
            "variante": "v3",
        },
    ]

    pool = consejo_buscador.deduplicar_en_pool(registros)
    assert len(pool) == 2

    primero = pool[0]
    assert primero["url_normalizada"] == "https://ejemplo.org/guia?a=1&b=2"
    assert primero["titulo"] == "Guia Oficial"
    assert primero["extracto"] == "extracto mucho mas informativo sobre el tema"
    assert primero["motores"] == ["google_agy", "openrouter_parallel", "openrouter_exa"]
    assert primero["variantes"] == ["v1", "v2"]
    assert len(primero["fuentes"]) == 3
    assert {"motor": "openrouter_parallel", "variante": "v2"} in primero["fuentes"]


def test_extraer_resultados_desde_annotations_y_respaldo_texto():
    resp_ann = {
        "content": "Aqui hay info sin links",
        "annotations": [
            {
                "type": "url_citation",
                "url_citation": {
                    "url": "https://docs.example.com/a",
                    "title": "Doc A",
                    "content": "Extracto A",
                },
            }
        ],
    }
    res = consejo_buscador.extraer_resultados_respuesta(resp_ann)
    assert res == [{"url": "https://docs.example.com/a", "titulo": "Doc A", "extracto": "Extracto A"}]

    resp_txt = {
        "content": "Ver [Sitio B](https://sitio-b.example/x) y https://sitio-c.example/y.",
        "annotations": [],
    }
    res_txt = consejo_buscador.extraer_resultados_respuesta(resp_txt)
    urls = [r["url"] for r in res_txt]
    assert "https://sitio-b.example/x" in urls
    assert "https://sitio-c.example/y" in urls


def test_guardrails_llm_resultado_preserva_annotations():
    class _Resp:
        def __init__(self) -> None:
            self.headers = {"x-request-id": "req-1"}

    data = {
        "model": "google/gemini-3.5-flash-lite",
        "choices": [
            {
                "message": {
                    "content": "ok",
                    "annotations": [
                        {
                            "type": "url_citation",
                            "url_citation": {"url": "https://a.test", "title": "A", "content": "c"},
                        }
                    ],
                }
            }
        ],
        "usage": {"cost": 0.0012},
    }
    out = guardrails_llm._resultado(data, "google/gemini-3.5-flash-lite", "openrouter", _Resp())
    assert len(out["annotations"]) == 1
    assert out["annotations"][0]["url_citation"]["url"] == "https://a.test"


def test_seis_miembros_configurables_desde_json_en_paralelo(tmp_path: Path):
    ruta_cfg = _escribir_config(tmp_path)
    cfg = consejo_investigacion.cargar_config_consejo(ruta_cfg)

    assert len(cfg["miembros"]) == 6
    empresas = {m["empresa"] for m in cfg["miembros"]}
    assert len(empresas) == 6
    assert [m["modelo"] for m in cfg["miembros"]] == [
        "gemini-helium-low",
        "claude-sonnet-5-5-low",
        "openai/gpt-5-nano",
        "@preset/ejecutor-cohere-fp8",
        "qwen/qwen4-35b-a3b",
        "mistralai/mistral-nemo",
    ]
    assert cfg["sintetizador"]["modelo"] == "gemini-helium-medium"
    assert cfg["sintetizador"]["respaldo"]["modelo"] == "gemini-4-neon-high"
    assert cfg["tope_usd"] == pytest.approx(0.10)

    # Si falta el JSON, falla en cerrado (sin miembros hardcodeados en Python).
    with pytest.raises(FileNotFoundError):
        consejo_investigacion.cargar_config_consejo(tmp_path / "no_existe.json")

    barrera = threading.Barrier(6, timeout=3.0)
    invocados: list[str] = []
    lock = threading.Lock()
    en_paralelo = False

    def fake_llm(messages: list[dict[str, str]], model: str, **kwargs: Any) -> dict[str, Any]:
        nonlocal en_paralelo
        sys_txt = messages[0]["content"].lower()
        if "generador de variantes" in sys_txt:
            return {"content": json.dumps({"variantes": ["v1", "v2", "v3"]}), "usage": {}}
        if "busca en google" in sys_txt:
            return {
                "content": json.dumps(
                    {"resultados": [{"url": "https://ref.example/1", "titulo": "Ref 1", "extracto": "Dato 1"}]}
                ),
                "usage": {},
            }
        if "miembro independiente de un consejo" in sys_txt:
            with lock:
                invocados.append(model)
            try:
                barrera.wait()
                en_paralelo = True
            except threading.BrokenBarrierError:
                pass
            return {
                "content": json.dumps(
                    {
                        "criterios": ["evidencia"],
                        "hechos": [{"hecho": f"Hecho de {model}", "url": "https://ref.example/1"}],
                        "conclusion": f"Conclusion {model}",
                        "evidencia_insuficiente": False,
                    }
                ),
                "usage": {"cost": 0.0 if model in ("gemini-helium-low", "claude-sonnet-5-5-low") else 0.001},
            }
        if "sintetizador neutral" in sys_txt:
            assert model == "gemini-helium-medium"
            return {
                "content": json.dumps(
                    {
                        "sintesis": "Sintesis de los 6 miembros.",
                        "acuerdos": ["Fuente verificada"],
                        "desacuerdos": [],
                        "afirmaciones_unicas": [],
                        "mejor_por_caso_de_uso": [],
                        "conclusiones_por_modelo": {
                            m: {"conclusion": f"Conclusion {m}", "evidencia_insuficiente": False}
                            for m in invocados
                        },
                    }
                ),
                "usage": {},
            }
        raise AssertionError(f"Prompt inesperado para {model}")

    resultado = consejo_investigacion.ejecutar_consejo(
        "Comparar herramientas de observabilidad sin instalarlas",
        motores_busqueda=("google_agy",),
        ruta_config=ruta_cfg,
        llamar_llm=fake_llm,
        ruta_ledger=tmp_path / "ledger.jsonl",
        dir_logs=tmp_path / "logs",
    )

    assert en_paralelo is True
    assert set(invocados) == {
        "gemini-helium-low",
        "claude-sonnet-5-5-low",
        "openai/gpt-5-nano",
        "@preset/ejecutor-cohere-fp8",
        "qwen/qwen4-35b-a3b",
        "mistralai/mistral-nemo",
    }
    assert resultado["modelo_sintetizador_usado"] == "gemini-helium-medium"
    assert resultado["sintetizador_respaldo_usado"] is False
    assert resultado["tope_usd"] == pytest.approx(0.10)


def test_consejo_ciego_en_paralelo_y_tolera_modelo_no_en_allowlist(tmp_path: Path):
    ruta_cfg = _escribir_config(tmp_path)
    barrera = threading.Barrier(2, timeout=3.0)
    prompts_por_modelo: dict[str, str] = {}
    lock = threading.Lock()
    en_paralelo = False

    def fake_llm(messages: list[dict[str, str]], model: str, **kwargs: Any) -> dict[str, Any]:
        nonlocal en_paralelo
        sys_txt = messages[0]["content"]
        usr_txt = messages[-1]["content"]

        if "generador de variantes" in sys_txt.lower():
            return {"content": json.dumps({"variantes": ["q1", "q2", "q3"]}), "usage": {}}

        if "extra" in kwargs and kwargs["extra"] and "plugins" in kwargs["extra"]:
            engine = kwargs["extra"]["plugins"][0]["engine"]
            return {
                "content": f"res {engine}",
                "annotations": [
                    {
                        "type": "url_citation",
                        "url_citation": {
                            "url": f"https://fuente.example/{engine}",
                            "title": f"Titulo {engine}",
                            "content": f"Evidencia {engine}",
                        },
                    }
                ],
                "usage": {"cost": 0.001},
            }

        if "busca en google" in sys_txt.lower():
            return {
                "content": json.dumps(
                    {
                        "resultados": [
                            {
                                "url": "https://fuente.example/google",
                                "titulo": "Google Ref",
                                "extracto": "Dato Google",
                            }
                        ]
                    }
                ),
                "usage": {},
            }

        if "miembro independiente de un consejo" in sys_txt.lower():
            with lock:
                prompts_por_modelo[model] = usr_txt
            if model in (
                "claude-sonnet-5-5-low",
                "openai/gpt-5-nano",
                "qwen/qwen4-35b-a3b",
                "mistralai/mistral-nemo",
            ):
                raise ValueError(f"Modelo no permitido: {model}")
            try:
                barrera.wait()
                en_paralelo = True
            except threading.BrokenBarrierError:
                pass
            time.sleep(0.01)
            marcador = f"MARCADOR_SECRETO_{model}"
            return {
                "content": json.dumps(
                    {
                        "criterios": [f"criterio_{model}"],
                        "hechos": [{"hecho": f"Hecho {marcador}", "url": "https://fuente.example/google"}],
                        "conclusion": f"Elegir opcion de {marcador}",
                        "evidencia_insuficiente": False,
                    }
                ),
                "usage": {"cost": 0.001},
            }

        if "sintetizador neutral" in sys_txt.lower():
            return {
                "content": json.dumps(
                    {
                        "sintesis": "Comparacion neutral sin consenso unico.",
                        "acuerdos": ["Ambas fuentes existen en el pool"],
                        "desacuerdos": ["Cada modelo prioriza un criterio distinto"],
                        "afirmaciones_unicas": [{"modelo": "gemini-helium-low", "afirmacion": "Solo gemini"}],
                        "mejor_por_caso_de_uso": [
                            {"caso_de_uso": "velocidad", "opcion": "A", "motivo": "mas rapida"},
                            {"caso_de_uso": "precision", "opcion": "B", "motivo": "mas precisa"},
                        ],
                        "conclusiones_por_modelo": {
                            "gemini-helium-low": {"conclusion": "A", "evidencia_insuficiente": False},
                            "@preset/ejecutor-cohere-fp8": {"conclusion": "B", "evidencia_insuficiente": False},
                        },
                    }
                ),
                "usage": {},
            }
        raise AssertionError(f"Prompt inesperado para {model}")

    ledger_path = tmp_path / "ledger.jsonl"
    logs_dir = tmp_path / "consejo_logs"
    resultado = consejo_investigacion.ejecutar_consejo(
        "Cual es la mejor libreria X para caso Y?",
        motores_busqueda=("google_agy", "openrouter_parallel"),
        ruta_config=ruta_cfg,
        llamar_llm=fake_llm,
        ruta_ledger=ledger_path,
        dir_logs=logs_dir,
    )

    assert en_paralelo is True, "Los modelos del consejo deben ejecutarse en paralelo"
    assert len(prompts_por_modelo) == 6
    for modelo, prompt in prompts_por_modelo.items():
        assert "MARCADOR_SECRETO_" not in prompt, f"El prompt de {modelo} filtro respuesta de otro modelo"

    motivos_fallidos = {f["modelo"]: f["motivo"] for f in resultado["modelos_fallidos"]}
    assert motivos_fallidos["qwen/qwen4-35b-a3b"] == "modelo_no_en_allowlist"
    assert motivos_fallidos["mistralai/mistral-nemo"] == "modelo_no_en_allowlist"
    assert motivos_fallidos["openai/gpt-5-nano"] == "modelo_no_en_allowlist"
    assert len(resultado["conclusiones_por_modelo"]) == 2
    assert len(resultado["mejor_por_caso_de_uso"]) == 2


def test_sintetizador_helium_medium_con_respaldo_neon_high(tmp_path: Path):
    ruta_cfg = _escribir_config(tmp_path)
    intentos_sintetizador: list[str] = []

    def fake_llm(messages: list[dict[str, str]], model: str, **kwargs: Any) -> dict[str, Any]:
        sys_txt = messages[0]["content"].lower()
        if "generador de variantes" in sys_txt:
            return {"content": json.dumps({"variantes": ["v1", "v2", "v3"]}), "usage": {}}
        if "busca en google" in sys_txt:
            return {
                "content": json.dumps(
                    {"resultados": [{"url": "https://ref.example/s", "titulo": "S", "extracto": "E"}]}
                ),
                "usage": {},
            }
        if "miembro independiente" in sys_txt:
            return {
                "content": json.dumps(
                    {
                        "criterios": ["estabilidad"],
                        "hechos": [{"hecho": "Dato S", "url": "https://ref.example/s"}],
                        "conclusion": "Opcion A",
                        "evidencia_insuficiente": False,
                    }
                ),
                "usage": {},
            }
        if "sintetizador neutral" in sys_txt:
            intentos_sintetizador.append(model)
            assert model != "gemini-4-neon-xhigh", "Prohibido usar gemini-4-neon-xhigh como sintetizador"
            if model == "gemini-helium-medium":
                raise RuntimeError("helium-medium temporalmente no disponible")
            assert model == "gemini-4-neon-high"
            return {
                "content": json.dumps(
                    {
                        "sintesis": "Sintesis generada por respaldo neon-high.",
                        "acuerdos": ["Dato S"],
                        "desacuerdos": [],
                        "afirmaciones_unicas": [],
                        "mejor_por_caso_de_uso": [],
                        "conclusiones_por_modelo": {
                            "gemini-helium-low": {"conclusion": "Opcion A", "evidencia_insuficiente": False}
                        },
                    }
                ),
                "usage": {},
            }
        raise AssertionError(f"Prompt inesperado: {model}")

    resultado = consejo_investigacion.ejecutar_consejo(
        "Evaluar sintetizador mid con respaldo",
        motores_busqueda=("google_agy",),
        ruta_config=ruta_cfg,
        llamar_llm=fake_llm,
        ruta_ledger=tmp_path / "ledger.jsonl",
        dir_logs=tmp_path / "logs",
    )

    assert intentos_sintetizador == ["gemini-helium-medium", "gemini-4-neon-high"]
    assert resultado["modelo_sintetizador_usado"] == "gemini-4-neon-high"
    assert resultado["sintetizador_respaldo_usado"] is True
    assert "neon-high" in resultado["sintesis"]


def test_omision_claude_sin_cuota_sin_fallback_openrouter_y_mencion_en_sintesis(tmp_path: Path):
    ruta_cfg = _escribir_config(tmp_path)
    modelos_invocados: list[str] = []

    def fake_llm(messages: list[dict[str, str]], model: str, **kwargs: Any) -> dict[str, Any]:
        modelos_invocados.append(model)
        sys_txt = messages[0]["content"].lower()
        if "generador de variantes" in sys_txt:
            return {"content": json.dumps({"variantes": ["v1", "v2", "v3"]}), "usage": {}}
        if "busca en google" in sys_txt:
            return {
                "content": json.dumps(
                    {"resultados": [{"url": "https://ref.example/c", "titulo": "C", "extracto": "E"}]}
                ),
                "usage": {},
            }
        if "miembro independiente" in sys_txt:
            if model == "claude-sonnet-5-5-low":
                raise RuntimeError("429 RESOURCE_EXHAUSTED: agy-claude quota exhausted")
            return {
                "content": json.dumps(
                    {
                        "criterios": ["c1"],
                        "hechos": [{"hecho": "h1", "url": "https://ref.example/c"}],
                        "conclusion": "Consenso",
                        "evidencia_insuficiente": False,
                    }
                ),
                "usage": {"cost": 0.0 if model == "gemini-helium-low" else 0.001},
            }
        if "sintetizador neutral" in sys_txt:
            # Simular sintetizador que olvida mencionar el omitido para verificar el refuerzo automatico.
            return {
                "content": json.dumps(
                    {
                        "sintesis": "Los miembros activos coincidieron.",
                        "acuerdos": ["h1"],
                        "desacuerdos": [],
                        "afirmaciones_unicas": [],
                        "mejor_por_caso_de_uso": [],
                        "conclusiones_por_modelo": {},
                    }
                ),
                "usage": {},
            }
        raise AssertionError(f"Prompt inesperado: {model}")

    # Caso 1: cuota agotada detectada en tiempo de ejecucion.
    ledger_rt = tmp_path / "ledger_rt.jsonl"
    res_rt = consejo_investigacion.ejecutar_consejo(
        "Pregunta con cuota agy-claude agotada en runtime",
        motores_busqueda=("google_agy",),
        ruta_config=ruta_cfg,
        llamar_llm=fake_llm,
        ruta_ledger=ledger_rt,
        dir_logs=tmp_path / "logs_rt",
    )

    assert len(res_rt["modelos_omitidos"]) == 1
    assert res_rt["modelos_omitidos"][0]["modelo"] == "claude-sonnet-5-5-low"
    assert res_rt["modelos_omitidos"][0]["motor"] == "agy-claude"
    assert "claude-sonnet-5-5-low" in res_rt["sintesis"]
    assert "sin fallback a OpenRouter" in res_rt["sintesis"]
    assert not any("haiku" in m.lower() for m in modelos_invocados)
    assert not any("claude-sonnet-5-5-medium" in m.lower() or "claude-opus" in m.lower() for m in modelos_invocados)
    assert '"estado": "omitido_cuota"' in ledger_rt.read_text(encoding="utf-8")

    # Caso 2: cuota agotada detectada previamente por `verificar_cuota_bolsa` (ni siquiera invoca agy-claude).
    modelos_invocados.clear()
    res_pre = consejo_investigacion.ejecutar_consejo(
        "Pregunta con cuota agy-claude agotada previa",
        motores_busqueda=("google_agy",),
        ruta_config=ruta_cfg,
        verificar_cuota_bolsa=lambda bolsa: bolsa != "agy-claude",
        llamar_llm=fake_llm,
        ruta_ledger=tmp_path / "ledger_pre.jsonl",
        dir_logs=tmp_path / "logs_pre",
    )
    assert "claude-sonnet-5-5-low" not in modelos_invocados
    assert not any("haiku" in m.lower() for m in modelos_invocados)
    assert res_pre["modelos_omitidos"][0]["modelo"] == "claude-sonnet-5-5-low"
    assert "claude-sonnet-5-5-low" in res_pre["sintesis"]


def test_tope_010_duro_aborta_llamadas_pagadas_y_reporta_parcial(tmp_path: Path):
    ruta_cfg = _escribir_config(tmp_path)
    assert consejo_investigacion.TOPE_USD_CONSEJO == pytest.approx(0.10)

    llamadas_pagadas = 0

    def fake_llm(messages: list[dict[str, str]], model: str, **kwargs: Any) -> dict[str, Any]:
        nonlocal llamadas_pagadas
        sys_txt = messages[0]["content"].lower()
        if "generador de variantes" in sys_txt:
            return {"content": json.dumps({"variantes": ["v1", "v2", "v3", "v4"]}), "usage": {}}
        if "busca en google" in sys_txt:
            return {
                "content": json.dumps(
                    {"resultados": [{"url": "https://gratis.example/1", "titulo": "G1", "extracto": "E1"}]}
                ),
                "usage": {},
            }
        if "extra" in kwargs and kwargs["extra"] and "plugins" in kwargs["extra"]:
            llamadas_pagadas += 1
            return {
                "content": "ok",
                "annotations": [
                    {
                        "type": "url_citation",
                        "url_citation": {
                            "url": f"https://pagado.example/{llamadas_pagadas}",
                            "title": "P",
                            "content": "C",
                        },
                    }
                ],
                "usage": {"cost": 0.025},
            }
        if "miembro independiente" in sys_txt:
            es_gratis = model in ("gemini-helium-low", "claude-sonnet-5-5-low")
            if not es_gratis:
                llamadas_pagadas += 1
            return {
                "content": json.dumps(
                    {
                        "criterios": ["costo"],
                        "hechos": [{"hecho": "Dato gratis", "url": "https://gratis.example/1"}],
                        "conclusion": "Conclusion parcial",
                        "evidencia_insuficiente": False,
                    }
                ),
                "usage": {"cost": 0.0 if es_gratis else 0.005},
            }
        return {
            "content": json.dumps(
                {
                    "sintesis": "Parcial por tope.",
                    "acuerdos": [],
                    "desacuerdos": [],
                    "afirmaciones_unicas": [],
                    "mejor_por_caso_de_uso": [],
                    "conclusiones_por_modelo": {},
                }
            ),
            "usage": {},
        }

    # Aunque pidan 0.50, el tope duro se acota a 0.10.
    # Elevamos presupuesto_busqueda_usd=0.10 para ejercitar el tope global de US$0.10.
    ledger_path = tmp_path / "ledger_tope.jsonl"
    resultado = consejo_investigacion.ejecutar_consejo(
        "Pregunta que supera US$0.10 en llamadas pagadas",
        tope_usd=0.50,
        motores_busqueda=("google_agy", "openrouter_exa", "openrouter_perplexity"),
        num_variantes=4,
        presupuesto_busqueda_usd=0.10,
        ruta_config=ruta_cfg,
        llamar_llm=fake_llm,
        ruta_ledger=ledger_path,
        dir_logs=tmp_path / "logs",
    )

    assert resultado["tope_usd"] == pytest.approx(0.10)
    assert resultado["estado"] == "parcial"
    assert resultado["motivo"] == "tope_usd"
    assert resultado["costo_usd"] <= 0.10
    # 4 llamadas pagadas de 0.025 = 0.10 (perplexity + miembros pagados se abortan al alcanzar 0.10).
    assert llamadas_pagadas == 4
    ledger_txt = ledger_path.read_text(encoding="utf-8")
    assert '"estado": "omitido_tope_usd"' in ledger_txt
    assert '"estado": "parcial_tope_usd"' in ledger_txt


def test_miembros_son_estrictamente_solo_lectura(tmp_path: Path, monkeypatch):
    # 1. La configuracion rechaza cualquier miembro o sintetizador con solo_lectura=False.
    cfg_invalida = _config_consejo_seis_miembros()
    cfg_invalida["miembros"][0]["solo_lectura"] = False
    with pytest.raises(ValueError, match="solo_lectura"):
        consejo_investigacion._normalizar_config_consejo(cfg_invalida)

    # 2. El validador bloquea tools/functions/extra en invocaciones de miembros.
    with pytest.raises(ValueError, match="solo lectura"):
        consejo_investigacion._validar_invocacion_solo_lectura({"model": "x", "tools": [{"type": "function"}]})

    # 3. Verificacion de extremo a extremo pasando por guardrails_llm.llamar_llm_seguro (sin red ni disco).
    ruta_cfg = _escribir_config(tmp_path)
    modelos_test = {
        "gemini-helium-low": "agy",
        "gemini-helium-medium": "agy",
        "gemini-4-neon-high": "agy",
        "claude-sonnet-5-5-low": "agy-claude",
        "openai/gpt-5-nano": "openrouter",
        "@preset/ejecutor-cohere-fp8": "openrouter",
        "qwen/qwen4-35b-a3b": "openrouter",
        "mistralai/mistral-nemo": "openrouter",
    }
    monkeypatch.setattr(guardrails_llm, "MODELOS", modelos_test)
    monkeypatch.setattr(guardrails_llm, "MODELOS_PERMITIDOS", frozenset(modelos_test))
    monkeypatch.setattr(guardrails_llm, "_encontrar_binario_agy", lambda: "agy")
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test-dummy-no-network")

    comandos_agy: list[list[str]] = []
    payloads_openrouter: list[dict[str, Any]] = []
    lock = threading.Lock()

    def fake_subprocess_run(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        with lock:
            comandos_agy.append(list(cmd))
        prompt = cmd[-1].lower()
        if "generador de variantes" in prompt:
            out = json.dumps({"response": json.dumps({"variantes": ["v1", "v2", "v3"]})})
        elif "busca en google" in prompt:
            out = json.dumps(
                {
                    "response": json.dumps(
                        {"resultados": [{"url": "https://ref.example/ro", "titulo": "RO", "extracto": "E"}]}
                    )
                }
            )
        elif "sintetizador neutral" in prompt:
            out = json.dumps(
                {
                    "response": json.dumps(
                        {
                            "sintesis": "Sintesis solo lectura.",
                            "acuerdos": [],
                            "desacuerdos": [],
                            "afirmaciones_unicas": [],
                            "mejor_por_caso_de_uso": [],
                            "conclusiones_por_modelo": {},
                        }
                    )
                }
            )
        else:
            out = json.dumps(
                {
                    "response": json.dumps(
                        {
                            "criterios": ["ro"],
                            "hechos": [{"hecho": "Dato RO", "url": "https://ref.example/ro"}],
                            "conclusion": "OK RO",
                            "evidencia_insuficiente": False,
                        }
                    )
                }
            )
        return subprocess.CompletedProcess(cmd, 0, stdout=out, stderr="")

    class _FakeResp:
        def __init__(self, model: str) -> None:
            self.headers = {"x-request-id": "req-ro"}
            self._model = model

        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict[str, Any]:
            return {
                "model": self._model,
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "criterios": ["ro"],
                                    "hechos": [{"hecho": "Dato RO", "url": "https://ref.example/ro"}],
                                    "conclusion": "OK RO",
                                    "evidencia_insuficiente": False,
                                }
                            )
                        }
                    }
                ],
                "usage": {"cost": 0.001},
            }

    def fake_post(url: str, *, headers: dict[str, str], json: dict[str, Any], timeout: int) -> _FakeResp:
        with lock:
            payloads_openrouter.append(dict(json))
        return _FakeResp(str(json["model"]))

    monkeypatch.setattr(subprocess, "run", fake_subprocess_run)
    monkeypatch.setattr(guardrails_llm.requests, "post", fake_post)

    resultado = consejo_investigacion.ejecutar_consejo(
        "Verificar solo lectura extremo a extremo",
        motores_busqueda=("google_agy",),
        ruta_config=ruta_cfg,
        ruta_ledger=tmp_path / "ledger_ro.jsonl",
        dir_logs=tmp_path / "logs_ro",
    )

    assert resultado["estado"] == "completado"
    # Todas las llamadas agy y agy-claude llevan --mode plan, --sandbox y settings sin escritura ni comandos.
    assert len(comandos_agy) >= 4
    for cmd in comandos_agy:
        assert "--mode" in cmd and cmd[cmd.index("--mode") + 1] == "plan"
        assert "--sandbox" in cmd
        settings = json.loads(cmd[cmd.index("--settings") + 1])
        assert settings["permissions"]["allow"] == []
        assert "write_file(.)" in settings["permissions"]["deny"]
        assert "command(*)" in settings["permissions"]["deny"]

    # Todas las llamadas OpenRouter de los 4 miembros son chat puro sin tools/functions.
    assert len(payloads_openrouter) == 4
    for payload in payloads_openrouter:
        assert "tools" not in payload
        assert "tool_choice" not in payload
        assert "functions" not in payload
        assert "function_call" not in payload


def test_motor_busqueda_fallido_no_aborta_el_resto(tmp_path: Path):
    ruta_cfg = _escribir_config(tmp_path)
    cfg = consejo_investigacion.cargar_config_consejo(ruta_cfg)

    def fake_llm(messages: list[dict[str, str]], model: str, **kwargs: Any) -> dict[str, Any]:
        sys_txt = messages[0]["content"].lower()
        if "generador de variantes" in sys_txt:
            return {"content": json.dumps({"variantes": ["v1", "v2", "v3"]}), "usage": {}}
        if "busca en google" in sys_txt:
            return {
                "content": json.dumps(
                    {"resultados": [{"url": "https://ok.example/google", "titulo": "OK", "extracto": "E"}]}
                ),
                "usage": {},
            }
        if "extra" in kwargs and kwargs["extra"] and "plugins" in kwargs["extra"]:
            engine = kwargs["extra"]["plugins"][0]["engine"]
            if engine == "exa":
                raise RuntimeError("Fallo simulado de Exa")
            return {
                "content": "ok",
                "annotations": [
                    {
                        "type": "url_citation",
                        "url_citation": {"url": f"https://ok.example/{engine}", "title": engine, "content": "ok"},
                    }
                ],
                "usage": {"cost": 0.001},
            }
        if "miembro independiente" in sys_txt:
            return {
                "content": json.dumps(
                    {
                        "criterios": ["c1"],
                        "hechos": [{"hecho": "h1", "url": "https://ok.example/google"}],
                        "conclusion": "Misma conclusion",
                        "evidencia_insuficiente": False,
                    }
                ),
                "usage": {"cost": 0.0},
            }
        return {
            "content": json.dumps(
                {
                    "sintesis": "Sintesis ok",
                    "acuerdos": ["h1"],
                    "desacuerdos": [],
                    "afirmaciones_unicas": [],
                    "mejor_por_caso_de_uso": [],
                    "conclusiones_por_modelo": {},
                }
            ),
            "usage": {},
        }

    resultado = consejo_investigacion.ejecutar_consejo(
        "Pregunta con motor fallido",
        motores_busqueda=("google_agy", "openrouter_exa", "openrouter_parallel"),
        modelos_consejo=(cfg["miembros"][0],),
        modelo_sintetizador=cfg["sintetizador"]["modelo"],
        llamar_llm=fake_llm,
        ruta_ledger=tmp_path / "ledger.jsonl",
        dir_logs=tmp_path / "logs",
    )

    assert any(f["motor"] == "openrouter_exa" for f in resultado["motores_fallidos"])
    assert "google_agy" in resultado["motores_usados"]
    assert "openrouter_parallel" in resultado["motores_usados"]
    urls = {p["url"] for p in resultado["pool"]}
    assert "https://ok.example/google" in urls
    assert "https://ok.example/parallel" in urls


def test_salida_sin_consenso_incluye_mejor_por_caso_de_uso_y_privacidad_en_logs(tmp_path: Path):
    ruta_cfg = _escribir_config(tmp_path)
    cfg = consejo_investigacion.cargar_config_consejo(ruta_cfg)
    pregunta_privada = "Investigar antepasado Juan Perez Villanueva nacido en 1880 en Trujillo"

    def fake_llm(messages: list[dict[str, str]], model: str, **kwargs: Any) -> dict[str, Any]:
        sys_txt = messages[0]["content"].lower()
        if "generador de variantes" in sys_txt:
            return {"content": json.dumps({"variantes": ["v1", "v2", "v3"]}), "usage": {}}
        if "busca en google" in sys_txt:
            return {
                "content": json.dumps(
                    {
                        "resultados": [
                            {
                                "url": "https://archivo.example/acta-1880",
                                "titulo": "Acta 1880",
                                "extracto": "Registro de Juan Perez Villanueva",
                            }
                        ]
                    }
                ),
                "usage": {},
            }
        if "miembro independiente" in sys_txt:
            if model == "gemini-helium-low":
                return {
                    "content": json.dumps(
                        {
                            "criterios": ["cobertura documental"],
                            "hechos": [{"hecho": "Existe acta 1880", "url": "https://archivo.example/acta-1880"}],
                            "conclusion": "Usar archivo parroquial",
                            "evidencia_insuficiente": False,
                        }
                    ),
                    "usage": {},
                }
            return {
                "content": json.dumps(
                    {
                        "criterios": ["rapidez de consulta"],
                        "hechos": [{"hecho": "Existe acta 1880", "url": "https://archivo.example/acta-1880"}],
                        "conclusion": "Usar registro civil",
                        "evidencia_insuficiente": False,
                    }
                ),
                "usage": {"cost": 0.001},
            }
        raise RuntimeError("agy sintetizador no disponible")

    ledger_path = tmp_path / "ledger.jsonl"
    logs_dir = tmp_path / "consejo_logs"
    dos_miembros = (cfg["miembros"][0], cfg["miembros"][3])
    resultado = consejo_investigacion.ejecutar_consejo(
        pregunta_privada,
        motores_busqueda=("google_agy",),
        modelos_consejo=dos_miembros,
        modelo_sintetizador=cfg["sintetizador"]["modelo"],
        modelo_sintetizador_respaldo=cfg["sintetizador"]["respaldo"]["modelo"],
        llamar_llm=fake_llm,
        ruta_ledger=ledger_path,
        dir_logs=logs_dir,
    )

    assert resultado["desacuerdos"], "Debe registrar desacuerdo cuando no hay consenso"
    assert len(resultado["mejor_por_caso_de_uso"]) == 2
    assert "gemini-helium-low" in resultado["conclusiones_por_modelo"]
    assert "@preset/ejecutor-cohere-fp8" in resultado["conclusiones_por_modelo"]

    texto_ledger = ledger_path.read_text(encoding="utf-8")
    assert "Juan Perez" not in texto_ledger
    assert "Trujillo" not in texto_ledger
    assert "archivo.example" not in texto_ledger
    assert '"rol": "investigador-ia"' in texto_ledger
    assert '"modo": "consejo"' in texto_ledger

    meta_files = list(logs_dir.glob("*.meta.json"))
    assert len(meta_files) == 1
    texto_meta = meta_files[0].read_text(encoding="utf-8")
    assert "Juan Perez" not in texto_meta
    assert "Trujillo" not in texto_meta
    assert "archivo.example" not in texto_meta
    assert "parroquial" not in texto_meta


def test_flujo_delegacion_delgada_y_buzon_opt_in_consejo(tmp_path: Path, monkeypatch):
    invocado = {}

    def fake_consejo(pregunta: str, **kwargs: Any) -> dict[str, Any]:
        invocado["pregunta"] = pregunta
        invocado["kwargs"] = kwargs
        return {"consulta_id": "abc123", "estado": "completado", "costo_usd": 0.002, "sintesis": "OK"}

    monkeypatch.setattr(consejo_investigacion, "ejecutar_consejo", fake_consejo)
    res = flujo.ejecutar_consejo("pregunta test", tope_usd=0.08)
    assert res["estado"] == "completado"
    assert invocado["pregunta"] == "pregunta test"
    assert invocado["kwargs"]["tope_usd"] == 0.08

    monkeypatch.setenv("ECOSISTEMA_DB_BUZON", str(tmp_path / "cola.db"))
    orden_off = buzon_cola.encolar("telegram", "/consejo cual es el mejor motor?", update_id=101)["orden"]
    cfg_off = buzon_ordenes.cargar_config(tmp_path / "no_existe.json")
    assert cfg_off["consejo_activo"] is False
    cerrada_off = buzon_ordenes._procesar_orden(orden_off, config=cfg_off, ejecutar_consejo=fake_consejo)
    assert cerrada_off["estado"] == buzon_cola.BLOQUEADA
    assert cerrada_off["detalle"] == buzon_ordenes.DETALLE_CONSEJO_DESACTIVADO

    orden_on = buzon_cola.encolar("telegram", "/consejo cual es el mejor motor?", update_id=102)["orden"]
    cfg_on = {**cfg_off, "consejo_activo": True}
    cerrada_on = buzon_ordenes._procesar_orden(orden_on, config=cfg_on, ejecutar_consejo=fake_consejo)
    assert cerrada_on["estado"] == buzon_cola.CERRADA
    assert cerrada_on["detalle"] == "consejo:completado"
    assert cerrada_on["costo_usd"] == pytest.approx(0.002)


def test_cli_imprime_json_por_stdout(monkeypatch, capsys):
    monkeypatch.setattr(
        consejo_investigacion,
        "ejecutar_consejo",
        lambda pregunta, tope_usd=None, ruta_config=None: {
            "consulta_id": "cli001",
            "estado": "completado",
            "costo_usd": 0.0,
            "sintesis": f"OK: {pregunta}",
        },
    )
    rc = consejo_investigacion._main(["Pregunta CLI"])
    assert rc == 0
    salida = json.loads(capsys.readouterr().out)
    assert salida["consulta_id"] == "cli001"
    assert salida["sintesis"] == "OK: Pregunta CLI"


def test_config_real_consejo_y_guardrails_aceptan_preset_deepseek(monkeypatch):
    cfg = consejo_investigacion.cargar_config_consejo()
    por_familia = {m["familia"]: m for m in cfg["miembros"]}

    assert por_familia["deepseek"]["empresa"] == "DeepSeek"
    assert por_familia["deepseek"]["modelo"] == "@preset/ejecutor-cohere-fp8"
    assert por_familia["deepseek"]["motor"] == "openrouter"
    assert [m["modelo"] for m in cfg["miembros"]] == [
        "gemini-helium-low",
        "claude-sonnet-5-5-low",
        "openai/gpt-5-nano",
        "@preset/ejecutor-cohere-fp8",
        "qwen/qwen4-35b-a3b",
        "mistralai/mistral-nemo",
    ]
    assert cfg["sintetizador"]["modelo"] == "gemini-helium-medium"
    assert cfg["sintetizador"]["respaldo"]["modelo"] == "gemini-4-neon-high"
    assert cfg["tope_usd"] == pytest.approx(0.10)

    # Todos los modelos del JSON real figuran en la allowlist real con proveedor compatible.
    for miembro in cfg["miembros"]:
        modelo = miembro["modelo"]
        guardrails_llm.exigir_modelo_permitido(modelo)
        assert guardrails_llm.MODELOS[modelo] == miembro["motor"]
    guardrails_llm.exigir_modelo_permitido(cfg["sintetizador"]["modelo"])
    guardrails_llm.exigir_modelo_permitido(cfg["sintetizador"]["respaldo"]["modelo"])

    # Verificar que guardrails_llm.llamar_llm_seguro envia el slug @preset/... a OpenRouter (sin red).
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test-preset-no-network")
    capturado: dict[str, Any] = {}

    class _RespPreset:
        def __init__(self) -> None:
            self.headers = {"x-request-id": "req-preset-1"}

        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict[str, Any]:
            return {
                "model": "deepseek/deepseek-v4.1-flash-1017",
                "choices": [{"message": {"content": "ok preset"}}],
                "usage": {"cost": 0.0005},
            }

    def fake_post(url: str, *, headers: dict[str, str], json: dict[str, Any], timeout: int) -> _RespPreset:
        capturado["url"] = url
        capturado["payload"] = dict(json)
        return _RespPreset()

    monkeypatch.setattr(guardrails_llm.requests, "post", fake_post)
    resp = guardrails_llm.llamar_llm_seguro(
        [{"role": "user", "content": "ping"}],
        model="@preset/ejecutor-cohere-fp8",
        timeout=10,
    )
    assert capturado["url"] == guardrails_llm.OPENROUTER_BASE_URL
    assert capturado["payload"]["model"] == "@preset/ejecutor-cohere-fp8"
    assert resp["content"] == "ok preset"
    assert resp["provider"] == "openrouter"
    assert resp["modelo_solicitado"] == "@preset/ejecutor-cohere-fp8"
    assert resp["modelo"] == "deepseek/deepseek-v4.1-flash-1017"


def test_guardrails_llm_conserva_finish_reason_reasoning_y_envia_param_reasoning(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test-reasoning")
    capturado: dict[str, Any] = {}

    class _Resp:
        def __init__(self) -> None:
            self.headers = {"x-request-id": "req-r1"}

        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict[str, Any]:
            return {
                "model": "openai/gpt-5-nano",
                "choices": [
                    {
                        "finish_reason": "length",
                        "message": {
                            "content": "",
                            "reasoning": "Paso 1: analizar",
                            "reasoning_details": [{"type": "reasoning.text", "text": "Detalle"}],
                        },
                    }
                ],
                "usage": {
                    "prompt_tokens": 120,
                    "completion_tokens": 50,
                    "completion_tokens_details": {"reasoning_tokens": 45},
                    "cost": 0.0004,
                },
            }

    def fake_post(url: str, *, headers: dict[str, str], json: dict[str, Any], timeout: int) -> _Resp:
        capturado["payload"] = dict(json)
        return _Resp()

    monkeypatch.setattr(guardrails_llm.requests, "post", fake_post)
    resp = guardrails_llm.llamar_llm_seguro(
        [{"role": "user", "content": "hola"}],
        model="openai/gpt-5-nano",
        timeout=10,
        max_tokens=3000,
        reasoning={"effort": "minimal"},
    )
    assert capturado["payload"]["max_tokens"] == 3000
    assert capturado["payload"]["reasoning"] == {"effort": "minimal"}
    assert "provider" not in capturado["payload"]
    assert resp["finish_reason"] == "length"
    assert resp["reasoning"] == "Paso 1: analizar"
    assert resp["reasoning_details"] == [{"type": "reasoning.text", "text": "Detalle"}]
    assert resp["content"] == ""


def test_extraccion_json_robusta_y_rechazo_truncado_con_objeto_interno():
    urls = {"https://ref.example/1"}

    # 1. Cercas markdown + texto antes/despues + bloque <think>
    resp_cercas = {
        "content": (
            "<think>Voy a evaluar {\"hecho\": \"falso\"}</think>\n"
            "Aqui esta la respuesta:\n```json\n"
            '{"criterios": ["costo"], "hechos": [{"hecho": "Dato real", "url": "https://ref.example/1"}], '
            '"conclusion": "Conclusion valida", "evidencia_insuficiente": false}\n```\nGracias.'
        ),
        "finish_reason": "stop",
    }
    ok, motivo = consejo_investigacion._evaluar_respuesta_consejero("m1", "f1", resp_cercas, urls)
    assert motivo is None
    assert ok is not None
    assert ok["conclusion"] == "Conclusion valida"
    assert ok["hechos"][0]["en_pool"] is True

    # 2. Lista de partes de contenido
    resp_partes = {
        "content": [
            {"type": "reasoning", "text": "no usar"},
            {
                "type": "text",
                "text": json.dumps(
                    {
                        "criterios": ["c"],
                        "hechos": [{"hecho": "H", "url": "https://ref.example/1"}],
                        "conclusion": "OK partes",
                        "evidencia_insuficiente": False,
                    }
                ),
            },
        ],
        "finish_reason": "stop",
    }
    ok_p, motivo_p = consejo_investigacion._evaluar_respuesta_consejero("m1", "f1", resp_partes, urls)
    assert motivo_p is None and ok_p is not None and ok_p["conclusion"] == "OK partes"

    # 3. JSON externo truncado NO debe aceptarse usando un objeto interno valido
    resp_trunc = {
        "content": (
            '{"criterios": ["c1"], "hechos": ['
            '{"hecho": "Hecho interno completo", "url": "https://ref.example/1"}, '
            '{"hecho": "cortado a mitad'
        ),
        "finish_reason": "length",
    }
    ok_t, motivo_t = consejo_investigacion._evaluar_respuesta_consejero("m1", "f1", resp_trunc, urls)
    assert ok_t is None
    assert motivo_t == "respuesta_truncada"

    # 4. Recuperacion desde reasoning SOLO si hay JSON completo y valido
    resp_rec = {
        "content": "",
        "reasoning": (
            "Analizando el pool... JSON final: "
            '{"criterios": ["c1"], "hechos": [{"hecho": "Dato R", "url": "https://ref.example/1"}], '
            '"conclusion": "Recuperada", "evidencia_insuficiente": false}'
        ),
        "finish_reason": "stop",
    }
    ok_r, motivo_r = consejo_investigacion._evaluar_respuesta_consejero("m1", "f1", resp_rec, urls)
    assert motivo_r is None and ok_r is not None
    assert ok_r["conclusion"] == "Recuperada"
    assert ok_r["recuperado_de_reasoning"] is True

    # 5. Texto arbitrario en reasoning NUNCA se acepta como respuesta valida
    resp_rec_bad = {
        "content": "",
        "reasoning": "Solo pensando en voz alta sin emitir ningun JSON estructurado.",
        "finish_reason": "length",
    }
    ok_rb, motivo_rb = consejo_investigacion._evaluar_respuesta_consejero("m1", "f1", resp_rec_bad, urls)
    assert ok_rb is None
    assert motivo_rb == "respuesta_truncada"

    # 6. JSON valido pero sin estructura minima (sin conclusion ni hechos) -> invalido
    resp_vacio_struct = {"content": '{"criterios": ["solo_criterio"], "hechos": [], "conclusion": ""}', "finish_reason": "stop"}
    ok_vs, motivo_vs = consejo_investigacion._evaluar_respuesta_consejero("m1", "f1", resp_vacio_struct, urls)
    assert ok_vs is None
    assert motivo_vs == "json_invalido"


def test_fallos_miembros_reintento_ledger_y_mencion_en_sintesis(tmp_path: Path):
    ruta_cfg = _escribir_config(tmp_path)
    intentos_por_modelo: dict[str, int] = {}
    kwargs_por_modelo: dict[str, list[dict[str, Any]]] = {}
    prompts_por_modelo: dict[str, list[str]] = {}
    lock = threading.Lock()

    def fake_llm(messages: list[dict[str, str]], model: str, **kwargs: Any) -> dict[str, Any]:
        sys_txt = messages[0]["content"].lower()
        if "generador de variantes" in sys_txt:
            return {"content": json.dumps({"variantes": ["v1", "v2", "v3"]}), "usage": {}}
        if "busca en google" in sys_txt:
            return {
                "content": json.dumps(
                    {"resultados": [{"url": "https://ref.example/f1", "titulo": "F1", "extracto": "E" * 350}]}
                ),
                "usage": {},
            }
        if "miembro independiente" in sys_txt or "pool compacto" in messages[-1]["content"].lower():
            with lock:
                intentos_por_modelo[model] = intentos_por_modelo.get(model, 0) + 1
                n = intentos_por_modelo[model]
                kwargs_por_modelo.setdefault(model, []).append(dict(kwargs))
                prompts_por_modelo.setdefault(model, []).append(messages[-1]["content"])

            if model == "gemini-helium-low":
                return {
                    "content": json.dumps(
                        {
                            "criterios": ["c"],
                            "hechos": [{"hecho": "Dato G", "url": "https://ref.example/f1"}],
                            "conclusion": "OK Gemini",
                            "evidencia_insuficiente": False,
                        }
                    ),
                    "finish_reason": "stop",
                    "usage": {},
                }
            if model == "claude-sonnet-5-5-low":
                return {
                    "content": json.dumps(
                        {
                            "criterios": ["c"],
                            "hechos": [{"hecho": "Dato C", "url": "https://ref.example/f1"}],
                            "conclusion": "OK Claude",
                            "evidencia_insuficiente": False,
                        }
                    ),
                    "finish_reason": "stop",
                    "usage": {},
                }
            if model == "openai/gpt-5-nano":
                # Falla intento 1 (vacio), se recupera en intento 2!
                if n == 1:
                    return {
                        "content": "",
                        "finish_reason": "stop",
                        "usage": {
                            "prompt_tokens": 500,
                            "completion_tokens": 200,
                            "completion_tokens_details": {"reasoning_tokens": 200},
                            "cost": 0.001,
                        },
                    }
                return {
                    "content": json.dumps(
                        {
                            "criterios": ["c"],
                            "hechos": [{"hecho": "Dato OpenAI", "url": "https://ref.example/f1"}],
                            "conclusion": "Recuperado en reintento",
                            "evidencia_insuficiente": False,
                        }
                    ),
                    "finish_reason": "stop",
                    "usage": {"prompt_tokens": 250, "completion_tokens": 100, "cost": 0.0008},
                }
            if model == "@preset/ejecutor-cohere-fp8":
                # Ambos intentos vacios -> falla con respuesta_vacia
                return {
                    "content": "",
                    "finish_reason": "stop",
                    "usage": {"prompt_tokens": 400, "completion_tokens": 0, "cost": 0.0005},
                }
            if model == "qwen/qwen4-35b-a3b":
                # Ambos intentos JSON invalido -> falla con json_invalido
                return {
                    "content": "No puedo devolver JSON hoy.",
                    "finish_reason": "stop",
                    "usage": {"prompt_tokens": 400, "completion_tokens": 20, "cost": 0.0005},
                }
            if model == "mistralai/mistral-nemo":
                # Ambos intentos truncados -> falla con respuesta_truncada
                return {
                    "content": '{"criterios": ["c"], "hechos": [{"hecho": "parcial", "url": "https://ref.example/f1"}, {"hecho": "cortado',
                    "finish_reason": "length",
                    "usage": {"prompt_tokens": 400, "completion_tokens": 3000, "cost": 0.0006},
                }
        if "sintetizador neutral" in sys_txt:
            # Sintetizador que omite mencionar fallidos para probar el refuerzo automatico.
            payload_user = json.loads(messages[-1]["content"])
            modelos_entregados = [r["modelo"] for r in payload_user["respuestas_consejo"]]
            # Los fallidos NO deben entregarse como respuestas validas.
            assert "@preset/ejecutor-cohere-fp8" not in modelos_entregados
            assert "qwen/qwen4-35b-a3b" not in modelos_entregados
            assert "mistralai/mistral-nemo" not in modelos_entregados
            assert "openai/gpt-5-nano" in modelos_entregados
            return {
                "content": json.dumps(
                    {
                        "sintesis": "Sintesis base sin mencionar fallidos.",
                        "acuerdos": ["Dato compartido"],
                        "desacuerdos": [],
                        "afirmaciones_unicas": [],
                        "mejor_por_caso_de_uso": [],
                        "conclusiones_por_modelo": {},
                    }
                ),
                "usage": {},
            }
        raise AssertionError(f"Prompt inesperado: {model}")

    ledger_path = tmp_path / "ledger_fallos.jsonl"
    res = consejo_investigacion.ejecutar_consejo(
        "Evaluar manejo de fallos y reintentos",
        motores_busqueda=("google_agy",),
        ruta_config=ruta_cfg,
        llamar_llm=fake_llm,
        ruta_ledger=ledger_path,
        dir_logs=tmp_path / "logs",
    )

    # Verificar parametros de reasoning y max_tokens por modelo
    assert kwargs_por_modelo["openai/gpt-5-nano"][0]["reasoning"] == {"effort": "minimal"}
    assert kwargs_por_modelo["openai/gpt-5-nano"][1]["reasoning"] == {"effort": "minimal"}
    assert kwargs_por_modelo["openai/gpt-5-nano"][0]["max_tokens"] == 3000
    assert kwargs_por_modelo["openai/gpt-5-nano"][1]["max_tokens"] == 5000
    assert "POOL COMPACTO" in prompts_por_modelo["openai/gpt-5-nano"][1]
    assert kwargs_por_modelo["@preset/ejecutor-cohere-fp8"][0]["reasoning"] == {"effort": "none"}
    assert kwargs_por_modelo["@preset/ejecutor-cohere-fp8"][1]["reasoning"] == {"effort": "none"}
    assert kwargs_por_modelo["qwen/qwen4-35b-a3b"][0]["reasoning"] == {"effort": "none"}
    assert kwargs_por_modelo["qwen/qwen4-35b-a3b"][1]["reasoning"] == {"effort": "none"}
    assert "reasoning" not in kwargs_por_modelo["mistralai/mistral-nemo"][0]
    for mods in kwargs_por_modelo.values():
        for kw in mods:
            assert "extra" not in kw
            assert "response_format" not in kw

    # Reintento: maximo 2 intentos (1 inicial + 1 reintento)
    assert intentos_por_modelo["openai/gpt-5-nano"] == 2
    assert intentos_por_modelo["@preset/ejecutor-cohere-fp8"] == 2
    assert intentos_por_modelo["qwen/qwen4-35b-a3b"] == 2
    assert intentos_por_modelo["mistralai/mistral-nemo"] == 2

    # Clasificacion ok vs fallidos
    assert "openai/gpt-5-nano" in res["modelos_consejo_ok"]
    assert "@preset/ejecutor-cohere-fp8" not in res["modelos_consejo_ok"]
    assert "qwen/qwen4-35b-a3b" not in res["modelos_consejo_ok"]
    assert "mistralai/mistral-nemo" not in res["modelos_consejo_ok"]

    fallidos_map = {f["modelo"]: f["motivo"] for f in res["modelos_fallidos"]}
    assert fallidos_map["@preset/ejecutor-cohere-fp8"] == "respuesta_vacia"
    assert fallidos_map["qwen/qwen4-35b-a3b"] == "json_invalido"
    assert fallidos_map["mistralai/mistral-nemo"] == "respuesta_truncada"

    # Sintesis menciona todos los fallidos y su motivo; estado coherente = parcial
    assert res["estado"] == "parcial"
    assert res["motivo"] == "miembros_fallidos"
    for mod, mot in fallidos_map.items():
        assert mod in res["sintesis"]
        assert mot in res["sintesis"]

    # Ledger registra resultado=invalido, motivo y diagnostico sin prompts ni respuestas
    lineas_ledger = [json.loads(line) for line in ledger_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    invalidos = [ev for ev in lineas_ledger if ev.get("resultado") == "invalido"]
    assert len(invalidos) >= 7  # 1 de gpt-5-nano + 2*3 de los 3 fallidos
    ev_gpt_inv = next(ev for ev in invalidos if ev.get("modelo") == "openai/gpt-5-nano")
    assert ev_gpt_inv["prompt_tokens"] == 500
    assert ev_gpt_inv["completion_tokens"] == 200
    assert ev_gpt_inv["reasoning_tokens"] == 200
    assert ev_gpt_inv["finish_reason"] == "stop"
    ledger_raw = ledger_path.read_text(encoding="utf-8")
    assert "No puedo devolver JSON hoy" not in ledger_raw
    assert "Recuperado en reintento" not in ledger_raw


def test_falta_de_presupuesto_impide_reintento_y_no_cobra_doble_tras_excepcion(tmp_path: Path):
    ruta_cfg = _escribir_config(tmp_path)
    cfg = consejo_investigacion.cargar_config_consejo(ruta_cfg)
    miembro_or = dict(cfg["miembros"][2])  # openai/gpt-5-nano
    miembro_or["costo_estimado"] = 0.005

    llamadas = 0

    def fake_llm(messages: list[dict[str, str]], model: str, **kwargs: Any) -> dict[str, Any]:
        nonlocal llamadas
        sys_txt = messages[0]["content"].lower()
        if "generador de variantes" in sys_txt:
            return {"content": json.dumps({"variantes": ["v1"]}), "usage": {}}
        if "busca en google" in sys_txt:
            return {"content": json.dumps({"resultados": [{"url": "https://a.test/1", "titulo": "A", "extracto": "E"}]}), "usage": {}}
        if "miembro independiente" in sys_txt or "pool compacto" in messages[-1]["content"].lower():
            llamadas += 1
            return {"content": "", "finish_reason": "stop", "usage": {"cost": 0.005}}
        raise RuntimeError("no sintetizador")

    # Tope de 0.006 alcanza para intento 1 (0.005) pero NO para intento 2 (0.005).
    ledger_path = tmp_path / "ledger_sin_presup.jsonl"
    res = consejo_investigacion.ejecutar_consejo(
        "Pregunta con presupuesto justo",
        tope_usd=0.006,
        motores_busqueda=("google_agy",),
        modelos_consejo=(miembro_or,),
        modelo_sintetizador=cfg["sintetizador"]["modelo"],
        llamar_llm=fake_llm,
        ruta_ledger=ledger_path,
        dir_logs=tmp_path / "logs",
    )
    assert llamadas == 1, "No debe reintentar si no hay presupuesto"
    assert res["costo_usd"] == pytest.approx(0.005)
    assert res["modelos_fallidos"][0]["modelo"] == "openai/gpt-5-nano"
    assert "sin_presupuesto_reintento" in ledger_path.read_text(encoding="utf-8")

    # Verificar que una excepcion ocurrida DESPUES de confirmar costo no cancela ni cobra doble.
    presupuesto = consejo_buscador.ControlPresupuesto(tope_usd=0.10)
    eventos: list[dict[str, Any]] = []

    def registrar_que_falla(ev: dict[str, Any]) -> None:
        eventos.append(ev)
        if ev.get("estado") == "completado":
            raise OSError("fallo de disco al escribir ledger")

    respuestas, fallidos, _ = consejo_investigacion._ejecutar_consejo_paralelo(
        "Pregunta",
        [{"url": "https://a.test/1", "titulo": "A", "extracto": "E", "motores": ["google_agy"]}],
        modelos_consejo=(miembro_or,),
        presupuesto=presupuesto,
        llamar_llm=lambda msgs, **kw: {
            "content": json.dumps({"criterios": ["c"], "hechos": [], "conclusion": "OK", "evidencia_insuficiente": False}),
            "usage": {"cost": 0.002},
        },
        registrar_ledger=registrar_que_falla,
    )
    assert respuestas == []
    assert len(fallidos) == 1
    assert presupuesto.gastado_usd == pytest.approx(0.002)
    assert presupuesto.reservado_usd == pytest.approx(0.0)
    assert presupuesto.llamadas_pagadas == 1


def test_reutilizar_pool_sin_busquedas_seleccion_miembros_y_reusar_agy(tmp_path: Path):
    ruta_cfg = _escribir_config(tmp_path)
    logs_dir = tmp_path / "logs_consejo"
    logs_dir.mkdir(parents=True)

    # Simular consulta_real.json (como 15cfad9974b7: solo pool + conclusiones_por_modelo, sin respuestas_consejo)
    archivo_original = logs_dir / "consulta_real.json"
    datos_orig = {
        "consulta_id": "15cfad9974b7",
        "variantes": ["v1", "v2", "v3"],
        "motores_usados": ["google_agy", "openrouter_parallel"],
        "pool": [
            {"url": "https://ref.example/p1", "titulo": "P1", "extracto": "Evidencia P1", "motores": ["google_agy"]},
        ],
        "conclusiones_por_modelo": {
            "gemini-helium-low": {"conclusion": "Conclusion previa Gemini", "evidencia_insuficiente": False},
            "claude-sonnet-5-5-low": {"conclusion": "Conclusion previa Claude", "evidencia_insuficiente": False},
            "openai/gpt-5-nano": {"conclusion": "Sin salida (respuesta vacia y formato invalido).", "evidencia_insuficiente": True},
        },
    }
    contenido_orig = json.dumps(datos_orig, ensure_ascii=False, indent=2)
    archivo_original.write_text(contenido_orig, encoding="utf-8")

    # Validacion de consulta_id contra path traversal y no existente
    with pytest.raises(ValueError):
        consejo_investigacion.cargar_pool_guardado("../secreto", dir_logs=logs_dir)
    with pytest.raises(FileNotFoundError):
        consejo_investigacion.cargar_pool_guardado("no_existe_999", dir_logs=logs_dir)

    invocados: list[str] = []

    def fake_llm(messages: list[dict[str, str]], model: str, **kwargs: Any) -> dict[str, Any]:
        sys_txt = messages[0]["content"].lower()
        assert "generador de variantes" not in sys_txt, "No debe generar variantes al reusar pool"
        assert "busca en google" not in sys_txt, "No debe buscar en Google al reusar pool"
        assert "extra" not in kwargs, "No debe ejecutar busquedas OpenRouter al reusar pool"
        invocados.append(model)
        if "sintetizador neutral" in sys_txt:
            payload = json.loads(messages[-1]["content"])
            modelos_en_sint = {r["modelo"] for r in payload["respuestas_consejo"]}
            assert "gemini-helium-low" in modelos_en_sint
            assert "claude-sonnet-5-5-low" in modelos_en_sint
            assert "openai/gpt-5-nano" in modelos_en_sint
            return {
                "content": json.dumps(
                    {
                        "sintesis": "Sintesis combinada con agy reutilizado + 4 OpenRouter.",
                        "acuerdos": ["Evidencia P1"],
                        "desacuerdos": [],
                        "afirmaciones_unicas": [],
                        "mejor_por_caso_de_uso": [],
                        "conclusiones_por_modelo": {},
                    }
                ),
                "usage": {},
            }
        return {
            "content": json.dumps(
                {
                    "criterios": ["c"],
                    "hechos": [{"hecho": f"Hecho {model}", "url": "https://ref.example/p1"}],
                    "conclusion": f"Conclusion nueva {model}",
                    "evidencia_insuficiente": False,
                }
            ),
            "finish_reason": "stop",
            "usage": {"cost": 0.001},
        }

    res = consejo_investigacion.ejecutar_consejo(
        "Pregunta sobre el pool guardado",
        reusar_pool="15cfad9974b7",
        miembros_seleccion="openrouter",
        reusar_respuestas_agy=True,
        ruta_config=ruta_cfg,
        llamar_llm=fake_llm,
        ruta_ledger=tmp_path / "ledger_reuso.jsonl",
        dir_logs=logs_dir,
    )

    # Se ejecutaron SOLO los 4 OpenRouter + el sintetizador agy (gemini y claude se reutilizaron!)
    assert set(invocados) == {
        "openai/gpt-5-nano",
        "@preset/ejecutor-cohere-fp8",
        "qwen/qwen4-35b-a3b",
        "mistralai/mistral-nemo",
        "gemini-helium-medium",
    }
    assert res["consulta_id"] != "15cfad9974b7"
    assert res["pool_reutilizado"] is True
    assert res["pool_origen_consulta_id"] == "15cfad9974b7"
    assert set(res["modelos_reutilizados_agy"]) == {"gemini-helium-low", "claude-sonnet-5-5-low"}
    assert len(res["modelos_consejo_ok"]) == 6
    # El archivo original no fue sobrescrito
    assert archivo_original.read_text(encoding="utf-8") == contenido_orig


def test_busqueda_solo_annotations_parallel_mode_y_presupuesto_002():
    llamadas_or: list[dict[str, Any]] = []
    llamadas_google: list[str] = []

    def fake_llm(messages: list[dict[str, str]], model: str, **kwargs: Any) -> dict[str, Any]:
        sys_txt = messages[0]["content"].lower()
        if "generador de variantes" in sys_txt:
            return {"content": json.dumps({"variantes": ["v1", "v2", "v3"]}), "usage": {}}
        if "busca en google" in sys_txt:
            llamadas_google.append(messages[-1]["content"])
            return {
                "content": json.dumps(
                    {"resultados": [{"url": "https://google.example/1", "titulo": "G", "extracto": "E"}]}
                ),
                "usage": {},
            }
        # Llamada OpenRouter web plugin
        llamadas_or.append({"model": model, "kwargs": dict(kwargs), "messages": messages})
        engine = kwargs["extra"]["plugins"][0]["engine"]
        return {
            # Texto con URL inventada que DEBE ignorarse en OpenRouter (solo annotations!)
            "content": "OK https://inventada-en-texto.example/no-usar",
            "annotations": [
                {
                    "type": "url_citation",
                    "url_citation": {
                        "url": f"https://ann.example/{engine}",
                        "title": f"Ann {engine}",
                        "content": f"Extracto {engine}",
                    },
                }
            ],
            "usage": {"cost": consejo_buscador.COSTO_BUSQUEDA_ESTIMADO[f"openrouter_{engine}"] + 0.00005},
        }

    presupuesto = consejo_buscador.ControlPresupuesto(tope_usd=0.10)
    res = consejo_buscador.ejecutar_busqueda(
        "Pregunta sobre costos de busqueda",
        presupuesto=presupuesto,
        motores=consejo_buscador.MOTORES_BUSQUEDA_DEFECTO,
        llamar_llm=fake_llm,
        presupuesto_busqueda_usd=0.02,
    )

    # Default 3 variantes; google_agy corre en las 3
    assert len(res["variantes"]) == 3
    assert len(llamadas_google) == 3

    # Distribucion bajo US$0.02: Parallel en las 3, Perplexity en 1, Exa en 1 -> 5 llamadas OR <= $0.02
    motores_or = [c["kwargs"]["extra"]["plugins"][0]["engine"] for c in llamadas_or]
    assert motores_or.count("parallel") == 3
    assert motores_or.count("perplexity") == 1
    assert motores_or.count("exa") == 1
    assert res["costo_busqueda_usd"] <= 0.02

    # Verificar modelo barato mistral-nemo, max_tokens minimo, mode="turbo", max_results=5, search_context_size="low"
    for call in llamadas_or:
        assert call["model"] == "mistralai/mistral-nemo"
        assert call["kwargs"]["max_tokens"] == 16
        assert call["messages"][0]["content"] == "Responde solo OK."
        plugin = call["kwargs"]["extra"]["plugins"][0]
        assert plugin["max_results"] == 5
        assert call["kwargs"]["extra"]["web_search_options"] == {"search_context_size": "low"}
        if plugin["engine"] == "parallel":
            assert plugin.get("mode") == "turbo"
            assert "search_mode" not in plugin

    # Solo URLs de annotations en OpenRouter (URL del texto ignorada!)
    urls_pool = {item["url"] for item in res["pool"]}
    assert "https://inventada-en-texto.example/no-usar" not in urls_pool
    assert "https://ann.example/parallel" in urls_pool
    assert "https://ann.example/perplexity" in urls_pool
    assert "https://ann.example/exa" in urls_pool
    assert "https://google.example/1" in urls_pool


def test_cli_salida_utf8_sin_bom_y_variantes_configurables(tmp_path: Path, monkeypatch):
    capturado: dict[str, Any] = {}

    def fake_ejecutar(pregunta: str, **kwargs: Any) -> dict[str, Any]:
        capturado["pregunta"] = pregunta
        capturado["kwargs"] = kwargs
        return {
            "consulta_id": "cli_out_1",
            "estado": "completado",
            "costo_usd": 0.001,
            "sintesis": "Síntesis con acentos y ñ",
        }

    monkeypatch.setattr(consejo_investigacion, "ejecutar_consejo", fake_ejecutar)
    ruta_salida = tmp_path / "out" / "resultado.json"
    rc = consejo_investigacion._main(
        [
            "Pregunta con flags",
            "--variantes",
            "2",
            "--presupuesto-busqueda",
            "0.015",
            "--reusar-pool",
            "15cfad9974b7",
            "--miembros",
            "openrouter",
            "--reusar-respuestas-agy",
            "--salida",
            str(ruta_salida),
        ]
    )
    assert rc == 0
    assert capturado["kwargs"]["num_variantes"] == 2
    assert capturado["kwargs"]["presupuesto_busqueda_usd"] == pytest.approx(0.015)
    assert capturado["kwargs"]["reusar_pool"] == "15cfad9974b7"
    assert capturado["kwargs"]["miembros_seleccion"] == "openrouter"
    assert capturado["kwargs"]["reusar_respuestas_agy"] is True

    raw_bytes = ruta_salida.read_bytes()
    assert not raw_bytes.startswith(b"\xef\xbb\xbf"), "El archivo de salida no debe tener BOM"
    cargado = json.loads(raw_bytes.decode("utf-8"))
    assert cargado["sintesis"] == "Síntesis con acentos y ñ"


def test_sintesis_limita_comando_agy_bajo_28000_con_muchas_respuestas_largas():
    pool = [
        {
            "url": f"https://vertexaisearch.cloud.google.com/grounding-api-redirect/AUZIYQ{i:02d}" + ("X" * 180),
            "titulo": f"Fuente {i}",
            "extracto": "Extracto largo " * 20,
            "motores": ["google_agy"],
        }
        for i in range(1, 26)
    ]
    respuestas_largas = [
        {
            "modelo": f"modelo-{m}",
            "familia": f"fam-{m}",
            "criterios": [f"Criterio extenso {m}-{c} " + ("detalle " * 12) for c in range(5)],
            "hechos": [
                {
                    "hecho": f"Hecho largo {m}-{h}: " + ("evidencia tecnica verificada " * 16),
                    "url": pool[(m + h) % len(pool)]["url"],
                    "en_pool": True,
                }
                for h in range(10)
            ],
            "conclusion": f"Conclusion clave del miembro modelo-{m} sobre la comparativa.",
            "evidencia_insuficiente": False,
            "formato_valido": True,
            "costo_usd": 0.001,
        }
        for m in range(6)
    ]
    fallidos = [
        {"modelo": "mistralai/mistral-nemo", "motor": "openrouter", "motivo": "json_invalido"}
    ]
    omitidos = [
        {"modelo": "claude-sonnet-5-5-low", "motor": "agy-claude", "motivo": "cuota_agotada_agy-claude"}
    ]

    binario_largo = r"C:\Users\usuario.ejemplo\AppData\Local\Programs\Antigravity\bin\agy.exe"
    mensajes = consejo_investigacion._preparar_mensajes_sintetizador(
        "Comparar herramientas de observabilidad LLM con evidencia del pool",
        pool,
        respuestas_largas,
        modelo_primario="gemini-helium-medium",
        modelo_respaldo="gemini-4-neon-high",
        modelos_omitidos=omitidos,
        modelos_fallidos=fallidos,
        timeout=90,
        binario_ref=binario_largo,
    )

    for modelo_sint in ("gemini-helium-medium", "gemini-4-neon-high"):
        prompt_agy = guardrails_llm._formatear_messages_para_agy(mensajes)
        cmd = guardrails_llm._construir_comando_agy_solo_lectura(
            binario_largo, modelo_sint, prompt_agy, 90
        )
        largo_cmd = len(subprocess.list2cmdline(cmd))
        assert largo_cmd <= consejo_investigacion.MAX_CMD_AGY_CHARS

    payload = json.loads(mensajes[1]["content"])
    assert "pool_urls" not in payload
    assert payload["pool_total"] == 25
    assert payload["modelos_fallidos"] == fallidos
    assert payload["modelos_omitidos"] == omitidos

    # Todos los miembros y sus conclusiones se conservan, con recorte equilibrado de hechos.
    assert len(payload["respuestas_consejo"]) == 6
    conteos_hechos = []
    for m, item in enumerate(payload["respuestas_consejo"]):
        assert item["modelo"] == f"modelo-{m}"
        assert f"Conclusion clave del miembro modelo-{m}" in item["conclusion"]
        conteos_hechos.append(len(item.get("hechos") or []))
    assert max(conteos_hechos) - min(conteos_hechos) <= 1


def test_citas_por_id_corto_y_compatibilidad_url_en_consejo():
    url_1 = "https://vertexaisearch.cloud.google.com/grounding-api-redirect/AUZIYQ_UNO_" + ("A" * 120)
    url_2 = "https://vertexaisearch.cloud.google.com/grounding-api-redirect/AUZIYQ_DOS_" + ("B" * 120)
    url_3 = "https://docs.example.org/guia-observabilidad"
    pool = [
        {"url": url_1, "titulo": "Uno", "extracto": "E1", "motores": ["google_agy"]},
        {"url": url_2, "titulo": "Dos", "extracto": "E2", "motores": ["google_agy"]},
        {"url": url_3, "titulo": "Tres", "extracto": "E3", "motores": ["openrouter_parallel"]},
    ]
    urls_norm = {consejo_buscador.normalizar_url(p["url"]) for p in pool}
    mapa_id = {1: url_1, 2: url_2, 3: url_3}

    resp = {
        "content": json.dumps(
            {
                "criterios": ["costo", "control"],
                "hechos": [
                    {"hecho": "Cita numerica", "id": 1},
                    {"hecho": "Cita con prefijo S", "id": "S2"},
                    {"hecho": "Cita compatible por url", "url": url_3},
                    {"hecho": "Cita id inexistente", "id": 99},
                ],
                "conclusion": "Todas las citas validas se resuelven al pool.",
                "evidencia_insuficiente": False,
            }
        ),
        "finish_reason": "stop",
    }
    ok, motivo = consejo_investigacion._evaluar_respuesta_consejero(
        "mistralai/mistral-nemo", "mistral", resp, urls_norm, mapa_id_url=mapa_id
    )
    assert motivo is None and ok is not None
    assert ok["hechos"][0] == {"hecho": "Cita numerica", "url": url_1, "en_pool": True}
    assert ok["hechos"][1] == {"hecho": "Cita con prefijo S", "url": url_2, "en_pool": True}
    assert ok["hechos"][2] == {"hecho": "Cita compatible por url", "url": url_3, "en_pool": True}
    assert ok["hechos"][3] == {"hecho": "Cita id inexistente", "url": "", "en_pool": False}

    # Verificar extremo a extremo en reintento: DeepSeek/Qwen con config "low" pasa a "none" en intento 2
    # y ambos intentos usan citas por id corto.
    miembros = (
        {
            "empresa": "DeepSeek",
            "familia": "deepseek",
            "modelo": "@preset/ejecutor-cohere-fp8",
            "motor": "openrouter",
            "solo_lectura": True,
            "costo_estimado": 0.001,
            "reasoning": {"effort": "low"},
        },
    )
    llamadas: list[tuple[list[dict[str, str]], dict[str, Any]]] = []

    def fake_llm(messages: list[dict[str, str]], **kwargs: Any) -> dict[str, Any]:
        llamadas.append((messages, dict(kwargs)))
        if len(llamadas) == 1:
            return {"content": "", "finish_reason": "length", "usage": {"cost": 0.001}}
        return {
            "content": json.dumps(
                {
                    "criterios": ["costo"],
                    "hechos": [{"hecho": "Dato en reintento", "id": "S1"}],
                    "conclusion": "Resuelto por id en reintento",
                    "evidencia_insuficiente": False,
                }
            ),
            "finish_reason": "stop",
            "usage": {"cost": 0.001},
        }

    presupuesto = consejo_buscador.ControlPresupuesto(tope_usd=0.10)
    resps, fallidos, _ = consejo_investigacion._ejecutar_consejo_paralelo(
        "Pregunta sobre citas por id",
        pool,
        modelos_consejo=miembros,
        presupuesto=presupuesto,
        llamar_llm=fake_llm,
        registrar_ledger=lambda ev: None,
    )
    assert fallidos == []
    assert len(resps) == 1
    assert resps[0]["hechos"][0]["url"] == url_1
    assert resps[0]["hechos"][0]["en_pool"] is True
    assert "'id'" in llamadas[0][0][0]["content"]
    assert "'id'" in llamadas[1][0][0]["content"]
    assert llamadas[0][1]["reasoning"] == {"effort": "low"}
    assert llamadas[1][1]["reasoning"] == {"effort": "none"}


def test_recuperacion_json_conservadora_clasificacion_stop_vs_truncado_y_ledger_parse_pos(
    tmp_path: Path,
):
    url_1 = "https://ref.example/1"
    urls = {url_1}
    mapa_id = {1: url_1}

    # 1. Comas finales antes de } y ] en objeto externo completo y cerrado -> recuperado.
    resp_comas = {
        "content": (
            '{"criterios": ["costo",], '
            '"hechos": [{"hecho": "Texto con coma,} literal", "id": 1,},], '
            '"conclusion": "Valido tras limpiar comas finales", '
            '"evidencia_insuficiente": false,}'
        ),
        "finish_reason": "stop",
    }
    ok_c, mot_c = consejo_investigacion._evaluar_respuesta_consejero(
        "mistralai/mistral-nemo", "mistral", resp_comas, urls, mapa_id_url=mapa_id
    )
    assert mot_c is None and ok_c is not None
    assert ok_c["hechos"][0]["hecho"] == "Texto con coma,} literal"
    assert ok_c["hechos"][0]["url"] == url_1

    # 2. Caracteres de control literales dentro de strings (salto de linea y tab) -> recuperado con strict=False.
    resp_ctrl = {
        "content": (
            '{"criterios": ["c1"], '
            '"hechos": [{"hecho": "Linea 1\nLinea 2\tcon tab", "id": 1}], '
            '"conclusion": "OK control", "evidencia_insuficiente": false}'
        ),
        "finish_reason": "stop",
    }
    ok_ctrl, mot_ctrl = consejo_investigacion._evaluar_respuesta_consejero(
        "mistralai/mistral-nemo", "mistral", resp_ctrl, urls, mapa_id_url=mapa_id
    )
    assert mot_ctrl is None and ok_ctrl is not None
    assert "Linea 1\nLinea 2\tcon tab" == ok_ctrl["hechos"][0]["hecho"]

    # 3. Objeto externo realmente truncado (aun con coma final u objeto interno valido) -> NO se recupera.
    resp_trunc = {
        "content": (
            '{"criterios": ["c1",], "hechos": [{"hecho": "Interno", "id": 1,}, '
            '{"hecho": "cortado sin cerrar'
        ),
        "finish_reason": "stop",
    }
    diag_trunc: dict[str, Any] = {}
    ok_t, mot_t = consejo_investigacion._evaluar_respuesta_consejero(
        "mistralai/mistral-nemo", "mistral", resp_trunc, urls, mapa_id_url=mapa_id, diag_out=diag_trunc
    )
    assert ok_t is None
    assert mot_t == "respuesta_truncada"
    assert isinstance(diag_trunc.get("parse_error_pos"), int)

    # 4. finish_reason=stop con JSON cerrado pero malformado (comilla sin escapar) -> json_invalido (NO truncado).
    secreto_texto = "FRASE_UNICA_NO_DEBE_IR_AL_LEDGER"
    resp_malformado = {
        "content": (
            '{"criterios": ["c1"], '
            f'"hechos": [{{"hecho": "Tiene "comilla" {secreto_texto}", "id": 1}}], '
            '"conclusion": "ok", "evidencia_insuficiente": false}'
        ),
        "finish_reason": "stop",
    }
    diag_mal: dict[str, Any] = {}
    ok_m, mot_m = consejo_investigacion._evaluar_respuesta_consejero(
        "mistralai/mistral-nemo", "mistral", resp_malformado, urls, mapa_id_url=mapa_id, diag_out=diag_mal
    )
    assert ok_m is None
    assert mot_m == "json_invalido"
    assert isinstance(diag_mal.get("parse_error_pos"), int)

    # 5. Ledger registra solo parse_error_pos numerico, nunca el texto de la respuesta.
    ledger_path = tmp_path / "ledger_parse.jsonl"
    registrar = consejo_investigacion._construir_registrador_ledger("cid_parse_1", ledger_path)
    miembro = (
        {
            "empresa": "Mistral",
            "familia": "mistral",
            "modelo": "mistralai/mistral-nemo",
            "motor": "openrouter",
            "solo_lectura": True,
            "costo_estimado": 0.001,
        },
    )
    resps, fallidos, _ = consejo_investigacion._ejecutar_consejo_paralelo(
        "Pregunta parseo",
        [{"url": url_1, "titulo": "T1", "extracto": "E1", "motores": ["google_agy"]}],
        modelos_consejo=miembro,
        presupuesto=consejo_buscador.ControlPresupuesto(tope_usd=0.10),
        llamar_llm=lambda msgs, **kw: {**resp_malformado, "usage": {"cost": 0.001}},
        registrar_ledger=registrar,
    )
    assert resps == []
    assert fallidos[0]["motivo"] == "json_invalido"
    ledger_raw = ledger_path.read_text(encoding="utf-8")
    assert secreto_texto not in ledger_raw
    eventos = [json.loads(line) for line in ledger_raw.splitlines() if line.strip()]
    assert len(eventos) == 2
    assert all(isinstance(ev.get("parse_error_pos"), int) for ev in eventos)
    assert all(ev.get("motivo") == "json_invalido" for ev in eventos)
