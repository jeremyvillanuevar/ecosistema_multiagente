"""Pruebas hermeticas de cascada detached y cierre agy detached (Paso 6, costo US$0).

Motores 100% simulados (sin procesos reales, sin red y sin tocar shared/db ni logs reales):
- `agy` detached con JSON unico valido no es `muerte_silenciosa_sin_done` y cierra `completado`.
- `agy` detached con salida vacia, truncada o con error si es fallo / muerte silenciosa.
- Despacho detached bajo `politica=cascada` guarda `.cascada.json` y continua al siguiente paso
  ante causa reintentable (idempotente via `continuacion_lanzada`).
- Barrera de seguridad, topes y cuotas agotadas en tier `mid` NO continuan a Cline/OpenRouter
  (en `mid`, cuota Gemini agotada salta a `claude-sonnet-5-5-low` y se detiene si Claude tambien se agota).
- `flujo.py`, `buzon_ordenes.py` y `monitor_desacoplado.py` siguen el nuevo despacho al continuar.
"""

from __future__ import annotations

import json
import subprocess
from contextlib import closing
from pathlib import Path

import pytest

from src.core import (
    bolsas_motores,
    buzon_cola,
    buzon_ordenes,
    buzon_telegram,
    cierre,
    contexto_workspace,
    flujo,
    huerfanos_despacho,
    ledger,
    lock_workspace,
    monitor,
    monitor_desacoplado,
    presupuesto,
    runner,
    salud,
)
from src.core.enrutador import METODO_SEMANTICO, Decision
from src.core.eventos import buscar_evento_done
from src.core.guardrails_contratos import DELIMITADOR_FIN, DELIMITADOR_INICIO


def _cuotas_disponibles() -> dict:
    return {
        "ok": True,
        "error": None,
        "buckets_por_bolsa": {
            "agy-gemini": {
                "disponible": True,
                "motivo": "ok",
                "buckets": [
                    {
                        "id": "gemini-5h",
                        "window": "5h",
                        "remaining_fraction": 0.9,
                        "reset_time": "2027-01-01T23:00:00Z",
                    }
                ],
            },
            "agy-claude": {
                "disponible": True,
                "motivo": "ok",
                "buckets": [
                    {
                        "id": "3p-5h",
                        "window": "5h",
                        "remaining_fraction": 0.9,
                        "reset_time": "2027-01-01T23:00:00Z",
                    }
                ],
            },
        },
    }


def _aislar_entorno(monkeypatch, tmp_path: Path) -> tuple[Path, Path]:
    panel = tmp_path / "ledger.jsonl"
    logs = tmp_path / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("ECOSISTEMA_DELEGATION_LEDGER", str(panel))
    monkeypatch.setenv("ECOSISTEMA_DELEGATION_LOGS_DIR", str(logs))
    monkeypatch.setenv("ECOSISTEMA_AGY_ESTADO", str(tmp_path / "agy_estado.json"))
    monkeypatch.setenv("ECOSISTEMA_POLITICA_MOTOR", "cascada")
    monkeypatch.delenv("ECOSISTEMA_DELEGATION_DEPTH", raising=False)
    monkeypatch.setattr("src.core.cierre.registrar_procedencia", lambda *a, **k: None)
    monkeypatch.setattr("src.core.runner.registrar_procedencia", lambda *a, **k: None)
    monkeypatch.setattr(contexto_workspace, "verificar_hooks_agy", lambda *a, **k: None)
    monkeypatch.setattr(bolsas_motores, "leer_cuotas_agy", lambda *a, **k: _cuotas_disponibles())
    return panel, logs


def _escribir_grupo_agy(
    logs: Path,
    panel: Path,
    tag: str,
    contenido_out: str,
    *,
    agent_id: str = "programador",
    model: str = "gemini-4-neon-medium",
    pid: int = 91001,
) -> tuple[Path, str]:
    clave = f"{tag}00000000000000000000"
    out_path = logs / f"deleg_{tag}.out.json"
    meta_path = logs / f"deleg_{tag}.meta.json"
    out_path.write_text(contenido_out, encoding="utf-8")
    meta_path.write_text(
        json.dumps(
            {
                "agent_id": agent_id,
                "provider": "agy",
                "model": model,
                "motor": "agy",
                "bolsa_id": "agy-gemini",
                "politica": "cascada",
                "clave": clave,
                "panel": str(panel),
                "pid": pid,
                "ts": 1000.0,
            }
        ),
        encoding="utf-8",
    )
    ledger.anotar_despacho(
        clave,
        panel,
        ahora=1000.0,
        estado="lanzado",
        extra={"agent_id": agent_id, "pid": pid, "salida": str(out_path), "motor": "agy"},
    )
    return out_path, clave


