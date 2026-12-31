---
tipo: bitacora
estado: vigente
fecha: 2026-12-31
tema: salida estructurada y guardrails por tipo de tarea
resumen: Punto 1 del plan ADR-002; cuatro modulos sin dependencias nuevas que separan lo declarado por el agente de lo verificado por Python (git diff, ruff, pytest, MD5), con reintento acotado.
---

# Salida estructurada y guardrails deterministas por tipo de tarea

- **Nivel:** 1 (autónomo). **Dueño:** `programador`. **Fecha:** 31-dic-2026 (America/Lima, UTC-5).
- **Rama:** `PER0`. Sin commit, sin push y sin merge: revisa y publica la raíz.
- **Encargo:** `logs/aula_tareas/p1_guardrails.md` (punto 1 del plan aprobado en `BACKLOG.md`,
  sección «Sesión del 31-dic-2026 · plan aprobado de patrones (CrewAI) y seguridad de agy (PER0)»).
  No se ejecutó `agy` ni `scripts/revisar_con_agy.ps1`, no se despachó a otros roles y no se borró
  ningún archivo.
- **Continuación (31-dic-2026, 15:36 America/Lima):** `logs/aula_tareas/p1_descomposicion.md`
  corrige la descomposición de un pedido mixto escrito en una sola frase (ver § «Descomposición:
  regla de corte de una sola frase»). Sin commit, sin push, sin `agy` y sin borrar archivos.

## Problema

Un despacho se daba por bueno con `rc == 0` y texto no vacío. Si el agente declara «pytest ok» y
«toqué solo `src/core/x.py`», nadie lo contrastaba: el validador aprobaba alucinaciones con JSON
impecable (evidencia tautológica, mismo vicio que `ADR-007`; riesgo 1 de
`docs/bitacora_cline/54_opinion_experto_patrones.md` §2).

## Diseño

Cuatro módulos nuevos, sin dependencias nuevas (`pydantic` 2.14.4 ya instalado). El módulo de
entrada es `src/core/guardrails_salida.py`; se dividió porque el archivo único pasaba de 1 100
líneas:

| Módulo | Responsabilidad | Líneas |
| :--- | :--- | :--- |
| `src/core/guardrails_contratos.py` | Tipos piloto/no piloto, errores, delimitadores y esquemas Pydantic (`extra="forbid"`) | ~160 |
| `src/core/guardrails_hechos.py` | `Contexto`, `Hallazgo` y TODO lo verificable: `git diff`, MD5, frontera del rol, `ruff`/`pytest` reales | ~490 |
| `src/core/guardrails_descomposicion.py` | Descomposición determinista del pedido en sub-tareas tipadas | ~210 |
| `src/core/guardrails_salida.py` | Extracción del bloque, `validar_salida`, `validar_con_reintentos`, informe, CLI offline | ~470 |

1. **Contrato declarativo.** `SalidaCodigo` (`resumen`, `archivos_tocados`, `pruebas_ok`, `notas`),
   `SalidaInvestigacion` (`resumen`, `fuentes`, `archivos_tocados`) y `SalidaGenealogia`
   (`resumen`, `archivos_ged`, `md5_declarados`). Un campo extra es fallo de formato
   (`extra="forbid"`), nunca se ignora en silencio.
2. **Transporte tolerante al CLI.** La salida estructurada se toma del bloque **final**
   `<<<SALIDA_ESTRUCTURADA>>> … <<<FIN_SALIDA_ESTRUCTURADA>>>` (se busca desde el final: manda el
   último) o de un archivo JSON completo. No se exige JSON puro en `stdout` porque `agy`/`cline`
   emiten eventos y prosa (riesgo 4 de §2 en 54).
