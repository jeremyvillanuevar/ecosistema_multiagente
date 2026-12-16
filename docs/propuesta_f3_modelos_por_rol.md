---
tipo: propuesta
estado: vigente
fecha: 2026-12-16
tema: Propuesta F3 modelos por rol según evals
resumen: Comparación F3 de 9 casos de tarea con el preset actual, deepseek-v4.1-flash y claude-haiku-5.5; recomendación de mantener el preset en los 5 roles evaluados. Pendiente de decisión de Jeremy.
---

# Propuesta F3 — Diferenciación de modelo por rol basada en evals (16-dic-2026)

Estado: **propuesta para decisión de Jeremy**. No se cambió el SSOT ni el modelo de ningún rol.
consulta-genealogia quedó fuera y conserva deepseek/deepseek-v4.1-flash.

## 1. Diseño

- Casos de tarea del banco por rol: programador (T01, T08, T09), investigador-ia (T02), documentador (T04, T07), control-costos (T05), arquitecto-ecosistema (T06, T10). T03 (consulta-genealogia) excluido. despachador y asistente-escritorio no tienen casos de tarea.
- Modelos: actual @preset/ejecutor-cohere-fp8; alternativas deepseek/deepseek-v4.1-flash y anthropic/claude-haiku-5.5.
- Precios verificados en https://openrouter.ai/api/v1/models el 16-dic-2026 10:15 (Lima), US$ por millón de tokens (entrada / caché / salida): deepseek-v4.1-flash 0.05 / 0.018 / 0.48; claude-haiku-5.5 0.10 / 0.01 / 0.50. El preset se cobra con la tarifa observada de su modelo real.
- Ejecución: clones desechables sin remoto en C:\Proyectos\evals_clones, llave de propósito pruebas-juez, juez agy gemini-4-neon-high con calibración Haiku (muestra 10 %, T04). El modelo alternativo se aplicó solo en el SSOT y la allowlist del clon (--modelo-rol, S2.38, PR #28).
- Horario: 10:18–10:58 (Lima).

## 2. Resultados por rol y modelo

Puntaje del juez agy (0–10). Costo = costo del agente por caso, promedio del rol (US$).

| rol | modelo | casos | puntajes | puntaje medio | costo medio por caso | duración media (s) |
| :--- | :--- | :--- | :--- | ---: | ---: | ---: |
| programador | @preset/ejecutor-cohere-fp8 | T01, T08, T09 | 10, 8, 7 | **8.33** | **0.001157** | 44.2 |
| programador | deepseek/deepseek-v4.1-flash | T01, T08, T09 | 10, 8, 5 | 7.67 | 0.004847 | 29.6 |
| programador | anthropic/claude-haiku-5.5 | T01, T08, T09 | 10, 9, 8 | **9.00** | 0.003388 | 18.5 |
| investigador-ia | @preset/ejecutor-cohere-fp8 | T02 | 7 | 7.00 | **0.001408** | 27.7 |
| investigador-ia | deepseek/deepseek-v4.1-flash | T02 | 7 | 7.00 | 0.007047 | 29.3 |
| investigador-ia | anthropic/claude-haiku-5.5 | T02 | 7 | 7.00 | 0.004841 | 25.1 |
| documentador | @preset/ejecutor-cohere-fp8 | T04, T07 | 9, 7 | 8.00 | **0.000767** | 27.2 |
| documentador | deepseek/deepseek-v4.1-flash | T04, T07 | 6, 7.5 | 6.75 | 0.002212 | 16.2 |
| documentador | anthropic/claude-haiku-5.5 | T04, T07 | 10, 7 | **8.50** | 0.003109 | 19.9 |
| control-costos | @preset/ejecutor-cohere-fp8 | T05 | 8 | **8.00** | **0.002367** | 42.5 |
| control-costos | deepseek/deepseek-v4.1-flash | T05 | 8 | 8.00 | 0.013072 | 55.6 |
| control-costos | anthropic/claude-haiku-5.5 | T05 | 3 | 3.00 | 0.004957 | 33.1 |
| arquitecto-ecosistema | @preset/ejecutor-cohere-fp8 | T06, T10 | 7, 8 | **7.50** | **0.002449** | 88.1 |
| arquitecto-ecosistema | deepseek/deepseek-v4.1-flash | T06, T10 | 7, 8 | 7.50 | 0.005638 | 51.0 |
| arquitecto-ecosistema | anthropic/claude-haiku-5.5 | T06, T10 | 6, 8 | 7.00 | 0.004136 | 32.9 |

Totales por modelo (9 casos):

| modelo | puntaje medio | costo agente total | costo medio por caso | costo juez |
| :--- | ---: | ---: | ---: | ---: |
| @preset/ejecutor-cohere-fp8 | **7.89** | **US$ 0.013677** | **US$ 0.001520** | US$ 0.000219 |
| anthropic/claude-haiku-5.5 | 7.56 | US$ 0.034453 | US$ 0.003828 | US$ 0.000206 |
| deepseek/deepseek-v4.1-flash | 7.39 | US$ 0.050361 | US$ 0.005596 | US$ 0.000199 |

Gasto total de pruebas-juez en F3: **US$ 0.099115** (agentes US$ 0.098491 + juez Haiku US$ 0.000624), bajo el tope de US$ 0.30.

Calibración Haiku (T04): actual agy 9 vs Haiku 7; deepseek agy 6 vs Haiku 7; haiku agy 10 vs Haiku 7. En la corrida de Haiku el juez de calibración evalúa a su propio modelo; es solo calibración, el puntaje usado es el de agy.

## 3. Lectura

- El preset actual es el más barato por caso en los 5 roles y tiene la mejor media global (7.89).
- deepseek/deepseek-v4.1-flash no mejora ningún rol (iguala en investigador-ia, control-costos y arquitecto; baja en programador y documentador) y cuesta entre 2.3 y 5.5 veces más por caso, sobre todo por su caché más cara (0.018 vs 0.0025 del preset) y porque aprovechó menos caché.
- anthropic/claude-haiku-5.5 sube algo en programador (+0.67) y documentador (+0.50), pero cuesta 2.9 y 4.1 veces más; en control-costos cae a 3 (un solo caso) y en arquitecto baja 0.5.
- La propuesta P2 de la auditoría (pasar documentador, control-costos e investigador-ia a deepseek-v4.1-flash) no se sostiene con estos datos: no ahorra y no mejora.
- Muestra pequeña (1–3 casos por rol, una corrida por modelo): diferencias de 0.5 puntos o menos no son concluyentes.

## 4. Recomendación

1. **Mantener @preset/ejecutor-cohere-fp8** en programador, investigador-ia, documentador, control-costos y arquitecto-ecosistema (y en despachador, sin casos de tarea).
2. No aplicar P2 tal como está.
3. Si Jeremy quiere más calidad en programador o documentador, Haiku es la única alternativa que sube puntaje, a unas 3–4 veces el costo; antes convendría repetir esos casos una segunda vez para confirmar la diferencia. Eso sería gasto nuevo y requiere su aprobación.
4. Con estos datos, diferenciar modelos por rol no mejora ni calidad ni costo.

## 5. Hallazgos técnicos de la corrida (no corregidos en F3)

- **Cierre desde el proceso principal:** cuando un despacho del clon tarda más que la espera de --detach (20 s), ejecutar_evals lo vigila desde el proceso principal con monitorizar_salida, que llama a cerrar_despacho cargado desde el repo principal. Ese cierre compara el modelo real contra el SSOT **principal**, no el del clon: en las corridas con --modelo-rol los casos de más de 20 s quedaron procedencia_rechazada con modelo_declarado = @preset/... aunque Cline usó el modelo alternativo (modelo_cline). No invalida la comparación: el banco trata procedencia_rechazada como cierre no fallido, todos los casos se juzgaron y modelo_evaluado y modelo_cline confirman el modelo pedido. Además, ese cierre escribió en el finops_log, docs/archivo_despachos.md y shared/ESTADO_PROYECTO.md **principales** (solo en la corrida actual: 6 despachos, US$ 0.0121); por eso f3_actual terminó con exit 2 ("el repo principal cambio durante la corrida").
- Esos cambios automáticos del archivado quedaron sin commit en el árbol de trabajo.

Archivos de resultados (no versionados): logs/evals/resultados_20261216_103355.json (actual), logs/evals/resultados_20261216_104653.json (deepseek), logs/evals/resultados_20261216_105805.json (haiku).
