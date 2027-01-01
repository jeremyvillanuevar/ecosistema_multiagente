"""Utilidades de fecha y hora estandarizadas en America/Lima (UTC-5)."""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime, timedelta, timezone, tzinfo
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


def iso_lima(ahora: datetime | None = None) -> str:
    """Fecha y hora en Lima en ISO-8601 con precision de segundos y offset `-05:00`."""
    return ahora_lima(ahora).isoformat(timespec="seconds")


def mes_lima(ahora: datetime | None = None) -> str:
    """Mes calendario en Lima con formato `YYYY-MM`."""
    return ahora_lima(ahora).strftime("%Y-%m")


def rango_mes_lima(ahora: datetime | None = None) -> tuple[str, str]:
    """Devuelve `(inicio_mes, inicio_mes_siguiente)` en ISO Lima (limite superior exclusivo)."""
    momento = ahora_lima(ahora)
    inicio = datetime(momento.year, momento.month, 1, tzinfo=ZONA_LIMA)
    if momento.month == 12:
        siguiente = datetime(momento.year + 1, 1, 1, tzinfo=ZONA_LIMA)
    else:
        siguiente = datetime(momento.year, momento.month + 1, 1, tzinfo=ZONA_LIMA)
    return inicio.isoformat(timespec="seconds"), siguiente.isoformat(timespec="seconds")


def parsear(texto: str, *, si_naive: tzinfo) -> datetime:
    """Parsea una fecha/hora ISO (con `T` o espacio, offset o `Z`) y la convierte a Lima.

    Si `texto` no incluye zona horaria, se interpreta con `si_naive`.
    """
    if not isinstance(texto, str):
        raise TypeError("La fecha/hora debe ser una cadena ISO.")
    limpio = texto.strip()
    if not limpio:
        raise ValueError("La fecha/hora no puede estar vacia.")
    if limpio.endswith(("Z", "z")):
        limpio = f"{limpio[:-1]}+00:00"
    momento = datetime.fromisoformat(limpio)
    if momento.tzinfo is None:
        momento = momento.replace(tzinfo=si_naive)
    return momento.astimezone(ZONA_LIMA)


def parsear_timestamp_finops(
    texto: str | None,
    sistema: str | None = None,
    agente: str | None = None,
) -> datetime | None:
    """Normaliza los tres formatos de `finops_log.timestamp_lima` a `America/Lima`.

    - Con offset o `Z`: convierte el instante a Lima.
    - Sin zona y con espacio (formato `CURRENT_TIMESTAMP` de SQLite): interpreta como UTC.
    - Sin zona y con `T` (hora local ISO sin offset): interpreta como Lima.
    - Texto invalido o `None`: devuelve `None` sin romper consultas SQL.
    """
    _ = (sistema, agente)
    if not isinstance(texto, str):
        return None
    limpio = texto.strip()
    if not limpio:
        return None
    si_naive: tzinfo = UTC if (" " in limpio and "T" not in limpio and "t" not in limpio) else ZONA_LIMA
    try:
        return parsear(limpio, si_naive=si_naive)
    except (ValueError, TypeError, OverflowError):
        return None


def mes_finops_lima(
    texto: str | None,
    sistema: str | None = None,
    agente: str | None = None,
) -> str | None:
    """Devuelve `YYYY-MM` en Lima del timestamp normalizado de `finops_log` (o `None`)."""
    momento = parsear_timestamp_finops(texto, sistema=sistema, agente=agente)
    if momento is None:
        return None
    return momento.strftime("%Y-%m")


def formatear_lima(valor: datetime) -> str:
    """Formatea un instante en hora de Lima como `YYYY-MM-DD HH:MM:SS (Lima)`."""
    return f"{ahora_lima(valor).strftime('%Y-%m-%d %H:%M:%S')} (Lima)"


def registrar_funciones_sqlite(conn: sqlite3.Connection) -> None:
    """Registra la funcion SQL `mes_finops_lima(timestamp, sistema, agente)` en `conn`."""
    try:
        conn.create_function("mes_finops_lima", 3, mes_finops_lima, deterministic=True)
    except TypeError:
        conn.create_function("mes_finops_lima", 3, mes_finops_lima)
