---
tipo: propuesta
estado: vigente
fecha: 2026-12-31
tema: Propuesta de patrones (CrewAI) para validacion experta
resumen: Propuesta de siete mejoras (salida estructurada, contexto entre despachos, micro-flujos, memoria por rol, concurrencia, ADR-002 y agente jefe) enviada a validacion experta.
---

# Propuesta de mejoras al Ecosistema Multiagente inspiradas en CrewAI — para validación experta

**Contexto:** Ecosistema de Jeremy = roles (despachador, arquitecto-ecosistema, programador, documentador, investigador-ia, control-costos, admin-/consulta-/investigador-genealogia) que despachan a motores CLI agénticos con cuota de suscripción (agy con Gemini/Claude ≈ US$0; Cline con OpenRouter como respaldo de centavos). Gobierno: SSOT sellado (`config_roles_modelos.json` + candado), SkillOpt con aprobación humana, fronteras de escritura por rol (hook PreToolUse + settings de agy), privacidad fail-closed de genealogía (ADR-013), memoria en Markdown versionada en git (ADR-003), ramas por PC con PR a main. Análisis previo: `docs/bitacora_cline/52_analisis_crewai.md` (veredicto: no adoptar CrewAI como base ni dependencia; portar patrones).

## Propuestas (decisión preliminar de Jeremy)

1. **Salida estructurada + guardrails por TIPO DE TAREA** (aprobado en principio). 6 tipos iniciales alineados a roles: cambio de código (archivos tocados, pruebas, resultado), documentación (archivos, índices), investigación (veredicto, fuentes, recomendaciones con horas), arquitectura/SSOT (decisión, impacto, estado del sello), genealogía (qué se leyó/propuso, MD5 del .ged sin cambio), costos (gasto, tope, alertas). Jeremy aprueba los esquemas una vez. Validación automática con reintento acotado (≤2–3) inyectando el error. Requisito nuevo: un solo pedido del usuario puede contener 3 o más tareas de tipos distintos; hay que descomponerlo y validar cada parte con su esquema.

2. **Paso explícito de contexto entre despachos** (aprobado; motivación: ahorro de tokens y de trabajo manual). La salida validada de un despacho se inyecta en el siguiente como DATO delimitado (no instrucción), redactada y con tope de tamaño (mitiga inyección, brecha B6).

3. **Micro-flujos deterministas con checkpoint** (estilo Flows): receta de pasos en código (`src/core/flujo.py`), estado tipado guardado tras cada paso, retoma desde el paso fallido sin gastar créditos en re-ejecutar ni re-diagnosticar. Manejo de fallo propuesto: reintento acotado 1–2 con el error; si persiste, se detiene, registra paso y causa, avisa por Telegram; tras corregir, retoma desde ese paso; los pasos deben ser idempotentes o compensables. Piloto: Radar (reemplazar `event_bus.py`), luego flujos de 2–3 despachos. Pregunta: ¿cómo manejar fallos parciales y efectos secundarios (commits, archivos) de forma robusta?

4. **Optimizar memoria con vistas por rol** (Jeremy: "optimicemos"). Hoy una sola memoria (ADR-003: costo cero, auditable por git, sin lock-in), tope 150 líneas, todos los roles la leen completa. Propuesta: vista filtrada de solo lectura por rol (etiquetas/ámbito) sobre la misma fuente; `arquitecto-ecosistema` sigue siendo único escritor.

5. **Concurrencia y jerarquía:**

   a) **COR-005** (limitación técnica: dos `cline-cli` en el mismo workspace → un hijo muere en silencio; riesgo de pisar archivos) → Jeremy quiere CORREGIR la limitación, no solo evitarla. Opciones a evaluar: worktrees git aislados por despacho (Cline CLI tiene `--worktree`), lock por archivo/carpeta en vez de por workspace, cola con N trabajadores, detección de muerte silenciosa (heartbeat/evento done).

   b) **ADR-002** (gobierno: un solo salto `MAX_DEPTH=1` para evitar tormentas de subagentes y mantener trazabilidad de presupuesto/procedencia) → Jeremy quiere ponerle un ESTÁNDAR en vez de una prohibición rígida: p.ej. profundidad máxima por tipo de tarea, presupuesto por árbol, número máximo de hijos, trazabilidad obligatoria.

   c) **Nuevo AGENTE JEFE con juicio** (propuesta de Jeremy): un agente distinto del despachador, capaz de juzgar (descomponer pedidos multi-tarea, decidir orden, revisar calidad de salidas, reasignar), que se apoya en el despachador (que sigue enrutando con reglas fijas y preguntando en empates). Riesgos conocidos: costo por rondas extra de un modelo jefe, enrutamiento equivocado, ruptura de ADR-002 si delega libremente. Pregunta clave: ¿cómo diseñarlo para que aporte juicio sin esos riesgos (topes, una sola ronda de planificación, validación con guardrails del punto 1, flujo del punto 3)?

**Preguntas al experto:** veredicto por punto, riesgos, diseño concreto recomendado, orden de implementación con horas, qué falta, y opinión general sobre la dirección.
