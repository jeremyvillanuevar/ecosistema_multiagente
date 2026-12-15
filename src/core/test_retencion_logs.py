"""Pruebas hermeticas de la retencion de logs (H-12): `tmp_path`, sin red y sin procesos.

Cubren las garantias duras del diseno:
    - ledgers `.jsonl` y `logs/evals/` NUNCA se tocan;
    - un despacho en curso (sin `deleg_<tag>.cierre.json`) NUNCA se toca;
    - los grupos cerrados y viejos se purgan completos; los recientes se conservan;
    - los topes por numero de grupos y por MB purgan primero lo mas antiguo;
    - `aplicar` es opt-in, idempotente y se niega a borrar fuera de la allowlist;
    - la CLI es SECA por defecto (solo `--aplicar` borra);
    - el log de la aplicacion rota sin perder lineas (`RotacionSegura`).
"""

import datetime
import json
import logging
import logging.handlers
import os
from pathlib import Path

from src.core import logging_config, retencion_logs
from src.core.retencion_logs import (
    TIPO_CONSERVAR,
    TIPO_PURGAR,
    Accion,
    aplicar,
    planificar,
)

# Epoch fijo: el plan no depende del reloj real (pruebas deterministas). La CLI acepta la
# misma fecha con `--ahora AHORA_ISO`.
AHORA_ISO = "2027-01-15"
AHORA = datetime.datetime(2027, 1, 15, tzinfo=datetime.UTC).timestamp()
DIA = 86400.0
CONFIG = {
    "dias_retencion_deleg": 7,
    "max_grupos_deleg": 25,
    "max_mb_deleg": 10,
    "backups_ecosistema_log": 4,
}


def _archivo(ruta: Path, contenido: str = "x" * 10, edad_dias: float = 0.0) -> Path:
    """Crea el archivo y le fija una antiguedad (dias) respecto de `AHORA`."""
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text(contenido, encoding="utf-8")
    if edad_dias:
        sello = AHORA - edad_dias * DIA
        os.utime(ruta, (sello, sello))
    return ruta


def _grupo_cerrado(base: Path, tag: str, edad_dias: float, tamano: int = 10) -> list[Path]:
    """Grupo `deleg_<tag>.*` completo y CERRADO (con cierre.json)."""
    return [
        _archivo(base / f"deleg_{tag}{sufijo}", "x" * tamano, edad_dias)
        for sufijo in (".out.json", ".err.txt", ".meta.json", ".cierre.json")
    ]


def _grupo_en_curso(base: Path, tag: str, edad_dias: float) -> list[Path]:
    """Grupo de un despacho EN CURSO: sin `cierre.json`."""
    return [
        _archivo(base / f"deleg_{tag}{sufijo}", "x" * 10, edad_dias)
        for sufijo in (".out.json", ".err.txt", ".meta.json")
    ]


def _tipos(plan) -> dict[str, str]:
    """{nombre de archivo -> tipo} del plan (para aserciones legibles)."""
    return {accion.ruta.name: accion.tipo for accion in plan["acciones"]}


def test_plan_no_toca_ledgers_ni_evals(tmp_path):
    ledgers = [
        _archivo(tmp_path / "delegacion_idempotencia.jsonl", '{"clave": "a"}\n', 90),
        _archivo(tmp_path / "model_provenance.jsonl", '{"modelo": "m"}\n', 90),
        _archivo(tmp_path / "deleg_jeremy_retry_ledger.jsonl", '{"intento": 1}\n', 90),
    ]
    evaluaciones = [
        _archivo(tmp_path / "evals" / "resultados_20261214_181850.json", "{}", 90),
        _archivo(tmp_path / "evals" / "deleg_viejo.out.json", "{}", 90),
    ]
    otros = [
        _archivo(tmp_path / "radar_estado.json", "{}", 90),
        _archivo(tmp_path / "test_ecosistema.db", "db", 90),
    ]
    cerrado = _grupo_cerrado(tmp_path, "aaa111bbb222", 30)

    plan = planificar(tmp_path, ahora=AHORA, config=CONFIG)

    tipos = _tipos(plan)
    for ruta in ledgers + otros:
        assert tipos[ruta.name] == TIPO_CONSERVAR, ruta.name
    # evals/ ni siquiera se enumera: ninguna accion apunta dentro de ese directorio.
    assert all("evals" not in accion.ruta.parts for accion in plan["acciones"])
    for ruta in evaluaciones:
        assert ruta.name not in tipos, ruta.name
    # El grupo cerrado y viejo SI es purgable.
    for ruta in cerrado:
        assert tipos[ruta.name] == TIPO_PURGAR, ruta.name
    assert plan["resumen"]["purgables"] == 4
    assert plan["error"] is None


