---
tipo: referencia
estado: vigente
fecha: 2026-12-29
tema: Runbook del usuario (desplegar, lanzar, vigilar y cerrar)
resumen: Guia canonica end-to-end para migrar o levantar el ecosistema en Windows, lanzar y vigilar encargos por MCP o CLI, leer codigos de salida y cerrar en la rama de la PC con PR a main.
---

# Runbook del usuario: lanzar, vigilar y cerrar un encargo

Documento para **una persona** que opera este repositorio. No es la conducta de un rol
(eso es `src/skills/*/SKILL.md`) ni una norma de operación del ecosistema (eso es
`shared/PROTOCOLOS_OPERATIVOS.md`): es el "cómo se hace" de cada día.

> **Ver también** (este runbook **no** repite su contenido):
> `shared/RUNBOOK_MODELO_SESION_RAIZ.md` (por qué la raíz corre con el modelo del SSOT y cómo
> verificarlo), `shared/RUNBOOK_LLAVES_POR_PROPOSITO.md` (qué llave usa cada propósito),
> `shared/RUNBOOK_BUZON_ORDENES.md` (órdenes asíncronas),
> `shared/RUNBOOK_PUBLICACION_GITHUB.md` (publicación), `shared/PROTOCOLOS_OPERATIVOS.md` (normas de
> operación) y `docs/POLITICA_RAMAS.md` (ramas y cierre).

## 1. Qué es esto y quién hace qué

Este repositorio despacha **encargos** a **roles** especializados; cada rol corre con un modelo
fijado por el SSOT (`src/core/config_roles_modelos.json`) y solo escribe en su frontera. Una
frase por rol:

| Rol | En una frase |
| :--- | :--- |
| `despachador` | Abre encargos, orquesta el turno y cierra con la compuerta de calidad. |
| `arquitecto-ecosistema` | Decide estructura, gobernanza de código y seguridad de los agentes. |
| `programador` | Escribe el código (`src/systems/**`, `scripts/**`, pruebas) y lo deja pasando. |
| `documentador` | Redacta y mantiene `docs/**`, los runbooks y los índices. |
| `investigador-ia` | Evalúa herramientas y modelos; escribe en `docs/investigacion/**`. |
| `control-costos` | Vigila gasto, procedencia de modelos y auditorías (`docs/auditorias/**`). |
| `consulta-genealogia` | Consulta la genealogía en **solo lectura**. |
| `admin-genealogia` | Único escritor del workspace de genealogía, vía scripts. |

La **matriz completa** (dominio, solo lectura, qué escribe y qué no, y qué exige aprobación) se
lee en `shared/REGISTRO_ROLES.md` § «Fronteras de escritura». **No se copia aquí**: se desfasa.

## 2. Lanzar un encargo

> **Vía preferida:** si el servidor MCP `ecosistema-despacho` está disponible, se despacha con la
> tool `despachar_y_esperar` (§3.1), no con la CLI. Lo que sigue es la vía CLI, que es el
> **respaldo**.

Siempre con el intérprete del entorno virtual del repo (PowerShell):

```powershell
& .venv\Scripts\python.exe -m src.core.<modulo> ...
```

### 2.1 Sesión raíz (topología A: el rol corre a profundidad 0 y puede despachar)

```powershell
& .venv\Scripts\python.exe -m src.core.sesion_raiz --rol <rol> --task-file "<ruta>" --flujo "<ID>" --espera 18
```

- `--rol` es obligatorio y es un ID del SSOT (`shared/REGISTRO_ROLES.md`).
- `--task` y `--task-file` son **excluyentes**: el archivo se convierte en el texto del encargo.
- Respeta el tope de costo, iteraciones y minutos **del rol**; `--tope-usd`, `--max-iteraciones`,
  `--max-minutos` y `--tope-flujo-usd` los sobreescriben, y un override se avisa en el log.

### 2.2 Un solo salto (sin árbol debajo)

```powershell
# rol explícito
& .venv\Scripts\python.exe -m src.core.delegacion --agent <rol> --task-file "<ruta>" --detach --espera 18

# rol inferido por significado a partir de la consulta
& .venv\Scripts\python.exe -m src.core.delegacion --auto --task "<consulta>" --detach --espera 18
```

- **`--task-file` exige `--agent`**: con `--auto` la consulta no estaría dentro de la tarea y el
  ruteo elegiría mal, así que el programa lo rechaza.
