"""Pruebas unitarias de `src.core.memoria_check` (MODO-NEXO-F1d)."""

from __future__ import annotations

from pathlib import Path

from src.core.memoria_check import (
    MAX_LINEAS_AGENTS,
    MAX_LINEAS_INDICE,
    MAX_REGLA_CORRECCION,
    main,
    verificar_memoria,
)


def _crear_memoria_valida(raiz: Path) -> None:
    (raiz / ".cline" / "rules").mkdir(parents=True)
    (raiz / "docs" / "memoria" / "archivo").mkdir(parents=True)

    (raiz / "AGENTS.md").write_text("# AGENTS\n\nIndice.\n", encoding="utf-8")
    (raiz / ".cline" / "rules" / "00-memoria.md").write_text("# Protocolo\n", encoding="utf-8")
    (raiz / "docs" / "memoria" / "INDICE.md").write_text("# Indice\n", encoding="utf-8")
    (raiz / "docs" / "memoria" / "preferencias_globales.md").write_text(
        "# Preferencias\n", encoding="utf-8"
    )
    (raiz / "docs" / "memoria" / "decisiones.md").write_text(
        "# Decisiones\n- [ADR] Uno\n- [RECHAZADA] Dos\n- [CORRECCION] Tres\n",
        encoding="utf-8",
    )
    (raiz / "docs" / "memoria" / "archivo" / "README.md").write_text(
        "# Archivo\n", encoding="utf-8"
    )


def test_repo_real_pasa_memoria_check():
    ok, fallos = verificar_memoria()
    assert ok is True, fallos
    assert fallos == []


def test_memoria_valida_en_tmp_pasa_cli(tmp_path, capsys):
    _crear_memoria_valida(tmp_path)
    rc = main(["--check", "--raiz", str(tmp_path)])
    salida = capsys.readouterr().out
    assert rc == 0
    assert "Memoria OK" in salida


def test_detecta_archivos_y_carpeta_faltantes(tmp_path):
    _crear_memoria_valida(tmp_path)
    (tmp_path / "AGENTS.md").unlink()
    (tmp_path / "docs" / "memoria" / "archivo" / "README.md").unlink()
    (tmp_path / "docs" / "memoria" / "archivo").rmdir()

    ok, fallos = verificar_memoria(tmp_path)
    assert ok is False
    texto = "\n".join(fallos)
    assert "AGENTS.md" in texto
    assert "docs/memoria/archivo/" in texto


def test_verifica_topes_de_lineas_en_indice_y_agents(tmp_path):
    _crear_memoria_valida(tmp_path)
    (tmp_path / "docs" / "memoria" / "INDICE.md").write_text(
        "\n".join(f"linea {i}" for i in range(MAX_LINEAS_INDICE)),
        encoding="utf-8",
    )
    (tmp_path / "AGENTS.md").write_text(
        "\n".join(f"linea {i}" for i in range(MAX_LINEAS_AGENTS)),
        encoding="utf-8",
    )
    ok_borde, fallos_borde = verificar_memoria(tmp_path)
    assert ok_borde is True, fallos_borde

    (tmp_path / "docs" / "memoria" / "INDICE.md").write_text(
        "\n".join(f"linea {i}" for i in range(MAX_LINEAS_INDICE + 1)),
        encoding="utf-8",
    )
    (tmp_path / "AGENTS.md").write_text(
        "\n".join(f"linea {i}" for i in range(MAX_LINEAS_AGENTS + 1)),
        encoding="utf-8",
    )
    ok_exceso, fallos_exceso = verificar_memoria(tmp_path)
    assert ok_exceso is False
    texto = "\n".join(fallos_exceso)
    assert "INDICE.md" in texto
    assert "AGENTS.md" in texto


def test_exige_los_tres_tipos_en_decisiones(tmp_path):
    _crear_memoria_valida(tmp_path)
    (tmp_path / "docs" / "memoria" / "decisiones.md").write_text(
        "# Decisiones\n- [ADR] Solo ADR\n",
        encoding="utf-8",
    )
    ok, fallos = verificar_memoria(tmp_path)
    assert ok is False
    texto = "\n".join(fallos)
    assert "[RECHAZADA]" in texto
    assert "[CORRECCION]" in texto


def test_bloquea_rutas_prohibidas_env_y_secretos_sin_imprimir_valores(tmp_path, capsys):
    _crear_memoria_valida(tmp_path)
    ruta_db_posix = "shared" + "/db/" + "datos.sqlite"
    ruta_db_win = "shared" + "\\db\\" + "datos.sqlite"
    archivo_env = "." + "env"
    prefijo_or = "sk-" + "or-v1-" + "AbCdEf1234567890"
    prefijo_gh = "gh" + "p_" + "SecretValue999999"

    (tmp_path / "docs" / "memoria" / "archivo" / "nota.md").write_text(
        f"No tocar {ruta_db_posix}\n"
        f"Tampoco {ruta_db_win}\n"
        f"Archivo {archivo_env} y {archivo_env}.local\n"
        f"Token {prefijo_or}\n"
        f"GH {prefijo_gh}\n",
        encoding="utf-8",
    )

    rc = main(["--check", "--raiz", str(tmp_path)])
    salida = capsys.readouterr().out
    assert rc == 1
    assert "docs/memoria/archivo/nota.md:1" in salida
    assert "docs/memoria/archivo/nota.md:2" in salida
    assert "docs/memoria/archivo/nota.md:3" in salida
    assert "docs/memoria/archivo/nota.md:4" in salida
    assert "docs/memoria/archivo/nota.md:5" in salida
    assert "AbCdEf1234567890" not in salida
    assert "SecretValue999999" not in salida


def test_no_da_falso_positivo_con_palabra_parecida_a_env(tmp_path):
    _crear_memoria_valida(tmp_path)
    (tmp_path / "docs" / "memoria" / "preferencias_globales.md").write_text(
        "Preferencias de .environment virtual y desarrollo.\n",
        encoding="utf-8",
    )
    ok, fallos = verificar_memoria(tmp_path)
    assert ok is True, fallos


def test_valida_tope_regla_en_correcciones_de_decisiones(tmp_path):
    _crear_memoria_valida(tmp_path)
    regla_ok = "a" * MAX_REGLA_CORRECCION
    regla_larga = "b" * (MAX_REGLA_CORRECCION + 1)

    (tmp_path / "docs" / "memoria" / "decisiones.md").write_text(
        "# Decisiones\n"
        "### [ADR] ADR-001 · Vacio\n\n"
        "### [RECHAZADA] REC-001 · Rechazada con Regla larga fuera de correccion\n"
        f"- **Regla:** {regla_larga}\n\n"
        "### [CORRECCION] COR-001 · Sin regla\n"
        "- **Corrección:** valida sin linea Regla.\n\n"
        "### [CORRECCION] COR-002 · Con regla al limite\n"
        f"- **Regla:** {regla_ok}\n",
        encoding="utf-8",
    )
    ok, fallos = verificar_memoria(tmp_path)
    assert ok is True, fallos

    (tmp_path / "docs" / "memoria" / "decisiones.md").write_text(
        "# Decisiones\n"
        "### [ADR] ADR-001 · Vacio\n\n"
        "### [RECHAZADA] REC-001 · Vacio\n\n"
        "### [CORRECCION] COR-003 · Excede tope\n"
        f"- **Regla:** {regla_larga}\n",
        encoding="utf-8",
    )
    ok_exceso, fallos_exceso = verificar_memoria(tmp_path)
    assert ok_exceso is False
    assert any("COR-003" in f and str(MAX_REGLA_CORRECCION) in f for f in fallos_exceso)
