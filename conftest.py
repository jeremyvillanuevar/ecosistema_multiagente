"""Guardia de la base REAL del ecosistema (encargo 26).

Motivacion: `src/systems/genealogia/grafo_genealogia.py` tenia un mock que llamaba a
`registrar_costo(...)` y `registrar_costo` insertaba en la base REAL
`shared/db/ecosistema.db` (tabla `finops_log`). Cada corrida de `pytest` que reanudaba el
`interrupt` del flujo manuscrito agregaba una fila falsa de US$ 0,05: el reporte FinOps y la
alerta de Telegram quedaron inflados (203 filas `AgenteTranscriptor` = US$ 10,15).

Este `conftest.py` hace que una corrida de pruebas (o el CI) NO pueda escribir en la base real,
sin cambiar el comportamiento del codigo en corridas reales:

1. Redirige por ENTORNO las dos bases que el codigo resuelve por variable
   (`ECOSISTEMA_DB_FINOPS` y `ECOSISTEMA_DB_CHECKPOINTS`) a un directorio temporal de sesion.
   Se hace a nivel de MODULO (no en una fixture) porque las pruebas importan
   `grafo_genealogia` durante la coleccion y la conexion del checkpointer se abre al importar.
2. Intercepta `sqlite3.connect`: cualquier intento de abrir algo bajo `<raiz>/shared/db/`
   lanza `BaseDatosRealTocada` (cubre `Path`, texto y URI `file:///...`).
3. Toma una huella (mtime, tamano y filas de `finops_log`) de la base real al empezar y la
   compara al terminar: si cambio, la sesion falla con un mensaje claro.
4. Redirige por ENTORNO el archivo de despachos (`ECOSISTEMA_ARCHIVO_DESPACHOS`) y el changelog
   (`ECOSISTEMA_ESTADO_PROYECTO`) a un directorio temporal de sesion, y toma su huella: una
   prueba que escriba `docs/archivo_despachos.md` o `shared/ESTADO_PROYECTO.md` REALES falla.

No bloquea el directorio temporal ni ninguna base de `tmp_path`.
"""

from __future__ import annotations

import os
import shutil
import sqlite3
import tempfile
from pathlib import Path

import pytest

# Raiz del repo (este archivo vive en la raiz) y carpeta de la base REAL.
RAIZ = Path(__file__).resolve().parent
DIR_DB_REAL = (RAIZ / "shared" / "db").resolve()

# `sqlite3.connect` original: la huella de la base real lo necesita (y solo en lectura).
_connect_original = sqlite3.connect


class BaseDatosRealTocada(RuntimeError):
    """Una prueba intento abrir (y por tanto escribir) la base REAL del ecosistema.

    El archivo senalado vive en `<raiz>/shared/db/` y es la base de produccion
    (`ecosistema.db`, `genealogia_checkpoints.db`): escribir ahi desde `pytest` contamina
    `finops_log` con costos falsos y ensucia los checkpoints del grafo.

    Que hacer: usar `tmp_path` para el archivo y apuntar el codigo ahi con `monkeypatch`
    (variables `ECOSISTEMA_DB_FINOPS`/`ECOSISTEMA_DB_CHECKPOINTS` o `init_db(ruta)`).
    """


# --- 1. Redireccion por entorno (a nivel de modulo: las pruebas importan el grafo al coleccionar)
_TMP_DB = Path(tempfile.mkdtemp(prefix="ecosistema_pytest_db_"))
# `setdefault`: si el entorno ya define un override explicito, se respeta.
os.environ.setdefault("ECOSISTEMA_DB_FINOPS", str(_TMP_DB / "ecosistema.db"))
os.environ.setdefault("ECOSISTEMA_DB_CHECKPOINTS", str(_TMP_DB / "genealogia_checkpoints.db"))
# La cola del buzon de ordenes (S2.30) tampoco puede tocar la base real: se redirige al mismo
# temporal de sesion. El codigo la resuelve por FUNCION (`ECOSISTEMA_DB_BUZON`), asi que las
# pruebas pueden apuntarla ademas a su propio `tmp_path` con `monkeypatch`.
os.environ.setdefault("ECOSISTEMA_DB_BUZON", str(_TMP_DB / "buzon_ordenes.db"))


# Archivo de despachos y changelog REALES (S2.29b): ninguna prueba debe escribirlos.
DIR_ARCHIVO_REAL = (RAIZ / "docs" / "archivo_despachos.md").resolve()
DIR_CHANGELOG_REAL = (RAIZ / "shared" / "ESTADO_PROYECTO.md").resolve()
_TMP_DOCS = Path(tempfile.mkdtemp(prefix="ecosistema_pytest_docs_"))
os.environ.setdefault("ECOSISTEMA_ARCHIVO_DESPACHOS", str(_TMP_DOCS / "archivo_despachos.md"))
os.environ.setdefault("ECOSISTEMA_ESTADO_PROYECTO", str(_TMP_DOCS / "ESTADO_PROYECTO.md"))

