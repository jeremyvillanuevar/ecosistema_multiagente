---
tipo: propuesta
estado: vigente
fecha: 2026-12-16
tema: Plan de publicacion en un Canal de WhatsApp propio
resumen: Solo plan, sin codigo: post de texto y/o imagen a un Canal de WhatsApp; veredicto Canal-vs-API, decisiones Cloud API, tareas por fases, riesgos Meta y criterios de aceptacion.
---

# Plan: publicar un post (texto y/o imagen) en un Canal de WhatsApp propio

> **Naturaleza de este documento:** es **solo un plan**. No se creó ni modificó código de producción,
> ni el SSOT (`src/core/config_roles_modelos.json`), ni su sello, ni el `.env`, ni ningún archivo de
> llaves. Ningún secreto fue leído, impreso ni necesario para escribir este plan.
> Autor: `arquitecto-ecosistema` (dueño de estructura y gobernanza de este repo).
> Estado: **propuesta para decisión de Jeremy**; la Fase 0 es un **gate bloqueante**.

---

## 0. Resumen ejecutivo (leer esto primero)

1. **El hallazgo que condiciona todo el plan:** un **Canal de WhatsApp** (WhatsApp Channels, el
   formato 1‑a‑muchos con «seguidores») **no tiene API pública de publicación**. La **WhatsApp
   Business Cloud API** es una API de **conversación 1‑a‑1** empresa ↔ cliente (mensajes
   entrantes/salientes con un número), **no** un mecanismo para publicar en un Canal. Publicar en un
   Canal se hace desde la **app de WhatsApp** (móvil/escritorio), como administrador del Canal.
2. Por eso el plan **no** se construye sobre una fantasía de API: se construye sobre una **Fase 0 de
   verificación** con dos rutas posibles y una recomendación:
   - **Ruta A (recomendada y la única 100 % soportada):** el sistema **prepara y encola** el post
     (texto normalizado + imagen validada) y **publica en el Canal de forma asistida** (humano en la
     app), con recordatorio y copia lista por Telegram/CLI. Cero riesgo de política.
   - **Ruta B (opcional, solo si hay base de seguidores con consentimiento):** usar la **Cloud API
     oficial** para **distribuir el mismo post 1‑a‑1** a una lista de opt‑in. **Esto no es un Canal**;
     es una lista de difusión con plantillas aprobadas y ventana de 24 h.
   - **Ruta C (prohibida):** automatizar el Canal con librerías no oficiales (WhatsApp Web
     reverse‑engineering). Viola los Términos de Meta y la regla del ecosistema (prohibido scraping /
     automatización de sitios y clientes protegidos). **BLOQUEADA por arquitectura.**
3. Todo lo demás del plan (cola, guardrails, aprobación humana, idempotencia, auditoría, FinOps) es
   **igual** para A y B: la capa de entrada y la capa de transporte quedan separadas por una interfaz,
   de modo que si Meta abre API de Canales en el futuro, solo se sustituye un adaptador.

**Veredicto de arquitectura:** el proyecto **es viable** como «preparar + publicar asistido» hoy
(Ruta A) y **opcionalmente** como distribución 1‑a‑1 por Cloud API (Ruta B). **No es viable** como
«publicar automáticamente en un Canal por API»: esa capacidad no existe oficialmente.

---

## 1. Alcance

**Dentro del alcance (planificado, no implementado):**

- Entrada de un post: **texto libre**, **imagen** (o ambas), con validación de tipo/tamaño y
  metadatos.
- Un **buzón de publicaciones** persistente con estados, idempotencia y trazabilidad.
- **Aprobación humana** explícita antes de publicar (nada sale sin un segundo paso).
- Adaptador de publicación **oficial** (Cloud API) o **asistido** (app), intercambiables.
- Registro de resultados (éxito/error/causa), costo, y aviso por Telegram del resultado.
- Guardrails: cero secretos en código, redacción de logs, barrera F2, sin shell desde la cola.

**Fuera del alcance (explícito):**

- Automatizar la app de WhatsApp (UI automation, ADB, WhatsApp Web, librerías no oficiales).
- Comprar/verificar cuentas, «calentar» números, o cualquier práctica de evasión de políticas.
- Gestionar seguidores del Canal, respuestas automáticas masivas, o atención al cliente 1‑a‑1.
- Cualquier lectura/escritura del `.env` o de archivos de llaves durante este plan.

---

## 2. Canal vs Grupo vs Cloud API (la diferencia que hay que dejar escrita)

| Concepto | Qué es | ¿API oficial de publicación? | Notas operativas |
| :--- | :--- | :--- | :--- |
| **Canal de WhatsApp** (Channels) | Difusión **1‑a‑muchos**: un administrador publica, los «seguidores» leen y reaccionan. Los seguidores **no** ven ni eligen quién más sigue el canal. | **No.** Se publica desde la **app** (móvil/escritorio) como admin del Canal. No hay endpoint de publicación de Canales en la Cloud API. | Requiere un número con la app de WhatsApp (no puede ser el mismo número que se registra en la Cloud API). Sin métricas de entrega por API. |
| **Grupo de WhatsApp** | Conversación **muchos‑a‑muchos** entre participantes (máx. ~1024). | **No en la práctica.** La Cloud API es 1‑a‑1; no expone publicación a Grupos. Gestionar grupos es propio de la **app WhatsApp Business**. | Los grupos no son un canal de difusión: el ruido y la moderación son el problema, no la API. |
| **Cloud API (WABA)** | API oficial 1‑a‑1 empresa ↔ cliente sobre un **número de negocio** (mensajes de sesión y **plantillas**). | **Sí, para 1‑a‑1.** No para Canales ni Grupos. | Ventana de servicio de **24 h**, plantillas aprobadas fuera de la ventana, precios por mensaje, límites por calidad. |
| **Lista de difusión** (app) | Envío a contactos que te tienen agendado; no es un Canal. | No (solo app). | Límite de destinatarios; sirve para «post asistido» a mano. |

