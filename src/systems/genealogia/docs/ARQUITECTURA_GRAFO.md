---
tipo: referencia
estado: vigente
fecha: 2026-12-06
tema: Arquitectura del grafo de genealogia
resumen: Circuito de pensamiento en LangGraph (StateGraph) del sistema de genealogia.
---

# Arquitectura del Circuito de Genealogía (Grafo de Pensamiento)

> Autor: `arquitecto-ecosistema` (por delegación del Admin). Fecha: 2026-12-06.
> Fuente de verdad del circuito: `src/systems/genealogia/grafo_genealogia.py`.

## 1. ¿Qué es "el circuito de pensamiento"?
Es un **StateGraph de LangGraph**: un grafo dirigido en el que cada nodo es un paso de
razonamiento y un **State** viaja de nodo en nodo. El **alcance** de cada nodo (es decir,
*hasta dónde puede revisar*) queda definido por **qué campos del State lee**. No es un
"circuito eléctrico": es un pipeline de datos con puntos de control.

## 2. Diagrama (inicio → fin, con el alcance de cada nodo)

```mermaid
flowchart TD
    START([START]) --> admision
    admision["<b>admision</b><br/>lee: input_file<br/>escribe: sha256, categoria, raw_text"] --> transcripcion
    transcripcion["<b>transcripcion</b><br/>lee: categoria, input_file<br/>escribe: raw_text, bionic_request_id<br/>[interrupt si MANUSCRITO]"] --> rama_paterna
    transcripcion --> rama_materna
    rama_paterna["<b>rama_paterna</b> (STUB)<br/>lee: raw_text<br/>escribe: propuestas=[]"] --> auditor
    rama_materna["<b>rama_materna</b> (STUB)<br/>lee: raw_text<br/>escribe: propuestas=[]"] --> auditor
    auditor["<b>auditor</b> (auditor_homonimos)<br/>lee: propuestas<br/>valida: ninguna propuesta IA con QUAY 3"] --> aprobacion
    aprobacion["<b>aprobacion</b> (HITL)<br/>[interrupt final]"] --> FIN([END])
```

## 3. Alcance real por nodo ("hasta dónde puede revisar cada red")

| Nodo | Lee del State | Escribe | ¿Puede revisar cada dato? |
| :--- | :--- | :--- | :--- |
| `admision` | `input_file` | `sha256`, `categoria`, `raw_text` | Solo el archivo de entrada. |
| `transcripcion` | `categoria`, `input_file` | `raw_text`, `bionic_request_id` | El texto crudo. Se detiene (HITL) si es manuscrito. |
| `rama_paterna` | `raw_text` | `propuestas` (hoy: `[]`) | **No.** Es un STUB: aún no revisa nada. |
| `rama_materna` | `raw_text` | `propuestas` (hoy: `[]`) | **No.** Es un STUB: aún no revisa nada. |
| `auditor` | `propuestas` | `logs` | **Solo las propuestas**, no el `raw_text`. Valida QUAY ≤ 2. |
| `aprobacion` | — | `aprobado` | Nada: es una compuerta humana (HITL). |

**Respuesta directa a la pregunta:** hoy **no**, cada red NO revisa cada dato.
El flujo es lineal (fan-out paterno/materno → fan-in al auditor) y los nodos `rama_*`
son marcadores vacíos. Para que "cada nodo revise cada dato" hay que **implementar la
lógica de las ramas** y/o **ampliar el alcance del auditor** (pasarle `raw_text` y la
fuente para cotejo cruzado), o bien introducir un bucle de verificación.

### 3.1 Verificación contra el Modelo de Datos (`ontologia.py`)

El "modelo" (ontología de datos) declara entidades e invariantes. Esta matriz responde
la duda central: **¿qué dato del modelo produce cada nodo y qué nodo lo verifica?**

| Entidad / campo del modelo | Invariante | Produce | Verifica | ¿Se cumple en el flujo real? |
| :--- | :--- | :--- | :--- | :--- |
| `FuenteDocumental.categoria` | — | `admision` | — | Sí (deriva del nombre del archivo). |
| `FuenteDocumental.sha256` | Integridad de la fuente | `admision` | — | Se calcula; nadie lo re-coteja aguas abajo. |
| `CategoriaFuente.MANUSCRITO` | Requiere HITL | `admision` | `transcripcion` (interrupt) | Sí. |
| `EventoGenealogico.tipo` | Dominio {BIRT,BAPM,MARR,DEAT} | — (rama_*) | pydantic | No hay nodo que construya eventos. |
| `EventoGenealogico.quay` | IA ≤ QUAY 2 | — (rama_*) | `auditor` | **No**: el auditor nunca recibe propuestas. |
| Cronología DEAT ≥ BIRT | `validar_cronologia` | — | pydantic | Solo si el nodo construye el objeto. |
| `PropuestaActa.homonimos_alertados` | Alertar homónimos | — | — | **No**: nadie lo lee (nombre engañoso). |
| `PropuestaActa.nombre_archivo_propuesto` | Norma 6 (regex) | — | pydantic | Solo al construir la propuesta. |
| `marcar_inferencia_ia()` | IA ≠ PROBADO | — | — | **Nunca se invoca** (función huérfana). |

