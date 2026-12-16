---
tipo: bitacora
estado: vigente
fecha: 2026-12-16
tema: F3 evals por modelo-rol y comparador
resumen: Opciones --ids/--modelo-rol/--etiqueta en ejecutar_evals (solo clon) y comparador comparar_modelos.py con tabla Markdown por rol y modelo.
---

# Encargo 36u — S2.38 (F3): evals por modelo-rol y comparador

Fecha: 16-dic-2026 (Lima). Rama `semana2`. Autor: `programador` (partes A y B).

## 1. Qué se implementó

### Parte A (`src/systems/evals/ejecutar_evals.py` y `test_ejecutar_evals.py`)

- Nuevas opciones CLI:
  - `--ids ID1,ID2`: filtra y ordena casos de tipo `tarea` (tiene prioridad sobre `--tareas`).
  - `--modelo-rol MODEL`: sobrescribe el modelo del rol evaluado **solo dentro del clon** (`roles[rol_esperado]` y `allowlist`), rechazando `consulta-genealogia`.
  - `--etiqueta TEXTO`: etiqueta opcional (`[A-Za-z0-9_-]+`) registrada en `cabecera.etiqueta`.
- Sin `--tareas` ni `--ids` (o con `--solo-ruteo`), nunca se gasta dinero; usar `--modelo-rol` o `--etiqueta` sin `--tareas`/`--ids` falla en cerrado (rc `1`).
- Cada ficha de resultado en `logs/evals/resultados_*.json` ahora guarda `modelo_evaluado`, `cierre_estado` y `procedencia_veredicto`.

### Parte B (`src/systems/evals/comparar_modelos.py` y `test_comparar_modelos.py`)

- Lee rutas explícitas de `resultados_*.json` o un patrón `--patron` restringido a `logs/evals` (por defecto `resultados_*.json` si no se pasan rutas).
- Agrupa por `(rol_esperado, modelo_evaluado)` —las corridas antiguas sin `modelo_evaluado` se agrupan como `"(sin dato)"`— y genera una tabla Markdown con:
  `rol | modelo | n casos | casos con puntaje | puntaje medio | fallos/timeouts/sin respuesta | costo agente total | costo agente medio por caso | costo juez | duración media (s) | cierres distintos de completado`
- Incluye debajo la tabla `Totales por modelo` y el bloque `Gasto total`.
- Opción `--salida <archivo.md>` para guardar el reporte en disco; nunca lee ni imprime consultas, respuestas, justificaciones ni secretos.

## 2. Garantía de aislamiento del modelo (solo en el clon)

- `validar_clon_para_modelo` exige que el clon resuelto viva estrictamente dentro de `dir_clones` y rechaza `RAIZ_PRINCIPAL` (y `raiz` en pruebas).
- `aplicar_modelo_rol_en_clon` edita únicamente `roles[rol_esperado]` y `modelos[modelo]` dentro de `src/core/config_roles_modelos.json` y `src/core/config_guardrails_llm.json` del clon; nunca toca el SSOT real, su sello ni la allowlist real.
- `ejecutar_tareas` toma huellas SHA-256 tras `hook_clon` para no marcar la inyección como `alcance_violado`, pero sigue detectando si el agente altera esos archivos durante el despacho, y verifica `principal_modificado` al terminar.

## 3. Ejemplos de uso

```powershell
# Ruteo determinista gratis (sin gasto)
& .venv\Scripts\python.exe -m src.systems.evals.ejecutar_evals --solo-ruteo

# Evaluar tareas concretas con un modelo alternativo solo en el clon
& .venv\Scripts\python.exe -m src.systems.evals.ejecutar_evals --ids T01,T02 --modelo-rol qwen/qwen3-coder:free --etiqueta exp_qwen

# Comparar resultados y exportar tabla Markdown
& .venv\Scripts\python.exe -m src.systems.evals.comparar_modelos --patron "resultados_*.json" --salida logs/evals/comparacion.md
```

## 4. Verificación

- Pruebas unitarias herméticas con dobles y `tmp_path` en `src/systems/evals/test_ejecutar_evals.py` y `src/systems/evals/test_comparar_modelos.py` (sin corridas reales ni gasto).
- Suite completa (`pytest`), `ruff check .`, `audit_secrets`, `candado_ssot --check`, `gen_registro_roles --check`, `gen_indice_docs --check`, `--solo-ruteo` y `barrera_comandos --autoprueba`.
