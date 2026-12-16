---
tipo: auditoria
estado: vigente
fecha: 2026-12-16
tema: Auditoria de perfiles de Cline y modelos por rol
resumen: Los perfiles de Cline son validos pero no optimos: el SSOT declara un alias @preset no auditable, 6 de 8 roles comparten modelo, _tiers es configuracion muerta y falta el candado de hooks.
---

# Auditoría de perfiles de Cline y modelos por rol (16-dic-2026)

Rol: `arquitecto-ecosistema`. Alcance: perfiles de Cline del equipo (`~/.cline`), SSOT de
modelos por rol, catálogo de tiers, allowlist del guardrail y presupuesto por rol.
Método: lectura de la configuración real (llaves redactadas, nunca impresas) + ledger FinOps
+ log de procedencia. No se modificó ningún archivo de configuración: los cambios propuestos
son propuestas, y tocar `config_roles_modelos.json` exige la vía de despacho autorizada y su
sello (`src/core/candado_ssot.py`).

## 1. Configuración observada

### 1.1 Perfiles de Cline (`~/.cline/data/settings/providers.json`, version 1)

| proveedor | modelo configurado | actualizado | observación |
|---|---|---|---|
| openrouter | `@preset/ejecutor-cohere-fp8` | 2026-12-16 | `lastUsedProvider`; apiKey guardada (73 car.) |
| cline | `cline-free/nemotron-3.5-super-vl` | 2026-12-06 | sin uso desde el 6-dic; no está en la allowlist |
| deepseek | `deepseek-flash` | 2026-12-16 | único perfil con proveedor nativo distinto |

`modes: {}` (sin modos personalizados de Cline). Perfil por propósito
`~/.cline-perfiles/pruebas-juez`: solo `openrouter` con el mismo preset y **sin llave
guardada**, que es lo correcto según `src/core/config_llaves.json`.

`global-settings.json`: `autoUpdateEnabled=true`, `telemetryOptOut=false`,
`tools.web_search.enabled=true`. No hay ningún archivo de hooks en el repo (`.cline/hooks*.json`)
ni en el perfil del usuario: lo único que existe es el log interno
`~/.cline/data/logs/hooks.jsonl`, que registra cada `tool_call`/`tool_result` pero no bloquea
nada.

Límite de esta auditoría: no se inspeccionó la base de la aplicación de escritorio
(`~/.cline/data/db/sessions.db`), así que un hook definido solo desde la UI no se descarta;
lo verificado es que el repo y el perfil de la CLI no declaran ninguno.


### 1.2 SSOT de modelos por rol (`src/core/config_roles_modelos.json`)

| rol | provider/model | prioridad | presupuesto (US$/iter) |
|---|---|---|---|
| despachador | openrouter / `@preset/ejecutor-cohere-fp8` | max | `_otros` 0.05/60 |
| arquitecto-ecosistema | openrouter / `@preset/ejecutor-cohere-fp8` | max | 0.08/100 |
| programador | openrouter / `@preset/ejecutor-cohere-fp8` | mid | 0.12/120 |
| documentador | openrouter / `@preset/ejecutor-cohere-fp8` | mid | `_otros` 0.05/60 |
| investigador-ia | openrouter / `@preset/ejecutor-cohere-fp8` | mid | `_otros` 0.05/60 |
| control-costos | openrouter / `@preset/ejecutor-cohere-fp8` | mid | `_otros` 0.05/60 |
| consulta-genealogia | openrouter / `deepseek/deepseek-v4.1-flash` | mid | `_otros` 0.05/60 |
| asistente-escritorio | deepseek / `deepseek-flash` | low | `_otros` 0.05/60 |

`_tiers`: `low`, `mid` y `max` apuntan **los tres** a `deepseek/deepseek-v4.1-flash`.
Allowlist `src/core/config_guardrails_llm.json`: 9 modelos, contiene los 3 usados (paridad
verificada por `src/core/test_paridad_roles_modelos.py`, 51 pruebas en verde hoy).

### 1.3 Evidencia de consumo y procedencia

