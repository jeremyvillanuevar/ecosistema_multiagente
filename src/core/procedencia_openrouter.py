"""Procedencia del modelo REAL del lado de OpenRouter (F3 del roadmap de procedencia, US0).

Motivacion:
    F1 separo la evidencia `verificada` (`run_result`/`agent_event`) de la `declarativa`
    (`origen=forzado`, cuyo MATCH es tautologico). F2 midio que el hook `PreToolUse` de Cline NO
    trae el modelo en su payload, asi que la sesion de escritorio no se puede verificar por esa
    via. F3 ataca el problema desde el otro lado: preguntarle a OPENROUTER cual fue el modelo real
    detras de un alias `@preset/<slug>`.

Compuerta del paso 0 (medida el 20-dic-2026, hora de Lima): las DOS vias existen.

    (a) `GET /api/v1/generation?id=<id>` devuelve el registro de UNA generacion:
        `data.model` (permaslug real), `data.provider_name`, `data.total_cost`, `data.preset_id`
        y `data.provider_responses[].model_permaslug`. Requiere un id de generacion, que solo se
        obtiene de una respuesta de `chat/completions` (gasta tokens).
    (b) `GET /api/v1/presets/<slug>` devuelve `data.designated_version.config.model` y
        `config.provider` (`only`, `quantizations`, `allow_fallbacks`): el modelo CONFIGURADO
        detras del alias, sin gastar un token. Es la via barata y determinista.

Dos alcances que NO se pueden confundir (por eso `Resolucion.alcance`):
    - `configurado` (fuente `openrouter_preset`): a que modelo apunta HOY el alias.
    - `servido`     (fuente `openrouter_generacion`): que modelo sirvio UNA peticion concreta.
    Lo primero no prueba lo segundo: un preset puede cambiar de modelo sin que cambie el alias.

Reglas duras:
    - La llave se obtiene SOLO con `src/core/llaves_proposito.leer_llave` (jamas hardcodeada,
      jamas leida de `.env` aqui) y NUNCA se imprime, se registra ni aparece en un error.
    - Fail-closed: si no se puede verificar, `Resolucion.verificado` es False y hay `motivo`;
      JAMAS se devuelve `verificado` por defecto.
    - Sin dependencias nuevas (`urllib` de la biblioteca estandar), sin daemon, sin estado y sin
      escrituras: este modulo es SOLO LECTURA.
    - NO invoca un modelo (no usa `chat/completions`): lee la contabilidad de OpenRouter, asi que
      la allowlist de `guardrails_llm` no aplica aqui.

Uso:
    python -m src.core.procedencia_openrouter --modelo "@preset/ejecutor-cohere-fp8"
    python -m src.core.procedencia_openrouter --modelo "@preset/ejecutor-cohere-fp8" --json
    python -m src.core.procedencia_openrouter --modelo "@preset/ejecutor-cohere-fp8" --check
    python -m src.core.procedencia_openrouter --generacion gen-1797729777-lDewyVfaOjQc9UTPO30z
"""

from __future__ import annotations

import argparse
import dataclasses
import http.client
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from src.core.consola import habilitar_utf8
from src.core.gate_modelos import EVIDENCIA_SIN, EVIDENCIA_VERIFICADA
from src.core.llaves_proposito import (
    PROPOSITO_PRUEBAS_JUEZ,
    LlavePropositoError,
    PropositoDesconocidoError,
    leer_llave,
)

URL_BASE = "https://openrouter.ai/api/v1"
RUTA_PRESET = "/presets/{slug}"
RUTA_GENERACION = "/generation"
PREFIJO_PRESET = "@preset/"

# De donde salio el modelo real (campo `fuente`).
FUENTE_PRESET = "openrouter_preset"
FUENTE_GENERACION = "openrouter_generacion"
# Que prueba esa fuente (campo `alcance`).
ALCANCE_CONFIGURADO = "configurado"
ALCANCE_SERVIDO = "servido"

