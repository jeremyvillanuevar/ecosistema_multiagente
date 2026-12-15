---
tipo: bitacora
estado: historico
fecha: 2026-12-14
tema: Encargo 22 (S2.18): banco de evaluacion con juez
resumen: Banco a demanda: capa 1 de ruteo determinista (17/20 medido) y capa 2 con juez Haiku sobre clon desechable y tope de costo.
---

# Bitácora — Encargo 22 (S2.18): banco de evaluación con juez

- **Fecha:** 14-dic-2026
- **Rama:** `semana2`
- **Modo:** **camino directo** (autorizado por Jeremy en el encargo): agente hoja con el bucle completo
  de `.cline/rules/flujo_autonomo.md`, **incluido el push** con `scripts\push_semana2.ps1`.
- **HEAD de partida:** `f686641` (merge del PR #3 a `main`, con `semana2` al día)
- **Tarea:** `22_S2.18_banco_evaluacion_juez.md` (fuera del repo).

## Tarea

Primer paso del backlog «juez evaluador»: un **banco de evaluación** aparte del runtime que
mida la calidad con un puntaje por caso.

- **Capa 1, determinista y gratis:** ruteo con el enrutador real (`enrutar`), sin LLM.
- **Capa 2, juez LLM:** UNA llamada por caso de tarea con `anthropic/claude-haiku-5.5`
  (otra familia que el ejecutor), tras despachar el rol en un clon desechable sin remoto.
- Tope de costo configurable (US$ 0.05 por defecto) respetado antes de cada caso y de cada juez.

## Archivos tocados (los de la lista del encargo)

| Archivo | Qué es |
|---|---|
| `src/systems/evals/__init__.py` | Paquete del banco (docstring y exports) |
| `src/systems/evals/ruteo.py` | Capa 1: dataset, roles del SSOT y `evaluar_ruteo` |
| `src/systems/evals/juez.py` | Capa 2: mensajes, parseo tolerante/estricto, `juzgar`, clave lazy |
| `src/systems/evals/clon.py` | Clon aislado (sin remoto, junction, borrado con `rmdir` primero) |
| `src/systems/evals/ejecutar_evals.py` | CLI, despacho en el clon, chequeos, tope y resultados |
| `src/systems/evals/casos.json` | Dataset: 20 de ruteo (R01–R20) + 5 de tarea (T01–T05) |
| `src/systems/evals/config_evals.json` | Juez, tope, estimado, timeout y directorio de clones |
| `src/systems/evals/test_ruteo.py` | Integridad del dataset, ruteo falso y regresión real |
| `src/systems/evals/test_juez.py` | Parseo (válido, cerca, largo, rango, no JSON) y `juzgar` |
| `src/systems/evals/test_ejecutar_evals.py` | Tope, alcance, rc, clon siempre borrado, CLI |
| `src/systems/evals/test_clon.py` | Clon real sin remoto, rechazo con `origin`, `env_limpio` |
| `shared/BANCO_EVALUACION.md` | Documento corto con ficha (referencia/vigente) |
| `docs/bitacora_cline/22_banco_evaluacion_juez.md` | Esta bitácora |
| `docs/bitacora_cline/INDICE.md` | Línea de la bitácora 22 |
| `INDICE.md` | **generado** por `src.core.gen_indice_docs` (nunca a mano) |

No se tocaron `config_roles_modelos.json`, `ssot_gobernanza.json`, `test_candado_ssot.py`,
`shared/REGISTRO_ROLES.md`, `.clinerules`, `.env*`, `providers.json`, `shared/db/`, los
`radar_*` sin rastrear, ningún dato genealógico real ni código existente (solo se importa de él).
`config_guardrails_llm.json` **no cambió**: `anthropic/claude-haiku-5.5` ya figuraba como
`openrouter` (verificado con `git grep`).

## Decisiones

- **El banco mide, no arregla.** Los 20 textos de ruteo son los de la tabla §4.1 del informe
  (coinciden literalmente) con el **rol correcto** como esperado; R02, R03 y R11 quedan como
  misroutes documentados y la prueba real solo exige exactitud ≥ 0.80 y esos 3 ids
  (comentario: B2 la endurecerá).
- **Costo como chequeo determinista = acumulado + tope.** El costo del agente se extrae del
  `run_result` del hijo (`usage.totalCost`) y se suma al acumulado; el tope decide antes de
  lanzar cada caso y antes de cada juez. No se anula un caso por pasarse del **estimado**
  (eso ensuciaría la señal de calidad); el estimado solo decide si se lanza.
- **Parseo del juez:** tolerante con la forma (JSON suelto, cercas ```json, texto alrededor)
  y estricto en lo esencial (puntaje 0-10, un booleano por criterio, en orden). Un JSON
  inválido o un error de API deja `error_juez` con el texto crudo recortado a 300 caracteres
  y el costo pagado se registra igual.
- **Clon:** `git clone --local` desde el HEAD del repo principal, `origin` eliminado y
  **verificado** vacío (si queda algún remoto → `ClonError`), junction `.venv` por `mklink /J`,
  `.git/info/exclude` con los artefactos. Al borrar: **primero** la junction con `rmdir`
  (nunca `rd /s` sobre ella) y después el árbol (`shutil.rmtree` con reintento de permisos).
  Se borra en `finally`, incluso si el despacho lanza excepción.
- **Clave de OpenRouter:** patrón del radar (`OPENROUTER_API_KEY`, `.env` vía `dotenv`), lazy:
  la capa 1 nunca la toca. No se abre `.env`, no se imprime y no se usa `-k/--key`.
- **Sin `--tareas` no se gasta:** el CLI cae a `--solo-ruteo`; `--tope` sobreescribe el tope
  y siempre se imprime el vigente. Si `ECOSISTEMA_DELEGATION_DEPTH` ya está definida, aborta
  con mensaje claro (no se modifica).
- **Las tareas T01–T05 son de solo lectura** y se responden leyendo pocos archivos: `audit_secrets`
  (T01), etapas 1 y 2 del radar (T02), `GUARDRAILS.md` de genealogía sin datos de personas (T03),
  `CONVENCION_DOCUMENTOS.md` (T04) y la cadena del costo en el ledger (T05). Todas terminan con
  la cláusula «Solo lectura: no crees, edites ni borres archivos; responde en menos de 15 líneas.»
  y llevan `respuesta_referencia` verificada contra el repo.

## Pruebas

| Momento | Comando | Resultado |
|---|---|---|
| Línea base (HEAD `f686641`) | `& .venv\Scripts\python.exe -m pytest -q` | **383 passed**, 17 warnings (16,82 s) |
| Línea base | `& .venv\Scripts\python.exe -m ruff check .` | `All checks passed!` |
| Después | `& .venv\Scripts\python.exe -m pytest -q` | **427 passed**, 17 warnings (17,53 s) |
| Después | `& .venv\Scripts\python.exe -m ruff check .` | `All checks passed!` |
| Humo capa 1 | `& .venv\Scripts\python.exe -m src.systems.evals.ejecutar_evals --solo-ruteo` | **17/20** (exactitud 0.850), 2 aciertos por fallback; misroutes R02, R03, R11 |

Rondas de corrección: dos, ambas en las pruebas nuevas (no en producción): una prueba de
ruteo esperaba mal el caso de fallback y el fake de `git status` comparaba con la raíz
equivocada; se corrigieron y la suite quedó en verde. No se tocó ninguna prueba existente.

## Revisión con agy

**revisión agy: omitida por indicación del encargo (cuota).** El encargo 22 ordena expresamente
no correr `agy` ni `scripts\revisar_con_agy.ps1`. No se falsifica ninguna revisión.

| Hallazgo | Gravedad agy | Veredicto | Motivo | Acción |
|---|---|---|---|---|
| — | — | — | Sin revisión de agy (omitida por indicación del encargo) | — |

## Pendientes para Jeremy / Nexo

- **El juez aún no se corrió con dinero real:** esta tarea solo ejecutó `--solo-ruteo` (gratis).
  Las corridas `--tareas N` las hace Nexo; el resultado queda en `logs/evals/`.
- **Bloque B (B2)** endurecerá `test_ruteo_real_solo_mide_los_3_misroutes_conocidos` cuando
  corrija H-3: hoy solo exige exactitud ≥ 0.80 y los 3 misroutes documentados.
- **SkillOpt depende de este banco** (necesita el puntaje por caso para optimizar skills).
- Los despachos reales siguen cerrando con `procedencia_rechazada / procedencia=UNKNOWN`
  (pendiente conocido): el banco lo registra en `cierre` y juzga igual el texto si existe.

## Dependencias nuevas

Ninguna. Solo biblioteca estándar (`json`, `subprocess`, `shutil`, `os`, `datetime`) y módulos
existentes (`src.core.enrutador`, `src.core.delegacion`, `src.systems.radar.cliente_openrouter`).

## Costo estimado

Corrida acotada (capa 1 gratis, 44 pruebas nuevas, documentación y push). Sin llamadas al juez:
por debajo del tope de US$ 0.12 del encargo.

