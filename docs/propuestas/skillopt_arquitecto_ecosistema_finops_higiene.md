---
tipo: propuesta
estado: vigente
fecha: 2026-12-27
tema: Propuesta SkillOpt: FinOps e higiene operativa
resumen: Propuesta para incorporar reglas de ingenieria FinOps e higiene de backlogs en arquitecto-ecosistema cuando se abra ventana de sellado del SSOT.
---

# Propuesta SkillOpt — `arquitecto-ecosistema`: FinOps e Higiene Operativa

> **Estado:** propuesta documental lista para aplicar cuando se abra ventana de sellado de
> skills (`src/core/skillopt_gobierno.py --sellar`). **NO edita** `src/skills/arquitecto-ecosistema/SKILL.md`
> ni archivos sellados.

## Contexto
Al comparar el contrato vigente de `arquitecto-ecosistema` frente al contrato operativo de
Nexo, se detectaron dos reglas transversales que conviene explicitar en el skill cuando se
apruebe una nueva versión sellada:

1. **Ingeniería FinOps** (eficiencia en costo, tokens y RAM).
2. **Higiene operativa y de backlogs** (una sola lista maestra, cero listas paralelas).

## Cambio propuesto (2 reglas a incorporar en el SKILL sellado)

### Regla A — Ingeniería FinOps
Antes de lanzar corridas, inspecciones o delegaciones pesadas:
- **Preferir scripts deterministas sobre lecturas masivas por LLM:** todo conteo, filtro,
  agregación, búsqueda de duplicados o validación estructural debe ejecutarse en Python a
  0 tokens por fila.
- **Exportación CSV para hojas de cálculo:** ante Google Sheets o tablas grandes, aplicar
  el patrón de [revisar-google-sheet-via-csv.md](../skills_portados/revisar-google-sheet-via-csv.md)
  (exportar a CSV temporal, inspeccionar esquema y primeras 5 filas, nunca volcar > 30 filas
  ni rangos JSON masivos en el contexto).
- **Cuidar costo, tokens y RAM:** acotar el alcance de lectura (índices y manifiestos
  filtrados antes que archivos maestros completos), evitar duplicar procesos o instancias
  residentes y cerrar temporales al terminar.
- **Revisar cuotas antes de corridas pesadas:** consultar estado de bolsas/cuotas y tope de
  costo/tiempo antes de despachar lotes multi-rol o evaluaciones.

### Regla B — Higiene operativa y de backlogs
- **Auditar listas fragmentadas, duplicadas o paralelas:** al planificar o cerrar sesiones,
  detectar pendientes dispersos entre borradores, bitácoras y notas sueltas.
- **Consolidar en una sola lista maestra:** proponer el volcado a la única fuente vigente
  (`BACKLOG.md` en el ecosistema; `BACKLOG_MAESTRO.csv` en workspaces de genealogía) sin
  mantener listas paralelas.
- **No asumir vistas humanas derivadas separadas:** evitar proponer archivos derivados tipo
  `PENDIENTES_*.md` salvo pedido explícito y justificado; preferir filtros por columna o
  sección sobre la única lista maestra.

## Criterio de verificación cuando se aplique
1. Incorporar ambas secciones en `src/skills/arquitecto-ecosistema/SKILL.md` dentro de una
   ventana autorizada de Nivel 2.
2. Evaluar con el banco de conducta/SkillOpt que la nueva redacción no degrade puntajes.
3. Sellar con `python -m src.core.skillopt_gobierno --sellar` y validar con `--check`.
