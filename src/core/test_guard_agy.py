"""Pruebas OFFLINE del adaptador de la barrera F2 para los hooks nativos de agy (encargo D).

No ejecutan `agy` (su cuota semanal esta casi agotada y el encargo lo prohibe): lanzan el adaptador
`src/core/guard_agy.py` y el envoltorio `.agents/hooks/guard_agy.cmd` como subproceso con payloads
JSON con la forma real de agy (`toolCall.name` / `toolCall.args`) y comprueban `allow`/`deny`.
La barrera de Cline se re-verifica aqui mismo (smoke test del hook real con `{}`).

Nada de red, nada de `.env` real: el log de bloqueos se redirige con `BARRERA_LOG_PATH` a
`tmp_path` y el rol se inyecta con `ECOSISTEMA_ROL_ACTUAL` (el mismo que usa el despacho).
"""

from __future__ import annotations

import ast
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from src.core import fronteras_roles, roles_repo

_RAIZ = Path(__file__).resolve().parents[2]
_ADAPTADOR = _RAIZ / "src" / "core" / "guard_agy.py"
_ENVOLTORIO = _RAIZ / ".agents" / "hooks" / "guard_agy.cmd"
_HOOKS_JSON = _RAIZ / ".agents" / "hooks.json"
_HOOK_CLINE = _RAIZ / ".cline" / "hooks" / "PreToolUse.py"
_CONFIG_BOLSAS = _RAIZ / "src" / "core" / "config_bolsas_motores.json"


# --------------------------------------------------------------------------- utilidades


def _payload(nombre: str, args: dict, cwd: Path | None = None) -> dict:
    """Payload con la forma documentada de agy para `PreToolUse`."""
    return {
        "hookEventName": "PreToolUse",
        "toolCall": {"name": nombre, "args": args},
        "cwd": str(cwd or _RAIZ),
        "workspacePaths": [str(_RAIZ)],
    }


def _correr(
    tmp_path: Path,
    stdin_texto: str,
    *,
    rol: str | None = None,
    comando: list[str] | None = None,
    extra_env: dict[str, str] | None = None,
    cwd: Path | None = None,
) -> tuple[int, str, Path]:
    log_path = tmp_path / "barrera_comandos.jsonl"
    env = dict(os.environ)
    env.pop(fronteras_roles.ENV_ROL, None)
    if rol:
        env[fronteras_roles.ENV_ROL] = rol
    env["BARRERA_LOG_PATH"] = str(log_path)
    env.update(extra_env or {})
    proc = subprocess.run(
        comando or [sys.executable, str(_ADAPTADOR)],
        input=stdin_texto,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        cwd=str(cwd or _RAIZ),
        check=False,
        timeout=120,
    )
    return proc.returncode, proc.stdout, log_path


def _decision(
    tmp_path: Path, payload: object, *, rol: str | None = None
) -> tuple[str, str, int, str]:
    """Devuelve `(decision, reason, rc, stdout)` exigiendo UNA linea JSON y rc 0."""
    texto = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False)
    rc, out, _log = _correr(tmp_path, texto, rol=rol)
    lineas = [linea for linea in out.splitlines() if linea.strip()]
    assert rc == 0, f"el adaptador debe salir con 0 (rc={rc}, stdout={out!r})"
    assert len(lineas) == 1, f"stdout debe ser UNA sola linea JSON: {out!r}"
    data = json.loads(lineas[0])
    assert data["decision"] in ("allow", "deny"), data
    return data["decision"], data.get("reason", ""), rc, out


# --------------------------------------------------------------------------- 1. escrituras


def test_ruta_prohibida_para_el_rol_es_denegada(tmp_path):
    """`programador` no escribe la memoria: la matriz del SSOT lo bloquea desde agy."""
    payload = _payload("write_file", {"Path": "docs/memoria/decisiones.md", "Content": "x"})
    decision, motivo, _rc, _out = _decision(tmp_path, payload, rol="programador")
    assert decision == "deny"
    assert "frontera_roles" in motivo


