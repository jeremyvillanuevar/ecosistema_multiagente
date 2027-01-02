"""Etapa 1 del modo consejo de `investigador-ia`: buscador multi-motor y pool comun.

Responsabilidades:
- Generar 3 o 4 variantes de consulta usando un modelo barato (`agy` Gemini low/medium gratis,
  respaldo OpenRouter barato si `agy` falla). Ese modelo SOLO genera variantes: NO filtra,
  NO resume y NO ordena resultados.
- Consultar todos los motores configurados para cada variante:
  - Google via `agy` Gemini (gratis, solo lectura).
  - OpenRouter web plugin (`exa`, `parallel` en modo `turbo`, `perplexity`) via
    `src.core.guardrails_llm.llamar_llm_seguro` (sin abrir clientes HTTP nuevos).
- Extraer URLs desde `message.annotations` (`url_citation`) o, si no existen, desde el texto
  sin inventar fuentes.
- Deduplicar por URL normalizada en un pool comun conservando `url`, `titulo`, `extracto`,
  `motores`, `variantes` y `fuentes` (procedencia completa).
- Respetar el control de presupuesto previo a cada llamada pagada y tolerar fallos parciales.
"""

from __future__ import annotations

import json
import re
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from src.core import guardrails_llm

MODELO_AGY_BUSCADOR = "gemini-helium-low"
MODELO_OPENROUTER_BUSQUEDA = guardrails_llm.OPENROUTER_RESPALDO_DEFECTO

# Costos aproximados de busqueda OpenRouter por request para estimacion previa (USD).
COSTO_BUSQUEDA_ESTIMADO: dict[str, float] = {
    "openrouter_parallel": 0.001,
    "openrouter_perplexity": 0.005,
    "openrouter_exa": 0.007,
    "google_agy": 0.0,
}

# Estimacion conservadora de tokens para una llamada corta de busqueda o variantes (USD).
COSTO_TOKENS_BUSQUEDA_ESTIMADO = 0.0003
COSTO_TOKENS_VARIANTES_ESTIMADO = 0.0002

# Orden de motores: primero gratis (`google_agy`), luego del mas barato al mas caro.
MOTORES_BUSQUEDA_DEFECTO: tuple[str, ...] = (
    "google_agy",
    "openrouter_parallel",
    "openrouter_perplexity",
    "openrouter_exa",
)

_PLUGINS_OPENROUTER: dict[str, dict[str, Any]] = {
    "openrouter_parallel": {"id": "web", "engine": "parallel", "search_mode": "turbo"},
    "openrouter_perplexity": {"id": "web", "engine": "perplexity"},
    "openrouter_exa": {"id": "web", "engine": "exa"},
}

_PARAMS_TRACKING = frozenset(
    {
        "fbclid",
        "gclid",
        "mc_cid",
        "mc_eid",
        "ref",
        "ref_src",
        "si",
    }
)

_RE_URL = re.compile(r"https?://[^\s<>'\"`\]\)]+", re.IGNORECASE)
_RE_MARKDOWN_LINK = re.compile(r"\[([^\]]{1,200})\]\((https?://[^\s\)]+)\)")

LlamadorLLM = Callable[..., Mapping[str, Any]]
RegistradorLedger = Callable[[dict[str, Any]], None]


@dataclass
class ControlPresupuesto:
    """Control thread-safe de tope duro en USD por consulta."""

    tope_usd: float = 0.10
    gastado_usd: float = 0.0
    reservado_usd: float = 0.0
    tope_alcanzado: bool = False
    motivo_detencion: str | None = None
    llamadas_pagadas: int = 0
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def reservar(self, costo_estimado: float) -> bool:
        """Reserva `costo_estimado` antes de una llamada pagada; False si superaria el tope."""
        estimado = max(0.0, float(costo_estimado))
        if estimado == 0.0:
            return True
        with self._lock:
            if self.tope_alcanzado or (self.gastado_usd + self.reservado_usd + estimado > self.tope_usd + 1e-9):
                self.tope_alcanzado = True
                self.motivo_detencion = "tope_usd"
                return False
            self.reservado_usd += estimado
            return True

    def confirmar(self, costo_estimado: float, costo_real: float | None = None) -> float:
        """Libera la reserva y consolida el costo real (o el estimado si no vino `usage.cost`)."""
        estimado = max(0.0, float(costo_estimado))
        real = estimado if costo_real is None else max(0.0, float(costo_real))
        with self._lock:
            self.reservado_usd = max(0.0, self.reservado_usd - estimado)
            self.gastado_usd += real
            if real > 0.0 or estimado > 0.0:
                self.llamadas_pagadas += 1
            if self.gastado_usd >= self.tope_usd - 1e-9 and self.tope_usd > 0:
                self.tope_alcanzado = True
                if self.motivo_detencion is None:
                    self.motivo_detencion = "tope_usd"
            return real

    def cancelar_reserva(self, costo_estimado: float) -> None:
        """Devuelve la reserva si la llamada fallo antes de ejecutarse o sin costo."""
        estimado = max(0.0, float(costo_estimado))
        with self._lock:
            self.reservado_usd = max(0.0, self.reservado_usd - estimado)


