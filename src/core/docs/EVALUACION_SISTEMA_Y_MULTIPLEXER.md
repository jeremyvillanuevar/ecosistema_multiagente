---
tipo: referencia
estado: historico
fecha: 2026-12-06
tema: Evaluacion del sistema y multiplexer
resumen: Evaluacion del sistema multiagente y analisis de si Cline funciona como multiplexer; estado superado.
reemplazado_por: docs/auditorias/2026-12-14_auditoria_integral.md
---

> Superado por docs/auditorias/2026-12-14_auditoria_integral.md (14-dic-2026); descripción de roles y hallazgos válida solo a 6-dic.

# Evaluación del Sistema Multiagente y Análisis de Multiplexer

> Autor: `rol-arquitecto`. Fecha: 2026-12-06.
> Alcance: núcleo (`src/core/`), delegación, enrutamiento, gobernanza de modelos y radar
> (`src/systems/radar/`).
> Entregables: (1) evaluación detallada del sistema implementado; (2) análisis de si Cline,
> tal como se usa hoy, funciona como *multiplexer* o si conviene cambiar de enfoque; (3) prompt
> listo para un modelo de mayor capacidad que investigue el multiplexer óptimo
> (`src/core/docs/PROMPT_INVESTIGACION_MULTIPLEXER.md`).
> Evidencia recogida por ejecución local: `pytest` (126 passed en `src/core/`, 5 passed en
> `src/systems/radar/`), CLI `python -m src.core.enrutador`, resolución de rutas y `git log`.

---

## 0. Resumen ejecutivo

El ecosistema es un orquestador multiagente **de gobernanza fuerte** construido sobre tres
pilares sanos: (a) **SSOT + paridad** (`config_roles_modelos.json` espejo de los `SKILL.md`,
con test de paridad y generación del `REGISTRO_ROLES.md`), (b) **despacho con modelo forzado**
(`delegacion.py` invoca `cline-cli --provider/--model/--system`) con cortacircuito de
profundidad, idempotencia y modo *detach/monitor*, y (c) **enrutamiento por significado**
(TF-IDF hermético sobre las descripciones/ejemplos del SSOT, fail-closed a `rol-arquitecto`).

Los patrones de auditoría están correctamente nombrados y, en su mayoría, implementados:
fail-closed, provenance logging, circuit breaker, idempotencia, parity test, tripwire de
procedencia del SSOT, aislamiento de suscriptores, allowlist.

**Veredicto del sistema:** *sólido en diseño, con deuda de migración y con su control más
importante delegado al texto.* Los dos riesgos reales no son del modelo ni del circuito, sino
(i) el **radar conserva rutas legacy rotas** tras la migración a `src/` (y sus tests las
enmascaran) y (ii) la **gobernanza del orquestador es textual, no ejecutable**: nada impide
que el LLM raíz responda o edite el SSOT directamente (el propio dictamen
`session_1796589024471_3iomt` documenta un caso).

**Veredicto del multiplexer:** **Cline, tal como se usa hoy, NO es un multiplexer.** Es un
*ejecutor de un solo agente con modelo fijado*, lanzado por un despachador propio
(`delegacion.py`) que multiplexa *trabajos* en archivos de log, sin vista unificada ni
*attach*. No conviene "cambiar a un multiplexer" como capa principal en un ecosistema
Windows + `.venv`: conviene **formalizar `delegacion.py` como supervisor** (tope de
concurrencia + vista multiplexada de `deleg_*.out.json`) y, solo si se necesita operación
concurrente real, evaluar un supervisor cross-platform o un orquestador agéntico tipo
orca/t3/orc **como vista**, nunca como sustituto de la vía forzada.

---

## 1. Inventario y capas

| Capa | Ubicación | Contenido |
| :--- | :--- | :--- |
| Núcleo (Capa 0) | `src/core/` | delegación, enrutador, gobernanza de modelos, guardrails LLM, event-bus, auditoría, logging/consola UTF-8, QA, DB. |
| Skills (prompts) | `src/skills/rol-*/` | 9 roles, cada uno con `SKILL.md` (modelo declarado + instrucciones). |
| Sistemas | `src/systems/genealogia/`, `src/systems/radar/` | Dominio (GEDCOM) y radar tecnológico (pipeline por eventos). |
| Compartido | `shared/` | Ontología, protocolos, glosario, registro de roles generado, DB SQLite, docs. |

