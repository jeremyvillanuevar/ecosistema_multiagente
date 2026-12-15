"""Pruebas herméticas del `respuesta` del monitor compacto (encargo 32, S2.27).

Tras un `--monitor --compacto` que devolvía `completado`, la raíz gastaba una iteración extra
leyendo el log del hijo (`Get-Content <salida> -Tail 40`). El compacto trae ahora el texto final
del hijo en `respuesta`, truncado y redactado, para que no haga falta leer el log.
"""

import json

from src.core.monitor import MAX_RESPUESTA_COMPACTA, monitorizar_compacto


def _linea_done(texto="listo", reason="completed", iterations=3):
    return json.dumps(
        {
            "ts": "2026-12-15T00:00:00.000Z",
            "type": "agent_event",
            "event": {"type": "done", "reason": reason, "text": texto, "iterations": iterations},
        },
        ensure_ascii=False,
    )


def _linea_run_result(texto=None, iterations=4):
    evento = {
        "ts": "2026-12-15T00:00:04.000Z",
        "type": "run_result",
        "finishReason": "completed",
        "iterations": iterations,
        "usage": {"inputTokens": 10, "outputTokens": 2, "totalCost": 0.001},
    }
    if texto is not None:
        evento["text"] = texto
    return json.dumps(evento, ensure_ascii=False)


def _salida(tmp_path, *lineas, nombre="deleg_c32.out.json"):
    ruta = tmp_path / nombre
    ruta.write_text("\n".join(lineas) + "\n", encoding="utf-8")
    return ruta


def test_respuesta_es_el_texto_final_del_run_result(tmp_path):
    # Fuente fiable: el `text` del último `run_result` (cierre real del proceso), no el `done`.
    ruta = _salida(
        tmp_path,
        _linea_done(texto="texto intermedio del done"),
        _linea_run_result(texto="Respuesta final del hijo: hecho."),
    )

    resumen = monitorizar_compacto(ruta, max_espera=1, intervalo=0.01)

    assert resumen["completado"] is True
    assert resumen["respuesta"] == "Respuesta final del hijo: hecho."


def test_respuesta_cae_al_texto_del_done_si_no_hay_run_result(tmp_path):
    ruta = _salida(tmp_path, _linea_done(texto="hecho sin run_result"))

    resumen = monitorizar_compacto(ruta, max_espera=1, intervalo=0.01)

    assert resumen["completado"] is True
    assert resumen["respuesta"] == "hecho sin run_result"


def test_respuesta_redacta_una_clave_falsa_inventada(tmp_path):
    # Clave FALSA inventada para la prueba: nunca debe aparecer en la línea del monitor.
    falsa = "sk-or-v1-INVENTADA0000000000"
    ruta = _salida(
        tmp_path,
        _linea_done(texto=f"Tarea lista. api_key={falsa}"),
        _linea_run_result(texto=f"Tarea lista. api_key={falsa}"),
    )

    resumen = monitorizar_compacto(ruta, max_espera=1, intervalo=0.01)

    assert "api_key=***" in resumen["respuesta"]
    assert falsa not in resumen["respuesta"]
    assert "INVENTADA" not in resumen["respuesta"]


def test_respuesta_se_trunca_con_marca(tmp_path):
    largo = "a" * (MAX_RESPUESTA_COMPACTA + 500)
    ruta = _salida(tmp_path, _linea_done(), _linea_run_result(texto=largo))

    resumen = monitorizar_compacto(ruta, max_espera=1, intervalo=0.01)

    assert len(resumen["respuesta"]) == MAX_RESPUESTA_COMPACTA + len("…[truncado]")
    assert resumen["respuesta"].endswith("…[truncado]")
    assert resumen["respuesta"].startswith("a" * 100)


def test_sin_hijo_cerrado_no_hay_respuesta(tmp_path):
    ruta = _salida(
        tmp_path,
        json.dumps({"type": "agent_event", "event": {"type": "iteration_start"}}),
    )

    resumen = monitorizar_compacto(ruta, max_espera=0, intervalo=0.01)

    assert resumen["completado"] is False
    assert resumen["estado"] == "en_curso"
    assert "respuesta" not in resumen