- `python -m src.core.presupuesto reporte`: 54 filas con costo, **US$ 0.8236**. Por rol:
  programador 0.4469, arquitecto-ecosistema 0.3642, investigador-ia 0.0086, documentador
  0.0010. Por modelo: `@preset/ejecutor-cohere-fp8` US$ 0.8235 (99.99%).
- `logs/model_provenance.jsonl` (3165 líneas): 3142 MATCH, 3 MISMATCH, 16 UNKNOWN,
  4 `no_verificado_por_corte`.
- MISMATCH con costo real: rol `programador`, declarado `@preset/ejecutor-cohere-fp8`,
  real **`anthropic/claude-haiku-5.5`** (`run_result`, US$ 0.02).
- Precios del preset (`src/systems/radar/config_radar.json`): input 0.045, cache 0.0025,
  output 0.27 por 1M.
- Reparto de tokens (encargo del 15-dic): programador 9 942 159 in / 52 035 out por
  US$ 0.0548 → el input efectivo cuesta ~18x menos que la tarifa: **casi todo el input es
  lectura de caché**.

## 2. Diagnóstico

Lo que ya está bien y no hay que tocar: el modelo por rol se **fuerza** con
`delegacion.py --provider/--model` (corrige el incidente de herencia del modelo del padre),
la allowlist es fail-closed, el gate de procedencia distingue MATCH/MISMATCH/UNKNOWN/corte,
el perfil `pruebas-juez` no guarda llave y los topes están calibrados con mediciones reales.

Lo que no es óptimo, por orden de gravedad:

**F1 — El SSOT no garantiza qué modelo corre (crítico).** El modelo declarado de 6 roles es
un alias (`@preset/...`) cuya resolución vive en la UI web de OpenRouter, fuera del repo y
fuera de git. El propio `gate_modelos.py` lo documenta como límite: "no prueba … qué modelo
hay detrás de un `@preset`". Ya ocurrió: 1 MISMATCH real a `anthropic/claude-haiku-5.5` con
US$ 0.02 gastados en un modelo que el rol no declaraba. La afirmación "no hay degradación
silenciosa" hoy vale solo para lo que Cline *informa*, no para lo que el preset resuelve.

**F2 — El riesgo mayor no es el modelo, es la ejecución sin barrera (crítico).** La CLI no
tiene allowlist de comandos, `--auto-approve` es `true` por defecto y **no hay ningún hook
`PreToolUse`** configurado: la única barrera son reglas en prosa. A eso se suma
`web_search` habilitado (superficie de inyección de prompts) y `telemetryOptOut=false`.
Además `hooks.jsonl` guarda en claro, en el perfil del usuario, **entradas y salidas
completas** de cada llamada a herramienta (17 856 líneas): cualquier secreto que pase por un
comando queda escrito ahí.

**F3 — La diferenciación por rol es nominal (alto).** 6 de 8 roles comparten el mismo modelo
y `prioridad` (max/mid/low) es una etiqueta decorativa que no selecciona nada. Resultado: no
existe escalera costo/calidad; el 99.99% del gasto va a un solo modelo y la elección no
distingue entre "auditar arquitectura" y "redactar un README".

**F4 — `_tiers` es configuración muerta (alto).** Los tres tiers apuntan al mismo modelo: el
parámetro `tier=` no puede cambiar comportamiento, y si `deepseek-v4.1-flash` devuelve 429,
402 o 503 (errores documentados en el skill `openrouter`) no hay alterno declarado.

**F5 — Presupuesto incompleto y sin margen (medio).** `por_rol` solo nombra 2 de 8 roles; los
otros 6 caen en `_otros` por defecto, así que un rol nuevo hereda 0.05/60 sin que nadie
decida. Y `tope_usd_por_flujo` 0.20 = 0.08 (raíz) + 0.12 (programador) **exacto**: un tercer
salto es imposible por aritmética, no por política.

**F6 — Sin precios en el SSOT (medio).** El `_comentario` promete "Precios por 1M tokens
(input/output)" y el archivo **no tiene ni un precio**: no se puede calcular costo por
rol/modelo desde el SSOT. El radar sí lo hace (`precios_usd_por_millon`), así que el patrón
existe y aquí falta. Efecto colateral: el reporte FinOps mezcla el namespace del radar
(`curador`, `analista`) con los roles de agente en la misma tabla "Por rol".

