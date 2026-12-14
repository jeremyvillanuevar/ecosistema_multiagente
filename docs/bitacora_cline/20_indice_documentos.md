---
tipo: bitacora
estado: historico
fecha: 2026-12-14
tema: Encargo 20 (S2.16): indice de documentos
resumen: Fichas YAML para todo .md rastreado, INDICE.md generado sin modelo, --check en CI y push, y auditoria movida a docs/auditorias.
---

# Bitácora — Encargo 20 (S2.16): índice de documentos (ningún .md se pierde)

- **Fecha:** 14-dic-2026
- **Rama:** `semana2`
- **Modo:** **camino directo** (autorizado por Jeremy en el encargo): agente hoja con el bucle completo
  de `.cline/rules/flujo_autonomo.md`, **incluido el push** con `scripts\push_semana2.ps1`.
- **HEAD de partida:** `3c498be` (merge del PR #1 a main, con `semana2` al día)
- **Tarea:** `20_S2.16_indice_documentos.md` (fuera del repo).

## Tarea

Cerrar el hallazgo de «drift de documentos» (Bloque D del informe de auditoría): un `.md` que
nadie registra es, para los agentes, como si no existiera. En concreto:

1. Que **todo `.md` rastreado** tenga una **ficha** (cabecera YAML simple) o esté en una
   `EXCLUSIONES` explícita con motivo.
2. Un **índice generado sin modelo** (`INDICE.md` en la raíz) que liste todos los documentos.
3. Un control `--check` que falle (rc 1) si falta una ficha o el índice está desactualizado,
   en el CI y en el push.
4. Mover el informe de la auditoría a `docs/auditorias/` y actualizar sus referencias.

## Archivos tocados (los de la lista del encargo)

| Archivo | Qué cambió |
|---|---|
| `src/core/gen_indice_docs.py` | **nuevo**: genera/verifica `INDICE.md`; `EXCLUSIONES` con motivo; `--check` rc 1 por línea |
| `src/core/test_gen_indice_docs.py` | **nuevo**: 17 pruebas en `tmp_path` (sin red ni git real) + 1 de integración contra el repo |
| `INDICE.md` | **generado** por el script (nunca a mano) |
| `docs/CONVENCION_DOCUMENTOS.md` | **nuevo**: norma de fichas, tipos, estados, índice y exclusiones (con ficha) |
| `.cline/rules/flujo_autonomo.md` | +1 línea: leer `INDICE.md`, ficha para todo `.md`, correr `gen_indice_docs` antes del commit |
| `docs/auditorias/2026-12-14_auditoria_integral.md` | **movido** con `git mv` desde `src/core/docs/`; ficha `auditoria`/`historico` + nota de foto |
| `docs/bitacora_cline/19_gates_seguridad.md` | solo las 2 referencias a la ruta antigua del informe, actualizadas |
| 34 `.md` existentes | **solo cabecera**: se les agregó la ficha (no se tocó el cuerpo) |
| `.github/workflows/ci.yml` | paso `python -m src.core.gen_indice_docs --check` tras pytest |
| `tests/test_ci_config.py` | +1 prueba: el paso del índice existe |
| `scripts/push_semana2.ps1` | `gen_indice_docs --check` entre la auditoría de secretos y pytest (aborta sin push si falla) |
| `tests/test_push_semana2.py` | +1 prueba de texto del nuevo orden (6 pasos) |
| `docs/bitacora_cline/INDICE.md` | línea de la bitácora 20 |
| `docs/bitacora_cline/20_indice_documentos.md` | esta bitácora (nueva) |

No se tocaron `config_roles_modelos.json`, `ssot_gobernanza.json`, `test_candado_ssot.py`,
`shared/REGISTRO_ROLES.md` (generado), `README.md`, los `SKILL.md` de `.cline/skills/` ni de
`src/skills/`, los reportes de `src/systems/radar/reportes/`, `.env*`, `providers.json`,
`shared/db/`, los `radar_*` sin rastrear ni ningún dato/documento genealógico real.

## Causa raíz (auditoría del 14-dic, «drift de documentos»: H-8/H-10)

- **H-8:** `shared/PROTOCOLOS_OPERATIVOS.md` ordena herramientas que no existen y que la propia
  gobernanza prohíbe. **No se corrigió aquí** (es del resto del Bloque D): solo se marca en la
  ficha del documento («ver H-8 de la auditoría 2026-12-14»).
- **H-10:** documentos que describen un estado ya superado (`EVALUACION…`, `ESTADO_PROYECTO.md`,
  `BACKLOG.md`) y, sobre todo, **documentos que no entraban en ningún nodo ni índice**: no había
  forma de saber qué `.md` existía. Ahora el índice y el `--check` lo garantizan.

## Pruebas

| Momento | Comando | Resultado |
|---|---|---|
| Línea base (HEAD `3c498be`) | `& .venv\Scripts\python.exe -m pytest -q` | **359 passed**, 17 warnings (25,45 s) |
| Línea base | `& .venv\Scripts\python.exe -m ruff check .` | `All checks passed!` |
| Después | `& .venv\Scripts\python.exe -m pytest -q` | **378 passed**, 17 warnings (27,43 s) |
| Después | `& .venv\Scripts\python.exe -m ruff check .` | `All checks passed!` |
| Índice | `& .venv\Scripts\python.exe -m src.core.gen_indice_docs --check` | `INDICE.md OK (38 con ficha, 30 excluidos)`, rc 0 |

**Rondas de corrección:** ninguna prueba falló por el código de producción. Las pruebas nuevas
(17 de `gen_indice_docs` en `tmp_path` + 1 de integración contra el repo, 1 del CI y 1 del push)
pasan a la primera.

Nota de entorno: la suite completa supera el límite de 30 s de la herramienta de shell, así que se
lanzó en segundo plano (`Start-Process ... -RedirectStandardOutput`) y se leyó el archivo de salida.

## Revisión con agy

**revisión agy: omitida por indicación del encargo (cuota).** El encargo 20 ordena expresamente no
ejecutar `agy` ni `scripts\revisar_con_agy.ps1`. No se falsifica ninguna revisión.

| Hallazgo | Gravedad agy | Veredicto | Motivo | Acción |
|---|---|---|---|---|
| — | — | — | Sin revisión de agy (omitida por indicación del encargo) | — |

## Documentos con ficha (38) y excluidos (30)

Total de `.md` rastreados tras la tarea: **68**. Con ficha: **38**. Excluidos con motivo: **30**.

Por estado: **22 `vigente`**, **16 `historico`**, **0 `reemplazado`**.
Por tipo: **6 `norma`**, **17 `referencia`**, **12 `bitacora`**, **2 `auditoria`**, **1 `propuesta`**.

Reciben ficha (solo cabecera; cuerpo intacto): la regla del flujo autónomo, `BACKLOG.md`, las
bitácoras 09–19 y su `INDICE.md`, `ESTADO_PROYECTO.md`, `GLOSARIO_MULTIAGENTE.md`,
`PROTOCOLOS_OPERATIVOS.md`, los dos runbooks, `guardrails/GENEALOGIA.md`, `ontologia_ecosistema.md`,
las tres `ARQUITECTURA_*` de `src/core/docs/`, el dictamen, la evaluación y el prompt del multiplexer,
los `GUARDRAILS`/`ONTOLOGIA` de genealogía (de `src/skills` y `src/systems`), `OPERACIONES` y
`ARQUITECTURA_GRAFO` de `src/systems/genealogia`, `FINOPS.md`, `PROTOCOLOS.md` del despachador,
`src/systems/radar/SKILL.md`, la convención nueva y esta bitácora.

Excluidos (con su motivo; se listan igual en el índice):

| Documento | Motivo |
|---|---|
| `.cline/skills/*/SKILL.md` (6) | frontmatter propio de la herramienta Cline (`name == carpeta`) |
| `README.md` | punto de entrada; el encargo indica no tocarlo |
| `INDICE.md` | generado por `src.core.gen_indice_docs` |
| `shared/REGISTRO_ROLES.md` | generado por `src.core.gen_registro_roles` (paridad exacta) |
| `shared/RADAR_TECNOLOGICO.md` | tabla editada y leída por la etapa 4 del radar |
| `src/skills/*/SKILL.md` (8) | se cargan como system prompt del rol (`delegacion`/`ejecutor_bionic`) |
| `src/skills/consulta-genealogia/ESPECIFICACION_DATOS.md` | leído como texto por `test_config_ssot` |
| `src/skills/consulta-genealogia/OPERACIONES.md` | leído como texto por `test_config_ssot` |
| `src/systems/genealogia/GUARDRAILS.md` | leído como texto por `test_config_ssot` |
| `src/systems/radar/SKILL_evaluar_herramienta_ia.md` | la etapa 1 lo carga como prompt del modelo |
| `src/systems/radar/reportes/*.md` (8) | reportes generados por la etapa 2 del radar |

## Decisiones

- **Índice generado sin modelo.** `INDICE.md` se deriva de las fichas con solo la biblioteca
  estándar: determinista (sin fecha de generación ni rutas absolutas), orden estable (estado y luego
  tipo) y comparación normalizando `\r\n`→`\n`. `--check` no escribe nada.
- **Lista de exclusiones explícita.** `EXCLUSIONES: dict[str, str]` (ruta → motivo) dentro del
  script. Un `.md` nuevo sin ficha hace fallar `--check`; una exclusión que apunta a un archivo
  inexistente también (así la lista no se pudre). Criterio conservador: ante la duda (prompt,
  generado o leído como texto), excluir y anotarlo.
- **`INDICE.md` de la raíz vs el de bitácoras.** El nuevo `INDICE.md` (raíz) es el punto de entrada
  de todos los documentos y enlaza a `docs/bitacora_cline/INDICE.md`, que se queda como índice
  manual de bitácoras (recibe ficha `referencia`/`vigente`).
- **`ESTADO_PROYECTO` y `PROTOCOLOS_OPERATIVOS` quedan con contenido viejo, solo marcados.** No se
  actualiza su contenido (es del resto del Bloque D); su `resumen` apunta a H-8/H-10.
- **`src/systems/radar/SKILL_evaluar_herramienta_ia.md` se excluye, no se le pone ficha.** El
  encargo lo clasificaba como «borrador → propuesta», pero `etapa1_curador.cargar_skill()` lo lee y
  lo envía como prompt al modelo: anteponer una cabecera cambiaría el prompt. Regla 2 (conservadora).
- **`INDICE.md` se auto-excluye.** El propio índice es un artefacto generado; se lista en la sección
  de excluidos. `listar_md` incluye el destino aunque aún no esté rastreado, para que la primera
  generación no choque con la comprobación de exclusiones.

## Chequeos de aceptación

- `gen_indice_docs --check` → rc 0 (38 con ficha, 30 excluidos); `--check` rc 1 ante `.md` nuevo sin
  ficha, ficha inválida o índice desactualizado (cubierto por pruebas).
- El informe vive en `docs/auditorias/2026-12-14_auditoria_integral.md` como `auditoria`/`historico`
  y así aparece en `INDICE.md`; ya no queda ninguna referencia a la ruta antigua del informe (verificado con `git grep`).
- `audit_secrets` rc 0 sin `POSIBLE SECRETO`; `candado_ssot --check` rc 0; `gen_registro_roles --check`
  rc 0.
- El diff de los `.md` existentes es solo cabecera (más la nota del informe movido y las rutas
  corregidas en la bitácora 19): ninguna línea de cuerpo borrada ni reescrita.

## Dependencias nuevas

Ninguna. No se tocó `requirements*.txt`. Solo biblioteca estándar (`argparse`, `datetime`, `re`,
`subprocess`, `pathlib`) y `git ls-files`.

## Costo estimado

Corrida acotada (2 archivos de código/pruebas nuevos, 1 movido, ~40 documentos, CI, push, tests).
Por debajo del tope de US$ 0.10 de este encargo.

## Pendientes para Jeremy / Nexo

- **El CI nuevo no se pudo probar en GitHub desde aquí.** El paso `gen_indice_docs --check` corre al
  subir a `semana2`; si falla allí, se verá en la pestaña Actions.
- **La validación semántica de las fichas es humana.** El `--check` valida forma (tipo, estado,
  fecha, longitudes, `reemplazado_por`), no que el `tema`/`resumen` describan bien el contenido.
- **Contenido desactualizado (H-8 en `PROTOCOLOS_OPERATIVOS`, `ESTADO_PROYECTO`)** sigue para el
  resto del Bloque D; aquí solo se marcó.
- **Merge `semana2` → `main`:** es de Jeremy; ninguna corrida automática lo hace.
