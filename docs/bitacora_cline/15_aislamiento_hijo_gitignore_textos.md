---
tipo: bitacora
estado: historico
fecha: 2026-12-13
tema: Encargo 15 (S2.11): aislamiento del hijo
resumen: Directorio de trabajo explicito del hijo, .gitignore de radar_* y textos del sello.
---

# Bitácora — Encargo 15 (S2.11): aislamiento del hijo (directorio de trabajo explícito), .gitignore de radar_* y textos del sello

- **Fecha:** 13-dic-2026
- **Rama:** `semana2`
- **Modo:** camino normal (delegación de un salto), ejecutado como `programador` (antes `rol-aula`) despachado por
  `src.core.delegacion`. **Sin push** (lo hace la sesión raíz con `scripts\push_semana2.ps1`).
- **HEAD de partida:** `eb3de90`
- **Autorización:** la de Jeremy del 13-dic-2026, 16:07 Lima (encargo 15, camino normal de un salto).
- **Tarea:** `15_S2.11_aislamiento_hijo_gitignore_textos.md` (fuera del repo) + su reanudación
  `15b_S2.11_reanudacion.md`.

## Corte y reanudación (importante)

La corrida original (tarea 15) se **cortó una vez por un `ECONNRESET` de la red del portátil** tras 34 iteraciones,
**sin commit ni bitácora**, dejando los cambios en el árbol de trabajo sin commitear. Esta es la **reanudación
(tarea 15b)**: no se descartó ni se rehízo nada desde cero; se verificó `git status` y `git diff` cambio por cambio
contra los pasos A–E del encargo, se completó lo que faltaba (bitácora 15, paso F) y se cerró con **commit local**.
No hubo cambios perdidos ni duplicados.

## Tarea

1. **A.** Ignorar en `.gitignore` la salida y el estado regenerados por `etapa4_compilador.py`
   (`src/systems/radar/radar_estado.json`, `radar_propuestas.json`, `radar_propuestas.md`), sin borrarlos ni moverlos.
2. **B.** Aislar al hijo en su directorio de trabajo: declararlo en el texto de la tarea armada con `--task-file` y
   reforzar `_GUARDRAIL_TERMINAL` con una viñeta; pruebas nuevas en `test_delegacion.py`.
3. **C.** SKILL del `programador`: confirmar el directorio de trabajo con `Get-Location` antes de editar.
4. **D.** Corregir los textos activos que decían que el fallo del sello era «esperado» o «previo» (ya pasa tras el
   resello `eb3de90`).
5. **E.** Listar las bitácoras 14 y 15 en `INDICE.md`.
6. **F.** Esta bitácora.

## Archivos tocados (los 9 de la lista del encargo)

| Archivo | Qué cambió |
|---|---|
| `.gitignore` | +5 líneas: comentario «Salida y estado regenerados por etapa4_compilador.py» y las 3 rutas `src/systems/radar/radar_*` |
| `src/core/delegacion.py` | texto de `--task-file` con `Tu directorio de trabajo es {_ROOT}…`; una viñeta nueva en `_GUARDRAIL_TERMINAL` |
| `src/core/test_delegacion.py` | +2 pruebas: directorio de trabajo en la tarea y viñeta en el system prompt |
| `src/skills/programador/SKILL.md` | `Get-Location` en el PRE-FLIGHT y en el paso 1 del Circuito del ejecutor |
| `.cline/rules/flujo_autonomo.md` | «Sello del SSOT» (hoy pasa), paso 1 del bucle («pytest todo en verde») y omisión de agy por indicación del encargo (paso 4 de la raíz y bucle) |
| `.cline/skills/python-pytest-ruff/SKILL.md` | línea base: pytest todo en verde (310 passed al 13-dic, resello `eb3de90`) |
| `docs/bitacora_cline/14_renombre_ssot_preset.md` | solo la nota «**Actualización 13-dic:** sellado en `eb3de90`; el test ya pasa» al final de la viñeta del sellado |
| `docs/bitacora_cline/INDICE.md` | líneas de las bitácoras 14 y 15 |
| `docs/bitacora_cline/15_aislamiento_hijo_gitignore_textos.md` | esta bitácora (nueva) |

## Detalle de lo aplicado

**A. `.gitignore`.** Las 3 rutas exactas bajo el comentario indicado. Verificación: `git status --short` ya no lista
ningún `radar_*` (solo aparecen los 8 archivos modificados del encargo) y `Test-Path` devuelve `True` para los tres,
así que siguen en disco. No se abrió ni se modificó su contenido.

**B. `delegacion.py`.** El texto queda:
`Lee y ejecuta exactamente las instrucciones de <ruta>. Tu directorio de trabajo es C:\Proyectos\Ecosistema_Multiagente.
Usa rutas relativas o dentro de esa carpeta; no hagas cd a otra carpeta. Sigue el circuito de tu SKILL.md.`
`_GUARDRAIL_TERMINAL` suma la viñeta: «Trabaja siempre dentro del directorio de trabajo indicado en la tarea; no hagas
cd a otra carpeta ni inventes rutas absolutas.». No se tocó `MAX_DEPTH`, la lógica de despacho, el cortacircuito ni
`--cwd`.

**B.4. Pruebas.** `test_task_file_declara_el_directorio_de_trabajo_del_hijo` afirma `str(delegacion._ROOT)` y la frase
«no hagas cd a otra carpeta»; `test_system_prompt_incluye_el_guardrail_de_directorio_de_trabajo` lee el `--system` de
`construir_comando(...)` (mismo mecanismo que las pruebas existentes del guardrail) y afirma la viñeta nueva. No se
debilitó ni se borró ninguna aserción existente (`test_task_file_arma_la_tarea_con_la_ruta_absoluta` sigue intacta).