TIMEOUT_POR_DEFECTO = 20.0

# Motivos por codigo HTTP (fuente: https://openrouter.ai/docs/api-reference/errors).
MOTIVOS_HTTP: dict[int, str] = {
    401: "no autorizado (401): la llave del proposito no sirve para leer la API",
    402: "creditos insuficientes (402)",
    404: "no encontrado (404): el registro pedido no existe o aun no esta disponible",
    408: "tiempo agotado del servicio (408)",
    429: "limite de tasa (429)",
    502: "modelo caido o respuesta invalida (502)",
    503: "ningun proveedor cumple el ruteo pedido (503)",
}

# Redaccion: mismo espiritu que `procedencia_reporte.redactar` (no se importa para no acoplar los
# dos modulos) pero mas estricta: ademas de `clave=valor` cubre `Bearer <token>` y cualquier
# token con forma de clave de proveedor (`sk-...`), que el patron generico dejaba pasar.
_PATRON_BEARER = re.compile(r"(?i)\b(bearer)\s+([^\s,;\"']+)")
_PATRON_TOKEN = re.compile(r"\bsk-[A-Za-z0-9_-]{8,}")
_PATRON_SECRETO = re.compile(
    r"(?i)\b(token|key|secret|password|passwd|apikey|api_key|authorization|bearer)\b"
    r"(\s*[=:]\s*|\s+)(\S+)"
)
_REDACTADO = "***"
_MAX_TEXTO = 200


def redactar(texto: Any) -> str:
    """Redacta credenciales de un texto y lo acota a `_MAX_TEXTO` caracteres."""
    limpio = _PATRON_BEARER.sub(lambda m: f"{m.group(1)} {_REDACTADO}", str(texto or ""))
    limpio = _PATRON_TOKEN.sub(_REDACTADO, limpio)
    limpio = _PATRON_SECRETO.sub(lambda m: f"{m.group(1)}{m.group(2)}{_REDACTADO}", limpio)
    return limpio[:_MAX_TEXTO]



# --- Transporte y cliente (inyectables: las pruebas NO tocan la red) ------------------------


@dataclass(frozen=True)
class Respuesta:
    """Respuesta cruda del cliente: `estado` HTTP (None si no hubo) y cuerpo ya interpretado."""

    estado: int | None
    cuerpo: dict[str, Any]
    error: str = ""


def _json(crudo: Any) -> dict[str, Any]:
    """Cuerpo JSON como dict; `{}` si viene vacio, no es UTF-8, no es JSON o no es un objeto."""
    if not crudo:
        return {}
    try:
        datos = json.loads(crudo)
    except (json.JSONDecodeError, UnicodeDecodeError, TypeError):
        return {}
    return datos if isinstance(datos, dict) else {}


def transporte_urllib(url: str, cabeceras: dict[str, str], timeout: float) -> tuple[int | None, bytes]:
    """Transporte real (biblioteca estandar): (estado HTTP, cuerpo crudo).

    Un `HTTPError` es una RESPUESTA del servicio (con su codigo y su cuerpo), no un fallo de red:
    se devuelve como tal para que el llamador distinga 401/402/429/502/503 de un timeout.
    """
    peticion = urllib.request.Request(url, headers=cabeceras)
    try:
        with urllib.request.urlopen(peticion, timeout=timeout) as respuesta:
            return respuesta.status, respuesta.read()
    except urllib.error.HTTPError as error:
        # El HTTPError es un objeto de respuesta abierto (hereda de `addinfourl`): hay que cerrarlo
        # SIEMPRE, aunque `read()` falle, para no dejar el socket colgado.
        try:
            return error.code, error.read()
        finally:
            error.close()


