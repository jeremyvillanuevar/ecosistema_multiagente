---
tipo: bitacora
estado: vigente
fecha: 2026-12-17
tema: S2.46: Fixes de los 5 hallazgos de la prueba en vivo de Cline Desktop
resumen: Reglas raiz en .clinerules (COR-008), ruta canonica de ledgers y leer_ledger(), lock de concurrencia del workspace, recuperacion de muerte silenciosa sin fallback, --espera 18 y estandarizacion America/Lima.
---

# Bitácora — Encargo 38c (S2.46): Corrección de los 5 hallazgos de la prueba en vivo de Cline Desktop (17-dic-2026)

- **Fecha:** 2026-12-17 (America/Lima, UTC-5)
- **Rama:** `semana2` (cambios listos en working tree, sin commit ni push)
- **Conservación:** se conservaron íntegros los 7 archivos modificados de hoy (`BACKLOG.md` con `ROBUSTEZ-XQC-1..5`, `docs/archivo_despachos.md`, `docs/memoria/INDICE.md`, `docs/memoria/decisiones.md` con `ADR-005` y `COR-005..007`, `shared/ESTADO_PROYECTO.md`, `shared/RADAR_TECNOLOGICO.md` con sus filas nuevas, y `shared/lecciones_revisadas.jsonl` con `L002..L008`).

## 1. Los 5 bloques corregidos

1. **`.clinerules` + memoria persistente + `BACKLOG.md`:**
   - Se agregó la sección `## 6. Reglas operativas de la sesión raíz (despachador)` en `.clinerules` con las 7 obligaciones explícitas: cierre obligatorio de memoria (`memoria_consolidador --ejecutor agy`), prohibición de repreguntar dentro del alcance, ejecución en serie (sin despachos simultáneos), espera acotada `--detach --espera 18`, reintento sin fallback (`--agent`), fechas siempre en `America/Lima (UTC-5)` y rutas reales en `logs/`.
   - En `docs/memoria/decisiones.md` se agregó `COR-008` y en `docs/memoria/INDICE.md` su resumen (conservando `<= 150` líneas y `memoria_check --check` en verde).
   - En `BACKLOG.md`, la fila `MODO-NEXO-MCP` ahora lista explícitamente las alternativas de motor de búsqueda detrás de MCP (**BD vectorial**, **BD de grafos**, **SQLite FTS5** o **Markdown indexado**).

2. **Causa raíz y arreglo definitivo de `logs/ledger_despachos.jsonl`:**
   - **Causa raíz:** el ledger real en `src/core/ledger.py` (`_LEDGER_DEFAULT`), `src/core/presupuesto.py` y `src/core/backlog_revision.py` es `logs/delegacion_idempotencia.jsonl`, pero ni `.clinerules`, ni `shared/ontologia_ecosistema.md`, ni `src/skills/despachador/SKILL.md`, ni `src/skills/arquitecto-ecosistema/SKILL.md` documentaban esa ruta, por lo que Cline Desktop adivinó `logs/ledger_despachos.jsonl`.
   - **Arreglo:** se documentó la ruta canónica `logs/delegacion_idempotencia.jsonl` (junto a `logs/alertas_despachos.jsonl` y `logs/model_provenance.jsonl`) en los cuatro archivos y se agregó `leer_ledger(panel=None) -> list[dict]` en `src/core/ledger.py` (re-exportada en `src/core/delegacion.py`), que devuelve `[]` si el archivo no existe.

3. **Serialización de `cline-cli` (lock de workspace) + detección de muerte silenciosa + `--espera 18`:**
   - Lock en `ruta_logs_delegacion() / "delegacion_workspace.lock.json"` (`ruta_lock_workspace`, `adquirir_lock_workspace`, `liberar_lock_workspace`, `verificar_lock_workspace` en `src/core/ledger.py`), aislado por `ECOSISTEMA_DELEGATION_LOGS_DIR`.
   - Si existe lock con PID vivo (`presupuesto.pid_vivo(pid)`): fail-closed en `src/core/runner.py` devolviendo `completado=False`, `bloqueado_por_concurrencia=True`, `pid_activo`, `agent_id_activo`, `salida_activa` y `motivo`; `src/core/delegacion.py` sale con `RC_CONCURRENCIA = 7` (6 ya estaba asignado a `RC_LLAVE_PROPOSITO`).
   - Si existe lock con PID muerto: limpia el lock huérfano y, si su salida tiene `.meta.json` sin `.cierre.json`, la cierra como `fallido` (`motivo="muerte_silenciosa_sin_done"`).
   - Liberación automática del lock al terminar el hijo en `runner.py` (síncrono o `--detach` que termina en la ventana) y al cerrar en `src/core/cierre.py::cerrar_despacho()`.
   - Detección de muerte silenciosa en idempotencia: `runner.py` incluye `pid` y `salida` al anotar `estado="lanzado"`, `"fallido"` pasa a `ESTADOS_NO_BLOQUEANTES`, y `recuperar_despacho_muerto()` cierra como `fallido` (`muerte_silenciosa_sin_done`) cualquier `lanzado` cuyo PID murió sin `.cierre.json` ni `done`, habilitando el reintento inmediato con el mismo prompt/rol sin `--force` ni fallback. Se conserva compatibilidad con registros `lanzado` sin `pid`.
   - Default de `--espera` reducido a `18` s en `src/core/delegacion.py`, `src/core/runner.py`, `src/core/sesion_raiz.py` (`ESPERA_DEFAULT = 18`) y documentación operativa.

4. **Zona horaria `America/Lima` (UTC-5) + corrección de `shared/RADAR_TECNOLOGICO.md`:**
   - Corregido el pie de `shared/RADAR_TECNOLOGICO.md` de `18/12/2026` a `17/12/2026`.
   - Creado `src/core/tiempo_lima.py` (`ZONA_LIMA` con fallback a `timezone(timedelta(hours=-5))` ante `ZoneInfoNotFoundError`, `ahora_lima`, `hoy_lima_iso`, `hoy_lima_dmy`) y adoptado en `etapa1_curador.py`, `etapa2_analista_openrouter.py`, `etapa4_compilador.py` y `backlog_revision.py`.

5. **Bitácora, pruebas e índices:**
   - Pruebas unitarias herméticas nuevas en `src/core/test_lock_concurrencia.py` y `src/core/test_tiempo_lima.py` (US$0).
   - Bitácora `38c`, actualización de `docs/bitacora_cline/INDICE.md` y regeneración de `INDICE.md` con `src.core.gen_indice_docs`.
