---
tipo: bitacora
estado: vigente
fecha: 2026-12-31
tema: Cierre del hueco de fronteras de escritura en los despachos
resumen: El rol viaja siempre en el entorno del hijo (agy y cline) y el --settings de agy deja de conceder write_file(.) para derivar allow/deny literales del SSOT por rol, con pruebas.
---

# Cierre del hueco de fronteras de escritura en los despachos

- **Nivel:** 1 (autónomo). **Dueño:** `programador`. **Fecha:** 31-dic-2026 (America/Lima, UTC-5).
- **Hallazgo (medido hoy):** dos fugas de la matriz de fronteras por rol en los despachos.
  1. `bolsas_motores.preparar_ejecucion()` construía el entorno con `entorno_hijo(profundidad)` sin
     `rol=agent_id`; como `runner.py` siempre recibe ese `env`, su fallback
     `entorno_hijo(profundidad, rol=agent_id)` nunca aplicaba y `ECOSISTEMA_ROL_ACTUAL` no llegaba
     al hijo (también en despachos `cline`). Sin esa variable el hook `PreToolUse`
     (`barrera_comandos` → `fronteras_roles`) no aplica ninguna frontera.
  2. Los despachos `agy` no pasan por el hook de Cline: solo aplican `--settings`, y concedían
     `write_file(.)` (todo el repo) con denegaciones literales sueltas.
- **Prueba real del hueco:** un despacho de `investigador-ia` (agy) creó
  `src/core/_marcador_frontera_tmp.py` (ruta prohibida por su `no_escribe_en: src/**/*.py`) con
  `RESULTADO_ESCRITURA: permitida — Created file.` El marcador ya fue borrado.

## Cambios

1. **Propagación del rol** (`src/core/bolsas_motores.py`): `preparar_ejecucion()` usa
   `entorno_hijo(profundidad, rol=agent_id)`. No cambia la semántica de profundidad ni `MAX_DEPTH`
   (el hijo sigue recibiendo `profundidad + 1`). `monitor._lanzar_vigilante` sigue sin rol a
   propósito: es el vigilante de presupuesto, no un hijo despachado que edite archivos.
2. **`--settings` de agy por rol** (`src/core/politica_escritura_agy.py`, nuevo; lo aplica
   `src/core/roles_repo.py`):
   - `politica_escritura_agy.politica_write_file(rol)` deriva `(allow, deny)` **literales** de la
     matriz del SSOT (leída en solo lectura a través de `fronteras_roles`). Fail-closed: un rol que
     no está en el SSOT no obtiene política (`PoliticaNoConstruibleError`), nunca un allow genérico.
   - `roles_repo` descarta **todo** `write_file(...)` del allow base y lo reemplaza por el allow del
     rol; agrega al deny las traducciones de `no_escribe_en` y de `nivel_2_en` (Nivel 2 queda
     denegado en headless) y conserva las denegaciones previas (`.env*` descubiertos por nombre,
     `shared/db`, `src/core/config_roles_modelos.json`, `SKILL.md` sellados) y las de comandos.
   - Módulo aparte (no dentro de `roles_repo` ni de `fronteras_roles`) para respetar el límite de
     500 líneas por módulo del despacho (`test_delegacion.test_ningun_modulo_del_despacho_supera_500_lineas`).
   - `config_bolsas_motores.json`: se elimina el `write_file(.)` de la config base (queda como
     documentación de que la escritura la concede el SSOT) y se rechaza `write_file(*)`.
3. **CLI de apoyo:** `python -m src.core.politica_escritura_agy --rol <rol>` imprime las rutas
   literales derivadas (diagnóstico reproducible, US$0).

## Traducción de globs a rutas literales

Hecho medido hoy con pruebas directas en agy 1.6.4: `write_file(<directorio literal>)` en allow
permite crear dentro del directorio y sus subdirectorios y no permite fuera; en deny bloquea el
subárbol; `write_file(<archivo literal>)` permite exactamente ese archivo; **los globs no funcionan
ni en allow ni en deny** (`probe/**`, `probe/*`, `probe/*.txt`). Precedencia Deny > Ask > Allow.

