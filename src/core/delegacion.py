from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from src.core import presupuesto
from src.core.auditoria import log_execution
from src.core.consola import habilitar_utf8
from src.core.gate_modelos import (
    extraer_modelo_agent_event,
    extraer_modelo_run_result,
    procedencia_por_corte,
    registrar_procedencia,
    verificar_procedencia,
    verificar_procedencia_evento,
)
from src.core.logging_config import get_logger

logger = get_logger("Delegacion")

# Raiz del proyecto (delegacion.py esta en src/core/)
_ROOT = Path(__file__).resolve().parents[2]
# Registro de modelos por rol (espejo de la seccion "MODELO REQUERIDO" de cada SKILL.md)
_CONFIG_ROLES = Path(__file__).resolve().parent / "config_roles_modelos.json"
# Roles definitivos (claves = SSOT) + skills de .cline/skills/ por rol y alias de ids legados.
# Archivo NO sellado; el SSOT sigue siendo config_roles_modelos.json.
_ROLES_OPERATIVOS = Path(__file__).resolve().parent / "roles_operativos.json"
# Directorio de skills (system prompt de cada rol)
_SKILLS_DIR = _ROOT / "src" / "skills"

# --- Cortacircuito de delegacion (anti-"tormenta de spawns") ---
# El orquestador raiz despacha en profundidad 0; el hijo recibe la profundidad
# incrementada en su entorno. Si un agente intenta despachar mas alla de
# MAX_DEPTH, se BLOQUEA (fail-closed): el arbol de despacho no crece sin cota.
_ENV_PROFUNDIDAD = "ECOSISTEMA_DELEGATION_DEPTH"
MAX_DEPTH = 1

# Directiva inyectada SIEMPRE en el system prompt del hijo: lo convierte en hoja
# TERMINAL del arbol de despacho (no re-delega), neutralizando la regla de
# enrutamiento de `.clinerules` que solo aplica al orquestador de nivel raiz.
_GUARDRAIL_TERMINAL = (
    "\n\n## CORTACIRCUITO DE DELEGACION (inyectado por el orquestador)\n"
    "- Eres un agente TERMINAL (hoja del arbol de despacho). TIENES PROHIBIDO delegar "
    "a otros roles.\n"
    "- IGNORA cualquier regla de enrutamiento de `.clinerules` que te ordene delegar: "
    "esa regla aplica SOLO al orquestador de nivel raiz.\n"
    "- Ejecuta tu tarea directamente y termina.\n"
    "- Trabaja siempre dentro del directorio de trabajo indicado en la tarea; no hagas cd "
    "a otra carpeta ni inventes rutas absolutas.\n"
)


class DelegacionBloqueadaError(RuntimeError):
    """Cortacircuito de delegacion: re-entrada por encima de MAX_DEPTH (fail-closed)."""


def profundidad_actual() -> int:
    """Profundidad de anidamiento actual (env ECOSISTEMA_DELEGATION_DEPTH)."""
    try:
        return int(os.environ.get(_ENV_PROFUNDIDAD, "0"))
    except ValueError:
        return 0


def entorno_hijo(profundidad: int | None = None) -> dict:
    """Entorno para el hijo con la profundidad incrementada (cortacircuito).

    Fuerza E/S UTF-8 en el hijo (`PYTHONUTF8`/`PYTHONIOENCODING`): el hijo y sus nietos no
    deben repetir el `UnicodeEncodeError` cp1252 de Windows.
    """
    base = profundidad_actual() if profundidad is None else profundidad
    return {
        **os.environ,
        _ENV_PROFUNDIDAD: str(base + 1),
        "PYTHONUTF8": "1",
        "PYTHONIOENCODING": "utf-8",
    }


# --- Idempotencia de despacho (anti-duplicados) ---
# Misma consulta al mismo rol dentro de la ventana TTL no se vuelve a despachar.
# El cortacircuito limita la PROFUNDIDAD; esto limita los DUPLICADOS del nivel raiz.
# Ledger append-only (jsonl) en logs/.
_ENV_LEDGER = "ECOSISTEMA_DELEGATION_LEDGER"
_LEDGER_DEFAULT = _ROOT / "logs" / "delegacion_idempotencia.jsonl"
IDEMPOTENCIA_TTL_SEGUNDOS = 300
# Ventana corta de "en vuelo": un despacho lanzado en segundo plano (estado="lanzado")
# bloquea duplicados solo mientras corre. Asi un despacho INTERRUMPIDO no envenena el
# ledger 300s (fallo observado: "timeout del shell + despacho omitido").
IDEMPOTENCIA_EN_VUELO_SEGUNDOS = 90

# Estados de cierre que cuentan como despacho COMPLETADO (y por tanto anotado en el ledger):
# procedencia verificada (MATCH) o exito sin fuente de modelo (UNKNOWN -> no verificado).
ESTADOS_COMPLETADOS = ("completado", "completado_no_verificado")

# Estados que se anotan en el ledger pero NO bloquean la idempotencia: un rechazo de procedencia
# NO es un exito (no se marca completado), pero tampoco debe impedir reintentar el despacho de
# inmediato: la linea queda como rastro de auditoria y el reintento vuelve a lanzarse.
ESTADOS_NO_BLOQUEANTES = ("procedencia_rechazada",)

# Codigo de salida propio del rechazo de procedencia (H-7): es un FALLO DURO, no un aviso.
# 3 = despacho omitido por idempotencia, 4 = bloqueado por presupuesto, 5 = procedencia rechazada.
RC_PROCEDENCIA_RECHAZADA = 5

# Directorio de salida de despachos en segundo plano (override por env para tests).
_ENV_LOGS_DIR = "ECOSISTEMA_DELEGATION_LOGS_DIR"


def ruta_logs_delegacion() -> Path:
    """Directorio donde el modo detach deja la salida del hijo (override por env)."""
    return Path(os.environ.get(_ENV_LOGS_DIR, str(_ROOT / "logs")))


def ruta_alertas() -> Path:
    """Archivo de alertas LOCALES de despachos (`alertas_despachos.jsonl`).

    Vive en el mismo directorio que las salidas de los despachos, asi que el override
    `ECOSISTEMA_DELEGATION_LOGS_DIR` que ya usan las pruebas lo mantiene hermetico.
    """
    return ruta_logs_delegacion() / "alertas_despachos.jsonl"


def ruta_ledger() -> Path:
    """Ruta del ledger de idempotencia (override por env para tests/entornos)."""
    return Path(os.environ.get(_ENV_LEDGER, str(_LEDGER_DEFAULT)))


def clave_idempotencia(agent_id: str, task: str) -> str:
    """Clave estable de despacho: misma (rol, tarea) => misma clave."""
    return hashlib.sha256(f"{agent_id}\x00{task}".encode()).hexdigest()


def despacho_reciente(clave: str, panel: Path, ahora: float | None = None) -> bool:
    """True si `clave` ya se COMPLETO (o esta en vuelo) dentro de su ventana.

    Un despacho solo bloquea a los duplicados cuando consta COMPLETADO (TTL normal).
    Un despacho en vuelo (estado="lanzado", p.ej. un hijo en segundo plano) bloquea
    solo durante la ventana corta de re-entrada. Asi un despacho INTERRUMPIDO no
    envenena el ledger: permite reintentar (corrige "timeout + despacho omitido").

    Manda el ULTIMO registro de la clave (el estado VIGENTE): sin eso, la linea "lanzado"
    del lanzamiento original seguiria bloqueando 90 s aunque despues se hubiera anotado un
    rechazo, y el reintento inmediato que exige H-7 quedaria frenado.
    Los estados de `ESTADOS_NO_BLOQUEANTES` (procedencia rechazada) se anotan pero NO
    bloquean: no son un exito, solo un rastro para la auditoria.
    """
    if not panel.exists():
        return False
    ahora = time.time() if ahora is None else ahora
    ultimo = None
    try:
        with open(panel, encoding="utf-8") as f:
            for linea in f:
                try:
                    registro = json.loads(linea)
                except json.JSONDecodeError:
                    continue
                if registro.get("clave") == clave:
                    ultimo = registro
    except OSError:
        return False
    if ultimo is None or ultimo.get("estado") in ESTADOS_NO_BLOQUEANTES:
        return False
    try:
        edad = ahora - float(ultimo.get("ts", 0))
    except (TypeError, ValueError):
        return False
    if ultimo.get("estado") == "lanzado":
        return edad < IDEMPOTENCIA_EN_VUELO_SEGUNDOS
    return edad < IDEMPOTENCIA_TTL_SEGUNDOS


def anotar_despacho(
    clave: str, panel: Path, ahora: float | None = None, estado: str = "completado", extra: dict | None = None
) -> None:
    """Registra la clave en el ledger append-only (con su estado).

    estado="completado": despacho que termino con exito (bloquea duplicados por TTL).
    estado="lanzado": despacho en segundo plano aun en vuelo (bloqueo corto).
    `extra`: campos adicionales (p.ej. metricas de uso/costo y procedencia al cerrar un despacho).
    """
    ahora = time.time() if ahora is None else ahora
    panel.parent.mkdir(parents=True, exist_ok=True)
    registro = {"clave": clave, "ts": ahora, "estado": estado}
    if extra:
        registro.update({k: v for k, v in extra.items() if k not in registro})
    with open(panel, "a", encoding="utf-8") as f:
        f.write(json.dumps(registro, ensure_ascii=False) + "\n")


