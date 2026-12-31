---
tipo: bitacora
estado: vigente
fecha: 2026-12-31
tema: agy pasa por la barrera F2 mediante sus hooks nativos
resumen: agy pasa por la barrera F2 via .agents/hooks.json (PreToolUse) y recibe el contexto de workspace via SessionStart; default-deny por rol, ruff check permitido y pre-chequeo fail-closed.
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

## Encargo D2 (mismo día): agy recibe el mismo contexto y la misma preparación que Cline

- **Nivel:** 1 (autónomo). **Dueño:** `programador`. **Fecha:** 31-dic-2026 (America/Lima, UTC-5).
- **Encargo:** `logs/aula_tareas/d2_contexto_agy.md`. No se ejecutó `agy` ni
  `scripts/revisar_con_agy.ps1` (la verificación real la hace la raíz), no se despachó a otros
  roles y no se borró ningún archivo. Sin commit ni push.

### Qué recibe hoy cada motor

| Pieza | Cline (`construir_comando`) | agy (antes de D2) | agy (después de D2) |
| :--- | :--- | :--- | :--- |
| SKILL.md del rol | sí (`--system`) | sí (dentro de `-p`) | sí (dentro de `-p`) |
| Lista de skills bajo demanda + cortacircuito terminal | sí | sí (dentro de `-p`) | sí (dentro de `-p`) |
| Tarea + restricción `.env` | sí (argumento) | sí (dentro de `-p`) | sí (dentro de `-p`) |
| `.clinerules` + `.cline/rules/*.md` | **sí: los lee Cline por su cuenta** | **no** | **sí: hook `SessionStart`** |
| Rol en el entorno (`ECOSISTEMA_ROL_ACTUAL`) | sí (`cortacircuito.entorno_hijo`) | sí (despacho) / **no** (`memoria_consolidador`) | sí en ambos |
| Barrera antes de cada herramienta | hook `PreToolUse` de Cline | hook `PreToolUse` de agy (`guard_agy`) | igual |
| Frontera de escritura del rol a nivel CLI | no (solo el hook) | sí (`--settings`) | sí |
| `memoria_consolidador` | `--system` + SKILL | **solo `--model`** (sin SKILL, sin `--settings`, sin rol) | `construir_comando_agy` completo |

Diferencias que quedan (declaradas, no silenciosas): agy no carga reglas globales del usuario ni
`.cline/skills/**` completos (solo el listado y la orden de leerlas bajo demanda, igual que Cline);
el contexto llega como mensaje de sistema del hook, no como archivo leído por el motor.

### Diseño (D2)

1. **`src/core/contexto_workspace.py` (nuevo, fuente única).** Lee `.clinerules` y TODOS los
   `.cline/rules/*.md` en orden determinista (`.clinerules` primero, luego alfabético, con
   `00-memoria.md` y `flujo_autonomo.md` declarados obligatorios por nombre). **No copia el texto de
   las reglas al código**: `construir_contexto()` devuelve el texto literal con su ruta como título.
   Un archivo ausente es **detectable** (`faltantes_reglas`) y `verificar_hooks_agy` es el
   pre-chequeo fail-closed: exige `hooks.json`, los dos adaptadores, que cada comando declarado
   exista y las reglas; si falta algo lanza `HooksAgyError` con la lista exacta.
2. **`src/core/contexto_agy.py` (nuevo) + `.agents/hooks/contexto_agy.cmd`.** Adaptador del hook
   `SessionStart`: construye el contexto, lo pasa por `redaccion.redactar_texto` (tope
   `MAX_CARACTERES = 40000`), antepone `## ROL ACTUAL` con **solo el nombre** de
   `ECOSISTEMA_ROL_ACTUAL` (saneado con `^[a-z0-9][a-z0-9-]{0,39}$`; cualquier otra cosa se omite)
   y responde **una sola línea JSON**:
   `{"injectSteps": [{"systemMessage": {"systemMessage": "<texto>"}}]}`. Si no puede construir el
   contexto **no inventa texto**: responde `{}` y registra el fallo en `logs/contexto_agy.jsonl`
   (`CONTEXTO_AGY_LOG_PATH`). El `.cmd` usa `%~dp0` y cae a `py -3`, como el de `PreToolUse`.
