---
tipo: bitacora
estado: historico
fecha: 2026-12-12
tema: Encargo 11 (S2.7): skills de especialista
resumen: Seis skills cortos (uno por tecnologia) en .cline/skills con hechos verificados del repo.
---

# Bitácora — Encargo 11 (S2.7): skills cortos de especialista (uno por tecnología)

- **Fecha:** 12-dic-2026
- **Rama:** `semana2`
- **Modo:** autónomo aprobado por Jeremy (preámbulo v2), agente hoja.

## Tarea
Dejar en el repo seis **skills cortos** (uno por tecnología en uso) en `.cline/skills/<nombre>/SKILL.md`, con los hechos ya
verificados y los errores reales de las tareas 01–10, para consultar el dato correcto sin repetirlos. Además: una sección
nueva en `.cline/rules/flujo_autonomo.md` que dice **cuándo leer cada skill**, y una prueba que los proteja.

## Archivos
- `.cline/skills/python-pytest-ruff/SKILL.md` (nuevo)
- `.cline/skills/openrouter/SKILL.md` (nuevo)
- `.cline/skills/bionic-local/SKILL.md` (nuevo)
- `.cline/skills/agy-antigravity/SKILL.md` (nuevo)
- `.cline/skills/cline-cli/SKILL.md` (nuevo)
- `.cline/skills/sqlite/SKILL.md` (nuevo)
- `.cline/rules/flujo_autonomo.md` (editado: **solo** se agregó la sección «Skills de especialista», antes de «Etapa 2»)
- `tests/test_skills_especialista.py` (nuevo, 6 pruebas)
- `docs/bitacora_cline/11_skills_especialista.md` (este archivo)

## Pruebas antes (línea base)
- `pytest -q`: **1 failed, 276 passed** — solo el fallo previo y ajeno del sello
  (`test_candado_ssot::test_ssot_vigente_coincide_con_el_sello_autorizado`). No se tocó.
- `ruff check .`: **All checks passed!**

## Tamaño y fuentes por skill
| Skill | Líneas | URLs `https://` | URLs `http://` |
|---|---|---|---|
| python-pytest-ruff | 29 | 9 | 0 |
| openrouter | 29 | 9 | 0 |
| bionic-local | 24 | 0 | 1 (`http://localhost:1235/v1`, permitida) |
| agy-antigravity | 26 | 7 | 0 |
| cline-cli | 26 | 9 | 0 |
| sqlite | 24 | 5 | 0 |

Los seis tienen frontmatter `---` / `name` (= carpeta) / `description` (≤ 300 caracteres) / `---`, y separan
`## Según la documentación oficial` de `## En este proyecto`, con `## Errores que ya ocurrieron` al final. Ninguna
afirmación de tecnología quedó sin `(fuente: https://…)` de la tabla «Datos verificados», y ninguna afirmación del
proyecto quedó sin cita de repo o bitácora.

## Revisión con agy
- Ejecutada con `scripts/revisar_con_agy.ps1 -EnSegundoPlano` (una sola vez), código de salida **0** (listo).
- Duración: **106 s**. Diff revisado: **23 134 caracteres** (contra `origin/semana2`, incluye lo no commiteado).
  Informe: `%TEMP%\agy_review\revision_agy.txt`.
- Cuota antes: Gemini semanal **99 %**, 5 h **96 %**; después: semanal **99 %**, 5 h **95 %** (~1 % de la cuota de 5 h).
- Hallazgos: **3**, todos de gravedad **baja** según agy.

### Tabla de hallazgos
| Hallazgo (resumen) | Gravedad según agy | Veredicto | Motivo | Acción |
|---|---|---|---|---|
| `flujo_autonomo.md` línea 59: el comando de lectura omite `-Encoding UTF8`; en PowerShell 5.1 un archivo UTF-8 sin BOM se lee como Windows-1252 y se corrompen tildes y símbolos | baja | **Real, dentro de alcance** | Verificado: los seis `SKILL.md` **no** tienen BOM (`[System.IO.File]::ReadAllBytes`) y `bionic-local` tiene 33 bytes no ASCII, así que en PS 5.1 la lectura por defecto los rompería | **Corregido**: el comando quedó `Get-Content -Encoding UTF8 .cline\skills\<nombre>\SKILL.md` |
| `bionic-local/SKILL.md` línea 13: contradicción interna («toda llamada pasa por `llamar_bionic_seguro`» frente a «`ejecutor_bionic.py` usa el SDK directo») | baja | **Real, dentro de alcance** | Ambas frases vienen del encargo, pero tal cual se leen como contradicción; el skill es justo lo que se consulta para no equivocarse | **Corregido**: ahora dice que toda llamada **debe** pasar por el guardrail y que la única excepción conocida es `ejecutor_bionic.py` (con «ver abajo») |
| `tests/test_skills_especialista.py` línea 23: `http://(?!localhost)` acepta falsos negativos (`http://localhost.ejemplo.com`, `HTTP://ejemplo.com`) y no ignora mayúsculas | baja | **Real, dentro de alcance** | Reproducido con un script en `%TEMP%`: los tres casos problemáticos pasaban la comprobación anterior | **Corregido**: se extraen las URLs y se valida cada una; `http://localhost` exige puerto/ruta/fin, con `re.IGNORECASE`. Prueba negativa posterior: los tres casos ahora se detectan y `http://localhost:1235/v1` sigue permitida |

