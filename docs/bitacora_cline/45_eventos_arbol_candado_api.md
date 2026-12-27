---
tipo: bitacora
estado: vigente
fecha: 2026-12-26
tema: Eventos del arbol, candado por endpoint y API
resumen: Confirma con evidencia que el conversor legado esta roto y sin llamadores, propone el contrato de eventos con privacidad y disena el candado fail-closed por endpoint con topes duros. Nada de red.
---

# 45 · Eventos del árbol + candado por endpoint + uso ideal de la API

**Encargo:** `logs/encargo_prog_eventos_candado.md` (Jeremy, 26-dic-2026, hora de Lima).
**Rol:** `programador` (agente terminal, sin delegación).
**Modo:** diagnóstico + plan + diff propuesto. **Sin** peticiones a `familysearch.org`, **sin** tocar el `.ged`, **sin** borrar archivos.

## Veredicto en una línea por parte

| Parte | Veredicto |
| :--- | :--- |
| **A · Eventos del árbol** | El diagnóstico de `admin-genealogia` es **correcto en lo esencial** y lo confirmo ejecutándolo. Dos precisiones y un límite: no pude leer el `.ged` en este entorno. **Retirar** el conversor (no arreglarlo). |
| **B · Candado por endpoint** | Hoy **no hay candado, hay una norma**, y tal cual **no debe conectarse** (bloquearía la llamada legítima). Diseño fail-closed entregado; **no implementado** porque depende de enmendar G1. |
| **C · Uso ideal de la API** | Se puede automatizar **todo lo de preparación y calidad sin API** (es donde está el valor). Con API, sólo *User Tree* propio, un hilo, cero paralelismo. Actas, imágenes y adjudicaciones: **nunca**. |

## Límites de esta sesión (declarados antes del detalle)

1. **La rama no es `semana2`.** `git branch --show-current` devuelve
   `feat/enrutamiento-validacion-usuario`. Mi circuito manda detenerme y reportar sin commit; por eso
   **no hay commit** de esta bitácora (queda en el árbol de trabajo para que el despachador decida
   rama y momento).
2. **No pude leer el `.ged`.** `obtener_root()` (`src/systems/genealogia/config.py:36`) lanza
   `RuntimeError: Variable de entorno GENEALOGIA_ROOT no definida`. No abrí `.env` (restricción fija
   de la tarea). Consecuencia: los conteos **BIRT 118, CHR 25, DEAT 35, BURI 6, OCCU 17, RESI 3,
   MARR 18**, las **42 fechas difusas + 1 sin año** y las **9 con `RESN privacy`** son dato de
   `admin-genealogia`, **no verificados por mí**. Lo digo para que nadie los cite como doblemente
   comprobados.
3. **`exportar_arbol_web.py` y `local_data/arbol_local.json` no existen en este repositorio.**
   Búsqueda recursiva por nombre en toda la raíz: **0 resultados**. No hay carpeta `local_data/` ni
   `herramientas_datos/`. Viven en el workspace de genealogía (fuera de este repo), así que las
   pruebas del contrato de eventos de A.3 **no se pueden escribir aquí** y quedan especificadas.

---

## Parte A — Eventos del árbol

### A.1 · Confirmo el diagnóstico, con tres precisiones

**Confirmado (código leído):** el parser no reconoce individuos.

- `conversor_ged_json.py:21-24` parte la línea con `split(' ', 2)` y toma
  `_nivel, tag = partes[0], partes[1]`.
- En una línea GEDCOM de nivel 0 real (`0 @I002@ INDI`) el token 1 es el **identificador**, no la
  etiqueta. Demostrado ejecutando:
  `split de '0 @I002@ INDI' -> ['0', '@I002@', 'INDI'] ; tag leido = '@I002@' (nunca 'INDI')`.
- Por eso `if tag == "INDI"` (L27) **nunca** se cumple, `individuo_actual` queda en `None` y el
  diccionario sale vacío. `elif individuo_actual and tag == "NAME"` (L30) tampoco entra nunca.

**Confirmado (ejecutado):** `logs/prueba_conversor_prog.py` construye una muestra GEDCOM sintética
con 2 individuos (uno con 2 `BIRT`, `CHR`, `OCCU`, `RESI`; otro con `BIRT`, `BURI`; más una `FAM`
con `MARR`) y llama al parser real:

```
individuos parseados: 0 (esperado 2)
familias: []
contenido: {}
```

