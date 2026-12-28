---
tipo: referencia
estado: vigente
fecha: 2026-12-28
tema: Runbook: redespliegue del entorno (puntero canonico)
resumen: Puntero a la unica fuente canonica de despliegue y migracion de ambiente en docs/runbooks/RUNBOOK_USUARIO.md seccion 6.
---

# RUNBOOK · Redespliegue del Ecosistema Multiagente

> **Fuente canónica única:** el procedimiento completo end-to-end para migrar o levantar el
> ecosistema en una laptop o PC Windows nueva vive en
> [`docs/runbooks/RUNBOOK_USUARIO.md` §6 — Despliegue en un ambiente nuevo](../docs/runbooks/RUNBOOK_USUARIO.md#6-despliegue-en-un-ambiente-nuevo).

Este archivo se mantiene como **puntero corto** para no romper enlaces históricos desde otros
documentos (`shared/PROTOCOLOS_OPERATIVOS.md`, `shared/RUNBOOK_BUZON_ORDENES.md`,
`shared/RUNBOOK_PUBLICACION_GITHUB.md`). **No dupliques pasos aquí.**

## Resumen de principios (SSOT de entorno)

- El **código** vive en Git; el entorno virtual (`.venv/`) es **local y desechable** y se recrea
  desde `requirements.txt` (Python **3.14 recomendado**, **3.13+ aceptado**; verificar con
  `py -0p`).
- Los **secretos** y rutas locales viven en `.env` (copiado desde `.env.example`, siempre fuera de
  Git). Nunca uses rutas hardcodeadas de un equipo particular.
- Las credenciales de CLI/IDE (`agy login`, `cline auth`) viven fuera del repositorio y se
  configuran por equipo.
- El diagnóstico y registro del servidor MCP `ecosistema-despacho` se ejecutan con:

```powershell
& .venv\Scripts\python.exe -m src.core.despliegue_ambiente --check
& .venv\Scripts\python.exe -m src.core.despliegue_ambiente --aplicar
```

Para la checklist completa (Ecosistema, buzón de Telegram en solo 1 PC, carpeta sincronizada de
corpus externo, repo companion y autenticación local), sigue
[`docs/runbooks/RUNBOOK_USUARIO.md` §6](../docs/runbooks/RUNBOOK_USUARIO.md#6-despliegue-en-un-ambiente-nuevo).
