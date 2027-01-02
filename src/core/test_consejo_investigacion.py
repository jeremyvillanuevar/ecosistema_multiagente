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
    ledger_path = tmp_path / "ledger_tope.jsonl"
    resultado = consejo_investigacion.ejecutar_consejo(
        "Pregunta que supera US$0.10 en llamadas pagadas",
        tope_usd=0.50,
        motores_busqueda=("google_agy", "openrouter_exa", "openrouter_perplexity"),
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