**Veredicto del modelo:** el circuito *declara* un modelo rico en invariantes (QUAY,
cronología, homónimos, Norma 6) pero **ningún nodo lo ejerce sobre datos reales**,
porque los únicos nodos que construirían `PropuestaActa` (`rama_paterna`/`rama_materna`)
son stubs. Hay seguridad "de papel" (modelo) pero no seguridad "de flujo" (nodos).


## 4. ¿Cómo se llama este tipo de auditoría?

El diseño del nodo `auditor` (produce uno → verifica otro → aprueba un humano) tiene
nombre formal. No es un invento del proyecto:

- **Maker–Checker** (a.k.a. **four-eyes principle** / **separación de deberes**):
  un componente produce y OTRO verifica. Es exactamente `transcripcion`/`rama_*`
  (maker) → `auditor` (checker).
- **Human-in-the-Loop (HITL)**: la compuerta final `aprobacion` (los `interrupt`).
- **Independent Verification & Validation (IV&V)** / **N-version programming**:
  las ramas `rama_paterna` y `rama_materna` procesan en paralelo e independiente y
  luego se reconcilian en el auditor.
- **Identity resolution / homonym disambiguation (record linkage)**: lo que el
  nombre `auditor_homonimos` promete (desambiguar homónimos). Hoy solo valida QUAY.
- Si varios nodos se revisaran entre sí, sería **multi-agent debate / cross-examination**
  o **defense in depth** (verificación por capas).

Conclusión: **sí tiene forma y nombre**; no hay que inventarlo. El patrón correcto aquí
es **Maker–Checker + HITL**, con **IV&V** en las ramas.

## 5. Hallazgos y correcciones (auditoría 2026-12-06)

| # | Hallazgo | Severidad | Estado |
| :- | :--- | :--- | :--- |
| 1 | `llamar_bionic_seguro` ignoraba su parámetro `model` (forzaba `tier="low"`): degradación silenciosa de modelo. | Alta | **Corregido** (`guardrails_llm.py` + `config_guardrails_llm.json`, fail-closed). |
| 2 | El grafo pedía `resultado["request_id"]` inexistente → `KeyError`. | Alta | **Corregido** (`.get`). |
| 3 | `init_db.py` apuntaba a `src/db` (inexistente); el grafo usa `shared/db` → `no such table: finops_log`. | Alta | **Corregido** (SSOT `shared/db` + auto-esquema en `registrar_costo`). |
| 4 | Nodos `rama_paterna`/`rama_materna` son stubs (no revisan datos). | Media | **Pendiente** (requiere lógica genealógica; decisión del Arquitecto). |
| 5 | El `auditor` no ve el `raw_text` (alcance limitado a `propuestas`). | Media | **Pendiente** (ampliar alcance o bucle de verificación). |
| 6 | **Compuerta de seguridad MUERTA:** con `rama_*` como stubs, `propuestas` siempre es `[]`; `auditor` hace `return {"logs": [...]}` sin fallar → el bloqueo QUAY 3 nunca se ejerce. *(Verificado en vivo: el gate aislado sí bloquea; por el grafo no.)* | **Crítica** | **Pendiente** |
| 7 | `marcar_inferencia_ia()` no se invoca en ningún nodo: la invariante "IA ≠ QUAY 3" no se aplica al crear propuestas. | Alta | **Pendiente** |
| 8 | `auditor_homonimos` no desambigua homónimos (el nombre promete más que el comportamiento). | Media | **Pendiente** |
| 9 | El `State` no registra sus tipos (`CategoriaFuente`) para msgpack: LangGraph avisa "unregistered type" (se bloqueará con `LANGGRAPH_STRICT_MSGPACK`). | Baja | **Pendiente** |


## 6. Recomendaciones
1. Implementar la revisión real en `rama_paterna`/`rama_materna` (fan-out con `raw_text`).
2. Ampliar el alcance del `auditor` para cotejar propuestas contra el `raw_text`/fuente.
3. Mantener el patrón **Maker–Checker + HITL**: nunca permitir que un nodo IA se
   auto-apruebe (ya cubierto por el bloqueo de QUAY 3).

4. **Aplicar `marcar_inferencia_ia()` al construir cada `PropuestaActa`** (validación en origen),
   no solo en el auditor. La regla "IA ≠ PROBADO" debe fallar en el *maker*, no depender del *checker*.
5. **El auditor debe fallar-cerrado ante `propuestas` vacías** cuando la ruta esperaba propuestas:
   hoy solo registra un log y continúa. Un `[]` no probado NO debe llegar a `aprobacion`.
6. **Renombrar o implementar `auditor_homonimos`**: si no desambigua homónimos, llamarlo
   `auditor_quay` (nombre = comportamiento). Un nombre que promete más de lo que hace es deuda técnica.
7. **Registrar `CategoriaFuente` (y demás tipos del State) en `allowed_msgpack_modules`** para
   eliminar el aviso de tipo no registrado de LangGraph (se bloqueará con `LANGGRAPH_STRICT_MSGPACK`).

> **Fe de errata:** esta sección **corrige** la recomendación 3 anterior. El bloqueo de QUAY 3
> en `auditor` NO está "cubierto" en el flujo real: es **código muerto** mientras `rama_*` sean
> stubs (ver hallazgo #6). La frase "ya cubierto por el bloqueo de QUAY 3" era incorrecta.

