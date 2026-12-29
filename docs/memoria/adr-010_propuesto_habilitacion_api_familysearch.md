---
tipo: propuesta
estado: vigente
fecha: 2026-12-26
tema: Borrador de ADR-010: API FamilySearch acotada
resumen: Borrador (estado propuesto) del ADR que habilitaria la API oficial de FamilySearch solo para el User Tree privado, con C1-C10 mapeadas, 13 artefactos y 8 pasos. No es decision tomada.
---

# Borrador de `[ADR]` ADR-010 · Habilitación acotada de la API oficial de FamilySearch

> **Estado del ADR: `propuesto` — NO vigente.** Esto **no** es una decisión tomada: es el texto que
> Jeremy aprueba o rechaza. Mientras no diga «sí», manda la prohibición literal vigente (G1,
> `.clinerules` §3, ontología §4, preferencias §5) y **nada de este documento se ejecuta**.
> La ficha YAML de arriba dice `estado: vigente` porque, según `docs/CONVENCION_DOCUMENTOS.md` §1,
> ese campo describe **este documento** (está vigente como borrador), no la decisión.

- **Rol:** `arquitecto-ecosistema`. **Fecha:** 26-dic-2026 (America/Lima, UTC-5).
- **Origen:** `logs/encargo_arq_norma_candado.md` (Jeremy, vía despachador).
- **Insumos vinculantes:** alcance declarado por Jeremy (§3), `docs/investigacion/API_FAMILYSEARCH_EVALUACION.md`
  (expediente técnico) y `logs/dictamen_g1_consulta_genealogia.md` (dictamen del rol afectado, condiciones C1–C10).

## 0. Para qué sirve y cómo se usa

1. Jeremy lee §2, §3, §4 y §10 y contesta tres preguntas de sí/no.
2. Si dice **«sí»**: `arquitecto-ecosistema` copia §2 + §5 a `docs/memoria/decisiones.md` como
   `ADR-010` con `Estado: vigente`, sella la memoria (`memoria_check --check`) y arranca el paso 4.
3. Si dice **«no»**: este archivo pasa a `estado: historico` y G1 queda como está, literal.
4. Si dice **«todavía no»**: se queda como está y no se toca nada.

## 1. Contexto: qué manda hoy y qué está realmente bloqueado

### 1.1 La cadena normativa (siete formulaciones, nueve archivos)

| # | Artefacto | Línea | Qué dice hoy |
| :-- | :--- | :--- | :--- |
| 1 | `src/skills/consulta-genealogia/GUARDRAILS.md` | 12–14 | G1: «NUNCA accedas a `familysearch.org` mediante navegador automatizado, MCP, Playwright, Selenium, `curl`, `requests`, Python, VPN ni proxy». |
| 2 | `src/systems/genealogia/GUARDRAILS.md` | §1 | «No scrapear `familysearch.org`». |
| 3 | `shared/guardrails/GENEALOGIA.md` | 11 | «PROHIBICIÓN FAMILYSEARCH: No automatizar accesos». |
| 4 | `.clinerules` | 82 | «Web: Prohibido scraping de `familysearch.org` o sitios protegidos». |
| 5 | `docs/memoria/preferencias_globales.md` | 35 | «prohibido automatizar o hacer scraping en `familysearch.org` (sin bots, búsquedas automáticas ni VPN/proxy)». |
| 6 | `shared/ontologia_ecosistema.md` | 41 | «Restricciones: Prohibido scraping a familysearch.org». |
| 7 | `src/skills/arquitecto-ecosistema/SKILL.md` | 61 | «prohibido acceder o automatizar `familysearch.org`». (También en `admin-genealogia/SKILL.md:85` y `documentador/SKILL.md:31`.) |

### 1.2 Qué de eso es un candado: casi nada (medido en esta sesión)

- `src/systems/genealogia/guardrails_genealogia.py:17-20` compara **subcadenas**: `["gen.py",
  "gen_copia.py", "familysearch.org"]`. Y **no lo llama nadie**: buscar `validar_comando_o_script`
  en `src/**` y `scripts/**` devuelve solo la definición (L17) y su propia prueba
  (`test_guardrails_genealogia.py:13,17`). **Cero llamadas desde código de producción.**
