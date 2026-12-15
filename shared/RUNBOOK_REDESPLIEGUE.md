---
tipo: referencia
estado: vigente
fecha: 2026-12-12
tema: Runbook: redespliegue del entorno
resumen: Reconstruir el entorno en una maquina nueva sin versionar el venv (SSOT de entorno y dependencias).
---

# RUNBOOK · Redespliegue del Ecosistema Multiagente

> Autor: `arquitecto-ecosistema`. Fecha: 2026-12-06.
> Objetivo: reconstruir el entorno en una máquina nueva (o recuperar tras daño) **sin** versionar el venv.
> Ver también: `shared/PROTOCOLOS_OPERATIVOS.md` §7, `shared/ontologia_ecosistema.md`, `shared/GLOSARIO_MULTIAGENTE.md`.

## 0. Principio (SSOT de entorno)

- El **código** vive en **git**.
- Las **dependencias** se declaran en `requirements.txt` (SSOT reproducible, versiones pinneadas).
- El **venv** (`.venv/`) es **local y desechable**: NO se versiona; se **recrea** desde `requirements.txt`.
- Los **secretos** viven en `.env` (NO en git); el corpus de genealogía se resuelve por `GENEALOGIA_ROOT` (`.env`).

## 1. Qué SÍ y qué NO va en git

| Artefacto | ¿En git? | Nota |
| :--- | :--- | :--- |
| Código (`src/`, `shared/`) | ✅ Sí | Fuente de verdad. Las pruebas viven dentro de `src/**/test_*.py` (S2.28). |
| `requirements.txt` | ✅ Sí | Pinneado; SSOT de dependencias. |
| `.clinerules`, `.gitignore`, `ruff.toml`, `pytest.ini` | ✅ Sí | Gobernanza. |
| `.env` | ❌ No | Secretos + `GENEALOGIA_ROOT`. Se copia aparte. |
| `.venv/` | ❌ No | Ignorado en `.gitignore:5`; se recrea. |
| `logs/*.jsonl`, `*.db`, `local/`, `Reciclaje_Ecosistema/` | ❌ No | Ruido/artefactos locales. |

## 2. Precondiciones

- **Windows + PowerShell** (usar cmdlets nativos; prohibido `dir /s /b`, `/s`, `/b`, `for /f` — ver §7 de PROTOCOLOS).
- **Python del sistema 3.14.x** (aquí `C:\Users\<user>\AppData\Local\Python\pythoncore-3.14-64`).
- **Cline CLI** instalado (`%LOCALAPPDATA%\Cline\cline-cli.exe`).
- Copia del **`.env`** (con `GENEALOGIA_ROOT` y llaves de proveedores).
- Acceso al **corpus GEDCOM** en la ruta de `GENEALOGIA_ROOT`.

## 3. Procedimiento (paso a paso)

```powershell
# 0) Clonar el repo (sin venv: no está versionado)
git clone <url-del-repo> Ecosistema_Multiagente
Set-Location 'C:\Proyectos\Ecosistema_Multiagente'

# 1) Restaurar secretos (NO están en git). Crear/pegar .env con GENEALOGIA_ROOT y llaves.
#    Verificar la fuente de verdad de genealogía:
Test-Path $env:GENEALOGIA_ROOT   # o leer .env; si falta => DETENERSE y reportar

# 2) Recrear el venv con el MISMO intérprete del sistema (evita version skew)
& 'C:\Users\jerem\AppData\Local\Python\pythoncore-3.14-64\python.exe' -m venv .venv

# 3) Actualizar pip e instalar dependencias pinneadas
& '.\.venv\Scripts\python.exe' -m pip install --upgrade pip
& '.\.venv\Scripts\python.exe' -m pip install -r requirements.txt

# 4) Regenerar el artefacto derivado (anti-drift: REGISTRO_ROLES.md se GENERA, no se edita)
& '.\.venv\Scripts\python.exe' -m src.core.gen_registro_roles
```

> Regla: el venv **nunca** se edita a mano más allá de limpieza cosmética; lo único intocable de
> `pyvenv.cfg` es `home`. Si quieres borrar el histórico `command = ...`, es seguro (informativo).

## 4. Gate de QA (obligatorio antes de dar por bueno el redespliegue)

