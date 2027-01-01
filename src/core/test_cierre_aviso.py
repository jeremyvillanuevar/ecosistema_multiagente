"""Pruebas hermeticas del aviso a Telegram por MISMATCH y corte en todas las vias (S2.34, F1).

Cero red, cero procesos reales y cero secretos: todo corre con dobles inyectados y `tmp_path`.
"""

import json
import sys

import pytest

from src.core import (
    buzon_cola,
    buzon_ordenes,
    buzon_telegram,
    cierre,
    delegacion,
    ledger,
    monitor,
    sesion_raiz,
)

_MODELO_PROGRAMADOR = "@preset/ejecutor-cohere-fp8"
_MODELO_GENEALOGIA = "@preset/ejecutor-cohere-fp8"
_MODELO_ARQUITECTO = "@preset/ejecutor-cohere-fp8"


@pytest.fixture(autouse=True)
def _aislar_entorno(monkeypatch, tmp_path):
    """Redirige ledger, logs de delegacion, procedencia y cola a `tmp_path`."""
    monkeypatch.setenv("ECOSISTEMA_DELEGATION_LEDGER", str(tmp_path / "ledger.jsonl"))
    monkeypatch.setenv("ECOSISTEMA_DELEGATION_LOGS_DIR", str(tmp_path))
    monkeypatch.setenv("ECOSISTEMA_DB_BUZON", str(tmp_path / "buzon.db"))
    monkeypatch.setenv("ECOSISTEMA_BUZON_SIN_DOTENV", "1")
    monkeypatch.setenv("ECOSISTEMA_MOTIVO_OVERRIDE", "excepcion_prueba_unitaria")
    monkeypatch.delenv("ECOSISTEMA_DELEGATION_DEPTH", raising=False)
    monkeypatch.setattr("src.core.cierre.registrar_procedencia", lambda *a, **k: None)
    monkeypatch.setattr("src.core.runner.registrar_procedencia", lambda *a, **k: None)
    monkeypatch.setattr(buzon_telegram, "_DOTENV_CARGADO", None)


