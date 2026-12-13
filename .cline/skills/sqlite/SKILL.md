---
name: sqlite
description: Hechos verificados de sqlite3 (transacciones, bloqueos, hilos, WAL) y errores reales en este repo. Úsalo antes de tocar código que abra bases SQLite.
---

# sqlite

## Según la documentación oficial
- Usar la conexión como administrador de contexto (`with con:`) hace commit al salir sin error o rollback si hubo excepción, pero no cierra la conexión; si se necesita cerrar, usar `contextlib.closing()` (fuente: https://docs.python.org/3/library/sqlite3.html).
- Desde Python 3.13 se emite un `ResourceWarning` si no se llama a `close()` antes de que el objeto `Connection` se elimine (fuente: https://docs.python.org/3/library/sqlite3.html).
- `sqlite3.connect(..., timeout=5.0)`: segundos que espera antes de lanzar `OperationalError` cuando una tabla está bloqueada por otra conexión; por defecto 5 s (fuente: https://docs.python.org/3/library/sqlite3.html).
- `check_same_thread=True` (por defecto) lanza `ProgrammingError` si otro hilo usa la conexión; con `False` las escrituras pueden requerir serialización por parte del usuario para evitar corrupción (fuente: https://docs.python.org/3/library/sqlite3.html).
- `PRAGMA journal_mode=WAL;` activa el modo WAL: los lectores no bloquean a los escritores y viceversa; devuelve el modo resultante y, si no pudo convertirse, devuelve el anterior (fuente: https://sqlite.org/wal.html).

## En este proyecto
- El esquema se define solo en `src/core/init_db.py` (repo: shared/ontologia_ecosistema.md).
- `*.db` está en `.clineignore` y no se versiona (repo: .clineignore).
- Las pruebas usan una base temporal (repo: src/systems/radar/test_etapa2_analista.py).
- No abras ni modifiques bases reales: trabaja solo con bases temporales (repo: .cline/rules/flujo_autonomo.md).

## Errores que ya ocurrieron
- El patrón `with sqlite3.connect(...) as conn:` aparece en `src/core/init_db.py`, `src/systems/radar/etapa1_curador_bionic.py` y `src/systems/radar/notificador_telegram.py`: por el primer hecho de arriba no cierra la conexión (repo: src/core/init_db.py).
- Desde Python 3.13 ese patrón puede emitir `ResourceWarning`; sugerencia pendiente: envolver con `contextlib.closing()` (bitácora 11).
- Escribir el esquema en otro sitio que no sea `src/core/init_db.py` deja dos fuentes de verdad para las mismas tablas (repo: shared/ontologia_ecosistema.md).
