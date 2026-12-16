---
tipo: bitacora
estado: vigente
fecha: 2026-12-16
tema: F5-F6 por_rol 8/8 y lector de precios del SSOT
resumen: por_rol explicito para los 8 roles con prueba de paridad y modulo src/core/precios_ssot.py para leer y validar _precios_modelos del SSOT.
---

# Encargo 36r — S2.36: F5-F6, `por_rol` para los 8 roles, lector y validación de precios del SSOT

Fecha: 16-dic-2026 (Lima). Rama `semana2`. Autor: `programador` (respaldo agy).
Directorio de trabajo: `C:\Proyectos\Ecosistema_Multiagente`.

## 1. Alcance y restricciones cumplidas

- No se modificaron `src/core/config_roles_modelos.json` ni `src/core/ssot_gobernanza.json` (la edición y sellado del bloque `_precios_modelos` queda para el hijo `arquitecto-ecosistema` despachado).
- No se cambiaron modelos de rol, topes existentes, `tope_usd_por_flujo`, `SKILL.md`, `ECOSISTEMA_DELEGATION_DEPTH` ni `MAX_DEPTH`.
- El costo real del ledger y del control de presupuesto sigue saliendo exclusivamente de `usage` (sin acoplar al lector de precios).

## 2. Qué se construyó

1. **`por_rol` completo para los 8 roles (`src/core/config_presupuesto.json`):**
   - Se añadieron las 6 entradas explícitas faltantes (`despachador`, `documentador`, `investigador-ia`, `control-costos`, `consulta-genealogia`, `asistente-escritorio`) con el mismo valor que heredaban de `_otros`: `{"tope_usd": 0.05, "max_iteraciones": 60}`.
   - Se conservan sin cambios `programador` (`0.12` / `120`), `arquitecto-ecosistema` (`0.08` / `100`), `tope_usd_por_flujo` (`0.20`) y `_otros` como red de seguridad.

2. **Prueba de paridad (`src/core/test_presupuesto.py`):**
   - `test_por_rol_tiene_paridad_exacta_con_los_roles_del_ssot` verifica que `set(por_rol) - {"_otros"}` coincide exactamente con los 8 roles del SSOT.
   - `test_rol_nuevo_en_ssot_sin_entrada_en_por_rol_falla_paridad` verifica con un doble del SSOT que agregar un rol sin entrada en `por_rol` rompe la paridad.

3. **Lector y validador de precios del SSOT (`src/core/precios_ssot.py`):**
   - Lee el bloque opcional `_precios_modelos` del SSOT y funciona tanto **antes** del sellado (sin bloque) como **después** (con bloque).
   - API pública: `cargar_precios()`, `precio_modelo(model, valle=False)`, `costo_estimado(model, tokens_input, tokens_cache, tokens_output, valle=False)` y `validar_precios()`.
   - Soporta tarifas pico/valle (`usd_por_millon` y `usd_por_millon_valle`) para `deepseek-flash`.
   - CLI `python -m src.core.precios_ssot --listar` y `--check`: si `_precios_modelos` no existe aún, `--check` informa `sin precios en el SSOT` y sale con `0`; si existe y tiene algún error (modelo usado en roles o `_tiers` sin precio, precios negativos/booleanos/no numéricos, `provider` incoherente, `fuente` o `fecha_verificacion` ausente/inválida, `verificado` no booleano), sale con `2`.

4. **Pruebas con dobles (`src/core/test_precios_ssot.py`):**
   - Cobertura con `tmp_path` y dobles del SSOT: lector sin bloque, bloque válido con CLI `--check`/`--listar`, precio negativo o booleano, modelo usado en rol o tier sin precio, metadatos inválidos, `deepseek-flash` pico/valle, `costo_estimado` y compatibilidad con el SSOT actual del repositorio.

5. **Documentación y estado:**
   - Bitácora `docs/bitacora_cline/36r_f5_f6_por_rol_precios.md` y registro en `docs/bitacora_cline/INDICE.md`.
   - `shared/ESTADO_PROYECTO.md` y `src/core/config_archivo_despachos.json` actualizados a `S2.36`.
   - `BACKLOG.md` actualizado: `ITER-RAIZ` en `**hecho**` (PR #25) y `F5-F6` en `**en curso**` pendiente de edición y sellado del SSOT por `arquitecto-ecosistema`.
   - Regeneración y verificación de `INDICE.md` con `src.core.gen_indice_docs`.

## Cierre F5-F6 (Nexo, 16-dic-2026)

- Precios añadidos al SSOT por el hijo `arquitecto-ecosistema` despachado con `delegacion --agent arquitecto-ecosistema` (salida `logs/deleg_2aca7294bc13.out.json`, 11 iteraciones, US$ 0.001893, procedencia MATCH). Bloque `_precios_modelos` con 3 modelos; ningún modelo de rol cambió.
- Sello: `candado_ssot --sellar --rol arquitecto-ecosistema` ejecutado por ese hijo (ts 2026-12-16 02:57 Lima). Hash nuevo `c3e7403a...`; `candado_ssot --check` ok.
- `precios_ssot --check`: Precios SSOT OK (3 modelos). pytest 916 passed, 1 skipped.
- Nota: el primer intento de despacho falló sin lanzar nada porque `LOCALAPPDATA` del proceso apuntaba a `%TEMP%\ci_sin_agy_...` (resto de una simulación de CI); se relanzó con `LOCALAPPDATA` real.