def _preparar_salida(
    tmp_path,
    *,
    rol="programador",
    clave="clave_despacho_1234567890",
    modelo_real="anthropic/claude-haiku-5.5",
    provider_real="openrouter",
    costo=0.05218,
    texto="Respuesta del hijo no autorizada",
    incluir_modelo=True,
):
    """Crea `deleg_<tag>.meta.json` y `deleg_<tag>.out.json` en `tmp_path`."""
    tag = clave[:12]
    salida = tmp_path / f"deleg_{tag}.out.json"
    meta = {
        "agent_id": rol,
        "provider": "openrouter",
        "model": _MODELO_PROGRAMADOR if rol == "programador" else _MODELO_GENEALOGIA,
        "clave": clave,
        "panel": str(tmp_path / "ledger.jsonl"),
        "pid": 4242,
        "ts": 1700000000.0,
    }
    salida.with_name(f"deleg_{tag}.meta.json").write_text(
        json.dumps(meta, ensure_ascii=False), encoding="utf-8"
    )
    done = {
        "ts": "2026-12-16T01:45:00.000Z",
        "type": "agent_event",
        "event": {"type": "done", "reason": "completed", "text": texto, "iterations": 3},
    }
    run_result = {
        "ts": "2026-12-16T01:45:01.000Z",
        "type": "run_result",
        "finishReason": "completed",
        "iterations": 3,
        "text": texto,
        "usage": {"inputTokens": 100, "outputTokens": 20, "totalCost": costo},
    }
    if incluir_modelo:
        run_result["model"] = {"id": modelo_real, "provider": provider_real}
    salida.write_text(
        json.dumps(done, ensure_ascii=False) + "\n" + json.dumps(run_result, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return salida


def _ultima_alerta():
    ruta = ledger.ruta_alertas()
    lineas = ruta.read_text(encoding="utf-8").strip().splitlines()
    return [json.loads(linea) for linea in lineas]


class _PopenFalso:
    """Proceso falso que escribe una salida JSONL en stdout y termina con `rc`."""

    def __init__(self, jsonl_bytes, rc=0, pid=4242):
        self.pid = pid
        self.returncode = None
        self._rc = rc
        self._bytes = jsonl_bytes

    def wait(self, timeout=None):
        self.returncode = self._rc
        return self._rc

    def poll(self):
        """Como un `Popen` real: este falso ya termino."""
        return self._rc


def _popen_con_salida(jsonl_bytes, rc=0):
    def popen(cmd, **kwargs):
        if cmd[0] == sys.executable:
            return _PopenFalso(b"", rc=0, pid=9999)
        handle = kwargs.get("stdout")
        if handle is not None and jsonl_bytes:
            handle.write(jsonl_bytes)
            handle.flush()
        return _PopenFalso(jsonl_bytes, rc=rc)

    return popen


# ------------------------------------------------ aviso Telegram en cierre


def test_aviso_enviado_en_mismatch_con_campos_esperados_y_alerta_local(monkeypatch, tmp_path):
    monkeypatch.setenv(cierre.ENV_AVISO_MISMATCH, "1")
    salida = _preparar_salida(tmp_path, rol="programador", clave="abc123def4567890", costo=0.05218)
    enviados = []

    res = cierre.cerrar_despacho(
        salida,
        returncode=0,
        gracia=0.0,
        enviar_fn=lambda msg: enviados.append(msg) or True,
    )

    assert res["estado"] == "procedencia_rechazada"
    assert res["procedencia"] == "MISMATCH"
    assert res["aviso_telegram"] == "enviado"
    assert len(enviados) == 1
    aviso = enviados[0]
    assert "programador" in aviso
    assert _MODELO_PROGRAMADOR in aviso
    assert "anthropic/claude-haiku-5.5" in aviso
    assert "openrouter" in aviso
    assert "US$0.052180" in aviso
    assert "abc123def456" in aviso
    assert "(Lima)" in aviso
    assert "Respuesta del hijo no autorizada" not in aviso

    alertas = _ultima_alerta()
    assert len(alertas) == 1
    assert alertas[0]["aviso_telegram"] == "enviado"


def test_aviso_mismatch_genealogia_sin_contenido_ni_secretos(monkeypatch, tmp_path):
    monkeypatch.setenv(cierre.ENV_AVISO_MISMATCH, "1")
    falsa_clave = "sk-or-v1-INVENTADA9999999999"
    salida = _preparar_salida(
        tmp_path,
        rol="consulta-genealogia",
        clave="gen1234567890000",
        modelo_real="google/gemini-3.5-flash-lite",
        texto=f"Acta 1890 familia Rivera api_key={falsa_clave}",
    )
    enviados = []

    res = cierre.cerrar_despacho(
        salida,
        returncode=0,
        gracia=0.0,
        enviar_fn=lambda msg: enviados.append(msg) or True,
    )

    assert res["estado"] == "procedencia_rechazada"
    assert len(enviados) == 1
    aviso = enviados[0]
    assert "consulta-genealogia" in aviso
    assert _MODELO_GENEALOGIA in aviso
    assert "google/gemini-3.5-flash-lite" in aviso
    assert "Acta" not in aviso
    assert "1890" not in aviso
    assert "Rivera" not in aviso
    assert falsa_clave not in aviso
    assert "INVENTADA" not in aviso


def test_aviso_tambien_se_envia_en_rol_desconocido(monkeypatch, tmp_path):
    monkeypatch.setenv(cierre.ENV_AVISO_MISMATCH, "1")
    salida = _preparar_salida(tmp_path, rol="rol-inexistente", clave="desconocido1234")
    enviados = []

    res = cierre.cerrar_despacho(
        salida, returncode=0, gracia=0.0, enviar_fn=lambda msg: enviados.append(msg) or True
    )

    assert res["estado"] == "procedencia_rechazada"
    assert res["procedencia"] == "ROL_DESCONOCIDO"
    assert len(enviados) == 1
    assert "ROL_DESCONOCIDO" in enviados[0]
    assert _ultima_alerta()[0]["aviso_telegram"] == "enviado"


def test_fail_soft_si_envio_devuelve_false_o_lanza_excepcion(monkeypatch, tmp_path, caplog):
    monkeypatch.setenv(cierre.ENV_AVISO_MISMATCH, "1")
    salida_false = _preparar_salida(tmp_path, clave="fallo_false_1111")

    with caplog.at_level("WARNING"):
        res_false = cierre.cerrar_despacho(
            salida_false, returncode=0, gracia=0.0, enviar_fn=lambda _m: False
        )

    assert res_false["estado"] == "procedencia_rechazada"
    assert res_false["aviso_telegram"] == "fallido"
    assert "aviso" in caplog.text.lower() or "telegram" in caplog.text.lower()

    caplog.clear()
    salida_exc = _preparar_salida(tmp_path, clave="fallo_exc_222222")

    def boom(_msg):
        raise ConnectionError("red caida")

    with caplog.at_level("WARNING"):
        res_exc = cierre.cerrar_despacho(salida_exc, returncode=0, gracia=0.0, enviar_fn=boom)

    assert res_exc["estado"] == "procedencia_rechazada"
    assert res_exc["aviso_telegram"] == "fallido"
    assert "ConnectionError" in caplog.text
    alertas = _ultima_alerta()
    assert [a["aviso_telegram"] for a in alertas] == ["fallido", "fallido"]


def test_fail_soft_sin_config_telegram_no_falla_ni_imprime_stdout(
    monkeypatch, tmp_path, caplog, capsys
):
    monkeypatch.setenv(cierre.ENV_AVISO_MISMATCH, "1")
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.delenv("TELEGRAM_CHAT_ID", raising=False)
    salida = _preparar_salida(tmp_path, clave="sin_cfg_33333333")

    with caplog.at_level("WARNING"):
        res = cierre.cerrar_despacho(salida, returncode=0, gracia=0.0)

    assert capsys.readouterr().out == ""
    assert res["estado"] == "procedencia_rechazada"
    assert res["aviso_telegram"] == "fallido"
    assert "falta configuracion" in caplog.text.lower()
    assert _ultima_alerta()[0]["aviso_telegram"] == "fallido"


def test_no_se_avisa_en_match_ni_en_unknown(monkeypatch, tmp_path):
    monkeypatch.setenv(cierre.ENV_AVISO_MISMATCH, "1")
    enviados = []

    salida_match = _preparar_salida(
        tmp_path,
        rol="programador",
        clave="match_1111111111",
        modelo_real=_MODELO_PROGRAMADOR,
        provider_real="openrouter",
    )
    res_match = cierre.cerrar_despacho(
        salida_match, returncode=0, gracia=0.0, enviar_fn=lambda m: enviados.append(m) or True
    )
    assert res_match["estado"] == "completado"
    assert res_match["procedencia"] == "MATCH"

    salida_unknown = _preparar_salida(
        tmp_path,
        rol="programador",
        clave="unknown_22222222",
        incluir_modelo=False,
    )
    res_unknown = cierre.cerrar_despacho(
        salida_unknown, returncode=0, gracia=0.0, enviar_fn=lambda m: enviados.append(m) or True
    )
    assert res_unknown["estado"] == "completado_no_verificado"
    assert res_unknown["procedencia"] == "UNKNOWN"
    assert enviados == []
    assert not ledger.ruta_alertas().exists()


def test_sin_spam_cierre_idempotente_no_reenvia(monkeypatch, tmp_path):
    monkeypatch.setenv(cierre.ENV_AVISO_MISMATCH, "1")
    salida = _preparar_salida(tmp_path, clave="idemp_4444444444")
    enviados = []

    primero = cierre.cerrar_despacho(
        salida, returncode=0, gracia=0.0, enviar_fn=lambda m: enviados.append(m) or True
    )
    segundo = cierre.cerrar_despacho(
        salida, returncode=0, gracia=0.0, enviar_fn=lambda m: enviados.append(m) or True
    )

    assert primero == segundo
    assert len(enviados) == 1
    assert len(_ultima_alerta()) == 1


def test_desactivado_por_defecto_en_pytest_y_con_interruptor_cero(monkeypatch, tmp_path):
    # Por defecto bajo pytest (`conftest.py`), el interruptor queda apagado.
    assert cierre.aviso_mismatch_habilitado() is False
    salida_1 = _preparar_salida(tmp_path, clave="pytest_off_11111")
    enviados = []

    res_1 = cierre.cerrar_despacho(
        salida_1, returncode=0, gracia=0.0, enviar_fn=lambda m: enviados.append(m) or True
    )
    assert res_1["aviso_telegram"] == "desactivado"
    assert enviados == []

    monkeypatch.setenv(cierre.ENV_AVISO_MISMATCH, "0")
    assert cierre.aviso_mismatch_habilitado() is False
    salida_2 = _preparar_salida(tmp_path, clave="pytest_off_22222")
    res_2 = cierre.cerrar_despacho(
        salida_2, returncode=0, gracia=0.0, enviar_fn=lambda m: enviados.append(m) or True
    )
    assert res_2["aviso_telegram"] == "desactivado"
    assert enviados == []
    assert [a["aviso_telegram"] for a in _ultima_alerta()] == ["desactivado", "desactivado"]


def test_envio_por_defecto_usa_notificador_del_radar_cuando_se_habilita(monkeypatch, tmp_path):
    monkeypatch.setenv(cierre.ENV_AVISO_MISMATCH, "1")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "token-falso-prueba")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "123456")
    llamadas = []
    monkeypatch.setattr(
        "src.systems.radar.notificador_telegram.enviar_mensaje_telegram",
        lambda msg: llamadas.append(msg) or True,
    )
    salida = _preparar_salida(tmp_path, clave="radar_fn_5555555")

    res = cierre.cerrar_despacho(salida, returncode=0, gracia=0.0)

    assert res["aviso_telegram"] == "enviado"
    assert len(llamadas) == 1
    assert "MISMATCH" in llamadas[0]


