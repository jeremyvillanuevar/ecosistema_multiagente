---
tipo: bitacora
estado: vigente
fecha: 2026-12-20
tema: F3 procedencia del modelo del lado de OpenRouter
resumen: Compuerta del paso 0 positiva medida en vivo: el alias @preset/ejecutor-cohere-fp8 resuelve a deepseek/deepseek-v4.1-flash-1017 (Cohere, fp8); cliente inyectable, fail-closed y pruebas sin red.
---

# F3 · Procedencia del modelo del lado de OpenRouter — el alias deja de ser opaco

## 1. Tarea

F1 separó la evidencia `verificada` (`run_result`/`agent_event`) de la `declarativa`
(`origen=forzado`, cuyo `MATCH` es tautológico). F2 midió que el payload del hook `PreToolUse`
**no trae** el modelo, así que la sesión de escritorio no se puede verificar por esa vía. F3 ataca
el problema desde el otro lado: preguntarle a **OpenRouter** cuál fue el modelo real detrás del
alias `@preset/ejecutor-cohere-fp8`.

El encargo traía una **compuerta obligatoria** (paso 0): si no existe un endpoint que resuelva el
modelo real, hay que detenerse sin implementar nada.

## 2. Compuerta del paso 0 — **POSITIVA** (medida, no supuesta)

Se probó contra la API real de OpenRouter (solo lectura), no contra la documentación sola:

| Vía | Endpoint | Resultado medido |
| :--- | :--- | :--- |
| (a) id de generación → modelo que la sirvió | `GET /api/v1/generation?id=<id>` | **200** con `data.model`, `data.provider_name`, `data.total_cost`, `data.preset_id` y `data.provider_responses[].model_permaslug` |
| (b) slug de preset → modelo configurado | `GET /api/v1/presets/<slug>` | **200** con `data.designated_version.config.model` y `config.provider` (`only`, `quantizations`, `allow_fallbacks`) |

Contraste de rutas (para no confundir «existe» con «todo da 401/404»): un endpoint inventado
devuelve **404**, y ambos endpoints reales devuelven **401** sin llave y **200** con la llave del
propósito `pruebas-juez`. Sin `?id=` el de generación responde
`400 {"message":"id: Invalid input: expected string, received undefined"}`, que confirma el
contrato del parámetro.

Honestidad sobre la fuente: la **guía de presets** documenta cómo *usar* un preset como modelo,
pero **no** documenta un endpoint de lectura de presets; (b) se midió en vivo, no se leyó en la
documentación. La página de docs no se pudo descargar desde este entorno (la conexión se cortó),
así que la evidencia es la respuesta real de la API, no una cita de la guía.

## 3. Llamada real (autorizada y acotada)

Una sola completion de **1 token** con la llave del propósito `pruebas-juez`, para documentar el
contrato de (a) con un id verdadero:

- `POST /api/v1/chat/completions` con `model: "@preset/ejecutor-cohere-fp8"`, `max_tokens: 1`
  → **200**, `id = gen-1797729777-lDewyVfaOjQc9UTPO30z`, `model = deepseek/deepseek-v4.1-flash-1017`,
  `provider = Cohere`, `usage.cost = 1.71e-06`.
- `GET /api/v1/generation?id=gen-1797729777-lDewyVfaOjQc9UTPO30z` → **404** en la consulta
  inmediata y **200** unos 12 s después (`model = deepseek/deepseek-v4.1-flash-20261017`,
  `provider_name = Cohere`, `total_cost = 1.71e-06`, `preset_id = 46ae7429-…`).
- **Costo total de F3 en red: US$ 0.00000171.** Las lecturas de `presets` y `generation` no
  tienen costo. La llave nunca se imprimió ni se escribió en ningún archivo.

## 4. Hallazgo principal

El alias `@preset/ejecutor-cohere-fp8` **no es un modelo**: es un preset que apunta a
`deepseek/deepseek-v4.1-flash-1017` con proveedor **solo Cohere**, cuantización **fp8** y
`allow_fallbacks: false`. Es decir: el nombre del preset describe al proveedor y la cuantización,
no la familia del modelo, y hasta hoy nadie lo había medido desde el repositorio. Con esto, la
pregunta «¿qué modelo se cobró?» ya tiene una respuesta externa y barata (vía (b), sin gastar
tokens).

## 5. Qué se implementó

