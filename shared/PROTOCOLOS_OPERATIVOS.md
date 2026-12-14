---
tipo: norma
estado: vigente
fecha: 2026-12-06
tema: Protocolos operativos del ecosistema
resumen: Instrucciones mandatorias para agentes; contenido desactualizado (ver H-8 de la auditoria 2026-12-14).
---

# PROTOCOLOS OPERATIVOS DEL ECOSISTEMA
*Instrucciones mandatorias para todo agente antes de iniciar cualquier ejecución.*

## 1. Protocolo de Inicio de Tarea
Antes de ejecutar cualquier comando o cambio:
1. **Verificar Estado:** Ejecutar `team_task list --status=pending` (o `in_progress`) para confirmar la orden del Admin.
2. **Consultar Contexto:** Leer `CONTEXTO.md` local de su sistema asignado (`sys1`, `sys2`, `sys3`) para entender los detalles técnicos o restricciones.
3. **Validar Workspace:** Asegurarse de estar en la ruta (workspace) especificada en la tarea.

## 2. Protocolo de Auditoría y Desafío (Crítico)
Antes de ejecutar cualquier instrucción del usuario, el agente debe:
1. **Análisis de Riesgo:** Evaluar si la solicitud es imprudente, incompleta o viola la ontología/seguridad.
2. **El Desafío:** Si detecta un problema, debe proponer una alternativa, sugerir el modelo (Low/Mid/Max) y bloquear la ejecución hasta recibir confirmación.
3. **Conformidad:** Nunca ejecutar acciones de riesgo sin un visto bueno explícito del usuario.

## 3. Protocolo de Comunicación
Durante la ejecución:
1. **Reporte:** Actualizar `team_mission_log` al finalizar hitos importantes.
2. **QA:** Si la tarea implica cambios de código, ejecutar obligatoriamente `src/core/qa_verificador.py` antes de completar la tarea.

## 4. Protocolo de Cierre
Al terminar:
1. **Marcar como completa:** Utilizar `team_task complete --taskId=ID`.
2. **Limpiar:** Asegurarse de que el workspace quede ordenado para la siguiente tarea.
## 5. Protocolo de Entorno y Shell (Windows PowerShell)
El entorno de ejecución es **Windows + PowerShell**. Antes de emitir cualquier comando:
1. **Prohibido sintaxis CMD** para listar/buscar: nada de `dir /s /b`, `/s`, `/b`, `for /f`.
2. **Usar cmdlets nativos:** `Get-ChildItem -Path <ruta> -Recurse | Select-Object -ExpandProperty FullName` (rutas) o `Get-ChildItem -Path <ruta> -Name` (nombres).
3. **Si un script exige CMD**, invocarlo explícitamente: `cmd /c 'dir /s /b "<ruta>"'`.
4. **Verificación:** el comando debe terminar sin `PositionalParameterNotFound` ni `PathNotFound`; si aparece, corregir la sintaxis antes de continuar.

## 6. Glosario de patrones (conceptos del ecosistema)
Para leer y auditar el sistema, ver `shared/GLOSARIO_MULTIAGENTE.md`. Conceptos clave:
**drift / SSOT / artefacto derivado**, **model pinning**, **fail-closed**,
**spawn storm / circuit breaker**, **idempotencia**, **backpressure**, **provenance**,
**maker-checker**, **HITL**, **allowlist**, **cost drift**.

## 7. Protocolo de Entorno y Redespliegue (venv)
1. **SSOT del entorno:** dependencias en `requirements.txt` (pinneadas). El venv se **recrea**, nunca se versiona.
2. **`.venv/` es local y desechable:** está ignorado en `.gitignore`; NO subir a git ni copiar entre máquinas.
3. **`pyvenv.cfg`:** solo `home` es intocable; `command`/`executable` son informativos (pueden limpiarse).
4. **Redespliegue completo:** ver el runbook paso a paso en `shared/RUNBOOK_REDESPLIEGUE.md`
   (precondiciones, instalación, gate de QA, smoke test de despacho, rollback y checklist).

---
*Cumplimiento obligatorio.*