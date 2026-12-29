---
tipo: propuesta
estado: vigente
fecha: 2026-12-23
tema: Propuesta SkillOpt arquitecto-ecosistema (20261223_1740)
resumen: Propuesta manual dirigida (NO aplicada) para SKILL.md de arquitecto-ecosistema: proporcionalidad y anti-deriva (amenaza real, cruce con BACKLOG.md, deseado vs observado). Pendiente.
---

# Propuesta SkillOpt — `arquitecto-ecosistema`

- **Estado:** APLICADA (commit 30fec8c; aprobada por Jeremy, 2026-12-23T18:43:41-05:00)
- **Fecha (Lima):** 2026-12-23T17:40:00-05:00
- **Rol:** `arquitecto-ecosistema`
- **Origen:** propuesta manual dirigida por Nexo a pedido de Jeremy (23-dic-2026), redactada por `agy` (`gemini-4-hydrogen-high`). No fue generada por `skillopt.proponer`.
- **Recomendación:** revisar manualmente (sin evaluar en banco; costo US$ 0.00 en OpenRouter)
- **Base:** `sha256_skill_base` = `79581720f4dc169bc75e76582422da3144b22a228cef6293b88fd099fa131a80`

## Evidencia

Sesión de Cline `session_1798060062133_axzik` (23-dic-2026): el rol `arquitecto-ecosistema` revisó tendencias de gobernanza de agentes (NIST AI RMF, OWASP Top 10 for Agentic Applications, ISO/IEC 42001, autorización/scopes de MCP) y propuso **ADR-009 · Red de información de gobernanza y cierre de huecos estructurales** en fases P0–P3. El diagnóstico citó bien archivos reales, pero la propuesta mostró cuatro brechas de criterio:

1. Propuso **scoping por perfil de invocador** en `src/core/mcp_despacho.py` (control pensado para escenarios multiusuario/*confused deputy*), aunque el único invocador del MCP local es el propio dueño desde su Cline Desktop.
2. La sesión **no menciona `BACKLOG.md` ni `ESTADO-RUNTIME`** (0 apariciones), y buena parte de su P2 duplica ítems ya abiertos (`F3-H1`–`F3-H4`, `ROBUSTEZ-XQC-*`).
3. Mapeó el estado deseado (SSOT y configuraciones) pero dejó fuera el estado observado en runtime que ya está en el backlog como `ESTADO-RUNTIME` (prioridad alta).
4. Mezcló correcciones baratas sobre fallos medidos (paridad de `ci.yml` y `scripts/push_semana2.ps1`, podar `config_guardrails_llm.json` de 9 modelos habilitados a los 2 usados, verificar físicamente el backup genealógico en disco) con mecanismos complejos sin priorizar por retorno frente a fricción.

## Qué ya tiene el SKILL.md actual y qué falta

El `SKILL.md` vigente no contiene ninguno de los cuatro criterios: no menciona proporcionalidad, modelo de amenaza, `BACKLOG.md`, estado deseado/observado, `ESTADO-RUNTIME`, fricción ni retorno. Solo hay reglas vecinas que no cubren lo mismo: "Priorizar la separación de responsabilidades y la modularidad" (diseño, no priorización por retorno), el contrato "respetar decisiones ya tomadas ... en `docs/memoria/decisiones.md`" (memoria, no backlog) y el "candado de procedencia" del SSOT (estado deseado, sin distinguir lo observado). Por eso la propuesta agrega los cuatro criterios, sin duplicar reglas existentes.

## Cambio propuesto

Agregar al final de `src/skills/arquitecto-ecosistema/SKILL.md` la sección `## Criterio de proporcionalidad y anti-deriva (ADR, diagnósticos y planes por fases)` con los cuatro criterios. No toca `## MODELO REQUERIDO (Directiva de Spawn)` ni el SSOT. Ver `cambios.diff` y `SKILL.propuesto.md`.

## Lecciones aprobadas usadas

- Ninguna: propuesta dirigida por evidencia de sesión, no por lecciones del registro.

## Evaluación en banco (antes vs después)

- No evaluada (`sin_evaluar: true`) para mantener el gasto en US$ 0.00.

## Cómo aprobar y aplicar

```powershell
& .venv\Scripts\python.exe -m src.systems.skillopt.aplicar --propuesta shared\skillopt\propuestas\20261223_1740_arquitecto-ecosistema --aprobado-por Jeremy
```

`aplicar` copia `SKILL.propuesto.md` a `src/skills/arquitecto-ecosistema/SKILL.md` solo si el SKILL vigente sigue igual a la base (sha256) y `MODELO REQUERIDO` no cambió. No hace commit: después hay que hacer commit y subir con `scripts/push_semana2.ps1`.

Para descartarla:

```powershell
& .venv\Scripts\python.exe -m src.systems.skillopt.rechazar --propuesta shared\skillopt\propuestas\20261223_1740_arquitecto-ecosistema --rechazado-por Jeremy --motivo "..."
```
