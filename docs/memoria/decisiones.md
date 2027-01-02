---
tipo: referencia
estado: vigente
fecha: 2026-12-20
tema: Registro de decisiones ADR, rechazadas y correcciones
resumen: Memoria estructurada del proyecto con entradas [ADR], [RECHAZADA] y [CORRECCION], incluyendo criterio de promocion a skill.
---

# Decisiones, opciones rechazadas y correcciones (`Modo Nexo`)

> **Uso obligatorio:** antes de proponer cambios de arquitectura, modelos, memoria o flujo, verifica estas entradas. No reabras `[ADR]` ni repropongas `[RECHAZADA]` sin evidencia nueva y medible.

## Tipos de entrada
- `[ADR]` — Decisión arquitectónica o de configuración vigente.
- `[RECHAZADA]` — Opción evaluada y descartada; prohibido volver a sugerirla sin evidencia nueva.
- `[CORRECCION]` — Corrección de conducta, criterio u operación (de Jeremy o lección operativa validada en entrega); las entradas nuevas incluyen `- **Regla:** <resumen operativo conciso>` (tope máximo 600 caracteres, sin rellenar) separada del contexto histórico (`- **Corrección:**`).

---

## Decisiones vigentes (`[ADR]`)

### [ADR] ADR-001 · Mantener `@preset/ejecutor-cohere-fp8` en todos los roles (F3, 16-dic-2026)
- **Estado:** vigente.
- **Decisión:** conservar `openrouter/@preset/ejecutor-cohere-fp8` como modelo de ejecución para todos los roles del SSOT (`src/core/config_roles_modelos.json`).
- **Motivo:** en la comparación F3 (S2.38, 9 casos x 3 modelos), las alternativas no aportaron mejora neta que justificara mayor costo o complejidad.
- **Nota:** cualquier cambio futuro para `arquitecto-ecosistema` (`MODO-NEXO-F2`) requerirá evals de conducta (`MODO-NEXO-F1e`) y aprobación de costo de Jeremy.

### [ADR] ADR-002 · Topología A de un solo salto (`MAX_DEPTH` = 1)
- **Estado:** vigente (aprobada 14-dic-2026).
- **Decisión:** el árbol de delegación tiene un único salto: profundidad 0 (`arquitecto-ecosistema` o despachador raíz) -> profundidad 1 (agente hoja terminal como `programador`).
- **Motivo:** evita tormentas de subagentes y mantiene trazabilidad de presupuesto y procedencia.
- **Estándar aprobado (Jeremy, 31-dic-2026):** se mantiene `MAX_DEPTH=1`. Se documenta como estándar de la industria: profundidad limitada a 1–2 niveles, más topes de pasos/turnos y de presupuesto. Referencias: los subagentes de Claude Code no pueden crear subagentes; el modo jerárquico de CrewAI es manager -> workers con máximo de iteraciones por agente; OpenAI Agents SDK tiene `max_turns`; LangGraph tiene `recursion_limit`.
- **Topes propuestos por flujo** (valores de propuesta; los hará cumplir `flujo.py`, implementación de Aula): máximo 5 pasos por flujo (igual que el plan del planificador); máximo 8 despachos en total, incluidos los reintentos; máximo 1 intervención de recuperación del planificador; tope de US$0.10 por flujo para motores de pago (la suscripción de agy cuenta US$0, pero cuenta para el tope de despachos); más el tope diario existente.
- **Semántica de profundidad:** el planificador nunca delega; `flujo.py` es código Python, no un agente, y llama al despachador una vez por paso, así que cada despacho sigue en profundidad 1 desde la raíz (patrón orquestador-trabajador, igual que la industria: líder + trabajadores, y los trabajadores no crean otros).
- **Profundidad 2:** si en el futuro hiciera falta que un agente cree agentes (profundidad 2), se requiere un ADR nuevo con estos topes.
- **Planificador:** nombre decidido por Jeremy para el nuevo componente (no «coordinador» ni «jefe»). En pedidos compuestos, el despachador pasa el pedido a un planificador de solo lectura que produce un plan de máximo 5 pasos (quién hace qué); Python valida el plan; `flujo.py` ejecuta cada paso a través del despachador; máximo 1 intervención de recuperación + síntesis final; no se crea todavía un rol nuevo en el SSOT; pruebas de aceptación antes de activarlo; los pedidos simples siguen la vía directa.
- **Promoción futura:** Jeremy podría decidir más adelante promover el planificador a un «modo jefe» (más autonomía, p. ej. delegar) según cómo funcione. Esa promoción ocurre SOLO por decisión explícita de Jeremy y requiere un ADR nuevo con los topes de este estándar.
- **Supervisor / modo jefe del planificador (mejora planificada, no activa):** un Supervisor sería un LLM que vuelve a decidir quién actúa después de cada paso. No se adopta ahora porque `flujo.py` ya cubre checkpoints, reintentos, topes y 1 recuperación del planificador, de forma más barata. Se revisará si muchos flujos fallan porque necesitan cambiar de rumbo a mitad del flujo (p. ej. la recuperación del planificador se agota repetidamente), o si Jeremy lo pide explícitamente. Activación solo por decisión explícita de Jeremy y con un ADR nuevo con los topes de este estándar (profundidad, pasos, despachos, presupuesto).

