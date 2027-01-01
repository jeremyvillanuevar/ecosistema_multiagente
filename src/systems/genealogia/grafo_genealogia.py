"""Circuito de pensamiento de Genealogia (StateGraph de LangGraph).

INICIO (START) -> admision -> transcripcion -> {rama_paterna, rama_materna} -> auditor -> aprobacion -> FIN (END)

Alcance ("hasta donde puede revisar") de cada nodo, segun los campos del State que lee:
- admision:      lee input_file; escribe sha256, categoria, raw_text.
- transcripcion: lee categoria/input_file; escribe raw_text, llm_request_id.
                 (interrupt HITL si la categoria es MANUSCRITO).
- rama_paterna:  lee raw_text (STUB: aun NO revisa datos; devuelve propuestas=[]).
- rama_materna:  lee raw_text (STUB: aun NO revisa datos; devuelve propuestas=[]).
- auditor:       lee SOLO propuestas; valida que ninguna propuesta IA tenga QUAY 3.
- aprobacion:    HITL (interrupt final); requiere reanudacion humana explicita.

Patron de auditoria: Maker-Checker (four-eyes) + Human-in-the-Loop (HITL).
Diagrama y detalle: docs/ARQUITECTURA_GRAFO.md
"""


import hashlib
import operator
import os
import sqlite3
from pathlib import Path
from typing import Annotated, TypedDict

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from src.core.guardrails_llm import llamar_llm_agy_primero
from src.core.init_db import init_db as _init_db
from src.core.tiempo_lima import iso_lima
from src.systems.genealogia.ontologia import CategoriaFuente, PropuestaActa


# Estado del grafo
class State(TypedDict):
    input_file: str
    sha256: str
    categoria: CategoriaFuente
    raw_text: str
    llm_request_id: str
    propuestas: Annotated[list[PropuestaActa], operator.add]
    aprobado: bool
    logs: Annotated[list[str], operator.add]

# Inicialización del Checkpoint
# Rutas ancladas a la raiz del repo: no dependen del CWD del proceso (misma clase de
# bug que el circuito de localizacion del GEDCOM).
_RAIZ_REPO = Path(__file__).resolve().parents[3]
# El override por entorno (ECOSISTEMA_DB_CHECKPOINTS) es SOLO para pruebas: la conexion del
# checkpointer es de modulo y se abre al importar, por lo que la ruta se resuelve aqui.
# En produccion no se define la variable y se usa la base real del ecosistema.
checkpoint_path = os.environ.get("ECOSISTEMA_DB_CHECKPOINTS") or str(
    _RAIZ_REPO / "shared" / "db" / "genealogia_checkpoints.db"
)
os.makedirs(os.path.dirname(checkpoint_path), exist_ok=True)
conn = sqlite3.connect(checkpoint_path, check_same_thread=False)
memory = SqliteSaver(conn)

# Base FinOps por DEFECTO (la real del ecosistema). `ruta_db_finops()` puede sobreescribirla
# con ECOSISTEMA_DB_FINOPS (pruebas); el comportamiento en corridas reales no cambia.
DB_FINOPS = str(_RAIZ_REPO / "shared" / "db" / "ecosistema.db")

# Rutas cuya base FinOps ya tiene el esquema creado. Antes era un booleano global: con una base
# temporal distinta por prueba, el segundo registro se saltaba la creacion del esquema y el
# INSERT fallaba con "no such table: finops_log".
_dbs_listas: set = set()


def ruta_db_finops() -> Path:
    """Ruta de la base FinOps: `ECOSISTEMA_DB_FINOPS` si esta definida; si no, `DB_FINOPS`.

    Se lee en CADA llamada (no al importar): asi `monkeypatch.setenv` funciona en las pruebas.
    """
    return Path(os.environ.get("ECOSISTEMA_DB_FINOPS") or DB_FINOPS)


def _asegurar_esquema_finops(ruta):
    """Garantiza el esquema FinOps de `ruta` antes de registrar (SSOT: src/core/init_db.py).

    Evita el fallo 'no such table: finops_log' cuando el grafo corre sin que
    alguien haya ejecutado init_db() manualmente.
    """
    destino = Path(ruta)
    if destino in _dbs_listas:
        return
    _init_db(destino)
    _dbs_listas.add(destino)