| Glob del SSOT | Traducción literal |
| :--- | :--- |
| `dir/**` | el directorio `dir` (allow o deny; cubre subdirectorios) |
| `dir/**/*.ext` | allow del directorio `dir` + deny de los archivos existentes bajo `dir` que no casan con `*.ext` |
| `dir/*.ext` | allow del directorio `dir` + deny de los archivos existentes directamente en `dir` que no casan con `*.ext` |
| `a/*/b.md` | un literal `a/<x>/b.md` por cada directorio existente que casa |
| `*.ext` (cualquier carpeta) | no se concede en allow; en deny se niegan los archivos existentes que casan **dentro de las rutas alcanzables** del rol |
| archivo literal | ese archivo |

Solo se niega lo que cae dentro de rutas alcanzables: fuera de ellas agy no escribe nada que no
esté en allow, y negar el árbol completo podría romper un allow legítimo (p. ej. `control-costos`
tiene `src/systems/radar/reportes/**` permitido y `src/**/*.py` prohibido).


## Riesgos residuales (documentados, no silenciosos)

1. **Archivo NUEVO con extensión no prevista dentro de un directorio concedido**: `src/**/*.py`
   concede el directorio `src` y deniega los archivos existentes que no son `.py` (63 reglas hoy),
   pero un archivo nuevo `src/.../nuevo.json` quedaría permitido. Mismo caso en `dir/*.ext`
   (`shared/*.md` de `documentador`) y en los `*.ext` de "cualquier carpeta": el `*.ged` de
   `admin-genealogia` es Nivel 2 y queda denegado para lo existente, pero un `.ged` NUEVO dentro de
   `logs/` seguiría siendo posible.
2. **Bytecode** (`__pycache__/*.pyc`) no se enumera: son artefactos generados sin fuente de verdad.
3. **`agy` no tiene hook**: esta política es la única barrera del motor `agy`; el hook `PreToolUse`
   sigue cubriendo el motor `cline` (y ahora con el rol siempre presente).
4. **Tope de reglas**: `LIMITE_REGLAS_WRITE_FILE = 200` por rol y `_LIMITE_REGLAS_DINAMICAS = 200`
   para el `--settings` completo (límite de línea de comandos de Windows). Hoy el rol más cargado
   (`programador`) usa 6 allow + 71 deny. Si un rol lo excede, la construcción falla de forma
   segura: nunca omite una protección ni recorta el deny.


## Verificación (evidencia ejecutada)

- `pytest src/core/test_fronteras_escritura_agy.py -q` → 46 passed.
- `pytest src/core/test_fronteras_escritura_agy.py src/core/test_bolsas_motores.py -q` → 79 passed.
- `pytest src/systems -q` → 334 passed.
- `pytest src/core/test_delegacion.py -q` → 107 passed (incluye el límite de 500 líneas por módulo
  del despacho, que obligó a sacar la política a `src/core/politica_escritura_agy.py`).
- `pytest -q` (suite completa, en segundo plano) → **1635 passed, 1 skipped** (124,83 s).
- `ruff check .` → All checks passed.
- `python -m src.core.gen_indice_bitacora --check` → INDICE.md OK (66 bitácoras).
- `python -m src.core.gen_indice_docs --check` → INDICE.md OK (126 documentos con ficha).
- `python -m src.systems.radar.audit_secrets` → «No se encontraron secretos evidentes».
- `python -m src.core.candado_ssot --check` → `ok: true` (SSOT y sello intactos: no se editaron).
- `python -m src.core.fronteras_roles --check` → Matriz de fronteras OK (9 roles).
- `python -m src.core.politica_escritura_agy --rol programador` → 6 allow + 71 deny (≈3,6 KB de
  JSON, muy por debajo del límite de línea de comandos de Windows).

## Archivos

- `src/core/politica_escritura_agy.py` (nuevo: traducción literal de la matriz + aplicación por rol
  + CLI `--rol`).
- `src/core/roles_repo.py` (aplica la política por rol en `--settings`; rechaza `write_file(*)`).
- `src/core/bolsas_motores.py` (propagación de `ECOSISTEMA_ROL_ACTUAL` en el entorno del hijo).
- `src/core/config_bolsas_motores.json` (sin `write_file(.)`).
- `src/core/test_fronteras_escritura_agy.py` (nuevo, 46 pruebas).
- `src/core/test_bolsas_motores.py` (prueba de deny dinámico actualizada al cambio).
- `src/core/test_llaves_proposito.py` (la regresión del entorno del hijo ahora exige el rol).
- `docs/bitacora_cline/55_hueco_fronteras_escritura_agy.md` (esta bitácora) e índice regenerado.

Sin commit ni push: la publicación la hace la raíz con `scripts/push_rama_pc.ps1`.

