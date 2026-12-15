---
tipo: referencia
estado: vigente
fecha: 2026-12-14
tema: Backlog vivo del ecosistema (pendientes y bloques)
resumen: Backlog vivo unico: estado real de los bloques A-E de la auditoria, pendientes abiertos con su hallazgo y brechas conocidas del circuito.
---

# BACKLOG DEL ECOSISTEMA

## Cómo se usa

Este es el **único** sitio donde vive el estado de los pendientes. El roadmap ya cerrado está en
`shared/ESTADO_PROYECTO.md` y el detalle histórico (hallazgos, gravedad y contexto) en
`docs/auditorias/2026-12-14_auditoria_integral.md`. Cada fila se escribe `ID · qué · estado ·
evidencia`: si no hay archivo de bitácora en el repositorio, la fila no se marca como cerrada.

## Bloques A–E de la auditoría del 14-dic

| Bloque | Estado | Evidencia |
| :--- | :--- | :--- |
| A · perímetro de seguridad y calidad | **cerrado** | `docs/bitacora_cline/19_gates_seguridad.md` |
| B · rol correcto (H-3) | **cerrado** | `docs/bitacora_cline/23_bloque_b_ruteo.md` |
| C · costo con tope (H-5/H-6) | **cerrado** | `docs/bitacora_cline/24b_tope_costo_finops.md` |
| D · gobernanza y documentación | **cerrado** | `docs/bitacora_cline/21_documentacion_vigente.md` + `docs/bitacora_cline/28_bloque_d_gobernanza.md` |
| E · estructura | **parcial**: E3 y E4 cerrados; E1 y E2 abiertos | `docs/bitacora_cline/25_retencion_logs.md`, `docs/bitacora_cline/26_costos_falsos_iteraciones.md` |

## Pendientes abiertos

| ID | Qué | Estado | Evidencia / hallazgo |
| :--- | :--- | :--- | :--- |
| E1 | Partir `src/core/delegacion.py` en `roles_repo` / `ledger` / `runner` / `monitor` + fachada CLI. Cambio grande: encargo propio y sin compartir rama con nada más | abierto | H-11 de `docs/auditorias/2026-12-14_auditoria_integral.md` |
| E2 | Registro único de modelos: borrar `_prioridades` o generarlo desde el SSOT; decidir si `prioridad` significa algo. Toca el SSOT sellado, así que va **solo** por la vía del `arquitecto-ecosistema` y con `candado_ssot --sellar` | abierto | H-13 de `docs/auditorias/2026-12-14_auditoria_integral.md` |
| E4 (resto) | Convención única de tests y `qa_verificador` sin rutas | abierto | H-16 de `docs/auditorias/2026-12-14_auditoria_integral.md` |
| H-14 | Nombres que mienten: `llamar_bionic_seguro` invoca OpenRouter/DeepSeek; `src/systems/radar/SKILL.md` no es el skill del radar; `radar_pycache/` y el `.db` de prueba dentro del paquete | abierto | H-14 de `docs/auditorias/2026-12-14_auditoria_integral.md` |
| H-15 | Documentos superados / drift restante (los que quedan fuera del alcance del encargo 21) | abierto | H-15 de `docs/auditorias/2026-12-14_auditoria_integral.md` |

## Brechas conocidas del circuito

| Brecha | Dato medido |
| :--- | :--- |
| Corte de ~30 s del shell de Cline | Ningún comando de shell puede durar más: pytest completo, los despachos y **`scripts\push_semana2.ps1`** (que corre pytest dentro) van con `Start-Process` / `--detach` + `--monitor` (medido en el encargo 27: `time.sleep(75)` se cortó a los 30 s; en el 28c el push se cortó a los 30 s y hubo que relanzarlo desacoplado con `Start-Process`) |
| Topes de iteración escritos en el prompt no obedecidos | El modelo no respeta frases del tipo «~25 iteraciones»; el freno real es `max_iteraciones_por_despacho` (encargo 26) |
| Retención sin purga de grupos sin cierre | La rotación de logs del encargo 25 no borra los grupos `deleg_*` que nunca escribieron `cierre`: quedan huérfanos |

## Heredado de las fases 1–3 (antes de la auditoría)

Estas filas venían de la versión anterior de este archivo. Se conservan aquí, con su estado real
comprobado en el repositorio (no se borran: un backlog vivo que pierde pendientes miente igual).

| Ítem | Estado | Evidencia |
| :--- | :--- | :--- |
| Migración a GitHub | hecho | rama `semana2` y `main` con PR #1 y #2 (`shared/ESTADO_PROYECTO.md`, Hitos) |
| CI/CD con GitHub Actions (ruff y pytest) | hecho | `.github/workflows/ci.yml`, corre en `main` y `semana2` (S2.15) |
| Gestión de secretos con GitHub Secrets | **abierto** | no hay workflow que consuma secretos; los valores viven en `.env`, que nunca se sube |
| Event Bus | hecho | `src/core/event_bus.py` |
| Evento `NUEVA_GENEALOGIA_DETECTADA` | **abierto** | no aparece en `src/` (`git grep`) |
| Configuración dinámica con pydantic-settings | **abierto** | `pydantic` está instalado; la migración de JSON a variables de entorno no se hizo |
| Logger centralizado | hecho | `src/core/logging_config.py` con rotación acotada (E3, encargo 25) |
| Health checks previos a la ejecución | parcial | `src/core/qa_verificador.py::bionic_health` existe, pero es manual: no hay autodiagnóstico previo automático |

## Cerrado recientemente

- S2.23 · Bloque D (gobernanza y documentación) → `docs/bitacora_cline/28_bloque_d_gobernanza.md`
- S2.22 · lanzador de sesión raíz, monitor de espera larga y topes por rol → `docs/bitacora_cline/27_sesion_raiz_y_topes_por_rol.md`
- E4 · costos falsos fuera de la base real, límite de iteraciones y tope de flujo por CLI → `docs/bitacora_cline/26_costos_falsos_iteraciones.md`
- E3 · retención de logs (H-12) → `docs/bitacora_cline/25_retencion_logs.md`
- S2.21 · tope de costo ejecutable y reporte FinOps unificado → `docs/bitacora_cline/24b_tope_costo_finops.md`
- S2.20 · procedencia real desde `run_result.model` → `docs/bitacora_cline/24_procedencia_run_result.md`

