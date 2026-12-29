---
tipo: referencia
estado: vigente
fecha: 2026-12-20
tema: Modelo de la sesion raiz de Cline Desktop (preset fp8)
resumen: Como dejar la sesion raiz de Cline Desktop en @preset/ejecutor-cohere-fp8: donde vive el modelo, los pasos de la UI, la via sancionada que lo fuerza y como verificarlo sin tocar ~/.cline.
---

# Runbook: modelo de la sesión raíz de Cline Desktop

> Rol: `arquitecto-ecosistema`. Fecha: 20-dic-2026 (America/Lima, UTC-5).
> Ver también: `docs/bitacora_cline/41_f2_procedencia_sesion.md`,
> `docs/auditorias/2026-12-16_auditoria_perfiles_cline.md` §1.1,
> `shared/RUNBOOK_LLAVES_POR_PROPOSITO.md`, `src/core/sesion_raiz.py`,
> `src/core/roles_repo.py` (`resolver_modelo_rol`).

## 1. Qué resuelve

El SSOT (`src/core/config_roles_modelos.json`) declara
`openrouter` / `@preset/ejecutor-cohere-fp8` para `despachador` y
`arquitecto-ecosistema` (prioridad `max`), pero la **sesión raíz que se abre a mano desde la UI
de Cline Desktop** puede quedar en `deepseek/deepseek-v4.1-flash`. Consecuencia: el trabajo de
raíz se factura con otro modelo y otro precio, y la procedencia declarada deja de coincidir con
la real.

Este runbook fija **dónde vive** ese modelo, **cómo cambiarlo en la UI**, **la vía que lo fuerza**
y **cómo verificarlo** sin editar nada dentro de `~/.cline`.

## 2. Dónde vive el modelo de la sesión raíz

Tres fuentes distintas; confundirlas es el error más común:

| Fuente | Ruta | Qué fija | Alcance |
| :--- | :--- | :--- | :--- |
| Ajustes de proveedor | `~/.cline/data/settings/providers.json` | `provider` + `model` por proveedor y `lastUsedProvider` | **Default de sesiones nuevas** |
| Estado de la sesión | `~/.cline/data/sessions/<id>/<id>.json` | campos `provider` y `model` de esa sesión | **La sesión concreta** (la que ya está abierta) |
| Base de la app | `~/.cline/data/db/sessions.db`, tabla `sessions`, columnas `provider` y `model` | espejo persistido de las sesiones | Histórico y auditoría |

Reglas de lectura:

1. **`providers.json` contiene la clave de API.** Se lee **solo** `provider`/`model`; nunca el
   archivo entero, nunca el campo de la clave. En este runbook la clave no se imprime ni se copia.
2. **El estado de la sesión manda sobre los ajustes.** Cambiar `providers.json` no reescribe la
   sesión que ya está abierta: hay que abrir una sesión nueva (ver §4).
3. **`sessions.db` se lee incluyendo el WAL.** La app trabaja en modo WAL, así que las últimas
   escrituras viven en `sessions.db-wal`. Abrir con `immutable=1` **ignora el WAL y devuelve datos
   viejos** (o ni siquiera ve la tabla) — es exactamente el modo que hace creer que el cambio
   "no se aplicó".
4. **El hook `PreToolUse` no sirve para verificar el modelo.** Está medido en la bitácora 41: el
   payload del hook no trae ninguna clave con `model` ni `provider` (`rutas_modelo: []`). Cualquier
   registro de procedencia escrito desde el hook sería declarativo, no verificado.

## 3. Pasos en la UI (Cline Desktop)

El preset `@preset/ejecutor-cohere-fp8` es un **preset propio de la cuenta** de OpenRouter: **no
figura en el catálogo de modelos** (tampoco en la API pública `/api/v1/models`), por eso **no
aparece como opción** en la lista y no se puede "elegir": hay que **tipear el id a mano**.