### [ADR] ADR-003 · Memoria persistente en archivos Markdown versionados en git
- **Estado:** vigente (17-dic-2026, Modo Nexo Fase 1).
- **Decisión:** usar `AGENTS.md`, `.cline/rules/00-memoria.md` y `docs/memoria/` versionados en git, con consolidación bajo demanda (`src/core/memoria_consolidador.py`) y compuerta en CI (`src/core/memoria_check.py`).
- **Motivo:** costo cero, auditoría completa por `git diff`, cero lock-in y compatibilidad directa con Cline y `agy`.

### [ADR] ADR-004 · Reglas críticas en barrera ejecutiva y CI, no solo en prompts
- **Estado:** vigente (S2.37–S2.44).
- **Decisión:** las prohibiciones duras (secretos, reescritura git, genealogía, integridad de memoria e índice) se hacen cumplir en `src/core/barrera_comandos.py`, `.cline/hooks/PreToolUse.py`, `scripts/push_rama_pc.ps1` y `.github/workflows/ci.yml`.

### [ADR] ADR-005 · Perímetro operativo validado y requisito previo para autonomía tipo xQc (17-dic-2026)
- **Estado:** vigente.
- **Decisión:** mantener el ecosistema operando dentro de su perímetro validado (tareas de repositorio, un solo salto y presupuesto de centavos) y **no** habilitar autonomía abierta con efectos externos irreversibles (clase de tarea tipo xQc) hasta cerrar los 5 mínimos `ROBUSTEZ-XQC-1..5` registrados en `BACKLOG.md` (compuerta por acción, sandbox y política de egreso, idempotencia de efectos externos, supervisor con resume y verificación de modelo previa en vez de post-hoc).
- **Motivo:** la evaluación de robustez del 17-dic-2026 dio veredicto **NO ROBUSTO** para autonomía tipo xQc y **robusto** en su perímetro real, documentando además 4 brechas no priorizadas (`B3`, `B6`, `B8`, `B9`) en `BACKLOG.md`.

### [ADR] ADR-006 · Verificador unificado de salud bajo demanda y solo lectura (FASE 0, 19-dic-2026)
- **Estado:** vigente.
- **Decisión:** centralizar el diagnóstico del ecosistema en `src/core/salud.py` (`evaluar()`, CLI `python -m src.core.salud` con `--json` y `--check`), ejecutado bajo demanda (sin daemon ni red) y en modo **solo lectura** (no repara, no purga ni sella). Reutiliza los chequeos existentes como subproceso (`sys.executable -m ...`: `memoria_check`, `gen_indice_docs`, `candado_ssot`, `gen_registro_roles`, `audit_secrets`) más paridad nativa del SSOT sin `pytest`, e inspecciona los ledgers de `logs/` degradando ante bytes no UTF-8 (`errors="replace"`). Regla de severidad: `critico` solo ante fallos de gobernanza (`candado_ssot`, `paridad_modelos`, `secretos`); el resto de chequeos y toda evidencia histórica en `logs/` clasifican como `degradado`.
- **Motivo:** reemplaza el health check manual disperso (`HEALTH-1`, FASE 0 de `ROBUSTEZ-XQC-4/5`). Aún no se engancha `--check` como compuerta bloqueante de CI/push hasta limpiar la evidencia histórica degradante del repositorio.

### [ADR] ADR-007 · Evidencia declarativa vs verificada en procedencia de modelos (F1 US0, 19-dic-2026)
- **Estado:** vigente.
- **Decisión:** usar `gate_modelos.clasificar_evidencia(origen, modelo_real)` como criterio único compartido entre `Procedencia.evidencia` (campo aditivo normalizado en `__post_init__`), `src/core/procedencia_reporte.py` (CLI `--json`/`--check`, por rol, solo lectura y con redacción) y `src/core/salud.py` (`leer_procedencia`). Regla fail-closed: `origen=forzado` (o líneas antiguas sin `origen`) clasifica como `declarativa` (un `MATCH` ahí es tautológico y no prueba el modelo cobrado); `run_result`/`agent_event` con modelo informado clasifica como `verificada`; cualquier otro caso (`corte`, `desconocido`, sin modelo) clasifica como `sin_evidencia`. No cablear `procedencia_reporte --check` en CI ni en `salud.CHEQUEOS` mientras existan los 6 roles históricos sin evidencia verificada (`rol-genealogia`, `despachador`, `rol-aula`, `rol-admin`, `rol-arquitecto`, `rol-investigador`).
- **Motivo:** en la medición real de `logs/model_provenance.jsonl` (4598 registros), 4253 `MATCH` eran declarativos/tautológicos (incluido `despachador` con 315 registros y 0 verificados) frente a solo 133 `MATCH` verificados. Tratar `origen=forzado` como prueba ocultaba el hueco real de verificación del modelo usado (F1).

