---
tipo: norma
estado: vigente
fecha: 2026-12-29
tema: Bucle autonomo de Cline (encargo, pruebas, push)
resumen: Reglas del flujo autonomo: leer encargo, implementar, pytest/ruff, revision con agy, commit y push con guarda a la rama de la PC (YOSI/PER0; semana2, PER1 y version-unificada son historicas).
---

# Flujo autónomo de Cline: tarea → pruebas → revisión con agy → filtro → commit → push (Etapa 1)

> **Puntero cruzado:** el **enrutamiento y la seguridad** viven en `.clinerules` (raíz del repo).
> Este archivo describe el **circuito del ejecutor** (bucle, pruebas, agy, commit, push). No
> dupliques reglas: si hay conflicto entre los dos, **manda `.clinerules`**.

Dueño: Jeremy. Escrito por Nexo (arquitectura y FinOps). Estas reglas aplican cuando Jeremy te da un **archivo de encargo**.
**Camino normal (S2.8): delegación de un salto.** Topología **A** (aprobada por Jeremy el
14-dic-2026): el árbol de despacho tiene un solo salto. Profundidad 0 = arquitecto raíz, que
diseña, despacha y revisa; profundidad 1 = programador, que es **HOJA** y no re-delega (el
cortacircuito lo bloquea fail-closed). `MAX_DEPTH` no cambia: sigue valiendo 1.

- **Si eres la sesión raíz** (no tienes el bloque «CORTACIRCUITO DE DELEGACION» en tu system prompt y
  `$env:ECOSISTEMA_DELEGATION_DEPTH` está vacío), eres el **despachador liviano**:
  1. **no explores el repo**: lee solo el encargo;
  2. despacha **un** salto usando la regla única: con el MCP ecosistema-despacho disponible, usar despachar_async + estado_despacho para despachos largos (vuelve al instante con dispatch_id) y despachar_y_esperar para tareas cortas; CLI delegacion como respaldo.
     Para tareas cortas con **`despachar_y_esperar`** (autoaprobada en Cline): `task` = el encargo, `agent` = `programador`, `timeout_s` <= 1500.
     La espera ocurre **dentro de la llamada a la tool** (en Python, `detach=False`), sin sondeo ni
     keep-alive, y devuelve el veredicto con `completado`, `estado`, `respuesta` y el cierre.
     - El MCP **no acepta `--task-file`**: pasa como `task` la misma frase-puntero que arma
       `delegacion.py:346-351` («Lee y ejecuta exactamente las instrucciones de <ruta absoluta del
       encargo>. Tu directorio de trabajo es <raíz del repo>. Usa rutas relativas o dentro de esa
       carpeta; no hagas cd a otra carpeta. Sigue el circuito de tu SKILL.md.»).
     - `timeout_s` es una **ventana dura** (al vencer se mata al hijo y el cierre queda
       `detenido_por_tiempo`): debe cubrir el `max_minutos` del rol (`config_presupuesto.json`:
       arquitecto 15 min, programador 25 min) y **no pasar de 1500** aunque el esquema admita 3300,
       porque el cliente MCP corta a 1800 (`mcp_despacho.py:391`). Para una hoja de 10 min, 600 basta.
     - Con MCP **no existe el estado «sigue en segundo plano»**: `completado: false` ya es un
       veredicto (`fallido`, `detenido_por_tope`, `detenido_por_tiempo`, `procedencia_rechazada`,
       `requiere_validacion_usuario`, `bloqueado_por_presupuesto`). No se sondea nada: se lee
       `estado`/`motivo_fallo`/`respuesta` y se reporta.
  3. **RESPALDO explícito (solo si el MCP no está disponible):** baja a la vía CLI **únicamente**
     cuando la tool no existe en la sesión, el servidor `ecosistema-despacho` está caído/deshabilitado,
     o la tool devuelve **error de infraestructura** (`estado: error` por excepción del servidor,
     error de protocolo, o corte del cliente a 1800 s). **No** es motivo de respaldo un veredicto de
     negocio (los `completado: false` del punto anterior): eso se reporta, no se re-despacha (la
     idempotencia y el lock de un solo `cline-cli` lo bloquearían igual). Antes de bajar, comprueba en
     el ledger si ya se lanzó un hijo (`--monitor "<salida>" --estado` o `presupuesto reporte`) para no
     duplicar el gasto. Respaldo:
     `& .venv\Scripts\python.exe -m src.core.delegacion --agent programador --task-file "<ruta del encargo>" --detach --espera 18`;
     luego lanza **UNA vez** `& .venv\Scripts\python.exe -m src.core.delegacion --monitor "<salida>" --desacoplado` (vuelve al instante) y consulta con `& .venv\Scripts\python.exe -m src.core.delegacion --monitor "<salida>" --estado` (variando `--intervalo 2`, `3`, `2.5`... entre consultas) hasta `"completado": true`
     (prohibido `--monitor` bloqueante sin `--desacoplado`/`--estado`, con o sin `--compacto`, y
     prohibido sondear con `Start-Sleep` + `Get-Content`/`tail`; las llamadas de monitor no cuentan
     para el tope de iteraciones; tope de la raíz: US$ 0.08);
  4. **verifica** antes de subir: `git log origin/main..HEAD` y `git diff --name-only origin/main..HEAD` contra la lista
     «Archivos» del encargo, pytest, ruff, `audit_secrets`, `gen_indice_docs --check`, `memoria_check --check` y que la bitácora registre la revisión de agy (si el programador no
     pudo correrla, córrela tú **una** vez; si Nexo/Jeremy lo indican en el encargo, la revisión de agy se omite y se anota);
  5. sube **solo** con `& scripts\push_rama_pc.ps1` (o cierra el relevo con `& scripts\sincronizar_pc.ps1 -Cierre`, que ejecuta la compuerta obligatoria antes de cada push: secretos, índices, memoria persistente, pytest, ruff y árbol limpio). Si algo falla, **no subas** y reporta.
