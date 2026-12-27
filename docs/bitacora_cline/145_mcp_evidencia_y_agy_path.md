---
tipo: bitacora
estado: historico
fecha: 2026-12-27
tema: Evidencia del despacho MCP y PATH de agy
resumen: El despacho sincrono (MCP) deja su evidencia en `logs/` como `--detach` y el resumen recupera `respuesta` y `ruta_cierre`; agy se resuelve igual en el script y en el despliegue, con PATH idempotente.
---

# 145 — Evidencia del despacho MCP y PATH de agy

**Rol:** `programador`. **Nivel:** 1 (autónomo). **Dueño:** `programador`.
**Encargo:** `logs/encargo_programador_mcp_evidencia_agy_path.md`. **Sin commit y sin push** (lo pide
el encargo; `semana2` sigue congelada y el árbol venía sucio de otra sesión).

## A) El despacho por MCP perdía la respuesta y la evidencia

Causa confirmada en el código, no supuesta:

1. `src/core/runner.py` (rama `detach=False`, la que usa el MCP) escribía en
   `tempfile.mkdtemp(prefix="ecosistema_deleg_sync_")` y **borraba el directorio** en el `finally`:
   `deleg_<tag>.out.json` / `.cierre.json` / `.meta.json` no existían en `logs/` (incidente
   `db1dd563afde`: `estado: completado`, 28 iteraciones, 3059 output tokens y `respuesta: null`).
2. `cerrar_y_armar_resultado_sync()` nunca devolvía `salida`/`error`, así que
   `mcp_despacho._resolver_ruta_cierre()` no tenía de dónde calcular `ruta_cierre`.
3. `_extraer_texto_stdout()` solo entendía `run_result.text` / `done.text`. **agy no emite esos
   eventos**: emite `content_start|content_update|content_end` con el texto en `accumulated`
   (verificado en `logs/deleg_824203db9ad6.out.json`), así que un dictamen completo de agy daba
   `respuesta: null` aunque la evidencia existiera.

Arreglo:

- `proceso_hijo.rutas_evidencia()` (nueva, única fuente): `ruta_logs_delegacion()` +
  `deleg_<tag>.out.json` / `.err.txt` y limpieza de los hermanos (`cierre`/`tope`/`iteraciones`/
  `tiempo`) de un reintento con el mismo tag. La usan **los dos** caminos (síncrono y `--detach`),
  que antes duplicaban esa lógica.
- `runner.py`: la rama síncrona ya no usa `tempfile`/`shutil` (imports fuera) y añade
  `resultado["salida"]`/`resultado["error"]`, de donde el resumen MCP saca `ruta_cierre`.
  Con el nombre de `--detach`, `--monitor "<salida>" --estado` y `cerrar_despacho` funcionan igual.
- `mcp_despacho.py`: `_extraer_texto_stdout()` acumula también `content_*` de agy y, como último
  recurso, texto plano; `_texto_de_salida()` lee la cola del archivo de evidencia si el resultado no
  trae `stdout`; `_cierre_de_evidencia()` lee `deleg_<tag>.cierre.json` si el resultado no trae
  `cierre`. `respuesta`/`ruta_cierre` se devuelven también cuando `completado` es false; el único
  caso que sigue sin respuesta es `procedencia_rechazada` (secreto, comportamiento previo).

No se tocó el camino `--detach` (solo se factorizó su cálculo de rutas), ni el lock del workspace,
ni la idempotencia, ni la forma del resumen.

## B) agy: PATH del usuario y detección

- `scripts/revisar_con_agy.ps1`: nueva función `Resolver-Agy` que reutiliza
  `roles_repo.encontrar_agy()` (vía `.venv`), luego `Get-Command agy` y por último
  `%LOCALAPPDATA%\agy\bin\agy.exe`; se usa **antes** de declarar `SIN_EJECUCION` y antes de pedir
  sesión/cuota. `-Estado` ahora distingue "no hay nada lanzado" de "agy no está instalado"
  (código 2 con el motivo explícito). Código 8 queda reservado a parámetros/git/script: ya no puede
  salir por un `agy` instalado fuera del PATH.
  **Evidencia real:** `encontrar_agy()` devuelve
  `C:\Users\jeremy.villanueva_bl\AppData\Local\agy\bin\agy.exe` (v1.6.4) y el PATH del registro del
  usuario **ya** contenía `%LOCALAPPDATA%\agy\bin`; el PATH del shell de esta sesión no, que es lo
  que hacía creer que faltaba.
