---
tipo: norma
estado: vigente
fecha: 2026-12-17
tema: Politica de archivo historico de memoria
resumen: Criterios y procedimiento para compactar decisiones historicas cuando INDICE.md se acerque a 150 lineas sin perder invariantes.
---

# Política de archivo histórico (`docs/memoria/archivo/`)

## Cuándo archivar
- Cuando `docs/memoria/INDICE.md` supere **120 líneas** (acercándose al tope duro de **150 líneas**).
- Cuando `docs/memoria/decisiones.md` acumule entradas `[ADR]` ya reemplazadas (`estado: historico` o `reemplazado`) que ya no necesitan lectura completa al arrancar.

## Qué NO se archiva sin puntero activo
- Las entradas `[RECHAZADA]` y `[CORRECCION]` vigentes permanecen resumidas en `decisiones.md` (y enlazadas desde `INDICE.md`) para impedir que un agente repita errores o proponga opciones descartadas.

## Procedimiento de compactación
1. Mueve el detalle completo de entradas cerradas o superadas a un archivo mensual/temático `docs/memoria/archivo/YYYY-MM_<tema>.md` con ficha YAML válida (`docs/CONVENCION_DOCUMENTOS.md`) y sin rutas prohibidas ni credenciales.
2. Sustituye el bloque movido en `decisiones.md` por una línea de resumen con enlace al archivo en `docs/memoria/archivo/`.
3. Ejecuta `& .venv\Scripts\python.exe -m src.core.gen_indice_docs` y `& .venv\Scripts\python.exe -m src.core.memoria_check --check`.
