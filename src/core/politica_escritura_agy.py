"""Politica de escritura LITERAL por rol para `agy` headless (matriz del SSOT).

`agy` NO pasa por el hook `PreToolUse` de Cline: su unica barrera son las reglas `write_file(...)`
de `--settings`. Hecho medido el 31-dic-2026 con pruebas directas (agy 1.6.4):
  - `write_file(<directorio literal>)` en allow permite crear archivos DENTRO de ese directorio y de
    sus subdirectorios; fuera de el NO permite.
  - `write_file(<archivo literal>)` en allow permite exactamente ese archivo.
  - `write_file(<directorio literal>)` en deny bloquea ese subarbol completo.
  - Los globs NO funcionan ni en allow ni en deny (`probe/**`, `probe/*`, `probe/*.txt`).
  - Precedencia Deny > Ask > Allow.

Por eso cada glob de `escribe_en` / `no_escribe_en` / `nivel_2_en` se traduce aqui a rutas
LITERALES. La traduccion es deliberada y no se debe "simplificar" a globs (no protegen):
  - `dir/**`              -> el directorio `dir` (allow o deny; cubre sus subdirectorios).
  - `dir/**/*.ext`        -> allow del directorio `dir` + deny de los archivos existentes bajo
                             `dir` que no casan con `*.ext`. Riesgo residual documentado: un archivo
                             NUEVO con otra extension dentro de `dir` queda permitido.
  - `dir/*.ext`           -> allow del directorio `dir` + deny de los archivos existentes
                             directamente dentro de `dir` que no casan con `*.ext` (mismo riesgo
                             residual: un archivo NUEVO con otra extension dentro de `dir`).
  - `a/*/b.md`            -> un literal `a/<x>/b.md` por cada directorio existente que casa.
  - `*.ext` (cualquier carpeta) -> no se puede conceder con literales: no se concede en allow y en
                             deny se niegan los archivos EXISTENTES que casan dentro de las rutas
                             que el rol si puede escribir (fuera de ellas manda el default-deny de
                             `agy`). Riesgo residual: un `*.ext` NUEVO dentro de una ruta permitida.
  - archivo literal       -> ese archivo.

Solo se niega lo que cae dentro de rutas alcanzables: fuera de ellas `agy` no escribe nada que no
este en allow, y negar todo el arbol romperia allow legitimos (p. ej. `control-costos` tiene
`src/systems/radar/reportes/**` permitido y `src/**/*.py` prohibido).

La matriz se lee SOLO en lectura a traves de `src/core/fronteras_roles.py` (el SSOT sellado no se
toca). Este modulo no conoce bolsas, modelos ni la cascada: solo traduce la frontera del rol.

Uso CLI (diagnostico, US$0):
    python -m src.core.politica_escritura_agy --rol programador
"""

from __future__ import annotations

import contextlib
import fnmatch
import json
import os
import sys
import tempfile
import time
from collections.abc import Iterable, Mapping
from datetime import datetime, timedelta, timezone
from pathlib import Path

from src.core import fronteras_roles

#: Tope de reglas `write_file(...)` por rol (evita un `--settings` gigantesco en la linea de
#: comandos de Windows, limite duro ~32k caracteres).
LIMITE_REGLAS_WRITE_FILE = 200
_DIRS_IGNORADOS = frozenset({".git", ".venv", "node_modules", "__pycache__"})
#: Bytecode generado: no se enumera (no hay fuente de verdad que proteger ahi).
_SUFIJO_BYTECODE = ".pyc"
_RAIZ_REPO = Path(__file__).resolve().parents[2]

