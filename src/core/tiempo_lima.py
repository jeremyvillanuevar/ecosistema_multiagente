"""Utilidades de fecha y hora estandarizadas en America/Lima (UTC-5)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


def resolver_zona_lima() -> ZoneInfo | timezone:
    """Devuelve `ZoneInfo('America/Lima')` con fallback seguro a UTC-5 fijo."""
    try:
        return ZoneInfo("America/Lima")
    except ZoneInfoNotFoundError:
        return timezone(timedelta(hours=-5))


ZONA_LIMA = resolver_zona_lima()


def ahora_lima(ahora: datetime | None = None) -> datetime:
    """Convierte `ahora` (o `datetime.now`) a `America/Lima` (UTC-5)."""
    if ahora is None:
        return datetime.now(ZONA_LIMA)
    momento = ahora if ahora.tzinfo is not None else ahora.replace(tzinfo=ZONA_LIMA)
    return momento.astimezone(ZONA_LIMA)


def hoy_lima_iso(ahora: datetime | None = None) -> str:
    """Fecha actual en Lima con formato `YYYY-MM-DD`."""
    return ahora_lima(ahora).strftime("%Y-%m-%d")


def hoy_lima_dmy(ahora: datetime | None = None) -> str:
    """Fecha actual en Lima con formato `DD/MM/YYYY`."""
    return ahora_lima(ahora).strftime("%d/%m/%Y")