**Confirmado (código muerto):** búsqueda de `conversor_ged_json|parsear_gedcom` en `src/**` y
`scripts/**` → sólo dos coincidencias, **ambas dentro del propio archivo** (definición L14 y uso
L41). **Cero llamadores.**

**Precisión 1 — «no lee nada» es impreciso, y la corrección importa.** El conversor **sí** abre y
recorre el archivo; lo que no hace es **producir nada**: descarta el 100 % de las líneas. Además
`datos["familias"]` (L16) se inicializa y **nunca se llena**: no existe ninguna rama que trate `FAM`,
`HUSB`, `WIFE` ni `CHIL`. Aunque el bug del `tag` se arreglara, la salida seguiría siendo un árbol
sin familias, sin eventos y sin fechas: no sirve como exportador.

**Precisión 2 — escribe en una ruta que no existe.** `RUTA_SALIDA` (L12) apunta a
`Reciclaje_Ecosistema/.../sys2_genealogia_web_prototipo/app/data/db.json`. Esa carpeta no está en el
repo (listado de la raíz: `.cline .github .pytest_cache .ruff_cache .venv docs logs scripts shared
src __pycache__`). Es decir: además de muerto, si alguien lo ejecutara crearía carpetas fantasma.

**Precisión 3 — no conserva ningún evento.** `EVENT_TAGS`, `BIRT`, `CHR`, `DEAT`, `BURI`, `OCCU`,
`RESI`, `MARR` y `DATE` no aparecen en el módulo. El exportador que sí los conserva es
`exportar_arbol_web.py` (repo de genealogía), que es el que hay que blindar, no duplicar.

### A.2 · Qué hacer con el conversor legado: **retirarlo**

| Opción | Coste | Riesgo | Veredicto |
| :--- | :--- | :--- | :--- |
| **Arreglarlo** | ~1 h (split por componente, ramas `FAM`/`HUSB`/`WIFE`/`CHIL`, `DATE`, `EVENT_TAGS`, esquema de salida) | Medio-alto: crea un **segundo** exportador que se desincroniza del que ya funciona | **Rechazada** |
| **Dejarlo** | 0 | Alto: código que *parece* funcionar y devuelve `{}` sin error; el próximo agente lo «reutiliza» y pierde horas | **Rechazada** |
| **Retirarlo** | ~15 min | Bajo: nadie lo llama (verificado) | **Elegida** |

Motivo de fondo: dos exportadores = dos verdades. El repo ya tiene uno que conserva los 7 tipos
(`exportar_arbol_web.py`, esquema `arbol-web/1`); lo que falta no es otro conversor, es **contrato y
pruebas** sobre el que existe.

**Cómo retirarlo sin violar la regla de no borrar.** Este encargo prohíbe `Remove-Item`/`rm`/`del`,
y `git rm` **es** un borrado. Así que en esta sesión **no se borra nada**. Dos pasos:

1. **Ya, reversible, sin borrar:** convertir el módulo en algo que **no pueda** ejecutarse mal —
   docstring de deprecación («NO USAR: parser roto; el token 1 de una línea nivel 0 es el xref, no
   la etiqueta. Sustituido por `exportar_arbol_web.py`») y `main()` que aborta con mensaje
   explícito. Y una prueba de caracterización que fije el fallo (`parsear_gedcom` de una muestra con
   2 individuos devuelve 0) para que nadie lo «arregle» por accidente sin querer ser el dueño.
2. **Decisión del despachador:** `git rm src/systems/genealogia/conversor_ged_json.py` en un commit
   dedicado (junto con la prueba de caracterización). Sin más referencias que quitar: sólo se
   autoreferencia.

Coste total: ~15 min. Riesgo de runtime: **cero** (sin llamadores).

**Diff concreto del paso 1** (listo para aplicar; **no aplicado** en esta sesión porque la rama no
es `semana2`):

```diff
--- a/src/systems/genealogia/conversor_ged_json.py
+++ b/src/systems/genealogia/conversor_ged_json.py
@@
+"""DEPRECADO - NO USAR.
+
+Parser GEDCOM roto: en una linea de nivel 0 (`0 @I002@ INDI`) el token 1 es el
+identificador, no la etiqueta, asi que `tag == "INDI"` nunca se cumple y el
+resultado siempre es un diccionario vacio. Tampoco lee eventos ni familias, y
+escribe en una ruta que no existe en el repo.
+
+Sustituido por `exportar_arbol_web.py` (esquema `arbol-web/1`), que conserva
+BIRT/CHR/DEAT/BURI/OCCU/RESI/MARR. Ver docs/bitacora_cline/45_*.md.
+"""
+import warnings
+
 def main():
+    warnings.warn(
+        "conversor_ged_json esta deprecado y no funciona: usar exportar_arbol_web.py",
+        DeprecationWarning,
+        stacklevel=2,
+    )
     try:
```

