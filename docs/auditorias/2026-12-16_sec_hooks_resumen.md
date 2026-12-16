---
tipo: auditoria
estado: vigente
fecha: 2026-12-16
tema: SEC-HOOKS resumen de hooks.jsonl y dry-run
resumen: "Resumen semantico de hooks.jsonl del perfil de Cline y dry-run de redaccion de secretos (sin valores). Limpieza aplicada el 16-dic-2026 y verificada."
---

# SEC-HOOKS — resumen de hooks.jsonl y dry-run de limpieza (16-dic-2026)

Autor: Nexo. Archivo analizado: C:/Users/jerem/.cline/data/logs/hooks.jsonl (fuera del repo).
Este documento no contiene ningún valor de secreto: solo conteos, longitudes y sufijos de 3 caracteres.

## Resumen semántico

- Tamaño: 102 725 162 bytes (~98 MiB). Líneas: 18 356 (todas JSON válido). Tareas distintas: 287.
- Rango (hora Lima): 2026-12-05 11:35 → 2026-12-15 23:59.
- Eventos por hookName: tool_call 7 964, tool_result 7 951, prompt_submit 1 517, agent_start 426, agent_end 370, session_shutdown 89, agent_error 20, agent_abort 19.
- Herramientas más usadas: run_commands 8 329, editor 4 266, read_files 2 546, submit_and_exit 276, search_codebase 122, fetch_web_content 58, herramientas team_* ~250.
- Raíces de trabajo: Ecosistema_Multiagente en C:/Proyectos (15 489 eventos), prueba_modelos_resultados/juez_vacio (1 377), G:/Mi unidad/Desarrollo/Ecosistema_Multiagente (416), carpetas prueba_modelos/O* (~200).
- Líneas por día (Lima): 05-dic 2 737; 06-dic 2 576; 08-dic 62; 12-dic 1 462; 13-dic 2 937; 14-dic 3 420; 15-dic 5 162.
- Es el log interno de los hooks de Cline: guarda entradas y salidas completas de cada herramienta. No hay hooks configurados en el repo ni en el perfil.

## Secretos encontrados

| Tipo | Ocurrencias | Líneas | Origen | ¿Vigente? |
|---|---|---|---|---|
| Llave OpenRouter sk-or-v1 (73 caracteres, sufijo 152) | 2 | 165 | lectura de un .env antiguo en G:/Mi unidad/Desarrollo/Ecosistema_Multiagente (05-dic) | No coincide con la OPENROUTER_API_KEY actual del .env del repo ni con la de ~/.cline-keys (comparación por hash): vieja/rotada |
| Token de bot de Telegram (sufijo AU0) | 2 | 165 | la misma lectura de .env antiguo | No coincide con el TELEGRAM_BOT_TOKEN actual del .env del repo (comparación por hash) |
| sk- de 25 caracteres, sufijo mFQ, tras Bearer | 10 | 3 330 | fetch_web_content de docs.litellm.ai (guardrails), 06-dic | Ejemplos públicos de la documentación de LiteLLM (presentes en copias archivadas de esa página de 2025 y del 03-dic-2026; hoy la página usa marcadores) |
| sk- de 25 caracteres, sufijo kSQ | 6 (2 tras Bearer) | 3 330 | la misma página de LiteLLM | Igual: ejemplo público de la documentación |
| sk- de 25 caracteres, sufijo acA | 12 | 3 324, 3 393, 3 398 | fetch_web_content de docs.litellm.ai (virtual keys), campos key/token de una respuesta de ejemplo | Ejemplo de la documentación (no confirmado contra copia archivada) |

Los 12 tokens Bearer de 25 caracteres (mFQ x10, kSQ x2) son los de la fila mFQ y los 2 kSQ que siguen a Bearer. No son tokens de sesión de Cline, del hub ni de un servidor local: son claves de ejemplo de LiteLLM para localhost:4000.

No se encontraron patrones sk-ant, ghp_/github_pat_, AIza ni xox.

## Dry-run (no se modificó nada)

- Archivo en uso: se pudo abrir en modo exclusivo, así que ningún proceso lo tenía bloqueado en ese momento. Última escritura: 15-dic 23:59:59 (Lima). Hay procesos Cline vivos (cline-app, desktop-backend y hub-daemon) que pueden volver a escribir en él.
- Respaldo previo propuesto (fuera del repo): C:/Users/jerem/.cline-respaldos/sec_hooks/hooks.jsonl.AAAAMMDD_HHMM.bak
- Redacción propuesta, línea por línea y conservando el resto intacto:
  - línea 165: 2 llaves OpenRouter (sufijo 152) → [REDACTADO sk-or sufijo 152]; 2 tokens de Telegram (sufijo AU0) → [REDACTADO telegram sufijo AU0].
  - líneas 3 324, 3 330, 3 393, 3 398: 28 claves de ejemplo sk- de 25 caracteres (acA 12, mFQ 10, kSQ 6) → [REDACTADO ejemplo litellm sufijo XXX]. Opcional, porque son públicas.
- Líneas afectadas: 5 de 18 356. No se propone borrar el archivo.
- Verificación posterior propuesta: repetir el escaneo (0 coincidencias), mismo número de líneas y JSON válido en todas.

Estado del dry-run: aprobado por Nexo; resultado abajo.
## Resultado de la limpieza (16-dic-2026, 01:28 Lima, aprobada por Nexo)

- Respaldo previo fuera del repo: C:/Users/jerem/.cline-respaldos/sec_hooks/hooks.jsonl.20261216_0128.bak, 102 725 162 bytes, SHA-256 73a65f0c211be89d… igual al original.
- Redacción en el sitio con reemplazo atómico (temporal en la misma carpeta, comprobando tamaño y fecha de modificación antes de reemplazar). No hubo escrituras concurrentes: el archivo no creció.
- Redactado:
  - línea 165: 2 llaves OpenRouter (sufijo 152) y 2 tokens de Telegram (sufijo AU0).
  - líneas 3 324, 3 330, 3 393 y 3 398: 28 claves de ejemplo de LiteLLM (acA 12, mFQ 10, kSQ 6).
- Incidencia corregida: la primera pasada usó un patrón de token de Telegram de 35 caracteres y el secreto real tiene 36, así que quedó 1 carácter del token tras la marca. Se corrigió en una segunda pasada atómica (2 restos eliminados) y la marca quedó con el sufijo AU0.
- Verificación: 18 357 segmentos por salto de línea antes y después (18 356 líneas de contenido), 0 JSON inválidos, 0 llaves sk-or-v1 reales, 0 tokens de Telegram, 0 claves sk- de 25 caracteres, 0 restos tras las marcas, y ninguno de los 5 valores distintos del respaldo sigue en el archivo. Solo cambiaron las líneas 165, 3 324, 3 330, 3 393 y 3 398, y solo en los fragmentos redactados.
- Quedan 40 coincidencias de un marcador falso de pruebas con forma sk-or de 28 caracteres terminado en 000 (variables FALSA/falsa en tests); no son secretos.
- Tamaño final: 102 725 404 bytes.

Estado: limpieza aplicada y verificada.
