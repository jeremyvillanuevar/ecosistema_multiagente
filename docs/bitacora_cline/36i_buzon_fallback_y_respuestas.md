---
tipo: bitacora
estado: vigente
fecha: 2026-12-16
tema: Encargo 36i (S2.32) — buzón: fallback al arquitecto
resumen: El buzón despacha al arquitecto cuando el enrutador empata, responde con el texto completo del hijo partido en mensajes de 3900 y deja de lanzar asistente-escritorio.
---

# Encargo 36i — S2.32 / NAYF-31: buzón, fallback al arquitecto, respuestas completas y backlog priorizado

Fecha: 15–16-dic-2026 (Lima). Rama `semana2`. Autor: `programador` (agente hoja, sin re-delegación).
Directorio de trabajo: `C:\Proyectos\Ecosistema_Multiagente`.

## 1. Objetivo

Tres cosas que Jeremy pidió tras la prueba real por Telegram:

1. Que una consulta abierta **no se quede bloqueada** cuando el enrutador empata (caso de la orden 6:
   «disculpa una consulta puedes hacer un sistema»): se despacha al rol de respaldo, marcándolo.
2. Que la respuesta que llega por Telegram sea el texto **completo** del hijo, no el recorte de 900
   caracteres de la cola ni el de 1200 del monitor compacto.
3. Que el backlog recoja, con la prioridad aprobada, los hallazgos de la auditoría de perfiles del
   16-dic, y que `asistente-escritorio` no se despache mientras su autenticación DeepSeek falle.

## 2. Diagnóstico del empate (orden 6)

`python -m src.core.enrutador --query "disculpa una consulta puedes hacer un sistema"` daba
`arquitecto-ecosistema 0.3568` frente a `control-costos 0.3564`, motivo «empate sin margen». **No era
confianza baja: era un empate** producido por el truncado de raíces a 5 letras del índice TF-IDF:

| Consulta / frase del SSOT | Raíz compartida | Puntaje |
| :--- | :--- | :--- |
| consulta del usuario | `consu` (de «consulta») | 0.738 de peso |
| control-costos: «monitorea el **consumo** y los costos FinOps…» | `consu` (de «consumo») | 0.3564 |
| arquitecto: «revisa optimizaciones del **sistema** multiagente» | `siste` | 0.3568 |

«consulta» y «consumo» colisionan en la raíz `consu`, y una sola raíz compartida basta para empatar
con otra. La corrección **no toca el SSOT** (prohibido en este encargo): la cortesía y el
meta-lenguaje con el que se pide algo pasan a la lista de ruido del enrutador
(`_RUIDO_CONVERSACIONAL`: `disculpa`, `consulta`, `puedes`, `podrias`, `favor`, `gracias`, `oye`,
`hola`, `buenas`, `perdón`, `pregunta`, `ayuda`…). Es el mismo tratamiento que ya recibían las
palabras funcionales: no es una tabla palabra→agente ni cambia ninguna descripción del SSOT.

Efecto medido (`ejecutar_evals --solo-ruteo`): **28/28 con margen**, 1 acierto por fallback (R05
«hola», que la prueba blindada exige por fallback), parafrasis 15/15 y leave-one-out 48/70 (0.686,
idéntico a antes: no se degradó nada). La consulta del caso pasa de `fallback` a `semantico` con
`arquitecto-ecosistema` 0.5292 frente a 0.0.


## 3. Qué se construyó

### 3.1 Fallback que despacha (buzón)

- `buzon_ordenes._procesar_orden`: si `decision["metodo"] == "fallback"`, **ya no bloquea**: despacha
  al rol que devuelve el enrutador (`rol_fallback` del SSOT = `arquitecto-ecosistema`) con los mismos
  topes por orden y diario y el mismo cortacircuito (profundidad 1, hijo terminal).
- La respuesta guardada y enviada **empieza** con `[asignada por fallback al <rol>]`
  (`PREFIJO_FALLBACK`), en cualquier estado terminal.
- La orden cerrada por fallback queda con `detalle = fallback_asignado` en la columna `detalle` que ya
  existía: **no hay columna nueva ni migración**.
- Sigue en cerrado: rol explícito desconocido (`rol_desconocido`), profundidad no permitida,
  tope diario/flujo, rol en `roles_no_despachables` (`rol_no_despachable`; si además venía por
  fallback, `fallback_sin_rol`) y **procedencia rechazada** (la orden queda `error`, nunca `cerrada`).

### 3.2 `roles_no_despachables` (configuración, no SSOT)

- Nueva lista en `src/core/config_buzon.json`: `["asistente-escritorio"]`. Se aplica sobre el rol
  **resuelto**, venga de `/rol`, del campo `rol` de la orden o del enrutador, así que también cubre un
  futuro clasificador (`top_k`) que lo eligiera. Excluirlo en el SSOT habría exigido su sello: **no se
  tocó**.
- `_lista()` en `buzon_ordenes`: una lista ausente, vacía o con basura vuelve al default del código;
  un error de edición **nunca relaja** la regla.
- No se tocó nada de la autenticación de DeepSeek.

