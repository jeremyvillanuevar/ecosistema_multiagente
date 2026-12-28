# Registro de Roles del Ecosistema

> ARCHIVO GENERADO — NO EDITAR A MANO.
> Fuente de verdad (SSOT): `src/core/config_roles_modelos.json`.
> Regenerar: `python -m src.core.gen_registro_roles`  |  Verificar (CI): `--check`.

Este archivo define los roles disponibles para la delegación de tareas.

| ID Rol | Descripción | Ubicación |
| :--- | :--- | :--- |
| `admin-genealogia` | Administrador de respaldo y escritor único del workspace de genealogía (gobernanza e integridad vía scripts). | `./src/skills/admin-genealogia/` |
| `arquitecto-ecosistema` | Arquitectura, estructura y gobernanza de código, incluida la auditoría de seguridad de agentes. | `./src/skills/arquitecto-ecosistema/` |
| `consulta-genealogia` | Gestión de genealogía y fuentes de verdad. | `./src/skills/consulta-genealogia/` |
| `control-costos` | Monitoreo, seguridad y análisis de datos. | `./src/skills/control-costos/` |
| `despachador` | Orquestación, QA y gestión de sistema. | `./src/skills/despachador/` |
| `documentador` | Documentación y gestión de conocimiento. | `./src/skills/documentador/` |
| `investigador-genealogia` | Motor generico de investigacion genealogica por perfil (--perfil); solo lectura sobre el arbol y backlog maestros, escribe borradores en su carpeta de perfil. | `./src/skills/investigador-genealogia/` |
| `investigador-ia` | Evaluación de herramientas, investigación técnica. | `./src/skills/investigador-ia/` |
| `programador` | Desarrollo de software, Python y aprendizaje. | `./src/skills/programador/` |

## Fronteras de escritura (matriz rol × puede / no puede)

> **Una sola fuente de verdad:** el SSOT declara por rol `dominio`, `solo_lectura`,
> `escribe_en`, `no_escribe_en` y `nivel_2_en`; esta tabla es su RENDER. Cada `SKILL.md` declara solo su
> propia frontera y apunta aquí: no se duplica la matriz.
> `Nivel 2` = globs cuya escritura exige aprobación explícita de Jeremy en el encargo (ADR-011);
> `—` significa que todo lo que ese rol escribe es Nivel 1.
> Cumplimiento duro: `src/core/fronteras_roles.py` (guard del hook `PreToolUse` y regla del
> enrutador). Candado: `src/core/test_fronteras_roles.py`.

| Rol | Dominio | Solo lectura | Escribe en | Prohibido escribir en | Nivel 2 (requiere aprobación) |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `admin-genealogia` | `genealogia` | no | `*.ged`, `*.gedcom`, `BACKLOG_MAESTRO.csv`, `indices/**`, `manifiestos/**`, `docs/bitacora_cline/**`, `logs/**` | `herramientas_datos/**`, `*.py`, `tests/**`, `src/**`, `docs/memoria/**`, `shared/db/**` | `*.ged`, `*.gedcom` |
| `arquitecto-ecosistema` | `gobernanza` | no | `src/core/**`, `.clinerules`, `.cline/rules/**`, `AGENTS.md`, `src/skills/*/SKILL.md`, `src/skills/*/GUARDRAILS.md`, `shared/ontologia_ecosistema.md`, `shared/REGISTRO_ROLES.md`, `docs/memoria/**`, `docs/bitacora_cline/**`, `logs/**` | `herramientas_datos/**`, `*.ged`, `BACKLOG_MAESTRO.csv`, `src/systems/**`, `scripts/**`, `shared/db/**` | `src/core/config_roles_modelos.json`, `src/core/ssot_gobernanza.json`, `.clinerules`, `.cline/rules/**`, `AGENTS.md`, `src/skills/*/SKILL.md`, `src/skills/*/GUARDRAILS.md`, `shared/ontologia_ecosistema.md`, `docs/memoria/decisiones.md`, `docs/memoria/preferencias_globales.md` |
| `consulta-genealogia` | `genealogia` | sí | `logs/**` | `*.ged`, `*.gedcom`, `BACKLOG_MAESTRO.csv`, `herramientas_datos/**`, `*.py`, `src/**`, `docs/**`, `shared/db/**` | — |
| `control-costos` | `monitoreo` | no | `docs/auditorias/**`, `docs/bitacora_cline/**`, `shared/RADAR_TECNOLOGICO.md`, `src/systems/radar/reportes/**`, `logs/**` | `src/**/*.py`, `scripts/**`, `herramientas_datos/**`, `*.ged`, `docs/memoria/**`, `shared/db/**` | — |
| `despachador` | `orquestacion` | no | `docs/archivo_despachos.md`, `shared/ESTADO_PROYECTO.md`, `BACKLOG.md`, `logs/**` | `src/**/*.py`, `scripts/**`, `herramientas_datos/**`, `*.ged`, `docs/memoria/**`, `shared/db/**` | — |
| `documentador` | `documentacion` | no | `docs/**`, `shared/*.md`, `README.md`, `logs/**` | `docs/memoria/**`, `src/**/*.py`, `scripts/**`, `herramientas_datos/**`, `*.ged`, `shared/db/**` | `shared/PROTOCOLOS_OPERATIVOS.md` |
| `investigador-genealogia` | `genealogia-borradores` | no | `Bitacora_y_Pendientes/**`, `Por_confirmar/**`, `logs/**` | `*.ged`, `*.gedcom`, `BACKLOG_MAESTRO.csv`, `herramientas_datos/**`, `*.py`, `src/**`, `docs/memoria/**`, `shared/db/**` | — |
| `investigador-ia` | `investigacion` | no | `docs/investigacion/**`, `docs/bitacora_cline/**`, `shared/RADAR_TECNOLOGICO.md`, `logs/**` | `src/**/*.py`, `scripts/**`, `herramientas_datos/**`, `*.ged`, `docs/memoria/**`, `shared/db/**` | — |
| `programador` | `codigo` | no | `src/**/*.py`, `scripts/**`, `herramientas_datos/**`, `tests/**`, `docs/bitacora_cline/**`, `logs/**` | `src/core/config_roles_modelos.json`, `src/core/ssot_gobernanza.json`, `.clinerules`, `.cline/rules/**`, `src/skills/*/SKILL.md`, `shared/ontologia_ecosistema.md`, `docs/memoria/**`, `*.ged`, `BACKLOG_MAESTRO.csv`, `shared/db/**` | — |