- **`--detach`** es lo normal, no un extra: el shell de Cline Desktop corta a ~30 s y un hijo puede
  tardar más. `--detach` espera como máximo `--espera` segundos (18 por defecto) y, si el hijo sigue
  vivo, **devuelve el control** con la ruta de salida y la clave para vigilarlo (§3).
- **`--dry-run`** no ejecuta nada: imprime el comando que construiría. Úsalo para comprobar rol,
  modelo y ruta antes de gastar una llamada.
- `--force` ignora la idempotencia (por defecto, el mismo despacho completado hace menos de 300 s
  no se repite). `--act` cambia el modo (yolo → act).

## 3. Despachar y vigilar sin bloquear

Un hijo puede tardar más que el corte de ~30 s del shell de Cline Desktop. Hay **dos vías**: la
**preferida** (§3.1, tool MCP) y el **respaldo** (§3.2, CLI). Las dos dejan el mismo rastro en
`logs/` (§5.1).

### 3.1 Vía preferida: servidor MCP `ecosistema-despacho`

Si el servidor MCP `ecosistema-despacho` está disponible en la sesión (lo instala y lo verifica
`python -m src.core.despliegue_ambiente`, §6), la regla única es: con el MCP ecosistema-despacho disponible, usar despachar_async + estado_despacho para despachos largos (vuelve al instante con dispatch_id) y despachar_y_esperar para tareas cortas; CLI delegacion como respaldo.

- la espera ocurre **dentro de la llamada**, en Python (`detach=False`): no hay sondeo, ni
  `--monitor`, ni keep-alive; la tool devuelve el veredicto con `completado`, `estado`, `respuesta`
  y el cierre.
- `timeout_s` es una **ventana dura**: al vencer se mata al hijo y el cierre queda
  `detenido_por_tiempo`. Debe cubrir el `max_minutos` del rol y **no pasar de 1500** aunque el
  esquema admita más, porque el cliente MCP corta a 1800.
- Por esta vía **no existe** el estado «sigue en segundo plano»: `completado: false` ya es un
  veredicto (`fallido`, `detenido_por_tope`, `detenido_por_tiempo`, `procedencia_rechazada`,
  `requiere_validacion_usuario`, `bloqueado_por_presupuesto`). Se lee `estado`/`motivo_fallo`/
  `respuesta` y se reporta; **no se re-despacha** (la idempotencia y el lock lo bloquearían igual).
- El MCP **no acepta `--task-file`**: se le pasa como `task` la frase-puntero al archivo del
  encargo.
- La tool despacha con la profundidad del proceso del servidor MCP (0 → hijo **hoja** en
  profundidad 1), así que **no sustituye a `sesion_raiz`** (§2.1), que sigue siendo el lanzador de
  una raíz de profundidad 0.
- La norma que la manda es `.clinerules` § «VÍA DE DESPACHO OBLIGATORIA» (manda sobre cualquier otra
  regla) y el detalle del circuito está en `.cline/rules/flujo_autonomo.md`.

### 3.2 Respaldo: `--detach` y monitor desacoplado

La vía CLI se usa **solo** si la tool no existe en la sesión, el servidor está caído/deshabilitado
o la tool devuelve un **error de infraestructura**. Un veredicto de negocio (§3.1) **no** es motivo
de respaldo. Antes de bajar, mira el ledger para no duplicar el gasto
(`--monitor "<salida>" --estado` o `presupuesto reporte`).

Si el JSON del despacho trae `"completado": false`, el hijo sigue corriendo. No se vuelve a
lanzar: se vigila.

```powershell
# 1) UNA sola vez: lanza el vigilante en segundo plano y escribe logs/deleg_<tag>.monitor.json
& .venv\Scripts\python.exe -m src.core.delegacion --monitor "<salida>" --desacoplado

# 2) las veces que haga falta: consulta instantánea del estado
& .venv\Scripts\python.exe -m src.core.delegacion --monitor "<salida>" --estado --intervalo 2
& .venv\Scripts\python.exe -m src.core.delegacion --monitor "<salida>" --estado --intervalo 3
& .venv\Scripts\python.exe -m src.core.delegacion --monitor "<salida>" --estado --intervalo 2.5
```

- `<salida>` es la ruta que devolvió el despacho (`logs/deleg_<tag>.out.json`).
- `--estado` vuelve **al instante**: `en_curso` mientras el hijo vive, o el objeto final con
  `completado`/`respuesta` cuando ya cerró.
