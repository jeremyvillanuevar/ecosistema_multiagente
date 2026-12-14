"""Candado del SSOT de roles/modelos: detecta ediciones fuera de la via de despacho.

Incidente (dictamen `session_1796589024471_3iomt`): el orquestador raiz edito
`src/core/config_roles_modelos.json` DIRECTAMENTE (sin despachar a arquitecto-ecosistema).
Estos tests convierten la recomendacion del arquitecto en un candado estructural:

    1. El SSOT vigente coincide con el sello de procedencia autorizado.
    2. Una edicion directa (fuera de la via) deja el sello obsoleto => se DETECTA.
    3. El sellado solo lo puede hacer un HIJO de delegacion (profundidad >= 1) y solo
       el rol dueno del SSOT (arquitecto-ecosistema). El orquestador raiz NO sella.
"""

import json
from pathlib import Path

import pytest

from src.core import candado_ssot
from src.core.candado_ssot import (
    ROL_DUENO_SSOT,
    SsotFueraDeViaError,
    cargar_sello,
    hash_ssot,
    sellar,
    verificar,
)

_RAIZ = Path(__file__).resolve().parents[2]
_SSOT = _RAIZ / "src" / "core" / "config_roles_modelos.json"


def test_ssot_vigente_coincide_con_el_sello_autorizado():
    """El SSOT del repositorio debe estar sellado por la via autorizada."""
    ok, detalle = verificar()
    assert ok, (
        "El SSOT no coincide con el sello autorizado (edicion fuera de la via de despacho). "
        f"detalle={detalle}. Re-autorizar: "
        'python -m src.core.delegacion --agent arquitecto-ecosistema --task "..."'
    )
    assert detalle["hash_actual"] == detalle["hash_sellado"]


def test_edicion_directa_del_ssot_es_detectada(tmp_path):
    """Una edicion del SSOT fuera de la via autorizada deja el sello obsoleto => ok=False."""
    copia = tmp_path / "ssot_editado.json"
    copia.write_text(
        _SSOT.read_text(encoding="utf-8") + "\n// edicion no autorizada\n", encoding="utf-8"
    )
    ok, detalle = verificar(ruta_ssot=copia)
    assert ok is False
    assert detalle["motivo"] == "edicion del SSOT fuera de la via de despacho autorizada"
    assert detalle["hash_actual"] != detalle["hash_sellado"]


def test_sin_sello_se_reporta_no_sellado(tmp_path):
    ok, detalle = verificar(ruta_sello=tmp_path / "inexistente.json")
    assert ok is False
    assert detalle["motivo"] == "SSOT sin sello autorizado"
    assert detalle["hash_sellado"] is None


def test_sellar_desde_raiz_esta_bloqueado(tmp_path, monkeypatch):
    """El orquestador raiz (profundidad 0) NO puede sellar el SSOT (fail-closed)."""
    monkeypatch.delenv("ECOSISTEMA_DELEGATION_DEPTH", raising=False)
    with pytest.raises(SsotFueraDeViaError):
        sellar(ROL_DUENO_SSOT, "tarea", ruta_sello=tmp_path / "sello.json")


def test_sellar_por_rol_no_dueno_esta_bloqueado(tmp_path):
    """Solo el rol dueno del SSOT (arquitecto-ecosistema) puede sellarlo."""
    with pytest.raises(SsotFueraDeViaError):
        sellar("programador", "tarea", ruta_sello=tmp_path / "sello.json", profundidad=1)


def test_sellar_en_via_autorizada_escribe_sello_con_procedencia(tmp_path):
    """Un hijo de delegacion (profundidad 1) como arquitecto-ecosistema si sella."""
    destino = tmp_path / "sello.json"
    resultado = sellar(
        ROL_DUENO_SSOT, "corrige gobernanza de modelos", ruta_sello=destino, profundidad=1
    )
    assert resultado["hash"] == hash_ssot()
    sello = cargar_sello(destino)
    assert sello["hash"] == hash_ssot()
    assert sello["procedencia"]["rol"] == ROL_DUENO_SSOT
    assert sello["procedencia"]["task"] == "corrige gobernanza de modelos"
    assert sello["procedencia"]["ts"]


def test_cli_check_sale_2_si_deriva(tmp_path, monkeypatch, capsys):
    """El CLI --check es fail-closed: exit 2 cuando el SSOT derivo del sello."""
    monkeypatch.setattr(candado_ssot, "RUTA_SSOT", tmp_path / "ssot_alterado.json")
    (tmp_path / "ssot_alterado.json").write_text("{}\n", encoding="utf-8")
    rc = candado_ssot._main(["--check"])
    assert rc == 2
    assert "fuera de la via de despacho autorizada" in capsys.readouterr().out


def test_cli_sellar_desde_raiz_bloquea(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("ECOSISTEMA_DELEGATION_DEPTH", raising=False)
    monkeypatch.setattr(candado_ssot, "RUTA_SELLO", tmp_path / "sello.json")
    rc = candado_ssot._main(["--sellar", "--rol", ROL_DUENO_SSOT, "--task", "x"])
    assert rc == 2
    assert "BLOQUEADO" in capsys.readouterr().out


def test_sello_no_es_json_de_roles():
    """El sello es un artefacto de procedencia, no un registro de roles alternativo."""
    sello = cargar_sello()
    assert "roles" not in sello
    assert json.dumps(sello)  # es JSON valido
