---
tipo: bitacora
estado: vigente
fecha: 2026-12-29
tema: Analisis completo y durable de 0xBreadguy/found
resumen: Analisis verificable del repo 0xBreadguy/found (MIT, Bun/TS/Svelte/MoonBit), contraste con el veredicto del 26-dic-2026 y patrones portables a Python.
---

# Análisis completo y durable de `0xBreadguy/found`

- **Fecha de corte:** 2026-12-29 (Lima, UTC-5)
- **Encargo:** Análisis completo y durable de la aplicación `found` (`https://github.com/0xBreadguy/found`).
- **Dueño:** `programador` (Nivel 1, autónomo).
- **Rama:** `YOSI`.
- **Motivo:** El análisis previo (`FOUND-ANALISIS`, 26-dic-2026) se cerró dejando su evidencia en `logs/` (gitignored y purgado). Este documento persiste el análisis de forma permanente en el repositorio.

---

## 1. Resumen ejecutivo y veredicto

**Se CONFIRMA el veredicto previo del 26-dic-2026** (`docs/archivo_despachos.md:237`):

> **Adoptar solo el patrón (portando a Python); rechazar la toolchain Bun/MoonBit y no adoptar `0xBreadguy/found` como dependencia ni runtime.**

La verificación externa realizada el 29-dic-2026 sobre `github.com/0xBreadguy/found` confirma la arquitectura modular y la valiosa disciplina de verificación/privacidad por construcción (`@found/core` sin dependencias de runtime ni I/O, proyección por lista blanca, escáner de canarios sobre el artefacto compilado, verificación diferencial), al mismo tiempo que confirma que adoptar el repositorio directamente obligaría a incorporar una toolchain ajena al ecosistema (Bun, Svelte, MapLibre, Wrangler/Cloudflare Pages y MoonBit).

---

## 2. Alcance y trazabilidad de fuentes

La consulta externa se realizó en **modo solo lectura** mediante búsqueda web indexada de GitHub (sin clonar el repo dentro del workspace ni dejar artefactos temporales).

- **Verificado directamente en origen (`github.com/0xBreadguy/found` y `raw.githubusercontent.com/0xBreadguy/found/master/...`, verificado 2026-12-29 por lectura directa del repo):**
  - `LICENSE` (MIT, `Copyright (c) 2026 0xBreadguy`).
  - `package.json` raíz (`version: 0.2.0`, `workspaces: ["packages/*", "apps/*"]`, scripts `bun`/`moon`/`wrangler`).
  - Métricas de GitHub: 133 stars, 13 forks, 1 watcher, 46 commits, 2 issues abiertos, rama por defecto `master`, topics declarados.
  - `README.md` y `AGENTS.md` (requisitos de runtime, comandos obligatorios e invariantes de privacidad).
  - Estructura del monorepo y rol de cada paquete (`packages/core`, `packages/cli`, `packages/verify`, `packages/oracle-moonbit`, `apps/web`).
  - `packages/core/src/privacy.ts` (enum `LivingReason`, `livingSolver`, `computeContentHash`, `verifyReviewedText`, proyección al bundle publicado).
- **Sin verificar en origen:**
  - Contenido línea a línea de `packages/core/src/gedcom.ts` y `apps/web/package.json`.
- **Referencias locales citables:**
  - `BACKLOG.md:60` (`FOUND-ANALISIS`), `BACKLOG.md:70` (`FOUND-OBTENIBLE`), `BACKLOG.md:76` (`CERTEZA-EN-PROSA`), `BACKLOG.md:86` (`ADR-012-CONTRATO`).
  - `docs/archivo_despachos.md:237` (veredicto del 26-dic-2026 de `arquitecto-ecosistema`).

---

## 3. Licencia y obligaciones

- **Licencia:** **MIT License** (`Copyright (c) 2026 0xBreadguy`), verificada en el `LICENSE` del repositorio raíz y en `package.json` (`"license": "MIT"`).
- **Obligaciones:**
  - Se permite uso, copia, modificación, fusión, publicación, distribución, sublicencia y venta.
  - Si se reutiliza o adapta código literal, se debe conservar el aviso de copyright y el texto de la licencia MIT.
  - Si únicamente se **portan patrones/ideas arquitectónicas** a Python (reimplementación limpia), no existe copyleft ni obligación viral sobre el repositorio destino.
- **Cláusula de garantía:** provisto *AS IS*, sin garantías.

---

## 4. Tamaño y madurez

*Verificado 2026-12-29 por lectura directa del repo:*

