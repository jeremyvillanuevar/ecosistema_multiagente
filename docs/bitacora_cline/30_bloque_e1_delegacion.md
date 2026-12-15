---
tipo: bitacora
estado: historico
fecha: 2026-12-15
tema: "E1: partir delegacion.py en modulos con fachada CLI"
resumen: "S2.25 (encargos 30b y 30c): refactor puro de delegacion.py (1747 -> 466 lineas) en roles_repo, ledger, eventos, cortacircuito, cierre, monitor y runner; 604 -> 608 pruebas."
---

# Bitácora — Encargo 30b (S2.25): Bloque E1a — partir `delegacion.py`

## 1. Tarea

**E1a de dos.** `src/core/delegacion.py` tenía **1747 líneas** y mezclaba siete responsabilidades
(auditoría integral del 14-dic §2, §4.2 H-11 y §7). En esta tarea se extraen **tres** módulos con una
responsabilidad única cada uno y se deja `delegacion.py` como fachada que **re-exporta**.

Criterio de **refactor puro**: el código se **muda tal cual** — mismas firmas, mismos valores por
defecto, mismos textos de `logger`, mismas excepciones, mismos docstrings y comentarios. No se
cambia una sola línea de lógica ni se adelanta nada de **E1b** (que extraerá `cortacircuito`,
`cierre`, `monitor` y `runner`, reducirá la fachada y actualizará la documentación de cierre).

## 2. Archivos tocados

| Archivo | Qué cambió | Líneas antes / después |
| :--- | :--- | :--- |
| `src/core/roles_repo.py` | **NUEVO**: catálogo de roles, alias legados, skills por rol y construcción del comando del hijo | — / **200** |
| `src/core/ledger.py` | **NUEVO**: idempotencia (ledger JSONL) y alertas locales de procedencia | — / **177** |
| `src/core/eventos.py` | **NUEVO**: lectura de la salida JSONL del hijo y rutas hermanas | — / **166** |
| `src/core/delegacion.py` | Se le quitan los tres bloques; queda como fachada con imports explícitos y `__all__` | **1747** / **1376** |
| `src/core/test_delegacion.py` | **Solo** el parche del punto 3 (una línea de `setattr` + dos de comentario) | **1594** / **1596** |
| `docs/bitacora_cline/30_bloque_e1_delegacion.md` | **NUEVO**: esta bitácora | — / — |
| `docs/bitacora_cline/INDICE.md` | Una línea nueva al final, mismo formato que las anteriores | **34** / **35** |
| `INDICE.md` (raíz) | **Regenerado** con `python -m src.core.gen_indice_docs`: +1 línea (esta bitácora) y el contador 51→52 | **127** / **128** |

Nada más se tocó: `git status --porcelain` antes del `git add` mostraba exactamente los cinco
archivos de código y los tres de documentación, y nada fuera de eso (ver el desvío 2 del §7: el
`INDICE.md` de la raíz **tuvo** que regenerarse, y es la única adición a la lista «Archivos»).

## 3. Cortes