```powershell
& '.\.venv\Scripts\python.exe' -m ruff check src
& '.\.venv\Scripts\python.exe' -m pytest -q
& '.\.venv\Scripts\python.exe' -m src.core.qa_verificador --qa-suite
```

Criterio de aceptación: **ruff `All checks passed!`** y **pytest `N passed`** (0 fallos).
Evidencia favorable esperada hoy: `85 passed` y ruff limpio.

## 5. Smoke test de despacho (modelo forzado, sin ejecución real)

```powershell
& '.\.venv\Scripts\python.exe' -m src.core.delegacion --agent consulta-genealogia --task 'smoke test' --dry-run
```

Debe imprimir JSON con `"model": "deepseek/deepseek-v4.1-flash"` y `"dry_run": true`, sin errores de
encoding (la consola cp1252 está resuelta por `src/core/consola.py`; el log por `logging_config`).

## 6. Rollback

- El venv es **desechable**: ante corrupción, `Remove-Item -Recurse -Force .venv` y repetir §3.
- Si el código quedó inconsistente: `git checkout -- .` o `git reset --hard <commit-bueno>` (revisar `git status`).
- `logs/*.jsonl` y `*.db` no se versionan: no requieren rollback por git.

## 7. Trampas conocidas (watchlist de drift)

1. **Version skew CI vs local.** `.github/workflows/ci.yml` usa **Python 3.10**, pero el entorno
   local es **3.14** y `ruff.toml` declara `target-version = "py314"`. Alinear CI a 3.14 para que
   el gate de CI refleje el entorno real. *(Acción pendiente recomendada.)*
2. **Venv no versionado.** No copiar `.venv/` entre máquinas; recrearlo siempre desde `requirements.txt`.
3. **`pyvenv.cfg`.** No borrar ni reescribir `home` (rompe el venv). `command`/`executable` son informativos.
4. **`.env` ausente.** Sin `GENEALOGIA_ROOT`, el flujo de genealogía debe **DETENERSE y reportar** (nunca improvisar rutas).
5. **Encoding cp1252 en Windows.** Ya cubierto: `consola.habilitar_utf8()` + `FileHandler(encoding="utf-8")` + `PYTHONUTF8` en el hijo.
6. **Despacho de roles.** Solo por `python -m src.core.delegacion --agent ...` (modelo forzado); prohibido `team_run_task`/`team_spawn_teammate`.

## 8. Checklist (copiar/pegar)

```
[ ] git clone (el venv NO viene)
[ ] .env restaurado (GENEALOGIA_ROOT + llaves)
[ ] python -m venv .venv  (con el intérprete 3.14 del sistema)
[ ] pip install -r requirements.txt
[ ] python -m src.core.gen_registro_roles
[ ] ruff check src  -> All checks passed
[ ] pytest -q       -> N passed
[ ] qa_verificador --qa-suite -> Exit 0
[ ] smoke: delegacion --dry-run -> JSON con modelo forzado, sin encoding errors
[ ] cline auth openrouter (interactivo, clave nueva para este equipo; ver §9)
```

## 9. Clave de OpenRouter para Cline (al cambiar de equipo)

- La clave **no** va en git, ni en `.env`, ni en ningún `.md` del repo. Cline la guarda en su
  configuración de usuario, **fuera del repo**: `C:\Users\<user>\.cline\data\settings\providers.json`
  (Cline Desktop y `cline-cli` leen ese mismo archivo).
- **No copiar** `providers.json` de un equipo a otro: en el equipo nuevo se crea una **clave nueva**
  en OpenRouter (https://openrouter.ai/settings/keys), con nombre que indique el equipo y límite
  mensual (hoy `eco-uso-manual`, US$2/mes). La clave solo se muestra una vez al crearla.
- Registrarla con `cline auth` en modo **interactivo**, sin `-k`/`--apikey` en la línea de comando
  (queda en el historial):

```powershell
& "$env:LOCALAPPDATA\Cline\cline-cli.exe" auth openrouter
```

- Modelo/preset del ejecutor: `@preset/ejecutor-cohere-fp8` (fija el proveedor Cohere fp8, sin fallback).
- Al retirar el equipo viejo, **revocar** su clave en OpenRouter.
- Futuro (una clave por rol): cada rol tendrá su propio `--data-dir`, autenticado con
  `cline auth --data-dir <dir> openrouter`; la clave quedará en `<dir>\settings\providers.json`, también fuera de git.