- La barrera real de ejecución, `src/core/barrera_comandos.py`, tiene cinco reglas
  (`borrado_masivo`, `reescritura_historia`, `secretos`, `genealogia` y `frontera_roles`) y
  **ninguna de red**: solo ignora las URLs al resolver rutas (L251). Medido con
  `logs/prueba_candado_arq.py` sobre `barrera_comandos.evaluar()`:
  `curl https://www.familysearch.org/search/...` → `bloquear=False`;
  `python -c "import requests; requests.get('https://api.familysearch.org/...')"` → `bloquear=False`;
  `Invoke-WebRequest https://www.familysearch.org/service/...` → `bloquear=False`.
- Y si el candado de subcadena se conectara a la barrera, **rompería lo legítimo**: medido,
  `validar_comando_o_script("https://api.familysearch.org/platform/trees/current")` → **BLOQUEA**,
  mientras que `"GET /platform/tree/persons/XXXX-XXX (cliente OAuth)"` → **PERMITE** (sin el dominio
  en el texto). Es un interruptor, no un candado.

**Conclusión de contexto:** hoy la prohibición de FamilySearch es **norma** (una regla que decidimos
respetar y que ningún código impide incumplir), no **candado** (algo que el código impide aunque
alguien quiera). Esto es exactamente lo que `[ADR]` ADR-004 prohíbe dejar así para las reglas duras.
Enmendar la norma sin poner candado repetiría el mismo agujero con otro texto.

### 1.3 Por qué automatizar la web no es lo mismo que automatizar la API

La duda de Jeremy —«no se puede automatizar la página, pero la API sí está hecha para automatizar»—
tiene una respuesta técnica y una jurídica, y las dos apuntan en el mismo sentido.

| | **Web** (`www.familysearch.org`) | **API oficial** (`/platform/...`) |
| :--- | :--- | :--- |
| **Qué es** | Una aplicación para personas: HTML, sesión de navegador, visor de imágenes, *change history*. | Un **contrato REST documentado** (`docs/investigacion/API_FAMILYSEARCH_EVALUACION.md` §2 filas 5 y 5c: recursos Persons, Relationships, Source Descriptions, *search* con `f.treeId`), con HATEOAS. |
| **Quién lo autoriza** | Nadie: se conduce la sesión de una persona. | El propio dueño del sitio, **registrando una app** (`/innovate/apply`) y emitiendo un *Client ID*. |
| **Credencial** | Usuario y contraseña de Jeremy (nunca deben tocar código). | OAuth 2.0 *authorization code* + **PKCE**; el *Client ID* identifica a la **aplicación**, no a la persona (§2 fila 2b). |
| **Límites** | No hay: cualquier ritmo es abuso. | **Existen y vienen declarados**: cabeceras de *throttling* con la espera indicada; el SDK oficial reintenta solo (§2 fila 4). |
| **Rastro** | Peticiones indistinguibles de un humano; nada auditable por el sitio. | Peticiones atribuibles a una app registrada, con `request_id`; auditables por ambas partes. |
| **Qué cambia jurídicamente** | El ToU general: scraping y *bulk harvesting* prohibidos. | El ToU **de API**: uso no comercial, prohibición de recolección masiva, almacenamiento/caducidad, atribución y vivos (§3 del expediente, cláusulas 1–5). |
| **Qué cambia técnicamente** | Frágil: cambia el HTML y se rompe; hay captchas y bloqueos. | Estable: rutas versionadas, `Content-Type: application/x-gedcomx-v1+json`, conversores oficiales GEDCOM 5.5 ↔ GEDCOM X (§2 fila 6). |

**Lo que sigue sin saberse, y por eso el ADR va condicionado:** el texto del ToU y las cifras de cuota
**no están leídos** (§2 filas 3 y 4, §4). El expediente dice literalmente que «la API existe y es apta
técnicamente; la legalidad y los números siguen abiertos y dependen de que Jeremy entre al portal».
Por eso la decisión de §2 no puede ser «usamos la API», sino «la usamos **si y solo si** el ToU dice
que se puede, con estos topes y este candado» — y el semáforo del expediente §7 marca las cláusulas
**1 (uso personal/no comercial)** y **3 (almacenamiento y caducidad)** como **imprescindibles** antes
de empezar.

