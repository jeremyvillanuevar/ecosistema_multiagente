from collections.abc import Callable
from typing import Any

from src.core.logging_config import get_logger

logger = get_logger("EventBus")


class EventBus:
    def __init__(self):
        self.subscribers: dict[str, list[Callable]] = {}

    def subscribe(self, event_type: str, callback: Callable):
        if event_type not in self.subscribers:
            self.subscribers[event_type] = []
        self.subscribers[event_type].append(callback)

    def publish(self, event_type: str, data: Any):
        """Entrega el evento a cada suscriptor de forma AISLADA (fail-soft).

        Un suscriptor que lanza una excepcion NO debe impedir que el resto reciba
        el evento (evita fallo en cascada / bloqueo de la cadena). El error se
        registra para observabilidad: no hay degradacion silenciosa.
        """
        for callback in self.subscribers.get(event_type, []):
            try:
                callback(data)
            except Exception:
                logger.exception(f"Fallo en suscriptor de '{event_type}'")


# Instancia global para uso interno del Ecosistema
bus = EventBus()
