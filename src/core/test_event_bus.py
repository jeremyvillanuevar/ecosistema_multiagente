from src.core.event_bus import EventBus


def test_publish_entrega_a_todos_los_suscriptores():
    bus = EventBus()
    recibidos_a, recibidos_b = [], []
    bus.subscribe("E", recibidos_a.append)
    bus.subscribe("E", recibidos_b.append)

    bus.publish("E", {"k": 1})

    assert recibidos_a == [{"k": 1}]
    assert recibidos_b == [{"k": 1}]


def test_publish_aisla_suscriptor_que_falla():
    bus = EventBus()
    recibidos = []

    def falla(_data):
        raise RuntimeError("boom")

    bus.subscribe("E", falla)
    bus.subscribe("E", recibidos.append)

    # El fallo de un suscriptor no debe propagarse ni impedir a los demas.
    bus.publish("E", 1)

    assert recibidos == [1]


def test_publish_sin_suscriptores_es_noop():
    EventBus().publish("NADA", {"x": 1})  # no debe lanzar
