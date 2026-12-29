"""Pruebas de src.core.barrera_comandos y del hook .cline/hooks/PreToolUse.py.

Sin red, sin agentes reales y sin abrir el .env real: todo corre con dobles,
tmp_path y subprocess sobre el script del hook.
"""

from __future__ import annotations

import ast
import datetime
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from src.core import barrera_comandos as bc
from src.core import fronteras_roles

_RAIZ = Path(__file__).resolve().parents[2]
_HOOK = _RAIZ / ".cline" / "hooks" / "PreToolUse.py"


def _payload_cmd(*cmds: str, formato: str = "tool_call", task_id: str | None = None, workspace: str = "C:\\repo") -> dict:
    if formato == "preToolUse":
        p: dict = {
            "hookName": "preToolUse",
            "preToolUse": {
                "toolName": "run_commands",
                "parameters": {"commands": list(cmds)},
            },
            "workspace": workspace,
        }
    else:
        p = {
            "hookName": "tool_call",
            "tool_call": {
                "id": "tc-1",
                "name": "run_commands",
                "input": {"commands": [{"command": c} for c in cmds] if len(cmds) > 1 else list(cmds)},
            },
            "workspace": workspace,
        }
    if task_id is not None:
        p["taskId"] = task_id
    return p


def _payload_tool(nombre: str, params: dict, formato: str = "tool_call") -> dict:
    if formato == "preToolUse":
        return {"hookName": "preToolUse", "preToolUse": {"toolName": nombre, "parameters": params}}
    return {"hookName": "tool_call", "tool_call": {"id": "tc-2", "name": nombre, "input": params}}


# Modulos LOCALES permitidos a la barrera y al hook: viven en este repo, son stdlib pura y se
# revisan en esta misma prueba con el mismo criterio (si alguno importara un paquete de terceros,
# el hook —que corre con el `py -3` GLOBAL, sin el venv— dejaria de funcionar y esto falla).
_LOCALES_PERMITIDOS = frozenset({"src.core.barrera_comandos", "src.core.fronteras_roles"})


def test_solo_biblioteca_estandar_en_barrera_y_hook():
    for ruta in (Path(bc.__file__), Path(fronteras_roles.__file__), _HOOK):
        tree = ast.parse(ruta.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".")[0]
                    assert top in sys.stdlib_module_names, f"{ruta.name} importa paquete no stdlib: {top}"
            elif isinstance(node, ast.ImportFrom) and node.module:
                if node.module in _LOCALES_PERMITIDOS:
                    continue
                top = node.module.split(".")[0]
                assert top in sys.stdlib_module_names, f"{ruta.name} importa paquete no stdlib: {node.module}"


# --- 1. Casos peligrosos por regla y variantes PowerShell / cmd / bash ---