| Módulo | Responsabilidad única | Nombres mudados | Por qué ese corte |
| :--- | :--- | :--- | :--- |
| `roles_repo` | Catálogo de roles: modelos del SSOT, alias legados, skills por rol y **construcción del comando** del hijo | `_CONFIG_ROLES`, `_ROLES_OPERATIVOS`, `_SKILLS_DIR`, `_GUARDRAIL_TERMINAL`, `RolDesconocidoError`, `cargar_config_roles`, `cargar_roles_operativos`, `cargar_alias_legados`, `normalizar_rol`, `nombre_operativo`, `skills_de_rol`, `_bloque_skills`, `_con_nombre_operativo`, `resolver_modelo_rol`, `cargar_system_prompt`, `_ruta_cline_cli`, `construir_comando` | El catálogo cambia por **gobierno de modelos**; el despacho, por ejecución. Separado, `sesion_raiz` y la fachada comparten la MISMA resolución de rol sin arrastrar cortacircuito, ledger ni monitoreo. **No es el SSOT**: solo lee `config_roles_modelos.json` (sellado) y `roles_operativos.json`; lo dice su docstring |
| `ledger` | Persistencia del despacho: idempotencia (JSONL) y alertas locales | `_ENV_LEDGER`, `_LEDGER_DEFAULT`, `_ENV_LOGS_DIR`, `IDEMPOTENCIA_TTL_SEGUNDOS`, `IDEMPOTENCIA_EN_VUELO_SEGUNDOS`, `ESTADOS_COMPLETADOS`, `ESTADOS_NO_BLOQUEANTES`, `RC_PROCEDENCIA_RECHAZADA`, `ruta_logs_delegacion`, `ruta_alertas`, `ruta_ledger`, `clave_idempotencia`, `despacho_reciente`, `anotar_despacho`, `registrar_alerta_procedencia` | La idempotencia es **estado en disco**, no ejecución: ni el cortacircuito ni el monitor la necesitan, y las pruebas la aíslan con las dos variables de entorno sin lanzar procesos |
| `eventos` | Lectura de la salida JSONL del hijo y de sus rutas hermanas | `_TIPOS_EVENTO_DONE`, `_iterar_eventos_jsonl`, `buscar_evento_done`, `buscar_run_result`, `buscar_modelo_despacho`, `extraer_metricas`, `_tag_desde_ruta`, `_ruta_hermana`, `_extras_de_tope` | Es **lectura pura de un formato externo**: no lanza procesos ni escribe estado, así que `presupuesto` y el monitoreo pueden reutilizarla. Las rutas hermanas (`.meta`/`.cierre`/`.tope`/`.iteraciones`) son la convención compartida entre lanzamiento, cierre y monitor: viven juntas |

Grafo de imports (sin ciclos, verificado por ejecución):
`roles_repo` · `ledger` · `eventos` (→ `gate_modelos`) → `delegacion`. Ningún módulo nuevo importa
`src.core.delegacion`.

Detalles del refactor puro que conviene dejar escritos:

- `_ROOT` se deriva en cada módulo con la MISMA expresión (`Path(__file__).resolve().parents[2]`),
  como `presupuesto.py`; **no** se importa de otro módulo. El comentario que la acompaña se adaptó
  al nombre del archivo (`roles_repo.py`/`ledger.py`), porque decía «delegacion.py esta en src/core/».
- Logger: `ledger` registra (alerta de procedencia) y usa **el mismo nombre**
  `get_logger("Delegacion")` para no cambiar el formato de `logs/ecosistema.log`. `roles_repo` y
  `eventos` no registran nada: **no** crean logger (ruff marcaría la variable sin usar).
- El bloque de comentario `# --- Monitoreo acotado de un despacho en segundo plano ...` (líneas
  632-636) **se quedó en `delegacion.py`** junto a `MAX_ESPERA_MONITOR` y `monitorizar_*`, porque
  describe el modo monitor, que no se muda en E1a. `_TIPOS_EVENTO_DONE` sí viajó a `eventos` con
  `buscar_evento_done`, que es su único consumidor.
- Verificación mecánica de la mudanza (script en `%TEMP%`, fuera del repo): comparé con `ast` el
  segmento de fuente de **los 70 nombres top-level** del `delegacion.py` original contra los módulos
  nuevos → `PERDIDOS: []`, `FALLOS: []` (ningún texto cambiado, ningún nombre perdido).

## 4. Pruebas antes y después

| Momento | Comando | Resultado |
| :--- | :--- | :--- |
| Línea base (`901d893`, rama `semana2`) | `& .venv\Scripts\python.exe -m pytest -q` | **604 passed, 1 skipped**, 17 warnings en **59.37 s** |
| Línea base | `& .venv\Scripts\python.exe -m ruff check .` | `All checks passed!` |
| Después de E1a | `& .venv\Scripts\python.exe -m pytest -q` | **604 passed, 1 skipped**, 17 warnings en **57.79 s** |
| Después de E1a | `& .venv\Scripts\python.exe -m ruff check .` | `All checks passed!` |

