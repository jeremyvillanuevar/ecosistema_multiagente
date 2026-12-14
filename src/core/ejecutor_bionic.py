"""Ejecutor: un LLM (DeepSeek directo por defecto; Bionic local opcional) decide la accion, este codigo la valida y la ejecuta."""
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv
from openai import OpenAI
from pydantic import BaseModel, Field, ValidationError

try:
    from src.core.guardrails_llm import exigir_modelo_permitido
except ModuleNotFoundError:  # ejecucion directa (src/core en sys.path)
    from guardrails_llm import exigir_modelo_permitido

# ... (rest of imports)

# Definir ACCIONES_SISTEMA como diccionario de mapeo
ACCIONES_SISTEMA = {
    "pytest_genealogia": [sys.executable, "-m", "pytest", "src/systems/genealogia/"],
    "ruff_genealogia": [sys.executable, "-m", "ruff", "check", "src/systems/genealogia/"],
    "qa_suite": [sys.executable, "-m", "pytest", "src/core/", "src/systems/genealogia/", "src/systems/radar/"],
    "correr_radar": [sys.executable, "src/systems/radar/ejecutar_radar.py"]
}

# ... (rest of file)

# Backend del LLM. SSOT del modelo: asistente-escritorio en src/core/config_roles_modelos.json (paridad en tests).
DEEPSEEK_BASE_URL = "https://api.deepseek.com"
MODELO_DEEPSEEK = "deepseek-flash"

ESCRITORIO = Path(os.path.expanduser("~")) / "Desktop"
SKILL_PATH = Path(__file__).resolve().parents[1] / "skills" / "asistente-escritorio" / "SKILL.md"

HERRAMIENTAS = [{
    "type": "function",
    "function": {
        "name": "crear_archivo",
        "description": "Crea un archivo de texto .txt en el Escritorio",
        "parameters": {
            "type": "object",
            "properties": {
                "nombre": {"type": "string", "description": "Nombre del archivo, ej. hola.txt"},
                "contenido": {"type": "string"},
            },
            "required": ["nombre", "contenido"],
        },
    },
}, {
    "type": "function",
    "function": {
        "name": "ejecutar_comando",
        "description": "Ejecuta un comando de solo lectura en PowerShell (dir, Get-ChildItem, git status...)",
        "parameters": {
            "type": "object",
            "properties": {"comando": {"type": "string"}},
            "required": ["comando"],
        },
    },
}]

# Plantillas FIJAS: el modelo solo elige una CLAVE; el comando real sale de esta tabla y no
# incorpora ningun texto del modelo. Sin argumentos, sin `-Command` libre.
_PS = ["powershell", "-NoProfile", "-NonInteractive", "-Command"]
PLANTILLAS_COMANDO: dict[str, list[str]] = {
    "dir": [*_PS, "Get-ChildItem"],
    "ls": [*_PS, "Get-ChildItem"],
    "get-childitem": [*_PS, "Get-ChildItem"],
    "get-location": [*_PS, "Get-Location"],
    "pwd": [*_PS, "Get-Location"],
    "get-date": [*_PS, "Get-Date"],
    "whoami": ["whoami"],
    "hostname": ["hostname"],
    "git status": ["git", "status"],
    "git log": ["git", "log", "--oneline", "-n", "20"],
}
COMANDOS_PERMITIDOS = frozenset(PLANTILLAS_COMANDO)
# Cualquier metacaracter de shell/PowerShell, salto de linea o separador de argumentos.
CARACTERES_PROHIBIDOS = re.compile(r"[;&|><`$(){}@,\r\n\"']")
TIMEOUT_SEGUNDOS = 30


class Accion(BaseModel):
    accion: Literal["crear_archivo", "ejecutar_comando"]
    nombre: str = Field(default="", max_length=100)
    contenido: str = Field(default="", max_length=10000)
    comando: str = Field(default="", max_length=200)


def extraer_accion(mensaje: dict) -> Accion:
    """Lee la accion desde tool_calls o, si viene vacio, desde el JSON en el texto."""
    llamadas = mensaje.get("tool_calls") or []
    if llamadas:
        datos = json.loads(llamadas[0]["function"]["arguments"])
        return Accion(accion=llamadas[0]["function"]["name"], **datos)
    texto = mensaje.get("content") or ""
    inicio = texto.find("{")
    if inicio == -1:
        raise ValueError(f"El modelo no devolvio ninguna accion. Respuesta cruda: {texto!r}")
    try:
        obj, _ = json.JSONDecoder().raw_decode(texto[inicio:])
    except json.JSONDecodeError as e:
        raise ValueError(f"JSON invalido ({e}). Respuesta cruda: {texto!r}") from e
    args = obj.get("arguments", obj)
    return Accion(
        accion=obj.get("name", obj.get("accion", "")),
        nombre=args.get("nombre", args.get("ruta", "")),
        contenido=args.get("contenido", ""),
        comando=args.get("comando", ""),
    )


