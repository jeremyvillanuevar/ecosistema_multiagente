---
tipo: norma
estado: vigente
fecha: 2026-12-17
tema: Preferencias globales de Jeremy (Modo Nexo)
resumen: Preferencias duraderas de comunicacion, autonomia, delegacion, FinOps y limites operativos locales aplicables en todas las sesiones.
---

# Preferencias globales de Jeremy

Esta capa separa las preferencias personales y transversales de Jeremy de las decisiones técnicas específicas del repositorio (`decisiones.md`).

## 1. Comunicación y formato
- **Idioma:** español claro y directo.
- **Veredicto primero:** abre cada respuesta con la conclusión, estado o decisión; luego los detalles mínimos necesarios.
- **Directo en el chat:** no crear reportes, páginas web, GitHub Pages ni documentos largos salvo que Jeremy lo pida explícitamente.

## 2. Autonomía y control de alcance
- **Sin micro-confirmaciones:** dentro de un alcance ya acordado, **no preguntar "¿sigo?"** ni pedir permiso entre pasos o subtareas. Avanza al siguiente ítem acordado y reporta en hitos reales.
- **Cuándo sí preguntar:** detente a consultar únicamente ante:
  1. **Costos nuevos** o cambios relevantes de gasto.
  2. **Riesgos fuera de lo acordado** (cambios destructivos, rutas sensibles, regresiones).
  3. **Software residente** (daemons, servicios en segundo plano, tareas programadas nuevas).

## 3. Delegación y flujo de ingeniería
- **Delegar antes que editar a mano:** el arquitecto diseña, coordina, verifica y aprueba; el trabajo de edición e implementación se delega a `agy` o al rol `programador` por la vía oficial (`src.core.delegacion`).
- **Rama y publicación:** según `docs/POLITICA_RAMAS.md` (vigente desde el 29-dic-2026), `main` es la única rama principal y cada PC trabaja en su propia rama corta en mayúsculas (`YOSI`, `PER0`, ...; o `sesion/<slug>`). Las ramas `semana2`, `PER1` y `version-unificada` son **históricas** (no se trabaja ni se publica en ellas, pero no se borran). Nunca `force-push`; el relevo y la publicación pasan por `scripts/sincronizar_pc.ps1 -Inicio|-Cierre` y `scripts/push_rama_pc.ps1`; merge a `main` solo por PR con CI en verde y sin borrar ramas.

## 4. FinOps y llaves por propósito
- **FinOps estricto:** respetar topes por rol y por flujo (`src/core/config_presupuesto.json`), medir costos reales y evitar gastos innecesarios.
- **Llaves por propósito:** mantener separadas las credenciales de uso diario (`diario`) y las de pruebas/evaluación (`pruebas-juez`), sin consultar ni imprimir nunca el archivo local de secretos ni las variables de entorno.

## 5. Genealogía y límites operativos locales
- **Naturaleza de los datos:** la genealogía trabajada es información pública (no se trata como secreto por sí misma).
- **Límites operativos estrictos:** independientemente de que sea pública, está prohibido automatizar o hacer scraping en `familysearch.org` (sin bots, búsquedas automáticas ni VPN/proxy) y está prohibido tocar la base de datos local no rastreada de genealogía.
