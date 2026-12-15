---
tipo: bitacora
estado: vigente
fecha: 2026-12-15
tema: C3 finops de agentes y purga de despachos sin cierre
resumen: El cierre espeja el costo real del despacho en finops_log (sistema agentes, idempotente, fail-soft) sin doble conteo, y la retencion purga grupos sin cierre viejos y sin proceso vivo.
---

# Encargo 34b (S2.29) — C3: costos de agentes en `finops_log` y purga segura de despachos sin cierre

Fuente del alcance: `docs/auditorias/2026-12-14_auditoria_integral.md` §7 Bloque C (C3) y
H-6/H-12. Dos cosas: **(A)** que el cierre de un despacho escriba también en `finops_log`, y
**(B)** que la retención pueda purgar grupos `deleg_<tag>.*` **sin** `.cierre.json` cuando ya son
basura, sin tocar despachos en curso.

Rama `semana2`, HEAD de partida `93fd721` (cierre del encargo 33). Commit local, **sin push**.
**Revisión agy: omitida por indicación del encargo.**

## A · C3 — el cierre escribe en `finops_log` (`sistema='agentes'`)

**Problema (H-6):** había dos contabilidades que no se hablaban. El ledger de agentes
(`delegacion_idempotencia.jsonl`) sabía cuánto costó cada despacho; `finops_log` solo recibía lo
del radar y del grafo genealógico. El reporte FinOps sumaba el ledger y, a la vez, no veía el costo
de los agentes en la base que consulta el resto del sistema.

**Diseño final**

| Pieza | Qué hace |
| :--- | :--- |
| `src/core/finops_agentes.py` (nuevo) | Responsabilidad única: escribir la fila. `ruta_db_finops()` lee `ECOSISTEMA_DB_FINOPS` en **cada** llamada (igual que `grafo_genealogia.ruta_db_finops()`), así `monkeypatch.setenv` funciona. `registrar_costo_despacho(...)` no escribe sin costo real (`None`, no numérico o `<= 0`), no crea la base si no existe, y devuelve el dict de lo escrito o `None`. |
| `finops_claves` | Tabla candado (`clave TEXT PRIMARY KEY, sistema, registrado_lima`) añadida a `init_db.crear_tablas`. `INSERT OR IGNORE`; si `rowcount == 0`, esa `clave` ya estaba registrada y no se inserta la fila de `finops_log` (**idempotencia: una fila por despacho**). Sin `ALTER TABLE` sobre `finops_log`: no hay migración. |
| `init_db.crear_tablas(conexion)` | Único lugar con DDL (público y silencioso). `init_db(ruta)` abre, llama a `crear_tablas` y sigue imprimiendo `Base de datos lista en: <ruta>` (firma y comportamiento intactos). `finops_agentes._asegurar_esquema` delega aquí: cero DDL duplicado. |
| Transacción | `with conexion:`: la `clave` y la fila se confirman juntas o se hace rollback (un fallo a mitad **no quema la clave**). |
| `timestamp_lima` | ISO-8601 con offset fijo `-05:00` y `timespec="seconds"`, inyectable con `ahora` (epoch o `datetime`) para que la prueba sea determinista. |
| Fail-soft | Se capturan **solo** `sqlite3.Error` y `OSError` → `logger.warning` y `None`; el cierre sigue. **Prohibido** `except Exception`: `conftest.BaseDatosRealTocada` es un `RuntimeError` y **debe propagarse**. |
| `cierre.py` | Helper `_registrar_en_finops(cierre, metricas)` llamado en los **tres** caminos de cierre (tope, iteraciones, normal) justo **antes** de escribir el `.cierre.json`. `clave=cierre["clave"]`, `agente=cierre["agent_id"]`, `modelo=modelo_cline or modelo_declarado`, tokens de `inputTokens`/`outputTokens` y costo `costo_usd` (tope/iteraciones) o `totalCost` (normal). **No** se añadió ningún campo al dict `cierre` ni se cambió el orden de escritura. |
| No doble conteo (`presupuesto.py`) | `_filas_finops` descarta las filas con `sistema.strip().lower() == "agentes"`, las cuenta en `estado["filas_agentes_excluidas"]` y `formatear_reporte` añade la nota `filas de finops_log con sistema='agentes' ya contadas en el ledger de agentes: N (no se suman)`. **El total no cambia por tener el espejo** (invariante fijada en el docstring y en la prueba). |

