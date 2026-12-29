---
tipo: propuesta
estado: vigente
fecha: 2026-12-29
tema: Propuesta SkillOpt arquitecto-ecosistema (20261229_0100)
resumen: Actualizacion minima de politica de ramas por PC (YOSI/PER0, historicas y push_rama_pc.ps1) en SKILL.md de arquitecto-ecosistema. Pendiente de aprobacion.
---

# Propuesta SkillOpt — `arquitecto-ecosistema`

- **Estado:** aprobada (Jeremy, 2026-12-29T01:08:31-05:00)
- **Fecha (Lima):** 2026-12-29T01:00:00-05:00
- **Rol:** `arquitecto-ecosistema`
- **Origen:** manual dirigido (agy) por encargo de Jeremy 29-dic-2026: politica de ramas por PC
- **Base:** `sha256_skill_base` = `41207d6d58c2dfbb75bd6b2fe68761615008a3072b1effb1d45d3e199502c215`

## Motivo

Alinear el `SKILL.md` vigente con la nueva política de ramas por PC decidida por Jeremy el
29-dic-2026 (`docs/POLITICA_RAMAS.md`): cada PC trabaja en su propia rama corta en mayúsculas
(`YOSI`, `PER0` o nombre corto de PC nueva); `semana2`, `PER1` y `version-unificada` son
históricas; push con `scripts/push_rama_pc.ps1` (o `scripts/sincronizar_pc.ps1 -Cierre`); merge
a `main` solo por PR con CI en verde.

No se modifica `## MODELO REQUERIDO (Directiva de Spawn)` ni ninguna otra sección.

## Cómo aprobar y aplicar

```powershell
& .venv\Scripts\python.exe -m src.systems.skillopt.aplicar --propuesta shared\skillopt\propuestas\20261229_0100_arquitecto-ecosistema --aprobado-por Jeremy
```

No aplicada en esta entrega (requiere aprobación explícita de Jeremy).
