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

import pytest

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
    "dias_retencion_sin_cierre": 7,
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


def _grupo_sin_cierre(base: Path, tag: str, edad_dias: float, pid=None, con_meta: bool = True) -> list[Path]:
    """Grupo `deleg_<tag>.*` SIN `cierre.json`.

    `pid` va en el `.meta.json` (valido); `con_meta=False` simula un despacho anterior a que
    existiera el meta (sin archivo). Para un meta ILEGIBLE: `_grupo_sin_cierre_meta_corrupto`.
    """
    archivos = [
        _archivo(base / f"deleg_{tag}{sufijo}", "x" * 10, edad_dias)
        for sufijo in (".out.json", ".err.txt")
    ]
    if con_meta:
        meta = {"agent_id": "programador", "clave": tag}
        if pid is not None:
            meta["pid"] = pid
        archivos.append(_archivo(base / f"deleg_{tag}.meta.json", json.dumps(meta), edad_dias))
    return archivos


def _grupo_sin_cierre_meta_corrupto(base: Path, tag: str, edad_dias: float) -> list[Path]:
    """Grupo sin cierre cuyo `.meta.json` no es JSON: ante la duda debe CONSERVARSE."""
    archivos = [
        _archivo(base / f"deleg_{tag}{sufijo}", "x" * 10, edad_dias)
        for sufijo in (".out.json", ".err.txt")
    ]
    archivos.append(_archivo(base / f"deleg_{tag}.meta.json", "no-es-json", edad_dias))
    return archivos


def _tipos(plan) -> dict[str, str]:
    """{nombre de archivo -> tipo} del plan (para aserciones legibles)."""
    return {accion.ruta.name: accion.tipo for accion in plan["acciones"]}


def _motivo(plan, nombre: str) -> str:
    """Motivo del plan para el archivo `nombre`."""
    return next(accion.motivo for accion in plan["acciones"] if accion.ruta.name == nombre)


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
    """La invariante real es «nunca un despacho EN CURSO», no «nunca un grupo sin cierre».

    Encargo 34b: el grupo es viejo (90 dias) para que la antiguedad no sea lo que lo salva; lo
    que lo protege es que su `pid` sigue vivo. Antes de la regla nueva este grupo se conservaba
    por el solo hecho de no tener cierre; ahora el motivo cambia pero la garantia no se debilita.
    """
    en_curso = _grupo_sin_cierre(tmp_path, "1e330ead7a15", 90, pid=4242)
    _archivo(tmp_path / "deleg_1e330ead7a15.tope.json", "{}", 90)  # marcador sin cierre

    plan = planificar(tmp_path, ahora=AHORA, config=CONFIG, pid_vivo=lambda _pid: True)

    assert plan["resumen"]["purgables"] == 0
    assert plan["resumen"]["grupos_sin_cierre"] == 1
    assert plan["resumen"]["purgables_sin_cierre"] == 0
    for ruta in en_curso:
        accion = next(a for a in plan["acciones"] if a.ruta.name == ruta.name)
        assert accion.tipo == TIPO_CONSERVAR
        assert "en curso" in accion.motivo
        assert "pid 4242 vivo" in accion.motivo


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
    # Sin cierre pero con proceso vivo: la regla nueva NO lo toca (antes se conservaba por sistema).
    en_curso = _grupo_sin_cierre(tmp_path, "ffff1234ef56", 30, pid=4242)
    ledger = _archivo(tmp_path / "delegacion_idempotencia.jsonl", "{}\n", 30)

    plan = planificar(tmp_path, ahora=AHORA, config=CONFIG, pid_vivo=lambda _pid: True)
    resultado = aplicar(plan)

    assert len(resultado["borrados"]) == 4
    assert resultado["errores"] == []
    assert all(not ruta.exists() for ruta in cerrado)
    assert all(ruta.exists() for ruta in en_curso)
    assert ledger.exists()

    segunda = aplicar(planificar(tmp_path, ahora=AHORA, config=CONFIG, pid_vivo=lambda _pid: True))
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


# --- C3 / H-12: purga segura de grupos `deleg_<tag>.*` SIN cierre -----------------------------


def test_grupo_sin_cierre_antiguo_y_sin_meta_se_purga(tmp_path):
    """Un grupo sin cierre, viejo y sin `.meta.json` (sin pid) es basura: se purga y se borra."""
    grupo = _grupo_sin_cierre(tmp_path, "0ld000000001", 10, con_meta=False)

    plan = planificar(tmp_path, ahora=AHORA, config=CONFIG, pid_vivo=lambda _pid: True)

    tipos = _tipos(plan)
    for ruta in grupo:
        assert tipos[ruta.name] == TIPO_PURGAR, ruta.name
    assert "sin cierre con 10.0 dias de antiguedad" in _motivo(plan, grupo[0].name)
    assert "sin proceso vivo" in _motivo(plan, grupo[0].name)
    assert plan["resumen"]["purgables_sin_cierre"] == len(grupo)

    resultado = aplicar(plan)

    assert len(resultado["borrados"]) == len(grupo)
    assert all(not ruta.exists() for ruta in grupo)


