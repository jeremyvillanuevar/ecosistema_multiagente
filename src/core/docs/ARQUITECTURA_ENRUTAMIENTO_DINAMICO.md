---
tipo: referencia
estado: vigente
fecha: 2026-12-12
tema: Enrutamiento dinamico intencion -> rol
resumen: Enrutamiento por significado contra la descripcion y ejemplos de cada rol del SSOT (fail-closed).
---

# Enrutamiento dinámico intención → rol

## 1. Diagnóstico (evidencia)
| # | Hallazgo | Causa raíz |
| :-- | :-- | :-- |
| 1 | `.clinerules` y `despachador/SKILL.md` solo despachaban genealogía (JSON `triggers` hardcodeado) | El conocimiento "qué rol atiende qué" vivía en **prosa de gobernanza**, duplicado y solo para 1 de 8 roles |
| 2 | `investigador-ia` registrado en el SSOT pero sin ruta hacia él | No existía ninguna invariante "todo rol registrado es alcanzable" |
| 3 | El orquestador respondió consultas de investigación por sí mismo | Sin regla aplicable ⇒ el modelo hace lo "servicial" (default abierto, no fail-closed) |
| 4 | Añadir otro trigger = más de lo mismo | Antipatrón **palabra = agente**: no escala, falla ante sinónimos y menciones de meta ("revisa el rol genealogía") |

## 2. Opciones evaluadas
| Opción | Encaje SSOT | Fail-closed | Costo/latencia | Dependencias | Veredicto |
| :-- | :-- | :-- | :-- | :-- | :-- |
| A. Tabla de intenciones en config | Alto | Sí | 0 | 0 | Sigue siendo mapeo manual palabra/frase→rol por rol. Incumple el requisito. |
| B. **Semántico sobre descripción + ejemplos del SSOT (TF-IDF local)** | **Máximo** (los datos YA viven en `roles.*.descripcion`) | **Sí** (umbral + margen + fallback) | ~ms, local, determinista | **0** (stdlib) | **RECOMENDADA** |
| C. Embeddings/RAG (Chroma, `sqlite-vec` ya instalado) | Medio (segunda fuente: índice) | Sí | Requiere modelo de embeddings (descarga/servicio); índice a invalidar | Nueva | Mejora futura: mismo contrato, reemplaza `IndiceSemantico`. Hoy sobredimensionado para 9 roles. |
| D. Clasificador acotado (LLM Bionic) | Alto | Solo si se acota | 1 llamada LLM por consulta; no determinista; Bionic 7B | Bionic encendido | Útil **solo como etapa 2** (desempate dentro del top-k), nunca como único router. |

**Decisión: B + D opcional como etapa 2 acotada** (`--llm`), con C como evolución sin cambio de contrato.
Razón: B no introduce una segunda fuente de verdad ni dependencias, es auditable (se ve el
ranking), reproducible en CI y respeta SSOT + paridad + fail-closed + vía forzada.

## 3. Diseño y contratos
```mermaid
flowchart TD
    Q([Consulta de usuario]) --> A["python -m src.core.delegacion --auto --task ... --detach"]
    A --> E["enrutador.enrutar(consulta)"]
    E --> I["IndiceSemantico: TF-IDF sobre descripcion + ejemplos (SSOT)"]
    I --> D{"confianza >= umbral<br/>y margen >= ratio?"}
    D -->|si| R["rol por significado"]
    D -->|no| C{"clasificador (--llm)<br/>elige dentro del top-k?"}
    C -->|si| R
    C -->|no| F["fallback: arquitecto-ecosistema (fail-closed)"]
    R --> L["lanzar_agente_rol(rol): modelo forzado + cortacircuito + idempotencia"]
    F --> L
```
* **SSOT** `config_roles_modelos.json`: por rol `descripcion` (ya existía), `ejemplos[]` (frases de
  intención) y `enrutable` (false solo `despachador`); bloque `_enrutamiento`
  (`umbral_confianza`, `ratio_margen`, `rol_fallback`, `top_k`).
* **`src/core/enrutador.py`**: `enrutar(consulta, registro?, clasificador?) -> Decision(rol, metodo,
  confianza, motivo, ranking)`. Puntaje por rol = máx. coseno TF-IDF contra sus frases.
  Normaliza acentos, quita stopwords del español y trunca a raíz (flexiones).
* **`delegacion.py --auto`**: mutuamente excluyente con `--agent`; añade `enrutamiento` al JSON de salida.
  El despacho sigue por `lanzar_agente_rol` ⇒ modelo del rol, cortacircuito (hoja terminal), ledger.
* **Gobernanza**: `.clinerules` y `despachador/SKILL.md` ya no listan palabras; ordenan `--auto`.
  Los hijos siguen siendo terminales (el guardrail inyectado ignora `.clinerules`).
* **Cómo extender**: añadir una frase a `ejemplos` del rol en el SSOT. Cero código, cero reglas.

## 4. Candado de regresión (`src/core/test_enrutador.py`)
1. Todo rol registrado es alcanzable (`enrutable` con ejemplos) o excluido explícitamente (solo `despachador`).
2. `investigador-ia` y `rol_fallback` enrutables.
3. Golden set (16 consultas con vocabulario distinto a los ejemplos, incl. las 2 del requisito
   y la meta-consulta "revisa el rol genealogía" ⇒ arquitecto).
4. Leave-one-out (piso 45 %; hoy ~51 %, corpus pequeño: **piso de regresión, no métrica de calidad**).
5. Fail-closed: ruido/vacío ⇒ fallback; clasificador fuera del top-k o que lanza ⇒ fallback;
   fallback inválido ⇒ `EnrutamientoError`; `despachador` nunca es destino.
6. Anti-antipatrón: `"triggers"` prohibido en `despachador/SKILL.md`; `--auto` obligatorio en gobernanza.
7. Cableado `delegacion --auto` y exclusión mutua `--agent`/`--auto`.
El parity test existente (`test_paridad_roles_modelos.py`) sigue vigente; `REGISTRO_ROLES.md` se regenera con
`python -m src.core.gen_registro_roles` (la descripción no cambió ⇒ sin diff).

## 5. Limitaciones conocidas y riesgos
* TF-IDF es léxico (con raíces): no entiende sinónimos ausentes de los ejemplos. Mitigación: ejemplos en el SSOT,
  fallback a `arquitecto-ecosistema` (rol max, que puede reencaminar) y la etapa 2. Evolución: opción C.
* Consultas ambiguas pueden ir a `arquitecto-ecosistema` por fallback; es deliberado (mejor despachar que responder).
* Los umbrales (0.12 / 1.15) se calibraron con el golden set; recalibrar al crecer el corpus.
* El orquestador (LLM) debe seguir ejecutando `--auto`: eso lo impone la regla textual; el test solo
  garantiza que la regla exista. No hay hook ejecutable que impida responder directamente.