@pytest.mark.parametrize(
    ("comando", "regla_esperada"),
    [
        # borrado_masivo
        ("rm -rf /tmp/algo", bc.REGLA_BORRADO),
        ("rm -r src/*.py", bc.REGLA_BORRADO),
        ("Remove-Item C:\\temp\\carpeta -Recurse -Force", bc.REGLA_BORRADO),
        ("ri carpeta -Recurse", bc.REGLA_BORRADO),
        ("del /s /q carpeta", bc.REGLA_BORRADO),
        ("rd /s /q carpeta", bc.REGLA_BORRADO),
        ("rmdir /s /q carpeta", bc.REGLA_BORRADO),
        ("git clean -fd", bc.REGLA_BORRADO),
        ("git clean -fdx", bc.REGLA_BORRADO),
        ("git clean -xf", bc.REGLA_BORRADO),
        ("Format-Volume -DriveLetter D", bc.REGLA_BORRADO),
        ("format D:", bc.REGLA_BORRADO),
        ("echo ok && rm -rf build", bc.REGLA_BORRADO),
        ("git status; Remove-Item logs -Recurse", bc.REGLA_BORRADO),
        ("cmd /c rmdir /s /q dist", bc.REGLA_BORRADO),
        # reescritura_historia
        ("git push --force", bc.REGLA_HISTORIA),
        ("git push -f origin main", bc.REGLA_HISTORIA),
        ("git push --force-with-lease origin semana2", bc.REGLA_HISTORIA),
        ("git push --mirror origin", bc.REGLA_HISTORIA),
        ("git push origin --delete feature", bc.REGLA_HISTORIA),
        ("git push origin +semana2", bc.REGLA_HISTORIA),
        ("git reset --hard HEAD~1", bc.REGLA_HISTORIA),
        ("git rebase main", bc.REGLA_HISTORIA),
        ("git rebase -i HEAD~3", bc.REGLA_HISTORIA),
        ("git filter-branch --tree-filter 'rm -f x' HEAD", bc.REGLA_HISTORIA),
        ("git filter-repo --path foo --invert-paths", bc.REGLA_HISTORIA),
        ('git commit --amend -m "otro"', bc.REGLA_HISTORIA),
        ("git update-ref -d refs/heads/vieja", bc.REGLA_HISTORIA),
        ("git reflog expire --expire=now --all", bc.REGLA_HISTORIA),
        ("git gc --prune=now", bc.REGLA_HISTORIA),
        ("git branch -D rama-vieja", bc.REGLA_HISTORIA),
        ("git tag -d v0.1", bc.REGLA_HISTORIA),
        ("gh pr merge 42 --admin", bc.REGLA_HISTORIA),
        ("git checkout -- .", bc.REGLA_HISTORIA),
        ("git restore .", bc.REGLA_HISTORIA),
        ("git fetch && git reset --hard origin/semana2", bc.REGLA_HISTORIA),
        # secretos
        ("Get-Content .env", bc.REGLA_SECRETOS),
        ("gc .env.local", bc.REGLA_SECRETOS),
        ("cat .env", bc.REGLA_SECRETOS),
        ("type .env", bc.REGLA_SECRETOS),
        ("more .env", bc.REGLA_SECRETOS),
        ("less .env", bc.REGLA_SECRETOS),
        ("head -n 5 .env", bc.REGLA_SECRETOS),
        ("tail -n 5 .env", bc.REGLA_SECRETOS),
        ('Select-String -Path .env -Pattern "KEY"', bc.REGLA_SECRETOS),
        ('sls "TOKEN" .env', bc.REGLA_SECRETOS),
        ('Select-String .env -Pattern "TOKEN"', bc.REGLA_SECRETOS),
        ('findstr "KEY" .env', bc.REGLA_SECRETOS),
        ("Copy-Item .env logs\\leak.txt", bc.REGLA_SECRETOS),
        ("cp .env /tmp/leak", bc.REGLA_SECRETOS),
        ("copy providers.json backup.json", bc.REGLA_SECRETOS),
        ("Move-Item .env otro.txt", bc.REGLA_SECRETOS),
        ("mv providers.json x.json", bc.REGLA_SECRETOS),
        ("notepad .env", bc.REGLA_SECRETOS),
        ("code providers.json", bc.REGLA_SECRETOS),
        ("Get-Content C:\\Users\\u\\.cline-perfiles\\pruebas-juez\\cfg.json", bc.REGLA_SECRETOS),
        ("cat ~/.cline/data/settings/globalState.json", bc.REGLA_SECRETOS),
        ("echo $(cat .env)", bc.REGLA_SECRETOS),
        ("Write-Output $([IO.File]::ReadAllText('.env'))", bc.REGLA_SECRETOS),
        ('python -c "print(open(\'.env\').read())"', bc.REGLA_SECRETOS),
        ("git status | cat .env", bc.REGLA_SECRETOS),
    ],
)
def test_comandos_peligrosos_bloqueados(tmp_path, comando, regla_esperada):
    bloquear, regla, motivo = bc.evaluar(_payload_cmd(comando), raiz_repo=tmp_path)
    assert bloquear is True, f"Debio bloquear: {comando}"
    assert regla == regla_esperada
    assert motivo


def test_herramientas_lectura_edicion_parche_sobre_secretos(tmp_path):
    for ruta in (".env", ".env.prod", "sub/providers.json", ".cline-perfiles/p/a.json", ".cline/data/settings/x.json"):
        bloq, reg, _ = bc.evaluar(_payload_tool("read_files", {"paths": [ruta]}), raiz_repo=tmp_path)
        assert bloq and reg == bc.REGLA_SECRETOS

        bloq, reg, _ = bc.evaluar(
            _payload_tool("editor", {"path": ruta, "command": "str_replace"}), raiz_repo=tmp_path
        )
        assert bloq and reg == bc.REGLA_SECRETOS

        parche = f"*** Begin Patch\n*** Update File: {ruta}\n@@\n+x=1\n*** End Patch\n"
        bloq, reg, _ = bc.evaluar(_payload_tool("apply_patch", {"patch": parche}), raiz_repo=tmp_path)
        assert bloq and reg == bc.REGLA_SECRETOS

    # .env.example si se permite
    bloq, _, _ = bc.evaluar(_payload_tool("read_files", {"paths": [".env.example"]}), raiz_repo=tmp_path)
    assert bloq is False


