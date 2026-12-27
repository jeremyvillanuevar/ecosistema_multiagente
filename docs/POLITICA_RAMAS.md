---
tipo: norma
estado: vigente
fecha: 2026-12-26
tema: Politica de ramas (una rama por sesion)
resumen: main es la principal; PER1 la linea de esta PC; semana2 congelada; una rama por sesion en su worktree y cierre con arbol limpio.
---

# Política de ramas: una rama por **sesión**, no por tarea

> Verificable con `python -m src.core.politica_ramas --check` (nombre de rama + rama congelada +
> árbol limpio). Decidida por `arquitecto-ecosistema` el 26-dic-2026 (encargo `skillopt_ramas`).

## 1. Cuál es la rama principal

**`main` es la rama principal** (la de entrega): es la que GitHub marca por defecto
(`origin/HEAD -> origin/main`), la única protegida por PR + CI y el único destino de merge.

| Rama | Papel | Regla desde esta PC |
| :--- | :--- | :--- |
| `main` | **Principal / entrega** | Solo entra por PR con CI en verde (`gh pr merge --merge`, sin borrar la rama). Nunca push directo ni `--force`. |
| `PER1` | **Línea de integración de esta PC** | Base de las ramas de sesión y destino de su merge. |
| `sesion/<AAAA-MM-DD>-<slug>` | **Rama de una sesión de agente** | Se crea desde `PER1`, vive en su propio `git worktree`, se mergea a `PER1` con `--no-ff` al cerrar. |
| `semana2` | **Histórica, congelada** | No se trabaja, no se publica, no se mergea ni se renombra desde aquí. |

Por qué `main` y no `semana2`: `semana2` acumuló 20 commits sin PR (último merge a `main`,
PR #39) y `AGENTS.md` ya la declaró **intocable desde esta PC**. Una rama que no se puede
publicar desde aquí no puede ser la principal; seguir llamándola "principal" es lo que produjo
tres candidatas y dos documentos contradiciéndose.

## 2. Granularidad (criterio objetivo)

- **Una rama = una sesión de agente** (una conversación que ejecuta encargos). Es la unidad de
  aislamiento: dos sesiones son dos escritores, y los escritores se aíslan.
- **Un commit = un trabajo cerrado**. Dos trabajos en un commit están prohibidos: `a55b004`
  mezcló el enrutamiento con `requiere_validacion_usuario` y la matriz de competencias, y hoy
  no se puede revertir ni revisar uno sin el otro.
- **Una tarea NO es una rama.** Las ramas `feat/admin-genealogia` y
  `feat/enrutamiento-validacion-usuario` desaparecieron porque otra sesión renombró/limpió a
  `PER1` mientras corrían: una rama por tarea multiplica los nombres que otra sesión puede
  borrar sin saber qué hay dentro.

## 3. Anti-pisada: `git worktree` por sesión

El lock `logs/delegacion_workspace.lock.json` serializa **despachos**, pero no protege el
recurso que realmente se pisa: **el árbol de trabajo**. Prueba: hoy conviven 60+ archivos
modificados de sesiones anteriores, una carpeta `docs/investigacion/` de otra sesión y varios
módulos nuevos sin rastrear, todo en el mismo directorio.

Mecanismo elegido (uno solo, no un menú):

```powershell
# 1) cada sesion, su arbol y su rama (desde PER1, sin tocar el arbol principal)
git worktree add ..\Ecosistema_sesion_<slug> -b sesion/<AAAA-MM-DD>-<slug> PER1
# 2) se trabaja dentro de ese worktree (mismo .venv, ruta absoluta al interprete)
# 3) al cerrar el encargo: commit por nombre + arbol limpio + merge a PER1
git -C ..\Ecosistema_sesion_<slug> status --porcelain      # debe salir vacio
git switch PER1; git merge --no-ff sesion/<AAAA-MM-DD>-<slug>
```

Reglas duras que se derivan:

1. **Precondición del siguiente encargo:** el árbol queda limpio (`git status --porcelain`
   vacío) al cerrar. Si hay trabajo de otra sesión, **no se commitea**: se reporta.
2. **Nunca cambiar de rama en un árbol compartido:** `git switch`/`checkout` mueve el `HEAD` de
   *las dos* sesiones y arrastra sus cambios sin commitear. Por eso el aislamiento es el
   worktree, no el nombre de la rama.
3. **Un commit, un trabajo**, con `git add` de cada archivo por nombre (nunca `-A`/`.`).
4. Sin `--force`, sin `reset --hard`, sin borrar ramas ni etiquetas, sin reescribir historia.

**Transición (hoy):** mientras el árbol compartido tenga trabajo sin commitear de dos sesiones,
la sesión cierra en la rama actual (`PER1`) con commit por nombre y **sin cambiar `HEAD`**, que
es la acción menos invasiva para la otra sesión. El worktree se adopta al abrir la próxima
sesión, cuando el árbol esté limpio.

## 4. Merge y orden

1. `sesion/<...>` → `PER1` con `git merge --no-ff` (conserva el límite de la sesión: si un
   commit mezcla dos trabajos, se ve a quién reclamárselo).
2. `PER1` → `main` por **PR** con CI en verde; merge con `gh pr merge --merge` y **sin borrar**
   la rama.
3. `semana2` no participa: su contenido ya entró a `main` (PR #39) y sus 20 commits pendientes
   entran con el PR de `PER1`.

## 5. Qué hacer con las ramas actuales (requiere OK de Jeremy)

Nada de esto se ejecuta sin su aprobación (en esta entrega no hay push, ni borrado, ni
reescritura de historia):

```powershell
# a) publicar la linea de esta PC (hoy PER1 no existe en origin)
git push -u origin PER1

# b) abrir el PR de PER1 a main (CI debe estar en verde)
gh pr create --base main --head PER1 --title "PER1: matriz de competencias, gobierno de SKILL.md y politica de ramas"

# c) archivar la rama congelada (solo despues de (b), sin borrar nada local)
git tag -a archivo/semana2 -m "semana2 congelada 26-dic-2026; integrada en main via PER1" origin/semana2
git push origin archivo/semana2
```

`PER1` no se borra (es la línea de esta PC). Las ramas `feat/*` ya no existen: no hay nada que
consolidar, su contenido está en `PER1`.

## 6. Cumplimiento

| Compuerta | Qué verifica | Dónde corre |
| :--- | :--- | :--- |
| `python -m src.core.politica_ramas --check` | rama no congelada, nombre permitido, árbol limpio | cierre de cada encargo (local) |
| `python -m src.core.skillopt_gobierno --check` | cada `SKILL.md` tiene procedencia (sello o propuesta aprobada) | CI (`.github/workflows/ci.yml`) |
| `scripts/push_semana2.ps1` | rama, secretos, índice, memoria, pytest, ruff y árbol limpio | antes de cada push |

Pendiente para `programador` (fuera de la frontera de `arquitecto-ecosistema`): añadir
`politica_ramas --check` y `skillopt_gobierno --check` a la compuerta de
`scripts/push_semana2.ps1` y parametrizar el push a `PER1` (hoy el script apunta a `semana2`,
que está congelada).
