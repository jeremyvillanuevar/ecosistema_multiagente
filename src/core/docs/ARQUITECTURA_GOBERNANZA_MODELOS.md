# Arquitectura de la Gobernanza de Modelos por Rol (Circuito de Procedencia)

> Autor: `rol-arquitecto`. Fecha: 2026-12-06.
> Fuente de verdad (SSOT): `src/core/config_roles_modelos.json` (espejo ejecutable de la
> seccion "MODELO REQUERIDO" de cada `SKILL.md`).
> Verificador fail-closed: `src/core/gate_modelos.py`.
> Candado de paridad: `src/core/test_paridad_roles_modelos.py`.

## 1. El fallo (incidente `session_1796575531144_tdfnn`)

El runtime de equipos (herramientas integradas `team_spawn_teammate` / `team_run_task`)
**NO lee** `config_roles_modelos.json`: el subagente **HEREDA** el modelo de la sesion
padre (medido 28/28). Resultado: `rol-genealogia` nacio en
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

## 5. Invariantes (candados automaticos)

1. `test_paridad_roles_modelos.py` — paridad `SKILL.md` <-> registro, cobertura de la
   allowlist y prohibicion de despachar con `team_run_task`.
2. `test_gate_modelos.py` — el gate bloquea (fail-closed) un `MISMATCH` y lo registra.

> Regla operativa: despachar un rol **solo** por `python -m src.core.delegacion --agent ... <task>`.
> Nunca por `team_run_task` / `team_spawn_teammate` (heredan el modelo del padre).