def registrar_costo(sistema: str, agente: str, modelo: str, tokens_in: int, tokens_out: int, costo: float):
    """Inserta una fila de costo en la base FinOps resuelta por `ruta_db_finops()`.

    La firma y el SQL no cambian; lo unico que cambia es que la ruta ya no es una constante:
    las pruebas apuntan a una base temporal y la base REAL deja de recibir filas falsas.
    """
    ruta = ruta_db_finops()
    _asegurar_esquema_finops(ruta)
    with sqlite3.connect(ruta) as conn:
        conn.execute(
            "INSERT INTO finops_log (timestamp_lima, sistema, agente, modelo, tokens_in, tokens_out, costo_usd) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (iso_lima(), sistema, agente, modelo, tokens_in, tokens_out, costo)
        )

def admision(state: State):
    file_path = state["input_file"]
    content = Path(file_path).read_text(encoding="utf-8")
    sha256 = hashlib.sha256(content.encode("utf-8")).hexdigest()
    
    # Determinamos la categoría basada en el nombre del archivo
    if "impreso" in file_path:
        categoria = CategoriaFuente.IMPRESO
    elif "manuscrito" in file_path:
        categoria = CategoriaFuente.MANUSCRITO
    else:
        categoria = CategoriaFuente.TRADICION_ORAL
        
    return {"sha256": sha256, "categoria": categoria, "raw_text": content}

def transcripcion(state: State):
    if state["categoria"] == CategoriaFuente.MANUSCRITO:
        resultado = interrupt({"msg": "Archivo manuscrito, requiere revisión."})
        # Mock de OpenRouter tras reanudar
        registrar_costo("Genealogia", "AgenteTranscriptor", "openrouter-gpt-4o", 500, 100, 0.05)
        return {"raw_text": resultado}
    
    # Llamada agy primero (solo lectura) con respaldo OpenRouter via guardrail.
    # Privacidad estricta: enviar solo el nombre del archivo, nunca rutas locales completas
    # ni metadatos personales, y nunca escribir prompts o transcripciones en logs.
    nombre_archivo = Path(state["input_file"]).name
    messages = [{"role": "user", "content": f"Transcribe este archivo: {nombre_archivo}"}]
    resultado = llamar_llm_agy_primero(
        messages=messages,
        timeout=60,
        permitir_respaldo_openrouter=True,
    )

    raw_text = resultado["content"]
    llm_request_id = resultado.get("request_id") or ""

    return {"raw_text": raw_text, "llm_request_id": llm_request_id}

def rama_paterna(state: State):
    return {"propuestas": []}

def rama_materna(state: State):
    return {"propuestas": []}

def auditor_homonimos(state: State):
    propuestas = state.get("propuestas", [])
    if not propuestas:
        return {"logs": ["Propuesta ausente, omitiendo auditoría"]}
        
    # Validar que ningún evento tenga QUAY > 2 (o sea, QUAY 3)
    for propuesta in propuestas:
        for evento in propuesta.eventos:
            if evento.quay > 2:
                raise ValueError("IA detectada intentando establecer verdad absoluta (QUAY 3). Bloqueo de seguridad.")
            
    # NO devolver 'propuestas': el canal usa operator.add y reenviar la misma lista
    # la duplicaria en cada pasada (bug de contrato de estado del grafo).
    return {}

def aprobacion_hitl(state: State):
    # Interrupt final
    interrupt("Esperando aprobación final.")
    return {"aprobado": True}

# Grafo
builder = StateGraph(State)
builder.add_node("admision", admision)
builder.add_node("transcripcion", transcripcion)
builder.add_node("rama_paterna", rama_paterna)
builder.add_node("rama_materna", rama_materna)
builder.add_node("auditor", auditor_homonimos)
builder.add_node("aprobacion", aprobacion_hitl)

builder.add_edge(START, "admision")
builder.add_edge("admision", "transcripcion")
builder.add_edge("transcripcion", "rama_paterna")
builder.add_edge("transcripcion", "rama_materna")
builder.add_edge("rama_paterna", "auditor")
builder.add_edge("rama_materna", "auditor")
builder.add_edge("auditor", "aprobacion")
builder.add_edge("aprobacion", END)

graph = builder.compile(checkpointer=memory)


