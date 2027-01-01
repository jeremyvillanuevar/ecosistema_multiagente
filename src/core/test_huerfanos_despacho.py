"""Pruebas hermeticas de huerfanos de despacho (deteccion, cierre seguro y veto a la infra).

Ninguna prueba lanza procesos ni envia senales: `pid_vivo` y `con_done` se inyectan y todo el
trabajo ocurre en `tmp_path`.
"""

from __future__ import annotations

import json
from pathlib import Path

from src.core import huerfanos_despacho as hd

_LINEA_HUB = (
    r"C:\Users\x\AppData\Local\Cline\cline-cli.exe --cline-hub-daemon --cwd "
    r"C:\Users\x\AppData\Local\Cline --host 127.0.0.1 --port 25463 --pathname /hub"
)
_LINEA_BACKEND = (
    r'"C:\Users\x\AppData\Local\Cline\cline-cli.exe" run --use-system-ca --no-env-file '
    r"\\?\C:\Users\x\AppData\Local\Cline\bin\desktop-backend\index.js"
)
_LINEA_DESPACHO = (
    r"C:\Users\x\AppData\Local\Cline\cline-cli.exe --provider openrouter --model "
    r"@preset/ejecutor-cohere-fp8 --cwd C:\Proyectos\Ecosistema_Multiagente -y --json hola"
)


def _aislar(monkeypatch, tmp_path):
    """Aisla el ledger y el directorio de logs (nada toca `logs/` real)."""
    panel = tmp_path / "ledger.jsonl"
    logs = tmp_path / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("ECOSISTEMA_DELEGATION_LEDGER", str(panel))
    monkeypatch.setenv("ECOSISTEMA_DELEGATION_LOGS_DIR", str(logs))
    return panel, logs


def _grupo(logs: Path, tag: str, *, pid=4242, clave=None, cierre=False, meta=True, done=False):
    """Crea los artefactos de un grupo `deleg_<tag>.*` como los deja un despacho real."""
    if meta:
        datos = {"agent_id": "programador", "clave": clave or f"{tag}-clave", "pid": pid}
        (logs / f"deleg_{tag}.meta.json").write_text(json.dumps(datos), encoding="utf-8")
    salida = logs / f"deleg_{tag}.out.json"
    if done:
        evento = {"type": "agent_event", "event": {"type": "done", "text": "fin"}}
        salida.write_text(json.dumps(evento) + "\n", encoding="utf-8")
    else:
        salida.write_text("", encoding="utf-8")
    if cierre:
        (logs / f"deleg_{tag}.cierre.json").write_text('{"estado": "completado"}', encoding="utf-8")
    return salida


# --- Clasificacion de lineas de comandos ---------------------------------------------------


def test_clasifica_la_infraestructura_de_cline_desktop():
    assert hd.clasificar_linea_comandos(_LINEA_HUB) == hd.INFRAESTRUCTURA
    assert hd.clasificar_linea_comandos(_LINEA_BACKEND) == hd.INFRAESTRUCTURA
    assert hd.es_infraestructura_de_cline(_LINEA_HUB) is True


def test_clasifica_un_hijo_de_despacho_y_lo_desconocido():
    assert hd.clasificar_linea_comandos(_LINEA_DESPACHO) == hd.DESPACHO
    assert hd.clasificar_linea_comandos("notepad.exe") == hd.DESCONOCIDO
    assert hd.clasificar_linea_comandos(None) == hd.DESCONOCIDO
    assert hd.es_infraestructura_de_cline(_LINEA_DESPACHO) is False


def test_la_infraestructura_gana_aunque_la_linea_traiga_banderas_de_despacho():
    """Veto conservador: el hub manda aunque la linea mencione `--provider`/`--cwd`."""
    linea = _LINEA_HUB + " --provider openrouter --model @preset/x --cwd C:\\otro"
    assert hd.clasificar_linea_comandos(linea) == hd.INFRAESTRUCTURA


# --- Deteccion -----------------------------------------------------------------------------


def test_detecta_huerfano_pid_muerto_sin_cierre(tmp_path):
    _grupo(tmp_path, "aaa", pid=111)
    grupos = hd.detectar(tmp_path, pid_vivo=lambda pid: False)
    assert [grupo.tag for grupo in grupos] == ["aaa"]
    assert grupos[0].pid == 111
    assert grupos[0].clave == "aaa-clave"
    assert grupos[0].agent_id == "programador"
    assert hd.MOTIVO_MUERTE_SILENCIOSA in grupos[0].motivo


def test_no_reporta_un_grupo_ya_cerrado(tmp_path):
    _grupo(tmp_path, "bbb", pid=222, cierre=True)
    assert hd.detectar(tmp_path, pid_vivo=lambda pid: False) == []
    assert hd.inventariar(tmp_path, pid_vivo=lambda pid: False)["grupos"] == []