**Pruebas que lo fijan**

- `src/core/test_finops_agentes.py` (nuevo, 11 casos con `parametrize`): fila correcta
  (`sistema='agentes'`, agente, modelo, tokens y costo reales, `timestamp_lima` con `-05:00`);
  `ahora` por epoch y por defecto; idempotencia por `clave` (misma clave 1 fila, dos claves 2);
  sin costo válido no se escribe **nada** ni se crea el archivo (`None`, `0`, `-0.5`, texto,
  `True`); base inexistente → `None`, sin crear el archivo ni el directorio; y la **prueba
  específica del encargo**: con `ECOSISTEMA_DB_FINOPS` borrado y `DB_PATH` apuntado a
  `shared/db/ecosistema.db`, `pytest.raises(conftest.BaseDatosRealTocada)` — la guardia no queda
  silenciada por el fail-soft y la prueba **no** abre la base real.
- `src/core/test_delegacion.py::test_c3_el_cierre_espeja_el_costo_en_finops_log`: cierre normal
  con `totalCost` de la fixture real → **una** fila; cerrar otra vez (cacheado) no escribe; y
  borrando el `.cierre.json` para forzar el recálculo, el candado por `clave` mantiene **una**
  fila.
- `src/core/test_presupuesto.py::test_reporte_no_cuenta_dos_veces_las_filas_de_agentes`: ledger de
  0,02 + base con `agentes` 0,02 y `radar` 0,50 → `general` = **0,52** (no 0,54), `por_fuente` =
  `{"agentes": 0.02, "finops_log": 0.5}`, `db["filas_agentes_excluidas"] == 1`; la misma prueba
  **sin** la fila de agentes da el mismo total.

## B · Purga segura de despachos sin cierre (H-12)

**Regla nueva (conservadora):** un grupo `deleg_<tag>.*` **sin** `.cierre.json` se purga solo si
**(1)** NO tiene proceso vivo y **(2)** su antigüedad (`ahora - max(mtime)`, la misma convención
del resto) supera `dias_retencion_sin_cierre` días. El `pid` sale del `deleg_<tag>.meta.json`; **sin
meta ⇒ sin pid** (los grupos del 6-dic, anteriores al meta, ya son purgables). Un meta ilegible ⇒
**conservar** (fail-closed). Con proceso vivo ⇒ `conservar` con motivo `despacho en curso (pid N
vivo)`.

La invariante que se protege es «**nunca un despacho en curso**», no «nunca un grupo sin cierre»:
eso es exactamente lo que dejaba basura permanente en `logs/`.

- **Config:** `src/core/config_retencion_logs.json` → `"dias_retencion_sin_cierre": 7` y el
  `_comentario` ampliado con la regla nueva y la condición de «sin proceso vivo».
- **Parámetros:** `_parametros` expone `dias_sin_cierre` (default `7.0`, mismo patrón `_numero`).
- **Función nueva:** `_plan_grupos_sin_cierre(grupos, ahora, params, pid_vivo)` + helper
  `_pid_de_meta`. `_plan_grupos_deleg` deja de emitir su acción «en curso o sin cierre» y **salta**
  esos grupos: un archivo, una sola acción.
- **`planificar(directorio, ahora, config, solo_sin_cierre=False, pid_vivo=None)`** (parámetros
  nuevos al final: no rompe llamadas existentes). El `pid_vivo` por defecto es
  `presupuesto.pid_vivo` (importado dentro de la función, para que el módulo siga sin dependencias
  al importarse). `resumen` gana `purgables_sin_cierre` y conserva `grupos_sin_cierre`.
