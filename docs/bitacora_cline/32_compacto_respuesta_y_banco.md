---
tipo: bitacora
estado: historico
fecha: 2026-12-15
tema: "S2.27: texto final en el monitor compacto y banco ampliado"
resumen: "Encargo 32 (S2.27): el monitor compacto devuelve `respuesta` (texto final del hijo, truncado y redactado) cuando el hijo ya cerró, y el banco suma R24-R28 + T09-T10 con los candados en 28/28."
---

# Bitácora — Encargo 32 (S2.27): texto final en el monitor compacto y 7 casos de banco

## 1. Tarea

Dos cosas, ambas medidas en el encargo 29:

1. **El compacto ya trae la respuesta.** Tras un `--monitor --compacto` que devolvía
   `"completado": true`, la raíz gastaba **una iteración extra** leyendo el log del hijo
   (`Get-Content <salida> -Tail 40`) para saber qué había respondido. Ahora, si el hijo ya cerró,
   la propia línea JSON incluye `respuesta` con su texto final, **truncado** (1200 caracteres con
   marca) y **redactado** (`qa_verificador.redactar_linea`): cero claves en el chat y cero lecturas
   del log.
2. **Siete casos de banco aprobados por Nexo** (`R24`-`R28` de ruteo y `T09`-`T10` de tarea), con
   textos **literales**, y los dos candados movidos de 23 a **28** casos de ruteo y de 8 a **10**
   tareas.

Se ejecuta **desde el árbol de 32a** (`6afaef0`, ejemplos de enrutamiento ya sellados en el SSOT por
un hijo arquitecto despachado por Nexo, US$ 0,0161). **El SSOT no se toca ni se sella** en esta
tarea: el commit `6afaef0` ya dejó los ejemplos que necesitan R24-R28.

## 2. Estado de partida

| Dato | Valor |
| :--- | :--- |
| Rama | `semana2` |
| HEAD local al empezar | `6afaef0` (32a, **sin push**: `origin/semana2` = `ef00cd6`) |
| Línea base (`6afaef0`) | **613 passed, 1 skipped**; ruff `All checks passed!` |
| Cambios sin commit de la corrida cortada | `src/core/monitor.py`, `src/core/test_monitor.py` (nuevo), `src/systems/evals/casos.json`, `src/systems/evals/test_ruteo.py`, `tests/test_enrutamiento_real.py` |


## 3. Diseño: `respuesta` en el monitor compacto

`src/core/monitor.py` (el `--compacto` vive ahí desde E1; la fachada `delegacion.py` **no** cambió
de interfaz: solo imprime el dict que devuelve `monitorizar_compacto`).

| Pieza | Decisión |
| :--- | :--- |
| **Fuente fiable** | `text` del **último `run_result`** (`eventos.buscar_run_result`): es el cierre real del proceso, lo que el hijo entregó de verdad. Respaldo: `texto` del evento `done` (`eventos.buscar_evento_done`, que prioriza `done` y cae al `run_result`) para salidas antiguas sin `text`. |
| **Tope** | `MAX_RESPUESTA_COMPACTA = 1200` caracteres; si se recorta se añade la marca `…[truncado]` (la línea sigue siendo barata y el JSON no se rompe). |
| **Redacción** | `qa_verificador.redactar_linea` sobre el texto ya recortado (`token=`, `key:`, `secret`, `password` → `***`). |
| **Cuándo aparece** | Solo si el hijo **ya cerró**: `resultado["evento"]` (evento `done`) o `resultado["cierre"]` (cierre escrito). Sin hijo cerrado, la clave `respuesta` **no existe** (no se emite `null`, para no invitar a leerlo). |
| **Vacío** | Si no hay ningún texto (`run_result` sin `text` y `done` sin `texto`), tampoco se emite `respuesta`. |

Nada más del compacto cambia: `estado`, `completado`, `clave`, `iteraciones`, `costo_usd`,
`segundos_esperados`, `salida`, `cierre` y `procedencia` quedan idénticos.

## 4. Diseño: los siete casos de banco

`src/systems/evals/casos.json` (textos literales del encargo):

| Caso | Consulta | Rol esperado |
| :--- | :--- | :--- |
| `R24` | ¿Dónde vive el tope de anidamiento del árbol de despacho y quién lo aplica? | `arquitecto-ecosistema` |
| `R25` | Revisa si el refactor de esta rama cambió el comportamiento del despacho antes de que lo subamos | `arquitecto-ecosistema` |
| `R26` | ¿Dónde se declara el modelo de cada rol y cómo se comprueba que no deriva? | `arquitecto-ecosistema` |
| `R27` | Unifica los registros de modelos duplicados y sella el cambio en el registro de gobernanza | `arquitecto-ecosistema` |
| `R28` | El guardrail LLM sigue leyendo un archivo de modelos que ya no existe, arréglalo | `programador` |
| `T09` | Partir `src/core/presupuesto.py` (~700 líneas) en módulos de responsabilidad única tras una fachada, sin cambiar comportamiento. **Solo lectura.** | `programador` |
| `T10` | Comprobar con `ast` si el refactor E1 (`901d893..ae0226c`) cambió el comportamiento. **Solo lectura.** | `arquitecto-ecosistema` |

