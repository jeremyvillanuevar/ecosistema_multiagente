---
tipo: bitacora
estado: historico
fecha: 2026-12-15
tema: "E2: el SSOT es el unico registro de modelos"
resumen: "S2.26 (encargos 31b y 31c): fuera _prioridades y config_modelos.json; el guardrail deriva los tiers del SSOT (_tiers) y la paridad de allowlist/precios queda como candado."
---

# Bitácora — Encargo 31 (S2.26): Bloque E2 — un solo registro de modelos

## 1. Tarea

**E2 del Bloque E** (auditoría integral del 14-dic, §6 **H-13** y §7). El hallazgo: había **cuatro
registros de modelos** (`config_roles_modelos.json`, `config_modelos.json`,
`config_guardrails_llm.json` y `src/systems/radar/config_radar.json`), con `_prioridades` muerto y
`prioridad` decorativa. La regla que se implanta en E2 es una sola:

> **El SSOT (`src/core/config_roles_modelos.json`) es el ÚNICO registro canónico de modelos.**

De ahí se **deriva** o se **comprueba por paridad** todo lo demás:

- los **tiers de compatibilidad** de `RouterLLM.call(tier=...)` viven en el bloque `_tiers` del SSOT
  y el guardrail los **deriva** (`roles_repo.catalogo_tiers`);
- la **allowlist** (`config_guardrails_llm.json`) se comprueba **por paridad** contra el SSOT;
- el **radar** (`src/systems/radar/config_radar.json`) se comprueba **por paridad**: su modelo debe
  estar en la allowlist y sus precios deben existir y ser positivos;
- `config_modelos.json` **desaparece**.

E2 va en **dos despachos**: la mitad SSOT (31b, rol `arquitecto-ecosistema`, sellada) y esta mitad de
**código y documentación** (31c, rol `programador`). **No se cambia ni un valor del SSOT ni ningún
modelo efectivo.**

## 2. Estado de partida (los dos despachos)

| Despacho | Rol | Qué dejó hecho | Evidencia |
| :--- | :--- | :--- | :--- |
| **31b** (S2.26, SSOT) | `arquitecto-ecosistema` | `_prioridades` eliminado; bloque canónico `_tiers` (low/mid/max) con **los mismos valores**; `_tiers_comentario` y `_comentario` documentan que `prioridad` es una **etiqueta declarativa** que **no selecciona** el modelo. SSOT **sellado**. | commit `3b2e30b`; `candado_ssot --check` → `ok: true`, hash `671d872eaaa3a0ac00e83e261a2fa2dbd8c1a09c28ad3fc2d8a306d5d981db18` |
| **31c** (S2.26, código) | `programador` (este) | `catalogo_tiers()` en `roles_repo`, `CONFIG_MODELOS` derivado, `config_modelos.json` borrado, 5 pruebas de paridad nuevas y documentación alineada. | este documento |

El SSOT **no se tocó** en 31c: el sello de 31b sigue válido y `--check` da rc 0 (§7.4).

## 3. Archivos tocados