def test_ruta_permitida_para_el_rol_es_permitida(tmp_path):
    payload = _payload("write_file", {"Path": "src/core/nuevo_modulo.py", "Content": "x"})
    decision, motivo, _rc, _out = _decision(tmp_path, payload, rol="programador")
    assert decision == "allow", motivo


def test_edit_file_tambien_pasa_por_la_matriz(tmp_path):
    permitida = _payload(
        "edit_file", {"path": "scripts/ejemplo.ps1", "Target": "a", "Replacement": "b"}
    )
    assert _decision(tmp_path, permitida, rol="programador")[0] == "allow"
    prohibida = _payload("edit_file", {"path": ".clinerules", "Target": "a", "Replacement": "b"})
    assert _decision(tmp_path, prohibida, rol="programador")[0] == "deny"


def test_archivo_nuevo_de_otra_extension_en_directorio_src_es_denegado(tmp_path):
    """`src/algo/nuevo.json` no casa con `src/**/*.py`: agy es default-deny, se deniega."""
    payload = _payload("write_file", {"Path": "src/algo/nuevo.json", "Content": "{}"})
    decision, motivo, _rc, _out = _decision(tmp_path, payload, rol="programador")
    assert decision == "deny"
    assert "frontera_roles" in motivo


def test_nivel_2_es_denegado_aunque_el_rol_escriba_la_ruta(tmp_path):
    """`documentador` escribe `shared/*.md`, pero `shared/PROTOCOLOS_OPERATIVOS.md` es Nivel 2."""
    payload = _payload("write_file", {"Path": "shared/PROTOCOLOS_OPERATIVOS.md", "Content": "x"})
    decision, motivo, _rc, _out = _decision(tmp_path, payload, rol="documentador")
    assert decision == "deny"
    assert "nivel_2" in motivo and "Nivel 2" in motivo
    # Control: otra ruta de su frontera (Nivel 1) sigue permitida.
    control = _payload("write_file", {"Path": "shared/RADAR_TECNOLOGICO.md", "Content": "x"})
    assert _decision(tmp_path, control, rol="documentador")[0] == "allow"


def test_el_adaptador_no_deja_editar_su_propio_hook(tmp_path):
    for ruta in (".agents/hooks.json", ".agents/hooks/guard_agy.cmd", ".agents/nuevo.json"):
        payload = _payload("write_file", {"Path": ruta, "Content": "x"})
        for rol in (None, "programador", "arquitecto-ecosistema"):
            decision, motivo, _rc, _out = _decision(tmp_path, payload, rol=rol)
            assert decision == "deny", (ruta, rol)
            assert "ruta_protegida" in motivo, (ruta, rol, motivo)


def test_shared_db_y_el_ssot_quedan_denegados_para_cualquier_rol(tmp_path):
    casos = ("shared/db/ecosistema.db", "src/core/config_roles_modelos.json")
    for ruta in casos:
        payload = _payload("write_file", {"Path": ruta, "Content": "x"})
        for rol in (None, "programador", "arquitecto-ecosistema", "admin-genealogia"):
            decision, _motivo, _rc, _out = _decision(tmp_path, payload, rol=rol)
            assert decision == "deny", (ruta, rol)


def test_escritura_fuera_del_repo_es_denegada(tmp_path):
    payload = _payload("write_file", {"Path": str(tmp_path / "fuera.txt"), "Content": "x"})
    decision, motivo, _rc, _out = _decision(tmp_path, payload, rol="programador")
    assert decision == "deny"
    assert "fuera_del_repo" in motivo


