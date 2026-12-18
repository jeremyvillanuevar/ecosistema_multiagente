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
| DeepSeek V4.1 Flash 1214 | MODELO (eficiente, API) | En Evaluación | Alto | `deepseek/deepseek-v4.1-flash-1214` (14/12/2026): contexto 1.05M, US$0.30/M entrada, US$1.20/M salida (variante `:batch` a US$0.05/M). Nº1 en tendencias de Hugging Face (22k descargas, 2.9k likes): validación externa fuerte. |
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
| Swarms de subagentes (Codex 128 / Claude Code) | Orquestación / FinOps | Alerta | Alto | 13-15/12/2026: el lead de Codex publicó la config para 128 subagentes en "persistent mode" y advirtió "this will destroy your usage"; el medidor de Claude marcó US$8.215,37 en un solo stream. Confirma que el fan-out de subagentes sin tope es un riesgo de coste directo para el despacho por rol. |

## Fuentes verificadas en esta pasada (15/12/2026)
- `https://openrouter.ai/api/v1/models` (473 modelos; fechas, contexto y precios por token).
- `https://huggingface.co/api/models?sort=trendingScore` (tendencias y descargas).
- `https://export.arxiv.org/api/query` (cs.AI por fecha y búsquedas por "context engineering", "agentic"+"evaluation", "GraphRAG").
- `https://api.github.com/repos/cline/cline/releases` y tags de `modelcontextprotocol/modelcontextprotocol`.

---
*Última actualización proactiva: 17/12/2026 (rol `investigador-ia`)*