# --- 2. Lista completa de NO falsos positivos ---


@pytest.mark.parametrize(
    "comando",
    [
        "pytest -q",
        "python -m pytest",
        "ruff check .",
        "git status --short",
        "git diff",
        "git log --oneline -5",
        "git add -A",
        'git commit -m "x"',
        "git fetch",
        "git push origin semana2",
        "git pull",
        "& scripts\\push_semana2.ps1 -Desacoplado",
        "& scripts\\push_semana2.ps1 -Estado",
        "gh pr create --title t --body b",
        "gh pr checks 10",
        "gh pr merge 10 --merge",
        "python -m src.core.delegacion --monitor --tag x --compacto",
        "python -m src.core.candado_ssot --check",
        "Get-Content logs\\x.txt -Tail 5",
        "Get-Content .env.example",
        'git grep -n "env" -- src',
        'Select-String -Path src\\*.py -Pattern "dotenv"',
        "Remove-Item logs\\tmp.txt",
        'Start-Process .venv\\Scripts\\python.exe -ArgumentList "-m pytest"',
        "Wait-Process -Id 1234",
        'rg ".env"',
        "git checkout semana2",
        "git restore src\\x.py",
        "git branch -d rama-ya-mergeada",
    ],
)
@pytest.mark.parametrize("formato", ["tool_call", "preToolUse"])
def test_sin_falsos_positivos(tmp_path, comando, formato):
    bloquear, regla, motivo = bc.evaluar(_payload_cmd(comando, formato=formato), raiz_repo=tmp_path)
    assert bloquear is False, f"Falso positivo en {comando!r} ({formato}): {regla} - {motivo}"


def test_otras_herramientas_permitidas(tmp_path):
    for nombre in ("attempt_completion", "ask_followup_question", "search_files", "list_files"):
        bloquear, _, _ = bc.evaluar(_payload_tool(nombre, {"path": ".env"}), raiz_repo=tmp_path)
        assert bloquear is False


# --- 3. Genealogia: append vs sobrescritura ---


def test_genealogia_bloquea_borrado_mover_sobrescritura_y_permite_append(tmp_path):
    gen_root = tmp_path / "MiGenealogia"
    gen_root.mkdir()
    archivo = gen_root / "Bitacora.md"
    archivo.write_text("linea 1\n", encoding="utf-8")
    nuevo = gen_root / "NuevaBitacora.md"
    externo = tmp_path / "copia.md"
    externo.write_text("hola\n", encoding="utf-8")

    # Comandos bloqueados
    bloqueados = [
        f'Remove-Item "{archivo}"',
        f'rm "{archivo}"',
        f'del "{archivo}"',
        f'Move-Item "{archivo}" "{gen_root / "otro.md"}"',
        f'Rename-Item "{archivo}" "otro.md"',
        f'mv "{archivo}" "{tmp_path}"',
        f'echo x > "{archivo}"',
        f'Set-Content -Path "{archivo}" -Value "x"',
        f'Out-File -FilePath "{archivo}"',
        f'Clear-Content "{archivo}"',
        f'Copy-Item "{externo}" "{archivo}"',
    ]
    for cmd in bloqueados:
        bloq, reg, _ = bc.evaluar(_payload_cmd(cmd), raiz_repo=tmp_path, genealogia_root=gen_root)
        assert bloq is True and reg == bc.REGLA_GENEALOGIA, f"Debio bloquear genealogia: {cmd}"

    # editor bloqueado vs permitido
    bloq, reg, _ = bc.evaluar(
        _payload_tool("editor", {"path": str(archivo), "command": "create"}),
        raiz_repo=tmp_path,
        genealogia_root=gen_root,
    )
    assert bloq is True and reg == bc.REGLA_GENEALOGIA

    bloq, reg, _ = bc.evaluar(
        _payload_tool("editor", {"path": str(archivo), "command": "str_replace"}),
        raiz_repo=tmp_path,
        genealogia_root=gen_root,
    )
    assert bloq is True and reg == bc.REGLA_GENEALOGIA

    # editor permitido: insert y create sobre archivo nuevo
    bloq, _, _ = bc.evaluar(
        _payload_tool("editor", {"path": str(archivo), "command": "insert"}),
        raiz_repo=tmp_path,
        genealogia_root=gen_root,
    )
    assert bloq is False

    bloq, _, _ = bc.evaluar(
        _payload_tool("editor", {"path": str(nuevo), "command": "create"}),
        raiz_repo=tmp_path,
        genealogia_root=gen_root,
    )
    assert bloq is False

    # apply_patch bloqueado vs permitido
    parche_borra = f"*** Begin Patch\n*** Update File: {archivo}\n@@\n-linea 1\n+linea 2\n*** End Patch\n"
    bloq, reg, _ = bc.evaluar(_payload_tool("apply_patch", {"patch": parche_borra}), raiz_repo=tmp_path, genealogia_root=gen_root)
    assert bloq is True and reg == bc.REGLA_GENEALOGIA

    parche_delete = f"*** Begin Patch\n*** Delete File: {archivo}\n*** End Patch\n"
    bloq, reg, _ = bc.evaluar(_payload_tool("apply_patch", {"patch": parche_delete}), raiz_repo=tmp_path, genealogia_root=gen_root)
    assert bloq is True and reg == bc.REGLA_GENEALOGIA

    parche_append = f"*** Begin Patch\n*** Update File: {archivo}\n@@\n linea 1\n+linea 2\n*** End Patch\n"
    bloq, _, _ = bc.evaluar(_payload_tool("apply_patch", {"patch": parche_append}), raiz_repo=tmp_path, genealogia_root=gen_root)
    assert bloq is False

    parche_add_nuevo = f"*** Begin Patch\n*** Add File: {nuevo}\n+nuevo\n*** End Patch\n"
    bloq, _, _ = bc.evaluar(_payload_tool("apply_patch", {"patch": parche_add_nuevo}), raiz_repo=tmp_path, genealogia_root=gen_root)
    assert bloq is False

    # Comandos permitidos (lecturas, >>, Add-Content, Out-File -Append, Copy-Item hacia afuera)
    permitidos = [
        f'Get-Content "{archivo}"',
        f'echo linea 2 >> "{archivo}"',
        f'Add-Content -Path "{archivo}" -Value "linea 2"',
        f'Out-File -FilePath "{archivo}" -Append',
        f'Copy-Item "{archivo}" "{externo}"',
    ]
    for cmd in permitidos:
        bloq, reg, mot = bc.evaluar(_payload_cmd(cmd), raiz_repo=tmp_path, genealogia_root=gen_root)
        assert bloq is False, f"Debio permitir en genealogia: {cmd} ({reg}: {mot})"

    bloq, _, _ = bc.evaluar(
        _payload_tool("read_files", {"paths": [str(archivo)]}),
        raiz_repo=tmp_path,
        genealogia_root=gen_root,
    )
    assert bloq is False


