import hashlib
import html
import json
import re
import sqlite3
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import feedparser
from dotenv import load_dotenv
from pydantic import BaseModel, Field

from src.core.event_bus import bus
from src.core.guardrails_llm import llamar_bionic_seguro
from src.systems.radar.esquema import asegurar_columnas

load_dotenv()

RADAR_DIR = Path(__file__).resolve().parent
ROOT = RADAR_DIR.parents[2]  # raiz del repo (este archivo vive en src/systems/radar/)
DB_PATH = ROOT / "shared" / "db" / "ecosistema.db"
SKILL_PATH = RADAR_DIR / "SKILL_evaluar_herramienta_ia.md"
RSS_CONFIG = RADAR_DIR / "fuentes_rss.json"

# Load sources from JSON
def get_rss_sources() -> list[str]:
    with open(RSS_CONFIG, "r", encoding="utf-8") as f:
        return json.load(f).get("rss_feeds", [])

class VeredictoRadar(BaseModel):
    capa: str = Field(pattern="^(MODELO|AGENTE|ORQUESTADOR|OTRO)$")
    relevante: bool
    razon_corta: str

def cargar_skill() -> str:
    return SKILL_PATH.read_text(encoding="utf-8")

MAX_CHARS_RESUMEN = 1500  # ~400 tokens: suficiente para juzgar y barato en el analista


def limpiar_resumen(texto: str, maximo: int = MAX_CHARS_RESUMEN) -> str:
    """HTML del feed -> texto plano, espacios colapsados y recortado a `maximo` caracteres."""
    sin_etiquetas = re.sub(r"<[^>]+>", " ", texto)
    plano = re.sub(r"\s+", " ", html.unescape(sin_etiquetas)).strip()
    return plano[:maximo]


def _resumen_de_entrada(entrada) -> str:
    """Contenido que trae el feed (summary o content). Cadena vacia si no hay: nunca inventar."""
    crudo = getattr(entrada, "summary", "")
    if not isinstance(crudo, str) or not crudo.strip():
        contenido = getattr(entrada, "content", None)
        crudo = ""
        if isinstance(contenido, list) and contenido:
            valor = contenido[0].get("value", "") if hasattr(contenido[0], "get") else ""
            crudo = valor if isinstance(valor, str) else ""
    return limpiar_resumen(crudo) if crudo else ""


def obtener_noticias_rss(url_feed: str, limite: int = 3) -> list[dict]:
    feed = feedparser.parse(url_feed)
    entries = []
    # No filtering by keyword anymore, we trust the feeds provided
    for e in feed.entries[:limite]:
        entries.append({"titulo": e.title, "url": e.link, "resumen": _resumen_de_entrada(e)})
    return entries

MAX_ITEMS_POR_CORRIDA = 8

def evaluar_con_bionic(skill_md: str, titulo: str, resumen: str = "") -> VeredictoRadar:
    messages = [
        {"role": "system", "content": f"Sigue estrictamente este skill:\n{skill_md}"},
        {"role": "user", "content": (
            f"Evalúa este lanzamiento técnico: {titulo}.\n"
            f"Resumen del feed: {resumen or '(el feed no trajo resumen)'}\n"
            "Es relevante en el contexto de herramientas tipo Cline, Cline Desktop, OpenCode o alternativas similares?"
        )}
    ]
    resp = llamar_bionic_seguro(messages, model="qwen2.5-coder-7b-instruct", timeout=60)
    return VeredictoRadar.model_validate_json(resp["content"])

def run_curator():
    main()
    bus.publish("CURACION_FINALIZADA", {"status": "success"})

def main() -> None:
    skill_md = cargar_skill()
    ahora_lima = datetime.now(ZoneInfo("America/Lima")).isoformat(timespec="seconds")
    rss_sources = get_rss_sources()

    processed_count = 0
    with sqlite3.connect(DB_PATH) as conn:
        asegurar_columnas(conn)
        for feed_url in rss_sources:
            try:
                noticias = obtener_noticias_rss(feed_url, limite=3)
                for item in noticias:
                    if processed_count >= MAX_ITEMS_POR_CORRIDA:
                        break
                    
                    url_hash = hashlib.sha256(item["url"].encode()).hexdigest()
                    ya_existe = conn.execute("SELECT 1 FROM radar_vistos WHERE url_hash = ?", (url_hash,)).fetchone()
                    if ya_existe:
                        continue

                    veredicto = evaluar_con_bionic(skill_md, item["titulo"], item.get("resumen", ""))
                    if veredicto.relevante:
                        conn.execute(
                            "INSERT INTO radar_vistos (url_hash, url, titulo, relevante, fecha_proceso, resumen) VALUES (?, ?, ?, ?, ?, ?)",
                            (url_hash, item["url"], item["titulo"], int(veredicto.relevante), ahora_lima, item.get("resumen", ""))
                        )
                        conn.execute(
                            "INSERT INTO finops_log (timestamp_lima, sistema, agente, modelo, tokens_in, tokens_out, costo_usd) VALUES (?, ?, ?, ?, ?, ?, ?)",
                            (ahora_lima, "sys3_radar_ia", "curador_bionic", "qwen2.5-coder-7b-instruct", 0, 0, 0.0)
                        )
                        print(f"[RELEVANTE] {item['titulo']}")
                        processed_count += 1
            except Exception as e:  # noqa: BLE001 - aísla el fallo por feed; el resto continúa
                print(f"Error procesando {feed_url}: {e}")
            
            if processed_count >= MAX_ITEMS_POR_CORRIDA:
                break

if __name__ == "__main__":
    main()
