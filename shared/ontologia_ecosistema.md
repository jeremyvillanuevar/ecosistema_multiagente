---
tipo: referencia
estado: vigente
fecha: 2026-12-12
tema: Ontologia del ecosistema (registro de activos)
resumen: Registro de activos con rutas relativas y mapa de navegacion del ecosistema multiagente.
---

# Ontología del Ecosistema Multiagente

## 1. REGISTRO DE ACTIVOS (ACCESO RELATIVO)
Para evitar dependencias de rutas absolutas, usar estas rutas relativas a la raíz del proyecto:
| Activo | Ruta Relativa |
| :--- | :--- |
| Root | . |
| Skills | ./src/skills |
| Ontología | ./shared/ontologia_ecosistema.md |
| Estado | ./shared/ESTADO_PROYECTO.md |
| Database | ./shared/db |
| Sys2 Genealogía | ./src/systems/genealogia |
| Sys3 Radar | ./src/systems/radar |
| Ledger de idempotencia | ./logs/delegacion_idempotencia.jsonl |
| Alertas de procedencia | ./logs/alertas_despachos.jsonl |
| Procedencia de modelos | ./logs/model_provenance.jsonl |
| Lock de concurrencia | ./logs/delegacion_workspace.lock.json |

## 2. Capas y Sistemas
- Capa 0 (Núcleo): ./src/core/, ./shared/db/ecosistema.db, ./src/skills/
- Sistema 2 (Escriba/Admin): ./src/systems/genealogia/, ./src/skills/despachador/, ./src/skills/consulta-genealogia/
- Sistema 3 (Vigía): ./src/systems/radar/

## 3. Infraestructura y FinOps
- Bionic Local: http://localhost:1235/v1 (Qwen 7B, uso libre, prompts cortos)
- OpenRouter:
  - US (Cline Dev)
  - US (Productivo, alerta en US)

## 4. Reglas Operativas
- **Entorno/Shell (Windows PowerShell):** El entorno es Windows. PROHIBIDO usar sintaxis CMD para listar o buscar (`dir /s /b`, `/s`, `/b`, `for /f`); genera `PositionalParameterNotFound`/`PathNotFound`. Usar cmdlets nativos: `Get-ChildItem -Recurse` (rutas: `| Select-Object -ExpandProperty FullName`; nombres: `-Name`). Si un script exige CMD, invocarlo explicitamente con `cmd /c '...'`.
- Seguridad: Cero secretos en código; usar .env
- Restricciones: Prohibido scraping a familysearch.org
- Datos: Append histórico con backup; esquemas SQLite desde ./src/core/init_db.py
- **Arquitectura Multiagente:** El Ecosistema opera mediante agentes especializados. Cline (Admin) actúa como orquestador, delegando tareas a agentes específicos mediante el **despacho con modelo forzado** (`python -m src.core.delegacion --agent <rol> --task "..."`), que fija `--provider`/`--model` del rol. PROHIBIDO delegar con las herramientas de equipos integradas (`team_run_task`/`team_spawn_teammate`): heredan el modelo de la sesión padre y no fijan el del rol (incidente session_1796575531144_tdfnn; gobernanza en `src/core/gate_modelos.py`, diagrama en `src/core/docs/ARQUITECTURA_GOBERNANZA_MODELOS.md`). Cada agente carga exclusivamente el contexto de su SKILL.md y GUARDRAILS.md
- QA: Ver ./shared/ESTADO_PROYECTO.md para roadmap y ./src/core/qa_verificador.py para gate de calidad
- Genealogía: 
  - Bloqueo G2: Prohibido ejecutar gen.py o gen_copia.py
  - Fuente verdad (SSOT): `$GENEALOGIA_ROOT/arbol_Villanueva_Rivera.ged`. La raíz se define ÚNICAMENTE en la variable de entorno `GENEALOGIA_ROOT` (`.env`); prohibido hardcodear rutas de unidad (G:, C:, H:) en código o docs. Resolución en código: `./src/systems/genealogia/config.py` -> `ruta_gedcom()`.
  - Guardrails: Todas las operaciones de Genealogía usan ./src/systems/genealogia/guardrails_genealogia.py
  - Bionic: Toda llamada a un LLM (OpenRouter, DeepSeek o Bionic) pasa por ./src/core/guardrails_llm.py -> llamar_llm_seguro (alias deprecado: llamar_bionic_seguro)
