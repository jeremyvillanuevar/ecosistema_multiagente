---
tipo: referencia
estado: vigente
fecha: 2026-12-30
tema: Runbook unico de despliegue en una PC nueva
resumen: Guia unica paso a paso para levantar Ecosistema_Multiagente en una PC Windows nueva (prerrequisitos, repo, .venv, .env, Cline y MCP, buzon Telegram opcional y verificacion final).
---

# RUNBOOK · Despliegue completo en una PC nueva

Este documento es el **único punto de entrada paso a paso** para desplegar
`Ecosistema_Multiagente` en una PC Windows nueva desde cero. No dupliques estos pasos en otros
runbooks; `docs/runbooks/RUNBOOK_USUARIO.md` §6 enlaza aquí como única fuente de verdad.

## Checklist rápida

```text
[ ] a) Prerrequisitos instalados: git, Python 3.13+, agy, Cline (VS Code / Cline CLI), gh CLI
[ ] b) Repo clonado desde main y rama de la PC creada (ej. YOSI, PER0 o <NOMBRE_PC>)
[ ] c) .venv creado e instalado desde requirements.txt
[ ] d) .env copiado desde la carpeta privada externa y rutas locales verificadas por PC
[ ] e) Archivos de Cline presentes y MCP ecosistema-despacho registrado (4 tools autoApprove)
[ ] f) Tarea programada opcional EcosistemaBuzonOrdenes evaluada (sin autoarranque; SOLO 1 PC a la vez)
[ ] g) Repo privado opcional de código genealogia-familiar preparado (--con-genealogia, opt-in)
[ ] h) Verificación final completa en verde (incl. prueba humo del servidor MCP)
```

---

## a) Prerrequisitos

Instala o confirma la disponibilidad de estas herramientas en la PC nueva:

| Herramienta | Verificación | Notas |
| :--- | :--- | :--- |
| `git` | `git --version` | Configura identidad local con `git config user.name` y `git config user.email`. |
| Python 3.13+ | `py -0p` | Recomendado Python 3.14 (alineado con CI y `ruff.toml`); 3.13+ aceptado. |
| `agy` (Antigravity CLI) | `agy --version` | Tras instalar, autentica con `agy login`. El script `despliegue_ambiente --aplicar` agrega `%LOCALAPPDATA%\agy\bin` al `PATH` del usuario si falta. |
| Cline (VS Code / Cline CLI) | `cline --version` | Tras instalar, autentica con `cline auth` (interactivo; sin pasar llaves por línea de comando). |
| `gh` CLI | `gh --version` | Necesario para revisar/fusionar PRs (`gh auth login`). |

---

## b) Clonar el repositorio y elegir rama

```powershell
git clone <URL_DEL_REPO> Ecosistema_Multiagente
Set-Location "<RUTA_REPO>"
git switch -c <NOMBRE_PC>        # patron ^[A-Z][A-Z0-9]{1,15}$, ej. YOSI o PER0
git push -u origin <NOMBRE_PC>
```

**Política de ramas y relevo entre PCs (resumen, `docs/POLITICA_RAMAS.md`):**

- `main`: única rama principal; solo entra por PR con CI en verde (`gh pr merge --merge`, sin
  borrar ramas). Nunca push directo ni `--force`.
- Cada PC trabaja en su propia rama corta en mayúsculas: hoy `YOSI` (laptop `YOSI-LAPTOP`) y
  `PER0` (PC `PER02400091`).
- `semana2`, `PER1` y `version-unificada`: **históricas**; no se trabaja ni se publica en ellas,
  pero no se borran.
- Relevo entre PCs: al empezar `.\scripts\sincronizar_pc.ps1 -Inicio` (`git fetch` + traer
  `origin/main` a la rama de la PC); al terminar `.\scripts\sincronizar_pc.ps1 -Cierre` (checks +
  push con `scripts/push_rama_pc.ps1` + PR a `main`, sin merge automático).
- Usa un commit por trabajo cerrado, `git add` por nombre de archivo y nunca `--force`.
- El repo privado de código `genealogia-familiar` sigue el mismo esquema de relevo por PC; el
  detalle operativo está en la subsección «Flujo de ramas de `genealogia-familiar`» de la
  sección **g)** de este runbook.

---

## c) Crear `.venv` e instalar dependencias

El entorno virtual `.venv/` es **local y desechable** (no se versiona ni se copia entre PCs).