- **`solo_sin_cierre=True`:** solo la regla nueva puede marcar `purgar`; todo lo demás (grupos
  cerrados, backups `.log.N`, archivos fuera de la allowlist) se emite como `conservar` con motivo
  `modo --solo-sin-cierre: fuera de esta regla`, así `--aplicar --solo-sin-cierre` no activa el
  resto de la política.
- **CLI:** bandera `--solo-sin-cierre` (`store_true`, ayuda en español) que se pasa a `planificar`;
  `formatear_plan` y `_plan_json` muestran el modo y el resumen nuevo. El modo seco sigue siendo el
  defecto: `--aplicar` es el único opt-in que borra. `_inventariar` y `_motivo_no_borrable` **no** se
  tocaron (siguen vetando `.jsonl`, `evals/`, symlinks y todo lo que esté fuera de la allowlist).

### Plan en seco real de `logs/` (15-dic-2026)

Comando ejecutado (solo lectura; **no** se borró nada):

```
& .venv\Scripts\python.exe -m src.core.retencion_logs --solo-sin-cierre
```

Salida:

```
Retencion de logs (H-12) - C:\Proyectos\Ecosistema_Multiagente\logs
Parametros: 7 dias | max 25 grupos | max 10.0 MB | 4 backups .log.N
Archivos: 190 | purgables: 16 (8.99 MB) | conservados: 174 (64.65 MB)
Modo: solo-sin-cierre | grupos de despacho sin cierre: 11 | purgables por la regla de sin cierre: 16
Grupos sin cierre: se purgan solo si superan 7 dias SIN proceso vivo (un despacho en curso no se toca)

Se purgarian:
  deleg_02a053b9771a.err.txt  (0.00 MB)  <- grupo sin cierre con 8.7 dias de antiguedad (> 7 dias) y sin proceso vivo
  deleg_02a053b9771a.out.json  (2.27 MB)  <- grupo sin cierre con 8.7 dias de antiguedad (> 7 dias) y sin proceso vivo
  deleg_1e330ead7a15.err.txt  (0.00 MB)  <- grupo sin cierre con 8.7 dias de antiguedad (> 7 dias) y sin proceso vivo
  deleg_1e330ead7a15.out.json  (0.48 MB)  <- grupo sin cierre con 8.7 dias de antiguedad (> 7 dias) y sin proceso vivo
  deleg_38f586ccf56d.err.txt  (0.00 MB)  <- grupo sin cierre con 8.7 dias de antiguedad (> 7 dias) y sin proceso vivo
  deleg_38f586ccf56d.out.json  (0.13 MB)  <- grupo sin cierre con 8.7 dias de antiguedad (> 7 dias) y sin proceso vivo
  deleg_5ad6286d996a.err.txt  (0.00 MB)  <- grupo sin cierre con 8.7 dias de antiguedad (> 7 dias) y sin proceso vivo
  deleg_5ad6286d996a.out.json  (1.31 MB)  <- grupo sin cierre con 8.7 dias de antiguedad (> 7 dias) y sin proceso vivo
  deleg_9567dcbde92b.err.txt  (0.00 MB)  <- grupo sin cierre con 8.7 dias de antiguedad (> 7 dias) y sin proceso vivo
  deleg_9567dcbde92b.out.json  (1.65 MB)  <- grupo sin cierre con 8.7 dias de antiguedad (> 7 dias) y sin proceso vivo
  deleg_abaf85b1f7e5.err.txt  (0.00 MB)  <- grupo sin cierre con 8.7 dias de antiguedad (> 7 dias) y sin proceso vivo
  deleg_abaf85b1f7e5.out.json  (1.27 MB)  <- grupo sin cierre con 8.7 dias de antiguedad (> 7 dias) y sin proceso vivo
  deleg_be46c1a1ee27.err.txt  (0.00 MB)  <- grupo sin cierre con 8.7 dias de antiguedad (> 7 dias) y sin proceso vivo
  deleg_be46c1a1ee27.out.json  (1.52 MB)  <- grupo sin cierre con 8.7 dias de antiguedad (> 7 dias) y sin proceso vivo
  deleg_jeremy.err.txt  (0.00 MB)  <- grupo sin cierre con 8.7 dias de antiguedad (> 7 dias) y sin proceso vivo
  deleg_jeremy.out.json  (0.33 MB)  <- grupo sin cierre con 8.7 dias de antiguedad (> 7 dias) y sin proceso vivo

MODO SECO: no se borro nada. Para purgar de verdad: --aplicar
```