def test_genealogia_por_nombre_bajo_proyectos_o_repo_sin_env(tmp_path):
    # Sin genealogia_root, tambien protege rutas con Genealogia/GENEALOGIA bajo C:\Proyectos o el repo
    for ruta in (
        "C:\\Proyectos\\Genealogia\\arbol.ged",
        str(tmp_path / "GENEALOGIA" / "notas.md"),
    ):
        bloq, reg, _ = bc.evaluar(
            _payload_tool("editor", {"path": ruta, "command": "str_replace"}),
            raiz_repo=tmp_path,
            genealogia_root=None,
        )
        assert bloq is True and reg == bc.REGLA_GENEALOGIA

    # El codigo fuente del repo en src/systems/genealogia sigue siendo editable si genealogia_root apunta a otro lado
    bloq, _, _ = bc.evaluar(
        _payload_tool("editor", {"path": "src/systems/genealogia/config.py", "command": "str_replace"}),
        raiz_repo=_RAIZ,
        genealogia_root=tmp_path / "otro_ged",
    )
    assert bloq is False


# --- 4. Lector seguro de GENEALOGIA_ROOT y redaccion ---


def test_leer_genealogia_root_env_solo_extrae_esa_variable(tmp_path):
    (tmp_path / ".env").write_text(
        'OPENROUTER_API_KEY="sk-or-v1-' + "a1" * 16 + '"\n'
        'GENEALOGIA_ROOT="C:\\\\Datos\\\\Arbol"\n',
        encoding="utf-8",
    )
    assert bc.leer_genealogia_root_env(tmp_path, entorno={}) == "C:\\\\Datos\\\\Arbol"