#: Variable de entorno que identifica el despacho actual para validar aprobaciones Nivel 2.
ENV_DESPACHO_ID = "ECOSISTEMA_DESPACHO_ID"
#: Variable de entorno para sobreescribir la ruta del registro JSON de aprobaciones Nivel 2.
ENV_APROBACIONES_NIVEL2 = "ECOSISTEMA_APROBACIONES_NIVEL2"
#: Ruta persistente por defecto del registro verificable de aprobaciones Nivel 2.
RUTA_APROBACIONES_NIVEL2_DEFAULT = _RAIZ_REPO / "logs" / "aprobaciones_nivel2.json"
#: Rutas SIEMPRE denegadas sin excepcion ni aprobacion posible.
_PROTEGIDAS_INCONDICIONALES = (".agents", "shared/db", ".git")
_RUTA_SSOT = "src/core/config_roles_modelos.json"
_ROL_DUENO_SSOT = "arquitecto-ecosistema"


class PoliticaNoConstruibleError(ValueError):
    """No se pudo derivar la politica de escritura del rol (fail-closed: sin allow de escritura)."""


def _iso_lima_seguro() -> str:
    """Timestamp ISO-8601 en America/Lima (`-05:00`) con fallback stdlib."""
    try:
        from src.core import tiempo_lima

        return tiempo_lima.iso_lima()
    except Exception:  # noqa: BLE001 - sin romper ejecucion con py -3 global
        return datetime.now(timezone(timedelta(hours=-5))).isoformat(timespec="seconds")


def _limpiar_patron(patron: str | None) -> str:
    texto = str(patron or "").strip().replace("\\", "/")
    while texto.startswith("./"):
        texto = texto[2:]
    return texto.strip("/")


def _con_comodin(segmento: str) -> bool:
    return any(caracter in segmento for caracter in "*?[")


def _limpiar_ruta_exacta(ruta: str | os.PathLike | None) -> str | None:
    """Normaliza una ruta relativa exacta para Nivel 2; `None` si es absoluta, glob o `..`."""
    texto = str(ruta or "").strip()
    if not texto or "://" in texto:
        return None
    texto = texto.replace("\\", "/")
    if texto.startswith("/") or (len(texto) >= 2 and texto[1] == ":" and texto[0].isalpha()):
        return None
    while texto.startswith("./"):
        texto = texto[2:]
    texto = texto.strip("/")
    if not texto or texto == "." or _con_comodin(texto):
        return None
    segmentos = texto.split("/")
    if any(seg in ("", ".", "..") for seg in segmentos):
        return None
    return "/".join(segmentos)


def es_ruta_protegida_incondicional(relativa: str | os.PathLike | None) -> bool:
    """True si la ruta es incondicionalmente protegida (`.agents/**`, `shared/db/**`, `.git/**`, `.env*`)."""
    limpia = _limpiar_ruta_exacta(relativa)
    if limpia is None:
        return True
    bajo = limpia.lower()
    for prefijo in _PROTEGIDAS_INCONDICIONALES:
        if bajo == prefijo or bajo.startswith(prefijo + "/"):
            return True
    for seg in bajo.split("/"):
        if seg == ".env" or seg.startswith(".env.") or ".env." in seg or seg.endswith(".env"):
            return True
    return False


def ruta_aprobaciones_nivel2(
    ruta: Path | str | None = None,
    entorno: Mapping[str, str] | None = None,
) -> Path:
    """Ruta del registro JSON de aprobaciones Nivel 2 (parametro > env > default en `logs/`)."""
    if ruta is not None:
        return Path(ruta)
    valores = os.environ if entorno is None else entorno
    override = str(valores.get(ENV_APROBACIONES_NIVEL2) or "").strip()
    if override:
        return Path(override)
    return RUTA_APROBACIONES_NIVEL2_DEFAULT


