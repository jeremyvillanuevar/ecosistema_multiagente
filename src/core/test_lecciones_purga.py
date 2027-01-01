"""Pruebas hermeticas del paso semantico antes de la purga (encargo 35c, S2.29c).

Todas usan `tmp_path` y un LLM SIMULADO (cero llamadas reales, cero red): fijan las garantias
duras del modulo:

    1. extracto limpio: redactado con `redactar_linea`, acotado y sin logs crudos;
    2. genealogia fuera: esos grupos no se envian al modelo;
    3. en seco no se llama al LLM: solo grupos y costo estimado;
    4. una llamada por version, parrafo escrito bajo «### Lecciones (IA, revisar)» como inferencia;
    5. idempotencia por conjunto de claves (no se vuelve a llamar);
    6. fail-closed: si el modelo falla o se pasa del tope, `--aplicar` no borra nada;
    7. costo real registrado (inyectable) y `--solo-lecciones` escribe sin purgar.
"""

from __future__ import annotations

import datetime
import json
import os

import pytest

from src.core import lecciones_purga, retencion_logs

AHORA = datetime.datetime(2027, 1, 15, tzinfo=datetime.UTC).timestamp()
DIA = 86400.0
CONFIG = {
    "dias_retencion_deleg": 7,
    "dias_retencion_sin_cierre": 7,
    "max_grupos_deleg": 25,
    "max_mb_deleg": 10,
    "backups_ecosistema_log": 4,
    "tope_costo_lecciones_usd": 0.02,
    "max_caracteres_extracto": 1500,
    "max_tokens_salida_lecciones": 400,
}
# 2026-12-06 20:50 UTC = 15:50 en Lima: antes del primer cierre S2.x (S2.11 se cerro el 13-dic).
DESPACHO = datetime.datetime(2026, 12, 6, 20, 50, tzinfo=datetime.UTC)
CHANGELOG = """| Tarea | Estado | Evidencia | Corridas |
| :--- | :--- | :--- | :--- |
| S2.11 Alfa | Finalizado | x | |
"""
FECHAS = {"S2.11": datetime.datetime(2026, 12, 13, tzinfo=datetime.UTC)}


def _eventos(texto="Entrega lista como programador", extra=()):
    """Eventos de un despacho: una iteracion, un comando que falla y el cierre."""
    eventos = [
        {
            "ts": DESPACHO.isoformat(),
            "type": "agent_event",
            "event": {"type": "iteration_start", "iteration": 1},
        },
        {
            "ts": DESPACHO.isoformat(),
            "type": "agent_event",
            "event": {
                "type": "content_start",
                "contentType": "tool",
                "toolName": "run_commands",
                "toolCallId": "call-1",
                "input": "pytest -q",
            },
        },
        {
            "ts": DESPACHO.isoformat(),
            "type": "agent_event",
            "event": {
                "type": "content_end",
                "contentType": "tool",
                "toolName": "run_commands",
                "toolCallId": "call-1",
                "output": "Traceback (most recent call last): token=secreto123 fallo el comando",
            },
        },
        {
            "ts": DESPACHO.isoformat(),
            "type": "agent_event",
            "event": {"type": "done", "reason": "completed", "iterations": 2, "text": texto},
        },
        {
            "ts": DESPACHO.isoformat(),
            "type": "run_result",
            "finishReason": "completed",
            "iterations": 2,
            "usage": {"inputTokens": 100, "outputTokens": 10, "totalCost": 0.02},
            "text": texto,
            "model": {"id": "@preset/ejecutor-cohere-fp8", "provider": "openrouter"},
        },
        *extra,
    ]
    return eventos


def _grupo(base, tag, edad_dias=10, eventos=None, rol="programador", cierre=False):
    """Grupo `deleg_<tag>.*` (sin cierre por defecto) con mtime de `edad_dias` dias."""
    base.mkdir(parents=True, exist_ok=True)
    sello = AHORA - edad_dias * DIA
    rutas = []
    salida = base / f"deleg_{tag}.out.json"
    salida.write_text(
        "\n".join(json.dumps(evento) for evento in (eventos or _eventos())) + "\n",
        encoding="utf-8",
    )
    rutas.append(salida)
    err = base / f"deleg_{tag}.err.txt"
    err.write_text("log de la corrida\n", encoding="utf-8")
    rutas.append(err)
    meta = base / f"deleg_{tag}.meta.json"
    meta.write_text(json.dumps({"agent_id": rol, "clave": tag}), encoding="utf-8")
    rutas.append(meta)
    if cierre:
        cierre_ruta = base / f"deleg_{tag}.cierre.json"
        cierre_ruta.write_text(json.dumps({"estado": "completado"}), encoding="utf-8")
        rutas.append(cierre_ruta)
    for ruta in rutas:
        os.utime(ruta, (sello, sello))
    return rutas


