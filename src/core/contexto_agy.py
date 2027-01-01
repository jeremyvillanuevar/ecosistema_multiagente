"""Adaptador del hook `SessionStart` de agy: inyecta el contexto de workspace.

`agy` no lee `.clinerules` ni `.cline/rules/*.md`; `cline-cli` si. Este adaptador cierra esa
diferencia: al arrancar la sesion entrega a agy el MISMO contexto de reglas del repo, leido de
su fuente unica (`src.core.contexto_workspace`) y redactado con
`src.core.redaccion.redactar_texto`, para que el prompt `-p` no tenga que crecer hasta el limite
de linea de comandos de Windows.

Formato de respuesta (documentacion oficial de hooks de Antigravity), UNA sola linea JSON en
stdout:
    {"injectSteps": [{"systemMessage": {"systemMessage": "<texto>"}}]}

Fail-closed hacia el arranque limpio: si el contexto no se puede construir (falta un archivo de
reglas, falla un import), NO se inventa texto: se responde `{}` y se registra el fallo en
`logs/contexto_agy.jsonl` (redirigible con `CONTEXTO_AGY_LOG_PATH`). El despacho no depende de
esta respuesta porque `contexto_workspace.verificar_hooks_agy` ya impide lanzar agy sin la
preparacion completa.

Uso (lo invoca `.agents/hooks.json`; no se llama a mano):
    <python> src/core/contexto_agy.py < payload.json
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

#: Raiz del repo (este archivo vive en `src/core/`).
_RAIZ_REPO = Path(__file__).resolve().parents[2]

#: Rol del proceso hijo (lo publica `cortacircuito.entorno_hijo`). Solo se inyecta su NOMBRE.
ENV_ROL = "ECOSISTEMA_ROL_ACTUAL"
#: Log de fallos del hook (nunca por stdout: ese canal es la respuesta a agy).
ENV_LOG = "CONTEXTO_AGY_LOG_PATH"

#: Tope defensivo del texto inyectado: el contexto viaja por el hook (no por `-p`), pero un
#: mensaje sin cota degradaria el arranque de la sesion. Hoy el contexto real ocupa ~33k chars.
MAX_CARACTERES = 40000

#: Un rol solo puede ser un nombre corto del SSOT: nada de valores arbitrarios del entorno.
_RE_ROL = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")


def _leer_stdin() -> str:
    """Consume el payload del hook (no se necesita, pero hay que drenar la tuberia)."""
    if hasattr(sys.stdin, "buffer"):
        return sys.stdin.buffer.read().decode("utf-8", errors="replace")
    return sys.stdin.read()


def rol_actual() -> str | None:
    """Nombre del rol en curso segun `ECOSISTEMA_ROL_ACTUAL`, saneado; `None` si no aplica."""
    valor = (os.environ.get(ENV_ROL) or "").strip().lower()
    return valor if _RE_ROL.match(valor) else None


def _modulos():
    """Importa (una vez) el contexto y la redaccion insertando la raiz en `sys.path`.

    Se hace de forma perezosa porque el archivo se ejecuta como script desde `src/core/`
    (`sys.path[0]` es esa carpeta) y porque un import fallido debe acabar en `{}`, no en
    traceback.
    """
    if str(_RAIZ_REPO) not in sys.path:
        sys.path.insert(0, str(_RAIZ_REPO))
    from src.core import contexto_workspace, redaccion

    return contexto_workspace, redaccion


def construir_system_message() -> str:
    """Contexto de workspace redactado, precedido por el rol en curso si esta presente."""
    contexto_workspace, redaccion = _modulos()
    contexto = contexto_workspace.construir_contexto()
    rol = rol_actual()
    if rol:
        contexto = f"## ROL ACTUAL\n{rol}\n\n{contexto}"
    return redaccion.redactar_texto(contexto, max_len=MAX_CARACTERES)


def responder(payload: dict) -> None:
    """Escribe UNA sola linea JSON en stdout (nada mas)."""
    if hasattr(sys.stdout, "reconfigure"):
        with contextlib.suppress(AttributeError, OSError, ValueError):
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def _iso_lima_seguro() -> str:
    """Timestamp ISO-8601 en America/Lima (`-05:00`) con fallback local si falla el import."""
    try:
        if str(_RAIZ_REPO) not in sys.path:
            sys.path.insert(0, str(_RAIZ_REPO))
        from src.core.tiempo_lima import iso_lima

        return iso_lima()
    except Exception:  # noqa: BLE001 - el log nunca debe romper la respuesta del hook
        return datetime.now(timezone(timedelta(hours=-5))).isoformat(timespec="seconds")


def registrar_fallo(motivo: str) -> None:
    """Anota el fallo en `logs/contexto_agy.jsonl`; si el log falla, la respuesta no se rompe."""
    ruta_log = Path(
        os.environ.get(ENV_LOG) or (_RAIZ_REPO / "logs" / "contexto_agy.jsonl")
    )
    entrada = {
        "ts": _iso_lima_seguro(),
        "evento": "SessionStart",
        "motivo": " ".join(str(motivo or "").split())[:300],
        "origen": "agy",
    }
    try:
        ruta_log.parent.mkdir(parents=True, exist_ok=True)
        with ruta_log.open("a", encoding="utf-8") as manejador:
            manejador.write(json.dumps(entrada, ensure_ascii=False) + "\n")
    except OSError:
        pass


def main() -> int:
    """Punto de entrada del hook: siempre rc 0 y una sola linea JSON en stdout."""
    try:
        _leer_stdin()
        texto = construir_system_message()
    except Exception as exc:  # noqa: BLE001 - fail-closed: nunca se inventa contexto
        registrar_fallo(f"{type(exc).__name__}: {exc}")
        responder({})
        return 0
    responder({"injectSteps": [{"systemMessage": {"systemMessage": texto}}]})
    return 0


if __name__ == "__main__":
    sys.exit(main())