```powershell
py -3.14 -m venv .venv   # o `py -3.13 -m venv .venv` si usas 3.13
& .venv\Scripts\python.exe -m pip install --upgrade pip
& .venv\Scripts\python.exe -m pip install -r requirements.txt
```

---

## d) Configurar `.env` desde la carpeta privada externa

Los **secretos compartidos** (llaves LLM, Telegram, Google Drive API / rclone) viven en un
`.env` maestro en una carpeta privada externa (Drive sin compartir), nunca en Git.

Ejecuta el bootstrap indicando la carpeta (o archivo) donde reside ese `.env`:

```powershell
& .venv\Scripts\python.exe -m src.core.despliegue_ambiente --aplicar --env-origen "<RUTA_CARPETA_PRIVADA_ENV>"
```

- También puedes definir `ECOSISTEMA_ENV_ORIGEN` con la ruta a la carpeta o al archivo `.env`.
- **Si el `.env` del repo ya existe, NO se recrea ni se sobrescribe** (tanto `--check` como
  `--aplicar` informan explícitamente `.env ya existe`).
- **Sin `--forzar-env` (fusión aditiva de claves faltantes):** si `.env` ya existe y pasas
  `--env-origen` (o `ECOSISTEMA_ENV_ORIGEN`), `--aplicar`:
  - agrega **solamente** las claves que faltan en el `.env` del repo tomándolas del origen;
  - **no modifica** ningún valor ni línea existente, **incluso si el valor existente está vacío**;
  - si no hay claves faltantes, **no reescribe** el archivo;
  - informa **solo los nombres** de las claves agregadas, nunca sus valores;
  - **no copia** las rutas locales por PC (`GENEALOGIA_ROOT`, `GENEALOGIA_DIR`,
    `GENEALOGIA_REPO_DIR`) desde el origen, para evitar copiar rutas ajenas de otra PC.
- **Con `--forzar-env`:** sí se sobrescribe `.env` con el contenido del origen, **preservando** los
  valores locales de `GENEALOGIA_ROOT`, `GENEALOGIA_DIR` y `GENEALOGIA_REPO_DIR` si el `.env` de
  origen las trae vacías o ausentes.
- En modo solo lectura, `--check --env-origen "<RUTA_CARPETA_PRIVADA_ENV>"` informa si `.env` ya
  existe y lista los nombres de las claves faltantes (sin valores ni modificaciones).
- Configura las tres rutas `GENEALOGIA_*` **por PC** (rutas cortas, límite Windows
  `MAX_PATH < 260`) para no mezclar letras de unidad entre equipos.
- Si prefieres crearlo manualmente, copia `.env.example` a `.env` y completa las claves locales
  (incluyendo la sección opcional `GDRIVEAPIJSON`, `GDRIVEAPICLIENTID`, `GDRIVEAPISECRET`).
- **Seguridad:** nunca commitees `.env`, nunca compartas la carpeta privada y nunca imprimas
  valores de `.env` en consola, logs o chats. Política de llaves: `shared/RUNBOOK_LLAVES_POR_PROPOSITO.md`.

---

## e) Archivos de Cline y servidor MCP `ecosistema-despacho`

### Archivos de Cline versionados en el repo

Al clonar el repositorio ya quedan disponibles (y `despliegue_ambiente --check` los reporta en el
paso informativo `archivos_cline`):

- `.clinerules` — reglas raíz de enrutamiento, seguridad y vía de despacho obligatoria.
- `.clineignore` — exclusiones para el contexto de Cline.
- `.cline/rules/` — reglas de memoria y flujo autónomo (`00-memoria.md`, `flujo_autonomo.md`).
- `.cline/hooks/PreToolUse.py` — hook fail-closed de barrera de comandos.
- `.cline/skills/` — habilidades locales de Cline para el ecosistema.

### Registro del servidor MCP

Al ejecutar:

```powershell
& .venv\Scripts\python.exe -m src.core.despliegue_ambiente --aplicar
```

se registra (o actualiza de forma idempotente) la entrada `ecosistema-despacho` en:

```text
%USERPROFILE%\.cline\data\settings\cline_mcp_settings.json
```

con `autoApprove` asegurando las **4 herramientas** (sin perder otras herramientas que el usuario
ya tuviera aprobadas):

- `estado_bolsas`
- `despachar_y_esperar`
- `despachar_async`
- `estado_despacho`

