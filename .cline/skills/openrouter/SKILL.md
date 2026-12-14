---
name: openrouter
description: Hechos verificados y errores reales de OpenRouter (presets, ruteo de proveedores, errores 402/429/502/503, uso y costo). Úsalo antes de tocar código o configuración que llame a OpenRouter, presets, costos o errores 402/429.
---

# openrouter

## Según la documentación oficial
- Un preset se usa como modelo: `"model": "@preset/<slug>"`; también en el campo `preset`, o combinado `"modelo@preset/<slug>"` (fuente: https://openrouter.ai/docs/guides/features/presets).
- Los presets guardan ruteo de proveedores, selección de modelo, prompts de sistema y otros parámetros, y se crean y administran en la aplicación web de OpenRouter (fuente: https://openrouter.ai/docs/guides/features/presets).
- En el objeto `provider`: `only` = lista de proveedores permitidos; `order` = orden de intento; `allow_fallbacks` vale `true` por defecto, y con `false` la petición falla si fallan los proveedores indicados (fuente: https://openrouter.ai/docs/guides/routing/provider-selection).
- Errores: 402 créditos insuficientes (cuenta o clave); 408 tiempo agotado; 429 límite de tasa; 502 modelo caído o respuesta inválida; 503 ningún proveedor cumple el ruteo pedido (fuente: https://openrouter.ai/docs/api-reference/errors).
- Existe el endpoint `POST /api/v1/chat/completions` (fuente: https://openrouter.ai/docs/api-reference/errors).
- OpenRouter devuelve con cada respuesta el uso (tokens y costo en créditos) sin parámetros adicionales (fuente: https://openrouter.ai/docs/guides/guides/usage-accounting).
- Límite de crédito (error 402) y límite de tasa (error 429) son distintos; crear más cuentas o claves no cambia el límite de tasa (fuente: https://openrouter.ai/docs/api-reference/limits).
- La clave va en la cabecera `Authorization: Bearer <OPENROUTER_API_KEY>` (fuente: https://openrouter.ai/docs/quickstart).

## En este proyecto
- La clave solo vive en `.env` como `OPENROUTER_API_KEY`; nunca se imprime ni se pasa con `-k` (preámbulo, punto 6).
- El preset que fija el proveedor del ejecutor es `ejecutor-cohere-fp8` (decisión del proyecto).
- Topes de gasto: la clave del radar, US$ 0.50 al mes; `proponer`, US$ 0.05 por corrida (repo: src/systems/radar/etapa4_compilador.py; 00_LEEME).
- Los modelos invocables están en la lista cerrada `src/core/config_guardrails_llm.json`: un modelo fuera de ella se bloquea (repo: src/core/config_guardrails_llm.json).
- `etapa2` usa `requests.post` directo, sin el guardrail (repo: src/core/docs/EVALUACION_SISTEMA_Y_MULTIPLEXER.md, H5).
- Las pruebas simulan el modelo y bloquean la red: nunca llaman a OpenRouter (bitácoras 08 y 10).

## Errores que ya ocurrieron
- Confundir 402 (créditos) con 429 (tasa) lleva a crear claves nuevas que no arreglan nada (fuente: https://openrouter.ai/docs/api-reference/limits).
- Un modelo fuera de la lista cerrada se bloquea aunque la clave sea válida (repo: src/core/config_guardrails_llm.json).
- Una prueba que llama al servicio real cuesta dinero y falla sin red: se simula (bitácoras 08 y 10).
