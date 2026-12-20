---
tipo: bitacora
estado: vigente
fecha: 2026-12-19
tema: F2 procedencia de la sesion de escritorio
resumen: Compuerta del paso 0 NEGATIVA medida: el payload del hook PreToolUse de Cline no trae el modelo ni el provider, asi que no se implemento el hook ni procedencia_sesion.py y F2 salta a F3.
---

# F2 · Procedencia del modelo de la sesión de escritorio — compuerta del paso 0

## 1. Tarea

F1 dejó medido el agujero: el rol `despachador` acumula 315 registros **declarativos**
(`origen=forzado`, tautológicos) y **0 verificados**, porque la sesión interactiva de Cline
Desktop no se verifica por ninguna fuente (`run_result`/`agent_event` solo existen en el cierre
de un despacho de `cline-cli`). F2 intentaba capturar el modelo **real** desde el hook de Cline.

El encargo traía una **compuerta obligatoria** (paso 0): si el payload del hook no trae el
modelo, hay que **detenerse** y entregar el hallazgo, sin implementar el hook ni inventar el campo.

## 2. Compuerta: qué se hizo

1. Se leyó el contrato real del hook (`.cline/hooks/PreToolUse.py`): JSON por stdin, UNA línea JSON
   por stdout, `{}` cuando deja pasar, `{"cancel": true, "errorMessage": ...}` cuando bloquea,
   siempre rc 0.
2. Se **instrumentó temporalmente** ese hook para volcar a `logs/hook_payload_debug.jsonl`
   **solo los nombres de las claves** del payload (a profundidad ≤ 4) y los valores de
   `model`/`provider` si existían. Nunca prompts, parámetros, contenido de conversación ni secretos.
3. Se provocaron 4 llamadas reales a herramientas (probes) para que el hook se ejecutara, se leyó
   el volcado y se **revirtió** el archivo con `git checkout -- .cline/hooks/PreToolUse.py`.

## 3. Evidencia (19-dic-2026, 20:06 hora de Lima)

Claves del payload real del hook, **todas** las que manda Cline:

```text
agent_id · clineVersion · hookName · iteration · parent_agent_id · preToolUse ·
sessionContext · taskId · timestamp · tool_call · userId · workspaceInfo · workspaceRoots
```

Rutas de claves completas (profundidad ≤ 4, solo nombres):

```text
agent_id
clineVersion
hookName
iteration
parent_agent_id
preToolUse.parameters.commands
preToolUse.toolName
sessionContext.rootSessionId
taskId
timestamp
tool_call.id
tool_call.input.commands
tool_call.name
userId
workspaceInfo.associatedRemoteUrls
workspaceInfo.hint
workspaceInfo.latestGitBranchName
workspaceInfo.latestGitCommitHash
workspaceInfo.rootPath
workspaceRoots
```

Resultado de la búsqueda de cualquier clave con `model` o `provider` en su nombre, a cualquier
profundidad: **`rutas_modelo: []`** (vacía), `model: null`, `provider: null`,
`claves_modelo: []`. Otros datos del payload observados: `hookName = "tool_call"`,
`clineVersion` vacío, `agent_id` presente y `parent_agent_id` nulo.

Conclusión medida: **el payload del hook `PreToolUse` de Cline no transporta el modelo ni el
provider.** No es que venga en otro nombre: no hay ninguna clave que lo contenga. El hook, por
tanto, no puede verificar el modelo de la sesión: cualquier registro que escribiera sería otra vez
declarativo (o inventado), exactamente lo que F1 separó.

## 4. Decisión

- **No se implementa** `.cline/hooks/*` de procedencia ni `src/core/procedencia_sesion.py` ni
  `src/core/test_procedencia_sesion.py`: implementarlos sería fabricar evidencia.
- Se entrega el hallazgo con la evidencia y se **salta a F3** (diferenciación real de modelo por
  rol con evals), como manda el paso 0.3 del encargo.
- El hook queda **byte-idéntico** al original: `git hash-object .cline/hooks/PreToolUse.py` y
  `git rev-parse HEAD:.cline/hooks/PreToolUse.py` coinciden en `f5790ad14d040d5228671c43a90a4288c50474ee`,
  `git status` no lo lista y **no entra en este commit**.