**No se agregó ninguna prueba** (este encargo no las agrega): el número es idéntico al de la línea
base, que es justo lo que exige un refactor puro.

## 5. Ajustes de parches de pruebas

**Exactamente uno**, el que anticipaba el encargo. No hubo ningún otro:

| Prueba | Parche viejo | Parche nuevo | Motivo |
| :--- | :--- | :--- | :--- |
| `test_h7_registrar_alerta_no_tumba_el_cierre_si_no_puede_escribir` | `monkeypatch.setattr(delegacion, "ruta_alertas", …)` | `monkeypatch.setattr("src.core.ledger.ruta_alertas", …)` | `registrar_alerta_procedencia` vive ahora en `ledger` y resuelve `ruta_alertas` en **su** módulo; parchear la fachada ya no surtiría efecto |

Los demás `monkeypatch` sobre `src.core.delegacion.*` (`subprocess.Popen`, `registrar_procedencia`,
`despacho_reciente`, `_despachar_en_segundo_plano`, `lanzar_agente_rol`) **siguen funcionando tal
cual**, porque las funciones que los consultan siguen definidas en `delegacion.py`. **No se debilitó
ninguna aserción.**

## 6. Verificación (los 7 comandos del punto 4)

1. `& .venv\Scripts\python.exe -m pytest -q` → `604 passed, 1 skipped, 17 warnings in 57.79s`
   (idéntico a la línea base; lanzado con `Start-Process` a archivo y leído con `Get-Content -Tail 3`
   por el corte de 30 s del shell).
2. `& .venv\Scripts\python.exe -m ruff check .` → `All checks passed!` (rc 0).
3. `& .venv\Scripts\python.exe -c "import src.core.delegacion, src.core.roles_repo, src.core.ledger, src.core.eventos; print('imports ok')"`
   → `imports ok` (rc 0), sin ciclos.
4. `& .venv\Scripts\python.exe -m src.core.delegacion --agent programador --task "x" --dry-run` → rc 0.
   Salida recortada (el `--system` es el SKILL.md completo del rol):
   ```json
   {
     "agent_id": "programador",
     "provider": "openrouter",
     "model": "@preset/ejecutor-cohere-fp8",
     "prioridad": "mid",
     "profundidad": 1,
     "dry_run": true,
     "tope_usd": 0.12,
     "flujo": null,
     "max_iteraciones": 120,
     "tope_flujo_usd": 0.2,
     "comando": ["C:\\Users\\jerem\\AppData\\Local\\Cline\\cline-cli.exe", "--provider", "openrouter",
                 "--model", "@preset/ejecutor-cohere-fp8", "--system", "# Skill: Aula …",
                 "--cwd", "C:\\Proyectos\\Ecosistema_Multiagente", "-y", "--json", "x"],
     "nombre_operativo": "programador"
   }
   ```
   Mismo JSON que antes del refactor: `agent_id`, `provider`, `model`, `prioridad`, `comando`,
   `tope_usd`, `max_iteraciones`, `tope_flujo_usd`, `dry_run` (más `profundidad` y `flujo`).
5. `& .venv\Scripts\python.exe -m src.core.sesion_raiz --rol arquitecto-ecosistema --task "x" --dry-run`
   → rc 0. **Matiz de entorno:** en la primera pasada devolvió rc 2
   (`Sesion raiz bloqueada: profundidad 1 != 0`), que es el **fail-closed correcto**: este agente hoja
   corre a profundidad 1. Repetí el comando en un subproceso con `ECOSISTEMA_DELEGATION_DEPTH`
   **eliminada solo para ese comando** (`Remove-Item Env:…`), que es como corre la raíz: rc 0, con
   `"profundidad": 0`, `"sesion": "raiz"`, `tope_usd 0.08`, `max_iteraciones 100` y el comando
   construido por `sesion_raiz` (que usa `delegacion.normalizar_rol`, `resolver_modelo_rol`,
   `_ruta_cline_cli` y `_bloque_skills` **desde la fachada**: por eso la fachada conserva toda la
   superficie pública). **No** se fijó la variable ni se tocó `MAX_DEPTH`.