Los 9 roles registrados son: `rol-admin`, `rol-arquitecto`, `rol-auditor-max`, `rol-aula`,
`rol-escriba`, `rol-investigador`, `rol-vigia`, `rol-genealogia`, `rol-ejecutor`.

---

## 2. Evaluación por componente

### 2.1 Núcleo (`src/core/`)

| Módulo | Qué hace | Valoración |
| :--- | :--- | :--- |
| `event_bus.py` | Pub/sub en proceso; `publish` aísla cada suscriptor (fail-soft + logging). | **Bien**: patrón "aislamiento de suscriptores / backpressure". Limitación: en memoria, sin persistencia, sin *dead-letter*, sin *retry*. |
| `auditoria.py` | Decorador `log_execution` para funciones críticas. | **Riesgo menor**: registra `Args: {args}` y `Kwargs` en el log → puede **filtrar secretos** si una función recibe un token. |
| `logging_config.py` / `consola.py` | Fuerza UTF-8 en consola y `FileHandler`. | **Bien**: elimina el `UnicodeEncodeError` cp1252 de Windows (idempotente y seguro bajo pipes). |
| `guardrails_llm.py` | Punto de entrada único `llamar_bionic_seguro` + allowlist fail-closed de modelos (`config_guardrails_llm.json`). | **Bien en diseño**, pero **eludible** (ver H5). |
| `ejecutor_bionic.py` | El modelo local propone una acción; Python la valida (pydantic + allowlist de comandos + bloqueo de metacaracteres `; & \| > < \` $`). | **Bien**: sandbox razonable. **Deuda**: `ACCIONES_SISTEMA["correr_radar"]` apunta a `src/systems/radar/ejecutor.py` (no existe) y el `Literal` de acciones no cubre esas entradas (referencias muertas). |
| `qa_verificador.py` | Envuelve `ruff` + `pytest`; health de Bionic; lee logs. | **Gate advisory**: usa `check=False` y no propaga el código de salida → imprime pero no bloquea. Además `bionic_logs` hardcodea una ruta de usuario como fallback. |
| `init_db.py` | Esquema SQLite (`finops_log`, `radar_vistos`, `personas`). | Correcto como SSOT de esquema. |
| `config_app.py` | `pydantic-settings` desde `.env`. | **Drift**: expone `TELEGRAM_TOKEN` mientras el radar usa `TELEGRAM_BOT_TOKEN`. |

### 2.2 Delegación (`src/core/delegacion.py`)

Es la pieza más madura. Implementa:

- **Modelo forzado**: `construir_comando` arma `cline-cli --provider/--model/--system` (el
  `--system` embebe el `SKILL.md` + el guardrail `TERMINAL`). Resuelve la herencia de modelo
  del incidente `session_1796575531144_tdfnn`.
- **Cortacircuito de profundidad**: `MAX_DEPTH=1`, `ECOSISTEMA_DELEGATION_DEPTH`, y el hijo es
  un agente **TERMINAL** (no re-delega). `DelegacionBloqueadaError` es fail-closed.
- **Idempotencia**: ledger `logs/delegacion_idempotencia.jsonl`, *record-on-success* (solo
  `estado="completado"` bloquea por TTL 300s; `"lanzado"` bloquea 90s). Corrige el "ledger
  envenenado" del incidente de timeout.
- **Detach + monitor**: `--detach --espera N` lanza en segundo plano con salida a
  `logs/deleg_<clave>.out.json`; `--monitor` hace la espera **dentro de Python** y sale al
  primer evento `done` (evita el guard anti-bucle del arnés por `Start-Sleep`+`tail` repetidos).

**Debilidades:**
- **Acoplamiento a Cline CLI**: `_ruta_cline_cli()` asume `cline-cli.exe` en
  `%LOCALAPPDATA%\Cline` o en `PATH`; el fin del hijo se detecta parseando el JSONL de Cline
  (`event.type=="done"` / `run_result`). Cambiar de runtime = reescribir la integración.
- **Idempotencia por `sha256(rol+tarea)`**: dos consultas legítimas idénticas del usuario
  dentro de 300s se suprimen (trade-off aceptado, pero conviene un `force`).
- **Sin tope de concurrencia**: el cortacircuito limita profundidad, no el número de despachos
  de nivel raíz concurrentes.