class ClienteOpenRouter:
    """Cliente minimo y SOLO LECTURA de la API de OpenRouter.

    Inyectable en las tres piezas que importan para las pruebas: `transporte` (no se toca la red),
    `obtener_clave` (no se lee la llave) y `timeout`. La llave se resuelve en cada peticion con
    `llaves_proposito.leer_llave` y vive solo en la cabecera: no se guarda, no se imprime y no
    viaja en ningun mensaje de error.
    """

    def __init__(
        self,
        proposito: str | None = None,
        obtener_clave: Callable[[str], str] | None = None,
        transporte: Callable[[str, dict[str, str], float], tuple[int | None, bytes]] | None = None,
        timeout: float = TIMEOUT_POR_DEFECTO,
        url_base: str = URL_BASE,
    ) -> None:
        self.proposito = proposito or PROPOSITO_PRUEBAS_JUEZ
        self._obtener_clave = obtener_clave
        self._transporte = transporte or transporte_urllib
        self.timeout = timeout
        self.url_base = url_base

    def clave(self) -> str:
        """Llave del proposito (fail-closed si falta: el error nombra la ruta, nunca el valor)."""
        proveedor = self._obtener_clave or leer_llave
        return proveedor(self.proposito)

    def obtener(self, ruta: str, parametros: dict[str, str] | None = None) -> Respuesta:
        """GET de `ruta` con la llave del proposito. Nunca lanza por red ni por llave ausente."""
        url = f"{self.url_base}{ruta}"
        if parametros:
            url = f"{url}?{urllib.parse.urlencode(parametros)}"
        try:
            clave = self.clave()
        except (LlavePropositoError, PropositoDesconocidoError) as exc:
            return Respuesta(None, {}, f"sin llave del proposito '{self.proposito}': {exc}")
        cabeceras = {"Authorization": f"Bearer {clave}", "Accept": "application/json"}
        try:
            estado, crudo = self._transporte(url, cabeceras, self.timeout)
        except OSError as exc:  # URLError, timeout de socket y demas fallos de red
            return Respuesta(None, {}, f"sin respuesta del servicio ({type(exc).__name__})")
        except http.client.HTTPException as exc:
            # `IncompleteRead`/`BadStatusLine` NO son OSError: se escapan desde el transporte real
            # a mitad de la lectura. El contrato «nunca lanza por red» los cubre igual.
            return Respuesta(None, {}, f"sin respuesta del servicio ({type(exc).__name__})")
        return Respuesta(estado, _json(crudo), "")


# --- Resultado ------------------------------------------------------------------------------


@dataclass(frozen=True)
class Resolucion:
    """Modelo real resuelto (o `sin_evidencia` con motivo) y de que fuente sale."""

    declarado: str = ""
    verificado: bool = False
    modelo_real: str = ""
    fuente: str = ""
    alcance: str = ""
    proveedores: tuple[str, ...] = ()
    cuantizaciones: tuple[str, ...] = ()
    permite_fallbacks: bool | None = None
    proveedor_real: str = ""
    generacion_id: str = ""
    preset_id: str = ""
    costo_usd: float | None = None
    estado_http: int | None = None
    motivo: str = ""

    @property
    def evidencia(self) -> str:
        """Clase de evidencia con los MISMOS nombres que `gate_modelos`."""
        return EVIDENCIA_VERIFICADA if self.verificado else EVIDENCIA_SIN

    def a_dict(self) -> dict[str, Any]:
        """Representacion serializable (todo texto redactado)."""
        return {
            "declarado": redactar(self.declarado),
            "verificado": self.verificado,
            "evidencia": self.evidencia,
            "modelo_real": redactar(self.modelo_real),
            "fuente": self.fuente,
            "alcance": self.alcance,
            "proveedores": [redactar(p) for p in self.proveedores],
            "cuantizaciones": [redactar(c) for c in self.cuantizaciones],
            "permite_fallbacks": self.permite_fallbacks,
            "proveedor_real": redactar(self.proveedor_real),
            "generacion_id": redactar(self.generacion_id),
            "preset_id": redactar(self.preset_id),
            "costo_usd": self.costo_usd,
            "estado_http": self.estado_http,
            "motivo": redactar(self.motivo),
        }


