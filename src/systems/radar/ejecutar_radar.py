import sys

# Importar estos módulos registra sus suscriptores en el event-bus (bus.subscribe)
# como efecto lateral al importarse. run_analyst no se usa directamente, pero su
# import es necesario para que etapa2 quede suscrita a CURACION_FINALIZADA.
from src.core.event_bus import bus
from src.systems.radar.etapa1_curador_bionic import run_curator
from src.systems.radar.etapa2_analista_openrouter import run_analyst  # noqa: F401
from src.systems.radar.notificador_telegram import run_notificador

# El event-bus es fail-soft: se traga la excepcion de cada suscriptor. Para que una
# falla de la etapa 1 llegue a main(), el envoltorio la guarda aqui y la vuelve a lanzar.
_ERRORES_CURADOR: list[BaseException] = []


def _curar_registrando_errores(_=None) -> None:
    try:
        run_curator()
    except Exception as e:  # se registra para main(); el bus la vuelve a registrar y loguear
        _ERRORES_CURADOR.append(e)
        raise


def _notificar(_=None) -> None:
    run_notificador()


def _suscribir() -> None:
    """Registra los suscriptores una sola vez, aunque main() se llame varias veces."""
    if _curar_registrando_errores not in bus.subscribers.get("INICIO_PROCESO_RADAR", []):
        bus.subscribe("INICIO_PROCESO_RADAR", _curar_registrando_errores)
    if _notificar not in bus.subscribers.get("ANALISIS_FINALIZADO", []):
        bus.subscribe("ANALISIS_FINALIZADO", _notificar)


def start_radar_pipeline(_=None):
    print("Iniciando pipeline de Radar...")
    bus.publish("INICIO_PROCESO_RADAR", {})


def main() -> int:
    # Registrar suscriptores (run_analyst ya está suscrito a CURACION_FINALIZADA en su archivo)
    _suscribir()
    _ERRORES_CURADOR.clear()

    start_radar_pipeline()

    if _ERRORES_CURADOR:
        error = _ERRORES_CURADOR[0]
        print(f"ERROR: la etapa 1 (curador) del radar fallo: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())