**Consecuencia para el diseño:** la palabra «Canal» fija el **transporte** en «publicación asistida en
la app»; si se quiere automatización real, el transporte debe ser **Cloud API 1‑a‑1** (Ruta B) y el
producto deja de ser un Canal. Esta decisión la valida la Fase 0 con la cuenta real, no con memoria.

---

## 3. Decisiones técnicas clave sobre la WhatsApp Business Cloud API

> **Regla de honestidad técnica:** los números y capacidades de la plataforma **cambian** (Meta
> revisa precios, límites y categorías con frecuencia). Todo lo de esta sección es la **decisión de
> diseño**; la **verificación contra la documentación oficial y la cuenta real** es la tarea `T-0.2`,
> y es **bloqueante**: si algo no cuadra, se ajusta el plan antes de escribir una línea de código.

### 3.1 Requisitos de cuenta y activos (lo que hay que tener antes de programar)

| # | Activo | Para qué | Nota de arquitectura |
| :--- | :--- | :--- | :--- |
| R1 | **Portafolio empresarial de Meta** con **verificación de empresa** | Operar en producción con límites normales | La verificación tarda días: riesgo de calendario, no de código |
| R2 | **App en Meta for Developers** (tipo Business) con el producto **WhatsApp** | Credenciales, webhooks, permisos | Un `app_id` por entorno (pruebas/producción) |
| R3 | **WhatsApp Business Account (WABA)** + **Phone Number ID** | Destino de los envíos | El número **no** puede estar registrado en la app de WhatsApp (y por eso **no** es el número del Canal) |
| R4 | **Número dedicado** capaz de recibir OTP (SMS o voz) | Registro del número en la WABA | Recomendado número nuevo; nunca el personal |
| R5 | **App Secret** | Validar la firma de los webhooks | Secreto: solo `.env`, jamás en repo |
| R6 | **Verify Token** propio (cadena que elegimos) | Handshake del webhook | Secreto de baja criticidad, igual va al `.env` |
| R7 | Permisos `whatsapp_business_messaging` / `whatsapp_business_management` con **acceso avanzado** (App Review) | Enviar a números reales | Con acceso estándar solo se escribe a números de prueba |
| R8 | **Método de pago** en la WABA | Enviar plantillas (costo por mensaje) | Sin pago, solo mensajes de servicio gratuitos dentro de ventana |

### 3.2 Token: qué tipo, dónde vive, cómo se usa

- **D-01:** usar **token de usuario de sistema (System User Access Token)** de larga duración, **no**
  el token temporal de 24 h del panel: el proceso residente no puede depender de un refresco manual.
- **D-02:** el token **nunca** entra al repo, ni a la línea de comandos, ni al ledger, ni a los logs.
  Vive **solo** en el `.env` (nombres en §5.4) y se lee con `os.getenv` **al usarlo**, con carga
  perezosa y `override=False` — el patrón ya probado en `src/core/buzon_telegram.py`.
- **D-03:** **fail-closed**: si falta el token o el `phone_number_id`, la publicación **no se
  intenta** y el post queda `error` con causa `credencial_ausente`; no se degrada a «simulado» en
  silencio (el simulado es un flag explícito `--simulado`, como en el buzón).
- **D-04:** rotación documentada (revocar el token del system user y reemitir); el mensaje de error
  nombra **la variable**, jamás el valor.
- **D-05:** toda llamada HTTP sale por **un único cliente** (`src/systems/whatsapp/cliente_cloud.py`)
  con timeout, reintentos con backoff solo en transitorios (5xx, 429 con `Retry-After`) y redacción
  de cabeceras en cualquier log.

### 3.3 Verificación (webhook) y firma

- **D-06:** el `GET /webhook` responde al handshake comparando `hub.mode == "subscribe"` y
  `hub.verify_token` **en tiempo constante**; devuelve `hub.challenge` como **texto plano**. Token
  incorrecto → `403` y registro del intento (sin el valor).
- **D-07:** todo `POST` se acepta **solo** si `X-Hub-Signature-256` valida el HMAC‑SHA256 del **cuerpo
  crudo** con el App Secret (`hmac.compare_digest`). Se valida **antes** de parsear JSON; sin firma
  válida → `401` y descarte.
- **D-08 (estructural):** el ecosistema hoy **no abre puertos** (Telegram va por long polling). La
  Cloud API **no tiene long polling** para estados: `sent`/`delivered`/`read`/`failed` llegan **solo
  por webhook**. Por eso:
  - **v1 = envío sin webhook**: el resultado se conoce por la respuesta síncrona (`200` + `wamid`, o
    error con código). Se guarda el `wamid` y **no** se afirma entrega.
  - **v2 = webhook** con relay HTTPS (túnel) o endpoint tras proxy; ahí sí se registran estados.
    Abrir puertos es **decisión explícita de Jeremy**, no un efecto colateral.

### 3.4 Límites y cuotas a respetar en el diseño

| Límite | Valor de referencia | Cómo lo absorbe el diseño |
| :--- | :--- | :--- |
| Largo del **cuerpo de texto** | ~4096 caracteres | Validación en la entrada; si excede → causa `texto_largo` (no se parte en silencio: un post es una unidad) |
| **Caption** de imagen | ~1024 caracteres | Se valida aparte del texto libre |
| **Imagen** | JPEG/PNG, ≤ ~5 MB (recomendado < 1 MB) | Validación por **bytes reales**, no por extensión; rechazo con causa |
| **Documento** | ≤ ~100 MB | Fuera de alcance v1 |
| **Límite de mensajería** (destinatarios únicos / 24 h) | Escalones por calidad (p. ej. 1K → 10K → 100K → ilimitado) | Tope propio en configuración **más bajo** que el de Meta (margen de seguridad) |
| **Throughput** | ~80 msg/s por defecto | Irrelevante para un post: se envía de a uno, sin paralelismo |
| **Calidad del número** | verde/amarillo/rojo; rojo reduce el límite | Un post por vez, con opt‑in, sin ráfagas |
| **Cuota de Graph API** | por app/WABA | Reintentos con backoff; **nunca** reintentos en 4xx de política |

### 3.5 Ventana de mensajería (24 h) — la restricción que define el producto

