---
tipo: bitacora
estado: vigente
fecha: 2026-12-26
tema: B-144 (parche sin rclone) y reporte de diferencias local
resumen: El paso de gobierno del parche deja de depender de rclone (modo montaje) y el reporte de diferencias se escribe fuera de Drive cuando la raiz esta dentro del montaje.
---

# 144 · B-144: el parche regenera sin rclone y el reporte de diferencias se escribe local

**Encargo:** `logs/encargo_b144_programador.md` (Jeremy, 26-dic-2026, hora de Lima).
**Rol:** `programador` (agente terminal, sin delegación).
**Repo del trabajo:** `C:\Proyectos\genealogia-familiar`, rama nueva `b144-flujo-parche-sin-rclone`
(base `b142-modo-montaje-sin-rclone`, commit `61c3f3f`). **Commit:** `99d9d04` (local, **sin push**).

## Tarea

1. **B-144:** `herramientas_datos/aplicar_parche_ged.py` llamaba al generador de gobierno con
   `[gobierno, "--root", data_dir]` (sin modo montaje). Sin `rclone` instalado ese paso fallaba con
   `FileNotFoundError [WinError 2]` y los derivados no se regeneraban tras un parche del `.ged`.
2. **Ubicación del reporte:** `generar_gobierno_drive.py` escribía el reporte de diferencias en
   `root/Bitacora_y_Pendientes/Admin/diferencias_drive_local.md`, con `root` = Drive montado
   (`H:\Mi unidad\...`), y la norma dice que ese archivo es **solo local**.

## Archivos

| Archivo | Cambio |
| :--- | :--- |
| `herramientas_datos/aplicar_parche_ged.py` | `hay_rclone()` y `gobierno_cmd()`; flag `--gobierno-modo {auto,rclone,montaje}` (default `auto`); en `auto` sin `rclone` → `--drive-local <data-dir>`; `rclone` forzado sin `rclone` aborta **antes** de escribir el `.ged`; si un paso falla se imprime la causa real (`stderr`) y se conserva la verificación de `ged_md5` de los derivados |
| `herramientas_datos/generar_gobierno_drive.py` | `es_ruta_de_drive()`, `ruta_del_reporte()`, `cabecera_del_reporte()`, `con_cabecera()`; el reporte se escribe en `rutas.reporte_diferencias_local` (absoluta o relativa a `--data-dir`) cuando la raíz cae dentro de Drive; la ruta y el motivo (`dentro_del_montaje_de_drive`) se declaran en stdout y en la cabecera del reporte; sin la clave → aviso y comportamiento anterior. La ruta elegida se imprime también con `--dry-run` |
| `tests/test_parche_ged.py` | clase `GobiernoSinRclone` (5 pruebas): comando en los 3 modos, sin rclone usa `--drive-local`, con rclone no lo usa, `montaje` forzado, `rclone` forzado sin rclone aborta |
| `tests/test_generar_gobierno_drive.py` | `TestEsRutaDeDrive` (4), `TestReporteFueraDeDrive` (5: raíz `Mi unidad`, carpeta inexistente, ruta relativa, sin clave, dry-run) y `TestReporteEnRaizNormal` (1); `BaseGobierno.datos_rel` permite montar la carpeta de datos bajo `Mi unidad` |

## Pruebas (después)

```
python -m pytest tests/test_parche_ged.py -q
  47 passed, 2 skipped, 21 subtests passed
python -m pytest tests/test_generar_gobierno_drive.py -q
  37 passed
python -m pytest tests/ -q
  1 failed, 181 passed, 31 skipped, 48 subtests passed
  FAILED tests/test_exportador.py::FiltroWeb::test_toggle_sin_fugas
```

El único fallo es **ajeno a este cambio y previo**: `test_toggle_sin_fugas` lanza `node` y en esta
máquina `node` no está instalado (`FileNotFoundError [WinError 2]`; `Get-Command node` vacío).
No se tocó `exportar_arbol_web.py` ni `web_arbol/`.

`ruff` (0.17.6) sobre los dos archivos de `herramientas_datos/`: 101 hallazgos frente a **100** del
mismo par de archivos en `HEAD`. Los 3 nuevos son `UP031` (`%`-formatting) y siguen el estilo
dominante del archivo (77 casos previos); se corrigió un `PIE810` propio
(`startswith` con tupla). El repo no tiene configuración de ruff ni está limpio en `HEAD`.