def extraer_costo_real(respuesta: Mapping[str, Any] | None) -> float | None:
    """Extrae `usage.cost` si viene numerico y no negativo en la respuesta del proveedor."""
    if not isinstance(respuesta, Mapping):
        return None
    usage = respuesta.get("usage")
    if isinstance(usage, Mapping):
        for clave in ("cost", "total_cost", "totalCost"):
            valor = usage.get(clave)
            if isinstance(valor, (int, float)) and not isinstance(valor, bool) and valor >= 0:
                return float(valor)
    valor_raiz = respuesta.get("cost")
    if isinstance(valor_raiz, (int, float)) and not isinstance(valor_raiz, bool) and valor_raiz >= 0:
        return float(valor_raiz)
    return None


def normalizar_url(url: str) -> str:
    """Normaliza una URL para deduplicacion (esquema/host en minusculas, sin fragmento ni tracking)."""
    limpia = (url or "").strip().rstrip(".,;:)")
    if not limpia:
        return ""
    partes = urlsplit(limpia)
    if partes.scheme.lower() not in ("http", "https") or not partes.netloc:
        return ""
    scheme = partes.scheme.lower()
    netloc = partes.netloc.lower()
    if (scheme == "http" and netloc.endswith(":80")) or (scheme == "https" and netloc.endswith(":443")):
        netloc = netloc.rsplit(":", 1)[0]
    path = partes.path or "/"
    if path != "/" and path.endswith("/"):
        path = path.rstrip("/")
    query_filtrada = [
        (k, v)
        for k, v in parse_qsl(partes.query, keep_blank_values=False)
        if not k.lower().startswith("utm_") and k.lower() not in _PARAMS_TRACKING
    ]
    query_filtrada.sort()
    query = urlencode(query_filtrada, doseq=True)
    return urlunsplit((scheme, netloc, path, query, ""))


def _parsear_json_suelto(texto: str) -> Any | None:
    """Intenta extraer un objeto o lista JSON de texto (tolerando cercas markdown)."""
    crudo = (texto or "").strip()
    if not crudo:
        return None
    if crudo.startswith("```"):
        lineas = crudo.splitlines()
        if len(lineas) >= 3 and lineas[-1].strip().startswith("```"):
            crudo = "\n".join(lineas[1:-1]).strip()
    try:
        return json.loads(crudo)
    except json.JSONDecodeError:
        pass
    decodificador = json.JSONDecoder()
    for idx, ch in enumerate(crudo):
        if ch in "{[":
            try:
                obj, _ = decodificador.raw_decode(crudo[idx:])
                return obj
            except json.JSONDecodeError:
                continue
    return None