- **Varía `--intervalo`** entre consultas: comandos idénticos repetidos disparan el guard anti-bucle
  del arnés y piden intervención del usuario.
- `--espera-total` (1500 s por defecto) limita cuánto espera el vigilante desacoplado.
- `--compacto` imprime una sola línea JSON corta en vez del JSON indentado.
- `--clave` es opcional: si no la pasas, se deriva de la ruta de salida.

**Prohibido** (las tres formas de quedarse colgado):

1. El monitor **bloqueante** (`--monitor` sin `--desacoplado` y sin `--estado`): el shell corta a
   ~30 s y se pierde la vigilancia.
2. **Repetir el despacho** porque "tarda mucho": duplica el gasto y choca con la idempotencia.
3. Vigilar con `Start-Sleep` + `Get-Content`/`tail` en bucle: son comandos idénticos y el guard
   anti-bucle los corta.

## 4. Códigos de salida

Los emite `src/core/delegacion.py::_main`. La sesión raíz usa los **mismos números** para 2, 4, 5 y
6 (no aplican 3, 7 ni 8: la raíz no pasa por idempotencia ni por el lock de un salto).

| rc | Significado | Qué hacer |
| :--- | :--- | :--- |
| 0 | Éxito (o `--dry-run`) | Nada; lee el JSON de salida. |
| 2 | Configuración o modelo inválido (también bolsa/motor, o sesión raíz bloqueada por profundidad) | Revisa el rol, la bolsa y los argumentos; no se lanzó nada. |
| 3 | Despacho **omitido por idempotencia** | Ya se completó hace menos de 300 s. Reusa el resultado o pasa `--force`. |
| 4 | **Presupuesto** agotado (por despacho o por flujo acumulado) | No se lanzó nada: sube el tope o cierra el flujo antes de seguir. |
| 5 | **Procedencia rechazada** (el modelo ejecutado no es el del rol) | Fallo duro, aunque el hijo devolviera 0: revisa `logs/model_provenance.jsonl`. |
| 6 | Fallo de **llave o propósito** | Falta la llave del propósito pedido; mira `shared/RUNBOOK_LLAVES_POR_PROPOSITO.md`. |
| 7 | **Concurrencia**: otro despacho tiene el workspace | En serie: espera a que termine el que corre. |
| 8 | **Ruteo empatado**: `--auto` no pudo decidir | Pide validación al usuario o repite con `--agent <rol>`. |

## 5. Rastros y cierre

### 5.1 Dónde queda todo (todo en `logs/`)

| Archivo | Qué contiene |
| :--- | :--- |
| `logs/deleg_<tag>.out.json` | Salida del hijo (la respuesta y el `returncode`). |
| `logs/deleg_<tag>.meta.json` | Con qué se lanzó: `agent_id`, `provider`, `model`, `motor`, `bolsa_id`, `clave`, `flujo`, `tope_usd`, `max_iteraciones`, `pid`, `ts`. |
| `logs/deleg_<tag>.err.txt` | Stderr del hijo. |
| `logs/deleg_<tag>.cierre.json` | Cierre: estado y procedencia. |
| `logs/deleg_<tag>.monitor.json` | Lo que escribe el vigilante desacoplado (`estado`, `completado`, `respuesta`, `costo_usd`, `iteraciones`, `procedencia`). |
| `logs/delegacion_idempotencia.jsonl` | Ledger de idempotencia: `clave`, `ts`, `estado`, `agent_id`, `model`, `costo_usd`. |
| `logs/alertas_despachos.jsonl` | Alertas de despacho. |
| `logs/model_provenance.jsonl` | Procedencia: qué modelo corrió de verdad en cada despacho. |
| `logs/delegacion_workspace.lock.json` | Lock que serializa los despachos del workspace. |

> `logs/ledger_despachos.jsonl` **no existe**: el ledger real es `logs/delegacion_idempotencia.jsonl`.

### 5.2 Cómo se cierra

1. **Rama:** se trabaja en la rama de tu PC (`YOSI`, `PER0` o nombre corto en mayúsculas
   `^[A-Z][A-Z0-9]{1,15}$`). `semana2`, `PER1` y `version-unificada` son **históricas**: no se
   trabaja ni se publica en ellas, pero no se borran.
2. **Commit por nombre:** `git add <archivo>` uno por uno; nunca `-A` ni `.`. Un commit = un trabajo
   cerrado. Sin `--force`, sin `reset --hard`, sin reescribir historia.
