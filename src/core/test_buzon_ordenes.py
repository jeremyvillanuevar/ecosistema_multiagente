"""Pruebas herméticas del buzón de órdenes (encargo 36b, S2.30, parte 1; 36c, parte 2).

Cero red, cero procesos y cero gasto: el despachador y el monitor son DOBLES inyectados, la cola
vive en `tmp_path` (`ECOSISTEMA_DB_BUZON`) y el archivo de PID también (`ECOSISTEMA_BUZON_PID`),
así que nada toca `shared/db/`, `logs/` ni el ledger real. El único `subprocess` (el de
`--desacoplado`) se sustituye por un doble. En la parte 2 el envío por Telegram es otro DOBLE
(`enviar_fn`): ninguna prueba llama a `api.telegram.org`.
"""

import json
import sys

import pytest

from src.core import buzon_cola, buzon_ordenes, buzon_telegram
from src.core.enrutador import METODO_FALLBACK, METODO_SEMANTICO, Decision

FALSA = "sk-or-v1-INVENTADA0000000000"  # clave FALSA inventada para las pruebas

CHAT_AUTORIZADO = "555000111"


@pytest.fixture(autouse=True)
def entorno(tmp_path, monkeypatch):
    """Cola y PID en `tmp_path`; sin profundidad de delegación ni Telegram heredados del entorno.

    S2.30b: la carga del `.env` queda APAGADA y la marca de carga reiniciada, para que ninguna prueba
    lea el `.env` REAL del repo (el estado de Telegram se prueba con variables falsas).
    """
    monkeypatch.setenv("ECOSISTEMA_DB_BUZON", str(tmp_path / "buzon_ordenes.db"))
    monkeypatch.setenv("ECOSISTEMA_BUZON_PID", str(tmp_path / "buzon_ordenes.pid"))
    monkeypatch.setenv(buzon_ordenes._ENV_HILOS, str(tmp_path / "buzon_hilos.json"))
    monkeypatch.delenv("ECOSISTEMA_DELEGATION_DEPTH", raising=False)
    monkeypatch.delenv(buzon_telegram.ENV_BOT, raising=False)
    monkeypatch.delenv(buzon_telegram.ENV_CHAT, raising=False)
    monkeypatch.setenv(buzon_telegram.ENV_SIN_DOTENV, "1")
    monkeypatch.delenv(buzon_telegram.ENV_DOTENV, raising=False)
    monkeypatch.setattr(buzon_telegram, "_DOTENV_CARGADO", None)
    return tmp_path



class DespachadorFalso:
    """Doble de `lanzar_agente_rol`: registra la llamada y devuelve un `--detach` típico."""

    def __init__(self, respuesta=None):
        self.llamadas = []
        self.respuesta = respuesta or {
            "completado": False,
            "salida": "logs/deleg_falso.out.json",
            "clave": "clave-ledger",
            "pid": 4242,
        }

    def __call__(self, rol, texto, **kwargs):
        self.llamadas.append({"rol": rol, "texto": texto, **kwargs})
        return dict(self.respuesta)


class MonitorFalso:
    """Doble de `monitorizar_compacto`: devuelve el resumen que diga la prueba."""

    def __init__(self, resumen=None):
        self.llamadas = []
        self.resumen = resumen or {
            "completado": True,
            "estado": "completado",
            "costo_usd": 0.012,
            "respuesta": "hecho",
        }

    def __call__(self, salida, **kwargs):
        self.llamadas.append({"salida": salida, **kwargs})
        return dict(self.resumen)


def _decision(rol="documentador", metodo=METODO_SEMANTICO, ranking=None):
    """Decisión de enrutamiento (misma dataclass que devuelve `enrutar`)."""
    return Decision(
        rol=rol,
        metodo=metodo,
        confianza=0.5,
        motivo="prueba",
        ranking=ranking or [(rol, 0.5)],
    )


def _enrutar_no_llamado(_texto):  # pragma: no cover - solo falla si se llama
    raise AssertionError("no debía enrutarse: el rol venía explícito")


def _orden_pendiente(texto="revisa el backlog", rol=None, clave=None):
    """Encola una orden y la toma de la cola (como haría el bucle)."""
    buzon_cola.encolar(texto=texto, rol=rol, clave=clave)
    return buzon_cola.tomar_siguiente()


def _ultima_linea_json(capsys):
    """Último objeto JSON impreso por el CLI (una línea, salvo `--json`)."""
    salida = capsys.readouterr().out.strip()
    return json.loads(salida)


# ------------------------------------------------------------------ topes y despacho


def test_tope_por_orden_y_flujo_salen_de_la_config(entorno):
    config = buzon_ordenes.cargar_config()
    orden = _orden_pendiente()
    despachador = DespachadorFalso()
    monitor = MonitorFalso()

    cerrada = buzon_ordenes._procesar_orden(
        orden,
        config=config,
        despachar=despachador,
        monitorear=monitor,
        enrutar_fn=lambda _texto: _decision("documentador"),
    )

    llamada = despachador.llamadas[0]
    assert llamada["rol"] == "documentador"
    assert llamada["detach"] is True
    assert llamada["espera"] == 0
    assert llamada["tope_usd"] == config["tope_orden_usd"] == 0.05
    assert llamada["tope_flujo_usd"] == config["tope_diario_usd"] == 0.25
    assert llamada["max_iteraciones"] == config["max_iteraciones_orden"] == 60
    assert llamada["flujo"] == f"buzon-{buzon_cola.fecha_lima()}"
    assert monitor.llamadas[0]["max_espera"] == config["espera_maxima_orden_s"]
    assert monitor.llamadas[0]["intervalo"] == config["intervalo_monitor_s"]
    assert monitor.llamadas[0]["clave"] == "clave-ledger"
    assert cerrada["estado"] == buzon_cola.CERRADA
    assert cerrada["costo_usd"] == pytest.approx(0.012)
    assert cerrada["pid"] == 4242


