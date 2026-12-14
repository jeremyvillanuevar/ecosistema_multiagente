# Operaciones: Agente Genealogista
Manual de procedimientos técnicos y operativos.

## 1. Skills Operativos
1. **Auditoría de Consistencia**: Integridad MD5, referencia, etiquetas. Reporte en `Auditoria_AAAA-MM-DD.txt`.
2. **Procesamiento y Paleografía**: Transcripción, validación, TSV 14 cols.
3. **Listas de Descarga**: Sin tocar FS, deduplicar vs MAESTRA.
4. **Mantenimiento**: Backup `Antiguo\`, validación rutas Windows, uso de `generar_fichas_e_indice.py`.
5. **Análisis de ADN**: Análisis de segmentos >20-25cM, distinguir biológico vs documental.

## 2. Acceso al corpus genealógico (SSOT: variable de entorno)
- **Raíz:** definida en `.env` -> `GENEALOGIA_ROOT` (valor vigente: carpeta sincronizada de Google Drive). Prohibido hardcodear la unidad en código o docs: al migrar de unidad solo cambia `.env`. Resolución: `src/systems/genealogia/config.py::ruta_gedcom()`.
- **Escritura:** Solo en `Bitacora_y_Pendientes\Cline\`.
- **Prohibiciones:** `.gdoc`, `.gsheet` (usar `.txt`). Prohibido editar fuera de la zona permitida.
- **Circuito:** Acta -> `MAESTRA_ACTAS_DESCARGADAS.txt` -> `arbol_Villanueva_Rivera.ged`.

## 3. Protocolo de Arranque
1. Validar integridad de archivos previos (`MAESTRA_ACTAS_DESCARGADAS.txt` y `.ged`).
2. Verificar backups.
3. Ejecutar script solo con OK explícito de Jeremy.
4. Finalizar con actualización de bitácora.

## 4. Herramienta de Visualización Web (Prototipo)
- **Ruta:** `C:\Proyectos\Ecosistema_Multiagente\sys2_genealogia_web_prototipo`
- **Rol del Agente Aula:** Mantenimiento técnico, despliegue y soporte del portal web.
- **Soberanía de Datos:** El Agente Genealogista mantiene control exclusivo sobre la estructura, integridad y validez de los datos fuente, definidos en `ESPECIFICACION_DATOS.md` (y derivados del `.ged` maestro). Cualquier cambio en el modelo de datos debe ser validado por el Genealogista antes de su implementación en el portal.