def test_grupo_sin_cierre_con_pid_vivo_se_conserva_y_aplicar_no_lo_borra(tmp_path):
    grupo = _grupo_sin_cierre(tmp_path, "a11e00000001", 10, pid=987654)

    plan = planificar(tmp_path, ahora=AHORA, config=CONFIG, pid_vivo=lambda pid: pid == 987654)

    tipos = _tipos(plan)
    for ruta in grupo:
        assert tipos[ruta.name] == TIPO_CONSERVAR, ruta.name
    assert "despacho en curso (pid 987654 vivo)" in _motivo(plan, grupo[0].name)
    assert plan["resumen"]["purgables_sin_cierre"] == 0

    assert aplicar(plan)["borrados"] == []
    assert all(ruta.exists() for ruta in grupo)


def test_grupo_sin_cierre_con_pid_muerto_se_purga(tmp_path):
    grupo = _grupo_sin_cierre(tmp_path, "dead00000001", 10, pid=111111)

    plan = planificar(tmp_path, ahora=AHORA, config=CONFIG, pid_vivo=lambda _pid: False)

    for ruta in grupo:
        assert _tipos(plan)[ruta.name] == TIPO_PURGAR, ruta.name
    assert plan["resumen"]["purgables_sin_cierre"] == len(grupo)


def test_grupo_sin_cierre_reciente_se_conserva(tmp_path):
    """Sin proceso vivo pero dentro de la retencion: se conserva (la antiguedad todavia protege)."""
    grupo = _grupo_sin_cierre(tmp_path, "n3w000000001", 1, con_meta=False)

    plan = planificar(tmp_path, ahora=AHORA, config=CONFIG, pid_vivo=lambda _pid: True)

    for ruta in grupo:
        assert _tipos(plan)[ruta.name] == TIPO_CONSERVAR, ruta.name
    assert "dentro de la retencion (1.0 dias)" in _motivo(plan, grupo[0].name)
    assert plan["resumen"]["purgables_sin_cierre"] == 0


def test_grupo_sin_cierre_con_meta_ilegible_se_conserva(tmp_path):
    """Ante la duda (meta ilegible) se CONSERVA: fail-closed, como el resto del modulo."""
    grupo = _grupo_sin_cierre_meta_corrupto(tmp_path, "c0rr00000001", 30)

    plan = planificar(tmp_path, ahora=AHORA, config=CONFIG, pid_vivo=lambda _pid: False)

    for ruta in grupo:
        assert _tipos(plan)[ruta.name] == TIPO_CONSERVAR, ruta.name
    assert "no se pudo leer deleg_c0rr00000001.meta.json" in _motivo(plan, grupo[0].name)


def test_solo_sin_cierre_acota_la_politica_general(tmp_path):
    """La bandera acota de verdad: un grupo cerrado y viejo (purgable) se conserva en ese modo."""
    cerrado = _grupo_cerrado(tmp_path, "c1e000000001", 90)
    sin_cierre = _grupo_sin_cierre(tmp_path, "0ld000000002", 10, con_meta=False)

    completo = planificar(tmp_path, ahora=AHORA, config=CONFIG, pid_vivo=lambda _pid: True)
    acotado = planificar(
        tmp_path, ahora=AHORA, config=CONFIG, solo_sin_cierre=True, pid_vivo=lambda _pid: True
    )

    assert all(_tipos(completo)[ruta.name] == TIPO_PURGAR for ruta in cerrado)
    assert all(_tipos(acotado)[ruta.name] == TIPO_CONSERVAR for ruta in cerrado)
    for ruta in cerrado:
        assert _motivo(acotado, ruta.name) == "modo --solo-sin-cierre: fuera de esta regla"
    # La regla nueva si actua en el modo acotado.
    assert all(_tipos(acotado)[ruta.name] == TIPO_PURGAR for ruta in sin_cierre)
    assert acotado["solo_sin_cierre"] is True
    assert acotado["resumen"]["purgables"] == len(sin_cierre)
    assert acotado["resumen"]["purgables_sin_cierre"] == len(sin_cierre)


