---
tipo: referencia
estado: vigente
fecha: 2026-12-26
tema: API oficial de FamilySearch - expediente tecnico
resumen: Hechos verificados de la FamilySearch Developer Platform (OAuth 2.0/PKCE, User Tree vs Records, throttling) y lo que solo Jeremy puede verificar en el portal; §8 = patrón de uso recomendado, automatizable y límites de cumplimiento (re-verificado 26-dic-2026: requestInterval sin valor por defecto, token no persistido por defecto, token sin usuario, refresco previsto pero no usado).
---

# API oficial de FamilySearch — expediente técnico

**VEREDICTO (1 línea):** sí existe una plataforma oficial de desarrolladores —«FamilySearch Developer
Platform» (`fs-platform-api`)— con OAuth 2.0 + PKCE, árbol privado por usuario (*User Tree*) y registro
por solicitud, pero **en esta sesión no se pudo verificar ni el texto de los Términos de Uso ni una sola
cifra de cuota**, porque ambos viven en `familysearch.org`, dominio que G1 y este encargo prohíben tocar
de forma automatizada. Traducción operativa: **la API existe y es apta técnicamente; la legalidad y los
números siguen abiertos y dependen de que Jeremy entre al portal.**

- **Rol:** `investigador-ia`. **Fecha:** 26-dic-2026 (America/Lima, UTC-5).
- **Alcance:** hechos externos. No toca gobernanza (eso es del `arquitecto-ecosistema`), ni código, ni el `.ged`.
- **Patrón de uso recomendado (respuesta operativa a «cómo usarla bien»):** §8. Es la sección que hay que
  leer para decidir; §1–§7 son el expediente de hechos.

## 1. Método y límites (leer antes de la tabla)

1. **Cero peticiones a `familysearch.org`** ni a ninguno de sus subdominios (`developers.`,
   `api.`, `apibeta.`, `ident.`, `www.`): G1 y el encargo prohíben navegador automatizado, `curl`,
   `requests`, MCP, VPN y proxy. La documentación primaria del producto está **justo ahí**, así que la
   verificación se hizo por **fuentes secundarias oficiales fuera del dominio**: la API pública de GitHub
   (organización `FamilySearch`) y ficheros `raw.githubusercontent.com` de esos repos oficiales.
2. **Consecuencia honesta:** todo lo marcado `verificado` se leyó en esta sesión y tiene URL. Todo lo
   marcado `a verificar` **no se leyó** y no debe usarse como base de una decisión legal.
3. **Límite del entorno:** `git` no está en el PATH de esta sesión, así que no pude comprobar la rama
   (`semana2`) ni regenerar `INDICE.md` con `python -m src.core.gen_indice_docs` (falla con
   `FileNotFoundError: git`). Esa compuerta queda pendiente para quien tenga git.
4. Ningún dato del árbol, ningún GEDCOM y ninguna credencial se tocaron.

## 2. Tabla de hallazgos