def _validar_aprobacion_nivel2_rol(
    rol: str | None,
    ruta_relativa: str | os.PathLike | None,
    registro: dict | None = None,
) -> tuple[bool, str | None, str]:
    """Valida si `(rol, ruta_relativa)` es elegible para aprobacion Nivel 2."""
    f = fronteras_roles.frontera(rol, registro)
    if f is None:
        return False, None, f"rol '{rol}' no esta en el SSOT"
    limpia = _limpiar_ruta_exacta(ruta_relativa)
    if limpia is None:
        return False, None, f"ruta invalida para aprobacion Nivel 2: {ruta_relativa!r}"
    if es_ruta_protegida_incondicional(limpia):
        return (
            False,
            None,
            f"ruta '{limpia}' esta protegida incondicionalmente y nunca admite aprobacion",
        )
    clave = fronteras_roles.normalizar_ruta(limpia)
    if clave == _RUTA_SSOT and f.rol != _ROL_DUENO_SSOT:
        return (
            False,
            None,
            f"solo '{_ROL_DUENO_SSOT}' puede recibir aprobacion Nivel 2 para '{_RUTA_SSOT}'",
        )
    if fronteras_roles.prohibida(f, limpia):
        return False, None, f"'{limpia}' esta en no_escribe_en del rol '{f.rol}'"
    if not any(fronteras_roles.coincide(patron, limpia) for patron in f.nivel_2_en):
        return False, None, f"'{limpia}' no pertenece a nivel_2_en del rol '{f.rol}'"
    return True, limpia, ""


def _leer_aprobaciones_crudo(destino: Path) -> list[dict]:
    """Lee las entradas del JSON de aprobaciones Nivel 2 (fail-closed: lista vacia ante error)."""
    if not destino.is_file():
        return []
    try:
        datos = json.loads(destino.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return []
    if not isinstance(datos, dict):
        return []
    lista = datos.get("aprobaciones")
    if not isinstance(lista, list):
        return []
    return [item for item in lista if isinstance(item, dict)]


def _escribir_json_atomico(destino: Path, datos: dict) -> None:
    destino.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".tmp_n2_", suffix=".json", dir=destino.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(datos, ensure_ascii=False, indent=2) + "\n")
        for intento in range(5):
            try:
                os.replace(tmp, destino)
                break
            except PermissionError:
                if intento == 4:
                    raise
                time.sleep(0.05)
    finally:
        with contextlib.suppress(OSError):
            if os.path.exists(tmp):
                os.unlink(tmp)


def registrar_aprobacion_nivel2(
    despacho_id: str,
    rol: str,
    ruta_relativa: str,
    *,
    aprobado_por: str = "Jeremy",
    motivo: str = "",
    ruta_registro: Path | str | None = None,
    registro: dict | None = None,
) -> dict:
    """Registra una aprobacion verificable Nivel 2 para la terna exacta `(despacho_id, rol, ruta)`.

    Fail-closed: rechaza (`ValueError`) rutas protegidas incondicionalmente (`.agents/**`,
    `shared/db/**`, `.git/**`, `.env*`), globs, rutas fuera de `nivel_2_en` o roles desconocidos.
    """
    desp = str(despacho_id or "").strip()
    if not desp:
        raise ValueError("despacho_id es obligatorio para registrar una aprobacion Nivel 2")
    rol_norm = fronteras_roles.normalizar_rol(rol)
    ok, limpia, error = _validar_aprobacion_nivel2_rol(rol_norm, ruta_relativa, registro=registro)
    if not ok or limpia is None:
        raise ValueError(error)

    destino = ruta_aprobaciones_nivel2(ruta_registro)
    existentes = _leer_aprobaciones_crudo(destino)
    clave_ruta = fronteras_roles.normalizar_ruta(limpia)
    entrada = {
        "despacho_id": desp,
        "rol": rol_norm,
        "ruta": limpia,
        "aprobado_por": str(aprobado_por or "Jeremy").strip() or "Jeremy",
        "motivo": str(motivo or "").strip(),
        "ts": _iso_lima_seguro(),
    }
    actualizadas: list[dict] = []
    reemplazada = False
    for item in existentes:
        mismo = (
            str(item.get("despacho_id") or "").strip() == desp
            and fronteras_roles.normalizar_rol(item.get("rol")) == rol_norm
            and fronteras_roles.normalizar_ruta(item.get("ruta")) == clave_ruta
        )
        if mismo:
            if not reemplazada:
                actualizadas.append(entrada)
                reemplazada = True
        else:
            actualizadas.append(item)
    if not reemplazada:
        actualizadas.append(entrada)
    _escribir_json_atomico(destino, {"version": 1, "aprobaciones": actualizadas})
    return entrada


