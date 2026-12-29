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

Exit code 2 si algo falla (fail-closed). Corre en CI y en
`scripts/sincronizar_pc.ps1 -Cierre` (que ya ejecuta `skillopt_gobierno --check`). El
cableado directo en `scripts/push_rama_pc.ps1` (el envoltorio heredado
`scripts/push_semana2.ps1` solo delega ahí) queda pendiente si se requiere correrlo también
en pushes fuera de `-Cierre`.

## 6. Reparto de autoridad: SkillOpt es el **vehículo**, no el que aprueba

Dictamen de `arquitecto-ecosistema` (26-dic-2026, encargo `encargo_skills_500_runbook`), y es
**código, no prosa**: se puede verificar leyendo los tres puntos donde se decide.

| Pregunta | Respuesta | Dónde se comprueba |
| :--- | :--- | :--- |
| ¿SkillOpt aprueba un cambio de `SKILL.md`? | **No.** SkillOpt lo *propone*, lo *valida* y lo *evalúa* (antes/después) y lo deja `pendiente`. | `proponer.py` escribe la propuesta en estado pendiente; no hay ninguna ruta que apruebe por sí sola. |
| ¿Quién aprueba? | **Jeremy o Nexo**, y nadie más. | `REVISORES_VALIDOS = ("Jeremy", "Nexo")` en `src/systems/skillopt/lecciones.py`; `aplicar.py` y `rechazar.py` lo exigen en `--aprobado-por` / `--rechazado-por`. |
| ¿Quién escribe el `SKILL.md`? | El **dueño del documento**: `arquitecto-ecosistema`. Ningún otro rol lo edita. | `escribe_en`/`nivel_2_en` del SSOT (`src/skills/*/SKILL.md` solo en ese rol). |
| ¿Quién firma el **sello**? | Quien declara la procedencia **con la aprobación ya dada**: el dueño ejecuta `--sellar`, pero `--aprobado-por Jeremy\|Nexo` es obligatorio en origen `manual`. | `skillopt_gobierno.sellar()`: origen `manual:` sin revisor válido ⇒ `ErrorSello` (rc 2). |
| ¿Y en origen `skillopt:`? | No se firma nada: la evidencia es la propuesta aprobada. El sello es opcional y no lleva `--aprobado-por`. | `sellar()` solo exige `--aprobado-por` para `manual:`; con `skillopt:` valida que el contenido sea el `SKILL.propuesto.md` aprobado. |

**Regla de derivación (cuándo cada camino):**

1. **SkillOpt (vehículo completo)** cuando el cambio es una **mejora de conducta** del rol que hay
   que *medir*: lección `pendiente` → `revisar --revisor Jeremy|Nexo` → `proponer --rol <rol>`
   (banco antes/después) → `aplicar --aprobado-por Jeremy|Nexo`.
2. **Sello manual** cuando el cambio es una **decisión de gobernanza ya tomada y verificable** (una
   norma, una rama, un nivel de autonomía, una frontera) que no se puede "medir" en un banco:
   `--sellar --origen manual:<referencia> --aprobado-por Jeremy|Nexo --nota "<qué y por qué>"`.
   El sello **no sustituye la aprobación**: la declara y deja rastro de quién la dio.
## 7. Los tres `SKILL.md` que estaban fuera de flujo (26-dic-2026): aprobados y sellados

Los tres cambios ya estaban escritos en el árbol sin propuesta ni sello. Dictamen: **aprobados**
(los tres corrigen una contradicción real y son mínimos), **sin pasar por el banco de SkillOpt**
porque son decisiones de gobernanza, no conductas medibles. Se sellan con
`--origen manual:revision-skills-500-26dic2026 --aprobado-por Jeremy` y su nota de procedencia.

| Rol | Cambio | Veredicto | Por qué |
| :--- | :--- | :--- | :--- |
| `admin-genealogia` | Nivel 1 incluye el bloque `<!-- conteos:auto -->` (dato derivado, sin aprobación); Nivel 2 = prosa de `AGENTS.md`/`decisiones.md` **fuera** de los marcadores | **Aprobado** | Es ADR-011 aplicado: el conteo es dato derivado del `.ged` y lo escribe un script; pedir aprobación para un número generado es fricción sin juicio. |
| `arquitecto-ecosistema` | Rama de trabajo `PER1`; `semana2` **intocable** (sin push/merge/rename/delete/reset/rebase); merge a `main` solo con CI verde | **Aprobado** | Registro histórico del 26-dic-2026: entonces la política vigente usaba `PER1`. Desde el 29-dic-2026 la política vigente (`docs/POLITICA_RAMAS.md`) usa ramas por PC (`YOSI`, `PER0`, ...) y trata `semana2`, `PER1` y `version-unificada` como históricas. |
| `despachador` | Paso 0 del modo encargo: anotar `Nivel:` y `Dueño:`; Nivel 2 sin aprobación explícita ⇒ detenerse y preguntar | **Aprobado** | Es la regla 8 de `.clinerules` hecha operativa en el único rol que abre encargos. |

## 8. El límite de 500 líneas por módulo del despacho

**Qué es.** `src/core/test_delegacion.py::test_ningun_modulo_del_despacho_supera_500_lineas`
exige `< 500` líneas en cada módulo del árbol de despacho. No es una regla de estilo: es el
**síntoma medible** de que una responsabilidad no se movió.

**Por qué existe.** `delegacion.py` es la **fachada CLI**: resuelve opciones y delega en `runner`
(lanzar), `monitor` (esperar) y `ledger` (idempotencia). Una fachada que crece está acumulando
lógica que debería vivir en un módulo propio, y esa lógica deja de ser testeable por separado.

**Por qué se rompió (26-dic-2026).** El refactor de otra sesión añadió cinco módulos
(`frenos_cli`, `lock_workspace`, `proceso_hijo`, `git_bin`, `aviso_procedencia`) pero **dejó el
parseo de frenos y el aviso de override dentro de `delegacion.py`**: la fachada creció a 507 líneas
en vez de adelgazar. Peor: `frenos_cli` ya tenía `avisar_override_minutos` y la fachada lo
**duplicaba** en línea.

**Quién lo arregla.** `src/core/**` es frontera de `arquitecto-ecosistema`, así que el reparto lo
decide él y él lo aplica; lo que caiga en `src/systems/**` o `scripts/**` lo implementa
`programador`. El arreglo de esta vez: el aviso se invoca desde `frenos_cli` (una copia menos) y el
bloque de opciones de motor/llave/flujo se movió a `cli_opciones.py` (486 líneas en la fachada).

**Qué cubre.** Los quince módulos del despacho, incluidos los nuevos y `monitor_desacoplado`. Un
límite que solo cubre los módulos viejos deja pasar el movimiento inverso: vaciar la fachada en un
módulo nuevo igual de gordo. La prueba también falla si un módulo de la lista **desaparece**
(lista obsoleta), para que nadie la deje mintiendo.

**Cómo se evita que vuelva a pasar.** El mensaje del `assert` **nombra a quien mueve el código**
(`arquitecto-ecosistema` decide el reparto, `programador` implementa) y dice explícitamente que
"pasar código a un módulo nuevo sin adelgazar el de origen no arregla nada". Un mensaje que solo
dice "tiene 507 líneas" no dice qué hacer.