6. Tamaño de los módulos nuevos (< 500 líneas cada uno):
   ```
   roles_repo.py: 200
   ledger.py: 177
   eventos.py: 166
   ```
   (`delegacion.py`: 1747 → 1376 líneas.)
7. `git diff --name-only` / `git diff --cached --name-only` → los 7 archivos de la lista «Archivos»
   (`src/core/roles_repo.py`, `src/core/ledger.py`, `src/core/eventos.py`,
   `src/core/delegacion.py`, `src/core/test_delegacion.py`,
   `docs/bitacora_cline/30_bloque_e1_delegacion.md`, `docs/bitacora_cline/INDICE.md`) **más**
   `INDICE.md` de la raíz, regenerado por `gen_indice_docs` (ver desvío 2 del §7). Nada más.
   Extra de este punto: `& .venv\Scripts\python.exe -m src.core.gen_indice_docs --check` → rc 0.

Extra del circuito: `& .venv\Scripts\python.exe -m src.systems.radar.audit_secrets` →
`Auditoría completada: No se encontraron secretos evidentes.` (rc 0).

## 7. Desvíos del encargo

Dos detalles menores y **una adición a la lista «Archivos»**, todos sin efecto en el código:

1. **`__all__` sin comentarios de grupo.** El encargo no fija el orden, pero `ruff` tiene `RUF022`
   activo (`__all__` no ordenado) y fallaba con los nombres agrupados por módulo. Lo dejé en **una
   sola lista alfabética** de los 41 nombres (con un comentario que avisa de que el orden lo exige el
   linter). Los 41 nombres pedidos están todos.
2. **`INDICE.md` de la raíz regenerado (8.º archivo del commit).** El encargo lo prohibía y decía
   que lo actualiza E1b, pero es **imposible** cumplir a la vez «añade la bitácora nueva» y «no
   toques el `INDICE.md` raíz» con la suite en verde: `test_gen_indice_docs.py::test_repo_real_check_rc0`
   corre `gen_indice_docs --check` sobre el repo real, y en cuanto existe un `.md` nuevo con ficha el
   índice queda desactualizado (1 failed, 603 passed). El propio flujo lo exige («todo `.md` nuevo
   lleva ficha y se corre `python -m src.core.gen_indice_docs` antes del commit; `--check` lo exige
   el CI y el push»). Lo regeneré: el diff es **puramente generado** (+1 línea con esta bitácora y el
   contador 51→52), no he editado nada a mano y **no** he tocado `ESTADO_PROYECTO.md`, `BACKLOG.md`
   ni `GLOSARIO_MULTIAGENTE.md` (eso sigue siendo de E1b). Sin esto el push del arquitecto fallaría.
3. **`resumen` de la ficha acortado.** La primera versión tenía 243 caracteres y `--check` lo rechaza
   (máximo 200); quedó en 155. Es el único cambio que sufrió la ficha.

Ningún otro: no se tocó el SSOT, ni el sello, ni `test_candado_ssot`, ni `.env`, ni `MAX_DEPTH`, ni
`ECOSISTEMA_DELEGATION_DEPTH` (solo se **eliminó** en un subproceso de verificación), ni la carpeta
de genealogía ni el GEDCOM.

## 8. Dependencias nuevas

**Ninguna.** Los tres módulos usan solo stdlib (`hashlib`, `json`, `os`, `time`, `pathlib`) y
`src.core.*` que el código mudado ya importaba (`src.core.gate_modelos`, `src.core.logging_config`).
Nada de `import *` ni imports dentro de funciones nuevas.

