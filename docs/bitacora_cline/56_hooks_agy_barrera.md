---
tipo: bitacora
estado: vigente
fecha: 2026-12-31
tema: agy pasa por la barrera F2 mediante sus hooks nativos
resumen: agy pasa por la barrera F2 via .agents/hooks.json y un adaptador que reutiliza la barrera de Cline, con default-deny por rol, Nivel 2 cerrado, lista blanca de comandos y fail-closed.
---

# agy pasa por la barrera F2 mediante sus hooks nativos

- **Nivel:** 1 (autónomo). **Dueño:** `programador`. **Fecha:** 31-dic-2026 (America/Lima, UTC-5).
- **Rama:** `PER0`. Sin push y sin merge (la publicación de la rama la hace la raíz).
- **Encargo:** `logs/aula_tareas/d_hooks_agy.md` (tarea D). No se ejecutó `agy` ni
  `scripts/revisar_con_agy.ps1` (lo prohíbe el encargo: cuota semanal casi agotada); la verificación
  con agy la hace la raíz. No se despachó a otros roles. No se borró ningún archivo.

## Problema

`agy` no pasa por el hook `PreToolUse` de Cline: hasta hoy su única barrera era `--settings`, y un
hook de workspace mal configurado hace **FAIL OPEN** (binario ausente, código distinto de 0,
timeout, JSON inválido o `decision` desconocida). El hook nativo se configura en `.agents/hooks.json`
(los de `settings.json` de agy no se cargan), se ejecuta con `cmd.exe` y sus rutas relativas se
resuelven contra el directorio que contiene `hooks.json` (`.agents/`).

## Diseño

1. **`.agents/hooks.json`**: un `PreToolUse` con `matcher: "*"` (todas las herramientas) que ejecuta
   `hooks\guard_agy.cmd` con `timeout: 15`. Es el único hook: una sola barrera, sin reglas duplicadas.
2. **`.agents/hooks/guard_agy.cmd`** (envoltorio de 12 líneas): usa `%~dp0` (directorio del propio
   archivo), así que **no depende del cwd** que imponga `cmd.exe`; llama a
   `<repo>\.venv\Scripts\python.exe <repo>\src\core\guard_agy.py` y, si el `.venv` no existe, cae a
   `py -3` (el adaptador es stdlib pura). Verificado desde la raíz y desde `.agents/`.
3. **`src/core/guard_agy.py`** (adaptador, stdlib pura, importa la barrera en perezoso):
   - Traduce el payload de agy (`toolCall.name` / `toolCall.args`, con claves en PascalCase o
     minúsculas) al payload de Cline y llama a `barrera_comandos.evaluar(...)` con la misma raíz y el
     mismo `GENEALOGIA_ROOT` que el hook de Cline. **No duplica la matriz**: la lee en solo lectura de
     `fronteras_roles` (SSOT intacto) y reutiliza `ECOSISTEMA_ROL_ACTUAL`.
   - Mapeo: `write_file`/`write_to_file` → `editor` con `command="create"`;
     `edit_file`/`replace_file_content`/`multi_replace_file_content` → `editor` con
     `command="str_replace"`; `run_command` → `execute_command`; lecturas → `read_file`.
   - Traduce la respuesta: `cancel: true` → `{"decision":"deny","reason":...}`; permitido →
     `{"decision":"allow"}`. Una sola línea en stdout, siempre `rc 0`.

## Cómo se resolvió el Nivel 2

Se buscó un mecanismo existente de **aprobación registrada** de Nivel 2 y **no existe**:
`fronteras_roles.evaluar_escritura` no mira `nivel_2_en`, y el despacho headless de agy ya lo deniega
vía `--settings` (`politica_escritura_agy.politica_write_file`). Por tanto, siguiendo el encargo, el
adaptador **deniega** toda escritura que caiga en el `nivel_2_en` del rol, con el motivo explícito
(`nivel_2`, ADR-011) y la razón operativa: el despacho headless no es supervisado. Caso probado:
`documentador` + `shared/PROTOCOLOS_OPERATIVOS.md` → `deny`; `documentador` +
`shared/RADAR_TECNOLOGICO.md` (Nivel 1) → `allow`. `agy` no queda más abierto que hoy.