def _plan(base):
    """Plan de purga (grupos sin cierre, viejos y sin proceso vivo) sobre `base`."""
    return retencion_logs.planificar(
        base,
        ahora=AHORA,
        config=CONFIG,
        solo_sin_cierre=True,
        pid_vivo=lambda _pid: False,
    )


def _changelog(tmp_path):
    ruta = tmp_path / "ESTADO_PROYECTO.md"
    ruta.write_text(CHANGELOG, encoding="utf-8")
    return ruta


def _archivo(tmp_path):
    return tmp_path / "archivo_despachos.md"


def _mock(content="En estas corridas se evidencio un error que tuvo que ver con el comando de pruebas."):
    """LLM simulado: cuenta llamadas y devuelve un parrafo fijo."""
    llamadas = []

    def _llamar(messages, modelo=None, **_kwargs):
        llamadas.append({"messages": messages, "modelo": modelo})
        return {"content": content, "modelo": modelo}

    _llamar.llamadas = llamadas
    return _llamar


def _sin_costo(**kwargs):
    """Registro de costo simulado (no toca la base)."""
    _sin_costo.llamadas = getattr(_sin_costo, "llamadas", [])
    _sin_costo.llamadas.append(kwargs)


# --- Extracto limpio ------------------------------------------------------------------------


def test_extracto_redacta_acota_y_resume(tmp_path):
    grupo = _grupo(tmp_path, "aaa111", eventos=_eventos(texto="token=secreto456 " + "palabra " * 200))
    archivos = {ruta.name[len("deleg_aaa111.") :]: ruta for ruta in grupo}
    datos = {"rol": "programador", "modelo": "@preset/ejecutor-cohere-fp8", "hora": DESPACHO}

    extracto = lecciones_purga.extracto_grupo("aaa111", archivos, datos, 600)

    assert len(extracto) <= 600
    assert "secreto456" not in extracto
    assert "token=***" in extracto
    assert "comando fallido" in extracto
    assert "respuesta final:" in extracto
    assert "Traceback" in extracto


def test_extracto_incluye_corte_por_tope_y_reintentos(tmp_path):
    grupo = _grupo(tmp_path, "bbb222")
    (tmp_path / "deleg_bbb222.tope.json").write_text(
        json.dumps({"estado": "detenido_por_tope", "costo_usd": 0.05, "tope_usd": 0.05}),
        encoding="utf-8",
    )
    (tmp_path / "deleg_bbb222.err.txt").write_text("reintento 1\n", encoding="utf-8")
    archivos = {
        ruta.name[len("deleg_bbb222.") :]: ruta
        for ruta in [*grupo, tmp_path / "deleg_bbb222.tope.json"]
    }
    datos = {"rol": "programador", "modelo": "m", "hora": DESPACHO}

    extracto = lecciones_purga.extracto_grupo("bbb222", archivos, datos, 1500)

    assert "corte por tope de costo: estado=detenido_por_tope" in extracto
    assert "reintentos mencionados: 1" in extracto


def test_genealogia_no_se_envia_al_modelo(tmp_path):
    _grupo(tmp_path, "gen001", rol="consulta-genealogia")
    _grupo(tmp_path, "gen002", eventos=_eventos(texto="GENEALOGIA_ROOT=/datos/arbol"))
    _grupo(tmp_path, "prog01")

    resultado = lecciones_purga.generar_lecciones(
        _plan(tmp_path),
        aplicar=True,
        config=CONFIG,
        archivo=_archivo(tmp_path),
        changelog=_changelog(tmp_path),
        llamar=_mock(),
        registrar_costo=_sin_costo,
        fechas=FECHAS,
    )

    omitidas = {item["tag"] for item in resultado["omitidas"]}
    assert omitidas == {"gen001", "gen002"}
    assert [grupo["tag"] for grupo in resultado["grupos"] if not grupo["genealogia"]] == ["prog01"]
    assert len(resultado["lecciones"]) == 1



# --- En seco, una llamada por version, idempotencia y costo ---------------------------------