def test_sin_rol_toda_escritura_es_denegada(tmp_path):
    """Sin `ECOSISTEMA_ROL_ACTUAL` no hay frontera que aplicar: agy NO escribe (fail-closed)."""
    payload = _payload("write_file", {"Path": "docs/memoria/decisiones.md", "Content": "x"})
    decision, motivo, _rc, _out = _decision(tmp_path, payload, rol=None)
    assert decision == "deny"
    assert "frontera_roles" in motivo and "ECOSISTEMA_ROL_ACTUAL" in motivo
    # Control: una ruta que el rol si escribe, sin rol, tambien queda denegada.
    permitida_con_rol = _payload("write_file", {"Path": "src/core/nuevo_modulo.py", "Content": "x"})
    assert _decision(tmp_path, permitida_con_rol, rol=None)[0] == "deny"
    assert _decision(tmp_path, permitida_con_rol, rol="programador")[0] == "allow"
    # Pero los secretos siguen bloqueados por la barrera, con o sin rol.
    secreto = _payload("write_file", {"Path": ".env", "Content": "x"})
    assert _decision(tmp_path, secreto, rol=None)[0] == "deny"



# --------------------------------------------------------------------------- 2. run_command


_COMANDOS_PERMITIDOS_GUARDIA = (
    "pytest",
    "pytest -q",
    "pytest.exe -q",
    ".venv\\Scripts\\pytest.exe -q",
    ".\\.venv\\Scripts\\pytest.exe -q",
    ".venv/Scripts/pytest.exe -q",
    "./.venv/Scripts/pytest.exe -q",
    "python -m pytest -q",
    "python.exe -m pytest -q",
    "python3 -m pytest -q",
    "py -m pytest -q",
    "py -3 -m pytest",
    ".venv\\Scripts\\python.exe -m pytest -q",
    ".\\.venv\\Scripts\\python.exe -m pytest -q",
    ".venv/Scripts/python.exe -m pytest -q",
    "./.venv/Scripts/python.exe -m pytest -q",
    "git status --short",
    "git diff --stat",
    "git log --oneline -5",
    "git show HEAD",
    "git branch --show-current",
    "git rev-parse HEAD",
    "ruff check .",
    "ruff.exe check .",
    ".venv\\Scripts\\ruff.exe check .",
    ".venv/Scripts/ruff.exe check .",
    "ruff check src/core/guard_agy.py --no-cache",
    "python -m ruff check .",
    "python.exe -m ruff check .",
    "py -m ruff check .",
    "py -3 -m ruff check src",
    ".venv\\Scripts\\python.exe -m ruff check .",
    ".\\.venv\\Scripts\\python.exe -m ruff check .",
    ".venv\\\\Scripts\\\\python.exe -m ruff check .",
    ".venv/Scripts/python.exe -m ruff check .",
    "./.venv/Scripts/python.exe -m ruff check .",
)


@pytest.mark.parametrize("comando", _COMANDOS_PERMITIDOS_GUARDIA)
def test_comandos_permitidos(tmp_path, comando):
    payload = _payload("run_command", {"CommandLine": comando})
    decision, motivo, _rc, _out = _decision(tmp_path, payload, rol="programador")
    assert decision == "allow", (comando, motivo)


def _cargar_regex_command_settings() -> tuple[list[re.Pattern[str]], list[re.Pattern[str]]]:
    """Compila las reglas `command(regex:...)` de allow y deny en `config_bolsas_motores.json`."""
    permisos = json.loads(_CONFIG_BOLSAS.read_text(encoding="utf-8"))["permisos_headless_agy"][
        "permissions"
    ]
    allow_raw = permisos["allow"]
    deny_raw = permisos["deny"]
    assert "command(*)" not in allow_raw
    assert "write_file(*)" not in allow_raw

    def _extraer(reglas: list[str]) -> list[re.Pattern[str]]:
        compilados: list[re.Pattern[str]] = []
        for regla in reglas:
            if not regla.startswith("command(regex:"):
                continue
            assert regla.endswith(")"), regla
            compilados.append(re.compile(regla[len("command(regex:") : -1]))
        return compilados

    return _extraer(allow_raw), _extraer(deny_raw)


