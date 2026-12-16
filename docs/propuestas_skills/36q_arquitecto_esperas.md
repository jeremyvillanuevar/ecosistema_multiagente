---
tipo: propuesta
estado: vigente
fecha: 2026-12-16
tema: Propuesta skill arquitecto-ecosistema (esperas y lectura)
resumen: Propuesta (NO aplicada) para SKILL.md de arquitecto-ecosistema: monitor desacoplado/--estado, evitar relecturas, pytest con Start-Process y anotar avance antes de esperar.
---

# Propuesta de cambio a `src/skills/arquitecto-ecosistema/SKILL.md` (Encargo 36q · ITER-RAIZ)

> **Estado:** PROPUESTA PENDIENTE DE APROBACIÓN DE NEXO. **NO aplicada** en `src/skills/arquitecto-ecosistema/SKILL.md`.
> No modifica la sección `## MODELO REQUERIDO (Directiva de Spawn)` ni toca `src/core/config_presupuesto.json`.

## 1. Motivación (diagnóstico verificado en logs)

Cuatro sesiones raíz de `arquitecto-ecosistema` alcanzaron el límite de 100 iteraciones (`detenido_por_iteraciones`, 101 iteraciones registradas):

| Salida | Flujo | Costo raíz | Qué consumió las iteraciones |
|---|---|---:|---|
| `logs/deleg_d6f082bdbacc.out.json` | `bloque-d` | US$ 0.0445 | 27 comandos con `deleg_*.out.json` (`--monitor` sin `--compacto`), `read_files`: 20, `run_commands`: 73; último texto: `"Now I'll complete the bitácora 28..."` |
| `logs/deleg_e03fa3fe3540.out.json` | `bloque-e1` | US$ 0.0581 | 44 comandos `--monitor --compacto` repetidos; último texto: `"E1a verified independently... Now pinning the E1b bas..."` |
| `logs/deleg_78c6be23e9b5.out.json` | `backlog-f1` | US$ 0.0491 | 26 comandos `--monitor --compacto`, `run_commands`: 81; último texto: `"33c cerrado (\`completado\`, MATCH, 91 iters, US$0.0356). Reviso el diff:"` |
| `logs/deleg_4e432bbaf93f.out.json` | `buzon` | US$ 0.0451 | 57 comandos `--monitor --compacto`; último texto: `"Baseline confirmed (676 passed, 1 skipped, HEAD \`949d5d2\`). Now I'll write the programmer's encargo 36b (core)."` |

Cada llamada a `--monitor --max-espera 22..27` bloquea hasta ~25 s y consume **una iteración completa** del arquitecto raíz aunque el hijo siga `en_curso`. Con `--monitor --compacto --desacoplado` + `--estado` (S2.35), la espera larga ocurre en segundo plano y las lecturas/verificaciones no queman iteraciones redundantes.

## 2. Texto exacto propuesto (sección `## Sesión raíz (topología A)`, fuera de `MODELO REQUERIDO`)

```markdown
- **Monitor desacoplado (esperas largas sin quemar iteraciones, S2.35):** tras despachar un hijo con `--detach`, lanza UN vigilante desacoplado:
  `& .venv\Scripts\python.exe -m src.core.delegacion --monitor "<salida>" --compacto --desacoplado --espera-total 1500`
  Vuelve enseguida y escribe `logs\deleg_<tag>.monitor.json` de forma atómica cuando el hijo cierra, se corta o vence `--espera-total`. Para consultar sin bloquear usa `& .venv\Scripts\python.exe -m src.core.delegacion --monitor "<salida>" --estado` (o `Get-Content logs\deleg_<tag>.monitor.json`), nunca repitas `--monitor` bloqueante en bucle. Si un hijo termina cortado (`detenido_por_iteraciones`/`detenido_por_tope`), el compacto/`--estado` ya trae `parcial` y `respuesta` con la marca `INCOMPLETO: cortado por ...`: **no leas el log completo**. Usa `--monitor "<salida>" --compacto --max-espera 25` solo para esperas cortas puntuales.
- **Ahorro de iteraciones en lectura, pruebas y esperas:**
  1. **No releer archivos ya leídos** en la misma sesión (ni archivos de encargo, reglas o código ya cargados en contexto).
  2. **Pytest con `Start-Process` y resumen mínimo:** lánzalo en segundo plano redirigido a un archivo (`Start-Process -FilePath .venv\Scripts\python.exe -ArgumentList '-m','pytest','-q' -RedirectStandardOutput logs\pytest_raiz.txt -RedirectStandardError logs\pytest_raiz_err.txt -PassThru`), haz un único sondeo breve/espera y lee **solo el resumen final** (`Get-Content logs\pytest_raiz.txt -Tail 5`), nunca a trozos.
  3. **Anotar avance antes de una espera larga:** antes de lanzar un hijo largo o esperar, deja anotado el avance (nota breve en la bitácora / commit local de lo ya verificado) para que, incluso ante un corte por iteraciones, no se pierda el estado del trabajo.
```

