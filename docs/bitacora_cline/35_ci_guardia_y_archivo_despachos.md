---
tipo: bitacora
estado: vigente
fecha: 2026-12-15
tema: Encargo 35b (S2.29b): CI en verde y archivo de despachos
resumen: Guardia de la base real determinista en CI y archivo automatico de despachos por version (docs/archivo_despachos.md, celda Corridas y backfill unico de 8 grupos del 6-dic).
---

# Bitácora — Encargo 35b (S2.29b)

## Tarea

Dos entregables del encargo `35b_S2.29b_ci_archivo_despachos_auto.md` (camino directo, agente
hoja, **sin agy** por indicación del encargo):

1. **CI rojo en el PR #16.** `test_la_base_real_sigue_protegida_por_la_guardia` fallaba en GitHub
   Actions («DID NOT RAISE BaseDatosRealTocada») y pasaba en la laptop: en el CI no existe
   `shared/db/ecosistema.db` y `registrar_costo_despacho` salía por el fail-soft de «base
   inexistente» antes de conectar, así que la guardia de `conftest.py` nunca se activaba.
2. **Archivo automático de despachos por versión.** `docs/archivo_despachos.md` con una sección
   por entrada del changelog (mismo nombre y orden, ancla estable), una línea por despacho
   (fecha/hora de Lima, rol, modelo, costo/tokens y respuesta final redactada y truncada), la
   celda `Corridas: N · US$X · ver docs/archivo_despachos.md#<ancla>` en el changelog, el alta
   automática desde `cierre.py` (idempotente por clave y fail-soft) y un backfill único de los
   grupos sin cierre que la retención purgaría.

## Archivos

- `src/core/test_finops_agentes.py` (guardia determinista en CI + caso «la base real no existe»).
- `src/core/cierre.py` (llamada `_archivar_en_archivo` en los tres cierres: normal, tope e iteraciones).
- `src/core/archivo_despachos.py` (nuevo) y `src/core/config_archivo_despachos.json` (nuevo).
- `src/core/test_archivo_despachos.py` (nuevo).
- `conftest.py` (solo agregar: default temporal de las dos rutas y guardia de huella).
- `docs/archivo_despachos.md` (nuevo, backfill aplicado una vez).
- `shared/ESTADO_PROYECTO.md` (columna `Corridas` en la tabla de versiones y evidencia en S2.29).
- `.cline/rules/flujo_autonomo.md` (paso de cierre: cómo se fija la versión vigente).
- `INDICE.md` (regenerado), `BACKLOG.md` (una línea), bitácora y su línea en el índice.

En el changelog se eligió **celda** (cuarta columna `Corridas` de la tabla de versiones) y no una
línea suelta: `shared/ESTADO_PROYECTO.md` guarda el changelog como tabla y una línea fuera de ella
rompería su formato; la celda respeta el texto exacto pedido y las filas que no son versiones
(E3, E4) quedan con la celda vacía.

## Pruebas antes y después

| Momento | pytest | ruff |
| :--- | :--- | :--- |
| Línea base `be97e70` | 645 passed, 1 skipped (60,5 s) | limpio |
| Tras el cambio | 660 passed, 1 skipped (63,3 s) | limpio |

- Las 15 pruebas nuevas: 14 de `test_archivo_despachos.py` y 1 de `test_finops_agentes.py`
  (el caso «la base real no existe» del CI, simulado en local con `Path.exists` sin abrir, crear
  ni borrar el archivo real).
- La guardia de huella de `conftest.py` hizo su trabajo en una corrida intermedia: detectó que
  `shared/ESTADO_PROYECTO.md` cambió durante el pytest (era la edición de esta misma bitácora de
  cierre, no una prueba); la corrida limpia posterior quedó en verde.
- `python -m src.core.archivo_despachos --backfill-purga` en seco: 8 grupos, todos asignados a
  S2.11 (son del 6-dic, anteriores al primer cierre S2.x) con sus commits cercanos citados.

## Revisión con agy

**Omitida por indicación del encargo** («Sin agy (anótalo)»). No se ejecutó `agy` ni el script de
revisión. Tabla de hallazgos: no aplica.

## Backfill aplicado (una sola vez)

Grupos `deleg_<tag>.*` sin `.cierre.json` que `retencion_logs --solo-sin-cierre` marca como
purgables (8, del 6-dic): `02a053b9771a`, `1e330ead7a15`, `38f586ccf56d`, `5ad6286d996a`,
`9567dcbde92b`, `abaf85b1f7e5`, `be46c1a1ee27`, `jeremy`.

- Versión: **S2.11** (primera entrada del changelog; los despachos son anteriores al primer
  cierre S2.x, así que el backfill lo dice en su informe).
- Commits cercanos citados por el comando (`git log --since/--until`): `d97c76d` (16:11),
  `da927c9` (15:54) y `7d9a0f6` (13:50) del 6-dic.
- Respuestas de genealogía omitidas (`38f586ccf56d` y `jeremy`); identificadores de clave de
  URL (`/keys/...`) e identificadores de sesión tapados; respuesta truncada a ~200 caracteres.

## Correcciones hechas durante la implementación

- La línea de despacho se escribía sin el prefijo `- ` (no se contaba como corrida): se corrigió
  en `formatear_linea` y lo fija la prueba de la celda `Corridas`.
- El total de costo se leía del texto libre (`US$...`) y una respuesta podía inflarlo: ahora el
  costo se lee del comentario estructurado `<!-- clave=... costo=... -->` de cada línea.
- El marcador «genealog» solo (sin datos) omitía respuestas de trabajo que nombran el sistema de
  genealogía: se quitó y quedan los marcadores de datos (GEDCOM, parentesco, apellidos, años
  históricos) y el rol genealógico.

## Dependencias nuevas

Ninguna. Solo stdlib y módulos del repo (`eventos`, `qa_verificador`, `retencion_logs`, `roles_repo`).

## Costo estimado

Corrida directa (sin despachos hijos ni agy): ~US$ 0,03.

## Pendientes para Jeremy

- Cuando se abra el siguiente encargo (S2.30), actualizar `version_vigente` en
  `src/core/config_archivo_despachos.json` y añadir su fila al changelog; el archivo de despachos
  crea la sección sola en el primer cierre.
- El backfill solo cubrió los 8 grupos sin cierre (los que la retención purgaría). Los despachos
  con `.cierre.json` anteriores a este encargo no se rellenaron: no lo pedía el encargo.