y la prueba de caracterización que fija el fallo, para que nadie lo "arregle" sin querer ser dueño:

```python
def test_conversor_legado_sigue_roto():
    """Caracterizacion: si algun dia devuelve individuos, es que alguien lo cambio."""
    from src.systems.genealogia.conversor_ged_json import parsear_gedcom
    muestra = "0 @I1@ INDI\n1 NAME Juan /Perez/\n0 TRLR\n"
    assert parsear_gedcom(_escribir_temporal(muestra))["individuos"] == {}
```


### A.3 · Contrato de eventos: las pruebas que faltan en `exportar_arbol_web.py`

No puedo escribirlas aquí (el archivo no está en este repo). Quedan especificadas como contrato
ejecutable, en el repo de genealogía, junto al archivo:

| # | Prueba | Qué garantiza |
| :--- | :--- | :--- |
| 1 | `test_conserva_los_siete_tipos` | Un GEDCOM sintético con `BIRT CHR DEAT BURI OCCU RESI MARR` produce **exactamente** 7 eventos, uno por tipo, con fecha y lugar. Es la prueba que hoy no existe y la que responde a la pregunta 3 de Jeremy. |
| 2 | `test_esquema_y_claves_estables` | `esquema == "arbol-web/1"` y el conjunto de claves de cada evento es fijo; si alguien añade una clave sin subir la versión del esquema, falla. |
| 3 | `test_fechas_difusas_literales` | Los 42 con prefijo (`ABT BEF AFT EST CAL FROM TO INT`) se copian **literales** a `fecha`, **no** se convierten a ISO y **no** lanzan. |
| 4 | `test_fecha_sin_anio_no_rompe` | El caso único sin año se conserva con fecha parcial/vacía y **la persona no desaparece** del árbol. |
| 5 | `test_sin_perdida_silenciosa` | `len(eventos_exportados) == len(eventos_ged)`; cualquier tag ignorado debe estar en una lista explícita `TAGS_IGNORADOS` y la prueba compara contra esa lista. Sin esta prueba, un tag nuevo desaparece en silencio. |
| 6 | `test_privacidad_no_publica_vivos_ni_resn` | Ninguna persona con `RESN privacy` (9 según el encargo) ni ninguna viva aparece en el JSON público; se compara contra el set esperado **por ID**. |
| 7 | `test_export_determinista` | Dos exportaciones del mismo `.ged` dan el mismo JSON byte a byte (nada de orden dependiente de dict). |
| 8 | `test_nombres_y_acentos` | `NAME` con `/` se normaliza y `ñ`/acentos sobreviven (UTF-8, `ensure_ascii=False`). |

Las pruebas 1, 3, 4 y 6 son las que atan los tres riesgos que preocupan a Jeremy: perder tipos de
evento, romper con fechas difusas y publicar a quien no se debe.

### A.4 · Alinear `ontologia.py`: qué cambia exactamente

**Estado actual, demostrado ejecutando** (`logs/prueba_conversor_prog.py`):

```
BIRT: ACEPTADO   BAPM: ACEPTADO   MARR: ACEPTADO   DEAT: ACEPTADO
CHR: RECHAZADO -> Input should be 'BIRT', 'BAPM', 'MARR' or 'DEAT'
BURI: RECHAZADO -> ...
OCCU: RECHAZADO -> ...
RESI: RECHAZADO -> ...

fecha difusa 'ABT 1850' en fecha_iso:
  RECHAZADA -> Input should be a valid date or datetime, input is too short

campos de Persona: ['id_temporal','nombres','apellido_paterno','apellido_materno','sexo','rama','certeza']
```

Tres huecos, uno de ellos **estructural**:

1. `tipo: Literal["BIRT","BAPM","MARR","DEAT"]` (`ontologia.py:39`) — rechaza 4 de los 7 tipos.
2. `fecha_iso: date` (`:40`) — hace **imposible** una fecha difusa: no hay representación.
3. `Persona` (`:29-36`) **no tiene ningún campo de privacidad**. Hoy es **imposible** expresar
   «no publicar vivos ni `RESN privacy`» a nivel de modelo. Esto es lo más importante de la parte A:
   el candado de privacidad no es un `if` que falte, es un **dato que no existe**.