- **Provenance tautológica** (ver H4).
- El hijo re-lee `.clinerules` porque corre con `--cwd=_ROOT`; se neutraliza con el guardrail
  `TERMINAL` **inyectado por prompt** (mitigación textual, no ejecutable).

### 2.3 Enrutamiento (`src/core/enrutador.py`)

- **Diseño**: vectoriza (TF-IDF local, stdlib pura, determinista) la `descripcion` + `ejemplos`
  de cada rol del SSOT y asigna la consulta al rol más parecido. Normaliza acentos, quita
  *stopwords* del español y trunca a raíz (flexiones). Cero dependencias, reproducible en CI.
- **Contrato fail-closed**: solo enruta roles registrados y `enrutable != false` (`rol-admin`
  queda excluido); confianza insuficiente o empate sin margen ⇒ `fallback` a `rol-arquitecto`.
  Etapa 2 opcional (`--llm`): un clasificador acotado solo puede **elegir dentro del top-k**;
  cualquier salida libre del LLM se descarta.
- **Verificación (ejecución)**: `python -m src.core.enrutador --query "investiga el mejor
  multiplexer ..."` → `rol-arquitecto` (semántico, confianza 0.5088). El golden set de
  `test_enrutador.py` (18 casos) y el *leave-one-out* (piso 45 %) pasan.

**Debilidades:**
- Es **léxico**: sinónimos ausentes de los `ejemplos` no se entienden (reconocido en el doc).
- Umbrales (`0.12` / `1.15`) calibrados a mano sobre un corpus pequeño; el piso LOO del 45 %
  es un mínimo de regresión, no una métrica de calidad.
- `rol-arquitecto` es a la vez rol real y *fallback*: el ruido puede confundirse con una
  decisión intencional (falta una señal `metodo=fallback` explícita en la traza de negocio).

### 2.4 Gobernanza de modelos (`gate_modelos.py`, `candado_ssot.py`, paridad)

- **Registro SSOT** `config_roles_modelos.json` espejo de los `SKILL.md`; `test_paridad_roles_modelos.py`
  impide el *drift* y exige que todo modelo declarado esté en la allowlist del guardrail LLM.
- **Provenance logging** en `logs/model_provenance.jsonl` (declarado vs real, MATCH/MISMATCH).
- **Candado de procedencia del SSOT** (`candado_ssot.py` + `ssot_gobernanza.json`): el SSOT se
  sella con `hash` SHA-256 + procedencia; `sellar()` es fail-closed (exige profundidad ≥ 1 y
  rol `rol-arquitecto`). Una edición directa deja el sello obsoleto y `test_candado_ssot.py`
  falla. Es un *tripwire* de drift procedural, no una tabla ni un candado criptográfico.
- **Verificación (ejecución)**: `pytest src/core/` → **126 passed**; la procedencia registrada
  más reciente es `MATCH` para `rol-genealogia` y `rol-arquitecto`.

**Debilidades:**
- **Colapso de tiers (H2)**: los 9 roles apuntan al mismo modelo; `_prioridades` low/mid/max y
  `config_modelos.json` son idénticos ⇒ la prioridad es decorativa y se perdió el modelo local
  gratuito (`rol-ejecutor` pasó de Bionic a remoto de pago).
  > *S2.26 (H-13, E2): `_prioridades` y `config_modelos.json` eliminados; los tiers viven en el SSOT (`_tiers`) y el guardrail los deriva; allowlist y precios se comprueban por paridad (`src/core/test_paridad_roles_modelos.py`). El colapso de tiers a un solo modelo sigue siendo la decisión vigente: no se cambió ningún modelo.*
- **Provenance tautológica (H4)**: `lanzar_agente_rol` registra la comparación del modelo
  **que él mismo fuerza** contra el declarado ⇒ siempre MATCH; no verifica el modelo real del
  hijo (aunque el `run_result` del JSONL **sí** trae `model.id`).
- El sello cubre `config_roles_modelos.json`, pero **no** los `SKILL.md` (cubiertos por el
  parity test, no por el sello).

### 2.5 Radar (`src/systems/radar/`)

- **Diseño (coreografía por eventos)**: `INICIO_PROCESO_RADAR` → curador (Bionic local) →
  `CURACION_FINALIZADA` → analista (OpenRouter) → `ANALISIS_FINALIZADO` → notificador (Telegram).
  Desacople correcto vía `event_bus`; FinOps con alerta mensual (`FINOPS_ALERT_USD`).
- **Tests**: `pytest src/systems/radar/` → **5 passed**.

