---
tipo: bitacora
estado: historico
fecha: 2026-12-12
tema: Encargo 10 (S2.6): robustez de la etapa 4
resumen: Piloto del flujo autonomo: robustez de la etapa 4 del radar (compilador de propuestas).
---

# Bitácora — Encargo 10 (S2.6): piloto del flujo autónomo — robustez de la etapa 4 del radar

- **Fecha:** 12-dic-2026
- **Rama:** `semana2`
- **Modo:** autónomo aprobado por Jeremy (preámbulo v2), agente hoja. **Piloto de la Etapa 1.**
- **Nota de continuidad:** la sesión anterior se interrumpió (*aborted by another client*) justo después de que agy
  terminó la revisión. Esta sesión **no rehízo la implementación ni relanzó agy**: retomó en el paso 5 del bucle
  (filtro de hallazgos), con `etapa4_compilador.py` y `test_etapa4_compilador.py` ya modificados y sin commit.

## Tarea
Hacer robusta la etapa 4 (`proponer`): (1) guardar lo ya procesado y pagado aunque falle `chat()` o falte la clave
(`try/finally`); (2) una respuesta ilegible se marca `"error"` con contador de intentos y se reintenta hasta
`MAX_INTENTOS = 3` (y `"propuestas"` del estado cuenta solo las que pasaron `validar_delta`); (3) `parsear_deltas`
tolera corchetes de texto (`[1]`, `[enlace](url)`) antes del arreglo JSON. Después, el bucle del flujo autónomo:
revisión con agy, filtro de hallazgos, pruebas, bitácora, commit y push.

## Archivos
- `src/systems/radar/etapa4_compilador.py` (editado)
- `src/systems/radar/test_etapa4_compilador.py` (2 pruebas nuevas al final; las 17 anteriores intactas)
- `docs/bitacora_cline/10_piloto_robustez_etapa4.md` (este archivo)

## Pruebas antes
- Estado heredado de la sesión interrumpida (implementación de los 3 arreglos ya hecha): **17/17 verdes** en
  `test_etapa4_compilador.py` y `ruff check .` limpio. No se re-midió el suite completo antes de la corrección
  porque la sesión se retomó ya en la fase de filtro (paso 5 del bucle).
- Línea base de la tarea (anotada en la sesión anterior): **1 failed, 274 passed** — solo el fallo previo y ajeno
  del sello (`test_candado_ssot::test_ssot_vigente_coincide_con_el_sello_autorizado`). No se tocó.

## Revisión con agy
- Ejecutada por la sesión anterior con `scripts/revisar_con_agy.ps1` (una sola vez; **no se relanzó**).
- Código de salida: **0** (listo). Duración: **143 s**. Diff revisado: **12 343 caracteres**
  (contra `origin/semana2`, incluye lo no commiteado). Informe: `%TEMP%\agy_review\revision_agy.txt`.
- Cuota antes: Gemini semanal **99 %**, 5 h **97 %**; después: semanal **99 %**, 5 h **96 %** (~1 % de la cuota de 5 h).
- Hallazgos: **2**, ambos en `src/systems/radar/etapa4_compilador.py`.

### Tabla de hallazgos
| Hallazgo (resumen) | Gravedad según agy | Veredicto | Motivo | Acción |
|---|---|---|---|---|
| `extraer_arreglo` descarta el índice final de `raw_decode` y avanza con `pos + 1`, y acepta cualquier `[]`/`[ ]` (checklist Markdown, `[]` dentro de una cadena o de un JSON truncado por `MAX_TOKENS`) devolviendo `[]` en vez de `None`: `proponer` marca como `"leido"` respuestas truncadas o ilegibles y no las reintenta | media | **Real, dentro de alcance** | Verificado contra el código: se reprodujo con `'[{"tipo": "cambio_estado", "campo": []'`, `'["ver []"]'` y `'Checklist:\n- [ ] pendiente'`, que devolvían `[]` (y por tanto «leído», sin reintento). Es exactamente el agujero que deja el arreglo 2 del encargo (respuesta ilegible que nunca se reintenta), así que entra en el alcance | **Corregido** (ver abajo) |
| `resumen["leidos"] += 1` se incrementa antes de comprobar `crudos is None`, así que una respuesta ilegible se cuenta como leída en el resumen (y se re-suma en cada reintento) | baja | **Real, dentro de alcance** | Verificado en las líneas del bucle: el contador subía aunque el reporte quedara `"error"`; el resumen quedaba incoherente con `estado.json` | **Corregido** (ver abajo) |

