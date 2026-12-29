"""Pruebas del verificador de salud unificado (`src/core/salud.py`).

Hermeticas: `tmp_path` para la raiz y los logs, ejecutor de chequeos inyectado (ningun
subproceso real salvo la prueba del modulo inexistente), `pid_vivo` inyectado y `ahora` fijo.
Sin red, sin tocar `logs/` real y sin escribir nada fuera de `tmp_path`.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

import pytest

from src.core import salud


def _ejecutor(estados: dict[str, tuple[str, int]] | None = None):
    """Ejecutor de chequeos falso: estado/rc por id (ok/0 por defecto)."""
    estados = estados or {}

    def ejecutar(definicion: salud.DefinicionChequeo, _raiz: Path) -> salud.Chequeo:
        estado, rc = estados.get(definicion.id, (salud.ESTADO_OK, 0))
        detalle = f"detalle {definicion.id}"
        return salud.Chequeo(definicion.id, definicion.descripcion, estado, rc, detalle)

    return ejecutar


def _jsonl(ruta: Path, registros: list[dict]) -> None:
    ruta.write_text("".join(json.dumps(registro) + "\n" for registro in registros), encoding="utf-8")


@pytest.fixture
def logs_limpios(tmp_path: Path) -> Path:
    """Directorio de logs sin evidencia degradante (todo cerrado y verificado)."""
    directorio = tmp_path / "logs"
    directorio.mkdir()
    # P3: la base FinOps se crea (vacia) en el escenario "sano"; su AUSENCIA tiene su propia
    # prueba (`test_base_finops_ausente_deja_hallazgo_degradado_no_critico`). El chequeo solo
    # mira si el archivo existe: nunca lo abre ni lo crea.
    (tmp_path / "ecosistema.db").write_text("", encoding="utf-8")
    _jsonl(directorio / "model_provenance.jsonl", [{"veredicto": "MATCH"}, {"veredicto": "MATCH"}])
    _jsonl(directorio / "alertas_despachos.jsonl", [])
    _jsonl(
        directorio / "delegacion_idempotencia.jsonl",
        [{"clave": "a", "ts": 1.0, "estado": "completado"}],
    )
    return directorio


def _evaluar(logs: Path, **kwargs) -> salud.Veredicto:
    kwargs.setdefault("ejecutar", _ejecutor())
    kwargs.setdefault("pid_vivo", lambda _pid: True)
    kwargs.setdefault("ahora", 1_000.0)
    # Base FinOps PRESENTE por defecto: `logs_limpios` la deja junto a `logs/`. Asi el hallazgo
    # FINOPS-DB-AUSENTE no contamina las pruebas que hablan de otra cosa.
    kwargs.setdefault("ruta_db", logs.parent / "ecosistema.db")
    return salud.evaluar(directorio_logs=logs, **kwargs)


def test_veredicto_ok_agrega_todos_los_chequeos(logs_limpios: Path) -> None:
    veredicto = _evaluar(logs_limpios)

    assert veredicto.estado == salud.ESTADO_OK
    assert veredicto.hallazgos == ()
    assert [chequeo.id for chequeo in veredicto.chequeos] == [d.id for d in salud.CHEQUEOS]
    assert all(c.estado == salud.ESTADO_OK and c.rc == 0 for c in veredicto.chequeos)
    assert veredicto.metricas["procedencia"]["MATCH"] == 2
    assert veredicto.metricas["alertas"] == 0


def test_chequeo_que_falla_deja_veredicto_degradado(logs_limpios: Path) -> None:
    veredicto = _evaluar(
        logs_limpios, ejecutar=_ejecutor({"memoria": (salud.ESTADO_DEGRADADO, 1)})
    )

    assert veredicto.estado == salud.ESTADO_DEGRADADO
    assert [hallazgo.id for hallazgo in veredicto.hallazgos] == ["CHK-MEMORIA"]
    assert veredicto.hallazgos[0].severidad == salud.ESTADO_DEGRADADO
    assert "rc=1" in veredicto.hallazgos[0].detalle


def test_chequeo_critico_deja_veredicto_critico_y_prioriza(logs_limpios: Path) -> None:
    veredicto = _evaluar(
        logs_limpios,
        ejecutar=_ejecutor(
            {
                "memoria": (salud.ESTADO_DEGRADADO, 1),
                "candado_ssot": (salud.ESTADO_CRITICO, 2),
            }
        ),
    )

    assert veredicto.estado == salud.ESTADO_CRITICO
    assert [h.id for h in veredicto.hallazgos] == ["CHK-CANDADO_SSOT", "CHK-MEMORIA"]
    assert veredicto.hallazgos[0].severidad == salud.ESTADO_CRITICO


def test_evidencia_de_logs_degrada_el_veredicto(logs_limpios: Path) -> None:
    _jsonl(
        logs_limpios / "model_provenance.jsonl",
        [
            {"veredicto": "MATCH"},
            {"veredicto": "MISMATCH"},
            {"veredicto": "UNKNOWN"},
            {"veredicto": "no_verificado_por_corte"},
        ],
    )
    _jsonl(logs_limpios / "alertas_despachos.jsonl", [{"tipo": "procedencia_rechazada"}])

    veredicto = _evaluar(logs_limpios)
    ids = {hallazgo.id for hallazgo in veredicto.hallazgos}

    assert veredicto.estado == salud.ESTADO_DEGRADADO
    assert ids == {"PROV-MISMATCH", "PROV-UNKNOWN", "PROV-SIN-VERIFICAR", "ALERTAS-PROCEDENCIA"}
    assert veredicto.metricas["procedencia"]["total"] == 4
    assert veredicto.metricas["procedencia"]["MATCH"] == 1


def test_ultimo_estado_por_clave_decide_sin_cierre(logs_limpios: Path) -> None:
    _jsonl(
        logs_limpios / "delegacion_idempotencia.jsonl",
        [
            {"clave": "a", "estado": "completado"},
            {"clave": "a", "estado": "lanzado"},
            {"clave": "b", "estado": "detenido_por_tope"},
        ],
    )

    idempotencia = salud.leer_idempotencia(logs_limpios)

    assert idempotencia["claves"] == 2
    assert idempotencia["sin_cierre"] == 1
    assert idempotencia["estados"] == {"lanzado": 1, "detenido_por_tope": 1}


def test_registros_sin_veredicto_reconocido_se_reportan(logs_limpios: Path) -> None:
    """Un registro con veredicto vacio o desconocido no puede pasar inadvertido (PROV-OTROS)."""
    _jsonl(
        logs_limpios / "model_provenance.jsonl",
        [{"veredicto": "MATCH"}, {"veredicto": ""}, {"otra_cosa": 1}],
    )

    veredicto = _evaluar(logs_limpios)

    assert veredicto.estado == salud.ESTADO_DEGRADADO
    assert [hallazgo.id for hallazgo in veredicto.hallazgos] == ["PROV-OTROS"]
    assert veredicto.metricas["procedencia"]["otros"] == 2


def test_leer_procedencia_separa_declarativa_de_verificada(logs_limpios: Path) -> None:
    """F1/US0: un MATCH con `origen=forzado` es declarativo (tautologico) y no cuenta como prueba."""
    _jsonl(
        logs_limpios / "model_provenance.jsonl",
        [
            {"veredicto": "MATCH", "origen": "forzado", "modelo_real": "m"},
            {"veredicto": "MATCH", "origen": "forzado", "modelo_real": "m"},
            {"veredicto": "MATCH", "origen": "run_result", "modelo_real": "m"},
            {"veredicto": "MATCH", "origen": "agent_event", "modelo_real": "m"},
            {"veredicto": "no_verificado_por_corte", "origen": "corte", "modelo_real": ""},
            {"veredicto": "MATCH"},  # linea antigua sin `origen`: tambien declarativa
        ],
    )

    conteo = salud.leer_procedencia(logs_limpios)

    assert conteo["total"] == 6
    assert conteo["MATCH"] == 5
    assert conteo["declarativa"] == 3
    assert conteo["verificada"] == 2
    assert conteo["sin_evidencia"] == 1


def test_la_salida_legible_y_el_json_muestran_la_separacion_de_evidencia(logs_limpios: Path) -> None:
    _jsonl(
        logs_limpios / "model_provenance.jsonl",
        [
            {"veredicto": "MATCH", "origen": "forzado", "modelo_real": "m"},
            {"veredicto": "MATCH", "origen": "run_result", "modelo_real": "m"},
        ],
    )

    veredicto = _evaluar(logs_limpios)
    legible = salud.formatear(veredicto)
    datos = json.loads(salud.veredicto_json(veredicto))

    assert "PROCEDENCIA (evidencia): verificada 1 · declarativa 1" in legible
    assert "MATCH tautologico" in legible
    assert datos["metricas"]["procedencia"]["verificada"] == 1
    assert datos["metricas"]["procedencia"]["declarativa"] == 1


def test_bytes_no_utf8_en_logs_o_config_no_abortan(tmp_path: Path) -> None:
    """Un ledger o un JSON con bytes invalidos degrada el diagnostico; nunca lanza excepcion."""
    logs = tmp_path / "logs"
    logs.mkdir()
    (logs / "model_provenance.jsonl").write_bytes(b"\xff\xfe{\"veredicto\": \"MATCH\"}\n")
    (tmp_path / "src" / "core").mkdir(parents=True)
    (tmp_path / "src" / "core" / "config_roles_modelos.json").write_bytes(b"\xff\xfe{}")
    # Base FinOps presente: aqui se prueba que un log ilegible no rompe, no el chequeo de FinOps.
    (tmp_path / "ecosistema.db").write_text("", encoding="utf-8")

    veredicto = _evaluar(logs)
    rc, detalle = salud.verificar_paridad_modelos(tmp_path)

    assert veredicto.estado == salud.ESTADO_OK  # la linea ilegible se ignora, no rompe
    assert rc == 1
    assert "ilegible" in detalle


def _grupo(logs: Path, tag: str, con_cierre: bool, mtime: float) -> None:
    """Crea un grupo `deleg_<tag>.*` con su `.meta.json` (pid 4242) y su antiguedad."""
    (logs / f"deleg_{tag}.meta.json").write_text(json.dumps({"pid": 4242}), encoding="utf-8")
    (logs / f"deleg_{tag}.out.json").write_text("{}", encoding="utf-8")
    if con_cierre:
        (logs / f"deleg_{tag}.cierre.json").write_text("{}", encoding="utf-8")
    for ruta in logs.glob(f"deleg_{tag}.*"):
        os.utime(ruta, (mtime, mtime))


def test_muerte_silenciosa_y_retencion_vencida(tmp_path: Path) -> None:
    logs = tmp_path / "logs"
    logs.mkdir()
    viejo = time.time() - 30 * 86400
    _grupo(logs, "muerto", con_cierre=False, mtime=viejo)
    _grupo(logs, "abierto", con_cierre=False, mtime=viejo)
    _grupo(logs, "cerrado", con_cierre=True, mtime=viejo)

    grupos_muertos = salud.leer_grupos_deleg(logs, lambda _pid: False)
    grupos_vivos = salud.leer_grupos_deleg(logs, lambda _pid: True)
    retencion = salud.leer_retencion(logs, lambda _pid: False, ahora=time.time())

    assert grupos_muertos == {"con_meta": 3, "sin_cierre": 2, "muerte_silenciosa": 2}
    assert grupos_vivos["muerte_silenciosa"] == 0
    assert retencion["grupos_sin_cierre"] == 2
    # `purgables_sin_cierre` cuenta ARCHIVOS: 2 grupos sin cierre x (meta + out) = 4.
    assert retencion["purgables_sin_cierre"] == 4
    vivos = salud.leer_retencion(logs, lambda _pid: True, ahora=time.time())
    assert vivos["purgables_sin_cierre"] == 0


def test_chequeo_inexistente_no_rompe_y_degrada(tmp_path: Path) -> None:
    definicion = salud.DefinicionChequeo(
        "fantasma", "modulo que no existe", ("src.core.modulo_que_no_existe_salud",)
    )

    chequeo = salud.ejecutar_chequeo(definicion, tmp_path)

    assert chequeo.estado == salud.ESTADO_DEGRADADO
    assert chequeo.rc != 0
    assert chequeo.detalle


def test_comando_usa_el_mismo_interprete_y_la_bandera_m() -> None:
    """Los chequeos se invocan como `python -m <modulo> ...` (no como ruta de archivo)."""
    for definicion in salud.CHEQUEOS:
        if definicion.modulo:
            assert definicion.comando[0] == "-m"
            assert definicion.comando[1] == definicion.modulo[0]


def test_paridad_modelos_nativa_detecta_el_desvio(tmp_path: Path) -> None:
    (tmp_path / "src" / "core").mkdir(parents=True)
    (tmp_path / "src" / "skills" / "programador").mkdir(parents=True)
    roles = {"roles": {"programador": {"provider": "openrouter", "model": "m-1", "prioridad": "mid"}}}
    (tmp_path / "src" / "core" / "config_roles_modelos.json").write_text(
        json.dumps(roles), encoding="utf-8"
    )
    (tmp_path / "src" / "core" / "config_guardrails_llm.json").write_text(
        json.dumps({"modelos": {"m-1": {}}}), encoding="utf-8"
    )
    skill = tmp_path / "src" / "skills" / "programador" / "SKILL.md"
    skill.write_text("- **Modelo:** `openrouter/m-1`\n- **Prioridad:** `mid`\n", encoding="utf-8")

    assert salud.verificar_paridad_modelos(tmp_path)[0] == 0

    skill.write_text("- **Modelo:** `openrouter/m-2`\n- **Prioridad:** `mid`\n", encoding="utf-8")
    rc, detalle = salud.verificar_paridad_modelos(tmp_path)

    assert rc == 1
    assert "programador" in detalle


def test_cli_json_es_una_sola_linea_parseable(
    logs_limpios: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(salud, "ejecutar_chequeo", _ejecutor())
    # `main` resuelve la base por ENTORNO: se apunta a la que `logs_limpios` dejo presente.
    monkeypatch.setenv("ECOSISTEMA_DB_FINOPS", str(tmp_path / "ecosistema.db"))

    codigo = salud.main(["--json", "--raiz", str(tmp_path), "--logs", str(logs_limpios)])
    salida = capsys.readouterr().out.strip()

    assert codigo == 0
    assert "\n" not in salida
    datos = json.loads(salida)
    assert datos["estado"] == salud.ESTADO_OK
    assert len(datos["chequeos"]) == len(salud.CHEQUEOS)
    assert datos["hallazgos"] == []
    assert datos["metricas"]["procedencia"]["MATCH"] == 2


def test_cli_check_devuelve_1_si_no_esta_ok(
    logs_limpios: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(salud, "ejecutar_chequeo", _ejecutor())
    monkeypatch.setenv("ECOSISTEMA_DB_FINOPS", str(tmp_path / "ecosistema.db"))
    assert salud.main(["--check", "--raiz", str(tmp_path), "--logs", str(logs_limpios)]) == 0

    monkeypatch.setattr(
        salud, "ejecutar_chequeo", _ejecutor({"secretos": (salud.ESTADO_CRITICO, 1)})
    )
    assert salud.main(["--check", "--raiz", str(tmp_path), "--logs", str(logs_limpios)]) == 1
    assert "ESTADO GLOBAL: CRITICO" in capsys.readouterr().out


def test_base_finops_ausente_deja_hallazgo_degradado_no_critico(
    logs_limpios: Path, tmp_path: Path
) -> None:
    """P3: sin base FinOps el veredicto es `degradado` con aviso, nunca `critico` ni fail-closed.

    Decision aprobada (26-dic-2026): la ausencia de `shared/db/ecosistema.db` solo pierde el
    espejo `finops_log` (los totales por flujo no se degradan), asi que se reporta como
    hallazgo visible. El chequeo es de SOLO LECTURA: jamas crea ni migra la base.
    """
    ausente = tmp_path / "sin_base" / "ecosistema.db"

    veredicto = _evaluar(logs_limpios, ruta_db=ausente)

    assert veredicto.estado == salud.ESTADO_DEGRADADO
    assert [hallazgo.id for hallazgo in veredicto.hallazgos] == ["FINOPS-DB-AUSENTE"]
    assert veredicto.hallazgos[0].severidad == salud.ESTADO_DEGRADADO
    assert "init_db" in veredicto.hallazgos[0].detalle
    assert veredicto.metricas["finops_db"]["existe"] is False
    assert not ausente.exists(), "el chequeo de salud no debe crear la base"
    assert not ausente.parent.exists()


def test_base_finops_presente_no_deja_hallazgo(logs_limpios: Path, tmp_path: Path) -> None:
    """P3, caso complementario: con la base FinOps PRESENTE no hay hallazgo ni se abre la base.

    `_evaluar` apunta por defecto a `tmp_path/ecosistema.db`, que la fixture deja creada. El
    chequeo solo mira la EXISTENCIA del archivo: no lo abre, no lo migra y no lo modifica.
    """
    base = tmp_path / "ecosistema.db"
    assert base.is_file()

    veredicto = _evaluar(logs_limpios)

    assert veredicto.estado == salud.ESTADO_OK
    assert [hallazgo.id for hallazgo in veredicto.hallazgos] == []
    assert veredicto.metricas["finops_db"]["existe"] is True
    assert veredicto.metricas["finops_db"]["motivo"] is None
    assert veredicto.metricas["finops_db"]["ruta"] == str(base)
    assert base.read_text(encoding="utf-8") == "", "el chequeo no debe escribir en la base"


def test_evaluar_no_escribe_ningun_archivo(logs_limpios: Path, tmp_path: Path) -> None:
    def _foto() -> list[tuple[str, int, int]]:
        return sorted(
            (p.relative_to(tmp_path).as_posix(), p.stat().st_size, p.stat().st_mtime_ns)
            for p in tmp_path.rglob("*")
            if p.is_file()
        )

    antes = _foto()
    _evaluar(logs_limpios)
    despues = _foto()

    assert antes == despues
    assert sorted(p.name for p in logs_limpios.iterdir()) == [
        "alertas_despachos.jsonl",
        "delegacion_idempotencia.jsonl",
        "model_provenance.jsonl",
    ]