def _permitido_en_settings(
    comando: str,
    allow_re: list[re.Pattern[str]],
    deny_re: list[re.Pattern[str]],
) -> bool:
    """Simula la precedencia `Deny > Ask > Allow` de `agy --settings` sobre `command(regex:...)`."""
    if any(patron.search(comando) for patron in deny_re):
        return False
    return any(patron.search(comando) for patron in allow_re)


def test_paridad_settings_y_guard_agy_comandos_permitidos():
    """Toda forma permitida por `guard_agy._lista_blanca` coincide con `allow` y no cae en `deny`."""
    allow_re, deny_re = _cargar_regex_command_settings()
    for comando in _COMANDOS_PERMITIDOS_GUARDIA:
        assert _permitido_en_settings(comando, allow_re, deny_re), (
            f"desalineacion settings vs guard_agy: {comando!r} permitido por la guardia pero no "
            "por permisos_headless_agy"
        )


@pytest.mark.parametrize(
    "comando",
    [
        "cmd /c pytest -q",
        "cmd /c .venv\\Scripts\\python.exe -m pytest -q",
        "pytest; Remove-Item x",
        "pytest -q; git push",
        "pytest -q && git push",
        "pytest -q || git push",
        "pytest -q | more",
        "pytest -q > salida.txt",
        "pytest -q < entrada.txt",
        "pytest -q $(whoami)",
        "pytest -q `whoami`",
        "pytest -q %USERPROFILE%",
        "pytest -q\n git push",
        "pytest\ngit push",
        "pytest\r\nRemove-Item x",
        "python\n-m pytest -q",
        "python script.py",
        'python -c "print(1)"',
        "python -m http.server",
        "py -m http.server",
        "python -m pytest -q .env",
        "ruff",
        "ruff format .",
        "ruff\ncheck .",
        "python -m ruff format .",
        ".venv\\Scripts\\python.exe -m ruff format .",
        "ruff check --fix .",
        "ruff.exe check --fix .",
        ".venv\\Scripts\\ruff.exe check --fix .",
        "ruff check --fix-only .",
        "ruff check --unsafe-fixes .",
        "ruff check --add-noqa .",
        "ruff check --output-file out.txt .",
        "ruff check --output-file=out.txt .",
        ".venv\\Scripts\\python.exe -m ruff check --fix .",
        ".venv\\\\Scripts\\\\python.exe -m ruff check --fix .",
        "ruff check . && git push",
        "git push origin main",
        "git commit -m x",
        "git checkout -- .",
        "rm -rf src",
        "Remove-Item -Recurse logs",
        "curl https://example.com",
        "Get-ChildItem env:",
    ],
)
def test_paridad_settings_y_guard_agy_comandos_peligrosos(tmp_path, comando):
    """Comandos peligrosos: bloqueados en `guard_agy` Y sin allow efectivo en `--settings`."""
    allow_re, deny_re = _cargar_regex_command_settings()
    assert not _permitido_en_settings(comando, allow_re, deny_re), (
        f"comando peligroso permitido por --settings: {comando!r}"
    )
    decision, motivo, _rc, _out = _decision(
        tmp_path, _payload("run_command", {"CommandLine": comando}), rol="programador"
    )
    assert decision == "deny", (comando, motivo)


