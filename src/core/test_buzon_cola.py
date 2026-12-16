"""Pruebas herméticas de la cola del buzón de órdenes (encargo 36b, S2.30, parte 1).

Nada de red, procesos ni gasto: cada prueba apunta `ECOSISTEMA_DB_BUZON` a su `tmp_path`, así que
la base REAL (`shared/db/buzon_ordenes.db`) no se abre nunca (la guardia de `conftest.py` lo
verificaría con un fallo de sesión).
"""

from datetime import datetime, timedelta

import pytest

from src.core import buzon_cola

LIMA = buzon_cola.ZONA_LIMA


@pytest.fixture(autouse=True)
def db_temporal(tmp_path, monkeypatch):
    """Redirige la cola a una base de `tmp_path` (cada prueba, una base limpia)."""
    ruta = tmp_path / "buzon_ordenes.db"
    monkeypatch.setenv("ECOSISTEMA_DB_BUZON", str(ruta))
    return ruta


def test_ruta_db_respeta_la_variable_de_entorno(db_temporal):
    assert buzon_cola.ruta_db() == db_temporal


def test_encolar_crea_la_orden_pendiente(db_temporal):
    resultado = buzon_cola.encolar(origen="cli", texto="revisa el backlog")

    assert resultado["creada"] is True
    orden = resultado["orden"]
    assert orden["estado"] == buzon_cola.PENDIENTE
    assert orden["texto"] == "revisa el backlog"
    assert orden["clave"].startswith("cli:")
    assert orden["costo_usd"] == 0.0
    assert orden["cerrada"] is None
    assert db_temporal.exists()


def test_encolar_es_idempotente_por_clave(db_temporal):
    primera = buzon_cola.encolar(texto="misma orden")
    segunda = buzon_cola.encolar(texto="misma orden")

    assert primera["creada"] is True
    assert segunda["creada"] is False
    assert segunda["orden"]["id"] == primera["orden"]["id"]
    assert buzon_cola.resumen()["pendientes"] == 1


def test_encolar_es_idempotente_por_update_id(db_temporal):
    # Telegram puede reenviar el MISMO mensaje con otra clave: el update_id único lo detiene.
    primera = buzon_cola.encolar(origen="telegram", texto="hola", update_id=9001, clave="tg:9001")
    segunda = buzon_cola.encolar(origen="telegram", texto="hola", update_id=9001, clave="otra-clave")

    assert primera["creada"] is True
    assert segunda["creada"] is False
    assert segunda["orden"]["id"] == primera["orden"]["id"]
    assert buzon_cola.resumen()["pendientes"] == 1


def test_forzar_reabre_una_orden_cerrada_sin_duplicarla(db_temporal):
    creada = buzon_cola.encolar(texto="reintenta esto", clave="cli:fija")
    buzon_cola.cerrar(creada["orden"]["id"], buzon_cola.CERRADA, respuesta="listo", costo_usd=0.03)

    reabierta = buzon_cola.encolar(texto="reintenta esto", clave="cli:fija", forzar=True)

    assert reabierta["creada"] is False
    assert reabierta["orden"]["id"] == creada["orden"]["id"]
    assert reabierta["orden"]["estado"] == buzon_cola.PENDIENTE
    assert reabierta["orden"]["costo_usd"] == 0.0
    assert reabierta["orden"]["respuesta"] is None
    assert reabierta["orden"]["cerrada"] is None
    assert buzon_cola.resumen()["pendientes"] == 1


def test_forzar_no_toca_una_orden_ya_pendiente(db_temporal):
    creada = buzon_cola.encolar(texto="sigue pendiente", clave="cli:pend")

    otra = buzon_cola.encolar(texto="sigue pendiente", clave="cli:pend", forzar=True)

    assert otra["creada"] is False
    assert otra["orden"]["estado"] == buzon_cola.PENDIENTE
    assert otra["orden"]["id"] == creada["orden"]["id"]


def test_tomar_siguiente_marca_en_proceso_y_respeta_fifo(db_temporal):
    primera = buzon_cola.encolar(texto="primera")["orden"]
    segunda = buzon_cola.encolar(texto="segunda")["orden"]

    tomada = buzon_cola.tomar_siguiente()

    assert tomada["id"] == primera["id"]
    assert tomada["estado"] == buzon_cola.EN_PROCESO
    # La misma orden no se entrega dos veces: la siguiente es la segunda.
    assert buzon_cola.tomar_siguiente()["id"] == segunda["id"]
    assert buzon_cola.tomar_siguiente() is None
    assert buzon_cola.resumen()["en_proceso"] == 2
    assert buzon_cola.resumen()["pendientes"] == 0


def test_tomar_siguiente_con_cola_vacia_devuelve_none(db_temporal):
    assert buzon_cola.tomar_siguiente() is None


def test_gasto_del_dia_suma_solo_las_cerradas_de_hoy(db_temporal):
    hoy = datetime(2026, 12, 15, 10, 0, tzinfo=LIMA)
    ayer = hoy - timedelta(days=1)
    de_hoy = buzon_cola.encolar(texto="de hoy", ahora=hoy)["orden"]
    de_ayer = buzon_cola.encolar(texto="de ayer", ahora=ayer)["orden"]
    otra_de_ayer = buzon_cola.encolar(texto="otra de ayer", ahora=hoy)["orden"]
    buzon_cola.cerrar(de_hoy["id"], buzon_cola.CERRADA, costo_usd=0.10, ahora=hoy)
    buzon_cola.cerrar(de_ayer["id"], buzon_cola.CERRADA, costo_usd=0.05, ahora=ayer)
    buzon_cola.cerrar(otra_de_ayer["id"], buzon_cola.CERRADA, costo_usd=0.02, ahora=ayer)

    assert buzon_cola.gasto_del_dia(ahora=hoy) == pytest.approx(0.10)
    # Cambio de día: el 14 solo cuenta lo cerrado el 14 (0.05 + 0.02).
    assert buzon_cola.gasto_del_dia(ahora=ayer) == pytest.approx(0.07)
    assert buzon_cola.resumen(ahora=hoy)["pendientes"] == 0


def test_resumen_informa_pendientes_y_ultima_orden(db_temporal):
    buzon_cola.encolar(texto="uno", clave="cli:uno")
    buzon_cola.encolar(texto="dos", clave="cli:dos")

    datos = buzon_cola.resumen()

    assert datos["pendientes"] == 2
    assert datos["en_proceso"] == 0
    assert datos["gasto_del_dia"] == 0.0
    assert datos["ultima"]["clave"] == "cli:dos"


def test_cerrar_redacta_la_respuesta(db_temporal):
    # Clave FALSA inventada para la prueba: nunca debe quedar escrita en la cola.
    falsa = "sk-or-v1-INVENTADA0000000000"
    orden = buzon_cola.encolar(texto="con clave falsa")["orden"]

    cerrada = buzon_cola.cerrar(
        orden["id"],
        buzon_cola.CERRADA,
        respuesta=f"listo. api_key={falsa}",
        detalle="ok",
        costo_usd=0.01,
    )

    assert cerrada["estado"] == buzon_cola.CERRADA
    assert falsa not in cerrada["respuesta"]
    assert "api_key=***" in cerrada["respuesta"]
    assert cerrada["costo_usd"] == pytest.approx(0.01)
    assert cerrada["cerrada"] is not None


def test_cerrar_rechaza_un_estado_invalido(db_temporal):
    orden = buzon_cola.encolar(texto="x")["orden"]

    with pytest.raises(ValueError):
        buzon_cola.cerrar(orden["id"], "inventado")

