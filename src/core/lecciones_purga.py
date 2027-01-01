"""Lecciones semanticas antes de la purga de logs (encargo 35c, S2.29c).

Motivacion (pedido de Jeremy, 15-dic):
    La retencion (`retencion_logs --aplicar`) borra los `deleg_<tag>.*` viejos, y con ellos se
    pierde lo unico que contaban: que se intento, que fallo y como se resolvio. Antes de borrar,
    este modulo agrupa los despachos a purgar POR VERSION del changelog, arma de cada grupo un
    EXTRACTO LIMPIO (todo pasado por `redactar_linea`, tamano acotado: nunca el log crudo) y pide
    a un LLM un parrafo corto por version, que se escribe en `docs/archivo_despachos.md` bajo
    «### Lecciones (IA, revisar)» y marcado como inferencia.

Garantias (verificadas en `src/core/test_lecciones_purga.py`):
    - **Fail-closed:** si la llamada falla o el costo estimado/real supera el tope, se devuelve
      `error` y quien aplica (`retencion_logs --aplicar`) ABORTA sin borrar nada.
    - **En seco no se llama al LLM:** solo plan, grupos y costo estimado.
    - **Idempotente:** si la seccion ya tiene lecciones para ese mismo conjunto de claves, no se
      vuelve a llamar (`archivo_despachos.claves_lecciones`).
    - **Genealogia fuera:** los despachos del rol genealogico, los que tocan `GENEALOGIA_ROOT` o
      cuya linea ya dice `[omitido: contenido genealogico]` NO se envian al modelo.
    - **Costo:** modelo `@preset/ejecutor-cohere-fp8` por `guardrails_llm.llamar_llm_seguro` (la
      allowlist no se toca), tope por purga en `config_retencion_logs.json` y el costo real de la
      respuesta registrado en `finops_log` (`finops_agentes`, fail-soft, sin doble conteo).

Solo stdlib y modulos del repo. `llamar` y `registrar_costo` son inyectables: las pruebas usan un
LLM SIMULADO y no tocan la red, ni la base, ni los archivos reales.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from pathlib import Path

from src.core import archivo_despachos
from src.core.logging_config import get_logger
from src.core.qa_verificador import redactar_linea

logger = get_logger("LeccionesPurga")

# Modelo de respaldo OpenRouter del paso semantico (en la allowlist de `guardrails_llm`).
# Por defecto se invoca `agy` solo-lectura primero (`llamar_llm_agy_primero`) y solo cae aqui si falla.
MODELO = "@preset/ejecutor-cohere-fp8"
# Sistema con el que se etiqueta el costo de las lecciones en `finops_log`: NO es el espejo
# `agentes` (ese es el mismo dinero del ledger y el reporte lo excluye para no contarlo dos veces).
SISTEMA_LECCIONES = "lecciones"
# Precios del preset (US$ por millon de tokens), los mismos que cita el encargo.
PRECIO_ENTRADA_USD_POR_MILLON = 0.045
PRECIO_SALIDA_USD_POR_MILLON = 0.27
# Aproximacion conservadora caracteres -> tokens (4 caracteres por token).
CARACTERES_POR_TOKEN = 4

TOPE_USD_DEFAULT = 0.02
MAX_CARACTERES_DEFAULT = 1500
MAX_TOKENS_SALIDA_DEFAULT = 400
MAX_COMANDO = 120
MAX_ERROR = 140
MAX_RESPUESTA = 240
MAX_FALLOS = 3

# Marcadores de un comando que fallo (solo se miran las salidas de `run_commands`).
_MARCADORES_FALLO = (
    "traceback",
    "[command exited with code",
    "exit code 1",
    "no such file",
    "cannot find path",
    "not recognized",
    "modulenotfounderror",
    "error:",
)
_MARCADORES_REINTENTO = ("reintent", "retry", "retrying")

# Artefactos de un despacho: los mismos sufijos de la allowlist de `retencion_logs`.
_PATRON_DELEG = re.compile(
    r"^deleg_(?P<tag>[A-Za-z0-9_-]+)\."
    r"(?P<resto>out\.json|err\.txt|meta\.json|cierre\.json|tope\.json)$"
)

_SISTEMA = (
    "Eres un analista de operaciones. Recibes el extracto limpio de varias corridas de un "
    "sistema multiagente y devuelves UN parrafo corto (maximo 90 palabras) en espanol. "
    "Describe que se intento, que errores aparecieron y su causa probable, los cortes o "
    "reintentos y como se resolvio. Estilo: «en estas corridas se evidencio un error que tuvo "
    "que ver con X». Es una inferencia: no inventes hechos que el extracto no sostenga y no "
    "copies identificadores de sesion, claves ni datos personales."
)
_MARCA_INFERENCIA = (
    "_Inferencia de un modelo (`@preset/ejecutor-cohere-fp8`) a partir del extracto de las "
    "corridas; no esta verificada: revisala antes de confiar en ella._"
)

# --- Parametros ---------------------------------------------------------------------------


def _numero(valor, defecto: float) -> float:
    """float(valor) si es numerico; `defecto` en otro caso (no se inventan topes)."""
    try:
        return float(valor)
    except (TypeError, ValueError):
        return defecto


def _entero(valor, defecto: int) -> int:
    """int(valor) si es numerico y no negativo; `defecto` en otro caso."""
    try:
        numero = int(valor)
    except (TypeError, ValueError):
        return defecto
    return numero if numero >= 0 else defecto


def parametros(config=None) -> dict:
    """Tope de costo, tamano del extracto y salida maxima (JSON de retencion o el inyectado)."""
    from src.core import retencion_logs

    cfg = retencion_logs.cargar_config() if config is None else config
    return {
        "tope_usd": max(0.0, _numero(cfg.get("tope_costo_lecciones_usd"), TOPE_USD_DEFAULT)),
        "max_caracteres": max(
            200, _entero(cfg.get("max_caracteres_extracto"), MAX_CARACTERES_DEFAULT)
        ),
        "max_tokens_salida": max(
            50, _entero(cfg.get("max_tokens_salida_lecciones"), MAX_TOKENS_SALIDA_DEFAULT)
        ),
    }


def estimar_tokens(caracteres) -> int:
    """Tokens aproximados de un texto (caracteres / 4, redondeando hacia arriba)."""
    return max(1, math.ceil(max(0, int(caracteres)) / CARACTERES_POR_TOKEN))


def estimar_costo(caracteres_entrada, tokens_salida=MAX_TOKENS_SALIDA_DEFAULT) -> float:
    """Costo estimado en US$ del preset: entrada por caracteres, salida por su tope."""
    entrada = estimar_tokens(caracteres_entrada) * PRECIO_ENTRADA_USD_POR_MILLON / 1_000_000
    salida = max(0, int(tokens_salida)) * PRECIO_SALIDA_USD_POR_MILLON / 1_000_000
    return entrada + salida


# --- Extracto limpio de un grupo -----------------------------------------------------------


def _recortar(texto, maximo: int) -> str:
    """Texto en una linea, redactado y truncado a `maximo` caracteres."""
    limpio = redactar_linea(" ".join(str(texto or "").split())).strip()
    if len(limpio) > maximo:
        limpio = limpio[: maximo - 1].rstrip() + "…"
    return limpio


def _eventos(ruta):
    """Eventos del `deleg_<tag>.out.json` (tolera el envoltorio legado y lineas corruptas)."""
    if ruta is None:
        return []
    try:
        texto = Path(ruta).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    envoltorio = archivo_despachos._envoltorio_legado(texto)
    if envoltorio is not None:
        texto = envoltorio.get("stdout") or ""
    return list(archivo_despachos._eventos(texto))


def _comandos_que_fallaron(eventos) -> list[str]:
    """Lineas de los `run_commands` cuya salida tiene un marcador de fallo (maximo `MAX_FALLOS`)."""
    entradas: dict[str, str] = {}
    fallos: list[str] = []
    for evento in eventos:
        interior = evento.get("event") if isinstance(evento.get("event"), dict) else {}
        tipo = interior.get("type")
        if tipo == "content_start" and interior.get("contentType") == "tool":
            identificador = interior.get("toolCallId")
            if identificador and interior.get("toolName") == "run_commands":
                entradas[identificador] = _recortar(interior.get("input"), MAX_COMANDO)
            continue
        if tipo != "content_end" or interior.get("contentType") != "tool":
            continue
        if interior.get("toolName") != "run_commands":
            continue
        salida = str(interior.get("output") or "")
        if not any(marcador in salida.lower() for marcador in _MARCADORES_FALLO):
            continue
        comando = entradas.get(interior.get("toolCallId"), "comando")
        fallos.append(f"comando fallido: {comando} -> {_recortar(salida, MAX_ERROR)}")
        if len(fallos) >= MAX_FALLOS:
            break
    return fallos


def _menciones_de_reintento(eventos, archivos) -> int:
    """Cuantas veces el extracto del grupo menciona un reintento (salidas de herramientas y err)."""
    menciones = 0
    for evento in eventos:
        interior = evento.get("event") if isinstance(evento.get("event"), dict) else {}
        if interior.get("type") != "content_end":
            continue
        salida = str(interior.get("output") or interior.get("text") or "").lower()
        menciones += sum(salida.count(marcador) for marcador in _MARCADORES_REINTENTO)
    err = archivos.get("err.txt")
    if err is not None:
        try:
            texto_err = Path(err).read_text(encoding="utf-8", errors="replace").lower()
        except OSError:
            texto_err = ""
        menciones += sum(texto_err.count(marcador) for marcador in _MARCADORES_REINTENTO)
    return menciones


def _corte_por_tope(archivos):
    """Linea del `deleg_<tag>.tope.json` (corte por tope de costo), o cadena vacia."""
    ruta = archivos.get("tope.json")
    if ruta is None:
        return ""
    try:
        datos = json.loads(Path(ruta).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return "corte por tope de costo (marcador ilegible)"
    if not isinstance(datos, dict):
        return "corte por tope de costo"
    return "corte por tope de costo: estado={} costo={} tope={}".format(
        datos.get("estado"), datos.get("costo_usd"), datos.get("tope_usd")
    )


def extracto_grupo(tag, archivos, datos, max_caracteres=MAX_CARACTERES_DEFAULT, eventos=None):
    """Extracto limpio y acotado de UN despacho: errores, cortes, reintentos y respuesta final."""
    eventos = _eventos(archivos.get("out.json")) if eventos is None else eventos
    partes: list[str] = []
    final = ""
    resultado = ""
    for evento in eventos:
        interior = evento.get("event") if isinstance(evento.get("event"), dict) else {}
        if interior.get("type") == "done":
            final = interior.get("text") or final
            resultado = f"{interior.get('reason')} ({interior.get('iterations')} iteraciones)"
        if evento.get("type") == "run_result":
            final = evento.get("text") or final
            if evento.get("finishReason"):
                resultado = f"{evento.get('finishReason')} ({evento.get('iterations')} iteraciones)"
    if not resultado:
        resultado = "sin evento de cierre"
    cabecera = "corrida deleg_{} | rol={} | modelo={} | resultado={}".format(
        tag,
        datos.get("rol") or "no registrado",
        datos.get("modelo") or "no registrado",
        resultado,
    )
    partes.append(_recortar(cabecera, MAX_ERROR))
    tope = _corte_por_tope(archivos)
    if tope:
        partes.append(_recortar(tope, MAX_ERROR))
    partes.extend(_comandos_que_fallaron(eventos))
    menciones = _menciones_de_reintento(eventos, archivos)
    if menciones:
        partes.append(f"reintentos mencionados: {menciones}")
    if final:
        partes.append("respuesta final: " + _recortar(final, MAX_RESPUESTA))
    lineas: list[str] = []
    usado = 0
    for parte in partes:
        if usado and usado + len(parte) + 1 > max_caracteres:
            break
        lineas.append(parte)
        usado += len(parte) + 1
    return "\n".join(lineas)[:max_caracteres]


# --- Grupos a purgar, por version ----------------------------------------------------------


def _rol_de_grupo(archivos, datos):
    """Rol del grupo: el `agent_id` del `.meta.json` (normalizado) o el que trae la salida."""
    ruta = archivos.get("meta.json")
    rol = None
    if ruta is not None:
        try:
            meta = json.loads(Path(ruta).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            meta = None
        if isinstance(meta, dict):
            rol = meta.get("agent_id")
    return archivo_despachos._normalizar_rol(rol) or datos.get("rol")


def es_genealogia(rol, texto) -> bool:
    """True si el despacho es genealogico (rol, `GENEALOGIA_ROOT`, linea ya omitida o datos)."""
    if "genealog" in str(rol or "").lower():
        return True
    bajo = str(texto or "").lower()
    if "genealogia_root" in bajo:
        return True
    if archivo_despachos.OMITIDO.lower() in bajo:
        return True
    return archivo_despachos.es_contenido_genealogico(texto, rol)


def _archivos_por_tag(plan) -> dict[str, dict[str, Path]]:
    """{tag: {sufijo: ruta}} de todas las acciones del plan (purgables o no)."""
    grupos: dict[str, dict[str, Path]] = {}
    for accion in plan.get("acciones", []):
        casado = _PATRON_DELEG.match(Path(accion.ruta).name)
        if not casado:
            continue
        grupos.setdefault(casado.group("tag"), {})[casado.group("resto")] = Path(accion.ruta)
    return grupos


def _tags_purgables(plan) -> set[str]:
    """Tags `deleg_<tag>.*` con al menos un archivo marcado `purgar` en el plan."""
    tags: set[str] = set()
    for accion in plan.get("acciones", []):
        if accion.tipo != "purgar":
            continue
        casado = _PATRON_DELEG.match(Path(accion.ruta).name)
        if casado:
            tags.add(casado.group("tag"))
    return tags


def grupos_a_purgar(plan, config=None, fechas=None, changelog=None) -> list[dict]:
    """Grupos `deleg_<tag>.*` que el plan purgaria, con su version, rol, extracto y exclusion.

    Agrupa por VERSION del changelog: la vigente el dia del despacho (`_version_para_fecha`);
    los anteriores al primer cierre S2.x caen en la etapa anterior (`MVP`).
    """
    params = parametros(config)
    tags = _tags_purgables(plan)
    if not tags:
        return []
    archivos_por_tag = _archivos_por_tag(plan)
    changelog = (
        Path(changelog)
        if changelog is not None
        else archivo_despachos.ruta_changelog(config=config)
    )
    versiones = archivo_despachos.versiones_del_changelog(changelog)
    fechas = archivo_despachos._fechas_de_versiones() if fechas is None else fechas
    grupos: list[dict] = []
    for tag in sorted(tags):
        archivos = archivos_por_tag.get(tag, {})
        datos = archivo_despachos._datos_de_salida(archivos.get("out.json"))
        version, motivo = archivo_despachos._version_para_fecha(datos["hora"], fechas, versiones)
        rol = _rol_de_grupo(archivos, datos)
        eventos = _eventos(archivos.get("out.json"))
        extracto = extracto_grupo(tag, archivos, datos, params["max_caracteres"], eventos=eventos)
        genealogia = es_genealogia(rol, extracto)
        grupos.append(
            {
                "tag": tag,
                "clave": tag,
                "version": version,
                "motivo_version": motivo,
                "rol": rol,
                "modelo": datos["modelo"],
                "hora": datos["hora"].isoformat() if datos["hora"] else None,
                "costo_usd": datos["costo_usd"],
                "caracteres": len(extracto),
                "extracto": extracto,
                "material": bool(eventos),
                "genealogia": genealogia,
            }
        )
    return grupos


def _por_version(grupos) -> dict[str, list[dict]]:
    """{version: [grupos con material, sin genealogia y con version]} en orden de version."""
    resultado: dict[str, list[dict]] = {}
    for grupo in grupos:
        if not grupo["version"] or not grupo["material"] or grupo["genealogia"]:
            continue
        resultado.setdefault(str(grupo["version"]), []).append(grupo)
    return resultado


# --- Generacion de lecciones (con LLM simulado o real) -------------------------------------


def _prompt(grupos) -> list[dict[str, str]]:
    """Mensajes para el modelo: system fijo + extractos limpios de la version."""
    extractos = "\n\n".join(
        f"[{grupo['tag']}]\n{grupo['extracto']}" for grupo in grupos if grupo["extracto"]
    )
    return [
        {"role": "system", "content": _SISTEMA},
        {"role": "user", "content": "Corridas a analizar:\n\n" + extractos},
    ]


def _llamar_por_defecto(messages, modelo=MODELO, timeout=60):
    """Llamada real al paso semantico: `agy` solo-lectura primero, respaldo OpenRouter barato."""
    from src.core import guardrails_llm

    return guardrails_llm.llamar_llm_agy_primero(
        messages,
        modelo_respaldo=modelo,
        timeout=timeout,
        permitir_respaldo_openrouter=True,
    )


def _registrar_por_defecto(clave, agente, modelo, tokens_in, tokens_out, costo_usd, ahora=None):
    """Inserta la fila `sistema='lecciones'` del paso semantico en `finops_log` (fail-soft).

    NO usa el espejo `sistema='agentes'`: esa etiqueta es el MISMO dinero que el ledger de
    despachos y el reporte la excluye para no contarlo dos veces; el costo de las lecciones no
    esta en el ledger, asi que lleva su propio sistema (`lecciones`) y se ve en el reporte.
    La idempotencia va por `finops_claves` (misma clave = misma purga, una sola fila).
    """
    import sqlite3

    from src.core import finops_agentes, init_db

    costo = _numero(costo_usd, 0.0)
    if costo <= 0:
        return None  # sin costo real no hay fila: nunca se inventan costos
    ruta = finops_agentes.ruta_db_finops()
    if not ruta.exists():
        logger.warning(f"No se registra el costo de las lecciones '{clave}': la base {ruta} no existe")
        return None
    sello = finops_agentes.timestamp_lima(ahora)
    try:
        conexion = sqlite3.connect(ruta)
    except (sqlite3.Error, OSError) as exc:
        logger.warning(f"No se pudo abrir finops_log ({ruta}): {exc}")
        return None
    try:
        init_db.crear_tablas(conexion)
        with conexion:  # una sola transaccion: clave y fila se confirman juntas o no se confirman
            cursor = conexion.execute(
                "INSERT OR IGNORE INTO finops_claves (clave, sistema, registrado_lima) "
                "VALUES (?, ?, ?)",
                (clave, SISTEMA_LECCIONES, sello),
            )
            if cursor.rowcount == 0:
                logger.info(f"Las lecciones '{clave}' ya estaban en finops_log: no se duplica")
                return None
            conexion.execute(
                "INSERT INTO finops_log "
                "(timestamp_lima, sistema, agente, modelo, tokens_in, tokens_out, costo_usd) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    sello,
                    SISTEMA_LECCIONES,
                    agente,
                    modelo,
                    _entero(tokens_in, 0),
                    _entero(tokens_out, 0),
                    round(costo, 9),
                ),
            )
    except (sqlite3.Error, OSError) as exc:
        logger.warning(f"No se pudo registrar el costo de las lecciones '{clave}': {exc}")
        return None
    finally:
        conexion.close()
    return {
        "clave": clave,
        "sistema": SISTEMA_LECCIONES,
        "agente": agente,
        "modelo": modelo,
        "costo_usd": round(costo, 9),
        "timestamp_lima": sello,
    }


def _clave_finops(version, claves) -> str:
    """Clave estable (y unica por conjunto) de la fila de `finops_log` de unas lecciones."""
    huella = hashlib.sha1(",".join(sorted(claves)).encode("utf-8")).hexdigest()[:12]
    return f"lecciones-purga:{archivo_despachos.ancla_de(version)}:{huella}"


def _resumen_grupos(grupos) -> list[dict]:
    """Vista sin el extracto (para el informe en seco y la bitacora)."""
    return [
        {
            "tag": grupo["tag"],
            "version": grupo["version"],
            "rol": grupo["rol"],
            "modelo": grupo["modelo"],
            "caracteres": grupo["caracteres"],
            "genealogia": grupo["genealogia"],
            "material": grupo["material"],
        }
        for grupo in grupos
    ]



def generar_lecciones(
    plan,
    aplicar=False,
    archivo=None,
    changelog=None,
    config=None,
    llamar=None,
    registrar_costo=None,
    fechas=None,
    ahora=None,
):
    """Genera (o solo estima) las lecciones por version de los grupos que el plan purgaria.

    - `aplicar=False` (modo seco): NO llama al LLM; devuelve grupos y costo estimado.
    - `aplicar=True`: una llamada por version con material; escribe el parrafo en
      `docs/archivo_despachos.md`. Idempotente por conjunto de claves.
    - Fail-closed: cualquier fallo del modelo o costo por encima del tope devuelve `error` (quien
      llama debe abortar la purga). El costo real se registra en `finops_log`.
    """
    params = parametros(config)
    archivo = Path(archivo) if archivo is not None else archivo_despachos.ruta_archivo(config=config)
    changelog = (
        Path(changelog) if changelog is not None else archivo_despachos.ruta_changelog(config=config)
    )
    grupos = grupos_a_purgar(plan, config=config, fechas=fechas, changelog=changelog)
    resultado = {
        "aplicado": bool(aplicar),
        "tope_usd": params["tope_usd"],
        "max_caracteres": params["max_caracteres"],
        "grupos": _resumen_grupos(grupos),
        "omitidas": [
            {"tag": grupo["tag"], "motivo": "genealogia"}
            for grupo in grupos
            if grupo["genealogia"]
        ],
        "lecciones": [],
        "costo_estimado_usd": 0.0,
        "costo_real_usd": 0.0,
        "error": None,
    }
    por_version = _por_version(grupos)
    estimados: dict[str, float] = {}
    for version, lista in por_version.items():
        caracteres = sum(len(mensaje["content"]) for mensaje in _prompt(lista))
        estimados[version] = estimar_costo(caracteres, params["max_tokens_salida"])
    resultado["costo_estimado_usd"] = round(sum(estimados.values()), 9)
    resultado["estimado_por_version"] = {v: round(c, 9) for v, c in estimados.items()}
    if not aplicar:
        resultado["motivo"] = "modo seco: no se llama al modelo"
        return resultado
    if resultado["costo_estimado_usd"] > params["tope_usd"]:
        resultado["error"] = (
            f"costo estimado US${resultado['costo_estimado_usd']:.6f} supera el tope "
            f"US${params['tope_usd']:.6f}: no se llama al modelo ni se purga nada"
        )
        return resultado
    if not por_version:
        resultado["motivo"] = "sin grupos con material (o todos de genealogia): no se llama"
        return resultado

    llamar = llamar or _llamar_por_defecto
    registrar_costo = registrar_costo or _registrar_por_defecto
    for version in sorted(por_version):
        lista = por_version[version]
        claves = sorted(grupo["clave"] for grupo in lista)
        existentes = archivo_despachos.claves_lecciones(
            version, archivo=archivo, changelog=changelog, config=config
        )
        if existentes == claves:
            resultado["lecciones"].append(
                {"version": version, "claves": claves, "omitida": "ya hay lecciones"}
            )
            continue
        mensajes = _prompt(lista)
        caracteres = sum(len(mensaje["content"]) for mensaje in mensajes)
        try:
            respuesta = llamar(mensajes, modelo=MODELO)
        except Exception as exc:  # noqa: BLE001 - fail-closed: la purga no debe seguir
            logger.warning(f"Lecciones de {version}: la llamada al modelo fallo ({exc})")
            resultado["error"] = f"la llamada al modelo fallo para {version}: {exc}"
            return resultado
        contenido = ""
        if isinstance(respuesta, dict):
            contenido = str(respuesta.get("content") or "")
        texto = _recortar(contenido, params["max_tokens_salida"] * CARACTERES_POR_TOKEN)
        if not texto:
            resultado["error"] = f"el modelo no devolvio texto para {version}: no se purga nada"
            return resultado
        modelo_real = ""
        es_agy = False
        if isinstance(respuesta, dict):
            modelo_real = str(respuesta.get("modelo") or respuesta.get("model") or "")
            es_agy = str(respuesta.get("provider") or "").strip().lower() == "agy"
        tokens_in = estimar_tokens(caracteres)
        tokens_out = estimar_tokens(len(texto))
        costo = 0.0 if es_agy else estimar_costo(caracteres, tokens_out)
        clave_finops = _clave_finops(version, claves)
        try:
            registrar_costo(
                clave=clave_finops,
                agente="lecciones-purga",
                modelo=modelo_real or MODELO,
                tokens_in=tokens_in,
                tokens_out=tokens_out,
                costo_usd=costo,
                ahora=ahora,
            )
        except Exception as exc:  # noqa: BLE001 - el registro de costo no rompe el flujo
            logger.warning(f"No se pudo registrar el costo de las lecciones de {version}: {exc}")
        if costo > params["tope_usd"]:
            resultado["error"] = (
                f"costo real US${costo:.6f} de {version} supera el tope "
                f"US${params['tope_usd']:.6f}: no se purga nada"
            )
            return resultado
        escrito = archivo_despachos.escribir_lecciones(
            version,
            claves,
            _MARCA_INFERENCIA + "\n" + texto,
            archivo=archivo,
            changelog=changelog,
            config=config,
        )
        resultado["lecciones"].append(
            {
                "version": version,
                "claves": claves,
                "texto": texto,
                "modelo": modelo_real or MODELO,
                "tokens_in": tokens_in,
                "tokens_out": tokens_out,
                "costo_usd": round(costo, 9),
                "clave_finops": clave_finops,
                "escrito": escrito,
            }
        )
        resultado["costo_real_usd"] = round(resultado["costo_real_usd"] + costo, 9)
    return resultado



def formatear_lecciones(resultado) -> str:
    """Texto legible del paso semantico: grupos por version, exclusiones y costo."""
    if resultado is None:
        return ""
    lineas = [
        "Lecciones antes de la purga (S2.29c)",
        "Modelo: {} | tope US${:.4f} | extracto max {} caracteres".format(
            MODELO, resultado.get("tope_usd", 0.0), resultado.get("max_caracteres", 0)
        ),
        "Costo estimado: US${:.6f}".format(resultado.get("costo_estimado_usd", 0.0)),
    ]
    for version, costo in sorted(resultado.get("estimado_por_version", {}).items()):
        lineas.append(f"  {version}: US${costo:.6f}")
    for grupo in resultado.get("grupos", []):
        estado = "genealogia: NO se envia" if grupo["genealogia"] else "al modelo"
        lineas.append(
            "  deleg_{tag} | {version} | {rol} | {chars} caracteres | {estado}".format(
                tag=grupo["tag"],
                version=grupo["version"],
                rol=grupo["rol"] or "no registrado",
                chars=grupo["caracteres"],
                estado=estado,
            )
        )
    if not resultado.get("grupos"):
        lineas.append("  (ningun grupo purgable)")
    for leccion in resultado.get("lecciones", []):
        if leccion.get("omitida"):
            lineas.append(f"Lecciones {leccion['version']}: {leccion['omitida']}")
            continue
        lineas.append(
            "Lecciones {version}: US${costo:.6f} ({claves})".format(
                version=leccion["version"],
                costo=leccion.get("costo_usd", 0.0),
                claves=", ".join(leccion.get("claves", [])),
            )
        )
        lineas.append("  " + (leccion.get("texto") or ""))
    if resultado.get("costo_real_usd"):
        lineas.append("Costo real: US${:.6f}".format(resultado["costo_real_usd"]))
    if resultado.get("motivo"):
        lineas.append("Nota: " + resultado["motivo"])
    if resultado.get("error"):
        lineas.append("ERROR (fail-closed): " + resultado["error"])
    return "\n".join(lineas)