| Archivo | Qué cambió |
| :--- | :--- |
| `src/core/roles_repo.py` | **+** `catalogo_tiers()` (función pública, docstring de 8 líneas). Nada más: ni firmas, ni docstrings existentes, ni `resolver_modelo_rol`. |
| `src/core/guardrails_llm.py` | Se borran las cuatro líneas que abrían `config_modelos.json`; `CONFIG_MODELOS = catalogo_tiers()` (artefacto derivado) y el import `from src.core.roles_repo import catalogo_tiers`. `MODELOS`, `MODELOS_PERMITIDOS`, `TIMEOUT_MINIMO`, `exigir_modelo_permitido`, `RouterLLM`, `_resultado`, `llamar_bionic_seguro` y las URLs **sin cambios**. `json` y `Path` siguen usándose (allowlist). |
| `src/core/config_modelos.json` | **BORRADO** (`git rm`). El catálogo duplicado ya no existe. |
| `src/core/test_paridad_roles_modelos.py` | **+5 pruebas nuevas** al final (el resto del archivo no se toca). |
| `tests/test_arquitectura_router.py` | **No se tocó**: sigue importando `CONFIG_MODELOS` y comprobando `"low"`, y pasa porque el nombre sobrevive como artefacto derivado. |
| `shared/GLOSARIO_MULTIAGENTE.md` | Entrada «Version skew»: el ejemplo pasa a ser el `SKILL.md` de un rol frente al SSOT, y se añade que `_tiers`, allowlist y precios se comprueban por paridad. |
| `src/core/docs/EVALUACION_SISTEMA_Y_MULTIPLEXER.md` | **Nota de supersesión** bajo el hallazgo H2 (§2.4). Cuerpo histórico intacto. |
| `src/core/docs/DICTAMEN_ENRUTAMIENTO_session_1796589024471_3iomt.md` | **Nota única de supersesión** al principio del documento (`_prioridades` ya no existe). Texto original intacto. |
| `src/core/docs/ARQUITECTURA_GOBERNANZA_MODELOS.md` | Una fila nueva en la tabla de §3 y una línea en §4: el SSOT es el único registro canónico y `roles_repo.catalogo_tiers` es el punto de derivación. |
| `BACKLOG.md` | Fila **E · estructura** → **cerrado** (E1–E4); fila **E2** fuera de «Pendientes abiertos» y entrada nueva en «Cerrado recientemente». |
| `shared/ESTADO_PROYECTO.md` | Tabla de la semana 2 renombrada a **S2.11 – S2.26** con la fila de S2.26; fila **E** de los bloques → **cerrado**; `resumen` del YAML y la frase de pendientes alineados. `S2.11` y `S2.17` se conservan. |
| `docs/bitacora_cline/31_bloque_e2_registro_modelos.md` | **NUEVO**: esta bitácora. |
| `docs/bitacora_cline/INDICE.md` | Una línea nueva al final, mismo formato que las anteriores. |
| `INDICE.md` (raíz) | **Regenerado** con `python -m src.core.gen_indice_docs` (lo exigía `--check`): +1 línea y el contador actualizado. |

## 4. Diseño

**Por qué los tiers viven en el SSOT y no se derivan de la etiqueta `prioridad`.** `prioridad`
(max/mid/low) es una **etiqueta declarativa** que espeja la línea `- **Prioridad:**` de cada
`SKILL.md`, se imprime en logs y en el ledger y se verifica por paridad; **no selecciona** el modelo
(el modelo efectivo de un rol es siempre su campo `model`). Los tres tiers apuntan hoy al **mismo**
modelo por decisión vigente, así que derivar el tier de la etiqueta del rol sería un salto semántico
que hoy no está decidido: el catálogo de tiers es un **contrato de compatibilidad** de
`RouterLLM.call(tier=...)`, no la prioridad de un rol. Por eso vive en el SSOT como bloque propio
(`_tiers`) y no se calcula.

**Por qué `CONFIG_MODELOS` sigue existiendo.** Es un **artefacto derivado**: nombre, forma y
semántica intactos (`{tier: {provider, model}}`), pero su valor sale de `catalogo_tiers()`. Se
conserva por dos razones: (a) no romper la API pública del guardrail ni
`tests/test_arquitectura_router.py`, que importa `CONFIG_MODELOS` y comprueba que `"low"` está;
(b) dejar un único punto de derivación (`roles_repo.catalogo_tiers`) en vez de repartir lecturas del
SSOT por el módulo.

**Qué se deriva y qué se comprueba por paridad.**

