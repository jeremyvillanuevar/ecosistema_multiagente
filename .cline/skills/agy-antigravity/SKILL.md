---
name: agy-antigravity
description: Banderas y errores reales de agy (Antigravity CLI) y cómo lo usa este repo para revisar cambios. Úsalo antes del paso 4 (revisión con agy) o si scripts/revisar_con_agy.ps1 devuelve los códigos 3, 4 o 7.
---

# agy-antigravity

## Según la documentación oficial
- `agy -p "<prompt>"` (alias `--print`, `--prompt`) ejecuta un solo prompt sin interacción, imprime la respuesta en stdout y sale; errores, avisos de autenticación, progreso y avisos de permisos van a stderr (fuente: https://antigravity.google/docs/cli/headless).
- `--print-timeout` limita el tiempo del modo `-p`; por defecto `0s` = sin límite (fuente: https://antigravity.google/docs/cli/reference).
- `--mode` acepta `accept-edits`, `auto` o `plan`; `plan` antepone la instrucción `/plan` para analizar y esbozar pasos antes de escribir código (fuente: https://antigravity.google/docs/cli/reference y https://antigravity.google/docs/cli/modes).
- `--sandbox` (por defecto `false`) activa el sandbox de terminal; si el sandbox no está disponible en la máquina, no tiene efecto (desde v1.4.4) (fuente: https://antigravity.google/docs/cli/reference).
- `--dangerously-skip-permissions` aprueba todos los permisos sin preguntar: no usarlo (fuente: https://antigravity.google/docs/cli/reference).
- La configuración está en un JSON simple en `~/.gemini/antigravity-cli/settings.json`; `/permissions` y `/config` controlan permisos (fuente: https://antigravity.google/docs/cli-using).

## En este proyecto
- Cline solo usa agy mediante `scripts/revisar_con_agy.ps1`, una vez por tarea (repo: .cline/rules/flujo_autonomo.md, paso 4).
- El script lo lanza con `--mode plan --sandbox --print-timeout 10m -p` desde una carpeta temporal donde solo existe `revision.diff`: no dependas solo de `--sandbox` (repo: scripts/revisar_con_agy.ps1).
- Una revisión tarda ~2 min (122 s y 143 s) y gasta ~1 % de la cuota de 5 h (bitácoras 09 y 10).
- Códigos de salida del script: 0 listo; 10 sigue corriendo; 2–9 según la tabla del flujo (repo: .cline/rules/flujo_autonomo.md, paso 4).
- `agy usage` y `agy login --status`, que usa el script, no aparecen en la documentación consultada: no verificado (bitácora 11).

## Errores que ya ocurrieron
- agy exagera la gravedad: verifica cada hallazgo contra el código real antes de corregir (repo: .cline/rules/flujo_autonomo.md, paso 5).
- Sin cuota (código 4) se sigue sin revisión y se anota; no se falsifica una revisión (repo: .cline/rules/flujo_autonomo.md, paso 4).
- Nunca le envíes a agy `.env`, claves, credenciales ni datos de genealogía (repo: .cline/rules/flujo_autonomo.md, reglas duras).