def test_tope_diario_bloquea_sin_despachar(entorno):
    previa = buzon_cola.encolar(texto="gasto previo de hoy")["orden"]
    buzon_cola.cerrar(previa["id"], buzon_cola.CERRADA, costo_usd=0.25)
    orden = _orden_pendiente()
    despachador = DespachadorFalso()

    cerrada = buzon_ordenes._procesar_orden(
        orden,
        despachar=despachador,
        monitorear=MonitorFalso(),
        enrutar_fn=lambda _texto: _decision("documentador"),
    )

    assert cerrada["estado"] == buzon_cola.BLOQUEADA
    assert cerrada["detalle"] == buzon_ordenes.DETALLE_TOPE_DIARIO
    assert "Tope diario" in cerrada["respuesta"]
    assert despachador.llamadas == []


def test_fallback_despacha_al_arquitecto_y_lo_marca(entorno):
    """S2.32: una orden sin rol seguro ya no se queda sin atender; la atiende el rol de respaldo."""
    orden = _orden_pendiente(texto="disculpa una consulta puedes hacer un sistema")
    despachador = DespachadorFalso()
    ranking = [("arquitecto-ecosistema", 0.35), ("control-costos", 0.35), ("documentador", 0.05)]

    cerrada = buzon_ordenes._procesar_orden(
        orden,
        despachar=despachador,
        monitorear=MonitorFalso({"completado": True, "estado": "completado",
                                 "costo_usd": 0.01, "respuesta": "propuesta de sistema"}),
        enrutar_fn=lambda _texto: _decision("arquitecto-ecosistema", METODO_FALLBACK, ranking),
    )

    assert despachador.llamadas[0]["rol"] == "arquitecto-ecosistema"
    assert despachador.llamadas[0]["texto"] == "disculpa una consulta puedes hacer un sistema"
    assert cerrada["estado"] == buzon_cola.CERRADA
    assert cerrada["detalle"] == buzon_ordenes.DETALLE_FALLBACK_ASIGNADO
    assert cerrada["respuesta"].startswith(
        buzon_ordenes.PREFIJO_FALLBACK.format(rol="arquitecto-ecosistema")
    )
    assert "propuesta de sistema" in cerrada["respuesta"]


def test_un_rol_no_despachable_no_se_lanza(entorno):
    """Mecanismo `roles_no_despachables`: un rol configurado ahi no se despacha."""
    config = {**buzon_ordenes.cargar_config(), "roles_no_despachables": ["consulta-genealogia"]}
    orden = _orden_pendiente(texto="consulta genealogia", rol="consulta-genealogia")
    despachador = DespachadorFalso()

    cerrada = buzon_ordenes._procesar_orden(
        orden, config=config, despachar=despachador, monitorear=MonitorFalso()
    )

    assert despachador.llamadas == []
    assert cerrada["estado"] == buzon_cola.BLOQUEADA
    assert cerrada["detalle"] == buzon_ordenes.DETALLE_ROL_NO_DESPACHABLE
    assert "consulta-genealogia" in cerrada["respuesta"]


def test_si_el_fallback_cae_en_un_rol_no_despachable_no_despacha(entorno):
    """Fail-closed: el respaldo tampoco se lanza si esta en `roles_no_despachables`."""
    config = {**buzon_ordenes.cargar_config(), "roles_no_despachables": ["consulta-genealogia"]}
    orden = _orden_pendiente(texto="haz algo abierto")
    despachador = DespachadorFalso()

    cerrada = buzon_ordenes._procesar_orden(
        orden,
        config=config,
        despachar=despachador,
        monitorear=MonitorFalso(),
        enrutar_fn=lambda _texto: _decision("consulta-genealogia", METODO_FALLBACK),
    )

    assert despachador.llamadas == []
    assert cerrada["estado"] == buzon_cola.BLOQUEADA
    assert cerrada["detalle"] == buzon_ordenes.DETALLE_FALLBACK
    assert cerrada["respuesta"].startswith(
        buzon_ordenes.PREFIJO_FALLBACK.format(rol="consulta-genealogia")
    )
    assert "/rol" in cerrada["respuesta"]


def test_config_real_tiene_roles_no_despachables_vacio():
    """Tras retirar asistente-escritorio (S2.40), la lista vigente queda vacia."""
    assert buzon_ordenes.cargar_config()["roles_no_despachables"] == []


def test_la_lista_de_no_despachables_no_se_relaja_con_basura(tmp_path, monkeypatch):
    """Un valor ausente o vacio en la config vuelve al default: nunca deja pasar el rol."""
    monkeypatch.setitem(buzon_ordenes._DEFECTOS, "roles_no_despachables", ["consulta-genealogia"])
    archivo = tmp_path / "config_buzon.json"
    archivo.write_text(json.dumps({"roles_no_despachables": []}), encoding="utf-8")

    config = buzon_ordenes.cargar_config(archivo)

    assert config["roles_no_despachables"] == ["consulta-genealogia"]


@pytest.mark.parametrize(
    "basura", [[None], [False], [0], [{}], [None, False, 0, {}, "  "], [["x"]]]
)
def test_la_lista_con_valores_no_cadena_vuelve_al_default(tmp_path, monkeypatch, basura):
    """Hallazgo (a): `[null]` no puede convertirse en `[None]` ni relajar la regla."""
    monkeypatch.setitem(buzon_ordenes._DEFECTOS, "roles_no_despachables", ["consulta-genealogia"])
    archivo = tmp_path / "config_buzon.json"
    archivo.write_text(json.dumps({"roles_no_despachables": basura}), encoding="utf-8")

    config = buzon_ordenes.cargar_config(archivo)

    assert config["roles_no_despachables"] == ["consulta-genealogia"]


