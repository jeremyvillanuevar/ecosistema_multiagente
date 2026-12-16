---
tipo: bitacora
estado: vigente
fecha: 2026-12-15
tema: Encargo 36g (S2.31) — llaves de OpenRouter por proposito
resumen: Llaves de OpenRouter por proposito (diario y pruebas-juez): perfil de Cline por proposito, variable heredable, fail-closed sin llave, juez y evals con la llave de pruebas; FinOps suma todas.
---

# Encargo 36g — S2.31 / NAYF-15: llaves de OpenRouter por proposito

Fecha: 15-dic-2026 (Lima). Rama `semana2`. Autor: `programador`.

## Objetivo

Separar la llave de OpenRouter del banco de evaluacion y del juez de la llave del trabajo diario:
Jeremy aprobo `eco-pruebas-juez` (US$ 1/mes) para pruebas, evals y juez. El trabajo diario sigue con
`eco-uso-manual`, la guardada en el perfil por defecto de Cline.

## Que se construyo

1. **`src/core/config_llaves.json`**: mapa `uso -> proposito` y ficha de cada proposito con rutas
   RELATIVAS a `%USERPROFILE%` (`.cline-perfiles\pruebas-juez` y `.cline-keys\pruebas-juez.env`).
   Sin rutas absolutas con usuario y sin valores de llave.
2. **`src/core/llaves_proposito.py`**: resolucion del proposito (explicito > `ECOSISTEMA_PROPOSITO_LLAVE`
   > `diario`), lectura del archivo de llaves, `--config` del comando y preparacion del entorno del
   hijo (`OPENROUTER_API_KEY` del archivo, `CLINE_DATA_DIR`, fuera `CLINE_PROVIDER_SETTINGS_PATH` y
   `CLINE_DIR`, proposito marcado para los nietos). El valor de la llave no sale del modulo.
3. **Despacho**: `lanzar_agente_rol(proposito=...)` y `--proposito` en `src.core.delegacion`;
   `lanzar_sesion_raiz(proposito=...)` y `--proposito` en `src.core.sesion_raiz`. El vigilante de
   presupuesto recibe el entorno **sin** la credencial (`sin_llave`).
4. **Evals y juez**: `comando_despacho` agrega `--proposito pruebas-juez`, `env_limpio(proposito=...)`
   marca la variable heredable y `juez.obtener_api_key()` lee solo el archivo de pruebas-juez (no el
   entorno ni el `.env` del repo).

## Mecanismo (por que `--config` y no la variable sola)

Verificado por Nexo en cline-cli 3.0.76 (humo del 15-dic 22:34): prioridad de la llave
`-k` > llave guardada en `providers.json` > variable `OPENROUTER_API_KEY`. Con el perfil por defecto
la llave guardada gana, asi que la variable sola no sirve. Se apunta a un perfil por proposito
(`--config`, fuera del repo, SIN llave guardada) y la llave viaja solo en el entorno del hijo. No se
usa `-k` (guardaria la llave) ni `--data-dir` (activaria el sandbox).

## Regresion del proposito diario

El proposito `diario` no agrega argumentos (`aplicar_a_comando` devuelve la MISMA lista) ni modifica
el entorno (`entorno_con_proposito` devuelve el mismo dict). Lo prueban dos candados:
`test_despacho_diario_usa_el_mismo_comando_y_entorno_que_antes` compara el comando con
`construir_comando(...)` y el entorno con `entorno_hijo(profundidad)`, y
`test_proposito_diario_no_agrega_argumentos` / `test_entorno_diario_no_se_modifica`.

## Fail-closed

Con `pruebas-juez`, si falta el archivo, esta vacio o no define `OPENROUTER_API_KEY`, el despacho
**no se lanza** (`LlavePropositoError`; rc 6 en las CLI) y el mensaje nombra el proposito y la ruta,
nunca el valor. Un proposito desconocido tambien es error. Nunca se cae en silencio a la llave por
defecto. `--dry-run` muestra el comando con su `--config` sin leer la llave.

