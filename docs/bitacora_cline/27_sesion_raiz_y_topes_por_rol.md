---
tipo: bitacora
estado: historico
fecha: 2026-12-14
tema: Encargo 27 (S2.22): sesion raiz y topes por rol
resumen: Lanzador oficial de la sesion raiz (topologia A) con sesion=raiz en meta/cierre/ledger, monitor de espera larga hasta 1200 s, topes por rol y procedencia no_verificado_por_corte.
---

# Bitacora - Encargo 27 (S2.22): sesion raiz, monitor de espera larga, topes por rol y procedencia de cortes

- **Fecha:** 14-dic-2026
- **Rama:** `semana2` (HEAD de partida `b9abaca`).
- **Modo:** camino **directo** (indicado por el encargo): agente hoja con el bucle completo,
  incluido el push con `scripts\push_semana2.ps1`.
- **Encargo:** `encargos_cline/semana2/27_S2.22_sesion_raiz_topes_por_rol.md`.
- **Revision agy: omitida por indicacion del encargo (cuota).**
- **Sin despachos reales:** todo se valido con `--dry-run` y procesos falsos (`Popen` monkeypatcheado).

## Tarea

Hasta el encargo 26 la sesion raiz de la topologia A (arquitecto a profundidad 0) se lanzaba con un
script temporal fuera del repo: no aparecia en el ledger ni en `presupuesto reporte`, no tenia tope
ejecutable (Nexo vigilaba a mano) y su vigilancia chocaba con el guard anti-bucle de cline-cli (5
llamadas identicas a `--monitor`). El encargo pide: (1) un lanzador oficial
`python -m src.core.sesion_raiz`; (2) medir el corte real del shell y permitir un monitor de espera
larga; (3) topes por rol calibrados con las corridas observadas; (4) que un despacho cortado no se
presente como `UNKNOWN` generico sino como `no_verificado_por_corte`.

## Medicion del shell (punto 2, una sola vez)

| Comando | Resultado |
|---|---|
| `& .venv\Scripts\python.exe -c "import time; time.sleep(75); print('ok-75')"` | **cortado a los 30 s** por la herramienta de comandos del orquestador: no se imprimio `ok-75` (el arnes devolvio «Command timed out after 30000ms»). |

Conclusion: el corte de ~30 s **sigue vigente** para esta herramienta, asi que la recomendacion
operativa es vigilar con **una** llamada de `--monitor` por debajo de ese corte (25 s, como ya
usaban las reglas) y, si hay que repetirla, **variar los argumentos** (`--max-espera` distinto)
porque cline-cli corta tras 5 llamadas identicas seguidas. `--max-espera` acepta hasta **1200 s**
(techo duro, validado en la CLI) para cuando la espera corra dentro de Python sin el corte del shell.

## Diseno por bloque

### Bloque 1 - Lanzador oficial de la sesion raiz

| Pieza | Archivo | Que hace |
|---|---|---|
| CLI `--rol/--task/--task-file/--tope-usd/--max-iteraciones/--flujo/--tope-flujo-usd/--timeout/--espera/--dry-run` | `src/core/sesion_raiz.py` (nuevo) | Lanza la raiz en segundo plano y devuelve el JSON del despacho (pid, salida, clave, tope_usd, max_iteraciones, flujo, sesion). |
| `entorno_raiz()` | idem | Borra toda variable `ECOSISTEMA_DELEGATION_*` y fija `PYTHONUTF8=1`: la raiz es profundidad 0 por construccion. |
| `system_prompt_raiz()` | idem | `cargar_system_prompt(rol) + _bloque_skills(rol)`, **sin** `_GUARDRAIL_TERMINAL` (la raiz delega un salto). |
| `construir_comando_raiz()` | idem | `--provider/--model` del SSOT con `--model` explicito, `-y --json --timeout`, `--cwd` del repo. |
| Fail-closed | idem | `profundidad_actual() != 0` => `SesionRaizBloqueadaError` (tambien en dry-run); la CLI sale con rc 2. |
| Reutilizacion del camino `--detach` | `src/core/delegacion.py` | `_despachar_en_segundo_plano(..., env=None, sesion=None)` y `_lanzar_vigilante(..., env=None)`: la raiz usa el MISMO camino, escribe `deleg_<tag>.out.json/.meta.json` con `"sesion": "raiz"` y lanza el mismo vigilante. |
| Propiedades del cierre | `src/core/delegacion.py` | `_extras_de_tope` propaga `sesion` al cierre y a la linea del ledger, de modo que `--monitor`, `cerrar_despacho`, `presupuesto reporte` y la retencion la tratan como un despacho. |

### Bloque 2 - Monitor de espera larga

`delegacion.MAX_ESPERA_MONITOR = 1200` y `--max-espera` validado con `_max_espera_valida`
(0..1200; un valor mayor sale con error claro de argparse). La espera ocurre dentro de Python
(`monitorizar_salida`), asi que una sola llamada larga no necesita comandos de shell repetidos.

