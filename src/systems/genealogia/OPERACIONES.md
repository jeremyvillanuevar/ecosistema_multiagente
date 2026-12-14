---
tipo: referencia
estado: vigente
fecha: 2026-12-06
tema: Operaciones del sistema de genealogia
resumen: Flujo de trabajo del agente genealogista y del sistema de genealogia (SSOT por GENEALOGIA_ROOT).
---

# OPERACIONES.md (Genealogía)

Guía de flujo de trabajo para el agente genealogista.

1. **Arranque:**
   - Verificar existencia del archivo `.ged` fuente resuelto por `config.ruta_gedcom()` (SSOT: `.env` -> `GENEALOGIA_ROOT`; nunca rutas hardcodeadas).
   - Validar acceso a directorios.

2. **Procesamiento de datos:**
   - Leer datos crudos desde archivos `.ged` o archivos procesados.
   - Usar `ontologia.py` para estructurar personas y eventos.
   - Validar cronología con `ontologia.py` antes de presentar propuestas.

3. **Flujo de Cambio:**
   - Crear backup previo del archivo objetivo (en `Antiguo/`).
   - Aplicar cambios en la zona de escritura permitida.
   - Registrar la propuesta en el formato solicitado.