**Debilidades (críticas):**
- **Rutas legacy rotas tras la migración a `src/` (H1)**: en `etapa1_curador.py` y
  `notificador_telegram.py`, `ROOT = Path(__file__).resolve().parents[1]` resuelve a
  `src/systems/` (no a la raíz). Verificado por ejecución: `DB_PATH` =
  `src/systems/shared/db/ecosistema.db` → **no existe**; `SKILL_PATH` y `RSS_CONFIG`
  (`sys3_radar_ia/fuentes_rss.json`) tampoco. En `etapa2`, `REPORT_DIR = Path("sys3_radar_ia/reportes")`
  (no existe) y `DB_PATH = Path("shared/db/ecosistema.db")` depende del **CWD**.
- **Los tests enmascaran el drift**: `test_etapa2_analista.py` y `test_etapa3_radar.py`
  monkeypatchean `DB_PATH`/`REPORT_DIR`, por lo que pasan aunque las rutas de producción estén
  rotas. Es un falso verde.
- **Guardrail eludido (H5)**: `etapa2` llama a OpenRouter con `requests` directo y
  `ejecutor_bionic` usa el SDK `openai` directo; solo `etapa1`/enrutador pasan por
  `llamar_bionic_seguro`. La allowlist fail-closed no cubre esos caminos.
- **Costos hardcodeados** en `etapa2` (`0.00000015` / `0.0000006`) ⇒ riesgo de *cost drift*.
- `src/systems/radar/SKILL.md` contiene el skill de **auditoría de secretos** (no de radar):
  nombre y contenido no coinciden.

### 2.6 Transversal (QA, CI, observabilidad, seguridad)

- **QA**: `qa_verificador.py` es *advisory* (no bloquea). `pytest src/core/` 126 passed;
  `ruff` limpio (según CI local).
- **CI** (`.github/workflows/ci.yml`): `windows-latest` + **Python 3.10**, mientras el venv
  local es **3.14.3** ⇒ *version skew* (H7).
- **Observabilidad**: hay logs (`ecosistema.log`, `model_provenance.jsonl`,
  `delegacion_idempotencia.jsonl`, `deleg_*.out.json`), pero sin *tracing* ni *dead-letter*
  (BACKLOG FASE 3 pendiente).
- **Seguridad**: allowlist, `.env`, `audit_secrets.py`; sin secretos hardcodeados detectados.
  Puntos grises: `auditoria.py` loguea args; `qa_verificador` hardcodea una ruta de usuario.

---

## 3. Hallazgos priorizados

| # | Severidad | Hallazgo | Evidencia |
| :-- | :-- | :-- | :-- |
| H1 | **Alta** | Radar: rutas legacy rotas tras la migración a `src/` (`parents[1]` → `src/systems`; `sys3_radar_ia/...` inexistente; `DB_PATH` relativo al CWD). | Ejecución de resolución de rutas (`DB_PATH ... exists: False`); `Test-Path ./sys3_radar_ia` = False. |
| H2 | **Alta** | Colapso de tiers de modelos: 9 roles → 1 modelo; `_prioridades` y `config_modelos.json` idénticos; prioridad decorativa; pérdida del modelo local gratuito. | Script: `modelos distintos: {deepseek/deepseek-v4.1-flash}`. |
| H3 | **Alta** | La gobernanza del orquestador es **textual**: `.clinerules`/`SKILL.md` ordenan `--auto`, pero nada ejecutable impide responder o editar el SSOT directamente. | Dictamen `session_1796589024471_3iomt` (0 llamadas a la vía forzada); `test_enrutador` solo verifica que el texto exista. |
| H4 | Media | Provenance tautológica: se registra el modelo forzado vs el declarado (siempre MATCH), no el modelo real del hijo. | `delegacion.lanzar_agente_rol`; el `run_result` sí trae `model.id`. |
| H5 | Media | Guardrail LLM eludible: `etapa2` y `ejecutor_bionic` no pasan por `llamar_bionic_seguro`. | `requests.post` directo en `etapa2`; SDK `openai` en `ejecutor_bionic`. |
| H6 | Media | Sin tope de **concurrencia** (solo de profundidad) ni *dead-letter queue*. | `MAX_DEPTH` en `delegacion.py`; glosario §E marca DLQ como pendiente. |
| H7 | Media | *Version skew* de entorno: CI en Python 3.10 vs venv local 3.14.3. | `.github/workflows/ci.yml`; `sys.version`. |
| H8 | Baja | QA *advisory*: `qa_verificador` no propaga el código de salida; `bionic_logs` hardcodea ruta de usuario. | `run_qa_suite` (`check=False`). |
| H9 | Baja | Drift de nombres/legado: `sys2_genealogia`, `sys3_radar_ia`, `shared/skills`; `config_app.TELEGRAM_TOKEN` vs `TELEGRAM_BOT_TOKEN`; `radar/SKILL.md` = skill de auditoría. | Código + `Test-Path` (False). |
| H10 | Baja | Referencias muertas: `ACCIONES_SISTEMA["correr_radar"]` → `src/systems/radar/ejecutor.py` (no existe); `src/core/ejecutor_bionic.py.tmp` en el árbol. | Código. |

