import json
import subprocess
from pathlib import Path

import pytest

from src.core import delegacion
from src.core.delegacion import (
    DelegacionBloqueadaError,
    buscar_evento_done,
    clave_idempotencia,
    construir_comando,
    entorno_hijo,
    lanzar_agente_rol,
    monitorizar_salida,
    profundidad_actual,
    resolver_modelo_rol,
)


class _ProcFalso:
    """Proceso falso para probar el despacho sin lanzar cline-cli real."""

    returncode = 0
    stdout = ""
    stderr = ""


class _PopenFalso:
    """Proceso falso (Popen) para probar el modo detach sin lanzar cline-cli real."""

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


def test_resolver_modelo_rol_registrado():
    # Rol genealogia declarado como deepseek v4.1 flash (prioridad mid)
    provider, model, prioridad = resolver_modelo_rol("rol-genealogia")
    assert provider == "openrouter"
    assert model == "deepseek/deepseek-v4.1-flash"
    assert prioridad == "mid"


def test_resolver_modelo_rol_arquitecto_es_max():
    provider, model, prioridad = resolver_modelo_rol("rol-arquitecto")
    assert provider == "openrouter"
    assert model == "deepseek/deepseek-v4.1-flash"
    assert prioridad == "max"


def test_resolver_modelo_rol_desconocido_aplica_fallback_max():
    # Un rol no registrado nunca debe heredar un modelo debil
    provider, model, prioridad = resolver_modelo_rol("rol-inexistente")
    assert provider == "openrouter"
    assert model == "deepseek/deepseek-v4.1-flash"
    assert prioridad == "max"


def test_construir_comando_fuerza_modelo_y_provider():
    cmd, provider, model, _prioridad = construir_comando("rol-genealogia", "tarea de prueba")
    assert "--provider" in cmd
    assert provider in cmd
    assert "--model" in cmd
    assert model in cmd
    # El system prompt (SKILL.md) debe ir embebido
    assert "--system" in cmd
    idx = cmd.index("--system")
    assert "Skill: Agente Genealogista" in cmd[idx + 1]


def test_construir_comando_modo_yolo_por_defecto():
    cmd, _provider, _model, _prioridad = construir_comando("rol-genealogia", "tarea")
    assert "-y" in cmd  # modo autonomo por defecto
    assert "--auto-approve" not in cmd


def test_construir_comando_modo_act_sin_yolo():
    cmd, _provider, _model, _prioridad = construir_comando("rol-genealogia", "tarea", yolo=False)
    assert "-y" not in cmd
    assert "--auto-approve" in cmd


def test_lanzar_agente_rol_dry_run_no_ejecuta():
    resultado = lanzar_agente_rol("rol-genealogia", "consulta", dry_run=True)
    assert resultado["dry_run"] is True
    assert resultado["model"] == "deepseek/deepseek-v4.1-flash"
    assert resultado["prioridad"] == "mid"
    # No debe devolver salida de proceso real
    assert "stdout" not in resultado


def test_rol_sin_skill_falla():
    with pytest.raises(FileNotFoundError):
        construir_comando("rol-que-no-existe", "tarea")


# --- Cortacircuito de delegacion (anti-"tormenta de spawns") ---


def test_guardrail_terminal_inyectado_en_system_prompt():
    cmd, _p, _m, _prio = construir_comando("rol-genealogia", "tarea")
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
    resultado = lanzar_agente_rol("rol-genealogia", "tarea raiz", dry_run=True)
    assert resultado["dry_run"] is True
    assert resultado["profundidad"] == 0


def test_cortacircuito_bloquea_reentrada(monkeypatch):
    # Un hijo (depth=1) NO puede volver a despachar (fail-closed).
    monkeypatch.setenv("ECOSISTEMA_DELEGATION_DEPTH", "1")
    with pytest.raises(DelegacionBloqueadaError):
        lanzar_agente_rol("rol-genealogia", "tarea anidada", dry_run=False)