1. `src/core/procedencia_openrouter.py` (nuevo):
   - `ClienteOpenRouter` **inyectable** en sus tres piezas (`transporte`, `obtener_clave`,
     `timeout`): las pruebas no tocan la red ni leen la llave.
   - La llave se obtiene **solo** con `llaves_proposito.leer_llave` (nunca hardcodeada, nunca
     desde `.env` aquí, nunca impresa) y vive únicamente en la cabecera de la petición.
   - `resolver_preset` (alcance `configurado`) y `resolver_generacion` (alcance `servido`):
     dos cosas distintas que **no se confunden**, porque un preset puede cambiar de modelo sin
     que cambie el alias.
   - **Fail-closed**: 401/402/408/429/502/503 (y 404/otros), JSON inválido o vacío, campo
     `model` ausente, timeout, red caída, llave ausente o propósito desconocido → `verificado=False`
     con `motivo`; **jamás** `verificado` por defecto.
   - Sin dependencias nuevas (`urllib` de la biblioteca estándar), sin daemon, sin estado y sin
     escrituras: solo lectura. No invoca un modelo (`chat/completions`), así que la allowlist de
     `guardrails_llm` no aplica.
   - CLI coherente con `procedencia_reporte`: `--modelo`, `--generacion`, `--json`, `--check`.
2. `src/core/test_procedencia_openrouter.py` (nuevo): 80 pruebas, **sin red**.
3. `src/core/procedencia_reporte.py`: integración mínima como `--modelo-real <ref>` (opt-in). El
   camino por defecto sigue **sin red** y sus pruebas siguen en verde (2 pruebas nuevas).

## 6. Decisiones (y lo que NO se tocó)

- **`salud.py` no se tocó**: su invariante es «NO usa red» y meterle una consulta externa la
  rompería. La resolución queda disponible por CLI, que es donde se pide a propósito.
- **No se escribe en `logs/model_provenance.jsonl`**: `gate_modelos.clasificar_evidencia` no
  conoce un `origen` nuevo y devolvería `sin_evidencia` para un registro que **sí** es evidencia.
  Añadirlo exige tocar `gate_modelos` (fuera del alcance de F3) → anotado en `BACKLOG.md`.
- **Redacción más estricta**: el `redactar` del módulo nuevo cubre `Bearer <token>` y tokens
  `sk-…`, que el patrón de `procedencia_reporte` dejaba pasar (la brecha **B9** del backlog). Se
  arregló aquí, no en el módulo ajeno, para no cambiar el comportamiento de un archivo que no era
  de este encargo.

## 7. Pruebas y evidencia de la compuerta local

```text
pytest src/core/test_procedencia_openrouter.py            -> 80 passed
pytest src/core/test_procedencia_reporte.py
       + test_procedencia_openrouter.py + test_salud.py   -> 118 passed
ruff check (los 4 archivos tocados)                       -> All checks passed
```

Casos cubiertos por las pruebas nuevas: respuesta con modelo real → `verificada` (preset y
generación); 401/402/408/429/502/503/404/500 → `sin_evidencia` con motivo y código; JSON inválido,
vacío, lista o `null` → no rompe; `config.model`/`model` ausente o en blanco → no se da por
verificado; timeout, `URLError` y conexión reiniciada → no rompe; sin llave / propósito
desconocido → no rompe; **la llave no aparece** en la salida, en el JSON ni en los errores
(incluso cuando el servicio la repite en su mensaje de error); CLI `--json`/`--check` con rc 0 y
rc 1; `Resolucion()` por defecto es fail-closed.

Verificación en vivo de la herramienta (sin gasto, solo lecturas):

```text
python -m src.core.procedencia_openrouter --modelo "@preset/ejecutor-cohere-fp8"
  EVIDENCIA: verificada · MODELO REAL: deepseek/deepseek-v4.1-flash-1017
  ALCANCE: configurado (fuente openrouter_preset) · PROVEEDORES PERMITIDOS: Cohere
  CUANTIZACIONES: fp8 · FALLBACKS: prohibidos          -> rc 0

python -m src.core.procedencia_openrouter --generacion gen-1797729777-lDewyVfaOjQc9UTPO30z --json --check
  {"verificado": true, "evidencia": "verificada", "modelo_real": "deepseek/deepseek-v4.1-flash-20261017",
   "alcance": "servido", "proveedor_real": "Cohere", "costo_usd": 1.71e-06, ...}   -> rc 0
```

## 8. Revisión con agy (20-dic-2026, hora de Lima)

La corrida la hizo la sesión raíz porque el despacho hijo murió con un **402** de créditos de
OpenRouter antes de llegar al paso 4 del circuito.

| Dato | Valor medido |
| :--- | :--- |
| Código de salida | **0** (revisión completada) |
| Duración | **133 s** |
| Hallazgos | **6** |
| Cuota Gemini | 5 h al **93 % → 91 %** |

Filtrado de cada hallazgo contra el código real (pasos 4-6 de `.cline/rules/flujo_autonomo.md`):
**5 reales, corregidos**; **1 descartado** con motivo.