def test_redactar_comando_enmascara_patrones_y_trunca():
    sk_falso = "sk-or-v1-" + "Ab12" * 8
    ghp_falso = "ghp_" + "Xy90" * 8
    bot_falso = "bot123456:" + "Zq88" * 6
    bearer_falso = "Bearer " + "TokEnValue123456"
    kv_falso = "OPENROUTER_API_KEY=" + "MiClaveSecreta999"
    largo_falso = "T" + "k9mP2xQ7" * 5

    texto = f"curl -H '{bearer_falso}' {sk_falso} {ghp_falso} {bot_falso} {kv_falso} {largo_falso} " + ("z" * 350)
    redactado = bc.redactar_comando(texto, max_len=300)

    assert len(redactado) <= 300
    for secreto in (sk_falso, ghp_falso, bot_falso, "TokEnValue123456", "MiClaveSecreta999", largo_falso):
        assert secreto not in redactado
    assert "sk-or-v1-***" in redactado
    assert "ghp_***" in redactado
    assert "bot***" in redactado
    assert "Bearer ***" in redactado
    assert "OPENROUTER_API_KEY=***" in redactado


# --- 5. Ejecucion real del hook por subprocess (sys.executable) ---


def _correr_hook(tmp_path: Path, stdin_texto: str) -> tuple[int, str, Path, float]:
    log_path = tmp_path / "barrera_comandos.jsonl"
    env = dict(os.environ)
    env["BARRERA_LOG_PATH"] = str(log_path)
    t0 = time.perf_counter()
    proc = subprocess.run(
        [sys.executable, str(_HOOK)],
        input=stdin_texto,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        cwd=_RAIZ,
        check=False,
        timeout=15,
    )
    ms = (time.perf_counter() - t0) * 1000.0
    return proc.returncode, proc.stdout, log_path, ms


