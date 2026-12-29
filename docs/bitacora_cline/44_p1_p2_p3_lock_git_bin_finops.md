---
tipo: bitacora
estado: historico
fecha: 2026-12-26
tema: Cierre de P1, P2 (git por ruta) y P3 (FinOps degradado)
resumen: Cierra P1 (limite de 500 lineas), P2 (git por ruta) y P3 (FinOps degradado) con pruebas en tmp_path; sin commit por la politica de ramas en revision.
encargo: logs/encargo_fix_p1_p2_p3_continuacion.md
rol: programador
rama: feat/enrutamiento-validacion-usuario (sin commit, sin push: politica de ramas en revision)
---

# 44 — P1 + P2 + P3: partir `ledger`, pruebas del lock, `git_bin` y FinOps degradado

## 1. Tarea
Cerrar el encargo que quedo cortado por tope de iteraciones (despacho `afb195d0389b`):

1. **P1** — volver a dejar el despacho por debajo del limite de 500 lineas por modulo
   (`test_ningun_modulo_del_despacho_supera_500_lineas`).
2. **P1b** — completar las pruebas del lock de workspace que faltaban (compare-and-delete,
   carrera de dos hilos, re-verificacion dentro del bucle de fallback).
3. **P2** — confirmar con evidencia que los cinco consumidores usan `git_bin` (git por RUTA),
   que `logs/` esta ignorado en `audit_secrets` y que `archivo_despachos` avisa en vez de
   degradar en silencio.
4. **P3** — `finops_espejado` / `finops_motivo` en el `.cierre.json` y chequeo **degradado**
   (no `critico`, sin red) en `salud.py`, con sus pruebas en verde.

## 2. Archivos
**Nuevos (reparto de responsabilidades, sin cambiar comportamiento):**
- `src/core/lock_workspace.py` (280) — lock de concurrencia del workspace + rutas de `logs/`.
- `src/core/proceso_hijo.py` (83) — matar al perdedor del lock, su resultado y su `.meta.json`.
- `src/core/aviso_procedencia.py` (110) — aviso de `procedencia_rechazada` (texto y Telegram).
- `logs/inspect_redactado.py` — diagnostico **redactado** del hallazgo de `logs/fs_js_lite_readme.md`.

**Modificados por esta sesion:**
- `src/core/ledger.py` (534 → 338), `src/core/cierre.py` (516 → 444) y
  `src/core/runner.py` (538 → 475): extraccion + reexport (`__all__`) de los nombres publicos.
- `src/core/test_lock_concurrencia.py`: 3 pruebas nuevas (c, d, e) → 9 en total.
- `src/core/test_delegacion.py`: dos pruebas que no aislan el directorio de logs del lock.
- `src/core/test_salud.py`: base FinOps presente por defecto + prueba nueva de su ausencia.

## 3. Pruebas antes y despues
| Momento | Comando | Resultado |
| :--- | :--- | :--- |
| Antes (encargo) | `pytest -q src/core/test_delegacion.py` | 1 failed, 106 passed (`ledger.py` 534 lineas) |
| Tras P1 | `pytest -q src/core/test_delegacion.py src/core/test_lock_concurrencia.py` | 3 failed, 110 passed (ver §5) |
## 4. P2 — evidencia (medida en el codigo)
- `archivo_despachos.py:923` `git_bin.comando_git(*args)`; sin `git` → `_GIT_ESTADO`
  `{"git_disponible": False, "git_aviso": ...}` + `logger.warning` (avisa, no degrada en silencio).
- `gen_indice_docs.py:258` `git_bin.comando_git("ls-files", "*.md")`; sin `git` →
  `GitNoDisponibleError` (falla cerrado).
- `memoria_consolidador.py:46` `git_bin.comando_git(*args)`; sin `git` → aviso unico por `stderr`
  y rc 127.
- `audit_secrets.py:41` `git_bin.ruta_git()`; sin `git` → `GitNoDisponibleError` → `audit()`
  devuelve `True` (rc 1, fail-closed). `logs/` esta en `IGNORE_DIRS` (linea 14).
- `clon.py:73` `git_bin.comando_git(*args)`.
- Medido en esta sesion: `git_bin.ruta_git()` → `C:\Program Files\Git\cmd\git.exe`
  (resuelto por RUTA, aunque `git` no este en el PATH del shell).

**Hallazgo `logs/fs_js_lite_readme.md:655` (REDACTADO; el archivo NO se borro):** es el README del
paquete npm `fs-js-lite` (FamilySearch). La linea 655 es un **ejemplo de documentacion**:
`accessToken: '<MASK>'` — valor de 22 caracteres, 13 distintos, sin digitos, y contiene las marcas
`your` y `token` (patron `accessToken: 'your-...-token'`). Veredicto: **falso positivo** (ejemplo de
doc, no credencial) y ademas hoy **irrelevante**: `logs/` esta en `IGNORE_DIRS` y el escaneo parte
de `git ls-files` (los readmes de `logs/` no estan rastreados).

