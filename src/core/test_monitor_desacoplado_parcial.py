"""Pruebas hermeticas del monitor desacoplado (`--desacoplado`/`--estado`) y cierre parcial (S2.35)."""

from __future__ import annotations

import json
import time

import pytest

from src.core import (
    buzon_cola,
    buzon_ordenes,
    delegacion,
    monitor_desacoplado,
    presupuesto,
)
from src.core.monitor import monitorizar_compacto


def _meta(tmp_path, tag="c36q", agent_id="arquitecto-ecosistema"):
    panel = tmp_path / "ledger.jsonl"
    salida = tmp_path / f"deleg_{tag}.out.json"
    meta = tmp_path / f"deleg_{tag}.meta.json"
    clave = f"{tag}0000000000000000"
    meta.write_text(
        json.dumps(
            {
                "agent_id": agent_id,
                "provider": "openrouter",
                "model": "@preset/ejecutor-cohere-fp8",
                "clave": clave,
                "panel": str(panel),
                "pid": 4242,
                "ts": 1.0,
                "tope_usd": 0.08,
                "flujo": "iter-raiz",
                "max_iteraciones": 100,
            }
        ),
        encoding="utf-8",
    )
    return panel, salida, clave


def _ev_texto(texto, *, tipo="content_end", agent_id="agent_root", parent_id=None, accumulated=None):
    ev = {
        "type": tipo,
        "contentType": "text",
        "text": texto,
        "agentId": agent_id,
        "parentAgentId": parent_id,
    }
    if accumulated is not None:
        ev["accumulated"] = accumulated
    return json.dumps({"ts": "t", "type": "agent_event", "event": ev}, ensure_ascii=False)


def _ev_tool(
    tool_name,
    tool_input,
    *,
    call_id="call_1",
    tipo="content_start",
    output=None,
    agent_id="agent_root",
    parent_id=None,
):
    ev = {
        "type": tipo,
        "contentType": "tool",
        "toolName": tool_name,
        "toolCallId": call_id,
        "agentId": agent_id,
        "parentAgentId": parent_id,
    }
    if tipo == "content_start":
        ev["input"] = tool_input
    else:
        ev["output"] = output
    return json.dumps({"ts": "t", "type": "agent_event", "event": ev}, ensure_ascii=False)


def _ev_iter(n):
    return json.dumps(
        {"ts": "t", "type": "agent_event", "event": {"type": "iteration_start", "iteration": n}},
        ensure_ascii=False,
    )


def _ev_usage(costo, agent_id="agent_root"):
    return json.dumps(
        {
            "ts": "t",
            "type": "agent_event",
            "event": {"type": "usage", "totalCost": costo, "agentId": agent_id},
        },
        ensure_ascii=False,
    )


def _ev_done(texto="listo"):
    return json.dumps(
        {"ts": "t", "type": "agent_event", "event": {"type": "done", "reason": "completed", "text": texto}},
        ensure_ascii=False,
    )


# --- 1. Monitor desacoplado y --estado ---------------------------------------------------------


def test_monitor_desacoplado_escribe_archivo_y_no_bloquea(monkeypatch, tmp_path, capsys):
    salida = tmp_path / "deleg_aabbccddeeff.out.json"
    salida.write_text(_ev_iter(1) + "\n", encoding="utf-8")
    lanzados = []

    class _ProcFalso:
        pid = 9876

    def _popen_falso(cmd, **kwargs):
        lanzados.append((cmd, kwargs))
        return _ProcFalso()

    monkeypatch.setattr(monitor_desacoplado.subprocess, "Popen", _popen_falso)
    t0 = time.monotonic()
    rc = delegacion._main(
        [
            "--monitor",
            str(salida),
            "--compacto",
            "--desacoplado",
            "--espera-total",
            "1500",
        ]
    )
    duracion = time.monotonic() - t0

    assert rc == 0
    assert duracion < 1.0
    assert len(lanzados) == 1
    cmd_lanzado = lanzados[0][0]
    assert "--monitor-trabajador" in cmd_lanzado
    assert "--espera-total" in cmd_lanzado
    assert "1500.0" in cmd_lanzado

    ruta_mon = tmp_path / "deleg_aabbccddeeff.monitor.json"
    assert ruta_mon.exists()
    contenido = json.loads(ruta_mon.read_text(encoding="utf-8").strip())
    assert contenido["estado"] == "en_curso"
    assert contenido["completado"] is False

    impreso = json.loads(capsys.readouterr().out.strip())
    assert impreso["desacoplado"] is True
    assert impreso["pid_vigilante"] == 9876
    assert impreso["monitor"] == str(ruta_mon)