# ------------------------------------------------ corte duro en todas las vias


def test_monitor_compacto_no_entrega_respuesta_del_hijo_en_mismatch(tmp_path):
    salida = _preparar_salida(
        tmp_path,
        clave="mon_comp_6666666",
        texto="TEXTO_SECRETO_DEL_HIJO_NO_AUTORIZADO",
    )

    resumen = monitor.monitorizar_compacto(salida, max_espera=1, intervalo=0.01)

    assert resumen["estado"] == "procedencia_rechazada"
    assert resumen["completado"] is False
    assert resumen["procedencia"] == "MISMATCH"
    assert "respuesta" not in resumen


def test_runner_sincrono_y_cli_cortan_mismatch_como_procedencia_rechazada(
    monkeypatch, tmp_path, capsys
):
    jsonl = (
        json.dumps({"type": "agent_event", "event": {"type": "done", "reason": "completed", "text": "texto falso"}})
        + "\n"
        + json.dumps(
            {
                "type": "run_result",
                "finishReason": "completed",
                "text": "texto falso",
                "usage": {"totalCost": 0.03},
                "model": {"id": "anthropic/claude-haiku-5.5", "provider": "openrouter"},
            }
        )
        + "\n"
    ).encode("utf-8")
    monkeypatch.setattr("src.core.runner.subprocess.Popen", _popen_con_salida(jsonl, rc=0))

    rc = delegacion._main(["--agent", "programador", "--task", "tarea sincrona"])
    capturado = capsys.readouterr()
    datos = json.loads(capturado.out)

    assert rc == delegacion.RC_PROCEDENCIA_RECHAZADA == 5
    assert datos["completado"] is False
    assert datos["estado"] == "procedencia_rechazada"
    assert datos["cierre"]["estado"] == "procedencia_rechazada"
    assert datos["stdout"] == ""
    assert "AVISO: procedencia rechazada" in capturado.err
    assert ledger.despacho_reciente(ledger.clave_idempotencia("programador", "tarea sincrona"), tmp_path / "ledger.jsonl") is False