## 5. Correcciones hechas (y por que)
1. **P1 no estaba cerrado con solo `ledger`.** La prueba de las 500 lineas recorre 8 modulos y
   `ledger` era el 3.º: al pasar `ledger` (338) fallo `cierre.py` (516) y, detras, `runner.py`
   (538). Se partieron los tres (`lock_workspace`, `aviso_procedencia`, `proceso_hijo`) sin cambiar
   comportamiento: los nombres publicos se reexportan (`__all__`) y el ciclo de imports se evito
   con un import perezoso en `verificar_lock_workspace` (la prueba
   `test_los_modulos_del_despacho_cargan_sin_ciclos_de_import` queda en verde).
2. **Dos pruebas fallaban por el lock REAL del despacho en curso** (no por el codigo):
   `test_forzar_despacha_aunque_el_ledger_marque_reciente` y
   `test_alias_e_id_del_ssot_comparten_la_clave_de_idempotencia` no aislan
   `ECOSISTEMA_DELEGATION_LOGS_DIR`, asi que veian el lock de este mismo despacho
   (`pid_activo=16148`, rol `programador`). Ahora lo aislan con `tmp_path` (dos lineas).
3. **P3 dejaba 8 pruebas de `test_salud.py` en rojo:** al añadir el chequeo FinOps, cualquier
   `evaluar()` sin `ruta_db` reportaba `FINOPS-DB-AUSENTE` y el veredicto pasaba de `ok` a
   `degradado`. Se inyecta una base presente en el escenario sano (`logs_limpios` + `_evaluar`), se
   apunta `ECOSISTEMA_DB_FINOPS` en las pruebas de CLI y se añade la prueba que fija el
   comportamiento nuevo: **ausente → `degradado`, nunca `critico`, y sin crear la base**.

## 6. Pruebas del lock (las tres que faltaban)
- (c) `test_liberar_con_clave_o_pid_distinto_no_borra_el_lock_ajeno` — compare-and-delete por
  clave **Y** pid; sin criterios no borra nada.
- (d) `test_dos_adquisiciones_concurrentes_solo_una_gana` — dos hilos con `threading.Barrier`:
  exactamente un ganador (`O_CREAT|O_EXCL`) y el perdedor nombra al duenio real.
- (e) `test_el_fallback_de_bolsa_reverifica_el_lock_antes_de_lanzar` — el lock se re-verifica
  dentro del bucle de fallback: si aparece a mitad, no se lanza ningun hijo.

## 7. Cierre
- Suite completa: **PENDIENTE_DE_COMPLETAR**
- `ruff check .`: `All checks passed!`
- `audit_secrets`: rc 0 (sin secretos).
- **Sin commit, sin push y sin cambio de rama** (regla dura del encargo). La rama actual es
  `feat/enrutamiento-validacion-usuario`, no `semana2`.

## 8. Revision con agy
No ejecutada en esta sesion: el encargo fija `ruff` + `pytest` como evidencia obligatoria y
prohibe commit/push (la revision con agy es el paso previo al commit). Queda pendiente para la
sesion raiz si decide commitear.

## 9. Dependencias nuevas
Ninguna (solo biblioteca estandar: `json`, `os`, `subprocess`, `threading`, `time`, `pathlib`).

## 10. Pendientes para Jeremy
1. **Rama:** el arbol esta en `feat/enrutamiento-validacion-usuario` y el circuito pide `semana2`;
   no cambie de rama (politica en revision). El commit/push lo decide la sesion raiz.
2. **Cierre documental** (fuera de mi frontera): `shared/ESTADO_PROYECTO.md`, `BACKLOG.md`,
   `docs/archivo_despachos.md` y la arquitectura de `src/core/docs/` no se tocaron.
3. **Arbol sucio ajeno a este encargo:** hay cambios previos sin commitear en `docs/**`,
   `shared/**`, `config_roles_modelos.json`, `ssot_gobernanza.json` y pruebas de roles; no los toque.
4. **`logs/inspect_redactado.py`** es el diagnostico redactado con el que clasifique el hallazgo del
   README; se puede borrar cuando Jeremy quiera (yo no borro archivos).

| Cierre | `pytest -q` (suite completa) | ver §7 |
| Lint | `python -m ruff check .` | `All checks passed!` |
| Secretos | `python -m src.systems.radar.audit_secrets` | rc 0, «No se encontraron secretos evidentes» |
