---
name: python-pytest-ruff
description: Hechos verificados y errores reales de pytest, ruff y JSON en este repo. Úsalo antes de correr o escribir pruebas, ejecutar ruff, o decodificar JSON de respuestas del modelo.
---

# python-pytest-ruff

## Según la documentación oficial
- `python -m pytest` es casi igual a `pytest`, pero además agrega el directorio actual a `sys.path` (fuente: https://docs.pytest.org/en/stable/how-to/usage.html).
- `pytest -k '<expresión>'` ejecuta solo las pruebas cuyas palabras clave (nombre, archivo, clase) coinciden y no distingue mayúsculas (fuente: https://docs.pytest.org/en/stable/how-to/usage.html).
- Códigos de salida de pytest: 0 todo pasó; 1 hubo fallos; 4 error de uso de la línea de comandos; 5 no se recolectó ninguna prueba (fuente: https://docs.pytest.org/en/stable/reference/exit-codes.html).
- `ruff check` revisa el directorio actual; `ruff check --fix` además corrige lo corregible (fuente: https://docs.astral.sh/ruff/linter/).
- Códigos de `ruff check`: 0 sin violaciones (o todas corregidas); 1 se encontraron violaciones; 2 terminó de forma anormal (configuración u opciones inválidas, o error interno) (fuente: https://docs.astral.sh/ruff/linter/).
- `PYTHONUTF8=1` activa el modo UTF-8 de Python; otro valor no vacío distinto de 0 y 1 provoca un error al iniciar el intérprete (fuente: https://docs.python.org/3/using/cmdline.html).
- Un entorno virtual crea un subdirectorio `Scripts` en Windows con una copia del ejecutable de Python (fuente: https://docs.python.org/3/library/venv.html).
- `JSONDecoder.raw_decode(s)` decodifica un documento JSON que empieza en `s` y devuelve (objeto, índice donde terminó): sirve para texto con datos extra al final (fuente: https://docs.python.org/3/library/json.html).
- La documentación lista solo `raw_decode(s)`: pasarle un segundo argumento (como hace la etapa 4 del radar) no está documentado y debe quedar cubierto por una prueba (fuente: https://docs.python.org/3/library/json.html).

## En este proyecto
- `pytest.ini` fija `testpaths = src` y `pythonpath = . src` (repo: pytest.ini): convención única, las pruebas viven en `src/**/test_*.py` junto al código, sin raíz de pruebas separada.
- Siempre `& .venv\Scripts\python.exe -m pytest -q`; nunca `python` ni `pytest` a secas (preámbulo, punto 11).
- Línea base: pytest todo en verde (310 passed al 13-dic, tras el resello `eb3de90`); el sello ya no falla. Si `test_candado_ssot` falla, no lo arregles ni selles: repórtalo.
- El `UnicodeEncodeError` de cp1252 se resolvió con UTF-8 en E/S (repo: shared/ESTADO_PROYECTO.md, src/core/consola.py).
- Los 3 archivos sin rastrear del radar no son tuyos: no los toques ni los agregues (preámbulo, punto 5).

## Errores que ya ocurrieron
- Un `[]` dentro de un JSON truncado, de una cadena o de un checklist `- [ ]` no significa «sin cambios»: darlo por respuesta vacía marcó como leído un reporte ilegible que nunca se reintentó (bitácora 10).
- Contar un reporte como «leído» antes de validarlo dejó el resumen incoherente con el estado guardado (bitácora 10).
- Llamar a `raw_decode` con dos argumentos funciona hoy, pero no está documentado: sin prueba de respaldo, un cambio de versión puede romperlo (bitácora 10, etapa 4 del radar).