### [ADR] ADR-008 · Resolución externa, opt-in y fail-closed de modelos en OpenRouter (F3, 20-dic-2026)
- **Estado:** vigente.
- **Decisión:** resolver el modelo real detrás de un alias `@preset/<slug>` mediante `src/core/procedencia_openrouter.py` (`ClienteOpenRouter` inyectable, solo lectura, biblioteca estándar `urllib`, pruebas sin red) y exponerlo en `procedencia_reporte` únicamente de forma **opt-in** (`--modelo-real`). Separar explícitamente dos alcances que no deben confundirse: `configurado` (`GET /api/v1/presets/<slug>`, sin gasto de tokens) y `servido` (`GET /api/v1/generation?id=<id>`, consistencia eventual ~12 s tras un 404 inicial). Regla fail-closed: cualquier error HTTP/red/`HTTPException`, JSON inválido, campo `model` ausente, slug con `/` o `..` (path traversal) o falta de llave devuelve `verificado=False` (`sin_evidencia`). Leer la llave solo por `llaves_proposito.leer_llave` y redactar toda salida textual y JSON. Mantener `src/core/salud.py` sin llamadas de red y **no** escribir en `logs/model_provenance.jsonl` hasta agregar un `origen` dedicado en `gate_modelos.clasificar_evidencia`.
- **Motivo y evidencia medida:** compuerta positiva medida en vivo contra OpenRouter (`docs/bitacora_cline/42_f3_procedencia_openrouter.md`, costo US$0.00000171 por 1 token). El alias `@preset/ejecutor-cohere-fp8` resuelve a `deepseek/deepseek-v4.1-flash-1017` en `/presets` y `deepseek/deepseek-v4.1-flash-20261017` en `/generation`, con proveedor solo `Cohere`, cuantización `fp8` y `allow_fallbacks: false`. Nota técnica: las dos fuentes usan sufijos de fecha distintos, por lo que cualquier comparación futura requiere normalizar el sufijo para evitar `MISMATCH` falsos.

### [ADR] ADR-009 · Matriz de competencias entre roles: un solo escritor por artefacto (26-dic-2026)
- **Estado:** vigente.
- **Decisión:** la matriz rol × «puede / no puede escribir» vive **solo** en el SSOT (`dominio`, `solo_lectura`, `escribe_en`, `no_escribe_en` por rol) y se publica renderizada en `shared/REGISTRO_ROLES.md`; ningún `SKILL.md` duplica la tabla, cada uno declara únicamente su propia frontera. Fronteras decididas: **(1) código del repo de genealogía** (`herramientas_datos/**` y sus pruebas) es de `programador`; `admin-genealogia` solo **propone** el cambio y ejecuta los scripts (opción A: un único escritor de código). **(2) Código de este ecosistema:** `programador` implementa todo `src/**` y `scripts/**`; `arquitecto-ecosistema` es dueño de `src/core/**` (núcleo de gobernanza) y de los artefactos de gobernanza (SSOT y su sello, `.clinerules`, reglas, SKILLs, ontología, memoria). **(3) Datos** (`.ged`, derivados, backlog maestro): solo `admin-genealogia`; `consulta-genealogia` es de solo lectura. **(4) Documentación** (`docs/`, runbooks): `documentador`, con un solo escritor; cada rol escribe su propia bitácora de sesión como evidencia. **(5) Memoria y gobernanza:** `arquitecto-ecosistema`. Cumplimiento duro en `src/core/fronteras_roles.py`: el hook `PreToolUse` bloquea la edición fuera de frontera **nombrando el rol correcto**, y el enrutador pide validación y propone el rol capaz cuando una orden de escritura nombra rutas ajenas. Los commits `4773b46` y `61c3f3f` (escritos por `admin-genealogia`) se **aceptan** —no había regla y sus pruebas pasan—, pero quedan bajo la propiedad de `programador`, que los re-revisa; no se reescribe historia.
- **Motivo:** el 26-dic-2026 el trabajo de programación de dos encargos lo hizo `admin-genealogia` (0 despachos a `programador` y 7 a `admin-genealogia` en el ledger de idempotencia), porque ninguna regla impedía a un rol editar código de un repo que no es el suyo. Que el rol que ejecuta el script que muta la fuente de verdad sea también el que escribe ese script cierra un bucle de auto-modificación sin revisión independiente: es el mismo patrón que el candado del SSOT prohíbe en la gobernanza de modelos.

### [ADR] ADR-011 · Los conteos derivados son Nivel 1 y el nivel es dato del SSOT (26-dic-2026)
- **Estado:** vigente.
- **Decisión:** los conteos factuales derivados del `.ged` (personas, familias, fuentes, fotos,
  `RESN`, ocultas, `ged_md5`) son DATO DERIVADO, no gobierno: los genera `generar_gobierno_drive.py`
  dentro de los marcadores `<!-- conteos:auto:inicio -->` / `<!-- conteos:auto:fin -->` de `AGENTS.md`
  y `decisiones.md` y **nunca requieren aprobación**. El Nivel 2 queda para el cuerpo/prosa y las
  reglas de esos documentos, para el `.ged`, para los borrados y para renombrar carpetas canónicas.
  El nivel se declara como dato por rol en el SSOT (`nivel_2_en`), el guard lo nombra al bloquear
  (`fronteras_roles`), el despachador lo declara en cada encargo (`.clinerules` §6.8) y la compuerta
  `verificar_conteos_docs.py --check` corre dentro de `aplicar_parche_ged.py::regenerate` y en
  `validar.py`.
- **Motivo:** el 26-dic-2026 la actualización de conteos de `AGENTS.md`/`decisiones.md` quedó 6
  versiones atrás. El Nivel 2 estaba solo en prosa (`src/skills/admin-genealogia/SKILL.md:34-38`),
  fuera del SSOT, sin obligación de declararlo en el encargo, y el guard bloqueaba la escritura de
  `admin-genealogia` asignándola a `arquitecto-ecosistema`, rol que por dominio no puede escribir
  en ese workspace: el documento no tenía escritor legal posible.
- **Nota de numeración:** `ADR-012` queda **libre** para el contrato de publicación (decisión distinta
  y todavía pendiente); no se registra aquí.