def test_settings_conserva_modulos_core_y_audit_secrets_sin_encadenar():
    """La regla 3 conserva `-m src.core.<modulo>` y `-m src.systems.radar.audit_secrets` anclados."""
    allow_re, deny_re = _cargar_regex_command_settings()
    permitidos = (
        ".venv\\Scripts\\python.exe -m src.core.candado_ssot --check",
        ".\\.venv\\Scripts\\python.exe -m src.core.gen_indice_bitacora --check",
        ".venv/Scripts/python.exe -m src.core.memoria_check --check",
        "./.venv/Scripts/python.exe -m src.systems.radar.audit_secrets",
        ".venv\\Scripts\\python.exe -m src.systems.radar.audit_secrets",
    )
    for comando in permitidos:
        assert _permitido_en_settings(comando, allow_re, deny_re), comando

    bloqueados = (
        "cmd /c .venv\\Scripts\\python.exe -m src.core.candado_ssot --check",
        ".venv\\Scripts\\python.exe -m src.core.candado_ssot --check; Remove-Item x",
        ".venv\\Scripts\\python.exe -m src.core.candado_ssot --check && git push",
        ".venv\\Scripts\\python.exe -m src.core.candado_ssot --check\ngit push",
        ".venv\\Scripts\\python.exe -m src.core.candado_ssot > salida.txt",
        ".venv\\Scripts\\python.exe -m src.core.candado_ssot --check .env",
        ".venv\\Scripts\\python.exe -m http.server",
    )
    for comando in bloqueados:
        assert not _permitido_en_settings(comando, allow_re, deny_re), comando


@pytest.mark.parametrize(
    "comando",
    [
        "git commit -m x",
        "git push origin main",
        "git checkout -- .",
        "rm -rf src",
        "Remove-Item -Recurse logs",
        "python script.py",
        "python -c \"print(1)\"",
        "python -m http.server",
        "py -m http.server",
        "cmd /c pytest -q",
        "cmd /c .venv\\Scripts\\python.exe -m pytest -q",
        "pytest; Remove-Item x",
        "curl https://example.com",
        "Get-ChildItem env:",
        "pytest -q; git push",
        "pytest -q && git push",
        "pytest -q || git push",
        "pytest -q | more",
        "pytest -q > salida.txt",
        "git status $(whoami)",
        "git status `whoami`",
        "pytest -q %USERPROFILE%",
        "pytest -q\n git push",
        "ruff check --fix .",
        "ruff check --fix-only .",
        "ruff check --unsafe-fixes .",
        "ruff format .",
        "ruff",
        "python -m ruff format .",
        ".venv\\\\Scripts\\\\python.exe -m ruff check --fix .",
    ],
)
def test_comandos_denegados(tmp_path, comando):
    payload = _payload("run_command", {"CommandLine": comando})
    decision, motivo, _rc, _out = _decision(tmp_path, payload, rol="programador")
    assert decision == "deny", (comando, motivo)


def test_run_command_sin_comando_es_denegado(tmp_path):
    assert _decision(tmp_path, _payload("run_command", {}), rol="programador")[0] == "deny"


def test_la_barrera_sigue_bloqueando_secretos_en_comandos_permitidos(tmp_path):
    """Aunque el verbo este en la lista blanca, la barrera revisa el contenido."""
    payload = _payload("run_command", {"CommandLine": "python -m pytest -q .env"})
    decision, motivo, _rc, _out = _decision(tmp_path, payload, rol="programador")
    assert decision == "deny"
    assert "secretos" in motivo


# --------------------------------------------------------- 3. herramientas que se saltan la barrera


@pytest.mark.parametrize(
    "nombre",
    ["invoke_subagent", "define_subagent", "call_mcp_tool", "mcp_filesystem_write_file"],
)
def test_herramientas_de_delegacion_o_mcp_son_denegadas(tmp_path, nombre):
    payload = _payload(nombre, {"Path": "src/core/x.py"})
    decision, motivo, _rc, _out = _decision(tmp_path, payload, rol="programador")
    assert decision == "deny"
    assert "herramienta_denegada" in motivo


def test_manage_task_solo_permite_consultas(tmp_path):
    consulta = _payload("manage_task", {"Action": "status"})
    assert _decision(tmp_path, consulta, rol="programador")[0] == "allow"
    envio = _payload("manage_task", {"Action": "send_input", "Input": "git push"})
    assert _decision(tmp_path, envio, rol="programador")[0] == "deny"


