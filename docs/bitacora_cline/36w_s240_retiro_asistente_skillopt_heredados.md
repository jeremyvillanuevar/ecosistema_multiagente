---
tipo: bitacora
estado: vigente
fecha: 2026-12-16
tema: S2.40: retiro asistente-escritorio, SkillOpt y HEREDADOS
resumen: Retiro de asistente-escritorio (SSOT sellado por arquitecto-ecosistema), limpieza de referencias y ejecutor_bionic, rechazo SkillOpt 20261216_0034_programador y cierre HEREDADOS.
---

# Bitácora — Encargo 36w (S2.40): retiro de `asistente-escritorio`, rechazo SkillOpt y cierre `HEREDADOS`

- **Fecha:** 2026-12-16 (America/Lima)
- **Rama:** `semana2`
- **Aprobación:** Jeremy aprobó el 16-dic-2026 el retiro de `asistente-escritorio`, el rechazo de la propuesta SkillOpt `20261216_0034_programador` y el cierre de `HEREDADOS`.

## 1. Parte A — Rechazo SkillOpt, cierre `HEREDADOS` y correcciones base

- **Rechazo SkillOpt (`src/systems/skillopt/rechazar.py`):** nuevo comando para rechazar propuestas evaluadas sin aplicarlas. Se descartó `20261216_0034_programador` (`shared/skillopt/propuestas/20261216_0034_programador/rechazo.json`) por empeorar el puntaje del juez de `9.0` a `8.5` (decisión de Jeremy, 16-dic-2026). Se actualizaron `src/systems/skillopt/_validacion.py`, `aplicar.py`, `listar.py`, `test_skillopt.py`, `shared/RUNBOOK_SKILLOPT.md` y la fila `SKILLOPT (b)` en `BACKLOG.md` (sigue en curso esperando una propuesta que mejore el puntaje).
- **Cierre `HEREDADOS`:** en `BACKLOG.md`, «Gestión de secretos con GitHub Secrets» y «Configuración dinámica con pydantic-settings» quedaron cerrados como `no aplica por ahora (aprobado por Jeremy 16-dic-2026)`; el evento `NUEVA_GENEALOGIA_DETECTADA` sigue abierto (depende de Admin) y los health checks quedan al final.
- **Aislamiento y revisión de backlog:** `conftest.py` aísla `logs/model_provenance.jsonl` durante `pytest`, y se corrigieron `src/core/backlog_revision.py` y `src/core/test_backlog_revision.py`.

## 2. Parte B — Retiro en el SSOT por `arquitecto-ecosistema` despachado

- El hijo `arquitecto-ecosistema` despachado retiró `roles.asistente-escritorio` del SSOT `src/core/config_roles_modelos.json` y selló el cambio en `src/core/ssot_gobernanza.json` (sello `1a2f30f9...`, candado OK).
- **Evidencia del despacho:** `logs/deleg_db133a4484fd.out.json`, 11 iteraciones, costo `US$0.001641`, procedencia `MATCH` (archivado en `docs/archivo_despachos.md` bajo S2.39 mientras `version_vigente` seguía en `S2.39`).

## 3. Parte C — Limpieza de referencias, retiro de `ejecutor_bionic` y documentación S2.40

- **Retiro de `ejecutor_bionic` (`git rm`):** ningún otro módulo, rol ni prueba en producción dependía de `src/core/ejecutor_bionic.py` (solo cargaba `src/skills/asistente-escritorio/SKILL.md` para ese rol). Se retiraron con `git rm` `src/core/ejecutor_bionic.py`, `src/core/test_ejecutor_bionic.py` y `src/skills/asistente-escritorio/SKILL.md`.
- **Configuración y código vigente:**
  - `src/core/roles_operativos.json`: retirados `roles.asistente-escritorio` y el alias legado `alias_legados.rol-ejecutor` (un rol desconocido o alias retirado falla cerrado con `RolDesconocidoError`).
  - `src/core/config_buzon.json` y `src/core/buzon_ordenes.py`: `roles_no_despachables` queda en `[]` conservando el mecanismo fail-closed.
  - `src/core/config_presupuesto.json`: retirada la entrada `por_rol.asistente-escritorio` (paridad exacta 7/7 + `_otros`).
  - `src/core/enrutador.py`: agregados los demostrativos `estas`, `esas`, `esos` a `_STOPWORDS` para evitar peso IDF artificial en `documentador` tras retirar `asistente-escritorio` del SSOT.
  - `src/core/gen_indice_docs.py`: retirada la exclusión de `src/skills/asistente-escritorio/SKILL.md`.
- **Pruebas adaptadas:** `src/core/test_buzon_ordenes.py` (dobles con `consulta-genealogia` para `roles_no_despachables`), `src/core/test_delegacion.py`, `src/core/test_guardrails_ecosistema.py`, `src/core/test_paridad_roles_modelos.py`, `src/core/test_precios_ssot.py`, `src/core/test_presupuesto.py` y `src/core/test_roles_operativos.py`.
- **Documentación y registro:** regenerados `shared/REGISTRO_ROLES.md` (`gen_registro_roles`) e `INDICE.md` (`gen_indice_docs`); actualizados `.clinerules`, `.cline/skills/bionic-local/SKILL.md`, `src/skills/despachador/PROTOCOLOS.md`, `shared/RUNBOOK_BUZON_ORDENES.md`, `BACKLOG.md` (fila `MENORES` sigue abierta por `_tiers` y `cline-free/nemotron-3.5-super-vl`), `shared/ESTADO_PROYECTO.md` (`S2.40`) y `src/core/config_archivo_despachos.json` (`version_vigente = "S2.40"`).
