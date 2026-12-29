---
tipo: referencia
estado: vigente
fecha: 2026-12-27
tema: Skill: resolucion de bloqueos genealogicos
resumen: Protocolo de 6 pasos ante bloqueos genealogicos (cosecha previa, linea de tiempo, variantes foneticas, jurisdicciones, Club FAN y evidencia negativa).
---

# Skill: Investigación de Bloqueos Genealógicos (Brick Walls)

## Cuándo usarlo
Activa este skill **solo ante bloqueos reales**: faltan actas, existen huecos de varios años,
aparecen homónimos imposibles de distinguir o hay contradicciones entre fuentes.

## Límites duros
- **Nunca** accedas automáticamente a FamilySearch (ni scraping, ni `curl`, ni headless).
- **Nunca** fabriques vínculos, fechas ni filiaciones. Toda conjetura se marca con `!` o `?`
  y se separa de los hechos probados.
- Ejemplos ficticios únicamente: `Ana Ejemplo`, `P01`, `I001`, `B-001`.

## Protocolo de 6 pasos

### Paso 1: Cosecha previa en 4 listas
Antes de buscar nada nuevo, inventaría lo ya existente en cuatro listas separadas:
1. **Registros comprobados** (con cita exacta y localizador).
2. **Búsquedas sin resultado** (repositorio, colección, rango de años, variante buscada).
3. **Conjeturas vigentes** (marcadas con `!` o `?`, indicando qué falta para probarlas).
4. **Pistas no seguidas** (menciones en notas marginales, testigos, padrones, inventarios).

### Paso 2: Línea de tiempo (hechos vs. hipótesis) y residencia declarada
Construye una tabla cronológica con dos columnas separadas:
- **Hechos probados** (fecha, lugar, evento, fuente).
- **Hipótesis / dudas** (`!`/`?`, vacíos temporales, conflictos de edad).
- Incluye siempre la **residencia declarada** en cada registro para detectar migraciones o
  dos personas homónimas simultáneas en lugares distintos.

### Paso 3: Variantes fonéticas y de escritura plausibles
Genera una lista acotada y **justificada** de variantes ortográficas y fonéticas propias de
la época y lengua (sin combinar a ciegas):
- Intercambios consonánticos y vocálicos frecuentes: `s/z`, `b/v`, `y/i`, `ll/y`, `g/j`, `h` muda.
- Abreviaturas parroquiales o civiles habituales en la colección.
- Uso del **segundo nombre** como nombre usual, omisión del apellido materno o inversión
  del orden de apellidos.
- Documenta por qué cada variante es plausible para ese periodo y escribanía.

### Paso 4: Jurisdicciones históricas y guías de localidad por rama
- Revisa la **parroquia, distrito, cantón o provincia vigente en la época del evento**, no
  solo la división política moderna.
- Consulta la guía de localidades de la rama/perfil para identificar libros matrices, anexos,
  capillas y cambios de sede civil o eclesiástica.
- Verifica si el registro buscado pudo quedar en un juzgado o parroquia vecina por cercanía.

### Paso 5: Club FAN (Friends, Associates, Neighbors)
Cuando el registro directo de la persona (`I001`) no resuelve el bloqueo:
- Reúne a las personas asociadas (padrinos, testigos, informantes, albaceas, vecinos).
- Arma un **ranking por número de registros compartidos**, priorizando **testigos y padrinos**.
- Investiga los actos vitales de los 3 primeros del ranking: suelen revelar la parroquia de
  origen, parientes colaterales o el apellido completo que falta en la partida principal.

### Paso 6: Evidencia negativa (3 preguntas obligatorias)
Antes de concluir que una ausencia de registros es evidencia negativa real, responde:
1. ¿El evento **debía** quedar registrado en esa jurisdicción y época?
2. ¿La serie documental **sobrevivió**, fue microfilmada/digitalizada y está **indexada**?
3. ¿Se revisaron **todas las variantes** y el rango de años ampliado?

Solo si las 3 respuestas son sí se considera una ausencia significativa; en caso contrario,
regístrala como **no localizado / posiblemente no indexado** y deja el pendiente documentado
(p. ej. `B-001`).
