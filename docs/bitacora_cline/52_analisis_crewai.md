---
tipo: bitacora
estado: vigente
fecha: 2026-12-31
tema: Analisis comparativo de CrewAI frente al Ecosistema
resumen: Analisis verificable de CrewAI (MIT, Python) frente al Ecosistema Multiagente: veredicto de no adopcion, patrones portables priorizados, ventajas propias y telemetria.
---

# Análisis técnico comparativo de CrewAI frente al Ecosistema Multiagente

- **Fecha de corte:** 2026-12-31 (Lima, UTC-5)
- **Encargo:** Análisis comparativo de CrewAI (`https://github.com/crewAIInc/crewAI`, `https://docs.crewai.com`) frente al Ecosistema Multiagente (`logs/crewai_analisis_encargo.md`).
- **Dueño:** `investigador-ia` (Nivel 1, agente terminal de solo investigación).
- **Rama:** `PER0`.
- **Modelo de referencia:** `docs/bitacora_cline/50_analisis_found.md` (mismo criterio de trazabilidad de fuentes, separación entre verificado y no verificado, y foco en patrones portables).

---

## 1. Resumen ejecutivo y veredicto

> **Veredicto: NO adoptar CrewAI ni como base arquitectónica ni como dependencia Python (`pip`/`requirements.txt`). Portar únicamente 3–4 patrones acotados en Python puro (empezando por salida estructurada + guardrails por tarea y paso explícito de contexto entre despachos).**

La hipótesis inicial del encargo se **confirma**, pero con un **matiz técnico importante** que evita un descarte impreciso:

- **Qué NO es cierto como motivo de descarte:** CrewAI **no** obliga a pagar APIs propietarias de OpenAI/Anthropic. Admite integraciones nativas, routing por **LiteLLM** (`crewai[litellm]`, incluyendo **Ollama** local) y una interfaz **`BaseLLM`** para conectar cualquier cliente HTTP o modelo personalizado.
- **Por qué la evidencia real sí confirma el NO adoptar:**
  1. **Impedancia arquitectónica con nuestros motores CLI de costo ≈ US$0 (`agy` y `cline`):** `BaseLLM.call(messages, tools, ...)` espera un endpoint *stateless* de *chat completions* sobre el cual CrewAI ejecuta su propio bucle ReAct y sus herramientas. En nuestro Ecosistema, `agy` y `cline` **ya son agentes completos** con su propio bucle agéntico, herramientas de archivo/terminal, gestión de contexto, hooks `PreToolUse` y cuotas de suscripción. Envolver `agy`/`cline` en `BaseLLM` generaría un doble bucle agéntico ineficiente o anularía sus herramientas y hooks; por el contrario, usar CrewAI directamente contra APIs (OpenRouter/Anthropic/OpenAI) convertiría trabajo que hoy cuesta ≈ US$0 en suscripción en gasto variable por token multiplicado por las rondas internas del framework.
  2. **Límite real de modelos locales en nuestro hardware (32 GB RAM sin GPU):** aunque CrewAI soporta Ollama/Bionic local, su documentación advierte truncamiento de ventana por defecto (~6 963 tokens: 85 % de 8 192 para modelos no catalogados) y exigencia de *function calling* fiable. Los modelos <7B cuantizados locales no sustituyen a las bolsas `agy-gemini`/`agy-claude` ni al preset `openrouter/@preset/ejecutor-cohere-fp8` para ingeniería de repositorio.
  3. **Incompatibilidad de versión de Python y peso de dependencias:** `crewai` declara `requires-python = ">=3.10,<3.14"`, lo que choca con nuestro objetivo declarado en CI (`python-version: 3.14`, `ruff.toml` `py314`) y con el intérprete `3.15.2` disponible en máquina (`BACKLOG.md`, `ENV-1`). Además arrastra ~32 dependencias directas (`lancedb`, `qdrant-client`, `opentelemetry-*`, `instructor`, `pdfplumber`, `openpyxl`, `pydantic-settings`, etc., esta última ya descartada como «no aplica por ahora» en `BACKLOG.md`).
  4. **Gobernanza más débil que la del Ecosistema:** carece de SSOT sellado contra auto-modificación (`candado_ssot`), fronteras de escritura por glob/rol a nivel de hook OS (`PreToolUse`/`fronteras_roles`), cascada multi-bolsa por cuota CLI con circuit breaker (`bolsas_motores`), procedencia verificada vs declarativa (`ADR-007`/`ADR-008`), gobierno evolutivo de skills (`SkillOpt`) y memoria auditable en git (`ADR-003`).
  5. **Telemetría activa por defecto (`opt-out`):** envía trazas OpenTelemetry a `telemetry.crewai.com` salvo desactivación explícita por variables de entorno, lo que contradice el principio *fail-closed* de mínimo tráfico saliente del Ecosistema.

