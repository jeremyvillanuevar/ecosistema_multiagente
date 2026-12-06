# Importar estos módulos registra sus suscriptores en el event-bus (bus.subscribe)
# como efecto lateral al importarse. run_analyst no se usa directamente, pero su
# import es necesario para que etapa2 quede suscrita a CURACION_FINALIZADA.
from src.core.event_bus import bus
from src.systems.radar.etapa1_curador_bionic import run_curator
from src.systems.radar.etapa2_analista_openrouter import run_analyst  # noqa: F401
from src.systems.radar.notificador_telegram import run_notificador


def start_radar_pipeline(_=None):
    print("Iniciando pipeline de Radar...")
    bus.publish("INICIO_PROCESO_RADAR", {})

def main():
    # Registrar suscriptores
    bus.subscribe("INICIO_PROCESO_RADAR", lambda _: run_curator())
    # run_analyst ya está suscrito a CURACION_FINALIZADA en su archivo
    bus.subscribe("ANALISIS_FINALIZADO", lambda _: run_notificador())
    
    start_radar_pipeline()

if __name__ == "__main__":
    main()

