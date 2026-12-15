---
tipo: referencia
estado: vigente
fecha: 2026-12-14
tema: Banco de evaluacion con juez (ruteo + tareas)
resumen: Capa 1 mide el ruteo real gratis; capa 2 despacha un rol en un clon desechable y lo juzga con Haiku bajo tope de costo.
---

# Banco de evaluación del ecosistema (S2.18)

Herramienta **a demanda**, aparte del runtime: no es un rol del SSOT ni un skill de cada
tarea. Mide la calidad del ecosistema con un puntaje por caso. Vive en
`src/systems/evals/` y **no** se ejecuta en el flujo normal de despacho.

## Qué mide cada capa

- **Capa 1 — ruteo (determinista, gratis, sin LLM):** llama directamente a
  `src.core.enrutador.enrutar` y compara con el `rol_esperado` de cada caso. Reporta
  aciertos/total, exactitud, los *misroutes* (consulta, esperado, obtenido, método,
  confianza) y cuántos aciertos fueron **por fallback**. El banco **mide, no arregla**:
  los 3 misroutes conocidos (H-3) se reportan tal cual.
- **Capa 2 — juez LLM:** solo para casos `tarea` cuyos chequeos deterministas pasaron.
  Primero despacha el rol real en un **clon desechable sin remoto** (copia local, `.venv`
  por junction) y verifica: `rc`, **alcance** (el `git status --short` del clon queda
  vacío; si el agente tocó archivos → `alcance_violado`, puntaje 0, sin juez) y **costo**
  (se extrae del `run_result` y se suma al acumulado que gobierna el tope). Después hace
  **UNA** llamada a `anthropic/claude-haiku-5.5` (otra familia que el ejecutor: no se
  califica a sí mismo), con razonamiento apagado y salida JSON validada
  (`puntaje` 0-10, `cumple_criterios` con un booleano por criterio). Un JSON inválido o
  un error de API deja el caso en `error_juez` **sin romper la corrida** y el costo se
  registra igual.
- **Captura del despacho (S2.18b):** el despacho usa el circuito real
  `src.core.delegacion --agent <rol> --task ... --force --detach --espera 20` (el único
  modo que escribe `logs/deleg_<tag>.out.json`) y, si el hijo no termina dentro de esa
  ventana, lo vigila con `monitorizar_salida` (misma espera **dentro** de Python) hasta el
  evento `done` o el timeout del caso. La vigilancia se ancla en el archivo (`done` o su
  `run_result` de respaldo): el cierre `procedencia_rechazada` **no** impide capturar la
  respuesta (S2.18c). De esa salida se leen el **texto final**, el
  **costo** (`totalCost`) y el **cierre**. El despacho en primer plano dejaba texto vacío
  y el juez puntuaba 0 sin datos: eso ya no ocurre.
- **Respuesta vacía o timeout no se juzgan:** si no existe la salida o el texto final está
  vacío, el caso queda `sin_respuesta`; si se cumple el timeout del caso con el hijo aún
  corriendo, queda `timeout` (antes se termina el proceso del clon: solo los procesos cuyo
  `CommandLine` contenga la ruta del clon). En ambos casos **no** se llama al juez, el
  `puntaje` es `null` (no cuenta en el promedio) y se cuentan aparte en los totales. Un 0
  por «el banco no capturó nada» sería un dato falso.


## Cómo correrlo

```powershell
# Capa 1 sola: gratis, sin red y sin clon.
& .venv\Scripts\python.exe -m src.systems.evals.ejecutar_evals --solo-ruteo

# Ruteo + los primeros N casos de tarea (gasta dinero: despacha agentes y llama al juez).
& .venv\Scripts\python.exe -m src.systems.evals.ejecutar_evals --tareas 3

# Sobreescribir el tope de US$ 0.05 (se imprime siempre el tope vigente).
& .venv\Scripts\python.exe -m src.systems.evals.ejecutar_evals --tareas 1 --tope 0.02
```

Sin `--tareas` (o con `--solo-ruteo`) **nunca** se gasta: el runner se comporta como
`--solo-ruteo`. El tope está en `src/systems/evals/config_evals.json`
(`tope_usd` 0.05, `costo_estimado_caso_usd` 0.015): antes de lanzar cada caso se exige
`acumulado + costo_estimado_caso <= tope` (si no, la corrida se detiene con
`detenido_por_tope: true` y los casos restantes quedan `omitido_por_tope`); antes de cada
juez, si `acumulado >= tope`, el caso queda `sin_juicio_por_tope`.

Salida del CLI: `0` corrida terminada (haya o no malos puntajes: es un banco, no una
compuerta), `2` el `git status` del repo principal cambió durante la corrida, `1` error de
uso o configuración. Si `ECOSISTEMA_DELEGATION_DEPTH` ya está definida en el entorno,
aborta con mensaje claro (no la modifica: el clon despacha con profundidad 0).

## Dónde quedan los resultados

`logs/evals/resultados_<AAAAMMDD_HHMMSS>.json` (bajo `logs/`, **no se versiona**). Incluye
cabecera (fecha, commit, tope, modelo del juez), el bloque de ruteo (exactitud y
misroutes) y, por caso de tarea: `id`, `tipo`, `estado`, `puntaje`, `cumple_criterios`,
`justificacion`, `cierre`, `rc`, `costo_agente_usd`, `costo_juez_usd`, `duracion_s`;
más totales (puntaje medio, costos, `sin_respuesta`, `timeout` y `detenido_por_tope`). En
consola se imprime una línea por tarea con su justificación y los totales (agentes, juez,
total y tope vigente).

Estados posibles de un caso de tarea: `ok`, `error_juez`, `fallo_despacho`,
`error_despacho`, `alcance_violado`, `sin_respuesta`, `timeout`, `sin_juicio_por_tope`,
`omitido_por_tope`.

## Costo típico

**Sin medir.** La capa 1 es gratis. La capa 2 cuesta lo que el despacho real del rol más
una llamada corta al juez (≈ 400 `max_tokens`); el encargo no corrió `--tareas` con dinero:
las corridas reales las hace Nexo y el resultado queda en `logs/evals/`. Desde S2.18b el
costo del agente **sí** se suma al acumulado que gobierna el tope (antes, con el despacho
en primer plano, se leía 0 porque no había salida que capturar).

## Cómo agregar un caso

Edita `src/systems/evals/casos.json` (lista `casos`) con:

```json
{"id": "R21", "tipo": "ruteo", "consulta": "texto de la consulta", "rol_esperado": "programador"}
```

- `ruteo`: `id`, `tipo`, `consulta`, `rol_esperado` (debe ser un rol enrutable del SSOT).
- `tarea`: además `criterios` (3-5 viñetas verificables), `respuesta_referencia` opcional
  y la cláusula fija «Solo lectura: no crees, edites ni borres archivos; responde en menos
  de 15 líneas.» al final de `consulta`. Las tareas deben ser de solo lectura y baratas.
- `nota` es opcional. `--tareas N` usa los primeros N casos de tipo `tarea` en el orden del
  archivo.

`test_ruteo.py` valida la integridad del dataset (20 de ruteo, ≥ 5 de tarea, ids únicos,
roles del SSOT, criterios y cláusula) y `test_ejecutar_evals.py`/`test_clon.py` cubren el
tope, el aislamiento del clon y la ausencia de gasto sin `--tareas`. Ninguna prueba usa red.