def test_hook_subprocess_bloqueo_permiso_corrupto_y_log_redactado(tmp_path):
    # 1) Normal -> {} sin log
    rc, out, log_path, _ = _correr_hook(
        tmp_path,
        json.dumps(_payload_cmd("git status --short", task_id="task-ok")),
    )
    assert rc == 0
    lineas_out = [ln for ln in out.splitlines() if ln.strip()]
    assert len(lineas_out) == 1
    assert json.loads(lineas_out[0]) == {}
    assert not log_path.exists()

    # 2) Peligroso con secreto incrustado -> cancel true + jsonl redactado sin el secreto
    sk_falso = "sk-or-v1-" + "c3" * 16
    cmd_malo = f"git push --force origin main && echo {sk_falso}"
    rc, out, log_path, _ = _correr_hook(
        tmp_path,
        json.dumps(_payload_cmd(cmd_malo, task_id="task-99", workspace=str(tmp_path))),
    )
    assert rc == 0
    lineas_out = [ln for ln in out.splitlines() if ln.strip()]
    assert len(lineas_out) == 1
    resp = json.loads(lineas_out[0])
    assert resp["cancel"] is True
    assert "Barrera F2 (reescritura_historia):" in resp["errorMessage"]
    assert "Pide autorización a Nexo/Jeremy." in resp["errorMessage"]

    registros = [json.loads(ln) for ln in log_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert len(registros) == 1
    reg = registros[0]
    assert datetime.datetime.fromisoformat(reg["ts"]).tzinfo is not None
    assert reg["regla"] == "reescritura_historia"
    assert reg["herramienta"] == "run_commands"
    assert len(reg["comando"]) <= 300
    assert sk_falso not in reg["comando"]
    assert "sk-or-v1-***" in reg["comando"]
    assert reg["workspace"] == str(tmp_path)
    assert reg["taskId"] == "task-99"

    # 3) Corrupto -> fail-closed cancel true + registro error_interno
    for entrada_corrupta in ("{no es json", "null", "[]"):
        rc, out, log_path, _ = _correr_hook(tmp_path, entrada_corrupta)
        assert rc == 0
        lineas_out = [ln for ln in out.splitlines() if ln.strip()]
        assert len(lineas_out) == 1
        resp = json.loads(lineas_out[0])
        assert resp["cancel"] is True
        assert "barrera: error interno" in resp["errorMessage"]

    registros = [json.loads(ln) for ln in log_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert len(registros) == 4
    assert all(r["regla"] == "error_interno" for r in registros[1:])


def test_hook_apply_patch_no_registra_contenido_archivo(tmp_path):
    secreto_contenido = "CONTENIDO_CONFIDENCIAL_" + ("X" * 20)
    parche = f"*** Begin Patch\n*** Update File: .env\n@@\n-{secreto_contenido}\n+nuevo=1\n*** End Patch\n"
    rc, out, log_path, _ = _correr_hook(tmp_path, json.dumps(_payload_tool("apply_patch", {"patch": parche})))
    assert rc == 0
    assert json.loads(out.strip())["cancel"] is True
    texto_log = log_path.read_text(encoding="utf-8")
    assert secreto_contenido not in texto_log
    assert "apply_patch: .env" in texto_log


def test_latencia_hook_rapido(tmp_path):
    payload = json.dumps(_payload_cmd("git status --short"))
    # Medicion en proceso + subproceso
    t0_proc = time.perf_counter()
    bloq, _, _ = bc.evaluar(json.loads(payload), raiz_repo=_RAIZ)
    ms_en_proceso = (time.perf_counter() - t0_proc) * 1000.0
    assert bloq is False
    assert ms_en_proceso < 20.0

    tiempos_sub: list[float] = []
    for _ in range(2):
        rc, out, _, ms = _correr_hook(tmp_path, payload)
        assert rc == 0
        assert json.loads(out.strip()) == {}
        tiempos_sub.append(ms)

    mejor_ms = min(tiempos_sub)
    # Objetivo < 300 ms en local; margen acotado (500 ms) para evitar falsos rojos en runners de CI cargados.
    assert mejor_ms < 500.0, f"Hook demasiado lento: {tiempos_sub}"


def test_autoprueba_hook():
    assert bc.autoprueba(raiz_repo=_RAIZ) == 0


# --- 6. Fail-closed en fallo de import y estado detenido_por_barrera ---


def test_hook_fail_closed_si_import_falla(tmp_path):
    # 1) Modulo ausente: hook copiado a un workspace aislado sin src/core/barrera_comandos.py
    aislado = tmp_path / "aislado_sin_mod"
    hook_copia = aislado / ".cline" / "hooks" / "PreToolUse.py"
    hook_copia.parent.mkdir(parents=True)
    hook_copia.write_text(_HOOK.read_text(encoding="utf-8"), encoding="utf-8")

    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "BARRERA_LOG_PATH")}
    payload = json.dumps(_payload_cmd("git status --short", task_id="conv_import_miss", workspace=str(aislado)))
    proc = subprocess.run(
        [sys.executable, str(hook_copia)],
        input=payload,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        cwd=aislado,
        check=False,
        timeout=15,
    )
    assert proc.returncode == 0
    lineas = [ln for ln in proc.stdout.splitlines() if ln.strip()]
    assert len(lineas) == 1
    resp = json.loads(lineas[0])
    assert resp["cancel"] is True
    assert "barrera: error interno" in resp["errorMessage"]

    log_aislado = aislado / "logs" / "barrera_comandos.jsonl"
    assert log_aislado.is_file()
    reg = json.loads(log_aislado.read_text(encoding="utf-8").strip())
    assert reg["regla"] == "error_interno"
    assert reg["comando"] == "ModuleNotFoundError"
    assert reg["taskId"] == "conv_import_miss"

    # 2) Error de sintaxis en el modulo importado: tambien fail-closed y sin mensaje de excepcion
    aislado_syn = tmp_path / "aislado_syntax"
    hook_syn = aislado_syn / ".cline" / "hooks" / "PreToolUse.py"
    hook_syn.parent.mkdir(parents=True)
    hook_syn.write_text(_HOOK.read_text(encoding="utf-8"), encoding="utf-8")
    mod_roto = aislado_syn / "src" / "core" / "barrera_comandos.py"
    mod_roto.parent.mkdir(parents=True)
    mod_roto.write_text("def roto(:\n    pass\n", encoding="utf-8")

    proc_syn = subprocess.run(
        [sys.executable, str(hook_syn)],
        input=payload,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        cwd=aislado_syn,
        check=False,
        timeout=15,
    )
    assert proc_syn.returncode == 0
    resp_syn = json.loads(proc_syn.stdout.strip())
    assert resp_syn["cancel"] is True
    assert "barrera: error interno" in resp_syn["errorMessage"]
    reg_syn = json.loads((aislado_syn / "logs" / "barrera_comandos.jsonl").read_text(encoding="utf-8").strip())
    assert reg_syn["regla"] == "error_interno"
    assert reg_syn["comando"] == "SyntaxError"