def test_en_seco_no_llama_al_modelo_y_estima(tmp_path):
    _grupo(tmp_path, "aaa111")
    archivo = _archivo(tmp_path)

    def _no_llamar(*_args, **_kwargs):
        raise AssertionError("en seco no se llama al modelo")

    resultado = lecciones_purga.generar_lecciones(
        _plan(tmp_path),
        aplicar=False,
        config=CONFIG,
        archivo=archivo,
        changelog=_changelog(tmp_path),
        llamar=_no_llamar,
        fechas=FECHAS,
    )

    assert resultado["aplicado"] is False
    assert resultado["error"] is None
    assert resultado["costo_estimado_usd"] > 0
    assert resultado["costo_estimado_usd"] <= CONFIG["tope_costo_lecciones_usd"]
    assert resultado["grupos"][0]["tag"] == "aaa111"
    assert not archivo.exists()


def test_una_llamada_por_version_y_parrafo_marcado_como_inferencia(tmp_path):
    _grupo(tmp_path, "aaa111")
    _grupo(tmp_path, "bbb222")
    archivo = _archivo(tmp_path)
    changelog = _changelog(tmp_path)
    llamar = _mock()

    resultado = lecciones_purga.generar_lecciones(
        _plan(tmp_path),
        aplicar=True,
        config=CONFIG,
        archivo=archivo,
        changelog=changelog,
        llamar=llamar,
        registrar_costo=_sin_costo,
        fechas=FECHAS,
    )

    assert len(llamar.llamadas) == 1  # dos despachos de la MISMA version: un solo parrafo
    assert llamar.llamadas[0]["modelo"] == lecciones_purga.MODELO
    texto = archivo.read_text(encoding="utf-8")
    assert "## MVP (etapa anterior a S2.11)" in texto
    assert "### Lecciones (IA, revisar)" in texto
    assert "<!-- lecciones claves=aaa111,bbb222 -->" in texto
    assert "no esta verificada" in texto
    assert "En estas corridas se evidencio un error" in texto
    assert resultado["lecciones"][0]["version"] == "MVP"
    assert resultado["lecciones"][0]["costo_usd"] > 0


def test_idempotente_por_conjunto_de_claves(tmp_path):
    _grupo(tmp_path, "aaa111")
    archivo = _archivo(tmp_path)
    llamar = _mock()
    argumentos = {
        "aplicar": True,
        "config": CONFIG,
        "archivo": archivo,
        "changelog": _changelog(tmp_path),
        "llamar": llamar,
        "registrar_costo": _sin_costo,
        "fechas": FECHAS,
    }

    lecciones_purga.generar_lecciones(_plan(tmp_path), **argumentos)
    segunda = lecciones_purga.generar_lecciones(_plan(tmp_path), **argumentos)

    assert len(llamar.llamadas) == 1  # la segunda vez NO se vuelve a llamar
    assert segunda["lecciones"][0]["omitida"] == "ya hay lecciones"
    texto = archivo.read_text(encoding="utf-8")
    assert texto.count("\n### Lecciones (IA, revisar)\n") == 1


def test_registra_el_costo_real_de_la_respuesta(tmp_path):
    _grupo(tmp_path, "aaa111")
    _sin_costo.llamadas = []

    resultado = lecciones_purga.generar_lecciones(
        _plan(tmp_path),
        aplicar=True,
        config=CONFIG,
        archivo=_archivo(tmp_path),
        changelog=_changelog(tmp_path),
        llamar=_mock(),
        registrar_costo=_sin_costo,
        fechas=FECHAS,
    )

    assert len(_sin_costo.llamadas) == 1
    registro = _sin_costo.llamadas[0]
    assert registro["agente"] == "lecciones-purga"
    assert registro["modelo"] == lecciones_purga.MODELO
    assert registro["costo_usd"] > 0
    assert registro["costo_usd"] <= CONFIG["tope_costo_lecciones_usd"]
    assert registro["clave"].startswith("lecciones-purga:mvp:")
    assert registro["tokens_in"] > 0 and registro["tokens_out"] > 0
    assert resultado["costo_real_usd"] == pytest.approx(registro["costo_usd"], abs=1e-9)