**C. SKILL del `programador`.** Frase añadida al final del PRE-FLIGHT CHECK y al paso 1 del Circuito del ejecutor. El
bloque «MODELO REQUERIDO» no se tocó.

**D. Textos del sello.** Actualizados `.cline/rules/flujo_autonomo.md` y `.cline/skills/python-pytest-ruff/SKILL.md`;
en la bitácora 14 solo se agregó la nota de actualización (el resto es histórico y no se reescribió). Ninguna regla
dura cambió.

**D. grep de textos residuales.** `git grep -n -i -E "fallo previo|falla previa|fallo conocido|seguira fallando|seguirá fallando|fallo esperado|falla esperada"`
(excluyendo las bitácoras 09–13) deja **solo dos coincidencias, ambas en la bitácora 14**, que es **histórica** y el
encargo prohíbe reescribir:

| Archivo:línea | Texto | Veredicto |
|---|---|---|
| `docs/bitacora_cline/14_renombre_ssot_preset.md:107` | «`pytest -q`: **1 failed, 309 passed** — solo el fallo previo y ajeno del sello» | Histórico (registro de la línea base de esa corrida). No se toca. |
| `docs/bitacora_cline/14_renombre_ssot_preset.md:162` | «seguirá fallando, como estaba previsto. **Actualización 13-dic:** sellado en `eb3de90`; el test ya pasa.» | Ya queda desmentido por la nota añadida justo después. No se toca. |

No quedó ningún texto **activo** (reglas, skills, docs vigentes) que afirme que el fallo del sello es esperado o previo.

**E. `INDICE.md`.** Formato idéntico a las líneas 09–13 (guion, nombre del archivo entre acentos graves, «— Bitácora —
Encargo NN (S2.x): » y el título), con título = primera línea del archivo sin `# `. Esto además resuelve el pendiente
que la bitácora 14 anotaba («no lista esta bitácora 14»).

## Pruebas

| Momento | Comando | Resultado |
|---|---|---|
| Línea base (árbol con los cambios de la tarea 15, HEAD `eb3de90`) | `& .venv\Scripts\python.exe -m pytest -q` | **312 passed**, 17 warnings (13,24 s) |
| Línea base | `& .venv\Scripts\python.exe -m ruff check .` | `All checks passed!` |
| Después de completar F | `& .venv\Scripts\python.exe -m pytest -q` | **312 passed** |
| Después de completar F | `& .venv\Scripts\python.exe -m ruff check .` | `All checks passed!` |

Sin rondas de corrección: no hubo fallos atribuibles a los cambios.

## Chequeos de aceptación

- **`.gitignore` (A):** `git status --short` ya no muestra los 3 `radar_*`; `Test-Path` de los tres = `True`.
- **Dry-run (B):** `--agent programador --task-file <encargo 15> --dry-run` muestra en la tarea
  «Tu directorio de trabajo es `C:\Proyectos\Ecosistema_Multiagente`. Usa rutas relativas o dentro de esa carpeta; no
  hagas cd a otra carpeta.» y en `--system` la viñeta nueva; `--cwd` sigue siendo `C:\Proyectos\Ecosistema_Multiagente`.
- **Sello:** `& .venv\Scripts\python.exe -m src.core.candado_ssot --check` → `"ok": true`, «coincide con el sello
  autorizado» (`hash_actual` = `hash_sellado`). No se selló nada.
- **Secretos:** `& .venv\Scripts\python.exe -m src.systems.radar.audit_secrets` → «Auditoría completada: No se
  encontraron secretos evidentes.» (sin `POSIBLE SECRETO`).
- **Alcance:** `git diff --cached --name-only` lista solo los 9 archivos de la lista; `src/core/config_roles_modelos.json`
  y `src/core/ssot_gobernanza.json` sin cambios.

## Revisión con agy

**revisión agy: omitida por indicación del encargo (cuota).** El encargo 15 (sección «Si eres el programador») ordena
expresamente no ejecutar `agy` ni `scripts\revisar_con_agy.ps1` por cuota casi agotada (decisión de Jeremy/Nexo). No se
falsifica ninguna revisión: no hubo hallazgos que filtrar.

| Hallazgo | Gravedad agy | Veredicto | Motivo | Acción |
|---|---|---|---|---|
| — | — | — | Sin revisión de agy (omitida por indicación del encargo) | — |

## Correcciones hechas (esta reanudación)

Ninguna corrección de código: los cambios de A–E dejados por la corrida cortada cumplían el encargo tal cual. Lo que
faltaba era el paso **F** (esta bitácora), ya escrito.

## Dependencias nuevas

Ninguna. No se tocó `requirements*.txt`.

## Costo estimado

Corrida corta (verificación de un diff ya existente + bitácora). Muy por debajo del tope de US$ 0.05 del encargo.

## Pendientes para Jeremy / Nexo

- **Push y verificación final** de este commit: los hace la sesión raíz con `scripts\push_semana2.ps1` (esta corrida
  es agente hoja y no hace push).
- **Merge `semana2` → `main`**: es de Jeremy; ninguna corrida automática lo hace.
- **Bitácora 14, líneas 107 y 162**: quedan como registro histórico («fallo previo del sello», «seguirá fallando»). Si
  se quiere limpiar el repo de esa frase, hay que autorizarlo en un encargo futuro (aquí está prohibido reescribirla).
- **`_prioridades`** sigue en `deepseek/deepseek-v4.1-flash` (fuera de alcance, sin cambios).
- **Mejora propuesta para el flujo (Etapa 2):** que el preámbulo de los encargos incluya la frase del directorio de
  trabajo también para la sesión raíz; hoy solo la recibe el hijo, y fue la causa del `cd` al repo principal.
