---
tipo: propuesta
estado: vigente
fecha: 2026-12-29
tema: Propuesta SkillOpt despachador (20261229_0101)
resumen: Actualizacion minima de politica de ramas por PC (YOSI/PER0, historicas y push_rama_pc.ps1) en SKILL.md de despachador. APLICADA y aprobada por Jeremy el 29-dic-2026.
---

# Propuesta SkillOpt — `despachador`

- **Estado:** APLICADA y aprobada por Jeremy el 29-dic-2026 (2026-12-29T01:08:32-05:00)
- **Fecha (Lima):** 2026-12-29T01:01:00-05:00
- **Rol:** `despachador`
- **Origen:** manual dirigido (agy) por encargo de Jeremy 29-dic-2026: politica de ramas por PC
- **Base:** `sha256_skill_base` = `dfa41291694a29e15fb333336e6d53d1a94f6813c1ae8fe4fea85bf793810300`

## Motivo

Alinear el `SKILL.md` vigente con la nueva política de ramas por PC decidida por Jeremy el
29-dic-2026 (`docs/POLITICA_RAMAS.md`): cada PC trabaja en su propia rama corta en mayúsculas
(`YOSI`, `PER0` o nombre corto de PC nueva); `semana2`, `PER1` y `version-unificada` son
históricas; push con `scripts/push_rama_pc.ps1` (o `scripts/sincronizar_pc.ps1 -Cierre`); merge
a `main` solo por PR con CI en verde.

No se modifica `## MODELO REQUERIDO (Directiva de Spawn)` ni ninguna otra sección.

## Cómo aprobar y aplicar

```powershell
& .venv\Scripts\python.exe -m src.systems.skillopt.aplicar --propuesta shared\skillopt\propuestas\20261229_0101_despachador --aprobado-por Jeremy
```

APLICADA y aprobada por Jeremy el 29-dic-2026.