## 2. Decisión propuesta (texto literal que Jeremy aprueba o rechaza)

> **ADR-010 — Habilitación acotada de la API oficial de FamilySearch.**
> Se permite al ecosistema **consultar** la API oficial de FamilySearch (`/platform/...`) **exclusivamente
> sobre el *User Tree* privado** de la cuenta de Jeremy, mediante **un único cliente** con OAuth 2.0 +
> PKCE, con **consulta puntual por `pid` o búsqueda acotada**, **solo para ancestros fallecidos**, para
> **uso personal/familiar sin fin comercial**, con **atribución familiar privada**, con los **topes duros**
> de C6 y con la **evidencia mínima por dato** de C10.
> Todo lo demás —web, buscador, visor de imágenes, `Records`, árbol mundial compartido, recolección
> masiva, datos de personas vivas, navegador automatizado/MCP, credenciales de Jeremy en texto plano e
> ingesta automática al árbol— **sigue prohibido con las mismas palabras que hoy**, y se hace cumplir con
> un **candado por endpoint** (fail-closed), no con una subcadena de texto.
> La habilitación queda **condicionada** a que Jeremy lea y cite el ToU (C2) y a que una app
> personal/familiar sea aprobada y el *User Tree* esté disponible para ella (C3).

## 3. Alcance declarado por Jeremy (insumo vinculante, sin interpretación)

1. **Uso personal/familiar, sin fin comercial.**
2. **Solo lo necesario**: nada de recolección masiva.
3. **Atribución familiar privada.**
4. **Solo ancestros, NO vivos.**
5. **Condicionado** a que él lea el ToU, que hoy no ha leído (está en el portal).

Si el ToU contradice cualquiera de estos cinco puntos, **el ADR no se ejecuta** y G1 queda como está.

## 4. Lo que este ADR **no** habilita (nunca, ni con API)