- El volcado de la compuerta se conserva como evidencia en `logs/hook_payload_debug.jsonl`
  (`logs/*` está ignorado por git): solo contiene nombres de claves, ningún contenido.

## 5. Archivos

| Archivo | Cambio |
| :--- | :--- |
| `docs/bitacora_cline/41_f2_procedencia_sesion.md` | **nuevo**: esta bitácora (compuerta, evidencia, decisión) |
| `INDICE.md` | regenerado con `gen_indice_docs` (la bitácora nueva entra al índice cuando está rastreada) |
| `BACKLOG.md` | 4 pendientes nuevos del encargo + ampliación de `ROBUSTEZ-XQC-4` con el caso medido |
| `shared/ESTADO_PROYECTO.md` | cierre documental: fila S2.44 y roadmap de procedencia |
| `docs/archivo_despachos.md` | sección `S2.44` del archivo por versión |

Sin código nuevo, sin dependencias nuevas, sin cambios en `src/`. No se tocó
`src/core/config_roles_modelos.json` ni su sello, ni `.env`, ni `~/.cline/data/**`.
`shared/db/` **no se modificó**: sus sidecar `-shm`/`-wal` ya estaban sin rastrear antes de este
encargo (ver `F2-H3` en `BACKLOG.md`) y quedan fuera del commit, que añade archivos **por nombre**.

## 6. Límite honesto de esta compuerta

La negativa está medida sobre el hook **`PreToolUse`** (`hookName = "tool_call"`) de la versión de
Cline de esta sesión. No se probó si **otros** eventos de hook de Cline (otro `hookName`, p. ej. al
iniciar sesión o al enviar el prompt) traen el modelo en su payload: si existieran, serían otra vía
posible para F2/F3, pero no la que este encargo autorizaba a instrumentar. Queda anotado, no
asumido.

## 7. Revisión con agy (paso 4 del circuito)

`scripts\revisar_con_agy.ps1 -EnSegundoPlano` → `-Estado`: **código 0** (listo), 114 s, diff de
21 073 caracteres contra `origin/semana2`. Cuota: Gemini 5 h 95 % → 94 % (≈1 %), semanal 100 %,
Claude/GPT sin cambios. Cada hallazgo se filtró contra el repositorio real:

| Hallazgo de agy | Gravedad según agy | Veredicto | Motivo | Acción |
| :--- | :--- | :--- | :--- | :--- |
| `shared/db/genealogia_checkpoints.db-shm` entra como archivo nuevo del diff | alta | **descartado** | No está en el índice de git: `git status` lo muestra como `??` desde **antes** de este encargo y el commit añade archivos **por nombre**, nunca `-A`. El script incluye lo no rastreado en el texto del diff, no en el commit | Se verificó `git diff --cached --name-only` antes de commitear; se aclaró la redacción de la sección 5 |
| `shared/db/genealogia_checkpoints.db-wal` entra como archivo nuevo del diff | alta | **descartado** | Mismo caso que el anterior | Ídem |
| `INDICE.md` no incorpora la bitácora nueva ni actualiza el contador (92) | media | **real** | `gen_indice_docs` construye el índice desde `git ls-files`: la bitácora 41 aún no estaba rastreada cuando se regeneró, así que el `--check` pasaba pero el índice no la listaba | Se añadió la bitácora al índice **después** de `git add` y se repitió `gen_indice_docs` + `--check` |
| La tabla de archivos de la bitácora omite `INDICE.md` y afirma que no se tocó `shared/db/` | baja | **real** | El inventario debe reflejar el commit exacto | Corregido: fila de `INDICE.md` y precisión sobre `shared/db/` (no se modificó; sigue sin rastrear) |
| El encabezado «Roadmap de procedencia de modelos (F1)» queda desactualizado al añadir la fila de F2 | baja | **real** | La sección ahora tiene F1 y F2 | Corregido: «(F1–F2)» |

Sin correcciones de código (no había código nuevo): las tres reales eran de documentación.

## 8. Costo

US$0,0000: la compuerta fue local (hook + volcado), sin llamadas a modelos por esta vía.
