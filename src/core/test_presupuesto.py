"""Pruebas hermeticas del tope de costo y del reporte FinOps (S2.21, H-5/H-6).

Sin red y sin procesos reales: `detener`/`ejecutar`/`pid_vivo`/`dormir`/`reloj` se inyectan y
los archivos viven en `tmp_path`. La base `finops_log` de prueba es un SQLite temporal.
"""

import json
import logging
import sqlite3
import time

import pytest

from src.core import presupuesto
from src.core.presupuesto import (
    PresupuestoSobrepasadoError,
    costo_acumulado,
    detener_por_iteraciones,
    detener_proceso,
    formatear_reporte,
    gasto_flujo,
    reporte,
    verificar_presupuesto,
    vigilar,
)

# ts del ledger: 2026-12-15T02:06:45Z = 2026-12-14 21:06:45 en Lima (UTC-5).
_TS_LIMA_14 = 1797300405.679


def _usage(agent_id, total, ts="t"):
    """Evento `usage` con la forma REAL de cline-cli (totalCost acumulado por agentId)."""
    return json.dumps(
        {
            "ts": ts,
            "type": "agent_event",
            "event": {
                "type": "usage",
                "cost": total,
                "totalCost": total,
                "agentId": agent_id,
                "parentAgentId": None,
            },
        }
    )


def _run_result(total):
    return json.dumps(
        {"ts": "t", "type": "run_result", "finishReason": "completed", "usage": {"totalCost": total}}
    )


def _done():
    return json.dumps({"ts": "t", "type": "agent_event", "event": {"type": "done", "reason": "completed"}})


# --- costo_acumulado ----------------------------------------------------------------------