**Lectura del plan:** 11 grupos sin cierre; **8 son purgables** (16 archivos, 8,99 MB): son los
grupos del 6-dic, anteriores al `.meta.json`, con 8,7 días de antigüedad y sin proceso vivo. Los
otros 3 **no** se tocan y el plan dice por qué:

| Grupo sin cierre | Por qué no se purga |
| :--- | :--- |
| `deleg_934e9e0d610d` | 0,7 días de antigüedad: **dentro de la retención** (`grupo sin cierre dentro de la retencion (0.7 dias)`) |
| `deleg_bc385b28713b` | `despacho en curso (pid 21004 vivo)` |
| `deleg_c56b6f016e5c` | `despacho en curso (pid 23196 vivo)` |

### Comando exacto para Nexo

```
& .venv\Scripts\python.exe -m src.core.retencion_logs --solo-sin-cierre
& .venv\Scripts\python.exe -m src.core.retencion_logs --solo-sin-cierre --aplicar
```

Aviso: **no** los ejecuta el programador (este encargo no borra nada de `logs/`); los ejecuta Nexo
tras revisar el plan en seco. El segundo comando es el único opt-in que borra, y solo lo que la
regla de sin cierre marca.

### Pruebas de la purga

En `src/core/test_retencion_logs.py` (herméticas: `tmp_path`, `ahora` fijo, `pid_vivo` inyectado):

1. grupo sin cierre de 10 días **sin meta** → `purgar`; con `aplicar` se borran sus archivos;
2. grupo sin cierre de 10 días **con meta y pid vivo** → `conservar` y `aplicar` no lo borra;
3. grupo sin cierre de 10 días con meta y pid muerto → `purgar`;
4. grupo sin cierre de 1 día sin proceso → `conservar` (dentro de la retención);
5. meta ilegible → `conservar` (fail-closed);
6. `solo_sin_cierre=True` con un grupo **cerrado** de 90 días (purgable por la política general) →
   se conserva; con `solo_sin_cierre=False` → se purga (fija que la bandera acota de verdad);
7. `solo_sin_cierre=True` deja intactos los ledgers `.jsonl` y `logs/evals/`;
8. CLI: `--solo-sin-cierre` **no** borra (seco) y `--solo-sin-cierre --aplicar` sí, sin tocar el
   grupo cerrado.

### Por qué no se debilitó ninguna prueba existente

Dos pruebas cambiaron de forma, **no** de garantía:

- `test_despacho_en_curso_nunca_se_purga`: el grupo de prueba tenía 90 días y un `.meta.json`
  ilegible. Bajo la regla nueva eso ya no es «despacho en curso» sino basura. Se reescribió con un
  `.meta.json` **válido con `pid`** y `pid_vivo=lambda _pid: True`: el grupo sigue siendo viejo (90
  días) para que la antigüedad no sea lo que lo salva, y lo que lo protege es el proceso vivo. El
  aserto pasa a exigir el motivo exacto `despacho en curso (pid 4242 vivo)`. La invariante real
  («nunca un despacho en curso») queda **más** explícita, no menos.
- `test_aplicar_borra_solo_lo_purgable_y_es_idempotente`: el grupo «en curso» de 30 días se crea
  ahora con `.meta.json` válido y `pid` vivo (mismo `pid_vivo` inyectado), así `aplicar` sigue sin
  borrarlo. El número de borrados (4, del grupo cerrado) y la idempotencia no cambian.