- **Dentro de la ventana de 24 h** desde el **último mensaje del usuario** se pueden enviar mensajes
  **de sesión** (texto libre/imagen) sin plantilla.
- **Fuera de la ventana** solo **plantillas aprobadas** (categorías tipo *marketing*, *utility*,
  *authentication*), con **precio por mensaje** según país/categoría, y **opt‑in** demostrable para
  marketing.
- **D-09:** un «post» de difusión cae **casi siempre fuera de la ventana** → en Ruta B el post se
  implementa como **plantilla aprobada** (o *utility* si es informativo) y el sistema **no** intenta
  forzar mensajes de sesión. Sin plantilla aprobada el post queda `bloqueado` con causa
  `sin_plantilla_aprobada`: **nunca** se degrada a texto libre.
- **D-10:** el contenido dentro de una plantilla solo varía en sus **variables**; si el post es muy
  variable, Ruta A (asistida) es la única que lo admite tal cual.

### 3.6 Medios: cómo viaja la imagen

- **D-11:** subir la imagen con `POST /{phone_number_id}/media` (multipart) y enviar el mensaje
  referenciando el **`media.id`** devuelto. **No** se publica la imagen en una URL pública (evita
  hosting, fugas y dependencias). Los medios en Meta tienen vida útil limitada: no se cachean
  indefinidamente.
- **D-12:** la imagen se guarda **localmente** (`shared/media/whatsapp/<hash>.<ext>`), se **revalida**
  al enviar (existe, tipo, tamaño) y se le **quita EXIF** (GPS/autores) antes de subir: un post
  público no debe filtrar metadatos del autor.

### 3.7 Alternativas evaluadas y por qué se descartan

| Alternativa | Veredicto | Motivo |
| :--- | :--- | :--- |
| Librería no oficial de WhatsApp Web para automatizar el Canal | **BLOQUEADA** | Viola los ToS de Meta; riesgo de ban del número; prohibido por las reglas del ecosistema |
| Automatizar la app con ADB / automatización de UI | **BLOQUEADA** | Frágil, no auditable, misma zona gris de ToS |
| Publicar solo a mano, sin sistema | Descartada como producto | Sin cola, sin trazabilidad, sin auditoría: no es lo pedido |
| **Canal espejo en Telegram** (Bot API ya integrada) | **Complemento aceptado** | La Bot API sí publica en un canal; sirve de espejo y de registro del post |
| Cloud API 1‑a‑1 a lista opt‑in | **Ruta B válida** | 100 % oficial; no es un Canal, es difusión |

---

## 4. Tareas por fases

**Convención:** cada tarea tiene ID estable (`T-<fase>.<n>`), un entregable verificable y el rol que la
ejecuta. **Ninguna fase se abre sin cerrar la anterior.** Los roles son los del SSOT vigente
(`programador`, `documentador`, `investigador-ia`, `control-costos`, `arquitecto-ecosistema`);
**no se crea rol nuevo** (ver `T-1.6`).

### Fase 0 — Gate de viabilidad (BLOQUEANTE, sin código)

| ID | Tarea | Entregable | Rol | Evidencia / criterio |
| :--- | :--- | :--- | :--- | :--- |
| **T-0.1** | Confirmar en la **documentación oficial** de Meta si un **Canal** admite publicación por API y si la Cloud API expone Grupos | Anexo A de este documento: tabla «capacidad → sí/no → enlace oficial → fecha» | `investigador-ia` | Cada fila con enlace oficial y fecha; **cero** afirmaciones sin fuente |
| **T-0.2** | Verificar contra la **cuenta real** los 8 activos R1–R8 (§3.1) | Checklist R1–R8 con estado (`ok`/`falta`/`en trámite`) y **sin valores** de credenciales | `arquitecto-ecosistema` | Ningún token/secret en el entregable |
| **T-0.3** | Decisión **GO** de ruta: **A** (asistida), **B** (Cloud API 1‑a‑1), **A+B** | Sección «DECISIÓN» firmada por Jeremy en este documento | Jeremy + `arquitecto-ecosistema` | Ruta escrita; si es «ninguna», el plan se cierra aquí |
| **T-0.4** | Fijar parámetros de producto: número dedicado, si se **abre puerto** para webhook v2, quién aprueba, país/idioma de precios | Bloque de parámetros en `config_whatsapp.json` (valores, no secretos) | `arquitecto-ecosistema` | Parámetros explícitos; nada «por defecto» implícito |

**Gate G0:** sin `T-0.3` no se abre la Fase 1. Si la ruta es solo A, las tareas `[B]` quedan fuera de
alcance (no se implementan «por si acaso»).

### Fase 1 — Andamiaje estructural

| ID | Tarea | Entregable | Rol | Evidencia / criterio |
| :--- | :--- | :--- | :--- | :--- |
| **T-1.1** | Crear `src/systems/whatsapp/` con módulos de **responsabilidad única** (`config.py`, `modelo.py`, `cola.py`, `validador.py`, `cliente_cloud.py`, `transporte.py`, `worker.py`, `cli.py`) y docstrings que digan qué **no** hacen | Paquete con `__init__.py` y esqueletos sin lógica | `programador` | `ruff check` limpio; una responsabilidad por módulo |
| **T-1.2** | Registrar el sistema en `shared/ontologia_ecosistema.md` (activos: `./src/systems/whatsapp`, medios en `./shared/media/whatsapp`) | Ontología actualizada | `documentador` | Entrada presente; `gen_indice_docs --check` OK |
| **T-1.3** | Añadir el **DDL** de las tablas nuevas en `src/core/init_db.py` (único lugar con esquema): `whatsapp_posts` (con `clave` UNIQUE de idempotencia), `whatsapp_envios`, `whatsapp_plantillas` | `crear_tablas()` extendido con `CREATE TABLE IF NOT EXISTS` | `programador` | `python -m src.core.init_db` crea todo; sin migraciones destructivas |
| **T-1.4** | `config_whatsapp.json` **sin secretos** (topes, límites, rutas, flags, plantilla por defecto) + cargador **fail-soft** con defaults en código | Config + cargador | `programador` | Config ausente/corrupta ⇒ defaults del código, nunca «sin topes» |
| **T-1.5** | Runbook `shared/RUNBOOK_WHATSAPP.md`: **nombres** de variables (jamás valores), comandos, códigos de salida, diagnóstico | Runbook con ficha YAML | `documentador` | Ficha válida; índice regenerado |
| **T-1.6** | **Decisión de gobernanza:** la publicación es un **worker determinista sin LLM**, no un rol ⇒ **no** se toca `config_roles_modelos.json` ni su candado | Párrafo de decisión en este doc + nota en la ontología | `arquitecto-ecosistema` | `python -m src.core.test_candado_ssot` en verde (SSOT intacto) |

