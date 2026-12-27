---
tipo: norma
estado: vigente
fecha: 2026-12-26
tema: Gobierno de SKILL.md via SkillOpt (flujo y compuerta)
resumen: Un SKILL.md solo cambia por propuesta evaluada y aprobada; el sello de procedencia y la compuerta de CI cierran la edicion manual.
---

# Gobierno de `SKILL.md`: el único camino es SkillOpt

> Verificable con `python -m src.core.skillopt_gobierno --check` (CI) y
> `python -m src.core.skillopt_gobierno --sellar --origen ...` (dueño del `SKILL.md`).
> Dictamen de `arquitecto-ecosistema`, 26-dic-2026 (encargo `skillopt_ramas`).

## 1. Qué hace hoy cada pieza de SkillOpt

| Pieza | Qué produce / exige |
| :--- | :--- |
| `src/systems/skillopt/lecciones.py` | Registro `shared/lecciones_revisadas.jsonl`. `agregar`/`importar` crean lecciones en estado `pendiente` con `revisor: null`; `revisar --revisor Jeremy|Nexo` las pasa a `aprobada`/`descartada` (único punto con revisor). |
| `proponer.py` | Junta el `SKILL.md` vigente + lecciones **aprobadas** del rol + últimos `logs/evals`, pide a `agy` el documento completo, lo valida con `_validacion.validar_skill_propuesto`, lo evalúa antes/después en el banco y deja `shared/skillopt/propuestas/<stamp>/` con `SKILL.propuesto.md`, `cambios.diff`, `evaluacion.json` (incluye `sha256_skill_base`) y `resumen.md` en estado **pendiente de aprobación**. |
| `aplicar.py` | Único camino que escribe el `SKILL.md`. Exige `--aprobado-por Jeremy|Nexo`, propuesta no aprobada ni rechazada antes, `sha256_skill_base` **igual** al `SKILL.md` vigente (si alguien lo tocó, falla), y el contrato completo del validador. Escribe `aprobacion.json` y actualiza `resumen.md`. |
| `rechazar.py` | Exige `--rechazado-por Jeremy|Nexo` y `--motivo` no vacío; escribe `rechazo.json`. Nunca toca el `SKILL.md`. |
| `listar.py` | Estado de cada propuesta: `pendiente` / `aprobada` / `rechazada` con sus puntajes y costo. |
| `_validacion.py` | El candado: tamaño, `## MODELO REQUERIDO (Directiva de Spawn)` idéntico carácter por carácter, frontmatter con `name`/`description`, `PROHIBIDO` junto a la vía de equipos, sin letras de unidad a mano y sin patrones de secreto. |

## 2. Editar un `SKILL.md` a mano **salta** SkillOpt

La matriz de competencias (`a55b004`) editó los 8 `SKILL.md` directamente. Eso omitió: la
lección revisada, la propuesta con banco antes/después, el `--aprobado-por` y la evidencia en
`shared/skillopt/propuestas/`. No dejó las lecciones desincronizadas (siguen en `pendiente`,
que es su estado correcto hasta que alguien las revise), pero dejó el cambio **sin
procedencia**: hoy no se puede responder "¿quién aprobó este texto y con qué evidencia?".

`aplicar.py` valida el contrato, pero solo cuando se le llama: una edición directa lo salta.

## 3. Flujo correcto de punta a punta (una sola regla)

1. **Lección** (`pendiente`) en `shared/lecciones_revisadas.jsonl`, con `fuente` trazable.
2. **La revisa Jeremy o Nexo**: `python -m src.systems.skillopt.lecciones revisar --id L0NN --estado aprobada|descartada --revisor Jeremy`.
3. **Se convierte en propuesta**: `python -m src.systems.skillopt.proponer --rol <rol> [--casos N --tope-usd 0.10]` → carpeta en `shared/skillopt/propuestas/` con su evaluación antes/después.
4. **La aplica el dueño del `SKILL.md`** (`arquitecto-ecosistema`), nunca otro rol: `python -m src.systems.skillopt.aplicar --propuesta shared/skillopt/propuestas/<dir> --aprobado-por Jeremy`.
5. **Evidencia que queda**: `SKILL.propuesto.md` + `cambios.diff` + `evaluacion.json` + `aprobacion.json` en la carpeta de la propuesta.
6. **Cierre**: `aplicar` (aplicada) o `rechazar` con motivo (descartada). Una propuesta no se queda a medias.
7. **Compuerta**: `python -m src.core.skillopt_gobierno --check` en CI. Un `SKILL.md` es legítimo
   si coincide con su **sello** o con el `SKILL.propuesto.md` de una **propuesta aprobada** del
   mismo rol; cualquier otra edición deja la compuerta en rojo hasta que el dueño declare la
   procedencia con `--sellar`.

## 4. Remediación retroactiva de la matriz (`a55b004`)

Sin reescribir historia y sin borrar lecciones, lo que se registra es la **procedencia
declarada** del contenido commiteado:

```powershell
python -m src.core.skillopt_gobierno --sellar --todos --ref HEAD \
  --origen manual:matriz-competencias-a55b004 --aprobado-por Jeremy \
  --nota "Registro retroactivo: la matriz edito los 8 SKILL.md sin propuesta SkillOpt"
```

- El sello vive en `src/core/skills_gobernanza.json` (junto a `ssot_gobernanza.json`) y guarda
  por rol: `sha256`, `origen`, `aprobado_por`, `fecha`, `ref` y `nota`.
- `--ref HEAD` certifica **lo commiteado** (lo que verifica el CI); sin `--ref` certifica el
  árbol de trabajo.
- Una edición manual posterior exige `--aprobado-por Jeremy|Nexo`: es Nivel 2, la aprueba el
  dueño del `SKILL.md`, no el editor.
- El histórico de la matriz queda además en su commit y en `docs/bitacora_cline/`; el sello no
  reescribe nada, solo dice "esto se commiteó así y esta es su procedencia".

## 5. Qué se verifica en la compuerta (`--check`)

1. Cada `src/skills/*/SKILL.md` cumple el **contrato** del validador (mismo que `aplicar.py`).
2. Cada `SKILL.md` tiene **procedencia**: sello vigente o propuesta aprobada con el mismo
   contenido.
3. Los **sellos huérfanos** (rol sellado sin archivo) se reportan.
4. El **registro de propuestas** es coherente: nunca aprobada y rechazada a la vez; aprobación
   con revisor `Jeremy|Nexo` y fecha; rechazo con motivo.
5. El **registro de lecciones** es coherente: ids `L<nnn>` únicos, `estado` válido, `pendiente`
   sin revisor y revisada con revisor + `fecha_revision`.

Exit code 2 si algo falla (fail-closed). Corre en CI; su cableado en
`scripts/push_semana2.ps1` queda como pendiente para `programador` (esa ruta no es de
`arquitecto-ecosistema`).