def test_runner_detach_y_sesion_raiz_cortan_mismatch_sin_entregar_stdout(
    monkeypatch, tmp_path, capsys
):
    jsonl = (
        json.dumps({"type": "agent_event", "event": {"type": "done", "reason": "completed", "text": "texto raiz mismatch"}})
        + "\n"
        + json.dumps(
            {
                "type": "run_result",
                "finishReason": "completed",
                "text": "texto raiz mismatch",
                "usage": {"totalCost": 0.02},
                "model": {"id": "anthropic/claude-haiku-5.5", "provider": "openrouter"},
            }
        )
        + "\n"
    ).encode("utf-8")
    monkeypatch.setattr("src.core.runner.subprocess.Popen", _popen_con_salida(jsonl, rc=0))

    res_detach = delegacion.lanzar_agente_rol(
        "programador", "tarea detach mismatch", detach=True, espera=1
    )
    assert res_detach["completado"] is False
    assert res_detach["estado"] == "procedencia_rechazada"
    assert res_detach["stdout"] == ""

    rc_raiz = sesion_raiz._main(["--rol", "arquitecto-ecosistema", "--task", "tarea raiz mismatch", "--espera", "1"])
    capturado = capsys.readouterr()
    datos_raiz = json.loads(capturado.out)
    assert rc_raiz == delegacion.RC_PROCEDENCIA_RECHAZADA == 5
    assert datos_raiz["completado"] is False
    assert datos_raiz["estado"] == "procedencia_rechazada"
    assert datos_raiz["stdout"] == ""
    assert "AVISO: procedencia rechazada" in capturado.err


