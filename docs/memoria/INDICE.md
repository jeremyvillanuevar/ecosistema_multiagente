---
tipo: referencia
estado: vigente
fecha: 2026-12-20
tema: Indice de memoria persistente del proyecto
resumen: Indice compacto (<= 150 lineas) que separa preferencias globales de Jeremy, memoria del proyecto (ADR, rechazadas, correcciones) y archivo historico.
---

# Índice de memoria persistente (`docs/memoria/`)

> Tope estricto: este archivo debe mantenerse en **<= 150 líneas** (verificado por `python -m src.core.memoria_check --check`).

## (a) Preferencias globales de Jeremy
- Archivo: [preferencias_globales.md](preferencias_globales.md)
- Resumen rápido:
  - Responder en español, directo en el chat y con el **veredicto primero** (sin reportes, Pages ni docs salvo pedido explícito).
  - Autonomía total dentro del alcance acordado: no preguntar "¿sigo?". Preguntar solo por costos nuevos, riesgos nuevos o software residente.
  - Delegar implementación en `agy` o `programador` en lugar de editar a mano cuando corresponda delegar.
  - FinOps estricto con llaves de OpenRouter por propósito (`diario` vs `pruebas-juez`).
  - La genealogía es información pública; el respeto estricto a límites locales responde a reglas operativas de seguridad, no a confidencialidad de los datos genealógicos.

## (b) Memoria propia del proyecto (ADR, rechazadas y correcciones)
- Archivo: [decisiones.md](decisiones.md)
- Qué contiene:
  - `[ADR]` — Decisiones vigentes:
    - Mantener `@preset/ejecutor-cohere-fp8` en todos los roles (F3, S2.38).
    - Topología A de un solo salto (`arquitecto-ecosistema` -> `programador`, `MAX_DEPTH` = 1).
    - Memoria persistente en archivos Markdown versionados en git (Modo Nexo F1).
    - Hook `PreToolUse` fail-closed (`barrera_comandos.py`) + compuerta CI/push.
    - Perímetro validado de repositorio (un salto, centavos); no habilitar autonomía externa tipo xQc sin cerrar `ROBUSTEZ-XQC-1..5` (ADR-005).
    - Verificador unificado de salud bajo demanda y solo lectura (`src/core/salud.py`, `critico` solo gobernanza, evidencia de `logs/` como `degradado`; sin enganchar a CI hasta limpiar deuda histórica, ADR-006).
    - Procedencia de modelos separa evidencia `verificada` (`run_result`/`agent_event`) de `declarativa` (`origen=forzado`, tautológica) y `sin_evidencia` vía `gate_modelos.clasificar_evidencia` y `procedencia_reporte.py` (sin cablear `--check` a CI mientras existan 6 roles históricos sin verificación, ADR-007).
    - Resolución externa, opt-in y fail-closed de modelos vía OpenRouter (`src/core/procedencia_openrouter.py`, separando `configurado` de `servido`; `@preset/ejecutor-cohere-fp8` resuelve a `deepseek/deepseek-v4.1-flash-1017`, solo `Cohere`, `fp8`; sin red en `salud.py` y sin escribir al ledger hasta añadir `origen` en `gate_modelos`, ADR-008).
    - **[Propuesto, no vigente] API oficial de FamilySearch acotada al *User Tree*** (ADR-010): borrador con C1–C10 mapeadas, 13 artefactos con rol dueño y 8 pasos en [adr-010_propuesto_habilitacion_api_familysearch.md](adr-010_propuesto_habilitacion_api_familysearch.md); pendiente de la decisión de Jeremy y de que él lea el ToU.
  - `[RECHAZADA]` — Opciones descartadas (no reproponer sin evidencia nueva):
    - `deepseek-v4.1-flash` y `claude-haiku-5.5` como reemplazo F3 de roles.
    - Restaurar `ejecutor_bionic.py` o revivir `asistente-escritorio`.
    - Reintroducir el bloque muerto `_tiers` en el SSOT.
    - Propuesta SkillOpt `20261216_0034_programador` (empeoró 9.0 -> 8.5).
    - Servicios cloud de memoria (`Mem0`, `Zep`, `Letta`, `supermemory`, `Basic Memory Cloud`) por costo, auditabilidad y lock-in.
    - Capturar el modelo de la sesión de escritorio desde el hook `PreToolUse` (compuerta F2 negativa: el payload no trae `model` ni `provider`, REC-006).
    - Adoptar `0xBreadguy/found` como dependencia o runtime Bun/MoonBit; portar solo sus patrones a Python (REC-008).
  - `[CORRECCION]` — Correcciones de conducta y operación:
    - No preguntar "¿sigo?" entre ítems ya acordados.
    - No generar documentos/reportes no solicitados; contestar directo en el chat.
    - No justificar descartes cloud de memoria por privacidad genealógica, sino por costo, auditabilidad y lock-in.
    - Nunca inspeccionar ni pedir el archivo local de secretos ni variables de entorno.
    - No lanzar dos `cline-cli` en paralelo en el mismo workspace (muerte silenciosa sin `done` ni `stderr`).
    - No reformular tareas para esquivar la idempotencia (degrada el ruteo a fallback); esperar 90 s o usar `--force`.
    - Lanzar comandos de despacho con `Start-Process` y leer su salida para evitar el corte de 30 s del shell.
    - Las reglas obligatorias de sesión raíz (cierre de memoria, ejecución en serie, `--espera 18`, reintento sin fallback, hora Lima y ledgers reales) viven explícitas en `.clinerules` (`COR-008`).
    - Regenerar `INDICE.md` con `gen_indice_docs` después de `git add` de archivos `.md` nuevos y verificar `--check` antes del commit (`COR-009`).
    - Acotar encargos de `programador` con margen bajo el tope de 120 iteraciones; si muere sin `done` no hace commit ni escribe en `docs/archivo_despachos.md`, auditar `git status`, `archivo_despachos.md` y `salud` antes de cerrar (`COR-010`).
    - Commitear el delta de contabilidad post-despacho (`archivo_despachos.md` y `ESTADO_PROYECTO.md`) antes de `push_rama_pc.ps1` y añadir siempre archivos por nombre verificando `git diff --cached --name-only` (`COR-011`).
    - Al portar `found`, no asumir que borra todas las notas: publica `ReviewedText` verificable por hash y descarta PII/vivos (`COR-013`).
    - Promover a skill/regla permanente las correcciones recurrentes (2+ ocurrencias).

## (c) Archivo histórico
- Archivo: [archivo/README.md](archivo/README.md)
- Política: compactar entradas históricas o superadas hacia `docs/memoria/archivo/` cuando `INDICE.md` se acerque a 150 líneas o `decisiones.md` pierda foco, manteniendo intactos los resúmenes `[RECHAZADA]` y `[CORRECCION]`.

## Operación y verificación
- Arranque: leer `AGENTS.md` + este índice + `.cline/rules/00-memoria.md`.
- Cierre de entrega (bajo demanda, sin daemon): `python -m src.core.memoria_consolidador --resumen "<cierre>"`.
- Compuerta CI/push: `python -m src.core.memoria_check --check`.