### Fase 2 — Entrada del post (texto y/o imagen)

| ID | Tarea | Entregable | Rol | Evidencia / criterio |
| :--- | :--- | :--- | :--- | :--- |
| **T-2.1** | CLI de encolado: `python -m src.systems.whatsapp.cli encolar` con `--texto "…"` o `--texto-archivo <ruta>`, más `[--imagen <ruta>] [--caption "…"]` | CLI con códigos de salida (0/2/3/4) | `programador` | Encola `borrador` y devuelve `creada: true/false` + `id` |
| **T-2.2** | `validador.py`: texto ≤ límite, caption ≤ límite, **magic bytes** de imagen (JPEG/PNG), tamaño, normalización NFKC, recorte, rechazo de caracteres de control | Función pura `validar_post()` con causas tipadas | `programador` | Pruebas con imágenes falsas en `tmp_path`; sin red |
| **T-2.3** | Ingesta por **Telegram** en el buzón: comando de sistema `/post` (texto) y `/post` con foto (descarga del media a `shared/media/whatsapp/`) | Extensión acotada de `src/core/buzon_telegram.py` + `buzon_ordenes.py` | `programador` | El buzón **sigue sin ejecutar shell**: solo handlers de un **dict cerrado**; `/rol` intacto |
| **T-2.4** | Idempotencia: `clave = sha256(texto_normalizado + hash_imagen)` con ventana de dedupe configurable | Columna `clave` UNIQUE + `encolar()` idempotente | `programador` | Dos envíos idénticos ⇒ `creada: false` y el mismo `id` (patrón `buzon_cola`) |
| **T-2.5** | Almacén de medios seguro: nombre por hash, `Path.resolve()` + verificación de prefijo (anti‑traversal), `.gitignore`, retención | `almacen_medios.py` + entrada en `.gitignore` | `programador` | Prueba con `..\\..\\` rechazada; ningún medio en git |
| **T-2.6** | Acuse inmediato al recibir el post («recibido, en borrador») reutilizando el notificador existente | Mensaje corto por Telegram | `programador` | Acuse ≤ 1 mensaje, sin contenido sensible |

### Fase 3 — Transporte (Ruta A asistida / Ruta B Cloud API)

| ID | Tarea | Entregable | Rol | Evidencia / criterio |
| :--- | :--- | :--- | :--- | :--- |
| **T-3.1** | Interfaz `Transporte` (Protocol): `publicar(post) -> ResultadoEnvio`; la cola **no** conoce implementaciones | `transporte.py` | `programador` | Dos implementaciones intercambiables; la cola no ramifica por ruta |
| **T-3.2** | `cliente_cloud.py`: auth por cabecera, timeout, reintentos con backoff solo en 5xx/429, clasificación de errores de Meta (política vs transitorio), redacción de cabeceras | Cliente único de salida HTTP | `programador` | HTTP mockeado: un 4xx de política **no** se reintenta |
| **T-3.3** | `[B]` Envío real: texto, imagen (`POST /{phone_number_id}/media` → `media.id` → mensaje) y plantilla | `TransporteCloud` | `programador` | `200` guarda `wamid`; error guarda código + causa traducida |
| **T-3.4** | `TransporteAsistido` (Ruta A): arma el «paquete de publicación» (texto final + ruta de imagen + checklist) y lo entrega por Telegram/CLI; deja el post en `pendiente_publicacion_manual` | Implementación + comando `paquete --id N` | `programador` | Sin red: publicable copiando y pegando en la app |
| **T-3.5** | Modo `--simulado`: no llama a la red, cierra `simulado` con costo 0 | Flag en CLI/worker | `programador` | Prueba de humo a costo cero documentada en el runbook |
| **T-3.6** | `[B, solo si T-0.4 abre puerto]` Webhook v2: `GET` handshake + `POST` con HMAC‑SHA256 del cuerpo crudo, idempotencia por `wamid`, registro de estados | `webhook.py` + prueba de firma inválida | `programador` | Firma inválida ⇒ `401`; handshake correcto ⇒ `challenge` en texto plano |

### Fase 4 — Plantillas, ventana de 24 h y precios

| ID | Tarea | Entregable | Rol | Evidencia / criterio |
| :--- | :--- | :--- | :--- | :--- |
| **T-4.1** | Registro local de plantillas aprobadas (`whatsapp_plantillas`): nombre, idioma, categoría, estado, variables | Tabla + CLI `plantillas listar` | `programador` | Una plantilla `rechazada` nunca se usa |
| **T-4.2** | Regla de ventana: función pura `puede_enviar_sesion(ultimo_mensaje_usuario_ts)`; fuera de ventana ⇒ solo plantilla; sin plantilla ⇒ `bloqueado` | `ventana.py` + pruebas | `programador` | Casos límite (23 h 59 m, 24 h 01 m) cubiertos |
| **T-4.3** | Tabla de precios SSOT `precios_whatsapp.json` (país/categoría, con fecha de vigencia) y cálculo de costo por post | JSON + `calcular_costo()` | `control-costos` | Precio sin fecha de vigencia ⇒ error, no default silencioso |
| **T-4.4** | Registrar el gasto en `finops_log` (`sistema='whatsapp'`) con clave de idempotencia en `finops_claves` | Escritura idempotente | `control-costos` | Un post cuenta **una** vez, aunque se reintente |
| **T-4.5** | Topes propios por post y por día en `config_whatsapp.json`, comprobados **antes** de enviar | Bloqueo con causa `tope_*` | `programador` | Tope agotado ⇒ `bloqueado`, sin llamada a la red |