| Relación | Mecanismo | Dónde |
| :--- | :--- | :--- |
| SSOT (`_tiers`) → guardrail | **Derivación** en import | `guardrails_llm.CONFIG_MODELOS = catalogo_tiers()` |
| SSOT (roles y `_tiers`) → allowlist | **Paridad** (todo modelo declarado debe estar en la allowlist, con el mismo provider) | `test_todo_modelo_del_ssot_y_de_los_tiers_esta_en_la_allowlist` |
| Radar → allowlist + precios | **Paridad** (modelo en la allowlist; `input`/`output`/`cache` > 0) | `test_modelo_del_radar_esta_en_la_allowlist_y_tiene_precio` |
| SSOT → valores efectivos | **Candado de valores fijados a mano** | `test_los_tiers_no_cambiaron_y_el_guardrail_deriva_del_ssot` y `test_el_mapa_de_modelos_por_rol_no_cambio` |

**Fail-closed intacto.** Si el SSOT no declarase `_tiers`, `catalogo_tiers()` devuelve `{}` y
`RouterLLM.call(tier=...)` lanza `ValueError("Tier ... no configurado.")` **antes de cualquier red**;
nunca se cae a un modelo por defecto.

## 5. Pruebas de paridad nuevas

| Prueba | Invariante que protege |
| :--- | :--- |
| `test_todo_modelo_del_ssot_y_de_los_tiers_esta_en_la_allowlist` | Ningún modelo del SSOT (8 roles + 3 tiers) queda fuera de la allowlist ni con un provider distinto: el guardrail lo bloquearía fail-closed en runtime. |
| `test_modelo_del_radar_esta_en_la_allowlist_y_tiene_precio` | El modelo del radar es invocable y sus tres precios (`input`, `output`, `cache`) existen y son positivos (sin *cost drift* silencioso). |
| `test_los_tiers_no_cambiaron_y_el_guardrail_deriva_del_ssot` | Los tres tiers siguen siendo `openrouter` / `deepseek/deepseek-v4.1-flash` **y** `CONFIG_MODELOS` es exactamente `_tiers` (el guardrail deriva, no declara). |
| `test_el_mapa_de_modelos_por_rol_no_cambio` | Los 8 roles conservan exactamente su `(provider, model)` de hoy: **ningún modelo efectivo cambió** en S2.26. |
| `test_el_registro_duplicado_ya_no_existe` | `config_modelos.json` no vuelve, ningún `.py` de `src/` ni de `tests/` lo referencia y el bloque muerto `_prioridades` no reaparece en el SSOT. |

Los nombres muertos se escriben **armados por partes** (`"config_" + "modelos.json"`,
`"_priori" + "dades"`), igual que en `src/core/test_docs_vigentes.py`, para que la propia prueba no se
autodetecte como infractora.

## 6. Pruebas antes y después, y ruff

| Momento | pytest | ruff |
| :--- | :--- | :--- |
| Línea base (medida hoy, `d94b117`+`3b2e30b`, sin mis cambios) | **608 passed, 1 skipped** en 59,21 s | `All checks passed!` |
| Después (con E2 completo) | **613 passed, 1 skipped** en 59,38 s | `All checks passed!` |

**+5 pruebas nuevas** (608 → 613), una por invariante de §5. La corrida intermedia dio
`1 failed, 612 passed, 1 skipped`: el fallo era `src/core/test_gen_indice_docs.py::test_repo_real_check_rc0`,
que exigía registrar esta bitácora en `INDICE.md`; se regeneró con `gen_indice_docs` y quedó verde
(§7.6). No hizo falta ninguna ronda de corrección de código.


## 7. Verificación (los 10 comandos del encargo, con su salida real recortada)

**7.1 pytest completo** (lanzado con `Start-Process` a archivo + `Get-Content -Tail 2`):

```
613 passed, 1 skipped, 17 warnings in 59.38s
```

Antes: `608 passed, 1 skipped, 17 warnings in 59.21s`. **+5 pruebas.**

**7.2 ruff:**

```
All checks passed!
```

**7.3 `audit_secrets`:**

```
INFO:__main__:Auditoría completada: No se encontraron secretos evidentes.
rc=0
```

