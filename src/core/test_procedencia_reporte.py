"""Pruebas del reporte de procedencia de modelos (`src/core/procedencia_reporte.py`).

Hermeticas: todo el ledger vive en `tmp_path`, sin red, sin tocar `logs/` real y sin escribir
nada fuera del temporal. Fijan la garantia central de F1/US0: un `MATCH` con `origen=forzado` es
evidencia DECLARATIVA (tautologica) y NUNCA se cuenta como verificada.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.core import procedencia_reporte as pr


def _jsonl(ruta: Path, registros: list[dict]) -> Path:
    ruta.write_text(
        "".join(json.dumps(registro) + "\n" for registro in registros), encoding="utf-8"
    )
    return ruta


def _registro(rol: str, origen: str | None, veredicto: str = "MATCH", modelo: str = "m-1") -> dict:
    datos = {"rol": rol, "veredicto": veredicto, "modelo_real": modelo}
    if origen is not None:
        datos["origen"] = origen
    return datos


@pytest.mark.parametrize(
    ("origen", "modelo", "esperado"),
    [
        ("forzado", "m-1", "declarativa"),
        (None, "m-1", "declarativa"),  # linea antigua sin campo `origen`
        ("run_result", "m-1", "verificada"),
        ("agent_event", "m-1", "verificada"),
        ("run_result", "", "sin_evidencia"),  # el cierre no informo modelo
        ("corte", "", "sin_evidencia"),
        ("desconocido", "", "sin_evidencia"),
        ("lo_que_sea", "m-1", "sin_evidencia"),  # fail-closed: origen no reconocido
    ],
)
def test_clasificar_evidencia_por_origen(origen, modelo, esperado):
    assert pr.clasificar_evidencia(origen, modelo) == esperado


def test_agrega_por_rol_separando_declarativa_de_verificada(tmp_path: Path):
    """El caso medido: un rol con 315 MATCH `forzado` y 0 verificados no tiene prueba alguna."""
    ruta = _jsonl(
        tmp_path / "prov.jsonl",
        [
            _registro("despachador", "forzado"),
            _registro("despachador", "forzado"),
            _registro("despachador", "forzado"),
            _registro("programador", "forzado"),
            _registro("programador", "run_result"),
            _registro("programador", "agent_event", modelo="m-1"),
            _registro("documentador", "corte", veredicto="no_verificado_por_corte", modelo=""),
        ],
    )

    reporte = pr.leer_reporte(ruta)
    por_rol = {resumen.rol: resumen for resumen in reporte.roles}

    assert reporte.registros == 7
    assert reporte.ilegibles == 0
    assert por_rol["despachador"].total == 3
    assert por_rol["despachador"].declarativa == 3
    assert por_rol["despachador"].verificada == 0
    assert por_rol["despachador"].match_declarativo == 3
    assert por_rol["despachador"].match_verificado == 0
    assert por_rol["programador"].verificada == 2
    assert por_rol["programador"].declarativa == 1
    assert por_rol["programador"].match_verificado == 2
    assert por_rol["documentador"].sin_evidencia == 1
    assert por_rol["documentador"].veredictos == {"no_verificado_por_corte": 1}
    # Orden: total descendente.
    assert [resumen.rol for resumen in reporte.roles] == [
        "despachador",
        "programador",
        "documentador",
    ]
    assert reporte.totales == {
        "total": 7,
        "verificada": 2,
        "declarativa": 4,
        "sin_evidencia": 1,
        "match_verificado": 2,
        "match_declarativo": 4,
    }


def test_check_falla_si_un_rol_solo_tiene_evidencia_declarativa(tmp_path: Path):
    ruta = _jsonl(
        tmp_path / "prov.jsonl",
        [_registro("programador", "run_result"), _registro("despachador", "forzado")],
    )

    rc, motivo = pr.verificar(pr.leer_reporte(ruta))

    assert rc == 1
    assert "despachador" in motivo
    assert "programador" not in motivo


def test_check_pasa_si_todos_los_roles_tienen_evidencia_verificada(tmp_path: Path):
    ruta = _jsonl(
        tmp_path / "prov.jsonl",
        [
            _registro("programador", "run_result"),
            _registro("programador", "forzado"),
            _registro("despachador", "agent_event"),
        ],
    )

    reporte = pr.leer_reporte(ruta)

    assert reporte.roles_sin_verificada == ()
    assert pr.verificar(reporte)[0] == 0


def test_check_falla_sin_ledger_y_no_lo_crea(tmp_path: Path):
    ruta = tmp_path / "no_existe.jsonl"

    reporte = pr.leer_reporte(ruta)
    rc, motivo = pr.verificar(reporte)

    assert reporte.existe is False
    assert reporte.registros == 0
    assert reporte.roles == ()
    assert rc == 1
    assert "no hay ledger" in motivo
    assert not ruta.exists()  # solo lectura: no se crea el archivo


def test_check_falla_si_el_ledger_no_tiene_registros_legibles(tmp_path: Path):
    ruta = tmp_path / "prov.jsonl"
    ruta.write_text("no es json\n", encoding="utf-8")

    reporte = pr.leer_reporte(ruta)

    assert (reporte.existe, reporte.registros, reporte.ilegibles) == (True, 0, 1)
    assert pr.verificar(reporte)[0] == 1


def test_lineas_corruptas_o_no_utf8_se_cuentan_y_no_abortan(tmp_path: Path):
    ruta = tmp_path / "prov.jsonl"
    ruta.write_bytes(
        b'{"rol": "despachador", "origen": "forzado", "veredicto": "MATCH"}\n'
        b"\xff\xfe no es utf-8\n"
        b"[1, 2, 3]\n"
        b"\n"
    )

    reporte = pr.leer_reporte(ruta)

    assert reporte.registros == 1
    assert reporte.ilegibles == 2
    assert [resumen.rol for resumen in reporte.roles] == ["despachador"]


def test_registro_sin_rol_se_agrega_aparte(tmp_path: Path):
    ruta = _jsonl(tmp_path / "prov.jsonl", [{"origen": "forzado", "veredicto": "MATCH"}])

    reporte = pr.leer_reporte(ruta)

    assert [resumen.rol for resumen in reporte.roles] == [pr.ROL_SIN_NOMBRE]


def test_redaccion_no_filtra_credenciales_del_ledger(tmp_path: Path):
    ruta = _jsonl(
        tmp_path / "prov.jsonl",
        [_registro("token=abc123", "forzado", veredicto="password: hunter2")],
    )
    reporte = pr.leer_reporte(ruta)

    legible = pr.formatear(reporte)
    serializado = pr.reporte_json(reporte)

    for texto in (legible, serializado):
        assert "abc123" not in texto
        assert "hunter2" not in texto
        assert "***" in texto


def test_conteo_por_veredicto_suma_si_dos_claves_colisionan_al_redactarse(tmp_path: Path):
    """Redactar puede juntar dos etiquetas: el conteo se SUMA, no se sobrescribe (total cuadra)."""
    ruta = _jsonl(
        tmp_path / "prov.jsonl",
        [
            _registro("despachador", "forzado", veredicto="token=aaa"),
            _registro("despachador", "forzado", veredicto="token=bbb"),
        ],
    )
    reporte = pr.leer_reporte(ruta)
    datos = json.loads(pr.reporte_json(reporte))
    veredictos = datos["roles"][0]["veredictos"]

    assert veredictos == {"token=***": 2}
    assert sum(veredictos.values()) == datos["roles"][0]["total"] == 2
    assert "aaa" not in pr.reporte_json(reporte)


def test_cli_json_es_una_sola_linea_parseable(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    ruta = _jsonl(
        tmp_path / "prov.jsonl",
        [_registro("programador", "run_result"), _registro("despachador", "forzado")],
    )

    codigo = pr.main(["--json", "--ruta", str(ruta)])
    salida = capsys.readouterr().out.strip()

    assert codigo == 0  # sin --check siempre 0
    assert "\n" not in salida
    datos = json.loads(salida)
    assert datos["registros"] == 2
    assert datos["totales"]["verificada"] == 1
    assert datos["totales"]["declarativa"] == 1
    assert datos["roles_sin_verificada"] == ["despachador"]


def test_cli_check_y_tabla_legible(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    ruta = _jsonl(tmp_path / "prov.jsonl", [_registro("despachador", "forzado")])

    assert pr.main(["--check", "--ruta", str(ruta)]) == 1
    legible = capsys.readouterr().out
    assert "PROCEDENCIA DE MODELOS" in legible
    assert "ROLES SIN EVIDENCIA VERIFICADA (1): despachador" in legible

    _jsonl(ruta, [_registro("despachador", "run_result")])
    assert pr.main(["--check", "--ruta", str(ruta)]) == 0
    assert "ROLES SIN EVIDENCIA VERIFICADA: ninguno" in capsys.readouterr().out


def test_no_escribe_ni_modifica_nada(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    ruta = _jsonl(tmp_path / "prov.jsonl", [_registro("despachador", "forzado")])

    def _foto() -> dict[str, tuple[int, int]]:
        return {
            p.name: (p.stat().st_size, p.stat().st_mtime_ns) for p in tmp_path.rglob("*") if p.is_file()
        }

    antes = _foto()
    pr.formatear(pr.leer_reporte(ruta))
    pr.main(["--json", "--ruta", str(ruta)])
    capsys.readouterr()

    assert antes == _foto()


def test_cli_modelo_real_resuelve_el_alias_sin_tocar_el_ledger(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
):
    """`--modelo-real` (F3) resuelve el alias y NO lee ni crea el ledger de procedencia."""
    from src.core.procedencia_openrouter import (
        ALCANCE_CONFIGURADO,
        FUENTE_PRESET,
        Resolucion,
    )

    pedidos: list[str] = []

    def resolver_falso(declarado, cliente=None):
        pedidos.append(declarado)
        return Resolucion(
            declarado=declarado,
            verificado=True,
            modelo_real="deepseek/deepseek-v4.1-flash-1017",
            fuente=FUENTE_PRESET,
            alcance=ALCANCE_CONFIGURADO,
            motivo="modelo configurado del preset",
        )

    monkeypatch.setattr(pr, "resolver_modelo_real", resolver_falso)
    ruta = tmp_path / "no_existe.jsonl"

    codigo = pr.main(["--modelo-real", "@preset/ejecutor-cohere-fp8", "--ruta", str(ruta), "--json", "--check"])
    datos = json.loads(capsys.readouterr().out.strip())

    assert codigo == 0
    assert pedidos == ["@preset/ejecutor-cohere-fp8"]
    assert datos["verificado"] is True
    assert datos["evidencia"] == "verificada"
    assert datos["modelo_real"] == "deepseek/deepseek-v4.1-flash-1017"
    assert datos["alcance"] == ALCANCE_CONFIGURADO
    assert not ruta.exists()  # no crea el ledger


def test_cli_modelo_real_sin_evidencia_sale_con_1(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
):
    from src.core.procedencia_openrouter import Resolucion

    monkeypatch.setattr(
        pr, "resolver_modelo_real", lambda declarado, cliente=None: Resolucion(declarado=declarado, motivo="limite de tasa (429)")
    )

    assert pr.main(["--modelo-real", "@preset/ejecutor-cohere-fp8", "--check"]) == 1
    legible = capsys.readouterr().out
    assert "sin_evidencia" in legible
    assert "limite de tasa (429)" in legible



