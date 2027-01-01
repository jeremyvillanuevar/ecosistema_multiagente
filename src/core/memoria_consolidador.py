"""Consolidador bajo demanda de memoria persistente (MODO-NEXO-F1c).

Disparo manual o al cerrar una entrega (NUNCA daemon ni proceso residente).
Recolecta contexto reciente de git y construye un prompt compacto para actualizar
`docs/memoria/` respetando el tope de 150 lineas y la separacion global vs proyecto.
Tras consolidar, ejecuta automaticamente `memoria_check`.

Uso CLI:
    python -m src.core.memoria_consolidador --dry-run --resumen "Cierre S2.44"
    python -m src.core.memoria_consolidador --ejecutor agy --resumen "Cierre S2.44"
    python -m src.core.memoria_consolidador --ejecutor cline --desde-commit HEAD~3
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

from src.core import (
    bolsas_motores,
    contexto_workspace,
    cortacircuito,
    git_bin,
    ledger,
    roles_repo,
)
from src.core.consola import habilitar_utf8
from src.core.memoria_check import (
    MAX_LINEAS_INDICE,
    MAX_REGLA_CORRECCION,
    verificar_memoria,
)
from src.systems.skillopt.lecciones import sincronizar_lecciones_cierre

_RAIZ = Path(__file__).resolve().parents[2]
EJECUTORES_VALIDOS = ("agy", "cline")
# El aviso de "no hay git" se imprime UNA sola vez por corrida (no una por comando).
_git_avisado = False


def encontrar_agy() -> str | None:
    """Localiza el ejecutable de `agy` con la MISMA resolucion que el despacho.

    Reutiliza `roles_repo` (`AGY_CLI_PATH` del entorno o del `.env`, defecto portable y PATH).
    """
    return roles_repo.encontrar_agy()


def _correr_git(args: list[str], raiz: Path, ejecutar, *, strip: bool = True) -> tuple[int, str]:
    """Ejecuta `git <args>` con el binario resuelto por RUTA (nunca por PATH).

    Si `git` no se resuelve, avisa UNA vez por `stderr` y devuelve rc 127: la consolidacion
    sigue sin commits (degrada visible, no en silencio).
    """
    try:
        comando = git_bin.comando_git(*args)
    except FileNotFoundError:
        global _git_avisado
        if not _git_avisado:
            print(f"AVISO: {git_bin.MENSAJE_SIN_GIT}", file=sys.stderr)
            _git_avisado = True
        return 127, ""
    proc = ejecutar(
        comando,
        cwd=str(raiz),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
        check=False,
    )
    salida = proc.stdout or ""
    return proc.returncode, (salida.strip() if strip else salida.rstrip("\r\n"))


def recolectar_contexto(
    raiz: Path | None = None,
    *,
    resumen: str = "",
    desde_commit: str | None = None,
    max_commits: int = 5,
    ejecutar=None,
    verificar_fn=None,
) -> dict:
    """Recolecta commits recientes, archivos cambiados y estado actual de la memoria."""
    ejecutar = ejecutar or subprocess.run
    verificar_fn = verificar_fn or verificar_memoria
    base = Path(raiz) if raiz is not None else _RAIZ
    n = max(1, int(max_commits))

    if desde_commit:
        rc_log, out_log = _correr_git(
            ["log", f"{desde_commit}..HEAD", "--oneline", "-n", str(n)], base, ejecutar
        )
        rc_diff, out_diff = _correr_git(
            ["diff", "--name-only", f"{desde_commit}..HEAD"], base, ejecutar
        )
    else:
        rc_log, out_log = _correr_git(["log", f"-n{n}", "--oneline"], base, ejecutar)
        rc_diff, out_diff = _correr_git(["diff", "--name-only", f"HEAD~{n}..HEAD"], base, ejecutar)
        if rc_diff != 0:
            rc_diff, out_diff = _correr_git(
                ["diff-tree", "--no-commit-id", "--name-only", "-r", "HEAD"], base, ejecutar
            )

    _rc_st, out_st = _correr_git(["status", "--porcelain"], base, ejecutar, strip=False)

    commits = [line.strip() for line in out_log.splitlines() if line.strip()] if rc_log == 0 else []
    archivos: list[str] = []
    vistos: set[str] = set()

    def _agregar(ruta: str) -> None:
        limpia = ruta.strip().replace("\\", "/")
        if not limpia or limpia.startswith("shared/db/") or limpia in vistos:
            return
        vistos.add(limpia)
        archivos.append(limpia)

    if rc_diff == 0:
        for linea in out_diff.splitlines():
            _agregar(linea)
    for linea in out_st.splitlines():
        if len(linea) > 3:
            ruta = linea[3:].strip()
            if " -> " in ruta:
                ruta = ruta.split(" -> ", 1)[1].strip()
            _agregar(ruta)

    check_ok, fallos = verificar_fn(base)
    return {
        "commits": commits,
        "archivos_cambiados": archivos,
        "resumen": (resumen or "").strip(),
        "desde_commit": desde_commit,
        "estado_memoria": {"ok": check_ok, "fallos": fallos},
    }


def construir_prompt_consolidacion(contexto: dict) -> str:
    """Construye un prompt compacto para consolidar la memoria al cierre de una entrega."""
    commits_txt = "\n".join(f"- {c}" for c in contexto.get("commits", [])) or "- (sin commits recientes)"
    archivos = contexto.get("archivos_cambiados", [])
    archivos_txt = "\n".join(f"- {a}" for a in archivos[:40]) or "- (sin archivos cambiados)"
    if len(archivos) > 40:
        archivos_txt += f"\n- ... (+{len(archivos) - 40} archivos mas)"
    resumen = contexto.get("resumen") or "(no especificado)"
    estado = contexto.get("estado_memoria") or {}
    fallos = estado.get("fallos") or []
    fallos_txt = "\n".join(f"- {f}" for f in fallos) if fallos else "- Ninguno"

    return (
        "Eres el consolidador de memoria persistente de Modo Nexo (ejecucion unica bajo demanda).\n"
        "Actualiza la memoria versionada solo si la entrega aporto decisiones, rechazos, "
        "correcciones o cambios duraderos. No ejecutes procesos residentes ni toques codigo fuente.\n\n"
        f"Resumen de cierre: {resumen}\n\n"
        f"Commits recientes:\n{commits_txt}\n\n"
        f"Archivos cambiados:\n{archivos_txt}\n\n"
        f"Estado previo de memoria_check (ok={estado.get('ok', False)}):\n{fallos_txt}\n\n"
        "Reglas estrictas:\n"
        "1. Separa preferencias transversales de Jeremy (`docs/memoria/preferencias_globales.md`) "
        "de la memoria del proyecto (`docs/memoria/decisiones.md`).\n"
        "2. Clasifica nuevas entradas en `docs/memoria/decisiones.md` usando exactamente "
        "`[ADR]`, `[RECHAZADA]` o `[CORRECCION]`.\n"
        "3. Toda entrada `[CORRECCION]` nueva en `docs/memoria/decisiones.md` debe incluir una linea "
        f"`- **Regla:** <resumen operativo conciso>` con tope maximo de {MAX_REGLA_CORRECCION} "
        "caracteres (tope, NO longitud objetivo: redactar lo mas concisa posible, sin rellenar), "
        "separada del contexto historico (`- **Correccion:**`).\n"
        f"4. Manten `docs/memoria/INDICE.md` en <= {MAX_LINEAS_INDICE} lineas y `AGENTS.md` <= 120 lineas; "
        "si crece, archiva detalle historico en `docs/memoria/archivo/`.\n"
        "5. Todo `.md` nuevo lleva ficha YAML valida y NO se incluyen rutas prohibidas a bases "
        "locales de genealogia, archivos de secretos ni patrones de credenciales en `docs/memoria/`.\n"
        "6. Al terminar, asegurate de que `python -m src.core.memoria_check --check` pase."
    )


def construir_comando_ejecutor(
    ejecutor: str,
    prompt: str,
    *,
    raiz: Path,
    agy_bin: str | None = None,
    timeout_s: int = 300,
) -> list[str]:
    """Construye el comando CLI no residente para el ejecutor elegido (`agy` o `cline`).

    La rama `agy` pasa por la MISMA preparacion que un rol despachado: `--settings` con la
    politica de permisos headless (frontera de escritura del rol + deny de `.env`/SSOT/`shared/db`),
    el SKILL de `documentador` como system prompt y el pre-chequeo fail-closed de los hooks
    (`contexto_workspace.verificar_hooks_agy`). Antes lanzaba `agy` con solo `--model`, sin SKILL,
    sin `--settings` y sin rol: el proceso hijo no tenia barrera F2 ni contexto de workspace.
    """
    if ejecutor == "agy":
        binario = agy_bin or encontrar_agy()
        if not binario:
            raise FileNotFoundError("agy no esta instalado ni en LOCALAPPDATA ni en PATH")
        contexto_workspace.verificar_hooks_agy(raiz)
        modelo = bolsas_motores.resolver_modelo_agy_para_rol("documentador")
        settings = bolsas_motores.cargar_config().get("permisos_headless_agy")
        return roles_repo.construir_comando_agy(
            "documentador",
            prompt,
            modelo,
            timeout=timeout_s,
            modo_permisos="auto",
            json_output=False,
            agy_bin=binario,
            settings_json=settings,
        )

    if ejecutor == "cline":
        cmd, _provider, _model, _prioridad = roles_repo.construir_comando(
            "documentador",
            prompt,
            timeout=timeout_s,
            json_output=False,
        )
        return cmd
    raise ValueError(f"Ejecutor no soportado: {ejecutor!r} (validos: {', '.join(EJECUTORES_VALIDOS)})")


def _ruta_ledger_consolidacion(
    base: Path,
    raiz_explicita: Path | None,
    panel: Path | None = None,
) -> Path:
    """Ledger donde se audita cada corrida del consolidador (hermetico en pruebas)."""
    if panel is not None:
        return Path(panel)
    if os.environ.get(ledger._ENV_LEDGER):
        return ledger.ruta_ledger()
    if raiz_explicita is not None and Path(raiz_explicita).resolve() != _RAIZ.resolve():
        return base / "logs" / "delegacion_idempotencia.jsonl"
    return ledger.ruta_ledger()


def _modelo_en_comando(cmd: list[str]) -> str | None:
    """Extrae el valor de `--model` de la linea de comandos, si existe."""
    try:
        idx = cmd.index("--model")
    except ValueError:
        return None
    return str(cmd[idx + 1]) if idx + 1 < len(cmd) else None


def consolidar_memoria(
    *,
    raiz: Path | None = None,
    resumen: str = "",
    desde_commit: str | None = None,
    max_commits: int = 5,
    ejecutor: str = "agy",
    dry_run: bool = False,
    timeout_s: int = 300,
    ejecutar=None,
    verificar_fn=None,
    agy_bin: str | None = None,
    sincronizar_lecciones: bool = True,
    sincronizar_lecciones_fn=None,
    panel: Path | None = None,
) -> dict:
    """Ejecuta el ciclo bajo demanda de consolidacion y valida con `memoria_check`."""
    if ejecutor not in EJECUTORES_VALIDOS:
        raise ValueError(f"Ejecutor no soportado: {ejecutor!r}")

    ejecutar = ejecutar or subprocess.run
    verificar_fn = verificar_fn or verificar_memoria
    sync_fn = sincronizar_lecciones_fn or sincronizar_lecciones_cierre
    base = Path(raiz) if raiz is not None else _RAIZ
    contexto = recolectar_contexto(
        base,
        resumen=resumen,
        desde_commit=desde_commit,
        max_commits=max_commits,
        ejecutar=ejecutar,
        verificar_fn=verificar_fn,
    )
    prompt = construir_prompt_consolidacion(contexto)

    if dry_run:
        check_ok, fallos = verificar_fn(base)
        if sincronizar_lecciones:
            lecciones_skillopt = sync_fn(raiz=base, dry_run=True)
        else:
            lecciones_skillopt = {"omitida": True, "motivo": "deshabilitada"}
        return {
            "ok": check_ok,
            "dry_run": True,
            "ejecutor": ejecutor,
            "rc_agente": None,
            "salida_agente": "",
            "check_ok": check_ok,
            "fallos": fallos,
            "lecciones_skillopt": lecciones_skillopt,
            "contexto": contexto,
            "prompt": prompt,
        }

    cmd = construir_comando_ejecutor(
        ejecutor,
        prompt,
        raiz=base,
        agy_bin=agy_bin,
        timeout_s=timeout_s,
    )
    # El hijo de agy recibe el rol en su entorno y se aisla de OpenRouter (`entorno_sin_openrouter`)
    # para que nunca pueda fugarse a OpenRouter en silencio.
    kwargs_ejecucion: dict[str, object] = {
        "cwd": str(base),
        "capture_output": True,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "timeout": timeout_s,
        "check": False,
    }
    if ejecutor == "agy":
        kwargs_ejecucion["env"] = bolsas_motores.entorno_sin_openrouter(
            cortacircuito.entorno_hijo(rol="documentador")
        )

    motor = "agy" if ejecutor == "agy" else "openrouter"
    modelo_usado = _modelo_en_comando(cmd)
    clave_ledger = ledger.clave_idempotencia(
        "documentador", f"memoria_consolidador:{ejecutor}:{prompt}"
    )
    ruta_panel = _ruta_ledger_consolidacion(base, raiz, panel)

    try:
        proc = ejecutar(cmd, **kwargs_ejecucion)
    except subprocess.TimeoutExpired:
        ledger.anotar_despacho(
            clave_ledger,
            ruta_panel,
            estado="detenido_por_timeout",
            extra={
                "origen": "memoria_consolidador",
                "agent_id": "documentador",
                "motor": motor,
                "model": modelo_usado,
                "costo_usd": 0.0 if ejecutor == "agy" else None,
            },
        )
        raise

    check_ok, fallos = verificar_fn(base)
    ledger.anotar_despacho(
        clave_ledger,
        ruta_panel,
        estado="completado" if proc.returncode == 0 else "fallido",
        extra={
            "origen": "memoria_consolidador",
            "agent_id": "documentador",
            "motor": motor,
            "model": modelo_usado,
            "rc": proc.returncode,
            "check_ok": check_ok,
            "costo_usd": 0.0 if ejecutor == "agy" else None,
        },
    )
    if not sincronizar_lecciones:
        lecciones_skillopt = {"omitida": True, "motivo": "deshabilitada"}
    elif proc.returncode == 0 and check_ok:
        lecciones_skillopt = sync_fn(raiz=base, dry_run=False)
    else:
        lecciones_skillopt = {"omitida": True, "motivo": "consolidacion_no_ok"}

    salida = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
    return {
        "ok": (proc.returncode == 0 and check_ok),
        "dry_run": False,
        "ejecutor": ejecutor,
        "motor": motor,
        "modelo": modelo_usado,
        "ledger_clave": clave_ledger,
        "rc_agente": proc.returncode,
        "salida_agente": salida[:1500],
        "check_ok": check_ok,
        "fallos": fallos,
        "lecciones_skillopt": lecciones_skillopt,
        "contexto": contexto,
        "prompt": prompt,
    }


def main(argv: list[str] | None = None) -> int:
    habilitar_utf8()
    parser = argparse.ArgumentParser(
        description="Consolidacion bajo demanda de memoria persistente al cierre de entrega."
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Imprime el plan/prompt y ejecuta memoria_check sin lanzar agente ni gastar.",
    )
    parser.add_argument(
        "--ejecutor",
        choices=EJECUTORES_VALIDOS,
        default="agy",
        help="Agente bajo demanda (no residente) para consolidar memoria.",
    )
    parser.add_argument("--resumen", default="", help="Resumen breve de la entrega cerrada.")
    parser.add_argument("--desde-commit", default=None, help="Referencia base para git log/diff.")
    parser.add_argument("--max-commits", type=int, default=5, help="Cantidad maxima de commits.")
    parser.add_argument("--timeout", type=int, default=300, help="Timeout del ejecutor en segundos.")
    parser.add_argument("--raiz", default=None, help="Ruta raiz alternativa del repositorio.")
    parser.add_argument("--json", action="store_true", help="Imprime resultado estructurado en JSON.")
    args = parser.parse_args(argv)

    raiz = Path(args.raiz) if args.raiz else _RAIZ
    try:
        resultado = consolidar_memoria(
            raiz=raiz,
            resumen=args.resumen,
            desde_commit=args.desde_commit,
            max_commits=args.max_commits,
            ejecutor=args.ejecutor,
            dry_run=args.dry_run,
            timeout_s=args.timeout,
        )
    except (FileNotFoundError, ValueError, subprocess.TimeoutExpired) as exc:
        if args.json:
            print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        else:
            print(f"ERROR en memoria_consolidador: {exc}")
        return 1

    if args.json:
        print(json.dumps(resultado, ensure_ascii=False, indent=2))
    else:
        modo = "DRY-RUN" if resultado["dry_run"] else f"EJECUTOR={resultado['ejecutor']}"
        print(f"[memoria_consolidador] {modo} | ok={resultado['ok']} | check_ok={resultado['check_ok']}")
        lecciones_info = resultado.get("lecciones_skillopt")
        if isinstance(lecciones_info, dict):
            if lecciones_info.get("omitida"):
                print(
                    "[memoria_consolidador] SkillOpt lecciones: omitida "
                    f"(motivo={lecciones_info.get('motivo', 'desconocido')})"
                )
            elif resultado["dry_run"] or lecciones_info.get("dry_run"):
                print(
                    "[memoria_consolidador] SkillOpt lecciones (dry-run): "
                    f"nuevas_detectadas={lecciones_info.get('nuevas_detectadas', 0)} | "
                    f"duplicadas={lecciones_info.get('omitidas_duplicadas', 0)} | "
                    f"total_actual={lecciones_info.get('total', 0)} (sin escribir)"
                )
            else:
                print(
                    "[memoria_consolidador] SkillOpt lecciones: "
                    f"importadas={lecciones_info.get('importadas', 0)} | "
                    f"duplicadas={lecciones_info.get('omitidas_duplicadas', 0)} | "
                    f"total={lecciones_info.get('total', 0)} (estado=pendiente)"
                )
        if resultado["dry_run"]:
            print("--- PROMPT DE CONSOLIDACION ---")
            print(resultado["prompt"])
        if resultado["fallos"]:
            print("--- FALLOS MEMORIA CHECK ---")
            for f in resultado["fallos"]:
                print(f" - {f}")

    return 0 if resultado["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
