import html
import os
import sqlite3
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import requests
from dotenv import load_dotenv

from src.systems.radar.esquema import asegurar_columnas

load_dotenv()

ROOT = Path(__file__).resolve().parents[3]  # raiz del repo (src/systems/radar/)
DB_PATH = ROOT / "shared" / "db" / "ecosistema.db"

ZONA_LIMA = ZoneInfo("America/Lima")
MAX_TITULOS_POR_MENSAJE = 20  # limite practico de Telegram: avisos cortos y legibles

def enviar_mensaje_telegram(
    mensaje: str,
    parse_mode: str | None = "HTML",
    respaldo_texto: str | None = None,
) -> bool:
    """True solo si Telegram acepto el mensaje; False si falta config, hay error HTTP o excepcion.

    Si Telegram responde HTTP 400 y se envio con `parse_mode="HTML"`, reintenta UNA sola vez en
    texto plano (sin `parse_mode`), usando `respaldo_texto` o `html_a_texto_plano(mensaje)`.
    Nunca se imprime el token, la URL ni el cuerpo del mensaje.
    """
    token = os.getenv("TELEGRAM_BOT_TOKEN")
    chat_id = os.getenv("TELEGRAM_CHAT_ID")

    if not token or not chat_id:
        print("Aviso: TELEGRAM_BOT_TOKEN o TELEGRAM_CHAT_ID faltan en .env. Saltando notificación.")
        return False

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = {"chat_id": chat_id, "text": mensaje}
    if parse_mode:
        payload["parse_mode"] = parse_mode

    try:
        response = requests.post(url, json=payload)
        response.raise_for_status()
        return True
    except requests.exceptions.HTTPError as e:
        status = getattr(getattr(e, "response", None), "status_code", None)
        print(f"Error HTTP en Telegram: {status}")
        if status == 400 and (parse_mode or "").upper() == "HTML":
            if respaldo_texto is None:
                from src.core.formato_telegram import html_a_texto_plano

                texto_plano = html_a_texto_plano(mensaje)
            else:
                texto_plano = respaldo_texto
            try:
                reintento = requests.post(url, json={"chat_id": chat_id, "text": texto_plano})
                reintento.raise_for_status()
                return True
            except requests.exceptions.HTTPError as e2:
                status2 = getattr(getattr(e2, "response", None), "status_code", None)
                print(f"Error HTTP en Telegram: {status2}")
                return False
            except Exception:  # noqa: BLE001 - notificación best-effort: no debe abortar el pipeline
                print("Error genérico al enviar notificación a Telegram.")
                return False
        return False
    except Exception:  # noqa: BLE001 - notificación best-effort: no debe abortar el pipeline
        print("Error genérico al enviar notificación a Telegram.")
        return False

def verificar_finops():
    alert_threshold = float(os.getenv("FINOPS_ALERT_USD", "7.0"))
    
    with sqlite3.connect(DB_PATH) as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT SUM(costo_usd) FROM finops_log WHERE strftime('%Y-%m', timestamp_lima) = strftime('%Y-%m', 'now')")
        total = cursor.fetchone()[0] or 0.0
        
        if total > alert_threshold:
            enviar_mensaje_telegram(f"⚠️ <b>ALERTA FINOPS</b>: Costo mensual de ${total:.2f} supera el límite de ${alert_threshold:.2f}")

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