## 3. Diff propuesto contra `src/skills/arquitecto-ecosistema/SKILL.md` actual

```diff
--- a/src/skills/arquitecto-ecosistema/SKILL.md
+++ b/src/skills/arquitecto-ecosistema/SKILL.md
@@ -46,4 +46,9 @@ Cuando este rol corre como **raíz** (profundidad 0) se lanza con el lanzador of
 `& .venv\Scripts\python.exe -m src.core.sesion_raiz --rol arquitecto-ecosistema --task-file "<ruta del encargo>" --flujo "<ID>" --espera 20`
 - Fija el `--model` del SSOT, usa el system prompt **sin** cortacircuito (la raíz delega **un** salto a `programador`), borra toda variable `ECOSISTEMA_DELEGATION_*` y falla en cerrado (rc 2) si la profundidad no es 0.
 - Tope e iteraciones por rol (`config_presupuesto.json` → `por_rol`: arquitecto 0.08/100); deja `logs/deleg_<tag>.*` con `"sesion": "raiz"` y su cierre en el ledger (`presupuesto reporte`).
-- **Monitor (esperas baratas, S2.24):** vigila con `& .venv\Scripts\python.exe -m src.core.delegacion --monitor "<salida>" --compacto --max-espera 25`: bloquea hasta 25 s, **sale en cuanto el hijo cierra** e imprime **una sola línea** JSON (`estado`, `completado`, `iteraciones`, `costo_usd`, `segundos_esperados`, `cierre`, `procedencia` y, **si el hijo ya cerró, `respuesta`**). **Al cerrar, el compacto ya trae la respuesta: no leas el log** (`respuesta` es el texto final del hijo, último `run_result.text` con respaldo del evento `done`, truncado a 1200 caracteres con marca y redactado con `redactar_linea`; sin hijo cerrado no aparece). Medido en el encargo 29: el corte de 30 s es **por llamada**, no por comando (dos comandos de 18 s en una misma llamada se cortaron a los 30 s), así que **un monitor por llamada** con `--max-espera` ≤ 25 y, si hay que repetir, **varía el valor** (22–27) porque cline-cli corta tras 5 llamadas idénticas seguidas. **No leas pytest a trozos:** lánzalo con `Start-Process` y lee solo el resumen final cuando el proceso termine (`Wait-Process -Timeout 25` y luego `Get-Content -Tail 2`). Haz commit de lo tuyo **antes** de una espera larga y sube con el push desacoplado (`& scripts\push_semana2.ps1 -Desacoplado`, estado con `-Estado`).
+- **Monitor desacoplado (esperas largas sin quemar iteraciones, S2.35):** tras despachar un hijo con `--detach`, lanza UN vigilante desacoplado:
+  `& .venv\Scripts\python.exe -m src.core.delegacion --monitor "<salida>" --compacto --desacoplado --espera-total 1500`
+  Vuelve enseguida y escribe `logs\deleg_<tag>.monitor.json` de forma atómica cuando el hijo cierra, se corta o vence `--espera-total`. Para consultar sin bloquear usa `& .venv\Scripts\python.exe -m src.core.delegacion --monitor "<salida>" --estado` (o `Get-Content logs\deleg_<tag>.monitor.json`), nunca repitas `--monitor` bloqueante en bucle. Si un hijo termina cortado (`detenido_por_iteraciones`/`detenido_por_tope`), el compacto/`--estado` ya trae `parcial` y `respuesta` con la marca `INCOMPLETO: cortado por ...`: **no leas el log completo**. Usa `--monitor "<salida>" --compacto --max-espera 25` solo para esperas cortas puntuales.
+- **Ahorro de iteraciones en lectura, pruebas y esperas:**
+  1. **No releer archivos ya leídos** en la misma sesión (ni archivos de encargo, reglas o código ya cargados en contexto).
+  2. **Pytest con `Start-Process` y resumen mínimo:** lánzalo en segundo plano redirigido a un archivo (`Start-Process -FilePath .venv\Scripts\python.exe -ArgumentList '-m','pytest','-q' -RedirectStandardOutput logs\pytest_raiz.txt -RedirectStandardError logs\pytest_raiz_err.txt -PassThru`), haz un único sondeo breve/espera y lee **solo el resumen final** (`Get-Content logs\pytest_raiz.txt -Tail 5`), nunca a trozos.
+  3. **Anotar avance antes de una espera larga:** antes de lanzar un hijo largo o esperar, deja anotado el avance (nota breve en la bitácora / commit local de lo ya verificado) para que, incluso ante un corte por iteraciones, no se pierda el estado del trabajo. Haz commit de lo tuyo **antes** de una espera larga y sube con el push desacoplado (`& scripts\push_semana2.ps1 -Desacoplado`, estado con `-Estado`).
```
