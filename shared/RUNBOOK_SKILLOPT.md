---
tipo: referencia
estado: vigente
fecha: 2026-12-17
tema: Runbook SkillOpt y juez agy seleccionable
resumen: Como importar y revisar lecciones, generar propuestas de SKILL.md evaluadas en clones, aplicarlas con aprobacion humana y usar el juez agy con calibracion Haiku.
---

# Runbook: SkillOpt y lecciones revisadas (S2.33)

SkillOpt cierra el ciclo entre las lecciones observadas en corridas pasadas (`lecciones_purga`, `evals`, notas manuales) y la mejora controlada de los `src/skills/<rol>/SKILL.md`, evaluando antes/después en clones desechables y exigiendo aprobación humana (`Jeremy` o `Nexo`) antes de tocar el repositorio.

## 1. Registro de lecciones revisadas

Archivo: `shared/lecciones_revisadas.jsonl` (una lección JSON por línea).
Solo las lecciones en estado `aprobada` alimentan SkillOpt. Todo texto pasa por redacción de secretos y filtrado genealógico (`[omitido: contenido genealogico]`).

```powershell
# 1) Importar bloques «### Lecciones (IA, revisar)» desde docs/archivo_despachos.md (idempotente)
& .venv\Scripts\python.exe -m src.systems.skillopt.lecciones importar

# 1b) Incluir secciones «### [CORRECCION] ...» desde docs/memoria/decisiones.md (fuente `memoria:<id>`, siempre `pendiente`)
& .venv\Scripts\python.exe -m src.systems.skillopt.lecciones importar --incluir-memoria --dry-run
& .venv\Scripts\python.exe -m src.systems.skillopt.lecciones importar --incluir-memoria

# 2) Listar lecciones (filtros opcionales: --estado, --rol)
& .venv\Scripts\python.exe -m src.systems.skillopt.lecciones listar --estado pendiente

# 3) Agregar una leccion manual o desde evals
& .venv\Scripts\python.exe -m src.systems.skillopt.lecciones agregar --rol programador --texto "Citar archivo y codigo de salida exacto en respuestas de solo lectura." --fuente manual

# 4) Aprobar o descartar (SOLO revisor Jeremy o Nexo)
& .venv\Scripts\python.exe -m src.systems.skillopt.lecciones revisar --id L001 --estado aprobada --revisor Jeremy --nota "Verificada"
```

**Puente automático al cierre de entregas (S2.45):** al cerrar una entrega con `python -m src.core.memoria_consolidador` (cuando el agente y `memoria_check --check` pasan, y sin `--dry-run`), se ejecuta automáticamente `sincronizar_lecciones_cierre(...)` para importar de forma idempotente las lecciones nuevas de `docs/archivo_despachos.md` y las `[CORRECCION]` de `docs/memoria/decisiones.md` (fuente `memoria:<id>`, omitiendo contenido genealógico). Todas entran siempre en estado `pendiente` (`revisor: null`), sin llamadas a OpenRouter y sin modificar ningún `SKILL.md`.

## 2. Proponer y evaluar una mejora de SKILL.md

`proponer` junta el `SKILL.md` actual del rol, las lecciones aprobadas (del rol + generales) y los últimos resultados del banco (`logs/evals/resultados_*.json`), llama a `agy` en solo lectura desde una carpeta temporal (`--mode plan --sandbox --print-timeout 10m --output-format text`), valida que la sección `## MODELO REQUERIDO (Directiva de Spawn)` quede **idéntica** y evalúa actual vs propuesto en clones desechables (llave `pruebas-juez`).

```powershell
# Evaluando hasta 2 casos de tarea del rol con tope total de US$ 0.10
& .venv\Scripts\python.exe -m src.systems.skillopt.proponer --rol programador --casos 2 --tope-usd 0.10

# Solo generar propuesta + diff + resumen (sin gastar en despachos del banco)
& .venv\Scripts\python.exe -m src.systems.skillopt.proponer --rol programador --sin-evaluar
```