3. **`.agents/hooks.json`**: se agrega el evento `SessionStart` (matcher `*`,
   `hooks\contexto_agy.cmd`, `timeout: 20`) junto al `PreToolUse` existente. **No se duplica la
   barrera**: un solo `PreToolUse` sigue siendo el único punto de decisión por herramienta.
4. **`bolsas_motores.preparar_ejecucion`**: antes de construir el comando de agy llama a
   `contexto_workspace.verificar_hooks_agy()`. Sin esa preparación agy **no se lanza** (error claro,
   sin fallback silencioso a un agy sin barrera ni contexto), lo que compensa el fail-open de los
   hooks de workspace. La semántica de profundidad no cambia.
5. **`memoria_consolidador`**: la rama `agy` usa `roles_repo.construir_comando_agy("documentador",
   ...)` con `--settings` (`permisos_headless_agy`) y `--mode auto`, pasa el pre-chequeo y lanza el
   hijo con `cortacircuito.entorno_hijo(rol="documentador")`, así `ECOSISTEMA_ROL_ACTUAL` viaja al
   hook. Antes lanzaba `agy --model ... -p` sin SKILL, sin `--settings` y sin rol.
6. **`guard_agy.py`**: (a) sin `ECOSISTEMA_ROL_ACTUAL`, **toda** escritura se deniega (antes se
   permitía imitando el hook de Cline); (b) las herramientas **no clasificadas** se deniegan (antes
   se permitían) y solo queda la lista explícita de lectura; (c) `run_command` acepta `ruff check`
   (`ruff check ...`, `<python> -m ruff check ...`, alineado con el `allow` de `--settings`) y
   deniega `ruff format`, `--fix`, `--fix-only`, `--unsafe-fixes`, `--add-noqa` y `--output-file`,
   manteniendo el rechazo de encadenamientos y redirecciones.

### Pruebas de este encargo

- `src/core/test_contexto_workspace.py` (**nuevo**, 23 pruebas): orden determinista de las reglas,
  texto real de `.clinerules`/`00-memoria.md`/`flujo_autonomo.md` dentro del contexto, el texto de
  las reglas NO está en el módulo, archivo ausente detectable y nombrado, pre-chequeo con y sin
  `hooks.json`/eventos/adaptadores/reglas (y con `hooks.json` inválido o apuntando a un archivo
  inexistente), `preparar_ejecucion` que no lanza agy sin preparación, hook `SessionStart` por
  subproceso (contexto real, rol saneado, `{}` + log cuando falla, redacción aplicada) y el envoltorio
  `.cmd` ejecutado como lo invoca `cmd.exe` desde `.agents/`.
- `src/core/test_guard_agy.py`: sin rol → escritura denegada (con control con rol), herramienta
  desconocida → `deny`, 5 formas de `ruff check` permitidas y 7 formas de `ruff` que escriben,
  denegadas.
- `src/core/test_memoria_consolidador.py` y `src/core/test_bolsas_motores.py`: el comando de agy
  lleva `--settings` (con `write_file(.env)`), `--mode`, el SKILL + cortacircuito en `-p`, el rol
  `documentador` en el entorno del hijo, y no se construye si falta la preparación.

### Verificación

- `pytest -q` completo: **1854 passed, 1 skipped, 0 fallos** (162 s).
- `ruff check .` → `All checks passed!`; `audit_secrets` → sin secretos evidentes (rc 0);
  `candado_ssot --check` → rc 0; `gen_indice_docs --check` → OK (128 documentos con ficha);
  `gen_indice_bitacora --check` → OK (67 bitácoras).
