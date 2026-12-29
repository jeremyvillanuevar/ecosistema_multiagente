---
tipo: referencia
estado: vigente
fecha: 2026-12-27
tema: Skill: revisar Google Sheets via CSV local
resumen: Patron FinOps para auditar Google Sheets exportando a CSV temporal, inspeccion ligera y calculos deterministas en Python, y lectura puntual de formulas.
---

# Skill: Revisar Google Sheets vía CSV local

Patrón FinOps y de precisión para inspeccionar hojas de cálculo de Google Sheets sin gastar
tokens leyendo grandes respuestas JSON desde la API.

## Cuándo usarlo
Siempre que necesites revisar, auditar, resumir, comparar o detectar anomalías en un Google
Sheet con más de ~20 filas o varias columnas.

## Flujo de 4 pasos

### 1. Exportar primero a CSV temporal local
- Exporta el Google Sheet (o la **pestaña específica**) a un archivo CSV temporal local antes
  de analizarlo.
- Evita consumir rangos JSON masivos directamente por API dentro del contexto del LLM.
- Si el archivo contiene datos sensibles, guárdalo en una ruta temporal fuera de Git y
  elimínalo o respeta la política de retención al terminar.

### 2. Inspección ligera en Python
Corre un script corto en Python para conocer el esquema sin volcar la hoja entera al prompt:
- Nombres y número de columnas.
- Total de filas.
- Primeras **5 filas** como muestra.
- Conteo de nulos/vacíos y tipos o formatos detectados por columna.
- **Regla dura:** nunca imprimas más de **30 filas** en la salida estándar al explorar.

### 3. Cálculos deterministas en Python
Delegar al código todo cálculo o detección mecánica logra **0 tokens por fila** y elimina
errores aritméticos del modelo:
- Sumas, promedios, mínimos, máximos y conteos.
- Agrupaciones (`groupby` / `collections.Counter`).
- Detección de duplicados, claves huérfanas y valores fuera de rango o anomalías de formato.
- Reporta solo el resumen agregado y, si hace falta, las primeras filas anómalas (<= 30).

### 4. Cuidado con las fórmulas
- La exportación a **CSV devuelve valores calculados**, **no** la fórmula subyacente.
- Antes de auditar lógica de cálculo, diagnosticar `#REF!`/`#VALUE!` o editar una celda con
  fórmula, consulta esa **celda o rango puntual por API** (modo fórmula) para ver la expresión
  exacta.
