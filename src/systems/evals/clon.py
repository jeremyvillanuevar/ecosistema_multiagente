"""Clon desechable y aislado (sin remoto) donde corre el agente de un caso de tarea.

Patron probado en la prueba de modelos: `git clone --local` desde el repo principal,
quitar `origin` y verificar que no queda ningun remoto, junction `mklink /J` de `.venv`
hacia la del repo principal (no se copia) y `.git/info/exclude` con los artefactos.
Al borrar: PRIMERO la junction con `rmdir` (nunca `rd /s` sobre ella) y despues el clon.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path

from src.core import git_bin, llaves_proposito

RAIZ_PRINCIPAL = Path(__file__).resolve().parents[3]
_SUFIJOS_EXCLUIR = (".venv", ".venv/", "logs/", "__pycache__/", ".pytest_cache/", ".ruff_cache/")
_VARS_DELEGACION = (
    "ECOSISTEMA_DELEGATION_DEPTH",
    "ECOSISTEMA_DELEGATION_LOGS_DIR",
    "ECOSISTEMA_DELEGATION_LEDGER",
)

Ejecutor = Callable[..., tuple[int, str]]


class ClonError(RuntimeError):
    """El clon no quedo aislado (fallo de configuracion, no del agente)."""


def sh(cmd: list[str], *, cwd=None, timeout: int = 600, env: dict | None = None) -> tuple[int, str]:
    """Ejecuta un comando sin shell y devuelve (rc, stdout+stderr)."""
    proc = subprocess.run(
        cmd,
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        env=env,
        check=False,
    )
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


def env_limpio(base: dict | None = None, proposito: str | None = None) -> dict:
    """Entorno del hijo sin las variables de delegacion (nunca se fija DEPTH) y con UTF-8 forzado.

    `proposito` (S2.31) marca `ECOSISTEMA_PROPOSITO_LLAVE` para que el despacho del caso y sus
    nietos (`cline-cli`) usen la MISMA llave por proposito: el banco de evaluacion pasa
    `pruebas-juez`. Sin `proposito` el entorno queda como siempre.
    """
    entorno = dict(os.environ if base is None else base)
    for var in _VARS_DELEGACION:
        entorno.pop(var, None)
    if proposito:
        entorno[llaves_proposito.ENV_PROPOSITO] = proposito
    entorno["PYTHONUTF8"] = "1"
    entorno["PYTHONIOENCODING"] = "utf-8"
    return entorno


def _git(*args: str) -> list[str]:
    """Comando `git` con el binario resuelto por RUTA (`src.core.git_bin`), nunca por PATH.

    Lanza `ClonError` si `git` no se resuelve: sin git no hay clon aislado posible (fail-closed).
    """
    try:
        return git_bin.comando_git(*args)
    except FileNotFoundError as exc:
        raise ClonError(str(exc)) from exc


def git_status(raiz) -> str:
    """`git status --porcelain` de un directorio (texto vacio = arbol limpio)."""
    rc, salida = sh(_git("status", "--porcelain"), cwd=raiz)
    if rc != 0:
        raise ClonError(f"git status fallo en {raiz}: {salida.strip()}")
    return salida.strip("\r\n") if salida.strip() else ""


def verificar_sin_remoto(clon, *, ejecutar: Ejecutor = sh) -> None:
    """Fail-closed: un clon con cualquier remoto no se usa."""
    rc, salida = ejecutar(_git("remote"), cwd=clon)
    if rc != 0:
        raise ClonError(f"git remote fallo en {clon}: {salida.strip()}")
    remotos = salida.split()
    if remotos:
        raise ClonError(f"el clon conserva remotos ({', '.join(remotos)}); no se usa")


def preparar_clon(destino, *, origen=None, ejecutar: Ejecutor = sh) -> Path:
    """Crea el clon aislado en `destino` y devuelve su ruta. `ejecutar` es inyectable (pruebas)."""
    origen = Path(origen or RAIZ_PRINCIPAL)
    destino = Path(destino)
    if destino.exists():
        raise ClonError(f"ya existe el destino {destino}; se usa un clon nuevo por caso")
    destino.parent.mkdir(parents=True, exist_ok=True)
    rc, salida = ejecutar(_git("clone", "--local", "-q", str(origen), str(destino)))
    if rc != 0:
        raise ClonError(f"git clone fallo: {salida.strip()}")
    ejecutar(_git("remote", "remove", "origin"), cwd=destino)
    verificar_sin_remoto(destino, ejecutar=ejecutar)
    venv_origen = origen / ".venv"
    if venv_origen.exists():
        rc, salida = ejecutar(
            ["cmd", "/c", "mklink", "/J", str(destino / ".venv"), str(venv_origen)]
        )
        if rc != 0:
            raise ClonError(f"mklink /J fallo: {salida.strip()}")
    exclude = destino / ".git" / "info" / "exclude"
    if exclude.parent.exists():
        with open(exclude, "a", encoding="utf-8") as f:
            f.write("\n" + "\n".join(_SUFIJOS_EXCLUIR) + "\n")
    return destino


def terminar_procesos_del_clon(clon, *, ejecutar: Ejecutor = sh) -> list[int]:
    """Termina SOLO los procesos cuyo `CommandLine` contenga la ruta del clon.

    Un caso con `timeout` deja al hijo (`cline-cli`) corriendo dentro del clon: hay que
    terminarlo antes de borrar el arbol. El filtro es estricto (ruta del clon en la linea
    de comandos) y excluye al propio PowerShell de la consulta (`$PID`): nunca toca otros
    procesos ni la aplicacion de Cline del usuario. Devuelve los PID terminados.
    """
    clon = Path(clon)
    if not clon.exists():
        return []
    patron = str(clon).replace("'", "''")
    script = (
        "$p = Get-CimInstance Win32_Process | Where-Object { "
        f"$_.CommandLine -like '*{patron}*' -and $_.ProcessId -ne $PID }}; "
        "$p | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }; "
        "$p | ForEach-Object { $_.ProcessId }"
    )
    rc, salida = ejecutar(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", script], timeout=60
    )
    if rc != 0:
        return []
    return [int(valor) for valor in salida.split() if valor.isdigit()]


def _forzar_permiso(funcion, ruta, _excepcion) -> None:
    try:
        os.chmod(ruta, 0o700)
        funcion(ruta)
    except OSError:
        pass


def borrar_clon(clon) -> None:
    """Borra el clon: primero la junction `.venv` con `rmdir`, despues el arbol completo."""
    clon = Path(clon)
    junction = clon / ".venv"
    if junction.exists():
        sh(["cmd", "/c", "rmdir", str(junction)])
    if not clon.exists():
        return
    shutil.rmtree(clon, onexc=_forzar_permiso)
    if clon.exists():
        raise ClonError(f"no se pudo borrar el clon {clon}")