def aprobaciones_nivel2_para_despacho(
    despacho_id: str | None,
    rol: str | None,
    *,
    ruta_registro: Path | str | None = None,
    registro: dict | None = None,
    entorno: Mapping[str, str] | None = None,
) -> list[str]:
    """Rutas Nivel 2 validas aprobadas para `(despacho_id, rol)` (re-validadas al leer)."""
    desp = str(despacho_id or "").strip()
    rol_norm = fronteras_roles.normalizar_rol(rol)
    if not desp or not rol_norm:
        return []
    destino = ruta_aprobaciones_nivel2(ruta_registro, entorno=entorno)
    rutas: list[str] = []
    for item in _leer_aprobaciones_crudo(destino):
        if str(item.get("despacho_id") or "").strip() != desp:
            continue
        if fronteras_roles.normalizar_rol(item.get("rol")) != rol_norm:
            continue
        ok, limpia, _err = _validar_aprobacion_nivel2_rol(
            rol_norm, item.get("ruta"), registro=registro
        )
        if ok and limpia is not None:
            rutas.append(limpia)
    return _unicas(rutas)


def tiene_aprobacion_nivel2(
    despacho_id: str | None,
    rol: str | None,
    relativa: str | None,
    *,
    ruta_registro: Path | str | None = None,
    registro: dict | None = None,
    entorno: Mapping[str, str] | None = None,
) -> bool:
    """True SOLO si existe aprobacion Nivel 2 valida para la terna exacta `(despacho_id, rol, relativa)`."""
    limpia = _limpiar_ruta_exacta(relativa)
    if limpia is None or es_ruta_protegida_incondicional(limpia):
        return False
    aprobadas = aprobaciones_nivel2_para_despacho(
        despacho_id,
        rol,
        ruta_registro=ruta_registro,
        registro=registro,
        entorno=entorno,
    )
    if not aprobadas:
        return False
    objetivo = fronteras_roles.normalizar_ruta(limpia)
    return any(fronteras_roles.normalizar_ruta(ruta) == objetivo for ruta in aprobadas)


def _aprobaciones_validas_efectivas(
    rol: str | None,
    *,
    aprobaciones_nivel2: Iterable[str] | None = None,
    despacho_id: str | None = None,
    ruta_registro: Path | str | None = None,
    registro: dict | None = None,
) -> list[str]:
    """Combina y valida `aprobaciones_nivel2` explicitas y las registradas para `despacho_id`."""
    if not rol:
        return []
    candidatas: list[str] = []
    if aprobaciones_nivel2 is not None:
        for ruta in aprobaciones_nivel2:
            ok, limpia, _err = _validar_aprobacion_nivel2_rol(rol, ruta, registro=registro)
            if ok and limpia is not None:
                candidatas.append(limpia)
    if despacho_id:
        candidatas.extend(
            aprobaciones_nivel2_para_despacho(
                despacho_id,
                rol,
                ruta_registro=ruta_registro,
                registro=registro,
            )
        )
    return _unicas(candidatas)


def _unicas(rutas: list[str]) -> list[str]:
    vistas: set[str] = set()
    salida: list[str] = []
    for ruta in rutas:
        clave = fronteras_roles.normalizar_ruta(ruta)
        if not clave or clave in vistas:
            continue
        vistas.add(clave)
        salida.append(ruta)
    return salida



def _casa_segmentos(patron: list[str], partes: list[str]) -> bool:
    """Casado por segmentos con `**` (cero o mas niveles)."""
    if not patron:
        return not partes
    if patron[0] == "**":
        if _casa_segmentos(patron[1:], partes):
            return True
        return bool(partes) and _casa_segmentos(patron, partes[1:])
    if not partes:
        return False
    if not fnmatch.fnmatchcase(partes[0].lower(), patron[0].lower()):
        return False
    return _casa_segmentos(patron[1:], partes[1:])