3. **Anti-tautología.** `pruebas_ok` y `md5_declarados` **no deciden**: solo se comparan contra lo
   verificado y una discrepancia es un fallo. Los guardrails por tipo:
   - `codigo`: `archivos_tocados` vs `git diff --name-only` (contra `--ref` o el estado del árbol)
     **más** los no rastreados (`git ls-files --others --exclude-standard`), en ambos sentidos;
     cada archivo cambiado dentro del `escribe_en` del rol (`fronteras_roles`, solo lectura, y
     nombra al rol correcto si no); `ruff check .` y `pytest -q` ejecutados de verdad por Python.
   - `investigacion`: cada fuente es una ruta existente del repo o una URL `http(s)` con dominio;
     ningún cambio fuera de `PERMITIDOS_INVESTIGACION`; los archivos declarados como escritos deben
     estar entre los cambios reales; estructura mínima (resumen sustantivo, fuentes no vacías).
   - `genealogia`: MD5 calculado por Python **antes y después** de los `.ged` indicados; si la tarea
     exige no cambiar, un cambio es fallo. Nunca se lee ni se imprime el contenido: solo el hash.
4. **Reintento acotado.** `validar_con_reintentos` con tope duro `MAX_INTENTOS_CLI = 2`
   (1 original + 1 corrección; un `max_intentos` mayor se recorta). El reintento recibe el motivo
   exacto y redactado del fallo; si lo único que falló fue el formato, se marca
   `solo_formato=True` (reformateo corto, sin re-ejecutar el trabajo: el riesgo de costo ×2–×3 está
   documentado en §2 de 54). El ejecutor es **inyectable**: el módulo no despacha ni toca la
   idempotencia (`ledger.py`); si no se inyecta, hay un solo intento.
5. **Descomposición.** `descomponer_pedido(pedido, subtareas=...)`: o una lista declarada validada
   por esquema, o reglas deterministas sobre cláusulas con señales por tipo y por extensión de las
   rutas mencionadas. Un pedido mixto produce una sub-tarea por tipo; un pedido simple, una.
   Regla de corte vigente (ver § «Descomposición: regla de corte de una sola frase»):
   - Una cláusula termina en salto de línea, `;`, viñeta, fin de frase **o un conector** de secuencia
     o adición (` y luego `, ` y despues `, ` luego `, ` despues `, ` y ademas `, ` ademas `,
     ` y tambien `, ` tambien `, ` y por ultimo `, ` por ultimo `, `, y `), con o sin acentos.
   - Si una cláusula ya cortada conserva señales de más de un tipo, se emite **una sub-tarea por
     tipo detectado**, en el orden en que aparece la primera señal de cada tipo en el texto.
6. **Redacción.** Todo texto que se registra (`a_dict`, `texto_informe`, motivo del reintento) pasa
   por `src.core.redaccion.redactar_texto` (B9).
7. **CLI offline.** `python -m src.core.guardrails_salida --tipo codigo --salida <archivo> --rol …
   --ref HEAD`, `--md5-antes <json>`, `--permite-cambios`, `--sin-pruebas`, `--descomponer "…"`,
   `--json`. No llama a ningún modelo: solo verifica hechos locales.

## Decisiones donde la especificación dejaba opciones

1. **`logs/**` no cuenta como archivo tocado.** El propio despacho escribe su salida en
   `logs/salidas/…`; exigirla como declarada haría fallar todo despacho. Se documenta como
   «archivos de registro, no de trabajo».
2. **Sin rol identificado, la frontera falla cerrado.** Si no llega `--rol`/`Contexto.rol` no se
   puede verificar la frontera de escritura: se marca fallo con el motivo, en vez de aprobar a
   ciegas. `verificar_frontera=False` existe solo para diagnóstico.
3. **Sin huella MD5 previa, genealogía falla cerrado.** `requiere_sin_cambios=True` (lo normal:
   escritor único) exige `md5_antes`; si no se tomó antes, no se puede demostrar que no cambió.
   Con `--permite-cambios`/`requiere_sin_cambios=False` solo se contrasta el MD5 declarado.
4. **Un `.ged` inexistente es fallo** (`archivos_ged_presentes`), no «hash vacío»: un hash vacío
   haría pasar dos archivos ausentes como «iguales».