- **Versión declarada en `package.json`:** `0.2.0`.
- **Rama por defecto:** `master`.
- **Licencia:** MIT (`Copyright (c) 2026 0xBreadguy`).
- **Métricas de repositorio:** **133 stars**, **13 forks**, **1 watcher**, **46 commits**, **2 issues abiertos**.
- **Topics declarados:** `bun`, `cloudflare-pages`, `family-history`, `family-tree`, `formal-verification`, `gedcom`, `genealogy`, `local-first`, `maplibre`, `moonbit`, `offline-first`, `privacy`, `self-hosted`, `svelte`.
- **Evaluación de madurez:** versión `0.2.0`, año 2026, 46 commits y monorepo con 5 unidades (`core`, `cli`, `verify`, `oracle-moonbit`, `web`). Indica una arquitectura bien pensada pero de **muy corta trayectoria pública**; alto riesgo de cambios incompatibles si se adoptara como dependencia.

---

## 5. Stack y toolchain (y por qué pesa)

El `package.json` raíz y el `README.md` (verificado 2026-12-29 por lectura directa del repo) definen un monorepo gestionado con **Bun**:

- **Requisitos de runtime:** **Bun 1.3+** y **MoonBit** (MoonBit solo es necesario para `verify:moon`, `verify:oracle` y `verify:all`).
- **Lenguaje principal:** TypeScript (módulos ESM, `"type": "module"`).
- **Oráculo diferencial:** **MoonBit** (`cd packages/oracle-moonbit && moon test`).
- **Frontend / visualización:** **Svelte** / SvelteKit (`apps/web`) + **MapLibre**.
- **Despliegue:** **Cloudflare Pages** mediante `wrangler pages dev` / `wrangler pages deploy`.
- **Comandos de verificación obligatorios antes de commitear:**
  - `bun install --frozen-lockfile`
  - `bun run verify:all`
  - `bun run build`
  - `bun run packages/verify/src/canary-scan.ts --dist=apps/web/build`

**Por qué esto pesa en nuestro ecosistema:**
1. Nuestro ecosistema es **100% Python** (`.venv`, `pytest`, `ruff`, CI en `.github/workflows/ci.yml`).
2. Introducir Bun, Node/Svelte y especialmente **MoonBit** agrega runtimes residentes, superficies de mantenimiento, costes de onboarding y nuevos vectores de falla en Windows.
3. Las reglas del encargo y la doctrina de gobernanza prohíben añadir dependencias o runtimes nuevos sin justificación de negocio.

---

## 6. Arquitectura y módulos

Estructura verificada del monorepo:

| Paquete | Responsabilidad | Detalles clave |
| :--- | :--- | :--- |
| `packages/core` (`@found/core`) | Núcleo puro de dominio | **Cero dependencias de runtime** y cero globales de I/O de Node/DOM (`lib: ["ES2023"]`, `types: []`). Incluye `SCHEMA_VERSION` + `SchemaDowngradeError`, `privacy.ts`, `pii.ts`, `gedcom.ts`, `dates.ts`, `audit.ts`, `places.ts`, `demo-dataset.ts` (verificado 2026-12-29 por lectura directa del repo). |
| `packages/cli` (`@found/cli`) | Interfaz de línea de comandos | Cero dependencias npm; usa built-ins de Node y `@found/core`. Comandos: `import-gedcom`, `import-genealogy`, `audit`, `review-deceased`, `export --mode=public-strict`, `intake pull`, `demo`, `seal-csp`. |
| `packages/verify` (`@found/verify`) | Suite de verificación y compuertas | Ejecuta `src/run-all.ts`: verificador de ciclo de publicación (*Spock*), verificación diferencial N-versión con MoonBit y escáner de canarios sobre el sitio compilado (`canary-scan.ts`). |
| `packages/oracle-moonbit` | Oráculo diferencial en clean-room | Implementación en MoonBit de los núcleos de estado vivo (`src/living.mbt`) y cronología (`src/chronology.mbt`), sin compartir código con `@found/core`. |
| `apps/web` (`@found/web`) | Visor web estático | Frontend en SvelteKit/TypeScript con CSP estricta (*Content Security Policy*) y visualización de bundles familiares publicados (MapLibre). |

---

## 7. Modelo de datos, entrada/salida, exportación y visualización

*Verificado 2026-12-29 por lectura directa del repo:*

- **Propuesta de producto (citas textuales del `README.md`):**
  - *"Publish your family's history without publishing your family."*
  - *"It runs in your browser with no upload, or on your own Cloudflare Pages site behind a family passcode."*
