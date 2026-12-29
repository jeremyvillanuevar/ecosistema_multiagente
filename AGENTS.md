---
tipo: referencia
estado: vigente
fecha: 2026-12-17
tema: Indice de arranque Modo Nexo para Cline y agy
resumen: Punto de entrada compacto que enlaza preferencias globales, memoria del proyecto, decisiones, reglas de workspace y compuerta de verificacion.
---

# AGENTS.md — Punto de arranque (Modo Nexo)

Lectura obligatoria al iniciar sesión para Cline (`arquitecto-ecosistema` y subagentes) y `agy`.

## 1. Mapa de memoria persistente
- **Índice de memoria (<= 150 líneas):** [docs/memoria/INDICE.md](docs/memoria/INDICE.md)
- **Preferencias globales de Jeremy:** [docs/memoria/preferencias_globales.md](docs/memoria/preferencias_globales.md)
- **Decisiones, opciones rechazadas y correcciones:** [docs/memoria/decisiones.md](docs/memoria/decisiones.md)
- **Archivo histórico y compactación:** [docs/memoria/archivo/README.md](docs/memoria/archivo/README.md)

## 2. Reglas del workspace y contrato de conducta
- **Enrutamiento y seguridad (autoridad máxima):** [.clinerules](.clinerules)
- **Matriz de roles (quién escribe qué; generada del SSOT):** [shared/REGISTRO_ROLES.md](shared/REGISTRO_ROLES.md) § «Fronteras de escritura»
- **Protocolo de memoria persistente:** [.cline/rules/00-memoria.md](.cline/rules/00-memoria.md)
- **Flujo autónomo del ejecutor:** [.cline/rules/flujo_autonomo.md](.cline/rules/flujo_autonomo.md)
- **Contrato de conducta del arquitecto:** [src/skills/arquitecto-ecosistema/SKILL.md](src/skills/arquitecto-ecosistema/SKILL.md) (`## Contrato de conducta (Modo Nexo)`)
- **Índice general de documentos del repo:** [INDICE.md](INDICE.md)

## 3. Ciclo por entrega y compuerta obligatoria
1. **Al iniciar:** lee este archivo y `docs/memoria/INDICE.md` (y `decisiones.md` antes de proponer arquitectura, modelos o herramientas).
2. **Al cerrar entrega:** ejecuta consolidación bajo demanda (nunca daemon):
   `& .venv\Scripts\python.exe -m src.core.memoria_consolidador --resumen "<resumen>"`
3. **Antes de cada push (rama de la PC: `YOSI`, `PER0`, ...; `semana2`, `PER1` y `version-unificada` son históricas):** ejecuta la compuerta completa (incluida en `scripts/push_rama_pc.ps1` y `scripts/sincronizar_pc.ps1 -Cierre`):
   - `& .venv\Scripts\python.exe -m src.core.memoria_check --check`
   - `& .venv\Scripts\python.exe -m src.core.gen_indice_docs --check`
   - `& .venv\Scripts\python.exe -m src.systems.radar.audit_secrets`
   - `& .venv\Scripts\python.exe -m pytest -q` y `& .venv\Scripts\python.exe -m ruff check .`

## 4. Recordatorio de seguridad y límites duros
- Las reglas críticas no dependen solo de la memoria: se hacen cumplir en `src/core/barrera_comandos.py` (hook `PreToolUse`), `src/core/candado_ssot.py` y CI (`.github/workflows/ci.yml`).
- Prohibido editar a mano `src/core/config_roles_modelos.json` (SSOT sellado), tocar la base de datos local de genealogía, inspeccionar secretos locales o hacer `git push --force`.