def test_no_reporta_un_despacho_en_curso(tmp_path):
    _grupo(tmp_path, "ccc", pid=333)
    inventario = hd.inventariar(tmp_path, pid_vivo=lambda pid: True)
    assert inventario["resumen"]["en_curso"] == 1
    assert inventario["resumen"]["muerte_silenciosa"] == 0
    assert hd.detectar(tmp_path, pid_vivo=lambda pid: True) == []


def test_un_grupo_con_done_no_se_cierra_como_muerte_silenciosa(tmp_path):
    """El hijo termino y dejo `done`: no es una muerte silenciosa y no se toca."""
    _grupo(tmp_path, "ddd", pid=444, done=True)
    inventario = hd.inventariar(tmp_path, pid_vivo=lambda pid: False)
    assert inventario["resumen"]["con_done_sin_cierre"] == 1
    assert inventario["resumen"]["muerte_silenciosa"] == 0
    assert inventario["grupos"][0].estado == hd.GRUPO_CON_DONE


def test_meta_sin_pid_y_meta_ilegible_se_conservan(tmp_path):
    _grupo(tmp_path, "eee", pid=None)
    (tmp_path / "deleg_fff.meta.json").write_text("{roto", encoding="utf-8")
    (tmp_path / "deleg_fff.out.json").write_text("", encoding="utf-8")
    inventario = hd.inventariar(tmp_path, pid_vivo=lambda pid: False)
    estados = {grupo.tag: grupo.estado for grupo in inventario["grupos"]}
    assert estados == {"eee": hd.GRUPO_SIN_PID, "fff": hd.GRUPO_ILEGIBLE}
    assert hd.detectar(tmp_path, pid_vivo=lambda pid: False) == []


def test_resumen_conserva_las_claves_historicas_de_salud(tmp_path):
    """`salud.leer_grupos_deleg` publica estas tres claves: deben seguir existiendo."""
    _grupo(tmp_path, "ggg", pid=777)
    _grupo(tmp_path, "hhh", pid=888, cierre=True)
    resumen = hd.inventariar(tmp_path, pid_vivo=lambda pid: False)["resumen"]
    assert resumen["con_meta"] == 2
    assert resumen["sin_cierre"] == 1
    assert resumen["muerte_silenciosa"] == 1


# --- Cierre seguro -------------------------------------------------------------------------


def test_cerrar_escribe_cierre_y_anota_fallido_en_el_ledger(monkeypatch, tmp_path):
    panel, logs = _aislar(monkeypatch, tmp_path)
    _grupo(logs, "iii", pid=999)
    huerfanos = hd.detectar(logs, pid_vivo=lambda pid: False)

    resultado = hd.cerrar(huerfanos, panel=panel, pid_vivo=lambda pid: False)

    assert [cerrado["tag"] for cerrado in resultado["cerrados"]] == ["iii"]
    assert resultado["cerrados"][0]["estado"] == "fallido"
    assert resultado["cerrados"][0]["motivo"] == hd.MOTIVO_MUERTE_SILENCIOSA
    cierre = json.loads((logs / "deleg_iii.cierre.json").read_text(encoding="utf-8"))
    assert cierre["estado"] == "fallido"
    assert cierre["pid"] == 999
    assert cierre["verificado"] is False
    lineas = [json.loads(linea) for linea in panel.read_text(encoding="utf-8").splitlines()]
    assert lineas[-1]["estado"] == "fallido"
    assert lineas[-1]["motivo"] == hd.MOTIVO_MUERTE_SILENCIOSA
    # Idempotente: el grupo ya cerrado deja de ser huerfano.
    assert hd.detectar(logs, pid_vivo=lambda pid: False) == []


def test_cerrar_veta_un_pid_que_revive_y_un_grupo_que_no_es_huerfano(monkeypatch, tmp_path):
    panel, logs = _aislar(monkeypatch, tmp_path)
    _grupo(logs, "jjj", pid=1010)
    huerfanos = hd.detectar(logs, pid_vivo=lambda pid: False)
    en_curso = hd.Grupo("kkk", hd.GRUPO_EN_CURSO, 1011, "k", "programador", logs / "x", "vivo")

    resultado = hd.cerrar([*huerfanos, en_curso], panel=panel, pid_vivo=lambda pid: True)

    assert resultado["cerrados"] == []
    assert {veto["tag"] for veto in resultado["vetados"]} == {"jjj", "kkk"}
    assert not (logs / "deleg_jjj.cierre.json").exists()


def test_check_devuelve_rc_1_con_huerfano_y_rc_0_sin_el(monkeypatch, tmp_path):
    _panel, logs = _aislar(monkeypatch, tmp_path)
    monkeypatch.setattr(hd, "_pid_vivo_por_defecto", lambda pid: False)
    assert hd._main(["--dir", str(logs), "--check"]) == 0

    _grupo(logs, "lll", pid=1212)
    # `--check` sin `--cerrar` no escribe nada y detecta el huerfano con el pid muerto.
    assert hd._main(["--dir", str(logs), "--check"]) == 1
    assert not (logs / "deleg_lll.cierre.json").exists()