### Fase 5 — Aprobación humana y publicación

| ID | Tarea | Entregable | Rol | Evidencia / criterio |
| :--- | :--- | :--- | :--- | :--- |
| **T-5.1** | Máquina de estados explícita: `borrador → aprobado → enviando → publicado` y desvíos `error`, `bloqueado`, `descartado`, `pendiente_publicacion_manual`, `simulado` | `modelo.py` con transiciones válidas y rechazo del resto | `programador` | Transición inválida ⇒ excepción tipada, sin escritura |
| **T-5.2** | Aprobación: `cli aprobar --id N` y `/aprobar N` por Telegram **solo** desde el chat de la allowlist; una orden por post (sin aprobación en lote) | Comando + handler cerrado | `programador` | Un `id` inexistente o ya publicado no cambia de estado |
| **T-5.3** | Worker residente / una pasada: toma `aprobado`, envía por el transporte configurado y cierra; proceso **único** con PID y negativa a correr con profundidad > 0 (patrón buzón) | `worker.py` | `programador` | Segundo proceso ⇒ rc 3; profundidad > 0 ⇒ rc 2 |
| **T-5.4** | Cierre con `wamid`/causa + aviso por Telegram del resultado; sin webhook **no** se afirma entrega | Cierre + aviso | `programador` | El mensaje dice «enviado» o «error (causa)», nunca «entregado» sin webhook |
| **T-5.5** | Política de reintentos: 5xx/429 con backoff y tope de intentos; un `error` de política **no** se reintenta y exige decisión humana | `reintentos.py` | `programador` | Un error de plantilla/política queda terminal |

### Fase 6 — Observabilidad y auditoría

| ID | Tarea | Entregable | Rol | Evidencia / criterio |
| :--- | :--- | :--- | :--- | :--- |
| **T-6.1** | Logs por `logging_config` con **redacción** (`redactar_linea`); el cuerpo del post no se escribe completo en logs | Logger del sistema | `programador` | Prueba que busca el token y el texto completo en el log ⇒ no aparecen |
| **T-6.2** | Auditoría de secretos del paquete nuevo con `src/systems/radar/audit_secrets.py` y verificación de que la barrera **F2** sigue bloqueando lectura de `.env` | Informe de auditoría | `arquitecto-ecosistema` | 0 hallazgos; F2 en verde (`python -m src.core.barrera_comandos --autoprueba`) |
| **T-6.3** | Reporte de publicaciones (éxito/error por causa, costo del mes) desde SQLite | `cli reporte` | `control-costos` | Coincide con `finops_log` del mes |

### Fase 7 — Pruebas y QA (la evidencia que cierra el proyecto)

| ID | Tarea | Entregable | Rol | Evidencia / criterio |
| :--- | :--- | :--- | :--- | :--- |
| **T-7.1** | `test_*.py` **junto al paquete** (`src/systems/whatsapp/test_*.py`): validador, idempotencia, estados, ventana, clasificación de errores, transporte simulado con HTTP mockeado | Suite de pruebas | `programador` | `pytest -q` verde; **ninguna** prueba toca red ni llaves |
| **T-7.2** | Pruebas de seguridad: fallo cerrado sin credenciales y **no impresión** del token (captura de logs y de `str(exc)`) | Pruebas dedicadas | `programador` | Sin credenciales ⇒ `error/credencial_ausente`; el token no aparece |
| **T-7.3** | Gate de calidad: `ruff check .`, `pytest -q`, `python -m src.core.qa_verificador`, `python -m src.core.gen_indice_docs --check` | Salida de los cuatro comandos | `programador` | Los cuatro en rc 0, pegados como evidencia |
| **T-7.4** | Prueba de humo a costo cero (`--simulado`) documentada paso a paso | Sección del runbook | `documentador` | `creada: true`, estado `simulado`, costo 0, `pendientes: 0` |

### Fase 8 — Operación y cierre

| ID | Tarea | Entregable | Rol | Evidencia / criterio |
| :--- | :--- | :--- | :--- | :--- |
| **T-8.1** | Autoarranque **opcional** del worker (`scripts/registrar_whatsapp_autoarranque.ps1`, patrón del buzón, `-RunLevel Limited`, `-Estado`, `-Quitar`) | Script idempotente | `programador` | Registrar dos veces **reemplaza**, no duplica |
| **T-8.2** | Retención: logs en `config_retencion_logs.json` y purga de medios con la política acordada | Config + purga | `programador` | Un medio vencido no se reutiliza (falla cerrado) |
| **T-8.3** | Runbook final con diagnóstico de errores frecuentes (token inválido, permiso insuficiente, fuera de ventana, plantilla inexistente, destinatario no entregable) | Runbook §diagnóstico | `documentador` | Cada error: síntoma → causa → acción, sin valores de secretos |
| **T-8.4** | Bitácora en `docs/bitacora_cline/` y entrada en `BACKLOG.md` de lo que quede abierto | Bitácora + backlog | `documentador` | Fichas válidas; índice regenerado |
| **T-8.5** | Auditoría de cierre del arquitecto (estructura + seguridad) y entrega al Admin | Informe | `arquitecto-ecosistema` | Checklist de §7 completo, con evidencia |

---

## 5. Arquitectura de entrada del post (encajada en el ecosistema existente)

### 5.1 Principio rector

**Un solo camino de entrada, dos salidas posibles.** La entrada reutiliza lo que ya existe y está
probado (buzón de órdenes + Telegram long polling + CLI), y la salida queda detrás de una **interfaz**
(`Transporte`) para que Ruta A y Ruta B convivan sin duplicar cola, aprobación ni auditoría.

### 5.2 Flujo (texto)