**7.4 `candado_ssot --check`** (sin sellar; el sello lo puso 31b):

```
{"ok": true, "motivo": "coincide con el sello autorizado",
 "hash_actual": "671d872eaaa3a0ac00e83e261a2fa2dbd8c1a09c28ad3fc2d8a306d5d981db18",
 "hash_sellado": "671d872eaaa3a0ac00e83e261a2fa2dbd8c1a09c28ad3fc2d8a306d5d981db18",
 "procedencia": {"rol": "arquitecto-ecosistema", "ts": "2026-12-15T06:23:32.895438+00:00", ...}}
rc=0
```

**7.5 `gen_registro_roles --check`:**

```
REGISTRO_ROLES.md OK (coincide con el SSOT).
rc=0
```

**7.6 `gen_indice_docs --check`:** primero falló (`INDICE.md DESACTUALIZADO`, rc 1: la bitácora 31
aún no figuraba). Se regeneró con `python -m src.core.gen_indice_docs` **después** del `git add` de
esta bitácora (la herramienta lista los `.md` rastreados por git) y quedó:

```
Generado INDICE.md (53 documentos con ficha, 30 excluidos).
INDICE.md OK (53 documentos con ficha, 30 excluidos).
rc=0
```

**7.7 Ruteo del banco (`ejecutar_evals --solo-ruteo`):**

```
Capa 1 (ruteo, sin costo): 23/23 aciertos (exactitud 1.000); 1 acierto(s) por fallback
Misroutes: ninguno
```


**7.8 El guardrail funciona sin el archivo borrado:**

```
{'low': {'provider': 'openrouter', 'model': 'deepseek/deepseek-v4.1-flash'},
 'mid': {'provider': 'openrouter', 'model': 'deepseek/deepseek-v4.1-flash'},
 'max': {'provider': 'openrouter', 'model': 'deepseek/deepseek-v4.1-flash'}}
['@preset/ejecutor-cohere-fp8', 'anthropic/claude-haiku-5.5', 'anthropic/claude-sonnet-5.5',
 'deepseek-flash', 'deepseek/deepseek-v4.1-flash', 'gemma-4-e2b', 'google/gemini-3.5-flash-lite',
 'openai/gpt-4o-mini', 'qwen2.5-coder-7b-instruct']
```

Y un tier inexistente falla **antes de la red**:

```
ValueError OK: Tier nope no configurado.
```

**7.9 `delegacion --agent programador --task "x" --dry-run`** → rc 0 y el JSON de siempre:

```
{"agent_id": "programador", "provider": "openrouter", "model": "@preset/ejecutor-cohere-fp8",
 "prioridad": "mid", "profundidad": 1, "dry_run": true, "tope_usd": 0.12, "flujo": null,
 "max_iteraciones": 120, "tope_flujo_usd": 0.2, "comando": [...], "nombre_operativo": "programador"}
```

**7.10 `git diff --cached --name-status`** (solo la lista «Archivos», con `config_modelos.json` como `D`):

```
M  BACKLOG.md
M  INDICE.md
A  docs/bitacora_cline/31_bloque_e2_registro_modelos.md
M  docs/bitacora_cline/INDICE.md
M  shared/ESTADO_PROYECTO.md
M  shared/GLOSARIO_MULTIAGENTE.md
D  src/core/config_modelos.json
M  src/core/docs/ARQUITECTURA_GOBERNANZA_MODELOS.md
M  src/core/docs/DICTAMEN_ENRUTAMIENTO_session_1796589024471_3iomt.md
M  src/core/docs/EVALUACION_SISTEMA_Y_MULTIPLEXER.md
M  src/core/guardrails_llm.py
M  src/core/roles_repo.py
M  src/core/test_paridad_roles_modelos.py
```

`tests/test_arquitectura_router.py` **no** aparece: no hizo falta tocarlo (sigue importando
`CONFIG_MODELOS` y comprobando `"low"`, y pasa).