# --- Resolucion del modelo real -------------------------------------------------------------


def slug_de_preset(declarado: str) -> str | None:
    """Slug del alias (`@preset/<slug>` o `<modelo>@preset/<slug>`); None si no es un preset.

    Rechaza los slugs con `/` o `..`: el slug se interpola en la RUTA de la peticion autenticada,
    asi que `@preset/../credits` pediria otra ruta del mismo host con la misma llave. Un slug
    rechazado devuelve None, que aguas arriba significa «no es un alias de preset».
    """
    texto = str(declarado or "").strip()
    posicion = texto.find(PREFIJO_PRESET)
    if posicion < 0:
        return None
    slug = texto[posicion + len(PREFIJO_PRESET) :].strip().strip("/")
    if not slug or "/" in slug or ".." in slug:
        return None
    return slug


def motivo_http(estado: int | None) -> str:
    """Motivo legible de un estado HTTP (explicito para 401/402/408/429/502/503)."""
    if estado is None:
        return "sin respuesta del servicio"
    return MOTIVOS_HTTP.get(estado, f"respuesta HTTP {estado} sin datos utiles")


def _textos(valor: Any) -> tuple[str, ...]:
    """Tupla de textos no vacios de una lista JSON (cualquier otra forma da tupla vacia).

    Exige `isinstance(item, str)`: un `null` de la API se convertiria en `"None"` con `str()`, y
    ese texto falso acabaria como si fuera un proveedor o una cuantizacion real.
    """
    if not isinstance(valor, list):
        return ()
    return tuple(item.strip() for item in valor if isinstance(item, str) and item.strip())


def _numero(valor: Any) -> float | None:
    """Numero JSON como float (excluye bool y textos); None si no es un numero."""
    if isinstance(valor, bool) or not isinstance(valor, (int, float)):
        return None
    return float(valor)


def resolver_preset(declarado: str, cliente: ClienteOpenRouter | None = None) -> Resolucion:
    """Modelo CONFIGURADO detras del alias `@preset/<slug>` (`GET /api/v1/presets/<slug>`).

    Fail-closed: sin respuesta, con un HTTP de error, con un cuerpo que no se puede interpretar o
    sin `config.model`, devuelve `verificado=False` con `motivo`. No gasta tokens.
    """
    slug = slug_de_preset(declarado)
    if slug is None:
        return Resolucion(
            declarado=declarado,
            motivo=f"'{redactar(declarado)}' no es un alias {PREFIJO_PRESET}<slug>",
        )
    api = cliente if cliente is not None else ClienteOpenRouter()
    respuesta = api.obtener(RUTA_PRESET.format(slug=urllib.parse.quote(slug, safe="")))
    if respuesta.estado is None:
        return Resolucion(declarado=declarado, motivo=respuesta.error or motivo_http(None))
    if respuesta.estado != 200:
        return Resolucion(
            declarado=declarado,
            estado_http=respuesta.estado,
            motivo=motivo_http(respuesta.estado),
        )
    datos = respuesta.cuerpo.get("data")
    version = datos.get("designated_version") if isinstance(datos, dict) else None
    config = version.get("config") if isinstance(version, dict) else None
    modelo = config.get("model") if isinstance(config, dict) else None
    if not isinstance(modelo, str) or not modelo.strip():
        return Resolucion(
            declarado=declarado,
            estado_http=200,
            motivo="la respuesta del preset no informa 'config.model'",
        )
    proveedor = config.get("provider")
    proveedor = proveedor if isinstance(proveedor, dict) else {}
    fallbacks = proveedor.get("allow_fallbacks")
    return Resolucion(
        declarado=declarado,
        verificado=True,
        modelo_real=modelo.strip(),
        fuente=FUENTE_PRESET,
        alcance=ALCANCE_CONFIGURADO,
        proveedores=_textos(proveedor.get("only")),
        cuantizaciones=_textos(proveedor.get("quantizations")),
        permite_fallbacks=fallbacks if isinstance(fallbacks, bool) else None,
        estado_http=200,
        motivo=(
            "modelo configurado del preset: dice a que apunta HOY el alias, "
            "no que modelo sirvio una peticion concreta"
        ),
    )