Cada propuesta se guarda en `shared/skillopt/propuestas/<AAAAMMDD_HHMM>_<rol>/`:
- `SKILL.propuesto.md`: borrador completo validado.
- `cambios.diff`: diff unificado contra `src/skills/<rol>/SKILL.md`.
- `evaluacion.json`: notas antes/después por caso, juez usado, calibración y costos.
- `resumen.md`: lecciones usadas, puntajes, recomendación y comando de aprobación (`estado: pendiente de aprobación`).

## 3. Revisar, listar, aplicar o rechazar propuestas

Nada se aplica automáticamente. El único camino para copiar un `SKILL.propuesto.md` al repositorio exige `--aprobado-por Jeremy|Nexo` y vuelve a validar `MODELO REQUERIDO`. Para descartar una propuesta sin tocar ningún `SKILL.md`, usa `rechazar` con `--rechazado-por Jeremy|Nexo` y `--motivo`:

```powershell
# Listar propuestas y su estado (pendiente | aprobada | rechazada)
& .venv\Scripts\python.exe -m src.systems.skillopt.listar

# Aplicar (NO hace commit ni sella el SSOT)
& .venv\Scripts\python.exe -m src.systems.skillopt.aplicar --propuesta shared\skillopt\propuestas\<AAAAMMDD_HHMM>_<rol> --aprobado-por Jeremy

# Rechazar/descartar una propuesta pendiente (NO modifica ningun SKILL.md)
& .venv\Scripts\python.exe -m src.systems.skillopt.rechazar --propuesta shared\skillopt\propuestas\<AAAAMMDD_HHMM>_<rol> --rechazado-por Jeremy --motivo "Motivo del descarte"
```

Sin `--aprobado-por`, `aplicar` no modifica ningún archivo. Una propuesta aprobada no puede rechazarse y una rechazada no puede aplicarse (fail-closed). Como `MODELO REQUERIDO` no puede cambiar, `src/core/config_roles_modelos.json` (SSOT) y `candado_ssot` no se ven afectados; si en otra tarea cambiara el SSOT, el sellado corresponde únicamente a `arquitecto-ecosistema` por la vía de `delegacion`.

## 4. Juez agy seleccionable, fallback y costos

En `src/systems/evals/config_evals.json`:
- `"juez": "agy" | "openrouter"` (default `"agy"`).
- `"modelo_juez_agy": "gemini-4-neon-high"` (juez por CLI `agy --mode plan --sandbox --print-timeout 5m --output-format json --json-schema ...`).
- `"modelo_juez": "anthropic/claude-haiku-5.5"` (respaldo OpenRouter con la llave `pruebas-juez`).
- `"muestra_calibracion": 0.1` (~10 % determinista de los casos, mínimo 1 si hay ≥ 1 caso, se juzga también con Haiku para medir el acuerdo).

**Costos y cuota de agy:**
- El juez `agy` y el generador de propuestas (`gemini-4-hydrogen-high`) consumen **cuota de Antigravity** (sin cobro directo OpenRouter; revisar con `agy usage`). Si `agy` falla (no instalado, sin cuota, timeout o JSON inválido), el juez cae automáticamente a Haiku OpenRouter y lo registra en `juez_usado` / `fallback_juez`.
- Los despachos de los agentes de prueba en los clones y las llamadas de respaldo/calibración a Haiku usan la llave `pruebas-juez` (`%USERPROFILE%\.cline-keys\pruebas-juez.env`) y respetan el `--tope-usd` configurado (`0.10` por defecto en SkillOpt, `0.05` en `config_evals.json`).

## 5. Revisión periódica de `BACKLOG.md` (manual, solo propuestas)

La revisión local de `BACKLOG.md` contra bitácoras, `shared/ESTADO_PROYECTO.md`, conteos de evals/idempotencia y rutas en disco se ejecuta **a mano** (o la agenda Jeremy fuera del repo; no hay tareas programadas instaladas):

```powershell
& .venv\Scripts\python.exe -m src.core.backlog_revision
```

Opera en solo lectura (`--dry-run` por defecto), genera únicamente una propuesta Markdown en `logs/backlog_revision/propuesta_<AAAAMMDD_HHMMSS>.md` y nunca modifica `BACKLOG.md`.