def _casa_glob(patron: str, relativa: str) -> bool:
    """True si `relativa` cae en `patron` con la semantica de la matriz (sufijos + `**`)."""
    if fronteras_roles.coincide(patron, relativa):
        return True
    partes_patron = [s for s in _limpiar_patron(patron).split("/") if s]
    if "**" not in partes_patron:
        return False
    partes = [s for s in _limpiar_patron(relativa).split("/") if s]
    return _casa_segmentos(partes_patron, partes)


def _recorrer(raiz: Path, base: str, cache: dict[str, list[str]] | None = None) -> list[str]:
    """Archivos (rutas relativas con `/`) bajo `base`, sin entrar en directorios ignorados."""
    clave = base or "."
    if cache is not None and clave in cache:
        return cache[clave]
    inicio = raiz if clave == "." else raiz / clave
    salida: list[str] = []
    if inicio.is_dir():
        for dirpath, dirnames, filenames in os.walk(inicio, followlinks=False):
            dirnames[:] = [d for d in dirnames if d.lower() not in _DIRS_IGNORADOS]
            for nombre in filenames:
                ruta = Path(dirpath) / nombre
                try:
                    if ruta.is_symlink():
                        continue
                    salida.append(ruta.relative_to(raiz).as_posix())
                except (OSError, ValueError):  # pragma: no cover - ruta fuera de la raiz
                    continue
    salida.sort()
    if cache is not None:
        cache[clave] = salida
    return salida


def _bases_de_recorrido(allow_literales: list[str]) -> list[str]:
    """Rutas de allow sin anidamiento (recorrer `src` ya cubre `src/core`)."""
    bases: list[str] = []
    for ruta in sorted(allow_literales, key=len):
        if any(ruta == base or ruta.startswith(base + "/") for base in bases):
            continue
        bases.append(ruta)
    return bases


def _hay_allow_dentro(base: str, allow_literales: list[str]) -> bool:
    """True si alguna ruta permitida cae dentro de `base` (negar `base` mataria un allow legitimo)."""
    limpia = _limpiar_patron(base)
    if not limpia or limpia == ".":
        return bool(allow_literales)
    return any(ruta == limpia or ruta.startswith(limpia + "/") for ruta in allow_literales)


def _expandir_dirs(raiz: Path, patron_dir: str) -> list[str]:
    """Directorios EXISTENTES que casan con `patron_dir` (glob de directorio)."""
    patron = _limpiar_patron(patron_dir)
    if not patron:
        return []
    if not _con_comodin(patron):
        return [patron]
    salida: list[str] = []
    try:
        candidatos = sorted(raiz.glob(patron))
    except (OSError, ValueError):  # pragma: no cover - patron invalido
        return []
    for ruta in candidatos:
        try:
            if ruta.is_symlink() or not ruta.is_dir():
                continue
            rel = ruta.relative_to(raiz).as_posix()
        except (OSError, ValueError):  # pragma: no cover - ruta fuera de la raiz
            continue
        if any(seg.lower() in _DIRS_IGNORADOS for seg in rel.split("/")):
            continue
        salida.append(rel)
    return salida


def _complemento_recursivo(
    raiz: Path, base: str, patron: str, cache: dict[str, list[str]] | None = None
) -> list[str]:
    """Archivos existentes bajo `base` que NO casan con `patron` (para negarlos uno a uno)."""
    return [
        rel
        for rel in _recorrer(raiz, base, cache)
        if not rel.lower().endswith(_SUFIJO_BYTECODE) and not _casa_glob(patron, rel)
    ]


