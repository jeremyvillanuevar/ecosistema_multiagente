---
tipo: norma
estado: vigente
fecha: 2026-12-17
tema: Protocolo de memoria persistente (Modo Nexo)
resumen: Regla de carga al inicio, consolidacion bajo demanda al cierre con memoria_consolidador, tope de 150 lineas y enforcement en barrera y CI.
---

# Protocolo de memoria persistente (Modo Nexo)

> **Jerarquía:** si hay conflicto con `.clinerules`, manda `.clinerules`.

## 1. Carga al iniciar sesión
Al comenzar una sesión de trabajo o diseño:
1. Lee `AGENTS.md` (raíz) y `docs/memoria/INDICE.md`.
2. Si la tarea involucra preferencias de trato, formatos o autonomía, consulta `docs/memoria/preferencias_globales.md`.
3. Antes de proponer cambios de arquitectura, modelos, presupuestos o herramientas, revisa `docs/memoria/decisiones.md` para no reabrir `[ADR]` vigentes, no reproponer `[RECHAZADA]` y respetar todas las `[CORRECCION]`.

## 2. Separación estricta y límite de contexto
- **Preferencias globales** (`docs/memoria/preferencias_globales.md`) separadas de la **memoria del proyecto** (`docs/memoria/decisiones.md`).
- **Tope estricto del índice:** `docs/memoria/INDICE.md` debe mantenerse en **<= 150 líneas** (ideal ~150 o menos) y `AGENTS.md` en **<= 100 líneas** para no inflar el contexto de arranque.
- Cuando los archivos crezcan, compacta entradas cerradas o superadas hacia `docs/memoria/archivo/` siguiendo `docs/memoria/archivo/README.md`.

## 3. Consolidación bajo demanda al cerrar cada entrega
- La memoria **nunca** corre como daemon ni proceso residente.
- Al cerrar cada entrega o hito, dispara la consolidación bajo demanda:
  ```powershell
  & .venv\Scripts\python.exe -m src.core.memoria_consolidador --dry-run --resumen "<qué se cerró>"
  & .venv\Scripts\python.exe -m src.core.memoria_consolidador --ejecutor agy --resumen "<qué se cerró>"
  ```
- Si solo necesitas validar el estado actual sin gastar agente, usa `--dry-run` o corre directamente `& .venv\Scripts\python.exe -m src.core.memoria_check --check`.
- Al terminar cualquier actualización de memoria, `memoria_consolidador` ejecuta automáticamente `memoria_check --check`.
- Si el cierre es exitoso (`rc == 0` y `memoria_check` en verde), `memoria_consolidador` sincroniza automáticamente las lecciones de `docs/archivo_despachos.md` y las `[CORRECCION]` nuevas de `docs/memoria/decisiones.md` hacia `shared/lecciones_revisadas.jsonl` en estado `pendiente` (`revisor: null`), respetando `--dry-run` (solo reporta detectadas sin escribir) y sin modificar ningún `SKILL.md`.

## 4. Cumplimiento duro (no solo en memoria)
- La memoria orienta la conducta, pero **las reglas obligatorias se hacen cumplir en código y CI**:
  - `src/core/barrera_comandos.py` y `.cline/hooks/PreToolUse.py`: bloquean borrados masivos, reescritura de historia git, lectura de secretos y rutas prohibidas de genealogía.
  - `src/core/memoria_check.py --check`: integrado en `.github/workflows/ci.yml`, `scripts/push_rama_pc.ps1` y `scripts/sincronizar_pc.ps1 -Cierre`.
  - `src/core/candado_ssot.py`, `src/core/gen_indice_docs.py` y `src/systems/radar/audit_secrets.py`.
- Ningún archivo dentro de `docs/memoria/` debe incluir rutas prohibidas literales ni patrones de credenciales.
