---
tipo: referencia
estado: vigente
fecha: 2026-12-27
tema: Skill: gobierno del workspace de genealogia
resumen: Reglas de entrada unica, lectura barata, escritor unico, niveles 1/2, conteos vivos en INDICE.md, MAX_PATH y privacidad para workspaces de genealogia.
---

# Skill: Gobierno del Workspace de Genealogía

Skill genérico y reusable para operar cualquier workspace de genealogía alojado en
`$GENEALOGIA_DIR`, con scripts deterministas en `$GENEALOGIA_REPO_DIR`. Todos los ejemplos
son ficticios (`Ana Ejemplo`, `P01`, `I001`, `B-001`).

## 1. Puerta de entrada única
- La puerta de entrada única del workspace son `AGENTS.md` y `decisiones.md` dentro de
  `$GENEALOGIA_DIR`.
- Antes de proponer cambios, consultar datos o ejecutar scripts, resuelve `$GENEALOGIA_DIR`
  y `$GENEALOGIA_REPO_DIR`. Si alguna variable o archivo obligatorio falta, **detente y
  reporta**; nunca adivines rutas.

## 2. Orden de lectura barato (ahorro de tokens)
Sigue siempre este orden progresivo y detente en cuanto tengas suficiente evidencia:
1. `AGENTS.md` (reglas operativas y mapa del workspace).
2. `INDICE.md` (conteos vivos, estado general y mapa de archivos).
3. `INDICE_PERSONAS.txt` (solo uso interno para ubicar IDs como `I001` o `P01`).
4. `MANIFIESTO_FUENTES.json` **filtrado** por `P##` / `@S##@` (no cargues el archivo entero).
5. `decisiones.md` (criterios vigentes, rechazos y acuerdos previos).
6. `<arbol_maestro>.ged` **solo** si el índice y el manifiesto no bastan para responder.

## 3. Carpetas a ignorar
- Ignora `Antiguo/` y cualquier carpeta histórica o de respaldo al buscar datos vigentes,
  salvo que el encargo pida explícitamente comparar contra un respaldo histórico.

## 4. Escritor único y niveles de autonomía
- **Escritor único:** `admin-genealogia` es el **único** escritor del archivo maestro
  `<arbol_maestro>.ged`, de `BACKLOG_MAESTRO.csv`, de los derivados e índices y de los
  documentos de gobierno.
- **Lista maestra única:** `BACKLOG_MAESTRO.csv` es la única lista de tareas del workspace.
  Prohibido crear listas paralelas o vistas humanas derivadas (tipo `PENDIENTES_*.md`,
  notas sueltas o CSV duplicados).
- **Frontera del investigador:** `investigador-genealogia` trabaja en solo lectura sobre el
  árbol maestro y `BACKLOG_MAESTRO.csv`, y **solo escribe borradores** dentro de:
  - `Bitacora_y_Pendientes/<perfil>/`
  - `Por_confirmar/<perfil>/`
- **Niveles de autonomía:**
  - **Nivel 1 (autónomo):** datos derivados, CSV, índices y manifiestos generados por script
    determinista desde `$GENEALOGIA_REPO_DIR` (incluidos los bloques de conteos entre
    marcadores `<!-- conteos:auto:inicio -->` y `<!-- conteos:auto:fin -->`).
  - **Nivel 2 (aprobación explícita):** prosa y reglas de gobierno (`AGENTS.md`,
    `decisiones.md`), ediciones a `<arbol_maestro>.ged` (siempre vía script de parche),
    borrados y renombre de carpetas canónicas.

## 5. Conteos vivos
- Los conteos vivos (personas, familias, fuentes, registros con `RESN privacy`) viven
  **SOLO en `INDICE.md`** (autogenerado).
- Prohibido hardcodear conteos vivos o hashes MD5 en documentos de prosa.

## 6. Límite MAX_PATH (Windows)
- Ruta relativa a la raíz `$GENEALOGIA_DIR`: **<= 180 caracteres**.
- Ruta absoluta en Windows: **< 260 caracteres**.
- Si un archivo nuevo o renombrado supera el límite, propón un nombre más corto antes de
  escribirlo (Nivel 2 si afecta una carpeta canónica).

## 7. Privacidad, seguridad y bitácoras
- **`RESN privacy`:** obligatorio para toda persona viva.
- **`publicable: false` por defecto:** nada sale a publicación sin revisión explícita de
  privacidad.
- **Prohibido acceso automatizado a FamilySearch:** sin scraping, búsquedas automáticas,
  navegador headless ni uso de VPN/proxy para eludir restricciones.
- **Respaldos:** solo `<arbol_maestro>.ged` genera respaldo versionado en `Antiguo/`.
- **Bitácoras append-only:** nunca sobrescribas entradas previas; añade siempre nuevas
  entradas al final con fecha y referencia (p. ej. `B-001`, `I001`, `P01`).
