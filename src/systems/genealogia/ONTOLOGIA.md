---
tipo: referencia
estado: vigente
fecha: 2026-12-05
tema: Ontologia y esquemas de genealogia
resumen: Taxonomia y esquemas tecnicos del sistema de genealogia (personas, certeza, ramas).
---

# ONTOLOGIA.md (Genealogía)

Taxonomía y esquemas técnicos.

1. **Esquema de Personas:**
   - `id_temporal`: Identificador único en el ecosistema.
   - `certeza`: PROBADO (""), PROBABLE ("!"), DUDA ("?").
   - `rama`: paterna, materna, ambas, desconocida.

2. **Fuentes Documentales:**
   - Categorías: impreso, manuscrito, tradicion_oral.
   - Datos requeridos: dgs, imagen, parroquia_o_registro, sha256.

3. **Eventos (GEDCOM):**
   - Tipos: BIRT, BAPM, MARR, DEAT.
   - Validación: La fecha de defunción (DEAT) no puede ser anterior a la de nacimiento (BIRT).
