---
tipo: bitacora
estado: historico
fecha: 2026-12-13
tema: Encargo 16 (S2.12): etapa 1 a DeepSeek
resumen: La etapa 1 del radar pasa de Bionic a DeepSeek V4.1 Flash (OpenRouter), con tope compartido.
---

# Bitácora — Encargo 16 (S2.12): etapa 1 del radar sale de Bionic y pasa a DeepSeek V4.1 Flash (OpenRouter), tope compartido y salida con error

- **Fecha:** 13-dic-2026
- **Rama:** `semana2`
- **Modo:** camino normal (delegación de un salto), ejecutado como `programador` despachado por
  `src.core.delegacion`. **Sin push** (lo hace la sesión raíz con `scripts\push_semana2.ps1`).
- **HEAD de partida:** `d0fdf19`
- **Tarea:** `16_S2.12_radar_etapa1_deepseek.md` (fuera del repo).

## Tarea

1. **A.** `config_radar.json`: tope a nivel raíz (`tope_usd_por_corrida: 0.05`, compartido por las etapas 1 y 2) y bloque
   `curador` (`max_tokens: 300`, `items_por_corrida: 8`).
2. **B.** Etapa 1: fuera `llamar_bionic_seguro` y el modelo fijo `qwen2.5-coder-7b-instruct`; `evaluar_item(...)` por
   `cliente_openrouter.chat`, parseo tolerante, `main()` con resumen, tope y errores claros; `run_curator()` publica el gasto.
3. **C.** Etapa 2: `run_analyst(data)` pasa `gasto_usd` a `process_radar(gasto_inicial)`, que lee el tope de la raíz.
4. **D.** `ejecutar_radar.py`: la falla de la etapa 1 se detecta en `main()` (el bus es fail-soft) y sale con código 1.
5. **E.** Pruebas nuevas y adaptadas (sin red, todo con `monkeypatch`).
6. **F.** Esta bitácora y la línea de la 16 en `INDICE.md`.

## Archivos tocados (los 9 de la lista del encargo)

| Archivo | Qué cambió |
|---|---|
| `src/systems/radar/config_radar.json` | tope a la raíz + comentario de tope compartido; bloque `curador` |
| `src/systems/radar/etapa1_curador_bionic.py` | backend OpenRouter: `INSTRUCCIONES_CURADOR`, `construir_mensajes`, `parsear_veredicto`, `evaluar_item`, `_registrar_finops`, `_leer_feed`, `main()` con resumen/tope/errores, `run_curator()` con `gasto_usd` |
| `src/systems/radar/etapa2_analista_openrouter.py` | `run_analyst(data)` → `process_radar(gasto_inicial)`; tope desde la raíz |
| `src/systems/radar/ejecutar_radar.py` | envoltorio que registra la excepción del curador, `main() -> int`, `sys.exit(main())`, sin suscripciones duplicadas |
| `src/systems/radar/test_etapa1_curador.py` | **nuevo**: 7 pruebas (tope/finops, no relevantes, feeds caídos + salida con error, evaluaciones ilegibles, parseo tolerante, falta de clave, gasto compartido) |
| `src/systems/radar/test_etapa3_radar.py` | solo las 2 pruebas citadas, adaptadas a `evaluar_item` / `cliente_openrouter.chat` |
| `src/core/test_guardrails_ecosistema.py` | solo `test_auditoria_estatica_radar`: +3 aserciones (sin `qwen2.5-coder-7b-instruct`, sin `llamar_bionic_seguro`, con `cliente_openrouter`) |
| `docs/bitacora_cline/INDICE.md` | línea de la bitácora 16 |
| `docs/bitacora_cline/16_radar_etapa1_deepseek.md` | esta bitácora (nueva) |

No se tocó `test_etapa2_analista.py`: la prueba de gasto compartido se puso en el archivo nuevo y las existentes siguen
pasando con el tope movido a la raíz (`process_radar()` conserva su valor por defecto `0.0`).

## Pruebas