Ninguna prueba se borró ni se relajó; `_inventariar` y `_motivo_no_borrable` (las dos barreras
duras) quedaron intactas.

## Archivos tocados

| Archivo | Qué se hizo |
| :--- | :--- |
| `src/core/finops_agentes.py` | **Nuevo.** Espejo del costo del despacho en `finops_log` (idempotente por `clave`, fail-soft, sin crear la base). |
| `src/core/test_finops_agentes.py` | **Nuevo.** 11 casos: fila correcta, idempotencia, sin costo, base inexistente y base real protegida. |
| `src/core/init_db.py` | DDL extraído a `crear_tablas(conexion)` + tabla `finops_claves`; `init_db` mantiene firma y mensaje. |
| `src/core/cierre.py` | `_registrar_en_finops` + llamada en los tres cierres (tope, iteraciones, normal) y línea en el docstring del módulo. |
| `src/core/presupuesto.py` | `_filas_finops` excluye y cuenta las filas `sistema='agentes'`; nota en `formatear_reporte`; invariante en los docstrings. |
| `src/core/test_presupuesto.py` | Prueba del no doble conteo (0,52 vs 0,54) y de la nota del texto. |
| `src/core/test_delegacion.py` | Prueba de integración cierre → `finops_log` (una fila, también tras forzar el recálculo). |
| `src/core/retencion_logs.py` | Regla nueva `_plan_grupos_sin_cierre`, `pid_vivo` inyectable, `solo_sin_cierre`, `purgables_sin_cierre`, bandera CLI y textos. |
| `src/core/config_retencion_logs.json` | `dias_retencion_sin_cierre: 7` y `_comentario` ampliado. |
| `src/core/test_retencion_logs.py` | 8 pruebas nuevas de la purga + 2 existentes ajustadas al contrato nuevo. |
| `BACKLOG.md` | C3 y H-12 (purga) → `cerrado`; brecha de retención marcada resuelta; línea en «Cerrado recientemente». |
| `shared/ESTADO_PROYECTO.md` | Fila S2.29 en el roadmap de la semana 2. |
| `docs/bitacora_cline/34_c3_finops_y_purga.md` | **Nuevo.** Esta bitácora. |
| `docs/bitacora_cline/INDICE.md` | Línea de la bitácora 34. |
| `INDICE.md` | Regenerado con `python -m src.core.gen_indice_docs` (nunca a mano). |

## Números finales

| Verificación | Resultado |
| :--- | :--- |
| `& .venv\Scripts\python.exe -m pytest -q` | **645 passed, 1 skipped** (base 624+1 y 21 pruebas nuevas: 11 de `finops_agentes`, 1 de `delegacion`, 1 de `presupuesto`, 8 de `retencion_logs`) |
| `& .venv\Scripts\python.exe -m ruff check .` | limpio |
| `python -m src.systems.radar.audit_secrets` | sin hallazgos |
| `python -m src.core.candado_ssot --check` | OK (SSOT no tocado) |
| `python -m src.core.gen_registro_roles --check` | OK |
| `python -m src.core.gen_indice_docs --check` | OK |

## Revisión del arquitecto, costos reales y propuestas de banco

**Veredicto: ACEPTADO** (encargo 34b, commit `bad9e10`, autor `Cline (agente IA de Jeremy Villanueva)`).
Revisado con `git show --stat` y los diffs de `finops_agentes.py`, `cierre.py`, `presupuesto.py` y
`retencion_logs.py` (no archivo por archivo). 15 archivos, todos dentro de la lista cerrada; nada
del SSOT, ni de `logs/`, ni de `shared/db/`, ni de `conftest.py`.

- **C3 bien resuelto y con la garantía correcta:** la fila se escribe en una sola transacción con
  `finops_claves` como candado de idempotencia (sin `ALTER TABLE` sobre `finops_log`, que habría
  exigido migrar la base real); sin costo no se abre la base; `except` acotado a `sqlite3.Error` y
  `OSError`, de modo que `BaseDatosRealTocada` sigue propagándose y la guardia de `conftest.py` no
  queda silenciada. El espejo es efecto lateral: las claves del `.cierre.json` no cambian.