# --- 1. agy detached valido vs salida vacia / truncada / error ---------------------------------


def test_agy_detached_json_valido_no_es_muerte_silenciosa_y_cierra_completado(monkeypatch, tmp_path):
    panel, logs = _aislar_entorno(monkeypatch, tmp_path)
    payload_ok = json.dumps(
        {
            "status": "SUCCESS",
            "model": "gemini-4-neon-medium",
            "response": "Cambio aplicado y pruebas en verde.",
            "stats": {
                "models": {
                    "gemini-4-neon-medium": {
                        "tokens": {"prompt": 120, "cached": 60, "candidates": 40},
                        "api": {"totalRequests": 2, "totalLatencyMs": 1400},
                    }
                }
            },
        },
        ensure_ascii=False,
    )
    out_path, clave = _escribir_grupo_agy(logs, panel, "agyok1", payload_ok, pid=91001)
    monkeypatch.setattr(presupuesto, "pid_vivo", lambda _pid: False)
    lock_workspace.adquirir_lock_workspace(
        pid=91001, agent_id="programador", clave=clave, salida=out_path
    )

    evento = buscar_evento_done(out_path)
    assert evento is not None
    assert evento["motor"] == "agy"
    assert evento["texto"] == "Cambio aplicado y pruebas en verde."

    inv = huerfanos_despacho.inventariar(logs, pid_vivo=lambda _pid: False)
    assert inv["resumen"]["muerte_silenciosa"] == 0
    assert inv["resumen"]["con_done_sin_cierre"] == 1
    assert huerfanos_despacho.detectar(logs, pid_vivo=lambda _pid: False) == []

    resumen_salud = salud.leer_grupos_deleg(logs, pid_vivo=lambda _pid: False)
    assert resumen_salud["muerte_silenciosa"] == 0

    assert ledger.recuperar_despacho_muerto(clave, panel, ahora=1010.0) is False

    # lock_workspace detecta PID muerto con done agy valido -> cierra completado (no muerte silenciosa).
    assert lock_workspace.verificar_lock_workspace() is None
    cierre_disco = json.loads((logs / "deleg_agyok1.cierre.json").read_text(encoding="utf-8"))
    assert cierre_disco["estado"] == "completado"
    assert cierre_disco["verificado"] is True
    assert cierre_disco.get("motivo") != "muerte_silenciosa_sin_done"
    assert cierre_disco["inputTokens"] == 120
    assert cierre_disco["cacheReadTokens"] == 60
    assert cierre_disco["outputTokens"] == 40
    assert cierre_disco["iterations"] == 2
    assert cierre_disco["totalCost"] == 0.0

    ultimo_ledger = ledger.leer_ledger(panel)[-1]
    assert ultimo_ledger["estado"] == "completado"
    assert ultimo_ledger["clave"] == clave

    compacto = monitor.monitorizar_compacto(out_path, max_espera=0, intervalo=0.01, clave=clave)
    assert compacto["completado"] is True
    assert compacto["estado"] == "completado"
    assert compacto["respuesta"] == "Cambio aplicado y pruebas en verde."


@pytest.mark.parametrize(
    ("tag", "contenido"),
    [
        ("vacio", ""),
        ("trunc", '{"status": "SUCCESS", "response": "texto incom'),
        ("error", '{"status": "ERROR", "error": "rate limit exceeded", "response": ""}'),
        ("resp_vacia", '{"status": "SUCCESS", "response": "   "}'),
    ],
)
def test_agy_detached_salida_vacia_truncada_o_error_es_fallo(monkeypatch, tmp_path, tag, contenido):
    panel, logs = _aislar_entorno(monkeypatch, tmp_path)
    out_path, clave = _escribir_grupo_agy(logs, panel, f"bad{tag}", contenido, pid=91002)
    monkeypatch.setattr(presupuesto, "pid_vivo", lambda _pid: False)

    assert buscar_evento_done(out_path) is None
    assert len(huerfanos_despacho.detectar(logs, pid_vivo=lambda _pid: False)) == 1
    assert salud.leer_grupos_deleg(logs, pid_vivo=lambda _pid: False)["muerte_silenciosa"] == 1

    cierre_res = cierre.cerrar_despacho(out_path, gracia=0.0, continuar_cascada=False)
    assert cierre_res is not None
    assert cierre_res["estado"] == "fallido"
    assert cierre_res["verificado"] is False

    # Tambien verificar que lock_workspace cierra como muerte_silenciosa_sin_done si no hay cierre previo.
    (logs / f"deleg_bad{tag}.cierre.json").unlink()
    lock_workspace.adquirir_lock_workspace(
        pid=91002, agent_id="programador", clave=clave, salida=out_path
    )
    assert lock_workspace.verificar_lock_workspace() is None
    cierre_lock = json.loads((logs / f"deleg_bad{tag}.cierre.json").read_text(encoding="utf-8"))
    assert cierre_lock["estado"] == "fallido"
    assert cierre_lock["motivo"] == "muerte_silenciosa_sin_done"