**Diff propuesto** (mínimo, retrocompatible en los strings del JSON):

```python
class TipoEvento(str, Enum):
    BIRT = "BIRT"; BAPM = "BAPM"; CHR = "CHR"; MARR = "MARR"
    DEAT = "DEAT"; BURI = "BURI"; OCCU = "OCCU"; RESI = "RESI"

class CalidadFecha(str, Enum):
    EXACTA = "exacta"; APROXIMADA = "aproximada"; ANTES = "antes"
    DESPUES = "despues"; RANGO = "rango"; DESCONOCIDA = "desconocida"

class EventoGenealogico(BaseModel):
    tipo: TipoEvento
    fecha_gedcom: str                       # literal, SIEMPRE (nunca se pierde)
    fecha_iso: date | None = None           # sólo si calidad_fecha == EXACTA
    calidad_fecha: CalidadFecha = CalidadFecha.DESCONOCIDA
    anio: int | None = None                 # mejor esfuerzo, para ordenar
    lugar: str
    fuente: FuenteDocumental
    certeza: Certeza
```

y en `Persona`: `privado: bool = False`, `resn: str | None = None`, con un `@model_validator` que
**prohíbe** `privado=False` si `resn == "privacy"`.

**Efecto colateral que hay que arreglar en el mismo cambio:** `PropuestaActa.validar_cronologia`
(`ontologia.py:68-79`) ordena por `fecha_iso`. Con fechas difusas habrá `None` y ese `sorted` **se
rompe**. Debe ordenar por `(anio or 0, fecha_iso or date.min)` y comparar sólo cuando **ambos**
extremos tienen fecha exacta; si no, no hay veredicto (no se inventa).

**Regla de publicación propuesta** (función nueva, `para_publicacion`): no se publica quien tenga
`privado` o `resn == "privacy"`, ni quien **nazca después de (año actual − 110)** o no tenga fecha de
defunción. Los 110 años son la convención genealógica estándar y **no exige saber quién vive**, que
es justo lo que no queremos tener que averiguar.

**Pruebas que lo cubren** (`src/systems/genealogia/test_ontologia.py`, que sí es mío):
`test_acepta_los_ocho_tipos` (parametrizado) · `test_fecha_difusa_no_exige_iso` (8 prefijos) ·
`test_calidad_exacta_exige_fecha_iso` · `test_cronologia_con_fechas_difusas_no_explota` ·
`test_resn_privacy_no_puede_marcarse_publica` · `test_proyeccion_excluye_vivos_y_privacy` ·
`test_retrocompatibilidad` (los 4 eventos que hoy valida `test_ontologia.py` siguen pasando).

**Nota de frontera:** `src/systems/genealogia/ONTOLOGIA.md` §3 dice hoy «Tipos: BIRT, BAPM, MARR,
DEAT». No es mío (`*.py` sí, `.md` no): **propongo** al `documentador` actualizarlo en el mismo
cambio, o quedará documentación que contradice al código.

### A.5 · Personas con 2-3 `BIRT` (`I002`, `I005`, `I028`): regla de evento principal

No pude mirar el `.ged`, así que la regla tiene que ser **declarativa y reproducible**, no un
`if id in ("I002","I005","I028")`. Propuesta:

1. **No se borra ningún `BIRT`.** Todos se conservan con su certeza; el árbol muestra el principal y
   un «ver los N registros». Borrar registros es exactamente el tipo de decisión que no se automatiza.
2. **Principal** = mayor `certeza` (PROBADO > PROBABLE > DUDA); empate → mayor precisión de fecha
   (EXACTA > APROXIMADA > ANTES/DESPUÉS > RANGO > DESCONOCIDA); empate → el primero en el orden del
   archivo. Determinista: la misma entrada da siempre el mismo principal.
3. **Si dos `BIRT` exactos difieren en más de 2 años → no se elige**: `conflicto=True` y HITL. Casi
   siempre es un homónimo o un error de captura; decidirlo solo es adjudicar, y adjudicar no se
   automatiza (ver C.3).
4. El resto va a `eventos_secundarios`, visible como «2 registros de nacimiento».

Pruebas: `test_birt_principal_por_certeza_y_precision` · `test_birt_conflicto_pide_hitl` ·
`test_birt_nunca_se_borra`.

---