## Fail-closed y default-deny

- **Dentro del adaptador** (lo que agy no da): cualquier excepción, payload inválido, herramienta de
  escritura sin ruta, args no-objeto o **import fallido** → `rc 0` + `{"decision":"deny",...}`. Nunca
  se imprime nada más en stdout. Se registra el bloqueo en `logs/barrera_comandos.jsonl` (mismo
  formato que el hook de Cline + `origen: "agy"`), con el comando **redactado**; si el log falla, la
  respuesta no se rompe.
- **Default-deny de escritura con rol**: `evaluar_escritura` de `fronteras_roles` **no** bloquea una
  ruta que no es de nadie; en agy headless se exige que la ruta esté **dentro** de `escribe_en` del
  rol (misma semántica que el default-deny de `--settings`). Así un archivo **nuevo**
  `src/algo/nuevo.json` (no casa con `src/**/*.py`) queda **denegado**. Sin rol no se inventa
  frontera: se comporta igual que la barrera de Cline.
- **Denegaciones independientes del rol**: `.agents/**` (agy no edita su propio hook),
  `shared/db/**`, `.env*` (incluido `.env.example`), `src/core/config_roles_modelos.json`, `.git/**`
  y cualquier ruta **fuera del repo**.
- **`run_command` con lista blanca**: `pytest`, `<python|python3|py> [-3] -m pytest`,
  `.venv\Scripts\python.exe -m pytest` y `git` de solo lectura (`status`, `diff`, `log`, `show`,
  `rev-parse`, `branch --show-current`). Se deniega todo lo demás y **cualquier** cadena con
  `; & | > <` (encadenado/redirección), backtick, `$(`, salto de línea, `%`, `^`, `!`, y cualquier
  token que nombre un `.env*`. Después pasa por la barrera general (secretos, genealogía, git
  destructivo).
- **Herramientas que se saltarían la barrera**: `invoke_subagent`, `define_subagent`,
  `call_mcp_tool` y `mcp_*` denegadas; `manage_task` solo con acción de consulta
  (`list/status/get/read/wait/output/info`), nunca `send_input`.
- **Segunda capa (item 6)**: `roles_repo.reglas_write_file_protegidas()` agrega la denegación literal
  `write_file(.agents)` junto a `.env`, SSOT y `shared/db`, para **todos** los roles del SSOT (sin
  tocar el SSOT ni sus datos de fronteras).

## Limitación declarada (no resoluble desde el adaptador)

Los hooks de workspace de agy hacen **fail open**: si el proceso no arranca (sin `.venv` y sin `py`),
el `timeout` de 15 s se agota o agy no puede parsear la salida, la llamada **continúa**. Mitigación en
dos capas: (1) el envoltorio cae a `py -3`, (2) el `--settings` del rol deniega `write_file(.agents)`
y las rutas literales de la matriz. El riesgo residual es un timeout con un arranque de Python muy
lento: 15 s es ~50× el tiempo medido del adaptador (≈0,2 s por llamada).

## Archivos tocados

| Archivo | Cambio |
| :--- | :--- |
| `.agents/hooks.json` | **nuevo**: `PreToolUse` con `matcher: "*"` → `hooks\guard_agy.cmd`, `timeout: 15`. |
| `.agents/hooks/guard_agy.cmd` | **nuevo**: envoltorio independiente del cwd (`%~dp0`) con caída a `py -3`. |
| `src/core/guard_agy.py` | **nuevo**: adaptador agy → `barrera_comandos.evaluar` + capas propias (560 líneas). |
| `src/core/test_guard_agy.py` | **nuevo**: 62 pruebas offline por subproceso (sin agy). |
| `src/core/roles_repo.py` | `reglas_write_file_protegidas()` agrega `write_file(.agents)` (segunda capa). |
| `docs/bitacora_cline/56_hooks_agy_barrera.md` | **nuevo**: esta bitácora. |
| `docs/bitacora_cline/INDICE.md` | regenerado con `python -m src.core.gen_indice_bitacora` (67 bitácoras). |