```
[Jeremy]
  ├─ Telegram (texto y/o foto)  ─┐
  └─ CLI local (--texto/--imagen)─┤
                                 ▼
                    ┌────────────────────────────┐
                    │ ENTRADA (guardrails)       │
                    │ · allowlist del chat       │
                    │ · /post = handler CERRADO  │  ← nunca shell
                    │ · validador (tipo/tamaño)  │
                    │ · idempotencia por hash    │
                    └─────────────┬──────────────┘
                                  ▼
                    ┌────────────────────────────┐
                    │ COLA (SQLite) whatsapp_posts│
                    │ estado: borrador           │
                    └─────────────┬──────────────┘
                                  ▼
                    ┌────────────────────────────┐
                    │ APROBACIÓN HUMANA          │
                    │ cli aprobar --id N         │
                    │ /aprobar N (allowlist)     │
                    └─────────────┬──────────────┘
                                  ▼
                    ┌────────────────────────────┐
                    │ WORKER determinista (sin LLM│
                    │ proceso único) + topes +    │
                    │ regla de ventana de 24 h    │
                    └─────────────┬──────────────┘
                                  ▼
              ┌───────────────────┴────────────────────┐
              ▼                                        ▼
  ┌─────────────────────────┐            ┌────────────────────────────┐
  │ A · TransporteAsistido  │            │ B · TransporteCloud        │
  │ paquete + aviso; se     │            │ media → mensaje/plantilla  │
  │ publica en la app       │            │ wamid / error de Meta      │
  └────────────┬────────────┘            └─────────────┬──────────────┘
               └──────────────────┬──────────────────────┘
                                  ▼
                    ┌────────────────────────────┐
                    │ CIERRE + AVISO + FINOPS    │
                    │ estado, causa, costo       │
                    │ finops_log(sistema=whatsapp)│
                    └────────────────────────────┘
```

### 5.3 Encaje con lo existente (qué se reutiliza, qué se toca y qué no)

| Pieza existente | Se reutiliza | Se modifica | Por qué |
| :--- | :--- | :--- | :--- |
| `buzon_ordenes.py` + `buzon_telegram.py` | Long polling, allowlist, PID único, acuses, notificador | **Sí, mínimo**: dict cerrado de comandos de sistema (`/post`, `/aprobar`) | Es la entrada natural de Jeremy; el dict cerrado impide que el buzón se vuelva un shell |
| `buzon_cola.py` | Patrón de idempotencia por clave y estados | No | Se copia el **patrón**, no la tabla: los posts son otra entidad |
| `init_db.py` | Único lugar con DDL | **Sí**: 3 tablas nuevas con `IF NOT EXISTS` | La regla del ecosistema no admite esquema en otro sitio |
| `config_roles_modelos.json` (SSOT) | — | **No** | No hay rol nuevo: el candado y su sello quedan intactos (`T-1.6`) |
| `guardrails_llm.py` | Solo si en el futuro se reescribe el copy con LLM | No en v1 | v1 no llama a ningún LLM: publicar es determinista y gratis |
| `qa_verificador.redactar_linea` | Redacción de logs | No | Ya resuelve «no filtrar secretos al log» |
| `presupuesto.py` + `finops_log` | Contabilidad y topes | **Sí**: filas con `sistema='whatsapp'` | Un post con costo debe verse en el mismo reporte del mes |
| `barrera_comandos.py` (F2) | Bloqueo de lectura de `.env`/llaves | **No** | Es la barrera que protege este mismo plan |
| `radar/audit_secrets.py` | Auditoría de secretos | No | Se corre sobre el paquete nuevo |
| `scripts/registrar_buzon_autoarranque.ps1` | Patrón de autoarranque | Se **clona** el patrón | No se toca el del buzón |

### 5.4 Variables de entorno (solo NOMBRES; ningún valor en este documento)

| Variable | Obligatoria | Uso |
| :--- | :--- | :--- |
| `WHATSAPP_TOKEN` | Sí `[B]` | Token del system user (autorización de las llamadas) |
| `WHATSAPP_PHONE_NUMBER_ID` | Sí `[B]` | Identificador del número emisor |
| `WHATSAPP_WABA_ID` | Sí `[B]` | Cuenta de negocio (plantillas, métricas) |
| `WHATSAPP_APP_SECRET` | Solo `[B v2]` | Validación HMAC de webhooks |
| `WHATSAPP_VERIFY_TOKEN` | Solo `[B v2]` | Handshake del webhook |
| `ECOSISTEMA_WHATSAPP_DB` | No | Ruta de la cola (default en `shared/db/`) |
| `ECOSISTEMA_WHATSAPP_SIN_DOTENV` | No | `1` apaga la carga del `.env` (pruebas y CI) |

**Reglas de secretos (no negociables):** `.env` obligatorio, cero hardcoding, cero valores en
argumentos de línea de comandos, cero valores en ledger/logs/docs, y **prohibido leer o imprimir el
`.env`** en cualquier sesión de agente (la barrera F2 aborta el despacho).

### 5.5 Guardrails del sistema nuevo

| Guardrail | Implementación | Falla en cerrado |
| :--- | :--- | :--- |
| Solo el dueño puede publicar | Allowlist de chat (`TELEGRAM_CHAT_ID`) + `--id` local | Chat ajeno ⇒ se ignora y se registra `id_hash`, nunca el texto |
| Nada se publica sin aprobación | `borrador` no es enviable por el worker | Sin `aprobar` no hay envío |
| Sin shell desde la cola | Handlers en dict cerrado; sin `subprocess` salvo el relanzado del worker | Comando desconocido ⇒ no hace nada |
| Sin secretos en claro | `.env` + `os.getenv` al usar + `redactar_linea` | Falta credencial ⇒ `error/credencial_ausente` |
| Idempotencia | `clave` UNIQUE por hash del post | Duplicado ⇒ no se reenvía |
| Topes de gasto | `config_whatsapp.json` + `finops_claves` | Tope agotado ⇒ `bloqueado` |
| Ventana de 24 h | `ventana.py` + plantillas aprobadas | Fuera de ventana sin plantilla ⇒ `bloqueado` |
| Medios seguros | Hash + verificación de prefijo + EXIF fuera | Ruta inválida o tipo no permitido ⇒ rechazo |
| Trazabilidad | Estados + `wamid` + causa + costo | Sin `wamid` no se declara publicado |