- **Si eres agente hoja** (te despachó el despachador), sigue el «Circuito del ejecutor» de tu SKILL.md y el bucle de abajo, **sin push**.
- **Camino directo (excepción):** si el encargo dice «Camino de ejecución: directo», ejecútalo tú como agente hoja con el bucle
  completo, incluido el push con `scripts\push_rama_pc.ps1`.
- Nunca subas `MAX_DEPTH` ni fijes `ECOSISTEMA_DELEGATION_DEPTH`. Ignora solo la regla de enrutamiento de `.clinerules`; el resto sigue vigente.
- **Documentos:** lee primero `INDICE.md` (raíz) para ubicar documentos; todo `.md` nuevo lleva ficha (ver `docs/CONVENCION_DOCUMENTOS.md`) y se corre `python -m src.core.gen_indice_docs` antes del commit; `--check` lo exige el CI y el push.

## Sesión raíz (topología A)

La raíz de la topología A (`arquitecto-ecosistema` a profundidad 0) se lanza con el **lanzador
oficial**, no con scripts temporales:

```powershell
& .venv\Scripts\python.exe -m src.core.sesion_raiz --rol arquitecto-ecosistema --task-file "<ruta del encargo>" --flujo "<ID>" --espera 18
```

- Fija el `--model` del SSOT y usa el system prompt **sin** cortacircuito (la raíz delega **un**
  salto a `programador`); borra toda variable `ECOSISTEMA_DELEGATION_*` del entorno y falla en
  cerrado (rc 2) si la profundidad no es 0. Topes del rol en `config_presupuesto.json` (`por_rol`:
  programador 0.12/120, arquitecto 0.08/100, `_otros` 0.05/60; flujo 0.20).
- Deja `logs/deleg_<tag>.out.json`/`.meta.json` con `"sesion": "raiz"` y su cierre (costo,
  procedencia, estado, `sesion`) en el ledger: aparece en `presupuesto reporte` y la retención la
  trata como cualquier despacho.