### [ADR] ADR-013 · D1 — Personas sin fecha de nacimiento ni bautizo: fail-closed como marca privada (30-dic-2026)
- **Estado:** vigente (decisión de negocio aprobada por Jeremy el 30-dic-2026; vinculada a `ADR-012` / `arbol-web/1`, sin declarar `ADR-012` vigente).
- **Decisión:** opción 1, **fail-closed como marca, no como eliminación**. En el primer corte de exportación pública, toda persona sin `BIRT`/`CHR` (ni `BAPM`) y sin `DEAT` se **marca privada** (campo `privado`/visibilidad, con motivo). La marca únicamente la **oculta en la proyección/exportación PÚBLICA**; en entornos locales (app local, vistas familiares/privadas y el `.ged`) sigue **completamente visible** para Jeremy y no se borra ni se altera el registro ni el `.ged`.
- **Apertura posterior:** caso por caso con el inventario B1 mediante una bandera explícita revisada por Jeremy (`revision_publicar`). Una persona con `RESN privacy` exige además confirmación explícita.
- **Implementación de referencia:** `src/systems/genealogia/privacidad_d1.py` + `src/systems/genealogia/test_privacidad_d1.py` (commit `86a96c9`, `programador`).
- **Pendiente (no incluido en esta tanda):** el exportador existente `exportar_arbol_web.py` del repo privado `genealogia-familiar` hoy publica a quien no tiene fechas si es ancestro a 3+ generaciones (regla §9, opción «por generación»). Alinear ese exportador con D1 es trabajo aparte de código de genealogía (`programador`) y **todavía no se hizo**.
- **Nota de numeración:** `ADR-012` sigue **libre/pendiente** para el contrato de publicación; esta entrada registra únicamente la decisión D1 sin activar `ADR-012`.

---

## Decisiones propuestas (`[ADR]` en estado `propuesto`)

> Un `[ADR]` de esta sección **todavía no manda**: es un borrador esperando la decisión de Jeremy. Solo
> pasa a «Decisiones vigentes» cuando él dice «sí» y se reescribe con `Estado: vigente`.

### [ADR] ADR-010 · Habilitación acotada de la API oficial de FamilySearch (borrador, 26-dic-2026)
- **Estado:** `propuesto` — **no vigente**; pendiente de decisión de Jeremy.
- **Decisión propuesta:** permitir consultas a la API oficial de FamilySearch **solo** sobre el *User Tree* privado (OAuth 2.0 + PKCE, cliente único), con consulta puntual por `pid`, solo ancestros fallecidos, uso personal/familiar sin fin comercial y las condiciones C1–C10 del dictamen `logs/dictamen_g1_consulta_genealogia.md`. Todo lo demás (web, buscador, imágenes, `Records`, recolección masiva, personas vivas, árbol mundial, navegador automatizado e ingesta automática al árbol) sigue prohibido.
- **Motivo:** el expediente `docs/investigacion/API_FAMILYSEARCH_EVALUACION.md` confirma plataforma oficial, OAuth + PKCE y *User Tree* privado; el rol afectado la acepta **con condiciones**; y hoy G1 es **solo norma** (medido: la barrera `PreToolUse` no bloquea ninguna URL de FamilySearch) mientras el único bloqueo por subcadena frenaría la llamada legítima.
- **Condicionado a:** que Jeremy lea y cite el ToU (C2) y a que se apruebe una app personal/familiar con *User Tree* disponible (C3). Si falla cualquiera de las dos, G1 no se enmienda.
- **Borrador completo (mapa C1–C10, 13 artefactos con rol dueño y 8 pasos en orden):** [adr-010_propuesto_habilitacion_api_familysearch.md](adr-010_propuesto_habilitacion_api_familysearch.md).

---

## Opciones rechazadas (`[RECHAZADA]`)

### [RECHAZADA] REC-001 · Adoptar `deepseek-v4.1-flash` o `claude-haiku-5.5` en F3
- **Por qué se rechazó:** evaluados en F3 (`docs/propuesta_f3_modelos_por_rol.md`); no superaron al preset actual en relación calidad/costo ni justificaron migración de roles.
- **Regla:** no volver a proponerlos para F3 salvo evidencia nueva con evals reproducibles.

### [RECHAZADA] REC-002 · Restaurar `ejecutor_bionic.py` o revivir `asistente-escritorio`
- **Por qué se rechazó:** retirados en S2.40 (`docs/bitacora_cline/36w_s240_retiro_asistente_skillopt_heredados.md`) por fallos recurrentes de autenticación y duplicidad operativa.

### [RECHAZADA] REC-003 · Reintroducir el bloque `_tiers` en el SSOT
- **Por qué se rechazó:** configuración muerta retirada en S2.41 (`docs/bitacora_cline/36x_s241_retiro_tiers.md`); los tres niveles apuntaban al mismo modelo y ocultaban el modelo real.

### [RECHAZADA] REC-004 · Aplicar la propuesta SkillOpt `20261216_0034_programador`
- **Por qué se rechazó:** degradó la calificación de `9.0` a `8.5` en el banco de evaluación (rechazada por Jeremy el 16-dic-2026).

### [RECHAZADA] REC-005 · Servicios de memoria en la nube (`Mem0`, `Zep`, `Letta`, `supermemory`, `Basic Memory Cloud`)
- **Por qué se rechazó:** reevaluación explícita del 17-dic-2026. Se descartan por **costo recurrente**, **falta de auditabilidad local en git** y **lock-in** con proveedor externo (no por privacidad de genealogía).

