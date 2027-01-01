"""Pruebas de las llaves de OpenRouter por proposito (S2.31, NAYF-15).

Todo es falso y hermetico: `%USERPROFILE%` monkeypatcheado a `tmp_path`, archivos de llaves de
mentira, variables falsas y un `Popen` que solo graba el comando y el entorno. Ninguna prueba lee
una llave real, lanza `cline-cli` ni toca `~/.cline`.
"""

import json
import os

import pytest

from src.core import delegacion, llaves_proposito
from src.core.delegacion import (
    construir_comando,
    entorno_hijo,
    lanzar_agente_rol,
    profundidad_actual,
)
from src.core.llaves_proposito import (
    ENV_PROPOSITO,
    PROPOSITO_DIARIO,
    PROPOSITO_PRUEBAS_JUEZ,
    ConfigLlavesError,
    LlavePropositoError,
    PropositoDesconocidoError,
    aplicar_a_comando,
    argumentos_extra,
    entorno_con_proposito,
    leer_llave,
    perfil,
    proposito_para_uso,
    resolver_proposito,
    ruta_llave,
    sin_llave,
)

# Clave de mentira armada por partes (no es un secreto ni dispara el detector del radar).
CLAVE_FALSA = "clave-" + "falsa-de-prueba-0123456789"


def _perfil_falso(tmp_path, monkeypatch, contenido=None):
    """Crea el perfil y el archivo de llaves del proposito de pruebas bajo un `%USERPROFILE%` falso."""
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.delenv(ENV_PROPOSITO, raising=False)
    perfil_dir = tmp_path / ".cline-perfiles" / "pruebas-juez"
    perfil_dir.mkdir(parents=True)
    carpeta = tmp_path / ".cline-keys"
    carpeta.mkdir()
    archivo = carpeta / "pruebas-juez.env"
    texto = f"OPENROUTER_API_KEY={CLAVE_FALSA}\n" if contenido is None else contenido
    archivo.write_text(texto, encoding="utf-8")
    return perfil_dir, archivo


