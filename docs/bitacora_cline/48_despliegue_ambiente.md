---
tipo: bitacora
estado: historico
fecha: 2026-12-27
tema: Bootstrap de ambiente nuevo y autoApprove del MCP
resumen: Se añade `src/core/despliegue_ambiente.py` (check/aplicar idempotente del intérprete y de la entrada MCP `ecosistema-despacho`) y `autoApprove` con `despachar_y_esperar`; pruebas en tmp_path.
---

# 48 — Despliegue de ambiente y `autoApprove` del MCP

**Rol:** `programador`. **Nivel:** 1 (autónomo). **Dueño:** `programador`.
**Encargo:** `logs/encargo_programador_despliegue.md`. **Sin commit y sin push** (el árbol ya venía
sucio de otra sesión; `semana2` sigue congelada).

## A) `autoApprove` con `despachar_y_esperar`

`construir_entrada_cline()` fijaba `"autoApprove": ["estado_bolsas"]`, así que cada
`despachar_y_esperar` por MCP pedía clic (keep-alive con humano en el bucle). Ahora la lista vive en
una constante única, `mcp_despacho.AUTO_APPROVE = ("estado_bolsas", "despachar_y_esperar")`
(aprobado por Jeremy el 27-dic-2026, hora Lima), y se renderiza con `list(AUTO_APPROVE)` en la
entrada. Las dos aserciones de `src/core/test_mcp_despacho.py` que fijaban el valor viejo
(`test_instalar_cline_nuevo_merge_backup_e_invalido`, `test_imprimir_config_cline`) se actualizaron
al valor nuevo.

## B) `src/core/despliegue_ambiente.py`

CLI argparse con el estilo de `mcp_despacho.py` (UTF-8, idempotente, fail-closed, sin credenciales):

- `--check`: solo lectura. Nueve pasos con nombre estable: `python_venv` (existe
  `.venv/Scripts/python.exe`), `mcp_config`/`mcp_entrada` (la entrada existe y el JSON es válido),
  `mcp_command`, `mcp_args`, `mcp_cwd`, `mcp_timeout`, `mcp_disabled`, `mcp_auto_approve`
  (`despachar_y_esperar` incluido) e `import_modulo` (`src.core.mcp_despacho` importable con el
  intérprete del `.venv`, vía subprocess). rc 0 si todo verde; rc 1 con la lista de hallazgos.
- `--aplicar`: reutiliza `mcp_despacho.instalar_en_cline()` (no duplica lógica, conserva su backup
  y su escritura atómica) y **revalida al final** con el mismo chequeo, con los pasos prefijados
  `check_`. Sin intérprete del `.venv` no instala nada (fail-closed).
- `--json`: `{"ok": bool, "pasos": [{"paso", "ok", "detalle"}]}`; la salida de
  `instalar_en_cline()` se captura para no contaminar el JSON.
- `--ruta-config`: ruta alternativa para pruebas (nunca el HOME real).
- La entrada esperada se **deriva** de `construir_entrada_cline()`, no se teclea: si el SSOT de la
  entrada cambia, el chequeo cambia con él.

No lanza `cline-cli`, no toca `shared/db/`, no escribe fuera de `logs/` y no valida credenciales.

## C) Pruebas (`src/core/test_despliegue_ambiente.py`)

10 pruebas con `tmp_path` + `monkeypatch`, sin HOME real: check verde, MCP ausente (hallazgo
`mcp_entrada` nombrado), archivo inexistente, seis campos incoherentes detectados, `--aplicar` que
crea y actualiza conservando otras claves y servidores, idempotencia (segunda pasada = mismo
contenido), creación desde cero, `--json` parseable en verde/tras aplicar/en fallo, fail-closed sin
intérprete, e import real con `sys.executable` más su caso de fallo.

## D) Evidencia (hora Lima)

```
pytest src/core/test_mcp_despacho.py src/core/test_despliegue_ambiente.py -q  ->  22 passed
ruff check src/core/mcp_despacho.py src/core/despliegue_ambiente.py src/core/test_despliegue_ambiente.py  ->  All checks passed!
pytest -q  ->  1384 passed, 10 skipped in 106.63s
ruff check .  ->  All checks passed!
memoria_check --check  ->  Memoria OK (INDICE.md=63/150, AGENTS.md=39/120)
despliegue_ambiente --aplicar  ->  verde (backup cline_mcp_settings.json.bak_20261227_104735)
despliegue_ambiente --check  ->  verde, rc 0
```

Antes de `--aplicar`, el `--check` real dio exactamente un hallazgo: `mcp_auto_approve`
(`autoApprove=['estado_bolsas']`), que es el que este lote cierra en esta máquina.

## E) Revisión con agy y cierre

- **Revisión agy: no disponible, código 8** (`SIN_EJECUCION`: `agy` no está instalado en esta
  máquina, `Get-Command agy` no lo encuentra). Lanzada una sola vez con
  `scripts/revisar_con_agy.ps1 -EnSegundoPlano`; `-Estado` devolvió `LISTO codigo=8`. No se
  falsifica la revisión.

## F) Pendiente

- Commit local y push a `PER1`: fuera de alcance por el encargo (árbol sucio de otra sesión).
- El `--check` vive en el circuito del ejecutor; conviene que la compuerta de push lo invoque para
  que un ambiente nuevo falle pronto y no a mitad de un despacho.

