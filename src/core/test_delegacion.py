import json
import sqlite3
import subprocess
import time
from pathlib import Path

import pytest

from src.core import delegacion, presupuesto, runner
from src.core.delegacion import (
    DelegacionBloqueadaError,
    buscar_evento_done,
    cargar_system_prompt,
    clave_idempotencia,
    construir_comando,
    despacho_reciente,
    entorno_hijo,
    lanzar_agente_rol,
    monitorizar_salida,
    profundidad_actual,
    resolver_modelo_rol,
)
from src.core.init_db import init_db


class _PopenFalso:
    """Proceso falso (Popen) para probar el despacho sin lanzar cline-cli real.

    Sirve al modo `--detach` y al sincrono (S2.21: el sincrono tambien vigila el costo, por lo
    que ya no usa `subprocess.run`). `expira=True` simula un hijo que no termina en la ventana.
    """

    def __init__(self, returncode=0, expira=False):
        self.pid = 4242
        self.returncode = None
        self._rc = returncode
        self._expira = expira

    def wait(self, timeout=None):
        if self._expira:
            raise subprocess.TimeoutExpired(cmd="cline-cli", timeout=timeout)
        self.returncode = self._rc
        return self._rc

    def poll(self):
        """Como un `Popen` real: `None` mientras el hijo sigue vivo (`expira`)."""
        return None if self._expira else self._rc


@pytest.fixture(autouse=True)
def _gracia_de_cierre_corta(monkeypatch):
    """Gracia de cierre minima en esta suite: los dobles de hijo nunca cierran.

    `GRACIA_CIERRE_VENTANA` (1 s real) es para hijos de verdad que cierran justo despues de la
    ventana; con un doble que jamas cierra solo alargaria cada prueba `--detach`. La logica de la
    gracia se prueba en `test_monitor.py` y en `test_bolsas_motores.py` (cascada).
    """
    monkeypatch.setattr(runner, "GRACIA_CIERRE_VENTANA", 0.05)
    monkeypatch.setenv("ECOSISTEMA_MOTIVO_OVERRIDE", "excepcion_prueba_unitaria")


def test_resolver_modelo_rol_registrado():
    # Rol genealogia declarado con el preset unico del ecosistema (prioridad mid)
    provider, model, prioridad = resolver_modelo_rol("consulta-genealogia")
    assert provider == "openrouter"
    assert model == "@preset/ejecutor-cohere-fp8"
    assert prioridad == "mid"


def test_resolver_modelo_rol_arquitecto_es_max():
    provider, model, prioridad = resolver_modelo_rol("arquitecto-ecosistema")
    assert provider == "openrouter"
    assert model == "@preset/ejecutor-cohere-fp8"
    assert prioridad == "max"


def test_construir_comando_fuerza_modelo_y_provider():
    cmd, provider, model, _prioridad = construir_comando("consulta-genealogia", "tarea de prueba")
    assert "--provider" in cmd
    assert provider in cmd
    assert "--model" in cmd
    assert model in cmd
    # El system prompt (SKILL.md) debe ir embebido
    assert "--system" in cmd
    idx = cmd.index("--system")
    assert "Skill: Agente Genealogista" in cmd[idx + 1]


def test_construir_comando_modo_yolo_por_defecto():
    cmd, _provider, _model, _prioridad = construir_comando("consulta-genealogia", "tarea")
    assert "-y" in cmd  # modo autonomo por defecto
    assert "--auto-approve" not in cmd


def test_construir_comando_modo_act_sin_yolo():
    cmd, _provider, _model, _prioridad = construir_comando("consulta-genealogia", "tarea", yolo=False)
    assert "-y" not in cmd
    assert "--auto-approve" in cmd


def test_lanzar_agente_rol_dry_run_no_ejecuta():
    resultado = lanzar_agente_rol("consulta-genealogia", "consulta", dry_run=True)
    assert resultado["dry_run"] is True
    assert resultado["model"] == "@preset/ejecutor-cohere-fp8"
    assert resultado["prioridad"] == "mid"
    # No debe devolver salida de proceso real
    assert "stdout" not in resultado


def test_rol_sin_skill_falla():
    with pytest.raises(FileNotFoundError):
        cargar_system_prompt("rol-que-no-existe")


# --- Cortacircuito de delegacion (anti-"tormenta de spawns") ---


def test_guardrail_terminal_inyectado_en_system_prompt():
    cmd, _p, _m, _prio = construir_comando("consulta-genealogia", "tarea")
    system = cmd[cmd.index("--system") + 1]
    assert "Skill: Agente Genealogista" in system  # el SKILL.md sigue presente
    assert "TERMINAL" in system
    assert "PROHIBIDO delegar" in system


def test_profundidad_actual_por_defecto_es_cero(monkeypatch):
    monkeypatch.delenv("ECOSISTEMA_DELEGATION_DEPTH", raising=False)
    assert profundidad_actual() == 0


def test_entorno_hijo_incrementa_profundidad(monkeypatch):
    monkeypatch.delenv("ECOSISTEMA_DELEGATION_DEPTH", raising=False)
    assert entorno_hijo(0)["ECOSISTEMA_DELEGATION_DEPTH"] == "1"
    assert entorno_hijo(1)["ECOSISTEMA_DELEGATION_DEPTH"] == "2"


def test_entorno_hijo_fuerza_utf8(monkeypatch):
    # El hijo (y sus nietos) deben heredar E/S UTF-8: evita UnicodeEncodeError cp1252 en Windows.
    monkeypatch.delenv("ECOSISTEMA_DELEGATION_DEPTH", raising=False)
    env = entorno_hijo(0)
    assert env["PYTHONUTF8"] == "1"
    assert env["PYTHONIOENCODING"] == "utf-8"


def test_cortacircuito_permite_nivel_raiz(monkeypatch):
    monkeypatch.delenv("ECOSISTEMA_DELEGATION_DEPTH", raising=False)
    resultado = lanzar_agente_rol("consulta-genealogia", "tarea raiz", dry_run=True)
    assert resultado["dry_run"] is True
    assert resultado["profundidad"] == 0


def test_cortacircuito_bloquea_reentrada(monkeypatch):
    # Un hijo (depth=1) NO puede volver a despachar (fail-closed).
    monkeypatch.setenv("ECOSISTEMA_DELEGATION_DEPTH", "1")
    with pytest.raises(DelegacionBloqueadaError):
        lanzar_agente_rol("consulta-genealogia", "tarea anidada", dry_run=False)


def test_cortacircuito_dry_run_no_spawnea_en_profundidad(monkeypatch):
    # dry_run no genera proceso: se permite inspeccionar el comando aun en profundidad.
    monkeypatch.setenv("ECOSISTEMA_DELEGATION_DEPTH", "1")
    resultado = lanzar_agente_rol("consulta-genealogia", "inspeccion", dry_run=True)
    assert resultado["profundidad"] == 1


def test_clinerules_apunta_a_la_via_forzada_y_prohibe_team_tools():
    reglas = (Path(__file__).resolve().parents[2] / ".clinerules").read_text(encoding="utf-8")
    assert "python -m src.core.delegacion" in reglas
    for linea in reglas.splitlines():
        if "team_run_task" in linea or "spawn_agent" in linea:
            assert "PROHIBIDO" in linea, f"Linea sin PROHIBIDO: {linea}"


# --- Idempotencia de despacho (anti-duplicados) ---


def test_clave_idempotencia_es_estable_y_discrimina():
    assert clave_idempotencia("consulta-genealogia", "x") == clave_idempotencia("consulta-genealogia", "x")
    assert clave_idempotencia("consulta-genealogia", "x") != clave_idempotencia("consulta-genealogia", "y")
    assert clave_idempotencia("consulta-genealogia", "x") != clave_idempotencia("rol-otro", "x")


def test_idempotencia_omite_despacho_repetido(monkeypatch, tmp_path):
    panel = tmp_path / "ledger.jsonl"
    monkeypatch.setenv("ECOSISTEMA_DELEGATION_LEDGER", str(panel))
    # Hermetico: el lock del workspace vive en tmp_path (si no, se lee el de logs/ real, que
    # puede estar tomado por el despacho que corre estas pruebas).
    monkeypatch.setenv("ECOSISTEMA_DELEGATION_LOGS_DIR", str(tmp_path))
    monkeypatch.delenv("ECOSISTEMA_DELEGATION_DEPTH", raising=False)
    monkeypatch.setattr("src.core.cierre.registrar_procedencia", lambda *a, **k: None)
    monkeypatch.setattr("src.core.runner.registrar_procedencia", lambda *a, **k: None)
    monkeypatch.setattr("src.core.runner.subprocess.Popen", lambda *a, **k: _PopenFalso(returncode=0))

    primero = lanzar_agente_rol("consulta-genealogia", "consulta", dry_run=False)
    assert primero.get("omitido") is not True
    assert panel.exists()

    segundo = lanzar_agente_rol("consulta-genealogia", "consulta", dry_run=False)
    assert segundo.get("omitido") is True
    assert segundo.get("motivo") == "idempotencia"


def test_idempotencia_no_aplica_en_dry_run(monkeypatch, tmp_path):
    panel = tmp_path / "ledger.jsonl"
    monkeypatch.setenv("ECOSISTEMA_DELEGATION_LEDGER", str(panel))
    monkeypatch.delenv("ECOSISTEMA_DELEGATION_DEPTH", raising=False)

    resultado = lanzar_agente_rol("consulta-genealogia", "consulta", dry_run=True)
    assert resultado.get("omitido") is None
    assert not panel.exists()


def test_idempotencia_expira_por_ttl(monkeypatch, tmp_path):
    panel = tmp_path / "ledger.jsonl"
    monkeypatch.setenv("ECOSISTEMA_DELEGATION_LEDGER", str(panel))
    monkeypatch.setenv("ECOSISTEMA_DELEGATION_LOGS_DIR", str(tmp_path))
    monkeypatch.delenv("ECOSISTEMA_DELEGATION_DEPTH", raising=False)
    # Entrada vieja (ts=0 => fuera de la ventana TTL)
    panel.write_text(
        json.dumps({"clave": clave_idempotencia("consulta-genealogia", "consulta"), "ts": 0.0}) + "\n",
        encoding="utf-8",
    )
    monkeypatch.setattr("src.core.cierre.registrar_procedencia", lambda *a, **k: None)
    monkeypatch.setattr("src.core.runner.registrar_procedencia", lambda *a, **k: None)
    monkeypatch.setattr("src.core.runner.subprocess.Popen", lambda *a, **k: _PopenFalso(returncode=0))

    resultado = lanzar_agente_rol("consulta-genealogia", "consulta", dry_run=False)
    assert resultado.get("omitido") is not True  # TTL expirado => se vuelve a despachar


# --- Idempotencia robusta a despachos interrumpidos (timeout del shell) ---


def test_idempotencia_no_envenena_tras_despacho_fallido(monkeypatch, tmp_path):
    # Un despacho que FALLA (rc!=0) NO se registra: el reintento debe volver a ejecutarse.
    # Esto corrige el fallo observado: timeout del shell dejaba la clave "reciente" y
    # todos los reintentos respondian "Idempotencia: despacho omitido".
    panel = tmp_path / "ledger.jsonl"
    monkeypatch.setenv("ECOSISTEMA_DELEGATION_LEDGER", str(panel))
    monkeypatch.setenv("ECOSISTEMA_DELEGATION_LOGS_DIR", str(tmp_path))
    monkeypatch.delenv("ECOSISTEMA_DELEGATION_DEPTH", raising=False)
    monkeypatch.setattr("src.core.cierre.registrar_procedencia", lambda *a, **k: None)
    monkeypatch.setattr("src.core.runner.registrar_procedencia", lambda *a, **k: None)

    monkeypatch.setattr("src.core.runner.subprocess.Popen", lambda *a, **k: _PopenFalso(returncode=1))
    fallo = lanzar_agente_rol("consulta-genealogia", "consulta", dry_run=False)
    assert fallo["returncode"] == 1
    assert not panel.exists()  # un despacho fallido no se registra

    # El reintento NO se omite (no hay entrada "completado").
    monkeypatch.setattr("src.core.runner.subprocess.Popen", lambda *a, **k: _PopenFalso(returncode=0))
    reintento = lanzar_agente_rol("consulta-genealogia", "consulta", dry_run=False)
    assert reintento.get("omitido") is not True
    assert panel.exists()  # ahora si: exito => registrado (dedupe)


