---
tipo: referencia
estado: vigente
fecha: 2026-12-12
tema: Runbook: publicacion en GitHub
resumen: Pasos para publicar el repositorio en GitHub sin filtrar secretos (auditoria de estado y checklist).
---

# RUNBOOK · Publicación del Ecosistema en GitHub

> Autor: `arquitecto-ecosistema`. Objetivo: subir el repositorio local a GitHub **sin filtrar secretos**.
> Ver también: `shared/RUNBOOK_REDESPLIEGUE.md`, `shared/PROTOCOLOS_OPERATIVOS.md` §5 y §7.

## 0. Veredicto (auditoría de estado)
El repositorio **está listo para publicarse**. Evidencia local:
- `git` inicializado, rama `main`, 16 commits, árbol limpio.
- 106 archivos rastreados; **ninguno** es secreto (`.env`, `.venv/`, `*.db`, `logs/*`, `Reciclaje_Ecosistema/` están en `.gitignore`).
- Sin archivos >1 MB; sin patrones de API key (`sk-...`) en `src/`; sin rutas personales absolutas (`C:\Users\...`) en archivos rastreados.
- **No hay remoto configurado** (`git remote -v` vacío): falta crear el repo en GitHub y enlazarlo.

## 1. Regla de oro (SSOT de publicación)
| Artefacto | ¿Se sube? |
| :--- | :--- |
| Código (`src/`, `tests/`, `shared/`) | Sí |
| `requirements.txt`, `.gitignore`, `ruff.toml`, `pytest.ini`, `.github/` | Sí |
| `.clinerules`, `.clineignore` | Sí, pero **son visibles**: contienen la gobernanza interna (decidir visibilidad). |
| `.env`, `.venv/`, `*.db`, `logs/*`, `local/`, `Reciclaje_Ecosistema/` | **NO** (ya ignorados). |
| Corpus genealógico real (`GENEALOGIA_ROOT`) | **NO**: vive fuera del repo, se resuelve por `.env`. |

## 2. Procedimiento
```powershell
# 1) Verificación previa (debe salir vacío)
git ls-files | Select-String -Pattern '\.env|\.venv|\.db$|\.log$'
git status --short --branch

# 2) Decidir los 2 archivos sin rastrear (docs del arquitecto) y commitear
git add src/core/docs/EVALUACION_SISTEMA_Y_MULTIPLEXER.md src/core/docs/PROMPT_INVESTIGACION_MULTIPLEXER.md
git commit -m "docs(arquitecto): evaluacion del sistema y prompt de investigacion del multiplexer"

# 3) Crear repo vacío en GitHub (privado recomendado) y enlazar
git remote add origin https://github.com/<usuario>/<repo>.git
git remote -v

# 4) Publicar (primera vez)
git push -u origin main
```

## 3. Advertencias (protocolo de desafío)
1. **Visibilidad privada** recomendada: el repo expone gobernanza interna, roles y modelo de negocio.
2. **`main` dispara CI** (`.github/workflows/ci.yml`): corre `ruff check .` y `pytest` en `windows-latest`. Si el gate falla, el push se marca rojo.
3. **Deuda técnica detectada:** el CI fija `python-version: '3.10'` pero el entorno real es **Python 3.14.3** y `requirements.txt` está pinneado a versiones nuevas (p. ej. `pytest==9.2.0`, `langgraph==1.2.24`). Riesgo de fallo de CI por drift de versión → alinear el workflow con 3.14.
4. **Nunca** `git add -A` sin revisar: usar `git status` antes (el `.gitignore` cubre runtime, pero la verificación es obligatoria).

## 4. Checklist de cierre
- [ ] Repo creado en GitHub (privado) y `origin` enlazado.
- [ ] `git push -u origin main` exitoso.
- [ ] CI en verde (ruff + pytest).
- [ ] `.env` **no** aparece en el remoto.
- [ ] `.env` respaldado aparte para redespliegue (`shared/RUNBOOK_REDESPLIEGUE.md`).
