"""Prueba estatica obligatoria contra llamadas directas a Bionic, OpenRouter y cline-cli.

Escanea todos los archivos `.py` bajo `src/` (excluyendo `test_*.py`) para garantizar que:
1. Bionic fue retirado sin excepciones (`localhost:1235`, `_call_bionic`, `llamar_bionic_seguro`
   y `"bionic"` usado como proveedor activo en codigo).
2. OpenRouter (`openrouter.ai` y `chat/completions`) solo existe dentro de la allowlist explicita
   y documentada (guardrail central, ultimo respaldo del radar y verificador de metadatos).
3. `cline-cli` / `_ruta_cline_cli` en codigo ejecutable solo existe dentro de la allowlist
   explicita del despachador/cascada (y dos modulos no-invocadores estrictamente documentados).

Sin red ni subprocesos: analisis puro sobre el arbol fuente + AST.
"""

from __future__ import annotations

import ast
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
SRC_DIR = RAIZ / "src"

# Allowlist explicita de archivos no-test en `src/` autorizados a referenciar `openrouter.ai`.
ALLOWLIST_OPENROUTER: dict[str, str] = {
    "src/core/guardrails_llm.py": (
        "Guardrail central LLM (unico punto de respaldo OpenRouter para llamadas chat directas)."
    ),
    "src/systems/radar/cliente_openrouter.py": (
        "Cliente LLM del radar: intenta agy primero via llamar_llm_agy_primero y cae a OpenRouter "
        "solo como ultimo respaldo."
    ),
    "src/core/procedencia_openrouter.py": (
        "Consulta de solo lectura a /api/v1/presets y /api/v1/generation (metadatos/procedencia, "
        "no invoca chat/completions)."
    ),
}

# Allowlist explicita para llamadas `chat/completions` en codigo ejecutable.
ALLOWLIST_CHAT_COMPLETIONS: dict[str, str] = {
    "src/core/guardrails_llm.py": "Guardrail central LLM (respaldo OpenRouter/DeepSeek).",
    "src/systems/radar/cliente_openrouter.py": "Ultimo respaldo OpenRouter del radar tras fallo de agy.",
}

# Allowlist explicita del despachador/cascada para `_ruta_cline_cli` y `cline-cli` en codigo.
ALLOWLIST_CLINE_CLI: dict[str, str] = {
    "src/core/bolsas_motores.py": "Orquestador multi-bolsa (respaldo Cline/OpenRouter en cascada).",
    "src/core/delegacion.py": "Fachada del despachador (reexporta _ruta_cline_cli).",
    "src/core/roles_repo.py": "Resolucion de _ruta_cline_cli y construccion de comando del despachador.",
    "src/core/runner.py": "Ejecutor de despachos con cascada y lock de workspace.",
    "src/core/sesion_raiz.py": (
        "Lanzador de sesion raiz (excluido explicitamente de Paso 5b; pendiente de evaluacion aparte)."
    ),
}

# Modulos que NO invocan `cline-cli`, con el literal exacto permitido en codigo (cualquier otro
# literal con `cline-cli` en estos archivos seguira fallando).
ALLOWLIST_CLINE_CLI_LITERALES_EXACTOS: dict[str, set[str]] = {
    "src/core/lock_workspace.py": {
        "Workspace bloqueado por concurrencia: hay otro cline-cli activo (pid_activo=",
    },
    "src/core/gen_indice_docs.py": {
        ".cline/skills/cline-cli/SKILL.md",
    },
}

_PATRONES_BIONIC_PROHIBIDOS = (
    "localhost:1235",
    "_call_bionic",
    "llamar_bionic_seguro",
)


def _archivos_fuente_src() -> list[Path]:
    """Todos los `.py` bajo `src/` excluyendo archivos de prueba (`test_*.py` y `conftest.py`)."""
    archivos = []
    for ruta in sorted(SRC_DIR.rglob("*.py")):
        if ruta.name.startswith("test_") or ruta.name == "conftest.py":
            continue
        archivos.append(ruta)
    return archivos


def _rel(ruta: Path) -> str:
    return ruta.relative_to(RAIZ).as_posix()