def extraer_resultados_respuesta(respuesta: Mapping[str, Any]) -> list[dict[str, str]]:
    """Extrae entradas `{url, titulo, extracto}` de `annotations` (`url_citation`) o del texto."""
    resultados: list[dict[str, str]] = []
    anotaciones = respuesta.get("annotations")
    if isinstance(anotaciones, list) and anotaciones:
        for ann in anotaciones:
            if not isinstance(ann, Mapping):
                continue
            if ann.get("type") == "url_citation" and isinstance(ann.get("url_citation"), Mapping):
                cita = ann["url_citation"]
                url = str(cita.get("url") or "").strip()
                titulo = str(cita.get("title") or cita.get("titulo") or "").strip()
                extracto = str(cita.get("content") or cita.get("extracto") or cita.get("snippet") or "").strip()
            else:
                url = str(ann.get("url") or "").strip()
                titulo = str(ann.get("title") or ann.get("titulo") or "").strip()
                extracto = str(ann.get("content") or ann.get("extracto") or ann.get("snippet") or "").strip()
            if normalizar_url(url):
                resultados.append({"url": url, "titulo": titulo, "extracto": extracto})
        if resultados:
            return resultados

    contenido = str(respuesta.get("content") or "")
    if not contenido.strip():
        return []

    parsed = _parsear_json_suelto(contenido)
    items = None
    if isinstance(parsed, list):
        items = parsed
    elif isinstance(parsed, dict):
        for clave in ("resultados", "results", "fuentes", "sources", "links"):
            if isinstance(parsed.get(clave), list):
                items = parsed[clave]
                break
    if items is not None:
        for item in items:
            if not isinstance(item, Mapping):
                continue
            url = str(item.get("url") or "").strip()
            if normalizar_url(url):
                resultados.append(
                    {
                        "url": url,
                        "titulo": str(item.get("titulo") or item.get("title") or "").strip(),
                        "extracto": str(
                            item.get("extracto") or item.get("snippet") or item.get("content") or ""
                        ).strip(),
                    }
                )
        if resultados:
            return resultados

    vistos: set[str] = set()
    for titulo_md, url_md in _RE_MARKDOWN_LINK.findall(contenido):
        norm = normalizar_url(url_md)
        if norm and norm not in vistos:
            vistos.add(norm)
            resultados.append({"url": url_md.rstrip(".,;:)"), "titulo": titulo_md.strip(), "extracto": ""})

    for match in _RE_URL.findall(contenido):
        limpia = match.rstrip(".,;:)")
        norm = normalizar_url(limpia)
        if norm and norm not in vistos:
            vistos.add(norm)
            resultados.append({"url": limpia, "titulo": "", "extracto": ""})
    return resultados


