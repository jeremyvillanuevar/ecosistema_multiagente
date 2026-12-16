"""Hook oficial PreToolUse de Cline (F2-BARRERA).

Ejecutado por Cline CLI con `py -3 <repo>/.cline/hooks/PreToolUse.py`.
Recibe JSON por stdin, devuelve UNA sola linea JSON en stdout y siempre sale con 0.
Fail-closed: ante cualquier excepcion o payload invalido devuelve `cancel: true`.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import sys
from datetime import datetime
from pathlib import Path


def _detectar_raiz_repo() -> Path:
    resuelto = Path(__file__).resolve()
    return resuelto.parents[2] if len(resuelto.parents) > 2 else resuelto.parent


_RAIZ_REPO = _detectar_raiz_repo()


def _redactar_minimo(texto: str, max_len: int = 300) -> str:
    """Redaccion local stdlib para fallos tempranos (sin depender de barrera_comandos)."""
    limpio = " ".join(str(texto or "").split())
    for patron, reemplazo in (
        (re.compile(r"\bsk-or-v1-[A-Za-z0-9_-]{8,}"), "sk-or-v1-***"),
        (re.compile(r"\bsk-[A-Za-z0-9_-]{8,}"), "sk-***"),
        (re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9_]{8,}"), "ghp_***"),
        (re.compile(r"\bbot\d+:[A-Za-z0-9_-]{10,}"), "bot***"),
        (re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._+/=-]{8,}"), "Bearer ***"),
    ):
        limpio = patron.sub(reemplazo, limpio)
    if max_len > 0 and len(limpio) > max_len:
        return limpio[: max_len - 3] + "..."
    return limpio


def _registrar_evento(
    raiz_repo: Path,
    *,
    regla: str,
    herramienta: str,
    comando_resumen: str,
    workspace: str,
    task_id: str | None,
    redactar_fn=None,
) -> None:
    redactar = redactar_fn or _redactar_minimo
    ruta_log = Path(os.environ.get("BARRERA_LOG_PATH") or (raiz_repo / "logs" / "barrera_comandos.jsonl"))
    entrada: dict[str, str] = {
        "ts": datetime.now().astimezone().isoformat(),
        "regla": regla,
        "herramienta": herramienta or "desconocida",
        "comando": redactar(comando_resumen, max_len=300),
        "workspace": workspace,
    }
    if task_id:
        entrada["taskId"] = task_id
    try:
        ruta_log.parent.mkdir(parents=True, exist_ok=True)
        with ruta_log.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entrada, ensure_ascii=False) + "\n")
    except OSError:
        # El fallo al escribir el log nunca debe impedir devolver la respuesta JSON al hook.
        pass


def _responder(data: dict) -> None:
    if hasattr(sys.stdout, "reconfigure"):
        with contextlib.suppress(AttributeError, OSError, ValueError):
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stdout.write(json.dumps(data, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def main() -> int:
    herramienta = "desconocida"
    comando_resumen = ""
    workspace = str(_RAIZ_REPO)
    task_id: str | None = None
    redactar_fn = None

    try:
        if hasattr(sys.stdin, "buffer"):
            raw = sys.stdin.buffer.read().decode("utf-8", errors="replace")
        else:
            raw = sys.stdin.read()
        payload = json.loads(raw)
        if not isinstance(payload, dict):
            raise TypeError("payload no es un objeto JSON")

        workspace = str(payload.get("workspace") or payload.get("cwd") or os.getcwd() or _RAIZ_REPO)
        raw_task = payload.get("taskId") or payload.get("task_id")
        task_id = str(raw_task) if raw_task is not None and str(raw_task).strip() else None

        if str(_RAIZ_REPO) not in sys.path:
            sys.path.insert(0, str(_RAIZ_REPO))
        from src.core.barrera_comandos import (
            evaluar,
            extraer_herramienta_y_parametros,
            leer_genealogia_root_env,
            redactar_comando,
            resumir_comando_para_log,
        )

        redactar_fn = redactar_comando

        herramienta, _ = extraer_herramienta_y_parametros(payload)
        comando_resumen = resumir_comando_para_log(payload)
        genealogia_root = leer_genealogia_root_env(_RAIZ_REPO)

        bloquear, regla, motivo = evaluar(
            payload,
            raiz_repo=_RAIZ_REPO,
            genealogia_root=genealogia_root,
        )
        if bloquear:
            regla_str = regla or "regla"
            motivo_str = motivo or "comando bloqueado"
            _registrar_evento(
                _RAIZ_REPO,
                regla=regla_str,
                herramienta=herramienta,
                comando_resumen=comando_resumen,
                workspace=workspace,
                task_id=task_id,
                redactar_fn=redactar_fn,
            )
            _responder(
                {
                    "cancel": True,
                    "errorMessage": f"Barrera F2 ({regla_str}): {motivo_str}. Pide autorización a Nexo/Jeremy.",
                }
            )
        else:
            _responder({})
    except Exception as exc:  # noqa: BLE001 — fail-closed obligatorio ante cualquier error interno
        _registrar_evento(
            _RAIZ_REPO,
            regla="error_interno",
            herramienta=herramienta,
            comando_resumen=comando_resumen or type(exc).__name__,
            workspace=workspace,
            task_id=task_id,
            redactar_fn=redactar_fn,
        )
        _responder(
            {
                "cancel": True,
                "errorMessage": "Barrera F2 (error_interno): barrera: error interno. Pide autorización a Nexo/Jeremy.",
            }
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