def test_cortacircuito_dry_run_no_spawnea_en_profundidad(monkeypatch):
    # dry_run no genera proceso: se permite inspeccionar el comando aun en profundidad.
    monkeypatch.setenv("ECOSISTEMA_DELEGATION_DEPTH", "1")
    resultado = lanzar_agente_rol("rol-genealogia", "inspeccion", dry_run=True)
    assert resultado["profundidad"] == 1


def test_clinerules_apunta_a_la_via_forzada_y_prohibe_team_tools():
    reglas = (Path(__file__).resolve().parents[2] / ".clinerules").read_text(encoding="utf-8")
    assert "python -m src.core.delegacion" in reglas
    for linea in reglas.splitlines():
        if "team_run_task" in linea or "spawn_agent" in linea:
            assert "PROHIBIDO" in linea, f"Linea sin PROHIBIDO: {linea}"


# --- Idempotencia de despacho (anti-duplicados) ---


def test_clave_idempotencia_es_estable_y_discrimina():
    assert clave_idempotencia("rol-genealogia", "x") == clave_idempotencia("rol-genealogia", "x")
    assert clave_idempotencia("rol-genealogia", "x") != clave_idempotencia("rol-genealogia", "y")
    assert clave_idempotencia("rol-genealogia", "x") != clave_idempotencia("rol-otro", "x")


def test_idempotencia_omite_despacho_repetido(monkeypatch, tmp_path):
    panel = tmp_path / "ledger.jsonl"
    monkeypatch.setenv("ECOSISTEMA_DELEGATION_LEDGER", str(panel))
    monkeypatch.delenv("ECOSISTEMA_DELEGATION_DEPTH", raising=False)
    monkeypatch.setattr("src.core.delegacion.registrar_procedencia", lambda *a, **k: None)
    monkeypatch.setattr("src.core.delegacion.subprocess.run", lambda *a, **k: _ProcFalso())

    primero = lanzar_agente_rol("rol-genealogia", "consulta", dry_run=False)
    assert primero.get("omitido") is not True
    assert panel.exists()

    segundo = lanzar_agente_rol("rol-genealogia", "consulta", dry_run=False)
    assert segundo.get("omitido") is True
    assert segundo.get("motivo") == "idempotencia"


def test_idempotencia_no_aplica_en_dry_run(monkeypatch, tmp_path):
    panel = tmp_path / "ledger.jsonl"
    monkeypatch.setenv("ECOSISTEMA_DELEGATION_LEDGER", str(panel))
    monkeypatch.delenv("ECOSISTEMA_DELEGATION_DEPTH", raising=False)

    resultado = lanzar_agente_rol("rol-genealogia", "consulta", dry_run=True)
    assert resultado.get("omitido") is None
    assert not panel.exists()


def test_idempotencia_expira_por_ttl(monkeypatch, tmp_path):
    panel = tmp_path / "ledger.jsonl"
    monkeypatch.setenv("ECOSISTEMA_DELEGATION_LEDGER", str(panel))
    monkeypatch.delenv("ECOSISTEMA_DELEGATION_DEPTH", raising=False)
    # Entrada vieja (ts=0 => fuera de la ventana TTL)
    panel.write_text(
        json.dumps({"clave": clave_idempotencia("rol-genealogia", "consulta"), "ts": 0.0}) + "\n",
        encoding="utf-8",
    )
    monkeypatch.setattr("src.core.delegacion.registrar_procedencia", lambda *a, **k: None)
    monkeypatch.setattr("src.core.delegacion.subprocess.run", lambda *a, **k: _ProcFalso())

    resultado = lanzar_agente_rol("rol-genealogia", "consulta", dry_run=False)
    assert resultado.get("omitido") is not True  # TTL expirado => se vuelve a despachar


# --- Idempotencia robusta a despachos interrumpidos (timeout del shell) ---