### [RECHAZADA] REC-006 · Verificar el modelo de la sesión de escritorio mediante el hook `PreToolUse` (F2, 19-dic-2026)
- **Por qué se rechazó:** en la compuerta del paso 0 de F2 (`docs/bitacora_cline/41_f2_procedencia_sesion.md`), el volcado de claves del payload real de `.cline/hooks/PreToolUse.py` (`hookName = "tool_call"`) confirmó ausencia total de `model` y `provider` (`rutas_modelo: []`). Implementar `procedencia_sesion.py` o un hook sobre `PreToolUse` fabricaría evidencia declarativa/tautológica.
- **Regla:** no volver a proponer captura de modelo por `PreToolUse` salvo que cambie el contrato de Cline o se mida en otro `hookName` distinto que sí transporte el modelo real.

### [RECHAZADA] REC-007 · Adoptar `deepseek-v4.1-flash-1214` o su variante uncensored (26-dic-2026)
- **Decisión de Jeremy (26-dic-2026):** seguir usando `openrouter/@preset/ejecutor-cohere-fp8` en **todos** los roles del SSOT; no se adopta la variante `1214` ni su versión uncensored.
- **Evidencia verificada:** la variante uncensored **no existe** en OpenRouter; solo se sirve en OpenUncensored a **0.33/1.32 USD por 1M**, es decir **2.2x** el oficial alineado y **~7.3x** la entrada / **4.9x** la salida frente a nuestro preset. Además los guardrails, la allowlist y el SSOT sellado la bloquean, y los pesos comunitarios de **~763B** con GGUF de **207-282 GB** son inviables en local.
- **Regla:** no volver a proponerla salvo evidencia nueva y medible (benchmark reproducible + aprobación de costo de Jeremy).

### [RECHAZADA] REC-008 · Adoptar `0xBreadguy/found` como dependencia o runtime (26/29-dic-2026)
- **Por qué se rechazó:** veredicto confirmado el 29-dic-2026 con evidencia durable en `docs/bitacora_cline/50_analisis_found.md` (restituye la evidencia previa de `logs/`, que fue purgada). Es versión `0.2.0` (46 commits) y acopla una toolchain ajena al ecosistema Python (Bun 1.3+, Svelte/MapLibre, Wrangler/Cloudflare Pages y MoonBit).
- **Qué sí se adopta:** únicamente sus **patrones**, portados a Python sin añadir runtimes nuevos (proyección por lista blanca estricta, escáner de canarios sobre el artefacto final, manifiesto determinista con hashes, separación `public` vs `family` y núcleo puro sin I/O).
- **Regla:** no adoptar `0xBreadguy/found` como dependencia ni introducir Bun/MoonBit; portar solo sus patrones a Python cuando Jeremy apruebe `ADR-012-CONTRATO`.

### [RECHAZADA] REC-009 · Arreglar `conversor_ged_json.py` (30-dic-2026)
- **Por qué se rechazó (nota anti-resurrección, FS-05):** código muerto que se **retira**, no se arregla. La línea 24 tomaba el `xref` como etiqueta, escribía a `Reciclaje_Ecosistema/...` y no tenía llamadores.
- **Ejecución:** `src/systems/genealogia/conversor_ged_json.py` fue retirado en commit dedicado `16f4358` con prueba anti-resurrección `src/systems/genealogia/test_conversor_retirado.py`.
- **Numeración:** se usa `REC-009`, **no** `REC-008` (`REC-008` está ocupado por `0xBreadguy/found`).
- **Referencias:** `docs/bitacora_cline/45_eventos_arbol_candado_api.md` §A.2 y `docs/memoria/adr-010_propuesto_habilitacion_api_familysearch.md` §8.
- **Regla:** no restaurar ni arreglar `conversor_ged_json.py`.

---

## Correcciones de conducta y operación (`[CORRECCION]`)

### [CORRECCION] COR-001 · No preguntar "¿sigo?" dentro del alcance acordado
- **Corrección:** si una lista de ítems o encargo ya fue aprobado, ejecutar de corrido sin pausar entre ítems preguntando si continúa. Reportar al completar hitos o al cerrar.

### [CORRECCION] COR-002 · Responder directo en el chat con el veredicto primero
- **Corrección:** evitar generar archivos de reporte, páginas HTML o GitHub Pages cuando Jeremy solo pidió respuesta o análisis. Ir al grano en el chat en español.

### [CORRECCION] COR-003 · Criterio correcto para descartar herramientas cloud en genealogía
- **Corrección:** la genealogía es pública; nunca descartar servicios cloud de memoria argumentando confidencialidad de datos genealógicos. El criterio real es **costo**, **auditabilidad** y **lock-in**.

### [CORRECCION] COR-004 · Nunca inspeccionar ni pedir el archivo local de secretos
- **Corrección:** nunca pedir abrir, leer, listar ni imprimir el archivo local de secretos ni variables de entorno del sistema; usar `src/core/config_llaves.json` y los runbooks para conocer nombres de configuración.