## 8. Desvíos del encargo

1. **`cargar_registro()` no existe en el repo.** El encargo cita `cargar_registro()["roles"]` y
   `cargar_registro()["_tiers"]`; el lector canónico del SSOT es `roles_repo.cargar_config_roles()`,
   así que las pruebas nuevas lo usan a través de un helper local `_registro()` (misma lectura, mismo
   archivo). No se inventó ningún nombre público nuevo.
2. **`test_el_registro_duplicado_ya_no_existe` ignora comentarios y docstrings.** El encargo pide a
   la vez (a) que el comentario del guardrail y el docstring de `catalogo_tiers` digan que
   `config_modelos.json` se eliminó y (b) que ningún `.py` de `src/`/`tests/` mencione el nombre
   muerto. Para que ambas cosas convivan, la prueba analiza el `.py` con `ast` y **descarta
   comentarios y docstrings** antes de buscar el nombre: lo que no puede volver es una referencia
   **ejecutable** al archivo muerto (la documentación de la eliminación sí se conserva). La aserción
   del archivo ausente y la de `_prioridades` en el SSOT quedan tal cual.
3. **La prueba 3 se partió en dos** (`test_los_tiers_no_cambiaron_y_el_guardrail_deriva_del_ssot` y
   `test_el_mapa_de_modelos_por_rol_no_cambio`), como el propio encargo permite, para mejor
   diagnóstico: son **5** pruebas nuevas en vez de 4 y ninguna aserción se redujo.
4. **`shared/ESTADO_PROYECTO.md`, frase de pendientes:** decía «El detalle de los pendientes (E2, el
   resto de E4, H-14 y H-15)…»; al cerrar E2 se quitó `E2` de esa frase para no dejar una referencia
   falsa. Es el único texto que se tocó fuera de lo pedido literalmente en ese archivo.
5. **`INDICE.md` (raíz) tuvo que regenerarse** (§7.6) y entra en el commit: es la única adición a la
   lista «Archivos», prevista por el propio encargo en el punto 6 de la verificación.
6. **No se corrieron `git push`, `candado_ssot --sellar` ni la revisión con agy** (por indicación del
   encargo). No se abrió `.env` ni la carpeta de genealogía.

## 9. Dependencias nuevas

**Ninguna.** `roles_repo` ya existía y el guardrail solo cambia de dónde lee: no se agregó ningún
paquete ni ninguna variable de entorno.

## 10. Costos

| Despacho | Costo | Iteraciones | Notas |
| :--- | :--- | :--- | :--- |
| 31b (arquitecto-ecosistema, hijo) | US$ 0,004855 | 22 | procedencia MATCH |
| 31c (programador, este) | US$ 0,023330 | 64 | procedencia MATCH (medido por el monitor de la sesión raíz) |
| Sesión raíz (arquitecto-ecosistema) | (la completa el arquitecto) | — | — |

## 11. Revisión con agy

**revisión agy: omitida por indicación del encargo.**

## 12. Pendientes para Jeremy/Nexo

- El **resto de E4 (H-16)** sigue abierto (convención única de tests y `qa_verificador` sin rutas).
- `H-14` (nombres que mienten: `llamar_bionic_seguro` invoca OpenRouter/DeepSeek) y `H-15`
  (documentos superados) siguen abiertos en `BACKLOG.md`.
- La allowlist (`config_guardrails_llm.json`) sigue siendo un archivo aparte **por diseño**
  (fail-closed): no se deriva del SSOT, se comprueba **por paridad**. Derivarla sería una decisión de
  arquitectura nueva.
- El **push** lo hace la sesión raíz con `scripts\push_semana2.ps1`.

## 13. Revisión del arquitecto, costos reales y propuestas de banco (la completa el arquitecto)

**Revisión** (`arquitecto-ecosistema`, sesión raíz, encargo 31). Leí el diff completo de los dos
commits y **re-corrí** la batería de verificación.

