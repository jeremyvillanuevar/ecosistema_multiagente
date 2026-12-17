---
tipo: referencia
estado: vigente
fecha: 2026-12-17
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
  - `[RECHAZADA]` — Opciones descartadas (no reproponer sin evidencia nueva):
    - `deepseek-v4.1-flash` y `claude-haiku-5.5` como reemplazo F3 de roles.
    - Restaurar `ejecutor_bionic.py` o revivir `asistente-escritorio`.
    - Reintroducir el bloque muerto `_tiers` en el SSOT.
    - Propuesta SkillOpt `20261216_0034_programador` (empeoró 9.0 -> 8.5).
    - Servicios cloud de memoria (`Mem0`, `Zep`, `Letta`, `supermemory`, `Basic Memory Cloud`) por costo, auditabilidad y lock-in.
  - `[CORRECCION]` — Correcciones explícitas de Jeremy al arquitecto:
    - No preguntar "¿sigo?" entre ítems ya acordados.
    - No generar documentos/reportes no solicitados; contestar directo en el chat.
    - No justificar descartes cloud de memoria por privacidad genealógica, sino por costo, auditabilidad y lock-in.
    - Nunca inspeccionar ni pedir el archivo local de secretos ni variables de entorno.
    - Promover a skill/regla permanente las correcciones recurrentes (2+ ocurrencias).

## (c) Archivo histórico
- Archivo: [archivo/README.md](archivo/README.md)
- Política: compactar entradas históricas o superadas hacia `docs/memoria/archivo/` cuando `INDICE.md` se acerque a 150 líneas o `decisiones.md` pierda foco, manteniendo intactos los resúmenes `[RECHAZADA]` y `[CORRECCION]`.

## Operación y verificación
- Arranque: leer `AGENTS.md` + este índice + `.cline/rules/00-memoria.md`.
- Cierre de entrega (bajo demanda, sin daemon): `python -m src.core.memoria_consolidador --resumen "<cierre>"`.
- Compuerta CI/push: `python -m src.core.memoria_check --check`.