5. **Tipos no piloto: se reconocen, no se validan.** `documentacion`, `arquitectura_ssot` y
   `costos` lanzan `ErrorTipoNoPiloto` con mensaje claro al validar, y en la descomposición vuelven
   como `Subtarea(piloto=False, aviso=…)` para que el llamador decida (no rompe un pedido mixto).
   Un tipo inexistente lanza `ErrorTipoDesconocido`.
6. **Cláusulas del mismo tipo se agrupan** en una sola sub-tarea: evita la sobre-descomposición que
   multiplica despachos y costo (riesgo 2 de la propuesta 5c en 54).
7. **No se integró en `delegacion.py`/`cierre.py`.** Tocar el circuito de despacho e idempotencia
   no era trivial ni seguro en este encargo: la integración es del punto 3 (`src/core/flujo.py`),
   que ya tiene la API pública (`validar_salida`, `validar_con_reintentos`, `descomponer_pedido`,
   `texto_informe`).

## Descomposición: regla de corte de una sola frase (continuación del 31-dic-2026)

**Hueco reportado por la raíz.** La descomposición solo separaba por saltos de línea, `;`, viñetas y
fin de frase, y de cada cláusula se quedaba con `tipos[0]`. Un pedido mixto escrito en **una sola
frase** no se descomponía: devolvía una única sub-tarea (`codigo`) y las otras tareas se perdían.

```
python -m src.core.guardrails_salida --descomponer "corrige el bug en src/core/x.py y luego investiga la libreria nueva y actualiza el arbol genealogico"
  antes: [codigo]
  ahora: [codigo] · [investigacion] · [genealogia]
```

**Regla elegida (determinista, sin modelos ni red, en `src/core/guardrails_descomposicion.py`).**

1. **Corte por conector.** Además de saltos/`;`/viñetas/fin de frase, la cláusula se corta por los
   conectores de secuencia o adición `CONECTORES` = (` y por ultimo `, ` por ultimo `, ` y ademas `,
   ` y tambien `, ` y despues `, ` y luego `, ` ademas `, ` tambien `, ` despues `, ` luego `,
   `, y `), comparados **sin acentos** (`despues`/`después`, `ademas`/`además`,
   `tambien`/`también`, `ultimo`/`último`).
   - El corte se hace sobre una copia normalizada (NFKD sin marcas) con un **mapa de índices** al
     texto original, para devolver el encargo con su acentuación y mayúsculas intactas.
   - `despues`/`luego` solo cortan como enlace: **`despues de implementar` no corta** (es una
     preposición, no un conector).
   - Los espacios del conector son opcionales, así que también corta al inicio de una cláusula
     (`…; luego documenta …`) y no deja `luego`/`y` pegados al encargo.
2. **Una sub-tarea por tipo dentro de la cláusula.** Si una cláusula ya cortada conserva señales de
   más de un tipo, se emite **una sub-tarea por tipo detectado**, en el orden en que aparece la
   **primera señal** de cada tipo en el texto (`investiga X y ademas corrige el bug` →
   `[investigacion, codigo]`; `implementa la funcion y documenta el cambio en el README` →
   `[codigo, documentacion]`).
   - **Qué se considera «claramente un solo tipo»:** que exista una sola familia de señales. No se
     inventan sub-tareas para tipos sin señal y **no se aplica ninguna regla de dominancia por
     puntaje**: una señal minoritaria sigue siendo una tarea pedida. Se descartó la dominancia
     porque rompía el caso reportado (en `…investiga la libreria nueva y actualiza el arbol
     genealogico` la genealogía puntúa 2 y la investigación 1, y el pedido son dos tareas).
     Consecuencia asumida: `corrige el bug en el modulo de costos` produce además una sub-tarea
     `costos` (no piloto, con su aviso), que el llamador puede descartar.
   - **El texto completo de la cláusula viaja en cada sub-tarea.** Truncarlo por posición de señal
     produciría fragmentos sin contexto (`arbol genealogico` sin el verbo); el `tipo` de la
     sub-tarea es el que manda sobre el guardrail que se aplica.
   - Los archivos se siguen repartiendo por extensión (`_archivos_de`): el `.py` solo viaja en la
     sub-tarea de código.