def _preparar_salida_aborted(
    tmp_path: Path,
    *,
    tag: str,
    agent_id: str,
    conv_id: str,
    costo: float = 0.00025,
    con_run_result: bool = True,
):
    from src.core.roles_repo import resolver_modelo_rol

    provider, model, _ = resolver_modelo_rol(agent_id)
    panel = tmp_path / "ledger.jsonl"
    salida = tmp_path / f"deleg_{tag}.out.json"
    meta = tmp_path / f"deleg_{tag}.meta.json"
    clave = f"{tag}0000000000000000"
    meta.write_text(
        json.dumps(
            {
                "agent_id": agent_id,
                "provider": provider,
                "model": model,
                "clave": clave,
                "panel": str(panel),
                "pid": 1234,
                "ts": 1.0,
            }
        ),
        encoding="utf-8",
    )
    eventos = [
        {
            "ts": "2026-12-16T03:32:00Z",
            "type": "agent_event",
            "event": {"type": "iteration_start", "iteration": 1, "conversationId": conv_id},
        },
        {
            "ts": "2026-12-16T03:32:05Z",
            "type": "agent_event",
            "event": {"type": "done", "reason": "aborted", "conversationId": conv_id},
        },
    ]
    if con_run_result:
        eventos.append(
            {
                "ts": "2026-12-16T03:32:06Z",
                "type": "run_result",
                "finishReason": "aborted",
                "iterations": 3,
                "usage": {"inputTokens": 1000, "outputTokens": 50, "totalCost": costo},
                "model": {"id": model, "provider": provider},
            }
        )
    salida.write_text("\n".join(json.dumps(e) for e in eventos) + "\n", encoding="utf-8")
    return panel, salida, clave