def _complemento_directo(raiz: Path, base: str, glob_archivo: str) -> list[str]:
    """Archivos existentes directamente dentro de `base` que NO casan con `glob_archivo`."""
    inicio = raiz if base in ("", ".") else raiz / base
    if not inicio.is_dir():
        return []
    salida: list[str] = []
    try:
        hijos = sorted(inicio.iterdir())
    except OSError:  # pragma: no cover - directorio ilegible
        return []
    for hijo in hijos:
        try:
            if hijo.is_symlink() or not hijo.is_file():
                continue
            if hijo.name.lower().endswith(_SUFIJO_BYTECODE):
                continue
            if fnmatch.fnmatchcase(hijo.name.lower(), glob_archivo.lower()):
                continue
            salida.append(hijo.relative_to(raiz).as_posix())
        except (OSError, ValueError):  # pragma: no cover - ruta fuera de la raiz
            continue
    return salida


def _existentes_que_casan(
    raiz: Path, patron: str, allow_literales: list[str], cache: dict[str, list[str]]
) -> list[str]:
    """Archivos EXISTENTES que casan con `patron` dentro de las rutas permitidas del rol."""
    salida: list[str] = []
    for base in _bases_de_recorrido(allow_literales):
        for rel in _recorrer(raiz, base, cache):
            if rel.lower().endswith(_SUFIJO_BYTECODE):
                continue
            if _casa_glob(patron, rel) and rel not in salida:
                salida.append(rel)
    return sorted(salida)


def _allow_de_patron(raiz: Path, patron: str) -> tuple[list[str], list[str]]:
    """Traduce un glob de `escribe_en` a `(allow, deny_complementario)` literales."""
    limpio = _limpiar_patron(patron)
    if not limpio or limpio == ".":
        return [], []
    if not _con_comodin(limpio):
        return [limpio], []
    segmentos = limpio.split("/")
    if "**" in segmentos:
        indice = segmentos.index("**")
        base = "/".join(segmentos[:indice])
        resto = segmentos[indice + 1 :]
        if not resto:
            return ([base] if base else []), []
        if not base:
            return [], []  # '**/*.ext': "cualquier carpeta", no se concede con literales
        return [base], _complemento_recursivo(raiz, base, limpio)
    ultimo = segmentos[-1]
    cabeza = segmentos[:-1]
    if not _con_comodin(ultimo):
        # 'a/*/b.md' -> un archivo literal por cada directorio existente que casa
        return [
            f"{directorio}/{ultimo}" for directorio in _expandir_dirs(raiz, "/".join(cabeza))
        ], []
    if _con_comodin("/".join(cabeza)):
        bases = _expandir_dirs(raiz, "/".join(cabeza))
    elif cabeza:
        bases = ["/".join(cabeza)]
    else:
        return [], []  # '*.ext' suelto: no se concede con literales
    allow: list[str] = []
    deny: list[str] = []
    for base in bases:
        allow.append(base)
        deny.extend(_complemento_directo(raiz, base, ultimo))
    return allow, deny


def _deny_de_patron(
    raiz: Path, patron: str, allow_literales: list[str], cache: dict[str, list[str]]
) -> list[str]:
    """Traduce un glob de `no_escribe_en`/`nivel_2_en` a denegaciones literales."""
    limpio = _limpiar_patron(patron)
    if not limpio or limpio == ".":
        return []
    if not _con_comodin(limpio):
        return [limpio]
    segmentos = limpio.split("/")
    if "**" in segmentos:
        indice = segmentos.index("**")
        base = "/".join(segmentos[:indice])
        resto = segmentos[indice + 1 :]
        if base and not _hay_allow_dentro(base, allow_literales):
            return [base]
        if not resto:
            return [] if not base else _existentes_que_casan(raiz, limpio, allow_literales, cache)
        return _existentes_que_casan(raiz, limpio, allow_literales, cache)
    ultimo = segmentos[-1]
    cabeza = "/".join(segmentos[:-1])
    if not _con_comodin(ultimo):
        return [f"{directorio}/{ultimo}" for directorio in _expandir_dirs(raiz, cabeza)]
    if not _con_comodin(cabeza):
        if not cabeza:
            # '*.ext' en cualquier carpeta: solo se pueden negar los existentes alcanzables
            return _existentes_que_casan(raiz, limpio, allow_literales, cache)
        if not _hay_allow_dentro(cabeza, allow_literales):
            return [cabeza]
        return _existentes_que_casan(raiz, limpio, allow_literales, cache)
    deny: list[str] = []
    for base in _expandir_dirs(raiz, cabeza):
        if _hay_allow_dentro(base, allow_literales):
            deny.extend(_existentes_que_casan(raiz, f"{base}/{ultimo}", allow_literales, cache))
        else:
            deny.append(base)
    return deny


