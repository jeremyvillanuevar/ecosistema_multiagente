"""Pruebas del lector y validador de precios del SSOT (src/core/precios_ssot.py)."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from src.core import precios_ssot


def _ssot_base() -> dict:
    """Doble minimo del SSOT con los tres modelos actuales en roles y _tiers."""
    return {
        "_tiers": {
            "low": {"provider": "openrouter", "model": "deepseek/deepseek-v4.1-flash"},
            "mid": {"provider": "openrouter", "model": "deepseek/deepseek-v4.1-flash"},
            "max": {"provider": "openrouter", "model": "deepseek/deepseek-v4.1-flash"},
        },
        "roles": {
            "despachador": {"provider": "openrouter", "model": "@preset/ejecutor-cohere-fp8"},
            "consulta-genealogia": {"provider": "openrouter", "model": "deepseek/deepseek-v4.1-flash"},
            "asistente-escritorio": {"provider": "deepseek", "model": "deepseek-flash"},
        },
    }


def _precios_validos() -> dict:
    return {
        "@preset/ejecutor-cohere-fp8": {
            "provider": "openrouter",
            "usd_por_millon": {"input": 0.045, "cache": 0.0025, "output": 0.27},
            "fuente": "logs/deleg_*.out.json + config_radar.json",
            "fecha_verificacion": "2026-12-16",
            "verificado": True,
            "nota": "Preset Cohere fp8 OpenRouter",
        },
        "deepseek/deepseek-v4.1-flash": {
            "provider": "openrouter",
            "usd_por_millon": {"input": 0.05, "cache": 0.018, "output": 0.48},
            "fuente": "https://openrouter.ai/api/v1/models",
            "fecha_verificacion": "2026-12-16",
            "verificado": True,
        },
        "deepseek-flash": {
            "provider": "deepseek",
            "usd_por_millon": {"input": 0.30, "cache": 0.006, "output": 1.20},
            "usd_por_millon_valle": {"input": 0.15, "cache": 0.003, "output": 0.60},
            "fuente": "https://api-docs.deepseek.com/quick_start/pricing",
            "fecha_verificacion": "2026-12-16",
            "verificado": True,
            "nota": "Tarifa pico en usd_por_millon; valle a la mitad en usd_por_millon_valle",
        },
    }


def _escribir_ssot(tmp_path: Path, datos: dict) -> Path:
    ruta = tmp_path / "config_roles_modelos.json"
    ruta.write_text(json.dumps(datos, ensure_ascii=False, indent=2), encoding="utf-8")
    return ruta


def test_lector_sin_bloque_funciona_antes_del_sellado(tmp_path, monkeypatch, capsys):
    ruta = _escribir_ssot(tmp_path, _ssot_base())
    monkeypatch.setattr(precios_ssot, "RUTA_SSOT", ruta)

    assert precios_ssot.cargar_precios() == {}
    assert precios_ssot.precio_modelo("@preset/ejecutor-cohere-fp8") is None
    assert precios_ssot.costo_estimado("@preset/ejecutor-cohere-fp8", 1_000_000, 0, 0) is None

    ok, detalle = precios_ssot.validar_precios()
    assert ok is True
    assert detalle["estado"] == "sin_precios"
    assert detalle["mensaje"] == "sin precios en el SSOT"

    rc = precios_ssot._main(["--check"])
    assert rc == 0
    assert "sin precios en el SSOT" in capsys.readouterr().out

    rc_listar = precios_ssot._main(["--listar"])
    assert rc_listar == 0
    assert "sin precios en el SSOT" in capsys.readouterr().out


def test_lector_con_bloque_valido_y_cli(tmp_path, monkeypatch, capsys):
    ssot = _ssot_base()
    ssot["_precios_modelos"] = _precios_validos()
    ruta = _escribir_ssot(tmp_path, ssot)
    monkeypatch.setattr(precios_ssot, "RUTA_SSOT", ruta)

    precios = precios_ssot.cargar_precios()
    assert set(precios) == {
        "@preset/ejecutor-cohere-fp8",
        "deepseek/deepseek-v4.1-flash",
        "deepseek-flash",
    }

    cohere = precios_ssot.precio_modelo("@preset/ejecutor-cohere-fp8")
    assert cohere is not None
    assert cohere["usd_por_millon"]["input"] == pytest.approx(0.045)
    assert cohere["verificado"] is True

    ok, detalle = precios_ssot.validar_precios()
    assert ok is True
    assert detalle["estado"] == "valido"
    assert detalle["errores"] == []

    assert precios_ssot._main(["--check"]) == 0
    assert "OK" in capsys.readouterr().out

    assert precios_ssot._main(["--listar"]) == 0
    salida_listar = capsys.readouterr().out
    assert "@preset/ejecutor-cohere-fp8" in salida_listar
    assert "deepseek-flash" in salida_listar
    assert "valle:" in salida_listar


def test_validacion_rechaza_precio_negativo_o_booleano(tmp_path, monkeypatch, capsys):
    ssot = _ssot_base()
    ssot["_precios_modelos"] = _precios_validos()
    ssot["_precios_modelos"]["@preset/ejecutor-cohere-fp8"]["usd_por_millon"]["output"] = -0.1
    ssot["_precios_modelos"]["deepseek-flash"]["usd_por_millon_valle"]["cache"] = True
    ruta = _escribir_ssot(tmp_path, ssot)
    monkeypatch.setattr(precios_ssot, "RUTA_SSOT", ruta)

    ok, detalle = precios_ssot.validar_precios()
    assert ok is False
    assert detalle["estado"] == "invalido"
    assert any("output" in e and ">= 0" in e for e in detalle["errores"])
    assert any("usd_por_millon_valle.cache" in e for e in detalle["errores"])

    assert precios_ssot._main(["--check"]) == 2
    assert ">= 0" in capsys.readouterr().out


def test_validacion_rechaza_modelo_usado_sin_precio_en_rol_o_tier(tmp_path, monkeypatch):
    ssot = _ssot_base()
    ssot["_precios_modelos"] = _precios_validos()
    del ssot["_precios_modelos"]["deepseek-flash"]
    ssot["_tiers"]["max"] = {"provider": "openrouter", "model": "openai/gpt-4o-mini"}
    ruta = _escribir_ssot(tmp_path, ssot)
    monkeypatch.setattr(precios_ssot, "RUTA_SSOT", ruta)

    ok, detalle = precios_ssot.validar_precios()
    assert ok is False
    assert any("deepseek-flash" in e for e in detalle["errores"])
    assert any("openai/gpt-4o-mini" in e for e in detalle["errores"])


@pytest.mark.parametrize(
    "campo,valor",
    [
        ("fuente", ""),
        ("fecha_verificacion", "16-12-2026"),
        ("fecha_verificacion", "2026-02-30"),
        ("verificado", "true"),
        ("provider", ""),
    ],
)
def test_validacion_rechaza_metadatos_invalidos(tmp_path, campo, valor):
    ssot = _ssot_base()
    precios = copy.deepcopy(_precios_validos())
    precios["deepseek/deepseek-v4.1-flash"][campo] = valor
    ssot["_precios_modelos"] = precios
    ruta = _escribir_ssot(tmp_path, ssot)

    ok, detalle = precios_ssot.validar_precios(ruta_ssot=ruta)
    assert ok is False
    assert detalle["errores"]


def test_deepseek_flash_pico_y_valle_y_costo_estimado(tmp_path):
    ssot = _ssot_base()
    ssot["_precios_modelos"] = _precios_validos()
    ruta = _escribir_ssot(tmp_path, ssot)

    pico = precios_ssot.precio_modelo("deepseek-flash", ruta_ssot=ruta)
    valle = precios_ssot.precio_modelo("deepseek-flash", valle=True, ruta_ssot=ruta)
    assert pico is not None and valle is not None
    assert pico["usd_por_millon"] == {"input": 0.30, "cache": 0.006, "output": 1.20}
    assert valle["usd_por_millon"] == {"input": 0.15, "cache": 0.003, "output": 0.60}

    # 1M input + 1M cache + 1M output en pico vs valle (valle es la mitad exacta).
    costo_pico = precios_ssot.costo_estimado(
        "deepseek-flash", 1_000_000, 1_000_000, 1_000_000, ruta_ssot=ruta
    )
    costo_valle = precios_ssot.costo_estimado(
        "deepseek-flash", 1_000_000, 1_000_000, 1_000_000, valle=True, ruta_ssot=ruta
    )
    assert costo_pico == pytest.approx(1.506)
    assert costo_valle == pytest.approx(0.753)

    # @preset/ejecutor-cohere-fp8: 200k input, 100k cache, 50k output
    # (0.2*0.045) + (0.1*0.0025) + (0.05*0.27) = 0.009 + 0.00025 + 0.0135 = 0.02275
    costo_cohere = precios_ssot.costo_estimado(
        "@preset/ejecutor-cohere-fp8", 200_000, 100_000, 50_000, ruta_ssot=ruta
    )
    assert costo_cohere == pytest.approx(0.02275)

    # deepseek/deepseek-v4.1-flash: 1M input, 0 cache, 500k output => 0.05 + 0.24 = 0.29
    costo_or_ds = precios_ssot.costo_estimado(
        "deepseek/deepseek-v4.1-flash", 1_000_000, 0, 500_000, ruta_ssot=ruta
    )
    assert costo_or_ds == pytest.approx(0.29)

    with pytest.raises(ValueError):
        precios_ssot.costo_estimado("deepseek-flash", -1, 0, 0, ruta_ssot=ruta)


def test_ssot_real_del_repo_pasa_validar_precios():
    """El codigo debe pasar con el SSOT actual (sin precios) y tambien cuando se selle con ellos."""
    ok, detalle = precios_ssot.validar_precios()
    assert ok is True
    assert detalle["estado"] in ("sin_precios", "valido")