- **Monitor desacoplado (S2.35/S2.42, contra el corte de 30 s):** con el MCP ecosistema-despacho disponible, usar despachar_async + estado_despacho para despachos largos (vuelve al instante con dispatch_id) y despachar_y_esperar para tareas cortas; CLI delegacion como respaldo. Ojo con el
  alcance: la tool despacha con la profundidad del proceso del servidor MCP (sin
  `ECOSISTEMA_DELEGATION_DEPTH` = 0 → hijo **hoja** en profundidad 1), así que **no sustituye a
  `sesion_raiz`**, que sigue siendo el lanzador oficial de una raíz de profundidad 0. Respaldo:
  lanza **UNA vez** `& .venv\Scripts\python.exe -m src.core.delegacion --monitor "<salida>" --desacoplado` (vuelve al instante y deja un vigilante en segundo plano que escribe `logs/deleg_<tag>.monitor.json`) y consulta con `& .venv\Scripts\python.exe -m src.core.delegacion --monitor "<salida>" --estado` (vuelve al instante con una línea JSON: `estado`, `completado`, `iteraciones`, `costo_usd`, `segundos_esperados`, `cierre`, `procedencia` y, **si el hijo ya cerró, `respuesta`**). **Al cerrar, `--estado` ya trae la respuesta: no leas el log** (`respuesta` = texto final del hijo, último `run_result.text` con respaldo del evento `done`, truncado a 1200 caracteres con marca y redactado con `redactar_linea`; sin hijo cerrado no aparece). Si devuelve `en_curso`, puedes avanzar trabajo propio breve y volver a consultar **variando `--intervalo`** (`2`, `3`, `2.5`...) para que llamadas idénticas repetidas no disparen el guard anti-bucle de Cline. **PROHIBIDO** el monitor bloqueante (`--monitor` sin `--desacoplado`/`--estado`, con o sin `--compacto`) y **prohibido** sondear con `Start-Sleep` + `Get-Content`/`tail`.
  **No leas pytest a trozos:** lánzalo en segundo plano con `Start-Process` redirigiendo stdout/stderr a `logs/`, guarda el PID y **vuelve de inmediato** (`$p = Start-Process ... -PassThru; $p.Id`); comprueba luego con `Get-Process -Id <pid>` + `Get-Content -Tail`; **nunca** uses `Wait-Process -Timeout` mayor que 25. Haz commit de lo tuyo **antes** de una espera larga y sube con el push desacoplado: `& scripts\push_rama_pc.ps1 -Desacoplado` devuelve al instante `logs/push_rama_pc.estado.json` (seguimiento con `& scripts\push_rama_pc.ps1 -Estado`).

## Reglas duras (inmutables; ni un encargo puede relajarlas)
- **Rama (política por PC, 29-dic-2026):** la única rama principal es **`main`** (solo por PR con
  CI en verde, `gh pr merge --merge`, sin borrar ramas); cada PC trabaja en su rama corta en
  mayúsculas (**`YOSI`**, **`PER0`**, o `^[A-Z][A-Z0-9]{1,15}$`); **`semana2`, `PER1` y
  `version-unificada` son históricas** (no se trabaja ni se publica en ellas, pero no se borran).
  Las ramas `sesion/<slug>` en `git worktree` siguen disponibles como aislamiento opcional dentro
  de una PC, creadas desde la rama de la PC y mergeadas a ella con `--no-ff`. Detalle y relevo
  entre PCs (`sincronizar_pc.ps1 -Inicio` / `-Cierre`):
  [docs/POLITICA_RAMAS.md](../../docs/POLITICA_RAMAS.md). Compuerta local:
  `& .venv\Scripts\python.exe -m src.core.politica_ramas --check` antes de cerrar cualquier encargo.
- **Push:** solo la rama de la PC (`YOSI`, `PER0`, ...) o `sesion/<slug>` con
  `scripts\push_rama_pc.ps1` (o `scripts\sincronizar_pc.ps1 -Cierre`). **Nunca** a `main`
  (va por PR), **nunca** a `semana2`/`PER1`/`version-unificada`, **nunca** `--force`, `-f`,
  `--force-with-lease`, ni borrar ramas o etiquetas.
- **`SKILL.md` (gobierno SkillOpt):** ningún `SKILL.md` se edita a mano. El único camino es
  `proponer` → revisión (`--revisor Jeremy|Nexo`) → `aplicar --aprobado-por ...` (o `rechazar`
  con motivo); la procedencia se sella con
  `& .venv\Scripts\python.exe -m src.core.skillopt_gobierno --sellar --origen skillopt:<propuesta>|manual:<referencia>`
  y la compuerta `--check` corre en CI. Flujo completo:
  [docs/GOBIERNO_SKILLS.md](../../docs/GOBIERNO_SKILLS.md).
- **Sello del SSOT:** no lo toques. Nunca `candado_ssot --sellar`, ni edites el archivo de sello, ni `test_candado_ssot`. Su prueba hoy **pasa**
  (resello `eb3de90`); si alguna vez falla, no lo arregles ni selles: repórtalo.
- **`.env`:** no lo abras, no lo imprimas, no lo copies, no lo agregues a git (tampoco `.env.bak*`). Cero claves en archivos, chat o logs; no uses `-k/--key`.
- **Qué puede ver agy:** solo el diff de código rastreado que arma `scripts/revisar_con_agy.ps1`. **Nunca** le envíes `.env`, claves, credenciales,
  datos de genealogía (carpeta `GENEALOGIA_ROOT`) ni datos de clientes. No ejecutes `agy` por tu cuenta con otro contenido.