Referencia sin rutas personales: [`docs/runbooks/cline_mcp_settings.example.json`](../docs/runbooks/cline_mcp_settings.example.json).

---

## f) Tarea programada opcional `EcosistemaBuzonOrdenes` (buzón Telegram)

> **Advertencia crítica:** ejecuta el bot de Telegram en **SOLO UNA PC a la vez**. Si dos equipos
> corren long-polling con el mismo token, Telegram devuelve `409 Conflict` y ambos pierden
> mensajes. **No se crea automáticamente** durante `despliegue_ambiente --aplicar` sin el flag
> opt-in `--con-bot-telegram`.

### Opción integrada en el despliegue (recomendada)

En **la única PC** que ejecutará el buzón (con `TELEGRAM_BOT_TOKEN` y `TELEGRAM_CHAT_ID`
definidos en `.env`), añade `--con-bot-telegram` a `--aplicar`:

```powershell
& .venv\Scripts\python.exe -m src.core.despliegue_ambiente --aplicar --con-bot-telegram
```

- Es **idempotente**: registra la tarea de Windows `EcosistemaBuzonOrdenes` **sin trigger de inicio
  de sesión** (`Interactive`, `RunLevel Limited`, sin elevación), directorio de trabajo = raíz del
  repo, acción idéntica a la existente:
  `powershell.exe -NoProfile -WindowStyle Hidden -Command "& '<RUTA_REPO>\.venv\Scripts\python.exe' -m src.core.buzon_ordenes iniciar"`,
  y la **inicia explícitamente** en ese momento.
- **Ya NO arranca sola al iniciar sesión** (commit `628ecb6`). Esto evita conflictos `409 Conflict`
  entre PCs. El control entre equipos se hace en el relevo:
  - `scripts\sincronizar_pc.ps1 -Inicio` **habilita e inicia** la tarea en la PC actual (si existe).
  - `scripts\sincronizar_pc.ps1 -Cierre` la **detiene y deshabilita** al final del cierre (tras
    verificar y subir).
- Si la tarea **ya existe**, `--con-bot-telegram` la **actualiza y reinicia** (sin trigger de inicio
  de sesión) para que cargue el código nuevo.
- `--con-bot-telegram` solo es válido junto con `--aplicar`. Fuera de Windows se reporta de forma
  informativa sin modificar nada.

### Desactivar en la PC antigua (antes de migrar)

```powershell
Stop-ScheduledTask -TaskName EcosistemaBuzonOrdenes
Disable-ScheduledTask -TaskName EcosistemaBuzonOrdenes
# Opcional, si quieres eliminarla por completo:
# Unregister-ScheduledTask -TaskName EcosistemaBuzonOrdenes -Confirm:$false
```

### Reiniciar y verificar

```powershell
# Reiniciar manualmente para cargar código nuevo (la tarea no arranca sola al iniciar sesión):
Stop-ScheduledTask -TaskName EcosistemaBuzonOrdenes
Enable-ScheduledTask -TaskName EcosistemaBuzonOrdenes
Start-ScheduledTask -TaskName EcosistemaBuzonOrdenes

# Verificar estado en Windows:
Get-ScheduledTask -TaskName EcosistemaBuzonOrdenes | Select-Object TaskName, State
Get-ScheduledTaskInfo -TaskName EcosistemaBuzonOrdenes | Select-Object LastRunTime, LastTaskResult

# Verificar desde el bootstrap (solo lectura; muestra si existe, corriendo/detenida,
# y si TELEGRAM_BOT_TOKEN y TELEGRAM_CHAT_ID están definidas o vacías, nunca sus valores):
& .venv\Scripts\python.exe -m src.core.despliegue_ambiente --check
```

### Alternativa manual (helper existente)

Si prefieres gestionar la tarea sin `despliegue_ambiente`:

```powershell
.\scripts\registrar_buzon_autoarranque.ps1 -Registrar   # registra sin trigger de inicio de sesión
.\scripts\registrar_buzon_autoarranque.ps1 -Estado
.\scripts\registrar_buzon_autoarranque.ps1 -Quitar
```

Más detalle operativo en `shared/RUNBOOK_BUZON_ORDENES.md`.

---

## g) Repo privado opcional de código `genealogia-familiar` (`--con-genealogia`)

Al desplegar una PC que también necesite el repo privado de código
`jeremyvillanuevar/genealogia-familiar`, usa el flag **opt-in** `--con-genealogia` (commit
`de4705d`):

