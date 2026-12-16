"""Llaves de OpenRouter por PROPOSITO (NAYF-15, S2.31).

Responsabilidad unica: decidir QUE llave usa un proceso y preparar su entorno, sin que el valor
de la llave salga nunca de este modulo (ni logs, ni ledger, ni metadatos, ni linea de comandos).

Dos propositos (mapa en `config_llaves.json`, rutas RELATIVAS a `%USERPROFILE%`):

- `diario`      -> perfil por defecto de Cline (~/.cline) con su llave guardada. NO se agrega
                   `--config` ni se toca el entorno: el despacho queda exactamente como antes.
- `pruebas-juez` -> perfil `%USERPROFILE%\\.cline-perfiles\\pruebas-juez` (SIN llave guardada) y
                   llave leida de `%USERPROFILE%\\.cline-keys\\pruebas-juez.env`. En el hijo se
                   pone `OPENROUTER_API_KEY` (solo en su entorno), `CLINE_DATA_DIR=<perfil>\\data`
                   y se quitan `CLINE_PROVIDER_SETTINGS_PATH` y `CLINE_DIR`.

Mecanismo verificado en cline-cli 3.0.76 (humo de Nexo, 15-dic-2026 22:34): la prioridad de la
llave es `-k` > llave guardada en `providers.json` > variable `OPENROUTER_API_KEY`; por eso el
perfil por proposito se pasa con `--config` (no se usa `-k`, que la guardaria, ni `--data-dir`,
que activa el sandbox).

El proposito viaja a los nietos por la variable heredable `ECOSISTEMA_PROPOSITO_LLAVE`: un
despacho lanzado dentro de una corrida de evals en un clon usa el mismo proposito sin que nadie
tenga que repetirlo.

Fail-closed: proposito desconocido, archivo de llaves ausente, vacio o sin la variable -> error
claro (nombra el proposito y la ruta, NUNCA el valor) y el despacho no se lanza. Nunca se cae en
silencio a la llave por defecto.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

# Propositos con nombre propio (el resto sale de config_llaves.json).
PROPOSITO_DIARIO = "diario"
PROPOSITO_PRUEBAS_JUEZ = "pruebas-juez"
# Variable heredable: el proposito con el que corre el arbol de procesos.
ENV_PROPOSITO = "ECOSISTEMA_PROPOSITO_LLAVE"
# Variable del archivo de llaves (una linea `OPENROUTER_API_KEY=<valor>`).
VARIABLE_LLAVE = "OPENROUTER_API_KEY"
# Variables que el perfil por proposito NO debe heredar (apuntarian al perfil por defecto).
_VARS_A_QUITAR = ("CLINE_PROVIDER_SETTINGS_PATH", "CLINE_DIR")
_CONFIG = Path(__file__).resolve().parent / "config_llaves.json"


class PropositoDesconocidoError(ValueError):
    """El proposito (o el uso) no esta en config_llaves.json (fail-closed, sin fallback)."""


class LlavePropositoError(RuntimeError):
    """Falta la llave del proposito (archivo ausente/vacio o sin la variable). Nunca lleva el valor."""


class ConfigLlavesError(ValueError):
    """config_llaves.json mal formado (claves obligatorias, usos o propositos inconsistentes)."""


def _home() -> Path:
    """Raiz de rutas relativas de los perfiles y llaves: `%USERPROFILE%` (o el home real)."""
    return Path(os.environ.get("USERPROFILE") or Path.home())


def cargar_config(ruta=None) -> dict:
    """Lee `config_llaves.json` y valida su forma (nada cableado en el codigo)."""
    with open(ruta or _CONFIG, encoding="utf-8") as f:
        config = json.load(f)
    propositos = config.get("propositos")
    if not isinstance(propositos, dict) or not propositos:
        raise ConfigLlavesError("config_llaves.json sin 'propositos'")
    defecto = config.get("proposito_por_defecto")
    if defecto not in propositos:
        raise ConfigLlavesError(
            f"config_llaves.json: proposito_por_defecto '{defecto}' no esta en 'propositos'"
        )
    for uso, proposito in (config.get("usos") or {}).items():
        if proposito not in propositos:
            raise ConfigLlavesError(
                f"config_llaves.json: el uso '{uso}' apunta al proposito desconocido '{proposito}'"
            )
    return config


def propositos_disponibles(ruta=None) -> list:
    """Nombres de proposito declarados (para mensajes de error y pruebas)."""
    return sorted(cargar_config(ruta)["propositos"])


def resolver_proposito(proposito=None, ruta=None) -> str:
    """Proposito efectivo: el explicito, o `ECOSISTEMA_PROPOSITO_LLAVE`, o el de por defecto.

    Un proposito desconocido lanza `PropositoDesconocidoError`: nunca se cae en silencio al
    proposito por defecto (seria usar la llave equivocada sin avisar).
    """
    config = cargar_config(ruta)
    elegido = proposito or os.environ.get(ENV_PROPOSITO) or config["proposito_por_defecto"]
    elegido = str(elegido).strip()
    if elegido not in config["propositos"]:
        raise PropositoDesconocidoError(
            f"Proposito de llave desconocido: '{elegido}' "
            f"(validos: {', '.join(sorted(config['propositos']))})"
        )
    return elegido


def proposito_para_uso(uso, ruta=None) -> str:
    """Proposito que corresponde a un uso declarado en el mapa `usos` (fail-closed)."""
    config = cargar_config(ruta)
    usos = config.get("usos") or {}
    if uso not in usos:
        raise PropositoDesconocidoError(
            f"Uso '{uso}' sin proposito de llave declarado (usos: {', '.join(sorted(usos))})"
        )
    return resolver_proposito(usos[uso], ruta)


def entrada(proposito) -> dict:
    """Ficha del proposito (perfil y archivo de llave, relativos a `%USERPROFILE%`)."""
    config = cargar_config()
    nombre = resolver_proposito(proposito)
    return dict(config["propositos"][nombre])


def perfil(proposito) -> Path | None:
    """Directorio del perfil de Cline del proposito (None si usa el perfil por defecto)."""
    relativo = entrada(proposito).get("perfil")
    return (_home() / relativo) if relativo else None


def ruta_llave(proposito) -> Path | None:
    """Archivo de llaves del proposito (None si usa la llave guardada del perfil por defecto)."""
    relativo = entrada(proposito).get("archivo_llave")
    return (_home() / relativo) if relativo else None


def _leer_valor(ruta: Path) -> str:
    """Valor de `OPENROUTER_API_KEY` en el archivo de llaves; error claro (sin el valor) si falta."""
    try:
        texto = ruta.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        raise LlavePropositoError(
            f"Proposito 'pruebas-juez': no se pudo leer el archivo de llaves {ruta} "
            f"({type(exc).__name__})"
        ) from exc
    for linea in texto.splitlines():
        limpia = linea.strip()
        if not limpia or limpia.startswith("#") or "=" not in limpia:
            continue
        nombre, _, valor = limpia.partition("=")
        if nombre.strip() != VARIABLE_LLAVE:
            continue
        valor = valor.strip().strip("'\"")
        if valor:
            return valor
    raise LlavePropositoError(
        f"Proposito 'pruebas-juez': el archivo de llaves {ruta} no define {VARIABLE_LLAVE} "
        "con un valor (vacio o incompleto)"
    )


def leer_llave(proposito=PROPOSITO_PRUEBAS_JUEZ) -> str:
    """Llave del proposito leida de su archivo (fail-closed si no existe o esta vacio).

    Nunca se imprime ni aparece en un mensaje de error: el llamador la usa como credencial.
    Un proposito sin archivo de llaves (el diario) no puede pedir la llave por esta via.
    """
    nombre = resolver_proposito(proposito)
    ruta = ruta_llave(nombre)
    if ruta is None:
        raise LlavePropositoError(
            f"Proposito '{nombre}': no declara archivo de llaves (usa la llave guardada del perfil)"
        )
    if not ruta.is_file():
        raise LlavePropositoError(f"Proposito '{nombre}': falta el archivo de llaves {ruta}")
    return _leer_valor(ruta)


def argumentos_extra(proposito) -> list:
    """Argumentos que se agregan al comando de cline-cli para el proposito.

    `diario` no agrega nada (misma linea de comandos que antes de S2.31); `pruebas-juez` agrega
    `--config <perfil>` (perfil de Cline por proposito, fuera del repo).
    """
    nombre = resolver_proposito(proposito)
    directorio = perfil(nombre)
    if directorio is None:
        return []
    return ["--config", str(directorio)]


def aplicar_a_comando(cmd, proposito) -> list:
    """Comando de cline-cli con los argumentos del proposito insertados tras el ejecutable."""
    extra = argumentos_extra(proposito)
    if not extra:
        return list(cmd)
    return [cmd[0], *extra, *cmd[1:]]


def entorno_con_proposito(env: dict, proposito=None) -> dict:
    """Entorno del hijo preparado para el proposito (fail-closed si falta la llave).

    - `diario`: se devuelve el entorno tal cual (si traia `ECOSISTEMA_PROPOSITO_LLAVE`, se quita
      porque el proposito pedido es el explicito).
    - `pruebas-juez`: `OPENROUTER_API_KEY` del archivo de llaves, `CLINE_DATA_DIR=<perfil>\\data`,
      fuera `CLINE_PROVIDER_SETTINGS_PATH`/`CLINE_DIR` y el proposito marcado para los nietos.
    """
    nombre = resolver_proposito(proposito)
    if nombre == PROPOSITO_DIARIO:
        if ENV_PROPOSITO not in env:
            return env
        limpio = dict(env)
        limpio.pop(ENV_PROPOSITO, None)
        return limpio
    valor = leer_llave(nombre)
    preparado = dict(env)
    preparado[VARIABLE_LLAVE] = valor
    preparado["CLINE_DATA_DIR"] = str(perfil(nombre) / "data")
    for var in _VARS_A_QUITAR:
        preparado.pop(var, None)
    preparado[ENV_PROPOSITO] = nombre
    return preparado


def sin_llave(env: dict) -> dict:
    """Copia del entorno sin la credencial (para procesos que no la necesitan, p.ej. el vigilante)."""
    limpio = dict(env)
    limpio.pop(VARIABLE_LLAVE, None)
    return limpio