## Parte B — Candado por endpoint

### B.0 · Diagnóstico del candado actual

`guardrails_genealogia.py:17-20`:

```python
def validar_comando_o_script(texto: str):
    bloqueos = ["gen.py", "gen_copia.py", "familysearch.org"]
    if any(b in texto.lower() for b in bloqueos):
        raise ValueError(f"Comando prohibido detectado en: {texto}")
```

Dos hechos, ambos verificados:

1. **Bloquea por subcadena de texto, no por endpoint.** `"familysearch.org" in
   "https://api.familysearch.org/platform/collections"` es `True` → si se conectara tal cual,
   **bloquearía la llamada legítima** que el propio encargo quiere permitir. Un candado que no
   distingue `api.familysearch.org` de `www.familysearch.org` no es un candado: es un interruptor.
2. **Nadie lo llama.** Búsqueda de `validar_comando_o_script` en `src/**` y `scripts/**` → sólo la
   definición (L17) y su prueba (`test_guardrails_genealogia.py:13,17`). **Cero llamadas desde
   código de producción.** Es una norma escrita, exactamente como dice el encargo.

### B.1 · Diseño del candado real (fail-closed, por endpoint)

Tres piezas, en `src/systems/genealogia/`:

| Pieza | Archivo | Responsabilidad |
| :--- | :--- | :--- |
| Política | `politica_endpoints.py` | **Datos puros**, sin red, sin imports de HTTP: la lista de permitidos `(metodo, host, ruta_template)`. |
| Candado | misma pieza | `verificar(metodo, url) -> None`, lanza `EndpointNoPermitido` antes de construir la petición. |
| Cliente único | `cliente_familysearch.py` | El **único** módulo del dominio que importa `requests`/`urllib` para esto. Recibe un `transporte` inyectable. |

**Cómo se compara (esto es el corazón del candado):** por **componentes parseados**, nunca por
subcadena.

```python
partes = urllib.parse.urlsplit(url)
assert partes.scheme == "https"                     # sin TLS no hay API
assert partes.port in (None, 443)                   # 443 por defecto
assert partes.hostname in HOSTS_PERMITIDOS          # igualdad EXACTA de host
assert normalizar_ruta(partes.path) in RUTAS[tipo]  # template, no prefijo
```

Igualdad exacta de host, no `endswith`: así `api.familysearch.org.evil.com` **no** pasa. Y
`normalizar_ruta` resuelve `..` y `%2e%2e` **antes** de comparar, para que
`/platform/../../etc` no cuele por un prefijo.

**La lista no se escribe a mano: se descubre por HATEOAS y se congela.** El cliente pide la raíz de
la API, lee sus `links`, y el conjunto de endpoints resultante se guarda en un JSON versionado
(`endpoints_permitidos.json`) que **se revisa en el diff**. Una URL nueva entra por revisión humana,
no por lo que la API devuelva en tiempo de ejecución (si no, la lista de permitidos la controlaría el
servidor remoto, que es lo contrario de un candado).

**Punto de inyección:** los módulos de negocio reciben el cliente por parámetro; no importan HTTP.
Se acompaña de una **prueba de arquitectura** que falla si cualquier otro módulo de
`src/systems/genealogia/**` importa `requests`, `httpx` o llama a `urlopen`. Sin esa prueba, el
candado se esquiva en dos líneas.

**Imposible por diseño** (no es que esté prohibido: no hay camino):
buscador web (`www.familysearch.org/search`), visor de imágenes
(`/service/records/.../image`), `requests` sueltos (guard de arquitectura), paginado masivo (tope duro
de `offset`).

**Cuando el endpoint no está en la lista:** se lanza `EndpointNoPermitido(url, motivo)` **antes** de
la petición, se registra una línea en `logs/` (url sin query, motivo, sin secretos) y **la consulta se
aborta**. No hay reintento, no hay «modo permisivo», no hay variable de entorno que lo desactive:
fail-closed.

### B.2 · Cómo se prueba (transporte falso, cero red)

El cliente recibe un objeto `transporte` con una sola operación:
`enviar(metodo, url, cabeceras, cuerpo) -> (status, headers, body)`. En producción es un envoltorio de
`requests`; en pruebas es `TransporteFalso`, que **registra** lo que le llega y devuelve respuestas
pregrabadas. Ningún test abre un socket.