- La prueba con `agy` real (headless) la hace la raíz, por instrucción del encargo. Rondas de
  corrección usadas en D2: 1 (un `ISC004`, el import sin ordenar de `memoria_consolidador`, el
  `--fix-only` que faltaba entre los flags de `ruff`, el `resumen` de la ficha (287 > 200 caracteres)
  y tres pruebas que construían agy sin la preparación de hooks).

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

Cambios del encargo D2 (mismo día, sobre lo anterior):

| Archivo | Cambio |
| :--- | :--- |
| `src/core/contexto_workspace.py` | **nuevo**: constructor único del contexto (`.clinerules` + `.cline/rules/*.md`) y pre-chequeo fail-closed `verificar_hooks_agy`. |
| `src/core/contexto_agy.py` | **nuevo**: adaptador del hook `SessionStart` (`injectSteps`), redacción, rol saneado, `{}` + log si falla. |
| `.agents/hooks/contexto_agy.cmd` | **nuevo**: envoltorio del `SessionStart` (`%~dp0`, caída a `py -3`). |
| `.agents/hooks.json` | agrega el evento `SessionStart` junto al `PreToolUse` existente (sin duplicar la barrera). |
| `src/core/bolsas_motores.py` | `preparar_ejecucion`: pre-chequeo `verificar_hooks_agy()` antes de lanzar agy. |
| `src/core/memoria_consolidador.py` | rama agy con `construir_comando_agy` (`--settings`, SKILL), pre-chequeo y rol en el entorno del hijo. |
| `src/core/guard_agy.py` | sin rol → escritura denegada; herramienta no clasificada → denegada; `ruff check` en la lista blanca. |
| `src/core/test_contexto_workspace.py` | **nuevo**: 23 pruebas offline del contexto, del hook y del pre-chequeo. |
| `src/core/test_guard_agy.py` | pruebas de sin-rol, herramienta desconocida y `ruff check` permitido/denegado. |
| `src/core/test_memoria_consolidador.py` | pruebas de `--settings`, rol en el entorno y fail-closed sin preparación. |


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

## Encargo D3 (mismo día): la forma de `SessionStart` que agy acepta

La prueba real de la raíz con `agy` 1.6.7 headless (`-p`) dejó el diagnóstico en el log de agy:

```
hooks.go:463] Failed to parse hooks file .agents\hooks.json: invalid hook "contexto-workspace-agy":
              SessionStart[0]: command hook must specify 'command'
hooks_manager.go:151] loaded 2 named hooks from 1 hooks.json file(s)   # antes del error
```

Es decir: el `SessionStart` con el envoltorio `{"matcher": "*", "hooks": [...]}` (la forma que sí
exigen `PreToolUse`/`PostToolUse`) hacía que agy **descartara el archivo completo**, así que en la
sesión real **no corrió ningún hook**: `Get-ChildItem` se ejecutó (debía denegarse) y la escritura
prohibida solo la frenó el `--settings` literal. El pre-chequeo de D2 no lo detectó porque solo
comprobaba que el evento estuviera declarado y que el adaptador existiera.

### Cambios

- `.agents/hooks.json`: `SessionStart` pasa a ser una **lista directa de handlers**
  (`[{"type": "command", "command": "hooks\\contexto_agy.cmd", "timeout": 20}]`). `PreToolUse` sigue
  con sus grupos `{"matcher", "hooks"}`.
- `src/core/contexto_workspace.py`: el pre-chequeo ahora valida la **forma por evento**.
  `EVENTOS_CON_MATCHER = ("PreToolUse", "PostToolUse")` exige el grupo con `matcher` + `hooks` no
  vacío; `EVENTOS_CON_HANDLERS_DIRECTOS = ("SessionStart", "PreInvocation", "PostInvocation", "Stop")`
  exige `command` directamente y rechaza el envoltorio. Cualquier entrada con la forma equivocada,
  un handler sin `command`, un evento que no es lista o un `hooks.json` que no es JSON válido se
  reporta como **faltante/inválido** en `faltantes_hooks_agy` (nuevo `errores_forma_hooks_agy`), y
  `verificar_hooks_agy` lanza `HooksAgyError`: agy no se lanza con un archivo que agy descartaría
  entero. Un evento que el módulo no conoce acepta el handler directo (no se inventan reglas para
  eventos futuros); si su nombre está mal escrito, el evento obligatorio falta y también se detecta.