def deduplicar_en_pool(registros: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Deduplica resultados por URL normalizada conservando todos los motores y variantes."""
    por_url: dict[str, dict[str, Any]] = {}
    orden: list[str] = []
    for item in registros:
        url = str(item.get("url") or "").strip()
        norm = normalizar_url(url)
        if not norm:
            continue
        titulo = str(item.get("titulo") or "").strip()
        extracto = str(item.get("extracto") or "").strip()
        motor = str(item.get("motor") or "").strip()
        variante = str(item.get("variante") or "").strip()
        if norm not in por_url:
            por_url[norm] = {
                "url": url,
                "url_normalizada": norm,
                "titulo": titulo,
                "extracto": extracto,
                "motores": [motor] if motor else [],
                "variantes": [variante] if variante else [],
                "fuentes": [{"motor": motor, "variante": variante}] if motor else [],
            }
            orden.append(norm)
        else:
            actual = por_url[norm]
            if not actual["titulo"] and titulo:
                actual["titulo"] = titulo
            if len(extracto) > len(actual["extracto"]):
                actual["extracto"] = extracto
            if motor and motor not in actual["motores"]:
                actual["motores"].append(motor)
            if variante and variante not in actual["variantes"]:
                actual["variantes"].append(variante)
            par = {"motor": motor, "variante": variante}
            if motor and par not in actual["fuentes"]:
                actual["fuentes"].append(par)
    return [por_url[k] for k in orden]


def calcular_cantidad_variantes(
    tope_usd: float,
    motores: Sequence[str] = MOTORES_BUSQUEDA_DEFECTO,
    reserva_consejo_usd: float = 0.008,
) -> int:
    """Elige 4 variantes si caben en el tope con los motores pagados; si no, usa 3."""
    costo_por_variante = sum(
        COSTO_BUSQUEDA_ESTIMADO.get(m, 0.0) + (COSTO_TOKENS_BUSQUEDA_ESTIMADO if m != "google_agy" else 0.0)
        for m in motores
    )
    if costo_por_variante <= 0.0:
        return 4
    if 4 * costo_por_variante + reserva_consejo_usd <= tope_usd + 1e-9:
        return 4
    return 3


def generar_variantes(
    pregunta: str,
    *,
    cantidad: int = 3,
    presupuesto: ControlPresupuesto,
    llamar_llm: LlamadorLLM | None = None,
    registrar_ledger: RegistradorLedger | None = None,
    modelo_agy: str = MODELO_AGY_BUSCADOR,
    modelo_respaldo: str = MODELO_OPENROUTER_BUSQUEDA,
    timeout: int = 45,
) -> tuple[list[str], dict[str, Any]]:
    """Genera 3 o 4 variantes de consulta. Solo genera variantes; no filtra ni ordena."""
    objetivo = max(3, min(4, int(cantidad)))
    invocar = guardrails_llm.llamar_llm_seguro if llamar_llm is None else llamar_llm
    mensajes = [
        {
            "role": "system",
            "content": (
                "Eres un generador de variantes de busqueda. "
                f"Devuelve UNICAMENTE un JSON valido con una lista de exactamente {objetivo} "
                "variantes cortas de busqueda para la pregunta dada. "
                "NO resumas, NO filtres ni ordenes resultados. Formato: {\"variantes\": [\"...\"]}."
            ),
        },
        {"role": "user", "content": pregunta},
    ]

    meta: dict[str, Any] = {"motor": "agy", "modelo": modelo_agy, "costo_usd": 0.0, "fallback": False}
    respuesta: Mapping[str, Any] | None = None
    try:
        respuesta = invocar(mensajes, model=modelo_agy, timeout=timeout, temperature=0.2)
        if registrar_ledger:
            registrar_ledger(
                {
                    "etapa": "buscador_variantes",
                    "motor": "agy",
                    "modelo": modelo_agy,
                    "costo_usd": 0.0,
                    "estado": "completado",
                }
            )
    except Exception as exc:  # noqa: BLE001 - fallback controlado a modelo barato permitido
        meta["fallo_agy"] = type(exc).__name__
        if presupuesto.reservar(COSTO_TOKENS_VARIANTES_ESTIMADO):
            try:
                respuesta = invocar(
                    mensajes,
                    model=modelo_respaldo,
                    timeout=timeout,
                    temperature=0.2,
                    max_tokens=160,
                )
                real = presupuesto.confirmar(
                    COSTO_TOKENS_VARIANTES_ESTIMADO,
                    extraer_costo_real(respuesta),
                )
                meta.update({"motor": "openrouter", "modelo": modelo_respaldo, "costo_usd": real, "fallback": True})
                if registrar_ledger:
                    registrar_ledger(
                        {
                            "etapa": "buscador_variantes",
                            "motor": "openrouter",
                            "modelo": modelo_respaldo,
                            "costo_usd": real,
                            "estado": "completado",
                        }
                    )
            except Exception as exc_or:  # noqa: BLE001
                presupuesto.cancelar_reserva(COSTO_TOKENS_VARIANTES_ESTIMADO)
                meta["fallo_respaldo"] = type(exc_or).__name__
        else:
            meta["motivo"] = "tope_usd"

    variantes = _extraer_lista_variantes(respuesta, objetivo)
    if not variantes:
        variantes = [pregunta.strip()]
    return variantes[:objetivo], meta


def _extraer_lista_variantes(respuesta: Mapping[str, Any] | None, limite: int) -> list[str]:
    if not isinstance(respuesta, Mapping):
        return []
    contenido = str(respuesta.get("content") or "").strip()
    if not contenido:
        return []
    parsed = _parsear_json_suelto(contenido)
    candidatas: list[str] = []
    if isinstance(parsed, list):
        candidatas = [str(x).strip() for x in parsed if isinstance(x, str) and x.strip()]
    elif isinstance(parsed, dict) and isinstance(parsed.get("variantes"), list):
        candidatas = [str(x).strip() for x in parsed["variantes"] if isinstance(x, str) and x.strip()]
    else:
        for linea in contenido.splitlines():
            limpia = re.sub(r"^\s*(?:[-*]|\d+[.)])\s*", "", linea).strip().strip('"')
            if limpia:
                candidatas.append(limpia)
    unicas: list[str] = []
    vistos: set[str] = set()
    for v in candidatas:
        clave = v.lower()
        if clave not in vistos:
            vistos.add(clave)
            unicas.append(v)
    return unicas[:limite]


def ejecutar_busqueda(
    pregunta: str,
    *,
    presupuesto: ControlPresupuesto,
    motores: Sequence[str] = MOTORES_BUSQUEDA_DEFECTO,
    llamar_llm: LlamadorLLM | None = None,
    registrar_ledger: RegistradorLedger | None = None,
    modelo_agy: str = MODELO_AGY_BUSCADOR,
    modelo_openrouter: str = MODELO_OPENROUTER_BUSQUEDA,
    timeout: int = 60,
) -> dict[str, Any]:
    """Ejecuta Etapa 1 completa: genera variantes, consulta todos los motores y arma el pool."""
    invocar = guardrails_llm.llamar_llm_seguro if llamar_llm is None else llamar_llm
    n_variantes = calcular_cantidad_variantes(presupuesto.tope_usd, motores)
    variantes, meta_variantes = generar_variantes(
        pregunta,
        cantidad=n_variantes,
        presupuesto=presupuesto,
        llamar_llm=invocar,
        registrar_ledger=registrar_ledger,
        modelo_agy=modelo_agy,
        modelo_respaldo=modelo_openrouter,
        timeout=timeout,
    )

    registros_crudos: list[dict[str, Any]] = []
    motores_usados: list[str] = []
    motores_fallidos: list[dict[str, str]] = []

    for motor in motores:
        es_pagado = motor != "google_agy"
        for variante in variantes:
            if es_pagado:
                estimado = COSTO_BUSQUEDA_ESTIMADO.get(motor, 0.005) + COSTO_TOKENS_BUSQUEDA_ESTIMADO
                if not presupuesto.reservar(estimado):
                    if registrar_ledger:
                        registrar_ledger(
                            {
                                "etapa": "buscador",
                                "motor": motor,
                                "modelo": modelo_openrouter,
                                "costo_usd": 0.0,
                                "estado": "omitido_tope_usd",
                                "motivo": "tope_usd",
                            }
                        )
                    break
            else:
                estimado = 0.0

            try:
                if motor == "google_agy":
                    mensajes = [
                        {
                            "role": "system",
                            "content": (
                                "Modo solo lectura. Busca en Google informacion sobre la consulta "
                                "y devuelve UNICAMENTE JSON: "
                                '{"resultados": [{"url": "...", "titulo": "...", "extracto": "..."}]}. '
                                "No inventes URLs ni escribas archivos."
                            ),
                        },
                        {"role": "user", "content": variante},
                    ]
                    resp = invocar(mensajes, model=modelo_agy, timeout=timeout, temperature=0.0)
                    costo = 0.0
                    modelo_usado = modelo_agy
                else:
                    plugin = _PLUGINS_OPENROUTER.get(motor)
                    if plugin is None:
                        raise ValueError(f"Motor de busqueda desconocido: {motor}")
                    mensajes = [
                        {
                            "role": "system",
                            "content": (
                                "NO redactes un informe. Solo ejecuta la busqueda web y devuelve "
                                "una lista breve de las URLs encontradas con titulo."
                            ),
                        },
                        {"role": "user", "content": variante},
                    ]
                    resp = invocar(
                        mensajes,
                        model=modelo_openrouter,
                        timeout=timeout,
                        temperature=0.0,
                        max_tokens=200,
                        extra={"plugins": [plugin]},
                    )
                    costo = presupuesto.confirmar(estimado, extraer_costo_real(resp))
                    modelo_usado = modelo_openrouter

                if motor not in motores_usados:
                    motores_usados.append(motor)
                if registrar_ledger:
                    registrar_ledger(
                        {
                            "etapa": "buscador",
                            "motor": motor,
                            "modelo": modelo_usado,
                            "costo_usd": costo,
                            "estado": "completado",
                        }
                    )
                for item in extraer_resultados_respuesta(resp):
                    registros_crudos.append(
                        {
                            "url": item["url"],
                            "titulo": item["titulo"],
                            "extracto": item["extracto"],
                            "motor": motor,
                            "variante": variante,
                        }
                    )
            except Exception as exc:  # noqa: BLE001 - un motor fallido no aborta el resto
                if es_pagado:
                    presupuesto.cancelar_reserva(estimado)
                motores_fallidos.append(
                    {
                        "motor": motor,
                        "motivo": type(exc).__name__,
                    }
                )
                if registrar_ledger:
                    registrar_ledger(
                        {
                            "etapa": "buscador",
                            "motor": motor,
                            "modelo": modelo_agy if motor == "google_agy" else modelo_openrouter,
                            "costo_usd": 0.0,
                            "estado": "fallido",
                            "motivo": type(exc).__name__,
                        }
                    )

    pool = deduplicar_en_pool(registros_crudos)
    return {
        "variantes": variantes,
        "meta_variantes": meta_variantes,
        "pool": pool,
        "motores_usados": motores_usados,
        "motores_fallidos": motores_fallidos,
    }
