import hashlib
import operator
import os
import sqlite3
import requests
from typing import Annotated, TypedDict
from datetime import datetime, date
from pathlib import Path

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from src.core.guardrails_llm import llamar_bionic_seguro
from src.systems.genealogia.ontologia import CategoriaFuente, PropuestaActa, Certeza, Persona, FuenteDocumental, EventoGenealogico


# Estado del grafo
class State(TypedDict):
    input_file: str
    sha256: str
    categoria: CategoriaFuente
    raw_text: str
    bionic_request_id: str
    propuestas: Annotated[list[PropuestaActa], operator.add]
    aprobado: bool
    logs: Annotated[list[str], operator.add]

# Inicialización del Checkpoint
# Rutas ancladas a la raiz del repo: no dependen del CWD del proceso (misma clase de
# bug que el circuito de localizacion del GEDCOM).
_RAIZ_REPO = Path(__file__).resolve().parents[3]
checkpoint_path = str(_RAIZ_REPO / "shared" / "db" / "genealogia_checkpoints.db")
os.makedirs(os.path.dirname(checkpoint_path), exist_ok=True)
conn = sqlite3.connect(checkpoint_path, check_same_thread=False)
memory = SqliteSaver(conn)

DB_FINOPS = str(_RAIZ_REPO / "shared" / "db" / "ecosistema.db")

def registrar_costo(sistema: str, agente: str, modelo: str, tokens_in: int, tokens_out: int, costo: float):
    with sqlite3.connect(DB_FINOPS) as conn:
        conn.execute(
            "INSERT INTO finops_log (timestamp_lima, sistema, agente, modelo, tokens_in, tokens_out, costo_usd) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (datetime.now().isoformat(), sistema, agente, modelo, tokens_in, tokens_out, costo)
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
    
    # Llamada a API local (Qwen) mediante guardrail
    messages = [{"role": "user", "content": f"Transcribe este archivo: {state['input_file']}"}]
    resultado = llamar_bionic_seguro(messages=messages, model="qwen2.5-coder-7b-instruct", timeout=60)
    
    raw_text = resultado["content"]
    bionic_request_id = resultado["request_id"]
    
    return {"raw_text": raw_text, "bionic_request_id": bionic_request_id}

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


