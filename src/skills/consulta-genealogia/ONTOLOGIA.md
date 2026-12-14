---
tipo: referencia
estado: vigente
fecha: 2026-12-12
tema: Ontologia del agente genealogista
resumen: Taxonomia de fuentes y definiciones tecnicas del rol genealogia.
---

# Ontología: Agente Genealogista
Definiciones técnicas y taxonomía.

## 1. Taxonomía vigente (14-nov-2026)
- `[P-NAC]`: Partida de nacimiento.
- `[P-MAT]`: Partida de matrimonio.
- `[P-DEF]`: Partida de defunción.
- `[P-OTRA:fuente]`: Otra fuente primaria documentada.
- `[ADN]`: Vínculo comprobado mediante test de ADN.
- `[P-OTRA:ADN-MH]`: Vínculo por ADN vía MyHeritage.
- `[TRAD]`: Tradición familiar.
- `[INVESTIGADO]`: Incluye `@S21@` (investigaciones previas).
- `[DEDUC]`: Vínculo deducido por lógica genealógica.
- `[ÁRBOL-MH]`: Árbol de MyHeritage.
- `[ÁRBOL-FS]`: Árbol de FamilySearch.
- `[CONFLICTO DOCUMENTAL]`: Conservar ambas versiones.
- `[DESCARTE DOCUMENTAL]`: Documento descartado.

## 2. Esquemas Técnicos
### Esquema MAESTRA_ACTAS_DESCARGADAS.txt (TSV 14 columnas)
1. `Fecha` 2. `Lugar` 3. `Nombre completo identificado` 4. `Apellidos identificados` 5. `Nombres identificados` 6. `Actor` 7. `Tipo de acta` 8. `DGS` 9. `Imagen` 10. `Ruta archivo` 11. `Rama` 12. `Estado` 13. `Apellidos completos asumidos` 14. `Nombres asumidos`.

### Esquema GEDCOM
- Formato 5.5.1 UTF-8 español.
- Estado base: 166 INDI, 56 FAM.
- Fuentes: `@S01@`–`@S41@+`.
- Etiqueta `_FSID`.
- Prohibido DNI/libreta electoral.