No hubo hallazgos descartados ni fuera de alcance. Ninguno pedía agregar hechos no verificados.

## Correcciones hechas (1 ronda; no hizo falta la 2.ª)
1. `-Encoding UTF8` en el comando de lectura de skills (`flujo_autonomo.md`).
2. Aclaración del guardrail en `bionic-local` (excepción de `ejecutor_bionic.py`).
3. Validación de URLs de la prueba por extracción + comparación, con `re.IGNORECASE` y delimitador de host.

## Pruebas después
- `pytest tests/test_skills_especialista.py -q`: **6 passed**.
- `pytest -q`: **1 failed, 282 passed** — solo el fallo previo y ajeno del sello (276 de la línea base + 6 nuevas).
- `ruff check .`: **All checks passed!**
- `python -m src.systems.radar.audit_secrets`: «Auditoría completada: No se encontraron secretos evidentes.»
  (código de salida **0**; sin `POSIBLE SECRETO`).
- `git diff --numstat` de `flujo_autonomo.md`: **12 líneas agregadas, 0 borradas** (solo agregar, como pedía el encargo).

## Notas de contenido
- **Puerto de Bionic: 1235, no 1234.** A Nexo le pasaron «puerto 1234», pero el repo dice `http://localhost:1235/v1`
  (`src/core/guardrails_llm.py`, `BIONIC_BASE_URL`; `shared/ontologia_ecosistema.md`; también `src/core/config_app.py`
  y `src/core/ejecutor_bionic.py`). El skill usa el del repo y deja la advertencia.
- **Carga automática de skills en la CLI: no verificada.** La documentación oficial describe los skills y su carga bajo
  demanda, pero no confirma que la CLI v3.0.76 los cargue sola; por eso la sección nueva de `flujo_autonomo.md` indica
  leerlos a mano con `Get-Content -Encoding UTF8`. Los skills viven en `.cline/skills/` y **no** en `.cline/rules/`
  (las reglas se cargan siempre y gastarían contexto) ni en `.clinerules` (aquí es un archivo que leen varias pruebas).
- **`agy usage` y `agy login --status` no aparecen en la documentación oficial consultada:** el skill los marca como «no
  verificado», no como hecho.
- **Sugerencia (fuera de alcance, no aplicada):** el patrón `with sqlite3.connect(...) as conn:` aparece en
  `src/core/init_db.py`, `src/systems/radar/etapa1_curador_bionic.py` y `src/systems/radar/notificador_telegram.py`
  (también en `src/systems/genealogia/grafo_genealogia.py` y en algunas pruebas). Según la documentación de `sqlite3`,
  eso hace commit/rollback pero **no cierra** la conexión, y desde Python 3.13 puede emitir `ResourceWarning`. Arreglo
  sugerido: envolver con `contextlib.closing()`. No se tocó ningún archivo de código.

## Dependencias nuevas
- Ninguna.

## Costo estimado
- ~US$ 0.02 de esta corrida (crear seis skills, sección, prueba, filtro de 3 hallazgos y verificación). La revisión de
  agy no consume tokens del preset (suscripción), solo ~1 % de la cuota de 5 h.

## Pendientes para Jeremy
- Ninguno bloqueante. Si se quiere que la CLI cargue los skills sola, hay que verificarlo con la versión instalada
  (`cline --version`) antes de confiar en ello; mientras tanto, la sección nueva obliga a leerlos a mano.
- Opcional: aplicar la sugerencia de `contextlib.closing()` en los cuatro archivos citados, en un encargo aparte.
