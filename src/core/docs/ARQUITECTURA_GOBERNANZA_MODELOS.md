---
tipo: referencia
estado: vigente
fecha: 2026-12-12
tema: Gobernanza de modelos por rol
resumen: Circuito de procedencia del modelo por rol: SSOT, gate_modelos fail-closed y candado de paridad.
---

# Arquitectura de la Gobernanza de Modelos por Rol (Circuito de Procedencia)

> Autor: `arquitecto-ecosistema`. Fecha: 2026-12-06.
> Fuente de verdad (SSOT): `src/core/config_roles_modelos.json` (espejo ejecutable de la
> seccion "MODELO REQUERIDO" de cada `SKILL.md`).
> Verificador fail-closed: `src/core/gate_modelos.py`.
> Candado de paridad: `src/core/test_paridad_roles_modelos.py`.

## 1. El fallo (incidente `session_1796575531144_tdfnn`)

El runtime de equipos (herramientas integradas `team_spawn_teammate` / `team_run_task`)
**NO lee** `config_roles_modelos.json`: el subagente **HEREDA** el modelo de la sesion
padre (medido 28/28). Resultado: `consulta-genealogia` nacio en
`deepseek/deepseek-v4.1-flash` en vez del declarado `google/gemini-3.5-flash-lite`.

La **unica** via que FUERZA `provider/model` es `delegacion.py::lanzar_agente_rol()`
(invoca `cline-cli` con `--provider` / `--model` / `--system`), ahora ejecutable como
comando: `python -m src.core.delegacion --agent <rol> --task "..."`.

## 2. Diagrama (inicio -> fin, con el alcance de cada via)

```mermaid
flowchart TD
    START([Orden de despacho de un rol]) --> VIA{"¿Cómo se despacha?"}
    VIA -->|team_run_task / team_spawn_teammate| HEREDA["HEREDA el modelo del padre<br/>NO lee config_roles_modelos.json"]
    VIA -->|python -m src.core.delegacion --agent --task| FUERZA["FUERZA el modelo del rol<br/>cline-cli --provider/--model/--system"]
    HEREDA --> BLOQUEA["BLOQUEADO fail-closed<br/>gate_modelos.exigir_procedencia<br/>veredicto = MISMATCH"]
    FUERZA --> VERIF["gate_modelos.verificar_procedencia<br/>veredicto = MATCH"]
    BLOQUEA --> LOGP["logs/model_provenance.jsonl<br/>(evidencia de auditoría)"]
    VERIF --> LOGP
    VERIF --> EJECUTA["Ejecuta el rol con SU modelo (mid/max/low)"]
```

## 3. Alcance ("hasta dónde puede llegar") por componente

| Componente | Lee | Decide / escribe | Alcance |
| :--- | :--- | :--- | :--- |
| `SKILL.md` de cada rol | — | declara `provider/model` + prioridad | Solo su propio modelo. |
| `config_roles_modelos.json` | — | espejo del `SKILL.md` | Debe coincidir 1:1 (paridad). |
| `config_roles_modelos.json` (`roles`) | — | **único** registro canónico de modelos | Define `provider`/`model`/`prioridad` por rol; el bloque muerto `_tiers` y `roles_repo.catalogo_tiers` se retiraron en S2.41 (`RouterLLM.call` exige `model` explícito). |
| `delegacion.lanzar_agente_rol` | registro + `SKILL.md` | construye el comando forzado | Fija el modelo SIEMPRE (via segura). |
| `gate_modelos.verificar_procedencia` | registro + modelo real | MATCH / MISMATCH / ROL_DESCONOCIDO | Compara declarado vs real. |
| `gate_modelos.registrar_procedencia` | resultado | append a `model_provenance.jsonl` | Evidencia por spawn. |
| `test_paridad_roles_modelos` | los 9 `SKILL.md` + registro + allowlist | candado de invariantes | Detecta drift ANTES de ejecutar. |

## 4. Nombres del patron de auditoria (no hay que inventarlos)

- **Fail-closed guard**: ante duda, BLOQUEA (no degrada en silencio a un modelo por defecto).
- **Provenance logging**: registra declarado vs real en cada spawn (`model_provenance.jsonl`).
- **Config-drift / SSOT parity test**: candado que evita que el espejo (`SKILL.md`) y el
  registro (`config_roles_modelos.json`) deriven (ver `test_paridad_roles_modelos.py`).
- **Four-eyes / separation of duties** (a nivel de gobernanza): el que declara el modelo
  (`SKILL.md`) y el que lo verifica (`gate_modelos`) son artefactos distintos.
- **SSOT único de modelos (S2.26, actualizado en S2.41)**: el SSOT es el ÚNICO registro canónico de modelos. La
  allowlist (`config_guardrails_llm.json`) y los precios (`_precios_modelos` en el SSOT y
  `src/systems/radar/config_radar.json`) se **comprueba(n) por paridad**, y `prioridad` es una
  **etiqueta declarativa** que no selecciona el modelo. El bloque muerto `_tiers` y
  `src/core/roles_repo.py::catalogo_tiers` fueron retirados en S2.41; `RouterLLM.call` exige
  `model` explícito (fail-closed).

## 5. Invariantes (candados automaticos)

1. `test_paridad_roles_modelos.py` — paridad `SKILL.md` <-> registro, cobertura de la
   allowlist y prohibicion de despachar con `team_run_task`.
2. `test_gate_modelos.py` — el gate bloquea (fail-closed) un `MISMATCH` y lo registra.
3. `test_candado_ssot.py` — el SSOT (`config_roles_modelos.json`) coincide con su sello de
   procedencia; una edicion fuera de la via de despacho autorizada lo deja obsoleto y se
   DETECTA (ver §6).

## 6. Candado de procedencia del SSOT (ediciones fuera de la via autorizada)

Fallo que cierra (dictamen `session_1796589024471_3iomt`): el orquestador raiz edito el
SSOT **directamente**, sin despachar a `arquitecto-ecosistema`, eludiendo el control de gobernanza
de forma repetible (self-modification).

Mecanismo (`src/core/candado_ssot.py` + `src/core/ssot_gobernanza.json`):

- El SSOT se **sella** con `hash` (SHA-256) + `procedencia` (rol, tarea, ts del despacho).
- El sellado es **fail-closed**: `sellar()` exige (a) profundidad >= 1 — es decir, ser un
  HIJO de `delegacion` (la via autorizada), no el orquestador raiz — y (b) rol dueno
  `arquitecto-ecosistema`. El orquestador raiz (profundidad 0) NO puede sellar.
- `test_candado_ssot.py` y `python -m src.core.candado_ssot --check` (exit 2) comparan el
  hash vigente con el sellado: una edicion directa => sello obsoleto => el candado FALLA y
  obliga a RE-AUTORIZAR por la via de despacho.

> Patron: **tripwire de procedencia** (hash-seal + procedencia del despacho). No es una
> tabla palabra->agente ni un candado criptografico: es deteccion de drift procedural.


> Regla operativa: despachar un rol **solo** por `python -m src.core.delegacion --agent ... <task>`.
> Nunca por `team_run_task` / `team_spawn_teammate` (heredan el modelo del padre).