def test_monitor_estado_lee_en_curso_y_cerrado(tmp_path, capsys):
    salida = tmp_path / "deleg_1234567890ab.out.json"

    # Sin archivo todavia => {"estado": "en_curso"}
    rc0 = delegacion._main(["--monitor", str(salida), "--estado"])
    assert rc0 == 0
    assert json.loads(capsys.readouterr().out.strip()) == {"estado": "en_curso"}

    # Con archivo en_curso => devuelve la linea
    ruta_mon = tmp_path / "deleg_1234567890ab.monitor.json"
    ruta_mon.write_text(json.dumps({"estado": "en_curso", "completado": False}) + "\n", encoding="utf-8")
    rc1 = delegacion._main(["--monitor", str(salida), "--estado"])
    assert rc1 == 0
    assert json.loads(capsys.readouterr().out.strip())["estado"] == "en_curso"

    # Con archivo cerrado => devuelve la ultima linea cerrada
    linea_cerrada = {
        "estado": "completado_no_verificado",
        "completado": True,
        "respuesta": "Tarea completada.",
    }
    ruta_mon.write_text(
        json.dumps({"estado": "en_curso"}) + "\n" + json.dumps(linea_cerrada) + "\n",
        encoding="utf-8",
    )
    rc2 = delegacion._main(["--monitor", str(salida), "--estado"])
    assert rc2 == 0
    leido = json.loads(capsys.readouterr().out.strip())
    assert leido["estado"] == "completado_no_verificado"
    assert leido["respuesta"] == "Tarea completada."


def test_trabajador_monitor_espera_con_reloj_falso_y_escribe_compacto_atomico(tmp_path):
    salida = tmp_path / "deleg_trabajador1.out.json"
    salida.write_text(_ev_iter(1) + "\n", encoding="utf-8")
    reloj = {"t": 0.0}

    def dormir_falso(s):
        reloj["t"] += s
        if reloj["t"] >= 4.0:
            salida.write_text(_ev_iter(1) + "\n" + _ev_done("Listo tras espera larga") + "\n", encoding="utf-8")

    resumen = monitor_desacoplado.ejecutar_monitor_trabajador(
        salida,
        espera_total=1500,
        intervalo=2.0,
        clave="clave_t",
        dormir=dormir_falso,
        reloj=lambda: reloj["t"],
    )

    assert resumen["completado"] is True
    assert resumen["respuesta"] == "Listo tras espera larga"
    ruta_mon = tmp_path / "deleg_trabajador1.monitor.json"
    assert ruta_mon.exists()
    leido = json.loads(ruta_mon.read_text(encoding="utf-8").strip())
    assert leido == resumen


def test_monitor_sin_desacoplado_mantiene_comportamiento(tmp_path, capsys):
    salida = tmp_path / "deleg_normal01.out.json"
    salida.write_text(_ev_done("ok normal") + "\n", encoding="utf-8")

    rc = delegacion._main(["--monitor", str(salida), "--compacto", "--max-espera", "1"])

    assert rc == 0
    resumen = json.loads(capsys.readouterr().out.strip())
    assert resumen["completado"] is True
    assert resumen["respuesta"] == "ok normal"
    assert not (tmp_path / "deleg_normal01.monitor.json").exists()


# --- 2. Cierre parcial util en detenido_por_iteraciones y detenido_por_tope -------------------