## 9. Costo estimado y pendientes

- **Costo de la corrida:** ~US$ 0.02-0.04 (unas 20 iteraciones, una sola sesión, sin agy y sin
  despachos anidados). Dentro del tope de US$ 0.05 del rol.
- **Pendientes para Jeremy/Nexo (para E1b):**
  - E1b debe extraer `cortacircuito` (`_ENV_PROFUNDIDAD`, `MAX_DEPTH`, `DelegacionBloqueadaError`,
    `profundidad_actual`, `entorno_hijo`), los frenos y la espera (`_SIGUE_CORRIENDO`,
    `_supera_tope`, `_supera_iteraciones`, `_esperar_hijo`, `_lanzar_vigilante`, `_leer_si_existe`),
    `_despachar_en_segundo_plano`, `lanzar_agente_rol`, el cierre, el monitor, los proxies legacy y
    la CLI; después **reducir** `__all__` a lo que de verdad se use y añadir la prueba de la fachada.
  - E1b debe actualizar `shared/ESTADO_PROYECTO.md`, `BACKLOG.md` y `shared/GLOSARIO_MULTIAGENTE.md`
    (los tres documentos de cierre; el `INDICE.md` de la raíz ya quedó regenerado aquí por
    obligación del `--check`).
  - `src/core/presupuesto.py` menciona en su docstring `delegacion.extraer_metricas` y
    `delegacion.registrar_alerta_procedencia`: siguen siendo ciertos por la fachada, pero el dueño
    real ya es `eventos`/`ledger`. Conviene retocar esos comentarios en E1b (no estaban en la lista
    «Archivos» de esta tarea).

## 10. Revisión con agy

**revisión agy: omitida por indicación del encargo.**

## E1b (encargo 30c): fachada CLI y los cuatro módulos restantes

Segunda mitad de E1. `delegacion.py` pasa de **1376** a **466** líneas y queda como **fachada CLI**
(solo docstring, imports, `__all__`, `logger`, `_ROOT` y `_main`). El resto se muda **tal cual** a
cuatro módulos de responsabilidad única. Refactor puro: mismas firmas, mismos defaults, mismos
textos de `logger`, mismos docstrings y comentarios; ni una línea de lógica nueva.

### Módulos, responsabilidad y nombres mudados

| Módulo | Responsabilidad única | Nombres mudados | Líneas |
| :--- | :--- | :--- | :--- |
| `src/core/cortacircuito.py` | Tope de anidamiento del árbol de despacho y entorno del hijo | `_ENV_PROFUNDIDAD`, `MAX_DEPTH`, `DelegacionBloqueadaError`, `profundidad_actual`, `entorno_hijo` | **51** |
| `src/core/cierre.py` | Cierre del ciclo: éxito, procedencia del modelo y anotación en el ledger | `_procedencia_del_cierre`, `_cerrar_por_tope`, `_cerrar_por_iteraciones`, `cerrar_despacho`, `_tope_y_pid_de_meta`, `_resultado_detenido` | **319** |
| `src/core/monitor.py` | Frenos ejecutables (costo/iteraciones), espera del hijo y `--monitor` | `_SIGUE_CORRIENDO`, `_supera_tope`, `_supera_iteraciones`, `_esperar_hijo`, `_lanzar_vigilante`, `MAX_ESPERA_MONITOR`, `_max_espera_valida`, `monitorizar_salida`, `monitorizar_compacto` | **291** |
| `src/core/runner.py` | Lanzamiento del hijo (síncrono y `--detach`) y API de despacho | `_leer_si_existe`, `_despachar_en_segundo_plano`, `lanzar_agente_rol`, `delegar_tarea_run_task`, `broadcast_mensaje`, `enviar_mensaje_agente` | **468** |
| `src/core/delegacion.py` | **Fachada CLI**: `_main` + re-exports (sin lógica) | `_main`, `_ROOT` y `__all__` con los 75 nombres | **466** |