def _nodos_docstring(arbol: ast.AST) -> set[int]:
    """IDs de los nodos `ast.Constant` que son docstrings de modulo, clase o funcion."""
    ids: set[int] = set()
    for nodo in ast.walk(arbol):
        if (
            isinstance(nodo, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
            and nodo.body
            and isinstance(nodo.body[0], ast.Expr)
            and isinstance(nodo.body[0].value, ast.Constant)
            and isinstance(nodo.body[0].value.value, str)
        ):
            ids.add(id(nodo.body[0].value))
    return ids


def _es_literal_bionic(nodo: ast.AST | None) -> bool:
    return (
        isinstance(nodo, ast.Constant)
        and isinstance(nodo.value, str)
        and nodo.value.strip().lower() == "bionic"
    )


def detectar_bionic_en_fuente(texto: str, etiqueta: str = "<snippet>") -> list[str]:
    """Detecta referencias prohibidas a Bionic (URL, funciones retiradas o proveedor activo).

    Nota: un filtro fail-closed de exclusion (`provider != "bionic"`) usa `ast.NotEq` y NO es
    una invocacion ni declaracion de proveedor Bionic.
    """
    hallazgos: list[str] = []
    bajo = texto.lower()
    for patron in _PATRONES_BIONIC_PROHIBIDOS:
        if patron in bajo:
            hallazgos.append(f"{etiqueta}: patron Bionic prohibido '{patron}'")

    arbol = ast.parse(texto, filename=etiqueta)
    for nodo in ast.walk(arbol):
        if isinstance(nodo, ast.Compare):
            for op, comp in zip(nodo.ops, nodo.comparators, strict=False):
                # Rechaza comparaciones positivas (`== "bionic"`, `in {"bionic"}`, `is "bionic"`).
                if isinstance(op, (ast.Eq, ast.Is)) and _es_literal_bionic(comp):
                    hallazgos.append(
                        f"{etiqueta}:{nodo.lineno}: comparacion positiva con proveedor 'bionic'"
                    )
                elif (
                    isinstance(op, ast.In)
                    and isinstance(comp, (ast.Tuple, ast.List, ast.Set))
                    and any(_es_literal_bionic(elem) for elem in comp.elts)
                ):
                    hallazgos.append(
                        f"{etiqueta}:{nodo.lineno}: pertenencia a conjunto con proveedor 'bionic'"
                    )
        elif isinstance(nodo, ast.Dict):
            for valor in nodo.values:
                if _es_literal_bionic(valor):
                    hallazgos.append(
                        f"{etiqueta}:{nodo.lineno}: diccionario declara proveedor 'bionic'"
                    )
        elif isinstance(nodo, ast.keyword):
            if nodo.arg in {"provider", "proveedor", "motor"} and _es_literal_bionic(nodo.value):
                hallazgos.append(
                    f"{etiqueta}:{nodo.lineno}: argumento {nodo.arg}='bionic' prohibido"
                )
        elif isinstance(nodo, ast.Assign) and _es_literal_bionic(nodo.value):
            hallazgos.append(f"{etiqueta}:{nodo.lineno}: asignacion literal 'bionic' prohibida")
        elif isinstance(nodo, ast.AnnAssign) and _es_literal_bionic(nodo.value):
            hallazgos.append(
                f"{etiqueta}:{nodo.lineno}: asignacion anotada literal 'bionic' prohibida"
            )
    return hallazgos


def detectar_openrouter_en_fuente(texto: str, etiqueta: str = "<snippet>") -> list[str]:
    """Detecta referencias a `openrouter.ai` o literales ejecutables de `chat/completions`."""
    hallazgos: list[str] = []
    if "openrouter.ai" in texto.lower():
        hallazgos.append(f"{etiqueta}: referencia directa a 'openrouter.ai'")
    return hallazgos


def detectar_chat_completions_en_fuente(texto: str, etiqueta: str = "<snippet>") -> list[str]:
    """Detecta literales ejecutables (no docstrings) que contienen `chat/completions`."""
    hallazgos: list[str] = []
    arbol = ast.parse(texto, filename=etiqueta)
    docstrings = _nodos_docstring(arbol)
    for nodo in ast.walk(arbol):
        if (
            isinstance(nodo, ast.Constant)
            and isinstance(nodo.value, str)
            and id(nodo) not in docstrings
            and "chat/completions" in nodo.value.lower()
        ):
            hallazgos.append(f"{etiqueta}:{nodo.lineno}: literal ejecutable 'chat/completions'")
    return hallazgos


def detectar_cline_cli_en_fuente(
    texto: str, etiqueta: str = "<snippet>"
) -> tuple[list[str], list[tuple[int, str]]]:
    """Devuelve `(hallazgos_simbolo_ruta, literales_ejecutables)` en codigo AST."""
    simbolos: list[str] = []
    literales: list[tuple[int, str]] = []
    arbol = ast.parse(texto, filename=etiqueta)
    docstrings = _nodos_docstring(arbol)

    for nodo in ast.walk(arbol):
        if isinstance(nodo, ast.FunctionDef) and nodo.name == "_ruta_cline_cli":
            simbolos.append(f"{etiqueta}:{nodo.lineno}: definicion de _ruta_cline_cli")
        elif isinstance(nodo, ast.Name) and nodo.id == "_ruta_cline_cli":
            simbolos.append(f"{etiqueta}:{nodo.lineno}: uso de _ruta_cline_cli")
        elif isinstance(nodo, ast.Attribute) and nodo.attr == "_ruta_cline_cli":
            simbolos.append(f"{etiqueta}:{nodo.lineno}: acceso a ._ruta_cline_cli")
        elif isinstance(nodo, ast.ImportFrom):
            for alias in nodo.names:
                if alias.name == "_ruta_cline_cli":
                    simbolos.append(f"{etiqueta}:{nodo.lineno}: import de _ruta_cline_cli")
        elif (
            isinstance(nodo, ast.Constant)
            and isinstance(nodo.value, str)
            and id(nodo) not in docstrings
            and "cline-cli" in nodo.value.lower()
        ):
            literales.append((nodo.lineno, nodo.value))
    return simbolos, literales


# --- Pruebas sobre el repositorio real ---


def test_allowlists_apuntan_a_archivos_existentes():
    """Ninguna allowlist debe acumular entradas muertas."""
    for nombre, mapa in (
        ("ALLOWLIST_OPENROUTER", ALLOWLIST_OPENROUTER),
        ("ALLOWLIST_CHAT_COMPLETIONS", ALLOWLIST_CHAT_COMPLETIONS),
        ("ALLOWLIST_CLINE_CLI", ALLOWLIST_CLINE_CLI),
        ("ALLOWLIST_CLINE_CLI_LITERALES_EXACTOS", ALLOWLIST_CLINE_CLI_LITERALES_EXACTOS),
    ):
        for rel in mapa:
            assert (RAIZ / rel).is_file(), f"{nombre} contiene ruta inexistente: {rel}"


def test_cero_llamadas_o_referencias_activas_a_bionic_en_src():
    """Bionic esta retirado: cero excepciones en todo `src/` (excluyendo `test_*.py`)."""
    hallazgos: list[str] = []
    for ruta in _archivos_fuente_src():
        texto = ruta.read_text(encoding="utf-8")
        hallazgos.extend(detectar_bionic_en_fuente(texto, _rel(ruta)))
    assert hallazgos == [], "Se encontraron referencias prohibidas a Bionic:\n" + "\n".join(hallazgos)


def test_openrouter_solo_en_allowlist_documentada():
    """Ningun modulo fuera de la allowlist debe referenciar `openrouter.ai` o `chat/completions`."""
    hallazgos: list[str] = []
    for ruta in _archivos_fuente_src():
        rel = _rel(ruta)
        texto = ruta.read_text(encoding="utf-8")
        if rel not in ALLOWLIST_OPENROUTER:
            hallazgos.extend(detectar_openrouter_en_fuente(texto, rel))
        if rel not in ALLOWLIST_CHAT_COMPLETIONS:
            hallazgos.extend(detectar_chat_completions_en_fuente(texto, rel))
    assert hallazgos == [], (
        "Se encontraron llamadas/referencias directas a OpenRouter fuera de la allowlist:\n"
        + "\n".join(hallazgos)
    )


def test_cline_cli_solo_en_allowlist_del_despachador():
    """`_ruta_cline_cli` y `cline-cli` en codigo solo se permiten en el despachador/cascada."""
    hallazgos: list[str] = []
    for ruta in _archivos_fuente_src():
        rel = _rel(ruta)
        texto = ruta.read_text(encoding="utf-8")
        simbolos, literales = detectar_cline_cli_en_fuente(texto, rel)
        if rel not in ALLOWLIST_CLINE_CLI:
            hallazgos.extend(simbolos)
            permitidos = ALLOWLIST_CLINE_CLI_LITERALES_EXACTOS.get(rel, set())
            for lineno, valor in literales:
                if valor not in permitidos:
                    hallazgos.append(
                        f"{rel}:{lineno}: literal ejecutable con 'cline-cli' no autorizado: {valor!r}"
                    )
    assert hallazgos == [], (
        "Se encontraron referencias a cline-cli / _ruta_cline_cli fuera de la allowlist:\n"
        + "\n".join(hallazgos)
    )


# --- Auto-pruebas de los detectores estaticos (garantizan que no son ciegos) ---


def test_detectores_atrapan_llamadas_directas_prohibidas():
    assert detectar_bionic_en_fuente('URL = "http://localhost:1235/v1"')
    assert detectar_bionic_en_fuente("def _call_bionic():\n    pass\n")
    assert detectar_bionic_en_fuente("llamar_bionic_seguro([])\n")
    assert detectar_bionic_en_fuente('if provider == "bionic":\n    pass\n')
    assert detectar_bionic_en_fuente('MODELOS = {"m": "bionic"}\n')
    assert detectar_bionic_en_fuente('llamar(provider="bionic")\n')
    # El filtro fail-closed de exclusion (`!= "bionic"`) NO es un proveedor activo.
    assert detectar_bionic_en_fuente('activos = [p for p in ps if p != "bionic"]\n') == []

    assert detectar_openrouter_en_fuente('URL = "https://openrouter.ai/api/v1/chat/completions"\n')
    assert detectar_chat_completions_en_fuente('URL = "https://api.x/chat/completions"\n')

    simb, lit = detectar_cline_cli_en_fuente('cmd = [_ruta_cline_cli(), "hola"]\n')
    assert simb and not lit
    simb2, lit2 = detectar_cline_cli_en_fuente('cmd = ["cline-cli", "--model", "m"]\n')
    assert not simb2 and lit2
    # Docstrings explicativos no generan falsos positivos.
    simb3, lit3 = detectar_cline_cli_en_fuente('"""Este modulo reemplaza a cline-cli."""\nx = 1\n')
    assert simb3 == [] and lit3 == []