# Log de la aplicacion REAL (`logs/ecosistema.log`), procedencia (`logs/model_provenance.jsonl`)
# y avisos Telegram de MISMATCH (S2.34): ninguna prueba debe escribir en los logs reales
# ni enviar Telegram real.
LOG_REAL = (RAIZ / "logs" / "ecosistema.log").resolve()
LOG_PROCEDENCIA_REAL = (RAIZ / "logs" / "model_provenance.jsonl").resolve()
LOG_AGY_ESTADO_REAL = (RAIZ / "logs" / "agy_estado.json").resolve()
_TMP_LOGS = Path(tempfile.mkdtemp(prefix="ecosistema_pytest_logs_"))
os.environ.setdefault("ECOSISTEMA_LOG_DIR", str(_TMP_LOGS))
os.environ.setdefault("ECOSISTEMA_LOG_FILE", str(_TMP_LOGS / "ecosistema.log"))
os.environ.setdefault("ECOSISTEMA_AGY_ESTADO", str(_TMP_LOGS / "agy_estado.json"))
os.environ.setdefault("ECOSISTEMA_POLITICA_MOTOR", "openrouter")
os.environ["ECOSISTEMA_AVISO_MISMATCH"] = "0"
os.environ.setdefault("ECOSISTEMA_BUZON_SIN_DOTENV", "1")


def _normalizar(database) -> str:
    """Normaliza el destino de `sqlite3.connect` a texto comparable (`Path` y URI incluidos)."""
    return str(database).replace("\\", "/").lower()


def _connect_vigilado(database, *args, **kwargs):
    """Envoltorio de `sqlite3.connect`: prohibe la carpeta de la base REAL y delega el resto."""
    destino = _normalizar(database)
    if "/shared/db/" in destino:
        raise BaseDatosRealTocada(
            f"Una prueba intento abrir la base REAL del ecosistema: {database!r}. "
            "Esa base es la de produccion (finops_log y checkpoints del grafo): escribir ahi "
            "desde pytest mete costos falsos y ensucia el estado real. Usa `tmp_path` para el "
            "archivo y apunta el codigo con `monkeypatch` "
            "(ECOSISTEMA_DB_FINOPS / ECOSISTEMA_DB_CHECKPOINTS) o `init_db(ruta)`."
        )
    return _connect_original(database, *args, **kwargs)


sqlite3.connect = _connect_vigilado


# --- 2. Huella de la base real (antes/despues de la sesion) --------------------------------


def _huella(ruta):
    """(mtime_ns, size, filas de finops_log) de la base real, o None si no existe.

    Lee con el `connect` ORIGINAL y en solo lectura (`mode=ro`): nunca crea ni modifica el
    archivo. Si la base no existe devuelve None y la sesion exigira que siga sin existir.
    """
    ruta = Path(ruta)
    if not ruta.exists():
        return None
    try:
        conexion = _connect_original(f"{ruta.resolve().as_uri()}?mode=ro", uri=True, timeout=5)
    except sqlite3.Error:
        return ("sin_lectura",)
    try:
        try:
            filas = conexion.execute("SELECT count(*) FROM finops_log").fetchone()[0]
        except sqlite3.Error:
            filas = None  # base sin la tabla: el conteo no aplica
    finally:
        conexion.close()
    datos = ruta.stat()
    return (datos.st_mtime_ns, datos.st_size, filas)


@pytest.fixture(scope="session", autouse=True)
def huella_db_real():
    """Falla la sesion si la base REAL cambio durante la corrida.

    Si hay un despacho real corriendo en paralelo, esa escritura es ajena al pytest: el mensaje
    del assert lo dice para no culpar a las pruebas.
    """
    antes = _huella(DIR_DB_REAL / "ecosistema.db")
    yield
    despues = _huella(DIR_DB_REAL / "ecosistema.db")
    if antes is None:
        assert despues is None, (
            "una corrida de pytest CREO la base REAL shared/db/ecosistema.db (no existia antes)"
        )
        return
    assert despues == antes, (
        "una corrida de pytest toco la base REAL shared/db/ecosistema.db: "
        f"huella antes={antes} despues={despues}. "
        "Ninguna prueba debe escribir en la base de produccion; usa tmp_path + monkeypatch. "
        "(Si hay un despacho real corriendo en paralelo, esa escritura es ajena a pytest.)"
    )


@pytest.fixture(scope="session", autouse=True)
def _limpiar_temporal_db():
    """Borra el directorio temporal de bases al terminar la sesion."""
    yield
    shutil.rmtree(_TMP_DB, ignore_errors=True)


