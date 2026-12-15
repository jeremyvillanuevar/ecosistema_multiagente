---
tipo: bitacora
estado: vigente
fecha: 2026-12-15
tema: Encargo 35c (S2.29c): lecciones antes de la purga
resumen: Paso semántico antes de purgar (un párrafo por versión con LLM, tope US$ 0,02, fail-closed), genealogía fuera, idempotencia por claves y backfill del 6-dic movido a la etapa anterior MVP.
---

# Bitácora — Encargo 35c (S2.29c)

## Tarea

Dos entregables del encargo `35c_S2.29c_lecciones_purga.md` (camino directo, agente hoja, **sin
agy** por indicación del encargo):

1. **Corregir el backfill del 6-dic.** Los 8 despachos sin cierre del 6-dic estaban en la sección
   **S2.11**, que es posterior: la primera versión S2.x con commit es S2.10 (12-dic) y S2.11 se
   cerró el 13-dic. Ahora se asignan a la **etapa anterior que el changelog nombra** (`MVP`, que
   hoy dice «MVP en `main`»), con sección propia antes de S2.11 y su celda `Corridas`.
2. **Paso semántico antes de la purga** (`src/core/lecciones_purga.py`): agrupa los despachos a
   purgar por versión del changelog, arma un extracto limpio por grupo (redactado y acotado:
   errores, comandos que fallaron, cortes por iteraciones/tope, reintentos y respuesta final) y
   pide al LLM **un párrafo corto por versión**, escrito en `docs/archivo_despachos.md` bajo
   «### Lecciones (IA, revisar)» y marcado como inferencia. Genealogía fuera, idempotente por
   conjunto de claves, tope US$ 0,02 por purga y **fail-closed**: si el modelo falla o el costo
   se pasa del tope, `--aplicar` no borra nada.

## Archivos

- `src/core/lecciones_purga.py` (nuevo) y `src/core/test_lecciones_purga.py` (nuevo).
- `src/core/retencion_logs.py` (`--solo-lecciones`, paso semántico antes de `aplicar` y JSON).
- `src/core/config_retencion_logs.json` (`tope_costo_lecciones_usd`, `max_caracteres_extracto`,
  `max_tokens_salida_lecciones`).
- `src/core/archivo_despachos.py` (sección `MVP`, `escribir_lecciones`/`claves_lecciones`, orden
  de la etapa anterior primero, despachos antes del bloque de lecciones y subtítulos con aire).
- `src/core/test_archivo_despachos.py` (criterio de versión por fecha y bloque de lecciones).
- `docs/archivo_despachos.md` (8 líneas movidas a `MVP` + lecciones reales).
- `shared/ESTADO_PROYECTO.md` (fila `MVP`, `Corridas` de S2.11 a 0 y evidencia de S2.29c).
- `INDICE.md` (regenerado), `BACKLOG.md` (una línea), bitácora y su línea en el índice.

## Pruebas antes y después

| Momento | pytest | ruff |
| :--- | :--- | :--- |
| Línea base `360f1c3` | 660 passed, 1 skipped (65,0 s) | limpio |
| Tras el cambio | 676 passed, 1 skipped (64,9 s) | limpio |

- 16 pruebas nuevas: 14 de `test_lecciones_purga.py` (extracto, genealogía, seco, una llamada por
  versión, idempotencia, costo real, `finops_log` con `sistema='lecciones'`, fail-closed por
  modelo roto / respuesta vacía / tope, y la CLI) y 2 de `test_archivo_despachos.py` (versión por
  fecha de commits y orden despacho/lecciones).
- Todas usan `tmp_path`, un **LLM simulado** (cero llamadas reales en pytest) y la base temporal

## Paso semántico: corrida real única

`& .venv\Scripts\python.exe -m src.core.retencion_logs --solo-sin-cierre --solo-lecciones`
(después de pytest en verde; no borra nada).

- Grupos purgables por la regla de sin cierre: 8 (16 archivos, 8,99 MB). Al modelo: **6**.
  Fuera por genealogía: `38f586ccf56d` (línea ya omitida) y `jeremy` (rol `consulta-genealogia`).