### [CORRECCION] COR-005 · No lanzar dos `cline-cli` en paralelo en el mismo workspace
- **Corrección:** evitar ejecutar dos instancias de `cline-cli` en paralelo sobre el mismo workspace; un hijo puede morir en silencio sin evento `done` ni `stderr`. Ejecutar los despachos en serie dentro del mismo workspace.
- **Plan aprobado (Jeremy, 31-dic-2026):** corregir la limitación técnica por fases: (1) cola + heartbeat + cerrar las condiciones de carrera del repo; (2) probar 2 instancias; (3) git worktrees gestionados por Python, máximo 2 trabajadores. Sin locks por archivo. Las escrituras de genealogía siempre en serie. Mientras tanto sigue vigente la ejecución en serie. Implementa: Aula.

### [CORRECCION] COR-006 · No reformular tareas para esquivar la idempotencia del despacho
- **Corrección:** no reescribir el enunciado de una tarea para eludir la ventana de idempotencia del despacho, ya que degrada el ruteo semántico y cae a fallback; esperar la ventana de 90 s o usar `--force`.

### [CORRECCION] COR-007 · Lanzar comandos de despacho con `Start-Process` ante el corte de 30 s del shell
- **Corrección:** el comando de despacho excede el corte de 30 s del shell de Cline; lanzarlo con `Start-Process` y leer su salida desacoplada en lugar de bloquear la llamada del shell.

### [CORRECCION] COR-008 · Reglas obligatorias de la sesión raíz deben vivir en .clinerules
- **Corrección:** aprendizaje de la prueba en vivo del 17-dic-2026: poner una regla solo en `.cline/rules/*.md` no garantiza que el despachador raíz la ejecute. Toda obligación de cierre (como consolidar memoria con `memoria_consolidador`), concurrencia en serie, espera acotada (`--espera 18`), reintento sin fallback (`--agent`), zona horaria `America/Lima (UTC-5)` y ruta real de ledgers (`logs/delegacion_idempotencia.jsonl`) de la sesión raíz debe estar explícita en `.clinerules`.

### [CORRECCION] COR-009 · Regenerar `INDICE.md` con `gen_indice_docs` después de `git add`
- **Corrección:** `python -m src.core.gen_indice_docs` indexa únicamente archivos `.md` rastreados (`git ls-files`) y `INDICE.md` nunca se edita a mano. Al añadir un `.md` nuevo (como una bitácora), hacer `git add` del archivo primero, ejecutar `gen_indice_docs`, agregar `INDICE.md` y confirmar `gen_indice_docs --check` en verde antes del commit.

### [CORRECCION] COR-010 · Acotar encargos de `programador` bajo el tope de 120 iteraciones y auditar cierre si muere sin `done`
- **Corrección:** aprendizaje operativo de F1/US0 (19-dic-2026, despacho `programador` `4b577a676e4a`): si un hijo agota el tope de 120 iteraciones, muere sin evento `done`, sin hacer commit y sin registrar línea automática en `docs/archivo_despachos.md`. Dividir encargos extensos (implementación, QA y cierre documental) en pasos acotados con margen bajo el tope y, ante cualquier corte sin `done`, verificar `git status`, `docs/archivo_despachos.md` y `python -m src.core.salud` antes de relanzar o cerrar la entrega.
- **Regla:** Acotar encargos de `programador` en pasos con margen bajo el tope de 120 iteraciones (dividiendo implementación, QA y cierre documental). Si un despacho corta sin `done`, no hace commit ni registra cierre automático: auditar `git status`, `docs/archivo_despachos.md` y `python -m src.core.salud` antes de relanzar o cerrar la entrega.

### [CORRECCION] COR-011 · Commitear el delta de contabilidad post-despacho antes del push y añadir archivos siempre por nombre
- **Corrección:** patrón medido en F2 (19-dic-2026) y reconfirmado en F3 (20-dic-2026, `F2-H5` en `BACKLOG.md`): el cierre automático de un despacho actualiza `docs/archivo_despachos.md` y `shared/ESTADO_PROYECTO.md` **después** del commit del hijo, provocando que `scripts/push_rama_pc.ps1` aborte por cambios rastreados sin commit. Mientras `F2-H5` siga abierto, revisar `git status`, commitear explícitamente esa contabilidad antes de ejecutar el push y añadir siempre archivos **por nombre** verificando `git diff --cached --name-only` (nunca `git add -A`, para no arrastrar sidecars locales sin rastrear).
- **Regla:** Mientras `F2-H5` siga abierto, antes de ejecutar `scripts/push_rama_pc.ps1`, revisar `git status` y commitear explícitamente el delta de contabilidad post-despacho en `docs/archivo_despachos.md` y `shared/ESTADO_PROYECTO.md`. Añadir archivos siempre por nombre verificando `git diff --cached --name-only`, nunca `git add -A`.

### [CORRECCION] COR-012 · `agy` headless no puede aprobar comandos: `--mode auto` no es lo mismo que permisos
- **Corrección:** medido el 26-dic-2026 con `agy` 1.6.4 en este Windows, hay **dos capas** y solo una rompe el despacho:
  - (a) **Sandbox/`--mode auto`:** solo emite un aviso y continúa en el modo por defecto (`sandboxing on Windows requires Windows 11 24H2 or later ... Failed to find CreateProcessSecurityEnvironment procedure in processmodel.dll`). No es la causa del fallo: el mismo prompt devuelve `response: "OK"` con y sin `--mode auto`.
  - (b) **Permisos de herramientas en `-p`:** ninguna herramienta `command` puede pedir aprobación, así que se auto-deniega (`denied_actions: [{action: "command"}]` + `response: ""` + stderr `agy: no output produced`). `read_file` sí se permite sin allow-rule.