No se tocó el SSOT `src/core/config_roles_modelos.json` ni su sello, ni `shared/db/**`, ni
`SKILL.md`, ni `.clinerules`, ni `.cline/**`, ni `docs/memoria/**`, ni `BACKLOG.md`. Tampoco se editó
`src/core/barrera_comandos.py` (el encargo lo prohíbe; no hizo falta).

## Pruebas

- **Línea base** (`pytest -q --ignore=src/core/test_guard_agy.py`): `1751 passed, 1 skipped,
  1 failed` — el único fallo era `test_gen_indice_bitacora.py::test_indice_real_del_repo_al_dia`
  porque la bitácora 56 aún no estaba en `INDICE.md`; se regeneró el índice y el `--check` pasó.
- **Después** (`pytest -q`): **1814 passed, 1 skipped, 0 fallos** (157 s). Repetido al cerrar, ya con
  la bitácora y el `INDICE.md` regenerado: **1814 passed, 1 skipped** (152 s).
- **Nuevas**: `src/core/test_guard_agy.py` → **62 pruebas, todas en verde** (20 s). Cubren: ruta
  prohibida/permitida por rol, archivo nuevo de otra extensión en `src/**` denegado, Nivel 2 denegado
  + control Nivel 1, `.agents/**` denegado con y sin rol, `shared/db`/SSOT denegados en 4 roles,
  escritura fuera del repo, `{}`/JSON roto/args inválidos → `deny` con `rc 0`, 10 comandos permitidos
  y 18 denegados (incluye `;`, `&&`, `||`, `|`, `>`, `$(`, backtick, `%`, salto de línea), secretos en
  comando permitido, `manage_task`/MCP/delegación, log JSONL redactado, log que falla sin romper la
  respuesta, forma de `hooks.json`, el envoltorio ejecutado con `cmd.exe` desde la raíz y desde
  `.agents/`, `write_file(.agents)` en el `--settings` de **todos** los roles, la barrera de Cline
  (`'{}' | py -3 .cline/hooks/PreToolUse.py`) y que el adaptador solo importa stdlib.
- **Gates**: `ruff check .` → `All checks passed!`; `audit_secrets` → `No se encontraron secretos
  evidentes` (rc 0); `candado_ssot --check` → rc 0; `gen_indice_docs --check` → OK;
  `gen_indice_bitacora --check` → OK (67 bitácoras).
- **Revisión con agy**: **no ejecutada** por instrucción explícita del encargo (cuota semanal casi
  agotada; la hace la raíz). Sin `agy`, la verificación es la suite offline de arriba.
- **Rondas de corrección usadas**: 1 (dos hallazgos de `ruff`: `ISC004` y `PERF102`; y el test del
  propio archivo, que exigía `src.core` entre los módulos locales permitidos).

## Pendientes / propuestas

1. **Herramientas nuevas de agy**: una herramienta que no esté clasificada (ni escritura, ni comando,
   ni lectura, ni delegación) se **permite** (`evaluar_llamada` no inventa reglas), que es lo que pide
   el encargo para las de solo lectura. Si agy añade una herramienta de escritura con otro nombre, hay
   que clasificarla: la lista está en `_HERRAMIENTAS_ESCRITURA` de `src/core/guard_agy.py`.
2. **500 líneas por módulo**: `guard_agy.py` tiene 560. La doctrina de 500 líneas
   (`test_delegacion.test_ningun_modulo_del_despacho_supera_500_lineas`) solo cubre los módulos del
   árbol de despacho, y este no lo es; si `arquitecto-ecosistema` extiende la doctrina, el reparto
   natural es mover la lista blanca de comandos a `src/core/guard_agy_comandos.py`.
3. **`barrera_comandos.py`** (no se editó, por instrucción): su `_evaluar_frontera_rol` es permisiva
   con las rutas "que no son de nadie" y **no** mira `nivel_2_en`. Endurecerlo ahí (default-deny y
   Nivel 2) afectaría también a Cline, que sí es interactivo; propuesta para `arquitecto-ecosistema`:
   decidir si el Nivel 2 debe bloquearse también en Cline o solo en headless (hoy: solo headless).
4. **Timeout**: 15 s es holgado para el adaptador medido (≈0,2 s), pero un antivirus o un `.venv`
   frío pueden acercarse; si aparecen falsos fail-open, subir el `timeout` del hook, no quitarlo.