def _regla_write_file_ruta(regla: str) -> str | None:
    """Extrae `<ruta>` de `write_file(<ruta>)`, o `None` si la regla no es `write_file(...)`."""
    texto = str(regla).strip()
    if texto.startswith("write_file(") and texto.endswith(")"):
        return texto[len("write_file(") : -1].strip()
    return None


def politica_write_file(
    rol: str | None,
    raiz: Path | str | None = None,
    registro: dict | None = None,
    *,
    aprobaciones_nivel2: Iterable[str] | None = None,
    despacho_id: str | None = None,
    ruta_registro: Path | str | None = None,
) -> tuple[list[str], list[str]]:
    """Rutas LITERALES `(allow, deny)` de `write_file(...)` para `rol`, derivadas del SSOT.

    Fail-closed: un rol que no esta en el SSOT no obtiene politica (`PoliticaNoConstruibleError`),
    nunca un allow generico. Ninguna ruta lleva comodines (en `agy` los globs no protegen) ni `"."`.
    Sin aprobaciones Nivel 2, todas las rutas de `nivel_2_en` quedan en `deny`. Con aprobaciones
    explicitas validas para el rol, esas rutas exactas salen del `deny` de Nivel 2 y se agregan a
    `allow` (nunca `.agents/**`, `shared/db/**`, `.git/**` ni `.env*`).
    """
    f = fronteras_roles.frontera(rol, registro)
    if f is None:
        raise PoliticaNoConstruibleError(
            f"rol '{rol}' no esta en el SSOT: sin politica de escritura (fail-closed)"
        )
    base = Path(raiz) if raiz is not None else _RAIZ_REPO
    cache: dict[str, list[str]] = {}
    aprobadas_validas = _aprobaciones_validas_efectivas(
        f.rol,
        aprobaciones_nivel2=aprobaciones_nivel2,
        despacho_id=despacho_id,
        ruta_registro=ruta_registro,
        registro=registro,
    )
    aprobadas_claves = {fronteras_roles.normalizar_ruta(ruta) for ruta in aprobadas_validas}

    allow: list[str] = []
    deny: list[str] = []
    for patron in f.escribe_en:
        rutas_allow, rutas_deny = _allow_de_patron(base, patron)
        allow.extend(rutas_allow)
        deny.extend(rutas_deny)
    if aprobadas_validas:
        allow.extend(aprobadas_validas)
        deny = [r for r in deny if fronteras_roles.normalizar_ruta(r) not in aprobadas_claves]
    allow = [ruta for ruta in _unicas(allow) if ruta != "."]

    for patron in f.no_escribe_en:
        deny.extend(_deny_de_patron(base, patron, allow, cache))
    for patron in f.nivel_2_en:
        for ruta_n2 in _deny_de_patron(base, patron, allow, cache):
            clave_n2 = fronteras_roles.normalizar_ruta(ruta_n2)
            if clave_n2 in aprobadas_claves:
                continue
            if any(ap.startswith(clave_n2 + "/") for ap in aprobadas_claves):
                # Si un patron de directorio cubria una ruta Nivel 2 aprobada, niega los demas
                # archivos existentes bajo ese directorio en lugar de bloquear el directorio entero.
                for rel in _recorrer(base, ruta_n2, cache):
                    if fronteras_roles.normalizar_ruta(rel) not in aprobadas_claves:
                        deny.append(rel)
                continue
            deny.append(ruta_n2)
    deny = [ruta for ruta in _unicas(deny) if ruta != "."]
    for ruta in (*allow, *deny):
        if _con_comodin(ruta):
            raise PoliticaNoConstruibleError(f"regla de escritura con comodin (no protege): {ruta}")
    if len(allow) + len(deny) > LIMITE_REGLAS_WRITE_FILE:
        raise PoliticaNoConstruibleError(
            f"'{f.rol}' excede {LIMITE_REGLAS_WRITE_FILE} reglas write_file "
            f"({len(allow)} allow + {len(deny)} deny): no se puede enviar --settings completo"
        )
    return allow, deny