- **Entrada:** archivos **GEDCOM 5.5.1 o 7.0** (`import-gedcom`) y snapshots genealógicos (`import-genealogy`), además de ingestión (`intake pull`).
- **Modelo interno:** esquema versionado (`SCHEMA_VERSION` + `SchemaDowngradeError`) con fechas difusas y resolución de lugares, aislado en `@found/core` sin I/O (`privacy.ts`, `pii.ts`, `gedcom.ts`, `dates.ts`, `audit.ts`, `places.ts`, `demo-dataset.ts`).
- **Salida / Exportación:** bundle estático proyectado mediante lista blanca para publicación web (`export --mode=public-strict`). El bundle publicado incluye `people, relationships, events, sources, places, media, stories, mysteries, corridors, stats` con `stats.livingRedactedCount`. Los scripts de despliegue distinguen entre publicación pública estándar (`pages:deploy`) y publicación de bundle familiar (`pages:deploy:family`, con flag `--allow-family-bundle`).
- **Visualización:** aplicación web estática (`apps/web`) con SvelteKit y MapLibre, protegida por CSP estricta en `apps/web/static/_headers` (`default-src 'self'`, `connect-src 'self'`) con `seal-csp` fijando hashes y escáner canario sobre el build.

---

## 8. Modelo de privacidad y lista blanca

*Verificado 2026-12-29 por lectura directa del repo (`AGENTS.md`, `packages/core/src/privacy.ts`, `apps/web/static/_headers`):*

- **Invariantes declarados en `AGENTS.md` (citas literales):**
  - *"Never weaken the 110-year living-person presumption, biological child-year inference, `RESN` GEDCOM privacy handling, `ReviewedText` content-hash verification, or PII fail-closed checks."*
  - *"Construct public output strictly through `projectToPublicBundle()`."*
  - CSP estricta en `apps/web/static/_headers` (`default-src 'self'`, `connect-src 'self'`) con `seal-csp` fijando hashes; canario sobre el artefacto compilado (`packages/verify/src/canary-scan.ts --dist=apps/web/build`).
- **Kernel de privacidad en `packages/core/src/privacy.ts`:**
  - Enum `LivingReason`: `marked_living | restricted | marked_deceased | death_recorded | age_over_limit | birth_within_limit | birth_unknown | conflicting_dates | parent_cycle`.
  - Función `livingSolver(archive, referenceYear, maxAge)`: resuelve de hojas hacia arriba con el hijo conocido más joven y usa *"the same 12-year biological minimum as the chronology audit"*.
  - `computeContentHash`: FNV-1a de 64 bits sobre UTF-8 (*"Detects edits, not proof of reviewer identity"*).
  - `verifyReviewedText`: exige `reviewedBy` no vacío, `reviewedAt` válido y hash coincidente.
  - La proyección **rechaza la exportación** si un identificador contiene un nombre protegido (*"Unsafe identifier in public data"*).
  - El bundle publicado incluye `people, relationships, events, sources, places, media, stories, mysteries, corridors, stats` con `stats.livingRedactedCount`.
- **Corrección sobre notas (`stories` / `mysteries`):** `found` **no descarta todas las notas**. Publica `stories` y `mysteries` como `ReviewedText` (texto + revisor + fecha + hash + estado `reviewed|publishable|published`) con verificación de hash. Lo que descarta es **PII y datos de personas vivas**. Para nuestro ecosistema, esto importa porque la idea aprovechable **no es "borrar notas" sino "publicar solo texto revisado y verificable por hash"**.
- **Evaluación para nuestro dominio:** la *mecánica* (lista blanca estricta + canario sobre el artefacto final + revisión explícita de fallecidos + texto revisado verificable por hash) es excelente. La *política exacta* (110 años e inferencia biológica) no debe copiarse a ciegas; debe alinearse con la regla de negocio que defina Jeremy (ver `BACKLOG.md:74,80` y §12).

---

## 9. Dependencias y superficie de suministro

- **`@found/core`:** 0 dependencias de runtime (`dependencies: {}` verificado en la especificación de arquitectura del paquete). Superficie mínima.
- **`@found/cli`:** 0 dependencias npm (solo built-ins de Node + `@found/core`).
- **`@found/verify` y `packages/oracle-moonbit`:** introducen dependencia de toolchain **MoonBit** y **Bun**.
- **`apps/web`:** `apps/web/package.json` no fue indexado línea a línea (**sin verificar en origen**), pero por el stack declarado incluye Svelte/SvelteKit, MapLibre y `wrangler` para Cloudflare Pages, lo que amplía la superficie de suministro frontend.

---

## 10. Riesgos

| Categoría | Nivel | Descripción |
| :--- | :--- | :--- |
| **Legales** | Bajo | Licencia MIT permisiva; sin riesgo si se reimplementan patrones en Python. |
| **Mantenimiento** | Alto | Proyecto `0.2.0` muy reciente (2026); riesgo de churn de API o abandono. |
| **Seguridad** | Bajo–Medio | `@found/core` y `@found/cli` tienen 0 deps; el riesgo se concentra en la toolchain externa (Bun, MoonBit, frontend npm/Wrangler) si se adoptara el repo. |
| **Lock-in / Complejidad** | Alto | Adoptarlo ata la publicación a Bun + Svelte + MoonBit + Cloudflare Pages, rompiendo la homogeneidad Python del ecosistema. |