def validar_comando(comando: str) -> list[str]:
    """Devuelve el argv FIJO de la plantilla si `comando` es exactamente uno permitido.

    No admite argumentos: `dir -Recurse`, `git status --short` o `dir (Get-Date)` se rechazan.
    """
    if CARACTERES_PROHIBIDOS.search(comando):
        raise ValueError(f"Caracteres no permitidos en el comando: {comando!r}")
    clave = " ".join(comando.lower().split())
    if not clave:
        raise ValueError("Comando vacio")
    plantilla = PLANTILLAS_COMANDO.get(clave)
    if plantilla is None:
        raise ValueError(f"Comando no permitido: {comando!r}")
    return list(plantilla)


def ejecutar_comando(comando: str, cwd: Path | None = None) -> str:
    argv = validar_comando(comando)
    r = subprocess.run(
        argv, capture_output=True, text=True, timeout=TIMEOUT_SEGUNDOS, cwd=cwd, check=False,
    )
    return (r.stdout + r.stderr).strip()


def ejecutar(accion: Accion, destino: Path = ESCRITORIO) -> Path | str:
    """Ignora cualquier ruta del modelo: solo usa el nombre y guarda en la carpeta autorizada."""
    if accion.accion == "ejecutar_comando":
        return ejecutar_comando(accion.comando)
    nombre = Path(accion.nombre.replace("\\", "/")).name
    if not nombre.lower().endswith(".txt"):
        raise ValueError(f"Solo se permiten archivos .txt: {nombre}")
    ruta = destino / nombre
    if ruta.exists():
        raise FileExistsError(f"Ya existe, no se sobrescribe: {ruta}")
    ruta.write_text(accion.contenido, encoding="utf-8")
    return ruta


def cargar_skill() -> str:
    return SKILL_PATH.read_text(encoding="utf-8")


def crear_cliente(backend: str | None = None) -> tuple[OpenAI, str, dict | None]:
    """Devuelve (cliente, modelo, extra_body) segun EJECUTOR_BACKEND: "deepseek" (defecto) | "bionic"."""
    backend = (backend or os.getenv("EJECUTOR_BACKEND", "deepseek")).strip().lower()
    if backend == "bionic":
        modelo = os.getenv("BIONIC_MODEL", "gemma-4-e2b")
        # Allowlist fail-closed ANTES de construir el cliente (el default local esta permitido).
        exigir_modelo_permitido(modelo)
        cliente = OpenAI(
            base_url=os.getenv("BIONIC_BASE_URL", "http://localhost:1235/v1"),
            api_key=os.getenv("BIONIC_API_KEY", "lm-studio"),
        )
        return cliente, modelo, None
    if backend == "deepseek":
        clave = os.getenv("DEEPSEEK_API_KEY")
        if not clave:
            raise ValueError("DEEPSEEK_API_KEY no definida (.env). No la pegues en ningun archivo versionado.")
        modelo = os.getenv("EJECUTOR_MODEL", MODELO_DEEPSEEK)
        # Allowlist fail-closed ANTES de construir el cliente (EJECUTOR_MODEL libre se rechaza).
        exigir_modelo_permitido(modelo)
        cliente = OpenAI(base_url=os.getenv("DEEPSEEK_BASE_URL", DEEPSEEK_BASE_URL), api_key=clave)
        # Tarea JSON corta y determinista: sin razonamiento (el thinking viene activo por defecto).
        return cliente, modelo, {"thinking": {"type": "disabled"}}
    raise ValueError(f"EJECUTOR_BACKEND desconocido: {backend!r} (use 'deepseek' o 'bionic')")


def pedir_accion(client: OpenAI, tarea: str, model: str | None = None, extra_body: dict | None = None) -> Accion:
    contexto = f"Contexto: Escritorio del usuario = {ESCRITORIO}. Carpeta actual = {Path.cwd()}."
    resp = client.chat.completions.create(
        model=model or os.getenv("BIONIC_MODEL", "gemma-4-e2b"),
        extra_body=extra_body,
        temperature=0,
        messages=[
            {"role": "system", "content": f"Sigue estrictamente este skill:\n{cargar_skill()}\n{contexto}"},
            {"role": "user", "content": tarea},
        ],
        tools=HERRAMIENTAS,
    )
    return extraer_accion(resp.choices[0].message.model_dump())


def main() -> None:
    tarea = " ".join(sys.argv[1:]) or "Crea hola_bionic.txt con un saludo corto"
    load_dotenv()
    try:
        client, modelo, extra_body = crear_cliente()
        accion = pedir_accion(client, tarea, modelo, extra_body)
        print(f"El modelo ({modelo}) decidio: {accion}")
        print(f"Resultado: {ejecutar(accion)}")
    except (ValidationError, ValueError, FileExistsError, json.JSONDecodeError, subprocess.TimeoutExpired) as e:
        print(f"Rechazado: {e}")


if __name__ == "__main__":
    main()


