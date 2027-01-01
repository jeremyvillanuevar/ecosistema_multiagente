import html
import os
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path

import requests
from dotenv import load_dotenv

from src.core.tiempo_lima import ZONA_LIMA, mes_lima, registrar_funciones_sqlite
from src.systems.radar.esquema import asegurar_columnas

load_dotenv()

ROOT = Path(__file__).resolve().parents[3]  # raiz del repo (src/systems/radar/)
DB_PATH = ROOT / "shared" / "db" / "ecosistema.db"

MAX_TITULOS_POR_MENSAJE = 20  # limite practico de Telegram: avisos cortos y legibles

def _extraer_message_id(response) -> int | None:
    """Extrae `result.message_id` de una respuesta de la Bot API (None si no esta disponible)."""
    json_fn = getattr(response, "json", None)
    if not callable(json_fn):
        return None
    try:
        datos = json_fn()
    except (ValueError, TypeError, AttributeError):
        return None
    if not isinstance(datos, dict):
        return None
    resultado = datos.get("result")
    if not isinstance(resultado, dict):
        return None
    msg_id = resultado.get("message_id")
    if msg_id is None or isinstance(msg_id, bool):
        return None
    try:
        return int(msg_id)
    except (TypeError, ValueError):
        return None


def enviar_mensaje_telegram_con_id(
    mensaje: str,
    parse_mode: str | None = "HTML",
    respaldo_texto: str | None = None,
    reply_to_message_id: int | None = None,
) -> tuple[bool, int | None]:
    """Envia un mensaje por Telegram y devuelve `(ok, message_id)`.

    Si Telegram responde HTTP 400 y se envio con `parse_mode="HTML"`, reintenta UNA sola vez en
    texto plano (sin `parse_mode`), usando `respaldo_texto` o `html_a_texto_plano(mensaje)`.
    Si `reply_to_message_id` se indica, se envia como respuesta a ese mensaje.
    Nunca se imprime el token, la URL ni el cuerpo del mensaje.
    """
    token = os.getenv("TELEGRAM_BOT_TOKEN")
    chat_id = os.getenv("TELEGRAM_CHAT_ID")

    if not token or not chat_id:
        print("Aviso: TELEGRAM_BOT_TOKEN o TELEGRAM_CHAT_ID faltan en .env. Saltando notificación.")
        return (False, None)

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = {"chat_id": chat_id, "text": mensaje}
    if parse_mode:
        payload["parse_mode"] = parse_mode
    if reply_to_message_id is not None:
        payload["reply_to_message_id"] = int(reply_to_message_id)

    try:
        response = requests.post(url, json=payload)
        response.raise_for_status()
        return (True, _extraer_message_id(response))
    except requests.exceptions.HTTPError as e:
        status = getattr(getattr(e, "response", None), "status_code", None)
        print(f"Error HTTP en Telegram: {status}")
        if status == 400 and (parse_mode or "").upper() == "HTML":
            if respaldo_texto is None:
                from src.core.formato_telegram import html_a_texto_plano

                texto_plano = html_a_texto_plano(mensaje)
            else:
                texto_plano = respaldo_texto
            payload_reintento = {"chat_id": chat_id, "text": texto_plano}
            if reply_to_message_id is not None:
                payload_reintento["reply_to_message_id"] = int(reply_to_message_id)
            try:
                reintento = requests.post(url, json=payload_reintento)
                reintento.raise_for_status()
                return (True, _extraer_message_id(reintento))
            except requests.exceptions.HTTPError as e2:
                status2 = getattr(getattr(e2, "response", None), "status_code", None)
                print(f"Error HTTP en Telegram: {status2}")
                return (False, None)
            except Exception:  # noqa: BLE001 - notificación best-effort: no debe abortar el pipeline
                print("Error genérico al enviar notificación a Telegram.")
                return (False, None)
        return (False, None)
    except Exception:  # noqa: BLE001 - notificación best-effort: no debe abortar el pipeline
        print("Error genérico al enviar notificación a Telegram.")
        return (False, None)


def enviar_mensaje_telegram(
    mensaje: str,
    parse_mode: str | None = "HTML",
    respaldo_texto: str | None = None,
    reply_to_message_id: int | None = None,
) -> bool:
    """True solo si Telegram acepto el mensaje; False si falta config, hay error HTTP o excepcion.

    Envoltorio retrocompatible de `enviar_mensaje_telegram_con_id`.
    """
    ok, _msg_id = enviar_mensaje_telegram_con_id(
        mensaje,
        parse_mode=parse_mode,
        respaldo_texto=respaldo_texto,
        reply_to_message_id=reply_to_message_id,
    )
    return ok

def verificar_finops(ahora: datetime | None = None):
    alert_threshold = float(os.getenv("FINOPS_ALERT_USD", "7.0"))
    mes_actual = mes_lima(ahora)

    with closing(sqlite3.connect(DB_PATH)) as conn:
        registrar_funciones_sqlite(conn)
        cursor = conn.cursor()
        cursor.execute(
            "SELECT COALESCE(SUM(costo_usd), 0) FROM finops_log "
            "WHERE mes_finops_lima(timestamp_lima, sistema, agente) = ?",
            (mes_actual,),
        )
        total = cursor.fetchone()[0] or 0.0

    if total > alert_threshold:
        enviar_mensaje_telegram(
            f"⚠️ <b>ALERTA FINOPS</b>: Costo mensual de ${total:.2f} supera el límite de ${alert_threshold:.2f}"
        )

def notificar_nuevos_reportes() -> int:
    """Avisa por Telegram los relevantes pendientes (notificado IS NULL) y devuelve cuantos aviso.

    Marca `notificado` SOLO de los lotes que Telegram acepto: si un envio falla, esos titulos
    siguen pendientes y se reintentan en la proxima corrida.
    """
    with sqlite3.connect(DB_PATH) as conn:
        asegurar_columnas(conn)  # la columna `notificado` puede faltar en bases antiguas
        cursor = conn.cursor()
        cursor.execute(
            "SELECT url_hash, titulo FROM radar_vistos WHERE relevante = 1 AND notificado IS NULL "
            "ORDER BY rowid"
        )
        pendientes = cursor.fetchall()

        if not pendientes:
            return 0

        lotes = [
            pendientes[i:i + MAX_TITULOS_POR_MENSAJE]
            for i in range(0, len(pendientes), MAX_TITULOS_POR_MENSAJE)
        ]
        avisados = 0
        for numero, lote in enumerate(lotes, start=1):
            encabezado = "🚀 <b>Radar de IA: Reportes nuevos hoy:</b>"
            if len(lotes) > 1:
                encabezado = f"🚀 <b>Radar de IA: Reportes nuevos hoy ({numero}/{len(lotes)}):</b>"
            lista_reportes = "\n".join([f"- {html.escape(str(titulo))}" for _url_hash, titulo in lote])

            if not enviar_mensaje_telegram(f"{encabezado}\n{lista_reportes}"):
                # Sin confirmacion de Telegram no se marca nada y no se siguen gastando envios.
                break

            marca = datetime.now(ZONA_LIMA).isoformat(timespec="seconds")
            for url_hash, _titulo in lote:
                cursor.execute(
                    "UPDATE radar_vistos SET notificado = ? WHERE url_hash = ?", (marca, url_hash)
                )
            conn.commit()
            avisados += len(lote)

        return avisados

def run_notificador(_=None):
    main()

def main():
    notificar_nuevos_reportes()
    verificar_finops()

if __name__ == "__main__":
    main()
