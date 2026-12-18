---
tipo: bitacora
estado: vigente
fecha: 2026-12-17
tema: S2.45: Puente memoria_consolidador -> lecciones SkillOpt
resumen: Sincronizacion automatica en cierre de entregas desde docs/archivo_despachos.md y [CORRECCION] de docs/memoria/decisiones.md hacia shared/lecciones_revisadas.jsonl en estado pendiente.
---

# Bitácora — Encargo 38b (S2.45): Puente cierre de entregas (`memoria_consolidador`) -> lecciones SkillOpt

- **Fecha:** 2026-12-17 (America/Lima)
- **Rama:** `semana2` (cambios listos en working tree, sin commit ni push)
- **Alcance:** conectar el cierre bajo demanda de `src/core/memoria_consolidador.py` y las correcciones `[CORRECCION]` de `docs/memoria/decisiones.md` con `shared/lecciones_revisadas.jsonl` en estado `pendiente`, con gasto US$0 y sin tocar ningún `SKILL.md`.

## 1. Cambios realizados

- **`src/systems/skillopt/lecciones.py`:**
  - `validar_fuente(fuente)`: acepta el prefijo `memoria:` (p. ej. `memoria:COR-001` o `memoria:decisiones.md`), manteniendo compatibilidad con `manual`, `lecciones_purga:<version>` y `evals:<archivo>`.
  - `extraer_correcciones_memoria(ruta_decisiones)`: parsea secciones `### [CORRECCION] ...` de `docs/memoria/decisiones.md`, extrae el código `COR-...` para `fuente = "memoria:<id>"` (o `memoria:decisiones.md` si falta código), limpia marcadores Markdown simples como `**Corrección:**`, sanitiza con `sanitizar_sin_genealogia` y omite entradas vacías o marcadas como `[omitido: contenido genealogico]`.
  - `sincronizar_lecciones_cierre(...)`: combina candidatas de `archivo_despachos.md` y `decisiones.md`, deduplica idempotente por `(fuente, texto)`, crea entradas siempre en estado `pendiente` (`revisor=None`, `fecha_revision=None`, `nota=None`) y respeta estrictamente `dry_run=True` (sin crear ni escribir el JSONL).
  - CLI `importar`: soporta `--incluir-memoria`, `--decisiones <ruta>` y `--dry-run` manteniendo el comportamiento exacto previo cuando no se pasan estos flags.
- **`src/core/memoria_consolidador.py`:**
  - `consolidar_memoria(...)` incorpora `sincronizar_lecciones: bool = True` y `sincronizar_lecciones_fn=None` (por defecto `sincronizar_lecciones_cierre`).
  - En `dry_run=True`, reporta `lecciones_skillopt` sin escribir en disco; en `dry_run=False`, solo escribe si `proc.returncode == 0 and check_ok` (si falla, reporta `{"omitida": True, "motivo": "consolidacion_no_ok"}` sin tocar el JSONL).
  - `main()` imprime la línea resumen de SkillOpt en salida de texto.
- **Pruebas unitarias herméticas (`tmp_path`, US$0):**
  - `src/systems/skillopt/test_lecciones.py`: extracción de `[CORRECCION]` (incluyendo omisión genealógica), `sincronizar_lecciones_cierre`, idempotencia, respeto estricto a `dry_run=True`, invariante `pendiente`/`revisor is None` sin tocar `SKILL.md`, y CLI `importar --incluir-memoria --dry-run`.
  - `src/core/test_memoria_consolidador.py`: puente en `dry_run=True` y `dry_run=False`, idempotencia, bloqueo de escritura si falla `memoria_check`, y salida CLI `--dry-run`.
- **Documentación e índices:**
  - Actualizados `shared/RUNBOOK_SKILLOPT.md` (fecha `2026-12-17`), `.cline/rules/00-memoria.md` (sección 3), `docs/bitacora_cline/INDICE.md` y `INDICE.md` (vía `gen_indice_docs`).

## 2. Verificaciones ejecutadas

- `ruff check .`: limpio.
- `pytest -q`: suite completa en verde tras la última edición.
- `src.core.gen_indice_docs --check`: en verde.
- `src.core.memoria_check --check`: en verde.
- `src.core.memoria_consolidador --dry-run`: en verde, reporta detecciones de SkillOpt sin modificar `shared/lecciones_revisadas.jsonl`.
