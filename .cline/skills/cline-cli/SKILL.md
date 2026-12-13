---
name: cline-cli
description: Banderas, modos y errores reales de la CLI de Cline y las reglas/skills de este repo. Úsalo antes de escribir reglas o skills, de lanzar la CLI, o si una sesión se corta.
---

# cline-cli

## Según la documentación oficial
- Las reglas (`.clinerules/` o `.cline/rules/`) son persistentes y se combinan; los skills se cargan solo cuando son relevantes (fuente: https://docs.cline.bot/customization/cline-rules y https://docs.cline.bot/customization/skills).
- Un skill es una carpeta con `SKILL.md`; `name` = nombre de la carpeta; `description` ≤ 1024 caracteres; ubicación recomendada `.cline/skills/`; cuerpo < 5k tokens (fuente: https://docs.cline.bot/customization/skills).
- Banderas globales: `-c, --cwd` carpeta de trabajo; `-t, --timeout` en segundos (por defecto 0 = sin límite); `-p, --plan` modo plan; `--json` salida JSON; `--auto-approve` aprobación automática (por defecto `true`) (fuente: https://docs.cline.bot/cline-cli/overview y https://docs.cline.bot/cline-cli/cli-reference).
- El modo sin interfaz (headless) se activa con `--json`, con stdin por tubería o con la salida redirigida a un archivo (fuente: https://docs.cline.bot/cline-cli/overview).
- La CLI no tiene lista de permitidos/denegados para comandos de shell; para bloquear comandos hay que usar un hook `PreToolUse` (fuente: https://docs.cline.bot/cline-cli/overview).
- Existen `cline doctor` (diagnostica y repara la configuración) y `cline hub` (administra el daemon local «hub») (fuente: https://docs.cline.bot/cline-cli/cli-reference).

## En este proyecto
- Se lanza con `-c <repo> -t 1500 "<prompt>"` y la salida redirigida a `%TEMP%\cline_NN_run.log` (repo: .cline/rules/flujo_autonomo.md; bitácora 10).
- Como la CLI no restringe comandos, las reglas duras de `.cline/rules/flujo_autonomo.md` son la única barrera: respétalas (repo: .cline/rules/flujo_autonomo.md).
- `.clinerules` es un archivo, no una carpeta, y varias pruebas lo leen: no lo conviertas en directorio (repo: src/core/test_reglas_duras.py, src/core/test_delegacion.py).
- Los skills de este proyecto viven en `.cline/skills/<nombre>/SKILL.md` y no en `rules/`, para no gastar contexto en cada tarea (repo: .cline/rules/flujo_autonomo.md).
- La carga automática de skills en la CLI v3.0.76 no está verificada: léelos a mano con `Get-Content` (bitácora 11).

## Errores que ya ocurrieron
- La sesión de la tarea 10 terminó con «aborted by another client» justo después de la revisión de agy; la causa no está documentada (sospecha del proyecto: la aplicación de escritorio o el daemon hub activos a la vez) (bitácora 10).
- Lo que funcionó: cerrar la aplicación de escritorio y el hub antes de lanzar y, si se corta, relanzar una sola vez retomando donde quedó (bitácora 10, «Nota de continuidad»).
- Poner skills en `.cline/rules/` los volvería instrucciones persistentes y gastaría contexto en cada tarea (fuente: https://docs.cline.bot/customization/cline-rules).