| Momento | Comando | Resultado |
|---|---|---|
| Línea base (HEAD `d0fdf19`) | `& .venv\Scripts\python.exe -m pytest -q` | **312 passed**, 17 warnings (25,27 s) |
| Línea base | `& .venv\Scripts\python.exe -m ruff check .` | `All checks passed!` |
| Durante el trabajo (4 archivos de prueba del radar) | `pytest -q src/systems/radar/test_etapa1_curador.py …` | 33 passed |
| Después | `& .venv\Scripts\python.exe -m pytest -q` | **319 passed**, 17 warnings (20,94 s) |
| Después | `& .venv\Scripts\python.exe -m ruff check .` | `All checks passed!` |

**Ronda de corrección (1 de 2):** la suite completa falló una vez en `src/core/test_reglas_duras.py::test_no_hay_secretos_en_archivos_rastreados`
por dos literales de clave falsa pasados como argumento `api_key=` en `test_etapa3_radar.py`: el detector de secretos (patrón
`(api[_-]?key|…)[\s:=]+['"]…`) los marcaba como posible clave. Se corrigió moviendo el valor a la constante `CLAVE_FALSA`
(igual que en el archivo nuevo), sin cambiar lo que las pruebas afirman. Segunda corrida: verde.

## Revisión con agy

**revisión agy: omitida por indicación del encargo (cuota).** La sección «Si eres el programador» del encargo 16 ordena
expresamente no ejecutar `agy` ni `scripts\revisar_con_agy.ps1`. No se falsifica ninguna revisión.

| Hallazgo | Gravedad agy | Veredicto | Motivo | Acción |
|---|---|---|---|---|
| — | — | — | Sin revisión de agy (omitida por indicación del encargo) | — |

## Chequeos de aceptación

- `git grep -n "qwen2.5-coder-7b-instruct\|llamar_bionic_seguro" -- src/systems/radar` → **sin coincidencias** (la
  única mención al modelo es la aserción de `test_auditoria_estatica_radar` en `src/core/`, fuera de esa ruta).
- `src/core/config_roles_modelos.json` y `src/core/ssot_gobernanza.json` sin cambios; `candado_ssot --check` → `"ok": true`.
- `audit_secrets` sin `POSIBLE SECRETO`.
- Ninguna prueba usa red: `requests.post` no se ejecuta (se monkeypatchea `cliente_openrouter.chat` o el propio `chat`);
  feeds y skill fijos; DB en `tmp_path`. No se corrió el radar real (`ejecutar_radar.main()` solo con bus nuevo y feeds vacíos).
- `git diff --cached --name-only` = solo los archivos de la lista del encargo.

## Dependencias nuevas

Ninguna. No se tocó `requirements*.txt`.

## Costo estimado

Corrida acotada (9 archivos, 1 ronda de corrección). Muy por debajo del tope de US$ 0.05 del encargo.

## Pendientes para Jeremy / Nexo

- **Push:** lo hace la sesión raíz con `scripts\push_semana2.ps1` (esta corrida es agente hoja y no hace push).
- **Corrida real del radar:** la hace **Nexo** después de este commit (aquí está prohibido ejecutar `ejecutar_radar` fuera de pytest).
- **Nombre del archivo:** `etapa1_curador_bionic.py` ya no refleja el backend (DeepSeek V4.1 Flash vía OpenRouter). Renombrarlo
  es un pendiente cosmético que toca varias referencias; el encargo prohíbe hacerlo ahora.
- **Textos que siguen hablando de Bionic en general** (no tocar aquí): `.cline/skills/bionic-local/SKILL.md` y
  `shared/ontologia_ecosistema.md` (§3 «Bionic Local» y §4 «Toda llamada a Bionic pasa por `llamar_bionic_seguro`»).
  Este último ya no describe al radar; conviene revisarlo en un encargo de documentación.
- **Merge `semana2` → `main`:** es de Jeremy; ninguna corrida automática lo hace.
- **`_comentario` de `config_radar.json`**: sigue diciendo que los precios son «del preset ejecutor-cohere-fp8». El encargo
  pide no cambiarlos, pero el nombre del preset puede quedar desalineado si cambia el modelo del rol.

