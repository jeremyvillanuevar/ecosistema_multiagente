---
tipo: propuesta
estado: historico
fecha: 2026-12-06
tema: Prompt: investigacion del multiplexer optimo
resumen: Prompt autocontenido para un modelo mayor que investigue el multiplexer optimo (propuesta superada).
---

# PROMPT — Investigación del multiplexer óptimo para el Ecosistema Multiagente

> Uso: copiar TODO el bloque entre las marcas `--- PROMPT INICIO ---` y `--- PROMPT FIN ---`
> y enviarlo a un modelo de mayor capacidad (con acceso a web/docs). Es autocontenido.
> Autor: `rol-arquitecto`. Fecha: 2026-12-06.

--- PROMPT INICIO ---

## Rol
Actúa como **arquitecto de sistemas multiagente** e **investigador técnico**. Tu tarea es
determinar, con evidencia actual de documentación oficial, cuál es el **multiplexer óptimo**
(terminal o de agentes) para orquestar y observar muchos agentes de IA en un ecosistema
**Windows + Python**, y si conviene adoptarlo o no.

## Contexto del sistema (el que debe encajar)
- SO objetivo: **Windows** (PowerShell). Runtime Python en `.venv` (CPython 3.14). CI en Python 3.10.
- Existe un **despachador propio** `src/core/delegacion.py` que lanza agentes así:
  `cline-cli --provider <p> --model <m> --system <SKILL.md+guardrail> -y --json --cwd <raiz> <tarea>`.
  Cada despacho produce un archivo JSONL `logs/deleg_<clave>.out.json` (eventos
  `iteration_start`, `usage`, `content_start`, `done`, `run_result`; el `run_result` incluye
  `model.id`).
- **Invariantes de gobernanza que NO se pueden violar:**
  1. Cada rol corre SIEMPRE con su **modelo fijado** por `--provider/--model`. Herramientas que
     **heredan** el modelo del padre están **prohibidas** (incidente real: subagentes corrían
     con el modelo del padre en vez del declarado).
  2. **Cortacircuito de profundidad**: un agente hijo es **TERMINAL** (no re-delega). `MAX_DEPTH=1`.
  3. **Idempotencia** de despacho (misma tarea no se repite dentro de una ventana).
  4. **Provenance**: se registra el modelo declarado vs el real por spawn.
  5. **Anti-spawn-storm**: se debe poder **limitar la concurrencia**; un multiplexer que haga
     trivial abrir N agentes en paralelo **no** debe romper este tope.
- Objetivo operativo: ejecutar y **observar N agentes concurrentes** (uno por rol/tarea), con
  vista unificada, capacidad de **attach** a un agente vivo, **supervisión** (restart/backoff),
  y captura estructurada de la salida JSONL.

## Preguntas a responder (todas, con evidencia)
1. **Definición**: ¿Qué es un "multiplexer" en este contexto? Distingue (a) multiplexer de
   terminal de SO (multiplexa *streams*/paneles), (b) supervisor de procesos (restart/políticas),
   (c) orquestador agéntico/dashboard de agentes (multiplexa *agentes*).
2. **Candidatos a verificar con sus docs/README OFICIALES** (no de memoria):
   - Multiplexers de terminal: **tmux**, **zellij**, **GNU screen**, **wezterm** (paneles),
     **Windows Terminal** (tabs/paneles).
   - Supervisores: **Process Compose**, **supervisord**, **honcho**.
   - Orquestadores agénticos: la clase **orca**, **t3**, **orc**, y **"rex"** si existe como
     multiplexer/orquestador. **Verifica qué son realmente** (hay nombres ambiguos): aporta
     nombre canónico, repositorio/URL, licencia, plataforma y última versión. Si un nombre no
     corresponde a un multiplexer de agentes, dilo explícitamente.
   - Añade cualquier otro candidato actual que encuentres (p. ej. Cline Kanban, tmuxinator,
     Zellij layouts, Task/just como runners) si es pertinente.
3. **Matriz de decisión** con estos criterios (puntúa Alto/Medio/Bajo + justificación):
   Windows nativo; compatibilidad con modelo fijado por rol; tope de concurrencia;
   attach/interactividad; captura estructurada de logs; supervisión/restart/backoff; madurez y
   mantenimiento; licencia y costo; dependencias extra (¿requiere WSL?); curva de aprendizaje.
4. **Veredicto**: ¿cuál es el **multiplexer óptimo** para ESTE ecosistema y por qué? Incluye
   explícitamente la comparación **"adoptar multiplexer externo" vs "extender el despachador
   propio (`delegacion.py`) a supervisor con vista multiplexada"**.
5. **Diseño de integración** (si recomiendas adoptar algo): cómo se conecta con `delegacion.py`
   sin violar los invariantes; dónde vive el tope de concurrencia; cómo se preserva el modelo
   fijado por rol; cómo se capturan/leen los `deleg_*.out.json`; cómo se hace attach; plan por
   fases (piloto → producción) y criterios de rollback.
6. **Riesgos y antipatrones**: ¿en qué casos el multiplexer **empeora** la gobernanza
   (spawn storm, herencia de modelo, drift de configuración)?

## Formato de salida exigido
1. Resumen ejecutivo (≤ 10 líneas) con el veredicto.
2. Tabla "Candidato → tipo → plataforma → ¿fija modelo? → ¿tope concurrencia? → veredicto".
3. Análisis por criterio (la matriz de §3).
4. Recomendación final + diseño de integración por fases.
5. **Fuentes citadas** (URL + fecha de consulta) para CADA afirmación de capacidad.
6. Sección "incertidumbres": lo que no pudiste verificar.

## Reglas
- **Cita fuentes** para toda capacidad técnica; no inventes features ni URLs.
- Si un candidato no soporta Windows nativo, dilo y explica el costo (WSL/msys2).
- Prioriza soluciones que **no** rompan el modelo fijado por rol ni el cortacircuito.
- Distingue claramente "vista/UI" de "motor de ejecución".
- Español técnico, conciso, sin relleno.

--- PROMPT FIN ---