---

## 11. Patrones portables a Python (sin traer el runtime)

| # | Patrón | Beneficio | Coste (est.) | Riesgo | Archivos destino propuestos | Prueba que demuestra que funciona |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **1** | **Proyección pública por lista blanca estricta** (`extra="forbid"`, proyección campo a campo) | Alto | 3–4 h | Bajo | `src/systems/genealogia/` (nuevo módulo de contrato/exportación `arbol-web/1`) | Test `pytest` con campos extra / nota privada / persona oculta: verifica que ningún campo fuera de la lista blanca aparece en el JSON exportado. |
| **2** | **Escáner de canarios sobre el artefacto final** (no solo sobre el fuente) | Alto | 1.5–2 h | Bajo | `src/systems/genealogia/` + `tests/` | Test con registro ficticio marcado con un token canario único; verifica que el escáner falla (`rc != 0`) si el canario aparece en el bundle generado y pasa (`rc == 0`) cuando se filtra. |
| **3** | **Manifiesto determinista y trazable** (`ged_sha256`, `ged_md5`, conteos, `hash_revision` dentro del artefacto) | Medio–Alto | 2 h | Bajo | `src/systems/genealogia/` | Test que ejecuta dos exportaciones consecutivas sobre el mismo fixture ficticio y comprueba igualdad byte a byte y coincidencia de hashes. |
| **4** | **Separación `public` vs `family` bundle por flag explícito** | Medio | 1 h | Bajo | `src/systems/genealogia/` | Test que verifica que por defecto el modo público bloquea registros restringidos y solo se relaja con flag explícito. |
| **5** | **Núcleo puro sin I/O** (lógica de privacidad/fechas separada de lectura/escritura de archivos) | Medio | 2–3 h | Bajo | `src/systems/genealogia/` | Tests unitarios puros en `pytest` sobre dicts/dataclasses en memoria sin tocar disco. |

### Ranking beneficio / coste / riesgo
1. **Escáner de canarios sobre el artefacto final** (mayor retorno por hora, ~1.5–2 h, riesgo mínimo).
2. **Proyección pública por lista blanca estricta** (base del contrato `arbol-web/1`, elimina fugas accidentales).
3. **Manifiesto determinista con hashes** (trazabilidad y reproducibilidad).
4. **Separación `public` vs `family` por flag explícito**.
5. **Refactor a núcleo puro sin I/O** (conviene hacerlo incrementalmente junto con 1 y 2).

*(Nota: el total estimado de los patrones 1–4 coincide en orden de magnitud con las ~10 h ya estimadas en `BACKLOG.md:86` para `ADR-012-CONTRATO`, con cero runtimes nuevos.)*

---

## 12. Qué necesito de Jeremy (decisiones de negocio que bloquean construcción)

Antes de pasar a implementar cualquiera de los patrones en `src/systems/genealogia/`, se requiere decisión de Jeremy sobre:

1. **Aprobar el alcance de `ADR-012-CONTRATO` (`arbol-web/1`):** confirmar si se implementa el contrato completo (~10 h de `programador`) o primero un lote mínimo (canario + lista blanca).
2. **Regla oficial de privacidad para personas sin fecha (`PUBLICACION-106`):** definir la regla *fail-closed* para los casos sin `BIRT`/`CHR` y confirmar la redacción oficial de la regla de 100 años (`REGLA-100-ANIOS`).
3. **Política de notas en exportación pública:** confirmar si se descartan totalmente o si se admite un subconjunto explícitamente revisado y verificable por hash (análogamente al patrón `ReviewedText` de `found`).
4. **Alcance del modo `family` vs `public`:** confirmar si se necesita generar ambos tipos de bundle o únicamente el bundle público.

---

## 13. Contraste con el veredicto del 26-dic-2026

| Aspecto | Veredicto 26-dic-2026 (`docs/archivo_despachos.md:237`) | Evidencia nueva 29-dic-2026 | Estado |
| :--- | :--- | :--- | :--- |
| Adoptar solo el patrón (portando a Python) | Sí | `@found/core` es puro y sin deps; sus patrones (lista blanca, canario sobre dist, bundle modes) son triviales de portar a Python | **CONFIRMA** |
| Rechazar toolchain Bun/MoonBit | Sí | `package.json` raíz confirma dependencia dura de Bun, Svelte, Wrangler y MoonBit (`oracle-moonbit`) | **CONFIRMA** |
| No adoptar `0xBreadguy/found` como dep/runtime | Sí | Versión `0.2.0` (2026), stack ajeno a Python y superficie de toolchain externa innecesaria | **CONFIRMA** |