## Dry-run real (sin escribir en Drive)

```
python herramientas_datos/generar_gobierno_drive.py --root "H:\Mi unidad\Desarrollo\Genealogia_Villanueva" \
  --config "H:\Mi unidad\Desarrollo\Genealogia_Villanueva\config_gobierno_drive.json" --sin-rclone --dry-run
REPORTE DE DIFERENCIAS: H:\Mi unidad\Desarrollo\Genealogia_Villanueva\Bitacora_y_Pendientes/Admin/diferencias_drive_local.md
AVISO REPORTE: ... esta dentro de Drive y la configuracion no declara 'rutas.reporte_diferencias_local';
  el reporte se escribe dentro del Drive como antes.
```

Con una **copia temporal** de la configuración que ya incluye la clave propuesta:

```
REPORTE DE DIFERENCIAS: C:\Proyectos\genealogia-familiar\reportes\diferencias_drive_local.md (motivo: dentro_del_montaje_de_drive)
```

Los dos dry-run no escribieron nada (ni en Drive ni en el repo): `--dry-run` retorna antes de escribir.

## Revisión de agy

Ver «Estado de la revisión de agy» al final de esta bitácora.

## Lo que NO se hizo (frontera)

- **`config_gobierno_drive.json` del Drive y `BACKLOG_MAESTRO.csv`** → `admin-genealogia`. Valores
  exactos a aplicar (clave nueva en `rutas`, valor propuesto y confirmado):
  `"reporte_diferencias_local": "C:/Proyectos/genealogia-familiar/reportes/diferencias_drive_local.md"`.
  Opcional (texto de la cabecera, si se quiere configurable): en `plantillas`,
  `"reporte_ruta": "> Reporte escrito en `{ruta}` (motivo: {motivo})."` (si no se define, el script
  usa ese mismo texto por defecto).
- **Runbooks y `docs/` del repo de genealogía** → `documentador`: documentar `--gobierno-modo` en
  `docs/esquema_parche_ged.md` y la ruta local del reporte en el runbook de gobierno de Drive.
- **`shared/ESTADO_PROYECTO.md` y `BACKLOG.md`** (paso 9 del flujo): fuera de mi frontera
  (`src/**/*.py`, `scripts/**`, `herramientas_datos/**`, `tests/**`, `docs/bitacora_cline/**`, `logs/**`).
- **Push:** no se hizo (lo hace la sesión raíz).
- **Commit de esta bitácora en el repo del ecosistema:** no se hizo porque el repo está en la rama
  `feat/enrutamiento-validacion-usuario` (no `semana2`) y con cambios de otro trabajo en curso; el
  circuito prohíbe cambiar de rama. Queda el archivo para que lo commitee la sesión raíz.

## Estado de la revisión de agy

**No disponible, código 8** (`scripts/revisar_con_agy.ps1`). Dos intentos con evidencia:

1. `-Commit 99d9d04 -Raiz C:\Proyectos\genealogia-familiar` → `LISTO codigo=8`; causa en
   `%TEMP%\agy_review\ejecucion_err.log`: `El término 'git' no se reconoce...` (git no está en el
   PATH de esta máquina; el encargo indica su ruta absoluta).
2. Repetido con `$env:PATH = 'C:\Program Files\Git\cmd;' + $env:PATH` → `LISTO codigo=8`; causa:
   `ERROR: no existe C:\Proyectos\genealogia-familiar\.venv\Scripts\python.exe` (el script exige un
   venv en la raíz revisada y el repo de genealogía no lo tiene).

No se falsifica la revisión: el commit `99d9d04` queda **sin revisión de agy**, con estas pruebas
como evidencia (pytest 37 + 47 passed, `audit_secrets` sin secretos evidentes y grep del diff sin
patrones de credenciales).

## Cierre

- Commit local `99d9d04` en `b144-flujo-parche-sin-rclone`, autor
  `programador <programador@ecosistema.local>`, **sin push**.
- `audit_secrets` (Ecosistema): «No se encontraron secretos evidentes». El diff del commit no
  contiene `api_key`/`secret`/`token`/`password`/`sk-`/`Bearer`/`AIza` (grep vacío).
