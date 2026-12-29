import logging
import re
import subprocess
import sys
from collections.abc import Iterable
from pathlib import Path

from src.core import git_bin

# Configuración
SEARCH_PATHS = [Path(".")]
# `logs/` entra aqui por el falso positivo medido el 26-dic-2026: cuando `git` no se resolvia
# se caia a `rglob("*")` y se escaneaban los readmes de `logs/` (logs/fs_js_lite_readme.md:655).
IGNORE_DIRS = {".venv", ".git", "__pycache__", "shared/db", "src/systems/radar/reportes", "logs/"}
SUFIJOS_IGNORADOS = {".db", ".log", ".pyc"}
# Patrones simples para buscar posibles secretos
SECRET_PATTERNS = [
    re.compile(r"(?i)(api[_-]?key|secret|token|password|auth[_-]?token)[\s:=]+['\"]([a-zA-Z0-9_\-\.]{16,})['\"]"),
    # Formatos de clave con prefijo propio (S2.2): OpenRouter y estilo OpenAI/DeepSeek.
    re.compile(r"sk-or-v1-[A-Za-z0-9]{20,}"),
    re.compile(r"\bsk-[A-Za-z0-9]{32,}\b"),
]

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class GitNoDisponibleError(RuntimeError):
    """No se pudo resolver `git`: la auditoria NO puede saber que archivos estan rastreados."""


def archivos_a_revisar(raiz: Path) -> list[Path]:
    """Archivos rastreados por git; si `git` no se resuelve, FALLA CERRADO.

    Antes, cualquier fallo caia a `raiz.rglob("*")`, que escanea `.venv/` y `logs/` y produce
    hallazgos que no son del repositorio. Ahora:
      - `git` ausente (no se resuelve por ruta ni por PATH) => `GitNoDisponibleError`;
      - `git` presente pero el directorio no es un repo (`git ls-files` falla) => recorrido
        completo, ya con `logs/` en `IGNORE_DIRS`.
    """
    binario = git_bin.ruta_git()
    if not binario:
        raise GitNoDisponibleError(git_bin.MENSAJE_SIN_GIT)
    try:
        salida = subprocess.run(
            [binario, "ls-files", "-z"], cwd=raiz, capture_output=True, check=True
        ).stdout.decode("utf-8", errors="replace")
        candidatos = [raiz / p for p in salida.split("\0") if p]
    except (OSError, subprocess.CalledProcessError):
        candidatos = [p for p in raiz.rglob("*")]
    return [
        p
        for p in candidatos
        if p.is_file()
        and p.suffix not in SUFIJOS_IGNORADOS
        and not any(i in p.relative_to(raiz).as_posix() for i in IGNORE_DIRS)
    ]


def buscar_secretos(raiz: Path, archivos: Iterable[Path] | None = None) -> list[tuple[str, int]]:
    """Devuelve [(ruta relativa en posix, numero de linea)]. NUNCA devuelve el valor hallado."""
    hallazgos: list[tuple[str, int]] = []
    for path in archivos if archivos is not None else archivos_a_revisar(raiz):
        try:
            with open(path, "r", encoding="utf-8", errors="ignore") as f:
                for i, linea in enumerate(f, 1):
                    if any(p.search(linea) for p in SECRET_PATTERNS):
                        hallazgos.append((path.relative_to(raiz).as_posix(), i))
        except OSError as e:
            logger.error(f"Error leyendo {path}: {e}")
    return hallazgos


def audit() -> bool:
    """Imprime los hallazgos (archivo:linea, sin el valor). True si hay al menos uno.

    Fail-closed (P2): si `git` no se resuelve, la auditoria NO puede saber que archivos estan
    rastreados, asi que se reporta el fallo y se devuelve `True` (codigo de salida 1). Antes
    se degradaba a un `rglob("*")` que escaneaba `.venv/` y `logs/`.
    """
    raiz = Path.cwd()
    try:
        hallazgos = buscar_secretos(raiz)
    except GitNoDisponibleError as exc:
        logger.error(f"Auditoria IMPOSIBLE de verificar (fail-closed): {exc}")
        return True
    for ruta, linea in hallazgos:
        logger.warning(f"POSIBLE SECRETO ENCONTRADO: {ruta}:{linea}")
    if not hallazgos:
        logger.info("Auditoría completada: No se encontraron secretos evidentes.")
    return bool(hallazgos)


if __name__ == "__main__":
    # Gate real (H-2): los consumidores (push_rama_pc.ps1, sincronizar_pc.ps1, run_security_audit) deciden por el
    # codigo de salida. Sin sys.exit, la auditoria "siempre pasaba".
    sys.exit(1 if audit() else 0)