def test_cierre_detenido_por_iteraciones_incluye_parcial_con_hijos_editados_y_texto(monkeypatch, tmp_path):
    _panel, salida, _clave = _meta(tmp_path, tag="root1", agent_id="arquitecto-ecosistema")
    # Un hijo cerrado (.cierre.json), otro en curso (.meta.json) y falsos tags sin meta/cierre.
    (tmp_path / "deleg_hijo11111111.cierre.json").write_text(
        json.dumps({"estado": "completado"}), encoding="utf-8"
    )
    (tmp_path / "deleg_hijo22222222.meta.json").write_text(
        json.dumps({"agent_id": "programador"}), encoding="utf-8"
    )
    falsa_clave = "sk-or-v1-SECRETOFAKE123456"
    texto_largo = ("Avance del arquitecto antes del corte. " * 25) + f" api_key={falsa_clave}"
    lineas = [
        _ev_iter(1),
        _ev_texto("Texto de subagente que NO debe copiarse", agent_id="sub_1", parent_id="agent_root"),
        _ev_tool(
            "run_commands",
            {
                "commands": [
                    "python -m src.core.delegacion --monitor logs/deleg_hijo11111111.out.json",
                    "echo deleg_demoD3.out.json deleg_02a053b9771a.out.json",
                ]
            },
            call_id="c1",
        ),
        _ev_tool(
            "run_commands",
            {"commands": ["echo listo"]},
            call_id="c1",
            tipo="content_end",
            output=[{"query": "python -m src.core.delegacion --agent programador", "result": '{"salida": "logs/deleg_hijo22222222.out.json"}'}],
        ),
        _ev_tool("editor", {"path": "docs/encargo_36q.md"}, call_id="c2"),
        _ev_tool("editor", {"path": "docs/encargo_36q.md"}, call_id="c2", tipo="content_end", output="ok"),
        _ev_tool("read_files", {"files": [{"path": "README.md"}]}, call_id="c3"),
        _ev_usage(0.045),
        _ev_texto(texto_largo, agent_id="agent_root", parent_id=None),
    ]
    salida.write_text("\n".join(lineas) + "\n", encoding="utf-8")
    presupuesto.detener_por_iteraciones(salida, 4242, 101, 100, detener=lambda _pid: True)

    cierre = delegacion.cerrar_despacho(salida)

    assert cierre["estado"] == "detenido_por_iteraciones"
    parcial = cierre["parcial"]
    assert parcial["incompleto"] is True
    assert parcial["iteraciones"] == 101
    assert parcial["herramientas"] == {"run_commands": 1, "editor": 1, "read_files": 1}
    assert parcial["archivos_editados"] == ["docs/encargo_36q.md"]
    assert parcial["hijos"] == [
        {"tag": "hijo11111111", "salida": "deleg_hijo11111111.out.json", "estado": "completado"},
        {"tag": "hijo22222222", "salida": "deleg_hijo22222222.out.json", "estado": None},
    ]
    assert parcial["ultimo_texto"] is not None
    assert len(parcial["ultimo_texto"]) <= 600
    assert parcial["ultimo_texto"].endswith("…[truncado]")
    assert falsa_clave not in parcial["ultimo_texto"]
    assert "subagente" not in parcial["ultimo_texto"]


def test_cierre_detenido_por_tope_incluye_parcial(tmp_path):
    _panel, salida, _clave = _meta(tmp_path, tag="tope1", agent_id="programador")
    lineas = [
        _ev_iter(1),
        _ev_iter(2),
        _ev_tool("editor", {"path": "src/core/cierre.py"}, call_id="ed1"),
        _ev_usage(0.09),
        _ev_texto("Editando cierre.py con clave api_key=TOKEN12345", tipo="content_start", accumulated="Editando cierre.py con clave api_key=TOKEN12345"),
    ]
    salida.write_text("\n".join(lineas) + "\n", encoding="utf-8")
    presupuesto.detener_por_tope(salida, 4242, 0.09, 0.08, detener=lambda _pid: True)

    cierre = delegacion.cerrar_despacho(salida)

    assert cierre["estado"] == "detenido_por_tope"
    parcial = cierre["parcial"]
    assert parcial["incompleto"] is True
    assert parcial["iteraciones"] == 2
    assert parcial["herramientas"] == {"editor": 1}
    assert parcial["archivos_editados"] == ["src/core/cierre.py"]
    assert "api_key=***" in parcial["ultimo_texto"]
    assert "TOKEN12345" not in parcial["ultimo_texto"]


def test_parcial_y_monitor_y_buzon_ocultan_texto_para_consulta_genealogia(monkeypatch, tmp_path):
    _panel, salida, clave = _meta(tmp_path, tag="gen1", agent_id="consulta-genealogia")
    secreto_gen = "Datos privados del arbol familiar de prueba"
    salida.write_text(
        _ev_iter(1) + "\n" + _ev_texto(secreto_gen) + "\n",
        encoding="utf-8",
    )
    presupuesto.detener_por_iteraciones(salida, 4242, 61, 60, detener=lambda _pid: True)

    cierre = delegacion.cerrar_despacho(salida)
    assert cierre["parcial"]["incompleto"] is True
    assert cierre["parcial"]["ultimo_texto"] is None
    assert secreto_gen not in json.dumps(cierre, ensure_ascii=False)

    resumen = monitorizar_compacto(salida, max_espera=0, intervalo=0.01, clave=clave)
    assert resumen["estado"] == "detenido_por_iteraciones"
    assert resumen["incompleto"] is True
    assert "INCOMPLETO: cortado por iteraciones" in resumen["respuesta"]
    assert secreto_gen not in json.dumps(resumen, ensure_ascii=False)

    # Buzon con consulta-genealogia: tampoco copia texto del hijo aunque venga en el monitor.
    db_path = tmp_path / "buzon.db"
    monkeypatch.setenv("ECOSISTEMA_DB_BUZON", str(db_path))
    enc = buzon_cola.encolar(origen="cli", texto="consulta genealogia", rol="consulta-genealogia")
    orden = buzon_cola.tomar_siguiente()
    assert orden["id"] == enc["orden"]["id"]
    cerrada = buzon_ordenes._procesar_orden(
        orden,
        despachar=lambda *a, **k: {"pid": 1, "salida": str(salida), "clave": clave},
        monitorear=lambda *a, **k: {**resumen, "parcial": {**resumen["parcial"], "ultimo_texto": secreto_gen}},
    )
    assert cerrada["estado"] == buzon_cola.ERROR
    assert cerrada["detalle"] == "detenido_por_iteraciones"
    assert "INCOMPLETO: cortado por iteraciones" in cerrada["respuesta"]
    assert secreto_gen not in cerrada["respuesta"]


