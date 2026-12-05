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
2. **QA:** Si la tarea implica cambios de código, ejecutar obligatoriamente `shared/core/qa_verificador.py` antes de completar la tarea.

## 4. Protocolo de Cierre
Al terminar:
1. **Marcar como completa:** Utilizar `team_task complete --taskId=ID`.
2. **Limpiar:** Asegurarse de que el workspace quede ordenado para la siguiente tarea.
---
*Cumplimiento obligatorio.*