| # | Pregunta | Hecho | Fuente | Estado |
| :-- | :--- | :--- | :--- | :--- |
| 1 | ¿API oficial pública? Nombre y estado | Sí. Producto **«FamilySearch Developer Platform»** (repos hablan de `fs-platform-api`). Portal: `www.familysearch.org/innovate/developer-portal`; documentación: `developers.familysearch.org`; **registro por solicitud**: `www.familysearch.org/innovate/apply`. Existen **38 repos oficiales** en GitHub org `FamilySearch` (SDK JS/PHP/C#/Java, GEDCOM X, colección de ejemplos de Tree). | `raw.githubusercontent.com/FamilySearch/fs-tree-examples/master/README.md`; `api.github.com/orgs/FamilySearch/repos` | `verificado` |
| 1b | ¿Abierta, por solicitud o cerrada? | Hay **formulario de solicitud** y el SDK dice que las *app keys* «se obtienen registrando tu app en el developer's center». Si la aprobación es automática o manual, y si una app personal/familiar califica: **no verificado**. | `fs-js-lite/README.md`; `fs-tree-examples/README.md` | `a verificar` |
| 2 | Autenticación | **OAuth 2.0, flujo authorization code**: el SDK expone `oauthRedirectURL()` (login en `familysearch.org` con `appKey` + `redirectUri`) y `oauthToken(code, [verifier], cb)` para canjear el código. **PKCE soportado y recomendado** (`generateCodeVerifier()`, `generateCodeChallenge(verifier)`, SHA-256), explícitamente para clientes públicos. Hay **refresh token** (la estrategia Passport recibe `accessToken, refreshToken`). Entornos: `production`, `beta`, `integration`. | `fs-js-lite/README.md` §Authentication, §PKCE Support; `passport-familysearch/README.md` | `verificado` |
| 2b | Qué es una «App Key» | Credencial de la app registrada, enviada en el redirect OAuth; hoy el portal y la colección oficial la llaman **«Client ID» / «API key»** y se pega en el campo *Client ID* del cliente. No es un usuario ni una contraseña: identifica a la **aplicación**, no a la persona. | `fs-js-lite/README.md` (comentario de `appKey`); `fs-tree-examples/README.md` | `verificado` |
| 2c | Tokens de larga duración | No verificado. Solo consta que hay refresh token y que el SDK puede guardar el access token (`saveAccessToken`). Duración, revocación y si existe token de larga duración: **pendiente**. | `fs-js-lite/README.md` | `a verificar` |
| 3 | Términos de Uso / política de API | **No verificado**: el ToU y la política de API están en `familysearch.org`, prohibido en este encargo. Ver §3 para la lista exacta de cláusulas a leer y su impacto en el repo. | — | `a verificar` |
| 4 | Límites de tasa y cuotas | **Mecanismo verificado:** la plataforma responde con *throttling headers* que indican cuánto esperar; el SDK **reintenta solo** y expone `throttled` (bool) y `retries` (int). O sea: el límite existe, es por petición y viene con instrucción de espera. **Cifras** (por app / por usuario / por día u hora) y comportamiento exacto al exceder: **no verificadas**. | `fs-js-lite/README.md` §Throttling; `familysearch-javascript-sdk/README.md` («Throttle Handling») | `verificado` (mecanismo) / `a verificar` (cifras) |
| 5 | Tree vs Records/Search | La especificación REST oficial (`gedcomx-rs`) enumera los recursos: **Persons, Person, Person Search Results, Ancestry Results, Descendancy Results, Person Children/Parents/Spouses, Relationships, Source Descriptions, Collections, Place Descriptions, Place Search Results, Records, Record**. Endpoints concretos leídos: `POST /platform/tree/persons`, `GET\|POST /platform/trees/current`, `GET /platform/tree/search?q.givenName=&q.surname=&f.treeId=`, y plantilla de descubrimiento `https://sandbox.familysearch.org/platform/tree/persons/{pid}{?access_token}`. El cliente debe descubrir rutas por **HATEOAS (Discovery Resource)**, no hardcodearlas. | `raw.githubusercontent.com/FamilySearch/gedcomx-rs/master/specifications/rs-specification.md` (§4.1–4.23); `.bru` de `fs-tree-examples`; `jimmyz/familysearch-rb/README.md` | `verificado` |
| 5b | ¿Cuál es más restringido? | **No verificado.** Indicio estructural: `Records`/`Record` son *estados* de la misma API, pero el material público no aclara condiciones de acceso a registros históricos ni acuerdos de licencia de imágenes; eso es exactamente lo que hay que leer en el portal. | — | `a verificar` |
| 5c | **Hallazgo clave: «User Tree»** | La API distingue el **árbol global compartido** del **árbol del usuario** (privado): `POST /trees/current` fija el árbol de la sesión con un `treeId`, y las personas creadas llevan `personInfo.treeId`. La colección oficial demuestra el ciclo completo sobre ese árbol privado: crear grupo → añadir persona → relaciones → notas → fuentes → búsqueda en el user tree → *matches* → *change history* → borrar árbol. Para un árbol familiar privado, esto es **más ajustado que tocar el árbol mundial**. | `fs-tree-examples/User Tree Demo/` (carpetas 1–9, A, Final) y `(2-3) Set Current Tree to user tree.bru` (doc del endpoint) | `verificado` |
| 6 | ¿Se puede almacenar en base local / GEDCOM propio? | **Permiso: no verificado** (ToU). **Viabilidad técnica: verificada.** El formato nativo es **GEDCOM X** (`Content-Type: application/x-gedcomx-v1+json`) y FamilySearch publica conversores oficiales GEDCOM 5.5 ↔ GEDCOM X (`gedcom5-java`, `gedcom5-conversion`), así que un pipeline «API → GEDCOM X → `.ged`» no exige escribir el parser desde cero. Condiciones de atribución o caducidad: **pendientes**. | org `FamilySearch` (`gedcomx`, `gedcom5-conversion`); `.bru` de Tree (Content-Type) | `verificado` (formato) / `a verificar` (permiso) |
| 7 | Casos de uso aceptados/prohibidos (árbol privado) | **Permiso: no verificado.** **Capacidades reales verificadas** que cubren el caso de Jeremy: crear/leer personas y relaciones, adjuntar fuentes y notas, buscar dentro del propio árbol, obtener *matches* y *change history*. Escribir en el árbol **global** compartido también es técnicamente posible (`GLOBAL Tree`) pero es una decisión de gobernanza, no una capacidad pendiente. | `fs-tree-examples` (pasos 1–9 y A) | `verificado` (capacidades) / `a verificar` (permiso) |
| 7b | Coste de implementación | **No hay SDK oficial en Python**: los 38 repos de la org son JS, PHP, C#, Java y especificaciones; el único cliente Python es de terceros y está en estado «WIP» (`AmEv7Fam/familysearch-python-sdk-opensource`, 51 estrellas). Un adaptador Python sería propio. | `api.github.com/orgs/FamilySearch/repos`; `api.github.com/search/repositories?q=familysearch` | `verificado` |
| 8 | Qué NO está verificado | (a) texto de ToU y política de API; (b) cifras de cuota y comportamiento al exceder; (c) si una app personal/familiar se aprueba; (d) duración/renovación de tokens; (e) condiciones para registros históricos e imágenes; (f) condiciones de almacenamiento/atribución/caducidad; (g) si el *User Tree* está disponible para toda app aprobada o solo para ciertos perfiles. Todo requiere el portal con la cuenta de Jeremy. | — | `a verificar` |

## 3. Restricciones de ToU que afectan al repo

**Aviso:** no pude leer el ToU (ver §1). Lo que sigue **no es una cita**: es la lista de cláusulas
que hay que leer textualmente en el portal, cada una con su consecuencia concreta en este repo. Sirve
como checklist de verificación, no como conclusión jurídica.

| Cláusula a leer | Dónde | Impacto en el repo si dice «no» |
| :--- | :--- | :--- |
| **1. Uso no comercial / personal** | ToU general de FamilySearch + ToU de API | Si el acceso se limita a uso personal, el rol genealogista solo puede usarlo para el árbol Villanueva-Rivera; cualquier servicio derivado o venta queda fuera. |
| **2. Prohibición de recolección masiva (*bulk harvesting*)** | Política de API | Mata cualquier «sincronización completa» o *crawl* del árbol/registros. Obliga a consulta puntual por `pid` y a topes duros en el adaptador (esto encaja con el throttling ya verificado en §2 fila 4). |
| **3. Almacenamiento local, caché y caducidad** | Política de API | Es la cláusula que decide si `arbol_Villanueva_Rivera.ged` puede incorporar datos de la API y si hay que **borrar o refrescar** lo cacheado. Hoy el repo no distingue origen por dato: sin esta respuesta no hay forma de cumplir. |
| **4. Redistribución y atribución** | ToU + política de API | Si exige atribución por dato, cada hecho importado necesita `fuente`, `fecha de consulta`, `id de registro` en el GEDCOM (lo que el rol de consulta ya pedía como «evidencia mínima»). Si prohíbe redistribuir, el `.ged` no puede publicarse. |
| **5. Datos de personas vivas y privacidad** | ToU + política de API | El repo ya prohíbe DNI/libreta; falta saber si la API restringe mostrar o almacenar personas vivas (el campo `living` existe en el payload de ejemplo de `POST /tree/persons`). |

## 4. Preguntas abiertas para Jeremy (solo él puede responderlas)

1. **¿Aprueban una app de uso personal/familiar?** Hay formulario (`/innovate/apply`); nadie sabe si
   exige ser organización. Es la pregunta que decide todo lo demás.
2. **¿El ToU permite almacenar los datos en el GEDCOM local?** Y si sí, ¿con qué atribución y caducidad?
3. **¿Cuántas peticiones por hora/día permite la app?** El SDK obedece los *throttling headers*, pero el
   número no es público en las fuentes que pude leer.
4. **¿«User Tree» (árbol privado) está disponible para toda app aprobada** o solo para ciertos perfiles?
   Es la figura que de verdad encaja con un árbol familiar privado.
5. **¿Qué pasa con los registros históricos e imágenes?** (`Records`) — licencia y condiciones de uso de
   imágenes son distintas de las del árbol.
6. **¿Autoriza el cambio de G1 si el ToU lo permite?** Eso es `[ADR]` + enmienda del guardrail, no
   investigación: el expediente técnico no sustituye la decisión.
7. **¿Acepta el coste del adaptador propio?** No hay SDK oficial en Python; habría que escribir cliente
   OAuth + cliente HTTP único inyectable, con pruebas, como ya hace `src/core/procedencia_openrouter.py`.

## 5. Fuentes leídas en esta sesión (26-dic-2026)

Todas fuera de `familysearch.org`; ninguna petición al dominio prohibido.

| URL | Qué prueba |
| :--- | :--- |
| `https://api.github.com/orgs/FamilySearch/repos?per_page=100` | 38 repos oficiales; nombres, descripciones y fecha del último push (existencia y vigencia de la plataforma; `fs-mock-api` = «Mock API for the FamilySearch Developer Platform»). |
| `https://raw.githubusercontent.com/FamilySearch/fs-js-lite/master/README.md` | `appKey` + `redirectUri`, entornos `production/beta/integration`, OAuth 2 con `oauthToken(code,[verifier])`, PKCE recomendado, §Throttling (`retries`, `throttled`, cabeceras de espera). SDK vigente (v3, cookies seguras). |
| `https://raw.githubusercontent.com/FamilySearch/passport-familysearch/master/README.md` | OAuth 2.0 con `devKey` + `callbackURL`; el callback recibe `accessToken` y `refreshToken`. |
| `https://raw.githubusercontent.com/FamilySearch/fs-tree-examples/master/README.md` | Portal `familysearch.org/innovate/developer-portal`, solicitud en `/innovate/apply`, API key = «Client ID», colección sobre `fs-platform-api`. |
| `.bru` de `fs-tree-examples/User Tree Demo/` | Endpoints reales: `POST {{domain}}/tree/persons`, `GET\|POST {{domain}}/trees/current`, `GET {{domain}}/tree/search?q.givenName=&q.surname=&f.treeId=`; `Content-Type: application/x-gedcomx-v1+json`; dominios `https://apibeta.familysearch.org/platform` y `https://beta.familysearch.org/platform`, subdominio de identidad `identbeta`. Pasos 1–9/A/Final = ciclo de vida del User Tree. |
| `https://raw.githubusercontent.com/FamilySearch/gedcomx-rs/master/specifications/rs-specification.md` | Inventario oficial de recursos REST (Persons, Relationships, Source Descriptions, Records, Record, Collections, Place…, incluidos *Person/Place Search Results*). |
| `https://raw.githubusercontent.com/FamilySearch/familysearch-javascript-sdk/master/README.md` | El SDK JS antiguo está **deprecado** a favor de `fs-js-lite`; confirma «Throttle Handling» con reintento automático. |
| `https://raw.githubusercontent.com/jimmyz/familysearch-rb/master/README.md` (tercero) | Modelo HATEOAS/Discovery Resource y plantilla `https://sandbox.familysearch.org/platform/tree/persons/{pid}{?access_token}`. |
| `https://api.github.com/search/repositories?q=familysearch+in:name` | No hay SDK Python oficial; el de terceros (`AmEv7Fam/...`) está «WIP». |

## 6. Nota para el despachador (compuertas que quedan abiertas)

- **Corrección (26-dic-2026, segunda pasada):** `python -m src.core.gen_indice_docs --check` **sí se puede
  ejecutar aquí** con el intérprete del repo: devuelve `INDICE.md OK (97 documentos con ficha, 32 excluidos)`.
  La nota anterior (que fallaba por `git`) era incorrecta: la compuerta no depende de `git` en esta versión.
  `git` **sigue ausente del PATH**, así que lo único que no se puede hacer es confirmar la rama `semana2`.
- No se tocó `src/**`, ni el `.ged`, ni `.env`/variables de entorno, ni se hizo ninguna petición a
  `familysearch.org`.

## 7. Resumen accionable para Jeremy (aclaración, 26-dic-2026)

**Estado:** los cinco textos del ToU/política de API **siguen sin leer** (este encargo prohíbe
`familysearch.org`). Esto es un **checklist de búsqueda textual, no una cita**, y no es conclusión
jurídica. En esta sesión no se consultó ninguna fuente nueva: todo deriva de §1–§5.

| # | Cláusula | Términos exactos a buscar | Si dice «no» (árbol privado, uso personal) | Semáforo |
| :-- | :--- | :--- | :--- | :--- |
| 1 | Uso no comercial / personal | «personal», «non-commercial», «commercial use» | El acceso solo cubre el árbol Villanueva-Rivera: nada derivado, nada vendido | **Imprescindible** |
| 2 | *Bulk harvesting* | «bulk», «harvest», «crawl», «scrape», «systematic» | Prohíbe la sincronización completa; obliga a consulta puntual por `pid` con topes (encaja con el throttling ya verificado en §2 fila 4) | Se ve después |
| 3 | Almacenamiento, caché y caducidad | «store», «cache», «retain», «delete», «refresh», «terminate» | El `.ged` no puede incorporar datos de la API y hay que borrar/refrescar lo cacheado; hoy el repo no distingue origen por dato, así que sin esta respuesta no hay forma de cumplir | **Imprescindible** |
| 4 | Redistribución y atribución | «redistribute», «attribution», «license», «derivative» | Cada hecho importado necesita fuente + fecha + id de registro; si prohíbe redistribuir, el `.ged` no se publica (hoy es privado) | Se ve después |
| 5 | Personas vivas y privacidad | «living», «living persons», «privacy», «deceased» | El import debe filtrar vivos; hasta saberlo, no guardar datos de personas vivas | Se ve después (default conservador) |

**Dónde mirar.** Verificado en fuentes (§5): portal `/innovate/developer-portal`; registro de app y
Client ID en `/innovate/apply`; documentación en `developers.familysearch.org`. **No verificado**
(nunca se abrió el portal): en qué pantalla exacta vive cada texto, dónde está el ToU general, dónde
la política de API y si existe página pública de cuotas.

**3 preguntas para copiar** (al registrarse o al canal de soporte del portal):

1. ¿Una app de uso personal/familiar, sin organización ni fin comercial, puede obtener Client ID y
   acceso al *User Tree* (árbol privado) por OAuth 2.0 + PKCE? ¿La aprobación es automática o manual,
   y en qué plazo?
2. ¿El ToU y la política de API permiten guardar datos del *User Tree* en un GEDCOM local privado?
   ¿Con qué atribución y con qué obligación de borrado o refresco? Cíteme la cláusula.
3. ¿Cuántas peticiones por hora y por día permite una app de un solo usuario, qué ocurre al exceder,
   y aplica el mismo límite a `Records` e imágenes?

**Semáforo.** Imprescindible antes de empezar: cláusulas **1 y 3** (deciden si el caso es viable).
Se pueden ver después sin bloquear: **2** (el diseño ya es puntual por `pid`), **4** y **5** (con el
default conservador: `.ged` privado y sin datos de personas vivas).

**Nota de entorno:** `git` sigue fuera del PATH de esta sesión, así que no se pudo confirmar la rama
`semana2`; la compuerta `gen_indice_docs --check` **sí pasa** (ver §6, corregido).

## 8. Uso recomendado (patrón que cumple los ToS, hasta donde se puede verificar)

**Método de esta sección (26-dic-2026).** Todo lo marcado `verificado` se leyó en esta sesión en fuentes
oficiales **fuera** de `familysearch.org`: el `README` de `fs-js-lite`, la colección oficial de ejemplos
`fs-tree-examples` (descargada completa: 60 archivos `.bru`) y la especificación REST `gedcomx-rs`.
Cero peticiones al dominio prohibido. **El ToU sigue sin leer**, así que ninguna fila de §8.3 autoriza
nada por sí sola: separo «la plataforma lo permite» de «el ToU lo permite».

### 8.1 Principio rector (3 frases)

1. La API es **dirigida por enlaces** (HATEOAS): se entra por un *entry point* y se siguen `links`;
   las URLs de recurso no se construyen a mano (§1.3.4, §1.3.7 y §5.1 del `rs-specification`).
2. El trabajo se hace **dentro de un árbol de usuario privado** (`/trees/current`), donde el cliente es
   dueño del dato y puede crear, corregir y borrar; el árbol mundial compartido queda fuera del diseño.
3. El ritmo lo fija el servidor: **una petición en vuelo**, esperar lo que digan las cabeceras de
   *throttling*, y sincronizar **incrementalmente** por el *feed* de cambios — nunca recolección completa.

### 8.2 El patrón en ocho pasos, con evidencia

| # | Qué se hace | Evidencia leída | Estado |
| :-- | :--- | :--- | :--- |
| 0 | Registrar la app y pegar el **Client ID** en el cliente (no es usuario ni contraseña) | `fs-tree-examples/README.md` («obtained an API key», campo *Client ID*); `collection.bru` (`client_id`) | `verificado` |
| 1 | **Autorizar** con `authorization_code` + **PKCE**, `state`, token en cabecera `Bearer`, sin refresco automático | `collection.bru` (`grant_type: authorization_code`, `pkce: true`, `token_placement: header`, `token_header_prefix: Bearer`, `auto_refresh_token: false`, callback `https://localhost:8999/`); `fs-js-lite/README.md` (`oauthRedirectURL([state])`, `oauthToken(code,[verifier])`, `generateCodeVerifier()`, `generateCodeChallenge(verifier)` SHA-256) | `verificado` |
| 2 | **Descubrir antes de llamar**: leer el *entry point* / `Collections` y seguir `links` y plantillas RFC 6570 | `rs-specification.md` §1.3.7 («Each application determines its own entry points… RECOMMENDED Collections, Collection, Person»), §5.1 (web linking RFC 5988), §5.3 (variables de plantilla), §7 (`first`/`next`/`prev`/`last`) | `verificado` |
| 3 | **Fijar la sesión de árbol**: `POST /trees/current` con `{"trees":[{"id":"<treeId>"}]}` → `204`; «APIs called after setting the current tree will affect the current tree» | `(2-3) Set Current Tree to user tree.bru`; contraste en `(2-6)` para volver al árbol `GLOBAL` | `verificado` |
| 4 | **Consulta puntual**, no recorrido: `GET /tree/persons/{pid}`; lote acotado `GET /tree/persons?pids=a,b,c`; página de identificadores `GET /trees/{treeId}/persons?count=100&view="identifiers"` | `(9-2) Tree Persons.bru`, `(9-1) GET Tree Person Ids.bru` (el doc dice: «`count` specifies the number of entries in each page») | `verificado` |
| 5 | **Ritmo**: intervalo mínimo entre peticiones (`requestInterval`, ms) + tope de reintentos (`maxThrottledRetries`, por defecto **10**) + obedecer cabeceras de espera | `fs-js-lite/README.md` *Initialization Options* («enforces a minimum time in milliseconds between requests… smoothing out bursts of requests and being nice to the API servers») y §Throttling («obey the throttling headers which tell how long to wait») | `verificado` (mecanismo) / `a verificar` (cifras de cuota) |
| 6 | **Escribir con rastro**: cabecera `X-Reason` en las actualizaciones y atribución nativa con `POST /sources/descriptions` (`citations`, `titles`, `notes`) + `sourceRef` en la persona | `(6-2) Add SourceRef to Person.bru` (`X-Reason: Demo SourceReference`), `(6-1) Add Source Description.bru` | `verificado` |
| 7 | **Sincronizar incrementalmente**: `GET /trees/{treeId}/changes`, siguiente página por `links.next.href`, y desde un punto conocido con `?from=<id>` o `?timestamp=<epoch ms>` | `(A-1)`: «the response document will contain a "next" field in the "links" section»; `(A-2)` `?flag=fsh&from=<uuid>`; `(A-3)` `?timestamp=1727900706993` | `verificado` |
| 8 | **Cerrar el ciclo**: `DELETE /tree/persons/{pid}` y `DELETE /groups/{groupId}` → `204` | carpeta `(Final) Remove Tree/` | `verificado` |

**Dos detalles que ahorran peticiones** (ambos verificados y alineados con «solo lo necesario»):

- Las respuestas de creación devuelven la cabecera **`X-Entity-Id`** con el id del recurso nuevo
  (`(1-1)`, `(1-2)`, `(2-5)`, `(6-1)`): úsala en lugar de volver a buscar lo que acabas de crear.
- Los *match hints* (`POST /tree/matches?count=10…`) responden **`204` mientras no hay resultados**, y el
  doc avisa de «acceptable system latency»: un `204` significa **esperar**, no repetir la petición
  (`(8-2) Get Match By Example.bru`).

**El paso que NO hay que dar en nuestro caso.** `(3-1) Tree Detail.bru` hace `hidden: false` y
`private: false` y su documentación dice que el árbol queda «visible and available in FamilySearch.org»;
el mismo texto aclara que una app real fija ese detalle **después** de terminar todas las operaciones, es
decir que **publicar es un acto deliberado y final**. Para un árbol familiar privado, el patrón correcto es
**quedarse en `hidden: true` / `private: true`**, que son los valores con los que `(1-2) Create Tree.bru`
crea el árbol. `verificado` (comportamiento) / `a verificar` (si el ToU exige o prohíbe publicar).

### 8.2b Flujo de token y ciclo de vida del árbol (las cinco fases que pregunta el encargo)

Re-verificado en esta pasada (26-dic-2026) contra las mismas fuentes oficiales. Cinco fases, en el orden en
que la plataforma las espera:

| Fase | Lo que la plataforma espera | Evidencia | Estado |
| :-- | :--- | :--- | :--- |
| **1. Flujo de token** | `authorization_code` + **PKCE (S256)**, `state`; canje del `code` con el `verifier`; el token viaja en `Authorization: Bearer`; **sin refresco automático**; el token **no se persiste** salvo que se pida | `collection.bru` (`grant_type`, `pkce: true`, `state`, `token_placement: header`, `token_header_prefix: Bearer`, `auto_refresh_token: false`, `auto_fetch_token: true`, `credentials_placement: body`, `refresh_token_url` **vacío**, `scope` vacío); `fs-js-lite` (`oauthRedirectURL([state])`, `oauthToken(code,[verifier],cb)`, `generateCodeVerifier()/generateCodeChallenge()`) | `verificado` |
| **2. Descubrimiento** | Entrar por un *entry point* y seguir `links`/plantillas; no construir rutas a mano | `rs-specification` §1.3.4, §1.3.7, §5.1 (RFC 5988), §5.3 (RFC 6570), §7 | `verificado` |
| **3. Consulta puntual** | `GET /tree/persons/{pid}` o lote `?pids=a,b,c`; enumerar solo el árbol propio con `?count=&view="identifiers"` | `(9-2) Tree Persons`, `(9-1) GET Tree Person Ids` | `verificado` |
| **4. Ritmo** | Una petición en vuelo, intervalo mínimo propio, reintento solo si el servidor lo pide, tope de reintentos | `fs-js-lite`: `requestInterval` («minimum time… between requests… being nice to the API servers»), `maxThrottledRetries` **10**, §Throttling | `verificado` (mecanismo) / `a verificar` (cifras) |
| **5. Ciclo de vida del árbol** | `POST /groups` → `POST /trees` (`hidden:true`, `private:true`) → `POST /trees/current` → operar → *(opcional, deliberado)* publicar → `DELETE` de personas y del grupo | `(1-1)`, `(1-2)`, `(2-3)`, `(3-1)`, `(Final)` | `verificado` |

**Cuatro precisiones nuevas de esta pasada** (leídas hoy; no estaban en el expediente anterior):

1. **`requestInterval` no tiene valor por defecto.** El README dice literalmente: «When this parameter isn't
   set (which is the default) then all requests are immediately sent». Consecuencia: el límite de ritmo **no
   lo pone el SDK**, lo tiene que poner nuestro cliente; sin configurarlo no hay suavizado de ráfagas.
2. **El token no se guarda por defecto.** `saveAccessToken` pasó a **`false`** por defecto en v3 («now defaults
   to `false` instead of `true`»); si se usan cookies, son `secureCookies: true` y `sameSite: 'strict'`. Para
   un cliente de escritorio/servidor lo correcto es **token en memoria por corrida**.
3. **Existe un token sin usuario.** El SDK expone `oauthUnauthenticatedToken(ipAddress, callback)` para pedir un
   «unauthenticated access token». O sea: hay un modo sin login para datos que no pertenecen a una cuenta. **No
   sirve para el *User Tree*** (que es del usuario) y su alcance exacto vive en la guía de `familysearch.org`,
   así que queda `a verificar`.
4. **El refresco está previsto pero no se usa.** `collection.bru` declara `refresh_token_url` vacío y
   `auto_refresh_token: false`: la demo asume **una sesión corta por corrida**, no un demonio con token
   perpetuo. Duración y renovación: `a verificar` (§2 fila 2c).

### 8.3 Qué se puede automatizar y qué queda fuera (respuesta a la pregunta 2)

Dos columnas separadas a propósito: **la plataforma** (lo que la API demuestra) y **el ToU** (sin leer).

| Capacidad | ¿La plataforma lo permite? | ¿El ToU lo permite? | Veredicto operativo |
| :--- | :--- | :--- | :--- |
| Login del dueño y sesión de árbol privado | Sí (`collection.bru`, `(2-3)`) | `a verificar` | Automatizable: es la puerta de todo lo demás |
| Alta/edición de personas, relaciones, notas y fuentes en árbol propio | Sí (`(2-5)`, `(4-1)`, `(4-2)`, `(5-1)`, `(6-1)`, `(6-2)`) | `a verificar` | Automatizable con `X-Reason` y fuente por dato |
| Lectura puntual por `pid` y lote acotado (`?pids=`) | Sí (`(9-2)`) | `a verificar` | Automatizable con tope de lote y de sesión |
| **Sincronización incremental** por *change feed* | Sí (`(A-1)`, `(A-2)`, `(A-3)`) | `a verificar` (caducidad de caché) | Es el **sustituto legítimo** del *crawl*: pide solo lo que cambió |
| Búsqueda dentro del árbol propio (`f.treeId=`) | Sí (`(7-1)`) | `a verificar` | Automatizable |
| *Match hints* (`/tree/matches`) | Sí, con latencia y `204` = espera (`(8-2)`) | `a verificar` | Automatizable **a baja frecuencia**, nunca en bucle |
| **Buscador web** de `familysearch.org` | No es la API: es la UI web | `a verificar` | **Fuera.** Automatizar la UI es *scraping* (prohibido por G1) |
| **Visor de imágenes** | La API expone estados `Records`/`Artifacts`; la descarga de imágenes no aparece en el material leído | `a verificar` | **Fuera** por ahora: el visor es una app web y su licencia no está leída |
| **Paginado del árbol mundial** | **No verificado** que exista: lo único demostrado es enumerar personas de un *user tree* propio (`(9-1)`, con `{{treeId}}`) | `a verificar` | Tratarlo como **no disponible por diseño** |
| **Recolección masiva** | Técnicamente frenada por *throttling* (`fs-js-lite` §Throttling) | `a verificar` (cláusula *bulk harvesting*, §7 fila 2) | **Fuera por los dos lados** |

**Cómo leer la tabla.** «La plataforma lo permite» significa que el endpoint existe y está documentado en
un repo oficial; **no** significa que sea lícito. Las cuatro filas «fuera» no dependen de una cláusula que
falte: tres lo están por arquitectura (la UI web no es la API) y la cuarta por prudencia (no hay evidencia
de que exista el recorrido del árbol mundial).

### 8.4 Lista de comprobación de cumplimiento (respuesta a la pregunta 3)

Controles técnicos que se pueden **demostrar con un log**, no con una promesa.

| # | Control | Cómo se demuestra | Estado |
| :-- | :--- | :--- | :--- |
| 1 | **Una sola petición en vuelo** (sin `gather`, sin hilos, sin fan-out) **+ intervalo mínimo fijado a mano**: `requestInterval` **no trae valor por defecto** (sin él «all requests are immediately sent») | Cola FIFO serial + `requestInterval` explícito; traza con marca de tiempo por petición | `verificado` (mecanismo) / `a verificar` (cifra oficial) |
| 2 | **Backoff que obedece al servidor**, con tope de reintentos | Reintento solo si hay cabecera de espera; tope explícito (el SDK usa **10**) | `verificado` (mecanismo) |
| 3 | **Tope por sesión** (presupuesto de peticiones por ejecución y por día) | Contador que aborta la corrida al llegar al tope | `a verificar` (cifra oficial) |
| 4 | **Caché mínima con fecha y caducidad** | Cada dato guardado lleva `consultado_en` y `origen`; nada de espejo completo | `a verificar` (cláusula 3 de §7: almacenamiento/caducidad) |
| 5 | **Atribución por dato** | `sourceDescription` + `sourceRef` + `X-Reason` + fecha de consulta | `verificado` (mecanismo) / `a verificar` (obligatoriedad) |
| 6 | **No almacenar personas vivas** | Filtrar `living` y descartar el registro antes de escribir | `verificado` que el campo existe (`(2-5)`, `(8-2)`); política `a verificar` |
| 7 | **No redistribuir** | El `.ged` sigue privado; no se publica ni se expone por API propia | `a verificar` (cláusula 4) |
| 8 | **No usar la UI web ni el visor de imágenes** | El cliente solo habla con `/platform/*` de la API | `verificado` por diseño |
| 9 | **Desarrollar contra mock/integración**, no contra producción | `fs-mock-api` en local y `environment: 'integration'` (valor por defecto del SDK) | `verificado` |
| 10 | **Cerrar el ciclo**: borrar lo creado en pruebas | `DELETE /tree/persons/{pid}` + `DELETE /groups/{groupId}` | `verificado` |
| 11 | **Trazabilidad propia** | Log local: endpoint, instante, `pid`, código de respuesta | Propuesta (no exigida por las fuentes leídas) |
| 12 | **Confirmación humana antes de escribir en el árbol** | Escritura solo tras revisión del diff | Propuesta de diseño (gobernanza: no es mía) |
| 13 | **Token en memoria, nunca en disco ni en logs**; sin refresco automático ni token perpetuo | `saveAccessToken` es `false` por defecto en v3; una sesión corta por corrida; el token no aparece en la traza | `verificado` (mecanismo) |
| 14 | **Árbol privado y sin publicar**: `hidden:true` / `private:true` (los valores con que `(1-2)` crea el árbol); no se ejecuta `(3-1)` | El árbol nunca queda «visible and available in FamilySearch.org» | `verificado` (comportamiento) / `a verificar` (si el ToU lo exige o lo prohíbe) |

### 8.5 Riesgo de parecer recolección masiva sin serlo (respuesta a la pregunta 4)

**Criterio de una línea:** si el patrón se puede describir como «leo los `pid` que ya conozco y lo que
cambió desde mi última marca», no es *harvesting*; si se describe como «recorro el universo de personas
que no son mías», sí lo es — aunque se haga despacio.

| Señal de alarma | Por qué se ve a *bulk harvesting* | Regla concreta para evitarlo |
| :--- | :--- | :--- |
| **Paralelismo** (hilos, `asyncio.gather`, varias sesiones del mismo token) | Es la firma técnica del *crawler*; multiplica el *throttling* y las ráfagas | Un solo worker, cola FIFO, `requestInterval` explícito |
| **Paginado «por si acaso»** del *feed* de personas del árbol | Recorrer el árbol entero es enumeración, no consulta; es el patrón que el ToU llama *harvest* | Pedir solo `pids` conocidos (`?pids=`) y usar el *change feed* para descubrir novedades |
| **Reintentos agresivos / sondeos en bucle** | Martilleo: peticiones idénticas repetidas a alta frecuencia | Backoff con tope (10 como el SDK); un `204` de *matches* es «espera», no «reintenta» |
| **Descargar imágenes o artefactos en serie** | Es lo que más se parece a recolección y lo que la licencia de registros protege con más celo | No descargar imágenes; solo metadatos, y solo si el ToU lo permite |
| **Ráfagas por cron** (una tarea que dispara cientos de peticiones a una hora fija) | Pico evidente y correlacionable en los registros del servidor | Presupuesto diario pequeño y repartido; ventana de ejecución corta |
| **Cliente sin identificación** (User-Agent por defecto, sin contacto) | Indistinguible de un bot anónimo | Identificar la app y un contacto en el `User-Agent` (propuesta: el SDK no lo exige) |
| **Escrituras masivas en el árbol `GLOBAL`** | Máximo riesgo reputacional: se toca el dato compartido de otros | Escribir solo en el árbol propio; el `GLOBAL` es decisión de gobernanza, no de automatización |
| **Muchas «sesiones» con un mismo token** | Simula varios usuarios a la vez | Una sesión, un usuario, un árbol |

**Señal positiva que conviene tener y poder mostrar:** el `X-Reason` en cada escritura y la fuente
(`sourceDescription`) en cada hecho. Un cliente que explica *por qué* escribió cada cosa no se parece a un
recolector.

### 8.6 Lo que sigue sin verificar (actualiza §2 fila 8)

(a) texto del ToU y de la política de API; (b) cifras de cuota y comportamiento exacto al exceder; (c) si una
app personal/familiar se aprueba y en qué plazo; (d) duración y renovación de tokens; (e) licencia de
registros e imágenes; (f) condiciones de almacenamiento, atribución y caducidad de la caché; (g) si el
*User Tree* está disponible para toda app aprobada; **(h) si existe alguna forma de enumerar el árbol
mundial** (no aparece en el material leído); **(i) si la plataforma exige identificar el cliente**
(`User-Agent`/contacto) — el SDK no lo hace; **(j) si publicar el árbol** (`hidden`/`private` en `false`) es
obligatorio o está prohibido. Todo (a)–(g) y (j) exige el portal con la cuenta de Jeremy.

### 8.7 Fuentes nuevas leídas en esta pasada (26-dic-2026, hora de Lima)

| Fuente | Qué prueba |
| :--- | :--- |
| `https://codeload.github.com/FamilySearch/fs-tree-examples/zip/refs/heads/master` (60 archivos `.bru`) | El ciclo de vida completo del *User Tree* con verbo, ruta, cabeceras y códigos esperados: `POST /groups`, `POST /trees`, `POST /trees/current`, `POST /tree/persons`, `POST /sources/descriptions`, `GET /tree/search?f.treeId=`, `POST /tree/matches`, `GET /trees/{treeId}/persons`, `GET /trees/{treeId}/changes`, `DELETE` de personas y grupo. Incluye `X-Entity-Id`, `X-Reason`, `hidden`/`private` y los `Content-Type` `application/x-fs-v1+json` y `application/x-gedcomx-v1+json`. |
| `…/User Tree Demo/collection.bru` | OAuth 2 `authorization_code` con `pkce: true`, `state`, `token_placement: header` + `Bearer`, `auto_refresh_token: false`, callback `https://localhost:8999/`. |
| `https://raw.githubusercontent.com/FamilySearch/fs-js-lite/master/README.md` | `requestInterval` (ms mínimos entre peticiones, «being nice to the API servers»), `maxThrottledRetries` por defecto **10**, entornos `production`/`beta`/`integration` (por defecto `integration`), §Throttling, PKCE. |
| `https://raw.githubusercontent.com/FamilySearch/fs-mock-api/master/README.md` | Existe un mock oficial («mock API service for unit testing SDKs») para desarrollar sin tocar el servicio real. |
| `https://raw.githubusercontent.com/FamilySearch/gedcomx-rs/master/specifications/rs-specification.md` | §1.3.4 y §1.3.7 (transiciones por enlaces y *entry points*), §5.1/§5.3 (RFC 5988 y plantillas RFC 6570), §7 (paginado `first`/`next`/`prev`/`last`), §9 (OAuth 2 recomendado). |

**Límites de esta pasada:** `git` sigue fuera del PATH, así que no se pudo confirmar la rama `semana2`
(la compuerta `gen_indice_docs --check` **sí pasa**, ver §6); `api.github.com` devolvió *rate limit* sin
autenticar, así que el recuento de repos oficiales se mantiene citado de la pasada anterior (§5). Ninguna
petición a `familysearch.org`; ningún `.env` ni variable de entorno leída; ningún dato del `.ged` tocado.

### 8.8 Respuesta directa al encargo `logs/encargo_inv_uso_ideal.md` (26-dic-2026, pasada de verificación)

Esta pasada **re-leyó las fuentes oficiales** (fs-js-lite `README`; `collection.bru`, el archivo de entorno y
catorce `.bru` del *User Tree Demo*) y confirmó una por una las afirmaciones de §8.1–§8.5: **ninguna resultó
falsa**. Sí aparecieron cuatro precisiones que endurecen el diseño (§8.2b) y se incorporaron al checklist (§8.4
filas 1, 13 y 14). Mapa pregunta → sección:

| Pregunta del encargo | Respuesta | Sección |
| :--- | :--- | :--- |
| 1. Uso ideal (flujo de token, HATEOAS, consulta puntual, *throttling*, ciclo de vida del árbol) | Ocho pasos con evidencia + tabla de cinco fases; dos reglas nuevas: `requestInterval` se fija a mano y el token vive en memoria | §8.1, §8.2, **§8.2b** |
| 2. Qué se automatiza y qué queda fuera | Tabla con dos columnas separadas («la plataforma» vs «el ToU»): 6 filas automatizables, 4 «fuera» | §8.3 |
| 3. Cumplimiento demostrable | 14 controles, cada uno con su forma de prueba y su estado `verificado` / `a verificar` | §8.4 |
| 4. Riesgo de parecer *bulk harvesting* | Criterio de una línea + 8 señales de alarma con su regla de evitación | §8.5 |
| 5. Actualizar el expediente | §8 completa (8.1–8.8); `INDICE.md` verificado con `gen_indice_docs --check` | este documento |

**El patrón, en una frase:** *una app, un usuario, un árbol privado, una petición en vuelo, token en memoria,
consulta puntual por `pid` conocido, novedades solo por el `change feed`, y el árbol nunca se publica*.

**Lo que sigue sin verificar** (no depende de más investigación, depende del portal con la cuenta de Jeremy):
texto del ToU y de la política de API; cifras de cuota y comportamiento al exceder; si una app personal/familiar
se aprueba y en qué plazo; duración y renovación de token; licencia de registros e imágenes; condiciones de
almacenamiento/atribución/caducidad; disponibilidad del *User Tree* para toda app aprobada; si existe forma de
enumerar el árbol mundial; si la plataforma exige identificar el cliente; y si publicar el árbol es obligatorio
o está prohibido. Lista completa y razonada en §8.6.

**Artefactos temporales de esta pasada** (dejados a propósito, los limpia el despachador; nada se borró):
`logs/inv_fs_js_lite_README.md`, `logs/inv_bru_collection.txt`, `logs/inv_fs_tree_examples.zip` y la carpeta
expandida `logs/inv_fs_tree_examples/`. Fuentes: `raw.githubusercontent.com` y `codeload.github.com` de la
organización oficial `FamilySearch`; **cero peticiones a `familysearch.org`**.