- Pruebas: forma correcta (ambos eventos) válida; `SessionStart` con `matcher` inválido;
  `PreToolUse` con handler directo inválido; handler sin `command` (suelto y dentro del grupo);
  evento que no es lista; y un candado sobre el `.agents/hooks.json` real (si vuelve el envoltorio
  en `SessionStart`, falla). Los fixtures de `test_bolsas_motores.py` y
  `test_memoria_consolidador.py` se alinearon a la forma correcta.

### Verificación de este encargo

- El `.cmd` del `SessionStart` ejecutado como lo invoca `cmd.exe` (`cwd=.agents`, payload de
  `SessionStart` por stdin): `rc=0`, **una sola línea JSON**, `injectSteps` con **32 743** caracteres
  de reglas reales (`.clinerules`, `00-memoria.md`, `flujo_autonomo.md` presentes); con
  `ECOSISTEMA_ROL_ACTUAL=programador` añade `## ROL ACTUAL` y sube a 32 770. Resumen en
  `logs/verif_d3_sessionstart.txt` (script `logs/verif_d3_sessionstart.py`).
- `pytest -q` completo: **1861 passed, 1 skipped, 0 fallos** (160 s).
- `ruff check .` → `All checks passed!`; `audit_secrets` → sin secretos evidentes (rc 0);
  `gen_indice_docs --check` → OK (128 documentos con ficha).
- `agy` **no se ejecutó** en este encargo (lo prohíbe): la comprobación de que agy ya carga los hooks
  es la prueba real de la raíz con `agy -p`.

## Pendientes / propuestas

1. **Herramientas nuevas de agy**: desde D2 una herramienta no clasificada se **deniega**
   (`herramienta_no_reconocida`); solo se permite la lista explícita `_HERRAMIENTAS_LECTURA`. Si agy
   añade una herramienta de lectura nueva habrá que añadirla ahí (o quedará denegada, que es el lado
   seguro).

1-bis. **`matcher` del `SessionStart`** — **RESUELTO en D3**: la prueba real con `agy` 1.6.7 mostró
   que el envoltorio `matcher`/`hooks` hacía que agy descartara el archivo entero
   (`SessionStart[0]: command hook must specify 'command'`). Ahora `SessionStart` declara handlers
   directos y el pre-chequeo valida la forma de cada evento (ver «Encargo D3»).

2. **500 líneas por módulo**: `guard_agy.py` tiene 624 (560 tras el encargo D; D2 añade la lista
   blanca de `ruff`, el default-deny sin rol y la denegación de herramientas no clasificadas). La
   doctrina de 500 líneas
   (`test_delegacion.test_ningun_modulo_del_despacho_supera_500_lineas`) solo cubre los módulos del
   árbol de despacho, y este no lo es; si `arquitecto-ecosistema` extiende la doctrina, el reparto
   natural es mover la lista blanca de comandos a `src/core/guard_agy_comandos.py`.
3. **`barrera_comandos.py`** (no se editó, por instrucción): su `_evaluar_frontera_rol` es permisiva
   con las rutas "que no son de nadie" y **no** mira `nivel_2_en`. Endurecerlo ahí (default-deny y
   Nivel 2) afectaría también a Cline, que sí es interactivo; propuesta para `arquitecto-ecosistema`:
   decidir si el Nivel 2 debe bloquearse también en Cline o solo en headless (hoy: solo headless).
4. **Timeout**: 15 s es holgado para el adaptador medido (≈0,2 s), pero un antivirus o un `.venv`
   frío pueden acercarse; si aparecen falsos fail-open, subir el `timeout` del hook, no quitarlo.