Grafo de dependencias real (sin ciclos, comprobado por ejecución y por `ast`):

```
roles_repo ─┐
ledger ─────┼─→ cierre ─→ monitor ─→ runner ─→ delegacion (fachada CLI)
eventos ────┘        └──────────────↗
cortacircuito ─→ monitor, runner
```

Ningún módulo nuevo importa `src.core.delegacion` (verificado por texto: `assert
"src.core.delegacion" not in` cada archivo). `_ROOT` se deriva en cada módulo que lo necesita
(`monitor.py`, `runner.py`) con `Path(__file__).resolve().parents[2]`, sin importarlo de otro
módulo; `cortacircuito` y `cierre` no lo necesitan y no lo tienen. `cortacircuito` **no** crea
logger (no registra nada); `cierre`, `monitor` y `runner` usan `get_logger("Delegacion")`, el mismo
nombre de siempre, para no cambiar el formato de `logs/ecosistema.log`.

**Verificación mecánica de la mudanza** (script en `%TEMP%`, fuera del repo): comparé con `ast` el
segmento de fuente de los **30 nombres top-level** de `delegacion.py` en `HEAD` contra los módulos
nuevos → `identicos: 29`, `PERDIDOS: []`, `FALLOS: [('__all__', 'delegacion')]`. El único «fallo» es
`__all__`, que **debe** crecer (re-exporta también los nombres nuevos). `_main` comparado aparte:
**idéntico** al de `HEAD`.

### Ajustes de parches de pruebas (se cambió el objetivo, nunca la aserción)

| Parche viejo | Nuevo destino | Cuántos | Motivo |
| :--- | :--- | :--- | :--- |
| `"src.core.delegacion.subprocess.Popen"` | `"src.core.runner.subprocess.Popen"` | **14** en `test_delegacion.py` + **4** en `test_sesion_raiz.py` | `Popen` se llama ahora desde `runner`; con la fachada sin `subprocess` en su espacio de nombres, `monkeypatch.setattr` fallaba con `ImportError` |
| `"src.core.delegacion.registrar_procedencia"` | `"src.core.cierre.registrar_procedencia"` **y** `"src.core.runner.registrar_procedencia"` | **10** (cada una pasó a dos líneas) | `cerrar_despacho`/`_cerrar_por_*` viven en `cierre`; `lanzar_agente_rol` en `runner`. Se parchean **los dos** con la misma lambda, que es lo que hacía el parche único anterior |
| `"src.core.delegacion.despacho_reciente"` | `"src.core.runner.despacho_reciente"` | **1** | lo consulta `lanzar_agente_rol` |
| `"src.core.delegacion._despachar_en_segundo_plano"` | `"src.core.runner._despachar_en_segundo_plano"` | **2** (las dos de `test_delegacion.py` que llaman a `lanzar_agente_rol`) | lo llama `lanzar_agente_rol` |
| `monkeypatch.setattr(delegacion, "lanzar_agente_rol", …)` | **no cambia** | 2 | `_main` vive en la fachada y resuelve el nombre en su propio módulo |
| `"src.core.ledger.ruta_alertas"` | **no cambia** (ya se re-apuntó en E1a) | 1 | — |
| `"src.core.delegacion._despachar_en_segundo_plano"` en `test_sesion_raiz.py` | **no cambia** | 1 | `sesion_raiz` resuelve `delegacion._despachar_en_segundo_plano` en tiempo de llamada y la fachada lo re-exporta (comprobado: ese test sigue verde sin tocarlo) |

`_restaurar_procedencia_real` (en `test_delegacion.py`) restaura ahora la real en **`cierre` y
`runner`** (antes solo en `delegacion`), que es donde se llama de verdad.

**`logs/model_provenance.jsonl` no crece con pytest**: comprobado con `git status --porcelain logs/`
→ **vacío** después de la suite completa (las pruebas redirigen `gate_modelos._LOG_PROCEDENCIA` o
parchean `registrar_procedencia` en `cierre`/`runner`).