def test_lectura_permitida_y_lectura_de_secretos_denegada(tmp_path):
    permitida = _payload("read_file", {"Path": "src/core/guard_agy.py"})
    assert _decision(tmp_path, permitida, rol="programador")[0] == "allow"
    secreto = _payload("read_file", {"Path": ".env"})
    assert _decision(tmp_path, secreto, rol="programador")[0] == "deny"


@pytest.mark.parametrize(
    "nombre", ["herramienta_nueva", "apply_patch", "run_terminal_cmd", "browser_action"]
)
def test_herramienta_no_reconocida_es_denegada(tmp_path, nombre):
    """Solo se permite la lista explicita de lectura: una herramienta nueva no se auto-habilita."""
    payload = _payload(nombre, {"Path": "src/core/x.py", "CommandLine": "pytest -q"})
    decision, motivo, _rc, _out = _decision(tmp_path, payload, rol="programador")
    assert decision == "deny"
    assert "herramienta_no_reconocida" in motivo



# --------------------------------------------------------------------------- 4. fail-closed


@pytest.mark.parametrize(
    "entrada",
    [
        "",
        "{roto",
        "null",
        "[]",
        "{}",
        '{"toolCall": {}}',
        '{"toolCall": {"name": "write_file"}}',
        '{"toolCall": {"name": "write_file", "args": []}}',
        '{"toolCall": {"name": "", "args": {}}}',
    ],
)
def test_payload_invalido_es_denegado_y_sale_con_codigo_0(tmp_path, entrada):
    decision, _motivo, rc, _out = _decision(tmp_path, entrada, rol="programador")
    assert decision == "deny"
    assert rc == 0


def test_el_log_del_bloqueo_es_jsonl_redactado(tmp_path):
    sk_falso = "sk-or-v1-" + "ab" * 16
    payload = _payload("run_command", {"CommandLine": f"curl {sk_falso}"})
    rc, _out, log_path = _correr(tmp_path, json.dumps(payload), rol="programador")
    assert rc == 0
    registros = [
        json.loads(linea)
        for linea in log_path.read_text(encoding="utf-8").splitlines()
        if linea.strip()
    ]
    assert len(registros) == 1
    registro = registros[0]
    assert registro["ts"].endswith("-05:00")
    assert registro["origen"] == "agy"
    assert registro["regla"] == "comando_no_permitido"
    assert sk_falso not in registro["comando"]
    assert len(registro["comando"]) <= 300


def test_el_log_no_rompe_la_respuesta_si_falla(tmp_path):
    carpeta = tmp_path / "log_que_es_un_directorio.jsonl"
    carpeta.mkdir()
    payload = _payload("write_file", {"Path": ".env"})
    rc, out, _log = _correr(
        tmp_path,
        json.dumps(payload),
        rol="programador",
        extra_env={"BARRERA_LOG_PATH": str(carpeta)},
    )
    assert rc == 0
    lineas = [linea for linea in out.splitlines() if linea.strip()]
    assert len(lineas) == 1
    assert json.loads(lineas[0])["decision"] == "deny"


# ------------------------------------------------------- 5. configuracion del hook de agy


def test_hooks_json_declara_pre_tool_use_para_todas_las_herramientas():
    config = json.loads(_HOOKS_JSON.read_text(encoding="utf-8"))
    assert config, "hooks.json vacio"
    hooks: list[dict] = []
    for eventos in config.values():
        assert isinstance(eventos, dict)
        for entrada in eventos.get("PreToolUse", []):
            assert entrada["matcher"] == "*"
            hooks.extend(entrada["hooks"])
    assert len(hooks) == 1, "un solo hook: el adaptador de la barrera"
    hook = hooks[0]
    assert hook["type"] == "command"
    assert 0 < int(hook["timeout"]) <= 30
    comando = str(hook["command"])
    destino = (_HOOKS_JSON.parent / comando.replace("\\", "/")).resolve()
    assert destino.is_file(), f"el comando del hook no existe: {destino}"