def resolver_generacion(generacion_id: str, cliente: ClienteOpenRouter | None = None) -> Resolucion:
    """Modelo que SIRVIO una generacion concreta (`GET /api/v1/generation?id=<id>`).

    El registro puede tardar en estar disponible: medido el 20-dic-2026, la consulta inmediata
    devolvio 404 y el mismo id respondio 200 unos segundos despues. Un 404 aqui es
    `sin_evidencia` (fail-closed), no un fallo del modulo.
    """
    identificador = str(generacion_id or "").strip()
    if not identificador:
        return Resolucion(motivo="falta el id de generacion")
    api = cliente if cliente is not None else ClienteOpenRouter()
    respuesta = api.obtener(RUTA_GENERACION, {"id": identificador})
    if respuesta.estado is None:
        return Resolucion(
            declarado=identificador,
            generacion_id=identificador,
            motivo=respuesta.error or motivo_http(None),
        )
    if respuesta.estado != 200:
        return Resolucion(
            declarado=identificador,
            generacion_id=identificador,
            estado_http=respuesta.estado,
            motivo=motivo_http(respuesta.estado),
        )
    datos = respuesta.cuerpo.get("data")
    if not isinstance(datos, dict) or not datos:
        return Resolucion(
            declarado=identificador,
            generacion_id=identificador,
            estado_http=200,
            motivo="respuesta sin datos interpretables (JSON vacio o invalido)",
        )
    modelo = datos.get("model")
    if not isinstance(modelo, str) or not modelo.strip():
        return Resolucion(
            declarado=identificador,
            generacion_id=identificador,
            estado_http=200,
            motivo="el registro de la generacion no informa 'model'",
        )
    proveedor = datos.get("provider_name")
    costo = _numero(datos.get("total_cost"))
    if costo is None:
        costo = _numero(datos.get("usage"))
    return Resolucion(
        declarado=identificador,
        verificado=True,
        modelo_real=modelo.strip(),
        fuente=FUENTE_GENERACION,
        alcance=ALCANCE_SERVIDO,
        proveedor_real=str(proveedor).strip() if isinstance(proveedor, str) else "",
        generacion_id=identificador,
        preset_id=str(datos.get("preset_id") or ""),
        costo_usd=costo,
        estado_http=200,
        motivo="modelo que sirvio la generacion segun la contabilidad de OpenRouter",
    )


def verificar(
    declarado: str,
    generacion_id: str | None = None,
    cliente: ClienteOpenRouter | None = None,
) -> Resolucion:
    """Resuelve el modelo real de `declarado`. Sin fuente de verificacion => `sin_evidencia`.

    Prioridad: si hay `generacion_id` se usa esa via (alcance `servido`, la evidencia mas fuerte);
    si no, el alias `@preset/<slug>` (alcance `configurado`). Cualquier otra referencia no tiene
    fuente en OpenRouter: se devuelve `sin_evidencia` con el motivo, nunca `verificado`.

    El `generacion_id` se normaliza con `strip()`: un id de solo espacios es AUSENTE, no una via.
    Y la `Resolucion` devuelta conserva el `declarado` original (la dataclass es frozen, se copia
    con `dataclasses.replace`): quien pidio `--modelo X --generacion Y` sigue viendo X, aunque el
    id de generacion viaje aparte en `generacion_id`.
    """
    identificador = str(generacion_id or "").strip()
    if identificador:
        resolucion = resolver_generacion(identificador, cliente)
        if str(declarado or "").strip():
            return dataclasses.replace(resolucion, declarado=declarado)
        return resolucion
    if slug_de_preset(declarado) is not None:
        return resolver_preset(declarado, cliente)
    return Resolucion(
        declarado=declarado,
        motivo=f"sin fuente de verificacion: ni alias {PREFIJO_PRESET}<slug> ni id de generacion",
    )