def registrar_alerta_procedencia(cierre) -> Path | None:
    """Deja UNA linea de alerta LOCAL por cada procedencia rechazada (H-7).

    Antes, un MISMATCH solo producia un `logger.error`: el hijo ya habia gastado tokens y
    escrito archivos y nadie se enteraba. La alerta es **local** (un JSONL append en
    `ruta_alertas()`): nada de red, Telegram ni correo.

    Nunca tumba el cierre: si la escritura falla (permisos, ruta imposible, disco lleno),
    se avisa con `logger.warning` y se devuelve `None`.
    """
    ruta = None
    try:
        ruta = ruta_alertas()
        ruta.parent.mkdir(parents=True, exist_ok=True)
        cierre = cierre or {}
        registro = {
            "ts": time.time(),
            "tipo": "procedencia_rechazada",
            "estado": cierre.get("estado"),
            "agent_id": cierre.get("agent_id"),
            "clave": cierre.get("clave"),
            "procedencia": cierre.get("procedencia"),
            "modelo_declarado": cierre.get("modelo_declarado"),
            "modelo_cline": cierre.get("modelo_cline"),
            "provider_cline": cierre.get("provider_cline"),
            "costo_usd": cierre.get("costo_usd", cierre.get("totalCost")),
            "verificado": False,
        }
        with open(ruta, "a", encoding="utf-8") as f:
            f.write(json.dumps(registro, ensure_ascii=False) + "\n")
        return ruta
    except OSError as exc:
        logger.warning(f"No se pudo registrar la alerta de procedencia en {ruta}: {exc}")
        return None


def _ruta_cline_cli():
    """Localiza cline-cli.exe sin hardcodear el usuario ni la ruta absoluta.

    Orden: 1) LOCALAPPDATA\\Cline\\cline-cli.exe  2) PATH.
    """
    local = os.environ.get("LOCALAPPDATA")
    if local:
        candidato = Path(local) / "Cline" / "cline-cli.exe"
        if candidato.exists():
            return str(candidato)
    return "cline-cli"


def cargar_config_roles():
    """Carga el registro de modelos por rol desde config_roles_modelos.json."""
    with open(_CONFIG_ROLES, "r", encoding="utf-8") as f:
        return json.load(f)


def cargar_roles_operativos() -> dict:
    """Carga el mapa de roles definitivos (clave = id del SSOT + skills) desde roles_operativos.json.

    Este archivo NO es el SSOT: declara que skills de `.cline/skills/` puede cargar cada rol bajo
    demanda. Sus claves son exactamente las de config_roles_modelos.json.
    """
    with open(_ROLES_OPERATIVOS, "r", encoding="utf-8") as f:
        return json.load(f).get("roles", {})


def cargar_alias_legados() -> dict:
    """Mapa {id legado -> id nuevo} para bitacoras, docs historicos y el ledger de idempotencia."""
    with open(_ROLES_OPERATIVOS, "r", encoding="utf-8") as f:
        return json.load(f).get("alias_legados", {})


def normalizar_rol(agent_id):
    """Devuelve el id del SSOT de un rol: id nuevo -> igual; alias legado -> id nuevo.

    Un id desconocido se devuelve igual a proposito: `resolver_modelo_rol` lanza
    `RolDesconocidoError` (fail-closed, sin fallback silencioso).
    """
    if not isinstance(agent_id, str):
        return agent_id
    if agent_id in cargar_roles_operativos():
        return agent_id
    return cargar_alias_legados().get(agent_id, agent_id)


def nombre_operativo(agent_id):
    """Nombre definitivo del rol (acepta alias legado o id nuevo); None si no esta registrado."""
    roles = cargar_roles_operativos()
    if agent_id in roles:
        return agent_id
    nuevo = cargar_alias_legados().get(agent_id)
    return nuevo if nuevo in roles else None


def skills_de_rol(agent_id) -> list:
    """Skills de `.cline/skills/` que el rol puede cargar bajo demanda (acepta alias o id nuevo).

    Lista vacia si el rol no esta en roles_operativos.json o no declara skills.
    """
    entrada = cargar_roles_operativos().get(normalizar_rol(agent_id))
    if entrada is None:
        return []
    return list(entrada.get("skills", []))


def _bloque_skills(agent_id) -> str:
    """Bloque FIJO de skills disponibles para el rol (mismo texto siempre: no rompe la cache)."""
    skills = skills_de_rol(agent_id)
    if not skills:
        return ""
    lineas = [
        "\n\n## SKILLS DISPONIBLES (bajo demanda)",
        *[f"- {nombre}: Get-Content -Encoding UTF8 .cline\\skills\\{nombre}\\SKILL.md" for nombre in skills],
        "Léela solo antes de tocar esa tecnología.",
    ]
    return "\n".join(lineas)


def _con_nombre_operativo(resultado, agent_id):
    """Agrega 'nombre_operativo' al dict de salida cuando el rol tiene alias aprobado."""
    alias = nombre_operativo(agent_id)
    if alias is not None and isinstance(resultado, dict):
        return {**resultado, "nombre_operativo": alias}
    return resultado


class RolDesconocidoError(ValueError):
    """El id del rol no esta en config_roles_modelos.json (fail-closed, sin fallback)."""


def resolver_modelo_rol(agent_id):
    """Devuelve (provider, model, prioridad) para un rol registrado.

    Un rol no registrado lanza RolDesconocidoError: antes caia en silencio al tier "max",
    lo que ocultaba errores de tipeo y alias viejos (ver Semana 2, S2.2).
    """
    config = cargar_config_roles()
    rol = config.get("roles", {}).get(agent_id)
    if rol is None:
        raise RolDesconocidoError(
            f"Rol '{agent_id}' no registrado en config_roles_modelos.json "
            f"(registrados: {sorted(config.get('roles', {}))})"
        )
    return rol["provider"], rol["model"], rol.get("prioridad", "mid")


def cargar_system_prompt(agent_id):
    """Carga el SKILL.md del rol para usarlo como system prompt del agente generado."""
    skill = _SKILLS_DIR / agent_id / "SKILL.md"
    if not skill.exists():
        raise FileNotFoundError(f"No existe SKILL.md para el rol '{agent_id}': {skill}")
    return skill.read_text(encoding="utf-8")


def construir_comando(agent_id, task, timeout=0, json_output=True, yolo=True):
    """Construye la lista de argumentos para cline-cli.exe forzando el modelo del rol.

    yolo=True  -> modo autonomo (auto-aprueba un set limitado de herramientas). Necesario
                  para subagentes que deben ejecutar herramientas sin intervencion humana.
    yolo=False -> modo act (requiere aprobacion). Mas seguro, pero bloquea agentes autonomos.

    No incluye secretos: el CLI usa su propia autenticacion (cline auth). Cumple la
    regla de seguridad del ecosistema (cero secretos en codigo).
    """
    # Acepta el id nuevo ('programador') o un alias legado ('rol-aula'); normaliza al id del SSOT.
    agent_id = normalizar_rol(agent_id)
    provider, model, prioridad = resolver_modelo_rol(agent_id)
    # Bloque de skills ANTES del cortacircuito (texto fijo: apto para la cache del prompt).
    system_prompt = cargar_system_prompt(agent_id) + _bloque_skills(agent_id) + _GUARDRAIL_TERMINAL

    cmd = [
        _ruta_cline_cli(),
        "--provider", provider,
        "--model", model,
        "--system", system_prompt,
        "--cwd", str(_ROOT),
    ]
    if yolo:
        cmd.append("-y")  # modo autonomo (set limitado de herramientas auto-aprobadas)
    else:
        cmd += ["--auto-approve", "false"]  # modo act: requiere aprobacion
    if json_output:
        cmd.append("--json")
    if timeout:
        cmd += ["--timeout", str(timeout)]
    cmd.append(task)
    return cmd, provider, model, prioridad


def _leer_si_existe(ruta, limite: int = 20000) -> str:
    """Lee un archivo de salida si existe (recortado); cadena vacia si aun no existe."""
    try:
        return Path(ruta).read_text(encoding="utf-8", errors="replace")[:limite]
    except OSError:
        return ""


# --- Tope de costo EJECUTABLE por despacho (S2.21, H-5) ---
# cline-cli 3.0.76 no tiene flag de tope: se hace cumplir desde FUERA. El vigilante (proceso
# aparte, `presupuesto vigilar`) y la espera del despacho comprueban el `totalCost` acumulado
# contra el tope y detienen el arbol del hijo. El marcador `deleg_<tag>.tope.json` los hace
# idempotentes entre si (solo el primero mata).
# Encargo 26: el freno de ITERACIONES deja de ser una frase de las reglas y se vuelve ejecutable
# por las mismas cuatro vias (vigilante, espera del --detach, --monitor y via sincrona), con su
# propio marcador `deleg_<tag>.iteraciones.json` y el estado `detenido_por_iteraciones`.
_SIGUE_CORRIENDO = object()


def _supera_tope(ruta_salida, tope_usd, pid) -> bool:
    """True si el costo acumulado ya supera el tope (deja el marcador y detiene el arbol)."""
    if tope_usd is None:
        return False
    if presupuesto.ruta_marcador(ruta_salida).exists():
        return True
    costo = presupuesto.costo_acumulado(ruta_salida)
    if costo <= tope_usd:
        return False
    logger.warning(f"Tope de costo superado: US$ {costo:.6f} > US$ {tope_usd:.6f} (pid={pid})")
    presupuesto.detener_por_tope(
        ruta_salida, pid, costo, tope_usd, detener=presupuesto.detener_proceso
    )
    return True


def _supera_iteraciones(ruta_salida, maximo, pid) -> bool:
    """True si el arbol ya supero `maximo` iteraciones (deja el marcador y detiene el arbol).

    Espejo de `_supera_tope`: `maximo` falsy (None o 0) desactiva el freno y, si el marcador ya
    existe, devuelve True sin volver a matar (idempotente con el vigilante y el monitor).
    `detener_proceso` se resuelve EN LA LLAMADA (no en el `def`) para que las pruebas lo puedan
    monkeypatchear: asi nunca se mata un proceso real.
    """
    if not maximo:
        return False
    if presupuesto.ruta_marcador_iteraciones(ruta_salida).exists():
        return True
    iteraciones = presupuesto.iteraciones_acumuladas(ruta_salida)
    if iteraciones <= maximo:
        return False
    logger.warning(f"Limite de iteraciones superado: {iteraciones} > {maximo} (pid={pid})")
    presupuesto.detener_por_iteraciones(
        ruta_salida, pid, iteraciones, maximo, detener=presupuesto.detener_proceso
    )
    return True