3. **Sin cambios en lo ya cubierto.** Las cláusulas del mismo tipo se siguen **agrupando** en una
   sola sub-tarea (evita la sobre-descomposición que encarece el despacho), el orden sigue siendo el
   de primera aparición y la vía `subtareas=[...]` declarada se valida igual que antes.

**Limitación conocida (heurística).** La clasificación es **por palabras clave y extensiones de
ruta**, no semántica: no hay modelo ni stemming. Consecuencias reales:
- Una palabra que no está en `SENALES` no clasifica (`actualiza` no aporta tipo; el tipo entra por
  `arbol`/`genealogico`). Ampliar cobertura = añadir señales a `SENALES`, nunca una regla ad hoc.
- Los falsos positivos por polisemia son posibles (`test` como examen, `costos` como tema dentro de
  una frase de código): se aceptan a cambio de determinismo y coste cero.
- Los conectores son una lista cerrada: ` y ` a secas **no** corta (partiría casi cualquier frase);
  fórmulas no listadas (`acto seguido`, `a continuacion`) tampoco. Si aparece una fórmula nueva, se
  añade a `CONECTORES`.
- El resultado es una **propuesta de reparto**: el llamador (`src/core/flujo.py`, punto 3) decide qué
  sub-tareas despacha y cuáles descarta por no ser piloto.

## Verificación

- `pytest -q`: **1910 passed, 1 skipped en 179,87 s** (suite completa, 31-dic-2026, rama `PER0`),
  incluida `src/core/test_guardrails_salida.py` (31 pruebas del punto 1: formato, `extra="forbid"`,
  bloque delimitado, JSON inválido, declarado vs `git diff` real en un repo temporal, archivo fuera
  de frontera, `ruff`/`pytest` fallidos aunque el agente declare ok, MD5 de genealogía sin cambio y
  con cambio, fuente inexistente, reintentos con tope 2 y feedback, reformateo corto, descomposición
  mixta, tipo no piloto y redacción de secretos) y la nueva
  `src/core/test_guardrails_descomposicion.py` (**18 pruebas**: los tres casos reportados —pedido
  mixto en una frase, código + documentación sin conector e `investiga X y ademas corrige el bug`—,
  los 11 conectores con y sin acentos, `despues de` que no corta, pedido de un solo tipo, lista
  declarada intacta y pedido sin señales).
- `ruff check .`: sin hallazgos (`All checks passed!`).
- `audit_secrets`: rc 0, «No se encontraron secretos evidentes» (ningún `POSIBLE SECRETO`).
- `candado_ssot --check`: rc 0 (`"ok": true`).
- `gen_indice_docs --check`: rc 0 (`INDICE.md OK (128 documentos con ficha, 37 excluidos)`).
- `gen_indice_bitacora --check`: rc 0 (`INDICE.md OK (68 bitacoras)`); no hizo falta regenerar
  índices.
- CLI offline probado a mano con `--descomponer` (sin modelos) para los tres casos del encargo y para
  los conectores con acentos.

## Pendientes

1. Integrar en `src/core/flujo.py` (punto 3) el bloque delimitado en el encargo y
   `validar_con_reintentos` con el ejecutor real, incluyendo `intento=k` en la clave de idempotencia.
2. Segunda tanda de tipos: `documentacion` (`gen_indice_docs`/`memoria_check`), `arquitectura_ssot`
   (`candado_ssot`/`fronteras_roles`) y `costos` (tope FinOps).
3. Piloto de salida estructurada en `src/systems/radar/etapa2_analista_openrouter.py` (llamada HTTP
   directa: ahí sí cabe JSON estricto, sin bloque delimitado).
4. Decidir si `logs/tmp_split_guardrails.py` (script de un solo uso que dividió el módulo) se
   archiva o se retira en una tanda de limpieza.
