---
tipo: bitacora
estado: historico
fecha: 2026-12-27
tema: Runbook del usuario: despliegue y despacho por MCP
resumen: Se añade la sección de despliegue en un ambiente nuevo (nueve pasos y fail-closed) y se deja la tool MCP como vía preferida de despacho, con la CLI como respaldo.
---

# 49 — Runbook: despliegue de ambiente y despacho por MCP

**Rol:** `documentador`. **Nivel:** 1 (autónomo). **Dueño:** `documentador`.
**Encargo:** `logs/encargo_documentador_runbook.md`. **Rama:** `PER1`. **Sin commit y sin push.**

## A) Qué se documentó

1. **Nueva sección §6 «Despliegue en un ambiente nuevo»** en
   `docs/runbooks/RUNBOOK_USUARIO.md`: bootstrap de un comando
   (`src.core.despliegue_ambiente --check` / `--aplicar`), tabla de los **nueve pasos** con lo que
   valida cada uno, qué significa `rc != 0` («ambiente incompleto», no «despacho fallido»), `--json`
   para automatizar la compuerta de CI/push, `--ruta-config`, y la nota **fail-closed**: sin el
   entorno virtual creado, `--aplicar` no instala nada y falla en `python_venv`. Enlaza a §3.1 y
   declara que la fuente es el script: la lógica no se copia.
2. **§3 «Despachar y vigilar sin bloquear»** partida en §3.1 (vía **preferida**: la tool MCP
   `despachar_y_esperar`, con la espera dentro de la llamada) y §3.2 (**respaldo**: `--detach
   --espera 18` + `--monitor --desacoplado/--estado`), con el criterio de cuándo se baja al respaldo
   y la advertencia de no re-despachar por un veredicto de negocio. §2 recibe una línea que apunta a
   §3.1 como vía preferida, para que el runbook no se lea como CLI-primero.
3. **Ficha YAML** conservada (`tipo: referencia`) con `fecha: 2026-12-27`, `tema` <= 60 caracteres y
   `resumen` actualizado al alcance nuevo.

**Posición elegida y por qué (una línea):** se insertó como **§6**, antes de «Mantenimiento de este
runbook» (que pasa a §7), porque así solo renumera una sección sin enlaces entrantes, mientras que
meterla antes de §2–§5 desplazaría cinco secciones y rompería la referencia interna «§3».

## B) Coherencia entre normas (reporte pedido)

- `.clinerules` § «VÍA DE DESPACHO OBLIGATORIA» y `.cline/rules/flujo_autonomo.md` (pasos 2 y 3 del
  despachador liviano y § «Sesión raíz») dicen lo mismo que el runbook ahora: **MCP preferido**,
  **CLI respaldo** solo por ausencia de la tool, servidor caído o error de infraestructura.
- **No hay contradicción que reportar.** Donde el runbook podía quedar desalineado (decía «no se
  vuelve a lanzar: se vigila» sin mencionar la tool) ya quedó alineado; ante cualquier conflicto
  futuro manda `.clinerules`.
- No se nombró ninguna variable de entorno ni el archivo de secretos en el texto nuevo. No se
  duplicó la matriz de roles (`shared/REGISTRO_ROLES.md`) ni la lógica del script.

## C) Evidencia (hora Lima, 2026-12-27)

```
despliegue_ambiente --check  ->  verde, 9 pasos OK (python_venv, mcp_entrada, mcp_command,
                                 mcp_args, mcp_cwd, mcp_timeout, mcp_disabled, mcp_auto_approve,
                                 import_modulo)
gen_indice_docs              ->  Generado INDICE.md (102 documentos con ficha, 32 excluidos). rc 0
gen_indice_docs --check      ->  INDICE.md OK (102 documentos con ficha, 32 excluidos). rc 0
memoria_check --check        ->  Memoria OK (INDICE.md=63/150 lineas, AGENTS.md=39/120 lineas). rc 0
```

Nota de método: `--check` lanzado **en paralelo** con la generación da un falso «INDICE.md
DESACTUALIZADO» (carrera de lectura/escritura). En secuencia da rc 0; conviene no paralelizar esas
dos órdenes.

## D) Pendiente

- Commit local y push a `PER1`: fuera de alcance por el encargo (sin commit, sin push).
- `scripts/push_semana2.ps1` **no** invoca `despliegue_ambiente --check`; si se quiere que un
  ambiente incompleto falle antes del push, es un cambio de `scripts/**` y lo propone `programador`.