def test_la_lista_filtra_solo_cadenas_y_conserva_las_validas(tmp_path):
    archivo = tmp_path / "config_buzon.json"
    archivo.write_text(
        json.dumps({"roles_no_despachables": [None, " rol-a ", 0, "rol-b", False]}),
        encoding="utf-8",
    )

    config = buzon_ordenes.cargar_config(archivo)

    assert config["roles_no_despachables"] == ["rol-a", "rol-b"]


def test_el_prefijo_de_fallback_no_supera_el_techo_de_guardado(entorno):
    """Hallazgo (d): con fallback, marca + texto cabe en `max_largo_respuesta_guardada`."""
    config = buzon_ordenes.cargar_config()
    config["max_largo_respuesta_guardada"] = 500

    cerrada = buzon_ordenes._procesar_orden(
        _orden_pendiente(),
        config=config,
        despachar=DespachadorFalso(),
        monitorear=MonitorFalso({"completado": True, "estado": "completado",
                                 "costo_usd": 0.0, "respuesta": "c" * 5000}),
        enrutar_fn=lambda _texto: _decision("arquitecto-ecosistema", METODO_FALLBACK),
    )

    marca = buzon_ordenes.PREFIJO_FALLBACK.format(rol="arquitecto-ecosistema")
    assert len(cerrada["respuesta"]) <= 500
    assert cerrada["respuesta"].startswith(marca)
    assert cerrada["respuesta"].endswith(buzon_ordenes.MARCA_TRUNCADO)


def test_marcar_fallback_respeta_el_techo_en_los_bordes():
    marca = buzon_ordenes.PREFIJO_FALLBACK.format(rol="r")

    assert buzon_ordenes._marcar_fallback("hola", "r", False, 5) == "hola"
    assert buzon_ordenes._marcar_fallback("hola", "r", True, 0) == f"{marca} hola"
    assert buzon_ordenes._marcar_fallback("hola", "r", True, 1000) == f"{marca} hola"
    justo = "t" * (50 - len(marca) - 1)
    assert buzon_ordenes._marcar_fallback(justo, "r", True, 50) == f"{marca} {justo}"
    assert len(buzon_ordenes._marcar_fallback(justo + "t", "r", True, 50)) <= 50
    assert len(buzon_ordenes._marcar_fallback("texto", "r", True, 5)) <= 5
    assert buzon_ordenes._marcar_fallback("", "r", True, 1000) == marca


def test_el_prefijo_de_fallback_respeta_el_techo_en_el_cierre_de_error(entorno):
    config = buzon_ordenes.cargar_config()
    config["max_largo_respuesta_guardada"] = 200

    cerrada = buzon_ordenes._procesar_orden(
        _orden_pendiente(),
        config=config,
        despachar=DespachadorFalso(),
        monitorear=MonitorFalso({"completado": False, "estado": "fallido",
                                 "costo_usd": 0.0, "respuesta": "e" * 3000}),
        enrutar_fn=lambda _texto: _decision("arquitecto-ecosistema", METODO_FALLBACK),
    )

    assert cerrada["estado"] == buzon_cola.ERROR
    assert len(cerrada["respuesta"]) <= 200
    assert cerrada["respuesta"].startswith("[asignada por fallback")


def test_genealogia_con_fallback_sigue_sin_contenido(entorno):
    """La regla de genealogia no cambia: sigue sin devolver contenido del hijo."""
    config = buzon_ordenes.cargar_config()
    rol = buzon_ordenes.ROL_SIN_CONTENIDO

    cerrada = buzon_ordenes._procesar_orden(
        _orden_pendiente(),
        config=config,
        despachar=DespachadorFalso(),
        monitorear=MonitorFalso({"completado": True, "estado": "completado",
                                 "costo_usd": 0.0, "respuesta": "DATO PRIVADO"}),
        enrutar_fn=lambda _texto: _decision(rol, METODO_FALLBACK),
    )

    assert "DATO PRIVADO" not in cerrada["respuesta"]
    assert buzon_ordenes.RESPUESTA_GENEALOGIA in cerrada["respuesta"]


def test_respuesta_se_redacta_y_se_guarda_completa(entorno):
    """S2.32: se guarda el texto completo (hasta el techo de seguridad), no el recorte de 900."""
    config = buzon_ordenes.cargar_config()
    orden = _orden_pendiente()
    monitor = MonitorFalso(
        {
            "completado": True,
            "estado": "completado",
            "costo_usd": 0.02,
            "respuesta": f"listo. api_key={FALSA} " + "a" * 5000,
        }
    )

    cerrada = buzon_ordenes._procesar_orden(
        orden,
        despachar=DespachadorFalso(),
        monitorear=monitor,
        enrutar_fn=lambda _texto: _decision("documentador"),
    )

    respuesta = cerrada["respuesta"]
    assert FALSA not in respuesta
    assert "api_key=***" in respuesta
    assert len(respuesta) > config["max_largo_parte"]  # ya no cabe en un solo mensaje
    assert len(respuesta) <= config["max_largo_respuesta_guardada"]
    assert not respuesta.endswith(buzon_ordenes.MARCA_TRUNCADO)


