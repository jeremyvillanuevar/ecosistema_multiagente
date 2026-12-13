import datetime
import logging
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import requests
from dotenv import load_dotenv

from src.core.event_bus import bus

load_dotenv()


# Add project root to sys.path to import drive.shared.modules
sys.path.append(str(Path(__file__).resolve().parents[1]))

def run_analyst(_=None):
    process_radar()
    bus.publish("ANALISIS_FINALIZADO", {"status": "success"})

# Suscripción al evento
bus.subscribe("CURACION_FINALIZADA", run_analyst)

# Configuración básica
ROOT = Path(__file__).resolve().parents[3]  # raiz del repo (src/systems/radar/)
DB_PATH = ROOT / "shared" / "db" / "ecosistema.db"
REPORT_DIR = Path(__file__).resolve().parent / "reportes"
FINOPS_ALERT_USD = 7.00

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

def run_security_audit():
    logger.info("Ejecutando auditoría de seguridad previa...")
    # Use sys.executable to run audit_secrets.py, ensure path is correct
    audit_script_path = Path(__file__).resolve().with_name("audit_secrets.py")
    # Ejecutar desde la raíz del proyecto para que Path(".") detecte bien los archivos
    result = subprocess.run([sys.executable, str(audit_script_path)], capture_output=True, text=True, cwd=ROOT, check=False)
    if result.returncode != 0:
        logger.error(f"Error en auditoría: {result.stderr}")
    else:
        logger.info("Auditoría de seguridad finalizada correctamente.")

def ensure_db_schema(conn):
    cursor = conn.cursor()
    # Check if 'analizado' exists in radar_vistos
    cursor.execute("PRAGMA table_info(radar_vistos)")
    columns = [row[1] for row in cursor.fetchall()]
    if "analizado" not in columns:
        cursor.execute("ALTER TABLE radar_vistos ADD COLUMN analizado INTEGER DEFAULT 0")
        conn.commit()

def get_cost_summary(conn):
    cursor = conn.cursor()
    # Using 'timestamp_lima' as per init_db
    cursor.execute("SELECT SUM(costo_usd) FROM finops_log WHERE date(timestamp_lima) >= date('now', 'start of month')")
    result = cursor.fetchone()[0]
    return result or 0.0

def save_report(slug, content):
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    today = datetime.datetime.now().strftime("%Y-%m-%d")
    filename = REPORT_DIR / f"{today}_{slug}.md"
    with open(filename, "w", encoding="utf-8") as f:
        f.write(content)
    return filename

def process_radar():
    run_security_audit() # Ejecutar auditoría antes de procesar

    if not DB_PATH.exists():
        logger.error(f"DB not found at {DB_PATH}")
        return

    conn = sqlite3.connect(DB_PATH)
    ensure_db_schema(conn)

    cursor = conn.cursor()
    # Updated query to match schema: url_hash as PK, no id
    cursor.execute("SELECT url_hash, titulo FROM radar_vistos WHERE relevante = 1 AND analizado = 0 LIMIT 5")
    rows = cursor.fetchall()

    if not rows:
        print("No hay nuevos items para analizar.")
        conn.close()
        return

    api_key = os.getenv("OPENROUTER_API_KEY")
    if not api_key:
        logger.error("OPENROUTER_API_KEY no encontrada en las variables de entorno.")
        conn.close()
        return

    base_url = os.getenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1")
    model = os.getenv("OPENROUTER_ANALYST_MODEL", "openai/gpt-4o-mini")

    for row in rows:
        url_hash, titulo = row
        
        prompt = f"Analiza esta tecnología: {titulo}. Genera: Qué es, Capa, Encaje en equipo de 32 GB RAM sin GPU, Costo/Licencia, Acción recomendada."
        
        response = requests.post(
            f"{base_url}/chat/completions",
            headers={"Authorization": f"Bearer {api_key}", "HTTP-Referer": "https://ecosistema.local"},
            json={
                "model": model,
                "messages": [{"role": "user", "content": prompt}]
            }
        )
        
        if response.status_code == 200:
            data = response.json()
            content = data['choices'][0]['message']['content']
            usage = data.get('usage', {})
            prompt_tokens = usage.get('prompt_tokens', 0)
            completion_tokens = usage.get('completion_tokens', 0)
            
            est_cost = (prompt_tokens * 0.00000015) + (completion_tokens * 0.0000006) 
            
            save_report(titulo.lower().replace(" ", "_"), content)
            
            cursor.execute("UPDATE radar_vistos SET analizado = 1 WHERE url_hash = ?", (url_hash,))
            # Updated insert to match finops_log schema
            cursor.execute("INSERT INTO finops_log (timestamp_lima, sistema, agente, modelo, tokens_in, tokens_out, costo_usd) VALUES (CURRENT_TIMESTAMP, 'radar', 'analista', ?, ?, ?, ?)", 
                           (model, prompt_tokens, completion_tokens, est_cost))
            conn.commit()
            logger.info(f"Analizado: {titulo}")
        else:
            logger.error(f"Error API: {response.text}")

    total_cost = get_cost_summary(conn)
    if total_cost > FINOPS_ALERT_USD:
        print(f"!!! ALERTA FINOPS: Costo mensual actual ${total_cost:.2f} supera el límite de ${FINOPS_ALERT_USD:.2f} !!!")

    conn.close()

if __name__ == "__main__":
    process_radar()