# --- 2. Continuacion de cascada detached (runner + monitor + cierre + idempotencia) ------------


class _PopenEnCurso:
    """Hijo simulado que excede la ventana `--espera` y queda corriendo."""

    def __init__(self, pid: int):
        self.pid = pid
        self.returncode = None

    def wait(self, timeout=None):
        raise subprocess.TimeoutExpired(cmd="agy", timeout=timeout)

    def poll(self):
        return None


def test_detached_fallo_reintentable_persiste_contexto_y_continua_cascada_idempotente(
    monkeypatch, tmp_path
):
    _panel, _logs = _aislar_entorno(monkeypatch, tmp_path)
    pids_vivos: set[int] = set()
    comandos_lanzados: list[list[str]] = []
    siguiente_pid = [51001]

    def _popen_falso(cmd, **kwargs):
        # El vigilante de presupuesto no debe interferir con el conteo de hijos agy.
        if len(cmd) >= 3 and cmd[1] == "-m" and cmd[2] == "src.core.presupuesto":
            return _PopenEnCurso(99000)
        pid = siguiente_pid[0]
        siguiente_pid[0] += 1
        pids_vivos.add(pid)
        comandos_lanzados.append(list(cmd))
        return _PopenEnCurso(pid)

    monkeypatch.setattr(runner.subprocess, "Popen", _popen_falso)
    monkeypatch.setattr(monitor.subprocess, "Popen", _popen_falso)
    monkeypatch.setattr(presupuesto, "pid_vivo", lambda pid: int(pid) in pids_vivos)
    monkeypatch.setattr(runner, "GRACIA_CIERRE_VENTANA", 0.0)

    # 1) Lanzamiento inicial detached: queda corriendo en agy-gemini/gemini-4-neon-medium.
    res1 = runner.lanzar_agente_rol(
        "programador",
        "implementa una mejora acotada en el modulo",
        detach=True,
        espera=0.2,
        politica="cascada",
    )
    assert res1["detached"] is True
    assert res1["completado"] is False
    assert res1["bolsa_id"] == "agy-gemini"
    assert res1["model"] == "gemini-4-neon-medium"
    out1 = Path(res1["salida"])
    cascada1 = out1.with_name(out1.name.replace(".out.json", ".cascada.json"))
    assert cascada1.is_file()
    ctx1 = bolsas_motores.cargar_contexto_cascada(out1)
    assert ctx1 is not None
    assert ctx1["politica"] == "cascada"
    assert ctx1["seleccion"]["model"] == "gemini-4-neon-medium"

    # 2) El hijo 1 muere con respuesta vacia (causa reintentable en cascada mid -> gemini-4-neon-high).
    out1.write_text(json.dumps({"status": "SUCCESS", "response": ""}), encoding="utf-8")
    pids_vivos.discard(res1["pid"])

    mon1 = monitor.monitorizar_salida(out1, max_espera=1, intervalo=0.01, clave=res1["clave"])
    assert mon1["completado"] is False
    assert mon1["estado"] == "fallido"
    assert "cascada_continuada" in mon1
    cont = mon1["cascada_continuada"]
    assert cont["bolsa_id"] == "agy-gemini"
    assert cont["model"] == "gemini-4-neon-high"
    assert cont["salida"] and cont["salida"] != str(out1)
    assert len(comandos_lanzados) == 2

    # 3) Idempotencia: repetir `continuar_cascada_detached` y `cerrar_despacho` NO lanza un 3er hijo.
    rep_cont = bolsas_motores.continuar_cascada_detached(out1)
    assert rep_cont["continuado"] is False
    assert rep_cont["motivo"] == "ya_continuado"
    cierre.cerrar_despacho(out1, gracia=0.0)
    assert len(comandos_lanzados) == 2

    # 4) El hijo 2 también persistio su contexto de cascada con ambos intentos y cierra completado.
    out2 = Path(cont["salida"])
    ctx2 = bolsas_motores.cargar_contexto_cascada(out2)
    assert ctx2 is not None
    assert len(ctx2["estado_fb"]["intentos_motor"]) == 2
    out2.write_text(
        json.dumps(
            {
                "status": "SUCCESS",
                "model": "gemini-4-neon-high",
                "response": "Mejora aplicada en el segundo intento.",
            }
        ),
        encoding="utf-8",
    )
    pids_vivos.discard(cont["pid"])
    mon2 = monitor.monitorizar_compacto(out2, max_espera=1, intervalo=0.01, clave=cont["clave"])
    assert mon2["completado"] is True
    assert mon2["estado"] == "completado"
    assert mon2["respuesta"] == "Mejora aplicada en el segundo intento."