1. Abrir el **engranaje de ajustes** de Cline Desktop.
2. Entrar en **API Provider**.
3. Seleccionar el proveedor **OpenRouter** (no `deepseek`, no `cline`).
4. Dejar el campo de la **clave** como está: la del perfil por defecto ya está guardada y es la del
   propósito `diario` (ver `shared/RUNBOOK_LLAVES_POR_PROPOSITO.md`). No se pega ninguna clave en
   este procedimiento.
5. En el campo **Model**, **escribir literalmente**:

   ```text
   @preset/ejecutor-cohere-fp8
   ```

   Sin espacios, sin comillas, respetando la `@` inicial y las barras. Si el campo autocompleta a
   otro id del catálogo, borrar el autocompletado y dejar el texto tipeado.
6. **Guardar** y **abrir una sesión nueva** (la sesión en curso conserva el modelo con el que nació).
7. Verificar con §5. Si el campo **Model** rechaza el texto libre en tu versión de Cline, no
   insistas por la UI: usa la vía de §4 y anota la limitación (ver §7).

## 4. Vía sancionada que FUERZA el modelo del SSOT

Cuando el trabajo real importa (encargos, auditorías, cierres), no dependas de la UI: **abre la
raíz con el lanzador oficial**, que toma `provider` y `model` de `resolver_modelo_rol` (SSOT) y los
viaja con `--model` explícito al `cline-cli`:

```powershell
& .venv\Scripts\python.exe -m src.core.sesion_raiz --rol arquitecto-ecosistema --task-file "<ruta del encargo>" --flujo "<ID>" --espera 18
```

- `--dry-run` imprime el comando construido **sin** ejecutarlo: úsalo para ver el `--model` real
  antes de gastar cuota.
- Falla en cerrado (rc 2) si la profundidad no es 0: una raíz nunca se abre desde un agente hijo.
- El modelo no se pasa por CLI ni por variable de entorno: sale siempre del SSOT, así que este
  camino **no puede** desviarse a `deepseek/deepseek-v4.1-flash` mientras el SSOT diga el preset.

Cambiar el modelo del SSOT es otra cosa y **no** forma parte de este runbook:
`config_roles_modelos.json` es SSOT gobernado, exige la vía de despacho autorizada y su sello
(`python -m src.core.candado_ssot --sellar`), con candado en `src/core/test_candado_ssot.py`.

## 5. Verificación posterior (solo lectura)

Verificar **siempre** contra el estado de la sesión, no contra lo que muestra la UI. Los comandos
de esta sección imprimen **únicamente** `provider`/`model`; nunca claves.

### 5.1 Estado de la sesión (`sessions/<id>/<id>.json`)

```powershell
& .venv\Scripts\python.exe -c "import json,pathlib,sys
def buscar(o, pref=''):
    if isinstance(o, dict):
        for k, v in o.items():
            if k in ('provider', 'model') and isinstance(v, str):
                print(f'{pref}.{k} = {v}')
            else:
                buscar(v, f'{pref}.{k}')
    elif isinstance(o, list):
        for i, v in enumerate(o):
            buscar(v, f'{pref}[{i}]')
buscar(json.loads(pathlib.Path(sys.argv[1]).read_text(encoding='utf-8')))" "$HOME\.cline\data\sessions\<id>\<id>.json"
```

Se espera `...provider = openrouter` y `...model = @preset/ejecutor-cohere-fp8`. El recorrido es
recursivo a propósito: si el modelo vive anidado (por ejemplo bajo un estado de tarea), aparece con
su ruta delante. Manda la pareja que corresponda al estado **activo** de la sesión; los valores de
otras claves nunca se imprimen.

### 5.2 Base de la app (`sessions.db`, leyendo el WAL)

```powershell
& .venv\Scripts\python.exe -c "import sqlite3,sys
c = sqlite3.connect(f'file:{sys.argv[1]}?mode=ro', uri=True)
print([f[1] for f in c.execute('pragma table_info(sessions)')])
for fila in c.execute('select provider, model from sessions order by rowid desc limit 5'):
    print(fila)
c.close()" "$HOME\.cline\data\db\sessions.db"
```

