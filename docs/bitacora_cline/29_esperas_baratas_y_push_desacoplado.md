---
tipo: bitacora
estado: historico
fecha: 2026-12-15
tema: Esperas baratas, push desacoplado, FinOps y log sin ruido
resumen: S2.24 (encargo 29): monitor compacto de una linea, push desacoplado con archivo de estado, FinOps por sesion, log sin ruido y R21-R23/T06-T08 del banco (23/23 de ruteo).
---

# Bitácora — Encargo 29 (S2.24): esperas baratas y push desacoplado

## Tarea

Camino **directo** (agente hoja con el bucle completo, push incluido), sin despachar agentes
reales ni lanzar `cline-cli` de verdad. Objetivo: que la sesión raíz espere sin quemar iteraciones
(encargo 28: 101 iteraciones vigilando) y que el push sea usable desde Cline pese al corte de 30 s.

## Medición previa (punto 1): ¿el corte de 30 s es por comando o por llamada?

Una sola llamada de `run_commands` con dos comandos encadenados:

```powershell
Start-Sleep -Seconds 18; 'a'; Start-Sleep -Seconds 18; 'b'
```

Resultado exacto: **`Command failed: Command timed out after 30000ms`** (36 s de trabajo en una
llamada no caben). Conclusión: el límite es **por llamada**, no por comando. Por eso la guía dice
**un monitor por llamada** con `--max-espera` ≤ 25 y **no** encadenar monitores (la instrucción de
encadenar solo aplicaba si el corte hubiera sido por comando).

## Archivos tocados

| Archivo | Qué cambió |
| :--- | :--- |
| `src/core/delegacion.py` | `monitorizar_compacto()` (una línea JSON: estado, completado, clave, iteraciones, costo_usd, segundos_esperados, salida, cierre, procedencia), flag `--compacto` para `--monitor` y su rama en `_main` (mantiene el rc 5 de procedencia rechazada; el modo sin `--compacto` no cambia) |
| `src/core/test_delegacion.py` | 5 pruebas herméticas nuevas del monitor compacto (una línea, avance en curso, salida antes de `--max-espera`, rc 5, costo del cierre sin `usage`) |
| `src/core/presupuesto.py` | `_sesion_de_ledger()`, campo `sesion` en las filas normalizadas y bloque `totales.por_sesion` (raiz / despacho / finops_log) en `reporte` y en `formatear_reporte` |
| `src/core/test_presupuesto.py` | 2 pruebas nuevas de `por_sesion` (tabla y `--json`) y la aserción de columnas de `filas` ampliada con `sesion` |
| `src/core/logging_config.py` | `RotacionSegura` marca la rotación fallida (`_rotacion_fallida`), no reintenta en ese proceso y no imprime nada por stderr; aviso opcional solo con `ECOSISTEMA_LOG_AVISO_ROTACION` |
| `tests/test_logging.py` | 4 pruebas nuevas: sin ruido y sin perder líneas, aviso único con la variable, rotación normal intacta y lectura de la variable |
| `scripts/push_semana2.ps1` | Modos `-Desacoplado` (se relanza a sí mismo con `-Trabajador` en segundo plano y devuelve `logs\push_semana2.estado.json`), `-Estado` (imprime el estado) y estado por fase (`fase`, `rc`, `mensaje`, `ts`, `pid`); mismas compuertas en el mismo orden, destino fijo `origin semana2`, sin argumentos libres |
| `tests/test_push_semana2.py` | 5 pruebas nuevas: switches y claves del estado, orden de compuertas, `-Estado` sin archivo, `-Desacoplado` con trabajador que aborta sin subir y consulta con `-Estado` |
| `src/systems/evals/casos.json` | R21-R23 (ruteo) y T06-T08 (tarea) con textos literales y criterios verificados contra el código; `_comentario` actualizado |
| `src/systems/evals/test_ruteo.py` | Candado: 23 de ruteo y 8 tareas (T01-T08); total real 23 |
| `tests/test_enrutamiento_real.py` | Lista literal de 23 consultas (R21-R23 con el mismo candado: rol + `semantico` + margen) |
| `src/skills/arquitecto-ecosistema/SKILL.md` | «Sesión raíz»: monitor `--compacto --max-espera 25`, un monitor por llamada, pytest con `Start-Process` + resumen final, commit antes de esperar y push desacoplado |
| `.cline/rules/flujo_autonomo.md` | Igual que el anterior en «Sesión raíz», paso 3 del despachador liviano y paso 11 (push) con `-Desacoplado`/`-Estado` |
| `src/skills/despachador/SKILL.md` | Mencionaba el monitor: actualizado a `--compacto` y a la guía de esperas baratas |
| `BACKLOG.md` | Brecha de 30 s con el issue #13246, la medición por llamada y su mitigación; nueva sección «Cerrado en S2.24» |
| `shared/ESTADO_PROYECTO.md` | Fila S2.24 y tabla renombrada a S2.11 – S2.24 |
| `docs/bitacora_cline/29_esperas_baratas_y_push_desacoplado.md` | **NUEVO**: esta bitácora |
| `docs/bitacora_cline/INDICE.md` | Línea de la bitácora 29 |
| `INDICE.md` | Regenerado con `python -m src.core.gen_indice_docs` (lo exigía `--check` por la ficha nueva) |