- **Semántica de `permissions.allow` (medida, no documentada):** las reglas `command(<target>)` son **literales por comando**: `command(echo)` no cubre `echo HOLA`; `command(echo HOLA)` no cubre `echo HOLA MUNDO`; `command(echo *)` no concede nada; solo `command(*)` cubre comandos arbitrarios, y eso equivale funcionalmente a `--dangerously-skip-permissions` (prohibido por la skill `agy-antigravity`).
- **Consecuencia:** un despacho por `agy` solo devuelve respuesta no vacía si la tarea no ejecuta comandos (leer archivos y razonar). Para roles que corren `pytest`/`ruff`/`git` la única vía headless es `command(*)` (decisión de gobernanza, requiere `[ADR]`) o pasar `--settings` con la lista exacta de comandos (hoy `construir_comando_agy` no pasa `--settings`).
- **Por qué se quema la bolsa en cada intento:** `src/core/bolsas_motores.py:1005-1019` clasifica el fallo como `acciones_denegadas_headless`, pero `:1073-1078` salta a la bolsa siguiente **sin** persistir bloqueo; solo la rama de error de cuota (`:1058-1071`) llama a `bloquear_bolsa`. Por eso cada despacho reintenta `agy-gemini`, falla, reintenta `agy-claude`, falla y cae a `openrouter`, sin `logs/agy_estado.json` que lo evite.
- **Evidencia reproducible (sin despacho hijo):** `agy -p "responde solo: OK"` → `SUCCESS` con `response: "OK"`; `agy -p "Ejecuta en la terminal: echo HOLA..."` → `denied_actions: [{action: command}]`; `agy --settings '{"permissions":{"allow":["command(*)"]}}' -p "<mismo prompt>"` → `response: "HOLA"` sin `denied_actions`.
- **Regla:** No depender de `agy` headless (`-p`) para tareas que ejecuten comandos (`pytest`/`ruff`/`git`) sin `--settings` acotado (`command(regex:...)` en `allow` + denylist en `deny`) o una decisión `[ADR]` sobre `command(*)`.
- **Actualización verificada (30-dic-2026, `agy 1.6.6` en Windows):** `--settings` sí soporta **`command(regex:...)`** y aplica precedencia `Deny > Ask > Allow` sin `command(*)` ni `--dangerously-skip-permissions`:
  - Positivo: `agy --settings '{"permissions":{"allow":["command(regex:echo\\s+HOLA)"]}}' --output-format json --print-timeout 1m -p "Ejecuta en la terminal exactamente: echo HOLA . Luego responde solo la salida."` → `status: "SUCCESS"`, `response: "HOLA\n"`.
  - Negativo: `allow: ["command(regex:echo\\s+.*)"]` + `deny: ["command(regex:echo\\s+BLOQUEADO)"]` → `Permission denied for command(echo BLOQUEADO). Matches user-configured deny rule.`.
  - Cableado en el repo: `src/core/config_bolsas_motores.json` (`permisos_headless_agy`), `src/core/roles_repo.py` (`construir_comando_agy(..., settings_json=...)` con guarda fail-closed que rechaza `command(*)`) y `src/core/bolsas_motores.py` (`resolver_motor_rol` y `preparar_ejecucion`).
- **Nota (30-dic-2026, hora de Lima UTC-5):** agy 1.6.4 puede escribir dentro del repo con allow write_file(.); los deny literales protegen los archivos locales de configuracion privada, la base de datos, el SSOT y los SKILL.md sellados. Los deny literales se generan tambien dinamicamente solo por nombre de archivo, porque los regex y globs no protegen escrituras.

### [CORRECCION] COR-013 · `found` no descarta todas las notas: publica `ReviewedText` verificable por hash
- **Corrección:** en la verificación directa de `0xBreadguy/found` (`docs/bitacora_cline/50_analisis_found.md`, 29-dic-2026), `packages/core/src/privacy.ts` confirmó que `found` **no** elimina todas las notas; publica `stories` y `mysteries` como `ReviewedText` (texto + revisor + fecha + hash FNV-1a + estado) y descarta únicamente PII y datos de personas vivas.
- **Regla:** Al citar o portar el patrón de privacidad de `found`, no asumir que borra todas las notas: el patrón es publicar solo texto revisado verificable por hash, pendiente de decisión de negocio de Jeremy para `ADR-012-CONTRATO`.

## Criterio de promoción de correcciones a skill
Cuando una `[CORRECCION]` cumpla **cualquiera** de estas condiciones:
1. Se repite **2 o más veces** en sesiones o entregas distintas, o
2. Aplica a la conducta transversal de todo un rol (no a un caso aislado),
debe promoverse en el siguiente encargo a:
- una regla explícita en `src/skills/<rol>/SKILL.md` o `.cline/rules/`, y
- un caso de prueba en `src/systems/evals/casos_conducta.json` (o una guarda determinista en `src/core/`).

---

## Plan aprobado de patrones (31-dic-2026)