---

## 6. Riesgos y políticas de Meta

| # | Riesgo | Prob. | Impacto | Mitigación en el plan |
| :--- | :--- | :--- | :--- | :--- |
| K1 | **No existe API de publicación de Canales** (el supuesto del encargo es falso) | Alta | Alto | `T-0.1` antes de codificar; Ruta A como camino principal; el plan **no** promete lo imposible |
| K2 | **Ban/restricción del número** por envíos no solicitados | Media | **Crítico** | Opt‑in demostrable, un post por vez, tope propio, cero ráfagas, cero listas compradas |
| K3 | **Plantilla rechazada** o recategorizada a *marketing* (más caro) | Media | Medio | Revisión previa de redacción; `whatsapp_plantillas` con estado; bloqueo si no está aprobada |
| K4 | **Fuera de la ventana de 24 h** ⇒ el envío falla | Alta | Medio | Regla explícita `T-4.2`; nunca degradar a texto libre |
| K5 | **Costo por mensaje** no previsto (marketing por país) | Media | Medio | `precios_whatsapp.json` con vigencia + `finops_log` + topes propios |
| K6 | **Verificación de empresa** y App Review tardan | Alta | Medio (calendario) | `T-0.2` temprano; Ruta A no depende de eso |
| K7 | **Webhook requiere puerto público** (rompe el diseño «sin puertos») | Alta | Medio | v1 sin webhook; v2 con túnel y **decisión explícita** de Jeremy |
| K8 | **Fuga de token** en logs, comandos o repo | Baja | **Crítico** | `.env` + lectura perezosa + redacción + auditoría `T-6.2` + barrera F2 |
| K9 | **Automatización no oficial** del Canal (tentación de atajo) | Media | **Crítico** | Prohibición escrita en §3.7 y en el runbook; cualquier PR que la introduzca se rechaza |
| K10 | **Doble publicación** por reintento | Media | Medio | Idempotencia por hash + clave en `finops_claves` |
| K11 | **Datos personales en el post** (imagen con rostros/menores) | Media | Alto | Aviso en el flujo de aprobación + EXIF fuera + criterio de contenido en el runbook |
| K12 | Cambio de política/precios de Meta a mitad del proyecto | Media | Medio | Precios con fecha de vigencia; capacidades verificadas en `T-0.1`, no memorizadas |

**Políticas de Meta que el diseño respeta explícitamente:** opt‑in previo para mensajes de marketing,
prohibición de contenido engañoso o restringido, prohibición de automatizar clientes no oficiales,
categorización honesta de plantillas, y uso de un número propio y verificado.

**Punto de bloqueo (política del rol):** si en cualquier momento se propone usar una librería no
oficial o automatizar la app para publicar en el Canal, este plan se declara **BLOQUEADO** y se
detiene la implementación hasta decisión de Jeremy.

---

## 7. Criterios de aceptación

Un criterio se cumple **solo con evidencia ejecutada** (comando + salida), nunca por afirmación.

### 7.1 De la fase 0 (viabilidad y decisión)

- **CA-01** El Anexo A existe, cita documentación **oficial** de Meta con fecha, y responde de forma
  explícita: ¿un Canal admite publicación por API? ¿la Cloud API expone Grupos?
- **CA-02** El checklist R1–R8 está completo y **no contiene valores** de credenciales.
- **CA-03** La sección DECISIÓN tiene ruta elegida (A / B / A+B) y fecha. Sin ella, el proyecto no avanza.

### 7.2 De estructura y gobernanza

- **CA-04** `src/systems/whatsapp/` existe con módulos de responsabilidad única y `ruff check .` en rc 0.
- **CA-05** `python -m src.core.init_db` crea las 3 tablas; el DDL vive **solo** en `init_db.py`.
- **CA-06** `python -m src.core.test_candado_ssot` en verde: el SSOT de roles/modelos **no** cambió.
- **CA-07** `shared/ontologia_ecosistema.md` registra el sistema y `gen_indice_docs --check` da rc 0.
- **CA-08** Existe `shared/RUNBOOK_WHATSAPP.md` con ficha YAML válida y **cero** valores de secretos.

### 7.3 De entrada del post

- **CA-09** `cli encolar --texto "…"` deja un `borrador` y devuelve `id`; repetir el mismo post
  devuelve `creada: false` con el mismo `id` (idempotencia).
- **CA-10** `cli encolar --texto "…" --imagen <jpg>` valida por **magic bytes**; un `.exe` renombrado a
  `.jpg` se rechaza con causa clara.
- **CA-11** Un post enviado por Telegram desde el chat de la allowlist entra a la cola y recibe acuse;
  un chat ajeno **no** entra y se registra solo `id_hash`.
- **CA-12** El buzón sigue **sin ejecutar shell**: un comando desconocido no ejecuta nada
  (`test_buzon_ordenes.py` y `test_buzon_telegram.py` en verde).

### 7.4 De publicación y ventana

- **CA-13** Sin credenciales, el envío **no** se intenta: estado `error`, causa `credencial_ausente`,
  y el mensaje nombra la variable, no el valor.
- **CA-14** Un post en `borrador` **nunca** se envía; solo `aprobado` llega al transporte.
- **CA-15** Fuera de la ventana de 24 h sin plantilla aprobada ⇒ `bloqueado/sin_plantilla_aprobada`,
  sin llamada a la red (HTTP mockeado que cuenta llamadas).
- **CA-16** Un `200` guarda `wamid` y cierra `publicado`; un 4xx de política cierra `error` **sin**
  reintento; un 5xx reintenta hasta el tope y luego `error`.
- **CA-17** Ruta A produce un paquete publicable (texto + ruta de imagen) y deja el post en
  `pendiente_publicacion_manual` sin tocar la red.

### 7.5 De seguridad y costos

- **CA-18** Ninguna prueba, log ni salida contiene el token: prueba dedicada que busca el valor en
  logs y en `str(exc)` ⇒ 0 apariciones.
