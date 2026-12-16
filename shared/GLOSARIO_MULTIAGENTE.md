---
tipo: referencia
estado: vigente
fecha: 2026-12-06
tema: Glosario de conceptos multiagente
resumen: Catalogo de patrones y antipatrones (drift, SSOT, etc.) con la ruta del codigo donde viven.
---

# Glosario Multiagente del Ecosistema

> Catálogo de conceptos (patrones y antipatrones) para leer y auditar este ecosistema.
> Cada concepto cita dónde vive (o debería vivir) en el código real.
> Ver también: `shared/PROTOCOLOS_OPERATIVOS.md`, `src/core/docs/*`.

## 0. Drift (deriva) — el concepto madre
**Qué es:** dos o más artefactos que DEBERÍAN estar sincronizados divergen con el tiempo.
No es "hardcoding": es **duplicación que se desincroniza**.
**Ejemplo real:** la lista de roles vivía en 3 sitios (`SKILL.md`, `config_roles_modelos.json`,
`REGISTRO_ROLES.md`) y el `.md` quedó con 7 de 9 roles.
**Antídoto:** SSOT (una sola fuente) + *parity test* que falla en CI; o mejor, **generar** los
derivados (ver §A). Aquí: `REGISTRO_ROLES.md` se GENERA con `python -m src.core.gen_registro_roles`.
**Familias:** config drift, schema drift, version skew, prompt/context drift (ver abajo).

## A. Configuración y estado
- **SSOT (Single Source of Truth):** una única fuente autoritativa. Aquí: `config_roles_modelos.json`.
- **Artefacto derivado/generado:** se produce desde el SSOT, nunca se edita a mano (evita drift
  por diseño). Aquí: `REGISTRO_ROLES.md`.
- **Schema drift:** el esquema real de la DB difiere del esperado. Aquí: `init_db.py` + auto-init
  de FinOps en `grafo_genealogia.py`.
- **Version skew:** componentes en versiones distintas. Aquí: la línea `- **Modelo:**` del
  `SKILL.md` de un rol frente a `config_roles_modelos.json`; el *drift* lo detecta
  `src/core/test_paridad_roles_modelos.py`. La allowlist (`config_guardrails_llm.json`), los
  precios del SSOT (`_precios_modelos`) y los del radar se comprueban **por paridad**; el bloque
  muerto `_tiers` se retiró en S2.41 (`RouterLLM.call` exige `model` explícito).

## B. Gobernanza de modelos / enrutamiento
- **Model pinning / routing:** fijar provider+model por rol. Aquí: `roles_repo.py` (la fachada
  `delegacion.py` solo expone la CLI).
- **Modelo heredado (inherencia):** el hijo hereda el modelo del padre. Incidente
  `session_1796575531144_tdfnn`. Antídoto: vía forzada `--provider/--model`.
- **Fail-closed vs fail-open:** ante duda, ¿bloquea o degrada? Aquí: `gate_modelos`, allowlist LLM.
- **Degradación silenciosa (antipatrón):** caer a un modelo por defecto sin avisar. Corregido.
- **Provenance / linaje:** registrar declarado vs real. Aquí: `logs/model_provenance.jsonl`.

## C. Orquestación y control de flujo
- **Spawn storm / fan-out:** la delegación se multiplica sin control (21 spawns por 1 pregunta).
- **Circuit breaker / depth cap:** tope de anidamiento. Aquí: `MAX_DEPTH` en `cortacircuito.py`.
- **Idempotencia / idempotency key:** la misma orden no se repite dentro de una ventana.
  Aquí: `clave_idempotencia` en `ledger.py`, con el ledger `logs/delegacion_idempotencia.jsonl`.
- **Reentrancy:** un nodo se re-dispara a sí mismo. Aquí: `.clinerules` heredado por el hijo
  (guardrail TERMINAL lo neutraliza).
- **Backpressure:** un nodo lento/colapsado no debe reventar la cadena.
- **Fallo en cascada / aislamiento de suscriptores:** un suscriptor que falla no debe tumbar a los
  demás. Aquí: `event_bus.publish` aísla cada callback (fail-soft + logging).