| Caso | Esperado |
| :--- | :--- |
| `GET https://api.familysearch.org/platform/collections` (en lista) | 200; el transporte registró **una** URL con `Authorization` |
| `GET https://www.familysearch.org/search` | `EndpointNoPermitido`; el transporte registró **cero** llamadas |
| `GET http://api.familysearch.org/...` (sin TLS) | `EndpointNoPermitido` por esquema |
| `GET https://api.familysearch.org.evil.com/...` | `EndpointNoPermitido` (host exacto) |
| `GET https://api.familysearch.org/platform/../../etc/passwd` | `EndpointNoPermitido` (normalización de ruta) |
| `GET ...?offset=200` | `TopeExcedido` (offset > 100) |
| 429 con `Retry-After: 3` | 1 reintento a los 3 s; si vuelve 429 → aborto |
| 429 con `Retry-After: 120` | aborto inmediato, sin esperar |
| 3.er 429 en la consulta | aborto + bloqueo de sesión 15 min |
| 11.ª petición de una misma consulta | `TopeExcedido` |
| 2 hilos pidiendo a la vez | el segundo espera; **nunca** 2 en vuelo |

La prueba clave es la segunda: `EndpointNoPermitido` **antes** de tocar el transporte. Un candado que
deja salir la petición y luego la cancela no sirve.

### B.3 · Topes duros propuestos (números concretos)

| Tope | Valor | Por qué ese número |
| :--- | :--- | :--- |
| Peticiones **por consulta** | **10** | Una búsqueda + hasta 5 páginas + las lecturas de detalle de los resultados que el usuario abra. Más de 10 ya no es «mirar»: es recolectar. |
| Peticiones **por sesión** | **100/hora** y **300/día** | Ventana deslizante, contador en `logs/`. Suficiente para trabajo real de un día; insuficiente para sincronizar un árbol. |
| **Paginado** | máx. **5** páginas, `count` ≤ 25, `offset` acumulado ≤ **100** | 100 resultados es el techo de «lo necesario». Recorrer un árbol entero queda imposible por aritmética, no por buena voluntad. |
| **Concurrencia** | **0 paralelismo** (1 petición en vuelo) | Un `threading.Lock` no reentrante + prueba que verifica que el segundo hilo espera. |
| **Timeout** | 15 s por petición | Ni cuelgues ni esperas eternas. |
| **Reintentos** | máx. **2** (3 intentos totales), sólo `429`/`5xx` en `GET` | Nunca se reintenta un `POST` que crea algo: eso duplica escrituras. |
| **Backoff** | respetar `Retry-After`; si no viene, `2 s → 8 s` (×4) con jitter ±20 % | El jitter evita que dos procesos sincronicen sus reintentos. |
| **Aborto** | 3.er `429` en una consulta, o `Retry-After > 60 s` | Se aborta la consulta, se reporta «throttling persistente» y la sesión queda **15 min** sin llamadas. |
| **Caché** | **ninguna** de contenido por defecto | Sólo metadatos de sesión en memoria (token, `links`). La caché de resultados **depende del ToU, que aún no está leído**: no se implementa a ciegas. Si el ToU la permite, TTL ≤ 24 h, con purga y sin datos de vivos. |
| **Logs** | url **sin query**, `status`, `ms`, `intento`, `request_id` | Cero tokens, cero cabecera `Authorization`, cero cuerpos de respuesta. |

### B.4 · Qué se implementa ya y qué no

**No implementado, y por qué:** el cliente depende de **enmendar G1** (la norma «sin FamilySearch») y
de que Jeremy lea el ToU. Implementarlo antes sería escribir código que la propia gobernanza prohíbe
ejecutar. Entrego diseño, no código que no se puede usar.

**Implementable ya, sin tocar G1** (porque no hace ninguna petición):

1. `politica_endpoints.py` + `endpoints_permitidos.json` congelado a mano (los endpoints conocidos) +
   las pruebas de B.2 que **no** requieren red. Es datos y validación pura.
2. Retirar/deprecar el conversor muerto (A.2).
3. Las pruebas del contrato de eventos (A.3), en el repo de genealogía.

**Orden de pasos propuesto:**