- **CA-19** `python -m src.systems.radar.audit_secrets` ⇒ 0 hallazgos en el paquete nuevo.
- **CA-20** `python -m src.core.barrera_comandos --autoprueba` en verde (F2 sigue bloqueando `.env`).
- **CA-21** Cada post publicado o fallido deja **una** fila en `finops_log` (`sistema='whatsapp'`) y el
  total del mes coincide con `python -m src.core.presupuesto reporte`.
- **CA-22** Tope por post o por día agotado ⇒ `bloqueado/tope_*` y **cero** llamadas a la red.

### 7.6 De operación

- **CA-23** `worker --una-pasada --simulado` cierra `simulado` con costo 0 y `pendientes: 0`.
- **CA-24** Segundo worker simultáneo ⇒ rc 3; worker con profundidad > 0 ⇒ rc 2.
- **CA-25** El autoarranque registrado dos veces **reemplaza** (no duplica) y `-Estado` lo reporta.
- **CA-26** `pytest -q`, `ruff check .`, `python -m src.core.qa_verificador` y
  `python -m src.core.gen_indice_docs --check` en rc 0, con la salida pegada en la bitácora.

---

## 8. Orden de ejecución, alcance de cambios y qué NO se toca

### 8.1 Camino crítico

```
T-0.1 → T-0.2 → T-0.3 (GATE) → T-0.4
      → F1 (T-1.1 … T-1.6)
      → F2 (T-2.1 … T-2.6)
      → F3 (T-3.1, T-3.2, T-3.4, T-3.5)  ── Ruta A publicable aquí
      → F4 (T-4.1 … T-4.5)
      → F5 (T-5.1 … T-5.5)
      → F6 / F7 / F8
      [B] T-3.3 y T-3.6 solo si la ruta B esta aprobada
```

**Hito 1 (valor mínimo):** F1+F2+F3(A)+F5 → el sistema ya entrega posts listos y trazables.
**Hito 2 (automatización oficial):** F4+T-3.3 → envío por Cloud API 1‑a‑1 con plantilla y costo.
**Hito 3 (entrega verificable):** T-3.6 → estados reales por webhook (si se abre puerto).

### 8.2 Archivos que este plan **autoriza** crear o tocar (cuando se implemente)

| Archivo / ruta | Tipo de cambio |
| :--- | :--- |
| `src/systems/whatsapp/**` (nuevo) | Paquete nuevo + sus `test_*.py` |
| `src/core/init_db.py` | Añadir DDL (sin tocar las tablas existentes) |
| `src/core/buzon_telegram.py`, `src/core/buzon_ordenes.py` | Dict cerrado de comandos de sistema (`/post`, `/aprobar`) |
| `src/core/config_buzon.json` | Flags de los comandos nuevos (sin secretos) |
| `shared/media/whatsapp/` (nuevo, ignorado por git) | Medios de los posts |
| `shared/RUNBOOK_WHATSAPP.md` (nuevo), `shared/ontologia_ecosistema.md`, `INDICE.md` | Documentación |
| `scripts/registrar_whatsapp_autoarranque.ps1` (nuevo) | Autoarranque opcional |
| `.gitignore` | Ignorar medios y archivos de estado |

### 8.3 Lo que este plan **NO** toca (candados)

- **`.env` / archivos de llaves:** ni leerlos, ni imprimirlos, ni versionarlos. Ningún secreto es
  necesario para este plan.
- **`src/core/config_roles_modelos.json` y su sello:** intactos (no hay rol nuevo ⇒ no hay que
  re-sellar con `candado_ssot`).
- **`src/core/barrera_comandos.py`:** no se relaja ninguna regla; la barrera F2 queda como está.
- **La vía única de despacho** (`delegacion`/`runner`) y el cortacircuito de profundidad.
- **La regla de genealogía** y el perímetro de escritura fuera del proyecto.
- **Sin dependencias nuevas obligatorias:** el envío HTTP puede hacerse con `requests`/`httpx`, ya
  presentes en `requirements.txt`; cualquier otra requiere justificación del arquitecto.

---

## Anexo A — Verificación de capacidades (a completar en `T-0.1`)

| Capacidad a verificar | ¿Soportado? | Fuente oficial | Fecha |
| :--- | :--- | :--- | :--- |
| Publicar en un **Canal** de WhatsApp vía API | *pendiente* | *pendiente* | *pendiente* |
| Enviar a **Grupos** vía Cloud API | *pendiente* | *pendiente* | *pendiente* |
| Enviar **texto** 1‑a‑1 vía Cloud API | *pendiente* | *pendiente* | *pendiente* |
| Enviar **imagen** (media id) vía Cloud API | *pendiente* | *pendiente* | *pendiente* |
| **Plantillas** y categorías vigentes | *pendiente* | *pendiente* | *pendiente* |
| **Precios** por mensaje (país/categoría) | *pendiente* | *pendiente* | *pendiente* |
| Límites de **mensajería** y calidad del número | *pendiente* | *pendiente* | *pendiente* |
| Ventana de servicio de **24 h** | *pendiente* | *pendiente* | *pendiente* |
| Firma `X-Hub-Signature-256` del webhook | *pendiente* | *pendiente* | *pendiente* |

> Este anexo **no se completa de memoria**: lo llena `investigador-ia` con enlaces oficiales y fecha.
> Hasta que esté completo, cualquier afirmación de capacidad es **no verificada** y no habilita código.

---

## DECISIÓN (a firmar por Jeremy — `T-0.3`)

| Campo | Valor |
| :--- | :--- |
| Ruta elegida | ☐ A (asistida) ☐ B (Cloud API 1‑a‑1) ☐ A+B ☐ Ninguna (se archiva el plan) |
| Número dedicado para WABA | *pendiente* |
| ¿Se abre puerto para webhook v2? | ☐ Sí ☐ No |
| Quién aprueba los posts | *pendiente* |
| Fecha de la decisión | *pendiente* |

---

**Estado del plan:** completo como **plan**. No se implementó código, no se tocaron secretos y no se
modificó el SSOT. La ejecución queda a la espera del **gate G0** (`T-0.3`).