3. **Compuerta** antes de publicar (todas en verde):

   ```powershell
   & .venv\Scripts\python.exe -m src.core.memoria_check --check
   & .venv\Scripts\python.exe -m src.core.gen_indice_docs --check
   & .venv\Scripts\python.exe -m src.systems.radar.audit_secrets
   & .venv\Scripts\python.exe -m pytest -q
   & .venv\Scripts\python.exe -m ruff check .
   ```

4. **Publicación y relevo entre PCs:** sube con `.\scripts\push_rama_pc.ps1` o cierra el relevo
   con `.\scripts\sincronizar_pc.ps1 -Cierre` (checks + push + PR a `main`, sin merge). El paso a
   `main` va siempre por **PR con CI en verde** (`gh pr merge --merge`, sin borrar ramas).
   Al empezar en una PC ejecuta `.\scripts\sincronizar_pc.ps1 -Inicio`.
5. **Árbol limpio** al cerrar (`git status --porcelain` vacío). Si hay trabajo de otra sesión en el
   árbol, **no se commitea**: se reporta.

La doctrina completa (worktree por sesión, merge `--no-ff`, transición) está en
`docs/POLITICA_RAMAS.md` y se verifica con `python -m src.core.politica_ramas --check`.

> Nota de entorno: si `git` no está en el `PATH` de la sesión, los scripts lo resuelven por ruta
> (`src/core/git_bin.py`); no hace falta arreglar el `PATH`.

## 6. Despliegue en un ambiente nuevo

La **única fuente de verdad** para levantar o migrar el ecosistema en una PC Windows nueva desde
cero vive en [`shared/RUNBOOK_REDESPLIEGUE.md`](../../shared/RUNBOOK_REDESPLIEGUE.md).

Resumen rápido:

1. Instala prerrequisitos (`git`, Python 3.13+, `agy`, Cline, `gh`).
2. Clona el repositorio desde `main`, crea tu rama de PC (`git switch -c <NOMBRE_PC>` y
   `git push -u origin <NOMBRE_PC>`) y crea `.venv` desde `requirements.txt`.
3. Ejecuta el bootstrap con tu `.env` privado externo:

   ```powershell
   & .venv\Scripts\python.exe -m src.core.despliegue_ambiente --aplicar --env-origen "<RUTA_CARPETA_PRIVADA_ENV>"
   ```

4. Revisa la sección de archivos de Cline, el servidor MCP `ecosistema-despacho` (4 herramientas
   en `autoApprove`), la tarea opcional `EcosistemaBuzonOrdenes` (solo 1 PC a la vez) y la
   checklist de verificación final directamente en
   [`shared/RUNBOOK_REDESPLIEGUE.md`](../../shared/RUNBOOK_REDESPLIEGUE.md).

## Fechas y horas (America/Lima, UTC-5)

Toda fecha u hora escrita o mostrada por el ecosistema usa hora de Lima (`America/Lima`, UTC-5)
a través del helper central `src/core/tiempo_lima.py` (Python) y `scripts/tiempo_lima.ps1`
(PowerShell). Los metadatos técnicos internos en UTC (p. ej. timestamps de almacenamiento de
despachos o sellos internos) solo se convierten a Lima al mostrarse a personas.

La prueba estática `src/core/test_tiempo_estatico.py` verifica esta regla automáticamente en CI
(`pytest`) sobre todo el código Python y `scripts/*.ps1`.

## 7. Mantenimiento de este runbook

- Ficha YAML obligatoria (la de arriba) para que `python -m src.core.gen_indice_docs` genere su
  entrada en `INDICE.md`. El `tipo` válido para un runbook es **`referencia`**: `gen_indice_docs`
  solo acepta `norma`, `referencia`, `bitacora`, `auditoria`, `encargo`, `propuesta`.
- Actualizarlo **cuando cambie un flag o un paso**, no cuando cambie la prosa. Compuerta:
  `python -m src.core.gen_indice_docs --check` y `python -m src.core.memoria_check --check`.
- Nunca pegar valores de `.env` ni nombres de variables de entorno: las llaves y los propósitos se
  consultan en `shared/RUNBOOK_LLAVES_POR_PROPOSITO.md`.
- Ejemplos sin datos familiares reales.
- Este documento **enlaza**; no duplica `shared/REGISTRO_ROLES.md` (matriz de roles) ni
  `shared/PROTOCOLOS_OPERATIVOS.md` (normas de operación).