- **Sin doble conteo:** `_filas_finops` descarta `sistema='agentes'` y lo informa en
  `db["filas_agentes_excluidas"]`; la prueba de `test_presupuesto.py` fija que el total general no
  cambia por C3 (0,52 y no 0,54). El reporte FinOps queda igual que antes de C3.
- **Purga:** la regla nueva exige **las dos** condiciones (antigüedad > 7 días **y** `pid` del
  `.meta.json` no vivo); sin meta ⇒ sin pid; meta ilegible ⇒ conservar. `--solo-sin-cierre` acota
  el plan a esa regla (el resto se emite como `conservar` con motivo explícito), así
  `--aplicar --solo-sin-cierre` no dispara el resto de la política. Seco por defecto; `aplicar` y
  `_motivo_no_borrable` intactos (ledgers `.jsonl` y `logs/evals/` siguen vetados).
- **Nada se borró:** el arquitecto solo corrió el modo seco.

**Verificación del arquitecto (una sola corrida de cada cosa, sobre `bad9e10`)**

| Verificación | Resultado |
| :--- | :--- |
| `pytest -q` (a archivo, `Start-Process`) | **645 passed, 1 skipped** (base medida por la raíz antes del despacho: 624+1; +21 pruebas nuevas) |
| `ruff check .` | limpio |
| `python -m src.systems.radar.audit_secrets` | sin hallazgos |
| `python -m src.core.candado_ssot --check` | `ok: true` (SSOT no tocado, sello vigente) |
| `python -m src.core.gen_registro_roles --check` | OK |
| `python -m src.core.gen_indice_docs --check` | OK (55 documentos con ficha, 31 excluidos) |
| `python -m src.systems.evals.ejecutar_evals --solo-ruteo` | **28/28** (1 acierto por fallback, sin misroutes) |
| `python -m src.core.retencion_logs --solo-sin-cierre` (seco) | exit 0: 191 archivos, **16 purgables (8,99 MB)**, 175 conservados (65,42 MB); 10 grupos sin cierre, 8 purgables, 2 conservados |

**Plan en seco del arquitecto (el que Nexo puede aplicar tal cual):** 8 grupos sin cierre de 8,7 días
sin proceso vivo (`deleg_02a053b9771a`, `deleg_1e330ead7a15`, `deleg_38f586ccf56d`,
`deleg_5ad6286d996a`, `deleg_9567dcbde92b`, `deleg_abaf85b1f7e5`, `deleg_be46c1a1ee27`,
`deleg_jeremy`), 16 archivos, **8,99 MB**. Los 2 grupos sin cierre que se conservan están dentro de
los 7 días o tienen proceso vivo: no se tocan.

**Costos reales**

| Sesión | Iteraciones | Costo US$ |
| :--- | ---: | ---: |
| `programador` (34b, `backlog-f2`) | 107 | 0,058860 |
| **Total flujo `backlog-f2`** | — | **0,058860** (tope del flujo 0,12: 49 % usado) |

**Propuestas de banco (no implementadas aquí):**

- **R29 — idempotencia del espejo FinOps:** `registrar_costo_despacho` dos veces con la misma `clave`
  deja una sola fila (candado `finops_claves`).
- **R30 — sin costo no hay fila:** cierre con `totalCost` nulo/0 no escribe en `finops_log`.
- **R31 — total que no se mueve:** con la fila `sistema='agentes'` presente, el total de
  `presupuesto.reporte` es idéntico al del ledger solo (0,52, no 0,54).
- **R32 — purga solo de basura:** grupo sin cierre de 10 días **con pid vivo** ⇒ `conservar`;
  sin proceso vivo ⇒ `purgar`.
- **R33 — la bandera acota:** con `--solo-sin-cierre`, un grupo cerrado de 90 días no se purga.