1. Pedir o parsear páginas web, el buscador (`/search/record`) o el *change history* por web.
2. Navegador automatizado: Playwright, Selenium, Puppeteer, MCP de navegador, extensiones, sesión de Jeremy.
3. `curl`, `requests` sueltos, notebooks o scripts ad-hoc: si no está en el cliente único, no existe.
4. Sincronizar el árbol, paginar sin tope, «bajar todo para ver qué hay».
5. VPN, proxy, Tor, rotación de IP, cambio de User-Agent o paralelismo para burlar el *throttling*.
6. `Records` e **imágenes**: el visor queda fuera y G5 (imagen completa leída por Jeremy) no se relaja.
7. Árbol mundial compartido y datos de terceros (solo lectura del *User Tree* propio).
8. Datos de personas vivas: no se importan; si ya están en el árbol, no se enriquecen por API.
9. Credenciales de Jeremy en texto plano, en código, en logs o en el GEDCOM.
10. Ingesta automática al árbol: HITL + respaldo en `Antiguo\` sigue siendo obligatorio (G3).
11. Que cualquier rol distinto de `consulta-genealogia` (consulta) y `admin-genealogia` (escritura)
    toque el cliente o las credenciales.

## 5. Condiciones C1–C10 del dictamen, mapeadas a algo concreto

Fuente: `logs/dictamen_g1_consulta_genealogia.md` §5. Ninguna se «interpreta»: cada una se ata a un
artefacto y a un paso.

| # | Condición (resumen) | Cómo la cumple este ADR | Artefacto(s) §6 | Paso §7 | Estado hoy |
| :-- | :--- | :--- | :--- | :--- | :--- |
| **C1** | `[ADR]` de Jeremy primero | Este documento. Sin su «sí» no hay enmienda ni código. | 8 | 2 | **Bloqueante**: pendiente de Jeremy |
| **C2** | ToU leído y citado antes de tocar nada | §1.3 y §3: cláusulas 1–5 del expediente; 1 y 3 son imprescindibles. Sin ToU leído: consulta en borrador, **cero** importación al árbol. | 9 + expediente | 1 | **Pendiente**: solo Jeremy |
| **C3** | App aprobada y *User Tree* confirmado | Si `/innovate/apply` no aprueba una app personal/familiar, o el *User Tree* no está disponible, **G1 no se enmienda**. | — | 3 | **Pendiente**: solo Jeremy |
| **C4** | Alcance inicial mínimo (solo árbol) | §4 puntos 6 y 7; la política de endpoints solo lista recursos de árbol. Ampliar exige **otro** ADR. | 12 | 4 | Propuesto |
| **C5** | Cliente único OAuth+PKCE, tokens como secreto | Un solo módulo importa HTTP (con prueba de arquitectura que lo vigila); credencial por propósito, fuera del repo; tokens fuera de logs, bitácora y árbol. | 13 + `src/core/config_llaves.json` | 6 | Propuesto |
| **C6** | Límites duros en el cliente | Topes de `docs/bitacora_cline/45_eventos_arbol_candado_api.md` §B.3: 10 peticiones/consulta, 100/h y 300/d, ≤5 páginas, `offset` ≤100, **0 paralelismo**, timeout 15 s, 2 reintentos solo `GET`, `Retry-After` obedecido, aborto y bloqueo de 15 min. | 13 | 6 | Propuesto |
| **C7** | G1 enmendado debe seguir prohibiendo los 10 puntos de §2 | Los 11 puntos de §4 se copian literalmente al G1 nuevo (el dictamen enumera 10; aquí separo «credenciales» de «aislamiento entre roles»). Una enmienda que solo diga «se permite la API» es inaceptable. | 1, 2 | 5 | Propuesto |
| **C8** | Dueño del `GUARDRAILS.md` antes de enmendarlo | **Ya cumplido** (no requiere trabajo): `src/core/config_roles_modelos.json:74` declara `src/skills/*/GUARDRAILS.md` en el `escribe_en` de `arquitecto-ecosistema`, el sello del SSOT está vigente con esa procedencia y `src/core/test_fronteras_roles.py:123` lo fija como prueba. | 1 | n/a | **Cerrado** |
| **C9** | Coherencia documental en el mismo acto | Se enmiendan juntos: G1 (2 archivos), `shared/guardrails/GENEALOGIA.md`, `.clinerules`, preferencias §5, ontología §4, mi propio SKILL y la ficha del radar. Si no, quedan dos normas contradictorias y gana la más estricta. | 1–7 y 9 | 5 | Propuesto |
| **C10** | Evidencia mínima por dato (10 campos, 5 bloqueantes) | Campos 1, 2, 4, 5 y 6 (`fuente_tipo`, `pid`/`treeId`, `fecha_consulta` con hora UTC-5, `autor_consulta`, `resultado_literal`) son **bloqueantes**: sin ellos el dato no entra. La bitácora vive en `logs/`; al árbol solo va el hecho + `_FSID` + la referencia `@Sxx@` nueva. | 1, 8 | 7 | Propuesto |

**Dependencia que este ADR resuelve y no puede dejar abierta (la señaló el dictamen §5):** hoy el único
«candado» de texto bloquea por subcadena y bloquearía la llamada legítima. La decisión
**lista de permitidos por endpoint** (en vez de bloqueo por dominio) se toma **aquí** y se implementa en
el paso 4, **antes** de enmendar (paso 5), no después.

## 6. Los 13 artefactos que habría que tocar, con su rol dueño

Verificado con `python -m src.core.fronteras_roles --rol <rol> --ruta <ruta>` (la matriz se genera del
SSOT y se publica en `shared/REGISTRO_ROLES.md` § «Fronteras de escritura»).

| # | Artefacto | Qué cambia | Rol dueño | ¿En su `escribe_en`? |
| :-- | :--- | :--- | :--- | :--- |
| 1 | `src/skills/consulta-genealogia/GUARDRAILS.md` | G1 reescrito: permite API acotada; copia literal de los 11 puntos de §4 (C7). | `arquitecto-ecosistema` | Sí (C8 cerrado) |
| 2 | `src/systems/genealogia/GUARDRAILS.md` | Espejo de G1: de «no scrapear» a «web prohibida / API acotada permitida». | **Sin dueño hoy** → propuesto `arquitecto-ecosistema` | **No**: ningún rol lo cubre (`propietarios(...)` = `[]`); a `programador` no se le bloquea porque no hay dueño, no porque sea suyo |
| 3 | `shared/guardrails/GENEALOGIA.md` §1 | «No automatizar accesos» → texto acotado idéntico al de G1. | `documentador` | Sí |
| 4 | `.clinerules` §3 (L82) | Precisar: web/imágenes prohibidas; API oficial acotada, permitida. | `arquitecto-ecosistema` | Sí |
| 5 | `docs/memoria/preferencias_globales.md` §5 (L35) | «prohibido automatizar» → prohibido automatizar **la web**; API acotada con C1–C10. | `arquitecto-ecosistema` | Sí |
| 6 | `shared/ontologia_ecosistema.md` §4 (L41) | «Prohibido scraping» → «prohibido scraping; API oficial solo *User Tree* y con candado». | `arquitecto-ecosistema` | Sí |
| 7 | `src/skills/arquitecto-ecosistema/SKILL.md` (L61) | Mi propio contrato: «prohibido acceder o automatizar» → misma precisión. Si no lo cambio, yo mismo quedo obligado a lo viejo. | `arquitecto-ecosistema` | Sí |
| 8 | `docs/memoria/decisiones.md` | `ADR-010` con `Estado: vigente` (hoy: entrada `propuesto`). | `arquitecto-ecosistema` | Sí |
| 9 | `shared/RADAR_TECNOLOGICO.md` (L25) | Ficha FS: de «En Evaluación» al estado que resulte del ToU. | `control-costos` (también cubren `documentador` e `investigador-ia`) | Sí |
| 10 | `src/systems/genealogia/guardrails_genealogia.py` (L17-20) | Quitar el bloqueo por subcadena de dominio; dejar `gen.py`/`gen_copia.py`; el candado de red pasa al cliente. | `programador` | Sí |
| 11 | `src/systems/genealogia/test_guardrails_genealogia.py` (L16-18) | `test_bloqueo_fs` deja de probar la subcadena; pasa a probar que el dominio **sí** se permite por el cliente y **no** por la barrera. | `programador` | Sí |
| 12 | `src/systems/genealogia/politica_endpoints.py` + `endpoints_permitidos.json` (nuevos) | Lista de permitidos `(método, host, ruta)` congelada y revisada en el diff; `verificar()` lanza antes de la petición; igualdad exacta de host, sin `endswith`. | `programador` | Sí |
| 13 | `src/systems/genealogia/cliente_familysearch.py` (nuevo) | El único módulo que importa HTTP: OAuth 2.0 + PKCE, transporte inyectable, topes de C6, `--dry-run` por defecto, logs sin secretos. | `programador` | Sí |

**Tres huecos de dueño que este ADR destapa** (no los arreglo aquí: tocar el SSOT exige sellarlo, y este
encargo prohíbe sellar):

1. `src/systems/genealogia/GUARDRAILS.md` — ningún rol lo cubre (§6 fila 2).
2. `src/skills/consulta-genealogia/ONTOLOGIA.md` y `OPERACIONES.md` — ningún rol los cubre
   (`propietarios(...)` = `[]`), y hay que alinearlos con `_FSID`, la fuente `@Sxx@` nueva y la
   evidencia de C10.
3. `src/systems/**` está en el `no_escribe_en` de `arquitecto-ecosistema`, así que la norma espejo de
   G1 no puede quedar en mis manos sin un cambio de matriz.

Propuesta para el paso 5 (requiere OK de Jeremy + despacho autorizado con `candado_ssot --sellar`):
declarar `src/systems/**/*.md` en el `escribe_en` de `arquitecto-ecosistema` y
`src/skills/*/{ONTOLOGIA,OPERACIONES}.md` en el `escribe_en` de `documentador`.

**Artefactos que también cambian pero no son norma ni candado** (no cuentan en los 13):
`src/core/config_llaves.json` (propósito de credencial, `arquitecto-ecosistema`),
`src/skills/consulta-genealogia/{ONTOLOGIA,OPERACIONES}.md` (`documentador`, tras el cambio de matriz),
`docs/investigacion/API_FAMILYSEARCH_EVALUACION.md` (`investigador-ia`, al citar el ToU) y
`shared/RUNBOOK_LLAVES_POR_PROPOSITO.md` (`documentador`, para el nuevo propósito).

## 7. Los 8 pasos, en orden (cada uno con dueño y salida)

| Paso | Quién | Qué hace | Salida verificable | ¿Se puede hacer hoy? |
| :-- | :--- | :--- | :--- | :--- |
| **1** | **Jeremy** | Leer el ToU y la política de API; citar las cláusulas 1–5 del expediente §7. Las 1 y 3 son imprescindibles. | Las 3 respuestas del portal escritas en `docs/investigacion/` | **No depende de nadie más** |
| **2** | **Jeremy** | Decidir: sí / no / todavía no sobre §2. | `ADR-010` vigente, o este archivo a `historico` | Bloqueado por el paso 1 |
| **3** | **Jeremy** | Comprobar C3: ¿aprueban la app personal/familiar? ¿el *User Tree* está disponible? | Nota del portal | Bloqueado por el paso 1 |
| **4** | `programador` | Artefactos 10, 11 y 12: política de endpoints + lista congelada + pruebas sin red; reducir `validar_comando_o_script`. **No hace red ni usa credenciales.** | `pytest` en verde sin red | **Sí**, incluso antes del ADR |
| **5** | `arquitecto-ecosistema` | Artefactos 1–9 en **un solo acto** (C7 + C9), incluido mi propio SKILL y el cambio de dueños si Jeremy lo aprueba. | `memoria_check --check`, `fronteras_roles --check`, `candado_ssot --check` | Solo tras el paso 2 |
| **6** | `programador` + `arquitecto-ecosistema` | Artefacto 13 (cliente único) con topes de C6, más el propósito de credencial en `src/core/config_llaves.json`. Pruebas con transporte falso: cero sockets. | `pytest` y `audit_secrets` en verde | Tras el paso 5 |
| **7** | `consulta-genealogia` (consulta) / `admin-genealogia` (escritura) | Primera consulta real: `--dry-run`, luego **un** `pid` del *User Tree*, con la evidencia de 10 campos (5 bloqueantes) en `logs/`. Nada entra al árbol. | Bitácora con `pid`, endpoint, fecha UTC-5, autor, resultado literal y `throttle` | Tras el paso 6 |
| **8** | `despachador` | Cierre: `pytest`, `ruff`, `audit_secrets`, `memoria_check --check`, `candado_ssot --check`, `gen_indice_docs --check`; radar y expediente al día. Solo aquí se puede **proponer** la primera importación al árbol, con HITL y respaldo en `Antiguo\`. | Compuerta completa en verde | Tras el paso 7 |

**Regla de parada:** si el paso 1 o el 3 fallan, se para en el 3. G1 no se enmienda, el paso 4 queda como
utilidad interna sin red y no se escribe ni una línea del cliente.

## 8. Pregunta 2 — `conversor_ged_json.py`: qué política de código muerto aplica

**Dictamen: es higiene, no arquitectura.** Y se **retira**, no se arregla.

**Qué es, con evidencia de esta sesión:** un parser que no reconoce individuos
(`linea.strip().split(" ", 2)` sobre `0 @I002@ INDI` da `['0','@I002@','INDI']`, así que lee
`tag = '@I002@'` y `if tag == "INDI"` nunca se cumple), que nunca llena `datos["familias"]`, que escribe
en `Reciclaje_Ecosistema/.../sys2_genealogia_web_prototipo/app/data/db.json` (ruta que no existe en este
repo) y que **no tiene llamadores**: buscar `conversor_ged_json|parsear_gedcom` en `src/**` y `scripts/**`
devuelve solo la definición (L14) y su uso interno (L41).

**Política propuesta (3 reglas, para todo el repo):**

- **R1. Código sin llamadores y sin efecto verificable se retira, no se arregla.** Dos exportadores son
  dos verdades: el exportador que conserva los 7 tipos de evento es `exportar_arbol_web.py` (workspace de
  genealogía), y lo que falta ahí son **pruebas y contrato**, no otro conversor.
- **R2. El retiro va en un commit dedicado**, con su prueba de caracterización fuera, nunca mezclado con
  un cambio funcional.
- **R3. Mientras no se retire, se marca `DEPRECATED`** con docstring y `main()` que aborta (ya redactado
  en `docs/bitacora_cline/45_eventos_arbol_candado_api.md` §A.2): reversible y sin borrar nada.

**Quién autoriza el retiro:** el archivo es de `programador` (`src/**/*.py`), así que lo retira él; el
**cambio de estructura** (que un archivo desaparezca del árbol) lo apruebo yo, que soy dueño de la
organización del repositorio; y el **commit** lo cierra el `despachador` con OK de Jeremy. Yo no lo borro:
`src/systems/**` está en mi `no_escribe_en`.

**¿Bitácora y memoria?** Sí, las dos, por motivos distintos: bitácora en `docs/bitacora_cline/**` como
evidencia de qué se retiró y por qué; y memoria como `[RECHAZADA] REC-008 · Arreglar
conversor_ged_json.py`, para que el próximo agente no lo «arregle» por buena fe. Ese texto se escribe
**al ejecutar el retiro**, no antes: hoy no hay retiro que registrar.

**¿Afecta a la arquitectura de eventos?** **No.** Los eventos están en el `.ged`
(BIRT/CHR/DEAT/BURI/OCCU/RESI/MARR) y el exportador que los conserva vive fuera de este repo. Lo que sí
es arquitectura de eventos —y sigue pendiente— es el contrato de pruebas y el modelo de fecha difusa
(`docs/bitacora_cline/45_eventos_arbol_candado_api.md` §A.3 y §A.4), que no dependen de este archivo.

## 9. Evidencia de esta sesión (todo ejecutado, sin red y sin abrir secretos)

| Comprobación | Comando | Resultado |
| :--- | :--- | :--- |
| Fronteras de la matriz | `python -m src.core.fronteras_roles --check` | `Matriz de fronteras OK (8 roles)`, rc 0 |
| Mi frontera sobre este archivo | `... --rol arquitecto-ecosistema --ruta docs/memoria/adr-010_...md` | `bloqueado: false`, rc 0 |
| Memoria | `python -m src.core.memoria_check --check` | `Memoria OK (INDICE.md=62/150, AGENTS.md=39/120)`, rc 0 |
| Sello del SSOT | `python -m src.core.candado_ssot --check` | `ok: true`, `coincide con el sello autorizado`, rc 0 |
| ¿La barrera bloquea FamilySearch? | `python logs/prueba_candado_arq.py` | 3 casos (`curl`, `requests`, `Invoke-WebRequest`) → `bloquear=False` |
| ¿El candado de texto sirve? | ídem | Bloquea `https://api.familysearch.org/platform/trees/current`; permite `GET /platform/tree/persons/...` |
| ¿El parser legado lee algo? | ídem | `tag leido = '@I002@'` (nunca `INDI`) |
| Huecos de dueño | `fronteras_roles.propietarios(...)` | `[]` para `src/systems/genealogia/GUARDRAILS.md`, `ONTOLOGIA.md` y `OPERACIONES.md` |

## 10. Lo que Jeremy decide (y lo que no)

1. **¿Autorizas la consulta al *User Tree* por la API oficial, con las condiciones C1–C10?** (sí / no / todavía no)
2. **Si es sí: ¿arranco el paso 4 ya** (política de endpoints y pruebas, que no usan red ni credenciales)
   **o esperas a tener el ToU leído?**
3. **¿Autorizas retirar `conversor_ged_json.py`** como trabajo aparte, en commit dedicado?

**Lo que NO se decide aquí:** `Records`, imágenes, árbol mundial y cualquier ampliación de alcance. Eso
exige otro `[ADR]` (C4). Y si el ToU dice que no se puede almacenar, este ADR no habilita ni una línea de
importación al árbol: la consulta se queda en borrador dentro de `logs/`.