def _esperar_hijo(proc, ruta_salida, tope_usd, espera, intervalo=2.0, max_iteraciones=None):
    """Espera al hijo en tramos de `intervalo`, comprobando el costo y las iteraciones.

    `espera` falsy = sin limite (modo sincrono): bloquea hasta que el hijo termine.
    Devuelve el returncode, o `_SIGUE_CORRIENDO` si vencio la ventana (o no murio tras el freno).
    """
    inicio = time.monotonic()
    while True:
        restante = None if not espera else espera - (time.monotonic() - inicio)
        if restante is not None and restante <= 0:
            return _SIGUE_CORRIENDO
        try:
            return proc.wait(timeout=intervalo if restante is None else min(intervalo, restante))
        except subprocess.TimeoutExpired:
            if _supera_tope(ruta_salida, tope_usd, proc.pid):
                try:
                    return proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    return _SIGUE_CORRIENDO
            if _supera_iteraciones(ruta_salida, max_iteraciones, proc.pid):
                try:
                    return proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    return _SIGUE_CORRIENDO
            time.sleep(0.05)  # solo relevante con procesos falsos (wait real ya espero)


def _lanzar_vigilante(ruta_salida, pid, tope_usd, profundidad, max_iteraciones=None, env=None):
    """Lanza `python -m src.core.presupuesto vigilar` en segundo plano (muere con el hijo).

    `env` permite pasar el entorno de una SESION RAIZ (`sesion_raiz.entorno_raiz()`, sin
    `ECOSISTEMA_DELEGATION_*`); por defecto se usa el del hijo (profundidad incrementada).
    """
    cmd = [
        sys.executable, "-m", "src.core.presupuesto", "vigilar",
        "--salida", str(ruta_salida),
        "--pid", str(pid),
        "--tope", str(tope_usd),
        "--intervalo", str(presupuesto.intervalo_vigilancia()),
    ]
    if max_iteraciones:
        cmd += ["--max-iteraciones", str(int(max_iteraciones))]
    try:
        return subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env=entorno_hijo(profundidad) if env is None else env,
            cwd=str(_ROOT),
        )
    except OSError as exc:  # el tope se sigue vigilando desde la espera del despacho
        logger.warning(f"No se pudo lanzar el vigilante de presupuesto: {exc}")
        return None


def _despachar_en_segundo_plano(
    agent_id, provider, model, prioridad, cmd, clave, panel, profundidad, espera, tope_usd=None,
    flujo=None, max_iteraciones=None, env=None, sesion=None,
):
    """Lanza el hijo con salida a archivo y espera hasta `espera` segundos.

    - Si el hijo termina dentro de la ventana => resultado normal (rc + salida).
    - Si no => se deja corriendo y se devuelve `pid` + rutas para consultarlo.
      Se anota el despacho como "lanzado" (bloqueo corto; no impide reintentos).

    Topes (S2.21 y encargo 26): `meta.json` guarda `tope_usd`, `flujo` y `max_iteraciones`; tras
    lanzar el hijo se lanza el vigilante (`presupuesto vigilar`) y la espera comprueba el costo
    acumulado y las iteraciones en cada vuelta (doble seguro, idempotente con los marcadores
    `deleg_<tag>.tope.json` y `deleg_<tag>.iteraciones.json`).

    `env`/`sesion` (encargo 27) permiten reutilizar ESTE camino para la sesion raiz sin duplicarlo:
    la raiz pasa su entorno (sin `ECOSISTEMA_DELEGATION_*`) y `sesion="raiz"`, que se guarda en
    `meta.json` y viaja al cierre y al ledger (`--monitor`, `cerrar_despacho`, `presupuesto
    reporte` y la retencion tratan la raiz igual que un despacho). El system prompt de la raiz lo
    fija quien construye `cmd` (`sesion_raiz.construir_comando_raiz`, sin cortacircuito).

    Motivo: el shell del orquestador mata los comandos a ~30 s (medido en el encargo 27: 30 s); un
    despacho que invoca `cline-cli` (trabajo multi-paso) puede exceder ese limite. Asi no se pierde.
    """
    tag = (clave or clave_idempotencia(agent_id, cmd[-1]))[:12]
    base = ruta_logs_delegacion()
    base.mkdir(parents=True, exist_ok=True)
    out_path = base / f"deleg_{tag}.out.json"
    err_path = base / f"deleg_{tag}.err.txt"

    fo = open(out_path, "wb")  # noqa: SIM115 (el hijo hereda el handle; se cierra al terminar)
    fe = open(err_path, "wb")  # noqa: SIM115 (el hijo hereda el handle; se cierra al terminar)
    # Un reintento reutiliza el mismo tag: borra el cierre y los marcadores anteriores.
    _ruta_hermana(out_path, "cierre").unlink(missing_ok=True)
    _ruta_hermana(out_path, "tope").unlink(missing_ok=True)
    _ruta_hermana(out_path, "iteraciones").unlink(missing_ok=True)
    proc = subprocess.Popen(
        cmd,
        stdout=fo,
        stderr=fe,
        stdin=subprocess.DEVNULL,
        env=entorno_hijo(profundidad) if env is None else env,
        cwd=str(_ROOT),
    )
    if clave is not None:
        # Metadatos para cerrar el ciclo AUNQUE el hijo termine despues de la ventana de espera.
        meta = {
            "agent_id": agent_id,
            "provider": provider,
            "model": model,
            "clave": clave,
            "panel": str(panel),
            "pid": proc.pid,
            "ts": time.time(),
            "tope_usd": tope_usd,
            "flujo": flujo,
            "max_iteraciones": max_iteraciones,
        }
        if sesion is not None:
            meta["sesion"] = sesion
        _ruta_hermana(out_path, "meta").write_text(
            json.dumps(meta, ensure_ascii=False), encoding="utf-8"
        )
    if tope_usd is not None:
        _lanzar_vigilante(out_path, proc.pid, tope_usd, profundidad, max_iteraciones, env=env)
    rc = _esperar_hijo(
        proc, out_path, tope_usd, espera,
        intervalo=presupuesto.intervalo_vigilancia(), max_iteraciones=max_iteraciones,
    )
    if rc is _SIGUE_CORRIENDO:
        # El hijo sigue corriendo: NO se cierran fo/fe (el hijo heredo los handles).
        if clave is not None:
            extra = {"tope_usd": tope_usd}
            if flujo:
                extra["flujo"] = flujo
            if sesion is not None:
                extra["sesion"] = sesion
            anotar_despacho(clave, panel, estado="lanzado", extra=extra)
        logger.info(
            f"Despacho '{agent_id}' sigue en segundo plano (pid={proc.pid}, salida={out_path.name})"
        )
        resultado = {
            "agent_id": agent_id,
            "provider": provider,
            "model": model,
            "prioridad": prioridad,
            "detached": True,
            "completado": False,
            "pid": proc.pid,
            "salida": str(out_path),
            "error": str(err_path),
            "clave": clave,
            "tope_usd": tope_usd,
            "flujo": flujo,
            "max_iteraciones": max_iteraciones,
        }
        if sesion is not None:
            resultado["sesion"] = sesion
        return resultado

    fo.close()
    fe.close()
    if rc != 0:
        logger.error(f"Fallo al generar '{agent_id}' | rc={rc} | error={err_path.name}")
    # Idempotencia: SOLO se marca COMPLETADO si el despacho tuvo exito y la procedencia real
    # (el objeto `model` del `run_result` o, en salidas antiguas, de un agent_event) no
    # contradice el modelo declarado. Ver cerrar_despacho.
    cierre = cerrar_despacho(out_path, returncode=rc) if clave is not None else None
    resultado = {
        "cierre": cierre,
        "agent_id": agent_id,
        "provider": provider,
        "model": model,
        "prioridad": prioridad,
        "detached": True,
        # True solo si el proceso termino con rc=0 Y el cierre no rechazo la procedencia.
        "completado": rc == 0 and (cierre is None or cierre["estado"] in ESTADOS_COMPLETADOS),
        "returncode": rc,
        "pid": proc.pid,
        "salida": str(out_path),
        "error": str(err_path),
        "clave": clave,
        "tope_usd": tope_usd,
        "flujo": flujo,
        "max_iteraciones": max_iteraciones,
        "stdout": _leer_si_existe(out_path),
        "stderr": _leer_si_existe(err_path),
    }
    if sesion is not None:
        resultado["sesion"] = sesion
    return resultado


# --- Monitoreo acotado de un despacho en segundo plano (anti-bucle del arnes) ---
# El orquestador NO debe vigilar un despacho --detach repitiendo comandos de shell IDENTICOS
# (Start-Sleep + tail/Get-Content): el guard anti-bucle del arnes los corta y pide intervencion
# del usuario. Este modo hace la espera DENTRO de Python (una sola invocacion) y sale EN CUANTO
# aparece el evento `done` del hijo.
_TIPOS_EVENTO_DONE = ("done",)
# Espera maxima de UNA llamada al monitor (encargo 27). El sondeo ocurre DENTRO de Python, asi que
# una espera larga no necesita comandos de shell repetidos (que el arnes corta a las 5 llamadas
# identicas). Medido en el encargo 27: la herramienta de comandos del orquestador corta a 30 s, por
# eso la recomendacion operativa es quedarse por debajo de ese corte; 1200 s es el techo duro.
MAX_ESPERA_MONITOR = 1200