def _entorno_hermetico(tmp_path, monkeypatch):
    """Ledger y logs de delegacion a `tmp_path`; sin profundidad ni proposito heredados."""
    monkeypatch.setenv("ECOSISTEMA_DELEGATION_LEDGER", str(tmp_path / "ledger.jsonl"))
    monkeypatch.setenv("ECOSISTEMA_DELEGATION_LOGS_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("ECOSISTEMA_MOTIVO_OVERRIDE", "excepcion_prueba_unitaria")
    monkeypatch.delenv("ECOSISTEMA_DELEGATION_DEPTH", raising=False)
    monkeypatch.delenv(ENV_PROPOSITO, raising=False)


class _PopenGrabador:
    """Proceso falso: termina al instante y deja que el grabador guarde cmd y entorno."""

    def __init__(self, returncode=0):
        self.pid = 4242
        self._rc = returncode
        self.returncode = None

    def wait(self, timeout=None):
        self.returncode = self._rc
        return self._rc


def _grabador(monkeypatch, returncode=0):
    """Sustituye `Popen` del runner por uno que apunta cada lanzamiento (hijo y vigilante)."""
    registro = []

    def popen(cmd, **kwargs):
        registro.append({"cmd": list(cmd), "env": dict(kwargs.get("env") or {})})
        return _PopenGrabador(returncode)

    monkeypatch.setattr("src.core.runner.subprocess.Popen", popen)
    monkeypatch.setattr("src.core.cierre.registrar_procedencia", lambda *a, **k: None)
    monkeypatch.setattr("src.core.runner.registrar_procedencia", lambda *a, **k: None)
    return registro


# --- Configuracion y resolucion del proposito ---


def test_config_declara_los_dos_propositos_y_el_mapa_de_usos(tmp_path, monkeypatch):
    _perfil_falso(tmp_path, monkeypatch)
    assert llaves_proposito.propositos_disponibles() == [PROPOSITO_DIARIO, PROPOSITO_PRUEBAS_JUEZ]
    assert proposito_para_uso("evals") == PROPOSITO_PRUEBAS_JUEZ
    assert proposito_para_uso("juez") == PROPOSITO_PRUEBAS_JUEZ
    assert proposito_para_uso("pruebas-modelos") == PROPOSITO_PRUEBAS_JUEZ
    assert proposito_para_uso("diario") == PROPOSITO_DIARIO


def test_proposito_por_defecto_es_diario(tmp_path, monkeypatch):
    _perfil_falso(tmp_path, monkeypatch)
    assert resolver_proposito() == PROPOSITO_DIARIO


def test_proposito_heredado_por_variable_de_entorno(tmp_path, monkeypatch):
    _perfil_falso(tmp_path, monkeypatch)
    monkeypatch.setenv(ENV_PROPOSITO, PROPOSITO_PRUEBAS_JUEZ)
    assert resolver_proposito() == PROPOSITO_PRUEBAS_JUEZ


def test_proposito_explicito_manda_sobre_la_variable(tmp_path, monkeypatch):
    _perfil_falso(tmp_path, monkeypatch)
    monkeypatch.setenv(ENV_PROPOSITO, PROPOSITO_PRUEBAS_JUEZ)
    assert resolver_proposito(PROPOSITO_DIARIO) == PROPOSITO_DIARIO


def test_proposito_desconocido_es_error_fail_closed(tmp_path, monkeypatch):
    _perfil_falso(tmp_path, monkeypatch)
    with pytest.raises(PropositoDesconocidoError, match="otro-proposito"):
        resolver_proposito("otro-proposito")
    with pytest.raises(PropositoDesconocidoError, match="sin-mapa"):
        proposito_para_uso("sin-mapa")


def test_config_sin_propositos_es_error(tmp_path):
    ruta = tmp_path / "config_llaves.json"
    ruta.write_text(json.dumps({"proposito_por_defecto": "diario"}), encoding="utf-8")
    with pytest.raises(ConfigLlavesError):
        llaves_proposito.cargar_config(ruta)


def test_uso_que_apunta_a_un_proposito_inexistente_es_error(tmp_path):
    ruta = tmp_path / "config_llaves.json"
    ruta.write_text(
        json.dumps(
            {
                "proposito_por_defecto": "diario",
                "usos": {"evals": "no-existe"},
                "propositos": {"diario": {"perfil": None, "archivo_llave": None}},
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(ConfigLlavesError, match="no-existe"):
        llaves_proposito.cargar_config(ruta)


# --- Rutas y lectura del archivo de llaves ---


def test_perfil_y_archivo_de_llave_salen_del_userprofile(tmp_path, monkeypatch):
    perfil_dir, archivo = _perfil_falso(tmp_path, monkeypatch)
    assert perfil(PROPOSITO_PRUEBAS_JUEZ) == perfil_dir
    assert ruta_llave(PROPOSITO_PRUEBAS_JUEZ) == archivo
    assert perfil(PROPOSITO_DIARIO) is None
    assert ruta_llave(PROPOSITO_DIARIO) is None


def test_leer_llave_del_archivo_del_proposito(tmp_path, monkeypatch):
    _perfil_falso(tmp_path, monkeypatch)
    assert leer_llave() == CLAVE_FALSA


def test_leer_llave_ignora_comentarios_y_comillas(tmp_path, monkeypatch):
    _perfil_falso(
        tmp_path,
        monkeypatch,
        contenido=f'# llave de pruebas\nOPENROUTER_API_KEY="{CLAVE_FALSA}"\n',
    )
    assert leer_llave(PROPOSITO_PRUEBAS_JUEZ) == CLAVE_FALSA


def test_archivo_de_llaves_ausente_es_error_sin_valor(tmp_path, monkeypatch):
    _perfil_falso(tmp_path, monkeypatch)
    ruta_llave(PROPOSITO_PRUEBAS_JUEZ).unlink()
    with pytest.raises(LlavePropositoError) as excinfo:
        leer_llave()
    mensaje = str(excinfo.value)
    assert PROPOSITO_PRUEBAS_JUEZ in mensaje
    assert "pruebas-juez.env" in mensaje
    assert CLAVE_FALSA not in mensaje


@pytest.mark.parametrize("contenido", ["", "\n\n", "OTRA_COSA=1\n", "OPENROUTER_API_KEY=\n"])
def test_archivo_vacio_o_sin_la_variable_es_error(tmp_path, monkeypatch, contenido):
    _perfil_falso(tmp_path, monkeypatch, contenido=contenido)
    with pytest.raises(LlavePropositoError, match="pruebas-juez"):
        leer_llave()


def test_el_proposito_diario_no_tiene_llave_por_archivo(tmp_path, monkeypatch):
    _perfil_falso(tmp_path, monkeypatch)
    with pytest.raises(LlavePropositoError, match=PROPOSITO_DIARIO):
        leer_llave(PROPOSITO_DIARIO)


# --- Comando y entorno del hijo ---


def test_proposito_diario_no_agrega_argumentos(tmp_path, monkeypatch):
    _perfil_falso(tmp_path, monkeypatch)
    cmd = ["cline-cli.exe", "--provider", "openrouter", "--model", "m", "tarea"]
    assert argumentos_extra(PROPOSITO_DIARIO) == []
    assert aplicar_a_comando(cmd, PROPOSITO_DIARIO) == cmd


def test_proposito_pruebas_juez_agrega_config_con_el_perfil(tmp_path, monkeypatch):
    perfil_dir, _archivo = _perfil_falso(tmp_path, monkeypatch)
    cmd = ["cline-cli.exe", "--provider", "openrouter", "tarea"]
    assert argumentos_extra(PROPOSITO_PRUEBAS_JUEZ) == ["--config", str(perfil_dir)]
    assert aplicar_a_comando(cmd, PROPOSITO_PRUEBAS_JUEZ) == [
        "cline-cli.exe", "--config", str(perfil_dir), "--provider", "openrouter", "tarea",
    ]


def test_entorno_diario_no_se_modifica(tmp_path, monkeypatch):
    _perfil_falso(tmp_path, monkeypatch)
    base = {"PATH": "x", "OPENROUTER_API_KEY": "otra-cosa", "CLINE_DIR": "c"}
    assert entorno_con_proposito(base, PROPOSITO_DIARIO) is base


def test_entorno_diario_quita_un_proposito_heredado(tmp_path, monkeypatch):
    _perfil_falso(tmp_path, monkeypatch)
    base = {ENV_PROPOSITO: PROPOSITO_PRUEBAS_JUEZ, "PATH": "x"}
    entorno = entorno_con_proposito(base, PROPOSITO_DIARIO)
    assert ENV_PROPOSITO not in entorno
    assert base[ENV_PROPOSITO] == PROPOSITO_PRUEBAS_JUEZ  # el original no se toca


def test_entorno_pruebas_juez_pone_llave_data_dir_y_quita_variables(tmp_path, monkeypatch):
    perfil_dir, _archivo = _perfil_falso(tmp_path, monkeypatch)
    base = {
        "PATH": "x",
        "OPENROUTER_API_KEY": "llave-vieja-del-padre",
        "CLINE_PROVIDER_SETTINGS_PATH": "ruta-vieja",
        "CLINE_DIR": "dir-viejo",
    }
    entorno = entorno_con_proposito(base, PROPOSITO_PRUEBAS_JUEZ)
    assert entorno["OPENROUTER_API_KEY"] == CLAVE_FALSA
    assert entorno["CLINE_DATA_DIR"] == str(perfil_dir / "data")
    assert "CLINE_PROVIDER_SETTINGS_PATH" not in entorno
    assert "CLINE_DIR" not in entorno
    assert entorno[ENV_PROPOSITO] == PROPOSITO_PRUEBAS_JUEZ
    # El entorno del proceso padre queda intacto (se restaura solo).
    assert base["OPENROUTER_API_KEY"] == "llave-vieja-del-padre"
    assert base["CLINE_DIR"] == "dir-viejo"


def test_entorno_pruebas_juez_sin_archivo_es_fail_closed(tmp_path, monkeypatch):
    _perfil_falso(tmp_path, monkeypatch)
    ruta_llave(PROPOSITO_PRUEBAS_JUEZ).unlink()
    with pytest.raises(LlavePropositoError):
        entorno_con_proposito({"PATH": "x"}, PROPOSITO_PRUEBAS_JUEZ)


def test_sin_llave_quita_solo_la_credencial():
    entorno = sin_llave({"OPENROUTER_API_KEY": CLAVE_FALSA, "PATH": "x"})
    assert "OPENROUTER_API_KEY" not in entorno
    assert entorno["PATH"] == "x"


# --- Despacho: regresion del proposito diario y camino de pruebas-juez ---


def test_despacho_diario_usa_el_mismo_comando_y_entorno_que_antes(tmp_path, monkeypatch):
    _perfil_falso(tmp_path, monkeypatch)
    _entorno_hermetico(tmp_path, monkeypatch)
    registro = _grabador(monkeypatch)

    resultado = lanzar_agente_rol(
        "programador", "tarea de regresion", dry_run=False, detach=True, espera=5, forzar=True
    )

    cmd_esperado, _provider, _model, _prio = construir_comando("programador", "tarea de regresion")
    assert registro[0]["cmd"] == cmd_esperado  # sin --config
    assert "--config" not in registro[0]["cmd"]
    # 31-dic-2026: el entorno del hijo ahora publica el rol (`ECOSISTEMA_ROL_ACTUAL`) para que el
    # hook `PreToolUse` aplique la matriz de fronteras; el resto del entorno no cambia.
    assert registro[0]["env"] == entorno_hijo(profundidad_actual(), rol="programador")
    assert registro[0]["env"]["ECOSISTEMA_ROL_ACTUAL"] == "programador"
    assert resultado["proposito"] == PROPOSITO_DIARIO


def test_despacho_pruebas_juez_agrega_config_y_variables(tmp_path, monkeypatch):
    perfil_dir, _archivo = _perfil_falso(tmp_path, monkeypatch)
    _entorno_hermetico(tmp_path, monkeypatch)
    monkeypatch.setenv("CLINE_DIR", "dir-viejo")
    monkeypatch.setenv("CLINE_PROVIDER_SETTINGS_PATH", "ruta-vieja")
    registro = _grabador(monkeypatch)

    resultado = lanzar_agente_rol(
        "programador",
        "tarea de pruebas",
        dry_run=False,
        detach=True,
        espera=5,
        forzar=True,
        proposito=PROPOSITO_PRUEBAS_JUEZ,
    )

    cmd = registro[0]["cmd"]
    assert cmd[1:3] == ["--config", str(perfil_dir)]
    env = registro[0]["env"]
    assert env["OPENROUTER_API_KEY"] == CLAVE_FALSA
    assert env["CLINE_DATA_DIR"] == str(perfil_dir / "data")
    assert "CLINE_DIR" not in env
    assert "CLINE_PROVIDER_SETTINGS_PATH" not in env
    assert env[ENV_PROPOSITO] == PROPOSITO_PRUEBAS_JUEZ
    assert resultado["proposito"] == PROPOSITO_PRUEBAS_JUEZ
    # El proceso padre no queda contaminado: el entorno se prepara en una copia.
    assert ENV_PROPOSITO not in os.environ


def test_el_proposito_pruebas_juez_no_llega_al_vigilante(tmp_path, monkeypatch):
    _perfil_falso(tmp_path, monkeypatch)
    _entorno_hermetico(tmp_path, monkeypatch)
    registro = _grabador(monkeypatch)

    lanzar_agente_rol(
        "programador", "tarea de pruebas", dry_run=False, detach=True, espera=5, forzar=True,
        proposito=PROPOSITO_PRUEBAS_JUEZ,
    )

    vigilante = registro[1]
    assert any("presupuesto" in parte for parte in vigilante["cmd"])
    assert "OPENROUTER_API_KEY" not in vigilante["env"]


def test_despacho_pruebas_juez_sin_archivo_no_lanza_nada(tmp_path, monkeypatch):
    _perfil_falso(tmp_path, monkeypatch)
    _entorno_hermetico(tmp_path, monkeypatch)
    ruta_llave(PROPOSITO_PRUEBAS_JUEZ).unlink()
    registro = _grabador(monkeypatch)

    with pytest.raises(LlavePropositoError) as excinfo:
        lanzar_agente_rol(
            "programador", "tarea de pruebas", dry_run=False, detach=True, espera=5, forzar=True,
            proposito=PROPOSITO_PRUEBAS_JUEZ,
        )
    assert registro == []  # fail-closed: ningun proceso
    mensaje = str(excinfo.value)
    assert PROPOSITO_PRUEBAS_JUEZ in mensaje
    assert "pruebas-juez.env" in mensaje
    assert CLAVE_FALSA not in mensaje


def test_despacho_con_proposito_desconocido_no_lanza_nada(tmp_path, monkeypatch):
    _perfil_falso(tmp_path, monkeypatch)
    _entorno_hermetico(tmp_path, monkeypatch)
    registro = _grabador(monkeypatch)

    with pytest.raises(PropositoDesconocidoError):
        lanzar_agente_rol(
            "programador", "tarea", dry_run=False, detach=True, espera=5, forzar=True,
            proposito="inventado",
        )
    assert registro == []


def test_dry_run_pruebas_juez_muestra_el_config_sin_leer_la_llave(tmp_path, monkeypatch):
    _perfil_falso(tmp_path, monkeypatch)
    _entorno_hermetico(tmp_path, monkeypatch)
    ruta_llave(PROPOSITO_PRUEBAS_JUEZ).unlink()  # el dry-run no necesita la llave

    resultado = lanzar_agente_rol(
        "programador", "tarea", dry_run=True, proposito=PROPOSITO_PRUEBAS_JUEZ
    )
    assert resultado["proposito"] == PROPOSITO_PRUEBAS_JUEZ
    assert "--config" in resultado["comando"]


def test_la_llave_no_aparece_en_resultado_ledger_ni_metadatos(tmp_path, monkeypatch, caplog):
    _perfil_falso(tmp_path, monkeypatch)
    _entorno_hermetico(tmp_path, monkeypatch)
    _grabador(monkeypatch)

    with caplog.at_level("DEBUG"):
        resultado = lanzar_agente_rol(
            "programador", "tarea de pruebas", dry_run=False, detach=True, espera=5, forzar=True,
            proposito=PROPOSITO_PRUEBAS_JUEZ,
        )

    assert CLAVE_FALSA not in json.dumps(resultado, ensure_ascii=False)
    assert CLAVE_FALSA not in caplog.text
    panel = tmp_path / "ledger.jsonl"
    assert CLAVE_FALSA not in panel.read_text(encoding="utf-8")
    for meta in (tmp_path / "logs").glob("*.meta.json"):
        assert CLAVE_FALSA not in meta.read_text(encoding="utf-8")


def test_cli_delegacion_acepta_el_flag_proposito(tmp_path, monkeypatch, capsys):
    _perfil_falso(tmp_path, monkeypatch)
    _entorno_hermetico(tmp_path, monkeypatch)

    rc = delegacion._main(
        [
            "--agent", "programador", "--task", "tarea",
            "--proposito", PROPOSITO_PRUEBAS_JUEZ, "--dry-run",
        ]
    )
    salida = capsys.readouterr()
    assert rc == 0
    datos = json.loads(salida.out[salida.out.index("{"):])
    assert datos["proposito"] == PROPOSITO_PRUEBAS_JUEZ
    assert "--config" in datos["comando"]


def test_cli_delegacion_sale_con_rc_propio_si_falta_la_llave(tmp_path, monkeypatch, capsys):
    _perfil_falso(tmp_path, monkeypatch)
    _entorno_hermetico(tmp_path, monkeypatch)
    ruta_llave(PROPOSITO_PRUEBAS_JUEZ).unlink()

    rc = delegacion._main(
        [
            "--agent", "programador", "--task", "tarea", "--proposito", PROPOSITO_PRUEBAS_JUEZ,
            "--detach", "--espera", "1", "--force",
        ]
    )
    salida = capsys.readouterr()
    assert rc == delegacion.RC_LLAVE_PROPOSITO
    assert "ERROR de llave/proposito" in salida.err
    assert CLAVE_FALSA not in salida.err


def test_cli_delegacion_rechaza_un_proposito_desconocido(tmp_path, monkeypatch, capsys):
    _perfil_falso(tmp_path, monkeypatch)
    _entorno_hermetico(tmp_path, monkeypatch)

    rc = delegacion._main(
        ["--agent", "programador", "--task", "tarea", "--proposito", "inventado", "--dry-run"]
    )
    salida = capsys.readouterr()
    assert rc == delegacion.RC_LLAVE_PROPOSITO
    assert "inventado" in salida.err
