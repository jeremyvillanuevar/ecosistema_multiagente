---
tipo: referencia
estado: vigente
fecha: 2026-12-15
tema: Llaves de OpenRouter por proposito (diario vs pruebas-juez)
resumen: Como elige el ecosistema la llave de OpenRouter de cada proceso (diario o pruebas-juez), que hace con el comando y el entorno, el fail-closed y como lanzar evals, juez y pruebas.
---

# Runbook: llaves de OpenRouter por proposito (S2.31 / NAYF-15)

## 1. Que resuelve

Hasta S2.30 todo el ecosistema usaba UNA sola llave de OpenRouter (la guardada en el perfil por
defecto de Cline, `eco-uso-manual`). El banco de evaluacion y el juez gastaban de esa misma
llave. Desde S2.31 hay **dos propositos** y cada proceso declara el suyo:

| Proposito | Llave | Perfil de Cline | Usos |
| :--- | :--- | :--- | :--- |
| `diario` | `eco-uso-manual` (guardada en el perfil por defecto) | `~/.cline` (sin `--config`) | despachos del orquestador, radar, buzon de ordenes, trabajo manual |
| `pruebas-juez` | `eco-pruebas-juez` (US$ 1/mes) | `%USERPROFILE%\.cline-perfiles\pruebas-juez` | evals, juez, pruebas de modelos en clones desechables |

El mapa `uso -> proposito` vive en `src/core/config_llaves.json` (junto a las rutas RELATIVAS a
`%USERPROFILE%`). No hay rutas absolutas con nombre de usuario ni valores de llave en el repo.

## 2. Como se elige el proposito (orden)

1. `--proposito <nombre>` en la linea de comandos (`src.core.delegacion`, `src.core.sesion_raiz`).
2. La variable heredable `ECOSISTEMA_PROPOSITO_LLAVE` (asi un despacho lanzado dentro de una
   corrida de evals en un clon usa el mismo proposito sin repetirlo).
3. `proposito_por_defecto` de `config_llaves.json` = `diario`.

Un nombre desconocido es **error** (fail-closed): nunca se cae en silencio al proposito diario.

## 3. Que hace el despacho con cada proposito

Mecanismo verificado en cline-cli 3.0.76 (humo de Nexo, 15-dic-2026 22:34): la prioridad de la
llave es `-k` > llave guardada en `providers.json` > variable `OPENROUTER_API_KEY`. Por eso la
variable sola no basta con el perfil por defecto y hay que apuntar a un perfil por proposito.

| | `diario` | `pruebas-juez` |
| :--- | :--- | :--- |
| Linea de comandos | **identica a S2.30** | `--config <perfil>` justo despues del ejecutable |
| `OPENROUTER_API_KEY` del hijo | la que ya hubiera | la del archivo `.cline-keys\pruebas-juez.env` |
| `CLINE_DATA_DIR` | sin cambios | `<perfil>\data` |
| `CLINE_PROVIDER_SETTINGS_PATH`, `CLINE_DIR` | sin cambios | se **quitan** del entorno del hijo |
| `ECOSISTEMA_PROPOSITO_LLAVE` | se quita si venia heredada | se marca para los nietos |

El entorno del proceso padre nunca se modifica (se prepara una copia) y la llave **nunca** aparece
en la linea de comandos, el ledger, los metadatos, los mensajes de error ni los logs. El vigilante
de presupuesto recibe el entorno **sin** la credencial.

## 4. Fail-closed (que NO se hace)

Con el proposito `pruebas-juez`, el despacho **no se lanza** y termina con error claro (rc 6 en
las CLI, `LlavePropositoError` en la API) si:

- falta el archivo `%USERPROFILE%\.cline-keys\pruebas-juez.env`,
- el archivo esta vacio o no define `OPENROUTER_API_KEY` con valor,
- el proposito pedido no existe en `config_llaves.json`.