def _max_espera_valida(valor):
    """`--max-espera` del monitor: segundos en 0..MAX_ESPERA_MONITOR (tipo de argparse).

    Un valor fuera de rango se rechaza con un error claro en vez de esperar de menos en silencio.
    """
    import argparse

    try:
        segundos = float(valor)
    except (TypeError, ValueError):
        raise argparse.ArgumentTypeError(
            f"--max-espera: '{valor}' no es un numero de segundos"
        ) from None
    if segundos < 0 or segundos > MAX_ESPERA_MONITOR:
        raise argparse.ArgumentTypeError(
            f"--max-espera: {segundos:g} s fuera de rango (0..{MAX_ESPERA_MONITOR} s)"
        )
    return segundos


def _iterar_eventos_jsonl(ruta):
    """Genera los objetos JSON ya parseados del archivo de salida JSONL del hijo (tolerante).

    Ignora lineas vacias o corruptas: la salida del hijo se escribe de forma incremental, por
    lo que la ultima linea puede estar a medias mientras el proceso sigue vivo.
    """
    try:
        with open(ruta, encoding="utf-8", errors="replace") as f:
            for linea in f:
                linea = linea.strip()
                if not linea:
                    continue
                try:
                    yield json.loads(linea)
                except json.JSONDecodeError:
                    continue
    except OSError:
        return


def buscar_evento_done(ruta_salida):
    """Devuelve el evento que marca el FIN del hijo si ya esta en la salida, o None.

    El hijo (`cline-cli --json`) emite eventos JSONL; el cierre llega como:
      - {"type": "agent_event", "event": {"type": "done", ...}}   (evento explicito del agente)
      - {"type": "run_result", "finishReason": "completed", ...}  (cierre del proceso, respaldo)
    Se prioriza el evento `done`; si solo esta el `run_result`, se usa como respaldo.
    """
    done = None
    run_result = None
    for obj in _iterar_eventos_jsonl(ruta_salida):
        if not isinstance(obj, dict):
            continue
        evento = obj.get("event")
        if isinstance(evento, dict) and evento.get("type") in _TIPOS_EVENTO_DONE:
            done = evento
        if obj.get("type") == "run_result":
            run_result = obj
    crudo = done if done is not None else run_result
    if crudo is None:
        return None
    return {
        "tipo": "done" if done is not None else "run_result",
        "reason": crudo.get("reason") or crudo.get("finishReason"),
        "texto": crudo.get("text") or "",
        "iteraciones": crudo.get("iterations"),
        "uso": crudo.get("usage"),
        "crudo": crudo,
    }


def buscar_run_result(ruta_salida):
    """Ultimo evento `run_result` (cierre del proceso hijo) del JSONL, o None si aun no esta."""
    ultimo = None
    for obj in _iterar_eventos_jsonl(ruta_salida):
        if isinstance(obj, dict) and obj.get("type") == "run_result":
            ultimo = obj
    return ultimo


def buscar_modelo_despacho(ruta_salida):
    """Modelo que Cline registro en la salida del despacho: `((model.id, model.provider), origen)`.

    Orden de busqueda (el mas fiable primero):
      1. el ULTIMO `run_result` que traiga `model` (origen `"run_result"`; forma actual 14-dic);
      2. si no hay, el PRIMER `agent_event` con `model` (origen `"agent_event"`; salidas antiguas).

    None si ninguna fuente trae el modelo (=> procedencia UNKNOWN, nunca se asume MATCH).
    Tolerante a lineas corruptas del JSONL.
    """
    run_result = None
    for obj in _iterar_eventos_jsonl(ruta_salida):
        if isinstance(obj, dict) and obj.get("type") == "run_result" and obj.get("model") is not None:
            run_result = obj  # se queda con el ULTIMO run_result que traiga modelo
    hallado = extraer_modelo_run_result(run_result) if run_result is not None else None
    if hallado is not None:
        return hallado, "run_result"
    for obj in _iterar_eventos_jsonl(ruta_salida):
        hallado = extraer_modelo_agent_event(obj)
        if hallado is not None:
            return hallado, "agent_event"
    return None


def extraer_metricas(run_result) -> dict:
    """Metricas de uso/costo del `run_result` para el ledger (alimenta el tope de costo y la cache).

    Claves: inputTokens, cacheReadTokens, outputTokens, totalCost, iterations, durationMs,
    tasaCache (= cacheReadTokens / inputTokens, 4 decimales; None si no se puede calcular).
    Lo que no venga en el run_result queda en None (no se inventa).
    """
    rr = run_result if isinstance(run_result, dict) else {}
    uso = rr.get("usage") if isinstance(rr.get("usage"), dict) else {}
    entrada = uso.get("inputTokens")
    cache = uso.get("cacheReadTokens")
    tasa = None
    if isinstance(entrada, (int, float)) and isinstance(cache, (int, float)) and entrada > 0:
        tasa = round(cache / entrada, 4)
    return {
        "inputTokens": entrada,
        "cacheReadTokens": cache,
        "outputTokens": uso.get("outputTokens"),
        "totalCost": uso.get("totalCost"),
        "iterations": rr.get("iterations"),
        "durationMs": rr.get("durationMs"),
        "tasaCache": tasa,
    }


def _tag_desde_ruta(ruta):
    """Extrae el tag del nombre de salida de un despacho --detach (`deleg_<tag>.out.json`).

    Es el prefijo (12 hex) de la clave de idempotencia del despacho; permite reportar una
    `clave` identificable aunque el monitor solo reciba la RUTA_SALIDA.
    """
    nombre = Path(ruta).name
    prefijo, sufijo = "deleg_", ".out.json"
    if nombre.startswith(prefijo) and nombre.endswith(sufijo):
        return nombre[len(prefijo):-len(sufijo)] or None
    return None


def _ruta_hermana(ruta_salida, sufijo):
    """`deleg_<tag>.out.json` -> `deleg_<tag>.<sufijo>.json` (meta / cierre); None si no es de despacho."""
    tag = _tag_desde_ruta(ruta_salida)
    if tag is None:
        return None
    return Path(ruta_salida).with_name(f"deleg_{tag}.{sufijo}.json")


def _extras_de_tope(meta) -> dict:
    """Campos de tope/flujo/sesion que acompanan a las lineas del ledger y al cierre (si los hay)."""
    extra = {}
    if meta.get("flujo") is not None:
        extra["flujo"] = meta["flujo"]
    if meta.get("tope_usd") is not None:
        extra["tope_usd"] = meta["tope_usd"]
    if meta.get("sesion") is not None:
        extra["sesion"] = meta["sesion"]
    return extra


def _procedencia_del_cierre(ruta_salida, meta):
    """Procedencia del cierre de un despacho CORTADO (tope o iteraciones).

    Encargo 27: si NINGUNA fuente trae el modelo (el hijo fue matado antes de emitir su
    `run_result`), el cierre queda `no_verificado_por_corte` con el `modelo_declarado` del SSOT y
    `modelo_cline` vacio: nunca MATCH y nunca el UNKNOWN generico de un despacho que si termino.
    Si llego el modelo (p. ej. un `run_result`), se aplica el veredicto normal de la tarea 24.
    """
    modelo_despacho = buscar_modelo_despacho(ruta_salida)
    if modelo_despacho is None:
        return procedencia_por_corte(meta["agent_id"])
    modelo_evento, origen = modelo_despacho
    return verificar_procedencia_evento(meta["agent_id"], modelo_evento, origen=origen)