def test_despacho_en_curso_nunca_se_purga(tmp_path):
    en_curso = _grupo_en_curso(tmp_path, "1e330ead7a15", 90)
    _archivo(tmp_path / "deleg_1e330ead7a15.tope.json", "{}", 90)  # marcador sin cierre

    plan = planificar(tmp_path, ahora=AHORA, config=CONFIG)

    assert plan["resumen"]["purgables"] == 0
    assert plan["resumen"]["grupos_sin_cierre"] == 1
    for ruta in en_curso:
        accion = next(a for a in plan["acciones"] if a.ruta.name == ruta.name)
        assert accion.tipo == TIPO_CONSERVAR
        assert "en curso" in accion.motivo


def test_grupo_cerrado_reciente_se_conserva(tmp_path):
    reciente = _grupo_cerrado(tmp_path, "22e79d98a4f0", 1)

    plan = planificar(tmp_path, ahora=AHORA, config=CONFIG)

    assert plan["resumen"]["purgables"] == 0
    for ruta in reciente:
        assert _tipos(plan)[ruta.name] == TIPO_CONSERVAR


def test_tope_de_grupos_purga_primero_lo_mas_antiguo(tmp_path):
    viejo = _grupo_cerrado(tmp_path, "000000000001", 6)
    medio = _grupo_cerrado(tmp_path, "000000000002", 4)
    nuevo = _grupo_cerrado(tmp_path, "000000000003", 2)
    config = {**CONFIG, "max_grupos_deleg": 2}

    plan = planificar(tmp_path, ahora=AHORA, config=config)

    tipos = _tipos(plan)
    for ruta in viejo:
        assert tipos[ruta.name] == TIPO_PURGAR
        motivo = next(a for a in plan["acciones"] if a.ruta.name == ruta.name).motivo
        assert "tope de 2 grupos" in motivo
    for ruta in medio + nuevo:
        assert tipos[ruta.name] == TIPO_CONSERVAR


def test_tope_de_mb_purga_primero_lo_mas_antiguo(tmp_path):
    viejo = _grupo_cerrado(tmp_path, "00000000000a", 6, tamano=200)
    nuevo = _grupo_cerrado(tmp_path, "00000000000b", 2, tamano=200)
    # 0.001 MB ~ 1048 bytes: los dos grupos (800 bytes cada uno) no caben juntos.
    config = {**CONFIG, "max_mb_deleg": 0.001}

    plan = planificar(tmp_path, ahora=AHORA, config=config)

    tipos = _tipos(plan)
    for ruta in viejo:
        assert tipos[ruta.name] == TIPO_PURGAR
        assert "MB" in next(a for a in plan["acciones"] if a.ruta.name == ruta.name).motivo
    for ruta in nuevo:
        assert tipos[ruta.name] == TIPO_CONSERVAR


def test_backups_de_log_conserva_los_mas_nuevos(tmp_path):
    activo = _archivo(tmp_path / "ecosistema.log", "linea\n")
    for indice in range(1, 7):
        _archivo(tmp_path / f"ecosistema.log.{indice}", "viejo\n")

    plan = planificar(tmp_path, ahora=AHORA, config=CONFIG)

    tipos = _tipos(plan)
    assert tipos[activo.name] == TIPO_CONSERVAR  # el log activo rota solo, no se purga
    for indice in (1, 2, 3, 4):  # los 4 mas nuevos (indice menor) se conservan
        assert tipos[f"ecosistema.log.{indice}"] == TIPO_CONSERVAR
    for indice in (5, 6):  # los mas viejos se purgan
        assert tipos[f"ecosistema.log.{indice}"] == TIPO_PURGAR


def test_aplicar_borra_solo_lo_purgable_y_es_idempotente(tmp_path):
    cerrado = _grupo_cerrado(tmp_path, "abcd1234ef56", 30)
    en_curso = _grupo_en_curso(tmp_path, "ffff1234ef56", 30)
    ledger = _archivo(tmp_path / "delegacion_idempotencia.jsonl", "{}\n", 30)

    plan = planificar(tmp_path, ahora=AHORA, config=CONFIG)
    resultado = aplicar(plan)

    assert len(resultado["borrados"]) == 4
    assert resultado["errores"] == []
    assert all(not ruta.exists() for ruta in cerrado)
    assert all(ruta.exists() for ruta in en_curso)
    assert ledger.exists()

    segunda = aplicar(planificar(tmp_path, ahora=AHORA, config=CONFIG))
    assert segunda["borrados"] == []
    assert segunda["errores"] == []