def test_el_costo_por_defecto_va_a_finops_log_con_su_propio_sistema(tmp_path, monkeypatch):
    """`sistema='lecciones'` (no el espejo `agentes`, que el reporte excluye) y sin duplicar."""
    import sqlite3

    from src.core import init_db

    base = tmp_path / "ecosistema.db"
    monkeypatch.setenv("ECOSISTEMA_DB_FINOPS", str(base))
    init_db.init_db(base)

    fila = lecciones_purga._registrar_por_defecto(
        clave="lecciones-purga:mvp:abc",
        agente="lecciones-purga",
        modelo=lecciones_purga.MODELO,
        tokens_in=1200,
        tokens_out=40,
        costo_usd=0.000123,
    )

    assert fila["sistema"] == "lecciones"
    with sqlite3.connect(base) as conexion:
        sistema, costo = conexion.execute("SELECT sistema, costo_usd FROM finops_log").fetchone()
    assert sistema == "lecciones"
    assert costo == pytest.approx(0.000123)
    segunda = lecciones_purga._registrar_por_defecto(
        clave="lecciones-purga:mvp:abc",
        agente="lecciones-purga",
        modelo=lecciones_purga.MODELO,
        tokens_in=1,
        tokens_out=1,
        costo_usd=0.001,
    )
    assert segunda is None
    with sqlite3.connect(base) as conexion:
        assert conexion.execute("SELECT count(*) FROM finops_log").fetchone()[0] == 1


# --- Fail-closed: modelo roto o costo por encima del tope ----------------------------------


def test_fallo_del_modelo_devuelve_error_y_no_escribe(tmp_path):
    _grupo(tmp_path, "aaa111")
    archivo = _archivo(tmp_path)

    def _romper(*_args, **_kwargs):
        raise RuntimeError("sin cuota")

    resultado = lecciones_purga.generar_lecciones(
        _plan(tmp_path),
        aplicar=True,
        config=CONFIG,
        archivo=archivo,
        changelog=_changelog(tmp_path),
        llamar=_romper,
        registrar_costo=_sin_costo,
        fechas=FECHAS,
    )

    assert "sin cuota" in resultado["error"]
    assert resultado["lecciones"] == []
    assert not archivo.exists()


def test_costo_estimado_sobre_el_tope_no_llama_ni_escribe(tmp_path):
    _grupo(tmp_path, "aaa111")
    archivo = _archivo(tmp_path)
    llamar = _mock()

    resultado = lecciones_purga.generar_lecciones(
        _plan(tmp_path),
        aplicar=True,
        config={**CONFIG, "tope_costo_lecciones_usd": 0.000001},
        archivo=archivo,
        changelog=_changelog(tmp_path),
        llamar=llamar,
        registrar_costo=_sin_costo,
        fechas=FECHAS,
    )

    assert "supera el tope" in resultado["error"]
    assert llamar.llamadas == []
    assert not archivo.exists()


def test_respuesta_vacia_del_modelo_es_fail_closed(tmp_path):
    _grupo(tmp_path, "aaa111")
    archivo = _archivo(tmp_path)

    resultado = lecciones_purga.generar_lecciones(
        _plan(tmp_path),
        aplicar=True,
        config=CONFIG,
        archivo=archivo,
        changelog=_changelog(tmp_path),
        llamar=_mock(content=""),
        registrar_costo=_sin_costo,
        fechas=FECHAS,
    )

    assert "no devolvio texto" in resultado["error"]
    assert not archivo.exists()


# --- CLI: --aplicar aborta si el paso semantico falla; --solo-lecciones no purga ------------


def _cli(tmp_path, monkeypatch, *banderas):
    """Redirige el archivo y el changelog a `tmp_path` y corre la CLI de retencion."""
    archivo = _archivo(tmp_path)
    changelog = _changelog(tmp_path)
    monkeypatch.setenv("ECOSISTEMA_ARCHIVO_DESPACHOS", str(archivo))
    monkeypatch.setenv("ECOSISTEMA_ESTADO_PROYECTO", str(changelog))
    monkeypatch.setattr(lecciones_purga, "_registrar_por_defecto", _sin_costo)
    codigo = retencion_logs._main(["--dir", str(tmp_path), "--ahora", "2027-01-15", *banderas])
    return codigo, archivo, changelog


def test_cli_aplicar_aborta_sin_borrar_si_falla_el_modelo(tmp_path, monkeypatch, capsys):
    grupo = _grupo(tmp_path, "aaa111")

    def _romper(*_args, **_kwargs):
        raise RuntimeError("modelo caido")

    monkeypatch.setattr(lecciones_purga, "_llamar_por_defecto", _romper)

    codigo, archivo, _ = _cli(tmp_path, monkeypatch, "--solo-sin-cierre", "--aplicar")

    assert codigo == 1
    assert "modelo caido" in capsys.readouterr().out
    assert all(ruta.exists() for ruta in grupo)  # fail-closed: no se borro nada
    assert not archivo.exists()