def test_costo_acumulado_usa_el_mayor_por_agente_y_suma_entre_agentes(tmp_path):
    salida = tmp_path / "deleg_abc.out.json"
    salida.write_text(
        "\n".join(
            [
                _usage("agent_a", 0.001),
                _usage("agent_a", 0.002),  # acumulado del MISMO agente: se queda el mayor
                _usage("agent_b", 0.0005),
                _run_result(0.0019),  # menor que la suma por agente (0.0025): no manda
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    assert costo_acumulado(salida) == pytest.approx(0.0025)


def test_costo_acumulado_usa_el_run_result_si_es_mayor(tmp_path):
    salida = tmp_path / "deleg_abc.out.json"
    salida.write_text(_usage("agent_a", 0.001) + "\n" + _run_result(0.004) + "\n", encoding="utf-8")
    assert costo_acumulado(salida) == pytest.approx(0.004)


def test_costo_acumulado_tolera_lineas_corruptas_y_archivo_ausente(tmp_path):
    salida = tmp_path / "deleg_abc.out.json"
    salida.write_text(
        "{esto no es json\n"
        + _usage("agent_a", 0.003)
        + "\n"
        + '{"type": "agent_event", "event": {"type": "usage"}}\n',
        encoding="utf-8",
    )
    assert costo_acumulado(salida) == pytest.approx(0.003)
    assert costo_acumulado(tmp_path / "no_existe.json") == 0.0


def test_costo_acumulado_sin_eventos_de_uso_es_cero(tmp_path):
    salida = tmp_path / "deleg_abc.out.json"
    salida.write_text(_done() + "\n", encoding="utf-8")
    assert costo_acumulado(salida) == 0.0


# --- gasto por flujo y verificacion previa ------------------------------------------------


def test_gasto_flujo_suma_solo_su_flujo_y_omite_lo_que_no_tiene_costo(tmp_path):
    ledger = tmp_path / "ledger.jsonl"
    ledger.write_text(
        "\n".join(
            [
                json.dumps({"clave": "a", "flujo": "X", "estado": "completado", "totalCost": 0.02}),
                json.dumps({"clave": "b", "flujo": "Y", "estado": "completado", "totalCost": 0.05}),
                json.dumps({"clave": "c", "flujo": "X", "estado": "lanzado"}),
                "{linea corrupta",
                json.dumps({"clave": "d", "flujo": "X", "estado": "completado", "totalCost": 0.01}),
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    assert gasto_flujo("X", ledger) == pytest.approx(0.03)
    assert gasto_flujo("Z", ledger) == 0.0
    assert gasto_flujo("X", tmp_path / "no_existe.jsonl") == 0.0
    assert gasto_flujo(None, ledger) == 0.0


def test_verificar_presupuesto_devuelve_saldo_y_falla_al_alcanzar_el_tope(tmp_path):
    ledger = tmp_path / "ledger.jsonl"
    ledger.write_text(json.dumps({"flujo": "X", "totalCost": 0.02}) + "\n", encoding="utf-8")
    assert verificar_presupuesto("X", 0.05, ledger) == pytest.approx(0.03)

    ledger.write_text(json.dumps({"flujo": "X", "totalCost": 0.05}) + "\n", encoding="utf-8")
    with pytest.raises(PresupuestoSobrepasadoError):
        verificar_presupuesto("X", 0.05, ledger)


def test_config_del_tope_es_la_acordada():
    assert presupuesto.tope_por_despacho() == pytest.approx(0.08)
    assert presupuesto.tope_por_flujo() == pytest.approx(0.35)
    assert presupuesto.intervalo_vigilancia() == pytest.approx(2.0)


# --- Encargo 27: topes POR ROL (programador / arquitecto / _otros / global) -----------------


def test_tope_por_despacho_resuelve_el_rol_y_cae_a_otros():
    # Calibracion 26-dic-2026 (freno primario = tiempo; el costo es la guardia de dinero).
    assert presupuesto.tope_por_despacho("programador") == pytest.approx(0.20)
    assert presupuesto.tope_por_despacho("arquitecto-ecosistema") == pytest.approx(0.12)
    # Un rol sin entrada propia cae a `_otros`; `rol=None` tambien (no hay rol que resolver).
    assert presupuesto.tope_por_despacho("consulta-genealogia") == pytest.approx(0.08)
    assert presupuesto.tope_por_despacho() == pytest.approx(0.08)


def test_tope_por_despacho_sin_bloque_por_rol_usa_el_global():
    config = {"tope_usd_por_despacho": 0.07}
    assert presupuesto.tope_por_despacho("programador", config) == pytest.approx(0.07)
    # `_otros` sin `tope_usd` tambien cae al global (no se inventa un valor).
    config = {"tope_usd_por_despacho": 0.07, "por_rol": {"_otros": {"max_iteraciones": 30}}}
    assert presupuesto.tope_por_despacho("programador", config) == pytest.approx(0.07)


def test_max_iteraciones_resuelve_el_rol_y_cae_a_otros():
    assert presupuesto.max_iteraciones("programador") == 360
    assert presupuesto.max_iteraciones("arquitecto-ecosistema") == 220
    assert presupuesto.max_iteraciones("consulta-genealogia") == 150
    assert presupuesto.max_iteraciones() == 150  # sin rol: `_otros`


def test_los_topes_por_rol_quedan_por_encima_de_las_corridas_observadas():
    # Calibracion: el programador se corto con 0.05/85 iteraciones sin terminar y el arquitecto
    # gasto hasta 0.038 en 76 iteraciones; los topes nuevos deben cubrir esas corridas.
    assert presupuesto.tope_por_despacho("programador") > 0.05
    assert presupuesto.max_iteraciones("programador") > 85
    assert presupuesto.tope_por_despacho("arquitecto-ecosistema") > 0.038
    assert presupuesto.max_iteraciones("arquitecto-ecosistema") > 76
    # El tope del flujo alcanza para la raiz (arquitecto) + el salto al programador.
    assert presupuesto.tope_por_flujo() >= (
        presupuesto.tope_por_despacho("arquitecto-ecosistema")
        + presupuesto.tope_por_despacho("programador")
    )


def _verificar_paridad_por_rol(cfg_presupuesto: dict, cfg_roles: dict) -> None:
    por_rol = cfg_presupuesto.get("por_rol", {})
    assert "_otros" in por_rol
    roles_ssot = set(cfg_roles.get("roles", {}))
    roles_presupuesto = set(por_rol) - {"_otros"}
    assert roles_presupuesto == roles_ssot, (
        f"Deriva entre por_rol y SSOT. Faltan en por_rol: {sorted(roles_ssot - roles_presupuesto)} | "
        f"Sobran en por_rol: {sorted(roles_presupuesto - roles_ssot)}"
    )


def test_por_rol_tiene_paridad_exacta_con_los_roles_del_ssot():
    """F5/P6: por_rol (sin _otros) debe cubrir exactamente los 9 roles del SSOT."""
    from src.core.roles_repo import cargar_config_roles

    cfg_presupuesto = presupuesto.cargar_config()
    cfg_roles = cargar_config_roles()
    _verificar_paridad_por_rol(cfg_presupuesto, cfg_roles)

    por_rol = cfg_presupuesto["por_rol"]
    assert len(por_rol) - 1 == 9
    for rol, entrada in por_rol.items():
        assert isinstance(entrada, dict), f"{rol} debe ser objeto"
        assert entrada["tope_usd"] > 0
        assert entrada["max_iteraciones"] > 0
        assert entrada["max_minutos"] > 0


def test_rol_nuevo_en_ssot_sin_entrada_en_por_rol_falla_paridad():
    """Un rol nuevo en el SSOT sin entrada en por_rol debe romper la paridad."""
    from src.core.roles_repo import cargar_config_roles

    cfg_presupuesto = presupuesto.cargar_config()
    cfg_roles_con_nuevo = json.loads(json.dumps(cargar_config_roles()))
    cfg_roles_con_nuevo["roles"]["rol-nuevo-sin-presupuesto"] = {
        "provider": "openrouter",
        "model": "@preset/ejecutor-cohere-fp8",
    }
    with pytest.raises(AssertionError):
        _verificar_paridad_por_rol(cfg_presupuesto, cfg_roles_con_nuevo)


# --- detener_proceso ----------------------------------------------------------------------


def test_detener_proceso_mata_el_arbol_por_lista_y_sin_shell():
    visto = {}

    class _Proceso:
        returncode = 0

    def ejecutar(cmd, **kwargs):
        visto["cmd"] = cmd
        visto["kwargs"] = kwargs
        return _Proceso()

    assert detener_proceso(1234, ejecutar=ejecutar) is True
    assert visto["cmd"] == ["taskkill", "/PID", "1234", "/T", "/F"]
    assert "shell" not in visto["kwargs"]
    assert visto["kwargs"]["check"] is False


def test_detener_proceso_devuelve_false_si_taskkill_falla():
    class _Proceso:
        returncode = 1

    assert detener_proceso(1, ejecutar=lambda *a, **k: _Proceso()) is False

    def revienta(*_a, **_k):
        raise OSError("taskkill no esta")

    assert detener_proceso(1, ejecutar=revienta) is False


# --- vigilar ------------------------------------------------------------------------------


def _reloj_manual():
    estado = {"t": 0.0}
    return estado, (lambda: estado["t"])


def test_vigilar_detiene_una_vez_y_deja_el_marcador(tmp_path):
    salida = tmp_path / "deleg_1a2b3c4d5e6f.out.json"
    salida.write_text(_usage("agent_a", 0.01) + "\n", encoding="utf-8")
    estado, reloj = _reloj_manual()
    detenidos = []

    def dormir(segundos):
        estado["t"] += segundos
        with salida.open("a", encoding="utf-8") as f:  # el JSONL crece por encima del tope
            f.write(_usage("agent_a", 0.02 * estado["t"]) + "\n")

    resultado = vigilar(
        salida,
        4242,
        0.05,
        intervalo=1,
        dormir=dormir,
        reloj=reloj,
        pid_vivo=lambda _pid: True,
        detener=lambda pid: detenidos.append(pid) or True,
    )
    assert resultado["estado"] == "detenido_por_tope"
    assert resultado["detenido_por_tope"] is True
    assert detenidos == [4242]  # UNA sola vez

    marcador = json.loads((tmp_path / "deleg_1a2b3c4d5e6f.tope.json").read_text(encoding="utf-8"))
    assert marcador["estado"] == "detenido_por_tope"
    assert marcador["pid"] == 4242
    assert marcador["tope_usd"] == pytest.approx(0.05)
    assert marcador["costo_usd"] > 0.05

    # Idempotente: el marcador ya existe => no se vuelve a matar.
    segundo = vigilar(
        salida,
        4242,
        0.05,
        intervalo=1,
        dormir=dormir,
        reloj=reloj,
        pid_vivo=lambda _pid: True,
        detener=lambda pid: detenidos.append(pid) or True,
    )
    assert segundo["estado"] == "detenido_por_tope"
    assert detenidos == [4242]


def test_vigilar_no_detiene_si_termina_por_debajo_del_tope(tmp_path):
    salida = tmp_path / "deleg_ffeeddccbbaa.out.json"
    salida.write_text(_usage("agent_a", 0.01) + "\n" + _done() + "\n", encoding="utf-8")
    detenidos = []

    resultado = vigilar(
        salida,
        4242,
        0.05,
        intervalo=0.05,
        dormir=lambda _s: None,
        reloj=lambda: 0.0,
        pid_vivo=lambda _pid: True,
        detener=lambda pid: detenidos.append(pid) or True,
    )
    assert resultado["estado"] == "terminado"
    assert resultado["detenido_por_tope"] is False
    assert detenidos == []
    assert not (tmp_path / "deleg_ffeeddccbbaa.tope.json").exists()


def test_vigilar_sale_si_el_pid_ya_no_existe(tmp_path):
    salida = tmp_path / "deleg_0011223344ff.out.json"
    salida.write_text(_usage("agent_a", 0.01) + "\n", encoding="utf-8")
    resultado = vigilar(
        salida,
        4242,
        0.05,
        intervalo=0.05,
        dormir=lambda _s: None,
        reloj=lambda: 0.0,
        pid_vivo=lambda _pid: False,
        detener=lambda _pid: pytest.fail("no debe detener un proceso muerto"),
    )
    assert resultado["estado"] == "terminado"


def test_vigilar_respeta_max_segundos(tmp_path):
    salida = tmp_path / "deleg_aaaabbbbcccc.out.json"
    salida.write_text(_usage("agent_a", 0.01) + "\n", encoding="utf-8")
    estado, reloj = _reloj_manual()

    def dormir(segundos):
        estado["t"] += segundos

    resultado = vigilar(
        salida,
        4242,
        0.05,
        intervalo=1,
        max_segundos=2,
        dormir=dormir,
        reloj=reloj,
        pid_vivo=lambda _pid: True,
        detener=lambda _pid: pytest.fail("no debe detener: esta por debajo del tope"),
    )
    assert resultado["estado"] == "en_curso"
    assert resultado["segundos_esperados"] == pytest.approx(2.0)


# --- reporte FinOps unificado --------------------------------------------------------------


def _crear_db(ruta, filas):
    """SQLite temporal con la MISMA tabla `finops_log` de `src/core/init_db.py`."""
    conexion = sqlite3.connect(ruta)
    conexion.execute(
        "CREATE TABLE finops_log (id INTEGER PRIMARY KEY AUTOINCREMENT, timestamp_lima TEXT NOT NULL, "
        "sistema TEXT NOT NULL, agente TEXT NOT NULL, modelo TEXT NOT NULL, tokens_in INTEGER DEFAULT 0, "
        "tokens_out INTEGER DEFAULT 0, costo_usd REAL DEFAULT 0.0)"
    )
    conexion.executemany(
        "INSERT INTO finops_log (timestamp_lima, sistema, agente, modelo, costo_usd) VALUES (?, ?, ?, ?, ?)",
        filas,
    )
    conexion.commit()
    conexion.close()


def _ledger_demo(tmp_path):
    """Ledger con dos cierres con costo, uno sin costo, uno en vuelo y una linea corrupta."""
    ledger = tmp_path / "ledger.jsonl"
    ledger.write_text(
        "\n".join(
            [
                json.dumps(
                    {
                        "clave": "a", "ts": _TS_LIMA_14, "estado": "completado",
                        "agent_id": "programador", "modelo_cline": "cohere/x", "totalCost": 0.02,
                    }
                ),
                json.dumps(
                    {
                        "clave": "b", "ts": _TS_LIMA_14, "estado": "completado_no_verificado",
                        "agent_id": "documentador", "modelo_declarado": "gemini/y", "totalCost": 0.01,
                    }
                ),
                json.dumps({"clave": "c", "ts": _TS_LIMA_14, "estado": "fallido", "agent_id": "programador"}),
                json.dumps({"clave": "d", "ts": _TS_LIMA_14, "estado": "lanzado", "agent_id": "programador"}),
                "{corrupta",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    return ledger


def _ledger_con_sesiones(tmp_path):
    """Ledger con una linea de la sesion raiz y dos despachos (una sin modelo_cline)."""
    ledger = tmp_path / "ledger_sesiones.jsonl"
    ledger.write_text(
        "\n".join(
            [
                json.dumps(
                    {
                        "clave": "r", "ts": _TS_LIMA_14, "estado": "completado", "sesion": "raiz",
                        "agent_id": "arquitecto-ecosistema", "modelo_cline": "cohere/x", "totalCost": 0.04,
                    }
                ),
                json.dumps(
                    {
                        "clave": "p", "ts": _TS_LIMA_14, "estado": "completado",
                        "agent_id": "programador", "modelo_cline": "cohere/x", "totalCost": 0.02,
                    }
                ),
                json.dumps(
                    {
                        "clave": "d", "ts": _TS_LIMA_14, "estado": "completado_no_verificado",
                        "agent_id": "documentador", "modelo_declarado": "gemini/y", "totalCost": 0.01,
                    }
                ),
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    return ledger


def test_reporte_concilia_las_dos_fuentes_con_totales(tmp_path):
    ledger = _ledger_demo(tmp_path)
    db = tmp_path / "ecosistema.db"
    _crear_db(
        db,
        [
            ("2026-12-14T10:00:00-05:00", "radar", "curador", "cohere/x", 0.03),
            ("2026-12-14T11:00:00-05:00", "genealogia", "AgenteTranscriptor", "gpt-4o", 0.05),
        ],
    )

    datos = reporte(ledger, db)

    assert datos["db"]["disponible"] is True
    assert datos["n_filas"] == 4
    assert datos["sin_costo_registrado"] == 1  # el cierre fallido; el "lanzado" no cuenta
    assert datos["totales"]["por_fuente"] == {"agentes": 0.03, "finops_log": 0.08}
    assert datos["totales"]["por_dia"] == {"2026-12-14": 0.11}
    assert datos["totales"]["por_rol"] == {
        "AgenteTranscriptor": 0.05,
        "curador": 0.03,
        "documentador": 0.01,
        "programador": 0.02,
    }
    assert datos["totales"]["por_modelo"] == {"cohere/x": 0.05, "gemini/y": 0.01, "gpt-4o": 0.05}
    assert datos["totales"]["general"] == pytest.approx(0.11)
    assert set(datos["filas"][0]) == {"fecha_lima", "fuente", "sistema", "sesion", "rol", "modelo", "costo_usd"}
    # Las lineas del ledger sin `sesion: "raiz"` son despachos; finops_log es su propio grupo.
    assert datos["totales"]["por_sesion"] == {"despacho": 0.03, "finops_log": 0.08}


def test_reporte_no_cuenta_dos_veces_las_filas_de_agentes(tmp_path):
    """C3 (H-6): las filas `sistema='agentes'` son el MISMO dinero que el ledger.

    La invariante se fija dos veces: con la fila espejo el total es 0,52 (no 0,54) y sin ella el
    total es exactamente el mismo.
    """
    ledger = tmp_path / "ledger.jsonl"
    ledger.write_text(
        json.dumps(
            {
                "clave": "a", "ts": _TS_LIMA_14, "estado": "completado",
                "agent_id": "programador", "modelo_cline": "cohere/x", "totalCost": 0.02,
            }
        )
        + "\n",
        encoding="utf-8",
    )
    db_con_espejo = tmp_path / "con_espejo.db"
    _crear_db(
        db_con_espejo,
        [
            ("2026-12-14T10:00:00-05:00", "agentes", "programador", "cohere/x", 0.02),
            ("2026-12-14T11:00:00-05:00", "radar", "curador", "cohere/x", 0.50),
        ],
    )
    db_sin_espejo = tmp_path / "sin_espejo.db"
    _crear_db(db_sin_espejo, [("2026-12-14T11:00:00-05:00", "radar", "curador", "cohere/x", 0.50)])

    con_espejo = reporte(ledger, db_con_espejo)
    sin_espejo = reporte(ledger, db_sin_espejo)

    assert con_espejo["totales"]["general"] == pytest.approx(0.52)
    assert con_espejo["totales"]["por_fuente"] == {"agentes": 0.02, "finops_log": 0.5}
    assert con_espejo["db"]["filas_agentes_excluidas"] == 1
    assert con_espejo["n_filas"] == 2  # la fila de agentes no entra en las filas del reporte

    # Invariante explicita: el espejo NO cambia el total.
    assert sin_espejo["totales"]["general"] == con_espejo["totales"]["general"]
    assert sin_espejo["db"]["filas_agentes_excluidas"] == 0

    # La nota del texto lo dice sin alterar el resto del formato.
    texto = formatear_reporte(con_espejo)
    assert "ya contadas en el ledger de agentes: 1 (no se suman)" in texto
    assert "total: US$ 0.520000" in texto


def test_reporte_filtra_por_fechas_y_sobrevive_sin_base(tmp_path):
    ledger = _ledger_demo(tmp_path)
    datos = reporte(ledger, tmp_path / "no_existe.db", desde="2026-12-14", hasta="2026-12-14")
    assert datos["db"]["disponible"] is False
    assert "no existe" in datos["db"]["motivo"]
    assert datos["n_filas"] == 2  # solo las lineas del ledger (la base no esta)
    assert datos["totales"]["por_fuente"] == {"agentes": 0.03}

    vacio = reporte(ledger, tmp_path / "no_existe.db", desde="2026-12-15")
    assert vacio["n_filas"] == 0
    assert vacio["totales"]["general"] == 0.0


def test_reporte_con_base_sin_tabla_finops_no_falla(tmp_path):
    db = tmp_path / "vacia.db"
    conexion = sqlite3.connect(db)
    conexion.execute("CREATE TABLE otra (x INTEGER)")
    conexion.commit()
    conexion.close()

    datos = reporte(_ledger_demo(tmp_path), db)
    assert datos["db"]["disponible"] is False
    assert "finops_log" in datos["db"]["motivo"]
    assert datos["totales"]["por_fuente"] == {"agentes": 0.03}


def test_fecha_lima_de_texto_normaliza_los_tres_formatos_a_lima():
    # ISO con offset de Lima (-05:00) y llamada retrocompatible con 1 argumento.
    assert presupuesto._fecha_lima_de_texto("2026-12-14T23:30:00-05:00") == "2026-12-14"
    # ISO UTC con Z y +00:00 que caen en el dia/mes/anio anterior en America/Lima.
    assert presupuesto._fecha_lima_de_texto("2026-12-01T02:30:00Z") == "2026-11-30"
    assert (
        presupuesto._fecha_lima_de_texto(
            "2027-01-01T04:59:59+00:00", sistema="radar", agente="curador"
        )
        == "2026-12-31"
    )
    # Formato naive/UTC de SQLite/radar (con espacio) que cae en el dia/mes anterior en Lima.
    assert (
        presupuesto._fecha_lima_de_texto(
            "2026-12-01 01:15:00", sistema="radar", agente="radar_v2"
        )
        == "2026-11-30"
    )
    assert (
        presupuesto._fecha_lima_de_texto(
            "2026-12-01 06:00:00", sistema="radar", agente="radar_v2"
        )
        == "2026-12-01"
    )
    # Entradas invalidas o vacias devuelven None.
    assert presupuesto._fecha_lima_de_texto(None) is None
    assert presupuesto._fecha_lima_de_texto("") is None
    assert presupuesto._fecha_lima_de_texto("no-es-fecha") is None
    assert presupuesto._fecha_lima_de_texto(12345) is None


def test_reporte_mapea_timestamps_finops_utc_y_radar_al_dia_lima_correcto(tmp_path):
    db = tmp_path / "ecosistema_utc.db"
    _crear_db(
        db,
        [
            ("2026-11-30T18:00:00-05:00", "genealogia", "AgenteTranscriptor", "gpt-4o", 0.01),
            ("2026-12-01T02:00:00Z", "radar", "curador", "cohere/x", 0.02),
            ("2026-12-01T03:30:00+00:00", "radar", "curador", "cohere/x", 0.03),
            ("2026-12-01 01:45:00", "radar", "radar_v2", "cohere/x", 0.04),
            ("2026-12-01 06:00:00", "radar", "radar_v2", "cohere/x", 0.05),
        ],
    )
    sin_ledger = tmp_path / "no_existe.jsonl"

    datos = reporte(sin_ledger, db)
    assert datos["db"]["disponible"] is True
    assert datos["totales"]["por_dia"] == {"2026-11-30": 0.1, "2026-12-01": 0.05}
    assert datos["totales"]["general"] == pytest.approx(0.15)

    nov = reporte(sin_ledger, db, desde="2026-11-01", hasta="2026-11-30")
    assert nov["n_filas"] == 4
    assert nov["totales"]["por_dia"] == {"2026-11-30": 0.1}

    dic = reporte(sin_ledger, db, desde="2026-12-01", hasta="2026-12-31")
    assert dic["n_filas"] == 1
    assert dic["totales"]["por_dia"] == {"2026-12-01": 0.05}


def test_cli_reporte_json_y_tabla(tmp_path, capsys):
    ledger = _ledger_demo(tmp_path)
    db = tmp_path / "ecosistema.db"
    _crear_db(db, [("2026-12-14T10:00:00-05:00", "radar", "curador", "cohere/x", 0.03)])

    assert presupuesto._main(["reporte", "--ledger", str(ledger), "--db", str(db), "--json"]) == 0
    datos = json.loads(capsys.readouterr().out)
    assert datos["totales"]["general"] == pytest.approx(0.06)

    assert presupuesto._main(["reporte", "--ledger", str(ledger), "--db", str(tmp_path / "no.db")]) == 0
    salida = capsys.readouterr().out
    assert "Reporte FinOps unificado" in salida
    assert "NO disponible" in salida
    assert "Por fuente" in salida


# --- Encargo 26: limite de iteraciones EJECUTABLE ------------------------------------------


def _iteracion(numero):
    """Evento `iteration_start` con la forma real de cline-cli (`agent_event`)."""
    return json.dumps(
        {
            "ts": "t",
            "type": "agent_event",
            "event": {"type": "iteration_start", "iteration": numero, "agentId": "agent_a"},
        }
    )


def test_max_iteraciones_lee_la_config_real_y_respeta_el_override():
    # Sin rol se resuelve por `_otros` (encargo 27); un rol con entrada propia usa la suya.
    assert presupuesto.max_iteraciones() == 150
    assert presupuesto.max_iteraciones("programador") == 360
    assert presupuesto.max_iteraciones("programador", {"max_iteraciones_por_despacho": 7}) == 7
    # Sin la clave o con un valor no numerico se usa el defecto (no se inventa un limite).
    assert presupuesto.max_iteraciones(None, {}) == 40
    assert presupuesto.max_iteraciones(None, {"max_iteraciones_por_despacho": "muchas"}) == 40
    # Una entrada de rol invalida cae a `_otros`/global, nunca rompe.
    assert presupuesto.max_iteraciones("programador", {"por_rol": {"programador": {"max_iteraciones": "muchas"}}}) == 40


def test_iteraciones_acumuladas_cuenta_iteration_start_e_ignora_lo_demas(tmp_path):
    salida = tmp_path / "deleg_abc.out.json"
    salida.write_text(
        "\n".join(
            [
                _iteracion(1),
                "{linea corrupta",
                _usage("agent_a", 0.01),  # evento de otro tipo: no cuenta
                _iteracion(2),
                json.dumps({"type": "agent_event", "event": {"type": "message"}}),
                _done(),
                _iteracion(3),
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    assert presupuesto.iteraciones_acumuladas(salida) == 3
    assert presupuesto.iteraciones_acumuladas(tmp_path / "no_existe.json") == 0


def test_iteraciones_acumuladas_usa_run_result_como_cota_inferior(tmp_path):
    # Sin eventos `iteration_start` (salida truncada) manda el cierre del proceso.
    salida = tmp_path / "deleg_abc.out.json"
    salida.write_text(
        json.dumps({"type": "run_result", "finishReason": "completed", "iterations": 28}) + "\n",
        encoding="utf-8",
    )
    assert presupuesto.iteraciones_acumuladas(salida) == 28

    # Con menos eventos que las iteraciones reales, gana el run_result.
    salida.write_text(
        _iteracion(1) + "\n" + json.dumps({"type": "run_result", "iterations": 9}) + "\n",
        encoding="utf-8",
    )
    assert presupuesto.iteraciones_acumuladas(salida) == 9


def test_vigilar_detiene_por_iteraciones_y_no_vuelve_a_matar(tmp_path):
    salida = tmp_path / "deleg_1122334455aa.out.json"
    salida.write_text(_iteracion(1) + "\n", encoding="utf-8")
    estado, reloj = _reloj_manual()
    detenidos = []
    contador = {"n": 1}

    def dormir(segundos):
        estado["t"] += segundos
        contador["n"] += 1
        with salida.open("a", encoding="utf-8") as f:  # el JSONL crece por encima del limite
            f.write(_iteracion(contador["n"]) + "\n")

    def detener(pid):
        detenidos.append(pid)
        return True

    resultado = vigilar(
        salida,
        4343,
        1.0,
        intervalo=1,
        max_iteraciones=2,
        dormir=dormir,
        reloj=reloj,
        pid_vivo=lambda _pid: True,
        detener=detener,
    )
    assert resultado["estado"] == "detenido_por_iteraciones"
    assert resultado["detenido_por_iteraciones"] is True
    assert resultado["detenido_por_tope"] is False
    assert resultado["max_iteraciones"] == 2
    assert resultado["iteraciones"] > 2
    assert detenidos == [4343]  # UNA sola vez

    marcador = json.loads((tmp_path / "deleg_1122334455aa.iteraciones.json").read_text(encoding="utf-8"))
    assert marcador["estado"] == "detenido_por_iteraciones"
    assert marcador["pid"] == 4343
    assert marcador["max_iteraciones"] == 2
    assert marcador["iteraciones"] > 2

    # Idempotente: el marcador ya existe => no se vuelve a matar.
    segundo = vigilar(
        salida,
        4343,
        1.0,
        intervalo=1,
        max_iteraciones=2,
        dormir=dormir,
        reloj=reloj,
        pid_vivo=lambda _pid: True,
        detener=detener,
    )
    assert segundo["estado"] == "detenido_por_iteraciones"
    assert detenidos == [4343]


def test_vigilar_con_max_iteraciones_cero_no_detiene(tmp_path):
    salida = tmp_path / "deleg_50iter.out.json"
    salida.write_text("\n".join(_iteracion(n) for n in range(1, 51)) + "\n", encoding="utf-8")
    estado, reloj = _reloj_manual()

    def dormir(segundos):
        estado["t"] += segundos

    resultado = vigilar(
        salida,
        4343,
        1.0,
        intervalo=1,
        max_segundos=2,
        max_iteraciones=0,  # freno desactivado
        dormir=dormir,
        reloj=reloj,
        pid_vivo=lambda _pid: True,
        detener=lambda _pid: pytest.fail("con max_iteraciones=0 no debe detener nada"),
    )
    assert resultado["estado"] == "en_curso"
    assert resultado["detenido_por_iteraciones"] is False
    assert resultado["iteraciones"] == 50
    assert not (tmp_path / "deleg_50iter.iteraciones.json").exists()


def test_detener_por_iteraciones_es_idempotente(tmp_path):
    salida = tmp_path / "deleg_abcdabcdabcd.out.json"
    detenidos = []

    def detener(pid):
        detenidos.append(pid)
        return True

    primero = detener_por_iteraciones(salida, 555, 12, 10, detener=detener)
    assert primero["estado"] == "detenido_por_iteraciones"
    assert (primero["iteraciones"], primero["max_iteraciones"]) == (12, 10)
    assert primero["pid"] == 555
    assert detenidos == [555]

    segundo = detener_por_iteraciones(salida, 555, 12, 10, detener=detener)
    assert segundo == primero  # devuelve el marcador tal cual, sin volver a matar
    assert detenidos == [555]


def test_cli_vigilar_detiene_por_iteraciones_con_el_marcador(tmp_path, capsys):
    salida = tmp_path / "deleg_998877665544.out.json"
    salida.write_text(_iteracion(1) + "\n", encoding="utf-8")
    # Marcador ya escrito por el vigilante: la CLI solo lo LEE (no vuelve a matar nada).
    detener_por_iteraciones(salida, 666, 5, 1, detener=lambda _pid: True)
    marcador = presupuesto.ruta_marcador_iteraciones(salida)
    antes = json.loads(marcador.read_text(encoding="utf-8"))

    assert (
        presupuesto._main(
            ["vigilar", "--salida", str(salida), "--pid", "666", "--tope", "1", "--max-iteraciones", "1"]
        )
        == 0
    )
    datos = json.loads(capsys.readouterr().out)
    assert datos["estado"] == "detenido_por_iteraciones"
    assert datos["detenido_por_iteraciones"] is True
    assert datos["max_iteraciones"] == 1
    # El marcador queda intacto: nadie lo reescribio (no hubo una segunda detencion).
    assert json.loads(marcador.read_text(encoding="utf-8")) == antes


# --- Encargo 26 / Bloque 3: tope del flujo sobreescribible ----------------------------------


def test_verificar_presupuesto_con_tope_de_flujo_sobreescrito(tmp_path):
    ledger = tmp_path / "ledger.jsonl"
    ledger.write_text(json.dumps({"flujo": "f", "totalCost": 0.06}) + "\n", encoding="utf-8")

    assert verificar_presupuesto("f", 0.10, ledger) == pytest.approx(0.04)
    with pytest.raises(PresupuestoSobrepasadoError):
        verificar_presupuesto("f", 0.001, ledger)


# --- H-7 (Bloque D3.4): las alertas locales se ven en el reporte ------------------------------


def _alertas_demo(tmp_path, n=2):
    """JSONL de alertas con la forma que escribe `delegacion.registrar_alerta_procedencia`."""
    ruta = tmp_path / "alertas_despachos.jsonl"
    lineas = [
        json.dumps(
            {
                "ts": _TS_LIMA_14 + i, "tipo": "procedencia_rechazada", "estado": "procedencia_rechazada",
                "agent_id": "programador", "clave": f"c{i}", "procedencia": "MISMATCH",
                "modelo_declarado": "cohere/x", "modelo_cline": "anthropic/y",
                "provider_cline": "openrouter", "costo_usd": 0.01, "verificado": False,
            }
        )
        for i in range(n)
    ]
    ruta.write_text("\n".join(lineas) + "\n", encoding="utf-8")
    return ruta


def test_reporte_resume_las_alertas_locales_sin_tocar_las_claves_antiguas(tmp_path):
    alertas = _alertas_demo(tmp_path)
    datos = reporte(_ledger_demo(tmp_path), tmp_path / "no_existe.db", ruta_alertas=alertas)

    assert datos["alertas"]["disponible"] is True
    assert datos["alertas"]["n"] == 2
    assert datos["alertas"]["por_estado"] == {"procedencia_rechazada": 2}
    assert datos["alertas"]["ultima_ts"] == _TS_LIMA_14 + 1
    # Las claves de siempre siguen intactas.
    assert datos["totales"]["por_fuente"] == {"agentes": 0.03}
    assert datos["n_filas"] == 2


def test_reporte_sin_archivo_de_alertas_no_falla_y_lo_dice(tmp_path):
    datos = reporte(_ledger_demo(tmp_path), tmp_path / "no_existe.db", ruta_alertas=tmp_path / "no.jsonl")

    assert datos["alertas"]["disponible"] is False
    assert datos["alertas"]["n"] == 0
    assert datos["alertas"]["por_estado"] == {}
    for clave in ("filas", "totales", "db", "sin_costo_registrado"):
        assert clave in datos
    assert "no hay archivo" in presupuesto.formatear_reporte(datos)


def test_reporte_separa_raiz_despacho_y_finops_log(tmp_path):
    """Encargo 29: el bloque «Por sesion» separa la raiz, los despachos y finops_log."""
    ledger = _ledger_con_sesiones(tmp_path)
    db = tmp_path / "ecosistema.db"
    _crear_db(db, [("2026-12-14T10:00:00-05:00", "radar", "curador", "cohere/x", 0.03)])

    datos = reporte(ledger, db)

    assert datos["totales"]["por_sesion"] == {"despacho": 0.03, "finops_log": 0.03, "raiz": 0.04}
    assert {f["sesion"] for f in datos["filas"]} == {"raiz", "despacho", "finops_log"}
    # Los totales de siempre no cambian de forma ni de valor.
    assert datos["totales"]["por_fuente"] == {"agentes": 0.07, "finops_log": 0.03}
    assert datos["totales"]["general"] == pytest.approx(0.10)
    tabla = presupuesto.formatear_reporte(datos)
    assert "Por sesion (raiz | despacho | finops_log)" in tabla
    assert "raiz" in tabla and "despacho" in tabla


def test_cli_reporte_json_incluye_el_bloque_por_sesion(tmp_path, capsys):
    ledger = _ledger_con_sesiones(tmp_path)
    assert presupuesto._main(["reporte", "--ledger", str(ledger), "--db", str(tmp_path / "no.db"), "--json"]) == 0
    datos = json.loads(capsys.readouterr().out)
    assert datos["totales"]["por_sesion"] == {"despacho": 0.03, "raiz": 0.04}


def test_formatear_reporte_menciona_las_alertas_locales(tmp_path):
    alertas = _alertas_demo(tmp_path)
    datos = reporte(_ledger_demo(tmp_path), tmp_path / "no_existe.db", ruta_alertas=alertas)
    tabla = presupuesto.formatear_reporte(datos)
    assert "Alertas locales (procedencia rechazada): 2" in tabla
    assert str(alertas) in tabla


# --- Freno por TIEMPO (26-dic-2026): el PRIMARIO, con el costo y las iteraciones como red -------


def _meta_de(salida, ts, max_minutos=None, pid=4242):
    """Escribe el `deleg_<tag>.meta.json` hermano: fuente UNICA del inicio del despacho."""
    meta = {"agent_id": "programador", "clave": "clave_demo", "panel": "panel.jsonl", "pid": pid, "ts": ts}
    if max_minutos is not None:
        meta["max_minutos"] = max_minutos
    destino = presupuesto.ruta_meta(salida)
    destino.write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    return destino


def _dormir_avanzando(estado):
    """`dormir` inyectable que mueve el reloj manual (pruebas hermeticas y deterministas)."""

    def dormir(segundos):
        estado["t"] += segundos

    return dormir


def test_max_minutos_resuelve_el_rol_y_cae_a_otros():
    # Tabla del diseno: programador 25 min, arquitecto 15, resto (y `_otros`) 10.
    assert presupuesto.max_minutos("programador") == pytest.approx(25.0)
    assert presupuesto.max_minutos("arquitecto-ecosistema") == pytest.approx(15.0)
    assert presupuesto.max_minutos("consulta-genealogia") == pytest.approx(10.0)
    assert presupuesto.max_minutos() == pytest.approx(10.0)  # sin rol: `_otros`
    # MISMA cadena de resolucion que `max_iteraciones`: rol -> _otros -> global -> defecto.
    assert presupuesto.max_minutos("programador", {"max_minutos_por_despacho": 3}) == pytest.approx(3.0)
    assert presupuesto.max_minutos(None, {}) == pytest.approx(presupuesto._MAX_MINUTOS_DEFAULT)
    assert presupuesto.max_minutos(None, {"max_minutos_por_despacho": "muchos"}) == pytest.approx(
        presupuesto._MAX_MINUTOS_DEFAULT
    )
    assert presupuesto.max_minutos(
        "programador", {"por_rol": {"programador": {"max_minutos": "muchos"}}}
    ) == pytest.approx(presupuesto._MAX_MINUTOS_DEFAULT)
    # `<= 0` es un valor legitimo de la config: desactiva el freno (lo decide quien llama).
    assert presupuesto.max_minutos("programador", {"por_rol": {"programador": {"max_minutos": 0}}}) == 0


def test_config_del_freno_es_coherente():
    cfg = presupuesto.cargar_config()
    # Globales: tiempo (freno primario), costo (guardia de dinero) e iteraciones (red alta).
    assert cfg["max_minutos_por_despacho"] == 10
    assert cfg["tope_usd_por_despacho"] == pytest.approx(0.08)
    assert cfg["max_iteraciones_por_despacho"] == 150
    assert cfg["tope_usd_por_flujo"] == pytest.approx(0.35)
    por_rol = cfg["por_rol"]
    claves = ("max_minutos", "tope_usd", "max_iteraciones")
    # La tabla acordada, rol por rol; el resto comparte los valores globales.
    assert {k: por_rol["programador"][k] for k in claves} == {
        "max_minutos": 25, "tope_usd": 0.20, "max_iteraciones": 360,
    }
    assert {k: por_rol["arquitecto-ecosistema"][k] for k in claves} == {
        "max_minutos": 15, "tope_usd": 0.12, "max_iteraciones": 220,
    }
    for rol in set(por_rol) - {"programador", "arquitecto-ecosistema"}:
        assert {k: por_rol[rol][k] for k in claves} == {
            "max_minutos": 10, "tope_usd": 0.08, "max_iteraciones": 150,
        }, rol
    # Las tres llaves del freno existen y son positivas en TODOS los roles.
    for rol, entrada in por_rol.items():
        for clave in claves:
            assert entrada[clave] > 0, f"{rol}.{clave} debe ser positivo"
    # El tope del flujo alcanza para la sesion raiz + el salto al programador.
    assert presupuesto.tope_por_flujo() >= (
        presupuesto.tope_por_despacho("arquitecto-ecosistema")
        + presupuesto.tope_por_despacho("programador")
    )


def test_minutos_desde_meta_lee_el_ts_y_no_inventa(tmp_path, caplog):
    salida = tmp_path / "deleg_tiempo01.out.json"
    salida.write_text(_usage("agent_a", 0.01) + "\n", encoding="utf-8")
    _meta_de(salida, ts=1000.0)

    # Los minutos salen del `ts` del meta (90 s => 1,5 min), con `ahora` inyectable.
    assert presupuesto.minutos_desde_meta(salida, ahora=1090.0) == pytest.approx(1.5)

    # Sin `.meta.json` NO se inventa un inicio: None y aviso.
    sin_meta = tmp_path / "deleg_sinmeta1.out.json"
    sin_meta.write_text(_usage("agent_a", 0.01) + "\n", encoding="utf-8")
    with caplog.at_level(logging.WARNING):
        assert presupuesto.minutos_desde_meta(sin_meta, ahora=10_000.0) is None
    assert "NO actua" in caplog.text

    # Con meta pero SIN `ts` tampoco: None y aviso (no se frena por un inicio inventado).
    caplog.clear()
    _meta_de(salida, ts=None)
    with caplog.at_level(logging.WARNING):
        assert presupuesto.minutos_desde_meta(salida, ahora=10_000.0) is None
    assert "no trae" in caplog.text


def test_vigilar_detiene_por_tiempo_y_deja_el_marcador(tmp_path):
    salida = tmp_path / "deleg_aa11bb22cc33.out.json"
    salida.write_text(_usage("agent_a", 0.01) + "\n", encoding="utf-8")
    _meta_de(salida, ts=time.time() - 3600)  # el despacho empezo hace una hora
    estado, reloj = _reloj_manual()
    detenidos = []

    resultado = vigilar(
        salida,
        4242,
        1.0,
        intervalo=1,
        max_minutos=5,
        dormir=_dormir_avanzando(estado),
        reloj=reloj,
        pid_vivo=lambda _pid: True,
        detener=lambda pid: detenidos.append(pid) or True,
    )

    assert resultado["estado"] == "detenido_por_tiempo"
    assert resultado["detenido_por_tiempo"] is True
    assert resultado["detenido_por_tope"] is False
    assert resultado["detenido_por_iteraciones"] is False
    assert resultado["max_minutos"] == pytest.approx(5.0)
    assert detenidos == [4242]  # UNA sola vez

    marcador = json.loads(
        (tmp_path / "deleg_aa11bb22cc33.tiempo.json").read_text(encoding="utf-8")
    )
    assert marcador["estado"] == "detenido_por_tiempo"
    assert marcador["max_minutos"] == pytest.approx(5.0)
    assert marcador["minutos"] > 5
    assert marcador["pid"] == 4242


def test_detener_por_tiempo_es_idempotente(tmp_path):
    salida = tmp_path / "deleg_dd44ee55ff66.out.json"
    salida.write_text(_usage("agent_a", 0.01) + "\n", encoding="utf-8")
    detenidos = []

    def detener(pid):
        detenidos.append(pid)
        return True

    primero = presupuesto.detener_por_tiempo(salida, 4242, 31.5, 25, detener=detener)
    segundo = presupuesto.detener_por_tiempo(salida, 4242, 99.0, 25, detener=detener)

    assert detenidos == [4242]  # solo el primero mata el arbol
    assert segundo == primero  # el marcador se devuelve TAL CUAL
    assert primero["minutos"] == pytest.approx(31.5)
    marcador = json.loads(presupuesto.ruta_marcador_tiempo(salida).read_text(encoding="utf-8"))
    assert marcador["estado"] == "detenido_por_tiempo"


def test_vigilar_con_max_minutos_cero_no_detiene(tmp_path):
    salida = tmp_path / "deleg_cero00min1.out.json"
    salida.write_text(_usage("agent_a", 0.01) + "\n", encoding="utf-8")
    _meta_de(salida, ts=time.time() - 7200)  # dos horas de antiguedad
    estado, reloj = _reloj_manual()

    resultado = vigilar(
        salida,
        4242,
        1.0,
        intervalo=1,
        max_segundos=2,
        max_minutos=0,  # `<= 0` DESACTIVA el freno
        dormir=_dormir_avanzando(estado),
        reloj=reloj,
        pid_vivo=lambda _pid: True,
        detener=lambda _pid: pytest.fail("max_minutos=0 no debe detener nada"),
    )

    assert resultado["estado"] == "en_curso"
    assert resultado["detenido_por_tiempo"] is False
    assert not presupuesto.ruta_marcador_tiempo(salida).exists()


def test_vigilar_sigue_devolviendo_en_curso_al_vencer_max_segundos(tmp_path):
    # Blinda que `max_segundos` es la VENTANA DE OBSERVACION del vigilante y NO un freno: al
    # vencer devuelve `en_curso`, no mata el arbol y no deja marcador de tiempo.
    salida = tmp_path / "deleg_ventana1.out.json"
    salida.write_text(_usage("agent_a", 0.01) + "\n", encoding="utf-8")
    _meta_de(salida, ts=time.time() - 7200)
    estado, reloj = _reloj_manual()

    resultado = vigilar(
        salida,
        4242,
        1.0,
        intervalo=1,
        max_segundos=2,
        max_minutos=600,  # 120 min transcurridos < 600: el freno NO vence
        dormir=_dormir_avanzando(estado),
        reloj=reloj,
        pid_vivo=lambda _pid: True,
        detener=lambda _pid: pytest.fail("la ventana de observacion NO es un freno"),
    )

    assert resultado["estado"] == "en_curso"
    assert resultado["detenido_por_tiempo"] is False
    assert resultado["segundos_esperados"] == pytest.approx(2.0)
    assert not presupuesto.ruta_marcador_tiempo(salida).exists()