- `src/core/despliegue_ambiente.py`, dos pasos nuevos en `--check` (solo lectura):
  `agy_exe` (localiza el ejecutable con `roles_repo.encontrar_agy`, **informativo**: sin agy se
  despacha por openrouter y no debe tumbar el veredicto) y `agy_en_path` (lee el PATH **del
  usuario** de `HKCU\Environment` con `winreg`, nunca del shell). `--aplicar` añade
  `%LOCALAPPDATA%\agy\bin` al PATH del usuario **idempotente**: compara entradas normalizadas
  (comillas, barra final, mayúsculas y la marca `%LOCALAPPDATA%` sin expandir cuentan como la misma),
  agrega al final sin reordenar, escribe conservando el tipo de registro y notifica con
  `WM_SETTINGCHANGE`. La ruta del perfil se deriva de `Path.home()`: este módulo no lee variables
  del shell.
  Los pasos informativos se imprimen como `[AVISO]` y no cambian el `rc`; el resumen los lista aparte.
  El PATH no se escribe en ningún archivo de `logs/`.

## C) Pruebas

- `src/core/test_mcp_despacho.py` (+3): `_extraer_texto_stdout` con eventos `content_*` de agy;
  despacho síncrono con hijo simulado (Popen doble que escribe JSONL, sin `cline-cli`) que deja
  `deleg_<tag>.out.json` + `.cierre.json` + `.meta.json` en el directorio de logs y devuelve
  `respuesta` y `ruta_cierre` existentes; y el mismo caso con `rc=1` (`completado: false`) donde
  `respuesta` y `ruta_cierre` siguen llegando.
- `src/core/test_despliegue_ambiente.py` (+5): fixture `autouse` que **nunca** toca el registro real
  (lectura/escritura y localizador de agy en memoria); sin agy el `--check` sigue verde y avisa;
  detecta `agy` fuera del PATH y lo reconoce con mayúsculas/orden distintos; `--aplicar` agrega una
  sola vez y la segunda pasada no reescribe; sin agy no se toca el PATH; idempotencia y conservación
  de lo previo en `agregar_al_path`/`directorio_en_path`.

## D) Evidencia (hora Lima)

```
pytest src/core/test_mcp_despacho.py src/core/test_despliegue_ambiente.py -q  ->  30 passed
pytest -q  ->  1409 passed, 10 skipped, 1 failed (test_barrera_comandos::test_latencia_hook_rapido,
              501.6/540.3/555.4 ms frente al umbral de 500 ms; flaky de latencia ya avisado en el
              encargo: ese archivo solo -> 134 passed, incluido el mismo test)
ruff check .  ->  All checks passed!
despliegue_ambiente --check  ->  verde (agy_exe OK, agy_en_path OK: ya estaba en el PATH del usuario)
despliegue_ambiente --aplicar  ->  verde; agy_path: "sin cambios ... ya estaba en el PATH del usuario"
                                  (una sola entrada `%LOCALAPPDATA%\agy\bin` en el PATH del usuario)
gen_indice_bitacora --check  ->  INDICE.md OK (60 bitacoras)
gen_indice_docs --check  ->  INDICE.md OK (104 documentos con ficha)
memoria_check --check  ->  Memoria OK (INDICE.md=63/150, AGENTS.md=39/120)
```

## E) Revisión con agy y bloqueo encontrado (arreglado)

- `-EnSegundoPlano` + `-Estado` devolvió **código 8**: `& git` no existía en el PATH del shell
  (`ejecucion.log`: "El término 'git' no se reconoce..."). `src/core/git_bin.ruta_git()` sí lo
  resuelve (`C:\Program Files\Git\cmd\git.exe`), así que se añadió `Resolver-Git` con el mismo
  patrón y todas las llamadas pasan a `& $git`.
- Segundo tropiezo, del propio parche: `& $py -c '...print(x or "")'` **llegaba roto** a Python
  (PowerShell 5.1 destroza las comillas dobles al pasar argumentos a un ejecutable nativo), de ahí
  que `Resolver-Git`/`Resolver-Agy` dijeran "no está". Ahora el one-liner imprime sin comillas y se
  normaliza `None` -> vacío. Verificado: `-SinAgy` ya arma el diff y audita ("Diff limpio").
- Con el script desbloqueado, la revisión de ESTE árbol sale **código 9** (diff de 839 932
  caracteres contra `origin/semana2`): el árbol trae los cambios de otra sesión y el encargo prohíbe
  commitear, así que no hay forma de aislar mis archivos con `-Excluir`. No se falsifica la revisión.

## F) Pendiente

- Commit local y push: fuera de alcance por el encargo.
- `scripts/revisar_con_agy.ps1` solo tiene `-Excluir`: falta un `-Incluir` (pathspecs) para poder
  revisar un subconjunto cuando el árbol viene sucio de otra sesión.
- `test_barrera_comandos.py::test_latencia_hook_rapido` (umbral 500 ms) es flaky con la máquina
  cargada: conviene subir el margen o medir en reposo. No se maquilló.