def test_el_techo_de_guardado_sigue_truncando_textos_enormes(entorno):
    config = buzon_ordenes.cargar_config()
    config["max_largo_respuesta_guardada"] = 500

    cerrada = buzon_ordenes._procesar_orden(
        _orden_pendiente(),
        config=config,
        despachar=DespachadorFalso(),
        monitorear=MonitorFalso({"completado": True, "estado": "completado",
                                 "costo_usd": 0.0, "respuesta": "c" * 5000}),
        enrutar_fn=lambda _texto: _decision("documentador"),
    )

    assert len(cerrada["respuesta"]) <= 500
    assert cerrada["respuesta"].endswith(buzon_ordenes.MARCA_TRUNCADO)


def test_la_respuesta_sale_del_out_json_completo_y_no_del_compacto(entorno, tmp_path):
    """El monitor recorta a 1200; la cola guarda el texto COMPLETO que hay en el out.json."""
    salida = tmp_path / "deleg_abc123abc123.out.json"
    completo = "informe completo\n" + "x" * 9000
    salida.write_text(
        json.dumps({"type": "run_result", "text": completo}, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    despachador = DespachadorFalso(
        {"completado": False, "salida": str(salida), "clave": "clave-ledger", "pid": 4242}
    )
    monitor = MonitorFalso(
        {
            "completado": True,
            "estado": "completado",
            "costo_usd": 0.01,
            "respuesta": "informe completo\n" + "x" * 1000 + buzon_ordenes.MARCA_TRUNCADO,
        }
    )

    cerrada = buzon_ordenes._procesar_orden(
        _orden_pendiente(),
        despachar=despachador,
        monitorear=monitor,
        enrutar_fn=lambda _texto: _decision("documentador"),
    )

    assert cerrada["respuesta"] == completo
    assert len(cerrada["respuesta"]) > 1200


def test_genealogia_no_devuelve_contenido(entorno):
    orden = _orden_pendiente(texto="busca el acta de bautismo", rol="consulta-genealogia")
    monitor = MonitorFalso({"completado": True, "estado": "completado", "costo_usd": 0.01,
                            "respuesta": "nombre y fecha del acta"})

    cerrada = buzon_ordenes._procesar_orden(
        orden, despachar=DespachadorFalso(), monitorear=monitor
    )

    assert cerrada["estado"] == buzon_cola.CERRADA
    assert cerrada["respuesta"] == buzon_ordenes.RESPUESTA_GENEALOGIA


def test_bloqueado_por_presupuesto_y_omitido(entorno):
    orden = _orden_pendiente(clave="cli:presupuesto")
    bloqueada = buzon_ordenes._procesar_orden(
        orden,
        despachar=DespachadorFalso({"bloqueado_por_presupuesto": True}),
        monitorear=MonitorFalso(),
        enrutar_fn=lambda _texto: _decision("documentador"),
    )
    assert bloqueada["estado"] == buzon_cola.BLOQUEADA
    assert bloqueada["detalle"] == buzon_ordenes.DETALLE_TOPE_FLUJO

    orden = _orden_pendiente(texto="otra orden", clave="cli:omitido")
    omitida = buzon_ordenes._procesar_orden(
        orden,
        despachar=DespachadorFalso({"omitido": True}),
        monitorear=MonitorFalso(),
        enrutar_fn=lambda _texto: _decision("documentador"),
    )
    assert omitida["estado"] == buzon_cola.BLOQUEADA
    assert omitida["detalle"] == buzon_ordenes.DETALLE_OMITIDO


def test_sin_cierre_en_la_espera_no_inventa_el_cierre(entorno):
    orden = _orden_pendiente()
    monitor = MonitorFalso({"completado": False, "estado": "en_curso", "costo_usd": 0.03})

    cerrada = buzon_ordenes._procesar_orden(
        orden,
        despachar=DespachadorFalso(),
        monitorear=monitor,
        enrutar_fn=lambda _texto: _decision("documentador"),
    )

    assert cerrada["estado"] == buzon_cola.ERROR
    assert cerrada["detalle"] == buzon_ordenes.DETALLE_SIN_CIERRE
    assert cerrada["costo_usd"] == pytest.approx(0.03)
    assert "sigue en curso" in cerrada["respuesta"]


# ------------------------------------------------- fallo terminal del despacho (S2.30b, 36f)


def _orden_con_monitor(monitor, rol=None, texto="revisa el backlog"):
    """Procesa una orden con el monitor doble indicado y devuelve la fila cerrada."""
    orden = _orden_pendiente(texto=texto, rol=rol)
    return buzon_ordenes._procesar_orden(
        orden,
        despachar=DespachadorFalso(),
        monitorear=monitor,
        enrutar_fn=lambda _texto: _decision(rol or "documentador"),
    )


def test_un_despacho_fallido_cierra_con_la_causa_real(entorno):
    monitor = MonitorFalso(
        {
            "completado": False,
            "estado": "fallido",
            "costo_usd": 0.0,
            "respuesta": "Authentication Fails (governor) (request_id: cf4a93d7-2256)",
        }
    )

    cerrada = _orden_con_monitor(monitor)

    assert cerrada["estado"] == buzon_cola.ERROR
    assert cerrada["detalle"] == "fallido"
    assert "Authentication Fails" in cerrada["respuesta"]
    assert "sigue en curso" not in cerrada["respuesta"]


def test_la_causa_de_un_fallo_se_redacta_y_se_trunca(entorno):
    config = buzon_ordenes.cargar_config()
    monitor = MonitorFalso(
        {
            "completado": False,
            "estado": "fallido",
            "respuesta": f"401 api_key={FALSA} rechazada " + "b" * 25000,
        }
    )

    cerrada = _orden_con_monitor(monitor)

    respuesta = cerrada["respuesta"]
    assert FALSA not in respuesta
    assert "api_key=***" in respuesta
    assert len(respuesta) <= config["max_largo_respuesta_guardada"]
    assert respuesta.endswith(buzon_ordenes.MARCA_TRUNCADO)


def test_un_fallo_sin_causa_no_dice_que_sigue_en_curso(entorno):
    cerrada = _orden_con_monitor(MonitorFalso({"completado": False, "estado": "fallido"}))

    assert cerrada["estado"] == buzon_cola.ERROR
    assert cerrada["detalle"] == "fallido"
    assert cerrada["respuesta"] == buzon_ordenes.RESPUESTA_FALLIDO


def test_procedencia_rechazada_tambien_cierra_con_su_causa(entorno):
    monitor = MonitorFalso(
        {
            "completado": False,
            "estado": "procedencia_rechazada",
            "respuesta": "modelo real distinto del declarado",
        }
    )

    cerrada = _orden_con_monitor(monitor)

    assert cerrada["estado"] == buzon_cola.ERROR
    assert cerrada["detalle"] == "procedencia_rechazada"
    assert "modelo real distinto" in cerrada["respuesta"]


def test_un_despacho_fallido_de_genealogia_no_copia_texto_del_hijo(entorno):
    monitor = MonitorFalso(
        {"completado": False, "estado": "fallido", "respuesta": "nombre y fecha del acta"}
    )

    cerrada = _orden_con_monitor(monitor, rol="consulta-genealogia")

    assert cerrada["estado"] == buzon_cola.ERROR
    assert cerrada["respuesta"] == buzon_ordenes.RESPUESTA_FALLIDO



# ------------------------------------------------------------- lock, profundidad y bucle


def test_con_pid_vivo_no_arranca_ni_procesa(entorno, monkeypatch, capsys):
    buzon_ordenes.escribir_pid(777777)
    monkeypatch.setattr(buzon_ordenes.presupuesto, "pid_vivo", lambda pid: int(pid) == 777777)
    buzon_cola.encolar(texto="no debe procesarse")

    rc = buzon_ordenes.main(["iniciar", "--sin-telegram", "--una-pasada", "--simulado"])

    assert rc == buzon_ordenes.RC_OCUPADO == 3
    datos = _ultima_linea_json(capsys)
    assert datos == {"arrancado": False, "motivo": "ya_hay_proceso", "pid": 777777}
    assert buzon_cola.resumen()["pendientes"] == 1
    assert buzon_ordenes.leer_pid() == 777777


def test_con_pid_muerto_arranca_y_libera_el_lock(entorno, monkeypatch, capsys):
    buzon_ordenes.escribir_pid(999999)
    monkeypatch.setattr(buzon_ordenes.presupuesto, "pid_vivo", lambda _pid: False)
    buzon_cola.encolar(texto="simula esta orden")

    rc = buzon_ordenes.main(["iniciar", "--sin-telegram", "--una-pasada", "--simulado"])

    assert rc == buzon_ordenes.RC_OK
    datos = _ultima_linea_json(capsys)
    assert datos["arrancado"] is True
    assert datos["procesadas"] == 1
    ultima = buzon_cola.resumen()["ultima"]
    assert ultima["estado"] == buzon_cola.CERRADA
    assert ultima["detalle"] == buzon_ordenes.DETALLE_SIMULADO
    assert ultima["costo_usd"] == 0.0
    assert buzon_ordenes.leer_pid() is None


def test_simulado_no_llama_al_despachador(entorno, monkeypatch):
    orden = buzon_cola.encolar(texto="nada de gasto")["orden"]
    llamadas = []
    monkeypatch.setattr(
        buzon_ordenes, "lanzar_agente_rol", lambda *a, **k: llamadas.append((a, k))
    )

    pasada = buzon_ordenes._pasada(simulado=True)

    assert pasada == {"procesadas": 1, "bloqueadas_por_tope": 0}
    assert llamadas == []
    cerrada = buzon_cola.resumen()["ultima"]
    assert cerrada["id"] == orden["id"]
    assert cerrada["estado"] == buzon_cola.CERRADA
    assert cerrada["detalle"] == buzon_ordenes.DETALLE_SIMULADO


def test_una_pasada_termina_con_la_cola_vacia(entorno, monkeypatch):
    monkeypatch.setattr(buzon_ordenes.presupuesto, "pid_vivo", lambda _pid: False)
    monkeypatch.setattr(buzon_ordenes, "lanzar_agente_rol", lambda *a, **k: {})

    assert buzon_ordenes._pasada() == {"procesadas": 0, "bloqueadas_por_tope": 0}


def test_con_profundidad_no_arranca(entorno, monkeypatch, capsys):
    monkeypatch.setenv("ECOSISTEMA_DELEGATION_DEPTH", "1")
    buzon_cola.encolar(texto="no debe procesarse")

    rc = buzon_ordenes.main(["iniciar", "--sin-telegram", "--una-pasada", "--simulado"])

    assert rc == buzon_ordenes.RC_USO == 2
    datos = _ultima_linea_json(capsys)
    assert datos["arrancado"] is False
    assert datos["motivo"] == buzon_ordenes.DETALLE_PROFUNDIDAD
    assert datos["max_depth"] == 1
    assert buzon_cola.resumen()["pendientes"] == 1


def test_comando_iniciar_no_arrastra_desacoplado():
    cmd = buzon_ordenes._comando_iniciar(sin_telegram=True, una_pasada=True)

    assert cmd == [
        sys.executable,
        "-m",
        "src.core.buzon_ordenes",
        "iniciar",
        "--sin-telegram",
        "--una-pasada",
    ]
    assert "--desacoplado" not in cmd
    assert buzon_ordenes._comando_iniciar(intervalo=7)[-2:] == ["--intervalo", "7"]


def test_desacoplado_relanza_sin_desacoplado(entorno, monkeypatch, capsys):
    registro = {}

    class PopenFalso:
        pid = 555

        def __init__(self, cmd, **kwargs):
            registro["cmd"] = cmd
            registro["kwargs"] = kwargs

    monkeypatch.setattr(buzon_ordenes.subprocess, "Popen", PopenFalso)

    rc = buzon_ordenes.main(["iniciar", "--desacoplado", "--una-pasada", "--sin-telegram"])

    assert rc == buzon_ordenes.RC_OK
    assert _ultima_linea_json(capsys) == {"desacoplado": True, "pid": 555}
    assert registro["cmd"] == buzon_ordenes._comando_iniciar(sin_telegram=True, una_pasada=True)
    assert "--desacoplado" not in registro["cmd"]


# --------------------------------------------------------------- CLI: encolar/estado/detener


def test_encolar_por_cli_es_idempotente(entorno, capsys):
    rc = buzon_ordenes.main(["encolar", "--texto", "hola buzon", "--origen", "nexo"])

    assert rc == buzon_ordenes.RC_OK
    datos = _ultima_linea_json(capsys)
    assert datos["creada"] is True
    assert datos["estado"] == buzon_cola.PENDIENTE
    assert datos["clave"].startswith("cli:")
    assert isinstance(datos["id"], int)

    rc = buzon_ordenes.main(["encolar", "--texto", "hola buzon", "--origen", "nexo"])

    assert rc == buzon_ordenes.RC_OK
    repetida = _ultima_linea_json(capsys)
    assert repetida["creada"] is False
    assert repetida["id"] == datos["id"]
    assert buzon_cola.resumen()["pendientes"] == 1


def test_encolar_por_cli_acepta_notificar_sin_enviar_nada(entorno, capsys):
    rc = buzon_ordenes.main(["encolar", "--texto", "avisa cuando cierre", "--notificar"])

    assert rc == buzon_ordenes.RC_OK
    assert _ultima_linea_json(capsys)["creada"] is True


def test_encolar_por_cli_rechaza_texto_vacio(entorno, capsys):
    rc = buzon_ordenes.main(["encolar", "--texto", "   "])

    assert rc == buzon_ordenes.RC_USO
    assert _ultima_linea_json(capsys) == {"creada": False, "motivo": "texto_vacio"}


def test_estado_por_cli(entorno, monkeypatch, capsys):
    buzon_ordenes.escribir_pid(1234)
    monkeypatch.setattr(buzon_ordenes.presupuesto, "pid_vivo", lambda pid: int(pid) == 1234)
    buzon_cola.encolar(texto="pendiente")

    rc = buzon_ordenes.main(["estado", "--json"])

    assert rc == buzon_ordenes.RC_OK
    datos = _ultima_linea_json(capsys)
    assert set(datos) == {
        "pid",
        "vivo",
        "pendientes",
        "en_proceso",
        "gasto_dia_usd",
        "tope_diario_usd",
        "ultima",
        "telegram",
    }
    assert datos["telegram"] == {"configurado": False, "chat_configurado": False}
    assert datos["pid"] == 1234
    assert datos["vivo"] is True
    assert datos["pendientes"] == 1
    assert datos["tope_diario_usd"] == 0.25
    assert datos["ultima"]["texto"] == "pendiente"


def test_detener_por_cli_mata_y_borra_el_pid(entorno, monkeypatch, capsys):
    buzon_ordenes.escribir_pid(4321)
    matados = []
    monkeypatch.setattr(
        buzon_ordenes.presupuesto, "detener_proceso", lambda pid: matados.append(pid) or True
    )

    rc = buzon_ordenes.main(["detener"])

    assert rc == buzon_ordenes.RC_OK
    assert _ultima_linea_json(capsys) == {"detenido": True, "pid": 4321}
    assert matados == [4321]
    assert buzon_ordenes.leer_pid() is None


def test_detener_sin_pid_no_es_error(entorno, capsys):
    rc = buzon_ordenes.main(["detener"])

    assert rc == buzon_ordenes.RC_OK
    assert _ultima_linea_json(capsys) == {"detenido": False, "motivo": "sin_pid"}


# --------------------------------------------------------------------------- rol explícito


def test_prefijo_rol_en_el_texto_recorta_la_orden():
    decision = buzon_ordenes._rol_de_orden(
        {"texto": "/rol@buzon_bot documentador revisa el indice", "rol": None},
        enrutar_fn=_enrutar_no_llamado,
    )

    assert decision["rol"] == "documentador"
    assert decision["metodo"] == "explicito"
    assert decision["texto"] == "revisa el indice"


def test_el_rol_de_la_orden_manda_sobre_el_prefijo():
    decision = buzon_ordenes._rol_de_orden(
        {"texto": "/rol documentador revisa", "rol": "programador"},
        enrutar_fn=_enrutar_no_llamado,
    )

    assert decision["rol"] == "programador"
    assert decision["texto"] == "/rol documentador revisa"


# --------------------------------------------------- respuestas por Telegram (36c, parte 2)


class EnviarFalso:
    """Doble del envío por el bot: guarda los textos y dice si el envío se aceptó."""

    def __init__(self, acepta=True):
        self.textos = []
        self.acepta = acepta

    def __call__(self, texto):
        self.textos.append(texto)
        return self.acepta


def _pasada_con_aviso(config, enviar, monitor=None, texto="ordena esto", **kwargs):
    """Corre UNA pasada con el aviso de cierre cableado como en el bucle residente."""
    buzon_cola.encolar(texto=texto, **kwargs)
    return buzon_ordenes._pasada(
        config=config,
        despachar=DespachadorFalso(),
        monitorear=monitor or MonitorFalso(),
        enrutar_fn=lambda _texto: _decision("documentador"),
        al_cerrar=lambda cerrada: buzon_ordenes._notificar_cierre(
            cerrada, config=config, enviar_fn=enviar
        ),
    )


def test_la_respuesta_del_cierre_se_envia_completa_y_redactada(entorno):
    """S2.32: lo enviado es el texto completo, partido en mensajes de <= 3900 caracteres."""
    config = buzon_ordenes.cargar_config()
    enviar = EnviarFalso()
    monitor = MonitorFalso(
        {
            "completado": True,
            "estado": "completado",
            "costo_usd": 0.01,
            "respuesta": f"listo api_key={FALSA} " + "a" * 5000,
        }
    )

    pasada = _pasada_con_aviso(
        config, enviar, monitor=monitor, origen="telegram", update_id=901, chat_id=CHAT_AUTORIZADO
    )

    assert pasada["procesadas"] == 1
    assert len(enviar.textos) > 1  # 5000 caracteres no caben en un mensaje de 3900
    assert len(enviar.textos) <= config["max_partes_respuesta"]
    for parte in enviar.textos:
        assert len(parte) <= config["max_largo_parte"]
        assert FALSA not in parte
    assert enviar.textos[0].startswith("1/")
    assert "api_key=***" in enviar.textos[0]


def test_un_texto_corto_del_cierre_va_en_un_solo_mensaje(entorno):
    config = buzon_ordenes.cargar_config()
    enviar = EnviarFalso()

    _pasada_con_aviso(
        config,
        enviar,
        monitor=MonitorFalso({"completado": True, "estado": "completado",
                              "costo_usd": 0.0, "respuesta": "hecho"}),
        origen="telegram",
        update_id=903,
        chat_id=CHAT_AUTORIZADO,
    )

    assert enviar.textos == ["hecho"]


def test_genealogia_solo_dice_cerrado_ver_localmente(entorno):
    config = buzon_ordenes.cargar_config()
    enviar = EnviarFalso()
    monitor = MonitorFalso(
        {
            "completado": True,
            "estado": "completado",
            "costo_usd": 0.01,
            "respuesta": "nombre y fecha del acta de bautismo",
        }
    )

    _pasada_con_aviso(
        config,
        enviar,
        monitor=monitor,
        texto="busca el acta",
        rol="consulta-genealogia",
        origen="telegram",
        update_id=902,
        chat_id=CHAT_AUTORIZADO,
    )

    assert enviar.textos == [buzon_ordenes.RESPUESTA_GENEALOGIA]
    assert "acta de bautismo" not in enviar.textos[0]


def test_una_orden_cli_sin_notificar_no_escribe_a_telegram(entorno):
    config = buzon_ordenes.cargar_config()
    enviar = EnviarFalso()

    _pasada_con_aviso(config, enviar, texto="orden de consola", origen="cli")

    assert enviar.textos == []


def test_una_orden_cli_con_notificar_si_escribe_a_telegram(entorno, monkeypatch, capsys):
    monkeypatch.setenv(buzon_telegram.ENV_CHAT, CHAT_AUTORIZADO)
    assert buzon_ordenes.main(["encolar", "--texto", "avisa al cerrar", "--notificar"]) == 0
    capsys.readouterr()

    config = buzon_ordenes.cargar_config()
    enviar = EnviarFalso()
    pasada = buzon_ordenes._pasada(
        config=config,
        despachar=DespachadorFalso(),
        monitorear=MonitorFalso({"completado": True, "estado": "completado",
                                 "costo_usd": 0.0, "respuesta": "terminado"}),
        enrutar_fn=lambda _texto: _decision("documentador"),
        al_cerrar=lambda cerrada: buzon_ordenes._notificar_cierre(
            cerrada, config=config, enviar_fn=enviar
        ),
    )

    assert pasada["procesadas"] == 1
    assert enviar.textos == ["terminado"]


def test_notificar_sin_chat_configurado_no_guarda_aviso(entorno, capsys):
    buzon_ordenes.main(["encolar", "--texto", "sin chat", "--notificar"])
    capsys.readouterr()

    assert buzon_cola.resumen()["ultima"]["chat_id"] is None
    assert buzon_ordenes.debe_notificar(buzon_cola.resumen()["ultima"]) is False


def test_un_update_ya_encolado_no_reenvia_el_acuse(entorno, monkeypatch):
    monkeypatch.setenv(buzon_telegram.ENV_CHAT, CHAT_AUTORIZADO)
    buzon_cola.encolar(
        origen="telegram",
        texto="ya estaba",
        clave="tg:55",
        update_id=55,
        chat_id=CHAT_AUTORIZADO,
    )
    enviar = EnviarFalso()
    update = {
        "update_id": 55,
        "message": {"date": 1700000000, "chat": {"id": int(CHAT_AUTORIZADO)}, "text": "ya estaba"},
    }

    sondeo = buzon_ordenes._pasada_telegram(
        obtener=lambda **_kwargs: ([update], True), enviar_fn=enviar
    )

    assert sondeo == {"ok": True, "encoladas": 0, "offset": 56}
    assert enviar.textos == []
    assert buzon_cola.resumen()["pendientes"] == 1


def test_debe_notificar_distingue_origen_y_aviso():
    assert buzon_ordenes.debe_notificar({"origen": "telegram", "chat_id": None}) is True
    assert buzon_ordenes.debe_notificar({"origen": "cli", "chat_id": "555"}) is True
    assert buzon_ordenes.debe_notificar({"origen": "cli", "chat_id": None}) is False
    assert buzon_ordenes.debe_notificar(None) is False


# ------------------------------------------------- bucle residente con Telegram simulado (36c)


def _json_de_salida(capsys):
    """Último objeto JSON impreso (los logs del ecosistema también escriben en stdout)."""
    for linea in reversed(capsys.readouterr().out.splitlines()):
        texto = linea.strip()
        if texto.startswith("{"):
            return json.loads(texto)
    raise AssertionError("el CLI no imprimió ningún JSON")


def _update(update_id, texto, chat=CHAT_AUTORIZADO, fecha=4102444800):
    """Update con la forma real de la Bot API (fecha futura: `desde_ts` del arranque no lo descarta)."""

    return {
        "update_id": update_id,
        "message": {"date": fecha, "chat": {"id": int(chat)}, "text": texto},
    }


def test_una_pasada_descarta_el_backlog_y_arranca_despues(entorno, monkeypatch, capsys):
    monkeypatch.setenv(buzon_telegram.ENV_BOT, "123456:AAH-INVENTADO")
    monkeypatch.setenv(buzon_telegram.ENV_CHAT, CHAT_AUTORIZADO)
    monkeypatch.setattr(buzon_ordenes.presupuesto, "pid_vivo", lambda _pid: False)
    enviar = EnviarFalso()
    offsets = []

    def obtener(offset=None, timeout=20, limite=10, get=None):
        offsets.append(offset)
        if offset == -1:  # descarte del backlog: el último update es el 60
            return ([_update(60, "orden vieja que no debe ejecutarse")], True)
        return ([_update(61, "orden nueva")], True)

    monkeypatch.setattr(buzon_telegram, "obtener_updates", obtener)
    monkeypatch.setattr(
        buzon_telegram,
        "enviar_con_id",
        lambda texto, enviar_fn=None, maximo=None, reply_to_message_id=None: (enviar(texto), None),
    )
    # S2.32: el cierre de una orden se responde con `enviar_completo_con_ids` (texto partido).
    monkeypatch.setattr(
        buzon_telegram,
        "enviar_completo_con_ids",
        lambda texto, enviar_fn=None, maximo=None, partes_maximas=None, reply_to_message_id=None: (
            enviar(texto),
            [],
        ),
    )

    rc = buzon_ordenes.main(["iniciar", "--una-pasada", "--simulado"])

    assert rc == buzon_ordenes.RC_OK
    datos = _json_de_salida(capsys)
    assert datos["telegram"] == {"activo": True, "ok": True, "encoladas": 1, "offset": 62}
    assert offsets == [-1, 61]
    assert datos["procesadas"] == 1
    ultima = buzon_cola.resumen()["ultima"]
    assert ultima["clave"] == "tg:61"  # la orden vieja (60) nunca se encoló
    assert ultima["texto"] == "orden nueva"
    # Acuse al recibir + respuesta al cerrar (simulado: sin gasto).
    assert enviar.textos[0] == buzon_ordenes.ACUSE_RECIBIDO
    assert len(enviar.textos) == 2


def test_sin_telegram_no_sondea_nada(entorno, monkeypatch, capsys):
    monkeypatch.setattr(buzon_ordenes.presupuesto, "pid_vivo", lambda _pid: False)
    sondeos = []
    monkeypatch.setattr(
        buzon_telegram, "obtener_updates", lambda **_kwargs: sondeos.append(1) or ([], True)
    )

    rc = buzon_ordenes.main(["iniciar", "--sin-telegram", "--una-pasada", "--simulado"])

    assert rc == buzon_ordenes.RC_OK
    assert sondeos == []
    assert _json_de_salida(capsys)["telegram"]["activo"] is False


def test_telegram_activo_false_en_la_config_apaga_el_sondeo(entorno, monkeypatch, capsys):
    monkeypatch.setattr(buzon_ordenes.presupuesto, "pid_vivo", lambda _pid: False)
    config = buzon_ordenes.cargar_config()
    config["telegram_activo"] = False
    sondeos = []
    monkeypatch.setattr(
        buzon_telegram, "obtener_updates", lambda **_kwargs: sondeos.append(1) or ([], True)
    )

    rc = buzon_ordenes._iniciar(
        buzon_ordenes._construir_parser().parse_args(["iniciar", "--una-pasada", "--simulado"]),
        config=config,
    )

    assert rc == buzon_ordenes.RC_OK
    assert sondeos == []
    assert _json_de_salida(capsys)["telegram"]["activo"] is False


def test_el_bucle_residente_sobrevive_a_un_fallo_de_red(entorno, monkeypatch, caplog):
    monkeypatch.setenv(buzon_telegram.ENV_CHAT, CHAT_AUTORIZADO)
    monkeypatch.setattr(buzon_ordenes.presupuesto, "pid_vivo", lambda _pid: False)
    offsets = []

    def obtener(offset=None, timeout=20, limite=10, get=None):
        offsets.append(offset)
        return ([], False)  # Telegram no responde

    monkeypatch.setattr(buzon_telegram, "obtener_updates", obtener)

    def dormir(_segundos):
        raise KeyboardInterrupt  # una sola vuelta: se corta el bucle como con Ctrl+C

    monkeypatch.setattr(buzon_ordenes.time, "sleep", dormir)

    with caplog.at_level("WARNING"):
        rc = buzon_ordenes.main(["iniciar"])

    assert rc == buzon_ordenes.RC_OK
    assert offsets == [-1, None]  # backlog + primera vuelta del bucle
    assert "sin respuesta de Telegram" in caplog.text
    assert buzon_ordenes.leer_pid() is None  # el lock se liberó al salir



