---
tipo: norma
estado: vigente
fecha: 2026-12-29
tema: Protocolos operativos del ecosistema
resumen: Protocolos reales: inicio con encargo e INDICE.md, despacho forzado, bitacora y QA, y cierre con push guardado en la rama de la PC y PR a main.
---

# PROTOCOLOS OPERATIVOS DEL ECOSISTEMA
*Instrucciones mandatorias para todo agente antes de iniciar cualquier ejecución.*

## 1. Protocolo de Inicio de Tarea
Antes de ejecutar cualquier comando o cambio:
1. **Leer el encargo:** abrir el archivo de encargo (o la orden directa de Jeremy) y, para ubicar documentos, el `INDICE.md` de la raíz (generado por `python -m src.core.gen_indice_docs`).
2. **Cargar el contexto mínimo:** `shared/ontologia_ecosistema.md` (registro de activos) y `shared/REGISTRO_ROLES.md` (generado).
3. **Confirmar la rama:** `git branch --show-current` debe ser la rama de la PC (`YOSI`, `PER0` o nombre corto en mayúsculas) o `sesion/<slug>`; nunca `main`, `semana2`, `PER1` ni `version-unificada` (estas tres últimas son históricas). Al empezar en una PC, sincronizar con `scripts\sincronizar_pc.ps1 -Inicio`.
4. **Validar Workspace:** estar en el directorio de trabajo del encargo (el hijo no hace `cd` a otra carpeta) y anotar la línea base con `& .venv\Scripts\python.exe -m pytest -q` y `& .venv\Scripts\python.exe -m ruff check .`.
5. **Despacho (solo la sesión raíz):** un único salto con modelo forzado por rol: `python -m src.core.delegacion --agent <rol> --task-file "<ruta del encargo>" --detach --espera 18`, vigilado lanzando una vez `python -m src.core.delegacion --monitor "<salida>" --desacoplado` y consultando con `python -m src.core.delegacion --monitor "<salida>" --estado` (variando `--intervalo` entre consultas) hasta `"completado": true` (prohibido `--monitor` bloqueante sin `--desacoplado`/`--estado`). `MAX_DEPTH` es 1 y `ECOSISTEMA_DELEGATION_DEPTH` no se fija nunca a mano. PROHIBIDO delegar con `team_run_task`/`team_spawn_teammate`: heredan el modelo del padre y no fijan el del rol.

## 2. Protocolo de Auditoría y Desafío (Crítico)
Antes de ejecutar cualquier instrucción del usuario, el agente debe:
1. **Análisis de Riesgo:** Evaluar si la solicitud es imprudente, incompleta o viola la ontología/seguridad.
2. **El Desafío:** Si detecta un problema, debe proponer una alternativa, sugerir el modelo (Low/Mid/Max) y bloquear la ejecución hasta recibir confirmación.
3. **Conformidad:** Nunca ejecutar acciones de riesgo sin un visto bueno explícito del usuario.

## 3. Protocolo de Comunicación
Durante la ejecución:
1. **Reporte:** dejar los hitos en la bitácora del encargo `docs/bitacora_cline/NN_*.md` (con ficha; ver `docs/CONVENCION_DOCUMENTOS.md`); la salida del despacho queda en `logs/`.
2. **QA:** antes de cerrar, `pytest`, `ruff`, `python -m src.systems.radar.audit_secrets` (rc 0 y sin `POSIBLE SECRETO`), `candado_ssot --check`, `gen_registro_roles --check` y `gen_indice_docs --check`. Si el encargo toca código, además `src/core/qa_verificador.py`.

## 4. Protocolo de Cierre
Al terminar:
1. **Commit:** autor `Cline (agente IA de Jeremy Villanueva) <noreply@local>`, solo los archivos del encargo añadidos **por nombre** (`git add <archivo>`; nunca `git add -A` ni `git add .`).
2. **Subida:** únicamente con `scripts\push_rama_pc.ps1` (o `scripts\sincronizar_pc.ps1 -Cierre`), que sube `origin <rama_pc>` tras las compuertas (auditoría de secretos, índices, memoria, pytest, ruff y árbol limpio). Nunca push directo a `main`, nunca a las históricas (`semana2`, `PER1`, `version-unificada`), nunca `--force`.
3. **SSOT:** el SSOT sellado solo se vuelve a sellar por la vía del `arquitecto-ecosistema` con `candado_ssot --sellar`; el resto de roles no lo tocan.
4. **Merge a `main`:** por pull request con el CI en verde.
5. **Limpiar:** dejar el workspace ordenado para la siguiente tarea.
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