# --- 3. Huella del archivo de despachos y del changelog REALES (S2.29b) --------------------


def _huella_doc(ruta):
    """(mtime_ns, size) de un documento real, o None si no existe."""
    ruta = Path(ruta)
    if not ruta.exists():
        return None
    datos = ruta.stat()
    return (datos.st_mtime_ns, datos.st_size)


@pytest.fixture(scope="session", autouse=True)
def huella_archivo_despachos_real():
    """Falla la sesion si una prueba escribio el archivo de despachos o el changelog REALES.

    Las pruebas deben usar `tmp_path` y apuntar el codigo con `ECOSISTEMA_ARCHIVO_DESPACHOS` /
    `ECOSISTEMA_ESTADO_PROYECTO` (que este `conftest.py` ya redirige a un directorio temporal).
    """
    antes = (_huella_doc(DIR_ARCHIVO_REAL), _huella_doc(DIR_CHANGELOG_REAL))
    yield
    despues = (_huella_doc(DIR_ARCHIVO_REAL), _huella_doc(DIR_CHANGELOG_REAL))
    assert despues == antes, (
        "una corrida de pytest toco archivos REALES de documentacion: "
        f"docs/archivo_despachos.md y shared/ESTADO_PROYECTO.md, huella antes={antes} "
        f"despues={despues}. Ninguna prueba debe escribirlos; usa tmp_path y las variables "
        "ECOSISTEMA_ARCHIVO_DESPACHOS / ECOSISTEMA_ESTADO_PROYECTO."
    )


@pytest.fixture(scope="session", autouse=True)
def _limpiar_temporal_docs():
    """Borra el directorio temporal del archivo de despachos al terminar la sesion."""
    yield
    shutil.rmtree(_TMP_DOCS, ignore_errors=True)


@pytest.fixture(scope="session", autouse=True)
def aislar_log_real():
    """Garantiza que `logging_config` apunte al temporal de sesion y no al `ecosistema.log` real."""
    from src.core import logging_config

    assert logging_config.ruta_log().resolve() != LOG_REAL, (
        "logging_config apunta al logs/ecosistema.log REAL dentro de pytest"
    )
    yield


@pytest.fixture(scope="session", autouse=True)
def _limpiar_temporal_logs():
    """Cierra handlers de archivo en `_TMP_LOGS` y borra el directorio temporal al terminar."""
    import logging

    yield
    raiz_tmp = str(_TMP_LOGS.resolve())
    for logger_obj in list(logging.Logger.manager.loggerDict.values()):
        if not isinstance(logger_obj, logging.Logger):
            continue
        for handler in list(logger_obj.handlers):
            base = getattr(handler, "baseFilename", None)
            if base and str(Path(base).resolve()).startswith(raiz_tmp):
                logger_obj.removeHandler(handler)
                handler.close()
    shutil.rmtree(_TMP_LOGS, ignore_errors=True)


@pytest.fixture(scope="session", autouse=True)
def aislar_log_procedencia_real():
    """Redirige `gate_modelos._LOG_PROCEDENCIA` al temporal de sesion y verifica la huella real."""
    from src.core import gate_modelos

    original = gate_modelos._LOG_PROCEDENCIA
    gate_modelos._LOG_PROCEDENCIA = _TMP_LOGS / "model_provenance.jsonl"
    assert gate_modelos._LOG_PROCEDENCIA.resolve() != LOG_PROCEDENCIA_REAL, (
        "gate_modelos._LOG_PROCEDENCIA apunta al logs/model_provenance.jsonl REAL dentro de pytest"
    )
    antes = _huella_doc(LOG_PROCEDENCIA_REAL)
    try:
        yield
    finally:
        gate_modelos._LOG_PROCEDENCIA = original
    despues = _huella_doc(LOG_PROCEDENCIA_REAL)
    assert despues == antes, (
        "una corrida de pytest toco el log REAL de procedencia logs/model_provenance.jsonl: "
        f"huella antes={antes} despues={despues}. "
        "Ninguna prueba debe escribir en el log de procedencia real; usa tmp_path + monkeypatch."
    )


@pytest.fixture(scope="session", autouse=True)
def aislar_agy_estado_real():
    """Garantiza que ninguna prueba cree o modifique `logs/agy_estado.json` real."""
    antes = _huella_doc(LOG_AGY_ESTADO_REAL)
    yield
    despues = _huella_doc(LOG_AGY_ESTADO_REAL)
    assert despues == antes, (
        "una corrida de pytest toco el estado REAL logs/agy_estado.json: "
        f"huella antes={antes} despues={despues}. "
        "Usa tmp_path + monkeypatch (ECOSISTEMA_AGY_ESTADO)."
    )