### 3.3 Respuesta completa partida en mensajes

- `monitor.texto_final(ruta_salida)`: el texto final del hijo (`run_result.text`, respaldo
  `done.text`) **sin** el recorte de 1200 del compacto, redactado. `_respuesta_final` pasa a aceptar
  `maximo` (el compacto sigue con 1200).
- `buzon_ordenes._texto_completo(salida, monitor)`: lee el `out.json` del despacho y, si no se puede,
  usa lo que trajo el monitor: obtener el texto completo **nunca** hace fallar el cierre.
- `buzon_ordenes._respuesta_orden` guarda el texto completo hasta `max_largo_respuesta_guardada`
  (20000, techo de seguridad con marca `…[truncado]`), en vez de recortar a 900.
- `buzon_telegram.partir_texto(texto, maximo, partes_maximas)`: corta en trozos de `max_largo_parte`
  (3900 < 4096) prefiriendo el último salto de línea, luego el último espacio y, si no hay, corta
  duro; las partes van numeradas `1/N` y el texto se **reconstruye** quitando esa numeración (no se
  pierde contenido). Si hicieran falta más de `max_partes_respuesta` (5) partes, se envía ese máximo y
  la última termina con la marca de truncado (que cuenta dentro del límite).
- `buzon_telegram.enviar_completo`: redacta el texto **completo** (patrones de clave + token literal)
  **antes** de partir, y manda cada parte; devuelve True solo si todas se aceptaron. El acuse de
  recibo sigue usando `enviar` (mensaje corto).
- `_notificar_cierre` usa `enviar_completo`; la regla de genealogía no cambia (solo «cerrado, ver
  localmente»).

### 3.4 BACKLOG

Se agregaron, en el orden aprobado, la fila de NAYF-31 (cerrada) y las nueve prioridades
(`SEC-HOOKS`, `F1` verificabilidad del modelo cobrado, `ITER-RAIZ`, `F5-F6` presupuesto/precios,
`F2-BARRERA`, `LECCIONES-SKILLOPT`, `F3` diferenciación por evals, `MENORES`, `HEREDADOS`), cada una
con su hallazgo de la auditoría del 16-dic. Las filas heredadas de GitHub Secrets y pydantic-settings
quedan marcadas con la **propuesta** de cierre como «no aplica por ahora» (no se cierran solas).

## 4. Archivos tocados

| Archivo | Cambio |
| :--- | :--- |
| `src/core/buzon_ordenes.py` | Fallback que despacha, `PREFIJO_FALLBACK`, `roles_no_despachables`, texto completo, topes de respuesta nuevos, `detalle` de fallback |
| `src/core/buzon_telegram.py` | `partir_texto`, `enviar_completo`, `largo_parte_maximo`, `max_partes`, defaults 3900/5 |
| `src/core/config_buzon.json` | `max_largo_respuesta_guardada`, `max_largo_parte`, `max_partes_respuesta`, `roles_no_despachables` (fuera `max_largo_respuesta`) |
| `src/core/enrutador.py` | `_RUIDO_CONVERSACIONAL` (ruido de cortesía/meta-lenguaje) |
| `src/core/monitor.py` | `texto_final()` y `_respuesta_final(..., maximo=)` |
| `src/core/test_buzon_ordenes.py` | Pruebas nuevas/actualizadas (fallback, rol no despachable, texto completo, techo de guardado, envío partido) |
| `src/core/test_buzon_telegram.py` | 6 pruebas de partición/redacción de la respuesta completa |
| `src/core/test_enrutador.py` | 5 pruebas del ruido conversacional |
| `BACKLOG.md` | NAYF-31 cerrado + 9 prioridades aprobadas + propuestas de cierre de heredados |
| `shared/RUNBOOK_BUZON_ORDENES.md` | §1.1 fallback, §1.2 respuestas partidas, §4 roles no despachables, §8 diagnóstico |
| `shared/ESTADO_PROYECTO.md` | Fila S2.32 y resumen del encabezado |
| `src/core/config_archivo_despachos.json` | `version_vigente` = `S2.32` |
| `docs/archivo_despachos.md` | Sección/ancla `#s2-32` |
| `docs/bitacora_cline/INDICE.md` | Línea de esta bitácora |

**No se tocó** `src/core/config_roles_modelos.json` ni su sello (verificado con `candado_ssot
--check`), ni `.env`, ni la autenticación de DeepSeek, ni el buzón residente en ejecución.

## 5. Pruebas

| Momento | Comando | Resultado |
| :--- | :--- | :--- |
| Línea base (antes) | `pytest -q` | **802 passed, 1 skipped** en 77.8 s |
| Tras los cambios | `pytest -q` | **818 passed, 1 skipped** |
| Estilo | `ruff check .` | `All checks passed!` |
| Banco de ruteo | `ejecutar_evals --solo-ruteo` | **28/28** (exactitud 1.000), 1 acierto por fallback, sin misroutes |
| SSOT | `candado_ssot --check` | `ok: true` (hash actual = hash sellado) |
| Roles | `gen_registro_roles --check` | `REGISTRO_ROLES.md OK` |
| Documentos | `gen_indice_docs --check` | OK |
| Secretos | `audit_secrets` | sin hallazgos |

