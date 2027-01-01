"""S2.5: pruebas de las ayudas de la revision con agy y de que las reglas/el script existen."""

from pathlib import Path

from scripts import auditar_diff as ad

RAIZ = Path(__file__).resolve().parents[2]
PS1 = RAIZ / "scripts" / "revisar_con_agy.ps1"
REGLAS = RAIZ / ".cline" / "rules" / "flujo_autonomo.md"


def _clave_falsa() -> str:
    # Se arma en tiempo de ejecucion para que este archivo no contenga una clave con forma real.
    return "sk-or-v1-" + "a1b2c3d4e5" * 4


def test_detecta_clave_y_devuelve_solo_numeros_de_linea():
    texto = "def f():\n    pass\nX = '" + _clave_falsa() + "'\n"
    assert ad.lineas_con_secretos(texto) == [3]


def test_diff_limpio_no_da_hallazgos():
    assert ad.lineas_con_secretos("+def f():\n+    return 1\n") == []


def test_cli_auditar_no_imprime_el_valor(tmp_path, capsys):
    diff = tmp_path / "x.diff"
    diff.write_text("+K = '" + _clave_falsa() + "'\n", encoding="utf-8")
    assert ad.main(["auditar", str(diff)]) == 1
    salida = capsys.readouterr().out
    assert "POSIBLE SECRETO" in salida and _clave_falsa() not in salida
    limpio = tmp_path / "y.diff"
    limpio.write_text("+x = 1\n", encoding="utf-8")
    assert ad.main(["auditar", str(limpio)]) == 0


def test_diff_con_bom_se_audita(tmp_path):
    diff = tmp_path / "bom.diff"
    diff.write_text("+K = '" + _clave_falsa() + "'\n", encoding="utf-8-sig")
    assert ad.auditar_archivo(diff) == [1]


def test_genealogia_dentro_del_repo(tmp_path):
    entorno = {"GENEALOGIA_ROOT": str(tmp_path / "datos" / "genea")}
    assert ad.genealogia_dentro_del_repo(tmp_path, entorno) == "datos/genea"


def test_genealogia_fuera_del_repo_o_ausente(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    assert ad.genealogia_dentro_del_repo(repo, {"GENEALOGIA_ROOT": str(tmp_path / "otro")}) is None
    assert ad.genealogia_dentro_del_repo(repo, {}) is None


def test_genealogia_se_lee_del_env_sin_imprimirla(tmp_path, capsys):
    (tmp_path / ".env").write_text("GENEALOGIA_ROOT=" + str(tmp_path / "g2") + "\n", encoding="utf-8")
    assert ad.genealogia_dentro_del_repo(tmp_path, {}) == "g2"
    assert capsys.readouterr().out == ""


def test_script_ps1_tiene_la_ruta_validada_y_no_hace_commit_ni_push():
    texto = PS1.read_text(encoding="utf-8")
    for esperado in (
        "--mode plan",
        "--sandbox",
        "--print-timeout",
        ".env*",
        "auditar_diff",
        "Codigo = 5",
        "origin/main",
        "tiempo_lima.ps1",
        "Get-AhoraLimaIso",
        "Stopwatch",
    ):
        assert esperado in texto, esperado
    assert "Get-Date" not in texto
    assert "origin/semana2" not in texto
    assert "git push" not in texto and "git commit" not in texto


def test_reglas_del_flujo_autonomo_existen_con_las_reglas_duras():
    texto = REGLAS.read_text(encoding="utf-8")
    for esperado in (
        "revisar_con_agy.ps1",
        "audit_secrets",
        "push_rama_pc.ps1",
        "Cline (agente IA de Jeremy Villanueva)",
        "Etapa 2",
    ):
        assert esperado in texto, esperado
    assert "--force" in texto and "main" in texto  # nombradas como PROHIBIDAS
