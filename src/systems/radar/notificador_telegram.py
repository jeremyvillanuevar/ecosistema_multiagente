import os
import sqlite3
from datetime import datetime
from pathlib import Path

import requests
from dotenv import load_dotenv

load_dotenv()

ROOT = Path(__file__).resolve().parents[3]  # raiz del repo (src/systems/radar/)
DB_PATH = ROOT / "shared" / "db" / "ecosistema.db"

def enviar_mensaje_telegram(mensaje: str):
    token = os.getenv("TELEGRAM_BOT_TOKEN")
    chat_id = os.getenv("TELEGRAM_CHAT_ID")
    
    if not token or not chat_id:
        print("Aviso: TELEGRAM_BOT_TOKEN o TELEGRAM_CHAT_ID faltan en .env. Saltando notificación.")
        return

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = {
        "chat_id": chat_id,
        "text": mensaje,
        "parse_mode": "HTML"
    }
    try:
        response = requests.post(url, json=payload)
        response.raise_for_status()
    except requests.exceptions.HTTPError as e:
        print(f"Error HTTP en Telegram: {e.response.status_code}")
    except Exception:  # noqa: BLE001 - notificación best-effort: no debe abortar el pipeline
        print("Error genérico al enviar notificación a Telegram.")

def verificar_finops():
    alert_threshold = float(os.getenv("FINOPS_ALERT_USD", "7.0"))
    
    with sqlite3.connect(DB_PATH) as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT SUM(costo_usd) FROM finops_log WHERE strftime('%Y-%m', timestamp_lima) = strftime('%Y-%m', 'now')")
        total = cursor.fetchone()[0] or 0.0
        
        if total > alert_threshold:
            enviar_mensaje_telegram(f"⚠️ <b>ALERTA FINOPS</b>: Costo mensual de ${total:.2f} supera el límite de ${alert_threshold:.2f}")

def notificar_nuevos_reportes():
    # Asumimos que los reportes nuevos son de hoy
    hoy = datetime.now().strftime("%Y-%m-%d")
    with sqlite3.connect(DB_PATH) as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT titulo FROM radar_vistos WHERE date(fecha_proceso) = ? AND relevante = 1", (hoy,))
        reportes = cursor.fetchall()
        
        if reportes:
            lista_reportes = "\n".join([f"- {r[0]}" for r in reportes])
            msg = f"🚀 <b>Radar de IA: Reportes nuevos hoy:</b>\n{lista_reportes}"
            enviar_mensaje_telegram(msg)

def run_notificador(_=None):
    main()

def main():
    notificar_nuevos_reportes()
    verificar_finops()

if __name__ == "__main__":
    main()