def test_solo_sin_cierre_deja_intactos_ledgers_y_evals(tmp_path):
    ledgers = [
        _archivo(tmp_path / "delegacion_idempotencia.jsonl", '{"clave": "a"}\n', 90),
        _archivo(tmp_path / "model_provenance.jsonl", '{"modelo": "m"}\n', 90),
        _archivo(tmp_path / "deleg_jeremy_retry_ledger.jsonl", '{"intento": 1}\n', 90),
    ]
    evaluaciones = [
        _archivo(tmp_path / "evals" / "resultados_20261214_181850.json", "{}", 90),
        _archivo(tmp_path / "evals" / "deleg_viejo.out.json", "{}", 90),
    ]
    viejo = _grupo_sin_cierre(tmp_path, "0ld000000003", 10, con_meta=False)

    plan = planificar(
        tmp_path, ahora=AHORA, config=CONFIG, solo_sin_cierre=True, pid_vivo=lambda _pid: True
    )
    resultado = aplicar(plan)

    assert all(ruta.exists() for ruta in ledgers + evaluaciones)
    assert all(not ruta.exists() for ruta in viejo)
    assert len(resultado["borrados"]) == len(viejo)
    assert all("evals" not in accion.ruta.parts for accion in plan["acciones"])


def test_cli_solo_sin_cierre_en_seco_no_borra_y_con_aplicar_borra(tmp_path, capsys):
    cerrado = _grupo_cerrado(tmp_path, "c1e000000002", 90)
    sin_cierre = _grupo_sin_cierre(tmp_path, "0ld000000004", 10, con_meta=False)

    codigo = retencion_logs._main(
        ["--dir", str(tmp_path), "--solo-sin-cierre", "--ahora", AHORA_ISO, "--json"]
    )
    datos = json.loads(capsys.readouterr().out)

    assert codigo == 0
    assert datos["solo_sin_cierre"] is True
    assert datos["resumen"]["purgables_sin_cierre"] == len(sin_cierre)
    assert datos["aplicado"] is None  # modo seco
    assert all(ruta.exists() for ruta in cerrado + sin_cierre)

    codigo = retencion_logs._main(
        ["--dir", str(tmp_path), "--solo-sin-cierre", "--ahora", AHORA_ISO, "--aplicar"]
    )
    salida = capsys.readouterr().out

    assert codigo == 0
    assert f"APLICADO: {len(sin_cierre)} archivos borrados" in salida
    assert all(not ruta.exists() for ruta in sin_cierre)
    assert all(ruta.exists() for ruta in cerrado)  # el modo acotado no toco el grupo cerrado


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


def test_lima_formatter_muestra_hora_lima_con_offset_desde_utc(tmp_path, monkeypatch):
    # 2027-01-01 03:30:00 UTC = 2026-12-31 22:30:00 America/Lima (UTC-5)
    monkeypatch.setenv("TZ", "UTC")
    created_utc = datetime.datetime(2027, 1, 1, 3, 30, 0, tzinfo=datetime.UTC).timestamp()
    record = logging.LogRecord(
        name="test.lima",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="evento de prueba",
        args=(),
        exc_info=None,
    )
    record.created = created_utc

    formatter = logging_config.LimaFormatter("%(asctime)s - %(name)s - %(levelname)s - %(message)s")
    assert formatter.formatTime(record) == "2026-12-31 22:30:00-05:00"
    assert formatter.format(record) == "2026-12-31 22:30:00-05:00 - test.lima - INFO - evento de prueba"

    formatter_custom = logging_config.LimaFormatter("%(asctime)s", datefmt="%Y-%m-%d %H:%M")
    assert formatter_custom.format(record) == "2026-12-31 22:30"
    assert formatter_custom.formatTime(record, "%Y-%m-%d %H:%M") == "2026-12-31 22:30"

    destino = tmp_path / "lima.log"
    monkeypatch.setenv("ECOSISTEMA_LOG_FILE", str(destino))
    nombre_logger = "test_get_logger_lima_formatter_utc5"
    logger = logging.getLogger(nombre_logger)
    for h in list(logger.handlers):
        logger.removeHandler(h)
        h.close()
    try:
        logger = logging_config.get_logger(nombre_logger)
        assert len(logger.handlers) == 2
        assert all(isinstance(h.formatter, logging_config.LimaFormatter) for h in logger.handlers)
        logger.info("mensaje lima")
    finally:
        for h in list(logger.handlers):
            logger.removeHandler(h)
            h.close()

    linea = destino.read_text(encoding="utf-8").strip().splitlines()[-1]
    assert "-05:00 - test_get_logger_lima_formatter_utc5 - INFO - mensaje lima" in linea


def test_fecha_a_epoch_interpreta_medianoche_lima_y_conserva_epoch_numerico():
    esperado_lima = datetime.datetime.fromisoformat("2026-12-31T00:00:00-05:00").timestamp()
    medianoche_utc = datetime.datetime(2026, 12, 31, tzinfo=datetime.UTC).timestamp()

    assert retencion_logs._fecha_a_epoch("2026-12-31") == esperado_lima
    assert retencion_logs._fecha_a_epoch("2026-12-31") - medianoche_utc == 5 * 3600
    assert retencion_logs._fecha_a_epoch("1798693200.5") == 1798693200.5
    with pytest.raises(ValueError):
        retencion_logs._fecha_a_epoch("fecha-invalida")
