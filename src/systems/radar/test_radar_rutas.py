"""H1: las rutas del radar deben resolverse desde el repo, no desde el CWD ni desde carpetas legacy."""
from pathlib import Path

import pytest

from src.systems.radar import (
    audit_secrets,
    etapa1_curador_bionic,
    etapa2_analista_openrouter,
    notificador_telegram,
)

RAIZ = Path(__file__).resolve().parents[3]


@pytest.mark.parametrize("modulo", [etapa1_curador_bionic, etapa2_analista_openrouter, notificador_telegram])
def test_root_es_la_raiz_del_repo(modulo):
    assert modulo.ROOT == RAIZ
    assert (modulo.ROOT / "pytest.ini").exists()
    assert modulo.DB_PATH == RAIZ / "shared" / "db" / "ecosistema.db"


def test_etapa1_usa_archivos_que_existen():
    assert etapa1_curador_bionic.RSS_CONFIG.exists()
    assert etapa1_curador_bionic.SKILL_PATH.exists()
    assert etapa1_curador_bionic.get_rss_sources()  # lista no vacia
    assert etapa1_curador_bionic.cargar_skill().strip()


def test_etapa2_reportes_en_el_radar_y_no_en_carpeta_legacy():
    assert etapa2_analista_openrouter.REPORT_DIR == RAIZ / "src" / "systems" / "radar" / "reportes"
    assert not any("sys3_radar_ia" in str(p) for p in (etapa2_analista_openrouter.REPORT_DIR,))


def test_rutas_no_dependen_del_cwd(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    assert etapa2_analista_openrouter.DB_PATH.is_absolute()
    assert etapa2_analista_openrouter.REPORT_DIR.is_absolute()
    assert etapa1_curador_bionic.RSS_CONFIG.exists()


def test_auditoria_se_ejecuta_con_cwd_en_la_raiz(monkeypatch):
    capturado = {}

    def falso_run(cmd, **kwargs):
        capturado["cwd"] = kwargs["cwd"]
        capturado["script"] = cmd[1]

        class R:
            returncode = 0
            stderr = ""

        return R()

    monkeypatch.setattr("src.systems.radar.etapa2_analista_openrouter.subprocess.run", falso_run)
    etapa2_analista_openrouter.run_security_audit()
    assert Path(capturado["cwd"]) == RAIZ
    assert Path(capturado["script"]).exists()


def test_auditoria_ignora_reportes_con_separador_de_windows():
    # En Windows str(path) usa "\\"; el filtro debe comparar en formato posix.
    from pathlib import PureWindowsPath

    ruta = PureWindowsPath("src\\systems\\radar\\reportes\\2026-11-22_x.md")
    assert any(i in ruta.as_posix() for i in audit_secrets.IGNORE_DIRS)
