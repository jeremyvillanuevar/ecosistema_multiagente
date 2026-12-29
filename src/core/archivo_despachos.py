"""Archivo de despachos por version del changelog (encargo 35b, S2.29b).

Motivacion (pedido de Jeremy):
    El changelog del proyecto es la tabla de versiones de `shared/ESTADO_PROYECTO.md`
    (entradas S2.x). No habia, en cambio, un archivo que dijera QUE despachos se hicieron en
    cada version: cuanto costaron, con que modelo y que respondieron. Este modulo crea y
    mantiene `docs/archivo_despachos.md` con una seccion por entrada de version (mismo nombre y
    mismo orden que el changelog), una linea por despacho y un ancla estable por seccion.

Que escribe cada linea:
    fecha y hora de Lima, rol, modelo, costo/tokens y la respuesta final en 1-2 lineas
    (redactada con `qa_verificador.redactar_linea` y truncada a ~200 caracteres). Si el despacho
    es de genealogia o la respuesta trae indicios de datos familiares (GEDCOM, antepasados,
    apellidos de la familia, anos historicos), la respuesta se sustituye por
    `[omitido: contenido genealogico]`: nunca se copian datos de personas al archivo.

Automatico y fail-soft:
    `src.core.cierre` llama a `registrar_cierre()` al cerrar cada despacho. La version vigente
    se conoce por un valor explicito y simple: `version_vigente` en
    `src/core/config_archivo_despachos.json`, que el cierre de cada encargo actualiza al abrir
    el siguiente (documentado en el paso de cierre de `.cline/rules/flujo_autonomo.md`).
    La escritura es idempotente POR CLAVE de despacho (una linea `<!-- clave=... -->` por
    despacho: cerrar dos veces no duplica) y cualquier fallo se queda en `logger.warning` del
    cierre, que sigue igual.

Rutas:
    `ECOSISTEMA_ARCHIVO_DESPACHOS` y `ECOSISTEMA_ESTADO_PROYECTO` redirigen el archivo y el
    changelog (lo usa `conftest.py` para que ninguna prueba escriba los reales);
    `ECOSISTEMA_ARCHIVO_DESPACHOS_CONFIG` redirige el JSON de configuracion.

Backfill unico:
    `python -m src.core.archivo_despachos --backfill-purga` (en seco por defecto; `--aplicar`
    escribe) toma los grupos `deleg_<tag>.*` sin `.cierre.json` que `retencion_logs
    --solo-sin-cierre` marcaria como purgables, saca de cada `out.json` lo que haya y los
    asigna a la version del changelog vigente ese dia (cita los commits mas cercanos con
    `git log --since/--until`).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

from src.core import git_bin
from src.core.eventos import buscar_evento_done, buscar_run_result
from src.core.logging_config import get_logger
from src.core.qa_verificador import redactar_linea

logger = get_logger("ArchivoDespachos")

_RAIZ = Path(__file__).resolve().parents[2]

# Estado del ultimo intento con `git` (P2): el backfill lo publica en su resultado para que
# una degradacion por falta de git deje de ser invisible. `None` = todavia no se intento.
_GIT_ESTADO: dict | None = None
_CONFIG = Path(__file__).resolve().parent / "config_archivo_despachos.json"
RUTA_ARCHIVO_REL = "docs/archivo_despachos.md"
RUTA_CHANGELOG_REL = "shared/ESTADO_PROYECTO.md"
RUTAS_CIERRE_DEFAULT = (RUTA_ARCHIVO_REL, RUTA_CHANGELOG_REL)
_ARCHIVO_DEFAULT = _RAIZ / RUTA_ARCHIVO_REL
_CHANGELOG_DEFAULT = _RAIZ / RUTA_CHANGELOG_REL
_ENV_ARCHIVO = "ECOSISTEMA_ARCHIVO_DESPACHOS"
_ENV_CHANGELOG = "ECOSISTEMA_ESTADO_PROYECTO"
_ENV_CONFIG = "ECOSISTEMA_ARCHIVO_DESPACHOS_CONFIG"

# Lima no tiene horario de verano: offset fijo UTC-5 (misma convencion que finops_agentes).
ZONA_LIMA = timezone(timedelta(hours=-5))
# ~200 caracteres por respuesta (1-2 lineas ya colapsadas a una sola).
MAX_RESPUESTA = 200
OMITIDO = "[omitido: contenido genealogico]"
NO_REGISTRADO = "no registrado"

# Etapa anterior al primer cierre S2.x: los despachos del 6-dic no tienen version S2.x vigente
# (la primera, S2.10, se cerro el 12-dic), asi que van a esta seccion en vez de a S2.11.
VERSION_ANTERIOR = "MVP"
TITULO_ANTERIOR = "MVP (etapa anterior a S2.11)"
# Lecciones semanticas antes de la purga (S2.29c): subtitulo fijo y su marca de idempotencia.
SUBTITULO_LECCIONES = "### Lecciones (IA, revisar)"
_PATRON_LECCIONES = re.compile(r"^<!--\s*lecciones\s+claves=([^\s]*)\s*-->$")

_PATRON_ANCLA = re.compile(r'^<a id="([a-z0-9-]+)"></a>$')
_PATRON_TITULO = re.compile(r"^## (.+)$")
_PATRON_VERSION = re.compile(r"^(S2\.\d+[A-Za-z]?)\b")
_PATRON_FILA_VERSION = re.compile(r"^\|\s*(S2\.\d+[A-Za-z]?)\s+(.+?)\s*\|")
_PATRON_COSTO = re.compile(r"US\$\s*(\d+(?:\.\d+)?)")
_PATRON_CLAVE_COSTO = re.compile(r"<!--\s*clave=.+?\s+costo=([0-9.]+)\s*-->")
_PATRON_ROL = re.compile(r"\brol-[a-z0-9-]+", re.IGNORECASE)
# Identificadores de clave en URLs (p. ej. `/keys/44b8ff...`): nunca se copian al archivo.
_PATRON_URL_CLAVE = re.compile(r"(/keys/)[A-Za-z0-9_-]+")
# Identificadores internos de sesion (datos de trabajo, no de la respuesta): se tapan.
_PATRON_SESION = re.compile(r"session_[0-9A-Za-z_]+")

# Marcadores conservadores de contenido genealogico: ante la duda, se omite. Ojo: la palabra
# "genealogia" sola NO basta (una respuesta de trabajo puede nombrar el sistema de genealogia);
# si cuentan los datos: GEDCOM, parentesco, apellidos de la familia y anos historicos.
_MARCADORES_GENEALOGIA = (
    "gedcom",
    "familysearch",
    "antepasad",
    "arbol geneal",
    "árbol geneal",
    "abuel",
    "bisabuel",
    "tatarabuel",
    "padres",
    "padre es",
    "madre es",
    "bautis",
    "matrimonio",
    "defunci",
    "genealogía de",
    "genealogia de",
    "datos genealog",
    "villanueva",
    "rivera",
)

_PREAMBULO = """---
tipo: referencia
estado: vigente
fecha: {fecha}
tema: Archivo de despachos por version
resumen: Una seccion por version del changelog, con una linea por despacho cerrado (fecha de Lima, rol, modelo, costo/tokens y respuesta redactada).
---

