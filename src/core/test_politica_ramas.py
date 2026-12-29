"""Pruebas de la politica de ramas (una rama por sesion) y del arbol limpio (sin red)."""

from __future__ import annotations

import pytest

from src.core import politica_ramas as pol


def test_nombres_permitidos_no_reportan_fallos():
    for rama in ("main", "PER1", "sesion/2026-12-26-gobierno", "sesion/a"):
        assert pol.evaluar_nombre(rama) == [], rama


def test_rama_por_tarea_se_rechaza():
    fallos = pol.evaluar_nombre("feat/enrutamiento-validacion-usuario")
    assert len(fallos) == 1
    assert "sesion/<slug>" in fallos[0]


def test_semana2_esta_congelada_desde_esta_pc():
    fallos = pol.evaluar_nombre("semana2")
    assert len(fallos) == 1
    assert "congelada" in fallos[0]


def test_head_desacoplado_se_reporta():
    assert pol.evaluar_nombre("") != []


def test_arbol_limpio_no_reporta_fallos():
    assert pol.evaluar_arbol("") == []
    assert pol.evaluar_arbol("   \n\n") == []


def test_arbol_sucio_lista_los_archivos_sin_commitear():
    porcelana = " M src/core/delegacion.py\n?? docs/investigacion/\n"
    fallos = pol.evaluar_arbol(porcelana)
    assert len(fallos) == 1
    assert "2 cambio(s) sin commitear" in fallos[0]
    assert "src/core/delegacion.py" in fallos[0]
    assert "docs/investigacion/" in fallos[0]


def test_arbol_sucio_trunca_la_lista_con_el_resto():
    porcelana = "".join(f" M archivo_{i}.py\n" for i in range(pol.MAX_CAMBIOS_LISTADOS + 5))
    fallos = pol.evaluar_arbol(porcelana)
    assert "(+5 mas)" in fallos[0]


def test_verificar_ok_con_estado_inyectado():
    resultado = pol.verificar(rama="sesion/2026-12-26-gobierno", porcelana="")
    assert resultado["ok"] is True
    assert resultado["cambios"] == 0


def test_verificar_falla_si_el_arbol_tiene_cambios():
    resultado = pol.verificar(rama="PER1", porcelana=" M src/core/x.py\n")
    assert resultado["ok"] is False
    assert any("sin commitear" in fallo for fallo in resultado["fallos"])


def test_verificar_lee_git_y_falla_en_cerrado_sin_git(monkeypatch):
    monkeypatch.setattr(pol, "resolver_git", lambda *_a, **_k: None)
    resultado = pol.verificar()
    assert resultado["ok"] is False
    assert "git no disponible" in resultado["fallos"][0]


def test_git_sin_binario_levanta_error(monkeypatch):
    monkeypatch.setattr(pol, "resolver_git", lambda *_a, **_k: None)
    with pytest.raises(pol.ErrorGit):
        pol._git(["status"])


def test_cli_check_rc_0_con_arbol_limpio(monkeypatch, capsys):
    monkeypatch.setattr(pol, "leer_rama", lambda **_k: "PER1")
    monkeypatch.setattr(pol, "leer_arbol", lambda **_k: "")
    assert pol.main(["--check"]) == 0
    assert "Politica de ramas OK" in capsys.readouterr().out


def test_cli_check_rc_2_con_rama_congelada(monkeypatch, capsys):
    monkeypatch.setattr(pol, "leer_rama", lambda **_k: "semana2")
    monkeypatch.setattr(pol, "leer_arbol", lambda **_k: "")
    assert pol.main(["--check"]) == 2
    assert "POLITICA DE RAMAS INCUMPLIDA" in capsys.readouterr().out


def test_cli_rama_imprime_la_rama_actual(monkeypatch, capsys):
    monkeypatch.setattr(pol, "leer_rama", lambda **_k: "PER1")
    assert pol.main(["--rama"]) == 0
    assert capsys.readouterr().out.strip() == "PER1"