def _cerrar_por_tope(ruta_salida, meta, ruta_cierre, ruta_tope):
    """Cierre de un despacho DETENIDO por tope: estado `detenido_por_tope` y costo real.

    Se anota en el ledger aunque NO haya `run_result` (el hijo fue matado a mitad): el costo
    sale de los eventos `usage` ya emitidos (`costo_acumulado`), con el del marcador como respaldo.
    La logica de procedencia de la tarea 24 no cambia: se calcula igual, solo cambia el estado.
    """
    try:
        marcador = json.loads(ruta_tope.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        marcador = {}
    costo = presupuesto.costo_acumulado(ruta_salida)
    if costo <= 0:
        costo = float(marcador.get("costo_usd") or 0.0)
    proc = _procedencia_del_cierre(ruta_salida, meta)
    registrar_procedencia(proc)
    metricas = extraer_metricas(buscar_run_result(ruta_salida))
    metricas["totalCost"] = round(float(costo), 9)
    extras = _extras_de_tope(meta)
    cierre = {
        "estado": "detenido_por_tope",
        "agent_id": meta["agent_id"],
        "clave": meta["clave"],
        **extras,
        "costo_usd": round(float(costo), 9),
        "modelo_declarado": proc.modelo_declarado,
        "modelo_cline": proc.modelo_real or None,
        "provider_cline": proc.provider_real,
        "procedencia": proc.veredicto,
        "origen_procedencia": proc.origen,
        "verificado": False,
        **metricas,
    }
    logger.warning(
        f"Despacho '{meta['agent_id']}' DETENIDO por tope: US$ {costo:.6f} "
        f"(tope {marcador.get('tope_usd', meta.get('tope_usd'))})"
    )
    anotar_despacho(
        meta["clave"], Path(meta["panel"]), estado="detenido_por_tope",
        extra={**cierre, "verificado": False},
    )
    ruta_cierre.write_text(json.dumps(cierre, ensure_ascii=False, indent=2), encoding="utf-8")
    return cierre


def _cerrar_por_iteraciones(ruta_salida, meta, ruta_cierre, ruta_iteraciones):
    """Cierre de un despacho DETENIDO por iteraciones: estado `detenido_por_iteraciones`.

    Gemela de `_cerrar_por_tope`. Se anota en el ledger aunque NO haya `run_result` (el hijo fue
    matado a mitad): las iteraciones salen del marcador y, si faltaran, de la propia salida
    (`iteraciones_acumuladas`), y el costo de los eventos `usage` ya emitidos. La logica de
    procedencia de la tarea 24 no cambia: se calcula igual, solo cambia el estado.
    """
    try:
        marcador = json.loads(ruta_iteraciones.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        marcador = {}
    costo = presupuesto.costo_acumulado(ruta_salida)
    iteraciones = marcador.get("iteraciones")
    if not isinstance(iteraciones, int) or isinstance(iteraciones, bool):
        iteraciones = presupuesto.iteraciones_acumuladas(ruta_salida)
    maximo = marcador.get("max_iteraciones", meta.get("max_iteraciones"))
    proc = _procedencia_del_cierre(ruta_salida, meta)
    registrar_procedencia(proc)
    metricas = extraer_metricas(buscar_run_result(ruta_salida))
    metricas["totalCost"] = round(float(costo), 9)
    extras = _extras_de_tope(meta)
    cierre = {
        "estado": "detenido_por_iteraciones",
        "agent_id": meta["agent_id"],
        "clave": meta["clave"],
        **extras,
        "iteraciones": int(iteraciones),
        "max_iteraciones": maximo,
        "costo_usd": round(float(costo), 9),
        "modelo_declarado": proc.modelo_declarado,
        "modelo_cline": proc.modelo_real or None,
        "provider_cline": proc.provider_real,
        "procedencia": proc.veredicto,
        "origen_procedencia": proc.origen,
        "verificado": False,
        **metricas,
    }
    logger.warning(
        f"Despacho '{meta['agent_id']}' DETENIDO por iteraciones: {cierre['iteraciones']} "
        f"(maximo {maximo})"
    )
    anotar_despacho(
        meta["clave"], Path(meta["panel"]), estado="detenido_por_iteraciones",
        extra={**cierre, "verificado": False},
    )
    ruta_cierre.write_text(json.dumps(cierre, ensure_ascii=False, indent=2), encoding="utf-8")
    return cierre


def cerrar_despacho(ruta_salida, returncode=None, gracia=5.0, dormir=None, reloj=None):
    """Cierra el ciclo de un despacho en segundo plano (N4), valida la procedencia (H4) y
    registra las metricas de uso/costo en el ledger.

    - Lee `deleg_<tag>.meta.json` (escrito al lanzar). Sin meta (despacho antiguo) => None.
    - `run_result` llega DESPUES de `done` y es el que trae `model` (y `usage`): espera hasta
      `gracia` segundos a que aparezca, salvo que se sepa que el proceso ya termino.
      La fuente del modelo la decide `buscar_modelo_despacho` (run_result; agent_event de respaldo).
    - Exito: returncode == 0 si se conoce; si no, run_result.finishReason == "completed"
      (o, sin run_result, done.reason == "completed").
    - Procedencia (model.id y model.provider informados por Cline vs SSOT):
      * MATCH + exito   => "completado" (ledger con verificado=true y origen_procedencia);
      * MISMATCH        => "procedencia_rechazada" (NO se anota completado);
      * UNKNOWN + exito => "completado_no_verificado": SI se anota en el ledger (la idempotencia
        funciona) con procedencia UNKNOWN y verificado=false, y se avisa con `logger.warning`.
        Nunca se presenta como MATCH.
    - Ledger: la linea "completado" lleva ademas las metricas de `extraer_metricas` y la procedencia.
    - Idempotente: la primera llamada escribe `deleg_<tag>.cierre.json` y las siguientes lo devuelven.
    """
    dormir = time.sleep if dormir is None else dormir
    reloj = time.monotonic if reloj is None else reloj
    ruta_meta = _ruta_hermana(ruta_salida, "meta")
    ruta_cierre = _ruta_hermana(ruta_salida, "cierre")
    if ruta_meta is None or not ruta_meta.exists():
        return None
    if ruta_cierre.exists():
        try:
            return json.loads(ruta_cierre.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            pass  # cierre corrupto: se recalcula
    meta = json.loads(ruta_meta.read_text(encoding="utf-8"))

    # Tope de costo (S2.21): si el vigilante dejo el marcador, el cierre es "detenido_por_tope"
    # aunque no haya `run_result` (el hijo fue matado). Idempotente via `deleg_<tag>.cierre.json`.
    ruta_tope = _ruta_hermana(ruta_salida, "tope")
    if ruta_tope is not None and ruta_tope.exists():
        return _cerrar_por_tope(ruta_salida, meta, ruta_cierre, ruta_tope)

    # Limite de iteraciones (encargo 26): mismo mecanismo con su propio marcador.
    ruta_iteraciones = _ruta_hermana(ruta_salida, "iteraciones")
    if ruta_iteraciones is not None and ruta_iteraciones.exists():
        return _cerrar_por_iteraciones(ruta_salida, meta, ruta_cierre, ruta_iteraciones)

    inicio = reloj()
    run_result = buscar_run_result(ruta_salida)
    modelo_despacho = buscar_modelo_despacho(ruta_salida)
    # `done` llega ANTES que `run_result`: se espera (hasta `gracia`) a que aparezca `run_result`
    # (trae `usage` y `model`) salvo que se sepa que el proceso ya termino.
    while reloj() - inicio < gracia:
        if returncode is not None or run_result is not None:
            break  # el proceso ya termino: no llegara nada mas
        dormir(0.2)
        run_result = buscar_run_result(ruta_salida)
        modelo_despacho = buscar_modelo_despacho(ruta_salida)

    if returncode is not None:
        exito = returncode == 0
    elif run_result is not None:
        exito = run_result.get("finishReason") == "completed"
    else:
        done = buscar_evento_done(ruta_salida)
        exito = done is not None and done.get("reason") == "completed"

    modelo_evento, origen = modelo_despacho if modelo_despacho is not None else (None, "desconocido")
    proc = verificar_procedencia_evento(meta["agent_id"], modelo_evento, origen=origen)
    registrar_procedencia(proc)
    metricas = extraer_metricas(run_result)
    extras_tope = _extras_de_tope(meta)
    procedencia = {
        "agent_id": meta["agent_id"],
        "modelo_declarado": proc.modelo_declarado,
        "modelo_cline": proc.modelo_real or None,
        "provider_cline": proc.provider_real,
        "procedencia": proc.veredicto,
        "origen_procedencia": proc.origen,
        **metricas,
        **extras_tope,
    }
    if proc.veredicto in ("MISMATCH", "ROL_DESCONOCIDO"):
        estado = "procedencia_rechazada"
        verificado = False
        logger.error(f"Procedencia rechazada para '{meta['agent_id']}': {proc.veredicto} real={proc.modelo_real!r}")
        # H-7: el rechazo es un FALLO DURO, no un aviso. Se anota en el ledger (modelo declarado,
        # modelo real, costo y verificado=false) para que quede rastro y se deja una alerta local
        # legible. `ESTADOS_NO_BLOQUEANTES` hace que esa linea NO bloquee la idempotencia.
        anotar_despacho(
            meta["clave"], Path(meta["panel"]), estado=estado,
            extra={**procedencia, "verificado": False},
        )
        registrar_alerta_procedencia(
            {
                "estado": estado,
                "agent_id": meta["agent_id"],
                "clave": meta["clave"],
                **procedencia,
                "verificado": False,
            }
        )
    elif proc.veredicto == "UNKNOWN" and exito:
        # Exito del hijo SIN fuente de modelo: se anota (idempotencia) pero NUNCA como MATCH.
        estado = "completado_no_verificado"
        verificado = False
        logger.warning(
            f"Despacho '{meta['agent_id']}' completado SIN verificar el modelo "
            f"(procedencia=UNKNOWN, origen={proc.origen}): declarado={proc.modelo_declarado!r}"
        )
        anotar_despacho(
            meta["clave"], Path(meta["panel"]), estado=estado,
            extra={**procedencia, "verificado": False},
        )
    elif exito:
        estado = "completado"
        verificado = True
        anotar_despacho(
            meta["clave"], Path(meta["panel"]), estado=estado,
            extra={**procedencia, "verificado": True},
        )
    else:
        estado = "fallido"
        verificado = False

    cierre = {
        "estado": estado,
        "agent_id": meta["agent_id"],
        "clave": meta["clave"],
        **extras_tope,
        "modelo_declarado": proc.modelo_declarado,
        "modelo_cline": proc.modelo_real or None,
        "provider_cline": proc.provider_real,
        "procedencia": proc.veredicto,
        "origen_procedencia": proc.origen,
        "verificado": verificado,
        **metricas,
    }
    ruta_cierre.write_text(json.dumps(cierre, ensure_ascii=False, indent=2), encoding="utf-8")
    return cierre


def _tope_y_pid_de_meta(ruta_salida):
    """(tope_usd, max_iteraciones, pid) del `deleg_<tag>.meta.json`; (None, None, None) si no hay."""
    ruta_meta = _ruta_hermana(ruta_salida, "meta")
    if ruta_meta is None or not ruta_meta.exists():
        return None, None, None
    try:
        meta = json.loads(ruta_meta.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None, None, None
    tope = meta.get("tope_usd")
    maximo = meta.get("max_iteraciones")
    return (
        float(tope) if isinstance(tope, (int, float)) and not isinstance(tope, bool) else None,
        int(maximo) if isinstance(maximo, int) and not isinstance(maximo, bool) else None,
        meta.get("pid"),
    )


def _resultado_detenido(ruta, clave, dormir, reloj, estado="detenido_por_tope"):
    """Resultado del monitor cuando el despacho fue detenido (cierra y anota el ledger).

    `estado` es el freno que actuo (`detenido_por_tope` o `detenido_por_iteraciones`); si el
    cierre existe, manda el estado REAL que quedo en `deleg_<tag>.cierre.json`.
    """
    resultado = {"completado": False, "estado": estado, "salida": str(ruta), "clave": clave}
    cierre = cerrar_despacho(ruta, dormir=dormir, reloj=reloj)
    if cierre is not None:
        resultado["cierre"] = cierre
        resultado["estado"] = cierre["estado"]
        resultado["costo_usd"] = cierre.get("costo_usd", cierre.get("totalCost"))
    return resultado


def monitorizar_salida(ruta_salida, max_espera=25, intervalo=2.0, clave=None, dormir=None, reloj=None):
    """Espera ACOTADAMENTE a que el hijo termine; sale EN CUANTO aparece su evento `done`.

    Sustituye la vigilancia del orquestador por `Start-Sleep` + `tail` repetidos: esos comandos
    IDENTICOS disparan el guard anti-bucle del arnes, que corta la corrida y pide intervencion
    del usuario. Aqui la espera ocurre DENTRO de Python, en una sola invocacion.

    Devuelve un dict:
      - completado=True  -> evento `done` presente: incluye `evento` (con `evento.texto`). Con
        `cierre`, True solo si el estado del cierre esta en ESTADOS_COMPLETADOS (procedencia
        verificada o completado sin verificar).
      - completado=False -> `estado` = "en_curso" (aun corre), "sin_salida" (no existe el
        archivo todavia), "detenido_por_tope" o "detenido_por_iteraciones": incluye `salida` y
        `clave` para volver a monitorear.

    Topes (S2.21 y encargo 26): en cada vuelta se comprueban el `costo_acumulado` y las
    `iteraciones_acumuladas` contra el `tope_usd` y el `max_iteraciones` de `meta.json` (doble
    seguro con el vigilante; idempotente por los marcadores). Si cualquiera de los dos marcadores
    ya existe, el despacho se cierra como `detenido_por_tope` o `detenido_por_iteraciones`
    aunque el `done` haya llegado.

    `clave`: clave de idempotencia del despacho (la devuelve el modo --detach). Si no se indica,
    se deriva el tag de la propia RUTA_SALIDA (`deleg_<tag>.out.json`).
    `dormir`/`reloj` son inyectables para un test hermetico (por defecto time.sleep/monotonic).
    """
    dormir = time.sleep if dormir is None else dormir
    reloj = time.monotonic if reloj is None else reloj

    ruta = Path(ruta_salida)
    clave = clave if clave is not None else _tag_desde_ruta(ruta)
    max_espera = max(0.0, float(max_espera))
    intervalo = max(0.05, float(intervalo))
    inicio = reloj()
    tope_usd, max_iteraciones, pid = _tope_y_pid_de_meta(ruta)

    while True:
        if presupuesto.ruta_marcador(ruta).exists() or presupuesto.ruta_marcador_iteraciones(ruta).exists():
            estado = (
                "detenido_por_tope"
                if presupuesto.ruta_marcador(ruta).exists()
                else "detenido_por_iteraciones"
            )
            return _resultado_detenido(ruta, clave, dormir, reloj, estado=estado)
        evento = buscar_evento_done(ruta)
        if evento is not None:
            resultado = {
                "completado": True,
                "estado": "completado",
                "salida": str(ruta),
                "clave": clave,
                "evento": evento,
            }
            cierre = cerrar_despacho(ruta, dormir=dormir, reloj=reloj)
            if cierre is not None:
                resultado["cierre"] = cierre
                resultado["estado"] = cierre["estado"]
                resultado["completado"] = cierre["estado"] in ESTADOS_COMPLETADOS
            return resultado
        if _supera_tope(ruta, tope_usd, pid):
            return _resultado_detenido(ruta, clave, dormir, reloj)
        if _supera_iteraciones(ruta, max_iteraciones, pid):
            return _resultado_detenido(ruta, clave, dormir, reloj, estado="detenido_por_iteraciones")
        transcurrido = reloj() - inicio
        if transcurrido >= max_espera:
            return {
                "completado": False,
                "estado": "en_curso" if ruta.exists() else "sin_salida",
                "salida": str(ruta),
                "clave": clave,
                "segundos_esperados": round(transcurrido, 1),
            }
        dormir(min(intervalo, max_espera - transcurrido))


def monitorizar_compacto(ruta_salida, max_espera=25, intervalo=2.0, clave=None, dormir=None, reloj=None):
    """Monitor de UNA linea JSON (`--monitor --compacto`): esperas baratas del orquestador.

    Encargo 29: el shell del orquestador corta la LLAMADA a los 30 s (medido: dos comandos de
    18 s encadenados en una llamada se cortaron a los 30 s), asi que cada llamada debe costar
    poco y devolver lo justo. Este modo hace la misma espera acotada que `monitorizar_salida`
    (sale EN CUANTO el hijo cierra) pero imprime un solo objeto corto, sin el JSON indentado ni
    el evento crudo del hijo:

      estado, completado, clave, iteraciones, costo_usd (acumulados del hijo, leidos con
      `presupuesto.iteraciones_acumuladas`/`presupuesto.costo_acumulado`), segundos_esperados,
      salida (para volver a vigilar) y, si el despacho cerro, `cierre` (estado del cierre) y
      `procedencia`.

    `dormir`/`reloj` son inyectables para que las pruebas sean hermeticas. El modo sin
    `--compacto` de `--monitor` no cambia.
    """
    reloj = time.monotonic if reloj is None else reloj
    inicio = reloj()
    resultado = monitorizar_salida(
        ruta_salida,
        max_espera=max_espera,
        intervalo=intervalo,
        clave=clave,
        dormir=dormir,
        reloj=reloj,
    )
    transcurrido = round(max(0.0, reloj() - inicio), 1)
    cierre = resultado.get("cierre") or {}
    costo = presupuesto.costo_acumulado(ruta_salida)
    if costo <= 0:
        # Hijo matado antes de emitir `usage`: el costo real queda en el marcador/cierre.
        costo = float(cierre.get("costo_usd") or cierre.get("totalCost") or 0.0)
    return {
        "estado": resultado.get("estado"),
        "completado": bool(resultado.get("completado")),
        "clave": resultado.get("clave"),
        "iteraciones": presupuesto.iteraciones_acumuladas(ruta_salida),
        "costo_usd": round(float(costo), 6),
        "segundos_esperados": transcurrido,
        "salida": str(ruta_salida),
        "cierre": cierre.get("estado"),
        "procedencia": cierre.get("procedencia"),
    }


@log_execution
def lanzar_agente_rol(
    agent_id,
    task,
    timeout=0,
    json_output=True,
    dry_run=False,
    yolo=True,
    detach=False,
    espera=25,
    forzar=False,
    tope_usd=None,
    flujo=None,
    max_iteraciones=None,
    tope_flujo_usd=None,
):
    """Genera (spawn) un agente con el modelo EXACTO declarado en su SKILL.md.

    Es la via programatica real: invoca cline-cli.exe con --provider/--model/--system,
    de modo que cada rol corre SIEMPRE con su modelo optimo, sin depender de la UI.

    dry_run=True devuelve el comando construido sin ejecutarlo (para QA/tests).

    detach=True ejecuta el hijo en SEGUNDO PLANO con espera acotada (`espera` segundos):
    si el hijo termina dentro de la ventana se devuelve el resultado normal; si no, se
    devuelve su `pid` + las rutas de salida (`salida`/`error`) para consultarlo. Evita
    que el limite del shell (~30s) mate un despacho de larga duracion (timeout observado).

    Tope de costo (S2.21, H-5): `tope_usd` (default: config `tope_usd_por_despacho`) es el
    tope de ESTA corrida; `flujo` agrupa varias corridas con un tope acumulado
    (`tope_usd_por_flujo`, sobreescribible con `tope_flujo_usd`). Si el flujo ya gasto su
    tope, NO se lanza nada y se devuelve `bloqueado_por_presupuesto` (la CLI sale con rc 4).
    Tope efectivo = min(tope, saldo).

    Limite de iteraciones (encargo 26): `max_iteraciones` (default: config
    `max_iteraciones_por_despacho`) se cuenta sobre los eventos `iteration_start` del arbol y,
    al superarse, el hijo se detiene y el cierre queda `detenido_por_iteraciones`. Un valor
    `<= 0` DESACTIVA el freno (no se pasa limite). El resultado informa el limite efectivo.
    """
    # Alias legado -> id del SSOT: `--agent rol-aula` y `--agent programador` son
    # el MISMO despacho (misma clave de idempotencia). Antes del cortacircuito y del ledger.
    agent_id = normalizar_rol(agent_id)
    profundidad = profundidad_actual()
    # Cortacircuito fail-closed: bloquea la re-entrada por encima de MAX_DEPTH.
    # dry_run no genera proceso, por lo que se permite inspeccionar el comando.
    if profundidad >= MAX_DEPTH and not dry_run:
        logger.error(
            f"Cortacircuito de delegacion: re-entrada bloqueada "
            f"(depth={profundidad} >= {MAX_DEPTH}) para '{agent_id}'"
        )
        raise DelegacionBloqueadaError(
            f"Delegacion bloqueada (fail-closed): profundidad {profundidad} >= {MAX_DEPTH}. "
            "Un agente terminal no puede re-delegar."
        )

    # Tope de costo (S2.21, H-5): fail-closed ANTES de lanzar. Sin `--flujo` solo se fija el
    # tope del despacho; con `--flujo` se comprueba el gasto acumulado del flujo y el tope
    # efectivo baja al saldo disponible. dry_run no lanza nada: no se comprueba.
    # `tope_flujo_usd` (encargo 26) sobreescribe `tope_usd_por_flujo` sin tocar la config.
    # Topes POR ROL (encargo 27): el defecto sale de `por_rol.<rol>` -> `_otros` -> global; las
    # CLI `--tope-usd`/`--max-iteraciones` siguen mandando cuando se indican.
    tope_efectivo = presupuesto.tope_por_despacho(agent_id) if tope_usd is None else float(tope_usd)
    tope_flujo = presupuesto.tope_por_flujo() if tope_flujo_usd is None else float(tope_flujo_usd)
    # Limite de iteraciones (encargo 26): `None` toma el del rol; `<= 0` desactiva el freno.
    limite_iter = presupuesto.max_iteraciones(agent_id) if max_iteraciones is None else int(max_iteraciones)
    if limite_iter <= 0:
        limite_iter = None
    if not dry_run and flujo:
        try:
            saldo = presupuesto.verificar_presupuesto(flujo, tope_flujo, ruta_ledger())
        except presupuesto.PresupuestoSobrepasadoError as exc:
            logger.error(f"Despacho bloqueado por presupuesto: {exc}")
            return _con_nombre_operativo(
                {
                    "agent_id": agent_id,
                    "bloqueado_por_presupuesto": True,
                    "flujo": flujo,
                    "tope_usd": tope_flujo,
                    "tope_flujo_usd": tope_flujo,
                    "max_iteraciones": limite_iter,
                    "motivo": str(exc),
                    "completado": False,
                },
                agent_id,
            )
        tope_efectivo = min(tope_efectivo, saldo)

    # Idempotencia: no repetir el MISMO despacho ya COMPLETADO dentro de la ventana TTL.
    # El registro se hace DESPUES de una ejecucion exitosa (mas abajo): un despacho
    # interrumpido (p.ej. timeout del shell) NO envenena el ledger y permite reintentar.
    # dry_run no aplica (no genera proceso ni efectos).
    clave = None
    panel = None
    if not dry_run:
        clave = clave_idempotencia(agent_id, task)
        panel = ruta_ledger()
        if not forzar and despacho_reciente(clave, panel):
            logger.info(
                f"Idempotencia: despacho omitido para '{agent_id}' "
                f"(clave={clave[:12]}...) dentro de {IDEMPOTENCIA_TTL_SEGUNDOS}s"
            )
            return _con_nombre_operativo(
                {
                    "agent_id": agent_id,
                    "omitido": True,
                    "motivo": "idempotencia",
                    "clave": clave,
                },
                agent_id,
            )

    cmd, provider, model, prioridad = construir_comando(agent_id, task, timeout, json_output, yolo)
    logger.info(
        f"Spawn '{agent_id}' | {provider}/{model} | prioridad={prioridad} "
        f"| depth={profundidad} | dry_run={dry_run}"
    )

    # Gobernanza de modelos: registra la procedencia (declarado vs real forzado).
    # Aqui el modelo es forzado por construir_comando, por lo que debe dar MATCH.
    registrar_procedencia(verificar_procedencia(agent_id, model, provider))

    if dry_run:
        return _con_nombre_operativo(
            {
                "agent_id": agent_id,
                "provider": provider,
                "model": model,
                "prioridad": prioridad,
                "profundidad": profundidad,
                "dry_run": True,
                "tope_usd": tope_efectivo,
                "flujo": flujo,
                "max_iteraciones": limite_iter,
                "tope_flujo_usd": tope_flujo,
                "comando": cmd,
            },
            agent_id,
        )

    # Modo segundo plano: evita que el limite del shell (~30s) mate el despacho.
    if detach:
        resultado = _despachar_en_segundo_plano(
            agent_id, provider, model, prioridad, cmd, clave, panel, profundidad, espera,
            tope_usd=tope_efectivo, flujo=flujo, max_iteraciones=limite_iter,
        )
        resultado["tope_usd"] = tope_efectivo
        resultado["max_iteraciones"] = limite_iter
        resultado["tope_flujo_usd"] = tope_flujo
        return _con_nombre_operativo(resultado, agent_id)

    # Via sincrona (legado): bloquea hasta que el hijo termina, comprobando el costo contra el
    # tope en cada vuelta. La salida va a un directorio temporal (el tope se mide sobre el JSONL
    # incremental, igual que en --detach) que se borra al terminar.
    tmp = Path(tempfile.mkdtemp(prefix="ecosistema_deleg_sync_"))
    out_path = tmp / "deleg_sync.out.json"
    err_path = tmp / "deleg_sync.err.txt"
    vencido = False
    try:
        with open(out_path, "wb") as fo, open(err_path, "wb") as fe:
            proc = subprocess.Popen(
                cmd,
                stdout=fo,
                stderr=fe,
                stdin=subprocess.DEVNULL,
                env=entorno_hijo(profundidad),
                cwd=str(_ROOT),
            )
            rc = _esperar_hijo(
                proc, out_path, tope_efectivo, timeout,
                intervalo=presupuesto.intervalo_vigilancia(), max_iteraciones=limite_iter,
            )
            if rc is _SIGUE_CORRIENDO:
                # Regresion de 9c84b36: `subprocess.run(timeout=)` mataba al hijo al vencer la
                # espera; con Popen el hijo seguia vivo y el `finally` borraba su directorio de
                # salida (huerfano gastando sin tope ni registro). Se detiene el ARBOL antes de
                # cerrar los handles y de borrar `tmp`.
                vencido = True
                presupuesto.detener_proceso(proc.pid)
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    logger.error(
                        f"Despacho '{agent_id}' no murio 10 s tras detenerlo (pid={proc.pid})"
                    )
                rc = proc.returncode if proc.returncode is not None else -1
        stdout = _leer_si_existe(out_path)
        stderr = _leer_si_existe(err_path)
        costo = presupuesto.costo_acumulado(out_path)
        detenido = presupuesto.ruta_marcador(out_path).exists()
        detenido_iter = presupuesto.ruta_marcador_iteraciones(out_path).exists()
        extra = {"agent_id": agent_id, "totalCost": costo, "tope_usd": tope_efectivo}
        if flujo:
            extra["flujo"] = flujo
        if vencido:
            motivo = "tope" if detenido else ("iteraciones" if detenido_iter else "timeout")
            logger.error(
                f"Despacho '{agent_id}' detenido por {motivo} (sincrono): "
                f"arbol terminado, rc={rc}, costo US$ {costo:.6f}"
            )
        if detenido:
            logger.error(f"Despacho '{agent_id}' DETENIDO por tope (sincrono): US$ {costo:.6f}")
            if clave is not None:
                anotar_despacho(clave, panel, estado="detenido_por_tope", extra=extra)
        elif detenido_iter:
            logger.error(
                f"Despacho '{agent_id}' DETENIDO por iteraciones (sincrono): "
                f"{presupuesto.iteraciones_acumuladas(out_path)} (maximo {limite_iter})"
            )
            if clave is not None:
                anotar_despacho(clave, panel, estado="detenido_por_iteraciones", extra=extra)
        elif vencido:
            # Hijo interrumpido: NO se anota `completado` en el ledger (un despacho cortado no
            # debe envenenar la idempotencia; el reintento vuelve a ejecutarse).
            pass
        elif rc != 0:
            logger.error(f"Fallo al generar '{agent_id}' | rc={rc} | stderr={stderr[:500]}")
        elif clave is not None:
            # Idempotencia: SOLO se marca COMPLETADO cuando el despacho tuvo exito.
            # Un despacho interrumpido no se registra => los reintentos no se omiten.
            anotar_despacho(clave, panel, extra=extra)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    resultado = {
        "agent_id": agent_id,
        "provider": provider,
        "model": model,
        "returncode": rc,
        "detenido_por_tope": detenido,
        "detenido_por_iteraciones": detenido_iter,
        "costo_usd": costo,
        "tope_usd": tope_efectivo,
        "flujo": flujo,
        "max_iteraciones": limite_iter,
        "tope_flujo_usd": tope_flujo,
        "stdout": stdout,
        "stderr": stderr,
    }
    if detenido:
        resultado["estado"] = "detenido_por_tope"
    elif detenido_iter:
        resultado["estado"] = "detenido_por_iteraciones"
    elif vencido:
        resultado["timeout"] = True
        resultado["estado"] = "detenido_por_timeout"
    return _con_nombre_operativo(resultado, agent_id)


# --- Compatibilidad: gateway de delegacion legado ---

@log_execution
def delegar_tarea_run_task(agent_id, task, run_mode="sync"):
    """Proxy legacy: resuelve el modelo del rol y delega (sin lanzar proceso)."""
    provider, model, prioridad = resolver_modelo_rol(agent_id)
    logger.info(
        f"Delegando a '{agent_id}' | modelo={provider}/{model} | prioridad={prioridad} "
        f"| run_mode={run_mode}"
    )
    return {"agent_id": agent_id, "provider": provider, "model": model, "task": task}


@log_execution
def broadcast_mensaje(subject, body):
    """Proxy para team_broadcast"""
    # Aquí iría la llamada real al sistema


@log_execution
def enviar_mensaje_agente(to_agent_id, subject, body):
    """Proxy para team_send_message"""
    # Aquí iría la llamada real al sistema


def _main(argv=None):
    """CLI: despacha un rol FORZANDO su modelo (provider/model) via cline-cli.

    Es la via que el orquestador DEBE usar en lugar de la herramienta de equipos
    integrada. Motivo (incidente session_1796575531144_tdfnn): el runtime de equipos
    hereda el modelo de la sesion padre y NO puede fijar el del rol; por eso
    `consulta-genealogia` corria en deepseek en vez de gemini-3.5-flash-lite.
    """
    import argparse

    habilitar_utf8()  # E/S en UTF-8: evita UnicodeEncodeError cp1252 al imprimir el JSON.

    parser = argparse.ArgumentParser(
        description="Despacho de roles con modelo forzado (gobernanza de modelos)."
    )
    grupo = parser.add_mutually_exclusive_group(required=False)
    grupo.add_argument("--agent", metavar="ROL", help="ID del rol (p.ej. consulta-genealogia)")
    grupo.add_argument(
        "--auto",
        action="store_true",
        help="Enrutamiento DINAMICO por significado (src/core/enrutador.py, SSOT): infiere el rol de --task",
    )
    grupo.add_argument(
        "--monitor",
        metavar="RUTA_SALIDA",
        help=(
            "Espera acotada: vigila la salida de un despacho --detach y sale EN CUANTO aparece el "
            "evento 'done' (evita el anti-bucle del arnes por comandos de shell repetidos)"
        ),
    )
    parser.add_argument("--task", metavar="TAREA", help="Tarea a delegar (obligatoria con --agent/--auto)")
    parser.add_argument(
        "--task-file",
        metavar="RUTA",
        default=None,
        help=(
            "Archivo con el encargo: la tarea pasa a ser 'Lee y ejecuta exactamente las instrucciones "
            "de <ruta absoluta>. Sigue el circuito de tu SKILL.md.' (excluyente con --task)"
        ),
    )
    parser.add_argument("--timeout", type=int, default=0, help="Timeout en segundos (0 = sin limite)")
    parser.add_argument("--dry-run", action="store_true", help="No ejecuta; imprime el comando construido")
    parser.add_argument("--act", action="store_true", help="Modo act (requiere aprobacion) en vez de yolo")
    parser.add_argument(
        "--force",
        action="store_true",
        help="ignora la idempotencia: despacha aunque el mismo despacho ya se haya completado hace menos de 300 s",
    )
    parser.add_argument(
        "--detach",
        action="store_true",
        help="Ejecuta en segundo plano (espera acotada) para no exceder el limite del shell (~30s)",
    )
    parser.add_argument(
        "--espera",
        type=int,
        default=25,
        help="Segundos maximos a esperar en modo --detach antes de dejarlo en segundo plano",
    )
    parser.add_argument(
        "--max-espera",
        type=_max_espera_valida,
        default=25.0,
        help=(
            "Segundos maximos que --monitor espera el evento 'done' antes de devolver un estado "
            f"(0..{MAX_ESPERA_MONITOR}; el shell del orquestador corta a ~30 s, ver la nota del "
            "monitor de espera larga)"
        ),
    )
    parser.add_argument(
        "--intervalo",
        type=float,
        default=2.0,
        help="Segundos entre sondeos del archivo de salida en modo --monitor",
    )
    parser.add_argument(
        "--clave",
        default=None,
        help="Clave de idempotencia del despacho vigilado (la devuelve --detach); si falta, se deriva de RUTA_SALIDA",
    )
    parser.add_argument(
        "--compacto",
        action="store_true",
        help=(
            "Con --monitor: imprime UNA linea JSON corta (estado, completado, iteraciones, costo_usd, "
            "segundos esperados, cierre y procedencia) en vez del JSON completo indentado"
        ),
    )
    parser.add_argument(
        "--tope-usd",
        type=float,
        default=None,
        metavar="USD",
        help="Tope de costo de ESTE despacho (default: tope_usd_por_despacho de config_presupuesto.json)",
    )
    parser.add_argument(
        "--flujo",
        default=None,
        metavar="ID",
        help="Flujo al que pertenece el despacho: su gasto acumulado no puede superar tope_usd_por_flujo",
    )
    parser.add_argument(
        "--max-iteraciones",
        type=int,
        default=None,
        metavar="N",
        help=(
            "Iteraciones maximas del arbol antes de detenerlo (default: max_iteraciones_por_despacho "
            "de config_presupuesto.json). Sobreescribe la config; <= 0 desactiva el freno"
        ),
    )
    parser.add_argument(
        "--tope-flujo-usd",
        type=float,
        default=None,
        metavar="USD",
        help=(
            "Tope acumulado del flujo (default: tope_usd_por_flujo de config_presupuesto.json). "
            "Sobreescribe la config sin editarla"
        ),
    )
    args = parser.parse_args(argv)

    # Modo monitor: NO despacha; vigila una salida ya lanzada y sale en cuanto aparece `done`.
    # Es la via que el orquestador DEBE usar para no repetir comandos de shell identicos.
    if args.monitor:
        if args.compacto:
            # Encargo 29: espera barata de UNA linea (el shell del orquestador corta a 30 s).
            compacto = monitorizar_compacto(
                args.monitor,
                max_espera=args.max_espera,
                intervalo=args.intervalo,
                clave=args.clave,
            )
            print(json.dumps(compacto, ensure_ascii=False))
            if compacto.get("estado") == "procedencia_rechazada":
                print(
                    "AVISO: procedencia rechazada en el despacho vigilado "
                    f"(clave={compacto.get('clave')}): {compacto.get('procedencia')}",
                    file=sys.stderr,
                )
                return RC_PROCEDENCIA_RECHAZADA
            return 0
        resultado = monitorizar_salida(
            args.monitor,
            max_espera=args.max_espera,
            intervalo=args.intervalo,
            clave=args.clave,
        )
        print(json.dumps(resultado, ensure_ascii=False, indent=2))
        # H-7: un cierre con procedencia rechazada es un FALLO DURO tambien en el monitor (antes
        # salia con 0 y el orquestador lo daba por bueno).
        if resultado.get("estado") == "procedencia_rechazada":
            print(
                "AVISO: procedencia rechazada en el despacho vigilado "
                f"(clave={resultado.get('clave')}): "
                f"{(resultado.get('cierre') or {}).get('procedencia')}",
                file=sys.stderr,
            )
            return RC_PROCEDENCIA_RECHAZADA
        return 0

    # Validacion de los modos de despacho (--agent / --auto).
    if not (args.agent or args.auto):
        parser.error("Debe indicar --agent, --auto o --monitor")
    # --task y --task-file son mutuamente excluyentes; el archivo debe existir.
    if args.task is not None and args.task_file is not None:
        parser.error("--task y --task-file son mutuamente excluyentes")
    if args.task_file is not None:
        if not args.task_file.strip():
            parser.error("--task-file: la ruta no puede estar vacia")
        if args.auto:
            # El enrutamiento por significado necesita la CONSULTA, no la ruta de un archivo:
            # con --task-file la tarea es una instruccion fija y el ruteo elegiria mal (fail-closed).
            parser.error("--task-file requiere --agent (con --auto la consulta no estaria en la tarea)")
        ruta_encargo = Path(args.task_file).resolve()
        if not ruta_encargo.is_file():
            parser.error(f"--task-file: no existe el archivo '{args.task_file}'")
        args.task = (
            f"Lee y ejecuta exactamente las instrucciones de {ruta_encargo}. "
            f"Tu directorio de trabajo es {_ROOT}. Usa rutas relativas o dentro de esa "
            "carpeta; no hagas cd a otra carpeta. "
            "Sigue el circuito de tu SKILL.md."
        )
    if not args.task:
        parser.error("--task o --task-file es obligatorio para --agent/--auto")

    agent_id = args.agent
    decision = None
    aviso_fallback = False
    if args.auto:
        # Enrutamiento por significado (no por palabra clave). Fail-closed: el enrutador
        # solo devuelve roles registrados y enrutables (o su rol_fallback); el despacho
        # sigue pasando por la via forzada (modelo del rol) y el cortacircuito.
        from src.core.enrutador import METODO_FALLBACK, enrutar

        decision = enrutar(args.task)
        agent_id = decision.rol
        logger.info(f"Auto-ruteo: '{agent_id}' ({decision.metodo}, conf={decision.confianza:.2f})")
        # B3 (H-3): un fallback NO es un ruteo por intencion. Se hace VISIBLE al usuario:
        # aviso en stderr + `"aviso_fallback": true` en el JSON, sin cambiar el despacho.
        aviso_fallback = decision.metodo == METODO_FALLBACK
        if aviso_fallback:
            logger.warning(
                f"Enrutamiento por fallback: rol={decision.rol} "
                f"conf={decision.confianza:.2f} motivo={decision.motivo}"
            )
            top3 = ", ".join(f"{rol}={puntaje:.3f}" for rol, puntaje in decision.ranking[:3])
            print(
                "AVISO: enrutamiento por fallback -> "
                f"{decision.rol} (confianza {decision.confianza:.2f}; "
                f"motivo: {decision.motivo}; top-3: {top3})",
                file=sys.stderr,
            )

    resultado = lanzar_agente_rol(
        agent_id,
        args.task,
        timeout=args.timeout,
        json_output=True,
        dry_run=args.dry_run,
        yolo=not args.act,
        detach=args.detach,
        espera=args.espera,
        forzar=args.force,
        tope_usd=args.tope_usd,
        flujo=args.flujo,
        max_iteraciones=args.max_iteraciones,
        tope_flujo_usd=args.tope_flujo_usd,
    )
    if decision is not None:
        resultado = {**resultado, "enrutamiento": decision.a_dict()}
        if aviso_fallback:
            resultado["aviso_fallback"] = True
    print(json.dumps(resultado, ensure_ascii=False, indent=2))
    # Presupuesto agotado (S2.21): no se lanzo nada; rc 4 lo distingue de un fallo del hijo.
    if resultado.get("bloqueado_por_presupuesto"):
        print(
            "AVISO: despacho bloqueado por presupuesto "
            f"(flujo={resultado.get('flujo')}): {resultado.get('motivo')}",
            file=sys.stderr,
        )
        return 4
    # Despacho omitido por idempotencia: NO es un exito silencioso (antes salia con 0).
    if resultado.get("omitido"):
        print(
            "AVISO: despacho omitido por idempotencia "
            f"(clave={resultado.get('clave')}); no se lanzo ningun proceso.",
            file=sys.stderr,
        )
        return 3
    # Procedencia rechazada (H-7): fallo duro con codigo propio, ANTES del rc del hijo (un
    # MISMATCH con rc 0 devolvia 0 y se presentaba como exito).
    cierre = resultado.get("cierre") or {}
    if cierre.get("estado") == "procedencia_rechazada":
        print(
            "AVISO: procedencia rechazada "
            f"(rol={cierre.get('agent_id')}, clave={cierre.get('clave')}): {cierre.get('procedencia')}",
            file=sys.stderr,
        )
        return RC_PROCEDENCIA_RECHAZADA
    rc = resultado.get("returncode", 0)
    return 0 if rc == 0 else int(rc)


if __name__ == "__main__":
    sys.exit(_main())