# --- Salida ---------------------------------------------------------------------------------


def formatear(resolucion: Resolucion) -> str:
    """Resolucion legible: declarado, clase de evidencia, modelo real (o motivo)."""
    lineas = [
        "PROCEDENCIA OPENROUTER (fuente externa, solo lectura)",
        f"DECLARADO: {redactar(resolucion.declarado)}",
        f"EVIDENCIA: {resolucion.evidencia}",
    ]
    if resolucion.verificado:
        lineas.append(f"MODELO REAL: {redactar(resolucion.modelo_real)}")
        lineas.append(f"ALCANCE: {resolucion.alcance} (fuente {resolucion.fuente})")
        if resolucion.proveedores:
            permitidos = ", ".join(redactar(p) for p in resolucion.proveedores)
            lineas.append(f"PROVEEDORES PERMITIDOS: {permitidos}")
        if resolucion.cuantizaciones:
            cuantizaciones = ", ".join(redactar(c) for c in resolucion.cuantizaciones)
            lineas.append(f"CUANTIZACIONES: {cuantizaciones}")
        if resolucion.permite_fallbacks is not None:
            estado = "permitidos" if resolucion.permite_fallbacks else "prohibidos"
            lineas.append(f"FALLBACKS: {estado}")
        if resolucion.proveedor_real:
            lineas.append(f"PROVEEDOR QUE SIRVIO: {redactar(resolucion.proveedor_real)}")
        if resolucion.generacion_id:
            lineas.append(f"GENERACION: {redactar(resolucion.generacion_id)}")
        if resolucion.costo_usd is not None:
            lineas.append(f"COSTO REGISTRADO: US${resolucion.costo_usd:.8f}")
    lineas.append(f"MOTIVO: {redactar(resolucion.motivo)}")
    return "\n".join(lineas)


def resolucion_json(resolucion: Resolucion) -> str:
    """UNA sola linea JSON parseable con la resolucion completa (textos redactados)."""
    return json.dumps(resolucion.a_dict(), ensure_ascii=False)


def main(argv: list[str] | None = None) -> int:
    """CLI: resolucion legible (o `--json`), con `--check` como compuerta (0 solo si verificado)."""
    habilitar_utf8()
    parser = argparse.ArgumentParser(
        description=(
            "Modelo REAL detras de un alias @preset/<slug> o de una generacion, segun la API de "
            "OpenRouter. SOLO LECTURA y fail-closed: sin evidencia devuelve sin_evidencia."
        ),
    )
    parser.add_argument("--modelo", default=None, help="Referencia declarada (p.ej. @preset/<slug>).")
    parser.add_argument(
        "--generacion",
        default=None,
        help="Id de generacion (gen-...) para saber que modelo la sirvio.",
    )
    parser.add_argument(
        "--proposito",
        default=PROPOSITO_PRUEBAS_JUEZ,
        help="Proposito de la llave en config_llaves.json (por defecto, la de pruebas).",
    )
    parser.add_argument("--timeout", type=float, default=TIMEOUT_POR_DEFECTO)
    parser.add_argument("--json", action="store_true", help="Imprime una sola linea JSON parseable.")
    parser.add_argument(
        "--check",
        action="store_true",
        help="Sale con 0 si el modelo se pudo verificar y con 1 si quedo sin evidencia.",
    )
    args = parser.parse_args(argv)
    if not args.modelo and not args.generacion:
        parser.error("indica --modelo y/o --generacion")

    cliente = ClienteOpenRouter(proposito=args.proposito, timeout=args.timeout)
    resolucion = verificar(args.modelo or "", generacion_id=args.generacion, cliente=cliente)
    print(resolucion_json(resolucion) if args.json else formatear(resolucion))
    if args.check:
        return 0 if resolucion.verificado else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())




