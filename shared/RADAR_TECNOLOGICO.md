# RADAR TECNOLÓGICO DEL ECOSISTEMA
*Archivo mantenido proactivamente por rol-investigador.*

| Tecnología | Categoría | Estado | Impacto | Notas |
| :--- | :--- | :--- | :--- | :--- |
| LangGraph | Orquestación Agente | En Evaluación | Muy Alto | Framework para grafos con estado, ideal para flujos multiagente complejos y persistencia de memoria. |
| PydanticAI | Tipado y Validación | En Evaluación | Alto | Validación de tipos estricta para LLMs, crucial para asegurar la integridad de datos en el ecosistema. |
| Model Context Protocol (MCP) | Integración | Adoptado | Muy Alto | Estándar de la industria para conectar herramientas y fuentes de datos a agentes; fundamental para la escalabilidad. |
| Cline vs Alternativas | Análisis de Agentes | Validado | Alto | Cline sigue siendo el orquestador preferido debido a nuestra vía real de despacho forzado con modelo por rol (`src.core.delegacion`). |
| Cline CLI v3.0.76 / v4.1.28 | AGENTE | Adoptado | Alto | Releases del 26/11/2026 verificadas en GitHub (`cline/cline`); es la dependencia real de la vía de despacho. El SDK `@cline/ui` v0.2.2 sigue sin notas de cambios (ver propuesta P-20261213-006). |
| Qwen3.8-Flash-Next | MODELO (eficiente, API) | En Evaluación | Alto | `qwen/qwen3.8-flash-next` (15/12/2026): contexto 262k, US$0.15/M entrada y US$0.50/M salida. Candidato a ejecutor barato del radar y de tareas de clasificación. |
| DeepSeek V4.1 Flash 1214 | MODELO (eficiente, API) | En Evaluación | Alto | `deepseek/deepseek-v4.1-flash-1214` (canonical `deepseek-v4.1-flash-20261214`, 14/12/2026): contexto 1.05M, modalidad text+image->text, 69 endpoints. Precios VERIFICADOS 26/12/2026 en `/api/v1/models`: tarifa de cabecera US$0.02/M entrada, US$0.10/M salida, cache US$0.018/M; con Cohere fp8 (el proveedor de nuestro preset) US$0.10/M entrada y US$0.375/M salida; `:batch` US$0.03/US$0.176; `:tee` US$0.21/US$1.10. Corregido: la cifra previa (US$0.30/US$1.20) era la tarifa pico de la API directa de DeepSeek, no la de OpenRouter. NO existe ninguna variante `uncensored` (0 coincidencias en los 491 modelos del catálogo). |
| Qwen4-35B-A3B | MODELO (MoE, local cuantizable) | En Evaluación | Medio | MoE 35B con 3B activos (04/12/2026), contexto 1.05M y US$0.024/M entrada. Solo viable en local con GGUF (unsloth/ISTA-DASLab, 31.8M descargas); el equipo de 32 GB sin GPU exige Q4 o menor, así que queda como opción de servidor, no de escritorio. |
| Inkling-2-Mini | MODELO (eficiente, API) | En Evaluación | Medio | `thinkingmachines/inkling-2-mini` (21/11/2026): contexto 1.05M, US$0.075/M entrada (variante `:tee` US$0.024/M). Alternativa de contexto largo a bajo costo. |
| Nanbeige4.3-3B / Dexter-1-0.8B | MODELO (<4B, local) | En Evaluación | Medio | Modelos pequeños en tendencia de Hugging Face (08 y 10/12/2026). Candidatos a sustituir `gemma-4-e2b` en Bionic local si superan nuestras pruebas; sin evidencia de rendimiento en español todavía. |
| Context Engineering (consolidación) | Context Engineering | En Evaluación | Alto | Cuatro trabajos de arXiv entre 25/11 y 14/12/2026: guía práctica "prompt → contexto", optimización de contexto por búsqueda (uso de tokens), RACE (contexto agéntico que evoluciona reglas) y HarnessKG (memoria hipergráfica). Refuerza nuestra línea de ontología operativa y contexto mínimo por rol. |
| Harness > herramientas | Evals / Harness | En Evaluación | Alto | "Harness Matters: Code Execution versus Analytical Tools for Agentic Root Cause Analysis" (arXiv, 15/12/2026): el andamiaje pesa más que la herramienta elegida. Justifica invertir en `guardrails_llm` y en el contrato de despacho antes que en cambiar de modelo. |
| Ejecución agéntica con presupuesto | Orquestación / FinOps | En Evaluación | Medio | "Bee: Budget-Constrained Execution for Multimodal Agents" (arXiv, 15/12/2026): planificación con tope de coste explícito. Encaja con el rol `control-costos` y los topes por clave del radar. |
| GraphRAG con gobernanza determinista | GraphRAG | En Evaluación | Alto | "Deterministic Governance for Agentic GraphRAG" (10/12/2026) y "Policy-Gated Verifiable Inference for GraphRAG" (13/12/2026): gobierno y puertas de política por encima de la optimización monolítica. Es el mismo patrón fail-closed que ya usamos en el enrutador. |
| BadCarrier: inyección vía retrieval | Seguridad / Evals | Alerta | Alto | arXiv 09/12/2026: la interfaz de recuperación de GraphRAG es un vector de prompt injection. Toda fuente recuperada debe tratarse como no confiable en `guardrails_llm`. |
| Compression Tax (cuantización) | Evals / Cuantización | Alerta | Alto | arXiv 15/12/2026: la cuantización post-entrenamiento redistribuye fallos de seguridad y equidad, no solo degrada calidad. Afecta de lleno a Bionic local (qwen2.5-coder-7b, gemma-4-e2b): hay que reevaluar guardrails tras cada cambio de cuantización. |
| MCP (spec 2026-07-28) | Integración | Adoptado | Muy Alto | Sin especificación nueva desde el 28/07/2026 (tags de `modelcontextprotocol/modelcontextprotocol`): estándar estable, sin trabajo de migración pendiente. |
| GPT-6.3 Astra / Juice-1 | MODELO (descartado) | No relevante | Bajo | 11 y 15/12/2026, US$8/M y US$4/M de entrada. Relevante = false: coste alto y sin versión cuantizada; no mejora orquestación, contexto ni evaluación del ecosistema. |
| Roblox Studio MCP server | Integración / MCP | En Evaluación | Medio | Documentado en el Creator Hub de Roblox y usado en vivo por xQc desde el 08/12/2026: un cliente MCP externo (Claude Code) lee/escribe scripts Luau, crea geometría y ejecuta playtests. Es el caso público más claro de MCP aplicado a un dominio cerrado; validar si su patrón (MCP + herramientas del dominio) se replica en `guardrails_llm`. |
| FamilySearch Developer Platform (`fs-platform-api`) | Integración / API externa | En Evaluación | Alto | (26/12/2026) API oficial con OAuth 2.0 + PKCE, «User Tree» privado por usuario (`/trees/current`), GEDCOM X nativo y conversores oficiales GEDCOM 5.5↔X; registro **por solicitud** (`/innovate/apply`) y throttling por cabeceras. **No hay SDK oficial en Python** (38 repos: JS/PHP/C#/Java) → adaptador propio. ToU y cuotas numéricas NO verificados: el portal vive en `familysearch.org`, bloqueado por G1. Expediente: `docs/investigacion/API_FAMILYSEARCH_EVALUACION.md` (§8 = patrón de uso recomendado: HATEOAS, árbol privado, `requestInterval` **sin valor por defecto** (hay que fijarlo: si no, el SDK envía todo de inmediato), backoff con tope 10, token en memoria (`saveAccessToken` = `false` por defecto) y *change feed* incremental; publicar el árbol es un acto deliberado, no el default). |
| Swarms de subagentes (Codex 128 / Claude Code) | Orquestación / FinOps | Alerta | Alto | 13-15/12/2026: el lead de Codex publicó la config para 128 subagentes en "persistent mode" y advirtió "this will destroy your usage"; el medidor de Claude marcó US$8.215,37 en un solo stream. Confirma que el fan-out de subagentes sin tope es un riesgo de coste directo para el despacho por rol. |
| CrewAI (`crewAIInc/crewAI` v1.15.x) | ORQUESTADOR | Descartado (solo patrones) | Medio | (31/12/2026, MIT, ~62k+ stars) **No se adopta como base ni dependencia**: impedancia entre `BaseLLM`/LiteLLM y nuestros motores CLI de suscripción (≈ US$0), exige Python `<3.14`, arrastra ~32 deps (`lancedb`, `qdrant-client`, `opentelemetry-*`, `pydantic-settings`) y trae telemetría `opt-out` a `telemetry.crewai.com`. **Sí se portan en Python puro**: `output_pydantic` + guardrails secuenciales reintentables, paso explícito de contexto (`Task.context`) y micro-Flows deterministas con checkpoint. Análisis completo: `docs/bitacora_cline/52_analisis_crewai.md`. |

## Fuentes verificadas en la pasada de CrewAI (31/12/2026, hora de Lima)
- `https://github.com/crewAIInc/crewAI` (`LICENSE` MIT, ~62k+ stars, ~9.7k+ forks, `lib/crewai/pyproject.toml`).
- Metadatos PyPI de `crewai` (`1.15.54`, `requires-python >=3.10,<3.14`, ~32 dependencias directas y extra `crewai[litellm]`).
- `https://docs.crewai.com` (Agents, Tasks, `output_pydantic`, `guardrails`/`guardrail_max_retries`, `Process.sequential`/`hierarchical`, Flows `@start`/`@listen`/`@router`/`@persist`, Unified `Memory`/`MemorySlice`/LanceDB, Knowledge Qdrant/ChromaDB, Tools/MCP, `BaseLLM`/Ollama y Telemetry/Tracing opt-out).
- Sin instalar `crewai` ni leer `.env` ni `shared/db/`.

## Fuentes verificadas en esta pasada (26/12/2026, hora de Lima)
- `https://openrouter.ai/api/v1/models` (491 modelos; ids, contexto, modalidad y precios por token).
- `https://openrouter.ai/api/v1/models/{id}/endpoints` para `deepseek/deepseek-v4.1-flash-1214` (69 endpoints), `deepseek/deepseek-v4.1-flash-1017` (58) y `deepseek/deepseek-v4.1-flash` (29): proveedor + cuantización + precio real.
- `python -m src.core.precios_ssot --check` -> `Precios SSOT OK (3 modelo(s))` (valida forma, NO contrasta con la API).
- `python -m src.core.procedencia_openrouter --modelo "@preset/ejecutor-cohere-fp8"` -> `sin_evidencia` (fail-closed): falta la llave del proposito `pruebas-juez` y el proposito `diario` no declara archivo de llaves; `GET /api/v1/presets/ejecutor-cohere-fp8` sin auth devuelve 401.
- Precio del preset: la tarifa Cohere fp8 de `deepseek-v4.1-flash-1017` en `/endpoints` (US$0.045 entrada / US$0.27 salida / US$0.0025 cache) coincide EXACTO con `_precios_modelos["@preset/ejecutor-cohere-fp8"]`, lo que corrobora la tarifa y el modelo documentados en ADR-008.

## Fuentes verificadas en la pasada de FamilySearch (26/12/2026)
- `https://api.github.com/orgs/FamilySearch/repos?per_page=100` -> 38 repos oficiales (SDK JS/PHP/C#/Java, GEDCOM X, `fs-tree-examples`, `fs-mock-api`); ninguno en Python.
- `https://raw.githubusercontent.com/FamilySearch/fs-js-lite/master/README.md` -> `appKey` + `redirectUri`, OAuth 2 authorization code, PKCE recomendado, entornos production/beta/integration, §Throttling (`retries`/`throttled` + cabeceras de espera).
- `https://raw.githubusercontent.com/FamilySearch/fs-tree-examples/master/README.md` y sus `.bru` -> portal `/innovate/developer-portal`, solicitud `/innovate/apply`, API key = «Client ID»; endpoints `POST /tree/persons`, `GET|POST /trees/current`, `GET /tree/search?q.givenName=&q.surname=&f.treeId=`; dominios `apibeta.familysearch.org/platform` y `beta.familysearch.org/platform`.
- `https://raw.githubusercontent.com/FamilySearch/gedcomx-rs/master/specifications/rs-specification.md` -> inventario de recursos REST (Persons, Relationships, Source Descriptions, Records, Record, Collections, Place…).
- Sin ninguna peticion a `familysearch.org` (G1): ToU y cuotas numericas quedan como `a verificar`.

## Fuentes verificadas en la pasada de patrón de uso FamilySearch (26/12/2026)
- `https://codeload.github.com/FamilySearch/fs-tree-examples/zip/refs/heads/master` (60 `.bru`) -> ciclo de vida completo del User Tree: `POST /groups`, `POST /trees` (`hidden`/`private`), `POST /trees/current`, `POST /tree/persons`, `POST /sources/descriptions` + `sourceRef`, `GET /tree/search?f.treeId=`, `POST /tree/matches`, `GET /trees/{treeId}/persons?count=&view=`, `GET /trees/{treeId}/changes` (`links.next`, `?from=`, `?timestamp=`), `DELETE` de personas y grupo; cabeceras `X-Entity-Id` y `X-Reason`.
- `…/User Tree Demo/collection.bru` -> OAuth 2 `authorization_code` con `pkce: true`, `state`, token en cabecera `Bearer`, `auto_refresh_token: false`.
- `https://raw.githubusercontent.com/FamilySearch/fs-js-lite/master/README.md` -> `requestInterval` (ms minimos entre peticiones, «being nice to the API servers»), `maxThrottledRetries` por defecto 10, entornos production/beta/integration (default integration).
- `https://raw.githubusercontent.com/FamilySearch/fs-mock-api/master/README.md` -> existe mock oficial para desarrollar sin tocar el servicio real.
- `https://raw.githubusercontent.com/FamilySearch/gedcomx-rs/master/specifications/rs-specification.md` -> §1.3.4/§1.3.7 (transiciones y *entry points*), §5.1/§5.3 (RFC 5988, plantillas RFC 6570), §7 (paginado first/next/prev/last), §9 (OAuth 2).
- `api.github.com` devolvio *rate limit* sin autenticar: el recuento de 38 repos sigue citado de la pasada anterior. Sin peticiones a `familysearch.org`.

## Fuentes verificadas en la pasada anterior (15/12/2026)
- `https://openrouter.ai/api/v1/models` (473 modelos; fechas, contexto y precios por token).
- `https://huggingface.co/api/models?sort=trendingScore` (tendencias y descargas).
- `https://export.arxiv.org/api/query` (cs.AI por fecha y búsquedas por "context engineering", "agentic"+"evaluation", "GraphRAG").
- `https://api.github.com/repos/cline/cline/releases` y tags de `modelcontextprotocol/modelcontextprotocol`.

---
*Última actualización proactiva: 31/12/2026 (rol `investigador-ia`)*
