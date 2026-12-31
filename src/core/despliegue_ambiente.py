"""Bootstrap idempotente de un ambiente nuevo del Ecosistema (CLI).

Verifica y aplica los requisitos de arranque de una maquina nueva:

1. existe el interprete del `.venv` del repo (`<raiz>/.venv/Scripts/python.exe`);
2. la entrada MCP `ecosistema-despacho` esta instalada y es coherente con
   `src.core.mcp_despacho.construir_entrada_cline()` (comando, args, cwd, timeout,
   `disabled` y `autoApprove` que incluye las 4 herramientas de despacho);
3. `archivos_cline` (informativo): presencia de `.clinerules`, `.clineignore`, `.cline/rules/`
   y `.cline/hooks/PreToolUse.py` en la raiz del repo;
4. `agy_exe`: el ejecutable de `agy` se localiza con la MISMA resolucion que el despacho
   (`roles_repo.encontrar_agy`: PATH o `<perfil>\\AppData\\Local\\agy\\bin\\agy.exe`);
5. `agy_en_path`: su carpeta esta en el PATH **del usuario** (`HKCU\\Environment`, leido del
   registro, nunca del shell).

Los pasos 3 y 4 son INFORMATIVOS: sin `agy` el despacho por `openrouter` funciona, asi que no
tumban el veredicto del resto de pasos. `--aplicar` ademas agrega esa carpeta al PATH del
usuario de forma idempotente (no duplica, no reordena, no toca el PATH de sistema) y notifica
a Windows con `WM_SETTINGCHANGE`.

`--check` es solo lectura; `--aplicar` reutiliza `mcp_despacho.instalar_en_cline()` y al final
revalida con el mismo chequeo. No lanza `cline-cli`, no toca `shared/db/`, no escribe fuera de
`logs/` y no valida credenciales: la configuracion del ambiente no es de su competencia.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from src.core.mcp_despacho import AUTO_APPROVE as HERRAMIENTAS_AUTO_APPROVE

_ROOT = Path(__file__).resolve().parents[2]
NOMBRE_SERVIDOR = "ecosistema-despacho"
HERRAMIENTA_CLAVE = "despachar_y_esperar"
ARCHIVOS_CLINE_ESPERADOS: tuple[str, ...] = (
    ".clinerules",
    ".clineignore",
    ".cline/rules",
    ".cline/hooks/PreToolUse.py",
)
_TIMEOUT_IMPORT_S = 120
# Instalacion de agy en el perfil del usuario, derivada de `Path.home()` (nunca de una variable
# del shell: la barrera F2 prohibe leer el entorno desde este modulo).
RUTA_AGY_PERFIL = ("AppData", "Local", "agy", "bin", "agy.exe")
_SUBLLAVE_ENTORNO = "Environment"
_NOMBRE_PATH = "Path"
_MARCA_LOCALAPPDATA = "%localappdata%"
CLAVES_RUTAS_EXTERNAS = ("GENEALOGIA_ROOT", "GENEALOGIA_DIR", "GENEALOGIA_REPO_DIR")
GENEALOGIA_REPO_URL = "https://github.com/jeremyvillanuevar/genealogia-familiar.git"
GENEALOGIA_REPO_DIR_DEFECTO = Path(r"C:\Proyectos\genealogia-familiar")
CLAVE_GENEALOGIA_REPO_DIR = "GENEALOGIA_REPO_DIR"
CLAVES_TELEGRAM: tuple[str, ...] = ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID")
NOMBRE_TAREA_BUZON = "EcosistemaBuzonOrdenes"
ENV_ORIGEN_VAR = "ECOSISTEMA_ENV_ORIGEN"


def _paso(nombre: str, ok: bool, detalle: str, *, informativo: bool = False) -> dict[str, Any]:
    """Un paso/hallazgo del bootstrap: nombre estable, veredicto y detalle legible.

    `informativo=True` = se reporta pero NO cambia el veredicto global (p. ej. falta `agy`,
    que solo afecta a quien despache por esa bolsa).
    """
    return {"paso": nombre, "ok": bool(ok), "detalle": detalle, "informativo": bool(informativo)}


def _configurar_stream_utf8(stream: Any) -> None:
    reconfigure = getattr(stream, "reconfigure", None)
    if reconfigure is not None:
        with contextlib.suppress(ValueError, OSError):
            reconfigure(encoding="utf-8", errors="backslashreplace")


def ruta_config_defecto() -> Path:
    """Ruta estandar del registro de servidores MCP de Cline."""
    return Path.home() / ".cline" / "data" / "settings" / "cline_mcp_settings.json"


def ruta_python_venv() -> Path:
    """Interprete que el ambiente nuevo debe tener en la raiz del repo."""
    return _ROOT / ".venv" / "Scripts" / "python.exe"


def ruta_dotenv() -> Path:
    """Ruta esperada del archivo `.env` en la raiz del repo (nunca se imprimen sus valores)."""
    return _ROOT / ".env"


def _resolver_origen_env(
    env_origen: str | Path | None = None, *, entorno: Mapping[str, str] | None = None
) -> Path | None:
    """Resuelve la ruta al `.env` de origen desde `--env-origen` o `ECOSISTEMA_ENV_ORIGEN`."""
    crudo: str | None = None
    if env_origen is not None:
        crudo = str(env_origen).strip()
    if not crudo:
        fuente = entorno if entorno is not None else os.environ
        crudo = (fuente.get(ENV_ORIGEN_VAR) or "").strip()
    if not crudo:
        return None
    ruta = Path(crudo)
    if ruta.is_dir():
        return ruta / ".env"
    return ruta


def _extraer_lineas_env(contenido: str) -> list[tuple[str, str, str]]:
    """Devuelve lista de (clave, valor_sin_comillas, linea_cruda) para lineas validas de `.env`."""
    resultado: list[tuple[str, str, str]] = []
    for linea in contenido.splitlines():
        coincidencia = _RE_LINEA_ENV.match(linea)
        if not coincidencia:
            continue
        clave, resto = coincidencia.group(1), coincidencia.group(2)
        resultado.append((clave, _valor_env_sin_comillas(resto), linea))
    return resultado


def _calcular_claves_faltantes_env(
    contenido_origen: str, contenido_destino: str
) -> tuple[list[tuple[str, str]], list[str]]:
    """Calcula las claves presentes en `origen` que faltan en `destino`.

    Reglas:
    - Si una clave ya existe en `destino` (incluso vacia), NO se toca ni se incluye.
    - Las rutas por PC (`CLAVES_RUTAS_EXTERNAS`) NO se copian desde el origen en esta fusion;
      se devuelven aparte en `rutas_omitidas` si faltan en destino.
    - Devuelve `(lineas_a_agregar, rutas_omitidas)` donde `lineas_a_agregar` son tuplas
      `(clave, linea_cruda)`.
    """
    claves_destino = {clave for clave, _val, _linea in _extraer_lineas_env(contenido_destino)}
    rutas_locales = set(CLAVES_RUTAS_EXTERNAS)
    lineas_a_agregar: list[tuple[str, str]] = []
    rutas_omitidas: list[str] = []
    vistas_origen: set[str] = set()
    for clave, valor, linea_cruda in _extraer_lineas_env(contenido_origen):
        if clave in vistas_origen:
            continue
        vistas_origen.add(clave)
        if clave in claves_destino:
            continue
        if clave in rutas_locales:
            if valor:
                rutas_omitidas.append(clave)
            continue
        lineas_a_agregar.append((clave, linea_cruda))
    return lineas_a_agregar, rutas_omitidas


def _verificar_env_origen(origen: Path, *, destino: Path | None = None) -> dict[str, Any]:
    """Paso informativo `env_origen`: solo lectura, nunca imprime valores ni rutas."""
    if not origen.is_file():
        return _paso(
            "env_origen",
            False,
            "origen no encontrado: el archivo .env de origen no es alcanzable",
            informativo=True,
        )
    ruta_destino = Path(destino) if destino is not None else ruta_dotenv()
    if not ruta_destino.is_file():
        return _paso("env_origen", True, "archivo .env de origen alcanzable (contenido no inspeccionado)")
    try:
        contenido_origen = origen.read_text(encoding="utf-8", errors="replace")
        contenido_destino = ruta_destino.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return _paso(
            "env_origen",
            True,
            "archivo .env de origen alcanzable; .env ya existe (no se pudieron comparar claves)",
        )
    faltantes, rutas_omitidas = _calcular_claves_faltantes_env(contenido_origen, contenido_destino)
    if faltantes:
        nombres = ", ".join(clave for clave, _linea in faltantes)
        extra = f"; rutas por PC no copiables: {', '.join(rutas_omitidas)}" if rutas_omitidas else ""
        return _paso(
            "env_origen",
            False,
            f"archivo .env de origen alcanzable; .env ya existe; faltan {len(faltantes)} clave(s): "
            f"{nombres}{extra} (sin valores)",
            informativo=True,
        )
    extra = f"; rutas por PC no copiables: {', '.join(rutas_omitidas)}" if rutas_omitidas else ""
    return _paso(
        "env_origen",
        True,
        f"archivo .env de origen alcanzable; .env ya existe; sin claves faltantes{extra} "
        "(valores no inspeccionados)",
    )


_RE_LINEA_ENV = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=(.*)$")


def _valor_env_sin_comillas(crudo: str) -> str:
    valor = crudo.strip()
    if len(valor) >= 2 and valor[0] == valor[-1] and valor[0] in ("'", '"'):
        valor = valor[1:-1].strip()
    return valor


def _fusionar_rutas_locales_en_env(contenido_origen: str, rutas_locales: Mapping[str, str]) -> tuple[str, list[str]]:
    """Preserva rutas locales por PC si el `.env` de origen las trae vacias o ausentes.

    Nunca registra ni devuelve los valores, solo los nombres de las claves preservadas.
    """
    if not rutas_locales:
        return contenido_origen, []
    claves_objetivo = set(rutas_locales)
    claves_en_origen_con_valor: set[str] = set()
    lineas_origen = contenido_origen.splitlines()
    nuevas_lineas: list[str] = []
    preservadas: list[str] = []
    for linea in lineas_origen:
        coincidencia = _RE_LINEA_ENV.match(linea)
        if not coincidencia:
            nuevas_lineas.append(linea)
            continue
        clave, resto = coincidencia.group(1), coincidencia.group(2)
        if clave not in claves_objetivo:
            nuevas_lineas.append(linea)
            continue
        valor_origen = _valor_env_sin_comillas(resto)
        if valor_origen:
            claves_en_origen_con_valor.add(clave)
            nuevas_lineas.append(linea)
        else:
            nuevas_lineas.append(f"{clave}={rutas_locales[clave]}")
            if clave not in preservadas:
                preservadas.append(clave)
    for clave, valor_local in rutas_locales.items():
        if clave not in claves_en_origen_con_valor and clave not in preservadas:
            nuevas_lineas.append(f"{clave}={valor_local}")
            preservadas.append(clave)
    if not preservadas:
        return contenido_origen, []
    salto = "\r\n" if "\r\n" in contenido_origen else "\n"
    final = salto.join(nuevas_lineas)
    if contenido_origen.endswith(("\r\n", "\n")):
        final += salto
    return final, preservadas


def aplicar_env_origen(
    origen: Path, *, destino: Path | None = None, forzar: bool = False
) -> dict[str, Any]:
    """Copia o fusiona claves faltantes desde `origen` hacia `.env` sin imprimir valores.

    - Si `.env` NO existe: copia completa desde `origen`.
    - Si `.env` ya existe y `forzar=False`: agrega UNICAMENTE las claves que faltan en `.env`
      tomandolas del origen, sin modificar ninguna linea ni valor existente (incluso si el valor
      existente esta vacio). Si no hay claves faltantes, no reescribe el archivo. Las rutas por PC
      (`CLAVES_RUTAS_EXTERNAS`) no se copian en esta fusion para no mezclar rutas entre PCs.
    - Si `.env` ya existe y `forzar=True`: sobrescribe con el contenido del origen, preservando
      las rutas locales (`CLAVES_RUTAS_EXTERNAS`) que el origen traiga vacias o ausentes.
    """
    ruta_destino = Path(destino) if destino is not None else ruta_dotenv()
    if not origen.is_file():
        return _paso("env_copia", False, "origen no encontrado: no se copio .env", informativo=True)
    try:
        if origen.resolve() == ruta_destino.resolve():
            return _paso("env_copia", True, "omitido: el origen y el destino son el mismo archivo")
    except OSError:
        pass
    existia = ruta_destino.exists()
    if existia and not forzar:
        try:
            with ruta_destino.open("r", encoding="utf-8", errors="replace", newline="") as fh:
                contenido_destino = fh.read()
            contenido_origen = origen.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            return _paso(
                "env_copia",
                False,
                f"error al leer .env para fusionar claves ({type(exc).__name__})",
                informativo=True,
            )
        faltantes, rutas_omitidas = _calcular_claves_faltantes_env(contenido_origen, contenido_destino)
        if not faltantes:
            extra = f"; rutas por PC no copiadas: {', '.join(rutas_omitidas)}" if rutas_omitidas else ""
            return _paso(
                "env_copia",
                True,
                f"omitido: .env ya existe; sin claves faltantes (no se modifico){extra}",
            )
        salto = "\r\n" if "\r\n" in contenido_destino else "\n"
        prefijo_sep = ""
        if contenido_destino and not contenido_destino.endswith(("\r\n", "\n")):
            prefijo_sep = salto
        bloque = salto.join(linea for _clave, linea in faltantes) + salto
        nuevo_contenido = f"{contenido_destino}{prefijo_sep}{bloque}"
        try:
            with ruta_destino.open("w", encoding="utf-8", newline="") as fh:
                fh.write(nuevo_contenido)
        except OSError as exc:
            return _paso(
                "env_copia",
                False,
                f"error al actualizar .env con claves faltantes ({type(exc).__name__})",
                informativo=True,
            )
        nombres = ", ".join(clave for clave, _linea in faltantes)
        extra = f"; rutas por PC no copiadas: {', '.join(rutas_omitidas)}" if rutas_omitidas else ""
        return _paso(
            "env_copia",
            True,
            f".env ya existe: se agregaron {len(faltantes)} clave(s) faltante(s): {nombres}{extra}",
        )
    rutas_locales = _leer_claves_rutas_dotenv(ruta_destino) if existia else {}
    preservadas: list[str] = []
    try:
        ruta_destino.parent.mkdir(parents=True, exist_ok=True)
        if existia and rutas_locales:
            contenido_origen = origen.read_text(encoding="utf-8", errors="replace")
            contenido_final, preservadas = _fusionar_rutas_locales_en_env(contenido_origen, rutas_locales)
            if preservadas:
                ruta_destino.write_text(contenido_final, encoding="utf-8")
            else:
                shutil.copy2(origen, ruta_destino)
        else:
            shutil.copy2(origen, ruta_destino)
    except shutil.SameFileError:
        return _paso("env_copia", True, "omitido: el origen y el destino son el mismo archivo")
    except OSError as exc:
        return _paso(
            "env_copia",
            False,
            f"error al copiar .env desde el origen ({type(exc).__name__})",
            informativo=True,
        )
    if existia:
        extra = f"; rutas locales preservadas: {', '.join(preservadas)}" if preservadas else ""
        return _paso("env_copia", True, f"copiado: .env sobrescrito desde el origen (--forzar-env){extra}")
    return _paso("env_copia", True, "copiado: .env creado desde el origen")


def _claves_rutas_cli() -> tuple[tuple[str, str], ...]:
    """Pares `(clave, valor portable por defecto)` de las rutas de las CLI (mismos del despacho)."""
    from src.core.roles_repo import (
        AGY_CLI_PATH_DEFECTO,
        CLAVE_AGY_CLI_PATH,
        CLAVE_CLINE_CLI_PATH,
        CLINE_CLI_PATH_DEFECTO,
    )

    return (
        (CLAVE_CLINE_CLI_PATH, CLINE_CLI_PATH_DEFECTO),
        (CLAVE_AGY_CLI_PATH, AGY_CLI_PATH_DEFECTO),
    )


def aplicar_rutas_cli_env(*, ruta_env: Path | None = None) -> dict[str, Any]:
    """Agrega `CLINE_CLI_PATH`/`AGY_CLI_PATH` al `.env` local SOLO si faltan (idempotente).

    Nunca crea el `.env` desde cero, nunca sobrescribe valores existentes y nunca imprime valores:
    solo reporta los NOMBRES de las claves agregadas.
    """
    ruta = Path(ruta_env) if ruta_env is not None else ruta_dotenv()
    if not ruta.is_file():
        return _paso(
            "env_rutas_cli",
            False,
            f"omitido: falta {ruta.name} (no se crea desde cero; copia .env.example)",
            informativo=True,
        )
    try:
        contenido = ruta.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        return _paso(
            "env_rutas_cli",
            False,
            f"error al leer {ruta.name} para las rutas de CLI ({type(exc).__name__})",
            informativo=True,
        )
    definidas = {clave for clave, _valor, _linea in _extraer_lineas_env(contenido)}
    faltantes = [(clave, valor) for clave, valor in _claves_rutas_cli() if clave not in definidas]
    if not faltantes:
        return _paso("env_rutas_cli", True, f"omitido: {ruta.name} ya define las rutas de las CLI")
    salto = "\r\n" if "\r\n" in contenido else "\n"
    prefijo = "" if not contenido or contenido.endswith(("\r\n", "\n")) else salto
    bloque = salto.join(f"{clave}={valor}" for clave, valor in faltantes) + salto
    try:
        with ruta.open("a", encoding="utf-8", newline="") as fh:
            fh.write(f"{prefijo}{bloque}")
    except OSError as exc:
        return _paso(
            "env_rutas_cli",
            False,
            f"error al actualizar {ruta.name} con las rutas de CLI ({type(exc).__name__})",
            informativo=True,
        )
    nombres = ", ".join(clave for clave, _valor in faltantes)
    return _paso(
        "env_rutas_cli",
        True,
        f"{ruta.name}: se agregaron {len(faltantes)} clave(s) faltante(s): {nombres}",
    )


def _verificar_rutas_cli(*, ruta_env: Path | None = None) -> dict[str, Any]:
    """Paso informativo (solo lectura): informa si faltan las claves de rutas de CLI en `.env`."""
    ruta = Path(ruta_env) if ruta_env is not None else ruta_dotenv()
    if not ruta.is_file():
        return _paso(
            "env_rutas_cli",
            False,
            f"omitido: falta {ruta.name} (no se inspeccionan valores)",
            informativo=True,
        )
    try:
        contenido = ruta.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        return _paso(
            "env_rutas_cli",
            False,
            f"error al leer {ruta.name} ({type(exc).__name__})",
            informativo=True,
        )
    definidas = {clave for clave, _valor, _linea in _extraer_lineas_env(contenido)}
    faltantes = [clave for clave, _valor in _claves_rutas_cli() if clave not in definidas]
    if faltantes:
        return _paso(
            "env_rutas_cli",
            False,
            f"{ruta.name}: faltan claves de rutas de CLI: {', '.join(faltantes)} "
            "(las agrega --aplicar; no se escribe en modo --check)",
            informativo=True,
        )
    return _paso("env_rutas_cli", True, f"{ruta.name}: rutas de CLI definidas (valores no inspeccionados)")


def _leer_claves_rutas_dotenv(ruta_env: Path) -> dict[str, str]:
    """Extrae SOLO `CLAVES_RUTAS_EXTERNAS` de `.env` con stdlib (nunca toca secretos)."""
    encontradas: dict[str, str] = {}
    if not ruta_env.is_file():
        return encontradas
    try:
        contenido = ruta_env.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return encontradas
    objetivo = set(CLAVES_RUTAS_EXTERNAS)
    for linea in contenido.splitlines():
        limpia = linea.strip()
        if not limpia or limpia.startswith("#") or "=" not in limpia:
            continue
        clave, valor = limpia.split("=", 1)
        clave = clave.strip()
        if clave not in objetivo:
            continue
        valor = valor.strip()
        if len(valor) >= 2 and valor[0] == valor[-1] and valor[0] in ("'", '"'):
            valor = valor[1:-1].strip()
        if valor:
            encontradas[clave] = valor
    return encontradas


def _verificar_dotenv(*, ruta_env: Path | None = None) -> dict[str, Any]:
    """Paso informativo `dotenv_archivo`: solo presencia de `.env`, sin inspeccionar valores."""
    ruta = Path(ruta_env) if ruta_env is not None else ruta_dotenv()
    if ruta.is_file():
        return _paso("dotenv_archivo", True, f".env ya existe: {ruta.name} (valores no inspeccionados)")
    return _paso(
        "dotenv_archivo",
        False,
        f"falta {ruta.name} en {ruta.parent}; copia .env.example a .env y completa las claves locales",
        informativo=True,
    )


def _leer_estado_claves_dotenv(
    ruta_env: Path, claves: tuple[str, ...], *, entorno: Mapping[str, str] | None = None
) -> dict[str, str]:
    """Devuelve para cada clave su estado: `'definida'`, `'vacia'` o `'no definida'`.

    Nunca devuelve ni expone valores reales.
    """
    estados: dict[str, str] = {clave: "no definida" for clave in claves}
    if ruta_env.is_file():
        try:
            contenido = ruta_env.read_text(encoding="utf-8", errors="replace")
        except OSError:
            contenido = ""
        objetivo = set(claves)
        for clave, valor, _linea in _extraer_lineas_env(contenido):
            if clave in objetivo:
                estados[clave] = "definida" if valor else "vacia"
    if entorno is not None:
        for clave in claves:
            if clave in entorno:
                estados[clave] = "definida" if (entorno.get(clave) or "").strip() else "vacia"
    return estados


def _verificar_telegram_env(
    *, ruta_env: Path | None = None, entorno: Mapping[str, str] | None = None
) -> dict[str, Any]:
    """Paso informativo `telegram_env`: reporta si las claves de Telegram estan definidas o vacias."""
    ruta = Path(ruta_env) if ruta_env is not None else ruta_dotenv()
    estados = _leer_estado_claves_dotenv(ruta, CLAVES_TELEGRAM, entorno=entorno)
    detalle = ", ".join(f"{clave}={estado}" for clave, estado in estados.items())
    ok = all(estado == "definida" for estado in estados.values())
    return _paso("telegram_env", ok, detalle, informativo=True)


def _es_windows() -> bool:
    """Indica si el proceso corre en Windows (separado para facilitar mocks en tests)."""
    return os.name == "nt"


def _escapar_ps_simple(valor: str) -> str:
    """Escapa comillas simples para incrustar una ruta en un literal single-quoted de PowerShell."""
    return valor.replace("'", "''")


def _comando_consulta_tarea_buzon(nombre: str = NOMBRE_TAREA_BUZON) -> list[str]:
    nombre_esc = _escapar_ps_simple(nombre)
    script = (
        f"$t = Get-ScheduledTask -TaskName '{nombre_esc}' -ErrorAction SilentlyContinue; "
        "if ($null -eq $t) { Write-Output 'NO_EXISTE' } "
        "else { Write-Output ('ESTADO:' + $t.State) }"
    )
    return ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script]


def _comando_registro_tarea_buzon(
    repo: Path, python_exe: Path, nombre: str = NOMBRE_TAREA_BUZON
) -> list[str]:
    """Construye el comando PowerShell idempotente para crear/actualizar `EcosistemaBuzonOrdenes`."""
    nombre_esc = _escapar_ps_simple(nombre)
    repo_esc = _escapar_ps_simple(str(repo))
    py_esc = _escapar_ps_simple(str(python_exe))
    # Accion identica a la existente en YOSI y scripts/registrar_buzon_autoarranque.ps1:
    # powershell.exe -NoProfile -WindowStyle Hidden -Command "& '<repo>\.venv\Scripts\python.exe' -m src.core.buzon_ordenes iniciar"
    script = (
        f"$nombre = '{nombre_esc}'; "
        f"$repo = '{repo_esc}'; "
        f"$py = '{py_esc}'; "
        "$previa = Get-ScheduledTask -TaskName $nombre -ErrorAction SilentlyContinue; "
        "$existia = $null -ne $previa; "
        "if ($existia) { Stop-ScheduledTask -TaskName $nombre -ErrorAction SilentlyContinue }; "
        "$arg = \"-NoProfile -WindowStyle Hidden -Command `\"& '$py' -m src.core.buzon_ordenes iniciar`\"\"; "
        "$accion = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument $arg -WorkingDirectory $repo; "
        "$ajustes = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable; "
        "$principal = New-ScheduledTaskPrincipal -UserId \"$env:USERDOMAIN\\$env:USERNAME\" -LogonType Interactive -RunLevel Limited; "
        "Register-ScheduledTask -TaskName $nombre -Action $accion -Settings $ajustes "
        "-Principal $principal -Description 'Buzon de ordenes del Ecosistema Multiagente (Telegram + cola local)' -Force | Out-Null; "
        "Start-ScheduledTask -TaskName $nombre; "
        "if ($existia) { Write-Output 'ACTUALIZADA' } "
        "else { Write-Output 'CREADA' }"
    )
    return ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script]


def _verificar_tarea_buzon(*, runner=None, es_windows=None) -> dict[str, Any]:
    """Paso informativo `tarea_buzon_telegram`: consulta estado sin crear ni modificar tareas."""
    en_windows = _es_windows() if es_windows is None else bool(es_windows)
    if not en_windows:
        return _paso(
            "tarea_buzon_telegram",
            True,
            "no aplica fuera de Windows (tarea programada solo soportada en Windows)",
            informativo=True,
        )
    ejecutar = runner or subprocess.run
    try:
        proc = ejecutar(
            _comando_consulta_tarea_buzon(),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return _paso(
            "tarea_buzon_telegram",
            False,
            f"no se pudo consultar la tarea {NOMBRE_TAREA_BUZON}: {type(exc).__name__}",
            informativo=True,
        )
    if proc.returncode != 0:
        return _paso(
            "tarea_buzon_telegram",
            False,
            f"error al consultar la tarea {NOMBRE_TAREA_BUZON} (rc {proc.returncode})",
            informativo=True,
        )
    salida = (proc.stdout or "").strip()
    if "NO_EXISTE" in salida:
        return _paso(
            "tarea_buzon_telegram",
            False,
            f"tarea {NOMBRE_TAREA_BUZON} no existe (opcional; usa --aplicar --con-bot-telegram)",
            informativo=True,
        )
    for linea in salida.splitlines():
        limpia = linea.strip()
        if limpia.startswith("ESTADO:"):
            estado = limpia.split(":", 1)[1].strip()
            if estado.lower() == "running":
                return _paso(
                    "tarea_buzon_telegram",
                    True,
                    f"tarea {NOMBRE_TAREA_BUZON} existe y esta corriendo ({estado})",
                    informativo=True,
                )
            if estado.lower() == "disabled":
                return _paso(
                    "tarea_buzon_telegram",
                    False,
                    f"tarea {NOMBRE_TAREA_BUZON} existe pero esta deshabilitada ({estado})",
                    informativo=True,
                )
            return _paso(
                "tarea_buzon_telegram",
                True,
                f"tarea {NOMBRE_TAREA_BUZON} existe y esta detenida ({estado})",
                informativo=True,
            )
    return _paso(
        "tarea_buzon_telegram",
        False,
        f"estado no reconocido para la tarea {NOMBRE_TAREA_BUZON}",
        informativo=True,
    )


def aplicar_tarea_buzon(
    *, raiz: Path | None = None, ruta_python: Path | None = None, runner=None, es_windows=None
) -> dict[str, Any]:
    """Registra o actualiza (y reinicia) la tarea programada `EcosistemaBuzonOrdenes` (opt-in)."""
    en_windows = _es_windows() if es_windows is None else bool(es_windows)
    if not en_windows:
        return _paso(
            "tarea_buzon_telegram",
            False,
            "omitido: la tarea programada solo aplica en Windows",
            informativo=True,
        )
    repo = Path(raiz) if raiz is not None else _ROOT
    python_exe = Path(ruta_python) if ruta_python is not None else ruta_python_venv()
    if not python_exe.is_file():
        return _paso(
            "tarea_buzon_telegram",
            False,
            "omitido (fail-closed): falta el interprete del .venv",
        )
    ejecutar = runner or subprocess.run
    try:
        proc = ejecutar(
            _comando_registro_tarea_buzon(repo, python_exe),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return _paso(
            "tarea_buzon_telegram",
            False,
            f"no se pudo registrar/actualizar la tarea {NOMBRE_TAREA_BUZON}: {type(exc).__name__}",
        )
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "").strip().splitlines()
        detalle_err = err[-1] if err else "sin detalle"
        return _paso(
            "tarea_buzon_telegram",
            False,
            f"fallo al registrar/actualizar la tarea {NOMBRE_TAREA_BUZON} (rc {proc.returncode}): {detalle_err}",
        )
    salida = (proc.stdout or "").strip()
    if "ACTUALIZADA" in salida:
        return _paso(
            "tarea_buzon_telegram",
            True,
            f"tarea {NOMBRE_TAREA_BUZON} actualizada y reiniciada (sin trigger de inicio de sesion)",
        )
    return _paso(
        "tarea_buzon_telegram",
        True,
        f"tarea {NOMBRE_TAREA_BUZON} registrada e iniciada (sin trigger de inicio de sesion, interactivo)",
    )


def _resolver_genealogia_repo_dir(genealogia_repo_dir: str | Path | None = None) -> Path:
    """Resuelve la carpeta destino del repo de codigo `genealogia-familiar`."""
    if genealogia_repo_dir is not None and str(genealogia_repo_dir).strip():
        return Path(str(genealogia_repo_dir).strip())
    return GENEALOGIA_REPO_DIR_DEFECTO


def _es_repo_git(destino: Path) -> bool:
    return (destino / ".git").exists()


def _ejecutar_cmd(cmd: list[str], *, runner=None, timeout: int = 120, cwd: Path | None = None):
    ejecutar = runner or subprocess.run
    kwargs: dict[str, Any] = {
        "capture_output": True,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "timeout": timeout,
        "check": False,
    }
    if cwd is not None:
        kwargs["cwd"] = str(cwd)
    return ejecutar(cmd, **kwargs)


def _fijar_genealogia_repo_dir_env(
    destino: Path, *, ruta_env: Path | None = None
) -> dict[str, Any]:
    """Fija `GENEALOGIA_REPO_DIR=<destino>` en `.env` solo si falta o esta vacia.

    Nunca sobrescribe un valor existente ni toca o imprime otras claves.
    """
    ruta = Path(ruta_env) if ruta_env is not None else ruta_dotenv()
    valor_nuevo = str(destino)
    linea_nueva = f"{CLAVE_GENEALOGIA_REPO_DIR}={valor_nuevo}"

    if not ruta.exists():
        try:
            ruta.parent.mkdir(parents=True, exist_ok=True)
            with ruta.open("w", encoding="utf-8", newline="") as fh:
                fh.write(linea_nueva + "\n")
        except OSError as exc:
            return _paso(
                "genealogia_env",
                False,
                f"no se pudo crear {ruta.name} para fijar {CLAVE_GENEALOGIA_REPO_DIR} ({type(exc).__name__})",
            )
        return _paso(
            "genealogia_env",
            True,
            f"{CLAVE_GENEALOGIA_REPO_DIR} definida en {ruta.name}: {valor_nuevo}",
        )

    try:
        with ruta.open("r", encoding="utf-8", errors="replace", newline="") as fh:
            contenido = fh.read()
    except OSError as exc:
        return _paso(
            "genealogia_env",
            False,
            f"no se pudo leer {ruta.name} ({type(exc).__name__})",
        )

    salto = "\r\n" if "\r\n" in contenido else "\n"
    lineas = contenido.splitlines()
    indice_objetivo: int | None = None
    for idx, linea in enumerate(lineas):
        coincidencia = _RE_LINEA_ENV.match(linea)
        if not coincidencia:
            continue
        clave, resto = coincidencia.group(1), coincidencia.group(2)
        if clave != CLAVE_GENEALOGIA_REPO_DIR:
            continue
        valor_actual = _valor_env_sin_comillas(resto)
        if valor_actual:
            return _paso(
                "genealogia_env",
                True,
                f"sin cambios: {CLAVE_GENEALOGIA_REPO_DIR} ya estaba definida en {ruta.name}",
            )
        if indice_objetivo is None:
            indice_objetivo = idx

    if indice_objetivo is not None:
        lineas[indice_objetivo] = linea_nueva
        nuevo_contenido = salto.join(lineas) + (salto if contenido.endswith(("\r\n", "\n")) else "")
        accion = "completada (estaba vacia)"
    else:
        prefijo_sep = ""
        if contenido and not contenido.endswith(("\r\n", "\n")):
            prefijo_sep = salto
        nuevo_contenido = f"{contenido}{prefijo_sep}{linea_nueva}{salto}"
        accion = "agregada"

    try:
        with ruta.open("w", encoding="utf-8", newline="") as fh:
            fh.write(nuevo_contenido)
    except OSError as exc:
        return _paso(
            "genealogia_env",
            False,
            f"no se pudo actualizar {ruta.name} ({type(exc).__name__})",
        )
    return _paso(
        "genealogia_env",
        True,
        f"{CLAVE_GENEALOGIA_REPO_DIR} {accion} en {ruta.name}: {valor_nuevo}",
    )


def _archivo_dependencias_genealogia(destino: Path) -> Path | None:
    req = destino / "requirements.txt"
    if req.is_file():
        return req
    pyproj = destino / "pyproject.toml"
    if pyproj.is_file():
        return pyproj
    return None


def _ruta_python_venv_destino(destino: Path) -> Path:
    if _es_windows():
        return destino / ".venv" / "Scripts" / "python.exe"
    return destino / ".venv" / "bin" / "python"


def _preparar_venv_genealogia(destino: Path, *, runner=None) -> dict[str, Any]:
    dep = _archivo_dependencias_genealogia(destino)
    if dep is None:
        return _paso(
            "genealogia_venv",
            True,
            "sin dependencias declaradas (no se creo .venv)",
            informativo=True,
        )

    venv_dir = destino / ".venv"
    venv_py = _ruta_python_venv_destino(destino)
    creado = False
    if not venv_py.is_file():
        try:
            proc_venv = _ejecutar_cmd(
                [sys.executable, "-m", "venv", str(venv_dir)],
                runner=runner,
                timeout=180,
                cwd=destino,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            return _paso(
                "genealogia_venv",
                False,
                f"no se pudo crear .venv en {destino}: {type(exc).__name__}",
            )
        if proc_venv.returncode != 0:
            return _paso(
                "genealogia_venv",
                False,
                f"fallo al crear .venv en {destino} (rc {proc_venv.returncode})",
            )
        creado = True

    if dep.name == "requirements.txt":
        cmd_install = [str(venv_py), "-m", "pip", "install", "-r", str(dep)]
    else:
        cmd_install = [str(venv_py), "-m", "pip", "install", "-e", str(destino)]
    try:
        proc_inst = _ejecutar_cmd(cmd_install, runner=runner, timeout=300, cwd=destino)
    except (OSError, subprocess.SubprocessError) as exc:
        return _paso(
            "genealogia_venv",
            False,
            f"no se pudieron instalar dependencias desde {dep.name}: {type(exc).__name__}",
        )
    if proc_inst.returncode != 0:
        return _paso(
            "genealogia_venv",
            False,
            f"fallo al instalar dependencias desde {dep.name} (rc {proc_inst.returncode})",
        )
    estado = "creado" if creado else "existente"
    return _paso(
        "genealogia_venv",
        True,
        f".venv {estado} y dependencias instaladas desde {dep.name}",
    )


def _verificar_genealogia_repo(
    destino: str | Path | None = None,
    *,
    ruta_env: Path | None = None,
    entorno: Mapping[str, str] | None = None,
    runner=None,
) -> list[dict[str, Any]]:
    """Chequeo solo lectura del repo `genealogia-familiar`, su `.venv` y `GENEALOGIA_REPO_DIR`."""
    repo_dir = _resolver_genealogia_repo_dir(destino)
    pasos: list[dict[str, Any]] = []

    if not repo_dir.exists():
        pasos.append(
            _paso(
                "genealogia_repo",
                False,
                f"no existe {repo_dir}; ejecuta --aplicar --con-genealogia",
            )
        )
    elif not _es_repo_git(repo_dir):
        pasos.append(
            _paso(
                "genealogia_repo",
                False,
                f"{repo_dir} existe pero no es un repositorio git",
            )
        )
    else:
        try:
            proc_st = _ejecutar_cmd(
                ["git", "-C", str(repo_dir), "status", "--porcelain"],
                runner=runner,
                timeout=30,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            pasos.append(
                _paso(
                    "genealogia_repo",
                    False,
                    f"no se pudo consultar el estado git de {repo_dir}: {type(exc).__name__}",
                )
            )
        else:
            if proc_st.returncode != 0:
                pasos.append(
                    _paso(
                        "genealogia_repo",
                        False,
                        f"error al consultar git status en {repo_dir} (rc {proc_st.returncode})",
                    )
                )
            elif (proc_st.stdout or "").strip():
                pasos.append(
                    _paso(
                        "genealogia_repo",
                        False,
                        f"repo presente en {repo_dir} con cambios locales pendientes",
                    )
                )
            else:
                atras_txt = ""
                atras = 0
                try:
                    proc_rev = _ejecutar_cmd(
                        ["git", "-C", str(repo_dir), "rev-list", "--count", "HEAD..@{u}"],
                        runner=runner,
                        timeout=30,
                    )
                    if proc_rev.returncode == 0:
                        crudo = (proc_rev.stdout or "").strip()
                        if crudo.isdigit():
                            atras = int(crudo)
                            if atras > 0:
                                atras_txt = f" ({atras} commit(s) atras)"
                except (OSError, subprocess.SubprocessError):
                    pass
                if atras > 0:
                    pasos.append(
                        _paso(
                            "genealogia_repo",
                            False,
                            f"repo presente en {repo_dir} (limpio, pero atrasado{atras_txt})",
                        )
                    )
                else:
                    pasos.append(
                        _paso(
                            "genealogia_repo",
                            True,
                            f"repo presente en {repo_dir} (limpio)",
                        )
                    )

    dep = _archivo_dependencias_genealogia(repo_dir) if repo_dir.exists() else None
    if dep is None:
        pasos.append(
            _paso(
                "genealogia_venv",
                True,
                "sin dependencias declaradas",
                informativo=True,
            )
        )
    else:
        venv_py = _ruta_python_venv_destino(repo_dir)
        if venv_py.is_file():
            pasos.append(_paso("genealogia_venv", True, f".venv presente para {dep.name}"))
        else:
            pasos.append(
                _paso(
                    "genealogia_venv",
                    False,
                    f"falta .venv en {repo_dir} (hay {dep.name}); ejecuta --aplicar --con-genealogia",
                )
            )

    ruta = Path(ruta_env) if ruta_env is not None else ruta_dotenv()
    estados = _leer_estado_claves_dotenv(ruta, (CLAVE_GENEALOGIA_REPO_DIR,), entorno=entorno)
    estado = estados[CLAVE_GENEALOGIA_REPO_DIR]
    pasos.append(
        _paso(
            "genealogia_env",
            estado == "definida",
            f"{CLAVE_GENEALOGIA_REPO_DIR}={estado}",
        )
    )
    return pasos


def aplicar_genealogia_repo(
    destino: str | Path | None = None,
    *,
    ruta_env: Path | None = None,
    runner=None,
) -> list[dict[str, Any]]:
    """Prepara el repo privado `genealogia-familiar` (opt-in, idempotente, sin sobrescribir)."""
    repo_dir = _resolver_genealogia_repo_dir(destino)
    if not repo_dir.exists():
        try:
            proc_clone = _ejecutar_cmd(
                ["git", "clone", GENEALOGIA_REPO_URL, str(repo_dir)],
                runner=runner,
                timeout=180,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            return [
                _paso(
                    "genealogia_repo",
                    False,
                    f"no se pudo clonar {GENEALOGIA_REPO_URL} en {repo_dir}: {type(exc).__name__}",
                )
            ]
        if proc_clone.returncode != 0:
            err = (proc_clone.stderr or proc_clone.stdout or "").strip().splitlines()
            detalle_err = err[-1] if err else "sin detalle"
            return [
                _paso(
                    "genealogia_repo",
                    False,
                    f"fallo al clonar {GENEALOGIA_REPO_URL} (rc {proc_clone.returncode}): {detalle_err}",
                )
            ]
        paso_repo = _paso("genealogia_repo", True, f"repo clonado en {repo_dir}")
    elif not _es_repo_git(repo_dir):
        return [
            _paso(
                "genealogia_repo",
                False,
                f"{repo_dir} existe pero no es un repositorio git (no se modifico)",
            )
        ]
    else:
        try:
            proc_st = _ejecutar_cmd(
                ["git", "-C", str(repo_dir), "status", "--porcelain"],
                runner=runner,
                timeout=30,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            return [
                _paso(
                    "genealogia_repo",
                    False,
                    f"no se pudo consultar git status en {repo_dir}: {type(exc).__name__}",
                )
            ]
        if proc_st.returncode != 0:
            return [
                _paso(
                    "genealogia_repo",
                    False,
                    f"error al consultar git status en {repo_dir} (rc {proc_st.returncode})",
                )
            ]
        if (proc_st.stdout or "").strip():
            return [
                _paso(
                    "genealogia_repo",
                    False,
                    f"{repo_dir} tiene cambios locales pendientes; no se ejecuto pull",
                )
            ]
        try:
            proc_pull = _ejecutar_cmd(
                ["git", "-C", str(repo_dir), "pull", "--ff-only"],
                runner=runner,
                timeout=120,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            return [
                _paso(
                    "genealogia_repo",
                    False,
                    f"no se pudo ejecutar pull --ff-only en {repo_dir}: {type(exc).__name__}",
                )
            ]
        if proc_pull.returncode != 0:
            err = (proc_pull.stderr or proc_pull.stdout or "").strip().splitlines()
            detalle_err = err[-1] if err else "sin detalle"
            return [
                _paso(
                    "genealogia_repo",
                    False,
                    f"pull --ff-only fallo en {repo_dir} (rc {proc_pull.returncode}): {detalle_err}",
                )
            ]
        paso_repo = _paso("genealogia_repo", True, f"repo actualizado con pull --ff-only en {repo_dir}")

    paso_venv = _preparar_venv_genealogia(repo_dir, runner=runner)
    paso_env = _fijar_genealogia_repo_dir_env(repo_dir, ruta_env=ruta_env)
    return [paso_repo, paso_venv, paso_env]


def _verificar_rutas_externas(
    *, ruta_env: Path | None = None, entorno: dict[str, str] | None = None
) -> dict[str, Any]:
    """Paso informativo `rutas_externas`: estado booleano sin filtrar valores ni rutas privadas."""
    ruta = Path(ruta_env) if ruta_env is not None else ruta_dotenv()
    valores = _leer_claves_rutas_dotenv(ruta)
    if entorno is not None:
        for clave in CLAVES_RUTAS_EXTERNAS:
            val_env = (entorno.get(clave) or "").strip()
            if val_env:
                valores[clave] = val_env
    estados: list[str] = []
    definidas = 0
    inexistentes = 0
    for clave in CLAVES_RUTAS_EXTERNAS:
        valor = valores.get(clave)
        if not valor:
            estados.append(f"{clave}=no definida")
            continue
        definidas += 1
        if Path(valor).exists():
            estados.append(f"{clave}=definida (existe)")
        else:
            inexistentes += 1
            estados.append(f"{clave}=definida (no existe)")
    resumen = ", ".join(estados)
    ok = definidas > 0 and inexistentes == 0
    if ok:
        return _paso("rutas_externas", True, resumen)
    return _paso(
        "rutas_externas",
        False,
        f"{resumen}; configuralas en .env (ver shared/RUNBOOK_REDESPLIEGUE.md)",
        informativo=True,
    )


def _verificar_archivos_cline(*, raiz: Path | None = None) -> dict[str, Any]:
    """Paso informativo `archivos_cline`: presencia de configuracion versionada de Cline."""
    base = Path(raiz) if raiz is not None else _ROOT
    faltantes: list[str] = []
    for rel in ARCHIVOS_CLINE_ESPERADOS:
        objetivo = base / rel
        existe = objetivo.is_dir() if rel == ".cline/rules" else objetivo.is_file()
        if not existe:
            faltantes.append(rel + ("/" if rel == ".cline/rules" else ""))
    if not faltantes:
        etiquetas = ", ".join(rel + ("/" if rel == ".cline/rules" else "") for rel in ARCHIVOS_CLINE_ESPERADOS)
        return _paso("archivos_cline", True, f"presentes: {etiquetas}", informativo=True)
    return _paso(
        "archivos_cline",
        False,
        f"faltantes en la raiz del repo: {', '.join(faltantes)}",
        informativo=True,
    )


# --- agy: ejecutable y PATH del usuario (solo lectura del registro; nunca del shell) ---


def ruta_agy_esperada() -> Path:
    """Ruta de instalacion de `agy`: `AGY_CLI_PATH` (entorno o `.env`) o el defecto portable.

    Se expande con `os.path.expandvars`; el defecto es el mismo del despacho
    (`%LOCALAPPDATA%\\agy\\bin\\agy.exe`). Si no existe, los llamadores caen al PATH.
    """
    from src.core.roles_repo import (
        AGY_CLI_PATH_DEFECTO,
        CLAVE_AGY_CLI_PATH,
        valor_ruta_cli,
    )

    return Path(valor_ruta_cli(CLAVE_AGY_CLI_PATH, AGY_CLI_PATH_DEFECTO))


def localizar_agy() -> str | None:
    """Ejecutable de `agy` con la MISMA resolucion que el despacho (`roles_repo.encontrar_agy`)."""
    from src.core.roles_repo import encontrar_agy

    return encontrar_agy()


def _winreg():
    """Modulo `winreg` (solo Windows); `None` en otros SO."""
    try:
        import winreg
    except ImportError:  # pragma: no cover - solo Windows tiene winreg
        return None
    return winreg


def _leer_path_usuario() -> str | None:
    """PATH del USUARIO desde `HKCU\\Environment`; `None` si no se puede leer."""
    winreg = _winreg()
    if winreg is None:
        return None
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _SUBLLAVE_ENTORNO) as clave:
            valor, _tipo = winreg.QueryValueEx(clave, _NOMBRE_PATH)
    except OSError:
        return None
    return str(valor)


def _notificar_cambio_entorno() -> None:
    """Avisa a Windows de que el entorno cambio (`WM_SETTINGCHANGE`); best-effort."""
    try:
        import ctypes

        hwnd_broadcast, wm_settingchange, smto_abortifhung = 0xFFFF, 0x001A, 0x0002
        ctypes.windll.user32.SendMessageTimeoutW(  # type: ignore[attr-defined]
            hwnd_broadcast, wm_settingchange, 0, "Environment", smto_abortifhung, 5000, None
        )
    except Exception:  # noqa: BLE001 - notificacion best-effort, no rompe el bootstrap
        return


def _escribir_path_usuario(valor: str) -> bool:
    """Escribe el PATH del usuario conservando su tipo de registro y notifica el cambio."""
    winreg = _winreg()
    if winreg is None:
        return False
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, _SUBLLAVE_ENTORNO, 0, winreg.KEY_READ | winreg.KEY_SET_VALUE
        ) as clave:
            try:
                _previo, tipo = winreg.QueryValueEx(clave, _NOMBRE_PATH)
            except OSError:
                tipo = winreg.REG_EXPAND_SZ
            winreg.SetValueEx(clave, _NOMBRE_PATH, 0, tipo, valor)
    except OSError:
        return False
    _notificar_cambio_entorno()
    return True


def _normalizar_entrada_path(entrada: str) -> str:
    """Entrada de PATH comparable: sin comillas, sin barra final y sin mayusculas."""
    limpio = entrada.strip().strip('"').rstrip("\\").lower()
    if limpio.startswith(_MARCA_LOCALAPPDATA):
        limpio = str(ruta_agy_esperada().parents[2]).lower() + limpio[len(_MARCA_LOCALAPPDATA):]
    return limpio


def directorio_en_path(directorio: str, valor: str | None) -> bool:
    """`True` si `directorio` ya esta en ese PATH (sin duplicar por mayusculas ni comillas)."""
    objetivo = _normalizar_entrada_path(directorio)
    return any(_normalizar_entrada_path(entrada) == objetivo for entrada in (valor or "").split(";") if entrada.strip())


def agregar_al_path(directorio: str, valor: str | None) -> str:
    """PATH con `directorio` al FINAL: idempotente, no reordena lo que ya estaba."""
    actual = (valor or "").strip()
    if directorio_en_path(directorio, actual):
        return actual
    if not actual:
        return directorio
    separador = "" if actual.endswith(";") else ";"
    return f"{actual}{separador}{directorio}"


def _verificar_agy_exe(*, localizador=None) -> dict[str, Any]:
    """Paso `agy_exe`: hallazgo informativo, no bloquea el resto del bootstrap."""
    ruta = (localizador or localizar_agy)()
    if ruta and Path(ruta).is_file():
        return _paso("agy_exe", True, f"ejecutable localizado: {ruta}")
    return _paso(
        "agy_exe",
        False,
        f"agy no localizado (ni en el PATH ni en {ruta_agy_esperada()}); solo afecta a quien "
        "despache por la bolsa agy",
        informativo=True,
    )


def _verificar_agy_en_path(*, lector=None) -> dict[str, Any]:
    """Paso `agy_en_path`: carpeta de agy en el PATH del usuario (registro, no el shell)."""
    directorio = str(ruta_agy_esperada().parent)
    valor = (lector or _leer_path_usuario)()
    if valor is None:
        return _paso(
            "agy_en_path", False, "no se pudo leer el PATH del usuario (HKCU\\Environment)", informativo=True
        )
    if directorio_en_path(directorio, valor):
        return _paso("agy_en_path", True, f"{directorio} ya esta en el PATH del usuario")
    return _paso(
        "agy_en_path", False, f"falta {directorio} en el PATH del usuario; ejecuta --aplicar", informativo=True
    )


def aplicar_agy_en_path(*, localizador=None, lector=None, escritor=None) -> dict[str, Any]:
    """Agrega la carpeta de `agy` al PATH del USUARIO si hace falta (idempotente)."""
    ruta = (localizador or localizar_agy)()
    if not ruta or not Path(ruta).is_file():
        return _paso("agy_path", False, "omitido: agy no esta instalado en esta maquina", informativo=True)
    directorio = str(ruta_agy_esperada().parent)
    actual = (lector or _leer_path_usuario)()
    if actual is None:
        return _paso(
            "agy_path", False, "no se pudo leer el PATH del usuario (HKCU\\Environment)", informativo=True
        )
    if directorio_en_path(directorio, actual):
        return _paso("agy_path", True, f"sin cambios: {directorio} ya estaba en el PATH del usuario")
    if not (escritor or _escribir_path_usuario)(agregar_al_path(directorio, actual)):
        return _paso(
            "agy_path", False, f"no se pudo escribir el PATH del usuario; agrega {directorio} a mano"
        )
    return _paso(
        "agy_path", True, f"PATH del usuario actualizado: se agrego {directorio} (WM_SETTINGCHANGE notificado)"
    )


def _resolver_ruta(ruta_config: Path | None) -> Path:
    return Path(ruta_config) if ruta_config is not None else ruta_config_defecto()


def _entrada_esperada() -> dict[str, Any]:
    """Entrada MCP canonica; se deriva del mismo codigo que la instala (sin duplicar)."""
    from src.core.mcp_despacho import construir_entrada_cline

    return construir_entrada_cline()["mcpServers"][NOMBRE_SERVIDOR]


def _normalizar_ruta(valor: Any) -> str | None:
    if not isinstance(valor, str) or not valor.strip():
        return None
    try:
        return str(Path(valor.strip()).resolve())
    except OSError:  # pragma: no cover - rutas invalidas dependientes del SO
        return None


def _verificar_python() -> dict[str, Any]:
    ruta = ruta_python_venv()
    if ruta.is_file():
        return _paso("python_venv", True, f"interprete presente: {ruta}")
    return _paso(
        "python_venv",
        False,
        f"falta {ruta}; crea el ambiente con 'python -m venv .venv' e instala requirements",
    )



def _cargar_config(ruta: Path) -> tuple[dict[str, Any] | None, str | None]:
    """Devuelve (datos, motivo_de_fallo). Nunca escribe ni corrige el archivo."""
    if not ruta.exists():
        return None, f"no existe {ruta}"
    try:
        datos = json.loads(ruta.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return None, f"JSON invalido en {ruta}: {exc}"
    if not isinstance(datos, dict):
        return None, f"{ruta} debe ser un objeto JSON"
    servidores = datos.get("mcpServers")
    if servidores is not None and not isinstance(servidores, dict):
        return None, f"'mcpServers' debe ser un objeto en {ruta}"
    return datos, None


def _verificar_entrada(ruta: Path, entrada: dict[str, Any]) -> list[dict[str, Any]]:
    """Coherencia campo por campo de la entrada `ecosistema-despacho` en la config."""
    datos, motivo = _cargar_config(ruta)
    if motivo is not None:
        return [
            _paso("mcp_config", False, f"{motivo}; ejecuta --aplicar"),
            _paso("mcp_entrada", False, f"no verificable: falta la entrada '{NOMBRE_SERVIDOR}'"),
        ]

    servidores = (datos or {}).get("mcpServers") or {}
    actual = servidores.get(NOMBRE_SERVIDOR) if isinstance(servidores, dict) else None
    if not isinstance(actual, dict):
        return [_paso("mcp_entrada", False, f"falta la entrada '{NOMBRE_SERVIDOR}' en {ruta}; ejecuta --aplicar")]

    pasos = [_paso("mcp_entrada", True, f"entrada '{NOMBRE_SERVIDOR}' presente en {ruta}")]
    comando_ok = _normalizar_ruta(actual.get("command")) == _normalizar_ruta(entrada["command"])
    pasos.append(
        _paso("mcp_command", comando_ok, f"command={actual.get('command')!r} (esperado {entrada['command']!r})")
    )
    pasos.append(
        _paso(
            "mcp_args",
            actual.get("args") == entrada["args"],
            f"args={actual.get('args')!r} (esperado {entrada['args']!r})",
        )
    )
    cwd_ok = _normalizar_ruta(actual.get("cwd")) == _normalizar_ruta(entrada["cwd"])
    pasos.append(_paso("mcp_cwd", cwd_ok, f"cwd={actual.get('cwd')!r} (esperado {entrada['cwd']!r})"))
    pasos.append(
        _paso(
            "mcp_timeout",
            actual.get("timeout") == entrada["timeout"],
            f"timeout={actual.get('timeout')!r} (esperado {entrada['timeout']!r})",
        )
    )
    pasos.append(
        _paso("mcp_disabled", actual.get("disabled") is False, f"disabled={actual.get('disabled')!r} (esperado False)")
    )
    auto = actual.get("autoApprove")
    if isinstance(auto, list):
        faltantes = [h for h in HERRAMIENTAS_AUTO_APPROVE if h not in auto]
        auto_ok = not faltantes
        detalle_auto = (
            f"autoApprove={auto!r} incluye las {len(HERRAMIENTAS_AUTO_APPROVE)} herramientas esperadas"
            if auto_ok
            else f"autoApprove={auto!r} faltan: {', '.join(faltantes)}"
        )
    else:
        auto_ok = False
        detalle_auto = f"autoApprove={auto!r} debe ser lista con: {', '.join(HERRAMIENTAS_AUTO_APPROVE)}"
    pasos.append(_paso("mcp_auto_approve", auto_ok, detalle_auto))
    return pasos


def _leer_auto_approve_actual(ruta: Path) -> list[str]:
    """Lee las herramientas previas en `autoApprove` de `ecosistema-despacho` sin fallar."""
    datos, motivo = _cargar_config(ruta)
    if motivo is not None or not datos:
        return []
    servidores = datos.get("mcpServers") or {}
    actual = servidores.get(NOMBRE_SERVIDOR) if isinstance(servidores, dict) else None
    auto = actual.get("autoApprove") if isinstance(actual, dict) else None
    if not isinstance(auto, list):
        return []
    return [item for item in auto if isinstance(item, str)]


def _asegurar_auto_approve(ruta: Path, previos: list[str]) -> bool:
    """Asegura las 4 herramientas en `autoApprove` conservando entradas previas del usuario."""
    datos, motivo = _cargar_config(ruta)
    if motivo is not None or not datos:
        return False
    servidores = datos.get("mcpServers")
    actual = servidores.get(NOMBRE_SERVIDOR) if isinstance(servidores, dict) else None
    if not isinstance(actual, dict):
        return False
    fusionado: list[str] = []
    for fuente in (previos, actual.get("autoApprove") or [], HERRAMIENTAS_AUTO_APPROVE):
        if not isinstance(fuente, (list, tuple)):
            continue
        for item in fuente:
            if isinstance(item, str) and item not in fusionado:
                fusionado.append(item)
    if actual.get("autoApprove") == fusionado:
        return True
    actual["autoApprove"] = fusionado
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=ruta.parent, prefix=".tmp_mcp_", suffix=".json", delete=False
        ) as tf:
            tf.write(json.dumps(datos, ensure_ascii=False, indent=2) + "\n")
            tmp_path = Path(tf.name)
        os.replace(tmp_path, ruta)
    except OSError:
        return False
    finally:
        if tmp_path is not None and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
    return True


def _verificar_import() -> dict[str, Any]:
    """Prueba que el modulo del servidor MCP importa con el interprete del `.venv`."""
    python = ruta_python_venv()
    if not python.is_file():
        return _paso("import_modulo", False, f"no hay interprete para probar la importacion: {python}")
    try:
        proc = subprocess.run(
            [str(python), "-c", "import src.core.mcp_despacho"],
            cwd=str(_ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=_TIMEOUT_IMPORT_S,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return _paso("import_modulo", False, f"no se pudo ejecutar {python}: {exc}")
    if proc.returncode == 0:
        return _paso("import_modulo", True, "src.core.mcp_despacho importable con el interprete del .venv")
    salida = (proc.stderr or proc.stdout or "").strip().splitlines()
    ultima = salida[-1] if salida else "sin salida"
    return _paso("import_modulo", False, f"import fallo (rc {proc.returncode}): {ultima}")


def verificar(
    ruta_config: Path | None = None,
    *,
    prefijo: str = "",
    comprobar_import: bool = True,
    ruta_env: Path | None = None,
    entorno: dict[str, str] | None = None,
    env_origen: str | Path | None = None,
    raiz: Path | None = None,
    con_genealogia: bool = False,
    genealogia_repo_dir: str | Path | None = None,
    runner=None,
) -> list[dict[str, Any]]:
    """Chequeo completo (solo lectura): interprete, Cline, agy, .env, rutas, Telegram, MCP e importacion."""
    ruta = _resolver_ruta(ruta_config)
    pasos = [
        _verificar_python(),
        _verificar_archivos_cline(raiz=raiz),
        _verificar_agy_exe(),
        _verificar_agy_en_path(),
        _verificar_dotenv(ruta_env=ruta_env),
        _verificar_rutas_cli(ruta_env=ruta_env),
        _verificar_rutas_externas(ruta_env=ruta_env, entorno=entorno),
        _verificar_telegram_env(ruta_env=ruta_env, entorno=entorno),
        _verificar_tarea_buzon(),
    ]
    if con_genealogia:
        pasos.extend(
            _verificar_genealogia_repo(
                destino=genealogia_repo_dir,
                ruta_env=ruta_env,
                entorno=entorno,
                runner=runner,
            )
        )
    origen = _resolver_origen_env(env_origen, entorno=entorno)
    if origen is not None:
        pasos.append(_verificar_env_origen(origen, destino=ruta_env))
    try:
        entrada = _entrada_esperada()
    except Exception as exc:  # noqa: BLE001 - fail-closed con hallazgo nombrado
        pasos.append(_paso("mcp_entrada", False, f"no se pudo calcular la entrada esperada: {exc}"))
    else:
        pasos.extend(_verificar_entrada(ruta, entrada))
    if comprobar_import:
        pasos.append(_verificar_import())
    if prefijo:
        pasos = [{**paso, "paso": f"{prefijo}{paso['paso']}"} for paso in pasos]
    return pasos


def aplicar(
    ruta_config: Path | None = None,
    *,
    comprobar_import: bool = True,
    env_origen: str | Path | None = None,
    forzar_env: bool = False,
    con_bot_telegram: bool = False,
    con_genealogia: bool = False,
    genealogia_repo_dir: str | Path | None = None,
    runner=None,
    ruta_env: Path | None = None,
    entorno: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    """Pasos idempotentes de bootstrap; al final revalida con `verificar()`."""
    ruta = _resolver_ruta(ruta_config)
    pasos: list[dict[str, Any]] = [_verificar_python()]
    origen = _resolver_origen_env(env_origen, entorno=entorno)
    if origen is not None:
        pasos.append(aplicar_env_origen(origen, destino=ruta_env, forzar=forzar_env))
    # Idempotente y con o sin origen: agrega las rutas de CLI solo si faltan (nunca crea el .env).
    pasos.append(aplicar_rutas_cli_env(ruta_env=ruta_env))
    if not ruta_python_venv().is_file():
        pasos.append(_paso("instalar_mcp", False, "omitido (fail-closed): falta el interprete del .venv"))
    else:
        from src.core.mcp_despacho import instalar_en_cline

        previos_auto_approve = _leer_auto_approve_actual(ruta)
        buffer = io.StringIO()
        try:
            with contextlib.redirect_stdout(buffer), contextlib.redirect_stderr(buffer):
                rc = instalar_en_cline(ruta)
        except Exception as exc:  # noqa: BLE001 - se reporta como paso fallido
            pasos.append(_paso("instalar_mcp", False, f"{type(exc).__name__}: {exc}"))
        else:
            if rc == 0 and not _asegurar_auto_approve(ruta, previos_auto_approve):
                pasos.append(
                    _paso(
                        "instalar_mcp",
                        False,
                        "no se pudo actualizar autoApprove con las 4 herramientas esperadas",
                    )
                )
            else:
                detalle = " ".join(buffer.getvalue().split()) or f"instalar_en_cline devolvio rc {rc}"
                pasos.append(_paso("instalar_mcp", rc == 0, detalle))
    pasos.append(aplicar_agy_en_path())
    if con_bot_telegram:
        pasos.append(aplicar_tarea_buzon())
    if con_genealogia:
        pasos.extend(
            aplicar_genealogia_repo(
                destino=genealogia_repo_dir,
                ruta_env=ruta_env,
                runner=runner,
            )
        )
    pasos.extend(
        verificar(
            ruta,
            prefijo="check_",
            comprobar_import=comprobar_import,
            ruta_env=ruta_env,
            entorno=entorno,
            env_origen=env_origen,
            con_genealogia=con_genealogia,
            genealogia_repo_dir=genealogia_repo_dir,
            runner=runner,
        )
    )
    return pasos


def _imprimir_texto(pasos: list[dict[str, Any]], *, titulo: str) -> None:
    print(titulo)
    for paso in pasos:
        if paso["ok"]:
            marca = "OK  "
        else:
            marca = "AVISO" if paso.get("informativo") else "FALLA"
        print(f"  [{marca}] {paso['paso']}: {paso['detalle']}")
    fallidos = [paso["paso"] for paso in pasos if not paso["ok"] and not paso.get("informativo")]
    avisos = [paso["paso"] for paso in pasos if not paso["ok"] and paso.get("informativo")]
    if fallidos:
        print(f"Resultado: {len(fallidos)} hallazgo(s) -> {', '.join(fallidos)}")
    else:
        print("Resultado: verde")
    if avisos:
        print(f"Avisos (no bloquean): {', '.join(avisos)}")


def _main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Bootstrap idempotente del ambiente local (interprete del .venv + servidor MCP de despacho).",
    )
    grupo = parser.add_mutually_exclusive_group(required=True)
    grupo.add_argument("--check", action="store_true", help="Solo lectura: verifica y lista hallazgos.")
    grupo.add_argument("--aplicar", action="store_true", help="Aplica los pasos idempotentes y revalida.")
    parser.add_argument("--json", action="store_true", help='Salida JSON: {"ok": bool, "pasos": [...]}.')
    parser.add_argument("--ruta-config", default=None, help="Ruta alternativa de la config MCP (pruebas).")
    parser.add_argument(
        "--env-origen",
        default=None,
        help=f"Ruta a un archivo .env o directorio que contiene .env (respaldo: {ENV_ORIGEN_VAR}).",
    )
    parser.add_argument(
        "--forzar-env",
        action="store_true",
        help="Con --aplicar, sobrescribe el archivo .env del repo si ya existe.",
    )
    parser.add_argument(
        "--con-bot-telegram",
        action="store_true",
        help=(
            f"Con --aplicar (opt-in), registra o actualiza la tarea programada de Windows "
            f"{NOMBRE_TAREA_BUZON} (ejecutar en solo una PC a la vez)."
        ),
    )
    parser.add_argument(
        "--con-genealogia",
        action="store_true",
        help=(
            "Opt-in (valido con --check y --aplicar): verifica o prepara el repo privado "
            "de codigo genealogia-familiar y GENEALOGIA_REPO_DIR en .env."
        ),
    )
    parser.add_argument(
        "--genealogia-repo-dir",
        default=None,
        help=f"Ruta destino alternativa para genealogia-familiar (defecto: {GENEALOGIA_REPO_DIR_DEFECTO}).",
    )
    args = parser.parse_args(argv)
    if args.con_bot_telegram and not args.aplicar:
        parser.error("--con-bot-telegram solo es valido junto con --aplicar")

    _configurar_stream_utf8(sys.stdout)
    ruta = Path(args.ruta_config) if args.ruta_config else None
    if args.aplicar:
        pasos = aplicar(
            ruta,
            env_origen=args.env_origen,
            forzar_env=args.forzar_env,
            con_bot_telegram=args.con_bot_telegram,
            con_genealogia=args.con_genealogia,
            genealogia_repo_dir=args.genealogia_repo_dir,
        )
    else:
        pasos = verificar(
            ruta,
            env_origen=args.env_origen,
            con_genealogia=args.con_genealogia,
            genealogia_repo_dir=args.genealogia_repo_dir,
        )
    ok = all(paso["ok"] for paso in pasos if not paso.get("informativo"))
    if args.json:
        print(json.dumps({"ok": ok, "pasos": pasos}, ensure_ascii=False, indent=2))
    else:
        titulo = "Aplicar (bootstrap idempotente)" if args.aplicar else "Check (solo lectura)"
        _imprimir_texto(pasos, titulo=titulo)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(_main())

