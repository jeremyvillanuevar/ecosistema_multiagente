import queue
from typing import Callable, Any, Dict

class EventBus:
    def __init__(self):
        self.subscribers: Dict[str, list[Callable]] = {}

    def subscribe(self, event_type: str, callback: Callable):
        if event_type not in self.subscribers:
            self.subscribers[event_type] = []
        self.subscribers[event_type].append(callback)

    def publish(self, event_type: str, data: Any):
        if event_type in self.subscribers:
            for callback in self.subscribers[event_type]:
                callback(data)

# Instancia global para uso interno del Ecosistema
bus = EventBus()
