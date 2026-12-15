---
name: bionic-local
description: Configuración real del modelo local Bionic en este repo (URL, guardrail, salud, límites) y sus errores ya ocurridos. Úsalo antes de tocar cualquier llamada al modelo local o su guardrail.
---

# bionic-local

Sin documentación oficial externa consultada: todo lo de este skill se cita con rutas del repo.

## En este proyecto
- Servidor local, modelo Qwen 7B: `http://localhost:1235/v1` (repo: shared/ontologia_ecosistema.md; src/core/guardrails_llm.py, `BIONIC_BASE_URL`).
- El puerto real del repo es 1235, no 1234: usa el del repo (bitácora 11).
- Toda llamada a un LLM del Ecosistema (OpenRouter, DeepSeek o Bionic) debe pasar por `llamar_llm_seguro` (repo: src/core/guardrails_llm.py; shared/ontologia_ecosistema.md); la única excepción conocida es `ejecutor_bionic.py` (ver abajo). El nombre viejo, `llamar_bionic_seguro`, sigue existiendo como **alias deprecado** de la misma función.
- Lista cerrada de modelos en `src/core/config_guardrails_llm.json` (`qwen2.5-coder-7b-instruct` → bionic); un modelo fuera de la lista lanza `ValueError` (repo: src/core/guardrails_llm.py).
- `timeout_minimo` de 5 s; por defecto 60 s (repo: src/core/guardrails_llm.py).
- Salud: `qa_verificador.py --bionic-health` consulta `/v1/models` con timeout de 3 s (repo: src/core/qa_verificador.py).
- Uso: prompts cortos y libre de costo; solo el curador del radar (etapa 1) y el enrutador lo usan por el guardrail (repo: shared/ontologia_ecosistema.md; src/core/docs/EVALUACION_SISTEMA_Y_MULTIPLEXER.md, H5).
- `ejecutor_bionic.py` usa el SDK `openai` directo, sin pasar por el guardrail; su backend por defecto es DeepSeek y Bionic es opcional con `EJECUTOR_BACKEND=bionic` (repo: src/core/ejecutor_bionic.py).

## Errores que ya ocurrieron
- «Timeout CPU» y «Bug de Modelo en Bionic» ya ocurrieron en este repo (repo: shared/ESTADO_PROYECTO.md).
- En pruebas nunca se llama al Bionic real: se simula (bitácoras 08 y 10).
- Llegó el dato de segunda mano «puerto 1234», pero el repo dice 1235: copiar el puerto de memoria rompe la llamada (bitácora 11).
- Saltarse el guardrail con una llamada directa esquiva la lista cerrada de modelos y los timeouts mínimos (repo: src/core/guardrails_llm.py).