El mensaje nombra **el proposito y la ruta**, nunca el valor. Nunca se cae a la llave por defecto.
`--dry-run` muestra el comando (con su `--config`) sin leer la llave: no lanza nada.

## 5. Uso diario

Nada cambia: `python -m src.core.delegacion --auto --task "..." --detach --espera 25` sigue usando
la llave del perfil por defecto. Solo se agrega `--proposito` cuando se quiere otra cosa.

## 6. Evals y juez (ya cableado)

- `python -m src.systems.evals.ejecutar_evals --tareas N` despacha cada caso con
  `--proposito pruebas-juez` y `ECOSISTEMA_PROPOSITO_LLAVE=pruebas-juez` en el entorno del hijo
  (`env_limpio(proposito=...)`), de modo que el despacho y el `cline-cli` nieto usan la llave de
  pruebas.
- El juez (`src/systems/evals/juez.py::obtener_api_key`) lee **solo** el archivo
  `.cline-keys\pruebas-juez.env`: no usa `OPENROUTER_API_KEY` del entorno ni el `.env` del repo.
  Si falta, el caso queda `error_juez` (como ante cualquier fallo del juez) sin gastar la otra llave.
- `--solo-ruteo` es determinista y gratis: no resuelve proposito ni lee llaves.

## 7. Pruebas de modelos en clones desechables

No hay script propio en el repo (las pruebas de modelos se hicieron a mano). Procedimiento con el
proposito de pruebas:

```powershell
# 1) clon desechable sin remoto (el mismo aislamiento del banco)
& .venv\Scripts\python.exe -c "from src.systems.evals.clon import preparar_clon; preparar_clon(r'C:\Proyectos\evals_clones\prueba_modelos')"
# 2) dentro del clon, despachar el rol con el proposito de pruebas
& .venv\Scripts\python.exe -m src.core.delegacion --agent programador --task "<prueba>" --proposito pruebas-juez --detach --espera 25
# 3) borrar el clon (primero la junction .venv, nunca rd /s sobre ella)
& .venv\Scripts\python.exe -c "from src.systems.evals.clon import borrar_clon; borrar_clon(r'C:\Proyectos\evals_clones\prueba_modelos')"
```

## 8. FinOps: el gasto se cuenta completo

La alerta mensual **no filtra por llave** y no hay que cambiarla:

- `finops_log` no tiene columna de llave; `notificador_telegram.verificar_finops()` y
  `etapa2_analista_openrouter` suman el mes completo de la tabla (saldo compartido de la cuenta).
- El cierre de cada despacho espeja su costo real en `finops_log` (`sistema='agentes'`,
  `src/core/finops_agentes.py`) venga de la llave que venga.
- `python -m src.core.presupuesto reporte` suma el ledger de agentes + `finops_log`, tambien sin
  filtrar por llave.

Conclusion: las dos llaves se suman en el mismo total mensual (es el mismo saldo de la cuenta de
OpenRouter), asi que la alerta de FinOps sigue siendo correcta sin cambios.

## 9. Prohibiciones (seguridad)

- Prohibido leer, imprimir o copiar al repo `.env`, `%USERPROFILE%\.cline-keys\*` y
  `providers.json`.
- No usar `-k` (guarda la llave en el perfil) ni `--data-dir` (activa el sandbox de cline-cli).
- Las pruebas usan archivos falsos en `tmp_path` y `%USERPROFILE%` monkeypatcheado: ninguna prueba
  lee una llave real, lanza `cline-cli` ni toca `~/.cline`.

## 10. Verificacion rapida

```powershell
& .venv\Scripts\python.exe -m pytest src/core/test_llaves_proposito.py -q
& .venv\Scripts\python.exe -m src.core.delegacion --agent programador --task "x" --dry-run   # sin --config
& .venv\Scripts\python.exe -m src.core.delegacion --agent programador --task "x" --proposito pruebas-juez --dry-run  # con --config
```