def aplicar_frontera_rol(
    settings: dict,
    rol: str | None,
    raiz: Path | str | None = None,
    *,
    aprobaciones_nivel2: Iterable[str] | None = None,
    despacho_id: str | None = None,
    ruta_registro: Path | str | None = None,
    registro: dict | None = None,
) -> dict:
    """Sustituye el allow generico de escritura por la frontera LITERAL del rol (fail-closed).

    Todo `write_file(...)` del allow base se descarta: la unica fuente es la matriz del SSOT. Con
    `rol=None` no se concede ninguna escritura (no se inventa un rol). Las reglas de comando se
    conservan tal cual. Con aprobaciones Nivel 2 validas para el rol, esas rutas exactas se
    excluyen del `deny` y se agregan al `allow`. `write_file(.agents)` permanece SIEMPRE en `deny`.
    Muta y devuelve `settings` (el llamador ya trabaja sobre una copia).
    """
    permisos = settings.get("permissions")
    if not isinstance(permisos, dict):
        permisos = {}
        settings["permissions"] = permisos
    allow = permisos.get("allow")
    if allow is None:
        allow = []
    elif not isinstance(allow, list):
        raise TypeError("settings_json para agy: 'permissions.allow' debe ser una lista")
    deny = permisos.get("deny")
    if deny is None:
        deny = []
    elif not isinstance(deny, list):
        raise TypeError("settings_json para agy: 'permissions.deny' debe ser una lista")
    else:
        deny = list(deny)

    aprobadas_validas = _aprobaciones_validas_efectivas(
        rol,
        aprobaciones_nivel2=aprobaciones_nivel2,
        despacho_id=despacho_id,
        ruta_registro=ruta_registro,
        registro=registro,
    )
    aprobadas_claves = {fronteras_roles.normalizar_ruta(ruta) for ruta in aprobadas_validas}

    rutas_allow, rutas_deny = (
        politica_write_file(
            rol,
            raiz=raiz,
            registro=registro,
            aprobaciones_nivel2=aprobadas_validas,
        )
        if rol
        else ([], [])
    )
    sin_write = [str(regla) for regla in allow if not str(regla).strip().startswith("write_file(")]
    permisos["allow"] = sin_write + [f"write_file({ruta})" for ruta in rutas_allow]

    deny_filtrado: list[str] = []
    for regla in deny:
        ruta_regla = _regla_write_file_ruta(str(regla))
        if (
            ruta_regla is not None
            and not es_ruta_protegida_incondicional(ruta_regla)
            and fronteras_roles.normalizar_ruta(ruta_regla) in aprobadas_claves
        ):
            continue
        deny_filtrado.append(regla)

    existentes = {str(regla).strip() for regla in deny_filtrado}
    for ruta in rutas_deny:
        regla = f"write_file({ruta})"
        if regla not in existentes:
            deny_filtrado.append(regla)
            existentes.add(regla)
    if "write_file(.agents)" not in existentes:
        deny_filtrado.append("write_file(.agents)")
    permisos["deny"] = deny_filtrado
    return settings


def _main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(
        description="Politica de escritura literal por rol para agy headless (matriz del SSOT)."
    )
    parser.add_argument("--rol", required=True, help="Rol a consultar.")
    args = parser.parse_args(argv)
    try:
        allow, deny = politica_write_file(args.rol)
    except PoliticaNoConstruibleError as exc:
        print(f"Politica no construible: {exc}")
        return 2
    print(json.dumps({"rol": args.rol, "allow": allow, "deny": deny}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(_main())

