---
tipo: norma
estado: vigente
fecha: 2026-12-29
tema: Politica de ramas por PC y relevo entre PCs
resumen: main es la unica rama principal; cada PC trabaja en su rama corta en mayusculas (YOSI, PER0); semana2, PER1 y version-unificada son historicas; relevo con sincronizar_pc.ps1.
---

# Política de ramas: una rama por **PC** y relevo limpio

> Verificable con `python -m src.core.politica_ramas --check` (nombre de rama + ramas históricas
> + árbol limpio). Decidida por Jeremy el 29-dic-2026.

## 1. Cuál es la rama principal y cuáles son las ramas de PC

**`main` es la única rama principal** (la de entrega): es la que GitHub marca por defecto
(`origin/HEAD -> origin/main`), la única protegida por PR + CI y el único destino de merge.

| Rama | Papel | Regla |
| :--- | :--- | :--- |
| `main` | **Única rama principal / entrega** | Solo entra por PR con CI en verde (`gh pr merge --merge`, sin borrar ramas). Nunca push directo a `main`, nunca `--force`. |
| `YOSI` | **Rama de la laptop `YOSI-LAPTOP`** | Rama de trabajo de esa PC. Se publica con `scripts/push_rama_pc.ps1` o `scripts/sincronizar_pc.ps1 -Cierre`. |
| `PER0` | **Rama de la PC `PER02400091`** | Rama de trabajo de esa PC. Se publica con `scripts/push_rama_pc.ps1` o `scripts/sincronizar_pc.ps1 -Cierre`. |
| `<NOMBRE_PC>` | **PC nueva** | Patrón corto en mayúsculas: `^[A-Z][A-Z0-9]{1,15}$`. Se crea desde `main`. |
| `sesion/<slug>` | **Aislamiento opcional en worktree** | Opcional dentro de una PC: se crea desde la rama de la PC y se mergea a ella (`--no-ff`). No es obligatoria. |
| `semana2`, `PER1`, `version-unificada` | **Históricas** | No se trabaja ni se publica en ellas, pero **no se borran**. |

## 2. Granularidad (criterio objetivo)

- **Una rama = una PC** (o, de forma opcional, una sesión de agente en su propio `git worktree`
  creado desde la rama de la PC).
- **Un commit = un trabajo cerrado.** Nunca mezclar dos trabajos independientes en un commit.
- **Una tarea NO es una rama.** Las ramas tipo `feat/*` se rechazan por `politica_ramas --check`.

## 3. Relevo entre PCs

Jeremy trabaja en una PC a la vez, sincroniza y sigue en la otra, alternando. El ciclo tiene
4 pasos fijos:

1. **Al empezar en una PC:** `git fetch origin` + traer `origin/main` a la rama de la PC
   (fast-forward si se puede o merge, nunca `--force` ni `reset --hard`).
   ```powershell
   & .\scripts\sincronizar_pc.ps1 -Inicio
   ```
   El script aborta si hay cambios rastreados sin commit y recuerda verificar en qué PC corre el
   bot de Telegram (`EcosistemaBuzonOrdenes`), que debe ejecutarse en **una sola PC a la vez**.
2. **Trabajar y commitear** en la rama de la PC (`YOSI`, `PER0`, ...), con `git add` por nombre.
3. **Al terminar en esa PC:** verificaciones rápidas + push de la rama de la PC + PR a `main`
   (o informar el PR abierto existente; no hace merge automático).
   ```powershell
   & .\scripts\sincronizar_pc.ps1 -Cierre
   ```
   Cuando el CI esté en verde: `gh pr merge --merge` (sin borrar ramas).
4. **En la otra PC:** repetir desde el paso (1).

## 4. Aislamiento opcional: `git worktree` (`sesion/<slug>`)

Cuando convivan dos escritores en la **misma** PC, las ramas `sesion/<slug>` en su propio
`git worktree` siguen disponibles como aislamiento opcional (no obligatorio):

```powershell
# 1) desde la rama de la PC (ej. YOSI o PER0)
git worktree add ..\Ecosistema_sesion_<slug> -b sesion/<AAAA-MM-DD>-<slug> <RAMA_PC>
# 2) al cerrar el encargo: commit por nombre + arbol limpio + merge a la rama de la PC
git -C ..\Ecosistema_sesion_<slug> status --porcelain      # debe salir vacio
git switch <RAMA_PC>; git merge --no-ff sesion/<AAAA-MM-DD>-<slug>
```

Reglas duras que se mantienen:

1. **Precondición del siguiente encargo:** el árbol queda limpio (`git status --porcelain`
   vacío) al cerrar. Si hay trabajo ajeno sin commitear, **no se commitea**: se reporta.
2. **Nunca cambiar de rama en un árbol compartido** con cambios sin commitear.
3. **Un commit, un trabajo**, con `git add` de cada archivo por nombre (nunca `-A`/`.`).
4. Sin `--force`, sin `reset --hard`, sin borrar ramas ni etiquetas, sin reescribir historia.

## 5. Merge y orden

1. Opcional: `sesion/<slug>` → rama de la PC (`YOSI`, `PER0`, ...) con `git merge --no-ff`.
2. Rama de la PC → `main` por **PR** con CI en verde; merge con `gh pr merge --merge` y **sin
   borrar** la rama.
3. Las ramas históricas (`semana2`, `PER1`, `version-unificada`) no participan y no se borran.

## 6. Cumplimiento

| Compuerta | Qué verifica | Dónde corre |
| :--- | :--- | :--- |
| `python -m src.core.politica_ramas --check` | rama no histórica, nombre permitido (`main`, rama de PC o `sesion/<slug>`), árbol limpio | cierre de cada encargo (local) |
| `python -m src.core.skillopt_gobierno --check` | cada `SKILL.md` tiene procedencia (sello o propuesta aprobada) | CI (`.github/workflows/ci.yml`) y `sincronizar_pc.ps1 -Cierre` |
| `scripts/push_rama_pc.ps1` | rama válida (rechaza `main` e históricas), secretos, índices, memoria, pytest, ruff y árbol limpio; sube `git push -u origin <rama>` | antes de cada push (`push_semana2.ps1` solo delega aquí) |
| `scripts/sincronizar_pc.ps1 -Inicio / -Cierre` | relevo entre PCs (fetch + merge `origin/main` / checks + push + PR a `main`) | inicio y cierre de trabajo en cada PC |