def test_idempotencia_no_envenena_tras_despacho_fallido(monkeypatch, tmp_path):
    # Un despacho que FALLA (rc!=0) NO se registra: el reintento debe volver a ejecutarse.
    # Esto corrige el fallo observado: timeout del shell dejaba la clave "reciente" y
    # todos los reintentos respondian "Idempotencia: despacho omitido".
    panel = tmp_path / "ledger.jsonl"
    monkeypatch.setenv("ECOSISTEMA_DELEGATION_LEDGER", str(panel))
    monkeypatch.delenv("ECOSISTEMA_DELEGATION_DEPTH", raising=False)
    monkeypatch.setattr("src.core.delegacion.registrar_procedencia", lambda *a, **k: None)

    class _ProcFallo(_ProcFalso):
        returncode = 1

    monkeypatch.setattr("src.core.delegacion.subprocess.run", lambda *a, **k: _ProcFallo())
    fallo = lanzar_agente_rol("rol-genealogia", "consulta", dry_run=False)
    assert fallo["returncode"] == 1
    assert not panel.exists()  # un despacho fallido no se registra

    # El reintento NO se omite (no hay entrada "completado").
    monkeypatch.setattr("src.core.delegacion.subprocess.run", lambda *a, **k: _ProcFalso())
    reintento = lanzar_agente_rol("rol-genealogia", "consulta", dry_run=False)
    assert reintento.get("omitido") is not True
    assert panel.exists()  # ahora si: exito => registrado (dedupe)


def test_despacho_reciente_ignora_lanzado_tras_ventana(tmp_path):
    panel = tmp_path / "ledger.jsonl"
    clave = delegacion.clave_idempotencia("rol-genealogia", "consulta")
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
    monkeypatch.setattr("src.core.delegacion.registrar_procedencia", lambda *a, **k: None)
    monkeypatch.setattr("src.core.delegacion.subprocess.Popen", lambda *a, **k: _PopenFalso(returncode=0))

    resultado = lanzar_agente_rol("rol-genealogia", "consulta detach", dry_run=False, detach=True, espera=5)
    assert resultado["detached"] is True
    assert resultado["completado"] is True
    assert resultado["returncode"] == 0
    assert resultado["pid"] == 4242
    assert panel.exists()  # exito => registrado (dedupe)

    # El reintento se omite por idempotencia (despacho completado).
    segundo = lanzar_agente_rol("rol-genealogia", "consulta detach", dry_run=False, detach=True, espera=5)
    assert segundo.get("omitido") is True


def test_lanzar_agente_rol_detach_sigue_en_segundo_plano(monkeypatch, tmp_path):
    panel = tmp_path / "ledger.jsonl"
    monkeypatch.setenv("ECOSISTEMA_DELEGATION_LEDGER", str(panel))
    monkeypatch.setenv("ECOSISTEMA_DELEGATION_LOGS_DIR", str(tmp_path))
    monkeypatch.delenv("ECOSISTEMA_DELEGATION_DEPTH", raising=False)
    monkeypatch.setattr("src.core.delegacion.registrar_procedencia", lambda *a, **k: None)
    monkeypatch.setattr("src.core.delegacion.subprocess.Popen", lambda *a, **k: _PopenFalso(expira=True))

    resultado = lanzar_agente_rol("rol-genealogia", "consulta larga", dry_run=False, detach=True, espera=1)
    assert resultado["detached"] is True
    assert resultado["completado"] is False
    assert resultado["pid"] == 4242
    assert Path(resultado["salida"]).exists()
    # Se registra como "lanzado" (bloqueo corto; no impide reintentos de completados).
    ultimo = json.loads(panel.read_text(encoding="utf-8").strip().splitlines()[-1])
    assert ultimo["estado"] == "lanzado"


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
    assert resultado["completado"] is True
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
        delegacion._main(["--monitor", "x", "--agent", "rol-aula", "--task", "y"])


def test_clinerules_usa_monitor_y_prohibe_vigilancia_repetida():
    # El orquestador DEBE vigilar con --monitor y NUNCA con Start-Sleep + tail repetidos ni
    # pidiendo al usuario detener un despacho lento (guard anti-bucle del arnes).
    reglas = (Path(__file__).resolve().parents[2] / ".clinerules").read_text(encoding="utf-8")
    assert "--monitor" in reglas
    assert "--max-espera" in reglas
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