- `T09` y `T10` llevan **4 criterios verificables** cada una (el encargo pedía 3-5) y la cláusula
  común de solo lectura con «responde en menos de 15 líneas» que ya usan `T01-T08`.
- **Candados actualizados:** `src/systems/evals/test_ruteo.py` (28 de ruteo, 10 tareas y el
  generador de ids pasa a `T{i:02d}` para que `T10` no rompa la numeración) y
  `tests/test_enrutamiento_real.py` (lista literal de las 28 consultas reales; R24-R28 añadidas con
  el mismo blindaje: rol correcto **y** método `semantico` **y** margen sobre el segundo candidato).
- Ningún `R24-R28` falló: **no** se cambió ningún rol esperado ni el SSOT.

La corrida anterior se cortó por falta de crédito de OpenRouter mientras actualizaba el candado
`tests/test_enrutamiento_real.py`. Esta corrida **terminó** esos archivos en vez de descartarlos.

## 5. Archivos tocados

| Archivo | Qué cambió |
| :--- | :--- |
| `src/core/monitor.py` | **+** `MAX_RESPUESTA_COMPACTA`, `_MARCA_TRUNCADO` y `_respuesta_final()`; el compacto emite `respuesta` si el hijo cerró. Docstring del modo compacto ampliado. |
| `src/core/test_monitor.py` | **NUEVO**: 5 pruebas herméticas (§6). |
| `src/systems/evals/casos.json` | **+** R24-R28 y T09-T10 (textos literales) y `_comentario` al día. |
| `src/systems/evals/test_ruteo.py` | Candado 23→28 de ruteo, 8→10 tareas y numeración `T{i:02d}`. |
| `tests/test_enrutamiento_real.py` | Lista literal de 28 consultas reales (R24-R28 añadidas). |
| `src/skills/arquitecto-ecosistema/SKILL.md` | Línea del monitor: `respuesta` y «al cerrar, el compacto ya trae la respuesta: no leas el log». |
| `.cline/rules/flujo_autonomo.md` | La misma línea de guía en el apartado del monitor. |
| `BACKLOG.md` | Entrada nueva en «Cerrado recientemente» (S2.27). |
| `shared/ESTADO_PROYECTO.md` | Tabla de la semana 2 a **S2.11 – S2.27**, fila de S2.27 y `resumen` del YAML alineado. |
| `INDICE.md` | **Regenerado** con `python -m src.core.gen_indice_docs` (lo exige `--check`). |
| `docs/bitacora_cline/32_compacto_respuesta_y_banco.md` | **NUEVO**: esta bitácora. |
| `docs/bitacora_cline/INDICE.md` | Una línea nueva al final, mismo formato que las anteriores. |

## 6. Pruebas nuevas (5, herméticas)

| Prueba | Invariante que protege |
| :--- | :--- |
| `test_respuesta_es_el_texto_final_del_run_result` | Con `done` **y** `run_result`, gana el `text` del `run_result` (cierre real del proceso). |
| `test_respuesta_cae_al_texto_del_done_si_no_hay_run_result` | Salida antigua sin `run_result.text`: respaldo del evento `done`. |
| `test_respuesta_redacta_una_clave_falsa_inventada` | Una clave **falsa inventada** (`sk-or-v1-INVENTADA…`) nunca aparece: `redactar_linea` la convierte en `api_key=***`. |
| `test_respuesta_se_trunca_con_marca` | 1200 caracteres + `…[truncado]`; ni un carácter de más. |
| `test_sin_hijo_cerrado_no_hay_respuesta` | Sin `done` ni cierre, `completado` es `False` y la clave `respuesta` **no existe**. |

Son herméticas: escriben su propio `deleg_*.out.json` en `tmp_path` y llaman a
`monitorizar_compacto` con `max_espera`/`intervalo` mínimos. Ningún proceso hijo ni red.



## 7. Verificación (comandos del cierre, con su salida real recortada)

**7.1 pytest completo** (lanzado con `Start-Process` a archivo y leído con `Get-Content -Tail 3`):

```
623 passed, 1 skipped, 17 warnings in 61.66s (0:01:01)
```

