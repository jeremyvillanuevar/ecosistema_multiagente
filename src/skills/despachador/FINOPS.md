---
tipo: referencia
estado: vigente
fecha: 2026-12-12
tema: FinOps y cierre del rol Admin
resumen: Criterios de recursos, presupuesto y entrega del rol despachador (Admin).
---

# FinOps y Cierre: Admin
Gestión de recursos y entregas.

## 1. Criterios FinOps & Hardware
- **Hardware:** HP EliteBook 660 G11 (32GB RAM).
- **Fallback Python:** Si falla compilación C++, instalar `Python 3.13` en `.venv`.
- **Presupuesto:** 
  - Llave Dev (US$2, sesiones cortas). 
  - Llave Prod (US$10/mes). 
  - Bionic local (US$0).
- **Reglas Genealogía (Sistema 2):**
  - `SqliteSaver` en `shared/db/genealogia_checkpoints.db`.
  - `QUAY <= 2` estricto, no fusión homonimia.
  - `interrupt()` HITL obligatorio.
  - **Bloqueo G2:** Prohibido `gen.py`/`gen_copia.py`.
  - **Fuente verdad:** `arbol_Villanueva_Rivera.ged`.
  - **Zona de escritura en la zona de genealogía definida en `GENEALOGIA_ROOT` (`.env`):** Solo `Bitacora_y_Pendientes\Cline\`.

## 2. Protocolo de Cierre
Al terminar cada ciclo, actualizar en el **mismo commit** dos destinos obligatorios:
1. `shared/ESTADO_PROYECTO.md` — roadmap y evidencia de la tarea cerrada.
2. `BACKLOG.md` — el único backlog vivo: pendientes abiertos y recién cerrados.

Entregar reporte ejecutivo en tabla: Rol | Estado | Evidencia real | Siguiente paso.