def test_aplicar_se_niega_a_borrar_fuera_de_la_allowlist(tmp_path):
    base = tmp_path / "logs"
    legitimo = _archivo(base / "deleg_aaaa1111bbbb.out.json", "x", 30)
    ledger = _archivo(base / "delegacion_idempotencia.jsonl", "{}\n", 30)
    dentro_de_evals = _archivo(base / "evals" / "resultados.json", "{}", 30)
    fuera = _archivo(tmp_path / "otro" / "deleg_aaaa1111bbbb.err.txt", "x", 30)
    plan = {
        "directorio": str(base),
        "acciones": [
            Accion(legitimo, TIPO_PURGAR, "prueba", 1),
            Accion(ledger, TIPO_PURGAR, "prueba", 1),
            Accion(dentro_de_evals, TIPO_PURGAR, "prueba", 1),
            Accion(fuera, TIPO_PURGAR, "prueba", 1),
        ],
    }

    resultado = aplicar(plan)

    assert resultado["borrados"] == [str(legitimo)]
    assert not legitimo.exists()
    assert ledger.exists() and dentro_de_evals.exists() and fuera.exists()
    assert len(resultado["errores"]) == 3


def test_cli_en_seco_no_borra_nada(tmp_path, capsys):
    viejo = _grupo_cerrado(tmp_path, "aaaa1111bbbb", 30)
    ledger = _archivo(tmp_path / "delegacion_idempotencia.jsonl", "{}\n", 30)

    codigo = retencion_logs._main(["--dir", str(tmp_path), "--ahora", AHORA_ISO, "--json"])
    salida = capsys.readouterr().out
    datos = json.loads(salida)

    assert codigo == 0
    assert datos["resumen"]["purgables"] == 4
    assert datos["aplicado"] is None  # modo seco: no hay resultado de purga
    assert all(ruta.exists() for ruta in viejo)
    assert ledger.exists()
    assert "MODO SECO" not in salida  # el texto seco solo aparece en la salida no-JSON


def test_cli_con_aplicar_borra(tmp_path, capsys):
    viejo = _grupo_cerrado(tmp_path, "aaaa1111bbbb", 30)
    ledger = _archivo(tmp_path / "delegacion_idempotencia.jsonl", "{}\n", 30)

    codigo = retencion_logs._main(["--dir", str(tmp_path), "--ahora", AHORA_ISO, "--aplicar"])
    salida = capsys.readouterr().out

    assert codigo == 0
    assert "APLICADO: 4 archivos borrados" in salida
    assert all(not ruta.exists() for ruta in viejo)
    assert ledger.exists()


def test_cli_directorio_inexistente_avisa_sin_romper(tmp_path, capsys):
    codigo = retencion_logs._main(["--dir", str(tmp_path / "no_existe")])
    salida = capsys.readouterr().out

    assert codigo == 1
    assert "no existe" in salida


def test_rotacion_segura_conserva_todas_las_lineas(tmp_path):
    destino = tmp_path / "app.log"
    handler = logging_config.RotacionSegura(destino, maxBytes=200, backupCount=50, encoding="utf-8")
    logger = logging.getLogger("test_rotacion_h12")
    logger.setLevel(logging.DEBUG)
    logger.addHandler(handler)
    try:
        for numero in range(20):
            logger.info("linea %02d de la prueba de rotacion", numero)
    finally:
        logger.removeHandler(handler)
        handler.close()

    generados = sorted(tmp_path.glob("app.log*"))
    lineas = []
    for archivo in generados:
        lineas += [linea for linea in archivo.read_text(encoding="utf-8").splitlines() if linea]
    assert len(generados) > 1, "deberia haber rotado al menos una vez"
    assert len(lineas) == 20, "la rotacion no debe perder lineas"
    assert any(archivo.name.startswith("app.log.") for archivo in generados)


def test_crear_handler_archivo_usa_rotacion_configurable(tmp_path, monkeypatch):
    monkeypatch.setenv("ECOSISTEMA_LOG_MAX_BYTES", "200000")
    monkeypatch.setenv("ECOSISTEMA_LOG_BACKUPS", "3")

    handler = logging_config.crear_handler_archivo(tmp_path / "rotado.log")
    try:
        assert isinstance(handler, logging.handlers.RotatingFileHandler)
        assert handler.maxBytes == 200000
        assert handler.backupCount == 3
    finally:
        handler.close()


def test_get_logger_usa_rotacion_segura():
    logger = logging_config.get_logger("test_get_logger_rotacion_h12")

    archivo = [h for h in logger.handlers if isinstance(h, logging_config.RotacionSegura)]
    assert archivo, "el handler de archivo debe rotar (H-12)"
    assert archivo[0].maxBytes == logging_config.max_bytes()
    assert archivo[0].backupCount == logging_config.backups()
