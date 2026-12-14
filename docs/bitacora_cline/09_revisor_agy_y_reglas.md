---
tipo: bitacora
estado: historico
fecha: 2026-12-12
tema: Encargo 09 (S2.5): revisor agy y reglas
resumen: Crea la auditoria de diff y la revision con agy, y deja las reglas del flujo autonomo (Etapa 1).
---

# Bitácora — Encargo 09 (S2.5): revisor con agy (script + auditoría de diff) y reglas del flujo autónomo (Etapa 1)

- **Fecha:** 12-dic-2026
- **Rama:** `semana2`
- **Modo:** autónomo aprobado por Jeremy (preámbulo v2), agente hoja.

## Tarea
Crear las piezas de la Etapa 1 del flujo autónomo: ayudas de auditoría de diff (`scripts/auditar_diff.py`),
el script de revisión con agy (`scripts/revisar_con_agy.ps1`), sus pruebas (`tests/test_revisor_agy.py`) y
las reglas del flujo (`.cline/rules/flujo_autonomo.md`). El script solo envía a agy el diff de código rastreado,
ya auditado, y nunca hace `git commit` ni `git push`.

## Archivos
- `scripts/__init__.py` (nuevo, vacío)
- `scripts/auditar_diff.py` (nuevo)
- `scripts/revisar_con_agy.ps1` (nuevo)
- `tests/test_revisor_agy.py` (nuevo)
- `.cline/rules/flujo_autonomo.md` (nuevo)
- `docs/bitacora_cline/09_revisor_agy_y_reglas.md` (este archivo)

## Pruebas antes (línea base)
- `pytest -q`: **1 failed, 259 passed** — el fallo previo y ajeno del sello
  (`src/core/test_candado_ssot.py::test_ssot_vigente_coincide_con_el_sello_autorizado`). No se tocó.
- `ruff check .`: limpio.

## Pruebas después
- `pytest tests/test_revisor_agy.py -q`: **9 passed**.
- `pytest -q`: **1 failed, 268 passed** — solo el fallo previo del sello; 9 pruebas nuevas verdes.
- `ruff check .`: limpio.

## Aceptación del script (sin agy)
- `revisar_con_agy.ps1 -Commit 0f1a6ed -SinAgy` → `Diff listo: commit 0f1a6ed, 16785 caracteres. Auditoria: Diff limpio`, código **0**.
- `revisar_con_agy.ps1 -Commit deadbeef -SinAgy` → `ERROR: git no pudo mostrar el commit 'deadbeef'.`, código **8**.

## Revisión con agy
- Sobre el diff de esta tarea: **no aplica** (el flujo aún no existía; así lo indica el encargo).
- Prueba real (una sola vez) sobre el commit ya subido `0f1a6ed`, en segundo plano:
  - Código de salida: **0**. Duración: **122 s**. Diff: 16785 caracteres.
  - Cuota antes: Gemini 5 h **98 %**, semanal **99 %**; después: 5 h **97 %**, semanal **99 %** (~1 % de la cuota de 5 h).
  - Hallazgos: **6**, todos en `src/systems/radar/etapa4_compilador.py` (archivo de otra tarea).

### Tabla de hallazgos
| Hallazgo (resumen) | Gravedad según agy | Veredicto | Motivo | Acción |
|---|---|---|---|---|
| `proponer()` escribe estado/propuestas solo al final del bucle; un fallo de `chat()` pierde propuestas y reenvía | alta | Fuera de alcance | Archivo de la tarea 08/etapa 4, no listado en este encargo | Anotado como sugerencia |
| `resolver()` toca `HISTORIAL_MD` antes de `TABLA_MD` y guarda `PROPUESTAS_JSON` al final | alta | Fuera de alcance | Archivo ajeno a este encargo | Anotado como sugerencia |
| `reportes_nuevos(...)[:MAX]` recorta antes de omitir reportes no verificados | media | Fuera de alcance | Archivo ajeno a este encargo | Anotado como sugerencia |
| `parsear_deltas()` usa `text.find("[")` del primer corchete | media | Fuera de alcance | Archivo ajeno a este encargo | Anotado como sugerencia |
| `estado["reportes"][...]["propuestas"]` cuenta deltas inválidos | baja | Fuera de alcance | Archivo ajeno a este encargo | Anotado como sugerencia |
| `--id` y `--todas` no son mutuamente excluyentes en `main()` | baja | Fuera de alcance | Archivo ajeno a este encargo | Anotado como sugerencia |

## Correcciones hechas
- Ninguna: no hubo hallazgos dentro del alcance de este encargo.

## Dependencias nuevas
- Ninguna (se usó `python-dotenv` y `SECRET_PATTERNS`, ya presentes).

## Costo estimado
- ~US$ 0.02 de la corrida (precios del preset, lectura/escritura moderadas); revisión agy sin costo en tokens (suscripción AI Pro).

## Pendientes para Jeremy
- Los 6 hallazgos de `src/systems/radar/etapa4_compilador.py` son de la etapa 4: decidir si se abren como encargo aparte.
- Etapa 2 (Cline escribe sus propios encargos) queda solo anotada en las reglas; no implementada.

