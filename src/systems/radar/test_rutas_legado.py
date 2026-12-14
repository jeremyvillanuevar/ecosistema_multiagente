"""S2.3c: ninguna ruta legada 'sys3_radar_ia/' en codigo ni en SKILL.md activos."""

from pathlib import Path

_RAIZ = Path(__file__).resolve().parents[3]


def test_sin_rutas_legadas_sys3_radar_ia():
    # La etiqueta de datos "sys3_radar_ia" (sin barra) que escribe etapa1 en finops_log NO es una ruta.
    # src/core/docs/ es historico y queda fuera.
    objetivos = [
        p for p in (_RAIZ / "src").rglob("*")
        if p.suffix in {".py", ".md"} and "docs" not in p.relative_to(_RAIZ).parts and p.name != Path(__file__).name
    ]
    infractores = [
        p.relative_to(_RAIZ).as_posix()
        for p in objetivos
        if "sys3_radar_ia/" in p.read_text(encoding="utf-8", errors="ignore")
    ]
    assert infractores == [], f"Rutas legadas 'sys3_radar_ia/': {infractores}"