---

## 4. Veredicto del sistema

**Fortalezas (conservar):** SSOT + paridad + artefacto derivado; despacho con modelo forzado;
cortacircuito de profundidad + agente TERMINAL; idempotencia *record-on-success*; *detach* +
*monitor* (resuelve timeout de shell y anti-bucle del arnés); enrutamiento semántico hermético
con fail-closed; event-bus con aislamiento; guardrails de escritorio por allowlist; hardening
UTF-8.

**Riesgos a cerrar (ordenados):**
1. **H1 (radar)** — corrección de rutas a `parents[3]` / ruta absoluta derivada del SSOT y
   tests que **no** monkeypatcheen la ruta de producción (que la resuelvan y la verifiquen).
2. **H3 (gobernanza textual)** — el control más importante no es ejecutable. Propuesta: un
   *pre-flight hook* que verifique la procedencia antes de aceptar una edición del SSOT y que
   exija la traza de enrutamiento en la sesión del orquestador (más allá del texto).
3. **H4 (provenance)** — comparar `run_result.model.id` del hijo contra el declarado y llamar
   a `exigir_procedencia` con el modelo **observado**.
4. **H2 (tiers)** — restaurar la semántica low/mid/max (y el modelo local para `rol-ejecutor`)
   o retirar el campo para no aparentar una política que no existe.
5. **H5–H10** — unificar el acceso LLM por el guardrail; tope de concurrencia + DLQ; alinear
   la versión de CI con el venv; endurecer el gate de QA; limpiar drift de nombres.

**Nota de arquitectura:** ninguno de los defectos observados es del *modelo* ni del *circuito*
de despacho; son de **rutas (migración)**, **ejecutabilidad de la gobernanza** y **observabilidad**.

---

## 5. ¿Cline es un multiplexer? Análisis y recomendación

### 5.1 Qué "multiplexa" hoy el ecosistema

El rol funcional que aquí llamamos *multiplexer* es **ejecutar y observar N agentes a la vez**
(uno por rol/tarea), cada uno con su modelo fijado, su prompt y su salida capturada, bajo
gobernanza (tope de profundidad, idempotencia, provenance). Hoy eso lo hace
**`delegacion.py` + `event_bus.py` + archivos de log**:

- Fan-out: un `subprocess.Popen(cline-cli ...)` por despacho.
- Salida por trabajo: `logs/deleg_<clave>.out.json` (JSONL).
- Observación: `--monitor` (sondeo acotado en proceso).
- Choreografía de sistema: `event_bus` (en proceso) para el radar.

Eso es un **job-runner / supervisor-lite**, no un multiplexer: no hay vista unificada de
todos los agentes vivos, ni *attach* interactivo, ni *restart*/políticas, ni cola con tope de
concurrencia.

### 5.2 Cline, tal como se usa hoy, NO es un multiplexer

- Un proceso `cline-cli` atiende **una** conversación. El JSONL del hijo trae
  `agentId`/`conversationId`/`parentAgentId` (Cline tiene noción interna de subagentes), pero el
  ecosistema **desactiva** esa anidación (guardrail `TERMINAL` + `MAX_DEPTH=1`). Por tanto Cline
  se usa como **worker de un solo disparo**.
- El multiplexado real lo aporta el *wrapper* propio (`delegacion.py`), no Cline.
- Conclusión: **no**, Cline no es multiplexer; es un *ejecutor con modelo fijado*.

### 5.3 ¿Conviene cambiar hacia un multiplexer? Criterios y opciones

Antes de adoptar nada, fijar criterios (los mismos que exige la gobernanza actual):

