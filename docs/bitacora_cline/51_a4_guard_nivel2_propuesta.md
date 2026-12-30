---
tipo: propuesta
estado: vigente
fecha: 2026-12-30
tema: Propuesta guard Nivel 2 para conteos en genealogia
resumen: Propuesta de diff para distinguir bloque Nivel 1 y prosa Nivel 2 en AGENTS.md y decisiones.md del workspace de genealogia sin tocar el SSOT en A4.
---

# Propuesta — Guard Nivel 2 + workspace-aware para ADR-011 (`A4`)

## Por qué NO se modificó `src/core/fronteras_roles.py` en A4

1. **Ausencia de contenido en la firma actual:** `fronteras_roles.evaluar_escritura(rol, ruta, registro=None)` y `barrera_comandos._evaluar_frontera_rol(rutas, raiz_repo)` solo reciben la **ruta** del archivo, no el contenido previo ni el parche propuesto. Sin el antes/después del texto, un guard no puede distinguir una edición dentro de `<!-- conteos:auto:inicio -->` / `<!-- conteos:auto:fin -->` (Nivel 1) de una edición de prosa fuera de los marcadores (Nivel 2).
2. **Falta de distinción por workspace y acoplamiento al SSOT:** `src/core/config_roles_modelos.json` hoy no declara `AGENTS.md` ni `decisiones.md` del workspace de genealogía en `admin-genealogia` (`escribe_en` / `nivel_2_en`). Además, `evaluar_escritura` actualmente no consulta `f.nivel_2_en`. Cualquier regla especial codificada solo en `fronteras_roles.py` duplicaría o contradiría la matriz única del SSOT (`docs/memoria/decisiones.md`, ADR-009 y ADR-011).
3. **Alcance seguro de A4:** modificar el SSOT y el hook `PreToolUse` (`barrera_comandos.py`) para inspeccionar parches/diffs corresponde al `arquitecto-ecosistema` con aprobación de Jeremy y sello `candado_ssot --sellar`.

## Propuesta de diseño mínimo (para `arquitecto-ecosistema`)

1. **En el SSOT (`src/core/config_roles_modelos.json`):**
   - Declarar explícitamente si `admin-genealogia` tiene permiso Nivel 1 sobre el bloque de conteos de `AGENTS.md` y `decisiones.md` **solo** en el workspace de genealogía (o mantener la escritura exclusivamente vía `generar_gobierno_drive.py`, sin edición directa del agente).
2. **En `src/core/fronteras_roles.py`:**
   - Añadir un helper puro `evaluar_nivel_documento(ruta, texto_base=None, texto_nuevo=None, *, es_workspace_genealogia=False)` que reutilice `comparar_prosa_con_base` de `src/systems/genealogia/verificar_conteos_docs.py` (o mueva la partición de marcadores a un helper sin dependencias de I/O).
   - Mantener `evaluar_escritura(rol, ruta)` sin cambios de firma para compatibilidad total.

## Diff ilustrativo propuesto

```diff
--- a/src/core/fronteras_roles.py
+++ b/src/core/fronteras_roles.py
@@ -260,6 +260,30 @@ def evaluar_rutas(
     return False, None, None
 
 
+def evaluar_conteos_nivel_2(
+    ruta: str | os.PathLike | None,
+    *,
+    texto_base: str | None = None,
+    texto_nuevo: str | None = None,
+    workspace_genealogia: bool = False,
+) -> tuple[bool, str | None, str | None]:
+    """Clasifica cambios en AGENTS.md/decisiones.md del workspace de genealogía.
+
+    - Solo bloque <!-- conteos:auto:inicio/fin --> => Nivel 1 (permitido).
+    - Cambio fuera de marcadores (o sin contenido verificable) => Nivel 2 (bloqueado).
+    """
+    if not workspace_genealogia:
+        return False, None, None
+    nombre = Path(str(ruta or "")).name.lower()
+    if nombre not in {"agents.md", "decisiones.md"}:
+        return False, None, None
+    if texto_base is None or texto_nuevo is None:
+        return True, "nivel_2_sin_diff", "requiere aprobación explícita para editar prosa Nivel 2"
+    from src.systems.genealogia.verificar_conteos_docs import verificar_texto
+    hallazgos = verificar_texto(texto_nuevo, nombre, texto_base=texto_base)
+    if any(h.tipo in {"prosa_modificada", "estructura_bloque_distinta"} for h in hallazgos):
+        return True, "nivel_2_prosa", "se detectó cambio de prosa fuera de los marcadores automáticos"
+    return False, None, None
```

## Riesgos a validar antes de aplicar

- Confirmar que `barrera_comandos.py` solo active `workspace_genealogia=True` cuando la ruta resuelta esté bajo `GENEALOGIA_ROOT` / `GENEALOGIA_REPO_DIR` (fail-closed, sin hardcodear unidad `C:`/`G:`/`H:`).
- Confirmar si `src/core/` puede importar `src/systems/genealogia/verificar_conteos_docs.py` o si conviene mover la partición de marcadores a un helper en `src/core/` para mantener el sentido de dependencias (Capa 0 sin depender de Sistema 2).
- Añadir pruebas en `src/core/test_fronteras_roles.py` y sellar el SSOT solo si se modifica `config_roles_modelos.json`.