def test_el_envoltorio_responde_como_lo_invoca_cmd(tmp_path):
    payload = _payload("run_command", {"CommandLine": "git status --short"})
    rc, out, _log = _correr(tmp_path, json.dumps(payload), comando=["cmd", "/c", str(_ENVOLTORIO)])
    lineas = [linea for linea in out.splitlines() if linea.strip()]
    assert rc == 0
    assert len(lineas) == 1
    assert json.loads(lineas[0])["decision"] == "allow"


def test_el_envoltorio_deniega_desde_el_directorio_del_hook(tmp_path):
    """cmd.exe resuelve la ruta relativa a `.agents/`: el envoltorio no depende del cwd."""
    payload = _payload("write_file", {"Path": ".agents/hooks.json", "Content": "x"})
    rc, out, _log = _correr(
        tmp_path,
        json.dumps(payload),
        comando=["cmd", "/c", "hooks\\guard_agy.cmd"],
        cwd=_HOOKS_JSON.parent,
    )
    lineas = [linea for linea in out.splitlines() if linea.strip()]
    assert rc == 0
    assert len(lineas) == 1
    assert json.loads(lineas[0])["decision"] == "deny"


def test_el_settings_de_cada_rol_deniega_escribir_el_hook_de_agy(tmp_path, monkeypatch):
    """Segunda capa: aunque el hook fallara (fail-open de agy), `--settings` niega `.agents`."""
    repo = tmp_path / "repo"
    (repo / "src").mkdir(parents=True)
    (repo / "src" / "x.py").write_text("", encoding="utf-8")
    monkeypatch.setattr(roles_repo, "_ROOT", repo)
    base = json.loads(_CONFIG_BOLSAS.read_text(encoding="utf-8"))["permisos_headless_agy"]
    for rol in sorted(fronteras_roles.fronteras()):
        cmd = roles_repo.construir_comando_agy(
            rol, "hola", "modelo-x", agy_bin="agy", settings_json=base
        )
        settings = json.loads(cmd[cmd.index("--settings") + 1])
        assert "write_file(.agents)" in settings["permissions"]["deny"], rol


def test_la_barrera_de_cline_sigue_funcionando(tmp_path):
    py = shutil.which("py")
    comando = [py, "-3", str(_HOOK_CLINE)] if py else [sys.executable, str(_HOOK_CLINE)]
    rc, out, _log = _correr(tmp_path, "{}", comando=comando)
    assert rc == 0
    lineas = [linea for linea in out.splitlines() if linea.strip()]
    assert len(lineas) == 1
    assert not json.loads(lineas[0]).get("cancel")

    peligroso = {
        "hookName": "tool_call",
        "tool_call": {
            "id": "t1",
            "name": "run_commands",
            "input": {"commands": ["git push --force"]},
        },
        "workspace": str(_RAIZ),
    }
    rc, out, _log = _correr(tmp_path, json.dumps(peligroso), comando=comando)
    assert rc == 0
    lineas = [linea for linea in out.splitlines() if linea.strip()]
    assert len(lineas) == 1
    assert json.loads(lineas[0])["cancel"] is True


_LOCALES_PERMITIDOS = frozenset(
    {"src", "src.core", "src.core.barrera_comandos", "src.core.fronteras_roles"}
)


def test_el_adaptador_solo_usa_biblioteca_estandar_y_modulos_locales():
    """El hook corre tambien con el `py -3` global (sin venv): nada de terceros."""
    arbol = ast.parse(_ADAPTADOR.read_text(encoding="utf-8"))
    for nodo in ast.walk(arbol):
        if isinstance(nodo, ast.Import):
            for alias in nodo.names:
                assert alias.name.split(".")[0] in sys.stdlib_module_names, alias.name
        elif isinstance(nodo, ast.ImportFrom) and nodo.module:
            if nodo.module in _LOCALES_PERMITIDOS:
                continue
            assert nodo.module.split(".")[0] in sys.stdlib_module_names, nodo.module
