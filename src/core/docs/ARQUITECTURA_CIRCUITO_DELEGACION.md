# Arquitectura del Circuito de Despacho (Enrutamiento + Cortacircuito)

> Autor: `rol-arquitecto`. Fecha: 2026-12-06.
> Origen: dictamen sobre el síntoma "crea varios agentes para una pregunta sencilla".
> SSOT del circuito: `.clinerules` (router) + `src/core/delegacion.py` (spawn forzado).
> Candado de regresion: `src/core/test_delegacion.py`.

## 1. El sintoma

Una consulta de una sola linea dispara **varios agentes**. Evidencia en
`logs/model_provenance.jsonl`: 21 spawns de `rol-genealogia` en ~52 min, con rafagas de
7-22 s. El modelo NO es la causa (20 `MATCH` vs 2 `MISMATCH`).

## 2. Causa raiz (control de flujo, no del modelo)

1. **Gobernanza doble contradictoria.** El hijo corre con `--cwd=_ROOT` y `--system=SKILL.md`.
   Como `--cwd=_ROOT`, el hijo **re-lee `.clinerules`** (regla router "ante genealogia: delegar").
   El `SKILL.md` dice "trabaja"; `.clinerules` decia "delega". Sin tope de profundidad => re-entrada.
2. **La regla router apuntaba a la via PROHIBIDA.** `.clinerules` decia "invoca la herramienta de
   delegacion" (= `team_run_task`), que hereda el modelo del padre => los 2 `MISMATCH` (deepseek).

## 3. Diagrama del circuito (inicio -> hasta donde llega cada nodo)

```mermaid
flowchart TD
    U([Usuario: pregunta]) --> R["Cline/Router<br/>lee .clinerules (alcance WORKSPACE)"]
    R -->|"meta/arquitectura"| SELF["Responde SIN spawn"]
    R -->|"dominio genealogico"| D{"Via de despacho"}
    D -->|"PROHIBIDA: team_run_task / spawn_agent"| X1["Hijo HEREDA modelo del padre => MISMATCH"]
    D -->|"CORRECTA: python -m src.core.delegacion"| OK["Fuerza gemini-3.5-flash-lite => MATCH"]
    OK --> SPAWN["subprocess.run(cline-cli)<br/>--cwd=_ROOT  --system=SKILL.md+GUARDRAIL  -y<br/>env: DEPTH+1"]
    SPAWN --> CHILD["HIJO = agente TERMINAL (hoja)"]
    CHILD --> BRK{"Cortacircuito<br/>depth >= MAX_DEPTH?"}
    BRK -->|"si (re-delega)"| STOP["BLOQUEADO fail-closed<br/>DelegacionBloqueadaError"]
    BRK -->|"no"| WORK["Ejecuta su tarea y termina"]
    X1 --> LOG["logs/model_provenance.jsonl"]
    STOP --> LOG
    OK --> LOG
```

## 4. Alcance por nodo ("hasta donde puede llegar")

| Nodo | Lee | Decide | Limite duro |
| :--- | :--- | :--- | :--- |
| Router/Admin | `.clinerules` | clasifica y delega | No produce respuesta de dominio |
| `delegacion.py` | `config_roles_modelos.json` + `SKILL.md` | fija provider/model/system + inyecta guardrail | 1 spawn; bloquea re-entrada |
| `rol-genealogia` | `$GENEALOGIA_ROOT/arbol.ged` | interpreta datos | Solo su SSOT; no toca otros bots |
| `gate_modelos` | registro + modelo real | MATCH/MISMATCH | escribe `model_provenance.jsonl` |
| `guardrails_genealogia` | `config_guardrails.json` | permite/bloquea rutas | escritura solo en `Bitacora_y_Pendientes/Cline/` |

## 5. Patrones de auditoria aplicados

- **Fail-closed guard** (ya existia en modelos) + **Circuit breaker / depth cap** (NUEVO):
  `MAX_DEPTH=1`, `ECOSISTEMA_DELEGATION_DEPTH`, `DelegacionBloqueadaError`.
- **Provenance logging** (`model_provenance.jsonl`).
- **Config-drift / SSOT parity test** (`test_paridad_roles_modelos.py`).
- **Four-eyes / separation of duties** (declara el `SKILL.md`, verifica `gate_modelos`).
- **Idempotencia de circuito**: el guardrail TERMINAL + `depth` evitan la re-delegacion.

## 6. Invariantes (candados automaticos)

1. `test_delegacion.py::test_cortacircuito_bloquea_reentrada` — un hijo no re-delega.
2. `test_delegacion.py::test_clinerules_apunta_a_la_via_forzada_y_prohibe_team_tools` —
   la regla router usa la via forzada y prohibe las herramientas de equipos.
3. `test_delegacion.py::test_guardrail_terminal_inyectado_en_system_prompt` — el hijo es TERMINAL.

> Regla operativa: despachar un rol **solo** por `python -m src.core.delegacion --agent ...`
> y **solo** ante intencion de dominio. Nunca por `team_run_task`/`spawn_agent`.