# --- 3. Cortes duros: barrera de seguridad, cuota mid agotada y tope NO continuan a Cline ------


def _preparar_contexto_detached(
    logs: Path,
    panel: Path,
    tag: str,
    *,
    agent_id: str,
    contenido_out: str,
    contenido_err: str = "",
) -> Path:
    seleccion = bolsas_motores.resolver_motor_rol(
        agent_id, politica_override="cascada", cuotas=_cuotas_disponibles(), persistir_breaker=False
    )
    estado_fb = bolsas_motores.iniciar_estado_fallback(None, None, task="tarea de prueba")
    bolsas_motores.registrar_intento_motor(estado_fb, seleccion)
    out_path, clave = _escribir_grupo_agy(
        logs,
        panel,
        tag,
        contenido_out,
        agent_id=agent_id,
        model=str(seleccion["model"]),
        pid=92001,
    )
    err_path = logs / f"deleg_{tag}.err.txt"
    if contenido_err:
        err_path.write_text(contenido_err, encoding="utf-8")
    bolsas_motores.guardar_contexto_cascada(
        out_path,
        seleccion,
        estado_fb,
        task="tarea de prueba",
        clave=clave,
        panel=panel,
        ruta_error=err_path,
    )
    return out_path


def test_detached_barrera_seguridad_no_continua_a_cline(monkeypatch, tmp_path):
    panel, logs = _aislar_entorno(monkeypatch, tmp_path)
    monkeypatch.setattr(presupuesto, "pid_vivo", lambda _pid: False)
    # Tier low (`documentador`) SI tiene `openrouter` en su cascada: una barrera debe cortarlo.
    out_path = _preparar_contexto_detached(
        logs,
        panel,
        "seg01",
        agent_id="documentador",
        contenido_out=json.dumps(
            {
                "status": "SUCCESS",
                "response": "Bloqueado.",
                "denied_actions": [
                    {"action": "write_file(.env)", "reason": "Denied by guard_agy: secretos"}
                ],
            }
        ),
    )
    llamados: list[tuple] = []
    cierre_res = cierre.cerrar_despacho(
        out_path, gracia=0.0, lanzar_fn=lambda *a, **k: llamados.append((a, k)) or {}
    )
    assert cierre_res is not None
    assert cierre_res["estado"] == "fallido"
    assert cierre_res.get("escalar") is True
    assert "cascada_continuada" not in cierre_res
    assert llamados == []