- `mode=ro` abre en solo lectura **y ve el WAL**: es el modo correcto.
- **No** añadir `immutable=1`: ignora `-wal`, así que devuelve el valor **anterior** al cambio o,
  si la tabla aún vive solo en el WAL, falla con `sqlite3.OperationalError: no such table: sessions`
  (medido el 20-dic-2026 con una base sintética en modo WAL).
- Si en otra versión cambian las columnas, el `pragma table_info` de arriba las lista.

### 5.3 Ajustes del proveedor (`providers.json`, solo `provider`/`model`)

```powershell
& .venv\Scripts\python.exe -c "import json,pathlib,sys
d = json.loads(pathlib.Path(sys.argv[1]).read_text(encoding='utf-8'))
print('lastUsedProvider =', d.get('lastUsedProvider'))
for nombre, cfg in (d.get('providers') or d).items():
    if isinstance(cfg, dict) and ('model' in cfg or 'provider' in cfg):
        print(nombre, '->', cfg.get('provider', nombre), '/', cfg.get('model'))" "$HOME\.cline\data\settings\providers.json"
```

Este comando **no** imprime el campo de la clave: solo nombres de proveedor y modelos.

### 5.4 Contraste con el SSOT

```powershell
& .venv\Scripts\python.exe -c "from src.core.roles_repo import resolver_modelo_rol as r; print(r('arquitecto-ecosistema'))"
```

Debe imprimir `('openrouter', '@preset/ejecutor-cohere-fp8', 'max')`. Si el estado de la sesión y
el SSOT no coinciden, **manda el estado de la sesión** para el costo real: la sesión de escritorio
no está cubierta por el ledger de despachos.

## 6. Límites de este procedimiento (seguridad)

- **Prohibido editar `~/.cline` a mano** (ni `providers.json`, ni `sessions.db`, ni los JSON de
  sesión). El cambio se hace por la UI (§3) o por el lanzador (§4). Un archivo de estado escrito a
  mano no es evidencia verificable y puede romper el arranque de la app.
- **Prohibido imprimir o copiar claves.** `providers.json` guarda la clave de OpenRouter; los
  comandos de §5 filtran por nombre de campo justamente para no exponerla.
- **Prohibido leer `.env` ni variables de entorno.** Para saber qué configuración existe se usan el
  código (`src/core/config_llaves.json`) y los runbooks.
- **Prohibido tocar el SSOT** `src/core/config_roles_modelos.json` desde aquí: es gobernado y
  sellado.
- **Prohibido tocar `shared/db/`** y prohibido automatizar `familysearch.org`.

## 7. Errores frecuentes

| Síntoma | Causa real | Acción |
| :--- | :--- | :--- |
| El preset no aparece en la lista de modelos | Es un preset propio de la cuenta; no está en el catálogo ni en `/api/v1/models` | Tipear el id a mano en el campo **Model** (§3.5) |
| Cambié el modelo y la sesión sigue en `deepseek/deepseek-v4.1-flash` | La sesión abierta nació con el modelo anterior | Abrir una sesión nueva y verificar con §5.1 |
| `sessions.db` muestra el modelo viejo | Se leyó con `immutable=1` (ignora `-wal`) | Releer con `mode=ro` sin `immutable` (§5.2) |
| El campo **Model** no acepta texto libre | Limitación de esa versión de la UI | Usar la vía sancionada (§4) y registrar la limitación en `BACKLOG.md` |
| Un agente hijo reporta otro modelo | El hijo usa el modelo que le pasa el despacho, fijado desde el SSOT | Revisar `logs/model_provenance.jsonl` y `python -m src.core.procedencia_reporte` |
| El hook no reporta el modelo | El payload de `PreToolUse` no lo trae (bitácora 41) | No usar el hook como fuente; verificar por §5.1/§5.2 |

## 8. Checklist de cierre

1. Campo **Model** de OpenRouter con `@preset/ejecutor-cohere-fp8` (§3) **o** raíz abierta con
   `python -m src.core.sesion_raiz` (§4).
2. Sesión nueva abierta y verificada por §5.1 **y** §5.2 (mismo valor en ambas).
3. Contraste con el SSOT por §5.4: coincide.
4. Nada escrito dentro de `~/.cline`; ninguna clave impresa; SSOT sin tocar.