### Bloque 3 - Topes por rol

`src/core/config_presupuesto.json`: `tope_usd_por_flujo` pasa a **0.20** y se agrega `por_rol`
(`programador` 0.12/120, `arquitecto-ecosistema` 0.08/100, `_otros` 0.05/60). `presupuesto.py`
resuelve `por_rol.<rol>` -> `_otros` -> valor global en `tope_por_despacho(rol=None)` y
`max_iteraciones(rol=None)`; `delegacion.lanzar_agente_rol` pasa el rol ya normalizado, y
`--tope-usd`/`--max-iteraciones`/`--tope-flujo-usd` siguen mandando.

### Bloque 4 - Procedencia de despachos cortados

`gate_modelos.procedencia_por_corte(rol)` (`VEREDICTO_NO_VERIFICADO_POR_CORTE`,
`ORIGEN_CORTE = "corte"`) y `delegacion._procedencia_del_cierre`: si `_cerrar_por_tope` o
`_cerrar_por_iteraciones` no encuentran modelo en NINGUNA fuente, el cierre queda
`"procedencia": "no_verificado_por_corte"`, `modelo_declarado` del SSOT, `modelo_cline: null`,
`"verificado": false`; en `model_provenance.jsonl` se registra con `veredicto` y `origen` propios
(distinguible de un `UNKNOWN` de despacho terminado). Si llego un `run_result`, se aplica el
veredicto normal de la tarea 24.

## Calibracion de los topes

| Rol | Tope / iteraciones | Evidencia (14-dic) |
|---|---|---|
| `programador` | 0.12 / 120 | despachado del encargo 26: cortado por tope en US$ 0.050 con 85 iteraciones sin terminar |
| `arquitecto-ecosistema` | 0.08 / 100 | despachado (E3): US$ 0.038 en 76 iteraciones; raiz: US$ 0.023/42 y US$ 0.021/85 |
| `_otros` | 0.05 / 60 | despachos triviales < US$ 0.001 en 3-4 iteraciones |
| flujo | 0.20 | alcanza para raiz (0.08) + salto al programador (0.12) |

## Pruebas

| Momento | Comando | Resultado |
|---|---|---|
| Linea base | `& .venv\Scripts\python.exe -m pytest -q` | **549 passed, 1 skipped** (39,60 s) |
| Linea base | `& .venv\Scripts\python.exe -m ruff check .` | `All checks passed!` |
| Despues | `& .venv\Scripts\python.exe -m pytest -q` | **573 passed, 1 skipped** (44,94 s) |
| Despues | `& .venv\Scripts\python.exe -m ruff check .` | `All checks passed!` |
| Despues | `& .venv\Scripts\python.exe -m src.systems.evals.ejecutar_evals --solo-ruteo` | 20/20 (exactitud 1.000) |
| Despues | `& .venv\Scripts\python.exe -m src.core.candado_ssot --check` | rc 0 (`coincide con el sello autorizado`) |
| Despues | `& .venv\Scripts\python.exe -m src.core.gen_registro_roles --check` | rc 0 |
| Despues | `& .venv\Scripts\python.exe -m src.core.gen_indice_docs --check` | rc 0 (48 documentos con ficha) |
| Despues | `& .venv\Scripts\python.exe -m src.systems.radar.audit_secrets` | rc 0, sin secretos |

Pruebas nuevas: `src/core/test_sesion_raiz.py` (14) y, en `test_delegacion.py`, la procedencia de
cortes (tope e iteraciones, y el caso con `run_result`) y el monitor de espera larga
(1200 valido / 1201 rechazado / espera simulada con reloj inyectado). En `test_presupuesto.py`, los
topes por rol y la calibracion. Todas hermeticas: `tmp_path`, sin red y sin procesos reales.

## Correcciones sobre pruebas existentes (sin debilitar aserciones)

- `test_config_del_tope_es_la_acordada`: el tope del flujo pasa a 0.20 (cambio pedido por el encargo).
- Los tests del flujo agotado usan 0.20 (antes 0.05) y el del saldo usa `programador` con 0.10
  gastado, para que el saldo (0.10) sea el que manda frente al tope del rol (0.12).
- `test_dry_run_informa_el_limite_de_iteraciones` y `test_max_iteraciones_...` reflejan los valores
  por rol (programador 120; sin rol `_otros` 60).

## Dependencias nuevas

Ninguna.

## Costo estimado

Corrida local sin despachos reales ni llamadas de red: por debajo de US$ 0.01 (solo tokens de la
sesion). No se corrio `agy` (omitido por indicacion del encargo).

## Pendientes para Jeremy

- La validacion **real** del lanzador la hace Nexo despues (este encargo prohibe despachar agentes).
- El corte de 30 s del shell sigue vigente: si se quiere vigilar mas de 30 s en una sola llamada,
  hay que ejecutar el `--monitor` fuera de la herramienta de comandos (o subir ese limite).