| Paso | Dueño | Entregable |
| :--- | :--- | :--- |
| 1 | `arquitecto-ecosistema` | ADR «candado por endpoint» + enmienda G1 acotada (sólo *User Tree* propio, sólo ancestros, sin imágenes). |
| 2 | `programador` | `politica_endpoints.py` + JSON congelado + pruebas sin red. Mergeable sin G1. |
| 3 | `programador` | `cliente_familysearch.py` con transporte inyectable + topes de B.3 + transporte falso. Mergeable sin red y sin credenciales. |
| 4 | — | Cableado real (OAuth2+PKCE) **sólo** tras ToU leído por Jeremy. |
| 5 | `programador` | Reducir `validar_comando_o_script` a lo que sí sirve (bloquear `gen.py`), dejando el candado de red al cliente. Hoy es un candado de texto que da falsa seguridad. |

---

## Parte C — Uso ideal de la API cumpliendo los ToS

### C.1 · Patrón de cliente recomendado

- **Autorización:** OAuth2 *Authorization Code* + **PKCE**, interactivo **una sola vez**. El refresh
  token se guarda **fuera del repo**, con el mismo patrón que ya usa `src/core/config_llaves.json`:
  ruta relativa al perfil + archivo por propósito, y el valor viaja **sólo en el entorno del proceso
  hijo** (nunca en la línea de comandos, el ledger, los metadatos ni los logs).
- **Token:** en memoria; refresco **60 s antes** de expirar; si el refresh falla → se aborta la
  consulta y se pide re-autorización. Nunca se reintenta en bucle.
- **Un cliente, un hilo.** Cero paralelismo (B.3).
- **Reintentos:** sólo `429`/`5xx` en `GET`. Un `POST` que crea algo no se reintenta jamás.
- **Caché:** ninguna por defecto. Si el ToU la permite: TTL ≤ 24 h, con purga y sin datos de vivos.
- **Logs sin secretos:** url sin query, `status`, `ms`, `intento`, `request_id` de la API. Cero
  `Authorization`, cero cuerpos.
- **Redacción:** el ToU y las credenciales no se citan en bitácoras ni logs; se referencia la ruta del
  runbook (`shared/RUNBOOK_LLAVES_POR_PROPOSITO.md`).
- **Apagado seguro:** un `--dry-run` que imprime **qué pediría** y no pide nada. Es el modo por
  defecto mientras el ToU no esté leído.

### C.2 · Qué se puede automatizar hoy sin API, y qué necesita API

**Hoy, sin API** (es donde está el 90 % del valor, y ya hay piezas):

| Tarea | Estado |
| :--- | :--- |
| Exportar el `.ged` al JSON web | Ya existe (`exportar_arbol_web.py`); falta el contrato de pruebas de A.3. |
| Validar el esquema del JSON | Falta (prueba 2 de A.3). |
| Detectar duplicados y homónimos | Falta. Es aritmética de nombres/fechas, sin red. |
| Lista de «pendientes de acta» | Falta. |
| Normalizar fechas difusas | Falta en `ontologia.py` (A.4). |
| Índice de personas por rama | Falta. |
| Detectar conflictos (2-3 `BIRT`) | Falta (A.5). |
| Nombre de archivo propuesto | **Ya existe** (`PropuestaActa.validar_nombre_archivo`). |
| Preparar la lista de búsquedas (persona + año + lugar) | Falta; es sólo texto. |

**Necesita API:** leer el *User Tree* propio desde FamilySearch y, si el ToU lo permite, consultar el
árbol público para sugerencias. Nada más.

La consecuencia práctica: **casi todo lo que Jeremy quiere automatizar no necesita la API**. Preparar,
validar, deduplicar y priorizar se puede hacer hoy, sin credenciales y sin riesgo de ToS.

### C.3 · Qué NO debe automatizarse nunca, ni con API

1. **Leer actas e imágenes.** Qué dice un documento lo decide una persona. El OCR/LLM **propone**;
   nunca adjudica. `marcar_inferencia_ia` (`ontologia.py:81-84`) ya impide que una propuesta de IA
   tenga QUAY 3: es la regla correcta y no se toca.
2. **Decidir adjudicaciones:** fusionar personas, aceptar un homónimo, corregir una fecha, elegir
   entre dos `BIRT` en conflicto (A.5). Maker-Checker + HITL, que ya es la arquitectura del grafo
   (`grafo_genealogia.py`: nodos `auditor` y `aprobacion`).
3. **Publicar personas vivas o con `RESN privacy`.** Ni con API, ni sin ella.
4. **Saltarse el throttling:** paralelizar, rotar credenciales, usar proxies. Es la vía más rápida a
   que la cuenta se cierre y a incumplir el ToU.
5. **Scraping** del sitio, del buscador o del visor de imágenes (ya prohibido en la ontología §4).

