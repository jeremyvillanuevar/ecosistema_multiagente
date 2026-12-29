"""Aviso de procedencia rechazada (H-7): texto corto y envio local por Telegram.

Responsabilidad unica: contar, en pocas lineas y sin secretos, que un despacho declaro un modelo
y Cline informo otro. Se extrajo de `cierre` (encargo 26-dic-2026) para devolver `cierre.py` por
debajo del limite de 500 lineas del repo, sin cambiar comportamiento: `cierre` reexporta estos
nombres (`aviso_mismatch_habilitado`, `formatear_aviso_procedencia`,
`notificar_procedencia_rechazada`, `ENV_AVISO_MISMATCH`) y las pruebas siguen igual.

Nunca incluye la tarea ni la respuesta del hijo, y es fail-soft: un fallo de aviso jamas tumba
el cierre. El interruptor es `ECOSISTEMA_AVISO_MISMATCH` (`0`/`false`/`no`/`off` lo apaga).
"""

from __future__ import annotations

import html
import os
from datetime import datetime, timedelta, timezone

from src.core import buzon_telegram
from src.core.logging_config import get_logger

logger = get_logger("Delegacion")

ENV_AVISO_MISMATCH = "ECOSISTEMA_AVISO_MISMATCH"
_VALORES_DESACTIVADO = ("0", "false", "no", "off")
ZONA_LIMA = timezone(timedelta(hours=-5))


def aviso_mismatch_habilitado() -> bool:
    """True salvo que `ECOSISTEMA_AVISO_MISMATCH` apague el aviso (`0`/`false`/`no`/`off`)."""
    valor = (os.environ.get(ENV_AVISO_MISMATCH) or "").strip().lower()
    return valor not in _VALORES_DESACTIVADO


def _hora_lima(ahora=None) -> str:
    """`AAAA-MM-DD HH:MM (Lima)` para el aviso corto."""
    if ahora is None:
        momento = datetime.now(ZONA_LIMA)
    elif isinstance(ahora, datetime):
        momento = ahora if ahora.tzinfo is not None else ahora.replace(tzinfo=ZONA_LIMA)
        momento = momento.astimezone(ZONA_LIMA)
    else:
        momento = datetime.fromtimestamp(float(ahora), ZONA_LIMA)
    return momento.strftime("%Y-%m-%d %H:%M") + " (Lima)"


def _costo_texto(cierre) -> str:
    """Formatea `US$X.XXXXXX` si el costo es numerico; si no, `no conocido`."""
    valor = cierre.get("costo_usd")
    if valor is None:
        valor = cierre.get("totalCost")
    if isinstance(valor, bool) or valor is None:
        return "no conocido"
    try:
        return f"US${float(valor):.6f}"
    except (TypeError, ValueError):
        return "no conocido"


def formatear_aviso_procedencia(cierre, ahora=None) -> str:
    """Aviso corto para Telegram ante `procedencia_rechazada` (sin secretos ni genealogia).

    Solo incluye metadatos operativos: rol, veredicto, modelo declarado, modelo real (con
    provider si existe), costo si se conoce, clave corta del despacho y hora de Lima. Jamas
    incluye la tarea ni la respuesta del hijo.
    """
    datos = cierre or {}
    rol = html.escape(str(datos.get("agent_id") or "desconocido"), quote=False)
    veredicto = html.escape(str(datos.get("procedencia") or "MISMATCH"), quote=False)
    declarado = html.escape(str(datos.get("modelo_declarado") or "no registrado"), quote=False)
    real = html.escape(str(datos.get("modelo_cline") or "no registrado"), quote=False)
    provider = str(datos.get("provider_cline") or "").strip()
    real_con_prov = f"{real} ({html.escape(provider, quote=False)})" if provider else real
    clave_corta = html.escape(str(datos.get("clave") or "")[:12] or "sin-clave", quote=False)
    return (
        f"ALERTA {veredicto} DE MODELO (procedencia_rechazada)\n"
        f"Rol: {rol}\n"
        f"Declarado: {declarado}\n"
        f"Real: {real_con_prov}\n"
        f"Costo: {_costo_texto(datos)}\n"
        f"Despacho: {clave_corta}\n"
        f"Hora Lima: {_hora_lima(ahora)}"
    )


def notificar_procedencia_rechazada(cierre, enviar_fn=None, ahora=None) -> str:
    """Envia aviso corto por Telegram si hay rechazo de procedencia. Fail-soft.

    Devuelve `"enviado"`, `"fallido"` o `"desactivado"`. Nunca lanza ni tumba el cierre.
    """
    if not aviso_mismatch_habilitado():
        return "desactivado"
    datos = cierre or {}
    rol = datos.get("agent_id")
    clave_corta = str(datos.get("clave") or "")[:12]
    try:
        mensaje = formatear_aviso_procedencia(datos, ahora=ahora)
        if enviar_fn is None and not (buzon_telegram.configurado() and buzon_telegram.chat_configurado()):
            logger.warning(
                "Aviso Telegram por procedencia rechazada no enviado: falta configuracion "
                f"(rol={rol}, clave={clave_corta})"
            )
            return "fallido"
        if buzon_telegram.enviar(mensaje, enviar_fn=enviar_fn):
            return "enviado"
        logger.warning(f"Aviso Telegram por procedencia rechazada fallido (rol={rol}, clave={clave_corta})")
        return "fallido"
    except Exception as exc:  # noqa: BLE001 - fail-soft: un fallo de aviso nunca tumba el cierre
        logger.warning(f"Fallo inesperado en aviso Telegram de procedencia ({type(exc).__name__})")
        return "fallido"