- Versión de todos: `MVP` (son del 6-dic, anteriores al primer cierre S2.x).
- Costo estimado: **US$ 0,000164**. Costo real registrado: **US$ 0,000091** (tokens 1252/129 en
  `finops_log`, `sistema='lecciones'`, agente `lecciones-purga`, clave
  `lecciones-purga:mvp:<huella>`; el reporte no lo cuenta dos veces porque NO es el espejo
  `agentes`).
- Modelo: se pidió `@preset/ejecutor-cohere-fp8` (allowlist intacta) y OpenRouter reportó
  `deepseek/deepseek-v4.1-flash-1017` como modelo real del preset.
- Segunda corrida idéntica: «Lecciones MVP: ya hay lecciones» (no volvió a llamar ni a escribir).

Párrafo generado (texto real, en `docs/archivo_despachos.md#mvp`):

> En estas corridas se evidenció un patrón de fallos en comandos de PowerShell (rutas con barras
> invertidas, expresiones de búsqueda y operaciones de git) que obligaron a reintentar varias
> veces hasta completar los entregables. La causa probable fue el escapado y la sintaxis de las
> consultas, no el razonamiento del agente. Además, una corrida con rol no registrado terminó en
> error por límite de créditos: se solicitaron más tokens de los disponibles. Las demás
> finalizaron con envío verificado tras los reintentos.

## Plan en seco (para Nexo)

`& .venv\Scripts\python.exe -m src.core.retencion_logs --solo-sin-cierre` (sin `--aplicar`):

- Archivos: 201 · purgables: 16 (8,99 MB) · conservados: 185 (66,38 MB).
- Modo `solo-sin-cierre`: 9 grupos sin cierre, 16 archivos purgables (los 8 grupos del 6-dic).
- Lecciones: 8 grupos, 6 al modelo y 2 de genealogía; **US$ 0,000164** estimados; sin llamada al
  modelo. El `--aplicar --solo-sin-cierre` de Nexo encontrará las lecciones ya hechas (no vuelve a
  llamar) y borrará los 16 archivos.

## Revisión con agy

**Omitida por indicación del encargo** («Sin agy»). No se ejecutó `agy` ni el script de revisión.
Tabla de hallazgos: no aplica.

## Decisiones y correcciones durante la implementación

- **Backfill:** `_version_para_fecha` devuelve la etapa anterior (`MVP`) cuando el despacho es
  anterior al primer cierre S2.x; las secciones sin versión S2.x se ordenan **antes** de S2.11.
  El changelog gana una fila `MVP (etapa anterior a S2.11)` para su celda `Corridas`, y la de
  S2.11 queda en 0.
- **Fail-closed en la CLI:** `--aplicar` escribe las lecciones primero; si devuelven `error`, se
  imprime el plan y se sale con código 1 **sin borrar**. `--solo-lecciones` permite generar las
  lecciones sin purgar (lo que pidió el encargo para la corrida real).
- **Costo:** se registra con `sistema='lecciones'` y no con el espejo `agentes` (que el reporte
  excluye porque es el mismo dinero del ledger): así el gasto se ve sin doble conteo.
- **Material:** un grupo sin eventos legibles en su `out.json` no se envía al modelo (no hay nada
  que resumir); las pruebas viejas de la CLI no tocan la red por esta regla.

## Dependencias nuevas

Ninguna. Solo stdlib y módulos del repo (`archivo_despachos`, `guardrails_llm`, `finops_agentes`,
`init_db`, `qa_verificador`, `retencion_logs`).

## Costo estimado

Corrida directa (sin despachos hijos ni agy) más la corrida real del paso semántico
(US$ 0,000091): ~US$ 0,04.

## Pendientes para Jeremy

- El texto de las lecciones es **inferencia de un modelo**: conviene revisarlo antes de confiar
  en él (así lo marca el propio bloque).
- Al abrir S2.30, actualizar `version_vigente` en `src/core/config_archivo_despachos.json` y
  añadir su fila al changelog (el archivo crea la sección sola en el primer cierre).

  que redirige `conftest.py`: los archivos y la base reales quedan intactos.