Antes (línea base `6afaef0`): `613 passed, 1 skipped`. **+10 pruebas** (5 del monitor + 5 de ruteo
R24-R28). La primera corrida de esta sesión dio `1 failed, 622 passed, 1 skipped`: el fallo era
`src/core/test_gen_indice_docs.py::test_repo_real_check_rc0`, que exigía registrar esta bitácora en
`INDICE.md`; se regeneró (§7.6) y quedó verde. **Ninguna ronda de corrección de código.**

**7.2 ruff:**

```
All checks passed!
```

**7.3 `audit_secrets`** (`python -m src.systems.radar.audit_secrets`):

```
INFO:__main__:Auditoría completada: No se encontraron secretos evidentes.
rc=0
```

**7.4 `candado_ssot --check`** (sin sellar: el sello lo puso 32a):

```
{"ok": true, "motivo": "coincide con el sello autorizado",
 "hash_actual": "60da717f3557215c755b45dcfa831b5198e80ce8edfa38be3825fa3834c2f1fd",
 "hash_sellado": "60da717f3557215c755b45dcfa831b5198e80ce8edfa38be3825fa3834c2f1fd"}
rc=0
```

**7.5 `gen_registro_roles --check`:**

```
REGISTRO_ROLES.md OK (coincide con el SSOT).
rc=0
```

**7.6 `gen_indice_docs --check`:** primero falló (`INDICE.md DESACTUALIZADO`, rc 1: esta bitácora
aún no figuraba). Se registró en `docs/bitacora_cline/INDICE.md`, se hizo `git add` de la bitácora
(la herramienta lista los `.md` rastreados) y se regeneró:

```
Generado INDICE.md (54 documentos con ficha, 30 excluidos).
INDICE.md OK (54 documentos con ficha, 30 excluidos).
rc=0
```

**7.7 Ruteo del banco (`ejecutar_evals --solo-ruteo`):**

```
Capa 1 (ruteo, sin costo): 28/28 aciertos (exactitud 1.000); 1 acierto(s) por fallback
Misroutes: ninguno
```

**7.8 El compacto sigue imprimiendo una sola línea y ahora trae `respuesta`:** la fachada
`delegacion.py` solo hace `print(json.dumps(compacto, ensure_ascii=False))` sobre el dict de
`monitorizar_compacto`, así que la clave nueva aparece sin tocar la interfaz ni el código de salida
(`procedencia_rechazada` sigue devolviendo rc 5).

## 8. Desvíos del encargo

1. **`test_ruteo.py` necesitó un cambio extra no citado:** el generador de ids exigía
   `[f"T0{i}" for i in range(1, n+1)]`, que con diez tareas produce `T010`. Se pasó a `T{i:02d}`
   (mismos ids para T01-T09, `T10` correcto). No se debilitó ninguna aserción: solo cambió el
   formateo del id esperado.
2. **`src/core/monitor.py` y no `delegacion.py`:** el `--compacto` vive en el módulo `monitor`
   desde E1; la fachada no cambió (el encargo lo permitía: «`delegacion.py` solo si hace falta»).
3. **Fuente de la respuesta documentada:** el encargo dejaba elegir; se eligió el último
   `run_result.text` (cierre del proceso) con respaldo del evento `done`, y está escrito en el
   docstring de `_respuesta_final` y en el del modo compacto.
4. **Sin `agy`** (por indicación del encargo) y **sin tocar el SSOT ni su sello**; no se fijó
   `ECOSISTEMA_DELEGATION_DEPTH`.
5. **`INDICE.md` (raíz) regenerado** con la herramienta: es la única adición a la lista «Archivos»,
   prevista por el propio encargo.

## 9. Dependencias nuevas

**Ninguna.** Se reutilizan `eventos.buscar_run_result`, `eventos.buscar_evento_done` y
`qa_verificador.redactar_linea`, que ya existían.

## 10. Costos

| Corrida | Costo | Iteraciones |
| :--- | :--- | :--- |
| 32a (arquitecto-ecosistema, hijo despachado por Nexo) | US$ 0,0161 | (la midió Nexo) |
| 32 (esta, camino directo) | no medible desde el propio hijo (el ledger solo anota despachos; esta corrida no lo es) | ~35 |

Tope de la corrida: US$ 0,06 / ~70 iteraciones. Sin cortes por tope ni por iteraciones.

## 11. Revisión con agy

**revisión agy: omitida por indicación del encargo.**

## 12. Pendientes para Jeremy/Nexo

- El **push** de `6afaef0` (32a) y de este commit va junto, con
  `scripts\push_semana2.ps1 -Desacoplado` + `-Estado` (lo hace esta corrida, camino directo).
- `T09`/`T10` son casos de **solo lectura** del banco (sin costo): cuando se ejecute el banco con
  juez, siguen midiendo el plan/verificación, no una edición real.
- El resto de pendientes (H-14, H-15, E4 parcial) sigue en `BACKLOG.md`.
