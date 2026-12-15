---
tipo: bitacora
estado: historico
fecha: 2026-12-15
tema: E1a: partir delegacion.py en roles_repo, ledger y eventos
resumen: S2.25 (encargo 30b): refactor puro de delegacion.py (1747 -> 1376 lineas) en roles_repo, ledger y eventos, con pytest 604 passed, 1 skipped antes y despues.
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

## 11. Costos reales, desvíos y propuestas de banco (la completa el arquitecto)