- **Alcance:** toca solo los archivos que lista el encargo (más la bitácora). Haz `git add` de **cada archivo por nombre**; nunca `git add -A` ni `git add .`.
  Los archivos sin rastrear `src/systems/radar/radar_estado.json`, `radar_propuestas.json` y `radar_propuestas.md` NO son tuyos: no los toques ni los agregues.
- **Dependencias:** no agregues ninguna (ni edites `requirements*.txt`) sin anotarla en la bitácora y avisar a Jeremy.
- **Costo:** si la corrida supera **US$ 0.05**, o llevas más de ~25 iteraciones, detente y reporta. No reintentes en bucle.
- **Comandos:** en PowerShell, `& .venv\Scripts\python.exe …`, sin envolver en `powershell -Command`.

## El bucle (en este orden; no te saltes pasos)
1. **Lee el encargo** completo y anota la línea base: `& .venv\Scripts\python.exe -m pytest -q` y `& .venv\Scripts\python.exe -m ruff check .`
   (esperado: ruff limpio y **pytest todo en verde**).
2. **Implementa solo lo que pide el encargo**, dentro de su lista de archivos.
3. **Pruebas:** pytest y ruff. Si algo falla por tu cambio, corrígelo y repite. **Máximo 2 rondas de corrección** (ronda = corregir + volver a correr). Si tras la 2.ª sigue fallando: detente, **sin commit ni push**, y reporta.
4. **Revisión con agy** (otro modelo, solo lectura; **una sola por tarea**):
   ```powershell
   & scripts\revisar_con_agy.ps1 -EnSegundoPlano -Contexto "<objetivo de la tarea en una frase, sin secretos>"
   & scripts\revisar_con_agy.ps1 -Estado     # repite hasta que NO salga el código 10 (cada llamada espera hasta ~25 s)
   ```
   Si PowerShell se niega a ejecutar el script por la política de ejecución, usa `pwsh -NoProfile -ExecutionPolicy Bypass -File scripts\revisar_con_agy.ps1 <mismos parámetros>`.
   Por defecto revisa tus cambios sin subir (contra `origin/main`) más lo no commiteado. Códigos de salida de `-Estado`:
   **0** listo: lee `%TEMP%\agy_review\revision_agy.txt` · **10** sigue corriendo · **2** agy no instalado · **3** sin sesión · **4** sin cuota ·
   **5** posible secreto en el diff: **DETENTE, no hagas commit ni push** · **6** diff vacío · **7** agy falló o no respondió · **8** error del script o de git · **9** diff demasiado grande.
   Con 2, 3, 4, 6, 7, 8 o 9: **sigue sin revisión** y anótalo («revisión agy: no disponible, código N») en la bitácora y en el commit. No falsifiques una revisión.
   Si Nexo/Jeremy lo indican en el encargo (p. ej. por cuota), la revisión de agy se **omite** y se anota en la bitácora
   «revisión agy: omitida por indicación del encargo»; en ese caso no ejecutes `agy` ni este script.
5. **Filtra cada hallazgo de agy verificándolo contra el código real** (abre el archivo y la línea; no confíes en su descripción). Clasifícalo:
   - **Real:** ocurre con el código tal como está, en uso normal o con una entrada plausible. Su gravedad la juzgas tú: **alta** solo si pierde datos, corrompe estado,
     filtra secretos o cuesta dinero de verdad; **media** si falla de forma recuperable; **baja** el resto. agy suele **exagerar** la gravedad.
   - **Descartar:** teórico (exige condiciones que el código no produce), solo estilo o preferencia, ya cubierto por una prueba, o duplicado.
   - **Fuera de alcance:** real pero en un archivo que el encargo no lista: no lo toques; anótalo en la bitácora como sugerencia.
6. **Corrige los reales dentro del alcance.** Máximo **2 rondas en total** para esta fase. No pidas una segunda revisión a agy.
7. **Vuelve a correr pytest y ruff**, y luego la auditoría de secretos: `& .venv\Scripts\python.exe -m src.systems.radar.audit_secrets`.
   Si su salida contiene `POSIBLE SECRETO`: **no hagas commit ni push**; reporta archivo y línea (nunca el valor).
8. **Bitácora:** crea `docs/bitacora_cline/<NN>_<slug>.md` (NN = número del encargo) con: tarea; archivos; pruebas antes y después; estado de la revisión de agy
   (código, duración, cuota); tabla de hallazgos (hallazgo · gravedad según agy · veredicto real/descartado/fuera de alcance · motivo · acción); correcciones hechas;
   dependencias nuevas (ninguna, normalmente); costo estimado; pendientes para Jeremy.