def test_la_cli_no_escribe_sin_cerrar(monkeypatch, tmp_path):
    _panel, logs = _aislar(monkeypatch, tmp_path)
    monkeypatch.setattr(hd, "_pid_vivo_por_defecto", lambda pid: False)
    _grupo(logs, "mmm", pid=1313)
    antes = sorted(ruta.name for ruta in logs.iterdir())
    assert hd._main(["--dir", str(logs)]) == 0
    assert sorted(ruta.name for ruta in logs.iterdir()) == antes


# --- Ledger: claves que quedaron en `lanzado` ----------------------------------------------


def _anotar(panel: Path, clave: str, estado: str, salida: Path, pid=2020):
    with open(panel, "a", encoding="utf-8") as archivo:
        archivo.write(
            json.dumps({"clave": clave, "ts": 1.0, "estado": estado, "pid": pid, "salida": str(salida)})
            + "\n"
        )


def test_deriva_del_ledger_es_clave_lanzada_con_cierre_en_disco(monkeypatch, tmp_path):
    panel, logs = _aislar(monkeypatch, tmp_path)
    salida = _grupo(logs, "nnn", pid=2020, cierre=True)
    _anotar(panel, "nnn-clave", "lanzado", salida)
    en_vuelo = _grupo(logs, "ooo", pid=3030)  # sin cierre: sigue en vuelo
    _anotar(panel, "ooo-clave", "lanzado", en_vuelo)

    assert [r["clave"] for r in hd.claves_sin_cerrar(panel)] == ["nnn-clave", "ooo-clave"]
    assert [r["clave"] for r in hd.claves_conciliables(panel)] == ["nnn-clave"]


def test_reconciliar_ledger_copia_el_estado_del_cierre_y_es_idempotente(monkeypatch, tmp_path):
    panel, logs = _aislar(monkeypatch, tmp_path)
    salida = _grupo(logs, "ppp", pid=4040, cierre=True)
    (logs / "deleg_ppp.cierre.json").write_text(
        json.dumps({"estado": "completado", "verificado": True, "agent_id": "programador"}),
        encoding="utf-8",
    )
    _anotar(panel, "ppp-clave", "lanzado", salida)

    resultado = hd.reconciliar_ledger(panel)

    assert resultado["conciliadas"] == [{"clave": "ppp-clave", "estado": "completado"}]
    assert resultado["pendientes"] == []
    ultima = [json.loads(linea) for linea in panel.read_text(encoding="utf-8").splitlines()][-1]
    assert ultima["estado"] == "completado"
    assert ultima["verificado"] is True
    assert hd.claves_conciliables(panel) == []


def test_reconciliar_ledger_deja_pendiente_lo_que_no_tiene_cierre(monkeypatch, tmp_path):
    panel, logs = _aislar(monkeypatch, tmp_path)
    salida = _grupo(logs, "qqq", pid=5050)
    _anotar(panel, "qqq-clave", "lanzado", salida)

    resultado = hd.reconciliar_ledger(panel)

    assert resultado["conciliadas"] == []
    assert [pendiente["clave"] for pendiente in resultado["pendientes"]] == ["qqq-clave"]


def test_check_falla_por_deriva_del_ledger_aunque_no_haya_grupos_huerfanos(monkeypatch, tmp_path):
    panel, logs = _aislar(monkeypatch, tmp_path)
    salida = _grupo(logs, "rrr", pid=6060, cierre=True)
    _anotar(panel, "rrr-clave", "lanzado", salida)

    assert hd._main(["--dir", str(logs), "--check"]) == 1
    assert hd._main(["--dir", str(logs), "--check", "--cerrar"]) == 0
    assert hd.claves_conciliables(panel) == []


# --- Guarda dura: el modulo no puede matar procesos ----------------------------------------


def test_el_modulo_no_envia_senales_ni_lanza_procesos():
    """La limpieza segura NO mata procesos: cerrar es escribir el cierre, nunca `kill`.

    Se inspecciona el AST (no el texto): el docstring puede nombrar `Stop-Process` justo para
    explicar por que NO se usa, pero el codigo no debe importar `subprocess`/`os` ni llamar a
    `kill`/`terminate`/`system`.
    """
    import ast

    fuente = Path(hd.__file__).read_text(encoding="utf-8")
    arbol = ast.parse(fuente)
    nombres: set[str] = set()
    for nodo in ast.walk(arbol):
        if isinstance(nodo, ast.Import):
            nombres.update(alias.name.split(".")[0] for alias in nodo.names)
        elif isinstance(nodo, ast.ImportFrom):
            nombres.add((nodo.module or "").split(".")[0])
            nombres.update(alias.name for alias in nodo.names)
        elif isinstance(nodo, ast.Attribute):
            nombres.add(nodo.attr)
        elif isinstance(nodo, ast.Name):
            nombres.add(nodo.id)
    prohibidos = {"subprocess", "kill", "terminate", "system", "popen", "CreateProcess"}
    assert not (nombres & prohibidos), f"prohibido en el codigo: {nombres & prohibidos}"
