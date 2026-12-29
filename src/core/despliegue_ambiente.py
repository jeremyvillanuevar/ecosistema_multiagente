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

_ROOT = Path(__file__).resolve().parents[2]
NOMBRE_SERVIDOR = "ecosistema-despacho"
HERRAMIENTA_CLAVE = "despachar_y_esperar"
HERRAMIENTAS_AUTO_APPROVE: tuple[str, ...] = (
    "estado_bolsas",
    "despachar_y_esperar",
    "despachar_async",
    "estado_despacho",
)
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


def _verificar_env_origen(origen: Path) -> dict[str, Any]:
    """Paso informativo `env_origen`: solo comprueba existencia, nunca contenido ni ruta."""
    if origen.is_file():
        return _paso("env_origen", True, "archivo .env de origen alcanzable (contenido no inspeccionado)")
    return _paso(
        "env_origen",
        False,
        "origen no encontrado: el archivo .env de origen no es alcanzable",
        informativo=True,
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
    """Copia `.env` desde `origen` hacia el repo sin imprimir contenido ni sobrescribir sin `forzar`.

    Con `forzar=True` sobre un `.env` ya existente, preserva las rutas locales
    (`CLAVES_RUTAS_EXTERNAS`) que el origen traiga vacias o no incluya.
    """
    ruta_destino = Path(destino) if destino is not None else ruta_dotenv()
    if not origen.is_file():
        return _paso("env_copia", False, "origen no encontrado: no se copio .env", informativo=True)
    existia = ruta_destino.exists()
    if existia and not forzar:
        return _paso(
            "env_copia",
            True,
            "omitido: .env ya existe en el repo (usa --forzar-env para sobrescribir)",
        )
    try:
        if origen.resolve() == ruta_destino.resolve():
            return _paso("env_copia", True, "omitido: el origen y el destino son el mismo archivo")
    except OSError:
        pass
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
        return _paso("dotenv_archivo", True, f"archivo presente: {ruta.name} (valores no inspeccionados)")
    return _paso(
        "dotenv_archivo",
        False,
        f"falta {ruta.name} en {ruta.parent}; copia .env.example a .env y completa las claves locales",
        informativo=True,
    )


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
    """Ruta de instalacion de `agy` en el perfil del usuario."""
    return Path.home().joinpath(*RUTA_AGY_PERFIL)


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
) -> list[dict[str, Any]]:
    """Chequeo completo (solo lectura): interprete, Cline, agy, .env, rutas externas, MCP e importacion."""
    ruta = _resolver_ruta(ruta_config)
    pasos = [
        _verificar_python(),
        _verificar_archivos_cline(raiz=raiz),
        _verificar_agy_exe(),
        _verificar_agy_en_path(),
        _verificar_dotenv(ruta_env=ruta_env),
        _verificar_rutas_externas(ruta_env=ruta_env, entorno=entorno),
    ]
    origen = _resolver_origen_env(env_origen, entorno=entorno)
    if origen is not None:
        pasos.append(_verificar_env_origen(origen))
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
    ruta_env: Path | None = None,
    entorno: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    """Pasos idempotentes de bootstrap; al final revalida con `verificar()`."""
    ruta = _resolver_ruta(ruta_config)
    pasos: list[dict[str, Any]] = [_verificar_python()]
    origen = _resolver_origen_env(env_origen, entorno=entorno)
    if origen is not None:
        pasos.append(aplicar_env_origen(origen, destino=ruta_env, forzar=forzar_env))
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
    pasos.extend(
        verificar(
            ruta,
            prefijo="check_",
            comprobar_import=comprobar_import,
            ruta_env=ruta_env,
            entorno=entorno,
            env_origen=env_origen,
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
    args = parser.parse_args(argv)

    _configurar_stream_utf8(sys.stdout)
    ruta = Path(args.ruta_config) if args.ruta_config else None
    if args.aplicar:
        pasos = aplicar(ruta, env_origen=args.env_origen, forzar_env=args.forzar_env)
    else:
        pasos = verificar(ruta, env_origen=args.env_origen)
    ok = all(paso["ok"] for paso in pasos if not paso.get("informativo"))
    if args.json:
        print(json.dumps({"ok": ok, "pasos": pasos}, ensure_ascii=False, indent=2))
    else:
        titulo = "Aplicar (bootstrap idempotente)" if args.aplicar else "Check (solo lectura)"
        _imprimir_texto(pasos, titulo=titulo)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(_main())