**F7 — Deriva de identificadores (bajo).** Los `SKILL.md` declaran
`openrouter/@preset/ejecutor-cohere-fp8` (forma unida) y el SSOT lo parte en provider+model;
`asistente-escritorio` es el único rol con proveedor nativo (`deepseek`/`deepseek-flash`),
cuyo id no está validado contra el catálogo del proveedor y no es el id nativo de DeepSeek.
El perfil `cline-free/nemotron-3.5-super-vl` está huérfano y no figura en la allowlist, así
que tampoco sirve como respaldo invocable.

## 3. Propuestas (ordenadas por retorno)

**P1 — Fijar el modelo efectivo junto al preset (resuelve F1).** En cada rol añadir
`"modelo_efectivo": "<id real>"` y `"preset": "@preset/ejecutor-cohere-fp8"`, y una prueba que
exija que el `model.id` del `run_result` coincida con `modelo_efectivo`. Así el alias deja de
ser un agujero: si el preset cambia en la web, el test falla en cerrado en vez de degradar en
silencio. Cambio gobernado: despacho autorizado + `candado_ssot --sellar`.

**P2 — Escalera de modelos por rol (resuelve F3, con lo que ya está en la allowlist).**
despachador, arquitecto-ecosistema y programador se quedan en el preset (razonamiento y
código); documentador, control-costos e investigador-ia bajan a `deepseek/deepseek-v4.1-flash`
(leer logs, resumir, redactar); consulta-genealogia ya está ahí; asistente-escritorio se
alinea al mismo espacio de ids (`openrouter/deepseek-v4.1-flash`). Efecto esperado: bajar el
costo de los roles de volumen sin tocar los de criterio, y que `prioridad` pase a tener
consecuencia real (o se elimine).

**P3 — Reabrir `_tiers` o borrarlo (resuelve F4).** `low` = flash, `mid` = flash, `max` =
preset con cadena de respaldo declarada (`provider.order` + `allow_fallbacks`). Configuración
idéntica en los tres niveles es peor que no tener tiers.

**P4 — Precios en el SSOT (resuelve F6).** Copiar el patrón del radar:
`"precios_usd_por_millon": {"input": …, "cache": …, "output": …}` por modelo, con prueba de
positividad. Habilita costo por rol calculado, no inferido, y separar en el reporte el
namespace `radar` del de agentes.

**P5 — Endurecer la ejecución (resuelve F2; no es opcional).** `telemetryOptOut: true`; hook
`PreToolUse` con denylist real (la CLI no trae allowlist) para que "agente sin aprobación
humana" tenga barrera y no solo prosa; decidir explícitamente si `web_search` sigue habilitado;
retención/rotación de `hooks.jsonl` por lo que escribe en claro; retirar el perfil `cline`
huérfano o marcarlo como respaldo de emergencia.

**P6 — Presupuesto exhaustivo (resuelve F5).** Que `por_rol` nombre los 8 roles (con prueba de
paridad, igual que el SSOT), de modo que un rol nuevo obligue a decidir tope en vez de heredar
0.05; y subir `tope_usd_por_flujo` a 0.25 si se quiere permitir raíz + 2 saltos, o documentar
que 0.20 es un límite de diseño de 2 saltos.

**P7 — Higiene de contexto (la palanca de costo más grande).** El input:output medido es
~190:1 con ~97% de caché: el gasto no lo manda el tamaño del contexto sino **iteraciones ×
salida**. Acciones: no leer logs completos (usar `--monitor --compacto`), recortar lecturas a
rangos, y atacar el número de iteraciones antes que el precio del token.

## 4. Dictamen

Perfiles **válidos y bien gobernados en el camino crítico** (modelo forzado, allowlist,
procedencia, topes medidos), pero **no óptimos**: la configuración declara una diferenciación
por rol que no existe, mantiene un catálogo de tiers muerto, no puede probar qué modelo corre
detrás del alias y no tiene barrera técnica de ejecución. Prioridad de ejecución: **P5 y P1**
(seguridad y verificabilidad) antes que P2/P3 (optimización de costo), porque sin P1 cualquier
ahorro es incomprobable.