## FinOps

La alerta mensual sigue contando todas las llaves: `finops_log` no tiene columna de llave,
`notificador_telegram.verificar_finops()` y `etapa2_analista_openrouter` suman el mes completo y el
cierre espeja el costo real de cada despacho (`sistema='agentes'`). `presupuesto reporte` suma ledger
+ `finops_log` sin filtrar por llave. **Conclusion: no habia nada que corregir**; el saldo es
compartido por la cuenta y las dos llaves se suman en el mismo total.

## Pruebas (todas hermeticas)

- `src/core/test_llaves_proposito.py` (33 pruebas): config y mapa de usos, resolucion y herencia del
  proposito, proposito desconocido, lectura del archivo (comentarios, comillas, vacio, sin la
  variable, ausente), comando (`--config` solo en pruebas-juez), entorno (llave/`CLINE_DATA_DIR`,
  fuera `CLINE_PROVIDER_SETTINGS_PATH`/`CLINE_DIR`, padre intacto), regresion del diario, fail-closed
  sin proceso, vigilante sin credencial, llave ausente del resultado/ledger/metadatos/logs y rc 6 de
  las CLI.
- `src/systems/evals/test_juez.py`: `obtener_api_key` lee el archivo de pruebas-juez, **ignora** la
  `OPENROUTER_API_KEY` del entorno y falla con mensaje claro si el archivo falta o esta vacio.
- `src/systems/evals/test_clon.py`: `env_limpio(proposito=...)` marca la variable y
  `despachar_en_clon` propaga `--proposito pruebas-juez`.
- `src/systems/evals/test_ejecutar_evals.py`: `comando_despacho` usa el proposito de pruebas y
  `--solo-ruteo` no toca ninguna llave.

Ninguna prueba lee una llave real, lanza `cline-cli` ni toca `~/.cline`: `%USERPROFILE%` se
monkeypatchea a `tmp_path` y el archivo de llaves es de mentira.

## Verificacion de cierre

- `pytest -q` completo: 802 passed, 1 skipped (el unico `error` de teardown de la primera pasada fue
  el guard de `conftest.py` detectando la escritura de un despacho REAL en paralelo
  —`arquitecto-ecosistema`, 22:44—, no de estas pruebas).
- `ruff check .`: All checks passed.
- `python -m src.systems.radar.audit_secrets`: sin hallazgos.
- `python -m src.core.candado_ssot --check`: SSOT intacto (no se toco `config_roles_modelos.json`).
- `python -m src.core.gen_indice_docs --check`: indice de documentos al dia.

## Pendientes / notas

- El perfil `%USERPROFILE%\.cline-perfiles\pruebas-juez` y el archivo de llaves los creo Nexo en la
  laptop; el repo solo guarda las rutas relativas.
- Las pruebas de modelos en clones desechables no tienen script propio: el procedimiento con
  `--proposito pruebas-juez` queda documentado en `shared/RUNBOOK_LLAVES_POR_PROPOSITO.md`.
- Los propositos nuevos se agregan editando `config_llaves.json` (proposito + uso), sin tocar codigo.

## Cierre 36h (S2.31)

- El despacho 36g se detuvo por tope de costo con la implementacion hecha y sin commit; el 36h
  retomo el arbol tal cual (sin reimplementar nada).
- Se acortaron los `resumen` YAML de esta bitacora y de `shared/RUNBOOK_LLAVES_POR_PROPOSITO.md`
  a menos de 190 caracteres y se regenero `INDICE.md` con `python -m src.core.gen_indice_docs`
  (`--check` en verde: 63 documentos con ficha, 31 excluidos).
- Pruebas: `pytest -q src/core/test_gen_indice_docs.py src/core/test_llaves_proposito.py
  src/systems/evals` -> 116 passed; `ruff check .` -> All checks passed;
  `audit_secrets` -> sin hallazgos.
- Commit local en `semana2`: "36g_S2.31: llaves de OpenRouter por proposito (NAYF-15)". Sin push.