**Clasificación Radar (`investigador-ia`):**
- **Categoría:** `ORQUESTADOR`
- **Relevante:** `true` (aporta patrones claros de orquestación determinista estilo Flows, validación por tarea con `output_pydantic` + `guardrails` y vistas `MemorySlice`, aunque no se adopte la librería).
- **Justificación técnica:** CrewAI aporta patrones maduros de validación de salida con guardrails reintentables y flujos deterministas tipados que mejoran nuestra orquestación en Python. Sin embargo, su modelo basado en APIs por token/LiteLLM choca con nuestros agentes CLI de suscripción (≈ US$0), exige Python `<3.14` y arrastra telemetría `opt-out` y ~32 dependencias innecesarias.

---

## 2. Alcance y trazabilidad de fuentes

La investigación externa se realizó en **modo solo lectura** mediante consultas a la documentación oficial, el repositorio de GitHub y metadatos de PyPI (sin instalar `crewai`, sin clonar el repositorio y sin leer `.env` ni `shared/db/`).

- **Verificado en documentación oficial y fuentes externas (2026-12-31):**
  - Repositorio `https://github.com/crewAIInc/crewAI`: licencia MIT (`LICENSE`), métricas públicas (~62 000+ stars, ~9 700+ forks), estructura monorepo (`lib/crewai/pyproject.toml`).
  - Metadatos PyPI de `crewai` (serie `1.15.x`, última consultada `1.15.54`): `requires-python = ">=3.10,<3.14"` y ~32 dependencias directas (`aiofiles`, `aiosqlite`, `httpx`, `jinja2`, `json-repair`, `lancedb`, `mcp`, `openai`, `opentelemetry-api`/`sdk`/`exporter-otlp-proto-http`, `pydantic`, `pydantic-settings`, `qdrant-client`, `pdfplumber`, `openpyxl`, `instructor`, `tokenizers`, etc.); `litellm` como extra opcional (`crewai[litellm]`) con política de pineo estricto.
  - Documentación oficial `https://docs.crewai.com`:
    - Conceptos de `Agent` (`role`, `goal`, `backstory`), `Task` (`description`, `expected_output`, `context`, `output_pydantic`, `output_json`) y `Guardrails` (`guardrail`, lista secuencial `guardrails`, `guardrail_max_retries=3`, funciones Python `(bool, resultado_o_error)` y guardrails basados en LLM).
    - Procesos de `Crew`: `Process.sequential` y `Process.hierarchical` (`manager_llm`, `manager_agent`, `allow_delegation`).
    - `Flows`: decoradores `@start`, `@listen`, `@router`, combinadores `or_`/`and_`, estado tipado `Flow[BaseModel]` y `@persist` con `SQLiteFlowPersistence`.
    - `Memory` (sistema unificado `Memory` sobre `LanceDB` con inferencia LLM de *scopes*, *recall* compuesto por similitud/recencia/importancia y `MemorySlice` con `read_only=True`; y arquitectura clásica ChromaDB para *short-term*/*entity* + SQLite para *long-term* con `CREWAI_STORAGE_DIR`).
    - `Knowledge` (RAG agéntico provider-neutral; `Qdrant` con `fastembed` local por defecto y `ChromaDB` opcional).
    - `Tools` y soporte **MCP** (transportes `stdio`, `SSE` y `Streamable HTTP`, recomendaciones de enlace a `127.0.0.1` y validación de origen).
    - `LLM` (proveedores nativos OpenAI/Anthropic/Gemini/Azure/Bedrock, `LiteLLM` para Ollama/otros y subclase personalizada `BaseLLM`).
    - `Telemetry` y `Tracing` (`telemetry.crewai.com:4318/v1/traces`, datos recopilados vs excluidos, `share_crew`, variables `CREWAI_DISABLE_TELEMETRY`, `CREWAI_DISABLE_TRACKING`, `OTEL_SDK_DISABLED`, `CREWAI_TRACING_ENABLED`, `tracing=False` y `crewai traces disable`).
- **Sin verificar directamente en origen (declarado explícitamente):**
  - Lectura línea a línea del archivo fuente `telemetry.py` en la versión `1.15.54` para comprobar si existe algún evento residual cuando solo se define una de las tres variables de entorno (se cita el contrato documentado oficialmente).
  - Benchmarks propios de latencia/consumo de CrewAI ejecutado en este equipo (el encargo prohíbe instalar `crewai`).
- **Referencias locales verificadas en el repositorio:**
  - `AGENTS.md`, `shared/ontologia_ecosistema.md`, `shared/REGISTRO_ROLES.md`, `shared/PROTOCOLOS_OPERATIVOS.md`.
  - `docs/memoria/INDICE.md` y `docs/memoria/decisiones.md` (`ADR-001`–`ADR-013`, `REC-001`–`REC-009`, `COR-001`–`COR-013`).
  - `BACKLOG.md`, `requirements.txt`, `docs/bitacora_cline/50_analisis_found.md`.
  - Módulos leídos directamente: `src/core/delegacion.py`, `src/core/runner.py`, `src/core/roles_repo.py`, `src/core/enrutador.py`, `src/core/bolsas_motores.py`, `src/core/config_bolsas_motores.json`, `src/core/candado_ssot.py`, `src/core/fronteras_roles.py`, `src/core/guardrails_llm.py`, `src/core/event_bus.py`, `src/core/mcp_despacho.py`, `src/core/memoria_consolidador.py`, `src/core/politica_ramas.py`, `src/core/skillopt_gobierno.py`, `src/systems/radar/ejecutar_radar.py`, `src/systems/radar/etapa2_analista_openrouter.py`, `src/systems/genealogia/privacidad_d1.py`.

---

## 3. Radiografía técnica de CrewAI (licencia, madurez y arquitectura)

### 3.1 Licencia, tamaño y superficie de dependencias
- **Licencia:** **MIT License** (`crewAIInc/crewAI/LICENSE`). Permite uso comercial/personal y portar patrones a reimplementaciones limpias en Python sin obligaciones de copyleft.
- **Madurez:** proyecto muy maduro y popular (~62k+ stars, ~9.7k+ forks, serie `1.15.x`), a diferencia de proyectos tempranos como `found` (`0.2.0`). Sin embargo, tiene alta cadencia de cambios en API interna (p. ej., migración de memoria segmentada Chroma/SQLite hacia `Memory` unificado sobre LanceDB y transición de LiteLLM obligatorio a proveedores nativos + extra `crewai[litellm]`).
- **Python y dependencias:** exige `Python >=3.10,<3.14` e instala ~32 dependencias directas (entre ellas `lancedb`, `qdrant-client`, `opentelemetry-*`, `pdfplumber`, `openpyxl`, `instructor`, `pydantic-settings`, `tokenizers`). En contraste, nuestro `src/core/` corre casi íntegramente sobre la biblioteca estándar de Python (`urllib`, `json`, `sqlite3`, `subprocess`, `fnmatch`), y aunque `requirements.txt` ya incluye `pydantic==2.14.4` y `langgraph==1.2.24`, una búsqueda directa en `src/**/*.py` confirmó que **hoy ningún módulo importa `pydantic` ni `langgraph`**.

### 3.2 Primitivas principales de CrewAI
| Primitiva | Cómo funciona en CrewAI | Equivalente actual en el Ecosistema |
| :--- | :--- | :--- |
| **Agent** | `role`, `goal`, `backstory`, `llm`, `tools`, `mcps`, `allow_delegation`. Persona definida en código o YAML. | 9 roles en SSOT sellado (`config_roles_modelos.json`) + `src/skills/<rol>/SKILL.md` sellados por `skillopt_gobierno.py`. |
| **Task** | `description`, `expected_output`, `agent`, `context=[...]`, `output_pydantic`/`output_json`, `guardrail`/`guardrails`, `guardrail_max_retries`. | Encargo en `--task` o `--task-file` (`delegacion.py`). **No** tiene `output_pydantic`, guardrails reintentables de salida ni `context` estructurado entre despachos. |
| **Crew (Sequential)** | Ejecución lineal donde la salida de cada `Task` pasa como contexto a la siguiente. | Pipeline manual del coordinador o `EventBus` en memoria solo en Radar (`ejecutar_radar.py`). |
| **Crew (Hierarchical)** | Un `manager_llm` o `manager_agent` planifica, delega dinámicamente y revisa resultados. Añade rondas LLM, latencia y riesgo de misrouting. | **ADR-002 (`MAX_DEPTH=1`):** sesión raíz + `enrutador.py` determinista (TF-IDF fail-closed) despachando a 1 agente hoja terminal (`_GUARDRAIL_TERMINAL`). |
| **Flows** | Columna vertebral determinista orientada a eventos: `@start`, `@listen`, `@router`, `or_`/`and_`, estado tipado `Flow[State]`, `@persist` (`SQLiteFlowPersistence`). | `src/core/event_bus.py` (33 líneas, sin estado, sin checkpoint ni `router`) + `ROBUSTEZ-XQC-4` abierto (falta *resume*). |
| **Memory** | Sistema unificado `Memory` sobre `LanceDB` con *scopes* jerárquicos (`/agent/...`), `MemorySlice(read_only=True)` y *recall* compuesto (similitud + recencia + importancia). Antes: ChromaDB + SQLite. | **ADR-003:** Markdown versionado en git (`docs/memoria/`, `INDICE.md` ≤ 150 líneas) + `memoria_consolidador.py` bajo demanda + `memoria_check.py` en CI + `shared/lecciones_revisadas.jsonl`. |
| **Knowledge** | RAG agéntico sobre documentos; Qdrant local (`fastembed`) por defecto o ChromaDB. | Sin RAG vectorial residente; `sqlite-vec` está en `requirements.txt` y `MODO-NEXO-MCP` deja en backlog búsqueda indexada si los `.md` crecen. |
| **Tools / MCP** | Toolkit propio, LangChain Tools, funciones Python y cliente MCP (`stdio`, `SSE`, `Streamable HTTP`). | Herramientas nativas de `agy`/`cline` controladas por `--settings` y `PreToolUse`, más servidor MCP propio `src/core/mcp_despacho.py` (JSON-RPC stdio en Python puro). |
| **LLM / Costo** | Proveedores nativos (OpenAI, Anthropic, Gemini, Azure, Bedrock), `LiteLLM` (`ollama/...`, OpenRouter) o `BaseLLM` personalizado. Facturación por API/token (o inferencia local). | Cascada FinOps (`bolsas_motores.py`): `agy-gemini` → `agy-claude` (cuotas de suscripción ≈ US$0) → `openrouter` (`@preset/ejecutor-cohere-fp8`, centavos) + `guardrails_llm.py` para llamadas HTTP puntuales (Radar/Bionic). |

---

## 4. Evaluación honesta de la hipótesis de costo y LLM personalizado

El encargo pide verificar con honestidad la hipótesis inicial (*"no adoptar por el costo de API por token frente a motores CLI ≈ US$0 y por gobernanza propia"*), considerando explícitamente `BaseLLM` y modelos locales:

1. **¿Admite CrewAI modelos locales o LLM personalizados?** **Sí.**
   - Vía `crewai[litellm]` con `LLM(model="ollama/...", base_url="http://localhost:11434")`.
   - Vía subclase de `BaseLLM` implementando `call(messages, tools, callbacks, available_functions)`, `supports_function_calling()` y `get_context_window_size()`.
2. **¿Por qué eso NO salva la adopción en nuestro Ecosistema?**
   - **Desajuste fundamental CLI-agente vs API-modelo:** nuestras bolsas de costo ≈ US$0 (`agy-gemini`, `agy-claude`) no exponen un endpoint OpenAI `/v1/chat/completions` libre para que un framework externo controle el bucle ReAct y las llamadas a herramientas; son **runtimes agénticos CLI** que gestionan su propio bucle, lectura/edición de archivos, comandos y permisos (`--settings` en `config_bolsas_motores.json`, `COR-012`). Envolver `agy -p` dentro de `BaseLLM` forzaría a traducir prompts de sistema/herramientas de CrewAI a un agente que ya tiene los suyos propios, rompiendo el *tool calling* estructurado o creando doble orquestación por cada turno.
   - **Costo oculto de los patrones de CrewAI sobre APIs de pago:** si en cambio se conecta CrewAI a OpenRouter/OpenAI/Anthropic, cada tarea con `memory=True` (inferencia LLM de *scope*/importancia al guardar), `Process.hierarchical` (rondas extra del `manager_llm`) o guardrails basados en LLM multiplica las llamadas por token, frente a un Ecosistema diseñado para trabajar en suscripción (≈ US$0) con respaldo de centavos (`presupuesto.py` fija topes de US$ 0.08–0.20 por rol).
   - **Modelos locales (Ollama/Bionic) en 32 GB RAM sin GPU:** viables para clasificación puntual (como la etapa 1 o Bionic), pero insuficientes como motor general de desarrollo/auditoría y penalizados en CrewAI por el tope de ventana por defecto (~6 963 tokens) y la fragilidad de *tool calling* en modelos ≤ 7B.

**Conclusión sobre la hipótesis:** la hipótesis es **correcta en el fondo** y se fortalece al precisar que el choque no es solo el precio del token, sino la **incompatibilidad entre un orquestador que asume endpoints de chat-completions (`BaseLLM`/LiteLLM) y una arquitectura basada en agentes CLI completos bajo cuota de suscripción y gobernanza externa por hooks/SSOT**.

---

## 5. Patrones portables priorizados (evaluados contra lo que ya existe)

Antes de proponer trabajo nuevo, se verificó qué existe hoy en `src/core/` y `src/systems/`. Ninguno de estos patrones requiere instalar `crewai` ni añadir dependencias nuevas (`pydantic==2.14.4` y `sqlite3` ya están disponibles).

| Prioridad | Patrón de CrewAI | Qué existe hoy en el Ecosistema | Qué portar exactamente (Python puro) | Horas est. | Riesgo | Módulos a tocar |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **1** | **Salida estructurada (`output_pydantic`) + guardrails secuenciales por tarea con reintento** | `pydantic==2.14.4` está instalado pero sin usar en `src/`. `guardrails_llm.py` solo valida allowlist de modelo y timeout; `validar_resultado_bolsa` solo comprueba `rc==0` y texto no vacío; `etapa2_analista_openrouter.py` recibe prosa libre. | Helper reutilizable de contrato de salida: esquema Pydantic (`extra="forbid"`) + lista ordenada de guardrails deterministas `(ok: bool, valor_o_error)` + hasta `N` reintentos (tope ≤ 2–3, respetando presupuesto FinOps) inyectando el motivo exacto del fallo. Piloto inmediato: Radar etapa 2 y salidas JSON de despachos críticos. | **3–4 h** | **Bajo** | Nuevo `src/core/guardrails_salida.py` + `src/core/test_guardrails_salida.py`; integración piloto en `src/systems/radar/etapa2_analista_openrouter.py` y opcionalmente `src/core/guardrails_llm.py`. |
| **2** | **Paso explícito de contexto entre tareas (`Task.context`)** | Cada despacho en `delegacion.py` / `runner.py` es aislado; pasar hallazgos de un rol a otro exige que el coordinador copie rutas o resúmenes a mano. Brecha `B6` (separar dato de instrucción) abierta en `BACKLOG.md`. | Opción `--contexto-de <dispatch_id|ruta>` que lee la salida redactada/compacta de un despacho previo cerrado y la inyecta en la tarea dentro de delimitadores explícitos de **DATO** (no instrucciones), con tope de caracteres y redacción de secretos previa. | **3–4 h** | **Bajo–Medio** *(cuidar inyección B6 y tamaño del prompt)* | `src/core/cli_opciones.py`, `src/core/roles_repo.py`, `src/core/runner.py`, `src/core/mcp_despacho.py` (+ tests). |
| **3** | **Orquestación determinista estilo Flows con estado tipado y checkpoint (`@persist`)** | `src/core/event_bus.py` tiene 33 líneas sin estado ni persistencia (usado solo en `ejecutar_radar.py`, que recurre a una lista global `_ERRORES_CURADOR`). `ROBUSTEZ-XQC-4` sigue abierto por falta de *resume* tras fallo o corte. | Micro-motor de flujo determinista (~150–200 líneas): pasos declarados en Python, estado en modelo Pydantic serializado a JSON/SQLite por paso (*checkpoint*), enrutamiento determinista por código (estilo `@router`) y reanudación idempotente desde el último paso exitoso, invocando `delegacion` o funciones locales en cada paso (manteniendo `MAX_DEPTH=1`). Piloto: `ejecutar_radar.py` y flujos de 2–3 despachos. | **6–8 h** | **Medio** *(no duplicar `delegacion.py` ni romper el lock único)* | Nuevo `src/core/flujo.py` + `src/core/test_flujo.py`; piloto en `src/systems/radar/ejecutar_radar.py` y gancho opcional en `src/core/cierre.py` (`ROBUSTEZ-XQC-4`). |
| **4** | **Vistas de memoria por rol de solo lectura (`MemorySlice` / scopes)** | Memoria unificada en git (`docs/memoria/`, `ADR-003`) + `shared/lecciones_revisadas.jsonl`. Sin filtrado por rol; `MODO-NEXO-MCP` está en backlog para cuando crezcan los `.md`. | **NO** portar LanceDB/ChromaDB ni memoria autónoma escrita por cada agente. Portar solo el patrón de **vista de solo lectura por rol** (*slice*): filtrar determinísticamente por etiquetas/ámbito las entradas pertinentes de `decisiones.md` y `lecciones_revisadas.jsonl` al armar el contexto del rol o vía tool MCP de lectura, manteniendo a `arquitecto-ecosistema` como único escritor de `docs/memoria/`. | **3–5 h** | **Bajo** *(siempre solo lectura y derivado de git)* | `src/core/roles_repo.py` (o extensión de `src/core/mcp_despacho.py` bajo `MODO-NEXO-MCP`) + `src/core/memoria_check.py`. |
| **5 (NO portar)** | **Modo gestor jerárquico (`Process.hierarchical` / `manager_agent`)** | **ADR-002 (`MAX_DEPTH=1`)** fija un solo salto desde sesión raíz; `enrutador.py` hace ruteo semántico determinista con validación de usuario ante empates o fronteras; `lock_workspace.py` impide paralelismo de CLIs en el mismo workspace. | **Descartado como delegación libre:** añade rondas LLM, multiplica tokens, introduce riesgo documentado de misrouting y viola `ADR-002` y `COR-005`. El único sub-patrón útil (verificación explícita antes de dar por buena la salida) ya queda cubierto con menor costo y riesgo por el **patrón #1** (`guardrails_salida.py`) y `qa_verificador.py`. | N/A | **Alto** *(cost drift, spawn storm, ruptura de ADR-002)* | Ninguno (mantener ADR-002 intacto). |

### Ranking beneficio / coste / riesgo
1. **Patrón #1 (Salida estructurada + guardrails por tarea):** mayor retorno inmediato (3–4 h, riesgo bajo, usa `pydantic` ya instalado y cierra la validación frágil de salidas de texto libre).
2. **Patrón #2 (Paso explícito de contexto entre tareas):** mejora directa en flujos encadenados de 2–3 roles sin romper `MAX_DEPTH=1` y ayuda a acotar `B6` (separar dato de instrucción).
3. **Patrón #3 (Micro-Flows deterministas con checkpoint):** resuelve la fragilidad actual de `event_bus.py` en Radar y avanza `ROBUSTEZ-XQC-4` (supervisor con *resume*) sin introducir CrewAI ni LangGraph en producción.
4. **Patrón #4 (Vistas `MemorySlice` de solo lectura por rol):** útil a mediano plazo; diferir hasta activar `MODO-NEXO-MCP` cuando `docs/memoria/` crezca.
5. **Patrón #5 (`Process.hierarchical`):** no portar.

*(Nota de higiene adicional detectada al auditar `requirements.txt`: `langgraph==1.2.24` y sus 4 paquetes asociados figuran instalados sin ningún import en `src/`; conviene evaluar aparte si siguen siendo necesarios o si deben limpiarse en una tanda futura de `ENV-1`.)*

---

## 6. Aspectos que el Ecosistema ya resuelve mejor que CrewAI

| Capacidad | Cómo lo resuelve el Ecosistema Multiagente | Situación en CrewAI |
| :--- | :--- | :--- |
| **Gobernanza anti auto-modificación (SSOT sellado)** | `config_roles_modelos.json` sellado con SHA-256 + procedencia en `ssot_gobernanza.json` (`candado_ssot.py`): profundidad 0 no puede sellar; solo `arquitecto-ecosistema` despachado puede actualizar el sello. `SKILL.md` sellados en `skills_gobernanza.json` (`skillopt_gobierno.py`). | Configuración de agentes/tareas en código/YAML sin sello criptográfico ni barrera estructural contra auto-modificación. |
| **Fronteras de escritura por rol (cumplimiento duro)** | Matriz única en SSOT (`escribe_en`, `no_escribe_en`, `nivel_2_en`) ejecutada por `fronteras_roles.py` tanto en el enrutador como en el hook `PreToolUse` (`barrera_comandos.py`) y en `--settings` de `agy` (`config_bolsas_motores.json`). Bloquea antes de tocar disco y nombra al rol propietario. | Control de capacidades solo a nivel de qué herramientas Python se pasan al `Agent`, sin barrera OS/glob diferenciada por Nivel 1/Nivel 2. |
| **FinOps con motores CLI de costo ≈ US$0** | Cascada declarativa multi-bolsa (`agy-gemini` → `agy-claude` → `openrouter`) con consulta de cuotas en vivo, piso de reserva (10 %), circuit breaker persistente (`logs/agy_estado.json`), validación post-paso y frenos por tiempo/USD/iteraciones (`frenos_cli.py`, `presupuesto.py`). | Diseñado para facturación por token (APIs cloud) o inferencia local vía `LiteLLM`/`BaseLLM`; no gestiona cuotas de suscripción CLI ni cascada entre motores agénticos. |
| **Procedencia real del modelo** | Separación fail-closed entre evidencia `verificada`, `declarativa` y `sin_evidencia` (`ADR-007`), alertas por `MISMATCH`, y resolución opt-in contra OpenRouter separando modelo `configurado` de `servido` (`ADR-008`, `procedencia_openrouter.py`). | Asume el nombre de modelo configurado en `LLM(...)`; sin auditoría independiente de `MISMATCH` de facturación ni ledger de procedencia. |
| **Memoria auditable, sin costo ni lock-in** | `docs/memoria/` en Markdown versionado en git (`ADR-003`), tope duro de 150 líneas (`memoria_check.py`), consolidación bajo demanda sin daemon (`memoria_consolidador.py`) y puente curado hacia `SkillOpt`. | Memoria vectorial en `LanceDB` (o ChromaDB+SQLite) gestionada por llamadas LLM extra: opaca para `git diff`, consume tokens al escribir/leer y añade estado binario fuera del repo. |
| **Mejora controlada de prompts/skills (`SkillOpt`)** | Ciclo cerrado `lecciones_revisadas.jsonl` → `proponer` → banco de evaluación y juez (llave aislada `pruebas-juez`) → aprobación humana → `aplicar` + sello (`skillopt_gobierno.py`). | Sin ciclo formal de evaluación contra banco de conducta + aprobación humana + sello de procedencia por rol. |
| **Privacidad fail-closed de genealogía** | Regla D1 fail-closed como marca sin eliminación (`privacidad_d1.py`, `ADR-013`), bloqueos G1/G2, `guardrails_genealogia.py` y auditoría de secretos en CI (`audit_secrets.py`). | Genérico; requiere construir toda la política de dominio desde cero y vigilar que `share_crew` o trazas no filtren metadatos. |
| **Control de versiones, ramas por PC y concurrencia** | `politica_ramas.py` (ramas por PC `YOSI`/`PER0`, PR obligatorio a `main`, ramas históricas congeladas), lock atómico de workspace (`lock_workspace.py`) e idempotencia de despacho (`ledger.py`). | Fuera de alcance del framework (asume que el usuario resuelve git, concurrencia de workspace y publicación). |

---

## 7. Privacidad y telemetría de CrewAI

Este punto es crítico frente a nuestra doctrina operativa (*fail-closed*, cero exfiltración accidental y prohibición de telemetría silenciosa no autorizada):

### 7.1 Qué recopila CrewAI y qué está activo por defecto
Según la documentación oficial de CrewAI (`docs.crewai.com`, consultado 2026-12-31):

| Modo | Estado por defecto | Destino / mecanismo | Qué recopila | Qué NO recopila (según documentación) |
| :--- | :--- | :--- | :--- | :--- |
| **Telemetría anónima** | **Activada por defecto (`opt-out`)** | OpenTelemetry HTTP hacia `telemetry.crewai.com:4318/v1/traces` | Versiones de CrewAI y Python, atributos de entorno, conteo de tareas, indicadores de éxito/fallo, **nombres de herramientas y nombres de roles (`Agent.role`)**. *(La propia documentación advierte no incluir PII ni datos sensibles en roles o nombres de tools).* | Prompts, descripciones de tareas, *backstories*, *goals*, argumentos/respuestas de tools, datos procesados, secretos y variables de entorno. |
| **`share_crew=True`** | Desactivado por defecto (`opt-in`) | Telemetría ampliada de CrewAI | Además de lo anterior: **descripciones de tareas, *goals* y *backstories* de agentes** (puede contener PII o datos internos si están en el prompt). | Secretos declarados fuera del texto del crew. |
| **Tracing integrado (CrewAI AMP)** | Separado de la telemetría anónima | Plataforma CrewAI AMP (`app.crewai.com`) | Trazas detalladas de ejecución: decisiones de agentes, uso de herramientas y llamadas LLM. | N/A (si está deshabilitado). |

### 7.2 Cómo desactivarla por completo (si alguna vez se usara en un entorno aislado)
CrewAI separa los interruptores de telemetría anónima y de *tracing* AMP. Desactivar solo uno no garantiza apagar el otro:

1. **Telemetría anónima:** definir en el entorno (valores `true`, `1`, `yes` u `on`, insensibles a mayúsculas):
   - `CREWAI_DISABLE_TELEMETRY=true` (recomendado por la documentación para CrewAI específicamente)
   - `CREWAI_DISABLE_TRACKING=true`
   - `OTEL_SDK_DISABLED=true` (desactiva el exportador OpenTelemetry a nivel global del proceso Python)
2. **Tracing AMP:**
   - `CREWAI_TRACING_ENABLED=false`
   - En código: `tracing=False` en `Crew(...)` y `Flow(...)`
   - Por CLI: `crewai traces disable`
3. **Almacenamiento local:** por defecto escribe bases locales (LanceDB/Chroma/SQLite) en el directorio de aplicación del sistema (`appdirs`); se redirige con `CREWAI_STORAGE_DIR` (lo cual exigiría además auditar que no caigan archivos de caché/estado fuera del repo ni dentro de git).

### 7.3 Lectura para el Ecosistema Multiagente
- Que la telemetría venga **activada por defecto** (y requiera recordar 3–4 variables de entorno distintas entre telemetría y tracing) es un **antipatrón frente a nuestra regla *fail-closed***.
- Incluso en modo anónimo, enviar `Agent.role` y nombres de herramientas hacia `telemetry.crewai.com` añade tráfico saliente innecesario en un ecosistema que ni siquiera permite red en `salud.py` (`ADR-008`) y audita el egreso (`ROBUSTEZ-XQC-2`).

---

## 8. Propuestas de registro para el coordinador (fuera de frontera de `investigador-ia`)

Por frontera de roles (`shared/REGISTRO_ROLES.md`), `investigador-ia` **no puede editar** `docs/memoria/decisiones.md` (dueño: `arquitecto-ecosistema`, Nivel 2) ni `BACKLOG.md` (dueño: `despachador`). Se dejan listas las entradas propuestas para que el coordinador las aplique si Jeremy aprueba el veredicto:

### 8.1 Entrada propuesta para `docs/memoria/decisiones.md` (`[RECHAZADA]`)
```markdown
### [RECHAZADA] REC-010 · Adoptar CrewAI como base o dependencia (31-dic-2026)
- **Por qué se rechazó:** análisis comparativo en `docs/bitacora_cline/52_analisis_crewai.md`. Aunque CrewAI (MIT, `v1.15.x`) admite modelos locales vía `LiteLLM` y un cliente personalizado (`BaseLLM`), existe impedancia arquitectónica frente a nuestros motores CLI agénticos de costo ≈ US$0 (`agy`/`cline`), exige `Python >=3.10,<3.14` (incompatible con CI `3.14` / `3.15` local), arrastra ~32 dependencias directas (`lancedb`, `qdrant-client`, `opentelemetry-*`, `pydantic-settings`), activa telemetría por defecto (`opt-out` hacia `telemetry.crewai.com`) y ofrece gobernanza más débil que nuestro SSOT sellado, hook `PreToolUse`, fronteras de roles y memoria en git.
- **Qué sí se adopta:** únicamente patrones portados a Python puro sin instalar `crewai` (prioridad: salida estructurada + guardrails por tarea con `pydantic` ya instalado, paso explícito de contexto entre despachos y micro-Flows deterministas con checkpoint).
- **Regla:** no añadir `crewai` a `requirements.txt` ni reemplazar `src/core/delegacion.py` por CrewAI; reevaluar solo si cambia la arquitectura de motores CLI o la compatibilidad Python/dependencias con evidencia medible.
```

### 8.2 Entradas propuestas para `BACKLOG.md`
```markdown
| CREWAI-ANALISIS | Análisis técnico comparativo de CrewAI (`crewAIInc/crewAI`, MIT, `v1.15.x`) frente al Ecosistema Multiagente: veredicto de NO adopción como base ni dependencia (`REC-010` propuesta), evaluación honesta de `BaseLLM`/modelos locales, 4 patrones portables priorizados en Python puro (sin instalar `crewai`), ventajas del Ecosistema y auditoría de telemetría/privacidad | **cerrado (análisis durable 31-dic-2026)** | `docs/bitacora_cline/52_analisis_crewai.md` · `shared/RADAR_TECNOLOGICO.md` |
| GUARDRAILS-SALIDA | Portar de CrewAI el patrón de salida estructurada (`pydantic` ya instalado, `extra="forbid"`) + lista de guardrails deterministas por tarea con reintento acotado (≤ 2–3) y feedback de error en `src/core/guardrails_salida.py`; piloto en `src/systems/radar/etapa2_analista_openrouter.py` (~3–4 h, riesgo bajo, sin instalar CrewAI) | **propuesto** (pendiente priorización de Jeremy) | `docs/bitacora_cline/52_analisis_crewai.md` §5 (#1) |
| CONTEXTO-ENTRE-DESPACHOS | Portar de CrewAI el patrón `Task.context`: opción `--contexto-de <dispatch_id|ruta>` en `delegacion`/`mcp_despacho` que inyecta la salida redactada y acotada de un despacho previo dentro de delimitadores de DATO (mitiga `B6`, mantiene `MAX_DEPTH=1`, ~3–4 h) | **propuesto** (pendiente priorización de Jeremy) | `docs/bitacora_cline/52_analisis_crewai.md` §5 (#2) |
| MICRO-FLOWS-CHECKPOINT | Portar de CrewAI Flows un micro-orquestador determinista en Python puro (`src/core/flujo.py`, ~150–200 líneas, estado Pydantic + checkpoint JSON/SQLite + enrutamiento determinista) para sustituir el `event_bus.py` frágil en `ejecutar_radar.py` y apoyar `ROBUSTEZ-XQC-4` (~6–8 h, sin instalar CrewAI) | **propuesto** (pendiente priorización de Jeremy) | `docs/bitacora_cline/52_analisis_crewai.md` §5 (#3) |
```