**Nota honesta sobre el ToU:** sin el texto leído no puedo afirmar que este diseño lo cumpla. Lo que
sí puedo afirmar es que está construido para que **el peor caso sea «pide poco»**: topes bajos, cero
paralelismo, cero caché, cero imágenes, `--dry-run` por defecto. Si el ToU resulta más permisivo,
aflojar un tope es un cambio de una línea; si resulta más estricto, ya estamos por debajo.

---

## Evidencia de la sesión

| Comprobación | Comando | Resultado |
| :--- | :--- | :--- |
| Línea base completa | `.venv\Scripts\python.exe -m pytest -q` | **1312 passed, 10 skipped** en 67.31 s |
| Genealogía | `pytest -q src/systems/genealogia` | **47 passed** en 1.58 s |
| Estilo | `python -m ruff check .` | `All checks passed!` |
| Secretos | `python -m src.systems.radar.audit_secrets` | RC=0, «No se encontraron secretos evidentes» |
| Índice de documentos | `python -m src.core.gen_indice_docs --check` | `INDICE.md OK (97 documentos con ficha, 32 excluidos)` |
| Bug del conversor | `python logs/prueba_conversor_prog.py` | `individuos parseados: 0 (esperado 2)` |
| Límites de ontología | `python logs/prueba_conversor_prog.py` | CHR/BURI/OCCU/RESI rechazados; `ABT 1850` rechazada; `Persona` sin campo de privacidad |
| Rama | `git branch --show-current` | `feat/enrutamiento-validacion-usuario` — **no es `semana2`** |

## Archivos tocados

| Archivo | Tipo |
| :--- | :--- |
| `docs/bitacora_cline/45_eventos_arbol_candado_api.md` | **Nuevo** (este documento) |
| `logs/diag_eventos_prog.py` | Temporal de diagnóstico (no borrado; el despachador lo limpia) |
| `logs/prueba_conversor_prog.py` | Temporal de diagnóstico (no borrado) |
| `logs/tmp_muestra_prog.ged` | Muestra GEDCOM sintética de 360 bytes (no borrada) |
| `logs/pytest_prog_full.txt`, `logs/pytest_prog_full_err.txt` | Salida de la línea base |

**Ningún archivo de código fue modificado.** No hay `git add` ni commit: la rama no es `semana2`.
No se tocó el `.ged`, ni `shared/db/**`, ni el SSOT, ni se abrió `.env`.

**Revisión con agy: omitida, y lo digo.** El paso 4 del circuito existe para revisar un **diff de
código** antes de commitear. Aquí no hay diff de código (cero archivos `.py` tocados) ni commit, porque
la rama no es `semana2`. Correr agy sobre un diff vacío gastaría presupuesto sin revisar nada. No
falseo la evidencia: cuando el despachador aplique el diff de A.2, ese commit sí debe pasar por agy.


## Pendientes y handoffs

1. **Rama.** El despachador decide si esta bitácora va a `semana2`. Si se commitea, hay que correr
   `python -m src.core.gen_indice_docs` para regenerar el `INDICE.md` raíz (no está en mi frontera).
2. **Verificación del `.ged`.** Alguien con `GENEALOGIA_ROOT` disponible debe confirmar los conteos
   (BIRT 118, CHR 25, DEAT 35, BURI 6, OCCU 17, RESI 3, MARR 18; 42 fechas difusas + 1 sin año; 9 con
   `RESN privacy`). Yo no pude.
3. **`exportar_arbol_web.py` no está en este repo.** Las 8 pruebas de A.3 hay que escribirlas donde
   vive ese archivo, y ese repo es de `programador` por la matriz de roles: es un encargo aparte.
4. **`ONTOLOGIA.md` §3** debe actualizarse si se alinea `ontologia.py` (es de `documentador`).
5. **ADR + enmienda G1** para el cliente de FamilySearch (es de `arquitecto-ecosistema`). Sin eso, la
   Parte B se queda en diseño.
6. **ToU**: Jeremy debe leerlo. Todo el diseño de la Parte C está calibrado para el caso más
   restrictivo, así que no bloquea el trabajo de preparación (C.2), que es el que rinde hoy.
7. **Fuera de alcance, detectado al pasar:** `test_guardrails_genealogia.py:21,28` usa rutas de unidad
   hardcodeadas (`H:/test.gdoc`, `H:/arbol.ged`), lo que contradice la regla de la ontología §4. No lo
   toco: no es de este encargo, pero conviene arreglarlo.