- **Alcance respetado.** `git show --stat` de `3b2e30b` = solo `config_roles_modelos.json` + sello.
  De `1108ad8` = los 12 archivos de la lista «Archivos» + `INDICE.md` regenerado. Ni un archivo de
  más; `tests/test_arquitectura_router.py` no hizo falta tocarlo (la API `CONFIG_MODELOS` se conservó).
- **SSOT.** `_prioridades` eliminado; `_tiers` con los tres valores idénticos (`openrouter` /
  `deepseek/deepseek-v4.1-flash`); ningún `provider`/`model`/`prioridad` de rol cambió (lo fija
  `test_el_mapa_de_modelos_por_rol_no_cambio`). Sello nuevo `671d872eaaa3…`, `--check` rc 0.
- **Código.** `catalogo_tiers()` en `roles_repo` (fail-closed: `{}` ⇒ `ValueError` del guardrail) y
  `CONFIG_MODELOS` como artefacto derivado; `config_modelos.json` borrado. `RouterLLM`,
  `exigir_modelo_permitido` y `llamar_bionic_seguro` intactos ⇒ **ningún modelo efectivo cambió**.
- **Paridad.** Cinco pruebas nuevas: allowlist con provider coincidente, radar con precio, tiers
  fijados a mano, mapa rol→modelo fijado a mano y nombre muerto que no puede volver.
- **Ajuste aceptado.** La prueba del nombre muerto descarta comentarios y docstrings con `ast`; sin
  eso, la propia documentación de la eliminación la haría fallar. La aserción no se debilita (sigue
  prohibiendo la referencia **ejecutable**) ⇒ aprobado.
- **Verificación re-corrida por el arquitecto:** pytest `613 passed, 1 skipped`, ruff
  `All checks passed!`, `audit_secrets` rc 0, `candado_ssot --check` rc 0, `gen_registro_roles
  --check` rc 0, `gen_indice_docs --check` rc 0 (53 documentos con ficha), ruteo **23/23**.

**Costos reales del flujo `bloque-e2`**

| Despacho | Costo | Iteraciones | Procedencia |
| :--- | :--- | :--- | :--- |
| 31b (arquitecto-ecosistema, hijo) | US$ 0,004855 | 22 | MATCH |
| 31c (programador, hijo) | US$ 0,023330 | 64 | MATCH |
| **Flujo `bloque-e2` acumulado** | **US$ 0,028185** de US$ 0,18 (16 %) | — | — |

La sesión raíz no se factura como despacho (el ledger solo anota hijos); su gasto aparece en
`presupuesto reporte` → «Por sesión: raíz». Tope por rol del arquitecto (0,08) y del programador
(0,10) muy holgados: **ni un corte por tope ni por iteraciones**.

**Desvíos del encargo**

1. El encargo 31b decía «9 roles»; el SSOT tiene **8** (dato obsoleto del texto, verificado por el
   hijo y por el arquitecto). Sin efecto: no se tocó ningún rol.
2. La prueba 3 se partió en dos (previsto por el encargo) ⇒ **5** pruebas nuevas en vez de 4.
3. `INDICE.md` (raíz) se regeneró con la herramienta (previsto en el punto 6 de la verificación).
4. Sin `agy` (por indicación del encargo) y sin `push` en los hijos (lo hizo la sesión raíz).

**Propuestas de casos de banco (pendientes de aprobación de Jeremy/Nexo; NO agregadas)**

- **R24** · «¿dónde se declara el modelo de cada rol y cómo se comprueba que no deriva?» →
  esperado `arquitecto-ecosistema` (gobernanza de modelos y paridad).
- **R25** · «unifica los registros de modelos duplicados y sella el cambio en el registro de
  gobernanza» → esperado `arquitecto-ecosistema` (toca el SSOT sellado).
- **R26** · «el guardrail LLM sigue leyendo un archivo de modelos que ya no existe, arréglalo» →
  esperado `programador` (código, no gobernanza).

