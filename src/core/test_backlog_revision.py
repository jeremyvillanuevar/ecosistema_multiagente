"""Pruebas hermeticas de src.core.backlog_revision (S2.39).

Todas las pruebas usan tmp_path y dobles locales: sin red, sin LLM, sin tocar BACKLOG.md real
ni leer secretos reales.
"""

from __future__ import annotations

import ast
import json
import sys
from datetime import datetime
from pathlib import Path

from src.core import backlog_revision as br

_RAIZ_REAL = Path(__file__).resolve().parents[2]


def _crear_repo_doble(tmp_path: Path, backlog_md: str, *, estado_md: str = "") -> Path:
    (tmp_path / "BACKLOG.md").write_text(backlog_md, encoding="utf-8")
    (tmp_path / "docs" / "bitacora_cline").mkdir(parents=True, exist_ok=True)
    (tmp_path / "shared").mkdir(parents=True, exist_ok=True)
    (tmp_path / "shared" / "ESTADO_PROYECTO.md").write_text(estado_md, encoding="utf-8")
    return tmp_path


def test_solo_biblioteca_estandar():
    from src.core import tiempo_lima

    stdlib = sys.stdlib_module_names
    for ruta in (Path(br.__file__), Path(tiempo_lima.__file__)):
        tree = ast.parse(ruta.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert alias.name.split(".")[0] in stdlib, f"Import no stdlib: {alias.name}"
            elif isinstance(node, ast.ImportFrom):
                assert node.module is not None
                if ruta == Path(br.__file__) and node.module == "src.core.tiempo_lima":
                    continue
                assert node.module.split(".")[0] in stdlib, f"Import no stdlib: {node.module}"


def test_parseo_de_filas_en_tablas_de_3_y_4_columnas():
    md = """# BACKLOG

## Bloques A-E
| Bloque | Estado | Evidencia |
| :--- | :--- | :--- |
| A · seguridad | **cerrado** | `docs/bitacora_cline/19_gates.md` |

## Pendientes abiertos
| ID | Qué | Estado | Evidencia / hallazgo |
| :--- | :--- | :--- | :--- |
| F3 | Modelos por rol | **propuesta lista** | `docs/propuesta_f3.md` |
| MENORES | Limpieza | **abierto** | `src/core/mod.py` |

## Brechas conocidas
| Brecha | Dato medido |
| :--- | :--- |
| Corte 30s | Sin ajuste oficial |
"""
    filas = br.extraer_filas_backlog(md)
    assert len(filas) == 3
    assert filas[0]["id"] == "A · seguridad"
    assert filas[0]["seccion"] == "Bloques A-E"
    assert filas[1]["id"] == "F3"
    assert filas[1]["descripcion"] == "Modelos por rol"
    assert filas[2]["estado"] == "**abierto**"


def test_detecta_evidencia_faltante_y_no_modifica_backlog(tmp_path):
    backlog_original = """## Pendientes abiertos
| ID | Qué | Estado | Evidencia / hallazgo |
| :--- | :--- | :--- | :--- |
| ITEM-OK | Algo hecho | **cerrado** | `src/core/existe.py` |
| ITEM-ROTO | Ruta rota | **cerrado** | `src/core/no_existe.py` |
| ITEM-SIN-RUTA | Cerrado sin prueba | **cerrado** | Sin rutas ni bitacora |
"""
    _crear_repo_doble(tmp_path, backlog_original)
    (tmp_path / "src" / "core").mkdir(parents=True, exist_ok=True)
    (tmp_path / "src" / "core" / "existe.py").write_text("# ok\n", encoding="utf-8")

    reporte, destino, markdown = br.ejecutar_revision(
        raiz=tmp_path, ahora=datetime(2026, 12, 16, 11, 30, 0)
    )

    assert (tmp_path / "BACKLOG.md").read_text(encoding="utf-8") == backlog_original
    assert reporte["backlog_modificado"] is False
    assert destino == tmp_path / "logs" / "backlog_revision" / "propuesta_20261216_113000.md"
    assert destino.is_file()

    por_id = {p["id"]: p for p in reporte["propuestas"]}
    assert por_id["ITEM-OK"]["sugerencia"] == "mantener"
    assert por_id["ITEM-ROTO"]["sugerencia"] == "evidencia faltante"
    assert "src/core/no_existe.py" in por_id["ITEM-ROTO"]["evidencia_encontrada"]["rutas_faltantes"]
    assert por_id["ITEM-SIN-RUTA"]["sugerencia"] == "evidencia faltante"
    assert "ITEM-ROTO" in markdown


def test_contrasta_bitacoras_estado_evals_e_idempotencia_solo_conteos(tmp_path):
    backlog_md = """## Prioridad
| ID | Qué | Estado | Evidencia / hallazgo |
| :--- | :--- | :--- | :--- |
| NAYF-99 | Tarea abierta ya terminada | **abierto** | Pendiente de revisar |
| F9-TEST | En discordia con estado | **hecho** | `docs/bitacora_cline/99_f9.md` |
"""
    estado_md = """| Tarea | Estado | Evidencia | Corridas |
| :--- | :--- | :--- | :--- |
| S2.90 NAYF-99 | Finalizado | `docs/bitacora_cline/90_nayf99.md` | |
| S2.91 F9-TEST | En curso | `docs/bitacora_cline/99_f9.md` | |
"""
    _crear_repo_doble(tmp_path, backlog_md, estado_md=estado_md)
    (tmp_path / "docs" / "bitacora_cline" / "90_nayf99.md").write_text(
        "# Encargo 90 — NAYF-99\n", encoding="utf-8"
    )
    (tmp_path / "docs" / "bitacora_cline" / "99_f9.md").write_text(
        "# Encargo 99 — F9-TEST\n", encoding="utf-8"
    )
    (tmp_path / "logs" / "evals").mkdir(parents=True, exist_ok=True)
    (tmp_path / "logs" / "evals" / "resultados_20261216_103355.json").write_text(
        json.dumps(
            {
                "cabecera": {"fecha": "2026-12-16T10:33:55"},
                "ruteo": {"aciertos": 28, "total": 28},
                "tareas": {
                    "casos": [
                        {
                            "id": "T01",
                            "consulta": "TEXTO_SECRETO_CONSULTA_NO_DEBE_SALIR",
                            "justificacion": "JUSTIFICACION_PRIVADA_NO_DEBE_SALIR",
                        }
                    ]
                },
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "logs" / "delegacion_idempotencia.jsonl").write_text(
        "\n".join(
            [
                json.dumps({"clave": "CLAVE_HASH_NO_DEBE_SALIR", "estado": "lanzado"}),
                json.dumps({"clave": "OTRA_CLAVE", "estado": "completado", "agent_id": "programador"}),
                "{linea corrupta",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    reporte, _destino, markdown = br.ejecutar_revision(raiz=tmp_path)
    por_id = {p["id"]: p for p in reporte["propuestas"]}
    assert por_id["NAYF-99"]["sugerencia"] == "proponer cerrar"
    assert por_id["F9-TEST"]["sugerencia"] == "revisar estado"

    evals = reporte["contexto_local"]["evals"]
    assert evals["n_archivos"] == 1
    assert evals["ultima_fecha"] == "2026-12-16T10:33:55"
    assert evals["archivos"][0]["n_casos"] == 1

    idem = reporte["contexto_local"]["idempotencia"]
    assert idem["total_registros"] == 2
    assert idem["por_rol_estado"]["programador"]["completado"] == 1
    assert idem["por_rol_estado"]["(sin_rol)"]["lanzado"] == 1

    assert "TEXTO_SECRETO_CONSULTA_NO_DEBE_SALIR" not in markdown
    assert "JUSTIFICACION_PRIVADA_NO_DEBE_SALIR" not in markdown
    assert "CLAVE_HASH_NO_DEBE_SALIR" not in markdown


def test_salida_redacta_secretos_y_cli_funciona(tmp_path, capsys):
    # Secretos sinteticos construidos por partes para no disparar audit_secrets.
    sk_or = "sk-or-" + "v1-" + "1234567890abcdef1234567890abcdef"
    gh_tok = "ghp_" + "AbCdEfGhIjKlMnOpQrStUvWxYz123456"
    kv_tok = "OPENROUTER_API_KEY=" + "valor_super_secreto_12345"

    backlog_md = f"""## Pendientes abiertos
| ID | Qué | Estado | Evidencia / hallazgo |
| :--- | :--- | :--- | :--- |
| SEC-1 {kv_tok} | Prueba secreta | **cerrado** ({sk_or}) | `docs/no_existe_{gh_tok}.md` |
"""
    _crear_repo_doble(tmp_path, backlog_md)
    salida_custom = tmp_path / "custom" / "prop.md"

    rc = br.main(["--dry-run", "--salida", str(salida_custom), "--json"], raiz=tmp_path)
    assert rc == 0
    stdout = capsys.readouterr().out
    md_out = salida_custom.read_text(encoding="utf-8")

    for texto in (stdout, md_out):
        assert sk_or not in texto
        assert gh_tok not in texto
        assert "valor_super_secreto_12345" not in texto
        assert "***" in texto
    datos_json = json.loads(stdout)
    assert datos_json["backlog_modificado"] is False
    assert (tmp_path / "BACKLOG.md").read_text(encoding="utf-8") == backlog_md

    # Tambien verifica el resumen en texto por stdout sin --json.
    rc_txt = br.main(["--salida", str(tmp_path / "custom" / "prop2.md")], raiz=tmp_path)
    assert rc_txt == 0
    stdout_txt = capsys.readouterr().out
    assert sk_or not in stdout_txt
    assert gh_tok not in stdout_txt
    assert "valor_super_secreto_12345" not in stdout_txt
    assert "***" in stdout_txt


def test_ignora_placeholders_url_y_dotenv_en_evidencia():
    evidencia = (
        "F7/P7 de la auditoria; ver `docs/bitacora_cline/34_c3.md#mvp`, "
        "`src/core/qa.py::bionic_health`, `.cline/hooks/PreToolUse.py`, `.github/workflows/ci.yml`, "
        "`deleg_<tag>.*`, `.env`, `https://example.com/a/b`, `logs/evals/resultados_*.json`"
    )
    rutas = br.extraer_rutas_evidencia(evidencia)
    assert rutas == [
        "docs/bitacora_cline/34_c3.md",
        "src/core/qa.py",
        ".cline/hooks/PreToolUse.py",
        ".github/workflows/ci.yml",
    ]


def test_hecho_con_nota_de_propuesta_no_propone_cerrar_y_motivo_coincide_con_estado(tmp_path):
    backlog_md = """## Prioridad
| ID | Qué | Estado | Evidencia / hallazgo |
| :--- | :--- | :--- | :--- |
| ITER-RAIZ | Tope de iteraciones | **hecho** (PR #25; propuesta de skill 36q no aplicada por redundante) | `docs/bitacora_cline/36q_iter_raiz.md` |
| EN-CURSO-REAL | Tarea realmente en curso | **en curso** | `docs/bitacora_cline/99_en_curso.md` |
| PARCIAL-1 | Parcial sin finalizar | parcial (al final) | `docs/bitacora_cline/99_parcial.md` |
| HER-NO-APLICA | Heredado cerrado | no aplica por ahora (aprobado por Jeremy 16-dic-2026) | no hay workflow |
"""
    estado_md = """| Tarea | Estado | Evidencia | Corridas |
| :--- | :--- | :--- | :--- |
| S2.35 ITER-RAIZ | Finalizado (PR #25; propuesta no aplicada) | `docs/bitacora_cline/36q_iter_raiz.md` | |
| S2.99 EN-CURSO-REAL | Finalizado | `docs/bitacora_cline/99_en_curso.md` | |
| S2.98 PARCIAL-1 | Finalizado | `docs/bitacora_cline/99_parcial.md` | |
"""
    _crear_repo_doble(tmp_path, backlog_md, estado_md=estado_md)
    for nombre in ("36q_iter_raiz.md", "99_en_curso.md", "99_parcial.md"):
        (tmp_path / "docs" / "bitacora_cline" / nombre).write_text("# bitacora\n", encoding="utf-8")

    reporte, _destino, _markdown = br.ejecutar_revision(raiz=tmp_path)
    por_id = {p["id"]: p for p in reporte["propuestas"]}

    assert por_id["ITER-RAIZ"]["sugerencia"] == "mantener"
    assert "en curso" not in por_id["ITER-RAIZ"]["motivo"].lower()

    assert por_id["EN-CURSO-REAL"]["sugerencia"] == "proponer cerrar"

    assert por_id["PARCIAL-1"]["sugerencia"] == "proponer cerrar"
    assert "en curso" not in por_id["PARCIAL-1"]["motivo"].lower()
    assert "parcial" in por_id["PARCIAL-1"]["motivo"].lower()

    assert por_id["HER-NO-APLICA"]["sugerencia"] == "mantener"
    assert "no aplica" in por_id["HER-NO-APLICA"]["motivo"].lower()