def test_despacho_reciente_ignora_lanzado_tras_ventana(tmp_path):
    panel = tmp_path / "ledger.jsonl"
    clave = delegacion.clave_idempotencia("consulta-genealogia", "consulta")
    # Entrada "lanzado" antigua (fuera de la ventana en vuelo) => no bloquea.
    panel.write_text(json.dumps({"clave": clave, "ts": 0.0, "estado": "lanzado"}) + "\n", encoding="utf-8")
    assert delegacion.despacho_reciente(clave, panel) is False
    # Entrada "lanzado" reciente => bloquea (evita doble lanzamiento en vuelo).
    import time as _time

    panel.write_text(
        json.dumps({"clave": clave, "ts": _time.time(), "estado": "lanzado"}) + "\n", encoding="utf-8"
    )
    assert delegacion.despacho_reciente(clave, panel) is True


# --- Despacho en segundo plano (detach) ---


def test_lanzar_agente_rol_detach_completado(monkeypatch, tmp_path):
    panel = tmp_path / "ledger.jsonl"
    monkeypatch.setenv("ECOSISTEMA_DELEGATION_LEDGER", str(panel))
    monkeypatch.setenv("ECOSISTEMA_DELEGATION_LOGS_DIR", str(tmp_path))
    monkeypatch.delenv("ECOSISTEMA_DELEGATION_DEPTH", raising=False)
    monkeypatch.setattr("src.core.cierre.registrar_procedencia", lambda *a, **k: None)
    monkeypatch.setattr("src.core.runner.registrar_procedencia", lambda *a, **k: None)
    monkeypatch.setattr("src.core.runner.subprocess.Popen", lambda *a, **k: _PopenFalso(returncode=0))

    resultado = lanzar_agente_rol("consulta-genealogia", "consulta detach", dry_run=False, detach=True, espera=5)
    assert resultado["detached"] is True
    assert resultado["returncode"] == 0
    assert resultado["pid"] == 4242
    # H4/S2.20: el proceso falso no escribio el modelo en ninguna fuente => procedencia UNKNOWN.
    # Ya NO se marca MATCH ni se presenta como verificado, pero SI se anota en el ledger como
    # "completado_no_verificado" (la idempotencia funciona y el estado dice la verdad).
    assert resultado["cierre"]["procedencia"] == "UNKNOWN"
    assert resultado["cierre"]["estado"] == "completado_no_verificado"
    assert resultado["cierre"]["verificado"] is False
    assert resultado["completado"] is True
    ultimo = json.loads(panel.read_text(encoding="utf-8").strip().splitlines()[-1])
    assert ultimo["estado"] == "completado_no_verificado"
    assert ultimo["procedencia"] == "UNKNOWN" and ultimo["verificado"] is False


def test_lanzar_agente_rol_detach_sigue_en_segundo_plano(monkeypatch, tmp_path):
    panel = tmp_path / "ledger.jsonl"
    monkeypatch.setenv("ECOSISTEMA_DELEGATION_LEDGER", str(panel))
    monkeypatch.setenv("ECOSISTEMA_DELEGATION_LOGS_DIR", str(tmp_path))
    monkeypatch.delenv("ECOSISTEMA_DELEGATION_DEPTH", raising=False)
    monkeypatch.setattr("src.core.cierre.registrar_procedencia", lambda *a, **k: None)
    monkeypatch.setattr("src.core.runner.registrar_procedencia", lambda *a, **k: None)
    monkeypatch.setattr("src.core.runner.subprocess.Popen", lambda *a, **k: _PopenFalso(expira=True))

    resultado = lanzar_agente_rol("consulta-genealogia", "consulta larga", dry_run=False, detach=True, espera=1)
    assert resultado["detached"] is True
    assert resultado["completado"] is False
    assert resultado["pid"] == 4242
    assert Path(resultado["salida"]).exists()
    # Se registra como "lanzado" (bloqueo corto; no impide reintentos de completados).
    ultimo = json.loads(panel.read_text(encoding="utf-8").strip().splitlines()[-1])
    assert ultimo["estado"] == "lanzado"


# --- S2.15 (H-17/A4): --force salta solo la idempotencia ---


def _ledger_reciente(panel, tarea="consulta"):
    panel.write_text(
        json.dumps(
            {
                "clave": clave_idempotencia("consulta-genealogia", tarea),
                "ts": time.time(),
                "estado": "completado",
            }
        )
        + "\n",
        encoding="utf-8",
    )


def test_forzar_despacha_aunque_el_ledger_marque_reciente(monkeypatch, tmp_path):
    panel = tmp_path / "ledger.jsonl"
    monkeypatch.setenv("ECOSISTEMA_DELEGATION_LEDGER", str(panel))
    # El lock de workspace tambien se aisla: si hay un despacho REAL en curso, su lock vive en
    # `logs/` y esta prueba (que no lo aislo nunca) fallaba por concurrencia, no por el ledger.
    monkeypatch.setenv("ECOSISTEMA_DELEGATION_LOGS_DIR", str(tmp_path / "logs"))
    monkeypatch.delenv("ECOSISTEMA_DELEGATION_DEPTH", raising=False)
    monkeypatch.setattr("src.core.cierre.registrar_procedencia", lambda *a, **k: None)
    monkeypatch.setattr("src.core.runner.registrar_procedencia", lambda *a, **k: None)
    monkeypatch.setattr("src.core.runner.subprocess.Popen", lambda *a, **k: _PopenFalso(returncode=0))
    _ledger_reciente(panel)

    def no_consultar(*a, **k):
        raise AssertionError("con forzar=True no debe consultarse despacho_reciente")

    monkeypatch.setattr("src.core.runner.despacho_reciente", no_consultar)

    resultado = lanzar_agente_rol("consulta-genealogia", "consulta", dry_run=False, forzar=True)
    assert resultado.get("omitido") is not True
    assert resultado["returncode"] == 0


def test_sin_forzar_sigue_omitiendo_el_despacho_reciente(monkeypatch, tmp_path):
    panel = tmp_path / "ledger.jsonl"
    monkeypatch.setenv("ECOSISTEMA_DELEGATION_LEDGER", str(panel))
    monkeypatch.delenv("ECOSISTEMA_DELEGATION_DEPTH", raising=False)
    _ledger_reciente(panel)

    resultado = lanzar_agente_rol("consulta-genealogia", "consulta", dry_run=False)
    assert resultado.get("omitido") is True
    assert resultado.get("motivo") == "idempotencia"