```powershell
# Aplicar (opt-in):
& .venv\Scripts\python.exe -m src.core.despliegue_ambiente --aplicar --con-genealogia

# Solo lectura (no clona, no pull, no edita .env):
& .venv\Scripts\python.exe -m src.core.despliegue_ambiente --check --con-genealogia

# Cambiar la ruta de destino:
& .venv\Scripts\python.exe -m src.core.despliegue_ambiente --aplicar --con-genealogia --genealogia-repo-dir "C:\Proyectos\genealogia-familiar"
```

**Qué hace `--aplicar --con-genealogia`:**

- Si la carpeta de destino **no existe**, clona `jeremyvillanuevar/genealogia-familiar` en
  `C:\Proyectos\genealogia-familiar` (o en la ruta indicada con `--genealogia-repo-dir`).
- Si la carpeta **ya existe**, ejecuta `git pull --ff-only`; **no toca nada** si hay cambios locales
  o si la carpeta no es un repositorio git.
- Crea el entorno virtual (`.venv`) e instala dependencias **solo si** el repo tiene
  `requirements.txt` o `pyproject.toml` (hoy no tiene).
- Fija `GENEALOGIA_REPO_DIR` en el `.env` de la PC **solo si falta o está vacía**; **nunca
  sobrescribe** un valor existente.

> **Privacidad:** `jeremyvillanuevar/genealogia-familiar` es **solo código** y debe mantenerse con
> **0 datos familiares en GitHub**. Los datos genealógicos viven exclusivamente en Drive / carpeta
> local (definida por `GENEALOGIA_ROOT` en `.env`).

### Flujo de ramas de `genealogia-familiar`

`main` es la **versión completa** del repo privado de código. Cada PC trabaja además en su propia
rama, ambas publicadas en GitHub desde `b754b08`:

- `PER0` → PC `PER02400091`.
- `YOSI` → laptop `YOSI-LAPTOP`.

**Para empezar a trabajar en una PC:** doble clic en `C:\Proyectos\genealogia-familiar\actualizar_app.bat`.
El script hace `git fetch` + `git merge --ff-only origin/main` sobre la rama de esa PC, sin pisar
cambios locales (si Git no puede completar el fast-forward, se detiene y avisa).

**Al cerrar la jornada:** commit + push de la rama de la PC, PR de esa rama hacia `main` y merge
normal con las pruebas en verde. Nunca `force-push`; nunca se borran ramas.

**Detalle completo:** `docs/POLITICA_RAMAS.md` dentro del propio repo `genealogia-familiar`.

**Primer arranque en una PC nueva:** después de
`despliegue_ambiente --con-genealogia`, verifica que ese repo esté en la rama de la PC
(`git branch --show-current`). `YOSI-LAPTOP` todavía está en `main` y debe cambiar a `YOSI` la
próxima vez que se encienda. La rama `pc-per0-b144` es **solo un respaldo** de commits que ya están
en `main`: no se trabaja en ella.

**Dueño:** `Aula` es dueño de `genealogia-familiar` y de los merges del relevo `YOSI` <-> `PER0`
para ambos repos (desde 30-dic-2026). `Nexo` es dueño de arquitectura/SSOT/FinOps/runbook/bot de
Telegram.

---

## h) Checklist de verificación final

Ejecuta estas comprobaciones desde la raíz del repo:

```powershell
& .venv\Scripts\python.exe -m src.core.despliegue_ambiente --check
& .venv\Scripts\python.exe -m pytest -q
& .venv\Scripts\python.exe -m ruff check src
& .venv\Scripts\python.exe -m src.core.candado_ssot --check
& .venv\Scripts\python.exe -m src.core.skillopt_gobierno --check
& .venv\Scripts\python.exe -m src.core.gen_indice_docs --check
```

**Prueba humo del servidor MCP** (verifica respuesta JSON-RPC `tools/list` sin lanzar agentes):

```powershell
'{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{}}' | & .venv\Scripts\python.exe -m src.core.mcp_despacho
```

Debe devolver una línea JSON con las 4 herramientas: `despachar_y_esperar`, `estado_bolsas`,
`despachar_async` y `estado_despacho`.

### Pasos de autenticación local (por PC)

```powershell
agy login
cline auth
gh auth login
```

Al dar de baja un equipo anterior, revoca las claves de API asociadas a ese equipo en tu
proveedor.