## Pruebas

| Momento | pytest | ruff |
| :--- | :--- | :--- |
| Línea base (HEAD `ed4b8ec`) | 586 passed, 1 skipped (49,67 s) | limpio |
| Tras los cambios | 604 passed, 1 skipped (59,01 s) | limpio |

Comprobaciones de cierre: `audit_secrets` (sin `POSIBLE SECRETO`), `candado_ssot --check`,
`gen_registro_roles --check`, `gen_indice_docs --check` y `ejecutar_evals --solo-ruteo` **23/23**.

## Revisión agy

**revisión agy: omitida por indicación del encargo** (el encargo lo dice expresamente: «No corras
agy»). No se ejecutó el script ni se falsifica ninguna revisión.

## Hallazgos

No hubo revisión externa (agy omitida). Los hallazgos que aparecieron al ejecutar las pruebas:

| Hallazgo | Veredicto | Acción |
| :--- | :--- | :--- |
| `-f ` del operador de formato de PowerShell rompía el candado que prohíbe `-f ` en el script de push | Real (lo habría cazado `test_sube_solo_origin_semana2_sin_banderas_peligrosas`) | Se sustituyó por concatenación de cadenas |
| `Set-Content -Encoding utf8` escribe BOM en PowerShell 5.1 y el JSON estricto de las pruebas fallaría | Real | El estado se escribe con `[System.IO.File]::WriteAllText` y `UTF8Encoding($false)` (sin BOM) |
| La aserción de columnas de `reporte` (`filas`) no incluía `sesion` | Real (prueba existente) | Ampliada: la columna nueva es parte del contrato del reporte |

## Dependencias nuevas

Ninguna.

## Costo e iteraciones

Corrida directa en el shell del agente, sin despachos reales (solo `--dry-run` y procesos falsos en
las pruebas). Costo estimado del encargo: **≈ US$ 0.06** (por debajo del tope de US$ 0.12);
iteraciones de esta sesión: ~55 (por debajo de ~110).

## Pendientes para Jeremy

- La brecha del shell de 30 s **no tiene ajuste oficial** (issues #13246 y #10549): sigue mitigada,
  no cerrada. Si cline-cli publica una opción de timeout, se puede retirar la guía de esperas baratas.
- `logs/push_semana2.estado.json` y `logs/push_semana2.salida.txt` viven en `logs/` (ignorado por
  git), así que no ensucian el árbol; conviene borrarlos de vez en cuando.
