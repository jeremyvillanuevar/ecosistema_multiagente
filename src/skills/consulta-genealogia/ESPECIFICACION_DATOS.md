# ESPECIFICACION_DATOS.md

## Soberanía de Datos - Agente Genealogista
Este documento actúa como la fuente única de verdad para la estructura de datos genealógicos (Villanueva-Rivera). 

### 1. Modelo de Datos
- **Fuente primaria (SSOT):** `$GENEALOGIA_ROOT/arbol_Villanueva_Rivera.ged` — la raíz se define únicamente en la variable de entorno `GENEALOGIA_ROOT` (`.env`); resolución en código: `src/systems/genealogia/config.py::ruta_gedcom()`.
- **Esquema:** Definido en la ontología del ecosistema y exportaciones validadas.

### 2. Integridad y Modificaciones
- Toda modificación en la estructura de datos que alimente el portal web (`sys2_genealogia_web_prototipo`) debe ser aprobada y validada por el Agente Genealogista.
- El Agente Aula (encargado del portal) debe solicitar cambios en el esquema de datos a través del canal de comunicación oficial.
- Prohibida la edición directa de los datos fuente por agentes externos.