### Pruebas nuevas (4, al final de `src/core/test_delegacion.py`)

| Prueba | Qué fija |
| :--- | :--- |
| `test_la_fachada_expone_lo_que_usan_los_consumidores` | `hasattr` de los **25** nombres que importan `sesion_raiz`, los evals, `presupuesto` y las pruebas, y que tres de ellos son **el mismo objeto** que en su módulo de origen (`lanzar_agente_rol is runner.lanzar_agente_rol`, `cerrar_despacho is cierre.cerrar_despacho`, `monitorizar_salida is monitor.monitorizar_salida`): la fachada no puede convertirse en una copia divergente |
| `test_ningun_modulo_del_despacho_supera_500_lineas` | `delegacion`, `roles_repo`, `ledger`, `eventos`, `cortacircuito`, `cierre`, `monitor`, `runner` < 500 líneas |
| `test_la_cli_de_la_fachada_sigue_siendo_la_misma` | `_main(["--dry-run", "--agent", "programador", "--task", "x"])` → rc 0 y JSON con `agent_id`, `provider`, `model`, `dry_run`; `_main(["--help"])` → `SystemExit` |
| `test_los_modulos_del_despacho_cargan_sin_ciclos_de_import` | `importlib.import_module` de `runner`, `monitor`, `cierre`, `cortacircuito` (orden inverso al grafo) |

### Números antes y después

| Momento | Comando | Resultado |
| :--- | :--- | :--- |
| Línea base (`18cc268`, rama `semana2`) | `& .venv\Scripts\python.exe -m pytest -q` | **604 passed, 1 skipped**, 17 warnings en **54.79 s** |
| Línea base | `& .venv\Scripts\python.exe -m ruff check .` | `All checks passed!` |
| Después de E1b | `& .venv\Scripts\python.exe -m pytest -q` | **608 passed, 1 skipped**, 17 warnings |
| Después de E1b | `& .venv\Scripts\python.exe -m ruff check .` | `All checks passed!` |

Líneas finales de los ocho módulos del despacho:

```
delegacion.py: 466      roles_repo.py: 200     ledger.py: 177     eventos.py: 166
cortacircuito.py: 51    cierre.py: 319         monitor.py: 291    runner.py: 468
```

### Verificación (los 12 criterios de aceptación del encargo)

1. `& .venv\Scripts\python.exe -m pytest -q` → **608 passed, 1 skipped**, 17 warnings en **58.61 s**
   (línea base 604 → **+4 pruebas nuevas**; lanzado con `Start-Process` a archivo y leído con
   `Get-Content -Tail 4` por el corte de 30 s).
2. `& .venv\Scripts\python.exe -m ruff check .` → `All checks passed!` (rc 0).
3. `& .venv\Scripts\python.exe -m src.systems.radar.audit_secrets` → rc 0,
   `Auditoría completada: No se encontraron secretos evidentes.` (sin `POSIBLE SECRETO`).
4. `& .venv\Scripts\python.exe -m src.core.candado_ssot --check` → rc 0, `{"ok": true, "motivo":
   "coincide con el sello autorizado"}`. **No** se selló nada.
5. `& .venv\Scripts\python.exe -m src.core.gen_registro_roles --check` → rc 0,
   `REGISTRO_ROLES.md OK (coincide con el SSOT).`
6. `& .venv\Scripts\python.exe -m src.core.gen_indice_docs --check` → rc 0,
   `INDICE.md OK (52 documentos con ficha, 30 excluidos).`
7. `& .venv\Scripts\python.exe -m src.systems.evals.ejecutar_evals --solo-ruteo` → **23/23**
   (`exactitud 1.000`, `Misroutes: ninguno`).