No hubo hallazgos que descartar ni fuera de alcance en esta revisión: agy no repitió los temas del orden de escritura
de `resolver()`, la exclusividad de `--id`/`--todas` ni el recorte de 5 reportes, que el encargo anticipaba como
posibles «fuera de alcance».

## Correcciones hechas (1 ronda; no hizo falta la 2.ª)
1. **`extraer_arreglo` (hallazgo 1).** Ahora usa `decoder.raw_decode(texto, pos)` y avanza con `pos = texto.find("[", fin)`
   cuando hay `fin`, para no volver a escanear dentro de un arreglo o una cadena ya decodificados. Además, un arreglo
   vacío solo cuenta como respuesta si es exactamente `"[]"` **y** está suelto: el helper nuevo `_dentro_de_estructura`
   (rastrea corchetes/llaves y cadenas, con escapes) descarta el `[]` de un JSON truncado, el de dentro de una cadena
   y el `"- [ ]"` de un checklist Markdown. Resultado: esos casos devuelven `None` → `proponer` los marca `"error"`
   y los reintenta.
   - *Trade-off anotado:* un arreglo vacío con espacios o salto de línea (`"[\n]"`) también se trata como ilegible y se
     reintenta. Se eligió el lado seguro (reintentar cuesta una llamada; darlo por leído sin entenderlo pierde el
     reporte en silencio y no se recupera).
   - *Sugerencia de agy no aplicada:* «priorizar bloques de código `json` si existen». No aporta a los casos verificados
     y añade una heurística frágil; el escaneo por posición ya tolera bloques y texto previo.
2. **`resumen["leidos"]` (hallazgo 2).** El incremento se movió al punto donde el reporte se registra como `"leido"`,
   junto a la escritura en `estado.json`. Una respuesta ilegible ya no suma como leída ni se re-suma en cada reintento.
3. **Pruebas de regresión (2 nuevas, al final; las 17 anteriores sin cambios):**
   - `test_arreglo_vacio_solo_cuenta_si_es_json_suelto`: JSON truncado con `"campo": []`, `[]` dentro de una cadena y
     checklist `- [ ]` → `None`; `[]` suelto en prosa → `[]`.
   - `test_ilegible_no_cuenta_como_leido_en_el_resumen`: respuesta ilegible → `leidos == 0`, estado `"error"`; la
     siguiente respuesta legible → `leidos == 1`.

## Pruebas después
- `pytest src/systems/radar/test_etapa4_compilador.py -q`: **19 passed** (11 originales + 6 del encargo + 2 de regresión).
- `pytest src/systems/radar -q`: **53 passed**.
- `pytest -q`: **1 failed, 276 passed** — solo el fallo previo y ajeno del sello.
- `ruff check .`: **All checks passed!**
- `python -m src.systems.radar.audit_secrets`: «Auditoría completada: No se encontraron secretos evidentes.» (código 0,
  sin `POSIBLE SECRETO`).
- Evidencia de que los arreglos corrigen de verdad: con la versión anterior de `extraer_arreglo` (copiada a un script en
  `%TEMP%`, fuera del repo) los tres casos problemáticos devolvían `[]`; con la actual devuelven `None`. Los casos
  legítimos (`Nada que cambiar: []` y `[1, 2] y luego []`) devuelven `[]` en ambas versiones.

## Dependencias nuevas
- Ninguna.

## Costo estimado
- ~US$ 0.03 de esta corrida (fase de filtro, corrección y verificación; sin volver a lanzar agy). La revisión de agy no
  consume cuota de tokens del preset (suscripción), solo ~1 % de la cuota de 5 h.

## Pendientes para Jeremy
- Ninguno bloqueante. Los temas que el encargo anticipaba como «fuera de alcance» (orden de escritura en `resolver()`,
  `--id` y `--todas` no excluyentes, recorte de 5 reportes antes de descartar legados) siguen sin tocar y no aparecieron
  en esta revisión: si se quieren corregir, va en un encargo aparte.
- Mejora propuesta para el flujo (Etapa 2): que el arnés deje un estado explícito «revisión de agy terminada, pendiente
  de filtro» para poder retomar tras una interrupción sin rehacer ni relanzar la revisión (esta vez se pudo porque el
  informe quedó en `%TEMP%\agy_review\revision_agy.txt`).