def test_buzon_con_monitor_real_cierra_mismatch_como_error_sin_texto_del_hijo(tmp_path):
    salida = _preparar_salida(
        tmp_path,
        rol="programador",
        clave="buzon_mismatch_1",
        texto="CONTENIDO_PROHIBIDO_DEL_HIJO",
    )
    enc = buzon_cola.encolar(origen="cli", texto="/rol programador prueba mismatch")
    orden = buzon_cola.tomar_siguiente()

    def despachar_falso(*_a, **k):
        return {
            "agent_id": "programador",
            "completado": False,
            "pid": 4242,
            "salida": str(salida),
            "clave": "buzon_mismatch_1",
        }

    cerrada = buzon_ordenes._procesar_orden(
        orden,
        despachar=despachar_falso,
        monitorear=monitor.monitorizar_compacto,
    )

    assert enc["creada"] is True
    assert cerrada["estado"] == buzon_cola.ERROR
    assert cerrada["detalle"] == "procedencia_rechazada"
    assert "CONTENIDO_PROHIBIDO_DEL_HIJO" not in cerrada["respuesta"]
    assert cerrada["respuesta"] == buzon_ordenes.RESPUESTA_PROCEDENCIA_RECHAZADA


# ------------------------------------------------ FinOps visible en el cierre (P3)


def test_cierre_json_deja_constancia_de_finops_no_espejado_sin_base(monkeypatch, tmp_path):
    """P3: sin la base FinOps el `.cierre.json` dice `finops_espejado: false` y POR QUE.

    Antes la degradacion solo dejaba un `WARNING` en el log y se perdia: el costo del despacho
    no quedaba en `finops_log` sin que nadie lo notara. Ahora el propio cierre lleva la
    constancia, y la base NO se crea sola desde el cierre.
    """
    ausente = tmp_path / "sin_base" / "ecosistema.db"
    monkeypatch.setenv("ECOSISTEMA_DB_FINOPS", str(ausente))
    salida = _preparar_salida(
        tmp_path,
        rol="programador",
        clave="finops_5555555555",
        modelo_real=_MODELO_PROGRAMADOR,
        provider_real="openrouter",
        costo=0.02,
    )

    resultado = cierre.cerrar_despacho(salida, returncode=0, gracia=0.0, enviar_fn=lambda m: True)

    ruta_cierre = salida.with_name(f"deleg_{'finops_5555555555'[:12]}.cierre.json")
    datos = json.loads(ruta_cierre.read_text(encoding="utf-8"))
    assert resultado["estado"] == "completado"
    assert datos["finops_espejado"] is False
    assert "base_inexistente" in datos["finops_motivo"]
    assert str(ausente) in datos["finops_motivo"]
    assert not ausente.exists(), "el cierre no debe crear la base FinOps"