- **Orquestación vs coreografía:** un jefe que dirige vs eventos que se encadenan.
  Aquí: `ejecutar_radar.py` (coreografía por `bus.publish/subscribe`).

## D. Contexto e instrucciones
- **Conflicto de instrucciones / precedencia:** dos system prompts contradictorios. Aquí:
  `.clinerules` ("delega") vs `--system SKILL.md` del hijo ("trabaja"). Antídoto: regla de
  agente-hoja + guardrail TERMINAL.
- **Context / prompt drift:** el contexto "se ensucia" durante la sesión (instrucciones heredadas,
  archivos re-leídos por el hijo).
- **Prompt injection:** texto malicioso secuestra al agente. Mitigan: allowlist + guardrails.
- **Role scoping / least privilege:** cada agente sólo su alcance (ver tablas en `src/core/docs`).

## E. Fiabilidad y observabilidad
- **Audit trail / provenance logging:** evidencia por acción. Aquí: `provenance.jsonl`, `auditoria.py`.
- **Observabilidad / tracing:** ver el recorrido completo. Aquí: BACKLOG FASE 3 (pendiente).
- **Health check:** autodiagnóstico previo. Aquí: `qa_verificador.py --bionic-health`.
- **Dead-letter queue:** dónde van los eventos/órdenes que fallan. (No implementado aún.)
- **Retry storm / backoff:** reintentos que amplifican el fallo. (Sin política de reintentos aún.)

## F. Seguridad
- **Allowlist vs denylist:** sólo lo explícito pasa. Aquí: `config_guardrails_llm.json`,
  `COMANDOS_PERMITIDOS`.
- **Gestión de secretos:** nada hardcodeado; usar `.env`. Aquí: `audit_secrets.py`.
- **Blast radius:** cuánto rompe un fallo. Aquí: guardrails por zona de escritura.
- **Confused deputy:** agente con más permisos de los que su tarea necesita.

## G. QA y gobernanza humana
- **Parity / contract test:** candado que detecta divergencias. Aquí: `test_paridad_roles_modelos.py`.
- **Four-eyes / separation of duties:** quién declara ≠ quién verifica. Aquí: `SKILL.md` vs `gate_modelos`.
- **Maker-checker:** produzco y otro revisa. Aquí: nodo `auditor` del grafo (no aprueba QUAY 3 de IA).
- **Human-in-the-Loop (HITL):** pausa para aprobación humana. Aquí: `interrupt` del grafo + backup.
- **Golden tests / evals:** casos de referencia. Aquí: `src/systems/genealogia/evals`.

## H. FinOps (el costo como recurso)
- **Cost drift:** gasto que sube sin aviso. Aquí: `finops_log` + `FINOPS_ALERT_USD`.
- **Runaway cost:** un spawn storm se vuelve cost storm; el cortacircuito lo evita.
- **Budget cap / rate limit:** tope duro de gasto (hoy sólo hay alerta, no tope duro).

## I. Tabla resumen (concepto → dónde vive)
| Concepto | Implementación |
| :--- | :--- |
| SSOT + artefacto derivado | `config_roles_modelos.json` → `gen_registro_roles.py` → `REGISTRO_ROLES.md` |
| Parity / anti-drift | `test_paridad_roles_modelos.py` |
| Model pinning | `roles_repo.py`, `gate_modelos.py` |
| Provenance | `logs/model_provenance.jsonl` |
| Circuit breaker | `cortacircuito.py` (`MAX_DEPTH`) |
| Idempotencia | `ledger.py` (`clave_idempotencia`, ledger) |
| Aislamiento de suscriptores | `event_bus.py` |
| Maker-checker + HITL | `grafo_genealogia.py` |
| Allowlist / fail-closed | `guardrails_llm.py`, `config_guardrails_llm.json` |
| Auditoría / evidencia | `auditoria.py`, `qa_verificador.py` |

---
*Documento vivo: cada concepto nuevo que se implemente debe reflejarse aquí.*