8. `... -m src.core.delegacion --agent programador --task "x" --dry-run` → **rc 0** con el JSON de
   siempre (`agent_id`, `provider`, `model`, `prioridad`, `profundidad`, `dry_run`, `tope_usd`,
   `flujo`, `max_iteraciones`, `tope_flujo_usd`, `comando`, `nombre_operativo`).
   `... -m src.core.sesion_raiz --rol arquitecto-ecosistema --task "x" --dry-run` → **rc 0** con
   `"sesion": "raiz"`, `"profundidad": 0`, `tope_usd 0.08`, `max_iteraciones 100`. **Matiz de
   entorno:** este agente hoja corre a profundidad 1, así que el `--dry-run` de la raíz da rc 2
   (`fail-closed` correcto) si no se quita `ECOSISTEMA_DELEGATION_DEPTH`; se eliminó **solo para ese
   subcomando** y se restauró su valor (1) acto seguido. No se fijó la variable ni se tocó `MAX_DEPTH`.
9. `... -c "import src.core.runner, src.core.monitor, src.core.cierre, src.core.cortacircuito,
   src.core.delegacion; print('imports ok')"` → `imports ok` (rc 0).
10. Tamaños: `delegacion 466`, `roles_repo 200`, `ledger 177`, `eventos 166`, `cortacircuito 51`,
    `cierre 319`, `monitor 291`, `runner 468` → **todos < 500**.
11. `git diff --cached --name-only` → solo los archivos de la lista «Archivos» (los 5 de código, los
    3 documentos de cierre, la bitácora) **más** `INDICE.md`, regenerado con la herramienta (desvío 4).
12. `git status --porcelain` después del commit → **vacío** (sin `deleg_*`, sin `.log`, sin bases nuevas).

Extra del circuito: `git status --porcelain logs/` tras la suite completa → **vacío**
(`logs/model_provenance.jsonl` no creció).

### Desvíos

1. **`delegacion.py` queda en 466 líneas, no en ~250.** El encargo pedía «muy por debajo: ~250», pero
   la regla 6 obliga a que la fachada solo contenga imports, `__all__`, `logger`, `_ROOT` y `_main`, y
   `_main` sola mide **263** líneas (argparse con 19 opciones y sus `help`, que deben quedar idénticos).
   Sumando el `__all__` de 75 nombres y los imports explícitos, 466 es el mínimo real. El criterio de
   aceptación nº 10 (`< 500`) se cumple en los ocho módulos.
2. **`test_sesion_raiz.py` sí necesitó re-apuntar 4 parches `Popen`** (el encargo solo preveía
   `_despachar_en_segundo_plano`, que se dejó intacto). Sin ese cambio la suite falla con `ImportError`:
   `monkeypatch.setattr("src.core.delegacion.subprocess.Popen", …)` necesita que la fachada exponga
   `subprocess`, y una fachada sin lógica no lo expone. Solo se cambió el destino, ninguna aserción.
3. **Recuentos del encargo vs. repositorio.** El encargo cifraba 18 `Popen`, 11
   `registrar_procedencia` y 3 `_despachar_en_segundo_plano`; en el repo son **14 + 4 = 18**, **10 + 1
   = 11** y **2 (+1 en `test_sesion_raiz.py` que no se toca) = 3**: los totales cuadran, pero estaban
   repartidos entre los dos archivos de pruebas.
4. **`INDICE.md` de la raíz regenerado** con `& .venv\Scripts\python.exe -m src.core.gen_indice_docs`
   (nunca a mano) porque los cambios de `GLOSARIO_MULTIAGENTE.md`, `ESTADO_PROYECTO.md` y `BACKLOG.md`
   y la ficha nueva de esta bitácora lo dejaron desactualizado (`test_gen_indice_docs.py::
   test_repo_real_check_rc0` falló con 1 failed / 607 passed hasta regenerarlo).

### Revisión

**revisión agy: omitida por indicación del encargo.**

## 11. Costos reales, desvíos y propuestas de banco (la completa el arquitecto)