def test_monitor_compacto_y_buzon_muestran_parcial_en_detenido_por_iteraciones(monkeypatch, tmp_path):
    _panel, salida, clave = _meta(tmp_path, tag="arq2", agent_id="arquitecto-ecosistema")
    (tmp_path / "deleg_prog999.cierre.json").write_text(json.dumps({"estado": "completado"}), encoding="utf-8")
    lineas = [
        _ev_iter(1),
        _ev_tool("run_commands", {"commands": ["python -m src.core.delegacion --monitor logs/deleg_prog999.out.json"]}),
        _ev_tool("editor", {"path": "BACKLOG.md"}),
        _ev_texto("E1b verificado; falta escribir la bitacora final."),
    ]
    salida.write_text("\n".join(lineas) + "\n", encoding="utf-8")
    presupuesto.detener_por_iteraciones(salida, 4242, 101, 100, detener=lambda _pid: True)

    resumen = monitorizar_compacto(salida, max_espera=0, intervalo=0.01, clave=clave)

    assert resumen["completado"] is False
    assert resumen["estado"] == "detenido_por_iteraciones"
    assert resumen["incompleto"] is True
    assert "INCOMPLETO: cortado por iteraciones" in resumen["respuesta"]
    assert "deleg_prog999.out.json (completado)" in resumen["respuesta"]
    assert "BACKLOG.md" in resumen["respuesta"]
    assert "E1b verificado; falta escribir la bitacora final." in resumen["respuesta"]

    # Buzon para rol normal: incluye la marca y el parcial en la respuesta cerrada.
    monkeypatch.setenv("ECOSISTEMA_DB_BUZON", str(tmp_path / "buzon_ok.db"))
    buzon_cola.encolar(origen="cli", texto="audita arquitectura", rol="arquitecto-ecosistema")
    orden = buzon_cola.tomar_siguiente()
    cerrada = buzon_ordenes._procesar_orden(
        orden,
        despachar=lambda *a, **k: {"pid": 2, "salida": str(salida), "clave": clave},
        monitorear=lambda *a, **k: resumen,
    )
    assert cerrada["estado"] == buzon_cola.ERROR
    assert cerrada["detalle"] == "detenido_por_iteraciones"
    assert "INCOMPLETO: cortado por iteraciones" in cerrada["respuesta"]
    assert "E1b verificado; falta escribir la bitacora final." in cerrada["respuesta"]
    assert "deleg_prog999.out.json (completado)" in cerrada["respuesta"]


def test_monitor_estado_devuelve_rc_5_si_procedencia_rechazada(tmp_path, capsys):
    salida = tmp_path / "deleg_badproc.out.json"
    ruta_mon = tmp_path / "deleg_badproc.monitor.json"
    ruta_mon.write_text(
        json.dumps(
            {
                "estado": "procedencia_rechazada",
                "completado": False,
                "clave": "badproc",
                "procedencia": "MISMATCH",
            }
        )
        + "\n",
        encoding="utf-8",
    )

    rc = delegacion._main(["--monitor", str(salida), "--estado"])

    capturado = capsys.readouterr()
    assert rc == delegacion.RC_PROCEDENCIA_RECHAZADA == 5
    assert "AVISO: procedencia rechazada" in capturado.err


def test_monitor_compacto_en_detenido_por_tope_muestra_marca_tope(tmp_path):
    _panel, salida, clave = _meta(tmp_path, tag="tope2", agent_id="programador")
    salida.write_text(_ev_iter(1) + "\n" + _ev_texto("Avance antes del tope") + "\n", encoding="utf-8")
    presupuesto.detener_por_tope(salida, 4242, 0.09, 0.08, detener=lambda _pid: True)

    resumen = monitorizar_compacto(salida, max_espera=0, intervalo=0.01, clave=clave)

    assert resumen["estado"] == "detenido_por_tope"
    assert resumen["incompleto"] is True
    assert "INCOMPLETO: cortado por tope" in resumen["respuesta"]
    assert "Avance antes del tope" in resumen["respuesta"]


def test_cli_desacoplado_sin_monitor_falla_en_argparse():
    with pytest.raises(SystemExit) as exc:
        delegacion._main(["--desacoplado"])
    assert exc.value.code == 2