def test_el_parser_acepta_force(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("ECOSISTEMA_DELEGATION_LEDGER", str(tmp_path / "ledger.jsonl"))
    monkeypatch.delenv("ECOSISTEMA_DELEGATION_DEPTH", raising=False)

    rc = delegacion._main(["--agent", "programador", "--task", "x", "--dry-run", "--force"])
    assert rc == 0
    assert json.loads(capsys.readouterr().out)["dry_run"] is True


# --- Monitoreo acotado de la salida (anti-bucle del arnes) ---


def _linea_done(texto="listo", reason="completed", iterations=3):
    return json.dumps(
        {
            "ts": "2026-12-06T00:00:00.000Z",
            "type": "agent_event",
            "event": {"type": "done", "reason": reason, "text": texto, "iterations": iterations},
        },
        ensure_ascii=False,
    )


def test_buscar_evento_done_archivo_inexistente(tmp_path):
    assert buscar_evento_done(tmp_path / "no_existe.out.json") is None


def test_buscar_evento_done_evento_explicito(tmp_path):
    ruta = tmp_path / "deleg_x.out.json"
    ruta.write_text(
        json.dumps({"type": "agent_event", "event": {"type": "iteration_start", "iteration": 1}})
        + "\n"
        + _linea_done(texto="respuesta final")
        + "\n",
        encoding="utf-8",
    )
    evento = buscar_evento_done(ruta)
    assert evento["tipo"] == "done"
    assert evento["reason"] == "completed"
    assert evento["texto"] == "respuesta final"
    assert evento["iteraciones"] == 3


def test_buscar_evento_done_respaldo_run_result(tmp_path):
    # Si no hay evento `done` explicito, el cierre del proceso (`run_result`) sirve de respaldo.
    ruta = tmp_path / "deleg_y.out.json"
    ruta.write_text(
        json.dumps({"type": "run_result", "finishReason": "completed", "text": "respaldo", "iterations": 2})
        + "\n",
        encoding="utf-8",
    )
    evento = buscar_evento_done(ruta)
    assert evento["tipo"] == "run_result"
    assert evento["reason"] == "completed"
    assert evento["texto"] == "respaldo"


def test_buscar_evento_done_ignora_lineas_corruptas_y_parciales(tmp_path):
    # La salida se escribe incremental: la ultima linea puede estar a medias. No debe romper.
    ruta = tmp_path / "deleg_z.out.json"
    ruta.write_text(
        "no-es-json\n" + _linea_done(texto="ok") + "\n" + '{"type":"agent_event","event":{"type":"d',
        encoding="utf-8",
    )
    evento = buscar_evento_done(ruta)
    assert evento["texto"] == "ok"


def test_monitorizar_salida_sin_evento_devuelve_estado_rapido(tmp_path):
    ruta = tmp_path / "deleg_q.out.json"
    ruta.write_text(json.dumps({"type": "agent_event", "event": {"type": "iteration_start"}}) + "\n", encoding="utf-8")
    resultado = monitorizar_salida(ruta, max_espera=0, intervalo=1.0, clave="clave123")
    assert resultado["completado"] is False
    assert resultado["estado"] == "en_curso"
    assert resultado["clave"] == "clave123"
    assert resultado["salida"].endswith("deleg_q.out.json")


def test_monitorizar_salida_sin_archivo_estado_sin_salida(tmp_path):
    resultado = monitorizar_salida(tmp_path / "no_existe.out.json", max_espera=0, intervalo=1.0)
    assert resultado["completado"] is False
    assert resultado["estado"] == "sin_salida"


def test_monitorizar_salida_sale_en_cuanto_aparece_done(tmp_path):
    # Hermetico: reloj/dormir inyectables. El evento `done` aparece tras el primer sondeo.
    ruta = tmp_path / "deleg_p.out.json"
    estado = {"t": 0.0}

    def reloj_falso():
        return estado["t"]

    def dormir_falso(segundos):
        estado["t"] += segundos
        ruta.write_text(_linea_done(texto="hecho") + "\n", encoding="utf-8")

    resultado = monitorizar_salida(
        ruta, max_espera=1000, intervalo=1.0, clave="abc", dormir=dormir_falso, reloj=reloj_falso
    )
    assert resultado["estado"] == "completado"
    assert resultado["clave"] == "abc"
    assert resultado["evento"]["texto"] == "hecho"
    # Salio en el PRIMER sondeo: no agoto la espera acotada.
    assert estado["t"] == 1.0


def test_monitorizar_salida_agota_espera_y_reporta_estado(tmp_path):
    ruta = tmp_path / "deleg_r.out.json"
    ruta.write_text(json.dumps({"type": "agent_event", "event": {"type": "iteration_start"}}) + "\n", encoding="utf-8")
    estado = {"t": 0.0}

    def reloj_falso():
        return estado["t"]

    def dormir_falso(segundos):
        estado["t"] += segundos

    resultado = monitorizar_salida(ruta, max_espera=3, intervalo=1.0, dormir=dormir_falso, reloj=reloj_falso)
    assert resultado["completado"] is False
    assert resultado["estado"] == "en_curso"
    assert resultado["segundos_esperados"] == 3.0


def test_main_monitor_imprime_resultado_final(tmp_path, capsys):
    ruta = tmp_path / "deleg_m.out.json"
    ruta.write_text(_linea_done(texto="respuesta") + "\n", encoding="utf-8")
    rc = delegacion._main(["--monitor", str(ruta), "--max-espera", "0"])
    salida = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert salida["completado"] is True
    assert salida["evento"]["texto"] == "respuesta"


def test_main_monitor_devuelve_estado_con_ruta_y_clave(tmp_path, capsys):
    ruta = tmp_path / "deleg_n.out.json"
    rc = delegacion._main(["--monitor", str(ruta), "--max-espera", "0"])
    salida = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert salida["completado"] is False
    assert salida["estado"] == "sin_salida"
    assert salida["salida"] == str(ruta)
    assert "clave" in salida


def test_main_monitor_no_combina_con_agent():
    with pytest.raises(SystemExit):
        delegacion._main(["--monitor", "x", "--agent", "programador", "--task", "y"])


def test_clinerules_usa_monitor_y_prohibe_vigilancia_repetida():
    # El orquestador DEBE vigilar con --monitor --desacoplado / --estado (variando --intervalo)
    # y NUNCA con Start-Sleep + tail repetidos ni pidiendo al usuario detener un despacho lento.
    reglas = (Path(__file__).resolve().parents[2] / ".clinerules").read_text(encoding="utf-8")
    assert "--monitor" in reglas
    assert "--desacoplado" in reglas
    assert "--estado" in reglas
    assert "--intervalo" in reglas
    assert "NUNCA" in reglas
    assert "detener" in reglas
    for linea in reglas.splitlines():
        if "Start-Sleep" in linea:
            assert "PROHIBIDO" in linea, f"Linea sin PROHIBIDO: {linea}"


def test_tag_desde_ruta_extrae_prefijo():
    assert delegacion._tag_desde_ruta("logs/deleg_02a053b9771a.out.json") == "02a053b9771a"
    assert delegacion._tag_desde_ruta("logs/otro_archivo.json") is None


def test_monitorizar_salida_deriva_clave_del_nombre(tmp_path):
    # Sin `clave` explicita, se reporta el tag embebido en la ruta de despacho --detach.
    ruta = tmp_path / "deleg_02a053b9771a.out.json"
    ruta.write_text(json.dumps({"type": "agent_event", "event": {"type": "iteration_start"}}) + "\n", encoding="utf-8")
    resultado = monitorizar_salida(ruta, max_espera=0, intervalo=1.0)
    assert resultado["completado"] is False
    assert resultado["clave"] == "02a053b9771a"


def test_main_monitor_acepta_clave_explicita(tmp_path, capsys):
    ruta = tmp_path / "deleg_n2.out.json"
    rc = delegacion._main(["--monitor", str(ruta), "--max-espera", "0", "--clave", "mi-clave"])
    salida = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert salida["clave"] == "mi-clave"



# --- N4: cerrar el ciclo del --detach (meta + monitor + modelo en agent_event + metricas) ---

_MODELO_GENEALOGIA = "@preset/ejecutor-cohere-fp8"  # el declarado en el SSOT para consulta-genealogia
_MODELO_REAL_MUESTRA = "deepseek/deepseek-v4.1-flash"  # el que corrio de verdad en la muestra (no se edita)
_FIXTURE_REAL = Path(__file__).resolve().parent / "fixtures" / "deleg_real_muestra.jsonl"


def _linea_run_result(finish="completed", usage=None, iterations=28, duration=178288, modelo=None):
    """`run_result` con la forma REAL de cline-cli 3.0.76.

    Desde 14-dic el `run_result` trae el modelo como objeto de PRIMER nivel (`modelo=(id, provider)`);
    con `modelo=None` se reproduce la forma antigua, que NO traia `model`.
    """
    if usage is None:
        usage = {
            "inputTokens": 2744258, "outputTokens": 16436, "cacheReadTokens": 2612864,
            "cacheWriteTokens": 0, "totalCost": 0.05218,
        }
    evento = {
        "ts": "2026-12-06T00:00:04.000Z", "type": "run_result", "finishReason": finish,
        "iterations": iterations, "usage": usage, "aggregateUsage": usage,
        "durationMs": duration, "text": "listo",
    }
    if modelo is not None:
        id_modelo, provider = modelo
        evento["model"] = {"id": id_modelo, "provider": provider}
        if provider is None:
            evento["model"].pop("provider")
    return json.dumps(evento)


def _linea_agent_event_modelo(id_modelo=_MODELO_GENEALOGIA, provider="openrouter"):
    """`agent_event` que contiene el objeto `model` (forma real; el subtipo no esta identificado)."""
    modelo = {"id": id_modelo, "info": {"id": id_modelo, "name": "DeepSeek V4.1 Flash"}}
    if provider is not None:
        modelo["provider"] = provider
    return json.dumps({"ts": "t", "type": "agent_event", "event": {"type": "config", "model": modelo}})


def _muestra_real_con_modelo_declarado():
    """Muestra REAL con el id de modelo sustituido EN MEMORIA por el declarado del rol.

    El fixture `deleg_real_muestra.jsonl` es evidencia de una corrida real (deepseek-v4.1-flash)
    y NO se edita; el gate de procedencia compara contra el modelo declarado en el SSOT
    (`@preset/ejecutor-cohere-fp8`, ADR-001), asi que el literal se reemplaza solo al leerlo.
    """
    return _FIXTURE_REAL.read_text(encoding="utf-8").replace(_MODELO_REAL_MUESTRA, _MODELO_GENEALOGIA)


def _lanzar_detach_vencido(monkeypatch, tmp_path):
    """Lanza un despacho cuya ventana de espera vence (el hijo sigue corriendo)."""
    panel = tmp_path / "ledger.jsonl"
    monkeypatch.setenv("ECOSISTEMA_DELEGATION_LEDGER", str(panel))
    monkeypatch.setenv("ECOSISTEMA_DELEGATION_LOGS_DIR", str(tmp_path))
    monkeypatch.delenv("ECOSISTEMA_DELEGATION_DEPTH", raising=False)
    monkeypatch.setattr("src.core.cierre.registrar_procedencia", lambda *a, **k: None)
    monkeypatch.setattr("src.core.runner.registrar_procedencia", lambda *a, **k: None)
    monkeypatch.setattr("src.core.runner.subprocess.Popen", lambda *a, **k: _PopenFalso(expira=True))
    res = lanzar_agente_rol("consulta-genealogia", "tarea larga N4", dry_run=False, detach=True, espera=1)
    assert res["completado"] is False
    return panel, Path(res["salida"]), res["clave"]


def _estados(panel):
    return [json.loads(x)["estado"] for x in panel.read_text(encoding="utf-8").strip().splitlines()]


def _ultima_linea(panel):
    return json.loads(panel.read_text(encoding="utf-8").strip().splitlines()[-1])


def test_n4_detach_escribe_meta_para_poder_cerrar_despues(monkeypatch, tmp_path):
    _, salida, clave = _lanzar_detach_vencido(monkeypatch, tmp_path)
    meta = json.loads(salida.with_name(salida.name.replace(".out.json", ".meta.json")).read_text(encoding="utf-8"))
    assert meta["agent_id"] == "consulta-genealogia"
    assert meta["clave"] == clave
    assert meta["pid"] == 4242


def test_n4_monitor_cierra_el_ciclo_y_registra_metricas_en_el_ledger(monkeypatch, tmp_path):
    panel, salida, clave = _lanzar_detach_vencido(monkeypatch, tmp_path)
    assert _estados(panel)[-1] == "lanzado"
    # log con la forma ANTIGUA (incluye una linea corrupta): modelo en un agent_event, run_result sin model
    salida.write_text(_muestra_real_con_modelo_declarado(), encoding="utf-8")

    res = monitorizar_salida(salida, clave=clave, max_espera=1, intervalo=0.01)
    cierre = res["cierre"]
    assert res["completado"] is True
    assert cierre["estado"] == "completado"
    assert cierre["procedencia"] == "MATCH"
    assert cierre["origen_procedencia"] == "agent_event"  # compatibilidad con salidas antiguas
    assert cierre["verificado"] is True
    assert cierre["modelo_cline"] == _MODELO_GENEALOGIA
    assert cierre["provider_cline"] == "openrouter"
    assert (cierre["inputTokens"], cierre["cacheReadTokens"], cierre["outputTokens"]) == (2744258, 2612864, 16436)
    assert cierre["totalCost"] == 0.05218
    assert (cierre["iterations"], cierre["durationMs"]) == (28, 178288)
    assert cierre["tasaCache"] == 0.9521  # 2612864 / 2744258

    linea = _ultima_linea(panel)
    assert linea["estado"] == "completado"
    assert linea["totalCost"] == 0.05218 and linea["tasaCache"] == 0.9521
    assert linea["procedencia"] == "MATCH" and linea["agent_id"] == "consulta-genealogia"
    assert linea["verificado"] is True and linea["origen_procedencia"] == "agent_event"

    n = len(_estados(panel))
    monitorizar_salida(salida, clave=clave, max_espera=1, intervalo=0.01)  # idempotente
    assert len(_estados(panel)) == n

    # Y el reintento ya se omite por idempotencia.
    assert lanzar_agente_rol("consulta-genealogia", "tarea larga N4", dry_run=False, detach=True, espera=1).get("omitido")


def test_n4_espera_gracia_a_run_result_que_llega_despues_de_done(monkeypatch, tmp_path):
    _, salida, clave = _lanzar_detach_vencido(monkeypatch, tmp_path)
    salida.write_text(_linea_agent_event_modelo() + "\n" + _linea_done() + "\n", encoding="utf-8")

    def dormir(_s):  # durante la espera aparece el run_result (llega DESPUES de done)
        with salida.open("a", encoding="utf-8") as f:
            f.write(_linea_run_result() + "\n")

    res = monitorizar_salida(salida, clave=clave, max_espera=1, intervalo=0.01, dormir=dormir)
    assert res["cierre"]["totalCost"] == 0.05218
    assert res["cierre"]["estado"] == "completado"


def test_n4_modelo_o_provider_distinto_del_declarado_no_se_marca_completado(monkeypatch, tmp_path):
    panel, salida, clave = _lanzar_detach_vencido(monkeypatch, tmp_path)
    salida.write_text(
        _linea_agent_event_modelo("anthropic/claude-haiku-5.5") + "\n" + _linea_done() + "\n" + _linea_run_result() + "\n",
        encoding="utf-8",
    )
    res = monitorizar_salida(salida, clave=clave, max_espera=1, intervalo=0.01)
    assert res["cierre"]["estado"] == "procedencia_rechazada"
    assert res["cierre"]["procedencia"] == "MISMATCH"
    assert res["completado"] is False
    # H-7: el rechazo SI deja rastro en el ledger, pero no cuenta como completado...
    assert _estados(panel)[-1] == "procedencia_rechazada"
    # ...y no bloquea la idempotencia: el reintento debe poder lanzarse de inmediato.
    assert despacho_reciente(clave, panel) is False


def test_n4_provider_distinto_del_declarado_es_mismatch(monkeypatch, tmp_path):
    panel, salida, clave = _lanzar_detach_vencido(monkeypatch, tmp_path)
    salida.write_text(
        _linea_agent_event_modelo(provider="deepseek") + "\n" + _linea_done() + "\n" + _linea_run_result() + "\n",
        encoding="utf-8",
    )
    res = monitorizar_salida(salida, clave=clave, max_espera=1, intervalo=0.01)
    assert res["cierre"]["procedencia"] == "MISMATCH"
    assert _estados(panel)[-1] == "procedencia_rechazada"
    assert despacho_reciente(clave, panel) is False


def test_n4_hijo_fallido_no_se_marca_completado(monkeypatch, tmp_path):
    panel, salida, clave = _lanzar_detach_vencido(monkeypatch, tmp_path)
    salida.write_text(
        _linea_agent_event_modelo() + "\n" + _linea_done(reason="error") + "\n" + _linea_run_result(finish="error") + "\n",
        encoding="utf-8",
    )
    res = monitorizar_salida(salida, clave=clave, max_espera=1, intervalo=0.01)
    assert res["cierre"]["estado"] == "fallido"
    assert _estados(panel)[-1] == "lanzado"


def test_n4_sin_modelo_en_ninguna_fuente_es_completado_no_verificado(monkeypatch, tmp_path):
    panel, salida, clave = _lanzar_detach_vencido(monkeypatch, tmp_path)
    salida.write_text(_linea_done() + "\n" + _linea_run_result() + "\n", encoding="utf-8")  # run_result sin model
    res = monitorizar_salida(salida, clave=clave, max_espera=1, intervalo=0.01)
    assert res["cierre"]["procedencia"] == "UNKNOWN"
    assert res["cierre"]["estado"] == "completado_no_verificado"
    assert res["cierre"]["verificado"] is False
    # SI se anota en el ledger (idempotencia) pero NUNCA como MATCH ni como verificado.
    assert res["completado"] is True
    linea = _ultima_linea(panel)
    assert linea["estado"] == "completado_no_verificado"
    assert linea["procedencia"] == "UNKNOWN" and linea["verificado"] is False
    assert all(json.loads(x)["procedencia"] != "MATCH" for x in panel.read_text(encoding="utf-8").strip().splitlines() if "procedencia" in x)


# --- S2.20: el modelo de la forma ACTUAL viene en el `run_result` (primer nivel) ---


def test_s220_run_result_con_el_modelo_del_rol_es_match_y_anota_completado(monkeypatch, tmp_path):
    panel, salida, clave = _lanzar_detach_vencido(monkeypatch, tmp_path)
    salida.write_text(
        _linea_done() + "\n" + _linea_run_result(modelo=(_MODELO_GENEALOGIA, "openrouter")) + "\n",
        encoding="utf-8",
    )
    res = monitorizar_salida(salida, clave=clave, max_espera=1, intervalo=0.01)
    cierre = res["cierre"]
    assert (cierre["procedencia"], cierre["origen_procedencia"]) == ("MATCH", "run_result")
    assert (cierre["estado"], cierre["verificado"]) == ("completado", True)
    assert cierre["modelo_cline"] == _MODELO_GENEALOGIA
    assert cierre["provider_cline"] == "openrouter"
    linea = _ultima_linea(panel)
    assert linea["estado"] == "completado"
    assert linea["procedencia"] == "MATCH" and linea["origen_procedencia"] == "run_result"
    assert linea["verificado"] is True
    assert res["completado"] is True


def test_s220_run_result_con_modelo_distinto_es_mismatch_y_no_anota_completado(monkeypatch, tmp_path):
    panel, salida, clave = _lanzar_detach_vencido(monkeypatch, tmp_path)
    salida.write_text(
        _linea_done() + "\n" + _linea_run_result(modelo=("anthropic/claude-haiku-5.5", "openrouter")) + "\n",
        encoding="utf-8",
    )
    res = monitorizar_salida(salida, clave=clave, max_espera=1, intervalo=0.01)
    assert res["cierre"]["procedencia"] == "MISMATCH"
    assert res["cierre"]["estado"] == "procedencia_rechazada"
    assert res["completado"] is False
    assert _estados(panel)[-1] == "procedencia_rechazada"
    assert despacho_reciente(clave, panel) is False


def test_s220_run_result_manda_sobre_un_agent_event_antiguo(monkeypatch, tmp_path):
    # Si conviven las dos fuentes, gana el `run_result` (el mas reciente y fiable): un MISMATCH
    # en el run_result NO se tapa con un agent_event que coincida.
    panel, salida, clave = _lanzar_detach_vencido(monkeypatch, tmp_path)
    salida.write_text(
        _linea_agent_event_modelo() + "\n" + _linea_done() + "\n"
        + _linea_run_result(modelo=("anthropic/claude-haiku-5.5", "openrouter")) + "\n",
        encoding="utf-8",
    )
    res = monitorizar_salida(salida, clave=clave, max_espera=1, intervalo=0.01)
    assert res["cierre"]["procedencia"] == "MISMATCH"
    assert res["cierre"]["origen_procedencia"] == "run_result"
    assert res["cierre"]["estado"] == "procedencia_rechazada"
    assert _estados(panel)[-1] == "procedencia_rechazada"
    assert despacho_reciente(clave, panel) is False


def test_n4_metricas_quedan_en_none_si_no_hay_run_result(monkeypatch, tmp_path):
    from src.core.delegacion import extraer_metricas

    assert extraer_metricas(None) == {
        "inputTokens": None, "cacheReadTokens": None, "outputTokens": None, "totalCost": None,
        "iterations": None, "durationMs": None, "tasaCache": None,
    }
    assert extraer_metricas({"usage": {"inputTokens": 0, "cacheReadTokens": 0}})["tasaCache"] is None


def test_n4_despacho_antiguo_sin_meta_se_comporta_como_antes(tmp_path):
    ruta = tmp_path / "deleg_viejo.out.json"
    ruta.write_text(_linea_done() + "\n", encoding="utf-8")
    res = monitorizar_salida(ruta, max_espera=1, intervalo=0.01)
    assert res["completado"] is True
    assert "cierre" not in res


def test_rol_retirado_y_su_alias_no_se_despachan():
    cmd, provider, model, prioridad = construir_comando("consulta-genealogia", "consulta el arbol")
    assert (provider, model, prioridad) == ("openrouter", "@preset/ejecutor-cohere-fp8", "mid")
    assert cmd[cmd.index("--provider") + 1] == "openrouter"
    assert cmd[cmd.index("--model") + 1] == "@preset/ejecutor-cohere-fp8"
    with pytest.raises(delegacion.RolDesconocidoError):
        construir_comando("asistente-escritorio", "lista el escritorio")
    with pytest.raises(delegacion.RolDesconocidoError):
        construir_comando("rol-ejecutor", "lista el escritorio")


# --- S2.8: nombres operativos, skills por rol, --task-file y despacho omitido ---


def test_normalizar_rol_traduce_alias_legado_y_respeta_los_ids_nuevos():
    assert delegacion.normalizar_rol("rol-aula") == "programador"
    assert delegacion.normalizar_rol("rol-admin") == "despachador"
    # Un id nuevo del SSOT se devuelve igual (idempotente).
    assert delegacion.normalizar_rol("programador") == "programador"
    # Un desconocido NO se traduce: resolver_modelo_rol lanzara RolDesconocidoError.
    assert delegacion.normalizar_rol("rol-que-no-existe") == "rol-que-no-existe"


def test_rol_desconocido_sigue_sin_fallback_silencioso():
    with pytest.raises(delegacion.RolDesconocidoError):
        construir_comando("programador-inventado", "tarea")


def test_alias_legado_y_nombre_nuevo_dan_el_mismo_comando():
    # `--agent rol-aula` (alias legado) y `--agent programador` producen el MISMO comando.
    cmd_alias, prov_alias, mod_alias, prio_alias = construir_comando("rol-aula", "tarea")
    cmd_id, prov_id, mod_id, prio_id = construir_comando("programador", "tarea")
    assert (prov_alias, mod_alias, prio_alias) == (prov_id, mod_id, prio_id)
    assert cmd_alias == cmd_id
    assert cmd_alias[cmd_alias.index("--provider") + 1] == cmd_id[cmd_id.index("--provider") + 1]
    assert cmd_alias[cmd_alias.index("--model") + 1] == cmd_id[cmd_id.index("--model") + 1]


def test_construir_comando_incluye_el_bloque_de_skills_antes_del_cortacircuito():
    cmd, _p, _m, _prio = construir_comando("programador", "tarea")
    system = cmd[cmd.index("--system") + 1]
    assert "## SKILLS DISPONIBLES (bajo demanda)" in system
    assert "python-pytest-ruff" in system
    assert ".cline\\skills\\python-pytest-ruff\\SKILL.md" in system
    assert "Léela solo antes de tocar esa tecnología." in system
    # El bloque es fijo y va ANTES del guardrail terminal (texto estable para la cache).
    assert system.index("SKILLS DISPONIBLES") < system.index("CORTACIRCUITO DE DELEGACION")


def test_skills_de_rol_acepta_alias_e_id_y_es_vacia_si_no_hay_rol():
    assert delegacion.skills_de_rol("programador") == delegacion.skills_de_rol("rol-aula")
    assert "python-pytest-ruff" in delegacion.skills_de_rol("programador")
    assert delegacion.skills_de_rol("rol-que-no-existe") == []


def test_dry_run_reporta_el_rol_y_su_nombre():
    resultado = lanzar_agente_rol("despachador", "x", dry_run=True)
    assert resultado["agent_id"] == "despachador"
    assert resultado["nombre_operativo"] == "despachador"
    assert resultado["model"] == resolver_modelo_rol("despachador")[1]


def test_alias_e_id_del_ssot_comparten_la_clave_de_idempotencia(monkeypatch, tmp_path):
    panel = tmp_path / "ledger.jsonl"
    monkeypatch.setenv("ECOSISTEMA_DELEGATION_LEDGER", str(panel))
    # Mismo aislamiento del lock que arriba: el despacho real en curso no debe bloquear la prueba.
    monkeypatch.setenv("ECOSISTEMA_DELEGATION_LOGS_DIR", str(tmp_path / "logs"))
    monkeypatch.delenv("ECOSISTEMA_DELEGATION_DEPTH", raising=False)
    monkeypatch.setattr("src.core.cierre.registrar_procedencia", lambda *a, **k: None)
    monkeypatch.setattr("src.core.runner.registrar_procedencia", lambda *a, **k: None)
    monkeypatch.setattr("src.core.runner.subprocess.Popen", lambda *a, **k: _PopenFalso(returncode=0))

    resultado = lanzar_agente_rol("rol-aula", "misma tarea", dry_run=False)
    assert resultado["agent_id"] == "programador"
    ultimo = json.loads(panel.read_text(encoding="utf-8").strip().splitlines()[-1])
    assert ultimo["clave"] == clave_idempotencia("programador", "misma tarea")


def test_task_file_arma_la_tarea_con_la_ruta_absoluta(tmp_path, capsys):
    encargo = tmp_path / "encargo.md"
    encargo.write_text("# encargo\n", encoding="utf-8")
    rc = delegacion._main(["--agent", "programador", "--task-file", str(encargo), "--dry-run"])
    salida = json.loads(capsys.readouterr().out)
    tarea = salida["comando"][-1]
    assert rc == 0
    assert salida["agent_id"] == "programador"
    assert tarea.startswith("Lee y ejecuta exactamente las instrucciones de ")
    assert str(encargo.resolve()) in tarea
    assert "Sigue el circuito de tu SKILL.md." in tarea


def test_task_file_declara_el_directorio_de_trabajo_del_hijo(tmp_path, capsys):
    # Problema B (bitacora 15): el hijo hacia `cd` al repo principal porque su directorio de
    # trabajo no estaba en la tarea. Ahora la tarea lo fija con la raiz del proyecto.
    encargo = tmp_path / "encargo.md"
    encargo.write_text("# encargo\n", encoding="utf-8")
    rc = delegacion._main(["--agent", "programador", "--task-file", str(encargo), "--dry-run"])
    salida = json.loads(capsys.readouterr().out)
    tarea = salida["comando"][-1]
    assert rc == 0
    assert f"Tu directorio de trabajo es {delegacion._ROOT}." in tarea
    assert "no hagas cd a otra carpeta" in tarea


def test_system_prompt_incluye_el_guardrail_de_directorio_de_trabajo():
    # Mismo mecanismo que las pruebas existentes del guardrail: el system prompt viaja en --system.
    cmd, _p, _m, _prio = construir_comando("programador", "tarea")
    system = cmd[cmd.index("--system") + 1]
    assert (
        "- Trabaja siempre dentro del directorio de trabajo indicado en la tarea; no hagas cd "
        "a otra carpeta ni inventes rutas absolutas." in system
    )


def test_task_file_inexistente_es_error(tmp_path):
    with pytest.raises(SystemExit):
        delegacion._main(["--agent", "programador", "--task-file", str(tmp_path / "no_existe.md"), "--dry-run"])


def test_task_y_task_file_juntos_son_error(tmp_path):
    encargo = tmp_path / "encargo.md"
    encargo.write_text("x", encoding="utf-8")
    with pytest.raises(SystemExit):
        delegacion._main(["--agent", "programador", "--task", "x", "--task-file", str(encargo), "--dry-run"])


def test_task_file_con_auto_es_error(tmp_path):
    # Con --task-file la tarea es una instruccion fija: el enrutador por significado no tendria la
    # consulta real y elegiria el rol mal. Fail-closed: se exige --agent.
    encargo = tmp_path / "encargo.md"
    encargo.write_text("x", encoding="utf-8")
    with pytest.raises(SystemExit):
        delegacion._main(["--auto", "--task-file", str(encargo), "--dry-run"])


def test_task_file_con_ruta_vacia_es_error():
    with pytest.raises(SystemExit):
        delegacion._main(["--agent", "programador", "--task-file", "", "--dry-run"])


def test_main_devuelve_3_cuando_el_despacho_se_omite(monkeypatch, tmp_path, capsys):
    # Antes un despacho omitido por idempotencia salia con 0 (exito silencioso): ahora avisa y sale 3.
    panel = tmp_path / "ledger.jsonl"
    monkeypatch.setenv("ECOSISTEMA_DELEGATION_LEDGER", str(panel))
    monkeypatch.delenv("ECOSISTEMA_DELEGATION_DEPTH", raising=False)
    clave = clave_idempotencia("consulta-genealogia", "consulta")
    panel.write_text(
        json.dumps({"clave": clave, "ts": time.time(), "estado": "completado"}) + "\n", encoding="utf-8"
    )

    rc = delegacion._main(["--agent", "consulta-genealogia", "--task", "consulta"])
    capturado = capsys.readouterr()
    assert rc == 3
    assert "AVISO: despacho omitido por idempotencia" in capturado.err
    assert json.loads(capturado.out)["omitido"] is True


# --- S2.21 (H-5/H-6): tope de costo EJECUTABLE por despacho y por flujo ---


def _usage_de(agent_id, total):
    """Evento `usage` con la forma real de cline-cli (totalCost acumulado por agentId)."""
    return json.dumps(
        {
            "ts": "t",
            "type": "agent_event",
            "event": {"type": "usage", "cost": total, "totalCost": total, "agentId": agent_id},
        }
    )


def _ledger_con_gasto(panel, flujo, costo):
    """Ledger con una corrida previa del flujo que ya consumio `costo`."""
    panel.write_text(
        json.dumps(
            {
                "clave": "previa",
                "ts": time.time(),
                "estado": "completado",
                "flujo": flujo,
                "agent_id": "programador",
                "totalCost": costo,
            }
        )
        + "\n",
        encoding="utf-8",
    )


def _preparar_tope(monkeypatch, tmp_path):
    panel = tmp_path / "ledger.jsonl"
    monkeypatch.setenv("ECOSISTEMA_DELEGATION_LEDGER", str(panel))
    monkeypatch.setenv("ECOSISTEMA_DELEGATION_LOGS_DIR", str(tmp_path))
    monkeypatch.delenv("ECOSISTEMA_DELEGATION_DEPTH", raising=False)
    monkeypatch.setattr("src.core.cierre.registrar_procedencia", lambda *a, **k: None)
    monkeypatch.setattr("src.core.runner.registrar_procedencia", lambda *a, **k: None)
    return panel


def _no_lanzar(*_a, **_k):
    raise AssertionError("con el presupuesto agotado NO debe lanzarse ningun proceso")


def test_flujo_agotado_bloquea_el_despacho_sin_lanzar_nada(monkeypatch, tmp_path):
    panel = _preparar_tope(monkeypatch, tmp_path)
    _ledger_con_gasto(panel, "flujo-1", 0.35)  # ya gasto el tope del flujo (0.35)
    monkeypatch.setattr("src.core.runner.subprocess.Popen", _no_lanzar)

    resultado = lanzar_agente_rol(
        "consulta-genealogia", "consulta", dry_run=False, detach=True, flujo="flujo-1"
    )
    assert resultado["bloqueado_por_presupuesto"] is True
    assert resultado["flujo"] == "flujo-1"
    assert resultado["completado"] is False
    assert "flujo-1" in resultado["motivo"]


def test_main_devuelve_4_cuando_el_flujo_agoto_el_presupuesto(monkeypatch, tmp_path, capsys):
    panel = _preparar_tope(monkeypatch, tmp_path)
    _ledger_con_gasto(panel, "flujo-1", 0.35)
    monkeypatch.setattr("src.core.runner.subprocess.Popen", _no_lanzar)

    rc = delegacion._main(["--agent", "programador", "--task", "x", "--flujo", "flujo-1"])
    capturado = capsys.readouterr()
    assert rc == 4
    assert json.loads(capturado.out)["bloqueado_por_presupuesto"] is True
    assert "bloqueado por presupuesto" in capturado.err


def test_tope_efectivo_del_despacho_es_el_saldo_del_flujo(monkeypatch, tmp_path):
    panel = _preparar_tope(monkeypatch, tmp_path)
    # Flujo con 0.35 de tope y 0.25 ya gastado => saldo 0.10, menor que el tope del rol (0.20).
    _ledger_con_gasto(panel, "flujo-1", 0.25)
    monkeypatch.setattr("src.core.runner.subprocess.Popen", lambda *a, **k: _PopenFalso(returncode=0))

    resultado = lanzar_agente_rol(
        "programador", "consulta", dry_run=False, detach=True, espera=1, flujo="flujo-1"
    )
    salida = Path(resultado["salida"])
    meta = json.loads(salida.with_name(salida.name.replace(".out.json", ".meta.json")).read_text(encoding="utf-8"))
    assert meta["tope_usd"] == pytest.approx(0.10)
    assert meta["flujo"] == "flujo-1"


def test_la_linea_lanzada_guarda_el_flujo_y_el_tope(monkeypatch, tmp_path):
    panel = _preparar_tope(monkeypatch, tmp_path)
    monkeypatch.setattr("src.core.runner.subprocess.Popen", lambda *a, **k: _PopenFalso(expira=True))

    lanzar_agente_rol(
        "consulta-genealogia", "consulta", dry_run=False, detach=True, espera=0.2,
        flujo="flujo-1", tope_usd=0.02,
    )
    linea = _ultima_linea(panel)
    assert linea["estado"] == "lanzado"
    assert linea["flujo"] == "flujo-1"
    assert linea["tope_usd"] == pytest.approx(0.02)


def test_cierre_detenido_por_tope_anota_el_ledger_aunque_no_haya_run_result(monkeypatch, tmp_path):
    panel, salida, _clave = _lanzar_detach_vencido(monkeypatch, tmp_path)
    # El hijo alcanzo a emitir `usage` (0.09 > tope 0.08 del rol) y el vigilante dejo el marcador.
    salida.write_text(_usage_de("agent_x", 0.09) + "\n", encoding="utf-8")
    presupuesto.detener_por_tope(salida, 4242, 0.09, 0.08, detener=lambda _pid: True)

    cierre = delegacion.cerrar_despacho(salida)

    assert cierre["estado"] == "detenido_por_tope"
    assert cierre["verificado"] is False
    assert cierre["totalCost"] == pytest.approx(0.09)
    assert cierre["costo_usd"] == pytest.approx(0.09)
    assert cierre["tope_usd"] == pytest.approx(0.08)
    linea = _ultima_linea(panel)
    assert linea["estado"] == "detenido_por_tope"
    assert linea["agent_id"] == "consulta-genealogia"
    assert linea["totalCost"] == pytest.approx(0.09)

    # Idempotente: el cierre queda cacheado y no se vuelve a anotar.
    n = len(_estados(panel))
    assert delegacion.cerrar_despacho(salida)["estado"] == "detenido_por_tope"
    assert len(_estados(panel)) == n


def _filas_finops(ruta):
    """Filas de `finops_log` de una base temporal (lectura directa, sin pasar por el modulo)."""
    conexion = sqlite3.connect(ruta)
    try:
        return conexion.execute(
            "SELECT sistema, agente, modelo, tokens_in, tokens_out, costo_usd "
            "FROM finops_log ORDER BY id"
        ).fetchall()
    finally:
        conexion.close()


def test_c3_el_cierre_espeja_el_costo_en_finops_log(monkeypatch, tmp_path):
    """C3 (H-6): el cierre normal escribe UNA fila `sistema='agentes'` en `finops_log`.

    Idempotencia doble: la segunda llamada devuelve el cierre cacheado y, aunque se borre el
    `.cierre.json` para forzar el recalculo, el candado `finops_claves` impide duplicar la fila.
    """
    _panel, salida, clave = _lanzar_detach_vencido(monkeypatch, tmp_path)
    base = tmp_path / "ecosistema.db"
    monkeypatch.setenv("ECOSISTEMA_DB_FINOPS", str(base))
    init_db(base)
    # Muestra real con el modelo sustituido en memoria: el gate compara contra el declarado (ADR-001).
    salida.write_text(_muestra_real_con_modelo_declarado(), encoding="utf-8")

    cierre = delegacion.cerrar_despacho(salida)

    assert cierre["estado"] == "completado"
    assert cierre["clave"] == clave
    assert cierre["totalCost"] == pytest.approx(0.05218)
    filas = _filas_finops(base)
    assert len(filas) == 1
    sistema, agente, modelo, tokens_in, tokens_out, costo = filas[0]
    assert sistema == "agentes"
    assert agente == "consulta-genealogia"
    assert modelo == _MODELO_GENEALOGIA  # el modelo REAL del cierre, no el declarado
    assert (tokens_in, tokens_out) == (2744258, 16436)
    assert costo == pytest.approx(0.05218)

    # Cerrar otra vez (cacheado) no escribe nada nuevo.
    assert delegacion.cerrar_despacho(salida)["estado"] == "completado"
    assert len(_filas_finops(base)) == 1

    # Y forzando el recalculo, el candado por `clave` sigue dejando una sola fila.
    salida.with_name(salida.name.replace(".out.json", ".cierre.json")).unlink()
    assert delegacion.cerrar_despacho(salida)["estado"] == "completado"
    assert len(_filas_finops(base)) == 1


def test_monitor_devuelve_detenido_por_tope_cuando_hay_marcador(monkeypatch, tmp_path):
    _, salida, clave = _lanzar_detach_vencido(monkeypatch, tmp_path)
    salida.write_text(_usage_de("agent_x", 0.06) + "\n", encoding="utf-8")
    presupuesto.detener_por_tope(salida, 4242, 0.06, 0.05, detener=lambda _pid: True)

    res = monitorizar_salida(salida, clave=clave, max_espera=1, intervalo=0.01)

    assert res["completado"] is False
    assert res["estado"] == "detenido_por_tope"
    assert res["cierre"]["estado"] == "detenido_por_tope"
    assert res["costo_usd"] == pytest.approx(0.06)


def test_monitor_detiene_si_el_costo_supera_el_tope_aunque_no_haya_marcador(monkeypatch, tmp_path):
    _, salida, clave = _lanzar_detach_vencido(monkeypatch, tmp_path)
    salida.write_text(_usage_de("agent_x", 0.09) + "\n", encoding="utf-8")  # tope del rol: 0.08
    detenidos = []
    monkeypatch.setattr("src.core.presupuesto.detener_proceso", lambda pid: detenidos.append(pid) or True)

    res = monitorizar_salida(salida, clave=clave, max_espera=1, intervalo=0.01)

    assert res["estado"] == "detenido_por_tope"
    assert detenidos == [4242]
    assert presupuesto.ruta_marcador(salida).exists()


def test_monitor_cierra_completado_si_el_hijo_termina_por_debajo_del_tope(monkeypatch, tmp_path):
    _, salida, clave = _lanzar_detach_vencido(monkeypatch, tmp_path)
    salida.write_text(_usage_de("agent_x", 0.01) + "\n" + _linea_done() + "\n", encoding="utf-8")
    monkeypatch.setattr(
        "src.core.presupuesto.detener_proceso",
        lambda _pid: pytest.fail("no debe detener un despacho que termino dentro del tope"),
    )

    res = monitorizar_salida(salida, clave=clave, max_espera=1, intervalo=0.01)

    assert res["completado"] is True
    # Sin `run_result` con modelo la procedencia es UNKNOWN: se cierra como no verificado.
    assert res["estado"] == "completado_no_verificado"
    assert not presupuesto.ruta_marcador(salida).exists()


# --- S2.21b (24c): la via sincrona no deja hijos huerfanos al vencer el timeout ---


class _PopenHuerfano:
    """Hijo falso que solo termina cuando `detener_proceso` lo marca como detenido.

    Reproduce la regresion de 9c84b36: `_esperar_hijo` devuelve `_SIGUE_CORRIENDO` y el hijo
    sigue vivo; si la via sincrona no lo detiene, queda huerfano escribiendo en `tmp`.
    """

    def __init__(self):
        self.pid = 7777
        self.returncode = None
        self.detenido = False

    def wait(self, timeout=None):
        if not self.detenido:
            raise subprocess.TimeoutExpired(cmd="cline-cli", timeout=timeout)
        self.returncode = -9
        return self.returncode

    def poll(self):
        """Como un `Popen` real: `None` mientras no se le detiene."""
        return self.returncode


def test_sincrono_vencido_detiene_el_arbol_y_no_anota_completado(monkeypatch, tmp_path, caplog):
    panel = _preparar_tope(monkeypatch, tmp_path)
    proc = _PopenHuerfano()
    monkeypatch.setattr("src.core.runner.subprocess.Popen", lambda *a, **k: proc)
    detenidos = []

    def detener(pid):
        detenidos.append(pid)
        proc.detenido = True
        return True

    monkeypatch.setattr("src.core.presupuesto.detener_proceso", detener)

    with caplog.at_level("ERROR"):
        resultado = lanzar_agente_rol(
            "consulta-genealogia", "consulta larga sincrona", dry_run=False, timeout=1
        )

    # Se detuvo el ARBOL una sola vez, con el pid del hijo (no queda huerfano).
    assert detenidos == [7777]
    assert resultado["timeout"] is True
    assert resultado["estado"] == "detenido_por_timeout"
    assert isinstance(resultado["returncode"], int)
    assert resultado["returncode"] == -9
    assert "timeout" in caplog.text
    # El ledger NO registra `completado`: un despacho cortado no envenena la idempotencia.
    estados = _estados(panel) if panel.exists() else []
    assert "completado" not in estados


# --- Encargo 26: limite de iteraciones EJECUTABLE en el despacho ----------------------------


def _linea_iteracion(numero):
    """Evento `iteration_start` con la forma real de cline-cli."""
    return json.dumps(
        {
            "ts": "t",
            "type": "agent_event",
            "event": {"type": "iteration_start", "iteration": numero, "agentId": "agent_x"},
        }
    )


def test_cierre_detenido_por_iteraciones_anota_el_ledger(monkeypatch, tmp_path):
    panel, salida, _clave = _lanzar_detach_vencido(monkeypatch, tmp_path)
    salida.write_text(
        _usage_de("agent_x", 0.02) + "\n" + "\n".join(_linea_iteracion(n) for n in range(1, 4)) + "\n",
        encoding="utf-8",
    )
    presupuesto.detener_por_iteraciones(salida, 4242, 3, 2, detener=lambda _pid: True)

    cierre = delegacion.cerrar_despacho(salida)

    assert cierre["estado"] == "detenido_por_iteraciones"
    assert cierre["iteraciones"] == 3
    assert cierre["max_iteraciones"] == 2
    assert cierre["verificado"] is False
    assert cierre["costo_usd"] == pytest.approx(0.02)
    linea = _ultima_linea(panel)
    assert linea["estado"] == "detenido_por_iteraciones"
    assert linea["verificado"] is False
    assert linea["iteraciones"] == 3

    # Idempotente: el cierre queda cacheado y no se vuelve a anotar.
    n = len(_estados(panel))
    assert delegacion.cerrar_despacho(salida)["estado"] == "detenido_por_iteraciones"
    assert len(_estados(panel)) == n


def test_monitor_devuelve_detenido_por_iteraciones_cuando_hay_marcador(monkeypatch, tmp_path):
    _, salida, clave = _lanzar_detach_vencido(monkeypatch, tmp_path)
    salida.write_text("\n".join(_linea_iteracion(n) for n in range(1, 4)) + "\n", encoding="utf-8")
    presupuesto.detener_por_iteraciones(salida, 4242, 3, 2, detener=lambda _pid: True)

    res = monitorizar_salida(salida, clave=clave, max_espera=1, intervalo=0.01)

    assert res["completado"] is False
    assert res["estado"] == "detenido_por_iteraciones"
    assert res["cierre"]["estado"] == "detenido_por_iteraciones"
    assert res["cierre"]["iteraciones"] == 3


class _PopenPorIteraciones:
    """Hijo falso que solo termina cuando `detener_proceso` lo marca como detenido."""

    def __init__(self):
        self.pid = 8888
        self.returncode = None
        self.detenido = False

    def wait(self, timeout=None):
        if not self.detenido:
            raise subprocess.TimeoutExpired(cmd="cline-cli", timeout=timeout)
        self.returncode = -9
        return self.returncode


def test_esperar_hijo_detiene_por_iteraciones_y_devuelve_entero(monkeypatch, tmp_path):
    salida = tmp_path / "deleg_112233445566.out.json"
    salida.write_text("\n".join(_linea_iteracion(n) for n in range(1, 6)) + "\n", encoding="utf-8")
    proc = _PopenPorIteraciones()
    detenidos = []

    def detener(pid):
        detenidos.append(pid)
        proc.detenido = True
        return True

    monkeypatch.setattr("src.core.presupuesto.detener_proceso", detener)

    rc = delegacion._esperar_hijo(proc, salida, None, 1, intervalo=0.05, max_iteraciones=2)

    assert detenidos == [8888]
    assert isinstance(rc, int)
    assert rc is not delegacion._SIGUE_CORRIENDO
    assert rc == -9
    assert presupuesto.ruta_marcador_iteraciones(salida).exists()


def test_dry_run_informa_el_limite_de_iteraciones():
    # Encargo 27 y recalibracion 26-dic-2026: el defecto sale del bloque por_rol
    # (programador 25 min / 0.20 / 360).
    assert lanzar_agente_rol("programador", "x", dry_run=True)["max_iteraciones"] == 360
    assert lanzar_agente_rol("programador", "x", dry_run=True)["tope_usd"] == pytest.approx(0.20)
    assert lanzar_agente_rol("programador", "x", dry_run=True)["max_minutos"] == pytest.approx(25.0)
    assert lanzar_agente_rol("programador", "x", dry_run=True, max_iteraciones=7)["max_iteraciones"] == 7
    assert lanzar_agente_rol("programador", "x", dry_run=True, max_minutos=3)["max_minutos"] == pytest.approx(3.0)
    # `<= 0` desactiva el freno: no se pasa limite (None) al despacho.
    assert lanzar_agente_rol("programador", "x", dry_run=True, max_iteraciones=0)["max_iteraciones"] is None
    assert lanzar_agente_rol("programador", "x", dry_run=True, max_minutos=0)["max_minutos"] is None


def test_main_acepta_max_iteraciones_y_tope_flujo(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("ECOSISTEMA_DELEGATION_LEDGER", str(tmp_path / "ledger.jsonl"))
    monkeypatch.delenv("ECOSISTEMA_DELEGATION_DEPTH", raising=False)

    rc = delegacion._main(
        [
            "--agent", "programador", "--task", "x", "--dry-run",
            "--max-iteraciones", "7", "--tope-flujo-usd", "0.2",
        ]
    )
    salida = json.loads(capsys.readouterr().out)

    assert rc == 0
    assert salida["max_iteraciones"] == 7
    assert salida["tope_flujo_usd"] == pytest.approx(0.2)


# --- Encargo 26 / Bloque 3: --tope-flujo-usd ------------------------------------------------


def test_flujo_agotado_no_llama_al_despacho(monkeypatch, tmp_path):
    panel = _preparar_tope(monkeypatch, tmp_path)
    _ledger_con_gasto(panel, "f", 0.35)  # config: tope del flujo 0.35 => agotado

    monkeypatch.setattr(
        "src.core.runner._despachar_en_segundo_plano",
        lambda *_a, **_k: pytest.fail("el flujo agoto su tope: no debe lanzarse nada"),
    )

    resultado = lanzar_agente_rol("programador", "x", flujo="f", detach=True)

    assert resultado["bloqueado_por_presupuesto"] is True
    assert resultado["tope_usd"] == pytest.approx(0.35)


def test_tope_flujo_por_parametro_desbloquea_y_usa_el_saldo(monkeypatch, tmp_path):
    panel = _preparar_tope(monkeypatch, tmp_path)
    _ledger_con_gasto(panel, "f", 0.06)  # saldo con tope 0.10 => 0.04
    llamadas = {}

    def falso(*args, **kwargs):
        llamadas["args"] = args
        llamadas["kwargs"] = kwargs
        return {"completado": True, "estado": "completado"}

    monkeypatch.setattr("src.core.runner._despachar_en_segundo_plano", falso)

    resultado = lanzar_agente_rol("programador", "x", flujo="f", detach=True, tope_flujo_usd=0.10)

    assert resultado.get("bloqueado_por_presupuesto") is None
    assert resultado["completado"] is True
    # Tope efectivo del despacho = min(tope del rol 0.12, saldo 0.04)
    assert resultado["tope_usd"] == pytest.approx(0.04)
    assert resultado["tope_flujo_usd"] == pytest.approx(0.10)
    assert llamadas["kwargs"]["tope_usd"] == pytest.approx(0.04)


# --- Encargo 27: procedencia de despachos CORTADOS (tope / iteraciones) ---------------------


def _restaurar_procedencia_real(monkeypatch, tmp_path):
    """Devuelve `registrar_procedencia` a la real y la redirige a un JSONL de `tmp_path`."""
    from src.core import gate_modelos

    provenance = tmp_path / "prov.jsonl"
    monkeypatch.setattr("src.core.gate_modelos._LOG_PROCEDENCIA", provenance)
    monkeypatch.setattr("src.core.cierre.registrar_procedencia", gate_modelos.registrar_procedencia)
    monkeypatch.setattr("src.core.runner.registrar_procedencia", gate_modelos.registrar_procedencia)
    return provenance


def test_cierre_por_tope_sin_modelo_es_no_verificado_por_corte(monkeypatch, tmp_path):
    panel, salida, _clave = _lanzar_detach_vencido(monkeypatch, tmp_path)
    provenance = _restaurar_procedencia_real(monkeypatch, tmp_path)
    # El hijo alcanzo a emitir `usage` y el vigilante dejo el marcador, pero NUNCA emitio su
    # `run_result`: no hay ninguna fuente con el modelo.
    salida.write_text(_usage_de("agent_x", 0.06) + "\n", encoding="utf-8")
    presupuesto.detener_por_tope(salida, 4242, 0.06, 0.05, detener=lambda _pid: True)

    cierre = delegacion.cerrar_despacho(salida)

    assert cierre["estado"] == "detenido_por_tope"
    assert cierre["procedencia"] == "no_verificado_por_corte"
    assert cierre["procedencia"] != "UNKNOWN"  # el UNKNOWN generico es de un despacho que termino
    assert cierre["modelo_cline"] is None
    assert cierre["provider_cline"] is None
    assert cierre["modelo_declarado"] == _MODELO_GENEALOGIA  # el del SSOT
    assert cierre["verificado"] is False
    linea = _ultima_linea(panel)
    assert linea["estado"] == "detenido_por_tope"
    assert linea["procedencia"] == "no_verificado_por_corte"
    assert linea["verificado"] is False
    # Y queda distinguible en model_provenance.jsonl (veredicto y origen propios del corte).
    registro = json.loads(provenance.read_text(encoding="utf-8").strip().splitlines()[-1])
    assert registro["veredicto"] == "no_verificado_por_corte"
    assert registro["origen"] == "corte"
    assert registro["ok"] is False


def test_cierre_por_iteraciones_sin_modelo_es_no_verificado_por_corte(monkeypatch, tmp_path):
    panel, salida, _clave = _lanzar_detach_vencido(monkeypatch, tmp_path)
    provenance = _restaurar_procedencia_real(monkeypatch, tmp_path)
    salida.write_text(
        _usage_de("agent_x", 0.02) + "\n" + "\n".join(_linea_iteracion(n) for n in range(1, 4)) + "\n",
        encoding="utf-8",
    )
    presupuesto.detener_por_iteraciones(salida, 4242, 3, 2, detener=lambda _pid: True)

    cierre = delegacion.cerrar_despacho(salida)

    assert cierre["estado"] == "detenido_por_iteraciones"
    assert cierre["procedencia"] == "no_verificado_por_corte"
    assert cierre["modelo_cline"] is None
    assert cierre["modelo_declarado"] == _MODELO_GENEALOGIA
    assert cierre["verificado"] is False
    assert _ultima_linea(panel)["procedencia"] == "no_verificado_por_corte"
    registro = json.loads(provenance.read_text(encoding="utf-8").strip().splitlines()[-1])
    assert registro["veredicto"] == "no_verificado_por_corte"


def test_cierre_por_tope_con_run_result_aplica_el_veredicto_normal(monkeypatch, tmp_path):
    # Si el modelo SI llego (un run_result alcanzo a escribirse), se aplica la logica de la tarea 24.
    _panel, salida, _clave = _lanzar_detach_vencido(monkeypatch, tmp_path)
    salida.write_text(
        _usage_de("agent_x", 0.06) + "\n" + _linea_run_result(modelo=(_MODELO_GENEALOGIA, "openrouter")) + "\n",
        encoding="utf-8",
    )
    presupuesto.detener_por_tope(salida, 4242, 0.06, 0.05, detener=lambda _pid: True)

    cierre = delegacion.cerrar_despacho(salida)

    assert cierre["estado"] == "detenido_por_tope"
    assert cierre["procedencia"] == "MATCH"
    assert cierre["modelo_cline"] == _MODELO_GENEALOGIA
    assert cierre["verificado"] is False  # un corte nunca se presenta como verificado


# --- Encargo 27: monitor de espera larga ---------------------------------------------------


def test_monitor_acepta_una_espera_de_hasta_1200_segundos(tmp_path, capsys):
    assert delegacion.MAX_ESPERA_MONITOR == 1200
    ruta = tmp_path / "deleg_larga.out.json"
    ruta.write_text(_linea_done(texto="listo") + "\n", encoding="utf-8")
    rc = delegacion._main(["--monitor", str(ruta), "--max-espera", "1200"])
    salida = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert salida["completado"] is True  # sale en cuanto ve el `done`, no espera los 1200 s


def test_monitor_rechaza_una_espera_de_mas_de_1200_segundos(tmp_path):
    with pytest.raises(SystemExit):
        delegacion._main(["--monitor", str(tmp_path / "deleg_x.out.json"), "--max-espera", "1201"])


def test_monitor_de_espera_larga_usa_el_reloj_inyectado(tmp_path):
    # La espera ocurre DENTRO de Python (una sola llamada): el reloj inyectado demuestra que no
    # hay espera real ni comandos de shell repetidos.
    ruta = tmp_path / "deleg_larga2.out.json"
    ruta.write_text(
        json.dumps({"type": "agent_event", "event": {"type": "iteration_start"}}) + "\n",
        encoding="utf-8",
    )
    estado = {"t": 0.0}

    def reloj():
        return estado["t"]

    def dormir(segundos):
        estado["t"] += segundos

    resultado = monitorizar_salida(
        ruta, max_espera=900, intervalo=30.0, dormir=dormir, reloj=reloj
    )
    assert resultado["completado"] is False
    assert resultado["estado"] == "en_curso"
    assert resultado["segundos_esperados"] == pytest.approx(900.0)
    assert estado["t"] == pytest.approx(900.0)  # el reloj lo movio el sondeo, no una espera real


# --- H-7 (Bloque D3): procedencia rechazada = fallo duro + alerta local ---------------------


def _mismatch(monkeypatch, tmp_path):
    """Despacho `--detach` cuyo cierre acaba en MISMATCH (modelo real != declarado)."""
    panel, salida, clave = _lanzar_detach_vencido(monkeypatch, tmp_path)
    salida.write_text(
        _linea_done() + "\n" + _linea_run_result(modelo=("anthropic/claude-haiku-5.5", "openrouter")) + "\n",
        encoding="utf-8",
    )
    return panel, salida, clave


def test_h7_el_rechazo_queda_en_el_ledger_con_modelo_real_costo_y_sin_verificar(monkeypatch, tmp_path):
    panel, salida, clave = _mismatch(monkeypatch, tmp_path)
    res = monitorizar_salida(salida, clave=clave, max_espera=1, intervalo=0.01)
    assert res["cierre"]["estado"] == "procedencia_rechazada"

    linea = _ultima_linea(panel)
    assert linea["estado"] == "procedencia_rechazada"
    assert linea["verificado"] is False
    assert linea["modelo_declarado"] == _MODELO_GENEALOGIA
    assert linea["modelo_cline"] == "anthropic/claude-haiku-5.5"  # el modelo REAL, no el declarado
    assert linea["procedencia"] == "MISMATCH"
    assert linea["totalCost"] == 0.05218


def test_h7_el_rechazo_deja_una_alerta_local_legible(monkeypatch, tmp_path):
    _panel, salida, clave = _mismatch(monkeypatch, tmp_path)
    monitorizar_salida(salida, clave=clave, max_espera=1, intervalo=0.01)

    ruta = delegacion.ruta_alertas()
    assert ruta == tmp_path / "alertas_despachos.jsonl"  # hermetico: usa el override de logs
    assert ruta.exists()
    lineas = ruta.read_text(encoding="utf-8").strip().splitlines()
    assert len(lineas) == 1
    alerta = json.loads(lineas[0])
    assert alerta["tipo"] == "procedencia_rechazada"
    assert alerta["agent_id"] == "consulta-genealogia"
    assert alerta["clave"] == clave
    assert alerta["modelo_declarado"] == _MODELO_GENEALOGIA
    assert alerta["modelo_cline"] == "anthropic/claude-haiku-5.5"
    assert alerta["costo_usd"] == 0.05218
    assert alerta["verificado"] is False
    # La alerta es LOCAL: nada de red, Telegram ni correo.
    assert isinstance(alerta["ts"], (int, float))


def test_h7_el_monitor_sale_con_codigo_propio_cuando_la_procedencia_se_rechaza(monkeypatch, tmp_path, capsys):
    _panel, salida, clave = _mismatch(monkeypatch, tmp_path)
    rc = delegacion._main(["--monitor", str(salida), "--max-espera", "1", "--clave", clave])
    capturado = capsys.readouterr()
    assert rc == delegacion.RC_PROCEDENCIA_RECHAZADA == 5
    assert "AVISO: procedencia rechazada" in capturado.err
    assert json.loads(capturado.out)["estado"] == "procedencia_rechazada"


def test_h7_la_via_sincrona_sale_con_5_y_el_caso_bueno_sigue_saliendo_con_0(monkeypatch, capsys):
    monkeypatch.setattr(
        delegacion,
        "lanzar_agente_rol",
        lambda *a, **k: {
            "agent_id": "programador",
            "cierre": {"estado": "procedencia_rechazada"},
            "returncode": 0,
        },
    )
    rc = delegacion._main(["--agent", "programador", "--task", "x"])
    capturado = capsys.readouterr()
    assert rc == delegacion.RC_PROCEDENCIA_RECHAZADA
    assert "AVISO: procedencia rechazada" in capturado.err

    monkeypatch.setattr(
        delegacion,
        "lanzar_agente_rol",
        lambda *a, **k: {"agent_id": "programador", "cierre": {"estado": "completado"}, "returncode": 0},
    )
    assert delegacion._main(["--agent", "programador", "--task", "x"]) == 0


def test_h7_registrar_alerta_no_tumba_el_cierre_si_no_puede_escribir(monkeypatch, tmp_path):
    # `no` es un ARCHIVO: no se puede crear `no/existe/` dentro, asi que la escritura falla.
    (tmp_path / "no").write_text("estoy en medio", encoding="utf-8")
    # E1a: `registrar_alerta_procedencia` vive en `src.core.ledger` y resuelve `ruta_alertas` en SU
    # modulo; parchear la fachada `delegacion` ya no surtiria efecto.
    monkeypatch.setattr(
        "src.core.ledger.ruta_alertas", lambda: tmp_path / "no" / "existe" / "alertas.jsonl"
    )
    assert delegacion.registrar_alerta_procedencia({"estado": "procedencia_rechazada"}) is None


# --- Encargo 29 (S2.24): monitor compacto = esperas baratas del orquestador -------------------


def test_monitor_compacto_imprime_una_sola_linea_con_lo_justo(monkeypatch, tmp_path, capsys):
    _panel, salida, clave = _lanzar_detach_vencido(monkeypatch, tmp_path)
    salida.write_text(
        _usage_de("agent_x", 0.05218) + "\n" + _linea_done() + "\n"
        + _linea_run_result(modelo=(_MODELO_GENEALOGIA, "openrouter")) + "\n",
        encoding="utf-8",
    )

    rc = delegacion._main(["--monitor", str(salida), "--compacto", "--max-espera", "1", "--clave", clave])

    capturado = capsys.readouterr()
    assert rc == 0
    lineas = capturado.out.strip().splitlines()
    assert len(lineas) == 1  # UNA sola linea JSON corta (no el JSON indentado del modo normal)
    resumen = json.loads(lineas[0])
    assert resumen["estado"] == "completado"
    assert resumen["completado"] is True
    assert resumen["cierre"] == "completado"
    assert resumen["procedencia"] == "MATCH"
    assert resumen["clave"] == clave
    assert resumen["iteraciones"] == 28  # del run_result del hijo
    assert resumen["costo_usd"] == pytest.approx(0.05218)  # presupuesto.costo_acumulado
    assert resumen["salida"] == str(salida)  # para volver a vigilar
    assert resumen["segundos_esperados"] >= 0


def test_monitor_compacto_reporta_el_avance_del_hijo_sin_cerrar(monkeypatch, tmp_path, capsys):
    _panel, salida, clave = _lanzar_detach_vencido(monkeypatch, tmp_path)
    monkeypatch.setattr(presupuesto, "pid_vivo", lambda pid: int(pid) == 4242)
    salida.write_text(
        _usage_de("agent_x", 0.02) + "\n"
        + json.dumps({"type": "agent_event", "event": {"type": "iteration_start"}}) + "\n",
        encoding="utf-8",
    )

    rc = delegacion._main(["--monitor", str(salida), "--compacto", "--max-espera", "0", "--clave", clave])

    assert rc == 0
    resumen = json.loads(capsys.readouterr().out.strip())
    assert resumen["completado"] is False
    assert resumen["estado"] == "en_curso"
    assert resumen["cierre"] is None and resumen["procedencia"] is None
    assert resumen["iteraciones"] == 1  # presupuesto.iteraciones_acumuladas del hijo
    assert resumen["costo_usd"] == pytest.approx(0.02)


def test_monitor_compacto_sale_antes_del_maximo_si_el_hijo_cierra(tmp_path):
    # Hermetico: el reloj lo mueve el sondeo. El `done` aparece en el primer sondeo, asi que la
    # llamada devuelve MUCHO antes de --max-espera (no agota los 25 s).
    ruta = tmp_path / "deleg_c29.out.json"
    estado = {"t": 0.0}

    def reloj_falso():
        return estado["t"]

    def dormir_falso(segundos):
        estado["t"] += segundos
        ruta.write_text(_linea_done(texto="hecho") + "\n", encoding="utf-8")

    resumen = delegacion.monitorizar_compacto(
        ruta, max_espera=25, intervalo=2.0, clave="c29", dormir=dormir_falso, reloj=reloj_falso
    )

    assert resumen["completado"] is True
    assert resumen["estado"] == "completado"
    assert 0 < resumen["segundos_esperados"] < 25


def test_monitor_compacto_mantiene_el_codigo_5_de_procedencia_rechazada(monkeypatch, tmp_path, capsys):
    _panel, salida, clave = _mismatch(monkeypatch, tmp_path)

    rc = delegacion._main(["--monitor", str(salida), "--compacto", "--max-espera", "1", "--clave", clave])

    capturado = capsys.readouterr()
    assert rc == delegacion.RC_PROCEDENCIA_RECHAZADA == 5
    lineas = capturado.out.strip().splitlines()
    assert len(lineas) == 1
    resumen = json.loads(lineas[0])
    assert resumen["estado"] == "procedencia_rechazada"
    assert resumen["completado"] is False
    assert resumen["procedencia"] == "MISMATCH"
    assert "AVISO: procedencia rechazada" in capturado.err


def test_monitor_compacto_usa_el_costo_del_cierre_si_el_hijo_no_emite_usage(monkeypatch, tmp_path):
    # Hijo detenido por tope sin eventos `usage`: el costo sale del marcador/cierre.
    _panel, salida, clave = _lanzar_detach_vencido(monkeypatch, tmp_path)
    presupuesto.detener_por_tope(salida, 4242, 0.06, 0.05, detener=lambda _pid: True)

    resumen = delegacion.monitorizar_compacto(salida, max_espera=0, intervalo=0.01, clave=clave)

    assert resumen["estado"] == "detenido_por_tope"
    assert resumen["completado"] is False
    assert resumen["costo_usd"] == pytest.approx(0.06)


# --- E1b: la fachada CLI y los modulos de responsabilidad unica ------------------------------

# Nombres que el ecosistema importa de `src.core.delegacion` (sesion_raiz, evals, presupuesto y
# las pruebas). Si la fachada deja de exponer uno, el despacho se rompe en tiempo de import.
_NOMBRES_DE_LA_FACHADA = (
    "lanzar_agente_rol",
    "cerrar_despacho",
    "monitorizar_salida",
    "monitorizar_compacto",
    "construir_comando",
    "resolver_modelo_rol",
    "normalizar_rol",
    "clave_idempotencia",
    "despacho_reciente",
    "anotar_despacho",
    "extraer_metricas",
    "buscar_evento_done",
    "buscar_run_result",
    "profundidad_actual",
    "entorno_hijo",
    "MAX_DEPTH",
    "DelegacionBloqueadaError",
    "RolDesconocidoError",
    "RC_PROCEDENCIA_RECHAZADA",
    "ruta_ledger",
    "ruta_logs_delegacion",
    "ruta_alertas",
    "_despachar_en_segundo_plano",
    "_main",
    "_ROOT",
)


def test_la_fachada_expone_lo_que_usan_los_consumidores():
    from src.core import cierre, monitor, runner

    faltantes = [nombre for nombre in _NOMBRES_DE_LA_FACHADA if not hasattr(delegacion, nombre)]
    assert faltantes == []
    # El mismo objeto, no una copia: la fachada no puede divergir del modulo que lo define.
    assert delegacion.lanzar_agente_rol is runner.lanzar_agente_rol
    assert delegacion.cerrar_despacho is cierre.cerrar_despacho
    assert delegacion.monitorizar_salida is monitor.monitorizar_salida


# Limite de 500 lineas por modulo del despacho (26-dic-2026). Los modulos que entran son los
# del arbol de despacho, incluidos los extraidos ese dia: un limite que solo cubre los modulos
# viejos deja pasar el mismo movimiento al reves (vaciar la fachada en un modulo nuevo igual de
# gordo). El reparto lo decide `arquitecto-ecosistema`; lo implementa `programador`.
_MODULOS_DEL_DESPACHO = (
    "delegacion",
    "roles_repo",
    "ledger",
    "eventos",
    "cortacircuito",
    "cierre",
    "cierre_cortes",
    "cascada_detached",
    "monitor",
    "frenos_ejecucion",
    "runner",
    "monitor_desacoplado",
    "frenos_cli",
    "cli_opciones",
    "lock_workspace",
    "proceso_hijo",
    "git_bin",
    "aviso_procedencia",
)

LIMITE_LINEAS_MODULO = 500


def test_ningun_modulo_del_despacho_supera_500_lineas():
    base = Path(__file__).parent
    for nombre in _MODULOS_DEL_DESPACHO:
        ruta = base / f"{nombre}.py"
        assert ruta.is_file(), (
            f"falta src/core/{nombre}.py: actualiza la lista del limite "
            "(_MODULOS_DEL_DESPACHO), no la dejes obsoleta"
        )
        lineas = len(ruta.read_text(encoding="utf-8").splitlines())
        assert lineas < LIMITE_LINEAS_MODULO, (
            f"src/core/{nombre}.py tiene {lineas} lineas (limite {LIMITE_LINEAS_MODULO}): la "
            "responsabilidad de mas no se queda en el modulo, se MUEVE a otro (decide el reparto: "
            "`arquitecto-ecosistema`; implementa: `programador`). Pasar codigo a un modulo nuevo "
            "sin adelgazar el de origen no arregla nada"
        )


def test_la_cli_de_la_fachada_sigue_siendo_la_misma(capsys):
    rc = delegacion._main(["--dry-run", "--agent", "programador", "--task", "x"])
    salida = json.loads(capsys.readouterr().out)

    assert rc == 0
    for campo in ("agent_id", "provider", "model", "dry_run"):
        assert campo in salida
    assert salida["dry_run"] is True
    with pytest.raises(SystemExit):
        delegacion._main(["--help"])


def test_los_modulos_del_despacho_cargan_sin_ciclos_de_import():
    import importlib

    # Orden inverso al del grafo (runner primero): un ciclo que el import normal esconde
    # (porque el modulo ya esta en sys.modules) aparece al pedirlo en este orden.
    for nombre in ("runner", "monitor", "cierre", "cortacircuito"):
        assert importlib.import_module(f"src.core.{nombre}") is not None


# --- S2.42: restriccion fija sobre .env en el comando de despacho ---


def test_construir_comando_agrega_restriccion_env_una_sola_vez(monkeypatch):
    monkeypatch.setattr(
        "src.core.runner.subprocess.Popen",
        lambda *_a, **_k: pytest.fail("no debe lanzar ningun proceso externo"),
    )
    linea = delegacion.RESTRICCION_ENV_TAREA
    for rol in ("arquitecto-ecosistema", "programador", "despachador"):
        cmd, _p, _m, _prio = construir_comando(rol, "planifica el canal")
        tarea_cmd = cmd[-1]
        assert tarea_cmd.startswith("planifica el canal")
        assert tarea_cmd.endswith(linea)
        assert tarea_cmd.count(linea) == 1

        # Idempotente: si ya contiene la restriccion, no se duplica.
        cmd_rep, _p2, _m2, _prio2 = construir_comando(rol, tarea_cmd)
        assert cmd_rep[-1] == tarea_cmd
        assert cmd_rep[-1].count(linea) == 1

    res = lanzar_agente_rol("arquitecto-ecosistema", "audita arquitectura", dry_run=True)
    assert res["comando"][-1].count(linea) == 1


# --- Paso 1: CLI --motivo-override y bloqueo de overrides no autorizados a OpenRouter ---


def test_cli_delegacion_bloquea_override_openrouter_sin_motivo(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("ECOSISTEMA_DELEGATION_LEDGER", str(tmp_path / "ledger.jsonl"))
    monkeypatch.delenv("ECOSISTEMA_DELEGATION_DEPTH", raising=False)
    monkeypatch.delenv("ECOSISTEMA_POLITICA_MOTOR", raising=False)
    monkeypatch.delenv("ECOSISTEMA_MOTIVO_OVERRIDE", raising=False)

    rc_pol = delegacion._main(
        ["--agent", "programador", "--task", "x", "--politica", "openrouter", "--dry-run"]
    )
    err_pol = capsys.readouterr().err
    assert rc_pol == 2
    assert "Override bloqueado" in err_pol

    rc_bolsa = delegacion._main(
        ["--agent", "programador", "--task", "x", "--bolsa", "openrouter", "--dry-run"]
    )
    err_bolsa = capsys.readouterr().err
    assert rc_bolsa == 2
    assert "Override bloqueado" in err_bolsa


def test_cli_delegacion_acepta_motivo_override_y_lo_propaga(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("ECOSISTEMA_DELEGATION_LEDGER", str(tmp_path / "ledger.jsonl"))
    monkeypatch.delenv("ECOSISTEMA_DELEGATION_DEPTH", raising=False)
    monkeypatch.delenv("ECOSISTEMA_POLITICA_MOTOR", raising=False)
    monkeypatch.delenv("ECOSISTEMA_MOTIVO_OVERRIDE", raising=False)

    rc = delegacion._main(
        [
            "--agent", "programador", "--task", "x", "--politica", "openrouter",
            "--motivo-override", "excepcion_prueba_cli", "--dry-run",
        ]
    )
    salida = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert salida["politica"] == "openrouter"
    assert salida["motor"] == "openrouter"
    assert salida["motivo_clasificado"] == "override_excepcion"
    assert salida["motivo_override"] == "excepcion_prueba_cli"