| Criterio | Por qué importa aquí |
| :-- | :-- |
| **Windows nativo** | El ecosistema es Windows + `.venv`; tmux/screen son Unix (requieren WSL/msys2 → capa extra). |
| **Compatibilidad con modelo forzado** | Debe respetar `--provider/--model` por rol; si hereda el modelo del padre, **viola** la gobernanza (incidente `session_1796575531144_tdfnn`). |
| **Tope de concurrencia / anti-spawn-storm** | Un multiplexer que facilita abrir N paneles puede **romper** el cortacircuito. |
| **Captura estructurada + attach** | Necesitamos leer la salida JSONL y, si hace falta, adjuntarse a un agente vivo. |
| **Supervisión (restart/backoff)** | Fiabilidad y backpressure. |
| **Costo/dependencia** | No introducir un segundo SO ni un servicio pesado sin justificarlo. |

Clases de herramienta (a verificar con documentación viva, ver prompt):

1. **Multiplexer de terminal de SO**: `tmux`, `screen`, `zellij` (Unix; en Windows vía WSL/msys2),
   `wezterm` (multiplexor de paneles cross-platform, Windows nativo), **Windows Terminal**
   (tabs/paneles nativos). Multiplexan *streams* para humanos; no conocen roles ni modelos.
2. **Supervisores de procesos**: `Process Compose`, `supervisord`, `honcho` (cross-platform;
   políticas de reinicio/backoff). No son interactivos pero cubren *restart*/supervisión.
3. **Orquestadores agénticos / "dashboards de agentes"**: la clase tipo **orca / t3 / orc**
   (y otros como Cline Kanban). Multiplexan *agentes* con UI; hay que auditar si **fijan
   modelo por rol** (si no, solo pueden ser una **vista**, nunca el motor de despacho).

> Nota de honestidad metodológica: los nombres `rex`, `orca`, `t3`, `orc` son ambiguos y
> pueden ser herramientas recientes/niche. No deben asumirse: el prompt de §6 obliga a
> **verificarlos con sus docs/README oficiales** y a citar fuentes.

### 5.4 Recomendación escalonada (arquitecto)

- **Corto plazo — sin dependencias nuevas.** Formalizar `delegacion.py` como **supervisor**:
  (a) semáforo de concurrencia configurable; (b) comando "dashboard" que multiplexa en una
  sola vista el estado de todos los `deleg_*.out.json` (rol, modelo, estado, últimas líneas);
  (c) opcional `--force` para saltar la idempotencia. Esto entrega ~80 % del valor con **cero
  riesgo de plataforma** y **preservando** el cortacircuito. Es lo que el arquitecto puede
  aprobar y especificar sin depender de terceros.
- **Medio plazo — evaluar (piloto).** Si se necesita operación concurrente real: un supervisor
  cross-platform (`Process Compose`/`honcho`) para políticas de reinicio, y/o paneles de
  **Windows Terminal** o **wezterm** para *attach* humano. Regla: la supervisión **envuelve**
  a `delegacion.py`; nunca lo reemplaza.
- **Largo plazo — investigar.** Orquestadores agénticos (orca/t3/orc): adoptar **solo como
  vista/UI** sobre la vía forzada si no pueden fijar modelo por rol; si lo pueden fijar y pasan
  la auditoría de gobernanza, evaluar como capa de ejecución.
- **tmux en particular:** excelente en Unix, pero **no recomendado como capa principal** aquí
  por el requisito Windows-nativo; solo si el equipo mueve la ejecución de agentes a WSL/Linux.

**Decisión de arquitectura:** no "cambiar el enfoque hacia un multiplexer". **Extender
`delegacion.py` a supervisor con vista multiplexada** y tratar cualquier multiplexer externo
como capa opcional de observación/supervisión subordinada a la gobernanza existente.

---

## 6. Prompt para investigar el multiplexer óptimo

El prompt listo para enviar a un modelo de mayor capacidad está en:

- `src/core/docs/PROMPT_INVESTIGACION_MULTIPLEXER.md`

Incluye: contexto del ecosistema, criterios de evaluación, candidatos a verificar (tmux,
zellij, screen, wezterm, Windows Terminal, Process Compose, supervisord, honcho y la clase
orca/t3/orc/rex), formato de salida exigido (matriz de decisión + diseño de integración) y las
restricciones de gobernanza que la solución **no** puede violar.