# Archivo de despachos por version

Registro automatico (S2.29b). Una seccion por entrada de version del changelog
(`shared/ESTADO_PROYECTO.md`), con el mismo nombre y el mismo orden; cada seccion lleva un ancla
estable (`#s2-11`, `#s2-29`, ...). Debajo, una linea por despacho cerrado: fecha y hora de Lima,
rol, modelo, costo/tokens y la respuesta final en 1-2 lineas, redactada y truncada a ~200
caracteres. Los despachos de genealogia se registran como `[omitido: contenido genealogico]`.

La version vigente se fija en `src/core/config_archivo_despachos.json` (`version_vigente`) y el
cierre de cada encargo la actualiza (`.cline/rules/flujo_autonomo.md`, paso de cierre). Cada
cierre de despacho agrega su linea y actualiza `Corridas` en el changelog: **este archivo cambia
en cada cierre y entra en el commit de cierre del encargo**.

Antes de purgar un despacho, `retencion_logs --aplicar` escribe aqui un parrafo por version bajo
«### Lecciones (IA, revisar)»: es una inferencia de un modelo a partir de un extracto limpio de
las corridas (errores, cortes, reintentos y respuesta final), no una verificacion. La genealogia
no se envia al modelo. Los despachos anteriores al primer cierre S2.x viven en la seccion `MVP`.
"""


# --- Configuracion y rutas ----------------------------------------------------------------


def ruta_config() -> Path:
    """JSON de configuracion del archivo (override `ECOSISTEMA_ARCHIVO_DESPACHOS_CONFIG`)."""
    return Path(os.environ.get(_ENV_CONFIG) or _CONFIG)


def cargar_config(ruta=None) -> dict:
    """Config del archivo (`config_archivo_despachos.json`); dict vacio si falta o esta corrupto."""
    archivo = Path(ruta) if ruta is not None else ruta_config()
    try:
        datos = json.loads(archivo.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return datos if isinstance(datos, dict) else {}


def _ruta_configurada(cfg: dict, clave: str, variable: str, defecto: Path) -> Path:
    """Ruta efectiva: entorno > config (relativa a la raiz del repo) > defecto."""
    valor = os.environ.get(variable)
    if valor:
        return Path(valor)
    configurada = cfg.get(clave)
    if configurada:
        ruta = Path(configurada)
        return ruta if ruta.is_absolute() else _RAIZ / ruta
    return defecto


def ruta_archivo(config=None) -> Path:
    """Ruta de `docs/archivo_despachos.md` (o el override de entorno/config)."""
    cfg = cargar_config() if config is None else config
    return _ruta_configurada(cfg, "archivo", _ENV_ARCHIVO, _ARCHIVO_DEFAULT)


def ruta_changelog(config=None) -> Path:
    """Ruta del changelog (`shared/ESTADO_PROYECTO.md` o su override)."""
    cfg = cargar_config() if config is None else config
    return _ruta_configurada(cfg, "changelog", _ENV_CHANGELOG, _CHANGELOG_DEFAULT)


def rutas_cierre_relativas(raiz: Path | None = None, config: dict | None = None) -> tuple[str, ...]:
    """Rutas POSIX relativas al repo que escribe el cierre automatico (`archivo` y `changelog`)."""
    cfg = config
    if cfg is None:
        if raiz is not None:
            cfg_raiz = Path(raiz) / "src" / "core" / _CONFIG.name
            cfg = cargar_config(cfg_raiz) if cfg_raiz.exists() else cargar_config()
        else:
            cfg = cargar_config()
    rutas: list[str] = []
    for clave, defecto in (("archivo", RUTA_ARCHIVO_REL), ("changelog", RUTA_CHANGELOG_REL)):
        valor = str(cfg.get(clave) or "").strip() or defecto
        ruta = Path(valor)
        if ruta.is_absolute():
            if raiz is not None:
                try:
                    ruta = ruta.resolve().relative_to(Path(raiz).resolve())
                except (OSError, ValueError):
                    ruta = Path(defecto)
            else:
                ruta = Path(defecto)
        norm = ruta.as_posix()
        while norm.startswith(("./", "/")):
            norm = norm[2:] if norm.startswith("./") else norm[1:]
        if norm and norm not in rutas:
            rutas.append(norm)
    return tuple(rutas)


def version_vigente(config=None) -> str:
    """Version del changelog a la que el cierre agrega sus despachos (explicita en el JSON)."""
    cfg = cargar_config() if config is None else config
    valor = str(cfg.get("version_vigente") or "").strip()
    return valor or "S2.29"


def ancla_de(version) -> str:
    """Ancla estable de una version: `S2.11` -> `s2-11` (solo minusculas, digitos y guiones)."""
    limpio = re.sub(r"[^a-z0-9]+", "-", str(version or "").strip().lower()).strip("-")
    return limpio or "version"


def _version_de_titulo(titulo: str):
    """Version `S2.x` con la que empieza un titulo de seccion, o None."""
    casado = _PATRON_VERSION.match(titulo or "")
    return casado.group(1) if casado else None


def versiones_del_changelog(ruta=None) -> list[dict]:
    """Entradas de version del changelog en su orden: `[{version, titulo, ancla}]`.

    El changelog es la tabla de versiones de `shared/ESTADO_PROYECTO.md`; se leen las filas que
    empiezan con una version `S2.x` (las filas E3/E4 y las de otros bloques no son versiones).
    """
    archivo = Path(ruta) if ruta is not None else ruta_changelog()
    try:
        texto = archivo.read_text(encoding="utf-8")
    except OSError:
        return []
    vistas: set[str] = set()
    versiones: list[dict] = []
    for linea in texto.splitlines():
        casado = _PATRON_FILA_VERSION.match(linea)
        if not casado:
            continue
        version = casado.group(1)
        if version in vistas:
            continue
        vistas.add(version)
        versiones.append(
            {
                "version": version,
                "titulo": f"{version} {casado.group(2).strip()}",
                "ancla": ancla_de(version),
            }
        )
    return versiones


# --- Formato de una linea de despacho -----------------------------------------------------


def _texto_o_no_registrado(valor) -> str:
    """Texto de un campo de la linea; `no registrado` si falta."""
    if valor is None:
        return NO_REGISTRADO
    texto = " ".join(str(valor).split())
    return texto or NO_REGISTRADO


def _numero(valor):
    """float(valor) si es numerico (ni bool ni texto no numerico); None en otro caso."""
    if isinstance(valor, bool) or valor is None:
        return None
    try:
        return float(valor)
    except (TypeError, ValueError):
        return None


def _formato_fecha(ahora=None) -> str:
    """`AAAA-MM-DD HH:MM (Lima)` del instante `ahora` (por defecto, el reloj real)."""
    if ahora is None:
        momento = datetime.now(ZONA_LIMA)
    elif isinstance(ahora, datetime):
        momento = ahora if ahora.tzinfo is not None else ahora.replace(tzinfo=ZONA_LIMA)
        momento = momento.astimezone(ZONA_LIMA)
    else:
        momento = datetime.fromtimestamp(float(ahora), ZONA_LIMA)
    return momento.strftime("%Y-%m-%d %H:%M") + " (Lima)"


def _formato_costo(costo_usd) -> str:
    """`US$0.012345` con el costo real; `US$ no registrado` si falta."""
    costo = _numero(costo_usd)
    return "US$ no registrado" if costo is None else f"US${costo:.6f}"


def _formato_tokens(tokens_in, tokens_out) -> str:
    """`tokens 1200/340` con los tokens reales; `tokens no registrados` si faltan."""
    entrada = _numero(tokens_in)
    salida = _numero(tokens_out)
    if entrada is None and salida is None:
        return "tokens no registrados"
    return f"tokens {int(entrada or 0)}/{int(salida or 0)}"


def es_contenido_genealogico(texto, rol=None) -> bool:
    """True si el despacho es de genealogia o la respuesta trae indicios de datos familiares.

    Heuristica conservadora (ante la duda se omite): rol genealogico, marcadores de genealogia
    (GEDCOM, antepasados, parentesco, apellidos de la familia) o anos historicos (1500-1999).
    Los nombres de personas no se pueden detectar de forma fiable; por eso los marcadores de
    parentesco y los apellidos conocidos cuentan como indicio.
    """
    if "genealog" in str(rol or "").lower():
        return True
    minusculas = str(texto or "").lower()
    if any(marcador in minusculas for marcador in _MARCADORES_GENEALOGIA):
        return True
    return bool(re.search(r"\b1[5-9]\d{2}\b", minusculas))


def redactar_respuesta(texto, rol=None) -> str:
    """Respuesta final en 1-2 lineas: omitida si es genealogia, redactada y truncada a ~200."""
    limpio = " ".join(str(texto or "").split())
    if es_contenido_genealogico(limpio, rol):
        return OMITIDO
    limpio = redactar_linea(limpio).strip()
    limpio = _PATRON_URL_CLAVE.sub(r"\1***", limpio).strip()
    limpio = _PATRON_SESION.sub("session_***", limpio).strip()
    if not limpio:
        return NO_REGISTRADO
    if len(limpio) > MAX_RESPUESTA:
        limpio = limpio[: MAX_RESPUESTA - 1].rstrip() + "…"
    return limpio


def formatear_linea(
    fecha=None,
    rol=None,
    modelo=None,
    costo_usd=None,
    tokens_in=None,
    tokens_out=None,
    respuesta="",
    clave=None,
) -> str:
    """Linea de un despacho: fecha de Lima, rol, modelo, costo/tokens, respuesta y su clave."""
    partes = [
        _formato_fecha(fecha),
        _texto_o_no_registrado(rol),
        _texto_o_no_registrado(modelo),
        _formato_costo(costo_usd),
        _formato_tokens(tokens_in, tokens_out),
        redactar_respuesta(respuesta, rol=rol),
    ]
    linea = "- " + " · ".join(partes)
    if clave:
        costo = _numero(costo_usd) or 0.0
        linea += f" <!-- clave={clave} costo={costo:.9f} -->"
    return linea


# --- Archivo: parseo, orden por changelog y escritura --------------------------------------


def _preambulo_por_defecto(fecha=None) -> str:
    """Ficha YAML + introduccion del archivo (lo que va antes de la primera seccion)."""
    fecha = fecha or datetime.now(ZONA_LIMA).strftime("%Y-%m-%d")
    return _PREAMBULO.format(fecha=fecha)


def _parsear_archivo(texto: str):
    """(preambulo, secciones, orden) del archivo; las secciones se indexan por ancla.

    Cada seccion empieza con `<a id="..."></a>` y `## <titulo>`; las lineas `- ...` que le
    siguen son las de sus despachos. Lo anterior a la primera seccion es el preambulo.
    """
    preambulo: list[str] = []
    secciones: dict[str, dict] = {}
    orden: list[str] = []
    actual = None
    pendiente = None
    for linea in texto.splitlines():
        casado_ancla = _PATRON_ANCLA.match(linea.strip())
        if casado_ancla:
            pendiente = casado_ancla.group(1)
            continue
        casado_titulo = _PATRON_TITULO.match(linea)
        if casado_titulo:
            titulo = casado_titulo.group(1).strip()
            version = _version_de_titulo(titulo)
            ancla = pendiente or (ancla_de(version) if version else ancla_de(titulo))
            pendiente = None
            actual = ancla
            if ancla not in secciones:
                secciones[ancla] = {"titulo": titulo, "lineas": []}
                orden.append(ancla)
            continue
        if actual is None:
            preambulo.append(linea)
        elif linea.strip():
            secciones[actual]["lineas"].append(linea.rstrip())
    return preambulo, secciones, orden


def _titulo_para_version(version, versiones) -> str:
    """Titulo de la seccion de `version`: el del changelog, el de la etapa anterior o la version."""
    ancla = ancla_de(version)
    for entrada in versiones:
        if entrada["ancla"] == ancla:
            return entrada["titulo"]
    if str(version).strip() == VERSION_ANTERIOR:
        return TITULO_ANTERIOR
    return str(version)


def _es_seccion_de_etapa_anterior(ancla, secciones) -> bool:
    """True si la seccion no es una entrada de version S2.x (p. ej. la etapa anterior `MVP`)."""
    return _version_de_titulo(secciones[ancla]["titulo"]) is None


def _ordenar_secciones(secciones, orden, versiones, version_extra=None):
    """Orden del changelog primero (creando las secciones que falten), luego el resto.

    Las secciones que NO son entradas de version (`_es_seccion_de_etapa_anterior`, p. ej. `MVP`)
    van antes de la primera version S2.x: son la etapa previa del proyecto. `version_extra` es la
    version vigente: si todavia no esta en el changelog (encargo en curso), se crea para no perder
    su despacho; si es de la etapa anterior, se antepone.
    """
    if version_extra:
        ancla = ancla_de(version_extra)
        if ancla not in secciones:
            secciones[ancla] = {
                "titulo": _titulo_para_version(version_extra, versiones),
                "lineas": [],
            }
        if ancla not in orden:
            if _es_seccion_de_etapa_anterior(ancla, secciones):
                orden = [ancla] + list(orden)
            else:
                orden = list(orden) + [ancla]
    nuevo_orden: list[str] = []
    for ancla in orden:
        if _es_seccion_de_etapa_anterior(ancla, secciones) and ancla not in nuevo_orden:
            nuevo_orden.append(ancla)
    for entrada in versiones:
        ancla = entrada["ancla"]
        if ancla not in secciones:
            secciones[ancla] = {"titulo": entrada["titulo"], "lineas": []}
        if ancla not in nuevo_orden:
            nuevo_orden.append(ancla)
    for ancla in orden:
        if ancla not in nuevo_orden:
            nuevo_orden.append(ancla)
    return nuevo_orden


def _render(preambulo, secciones, orden) -> str:
    """Texto completo del archivo con las secciones en el orden dado."""
    cabecera = list(preambulo)
    while cabecera and not cabecera[-1].strip():
        cabecera.pop()
    partes = ["\n".join(cabecera).rstrip("\n"), ""]
    for ancla in orden:
        datos = secciones[ancla]
        partes.append(f'<a id="{ancla}"></a>')
        partes.append(f"## {datos['titulo']}")
        partes.append("")
        for linea in datos["lineas"]:
            if linea.startswith("### "):
                partes.append("")  # un subtitulo (p. ej. «Lecciones») necesita aire en markdown
                partes.append(linea)
                partes.append("")
            else:
                partes.append(linea)
        partes.append("")
    texto = "\n".join(partes)
    texto = re.sub(r"\n{3,}", "\n\n", texto).strip("\n")
    return texto + "\n"


def _ya_archivado(texto: str, clave) -> bool:
    """True si el archivo ya tiene la linea de ESE despacho (idempotencia por clave)."""
    if clave is None:
        return False
    patron = re.compile(
        rf"<!--\s*clave={re.escape(str(clave))}(?:\s+costo=[0-9.]+)?\s*-->"
    )
    return patron.search(texto or "") is not None


def _resumen_seccion(lineas) -> tuple[int, float]:
    """(numero de despachos, costo total) de las lineas de una seccion.

    El costo se lee del comentario estructurado de cada linea (`costo=`), no del texto libre:
    asi una respuesta que mencione "US$..." no infla el total. Las lineas antiguas sin comentario
    caen al `US$` visible.
    """
    despachos = [linea for linea in lineas if linea.startswith("- ")]
    total = 0.0
    for linea in despachos:
        casado = _PATRON_CLAVE_COSTO.search(linea)
        if casado:
            total += float(casado.group(1))
            continue
        for valor in _PATRON_COSTO.findall(linea):
            total += float(valor)
    return len(despachos), round(total, 9)


def _ruta_relativa(ruta: Path) -> str:
    """Ruta con `/` relativa a la raiz del repo; si esta fuera, la ruta canonica del documento."""
    try:
        return ruta.resolve().relative_to(_RAIZ).as_posix()
    except (OSError, ValueError):
        return RUTA_ARCHIVO_REL


# --- Changelog: celda `Corridas` por version ----------------------------------------------


def _celda_corridas(corridas, costo_usd, archivo_rel, version) -> str:
    """Texto exacto de la celda: `Corridas: N · US$X · ver <archivo>#<ancla>`."""
    total = _numero(costo_usd) or 0.0
    return f"Corridas: {int(corridas)} · US${total:.4f} · ver {archivo_rel}#{ancla_de(version)}"


def _es_fila_de_version(linea: str, version: str) -> bool:
    """True si la linea de la tabla del changelog empieza con ESA version (`| S2.11 ...`)."""
    return re.match(rf"^\|\s*{re.escape(version)}\s", linea) is not None


def _celdas(linea: str) -> list[str]:
    """Celdas de una fila de tabla markdown (sin los pipes de los extremos)."""
    return [celda.strip() for celda in linea.strip().strip("|").split("|")]


def actualizar_changelog(
    version,
    corridas,
    costo_usd,
    ruta=None,
    archivo_rel=RUTA_ARCHIVO_REL,
) -> bool:
    """Escribe la celda `Corridas` de `version` en el changelog; False si no hay fila.

    El changelog es una tabla, asi que la linea que pide el encargo va como CUARTA CELDA de la
    fila de la version (una linea suelta romperia la tabla). Si la fila aun no tiene la columna,
    se agrega al final de la fila.
    """
    archivo = Path(ruta) if ruta is not None else ruta_changelog()
    try:
        texto = archivo.read_text(encoding="utf-8")
    except OSError:
        return False
    celda = _celda_corridas(corridas, costo_usd, archivo_rel, version)
    lineas = texto.splitlines()
    for indice, linea in enumerate(lineas):
        if not _es_fila_de_version(linea, str(version)):
            continue
        celdas = _celdas(linea)
        if len(celdas) >= 4:
            celdas[3] = celda
        else:
            celdas.append(celda)
        lineas[indice] = "| " + " | ".join(celdas) + " |"
        archivo.write_text("\n".join(lineas) + "\n", encoding="utf-8")
        return True
    return False


# --- Registro de un despacho (lo llama el cierre y el backfill) -----------------------------


def _agregar_linea_despacho(seccion, linea) -> None:
    """Agrega la linea del despacho ANTES del bloque de lecciones (si ya existe)."""
    lineas = seccion["lineas"]
    for indice, existente in enumerate(lineas):
        if existente.strip() == SUBTITULO_LECCIONES:
            lineas.insert(indice, linea)
            return
    lineas.append(linea)


def registrar_despacho(
    clave,
    rol=None,
    modelo=None,
    costo_usd=None,
    tokens_in=None,
    tokens_out=None,
    respuesta="",
    version=None,
    ahora=None,
    archivo=None,
    changelog=None,
    config=None,
):
    """Agrega la linea del despacho a la seccion de su version y actualiza el changelog.

    - Idempotente POR CLAVE: si el archivo ya tiene `<!-- clave=<clave> -->`, no hace nada.
    - La version vigente sale del JSON de configuracion si no se pasa `version`.
    - Devuelve el dict de lo escrito, o `{duplicado: True}` si ya estaba. Las excepciones de
      disco se propagan a proposito: el cierre las captura y sigue (fail-soft con aviso).
    """
    if clave is None or not str(clave).strip():
        return None
    clave = str(clave).strip()
    cfg = cargar_config() if config is None else config
    version = str(version or version_vigente(cfg)).strip()
    archivo = Path(archivo) if archivo is not None else ruta_archivo(config=cfg)
    changelog = Path(changelog) if changelog is not None else ruta_changelog(config=cfg)
    try:
        texto = archivo.read_text(encoding="utf-8")
    except OSError:
        texto = ""
    if _ya_archivado(texto, clave):
        return {"clave": clave, "version": version, "duplicado": True}
    if not texto.strip():
        texto = _preambulo_por_defecto()
    preambulo, secciones, orden = _parsear_archivo(texto)
    orden = _ordenar_secciones(secciones, orden, versiones_del_changelog(changelog), version)
    ancla = ancla_de(version)
    linea = formatear_linea(
        fecha=ahora,
        rol=rol,
        modelo=modelo,
        costo_usd=costo_usd,
        tokens_in=tokens_in,
        tokens_out=tokens_out,
        respuesta=respuesta,
        clave=clave,
    )
    _agregar_linea_despacho(secciones[ancla], linea)
    archivo.parent.mkdir(parents=True, exist_ok=True)
    archivo.write_text(_render(preambulo, secciones, orden), encoding="utf-8")
    corridas, total = _resumen_seccion(secciones[ancla]["lineas"])
    actualizado = actualizar_changelog(
        version, corridas, total, ruta=changelog, archivo_rel=_ruta_relativa(archivo)
    )
    logger.info(f"Despacho '{clave}' archivado en {version} ({corridas} corridas, US$ {total:.6f})")
    return {
        "clave": clave,
        "version": version,
        "ancla": ancla,
        "linea": linea,
        "corridas": corridas,
        "costo_usd": total,
        "changelog": actualizado,
    }


# --- Lecciones semanticas por version (S2.29c) ---------------------------------------------


def _seccion_de(texto, version, changelog):
    """(preambulo, secciones, orden, ancla) del archivo con la seccion de `version` garantizada."""
    if not str(texto or "").strip():
        texto = _preambulo_por_defecto()
    preambulo, secciones, orden = _parsear_archivo(texto)
    orden = _ordenar_secciones(secciones, orden, versiones_del_changelog(changelog), version)
    return preambulo, secciones, orden, ancla_de(version)


def claves_lecciones(version, archivo=None, changelog=None, config=None):
    """Claves de despacho de las lecciones ya escritas en la seccion de `version` (o lista vacia)."""
    cfg = cargar_config() if config is None else config
    ruta = Path(archivo) if archivo is not None else ruta_archivo(config=cfg)
    try:
        texto = ruta.read_text(encoding="utf-8")
    except OSError:
        return []
    _preambulo, secciones, _orden, ancla = _seccion_de(
        texto, version, Path(changelog) if changelog is not None else ruta_changelog(config=cfg)
    )
    for linea in secciones.get(ancla, {}).get("lineas", []):
        casado = _PATRON_LECCIONES.match(linea.strip())
        if casado:
            claves = [clave for clave in casado.group(1).split(",") if clave]
            return sorted(claves)
    return []


def escribir_lecciones(version, claves, texto, archivo=None, changelog=None, config=None):
    """Escribe el bloque «Lecciones (IA, revisar)» de `version` (idempotente por conjunto de claves).

    Reemplaza el bloque anterior de esa seccion (si lo habia) y deja la marca
    `<!-- lecciones claves=... -->` que usa `claves_lecciones` para no volver a llamar al modelo.
    Devuelve `{version, ancla, claves, corridas, costo_usd, changelog}`.
    """
    cfg = cargar_config() if config is None else config
    archivo = Path(archivo) if archivo is not None else ruta_archivo(config=cfg)
    changelog = Path(changelog) if changelog is not None else ruta_changelog(config=cfg)
    claves = sorted({str(clave).strip() for clave in claves if str(clave).strip()})
    try:
        actual = archivo.read_text(encoding="utf-8")
    except OSError:
        actual = ""
    preambulo, secciones, orden, ancla = _seccion_de(actual, version, changelog)
    lineas = secciones[ancla]["lineas"]
    for indice, linea in enumerate(lineas):
        if linea.strip() == SUBTITULO_LECCIONES:
            del lineas[indice:]
            break
    lineas.append(SUBTITULO_LECCIONES)
    lineas.append(f"<!-- lecciones claves={','.join(claves)} -->")
    lineas.append(" ".join(str(texto or "").split()))
    archivo.parent.mkdir(parents=True, exist_ok=True)
    archivo.write_text(_render(preambulo, secciones, orden), encoding="utf-8")
    corridas, total = _resumen_seccion(lineas)
    actualizado = actualizar_changelog(
        version, corridas, total, ruta=changelog, archivo_rel=_ruta_relativa(archivo)
    )
    logger.info(f"Lecciones de {version} escritas ({len(claves)} claves, {corridas} corridas)")
    return {
        "version": version,
        "ancla": ancla,
        "claves": claves,
        "corridas": corridas,
        "costo_usd": total,
        "changelog": actualizado,
    }


def _tag_de_salida(ruta):
    """Tag de `deleg_<tag>.out.json`; None si la ruta no es de un despacho."""
    nombre = Path(ruta).name if ruta is not None else ""
    prefijo, sufijo = "deleg_", ".out.json"
    if nombre.startswith(prefijo) and nombre.endswith(sufijo):
        return nombre[len(prefijo): -len(sufijo)] or None
    return None


def _texto_final(ruta_salida) -> str:
    """Respuesta final del despacho desde su salida JSONL (done y, si falta, run_result)."""
    if ruta_salida is None:
        return ""
    ruta = Path(ruta_salida)
    if not ruta.exists():
        return ""
    done = buscar_evento_done(ruta)
    if isinstance(done, dict) and done.get("texto"):
        return done["texto"]
    resultado = buscar_run_result(ruta)
    if isinstance(resultado, dict) and resultado.get("text"):
        return resultado["text"]
    return ""


def registrar_cierre(cierre, ruta_salida=None, **kwargs):
    """Archiva el cierre de un despacho (`src.core.cierre` lo llama tras escribir el cierre)."""
    if not isinstance(cierre, dict):
        return None
    clave = cierre.get("clave")
    if clave is None and ruta_salida is not None:
        clave = _tag_de_salida(ruta_salida)
    costo = cierre.get("costo_usd")
    if costo is None:
        costo = cierre.get("totalCost")
    return registrar_despacho(
        clave=clave,
        rol=cierre.get("agent_id"),
        modelo=cierre.get("modelo_cline") or cierre.get("modelo_declarado"),
        costo_usd=costo,
        tokens_in=cierre.get("inputTokens"),
        tokens_out=cierre.get("outputTokens"),
        respuesta=_texto_final(ruta_salida),
        **kwargs,
    )


# --- Backfill unico de los grupos sin cierre (encargo 35b) ---------------------------------


def _eventos(texto):
    """Eventos JSON ya parseados de un texto JSONL (tolera lineas vacias o corruptas)."""
    for linea in str(texto or "").splitlines():
        linea = linea.strip()
        if not linea:
            continue
        try:
            dato = json.loads(linea)
        except json.JSONDecodeError:
            continue
        if isinstance(dato, dict):
            yield dato


def _envoltorio_legado(texto):
    """Objeto `{agent_id, model, stdout}` de las salidas antiguas (JSON pretty, o None)."""
    inicio = texto.find("\n{")
    candidatos = [texto[inicio + 1:]] if inicio != -1 else []
    if texto.lstrip().startswith("{"):
        candidatos.append(texto.lstrip())
    for candidato in candidatos:
        try:
            dato = json.loads(candidato)
        except json.JSONDecodeError:
            continue
        if isinstance(dato, dict) and "stdout" in dato and "type" not in dato:
            return dato
    return None


def _ts_a_lima(texto):
    """`datetime` de Lima a partir del `ts` ISO-8601 de un evento (o None si no se puede)."""
    try:
        momento = datetime.fromisoformat(str(texto))
    except (TypeError, ValueError):
        return None
    if momento.tzinfo is None:
        momento = momento.replace(tzinfo=UTC)
    return momento.astimezone(ZONA_LIMA)


def _primero_no_nulo(*valores):
    """Primer valor que no sea None (los `usage` de los eventos pueden traer campos vacios)."""
    for valor in valores:
        if valor is not None:
            return valor
    return None


def _normalizar_rol(rol):
    """Id del SSOT de un rol (acepta alias legado); el original si no se puede normalizar."""
    if not rol:
        return None
    try:
        from src.core.roles_repo import normalizar_rol

        return normalizar_rol(str(rol)) or str(rol)
    except Exception:  # noqa: BLE001 - el archivo no depende del catalogo de roles
        return str(rol)


def _datos_de_salida(ruta) -> dict:
    """Lo que se pueda sacar de un `deleg_<tag>.out.json`: hora, rol, modelo, costo y respuesta."""
    datos = {
        "hora": None,
        "rol": None,
        "modelo": None,
        "costo_usd": None,
        "tokens_in": None,
        "tokens_out": None,
        "respuesta": "",
    }
    ruta = Path(ruta)
    try:
        texto = ruta.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return datos
    envoltorio = _envoltorio_legado(texto)
    if envoltorio is not None:
        datos["rol"] = envoltorio.get("agent_id")
        modelo = envoltorio.get("model")
        datos["modelo"] = modelo.get("id") if isinstance(modelo, dict) else modelo
        eventos_texto = envoltorio.get("stdout") or ""
    else:
        eventos_texto = texto
    for evento in _eventos(eventos_texto):
        hora = _ts_a_lima(evento.get("ts"))
        if datos["hora"] is None and hora is not None:
            datos["hora"] = hora
        interior = evento.get("event") if isinstance(evento.get("event"), dict) else {}
        if interior.get("type") == "usage":
            datos["costo_usd"] = _primero_no_nulo(
                interior.get("totalCost"), interior.get("cost"), datos["costo_usd"]
            )
            datos["tokens_in"] = _primero_no_nulo(
                interior.get("totalInputTokens"), interior.get("inputTokens"), datos["tokens_in"]
            )
            datos["tokens_out"] = _primero_no_nulo(
                interior.get("totalOutputTokens"), interior.get("outputTokens"), datos["tokens_out"]
            )
        if interior.get("type") == "done" and interior.get("text"):
            datos["respuesta"] = interior["text"]
        if evento.get("type") == "run_result":
            uso = evento.get("usage") if isinstance(evento.get("usage"), dict) else {}
            datos["costo_usd"] = _primero_no_nulo(uso.get("totalCost"), datos["costo_usd"])
            datos["tokens_in"] = _primero_no_nulo(uso.get("inputTokens"), datos["tokens_in"])
            datos["tokens_out"] = _primero_no_nulo(uso.get("outputTokens"), datos["tokens_out"])
            if evento.get("text"):
                datos["respuesta"] = evento["text"]
            modelo = evento.get("model")
            if isinstance(modelo, dict) and modelo.get("id"):
                datos["modelo"] = modelo["id"]
    if datos["hora"] is None:
        try:
            datos["hora"] = datetime.fromtimestamp(ruta.stat().st_mtime, ZONA_LIMA)
        except OSError:
            datos["hora"] = None
    if datos["rol"] is None:
        casado = _PATRON_ROL.search(datos["respuesta"] or "")
        datos["rol"] = casado.group(0) if casado else None
    datos["rol"] = _normalizar_rol(datos["rol"])
    return datos


def _git(args, maximo=400):
    """Lineas de `git <args>` en la raiz del repo (lista vacia si git falla).

    `git` se resuelve por RUTA (`src.core.git_bin`). Si no se resuelve, NO se degrada en
    silencio: se avisa con `logger.warning` y se recuerda en `_GIT_ESTADO` para que el
    resultado del backfill lo diga (`git_disponible: false` + `git_aviso`).
    """
    global _GIT_ESTADO
    try:
        comando = git_bin.comando_git(*args)
    except FileNotFoundError:
        _GIT_ESTADO = {"git_disponible": False, "git_aviso": git_bin.MENSAJE_SIN_GIT}
        logger.warning(f"Archivo de despachos sin git: {git_bin.MENSAJE_SIN_GIT}")
        return []
    try:
        proceso = subprocess.run(
            comando,
            cwd=str(_RAIZ),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except OSError as exc:
        _GIT_ESTADO = {"git_disponible": False, "git_aviso": f"git no ejecutable: {exc}"}
        logger.warning(f"Archivo de despachos sin git ejecutable: {exc}")
        return []
    if proceso.returncode != 0:
        _GIT_ESTADO = {
            "git_disponible": False,
            "git_aviso": f"git rc={proceso.returncode} en {args[0] if args else ''}",
        }
        logger.warning(f"Archivo de despachos: 'git {' '.join(args)}' fallo (rc={proceso.returncode})")
        return []
    _GIT_ESTADO = {"git_disponible": True, "git_aviso": None}
    return proceso.stdout.splitlines()[:maximo]


def _fechas_de_versiones() -> dict:
    """Primera fecha de commit que menciona cada version S2.x (mapa version -> datetime)."""
    fechas: dict[str, datetime] = {}
    for linea in _git(["log", "--format=%aI|%s"], maximo=4000):
        fecha_texto, _, asunto = linea.partition("|")
        casado = re.search(r"\b(S2\.\d+[A-Za-z]?)\b", asunto)
        if not casado:
            continue
        try:
            fecha = datetime.fromisoformat(fecha_texto.strip())
        except ValueError:
            continue
        version = casado.group(1)
        if version not in fechas or fecha < fechas[version]:
            fechas[version] = fecha
    return fechas


def _version_para_fecha(fecha, fechas, versiones):
    """(version, motivo) del changelog vigente en `fecha` segun los commits de cada version."""
    orden = [entrada["version"] for entrada in versiones]
    conocidas = [(version, cuando) for version, cuando in fechas.items() if version in orden]
    if fecha is not None and conocidas:
        anteriores = [(version, cuando) for version, cuando in conocidas if cuando <= fecha]
        if anteriores:
            version = max(anteriores, key=lambda item: item[1])[0]
            return version, "version vigente ese dia (commit mas cercano anterior)"
        posteriores = sorted((cuando, version) for version, cuando in conocidas if cuando > fecha)
        if posteriores:
            return (
                VERSION_ANTERIOR,
                "ninguna version S2.x existia ese dia: seccion de la etapa anterior (MVP)",
            )
    if orden:
        return orden[0], "sin commits S2.x comparables: primera version del changelog"
    return None, "el changelog no tiene versiones S2.x"


def _commits_cercanos(fecha, dias=1, maximo=3):
    """Commits de los dias alrededor de `fecha` (`git log --since/--until`), para citarlos."""
    if fecha is None:
        return []
    desde = (fecha - timedelta(days=dias)).isoformat()
    hasta = (fecha + timedelta(days=dias)).isoformat()
    return _git(
        ["log", f"--since={desde}", f"--until={hasta}", "--format=%h %aI %s"],
        maximo=maximo,
    )


def backfill_purga(
    aplicar=False,
    directorio=None,
    archivo=None,
    changelog=None,
    config=None,
    fechas=None,
) -> dict:
    """Backfill unico: archiva los grupos `deleg_*` sin cierre que la retencion purgaria.

    En seco por defecto (`aplicar=False`): solo informa. Con `aplicar=True` escribe una linea
    por despacho en la seccion de la version vigente ese dia y actualiza el changelog.
    """
    from src.core import retencion_logs

    cfg = cargar_config() if config is None else config
    archivo = Path(archivo) if archivo is not None else ruta_archivo(config=cfg)
    changelog = Path(changelog) if changelog is not None else ruta_changelog(config=cfg)
    plan = retencion_logs.planificar(directorio, solo_sin_cierre=True)
    base = Path(plan["directorio"])
    tags = sorted(
        {
            _tag_de_salida(accion.ruta)
            for accion in plan["acciones"]
            if accion.tipo == retencion_logs.TIPO_PURGAR and _tag_de_salida(accion.ruta)
        }
    )
    versiones = versiones_del_changelog(changelog)
    fechas = _fechas_de_versiones() if fechas is None else fechas
    grupos = []
    for tag in tags:
        ruta = base / f"deleg_{tag}.out.json"
        datos = _datos_de_salida(ruta)
        version, motivo = _version_para_fecha(datos["hora"], fechas, versiones)
        grupos.append(
            {
                "tag": tag,
                "salida": str(ruta),
                "hora": datos["hora"].isoformat() if datos["hora"] else None,
                "rol": datos["rol"],
                "modelo": datos["modelo"],
                "costo_usd": datos["costo_usd"],
                "tokens_in": datos["tokens_in"],
                "tokens_out": datos["tokens_out"],
                "respuesta": redactar_respuesta(datos["respuesta"], rol=datos["rol"]),
                "version": version,
                "motivo_version": motivo,
                "commits": _commits_cercanos(datos["hora"]),
            }
        )
    escritos = []
    if aplicar:
        for grupo in grupos:
            escritos.append(
                registrar_despacho(
                    clave=grupo["tag"],
                    rol=grupo["rol"],
                    modelo=grupo["modelo"],
                    costo_usd=grupo["costo_usd"],
                    tokens_in=grupo["tokens_in"],
                    tokens_out=grupo["tokens_out"],
                    respuesta=grupo["respuesta"],
                    version=grupo["version"],
                    ahora=datetime.fromisoformat(grupo["hora"]) if grupo["hora"] else None,
                    archivo=archivo,
                    changelog=changelog,
                )
            )
    return {
        "archivo": str(archivo),
        "changelog": str(changelog),
        "aplicado": bool(aplicar),
        "grupos": grupos,
        "escritos": escritos,
        # P2: si `git` no se pudo usar, el resultado lo dice (antes se degradaba en silencio).
        **(_GIT_ESTADO or {"git_disponible": None, "git_aviso": None}),
    }


def formatear_backfill(resultado) -> str:
    """Texto legible del backfill: una linea por grupo, con su version y los commits citados."""
    modo = "APLICADO" if resultado.get("aplicado") else "SECO (no escribe; usa --aplicar)"
    lineas = [
        "Backfill de despachos sin cierre - {}".format(resultado.get("archivo")),
        f"Modo: {modo}",
        "Grupos: {}".format(len(resultado.get("grupos", []))),
        "",
    ]
    if resultado.get("git_disponible") is False and resultado.get("git_aviso"):
        lineas.insert(3, f"AVISO: {resultado['git_aviso']} (sin commits citables)")
    for grupo in resultado.get("grupos", []):
        costo = "no registrado" if grupo["costo_usd"] is None else f"{grupo['costo_usd']:.6f}"
        lineas.append(
            "  deleg_{tag} | {hora} | {rol} | {modelo} | US${costo} | {version} ({motivo})".format(
                tag=grupo["tag"],
                hora=grupo["hora"] or "sin hora",
                rol=grupo["rol"] or NO_REGISTRADO,
                modelo=grupo["modelo"] or NO_REGISTRADO,
                costo=costo,
                version=grupo["version"] or "sin version",
                motivo=grupo["motivo_version"],
            )
        )
        for commit in grupo["commits"]:
            lineas.append(f"      commit cercano: {commit}")
    return "\n".join(lineas)


def _main(argv=None) -> int:
    """CLI: `--backfill-purga` (en seco por defecto; `--aplicar` escribe)."""
    from src.core.consola import habilitar_utf8

    habilitar_utf8()  # consola cp1252 de Windows

    parser = argparse.ArgumentParser(
        prog="python -m src.core.archivo_despachos",
        description="Archivo de despachos por version (S2.29b). Backfill unico de grupos sin cierre.",
    )
    parser.add_argument(
        "--backfill-purga",
        action="store_true",
        help="archiva los grupos deleg_* sin cierre que la retencion purgaria",
    )
    parser.add_argument(
        "--aplicar",
        action="store_true",
        help="escribe de verdad (sin esta bandera, el backfill es en seco)",
    )
    parser.add_argument(
        "--dir", metavar="RUTA", default=None, help="Directorio de logs (por defecto ./logs)"
    )
    parser.add_argument("--json", action="store_true", help="Salida JSON")
    args = parser.parse_args(argv)
    if not args.backfill_purga:
        parser.print_help()
        return 2
    resultado = backfill_purga(aplicar=args.aplicar, directorio=args.dir)
    if args.json:
        print(json.dumps(resultado, ensure_ascii=False, indent=2))
    else:
        print(formatear_backfill(resultado))
    return 0


if __name__ == "__main__":
    sys.exit(_main())
