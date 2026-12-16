---
tipo: propuesta
estado: vigente
fecha: 2026-12-16
tema: Propuesta SkillOpt programador (20261216_0034)
resumen: SkillOpt programador: antes 9.0 -> despues 8.5 (US$ 0.0029). Pendiente.
---

# Propuesta SkillOpt — `programador`

- **Estado:** rechazada (Jeremy, 2026-12-16T15:02:57-05:00) — empeora puntaje 9.0→8.5, descartada por Jeremy 16-dic
- **Fecha (Lima):** 2026-12-16T00:34:28-05:00
- **Rol:** `programador`
- **Modelo generador (agy):** `gemini-4-hydrogen-high`
- **Recomendación:** descartar (regresion -0.5 puntos)

## Lecciones aprobadas usadas

- `L001` (general, lecciones_purga:MVP): En estas corridas se evidenció un patrón de fallos en comandos de PowerShell (rutas con barras invertidas, expresiones de búsqueda y operaciones de git) que obligaron a reintentar varias veces hasta completar los entregables. La causa probable fue el escapado y la sintaxis de las consultas, no el razonamiento del agente. Además, una corrida con rol no registrado terminó en error por límite de créditos: se solicitaron más tokens de los disponibles. Las demás finalizaron con envío verificado tras los reintentos.

## Evaluación en banco (antes vs después)

- **Casos evaluados (pares válidos):** 2 / 2 (promedios calculados solo con pares válidos)
- **Puntaje medio antes:** 9.0 _(solo pares válidos)_
- **Puntaje medio después:** 8.5 _(solo pares válidos)_
- **Delta medio:** -0.5 _(solo pares válidos)_
- **Criterios cumplidos:** 7/8 -> 6/8
- **Costo total (US$):** 0.002877 (agentes 0.002476 + juez 0.000401)
- **Detenido por tope:** False

| Caso | Antes | Después | Delta | Juez |
| :--- | :---: | :---: | :---: | :--- |
| T01 | 10.0 (ok) | 10.0 (ok) | 0.0 | agy |
| T08 | 8.0 (ok) | 7.0 (ok) | -1.0 | agy |

## Cómo aprobar y aplicar

```powershell
.venv\Scripts\python.exe -m src.systems.skillopt.aplicar --propuesta shared\skillopt\propuestas\20261216_0034_programador --aprobado-por Jeremy
```