def test_detached_cuota_mid_agotada_no_continua_a_cline(monkeypatch, tmp_path):
    panel, logs = _aislar_entorno(monkeypatch, tmp_path)
    monkeypatch.setattr(presupuesto, "pid_vivo", lambda _pid: False)
    # Tier mid (`programador`): ante cuota Gemini agotada salta directo a claude-sonnet-5-5-low (sin rotar Gemini ni Cline).
    out_path = _preparar_contexto_detached(
        logs,
        panel,
        "cuotamid",
        agent_id="programador",
        contenido_out=json.dumps(
            {
                "status": "ERROR",
                "error": "You have exhausted your capacity on this model. Quota exceeded.",
            }
        ),
        contenido_err="Error 429: quota exhausted for Gemini Models",
    )
    llamados_ok: list[dict] = []
    cont_ok = bolsas_motores.continuar_cascada_detached(
        out_path,
        cuotas=_cuotas_disponibles(),
        lanzar_fn=lambda *a, **k: llamados_ok.append(dict(k))
        or {"salida": str(logs / "deleg_cuotamid2.out.json"), "completado": False, "detached": True},
    )
    assert cont_ok["continuado"] is True
    assert len(llamados_ok) == 1
    assert llamados_ok[0]["bolsa"] == "agy-claude"
    assert llamados_ok[0]["modelo"] == "claude-sonnet-5-5-low"

    # Si Claude tambien esta agotado en mid, detiene y escala sin llamar a Cline/OpenRouter.
    out_path_ambos = _preparar_contexto_detached(
        logs,
        panel,
        "cuotamid2",
        agent_id="programador",
        contenido_out=json.dumps(
            {
                "status": "ERROR",
                "error": "You have exhausted your capacity on this model. Quota exceeded.",
            }
        ),
        contenido_err="Error 429: quota exhausted for Gemini Models",
    )
    cuotas_sin_claude = _cuotas_disponibles()
    cuotas_sin_claude["buckets_por_bolsa"]["agy-claude"]["disponible"] = False
    cuotas_sin_claude["buckets_por_bolsa"]["agy-claude"]["motivo"] = "cuota_baja_piso:3p-5h=0.01<10%"
    llamados_fail: list[tuple] = []
    cont = bolsas_motores.continuar_cascada_detached(
        out_path_ambos,
        cuotas=cuotas_sin_claude,
        lanzar_fn=lambda *a, **k: llamados_fail.append((a, k)) or {},
    )
    assert cont["continuado"] is False
    assert cont["escalar"] is True
    assert cont["motivo_clasificado"] == bolsas_motores.MOTIVO_FALLBACK_CUOTA
    assert llamados_fail == []


def test_detached_detenido_por_tope_no_continua(monkeypatch, tmp_path):
    panel, logs = _aislar_entorno(monkeypatch, tmp_path)
    monkeypatch.setattr(presupuesto, "pid_vivo", lambda _pid: False)
    out_path = _preparar_contexto_detached(
        logs,
        panel,
        "tope01",
        agent_id="documentador",
        contenido_out="",
    )
    presupuesto.detener_por_tope(out_path, 92001, 0.09, 0.05, detener=lambda _pid: True)
    llamados: list[tuple] = []
    cierre_res = cierre.cerrar_despacho(
        out_path, gracia=0.0, lanzar_fn=lambda *a, **k: llamados.append((a, k)) or {}
    )
    assert cierre_res is not None
    assert cierre_res["estado"] == "detenido_por_tope"
    assert cierre_res.get("escalar") is True
    assert "cascada_continuada" not in cierre_res
    assert llamados == []


# --- 4. flujo.py, buzon_ordenes.py y monitor_desacoplado siguen el nuevo despacho --------------