| # | Hallazgo | Veredicto | Corrección aplicada |
| :-- | :--- | :--- | :--- |
| 1 | `obtener` solo captura `OSError`; un `http.client.HTTPException` (`IncompleteRead`, `BadStatusLine`) se escapa del transporte y rompe el contrato «nunca lanza por red» | **Real** | Se captura también `http.client.HTTPException` (módulo importado) y devuelve `Respuesta(None, {}, motivo)` con el nombre del tipo |
| 2 | `transporte_urllib` deja el `HTTPError` sin cerrar: lee `error.read()` sin `close()` | **Real** | `try/finally` con `error.close()`; se conserva el contrato «un `HTTPError` es una respuesta, con su código y su cuerpo» |
| 3 | `quote(slug)` usa `safe='/'` por defecto y `slug_de_preset` no rechaza `/` ni `..`: `@preset/../credits` podría pedir otra ruta autenticada | **Real** | `urllib.parse.quote(slug, safe="")` **y** `slug_de_preset` devuelve `None` si el slug trae `/` o `..` (sin hacer ninguna petición) |
| 4 | `verificar` con un `generacion_id` de solo espacios lo toma por verdadero (no cae a la vía del preset) y `resolver_generacion` pierde el `declarado` | **Real** | `strip()` y el vacío se trata como ausente; el `declarado` original se conserva con `dataclasses.replace` (la dataclass es frozen) |
| 5 | `formatear` imprime `proveedores` y `cuantizaciones` **sin** `redactar()`, a diferencia de `a_dict()` | **Real** | `redactar()` aplicado a cada elemento de las dos tuplas |
| 6 | `_textos` hace `str(item).strip()` sin comprobar `isinstance(item, str)`, así que un `null` de la API se cuela como `"None"` | **Real** | Se exige `isinstance(item, str)` antes de convertirlo; los `null` y los no-textos se descartan |
| — | «`shared/db/*.db-shm`/`.db-wal` entran al diff» | **Descartado** | Esos archivos están **sin rastrear** (`??`), no están en el índice y el commit añade **por nombre**: no entran. Ya registrado como `F2-H3` en `BACKLOG.md` |

Pruebas nuevas que fijan cada corrección (sin red, transporte simulado):

```text
HTTPException (IncompleteRead / BadStatusLine / HTTPException) -> no lanza y da sin_evidencia (3)
HTTPError: el cuerpo se cierra tras leerlo, y también si read() falla             (2)
slug con "/" o ".." -> rechazado sin hacer NINGUNA petición                        (5)
generacion_id vacío o de solo espacios -> cae a la vía del preset                  (4)
--modelo + --generacion conserva el declarado original                             (1)
formatear redacta proveedores y cuantizaciones                                     (1)
_textos ignora null y no-textos / un null no se cuela como "None"                  (6)
```

## 9. Hallazgos nuevos para el backlog

1. **Sufijo de fecha distinto entre fuentes**: el preset dice `deepseek/deepseek-v4.1-flash-1017`
   y el registro de la generación dice `deepseek/deepseek-v4.1-flash-20261017`. Comparar por
   igualdad exacta daría un MISMATCH falso: si algún día se compara, hay que normalizar el sufijo.
2. **`/generation` no es consistente al instante**: 404 inmediato → 200 a los ~12 s. Quien use la
   vía (a) debe reintentar o aceptar `sin_evidencia`.
3. **`guardrails_llm` descarta el id de generación**: `_resultado` no devuelve `data["id"]`, así
   que la vía (a) no se puede usar desde `llamar_llm_seguro` sin tocar ese módulo.
4. **El ledger no admite todavía esta fuente**: hace falta un `origen` nuevo (p. ej.
   `openrouter`) en `gate_modelos.clasificar_evidencia` para que un registro resuelto por esta vía
   se cuente como `verificada` y no como `sin_evidencia`.
5. **Cierre automático vs. compuerta de push** (medido en F2 y reconfirmado aquí): ver `F2-H5` en
   `BACKLOG.md`.

## 10. Cierre

- Bitácora: este archivo. Código: `src/core/procedencia_openrouter.py`,
  `src/core/test_procedencia_openrouter.py` y el `--modelo-real` de
  `src/core/procedencia_reporte.py` (+ sus pruebas).
- `BACKLOG.md`, `shared/ESTADO_PROYECTO.md` y `docs/archivo_despachos.md` al día.
- Correcciones de la revisión de agy aplicadas (§8): 5 hallazgos reales corregidos con su prueba,
  1 descartado con motivo.
- Commit local (sin push: agente hoja). Coste de F3: US$ 0.00000171 en red; esta sesión de
  correcciones: **US$ 0** (sin llamadas a modelos de pago).

