# GUARDRAILS.md (Genealogía)

Este documento define las restricciones inquebrantables para el manejo de datos genealógicos.

1. **PROHIBICIÓN ABSOLUTA:**
   - No ejecutar scripts directos tipo `gen.py` o `gen_copia.py`.
   - No scrapear `familysearch.org`.
   - Prohibido el uso de datos sensibles (DNI, Libreta electoral) en propuestas o logs.

2. **RUTAS Y ACCESO:**
   - Fuente de verdad: `$GENEALOGIA_ROOT/arbol_Villanueva_Rivera.ged` (SSOT: variable de entorno en `.env`; resolver con `src/systems/genealogia/config.py::ruta_gedcom()`).
   - Escritura: Permitida únicamente en `Bitacora_y_Pendientes/Cline/`.
   - Archivos protegidos requieren aprobación humana (HITL) y backup en `Antiguo/`.

3. **NORMAS DE PROCESAMIENTO:**
   - Toda propuesta generada por IA debe pasar validación de formato (Norma 6).
   - No se permite asignar certeza "PROBADO" (QUAY 3) a inferencias de IA.