def test_flujo_sigue_nuevo_despacho_en_cascada_y_respeta_max_despachos(monkeypatch, tmp_path):
    panel, logs = _aislar_entorno(monkeypatch, tmp_path)
    monkeypatch.setattr(presupuesto, "pid_vivo", lambda _pid: False)

    out1 = _preparar_contexto_detached(
        logs,
        panel,
        "flujo01",
        agent_id="documentador",
        contenido_out=json.dumps({"status": "SUCCESS", "response": ""}),
    )
    out2 = logs / "deleg_flujo02.out.json"
    out2.write_text(
        json.dumps(
            {
                "status": "SUCCESS",
                "model": "gemini-4-neon-medium",
                "response": "Documento actualizado con exito.",
            }
        ),
        encoding="utf-8",
    )

    plan_json = (
        f"{DELIMITADOR_INICIO}\n"
        + json.dumps(
            {
                "pasos": [
                    {
                        "id": "p1",
                        "rol": "documentador",
                        "tipo_tarea": "documentacion",
                        "encargo": "actualiza guia de uso",
                        "depende_de": [],
                        "contexto_de": [],
                        "requiere_nivel_2": False,
                    }
                ]
            }
        )
        + f"\n{DELIMITADOR_FIN}"
    )

    despachos_hechos: list[dict] = []
    esperas_hechas: list[str] = []

    def _despachar(rol, tarea, **kwargs):
        despachos_hechos.append({"rol": rol, "bolsa": kwargs.get("bolsa"), "modelo": kwargs.get("modelo")})
        if rol == flujo.ROL_PLANIFICADOR:
            return {"clave": "plan0001", "salida": str(logs / "deleg_plan0001.out.json"), "completado": False}
        if len(despachos_hechos) == 2:
            return {"clave": "flujo0100000000000000000", "salida": str(out1), "pid": 92001, "completado": False}
        return {
            "clave": "flujo0200000000000000000",
            "salida": str(out2),
            "pid": 92002,
            "completado": False,
            "bolsa_id": kwargs.get("bolsa"),
            "model": kwargs.get("modelo"),
        }

    def _esperar(salida, **kwargs):
        esperas_hechas.append(str(salida))
        if "plan0001" in str(salida):
            return {"completado": True, "estado": "completado", "respuesta": plan_json, "costo_usd": 0.0}
        if str(salida) == str(out1):
            c1 = cierre.cerrar_despacho(out1, gracia=0.0, continuar_cascada=False)
            return {"completado": False, "estado": c1["estado"], "cierre": c1, "costo_usd": 0.0}
        return {
            "completado": True,
            "estado": "completado",
            "respuesta": "Documento actualizado con exito.",
            "costo_usd": 0.0,
        }

    estado = flujo.ejecutar(
        "actualiza la guia",
        despachar=_despachar,
        esperar=_esperar,
        estado_git=lambda: "",
    )

    assert estado.estado == flujo.ESTADO_COMPLETADO
    assert estado.despachos == 3  # 1 planificador + 1 intento fallido + 1 continuacion exitosa
    assert len(estado.pasos) == 1
    assert estado.pasos[0].estado == "completado"
    assert "Documento actualizado con exito." in estado.pasos[0].respuesta
    assert str(out1) in esperas_hechas
    assert str(out2) in esperas_hechas

    # Respetar max_despachos: si solo queda 1 cupo, NO lanza la continuacion.
    out_lim = _preparar_contexto_detached(
        logs,
        panel,
        "flujolim",
        agent_id="documentador",
        contenido_out=json.dumps({"status": "SUCCESS", "response": ""}),
    )
    llamadas_lim: list[dict] = []

    def _desp_lim(rol, tarea, **kwargs):
        llamadas_lim.append({"rol": rol, **kwargs})
        return {"clave": "flujolim000000000000", "salida": str(out_lim), "pid": 92001, "completado": False}

    def _esp_lim(salida, **kwargs):
        c_lim = cierre.cerrar_despacho(out_lim, gracia=0.0, continuar_cascada=False)
        return {"completado": False, "estado": c_lim["estado"], "cierre": c_lim, "costo_usd": 0.0}

    res_lim = flujo._despachar_y_esperar(
        "documentador",
        "tarea limite",
        despachar=_desp_lim,
        esperar=_esp_lim,
        flujo_id="f-lim",
        tope_usd=0.05,
        max_espera=1.0,
        intervalo=0.01,
        max_despachos_restantes=1,
    )
    assert res_lim["ok"] is False
    assert res_lim["despachos_usados"] == 1
    assert len(llamadas_lim) == 1