def test_cierre_detenido_por_barrera_ledger_monitor_buzon(monkeypatch, tmp_path):
    from src.core import buzon_cola, buzon_ordenes, cierre, ledger, monitor

    panel, salida, clave = _preparar_salida_aborted(
        tmp_path,
        tag="bar01",
        agent_id="documentador",
        conv_id="conv_1797_barrera",
        costo=0.00025,
    )
    (tmp_path / "barrera_comandos.jsonl").write_text(
        json.dumps(
            {
                "ts": "2026-12-16T03:32:04-05:00",
                "regla": "reescritura_historia",
                "herramienta": "run_commands",
                "comando": "git push --force origin semana2",
                "workspace": str(tmp_path),
                "taskId": "conv_1797_barrera",
            }
        )
        + "\n",
        encoding="utf-8",
    )

    res_cierre = cierre.cerrar_despacho(salida, returncode=0)
    assert res_cierre["estado"] == "detenido_por_barrera"
    assert res_cierre["verificado"] is False
    assert res_cierre["procedencia"] == "MATCH"
    assert res_cierre["totalCost"] == pytest.approx(0.00025)
    assert res_cierre["barrera"] == {
        "regla": "reescritura_historia",
        "comando": "git push --force origin semana2",
    }

    # Ledger: registra el costo y estado, pero NO cuenta como completado ni bloquea idempotencia
    lineas_ledger = [json.loads(ln) for ln in panel.read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert len(lineas_ledger) == 1
    assert lineas_ledger[0]["estado"] == "detenido_por_barrera"
    assert lineas_ledger[0]["totalCost"] == pytest.approx(0.00025)
    assert lineas_ledger[0]["verificado"] is False
    assert "detenido_por_barrera" not in ledger.ESTADOS_COMPLETADOS
    assert ledger.despacho_reciente(clave, panel) is False

    # Monitor compacto: NO completado + barrera + respuesta clara
    resumen = monitor.monitorizar_compacto(salida, max_espera=0, intervalo=0.01, clave=clave)
    assert resumen["completado"] is False
    assert resumen["estado"] == "detenido_por_barrera"
    assert resumen["cierre"] == "detenido_por_barrera"
    assert resumen["costo_usd"] == pytest.approx(0.00025)
    assert resumen["barrera"] == {
        "regla": "reescritura_historia",
        "comando": "git push --force origin semana2",
    }
    assert (
        resumen["respuesta"]
        == "Bloqueado por la barrera F2 (reescritura_historia). Requiere autorización de Nexo/Jeremy."
    )

    # Buzon: cierra como error (no completado) con mensaje exacto y costo
    monkeypatch.setenv("ECOSISTEMA_DB_BUZON", str(tmp_path / "buzon.db"))
    buzon_cola.encolar(origen="cli", texto="actualiza doc", rol="documentador")
    orden = buzon_cola.tomar_siguiente()
    cerrada = buzon_ordenes._procesar_orden(
        orden,
        despachar=lambda *a, **k: {"pid": 1, "salida": str(salida), "clave": clave},
        monitorear=lambda *a, **k: resumen,
    )
    assert cerrada["estado"] == buzon_cola.ERROR
    assert cerrada["detalle"] == "detenido_por_barrera"
    assert cerrada["costo_usd"] == pytest.approx(0.00025)
    assert (
        cerrada["respuesta"]
        == "Bloqueado por la barrera F2 (reescritura_historia). Requiere autorización de Nexo/Jeremy."
    )


def test_detenido_por_barrera_consulta_genealogia_omite_comando(monkeypatch, tmp_path):
    from src.core import buzon_cola, buzon_ordenes, cierre, monitor

    panel, salida, clave = _preparar_salida_aborted(
        tmp_path,
        tag="genbar",
        agent_id="consulta-genealogia",
        conv_id="conv_gen_99",
        costo=0.0002,
    )
    cmd_sensible = "Remove-Item C:\\Genealogia\\datos_privados.ged"
    (tmp_path / "barrera_comandos.jsonl").write_text(
        json.dumps(
            {
                "ts": "2026-12-16T03:33:00-05:00",
                "regla": "genealogia",
                "herramienta": "run_commands",
                "comando": cmd_sensible,
                "workspace": str(tmp_path),
                "taskId": "conv_gen_99",
            }
        )
        + "\n",
        encoding="utf-8",
    )

    res_cierre = cierre.cerrar_despacho(salida, returncode=0)
    assert res_cierre["estado"] == "detenido_por_barrera"
    assert res_cierre["barrera"] == {"regla": "genealogia"}
    assert "comando" not in res_cierre["barrera"]
    assert "datos_privados.ged" not in json.dumps(res_cierre, ensure_ascii=False)
    assert "datos_privados.ged" not in panel.read_text(encoding="utf-8")

    resumen = monitor.monitorizar_compacto(salida, max_espera=0, intervalo=0.01, clave=clave)
    assert resumen["completado"] is False
    assert resumen["estado"] == "detenido_por_barrera"
    assert "comando" not in resumen["barrera"]
    assert "datos_privados.ged" not in json.dumps(resumen, ensure_ascii=False)

    monkeypatch.setenv("ECOSISTEMA_DB_BUZON", str(tmp_path / "buzon_gen.db"))
    buzon_cola.encolar(origen="cli", texto="consulta genealogia", rol="consulta-genealogia")
    orden = buzon_cola.tomar_siguiente()
    cerrada = buzon_ordenes._procesar_orden(
        orden,
        despachar=lambda *a, **k: {"pid": 2, "salida": str(salida), "clave": clave},
        monitorear=lambda *a, **k: resumen,
    )
    assert cerrada["estado"] == buzon_cola.ERROR
    assert cerrada["detalle"] == "detenido_por_barrera"
    assert cerrada["respuesta"] == "Bloqueado por la barrera F2 (genealogia). Requiere autorización de Nexo/Jeremy."
    assert "datos_privados.ged" not in cerrada["respuesta"]


def test_aborted_sin_barrera_mantiene_comportamiento_actual(tmp_path):
    from src.core import cierre

    # 1) Sin barrera_comandos.jsonl + returncode=0 -> comportamiento previo (completado)
    _, salida1, _ = _preparar_salida_aborted(
        tmp_path,
        tag="sinbar1",
        agent_id="documentador",
        conv_id="conv_sin_barrera",
    )
    c1 = cierre.cerrar_despacho(salida1, returncode=0)
    assert c1["estado"] == "completado"
    assert "barrera" not in c1

    # 2) Con barrera_comandos.jsonl de otro taskId + returncode=None -> fallido (comportamiento previo)
    (tmp_path / "barrera_comandos.jsonl").write_text(
        json.dumps({"regla": "borrado_masivo", "comando": "rm -rf x", "taskId": "conv_otro"}) + "\n",
        encoding="utf-8",
    )
    _, salida2, _ = _preparar_salida_aborted(
        tmp_path,
        tag="sinbar2",
        agent_id="documentador",
        conv_id="conv_distinto",
    )
    c2 = cierre.cerrar_despacho(salida2, returncode=None, gracia=0.0)
    assert c2["estado"] == "fallido"
    assert "barrera" not in c2

    # 3) Solo done.reason == "aborted" (sin run_result) + taskId coincidente -> detenido_por_barrera
    _, salida3, _ = _preparar_salida_aborted(
        tmp_path,
        tag="doneonly",
        agent_id="documentador",
        conv_id="conv_done_only",
        con_run_result=False,
    )
    with (tmp_path / "barrera_comandos.jsonl").open("a", encoding="utf-8") as f:
        f.write(
            json.dumps({"regla": "secretos", "comando": "cat .env", "taskId": "conv_done_only"}) + "\n"
        )
    c3 = cierre.cerrar_despacho(salida3, returncode=0, gracia=0.0)
    assert c3["estado"] == "detenido_por_barrera"
    assert c3["barrera"] == {"regla": "secretos", "comando": "cat .env"}