def test_cli_solo_lecciones_escribe_y_no_borra(tmp_path, monkeypatch):
    grupo = _grupo(tmp_path, "aaa111")
    monkeypatch.setattr(lecciones_purga, "_llamar_por_defecto", _mock())

    codigo, archivo, _ = _cli(tmp_path, monkeypatch, "--solo-sin-cierre", "--solo-lecciones")

    assert codigo == 0
    assert all(ruta.exists() for ruta in grupo)
    texto = archivo.read_text(encoding="utf-8")
    assert "### Lecciones (IA, revisar)" in texto
    assert "En estas corridas se evidencio un error" in texto


def test_cli_aplicar_escribe_lecciones_y_despues_purga(tmp_path, monkeypatch, capsys):
    grupo = _grupo(tmp_path, "aaa111")
    monkeypatch.setattr(lecciones_purga, "_llamar_por_defecto", _mock())

    codigo, archivo, _ = _cli(tmp_path, monkeypatch, "--solo-sin-cierre", "--aplicar")

    assert codigo == 0
    assert "APLICADO: 3 archivos borrados" in capsys.readouterr().out
    assert all(not ruta.exists() for ruta in grupo)
    assert "### Lecciones (IA, revisar)" in archivo.read_text(encoding="utf-8")


def test_llamar_por_defecto_usa_agy_primero_y_hace_fallback_openrouter(tmp_path, monkeypatch):
    from src.core import guardrails_llm

    _grupo(tmp_path, "aaa111")
    archivo = _archivo(tmp_path)
    changelog = _changelog(tmp_path)
    capturado = []

    def fake_agy_primero(messages, *, modelo_respaldo=None, timeout=60, permitir_respaldo_openrouter=True, **_kw):
        capturado.append(
            {
                "modelo_respaldo": modelo_respaldo,
                "timeout": timeout,
                "permitir_respaldo_openrouter": permitir_respaldo_openrouter,
            }
        )
        return {
            "content": "En estas corridas agy detecto un error de pruebas.",
            "provider": "agy",
            "model": guardrails_llm.AGY_MODELO_DEFECTO,
            "modelo": guardrails_llm.AGY_MODELO_DEFECTO,
            "fallback_usado": False,
        }

    monkeypatch.setattr(guardrails_llm, "llamar_llm_agy_primero", fake_agy_primero)
    _sin_costo.llamadas = []

    resultado = lecciones_purga.generar_lecciones(
        _plan(tmp_path),
        aplicar=True,
        config=CONFIG,
        archivo=archivo,
        changelog=changelog,
        registrar_costo=_sin_costo,
        fechas=FECHAS,
    )

    assert resultado["error"] is None
    assert len(capturado) == 1
    assert capturado[0]["modelo_respaldo"] == lecciones_purga.MODELO
    assert capturado[0]["permitir_respaldo_openrouter"] is True
    assert resultado["lecciones"][0]["costo_usd"] == 0.0
    assert resultado["costo_real_usd"] == 0.0

    # Si agy falla dentro de llamar_llm_agy_primero, hace fallback al respaldo OpenRouter barato.
    llamadas_or = []

    class _RespOR:
        def __init__(self):
            self.headers = {"x-request-id": "req-lec-1"}

        def raise_for_status(self):
            return None

        def json(self):
            return {
                "model": lecciones_purga.MODELO,
                "choices": [{"message": {"content": "Leccion desde respaldo OpenRouter."}}],
                "usage": {"prompt_tokens": 50, "completion_tokens": 20},
            }

    monkeypatch.undo()  # restaurar llamar_llm_agy_primero real
    monkeypatch.setattr(guardrails_llm, "_encontrar_binario_agy", lambda: None)
    monkeypatch.setenv("OPENROUTER_API_KEY", "k-test")
    monkeypatch.setattr(
        guardrails_llm.requests,
        "post",
        lambda url, headers=None, json=None, timeout=None: llamadas_or.append(json) or _RespOR(),
    )

    resp_fb = lecciones_purga._llamar_por_defecto([{"role": "user", "content": "extracto"}])
    assert len(llamadas_or) == 1
    assert llamadas_or[0]["model"] == lecciones_purga.MODELO
    assert resp_fb["provider"] == "openrouter"
    assert resp_fb["fallback_usado"] is True
    assert resp_fb["content"] == "Leccion desde respaldo OpenRouter."