def test_buzon_actualiza_orden_en_curso_y_sigue_nuevo_despacho_en_cascada(monkeypatch, tmp_path):
    panel, logs = _aislar_entorno(monkeypatch, tmp_path)
    monkeypatch.setenv("ECOSISTEMA_DB_BUZON", str(tmp_path / "buzon.db"))
    monkeypatch.setenv("ECOSISTEMA_BUZON_PID", str(tmp_path / "buzon.pid"))
    monkeypatch.setenv(buzon_ordenes._ENV_HILOS, str(tmp_path / "buzon_hilos.json"))
    monkeypatch.setenv(buzon_telegram.ENV_SIN_DOTENV, "1")
    monkeypatch.setattr(presupuesto, "pid_vivo", lambda _pid: False)

    out1 = _preparar_contexto_detached(
        logs,
        panel,
        "buzon01",
        agent_id="documentador",
        contenido_out=json.dumps({"status": "SUCCESS", "response": ""}),
    )
    out2 = logs / "deleg_buzon02.out.json"
    out2.write_text(
        json.dumps(
            {
                "status": "SUCCESS",
                "model": "gemini-4-neon-medium",
                "response": "Orden completada tras cascada.",
            }
        ),
        encoding="utf-8",
    )

    enc = buzon_cola.encolar(origen="cli", texto="actualiza doc", rol="documentador")
    orden = buzon_cola.tomar_siguiente()
    assert orden["id"] == enc["orden"]["id"]

    despachos: list[dict] = []
    monitoreos: list[dict] = []
    estado_intermedio_en_db: list[dict] = []

    def _despachar(rol, tarea, **kwargs):
        despachos.append({"rol": rol, "bolsa": kwargs.get("bolsa"), "modelo": kwargs.get("modelo")})
        if len(despachos) == 1:
            return {"clave": "buzon0100000000000000", "salida": str(out1), "pid": 7101, "completado": False}
        return {
            "clave": "buzon0200000000000000",
            "salida": str(out2),
            "pid": 7102,
            "completado": False,
            "bolsa_id": kwargs.get("bolsa"),
            "model": kwargs.get("modelo"),
        }

    def _monitorear(salida, **kwargs):
        monitoreos.append({"salida": str(salida), "clave": kwargs.get("clave")})
        if str(salida) == str(out1):
            c1 = cierre.cerrar_despacho(out1, gracia=0.0, continuar_cascada=False)
            return {"completado": False, "estado": c1["estado"], "cierre": c1, "costo_usd": 0.0}
        # Al esperar el 2do despacho, la orden en SQLite debe seguir EN_PROCESO con el nuevo pid/salida.
        with closing(buzon_cola.conectar()) as con:
            fila = dict(con.execute("SELECT * FROM ordenes WHERE id = ?", (orden["id"],)).fetchone())
            estado_intermedio_en_db.append(fila)
        return {
            "completado": True,
            "estado": "completado",
            "costo_usd": 0.0,
            "respuesta": "Orden completada tras cascada.",
        }

    cerrada = buzon_ordenes._procesar_orden(
        orden,
        despachar=_despachar,
        monitorear=_monitorear,
        enrutar_fn=lambda _t: Decision("documentador", METODO_SEMANTICO, 0.9, "ok", [("documentador", 0.9)]),
    )

    assert len(despachos) == 2
    assert despachos[1]["modelo"] == "gemini-4-neon-medium"
    assert [m["salida"] for m in monitoreos] == [str(out1), str(out2)]
    assert monitoreos[1]["clave"] == "buzon0200000000000000"

    assert len(estado_intermedio_en_db) == 1
    assert estado_intermedio_en_db[0]["estado"] == buzon_cola.EN_PROCESO
    assert estado_intermedio_en_db[0]["cerrada"] is None
    assert estado_intermedio_en_db[0]["pid"] == 7102
    assert estado_intermedio_en_db[0]["salida"] == str(out2)

    assert cerrada["estado"] == buzon_cola.CERRADA
    assert cerrada["pid"] == 7102
    assert cerrada["salida"] == str(out2)
    assert "Orden completada tras cascada." in cerrada["respuesta"]


def test_monitor_trabajador_desacoplado_sigue_cascada_hasta_completado(monkeypatch, tmp_path):
    _panel, logs = _aislar_entorno(monkeypatch, tmp_path)
    out1 = logs / "deleg_trab1.out.json"
    out2 = logs / "deleg_trab2.out.json"
    out1.write_text("", encoding="utf-8")
    out2.write_text("", encoding="utf-8")
    llamadas: list[str] = []

    def _compacto_falso(ruta, **kwargs):
        llamadas.append(str(ruta))
        if str(ruta) == str(out1):
            return {
                "estado": "fallido",
                "completado": False,
                "clave": "c1",
                "salida": str(out1),
                "cascada_continuada": {
                    "salida": str(out2),
                    "clave": "c2",
                    "pid": 8802,
                    "bolsa_id": "agy-gemini",
                    "model": "gemini-4-neon-high",
                },
            }
        return {
            "estado": "completado",
            "completado": True,
            "clave": "c2",
            "salida": str(out2),
            "respuesta": "Termino en intento 2",
        }

    monkeypatch.setattr(monitor_desacoplado, "monitorizar_compacto", _compacto_falso)
    resumen = monitor_desacoplado.ejecutar_monitor_trabajador(
        out1, espera_total=60.0, intervalo=1.0, clave="c1"
    )
    assert llamadas == [str(out1), str(out2)]
    assert resumen["completado"] is True
    assert resumen["respuesta"] == "Termino en intento 2"
    guardado = monitor_desacoplado.leer_estado_monitor(out1)
    assert guardado == resumen
