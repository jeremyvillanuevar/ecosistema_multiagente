"""Redaccion unica de secretos para TODO texto que sale del ecosistema (B9).

Por que existe: la redaccion estaba repartida y era debil. `qa_verificador.redactar_linea` (el
punto por el que pasan el monitor, el MCP de despacho, el buzon de Telegram y las bitacoras) solo
tapaba `token|key|secret|password` seguido de `=`/`:`/espacio y un valor sin espacios, asi que
dejaba pasar `sk-or-v1-...`, `ghp_...`, `Authorization: Bearer ...`, `bot<id>:<token>` y cualquier
valor entrecomillado con espacios. `barrera_comandos.redactar_comando` era mas fuerte pero colapsa
saltos de linea y trunca a 300 caracteres: no sirve para respuestas multilinea.

Este modulo es la fuente UNICA de los patrones (`PATRONES_REDACCION`) y de la funcion
`redactar_texto`. Solo biblioteca estandar: no importa `requests` ni ningun modulo del ecosistema,
para poder usarse desde `qa_verificador` (que si importa `requests`), desde
`barrera_comandos` (que corre con el interprete global en el hook `PreToolUse`) y desde el futuro
inyector de contexto entre despachos.

Garantias:
  - NO colapsa espacios ni saltos de linea (el formato multilinea de una respuesta se conserva).
  - NO trunca salvo que el llamador pida `max_len`.
  - Es idempotente: `redactar_texto(redactar_texto(x)) == redactar_texto(x)`.
  - Tolera `None` y valores que no son `str`.
  - NO da falsos positivos sobre prosa: el valor solo se tapa si el NOMBRE lo delata
    (`OPENAI_API_KEY`, `x-api-key`, `password`, `apiKey`), asi que `author:`, `monkeypatch =`,
    `keywords =` o un nombre largo en snake_case quedan intactos.
  - Ademas de los patrones, tapa los VALORES literales de secretos cargados en el entorno del
    proceso o en el `.env` del repo. Esos valores se leen en tiempo de ejecucion, se guardan en
    memoria solo para comparar y NUNCA se registran ni se imprimen. Solo se consideran nombres que
    indiquen secreto (`KEY`, `TOKEN`, `SECRET`, `PASSWORD`, `PASS`, `PWD`, `AUTH`, `CREDENTIAL`) y
    valores de 8+ caracteres: una ruta o un flag jamas se redacta.
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable
from pathlib import Path

__all__ = [
    "MARCA",
    "PATRONES_REDACCION",
    "limpiar_cache",
    "redactar_texto",
]

#: Texto que sustituye a lo redactado.
MARCA = "***"

#: Raiz del repo (para localizar el `.env`). No se lee nada mas que ese archivo, y solo en runtime.
_RAIZ_REPO = Path(__file__).resolve().parents[2]
_NOMBRE_DOTENV = ".env"

#: Marcas que, en el NOMBRE de una variable o cabecera, indican que su valor es un secreto.
_MARCADORES_SECRETO = r"(?:KEY|TOKEN|SECRET|PASSWORD|PASS|PWD|AUTH|CREDENTIAL)"

#: Un NOMBRE de variable contiene alguna marca de secreto.
_RE_NOMBRE_SECRETO = re.compile(rf"(?i){_MARCADORES_SECRETO}")
#: Marca delimitada por un separador (`_`, `-`, `.`) o por los extremos del nombre.
_RE_MARCADOR_DELIMITADO = re.compile(rf"(?i)(?:^|[_.-]){_MARCADORES_SECRETO}(?:$|[_.-])")
#: Marca al final de un nombre camelCase/PascalCase (`apiKey`, `clientSecret`).
_RE_MARCADOR_FINAL = re.compile(rf"(?i){_MARCADORES_SECRETO}$")
#: Token hexadecimal opaco (sha/md5) de 32+ caracteres.
_RE_TOKEN_HEX = re.compile(r"(?i)[0-9a-f]{32,}")

#: Nombre de variable/cabecera con valor a la derecha de `=` o `:`.
_RE_NOMBRE_ASIGNACION = r"(?<![A-Za-z0-9_.-])([A-Za-z0-9_.-]{1,80})"


def _nombre_parece_secreto(nombre: str) -> bool:
    """True si el NOMBRE de la variable o cabecera indica que su valor es un secreto.

    Tres formas que no dan falsos positivos sobre prosa (medido: `author:`, `monkeypatch =`,
    `keywords =` y `hockey =` NO se redactan):

    1. marca delimitada por separadores o extremos: `OPENAI_API_KEY`, `x-api-key`, `password`;
    2. nombre todo en mayusculas (variable de entorno): `APIKEY`, `TOKEN1`;
    3. marca al final de un nombre camelCase/PascalCase: `apiKey`, `clientSecret`.
    """
    texto = str(nombre or "")
    if not texto or not _RE_NOMBRE_SECRETO.search(texto):
        return False
    if _RE_MARCADOR_DELIMITADO.search(texto):
        return True
    if texto.upper() == texto:
        return True
    return bool(_RE_MARCADOR_FINAL.search(texto)) and any(c.isupper() for c in texto[1:])


def _reemplazo_entrecomillado(match: re.Match[str]) -> str:
    """`password = "a b"` -> `password = "***"` (conserva comillas y espacios del texto)."""
    nombre, separador, comilla, valor = match.group(1, 2, 3, 4)
    if not valor.strip() or not _nombre_parece_secreto(nombre):
        return match.group(0)
    return f"{nombre}{separador}{comilla}{MARCA}{comilla}"


def _reemplazo_asignacion(match: re.Match[str]) -> str:
    """`TOKEN=abc`, `x-api-key: abc` -> valor tapado; texto normal intacto."""
    nombre, separador, comilla, valor = match.group(1, 2, 3, 4)
    if not valor or not _nombre_parece_secreto(nombre):
        return match.group(0)
    return f"{nombre}{separador}{comilla}{MARCA}{comilla}"


def _reemplazo_token_opaco(match: re.Match[str]) -> str:
    """Tapa tokens opacos de 32+ caracteres sin comerse identificadores de prosa.

    Solo si el token mezcla digitos y (mayusculas o forma hexadecimal): un nombre largo en
    snake_case como `informe_final_de_la_tarea_b9_shareddb` queda intacto.
    """
    token = match.group(0)
    if not any(caracter.isdigit() for caracter in token):
        return token
    if any(caracter.isupper() for caracter in token) or _RE_TOKEN_HEX.fullmatch(token):
        return "***TOKEN***"
    return token


#: Patrones (compilados, reemplazo). Orden importante: lo mas especifico primero.
#: Los reemplazos producen texto que NINGUN patron vuelve a transformar (idempotencia).
PATRONES_REDACCION: tuple[tuple[re.Pattern[str], str | Callable[[re.Match[str]], str]], ...] = (
    # --- claves de proveedores con prefijo reconocible -------------------------------
    (re.compile(r"\bsk-or-v1-[A-Za-z0-9_-]{8,}"), "sk-or-v1-***"),
    (re.compile(r"\bsk-proj-[A-Za-z0-9_-]{8,}"), "sk-proj-***"),
    (re.compile(r"\bsk-ant-[A-Za-z0-9_-]{8,}"), "sk-ant-***"),
    (re.compile(r"\bsk-[A-Za-z0-9_-]{8,}"), "sk-***"),
    (re.compile(r"\bxai-[A-Za-z0-9_-]{8,}"), "xai-***"),
    (re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9_]{8,}"), "ghp_***"),
    (re.compile(r"\bgithub_pat_[A-Za-z0-9_]{8,}"), "github_pat_***"),
    (re.compile(r"\bAKIA[0-9A-Z]{12,}"), "AKIA***"),
    (re.compile(r"\bbot\d+:[A-Za-z0-9_-]{10,}"), "bot***"),
    # --- cabeceras de autorizacion --------------------------------------------------
    (re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._+/=~-]{8,}"), "Bearer ***"),
    # --- asignacion NOMBRE=valor / NOMBRE: valor / cabecera x-api-key: valor ------------
    # Valor ENTRE COMILLAS (puede tener espacios): `password = "a b"` -> `password = "***"`.
    (
        re.compile(
            _RE_NOMBRE_ASIGNACION + r"(\s*[=:]\s*)(['\"])([^'\"\n]{1,500})\3"
        ),
        _reemplazo_entrecomillado,
    ),
    # Valor simple sin espacios (incluye `x-api-key: abc123` y `TOKEN=abc`).
    (
        re.compile(_RE_NOMBRE_ASIGNACION + r"(\s*[=:]\s*)(['\"]?)([^\s'\";&|`]+)\3"),
        _reemplazo_asignacion,
    ),
    # --- tokens largos opacos (32+ chars alfanumericos sin separadores de ruta) ------
    (
        re.compile(r"(?<![A-Za-z0-9_/\\.-])[A-Za-z0-9_-]{32,}(?![A-Za-z0-9_/\\.-])"),
        _reemplazo_token_opaco,
    ),
)

# Compatibilidad con quien importe el nombre "privado" historico de `barrera_comandos`.
_PATRONES_REDACCION = PATRONES_REDACCION

#: Un valor mas corto que esto no se considera secreto (evita tapar `1`, `true`, `si`...).
_MIN_LARGO_SECRETO = 8

_cache_valores: tuple[str, ...] | None = None


def limpiar_cache() -> None:
    """Olvida los valores secretos cacheados (util en pruebas que simulan el entorno)."""
    global _cache_valores
    _cache_valores = None


def _parece_nombre_secreto(nombre: str) -> bool:
    """Mismo criterio que los patrones: un nombre de variable/cabecera con pinta de secreto."""
    return _nombre_parece_secreto(nombre)


def _sin_comillas(valor: str) -> str:
    limpio = valor.strip()
    if len(limpio) >= 2 and limpio[0] == limpio[-1] and limpio[0] in "'\"":
        limpio = limpio[1:-1].strip()
    return limpio


def _leer_dotenv(ruta: Path | None = None) -> dict[str, str]:
    """Lee `NOMBRE=valor` de un `.env` SIN registrar nada. Fail-soft: `{}` si no se puede."""
    archivo = Path(ruta) if ruta is not None else _RAIZ_REPO / _NOMBRE_DOTENV
    datos: dict[str, str] = {}
    try:
        with open(archivo, "r", encoding="utf-8", errors="replace") as manejador:
            for linea in manejador:
                texto = linea.strip()
                if not texto or texto.startswith("#") or "=" not in texto:
                    continue
                if texto.lower().startswith("export "):
                    texto = texto[len("export ") :].strip()
                nombre, _, valor = texto.partition("=")
                nombre = nombre.strip()
                if not nombre:
                    continue
                datos[nombre] = _sin_comillas(valor)
    except OSError:
        return {}
    return datos


def _recolectar_valores_secretos() -> tuple[str, ...]:
    """Valores literales de secretos del entorno del proceso y del `.env` (nunca se exponen)."""
    encontrados: dict[str, None] = {}
    for nombre, valor in os.environ.items():
        if _parece_nombre_secreto(nombre) and len(valor or "") >= _MIN_LARGO_SECRETO:
            encontrados.setdefault(str(valor), None)
    for nombre, valor in _leer_dotenv().items():
        if _parece_nombre_secreto(nombre) and len(valor or "") >= _MIN_LARGO_SECRETO:
            encontrados.setdefault(str(valor), None)
    # Los valores mas largos primero: si uno contiene a otro, se tapa el completo.
    return tuple(sorted(encontrados, key=len, reverse=True))


def _valores_secretos() -> tuple[str, ...]:
    """Cache de los valores secretos (una sola lectura del entorno y del `.env` por proceso)."""
    global _cache_valores
    if _cache_valores is None:
        try:
            _cache_valores = _recolectar_valores_secretos()
        except Exception:  # noqa: BLE001 - fail-soft a proposito: la redaccion nunca debe
            # romper el canal de respuesta; sin cache se sigue trabajando con los patrones.
            _cache_valores = ()
    return _cache_valores


def redactar_texto(texto: object, max_len: int | None = None) -> str:
    """Devuelve `texto` con los secretos tapados, sin colapsar espacios ni saltos de linea.

    Aplica `PATRONES_REDACCION` y despues tapa los valores literales de secretos del entorno y del
    `.env` (solo nombres con pinta de secreto). Con `max_len` positivo y texto mas largo, recorta y
    agrega `...`; con `max_len` en `None` no trunca nunca. Es idempotente.
    """
    if texto is None:
        return ""
    crudo = texto if isinstance(texto, str) else str(texto)
    if not crudo:
        return ""
    limpio = crudo
    for patron, reemplazo in PATRONES_REDACCION:
        limpio = patron.sub(reemplazo, limpio)
    for valor in _valores_secretos():
        if valor and valor in limpio:
            limpio = limpio.replace(valor, MARCA)
    if max_len is not None and max_len > 0 and len(limpio) > max_len:
        return limpio[: max(0, max_len - 3)] + "..."
    return limpio
