"""Bootstrap idempotente de un ambiente nuevo del Ecosistema (CLI).

Verifica y aplica los dos requisitos de arranque de una maquina nueva:

1. existe el interprete del `.venv` del repo (`<raiz>/.venv/Scripts/python.exe`);
2. la entrada MCP `ecosistema-despacho` esta instalada y es coherente con
   `src.core.mcp_despacho.construir_entrada_cline()` (comando, args, cwd, timeout,
   `disabled` y `autoApprove` que incluye `despachar_y_esperar`).

`--check` es solo lectura; `--aplicar` reutiliza `mcp_despacho.instalar_en_cline()` y al final
revalida con el mismo chequeo. No lanza `cline-cli`, no toca `shared/db/`, no escribe fuera de
`logs/` y no valida credenciales: la configuracion del ambiente no es de su competencia.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parents[2]
NOMBRE_SERVIDOR = "ecosistema-despacho"
HERRAMIENTA_CLAVE = "despachar_y_esperar"
_TIMEOUT_IMPORT_S = 120


def _paso(nombre: str, ok: bool, detalle: str) -> dict[str, Any]:
    """Un paso/hallazgo del bootstrap: nombre estable, veredicto y detalle legible."""
    return {"paso": nombre, "ok": bool(ok), "detalle": detalle}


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
    auto_ok = isinstance(auto, list) and HERRAMIENTA_CLAVE in auto
    pasos.append(_paso("mcp_auto_approve", auto_ok, f"autoApprove={auto!r} debe incluir '{HERRAMIENTA_CLAVE}'"))
    return pasos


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
    ruta_config: Path | None = None, *, prefijo: str = "", comprobar_import: bool = True
) -> list[dict[str, Any]]:
    """Chequeo completo (solo lectura): interprete, config MCP e importacion del modulo."""
    ruta = _resolver_ruta(ruta_config)
    pasos = [_verificar_python()]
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


def aplicar(ruta_config: Path | None = None, *, comprobar_import: bool = True) -> list[dict[str, Any]]:
    """Pasos idempotentes de bootstrap; al final revalida con `verificar()`."""
    ruta = _resolver_ruta(ruta_config)
    pasos: list[dict[str, Any]] = [_verificar_python()]
    if not ruta_python_venv().is_file():
        pasos.append(_paso("instalar_mcp", False, "omitido (fail-closed): falta el interprete del .venv"))
    else:
        from src.core.mcp_despacho import instalar_en_cline

        buffer = io.StringIO()
        try:
            with contextlib.redirect_stdout(buffer), contextlib.redirect_stderr(buffer):
                rc = instalar_en_cline(ruta)
        except Exception as exc:  # noqa: BLE001 - se reporta como paso fallido
            pasos.append(_paso("instalar_mcp", False, f"{type(exc).__name__}: {exc}"))
        else:
            detalle = " ".join(buffer.getvalue().split()) or f"instalar_en_cline devolvio rc {rc}"
            pasos.append(_paso("instalar_mcp", rc == 0, detalle))
    pasos.extend(verificar(ruta, prefijo="check_", comprobar_import=comprobar_import))
    return pasos


def _imprimir_texto(pasos: list[dict[str, Any]], *, titulo: str) -> None:
    print(titulo)
    for paso in pasos:
        print(f"  [{'OK  ' if paso['ok'] else 'FALLA'}] {paso['paso']}: {paso['detalle']}")
    fallidos = [paso["paso"] for paso in pasos if not paso["ok"]]
    if fallidos:
        print(f"Resultado: {len(fallidos)} hallazgo(s) -> {', '.join(fallidos)}")
    else:
        print("Resultado: verde")


def _main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Bootstrap idempotente del ambiente local (interprete del .venv + servidor MCP de despacho).",
    )
    grupo = parser.add_mutually_exclusive_group(required=True)
    grupo.add_argument("--check", action="store_true", help="Solo lectura: verifica y lista hallazgos.")
    grupo.add_argument("--aplicar", action="store_true", help="Aplica los pasos idempotentes y revalida.")
    parser.add_argument("--json", action="store_true", help='Salida JSON: {"ok": bool, "pasos": [...]}.')
    parser.add_argument("--ruta-config", default=None, help="Ruta alternativa de la config MCP (pruebas).")
    args = parser.parse_args(argv)

    _configurar_stream_utf8(sys.stdout)
    ruta = Path(args.ruta_config) if args.ruta_config else None
    pasos = aplicar(ruta) if args.aplicar else verificar(ruta)
    ok = all(paso["ok"] for paso in pasos)
    if args.json:
        print(json.dumps({"ok": ok, "pasos": pasos}, ensure_ascii=False, indent=2))
    else:
        titulo = "Aplicar (bootstrap idempotente)" if args.aplicar else "Check (solo lectura)"
        _imprimir_texto(pasos, titulo=titulo)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(_main())