9. **Cierre documental (en el MISMO commit que la bitácora):** actualiza `shared/ESTADO_PROYECTO.md`
   (roadmap y evidencia de la tarea cerrada) y `BACKLOG.md` (pendientes abiertos y recién cerrados).
   Sin esto el roadmap se queda atrás y el backlog miente: es el Bloque D de la auditoría del 14-dic.
   **Archivo de despachos por versión (S2.29b):** la versión vigente se fija de forma explícita en
   `src/core/config_archivo_despachos.json` (`version_vigente` = la entrada S2.x del changelog que se
   está cerrando; las sub-versiones a/b/c usan su entrada base). Cada cierre de despacho agrega su
   línea en `docs/archivo_despachos.md` y actualiza la celda `Corridas` de esa versión en el
   changelog; **este archivo cambia en cada cierre y entra en el commit de cierre del encargo**.
10. **Commit** (autor fijo; el mensaje va en un archivo fuera del repo, no en la línea de comandos):
   ```powershell
   git add <cada archivo del encargo> docs/bitacora_cline/<NN>_<slug>.md shared/ESTADO_PROYECTO.md BACKLOG.md
   git diff --cached --name-only        # debe listar SOLO esos archivos
   git -c user.name="Cline (agente IA de Jeremy Villanueva)" -c user.email="noreply@local" commit -F "$env:TEMP\cline_commit_msg.txt"
   ```
   Mensaje: primera línea `<ID del encargo>: <qué cambia>`; cuerpo: «Revisión agy: N hallazgos (o no disponible, código N). Corregidos: … Descartados: … (motivo). Fuera de alcance: …».
11. **Push y relevo:** confirma la rama (`git branch --show-current` debe ser la rama de tu PC, ej. `YOSI`/`PER0`, o `sesion/<slug>`) y sube
    con la guarda dura: `& scripts\push_rama_pc.ps1` (o cierra el relevo con `& scripts\sincronizar_pc.ps1 -Cierre`, que verifica, sube y gestiona el PR hacia `main` sin mergear).
    Si el shell se corta a los 30 s (el push corre pytest dentro), usa el modo desacoplado:
    `& scripts\push_rama_pc.ps1 -Desacoplado` devuelve al instante y el avance se lee con `& scripts\push_rama_pc.ps1 -Estado`.
    Solo la sesión raíz o el camino directo. Si falla, **no lo reintentes en bucle**: reporta el error (los commits quedan locales).
12. **Informe final** en el chat: archivos tocados, pytest y ruff antes/después, qué dijo agy, qué corregiste y qué descartaste (y por qué), hash del commit, si el push funcionó, y el costo.

## Skills de especialista (bajo demanda; no se cargan solos)
Los skills viven en `.cline/skills/<nombre>/SKILL.md` y **no** en `rules/` a propósito: las reglas se cargan siempre y gastan contexto
en cada tarea; los skills, no. Léelos **antes** de tocar esa tecnología con `Get-Content -Encoding UTF8 .cline\skills\<nombre>\SKILL.md`
(la carga automática de skills en la CLI no está verificada: léelos a mano).
- `python-pytest-ruff`: antes de correr o escribir pruebas, ejecutar ruff, o decodificar JSON.
- `openrouter`: antes de tocar código o configuración que llame a OpenRouter, presets, costos o errores 402/429.
- `bionic-local`: antes de tocar cualquier llamada al modelo local o su guardrail.
- `agy-antigravity`: antes del paso 4 (revisión con agy) o si el script devuelve códigos 3, 4, 7.
- `cline-cli`: antes de escribir reglas, skills o comandos que lancen la CLI, o si una sesión se corta.
- `sqlite`: antes de tocar código que abra bases SQLite.

## Etapa 2 (SIGUIENTE; todavía NO implementada: no la hagas)
Hoy **Nexo** escribe los archivos de encargo y Jeremy aprueba el alcance. La Etapa 2 será que **tú escribas tus propios archivos de encargo**
(alcance, archivos, criterios de aceptación y pruebas) a partir de un objetivo de Jeremy, y que él solo los apruebe; así Cline reemplazaría a Nexo como orquestador.
Mientras tanto: **no escribas encargos, no los ejecutes por tu cuenta, no cambies estas reglas.** Si ves una mejora a este flujo, proponla en la bitácora.