Casos cubiertos por las pruebas nuevas: fallback despacha y marca la respuesta; fallback sobre un rol
no despachable no despacha; `/rol asistente-escritorio` no despacha; lista de no despachables vacía
vuelve al default; el texto guardado es el completo del `out.json` (y no el compacto de 1200); el
techo de guardado trunca textos enormes; 10000 caracteres → varias partes ≤ 3900 reconstruibles;
más de 5 partes → truncado con marca; secreto en medio → redactado; texto corto → un solo mensaje.

Nota de método: la corrida completa de pytest se lanzó con `Start-Process` y se leyó el resumen final.
Una primera corrida marcó **error de teardown** en `src/systems/radar/test_rutas_legado.py` porque el
guard de `conftest.py` detectó que `shared/ESTADO_PROYECTO.md` había cambiado **durante** la corrida
(yo estaba editando la documentación en paralelo). No era un fallo del código: la corrida repetida con
los archivos ya quietos salió limpia. Lección: no editar `docs/archivo_despachos.md` ni
`shared/ESTADO_PROYECTO.md` mientras corre pytest.

## 6. Revisión con agy

**Omitida por indicación del encargo** («Sin agy»). No se ejecutó `scripts/revisar_con_agy.ps1` ni se
falsifica una revisión. Los hallazgos propios (autocrítica) quedan en la tabla siguiente.

| Hallazgo propio | Gravedad | Veredicto | Acción |
| :--- | :--- | :--- | :--- |
| Al pasar el envío a `enviar_completo`, una prueba que parcheaba `buzon_telegram.enviar` dejaba de interceptar y caía al envío real (sin token: no salió a la red) | media | real | Prueba actualizada para parchear `enviar_completo`; detectado al correr la suite |
| El prefijo de fallback también debe verse cuando el despacho falla, no solo al cerrar bien | baja | real | `_marcar_fallback` se aplica en **todos** los cierres con rol resuelto |
| `roles_no_despachables` vacío en la config podría «abrir» el rol | alta (si ocurriera) | real | `_lista()` cae al default del código con lista ausente/vacía + prueba |
| Un texto enorme guardado en la cola podría crecer sin límite | media | real | `max_largo_respuesta_guardada` (20000) con marca + prueba |
| La partición podría cortar una palabra por la mitad | baja | descartado | Es el último recurso (después de `\n` y de espacio) y solo con texto sin espacios; el contenido no se pierde |

## 7. Dependencias

Ninguna nueva. No se editó `requirements*.txt`.

## 8. Costo estimado

Dentro del tope del encargo (US$ 0.06): lectura de código, 5 corridas dirigidas de prueba, 1 corrida
completa de pytest, ruff, banco de ruteo y auditorías locales (todas a costo cero de API). No se hizo
ninguna llamada a un modelo desde el código ni se mandó nada a Telegram.

## 9. Pendientes para Jeremy / Nexo

1. **Reiniciar el buzón residente**: corre con el código anterior; los cambios de este encargo
   (fallback, respuestas partidas) entran al reiniciarlo. No se detuvo ni se reinició aquí, como pide
   el encargo.
2. **Prueba de humo real por Telegram** de una respuesta larga (para ver la numeración `1/N` en el
   móvil) y de una consulta abierta (para ver la marca de fallback).
3. **`asistente-escritorio`**: sigue en `roles_no_despachables`; si se arregla su auth DeepSeek hay que
   quitarlo de la lista (el backlog lo tiene como `MENORES`).
4. **Lo que exige el SSOT** (no se hizo aquí): precios por modelo y `por_rol` de los 8 roles (F5-F6), y
   la diferenciación real de modelos por rol (F3). Requieren despacho autorizado + sello.
5. El **cierre automático** de este despacho agregará su línea en `docs/archivo_despachos.md#s2-32` y
   actualizará la celda `Corridas` de la fila S2.32: esos cambios quedan fuera de este commit.


## 10. Continuación 36j: reordenamiento del backlog y cierre del índice

- **Índice de documentos en verde:** el `resumen` de la ficha de `shared/ESTADO_PROYECTO.md` tenía 222
  caracteres (tope 200); se acortó a 162 y `python -m src.core.gen_indice_docs --check` volvió a 0.
- **Reordenamiento pedido por Jeremy (15-dic 23:11)** en la tabla «Prioridad aprobada por Jeremy» de
  `BACKLOG.md`: SkillOpt (con el registro de lecciones revisadas como su **entrada**) pasa a ser la
  primera prioridad y absorbe la fila `LECCIONES-SKILLOPT`; después SEC-HOOKS, F1, ITER-RAIZ, F5-F6,
  F2-BARRERA, F3, MENORES y HEREDADOS; al final de los prioritarios entra
  `BACKLOG-AUTOCORREGIBLE` (abierto, depende de SkillOpt). La frase «Orden aprobado» ahora dice que el
  orden se actualizó por ese pedido.
- **NAYF-31** se queda como está en «Pendientes abiertos» (ya figuraba cerrado).

