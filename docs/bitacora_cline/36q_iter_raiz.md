---
tipo: bitacora
estado: vigente
fecha: 2026-12-16
tema: Encargo 36q (S2.35) — ITER-RAIZ, monitor desacoplado y cierre parcial
resumen: Monitor --desacoplado/--estado en logs/deleg_<tag>.monitor.json, bloque parcial en cierres cortados (sin texto en consulta-genealogia), propuesta de skill y pruebas con dobles.
---

# Encargo 36q — S2.35: ITER-RAIZ, menos iteraciones perdidas en esperas y cierre parcial útil al cortar

Fecha: 16-dic-2026 (Lima). Rama `semana2`. Autor: `programador` (respaldo agy).
Directorio de trabajo: `C:\Proyectos\Ecosistema_Multiagente`.

## 1. Diagnóstico verificado

Se inspeccionaron directamente los cuatro JSONL de `logs/` citados en el encargo (todos en `estado: detenido_por_iteraciones`, `iteraciones: 101`, `max_iteraciones: 100`, `sesion: "raiz"`):

| Salida | Flujo | Costo raíz real | Conteo observado | Último texto del agente |
|---|---|---:|---|---|
| `logs/deleg_d6f082bdbacc.out.json` | `bloque-d` | US$ 0.044474 | `read_files`: 20, `run_commands`: 73, `editor`: 10 (27 refs a `deleg_*.out.json`) | `"Now I'll complete the bitácora 28 with my review, real costs, deviations and bank proposals."` |
| `logs/deleg_e03fa3fe3540.out.json` | `bloque-e1` | US$ 0.058068 | `read_files`: 9, `run_commands`: 95, `editor`: 14 (44 refs a `deleg_*.out.json`) | `"E1a verified independently (604 passed / 1 skipped...). Now pinning the E1b bas"` |
| `logs/deleg_78c6be23e9b5.out.json` | `backlog-f1` | US$ 0.049120 | `read_files`: 5, `run_commands`: 81, `editor`: 14 (26 refs a `deleg_*.out.json`) | `"33c cerrado (\`completado\`, MATCH, 91 iters, US$0.0356). Reviso el diff:"` |
| `logs/deleg_4e432bbaf93f.out.json` | `buzon` | US$ 0.045121 | `read_files`: 12, `run_commands`: 86, `editor`: 8 (57 refs a `deleg_*.out.json`) | `"Baseline confirmed (676 passed, 1 skipped, HEAD \`949d5d2\`). Now I'll write the programmer's encargo 36b (core)."` |

## 2. Qué se construyó

1. **Monitor desacoplado y `--estado` (`src/core/monitor_desacoplado.py`, `src/core/delegacion.py`):**
   - `python -m src.core.delegacion --monitor "<salida>" --compacto --desacoplado [--espera-total 1500]` escribe el estado inicial `{"estado": "en_curso", ...}` de forma atómica en `logs/deleg_<tag>.monitor.json`, lanza el trabajador `--monitor-trabajador` desacoplado (`DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP` en Windows) y regresa de inmediato.
   - El trabajador espera hasta cierre, corte por tope/iteraciones o vencimiento de `--espera-total` (sin matar nada nuevo por sí mismo: solo delega en `monitorizar_compacto`) y escribe de forma atómica la línea JSON compacta en `deleg_<tag>.monitor.json`.
   - `python -m src.core.delegacion --monitor "<salida>" --estado` lee la última línea de `deleg_<tag>.monitor.json` (o devuelve `{"estado": "en_curso"}` si aún no existe).
   - Se mantiene intacto `--monitor` sin `--desacoplado`/`--estado`, así como todos los códigos de salida.

2. **Cierre parcial útil (`src/core/eventos.py`, `src/core/cierre.py`, `src/core/monitor.py`, `src/core/buzon_ordenes.py`):**
   - `extraer_resumen_parcial` extrae del JSONL: `incompleto=true`, `iteraciones`, `ultimo_texto` (último `contentType: "text"` del propio agente sin `parentAgentId`, redactado con `qa_verificador.redactar_linea` y truncado a ≤ 600 caracteres), `herramientas` (conteo por `toolName` en `content_start`), `hijos` (`deleg_<hijo>.out.json` detectados en comandos filtrados por existencia de `deleg_<hijo>.meta.json` o `.cierre.json` junto a la salida, con su `estado` de `.cierre.json` si existe) y `archivos_editados` (`editor`).
   - `_cerrar_por_iteraciones` y `_cerrar_por_tope` en `src/core/cierre.py` adjuntan `parcial` a `deleg_<tag>.cierre.json` (respetando la regla de `consulta-genealogia`: `ultimo_texto=None`).
   - `monitorizar_compacto` y `buzon_ordenes` muestran el parcial en `detenido_por_iteraciones` / `detenido_por_tope` con la marca clara `INCOMPLETO: cortado por iteraciones` (o `INCOMPLETO: cortado por tope`), manteniendo el bloqueo de texto para `consulta-genealogia` y los estados/códigos existentes.

3. **Guía operativa en prompt de tarea de la sesión raíz (`src/core/sesion_raiz.py`):**
   - `lanzar_sesion_raiz` añade el bloque fijo `[S2.35 ITER-RAIZ]` al final de la tarea (para `--task` y `--task-file`) únicamente cuando el rol es `arquitecto-ecosistema`, informando el límite efectivo `N`, el uso de `--monitor --compacto --desacoplado` + `--estado`, evitar relecturas, lanzar `pytest` con `Start-Process` y anotar resultado parcial antes de `N-10`. No toca `SKILL.md` ni el system prompt, ni se añade a otros roles raíz.

4. **Propuesta de skill (sin aplicar) y docs:**
   - `docs/propuestas_skills/36q_arquitecto_esperas.md` con el texto exacto y el diff propuesto contra `src/skills/arquitecto-ecosistema/SKILL.md` (sin modificar el skill ni el SSOT).
   - Actualización de `shared/ESTADO_PROYECTO.md` (`S2.35`), `src/core/config_archivo_despachos.json` (`version_vigente: "S2.35"`), `BACKLOG.md` (`ITER-RAIZ` en curso) y `docs/bitacora_cline/INDICE.md`.

5. **Pruebas (`src/core/test_monitor_desacoplado_parcial.py`, `src/core/test_sesion_raiz.py`):**
   - Cobertura con dobles y `tmp_path`: lanzamiento desacoplado no bloqueante, lectura `--estado` (`en_curso`/cerrado/rc 5 en `procedencia_rechazada`), trabajador con reloj falso, cierre parcial por iteraciones y por tope (hijos reales con `.meta.json`/`.cierre.json` y descarte de falsos tags, editados, último texto truncado y redactado, sin subagentes), bloqueo de texto para `consulta-genealogia` en cierre/monitor/buzón, visualización del parcial en monitor compacto y buzón, y bloque `[S2.35 ITER-RAIZ]` en sesión raíz solo para `arquitecto-ecosistema` con `N` efectivo.
