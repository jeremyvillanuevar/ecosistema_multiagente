"""Pruebas de `src/core/despliegue_ambiente.py` (bootstrap del ambiente nuevo).

Regla dura: ninguna prueba toca el HOME real ni la configuracion MCP de la maquina; todo se
resuelve con `tmp_path` + `monkeypatch` y `--ruta-config`.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from src.core import despliegue_ambiente, mcp_despacho

NOMBRE = "ecosistema-despacho"
_REAL_VERIFICAR_TAREA_BUZON = despliegue_ambiente._verificar_tarea_buzon


@pytest.fixture
def python_falso(tmp_path, monkeypatch):
    """Interprete del .venv simulado + paso de importacion en verde (rapido y determinista)."""
    falso = tmp_path / "python.exe"
    falso.write_text("", encoding="utf-8")
    monkeypatch.setattr(despliegue_ambiente, "ruta_python_venv", lambda: falso)
    monkeypatch.setattr(
        despliegue_ambiente,
        "_verificar_import",
        lambda: despliegue_ambiente._paso("import_modulo", True, "stub de prueba"),
    )
    return falso


def _config_coherente(tmp_path: Path, capsys) -> Path:
    config = tmp_path / "cline_mcp_settings.json"
    assert mcp_despacho.instalar_en_cline(config) == 0
    datos = json.loads(config.read_text(encoding="utf-8"))
    datos["mcpServers"][NOMBRE]["autoApprove"] = list(despliegue_ambiente.HERRAMIENTAS_AUTO_APPROVE)
    config.write_text(json.dumps(datos, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    capsys.readouterr()
    return config


@pytest.fixture(autouse=True)
def registro_falso(monkeypatch, tmp_path):
    """Ninguna prueba lee ni escribe el registro real (`HKCU\\Environment`) ni el PATH del shell.

    Tambien aisla `ruta_dotenv()` en `tmp_path`: ninguna prueba toca el `.env` real del repo.
    Estado en memoria: `path` es el PATH del usuario y `escrituras` cuenta las escrituras.
    Por defecto `agy` NO se localiza, asi que `--aplicar` no toca nada.
    """
    estado = {"path": r"C:\Windows", "escrituras": 0}

    def _escribir(valor: str) -> bool:
        estado["escrituras"] += 1
        estado["path"] = valor
        return True

    monkeypatch.setattr(despliegue_ambiente, "ruta_dotenv", lambda: tmp_path / ".env")
    monkeypatch.setattr(despliegue_ambiente, "_leer_path_usuario", lambda: estado["path"])
    monkeypatch.setattr(despliegue_ambiente, "_escribir_path_usuario", _escribir)
    monkeypatch.setattr(despliegue_ambiente, "localizar_agy", lambda: None)
    monkeypatch.setattr(
        despliegue_ambiente,
        "_verificar_tarea_buzon",
        lambda **_kw: despliegue_ambiente._paso(
            "tarea_buzon_telegram", True, "stub de prueba (no consulta tareas reales)", informativo=True
        ),
    )
    return estado


def _agy_falso(tmp_path, monkeypatch, registro_falso):
    """`agy` instalado en la carpeta del perfil simulada (nada real del SO)."""
    esperado = tmp_path / "AppData" / "Local" / "agy" / "bin" / "agy.exe"
    esperado.parent.mkdir(parents=True, exist_ok=True)
    esperado.write_text("", encoding="utf-8")
    monkeypatch.setattr(despliegue_ambiente, "ruta_agy_esperada", lambda: esperado)
    monkeypatch.setattr(despliegue_ambiente, "localizar_agy", lambda: str(esperado))
    return esperado


def test_check_verde_con_config_coherente(tmp_path, capsys, python_falso):
    config = _config_coherente(tmp_path, capsys)
    rc = despliegue_ambiente._main(["--check", "--ruta-config", str(config)])
    salida = capsys.readouterr().out
    assert rc == 0, salida
    assert "Resultado: verde" in salida
    assert "mcp_auto_approve" in salida
    assert config.read_text(encoding="utf-8")  # --check no deja el archivo vacio


def test_check_mcp_ausente_devuelve_hallazgo_nombrado(tmp_path, capsys, python_falso):
    config = tmp_path / "cline_mcp_settings.json"
    config.write_text(json.dumps({"mcpServers": {"otro-mcp": {"command": "node"}}}), encoding="utf-8")
    rc = despliegue_ambiente._main(["--check", "--ruta-config", str(config)])
    salida = capsys.readouterr().out
    assert rc != 0
    assert "mcp_entrada" in salida
    assert NOMBRE in salida
    # solo lectura: el archivo queda intacto
    assert json.loads(config.read_text(encoding="utf-8")) == {"mcpServers": {"otro-mcp": {"command": "node"}}}


def test_check_sin_archivo_de_config(tmp_path, capsys, python_falso):
    rc = despliegue_ambiente._main(["--check", "--ruta-config", str(tmp_path / "no_existe.json")])
    salida = capsys.readouterr().out
    assert rc != 0
    assert "mcp_config" in salida
    assert "ejecuta --aplicar" in salida


def test_check_detecta_campos_incoherentes(tmp_path, capsys, python_falso):
    config = tmp_path / "cline_mcp_settings.json"
    config.write_text(
        json.dumps(
            {
                "mcpServers": {
                    NOMBRE: {
                        "command": "viejo",
                        "args": ["-m", "otro.modulo"],
                        "cwd": str(tmp_path),
                        "timeout": 30,
                        "disabled": True,
                        "autoApprove": ["estado_bolsas"],
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    rc = despliegue_ambiente._main(["--check", "--ruta-config", str(config)])
    salida = capsys.readouterr().out
    assert rc != 0
    for paso in ("mcp_command", "mcp_args", "mcp_cwd", "mcp_timeout", "mcp_disabled", "mcp_auto_approve"):
        assert paso in salida, paso



def test_aplicar_crea_y_actualiza_entrada_idempotente(tmp_path, capsys, python_falso):
    config = tmp_path / "cline_mcp_settings.json"
    config.write_text(
        json.dumps(
            {
                "otraClave": 1,
                "mcpServers": {
                    "otro-mcp": {"command": "node", "args": ["srv.js"]},
                    NOMBRE: {"command": "viejo", "autoApprove": ["estado_bolsas"]},
                },
            }
        ),
        encoding="utf-8",
    )
    rc = despliegue_ambiente._main(["--aplicar", "--ruta-config", str(config)])
    salida = capsys.readouterr().out
    assert rc == 0, salida
    assert "instalar_mcp" in salida

    datos = json.loads(config.read_text(encoding="utf-8"))
    assert datos["otraClave"] == 1
    assert datos["mcpServers"]["otro-mcp"] == {"command": "node", "args": ["srv.js"]}
    entrada = datos["mcpServers"][NOMBRE]
    assert entrada["args"] == ["-m", "src.core.mcp_despacho"]
    assert entrada["timeout"] == 1800
    assert entrada["disabled"] is False
    assert "despachar_y_esperar" in entrada["autoApprove"]

    # idempotente: segunda pasada deja el mismo contenido y sigue en verde
    rc2 = despliegue_ambiente._main(["--aplicar", "--ruta-config", str(config)])
    salida2 = capsys.readouterr().out
    assert rc2 == 0, salida2
    assert json.loads(config.read_text(encoding="utf-8")) == datos


def test_aplicar_crea_config_desde_cero(tmp_path, capsys, python_falso):
    config = tmp_path / "sub" / "cline_mcp_settings.json"
    rc = despliegue_ambiente._main(["--aplicar", "--ruta-config", str(config)])
    salida = capsys.readouterr().out
    assert rc == 0, salida
    datos = json.loads(config.read_text(encoding="utf-8"))
    assert NOMBRE in datos["mcpServers"]


def test_json_parseable_en_verde_y_en_fallo(tmp_path, capsys, python_falso):
    config = _config_coherente(tmp_path, capsys)
    rc = despliegue_ambiente._main(["--json", "--check", "--ruta-config", str(config)])
    datos = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert datos["ok"] is True
    assert isinstance(datos["pasos"], list) and datos["pasos"]
    assert all({"paso", "ok", "detalle"} <= set(paso) for paso in datos["pasos"])

    vacia = tmp_path / "vacia.json"
    vacia.write_text(json.dumps({"mcpServers": {}}), encoding="utf-8")
    rc_fallo = despliegue_ambiente._main(["--json", "--check", "--ruta-config", str(vacia)])
    datos_fallo = json.loads(capsys.readouterr().out)
    assert rc_fallo != 0
    assert datos_fallo["ok"] is False
    assert any(paso["paso"] == "mcp_entrada" and not paso["ok"] for paso in datos_fallo["pasos"])


def test_json_parseable_tras_aplicar(tmp_path, capsys, python_falso):
    config = tmp_path / "cline_mcp_settings.json"
    rc = despliegue_ambiente._main(["--json", "--aplicar", "--ruta-config", str(config)])
    datos = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert datos["ok"] is True
    nombres = [paso["paso"] for paso in datos["pasos"]]
    assert "instalar_mcp" in nombres
    assert any(nombre.startswith("check_") for nombre in nombres)


def test_sin_interprete_venv_es_fail_closed(tmp_path, monkeypatch, capsys):
    ausente = tmp_path / "no_existe.exe"
    monkeypatch.setattr(despliegue_ambiente, "ruta_python_venv", lambda: ausente)
    monkeypatch.setattr(
        despliegue_ambiente,
        "_verificar_import",
        lambda: despliegue_ambiente._paso("import_modulo", False, "sin interprete"),
    )
    config = tmp_path / "cline_mcp_settings.json"
    rc = despliegue_ambiente._main(["--aplicar", "--ruta-config", str(config)])
    salida = capsys.readouterr().out
    assert rc != 0
    assert "python_venv" in salida
    assert "instalar_mcp" in salida
    assert not config.exists()


def test_verificar_import_real_con_interprete(monkeypatch):
    monkeypatch.setattr(despliegue_ambiente, "ruta_python_venv", lambda: Path(sys.executable))
    paso = despliegue_ambiente._verificar_import()
    assert paso["paso"] == "import_modulo"
    assert paso["ok"] is True, paso["detalle"]


def test_verificar_import_reporta_fallo(monkeypatch):
    class _Proc:
        returncode = 1
        stdout = ""
        stderr = "ModuleNotFoundError: no module named 'src'\n"

    monkeypatch.setattr(despliegue_ambiente, "ruta_python_venv", lambda: Path(sys.executable))
    monkeypatch.setattr(despliegue_ambiente.subprocess, "run", lambda *a, **kw: _Proc())
    paso = despliegue_ambiente._verificar_import()
    assert paso["ok"] is False
    assert "ModuleNotFoundError" in paso["detalle"]


# --- agy: ejecutable y PATH del usuario (Task 2, 27-dic-2026) ---


def test_check_sin_agy_es_aviso_y_no_bloquea_el_resto(tmp_path, capsys, python_falso, registro_falso):
    """Sin agy el bootstrap sigue en verde: se despacha por openrouter (hallazgo informativo)."""
    config = _config_coherente(tmp_path, capsys)
    rc = despliegue_ambiente._main(["--check", "--ruta-config", str(config)])
    salida = capsys.readouterr().out
    assert rc == 0, salida
    assert "agy_exe" in salida
    assert "[AVISO] agy_exe" in salida
    assert "Avisos (no bloquean): agy_exe" in salida
    # el resto de pasos verdes se siguen reportando
    assert "mcp_auto_approve" in salida
    assert "Resultado: verde" in salida


def test_detecta_agy_no_en_path_y_lo_reconoce_cuando_esta(tmp_path, monkeypatch, registro_falso):
    esperado = _agy_falso(tmp_path, monkeypatch, registro_falso)
    directorio = str(esperado.parent)

    fuera = despliegue_ambiente._verificar_agy_en_path(lector=lambda: r"C:\Windows;C:\Otro")
    assert fuera["paso"] == "agy_en_path"
    assert fuera["ok"] is False
    assert fuera["informativo"] is True
    assert directorio in fuera["detalle"]

    dentro = despliegue_ambiente._verificar_agy_en_path(
        lector=lambda: f"C:\\Windows;{directorio.upper()};C:\\Otro"
    )
    assert dentro["ok"] is True  # mayusculas y orden no importan


def test_aplicar_anade_agy_al_path_una_sola_vez(tmp_path, monkeypatch, registro_falso):
    esperado = _agy_falso(tmp_path, monkeypatch, registro_falso)
    registro_falso["path"] = r"C:\Windows;C:\Otro"

    primero = despliegue_ambiente.aplicar_agy_en_path()
    assert primero["ok"] is True, primero["detalle"]
    assert "actualizado" in primero["detalle"]
    assert registro_falso["path"] == rf"C:\Windows;C:\Otro;{esperado.parent}"
    assert registro_falso["escrituras"] == 1

    segundo = despliegue_ambiente.aplicar_agy_en_path()
    assert segundo["ok"] is True
    assert "sin cambios" in segundo["detalle"]
    assert registro_falso["escrituras"] == 1, "la segunda pasada no debe reescribir el PATH"
    assert registro_falso["path"].count(str(esperado.parent)) == 1
    assert registro_falso["path"].startswith(r"C:\Windows;C:\Otro")  # no reordena lo existente


def test_aplicar_sin_agy_no_toca_el_path(tmp_path, capsys, python_falso, registro_falso):
    config = _config_coherente(tmp_path, capsys)
    rc = despliegue_ambiente._main(["--aplicar", "--ruta-config", str(config)])
    salida = capsys.readouterr().out
    assert rc == 0, salida
    assert "agy_path" in salida
    assert "omitido" in salida
    assert registro_falso["escrituras"] == 0


def test_agregar_al_path_es_idempotente_y_conserva_lo_previo(tmp_path, monkeypatch, registro_falso):
    esperado = _agy_falso(tmp_path, monkeypatch, registro_falso)
    directorio = str(esperado.parent)

    assert despliegue_ambiente.agregar_al_path(directorio, "") == directorio
    assert despliegue_ambiente.agregar_al_path(directorio, r"C:\Windows;") == rf"C:\Windows;{directorio}"
    assert despliegue_ambiente.agregar_al_path(directorio, rf"C:\Windows;{directorio}") == rf"C:\Windows;{directorio}"
    # la marca sin expandir cuenta como el mismo directorio (no se duplica)
    marca = "%LOCALAPPDATA%\\agy\\bin"
    assert despliegue_ambiente.directorio_en_path(directorio, rf"C:\Windows;{marca}") is True


# --- .env y rutas externas: solo lectura, sin filtrar valores ni secretos ---


def test_dotenv_ausente_y_presente_sin_filtrar_valores(tmp_path):
    secreto = "valor-super-secreto-no-filtrar-12345"
    ruta_env = tmp_path / ".env"

    ausente = despliegue_ambiente._verificar_dotenv(ruta_env=ruta_env)
    assert ausente["paso"] == "dotenv_archivo"
    assert ausente["ok"] is False
    assert ausente["informativo"] is True
    assert ".env.example" in ausente["detalle"]

    ruta_env.write_text(f"OPENROUTER_API_KEY={secreto}\n", encoding="utf-8")
    presente = despliegue_ambiente._verificar_dotenv(ruta_env=ruta_env)
    assert presente["paso"] == "dotenv_archivo"
    assert presente["ok"] is True
    assert ".env ya existe" in presente["detalle"]
    assert secreto not in presente["detalle"]


def test_rutas_externas_reporta_estado_sin_filtrar_rutas(tmp_path):
    corpus = tmp_path / "corpus_privado_no_mostrar"
    corpus.mkdir()
    inexistente = tmp_path / "ruta_faltante_no_mostrar"
    secreto = "token-telegram-no-filtrar-99999"
    ruta_env = tmp_path / ".env"
    ruta_env.write_text(
        "\n".join(
            [
                f"TELEGRAM_BOT_TOKEN={secreto}",
                f'GENEALOGIA_ROOT="{corpus}"',
                f"GENEALOGIA_REPO_DIR={inexistente}",
            ]
        ),
        encoding="utf-8",
    )

    paso = despliegue_ambiente._verificar_rutas_externas(ruta_env=ruta_env, entorno={})
    assert paso["paso"] == "rutas_externas"
    assert paso["ok"] is False
    assert paso["informativo"] is True
    assert "GENEALOGIA_ROOT=definida (existe)" in paso["detalle"]
    assert "GENEALOGIA_DIR=no definida" in paso["detalle"]
    assert "GENEALOGIA_REPO_DIR=definida (no existe)" in paso["detalle"]
    assert str(corpus) not in paso["detalle"]
    assert str(inexistente) not in paso["detalle"]
    assert secreto not in paso["detalle"]


def test_rutas_externas_verde_cuando_definidas_existen(tmp_path):
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    paso = despliegue_ambiente._verificar_rutas_externas(
        ruta_env=tmp_path / "no_existe.env",
        entorno={"GENEALOGIA_ROOT": str(corpus)},
    )
    assert paso["ok"] is True
    assert "GENEALOGIA_ROOT=definida (existe)" in paso["detalle"]
    assert str(corpus) not in paso["detalle"]
    assert "GENEALOGIA_DIR=no definida" in paso["detalle"]
    assert "GENEALOGIA_REPO_DIR=no definida" in paso["detalle"]
    assert "no definida" in paso["detalle"]


def test_check_incluye_dotenv_y_rutas_externas_sin_bloquear(tmp_path, capsys, python_falso, monkeypatch):
    monkeypatch.setattr(despliegue_ambiente, "ruta_dotenv", lambda: tmp_path / ".env")
    config = _config_coherente(tmp_path, capsys)
    rc = despliegue_ambiente._main(["--check", "--ruta-config", str(config)])
    salida = capsys.readouterr().out
    assert rc == 0, salida
    assert "[AVISO] dotenv_archivo" in salida
    assert "[AVISO] rutas_externas" in salida
    assert "Resultado: verde" in salida


# --- Copia automatica de .env desde carpeta/archivo privado externo ---


def test_aplicar_copia_env_desde_archivo(tmp_path, capsys, python_falso, monkeypatch):
    destino = tmp_path / "repo" / ".env"
    origen = tmp_path / "privado" / "mi.env"
    origen.parent.mkdir(parents=True)
    origen.write_text("DUMMY_KEY=1\nDUMMY_SECRET=valor-ficticio-no-imprimir\n", encoding="utf-8")
    monkeypatch.setattr(despliegue_ambiente, "ruta_dotenv", lambda: destino)
    monkeypatch.delenv("ECOSISTEMA_ENV_ORIGEN", raising=False)

    config = _config_coherente(tmp_path, capsys)
    rc = despliegue_ambiente._main(
        ["--aplicar", "--ruta-config", str(config), "--env-origen", str(origen)]
    )
    salida = capsys.readouterr().out
    assert rc == 0, salida
    assert destino.is_file()
    contenido = destino.read_text(encoding="utf-8")
    assert contenido.startswith(origen.read_text(encoding="utf-8"))
    assert "CLINE_CLI_PATH=" in contenido
    assert "AGY_CLI_PATH=" in contenido
    assert "env_copia" in salida
    assert "copiado" in salida
    assert "valor-ficticio-no-imprimir" not in salida
    assert "DUMMY_KEY=1" not in salida


def test_aplicar_copia_env_desde_directorio(tmp_path, capsys, python_falso, monkeypatch):
    destino = tmp_path / "repo" / ".env"
    carpeta_origen = tmp_path / "carpeta_privada"
    carpeta_origen.mkdir(parents=True)
    archivo_origen = carpeta_origen / ".env"
    archivo_origen.write_text("DUMMY_KEY=2\n", encoding="utf-8")
    monkeypatch.setattr(despliegue_ambiente, "ruta_dotenv", lambda: destino)
    monkeypatch.delenv("ECOSISTEMA_ENV_ORIGEN", raising=False)

    config = _config_coherente(tmp_path, capsys)
    rc = despliegue_ambiente._main(
        ["--aplicar", "--ruta-config", str(config), "--env-origen", str(carpeta_origen)]
    )
    salida = capsys.readouterr().out
    assert rc == 0, salida
    assert destino.is_file()
    contenido = destino.read_text(encoding="utf-8")
    assert contenido.startswith("DUMMY_KEY=2\n")
    assert "CLINE_CLI_PATH=" in contenido
    assert "AGY_CLI_PATH=" in contenido
    assert "copiado" in salida
    assert "DUMMY_KEY=2" not in salida


def test_aplicar_fusiona_solo_claves_faltantes_si_env_ya_existe(tmp_path, capsys, python_falso, monkeypatch):
    destino = tmp_path / "repo" / ".env"
    destino.parent.mkdir(parents=True)
    linea_existente = "# Comentario local\nDUMMY_EXISTENTE=original\nDUMMY_VACIA=\n"
    destino.write_text(linea_existente, encoding="utf-8")
    origen = tmp_path / "origen.env"
    origen.write_text(
        "DUMMY_EXISTENTE=valor_origen_ignorar\n"
        "DUMMY_VACIA=valor_origen_no_llenar\n"
        "DUMMY_KEY=nuevo_secreto\n"
        "GENEALOGIA_ROOT=D:\\OtroPC\\Root\n"
        "GENEALOGIA_DIR=\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(despliegue_ambiente, "ruta_dotenv", lambda: destino)
    monkeypatch.delenv("ECOSISTEMA_ENV_ORIGEN", raising=False)

    config = _config_coherente(tmp_path, capsys)
    rc = despliegue_ambiente._main(
        ["--aplicar", "--ruta-config", str(config), "--env-origen", str(origen)]
    )
    salida = capsys.readouterr().out
    assert rc == 0, salida
    contenido = destino.read_text(encoding="utf-8")
    assert contenido.startswith(linea_existente)
    assert "DUMMY_EXISTENTE=original" in contenido
    assert "DUMMY_VACIA=\n" in contenido
    assert "DUMMY_KEY=nuevo_secreto\n" in contenido
    assert "GENEALOGIA_ROOT" not in contenido
    assert "GENEALOGIA_DIR" not in contenido
    assert ".env ya existe" in salida
    assert "DUMMY_KEY" in salida
    assert "GENEALOGIA_ROOT" in salida
    # Nunca imprime valores ni rutas ajenas
    for prohibido in ("original", "valor_origen_ignorar", "valor_origen_no_llenar", "nuevo_secreto", "D:\\OtroPC"):
        assert prohibido not in salida


def test_aplicar_sin_claves_faltantes_no_reescribe_env(tmp_path, capsys, python_falso, monkeypatch):
    import os

    destino = tmp_path / "repo" / ".env"
    destino.parent.mkdir(parents=True)
    contenido_inicial = (
        "DUMMY_EXISTENTE=original\n"
        "DUMMY_VACIA=\n"
        "CLINE_CLI_PATH=%LOCALAPPDATA%\\Cline\\cline-cli.exe\n"
        "AGY_CLI_PATH=%LOCALAPPDATA%\\agy\\bin\\agy.exe\n"
    )
    destino.write_text(contenido_inicial, encoding="utf-8")
    os.utime(destino, (1700000000, 1700000000))
    mtime_antes = destino.stat().st_mtime_ns
    origen = tmp_path / "origen.env"
    origen.write_text("DUMMY_EXISTENTE=otro\nDUMMY_VACIA=lleno\n", encoding="utf-8")
    monkeypatch.setattr(despliegue_ambiente, "ruta_dotenv", lambda: destino)
    monkeypatch.delenv("ECOSISTEMA_ENV_ORIGEN", raising=False)

    config = _config_coherente(tmp_path, capsys)
    rc = despliegue_ambiente._main(
        ["--aplicar", "--ruta-config", str(config), "--env-origen", str(origen)]
    )
    salida = capsys.readouterr().out
    assert rc == 0, salida
    assert destino.stat().st_mtime_ns == mtime_antes
    assert destino.read_text(encoding="utf-8") == contenido_inicial
    assert ".env ya existe" in salida
    assert "sin claves faltantes" in salida
    assert "original" not in salida
    assert "otro" not in salida
    assert "lleno" not in salida


def test_check_env_origen_con_env_existente_reporta_faltantes_sin_valores(
    tmp_path, capsys, python_falso, monkeypatch
):
    destino = tmp_path / "repo" / ".env"
    destino.parent.mkdir(parents=True)
    destino.write_text("DUMMY_A=local_val\nDUMMY_VACIA=\n", encoding="utf-8")
    origen = tmp_path / "origen.env"
    origen.write_text(
        "DUMMY_A=origen_val\nDUMMY_VACIA=no_copiar\nDUMMY_FALTANTE=secreto_999\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(despliegue_ambiente, "ruta_dotenv", lambda: destino)
    monkeypatch.delenv("ECOSISTEMA_ENV_ORIGEN", raising=False)

    config = _config_coherente(tmp_path, capsys)
    rc = despliegue_ambiente._main(
        ["--check", "--ruta-config", str(config), "--env-origen", str(origen)]
    )
    salida = capsys.readouterr().out
    assert rc == 0, salida
    assert ".env ya existe" in salida
    assert "DUMMY_FALTANTE" in salida
    assert "secreto_999" not in salida
    assert "local_val" not in salida
    assert "origen_val" not in salida
    # Solo lectura: el archivo no se modifico
    assert destino.read_text(encoding="utf-8") == "DUMMY_A=local_val\nDUMMY_VACIA=\n"


def test_aplicar_forzar_env_sobrescribe_destino(tmp_path, capsys, python_falso, monkeypatch):
    destino = tmp_path / "repo" / ".env"
    destino.parent.mkdir(parents=True)
    destino.write_text("DUMMY_EXISTENTE=original\n", encoding="utf-8")
    origen = tmp_path / "origen.env"
    origen.write_text("DUMMY_KEY=reemplazo\n", encoding="utf-8")
    monkeypatch.setattr(despliegue_ambiente, "ruta_dotenv", lambda: destino)
    monkeypatch.delenv("ECOSISTEMA_ENV_ORIGEN", raising=False)

    config = _config_coherente(tmp_path, capsys)
    rc = despliegue_ambiente._main(
        ["--aplicar", "--ruta-config", str(config), "--env-origen", str(origen), "--forzar-env"]
    )
    salida = capsys.readouterr().out
    assert rc == 0, salida
    contenido = destino.read_text(encoding="utf-8")
    assert contenido.startswith("DUMMY_KEY=reemplazo\n")
    assert "CLINE_CLI_PATH=" in contenido
    assert "AGY_CLI_PATH=" in contenido
    assert "sobrescrito" in salida
    assert "original" not in salida
    assert "reemplazo" not in salida


def test_env_origen_inexistente_manejado_limpiamente(tmp_path, capsys, python_falso, monkeypatch):
    destino = tmp_path / "repo" / ".env"
    inexistente = tmp_path / "no_existe" / ".env"
    monkeypatch.setattr(despliegue_ambiente, "ruta_dotenv", lambda: destino)
    monkeypatch.delenv("ECOSISTEMA_ENV_ORIGEN", raising=False)

    config = _config_coherente(tmp_path, capsys)
    rc_check = despliegue_ambiente._main(
        ["--check", "--ruta-config", str(config), "--env-origen", str(inexistente)]
    )
    salida_check = capsys.readouterr().out
    assert rc_check == 0, salida_check
    assert "env_origen" in salida_check
    assert "no encontrado" in salida_check

    rc_aplicar = despliegue_ambiente._main(
        ["--aplicar", "--ruta-config", str(config), "--env-origen", str(inexistente)]
    )
    salida_aplicar = capsys.readouterr().out
    assert rc_aplicar == 0, salida_aplicar
    assert "env_copia" in salida_aplicar
    assert "origen no encontrado" in salida_aplicar
    assert not destino.exists()


def test_env_origen_respaldo_variable_entorno(tmp_path, capsys, python_falso, monkeypatch):
    destino = tmp_path / "repo" / ".env"
    carpeta_origen = tmp_path / "drive_privado"
    carpeta_origen.mkdir(parents=True)
    (carpeta_origen / ".env").write_text("DUMMY_KEY=desde-env\n", encoding="utf-8")
    monkeypatch.setattr(despliegue_ambiente, "ruta_dotenv", lambda: destino)
    monkeypatch.setenv("ECOSISTEMA_ENV_ORIGEN", str(carpeta_origen))

    config = _config_coherente(tmp_path, capsys)
    rc_check = despliegue_ambiente._main(["--check", "--ruta-config", str(config)])
    salida_check = capsys.readouterr().out
    assert rc_check == 0, salida_check
    assert "env_origen" in salida_check
    assert "alcanzable" in salida_check
    assert "desde-env" not in salida_check

    rc_aplicar = despliegue_ambiente._main(["--aplicar", "--ruta-config", str(config)])
    salida_aplicar = capsys.readouterr().out
    assert rc_aplicar == 0, salida_aplicar
    contenido = destino.read_text(encoding="utf-8")
    assert contenido.startswith("DUMMY_KEY=desde-env\n")
    assert "CLINE_CLI_PATH=" in contenido
    assert "AGY_CLI_PATH=" in contenido
    assert "copiado" in salida_aplicar
    assert "desde-env" not in salida_aplicar
    assert str(carpeta_origen) not in salida_aplicar


# --- Rutas portables de las CLI en .env (agrega solo las claves faltantes) ---


def test_aplicar_agrega_rutas_cli_faltantes_sin_sobrescribir_ni_imprimir(
    tmp_path, capsys, python_falso, monkeypatch
):
    destino = tmp_path / "repo" / ".env"
    destino.parent.mkdir(parents=True)
    contenido_inicial = (
        "CLINE_CLI_PATH=C:\\OtraPC\\cline-cli.exe\nOPENROUTER_API_KEY=llave_ficticia_777\n"
    )
    destino.write_text(contenido_inicial, encoding="utf-8")
    monkeypatch.setattr(despliegue_ambiente, "ruta_dotenv", lambda: destino)
    monkeypatch.delenv("ECOSISTEMA_ENV_ORIGEN", raising=False)

    config = _config_coherente(tmp_path, capsys)
    rc = despliegue_ambiente._main(["--aplicar", "--ruta-config", str(config)])
    salida = capsys.readouterr().out
    assert rc == 0, salida
    contenido = destino.read_text(encoding="utf-8")
    assert contenido.startswith(contenido_inicial)  # no sobrescribe lo existente
    assert contenido.count("CLINE_CLI_PATH=") == 1
    assert "CLINE_CLI_PATH=C:\\OtraPC\\cline-cli.exe" in contenido
    assert "AGY_CLI_PATH=%LOCALAPPDATA%\\agy\\bin\\agy.exe" in contenido
    assert "env_rutas_cli" in salida
    assert "AGY_CLI_PATH" in salida
    assert "C:\\OtraPC" not in salida
    assert "llave_ficticia_777" not in salida

    # Idempotente: la segunda pasada no reescribe el archivo.
    mtime = destino.stat().st_mtime_ns
    segundo = despliegue_ambiente.aplicar_rutas_cli_env(ruta_env=destino)
    assert segundo["ok"] is True
    assert "omitido" in segundo["detalle"]
    assert destino.stat().st_mtime_ns == mtime
    assert destino.read_text(encoding="utf-8") == contenido


def test_aplicar_rutas_cli_no_crea_env_desde_cero(tmp_path):
    destino = tmp_path / "sin_env" / ".env"
    paso = despliegue_ambiente.aplicar_rutas_cli_env(ruta_env=destino)
    assert paso["paso"] == "env_rutas_cli"
    assert paso["ok"] is False
    assert paso["informativo"] is True
    assert "no se crea" in paso["detalle"]
    assert not destino.exists()


def test_check_rutas_cli_informa_faltantes_sin_escribir(
    tmp_path, capsys, python_falso, monkeypatch
):
    destino = tmp_path / "repo" / ".env"
    destino.parent.mkdir(parents=True)
    contenido_inicial = "OPENROUTER_API_KEY=llave_ficticia_888\n"
    destino.write_text(contenido_inicial, encoding="utf-8")
    monkeypatch.setattr(despliegue_ambiente, "ruta_dotenv", lambda: destino)
    monkeypatch.delenv("ECOSISTEMA_ENV_ORIGEN", raising=False)

    config = _config_coherente(tmp_path, capsys)
    rc = despliegue_ambiente._main(["--check", "--ruta-config", str(config)])
    salida = capsys.readouterr().out
    assert rc == 0, salida
    assert "env_rutas_cli" in salida
    assert "CLINE_CLI_PATH" in salida and "AGY_CLI_PATH" in salida
    assert "llave_ficticia_888" not in salida
    assert destino.read_text(encoding="utf-8") == contenido_inicial  # --check no escribe


# --- autoApprove (4 tools), archivos_cline y preservacion de rutas locales ---


def test_check_falla_si_falta_alguna_de_las_4_tools_auto_approve(tmp_path, capsys, python_falso):
    config = _config_coherente(tmp_path, capsys)
    datos = json.loads(config.read_text(encoding="utf-8"))
    datos["mcpServers"][NOMBRE]["autoApprove"] = ["estado_bolsas", "despachar_y_esperar"]
    config.write_text(json.dumps(datos), encoding="utf-8")

    rc = despliegue_ambiente._main(["--check", "--ruta-config", str(config)])
    salida = capsys.readouterr().out
    assert rc != 0
    assert "mcp_auto_approve" in salida
    assert "despachar_async" in salida
    assert "estado_despacho" in salida


def test_aplicar_asegura_4_tools_auto_approve_y_preserva_extras(tmp_path, capsys, python_falso):
    config = tmp_path / "cline_mcp_settings.json"
    config.write_text(
        json.dumps(
            {
                "mcpServers": {
                    NOMBRE: {
                        "command": "viejo",
                        "autoApprove": ["mi_tool_personalizada", "estado_bolsas"],
                    }
                }
            }
        ),
        encoding="utf-8",
    )

    rc = despliegue_ambiente._main(["--aplicar", "--ruta-config", str(config)])
    salida = capsys.readouterr().out
    assert rc == 0, salida
    datos = json.loads(config.read_text(encoding="utf-8"))
    auto = datos["mcpServers"][NOMBRE]["autoApprove"]
    assert "mi_tool_personalizada" in auto
    for tool in despliegue_ambiente.HERRAMIENTAS_AUTO_APPROVE:
        assert tool in auto, tool


def test_archivos_cline_completo_y_faltantes_informativo(tmp_path):
    raiz = tmp_path / "repo_cline"
    raiz.mkdir()

    incompleto = despliegue_ambiente._verificar_archivos_cline(raiz=raiz)
    assert incompleto["paso"] == "archivos_cline"
    assert incompleto["ok"] is False
    assert incompleto["informativo"] is True
    for nombre in (".clinerules", ".clineignore", ".cline/rules/", ".cline/hooks/PreToolUse.py"):
        assert nombre in incompleto["detalle"], nombre

    (raiz / ".clinerules").write_text("", encoding="utf-8")
    (raiz / ".clineignore").write_text("", encoding="utf-8")
    (raiz / ".cline" / "rules").mkdir(parents=True)
    (raiz / ".cline" / "hooks").mkdir(parents=True)
    (raiz / ".cline" / "hooks" / "PreToolUse.py").write_text("", encoding="utf-8")

    completo = despliegue_ambiente._verificar_archivos_cline(raiz=raiz)
    assert completo["paso"] == "archivos_cline"
    assert completo["ok"] is True
    assert completo["informativo"] is True


def test_aplicar_env_forzar_preserva_rutas_locales_vacias_en_origen(tmp_path):
    destino = tmp_path / "repo" / ".env"
    destino.parent.mkdir(parents=True)
    destino.write_text(
        "OPENROUTER_API_KEY=llave_vieja\n"
        "GENEALOGIA_ROOT=C:\\Local\\Root\n"
        "GENEALOGIA_DIR=C:\\Local\\Dir\n"
        "GENEALOGIA_REPO_DIR=C:\\Local\\Repo\n",
        encoding="utf-8",
    )
    origen = tmp_path / "drive" / ".env"
    origen.parent.mkdir(parents=True)
    origen.write_text(
        "OPENROUTER_API_KEY=llave_nueva_secreta\n"
        "GENEALOGIA_ROOT=\n"
        "GENEALOGIA_DIR=C:\\Origen\\Dir\n"
        "GDRIVEAPIJSON=dummy_json_val\n",
        encoding="utf-8",
    )

    paso = despliegue_ambiente.aplicar_env_origen(origen, destino=destino, forzar=True)
    assert paso["ok"] is True
    assert "sobrescrito" in paso["detalle"]
    assert "GENEALOGIA_ROOT" in paso["detalle"]
    assert "GENEALOGIA_REPO_DIR" in paso["detalle"]
    assert "GENEALOGIA_DIR" not in paso["detalle"]
    # Nunca imprime valores ni rutas
    for prohibido in ("llave_nueva_secreta", "llave_vieja", "dummy_json_val", "C:\\Local\\Root", "C:\\Local\\Repo"):
        assert prohibido not in paso["detalle"]

    contenido = destino.read_text(encoding="utf-8")
    assert "OPENROUTER_API_KEY=llave_nueva_secreta" in contenido
    assert "GENEALOGIA_ROOT=C:\\Local\\Root" in contenido
    assert "GENEALOGIA_DIR=C:\\Origen\\Dir" in contenido
    assert "GENEALOGIA_REPO_DIR=C:\\Local\\Repo" in contenido
    assert "GDRIVEAPIJSON=dummy_json_val" in contenido


# --- Bot de Telegram: claves en .env y tarea programada EcosistemaBuzonOrdenes (mockeada) ---


def test_telegram_env_reporta_estados_sin_filtrar_valores(tmp_path):
    ruta_env = tmp_path / ".env"
    secreto_token = "123456:ABC-secreto-telegram-no-filtrar"
    secreto_chat = "987654321"
    ruta_env.write_text(
        f"TELEGRAM_BOT_TOKEN={secreto_token}\nTELEGRAM_CHAT_ID=\n",
        encoding="utf-8",
    )
    paso = despliegue_ambiente._verificar_telegram_env(ruta_env=ruta_env, entorno={})
    assert paso["paso"] == "telegram_env"
    assert paso["ok"] is False
    assert paso["informativo"] is True
    assert "TELEGRAM_BOT_TOKEN=definida" in paso["detalle"]
    assert "TELEGRAM_CHAT_ID=vacia" in paso["detalle"]
    assert secreto_token not in paso["detalle"]

    ruta_env.write_text(
        f"TELEGRAM_BOT_TOKEN={secreto_token}\nTELEGRAM_CHAT_ID={secreto_chat}\n",
        encoding="utf-8",
    )
    paso_ok = despliegue_ambiente._verificar_telegram_env(ruta_env=ruta_env, entorno={})
    assert paso_ok["ok"] is True
    assert "TELEGRAM_BOT_TOKEN=definida" in paso_ok["detalle"]
    assert "TELEGRAM_CHAT_ID=definida" in paso_ok["detalle"]
    assert secreto_token not in paso_ok["detalle"]
    assert secreto_chat not in paso_ok["detalle"]

    paso_ausente = despliegue_ambiente._verificar_telegram_env(
        ruta_env=tmp_path / "no_existe.env", entorno={}
    )
    assert paso_ausente["ok"] is False
    assert "TELEGRAM_BOT_TOKEN=no definida" in paso_ausente["detalle"]
    assert "TELEGRAM_CHAT_ID=no definida" in paso_ausente["detalle"]


def test_verificar_tarea_buzon_estados_mockeados():
    class _Proc:
        def __init__(self, rc: int, stdout: str = "", stderr: str = ""):
            self.returncode = rc
            self.stdout = stdout
            self.stderr = stderr

    real_verificar = _REAL_VERIFICAR_TAREA_BUZON

    p_no_win = real_verificar(es_windows=False)
    assert p_no_win["paso"] == "tarea_buzon_telegram"
    assert p_no_win["ok"] is True
    assert p_no_win["informativo"] is True
    assert "fuera de Windows" in p_no_win["detalle"]

    p_no_existe = real_verificar(es_windows=True, runner=lambda *a, **kw: _Proc(0, "NO_EXISTE\n"))
    assert p_no_existe["ok"] is False
    assert "no existe" in p_no_existe["detalle"]

    p_running = real_verificar(es_windows=True, runner=lambda *a, **kw: _Proc(0, "ESTADO:Running\n"))
    assert p_running["ok"] is True
    assert "corriendo" in p_running["detalle"]

    p_ready = real_verificar(es_windows=True, runner=lambda *a, **kw: _Proc(0, "ESTADO:Ready\n"))
    assert p_ready["ok"] is True
    assert "detenida" in p_ready["detalle"]

    p_disabled = real_verificar(es_windows=True, runner=lambda *a, **kw: _Proc(0, "ESTADO:Disabled\n"))
    assert p_disabled["ok"] is False
    assert "deshabilitada" in p_disabled["detalle"]


def test_aplicar_tarea_buzon_crear_actualizar_y_fuera_de_windows(tmp_path):
    class _Proc:
        def __init__(self, rc: int, stdout: str = "", stderr: str = ""):
            self.returncode = rc
            self.stdout = stdout
            self.stderr = stderr

    py_falso = tmp_path / ".venv" / "Scripts" / "python.exe"
    py_falso.parent.mkdir(parents=True)
    py_falso.write_text("", encoding="utf-8")

    # Fuera de Windows: informativo
    p_no_win = despliegue_ambiente.aplicar_tarea_buzon(
        raiz=tmp_path, ruta_python=py_falso, es_windows=False
    )
    assert p_no_win["ok"] is False
    assert p_no_win["informativo"] is True
    assert "Windows" in p_no_win["detalle"]

    # Sin interprete venv: fail-closed
    p_sin_py = despliegue_ambiente.aplicar_tarea_buzon(
        raiz=tmp_path, ruta_python=tmp_path / "no_existe.exe", es_windows=True
    )
    assert p_sin_py["ok"] is False
    assert "fail-closed" in p_sin_py["detalle"]

    comandos_recibidos: list[list[str]] = []

    def _runner_crear(cmd, **kw):
        comandos_recibidos.append(cmd)
        return _Proc(0, "CREADA\n")

    p_creada = despliegue_ambiente.aplicar_tarea_buzon(
        raiz=tmp_path, ruta_python=py_falso, es_windows=True, runner=_runner_crear
    )
    assert p_creada["ok"] is True
    assert "registrada e iniciada" in p_creada["detalle"]
    assert "sin trigger de inicio de sesion" in p_creada["detalle"]
    assert len(comandos_recibidos) == 1
    script_ps = comandos_recibidos[0][-1]
    assert "EcosistemaBuzonOrdenes" in script_ps
    assert "-NoProfile -WindowStyle Hidden -Command" in script_ps
    assert "src.core.buzon_ordenes iniciar" in script_ps
    assert "AtLogOn" not in script_ps
    assert "-AtLogOn" not in script_ps
    assert "-Trigger" not in script_ps
    assert "Start-ScheduledTask" in script_ps
    assert "-LogonType Interactive" in script_ps
    assert "-WorkingDirectory $repo" in script_ps

    p_actualizada = despliegue_ambiente.aplicar_tarea_buzon(
        raiz=tmp_path,
        ruta_python=py_falso,
        es_windows=True,
        runner=lambda *a, **kw: _Proc(0, "ACTUALIZADA\n"),
    )
    assert p_actualizada["ok"] is True
    assert "actualizada y reiniciada" in p_actualizada["detalle"]
    assert "sin trigger de inicio de sesion" in p_actualizada["detalle"]


def test_con_bot_telegram_requiere_aplicar_y_es_opt_in(tmp_path, capsys, python_falso, monkeypatch):
    with pytest.raises(SystemExit) as exc:
        despliegue_ambiente._main(["--check", "--con-bot-telegram"])
    assert exc.value.code == 2

    llamadas: list[int] = []
    monkeypatch.setattr(
        despliegue_ambiente,
        "aplicar_tarea_buzon",
        lambda **_kw: (llamadas.append(1) or despliegue_ambiente._paso("tarea_buzon_telegram", True, "stub")),
    )

    config = _config_coherente(tmp_path, capsys)
    rc_sin = despliegue_ambiente._main(["--aplicar", "--ruta-config", str(config)])
    assert rc_sin == 0
    assert llamadas == []

    rc_con = despliegue_ambiente._main(["--aplicar", "--con-bot-telegram", "--ruta-config", str(config)])
    assert rc_con == 0
    assert llamadas == [1]


# --- Repo privado genealogia-familiar (opt-in --con-genealogia, todo mockeado) ---


class _ProcFalso:
    def __init__(self, rc: int = 0, stdout: str = "", stderr: str = ""):
        self.returncode = rc
        self.stdout = stdout
        self.stderr = stderr


def test_genealogia_clona_si_falta_y_escribe_env_sin_requirements(tmp_path):
    destino = tmp_path / "genealogia-familiar"
    ruta_env = tmp_path / ".env"
    secreto = "llave-privada-no-mostrar-98765"
    ruta_env.write_text(f"OPENROUTER_API_KEY={secreto}\n", encoding="utf-8")
    comandos: list[list[str]] = []

    def _runner(cmd, **kw):
        comandos.append(cmd)
        if cmd[:2] == ["git", "clone"]:
            destino.mkdir(parents=True)
            (destino / ".git").mkdir()
        return _ProcFalso(0)

    pasos = despliegue_ambiente.aplicar_genealogia_repo(
        destino=destino, ruta_env=ruta_env, runner=_runner
    )
    por_nombre = {p["paso"]: p for p in pasos}
    assert comandos == [
        ["git", "clone", despliegue_ambiente.GENEALOGIA_REPO_URL, str(destino)]
    ]
    assert por_nombre["genealogia_repo"]["ok"] is True
    assert "clonado" in por_nombre["genealogia_repo"]["detalle"]
    assert por_nombre["genealogia_venv"]["ok"] is True
    assert por_nombre["genealogia_venv"]["informativo"] is True
    assert "sin dependencias declaradas" in por_nombre["genealogia_venv"]["detalle"]
    assert not (destino / ".venv").exists()
    assert por_nombre["genealogia_env"]["ok"] is True
    assert secreto not in por_nombre["genealogia_env"]["detalle"]

    contenido = ruta_env.read_text(encoding="utf-8")
    assert f"OPENROUTER_API_KEY={secreto}\n" in contenido
    assert f"GENEALOGIA_REPO_DIR={destino}\n" in contenido


def test_genealogia_pull_ff_only_si_existe_y_es_idempotente(tmp_path):
    destino = tmp_path / "genealogia-familiar"
    (destino / ".git").mkdir(parents=True)
    ruta_env = tmp_path / ".env"
    ruta_env.write_text(f"GENEALOGIA_REPO_DIR={destino}\n", encoding="utf-8")
    comandos: list[list[str]] = []

    def _runner(cmd, **kw):
        comandos.append(cmd)
        return _ProcFalso(0, "")

    pasos1 = despliegue_ambiente.aplicar_genealogia_repo(
        destino=destino, ruta_env=ruta_env, runner=_runner
    )
    pasos2 = despliegue_ambiente.aplicar_genealogia_repo(
        destino=destino, ruta_env=ruta_env, runner=_runner
    )
    assert comandos == [
        ["git", "-C", str(destino), "status", "--porcelain"],
        ["git", "-C", str(destino), "pull", "--ff-only"],
        ["git", "-C", str(destino), "status", "--porcelain"],
        ["git", "-C", str(destino), "pull", "--ff-only"],
    ]
    for pasos in (pasos1, pasos2):
        por_nombre = {p["paso"]: p for p in pasos}
        assert por_nombre["genealogia_repo"]["ok"] is True
        assert "pull --ff-only" in por_nombre["genealogia_repo"]["detalle"]
        assert por_nombre["genealogia_env"]["ok"] is True
        assert "sin cambios" in por_nombre["genealogia_env"]["detalle"]
    assert ruta_env.read_text(encoding="utf-8") == f"GENEALOGIA_REPO_DIR={destino}\n"


def test_genealogia_no_pisa_cambios_locales_ni_borra_dir_no_git(tmp_path):
    # Caso 1: repo git con cambios locales -> no hace pull ni toca nada
    destino_sucio = tmp_path / "repo_sucio"
    (destino_sucio / ".git").mkdir(parents=True)
    ruta_env = tmp_path / ".env"
    ruta_env.write_text("OTRA_CLAVE=valor_secreto\n", encoding="utf-8")
    comandos: list[list[str]] = []

    def _runner_sucio(cmd, **kw):
        comandos.append(cmd)
        return _ProcFalso(0, " M script.py\n")

    pasos = despliegue_ambiente.aplicar_genealogia_repo(
        destino=destino_sucio, ruta_env=ruta_env, runner=_runner_sucio
    )
    assert len(pasos) == 1
    assert pasos[0]["paso"] == "genealogia_repo"
    assert pasos[0]["ok"] is False
    assert "cambios locales" in pasos[0]["detalle"]
    assert comandos == [["git", "-C", str(destino_sucio), "status", "--porcelain"]]
    assert ruta_env.read_text(encoding="utf-8") == "OTRA_CLAVE=valor_secreto\n"

    # Caso 2: carpeta existente que no es repo git -> no borra ni toca nada
    destino_no_git = tmp_path / "no_git"
    destino_no_git.mkdir()
    archivo = destino_no_git / "conservar.txt"
    archivo.write_text("intacto", encoding="utf-8")
    pasos_no_git = despliegue_ambiente.aplicar_genealogia_repo(
        destino=destino_no_git, ruta_env=ruta_env, runner=_runner_sucio
    )
    assert len(pasos_no_git) == 1
    assert pasos_no_git[0]["ok"] is False
    assert "no es un repositorio git" in pasos_no_git[0]["detalle"]
    assert archivo.read_text(encoding="utf-8") == "intacto"

    # Caso 3: pull --ff-only falla (no fast-forward) -> reporta hallazgo sin reset/force
    comandos_ff: list[list[str]] = []

    def _runner_ff_fallo(cmd, **kw):
        comandos_ff.append(cmd)
        if "pull" in cmd:
            return _ProcFalso(128, "", "fatal: Not possible to fast-forward, aborting.")
        return _ProcFalso(0, "")

    pasos_ff = despliegue_ambiente.aplicar_genealogia_repo(
        destino=destino_sucio, ruta_env=ruta_env, runner=_runner_ff_fallo
    )
    assert len(pasos_ff) == 1
    assert pasos_ff[0]["ok"] is False
    assert "pull --ff-only fallo" in pasos_ff[0]["detalle"]
    assert not any("reset" in c or "--force" in c for c in comandos_ff)


def test_genealogia_env_no_sobrescribe_y_completa_si_vacia_o_falta(tmp_path):
    destino = tmp_path / "genealogia-familiar"
    otro_destino = tmp_path / "otro-repo"
    secreto = "secreto-no-filtrar-55555"

    # Ya definida -> no sobrescribe
    env_definida = tmp_path / "definida.env"
    env_definida.write_text(
        f"OTRA={secreto}\nGENEALOGIA_REPO_DIR={otro_destino}\n", encoding="utf-8"
    )
    p1 = despliegue_ambiente._fijar_genealogia_repo_dir_env(destino, ruta_env=env_definida)
    assert p1["ok"] is True
    assert "sin cambios" in p1["detalle"]
    assert f"GENEALOGIA_REPO_DIR={otro_destino}" in env_definida.read_text(encoding="utf-8")
    assert secreto not in p1["detalle"]

    # Vacia -> la completa sin tocar otras claves
    env_vacia = tmp_path / "vacia.env"
    env_vacia.write_text(f"OTRA={secreto}\nGENEALOGIA_REPO_DIR=\nFINAL=1\n", encoding="utf-8")
    p2 = despliegue_ambiente._fijar_genealogia_repo_dir_env(destino, ruta_env=env_vacia)
    assert p2["ok"] is True
    assert "estaba vacia" in p2["detalle"]
    assert env_vacia.read_text(encoding="utf-8") == (
        f"OTRA={secreto}\nGENEALOGIA_REPO_DIR={destino}\nFINAL=1\n"
    )
    assert secreto not in p2["detalle"]

    # Faltante -> la agrega sin tocar otras claves
    env_falta = tmp_path / "falta.env"
    env_falta.write_text(f"OTRA={secreto}", encoding="utf-8")
    p3 = despliegue_ambiente._fijar_genealogia_repo_dir_env(destino, ruta_env=env_falta)
    assert p3["ok"] is True
    assert "agregada" in p3["detalle"]
    assert env_falta.read_text(encoding="utf-8") == f"OTRA={secreto}\nGENEALOGIA_REPO_DIR={destino}\n"
    assert secreto not in p3["detalle"]


def test_genealogia_con_requirements_crea_venv_e_instala(tmp_path):
    destino = tmp_path / "genealogia-familiar"
    (destino / ".git").mkdir(parents=True)
    req = destino / "requirements.txt"
    req.write_text("pytest==8.0.0\n", encoding="utf-8")
    ruta_env = tmp_path / ".env"
    comandos: list[list[str]] = []

    def _runner(cmd, **kw):
        comandos.append(cmd)
        return _ProcFalso(0, "")

    pasos = despliegue_ambiente.aplicar_genealogia_repo(
        destino=destino, ruta_env=ruta_env, runner=_runner
    )
    por_nombre = {p["paso"]: p for p in pasos}
    assert por_nombre["genealogia_venv"]["ok"] is True
    assert "creado" in por_nombre["genealogia_venv"]["detalle"]
    assert "requirements.txt" in por_nombre["genealogia_venv"]["detalle"]
    assert any(cmd[1:3] == ["-m", "venv"] for cmd in comandos)
    assert any(cmd[1:5] == ["-m", "pip", "install", "-r"] and cmd[5] == str(req) for cmd in comandos)

    # Segunda pasada cuando el venv ya existe: no vuelve a ejecutar `-m venv`
    venv_py = despliegue_ambiente._ruta_python_venv_destino(destino)
    venv_py.parent.mkdir(parents=True, exist_ok=True)
    venv_py.write_text("", encoding="utf-8")
    comandos.clear()
    paso_venv2 = despliegue_ambiente._preparar_venv_genealogia(destino, runner=_runner)
    assert paso_venv2["ok"] is True
    assert "existente" in paso_venv2["detalle"]
    assert not any(cmd[1:3] == ["-m", "venv"] for cmd in comandos)
    assert any(cmd[1:5] == ["-m", "pip", "install", "-r"] for cmd in comandos)


def test_genealogia_sin_flag_no_hace_nada(tmp_path, capsys, python_falso, monkeypatch):
    llamadas: list[str] = []
    monkeypatch.setattr(
        despliegue_ambiente,
        "aplicar_genealogia_repo",
        lambda **_kw: (llamadas.append("aplicar") or []),
    )
    monkeypatch.setattr(
        despliegue_ambiente,
        "_verificar_genealogia_repo",
        lambda **_kw: (llamadas.append("verificar") or []),
    )
    config = _config_coherente(tmp_path, capsys)
    rc_check = despliegue_ambiente._main(["--check", "--ruta-config", str(config)])
    rc_aplicar = despliegue_ambiente._main(["--aplicar", "--ruta-config", str(config)])
    assert rc_check == 0
    assert rc_aplicar == 0
    assert llamadas == []


def test_genealogia_check_es_solo_lectura_y_reporta_estados(tmp_path):
    destino = tmp_path / "genealogia-familiar"
    (destino / ".git").mkdir(parents=True)
    ruta_env = tmp_path / ".env"
    secreto = "token-secreto-check-11111"
    ruta_env.write_text(f"OPENROUTER_API_KEY={secreto}\nGENEALOGIA_REPO_DIR=\n", encoding="utf-8")
    comandos: list[list[str]] = []

    def _runner_atras(cmd, **kw):
        comandos.append(cmd)
        if "rev-list" in cmd:
            return _ProcFalso(0, "3\n")
        return _ProcFalso(0, "")

    pasos = despliegue_ambiente._verificar_genealogia_repo(
        destino=destino, ruta_env=ruta_env, entorno={}, runner=_runner_atras
    )
    por_nombre = {p["paso"]: p for p in pasos}
    assert por_nombre["genealogia_repo"]["ok"] is False
    assert "3 commit(s) atras" in por_nombre["genealogia_repo"]["detalle"]
    assert por_nombre["genealogia_venv"]["ok"] is True
    assert por_nombre["genealogia_venv"]["informativo"] is True
    assert por_nombre["genealogia_env"]["ok"] is False
    assert "GENEALOGIA_REPO_DIR=vacia" in por_nombre["genealogia_env"]["detalle"]
    # Solo lectura: .env no se modifico ni se filtraron secretos
    assert ruta_env.read_text(encoding="utf-8") == (
        f"OPENROUTER_API_KEY={secreto}\nGENEALOGIA_REPO_DIR=\n"
    )
    assert secreto not in json.dumps(pasos)
    # Solo lectura: ningun comando git mutante
    assert all("clone" not in c and "pull" not in c for c in comandos)

    # Flag --con-genealogia es valido con --check en CLI
    pasos_cli = despliegue_ambiente.verificar(
        ruta_config=tmp_path / "no_existe.json",
        comprobar_import=False,
        ruta_env=ruta_env,
        entorno={},
        con_genealogia=True,
        genealogia_repo_dir=destino,
        runner=lambda *a, **kw: _ProcFalso(0, ""),
    )
    nombres = {p["paso"] for p in pasos_cli}
    assert {"genealogia_repo", "genealogia_venv", "genealogia_env"} <= nombres