- **GUARDRAILS-SALIDA** aprobado: 3 pilotos (código, investigación, genealogía); Python verifica hechos; luego documentación, arquitectura/SSOT y costos; los pedidos multi-tarea se descomponen.
- **CONTEXTO-ENTRE-DESPACHOS** aprobado: prerequisito corregir B9; JSON validado; tope 4 000 caracteres por fuente; bloquear datos de genealogía hacia otros dominios.
- **MICRO-FLOWS-CHECKPOINT** aprobado: estado en `logs/flujos/`, `bloqueado_sucio` sin borrar, envíos externos al final con claves de idempotencia, reintento 1–2, aviso por Telegram, retomar desde el paso fallido, tope de despachos por flujo, compuertas de aprobación humana, identificador común del flujo.
- **MEMORIA-POR-ROL** aprobado pero diferido: activar si la memoria leída por despacho supera ~300 líneas, o un rol se equivoca por una regla de otro dominio, o se activa MODO-NEXO-MCP; entradas sin ámbito aparecen en todas las vistas.
- **Seguridad de fronteras de agy** cerrada el 31-dic-2026.

Orden: seguridad -> 1 -> 2 -> 3 -> planificador -> concurrencia por fases -> memoria.

Responsables: Aula (programación de 1, 2, 3, 5 y 7), Nexo (arquitectura, SSOT y diseño de seguridad).

Detalle en `BACKLOG.md`, sección «Sesión del 31-dic-2026 · plan aprobado de patrones (CrewAI) y seguridad de agy (PER0)».

## [ADR] Migracion agy por defecto: bloqueo de overrides y cascada por tiers (31-dic-2026)
- **Estado:** aprobado e implementado (Jeremy, 31-dic-2026; enmienda aprobada el 1-ene-2027, hora Lima). Paso 1 (bloqueo de overrides) y Paso 2 (tiers en el SSOT y cascada por tier en `src/core/config_bolsas_motores.json` + `src/core/bolsas_motores.py`) implementados y cerrados.
- **Decision (Paso 1) · Bloqueo por defecto de overrides que arrancan en Cline/OpenRouter:** quedan bloqueados `--politica openrouter`, `--bolsa openrouter`, `solo-bolsa` sobre openrouter, `bolsa_forzada` y la variable `ECOSISTEMA_POLITICA_MOTOR`, salvo excepcion aprobada que declare `--motivo-override` (o `ECOSISTEMA_MOTIVO_OVERRIDE`). Cada intento se registra con la politica pedida, el motor, el modelo y un `motivo_clasificado`, de modo que un override no aprobado es visible en el ledger en vez de degradar el motor en silencio.
- **Motivo:** `agy` corre con la suscripcion (costo US$0 por llamada) y era el unico camino que no gastaba bolsa; los overrides manuales lo saltaban y volvian a facturar en Cline/OpenRouter sin que ningun registro lo delatara.
- **Decision (Paso 2) · Tiers `low`/`mid`/`high` en el SSOT y cascada declarativa:** el SSOT `src/core/config_roles_modelos.json` solo declara el `tier` de cada rol (con `_tiers_cascada_comentario` explicando la semantica), mientras que el orden de motores por tier vive en `src/core/config_bolsas_motores.json` (`cascada_por_tier`) y lo ejecuta `src/core/bolsas_motores.py`. `tier` es una etiqueta declarativa de FinOps: NO cambia el modelo efectivo del rol (que sigue siendo su campo `model`) ni su `prioridad` (etiqueta espejo del SKILL.md). Mapeo de los 9 roles:
  - `high`: `arquitecto-ecosistema`, `despachador`.
  - `mid`: `programador`, `investigador-ia`, `admin-genealogia`, `investigador-genealogia`.
  - `low`: `documentador`, `control-costos`, `consulta-genealogia`.
- **Cascada por tier (orden de intentos, actualizada con la enmienda del 1-ene-2027):**
  - `low`: sin cambios (`agy-gemini` en nivel low -> validar la salida -> 1 reintento con otro Gemini salvo cuota agotada -> OpenRouter barato; sin Claude).
  - `mid`: `gemini-4-neon-medium` -> `gemini-4-neon-high` -> `gemini-4-neon-xhigh` -> `agy-claude` `claude-sonnet-5-5-low` (reemplaza la regla anterior de «sin Claude ni OpenRouter; si Gemini se agota, se bloquea»; sigue **sin OpenRouter** en `mid`).
  - `high`: `gemini-4-neon-xhigh` -> `agy-claude` `claude-sonnet-5-5-medium` -> `agy-claude` `claude-opus-5-5-medium` (orden ascendente de tamano: Sonnet antes que Opus; **sin OpenRouter**).
- **Enmienda (1-ene-2027, hora Lima):** Jeremy aprobo Sonnet en `high` y Claude low en `mid` (aprobacion Nivel 2 registrada en `logs/aprobaciones_nivel2.json`; commit de la enmienda: `a6a69aa`). Citas textuales de Jeremy:
  - 18:40: "si suena bien en high agregame sonnet dependiendo cual es mas grande en mid agrega los claude lows"
  - 18:43: "por favor aprueba el cambio"
- **Reglas transversales de la cascada:** todos los Gemini comparten `grupo_cuota` `"Gemini Models"` y todos los Claude comparten `grupo_cuota` `"Claude and GPT models"`, asi que un agotamiento real de cuota no se rodea rotando dentro del mismo grupo; una denegacion de seguridad nunca cambia de motor ni cae a Cline/OpenRouter (se bloquea y se reporta).
- **Commits de implementacion:** `a0d56a0`, `c8769fa`, `d8c55ef`, `de28dad`, `acdc980`, `e569119`, `f42e93b` y `a6a69aa`.
- **Procedencia:** el SSOT se edito por la via de despacho autorizada (`arquitecto-ecosistema`) y se sello con `python -m src.core.candado_ssot --sellar` (hash `632fed99456b...`); `python -m src.core.candado_ssot --check` en verde.

