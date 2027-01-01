"""Prueba estatica (AST + PowerShell) contra fechas/horas fuera de America/Lima (UTC-5)."""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass
from pathlib import Path

RAIZ_REPO = Path(__file__).resolve().parents[2]
EXCLUIDOS_PYTHON = {"src/core/tiempo_lima.py"}
EXCLUIDOS_PS1 = {"scripts/tiempo_lima.ps1"}

# Allowlist minima: solo excepciones justificadas que hoy existen y no se pueden editar en este encargo.
# Clave: (ruta_relativa_posix, linea, regla) -> motivo.
ALLOWLIST_PYTHON: dict[tuple[str, int, str], str] = {
    (
        ".cline/hooks/PreToolUse.py",
        56,
        "datetime.now",
    ): "Pendiente: usa datetime.now().astimezone() fuera de la frontera de escritura de programador (.cline/**); parche propuesto en bitacora 62.",
    (
        ".cline/hooks/PreToolUse.py",
        56,
        "astimezone",
    ): "Pendiente: usa datetime.now().astimezone() fuera de la frontera de escritura de programador (.cline/**); parche propuesto en bitacora 62.",
}

ALLOWLIST_PS1: dict[tuple[str, int, str], str] = {}

_RE_SQL_CONTEXTO = re.compile(
    r"(?is)"
    r"(?:"
    r"\b(?:SELECT|INSERT\s+(?:OR\s+\w+\s+)?INTO|UPDATE\s+\S+\s+SET|DELETE\s+FROM|"
    r"CREATE\s+(?:TEMP\s+|TEMPORARY\s+)?(?:TABLE|VIEW|TRIGGER|INDEX)|"
    r"ALTER\s+TABLE|REPLACE\s+INTO|DEFAULT\s+CURRENT_(?:TIMESTAMP|DATE|TIME)|"
    r"VALUES\s*\(|WHERE\b|SET\s+[A-Za-z_]\w*\s*=)"
    r"|\b(?:datetime|date|time|strftime|julianday|unixepoch)\s*\("
    r")"
)

_PATRONES_SQL_PROHIBIDOS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("SQL CURRENT_TIMESTAMP", re.compile(r"\bCURRENT_TIMESTAMP\b", re.IGNORECASE)),
    ("SQL CURRENT_DATE", re.compile(r"\bCURRENT_DATE\b", re.IGNORECASE)),
    ("SQL CURRENT_TIME", re.compile(r"\bCURRENT_TIME\b", re.IGNORECASE)),
    ("SQL 'now'", re.compile(r"""['"]now['"]""", re.IGNORECASE)),
    ("SQL 'localtime'", re.compile(r"""['"]localtime['"]""", re.IGNORECASE)),
)

_RE_PS1_GET_DATE = re.compile(r"(?<![A-Za-z0-9_-])Get-Date(?![A-Za-z0-9_-])", re.IGNORECASE)
_RE_PS1_USO_SOLO_DURACION = re.compile(
    r"(?i)^\s*\$?\w*\s*=?\s*\(\s*\(?\s*Get-Date\s*\)?\s*-\s*\$\w+\s*\)\s*\.\s*Total(?:Seconds|Milliseconds|Minutes|Hours|Days)\b"
)


@dataclass(frozen=True)
class ViolacionTiempo:
    """Violacion detectada por el analizador estatico de tiempo."""

    archivo: str
    linea: int
    regla: str
    detalle: str

    def formatear(self) -> str:
        return f"{self.archivo}:{self.linea} [{self.regla}] {self.detalle}"


def _es_none(nodo: ast.AST) -> bool:
    return isinstance(nodo, ast.Constant) and nodo.value is None


def _tiene_arg_posicional_no_none(llamada: ast.Call, indice: int) -> bool:
    for arg in llamada.args[: indice + 1]:
        if isinstance(arg, ast.Starred):
            return True
    if len(llamada.args) > indice:
        return not _es_none(llamada.args[indice])
    return False


def _tiene_kw_no_none(llamada: ast.Call, nombre: str) -> bool:
    for kw in llamada.keywords:
        if kw.arg is None:
            return True
        if kw.arg == nombre:
            return not _es_none(kw.value)
    return False


def _recolectar_docstrings(arbol: ast.AST) -> set[int]:
    ids: set[int] = set()
    for nodo in ast.walk(arbol):
        if (
            isinstance(nodo, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
            and nodo.body
            and isinstance(nodo.body[0], ast.Expr)
            and isinstance(nodo.body[0].value, ast.Constant)
            and isinstance(nodo.body[0].value.value, str)
        ):
            ids.add(id(nodo.body[0].value))
    return ids


def _contiene_cadena(nodo: ast.AST) -> bool:
    if isinstance(nodo, ast.Constant) and isinstance(nodo.value, str):
        return True
    if isinstance(nodo, ast.JoinedStr):
        return True
    if isinstance(nodo, ast.BinOp) and isinstance(nodo.op, ast.Add):
        return _contiene_cadena(nodo.left) or _contiene_cadena(nodo.right)
    return False


class _AnalizadorTiempoPython(ast.NodeVisitor):
    """Recorre el AST de un modulo Python resolviendo alias de importacion y cadenas SQL."""

    def __init__(self, archivo: str, arbol: ast.AST) -> None:
        self.archivo = archivo
        self.violaciones: list[ViolacionTiempo] = []
        self._scopes: list[dict[str, str | None]] = [{}]
        self._vars_sql: list[set[str]] = [set()]
        self._docstrings: set[int] = _recolectar_docstrings(arbol)
        self._nodos_cadena_vistos: set[int] = set()
        self._nodos_sql_directos: set[int] = set()

    def _scope_actual(self) -> dict[str, str | None]:
        return self._scopes[-1]

    def _es_var_sql(self, nombre: str) -> bool:
        return any(nombre in ambito for ambito in reversed(self._vars_sql))

    def _resolver_nombre(self, nombre: str) -> str | None:
        for scope in reversed(self._scopes):
            if nombre in scope:
                return scope[nombre]
        return None

    def _resolver_simbolo(self, nodo: ast.AST) -> str | None:
        if isinstance(nodo, ast.Name):
            return self._resolver_nombre(nodo.id)
        if isinstance(nodo, ast.Attribute):
            base = self._resolver_simbolo(nodo.value)
            if base is not None:
                return f"{base}.{nodo.attr}"
        return None

    def _registrar(self, linea: int, regla: str, detalle: str) -> None:
        self.violaciones.append(
            ViolacionTiempo(
                archivo=self.archivo,
                linea=linea,
                regla=regla,
                detalle=detalle,
            )
        )

    def _marcar_sql_directo(self, nodo: ast.AST) -> None:
        self._nodos_sql_directos.add(id(nodo))
        if isinstance(nodo, ast.BinOp) and isinstance(nodo.op, ast.Mod):
            self._marcar_sql_directo(nodo.left)
        elif (
            isinstance(nodo, ast.Call)
            and isinstance(nodo.func, ast.Attribute)
            and nodo.func.attr == "format"
        ):
            self._marcar_sql_directo(nodo.func.value)

    def _evaluar_cadena_sql(self, nodo: ast.AST, texto: str, en_contexto_sql: bool) -> bool:
        if not texto:
            return False
        es_sql = en_contexto_sql or bool(_RE_SQL_CONTEXTO.search(texto))
        if not es_sql:
            return False
        linea = getattr(nodo, "lineno", 1)
        for regla, patron in _PATRONES_SQL_PROHIBIDOS:
            if patron.search(texto):
                resumen = " ".join(texto.split())
                if len(resumen) > 90:
                    resumen = resumen[:87] + "..."
                self._registrar(linea, regla, f"cadena SQL prohibida: {resumen!r}")
        return True

    def _extraer_texto_sin_visitar(self, nodo: ast.AST) -> str:
        """Vista rapida de texto literal (para inferir si una variable contiene SQL)."""
        if isinstance(nodo, ast.Constant) and isinstance(nodo.value, str):
            return nodo.value
        if isinstance(nodo, ast.JoinedStr):
            return "".join(
                v.value if isinstance(v, ast.Constant) and isinstance(v.value, str) else "{}"
                for v in nodo.values
            )
        if isinstance(nodo, ast.BinOp) and isinstance(nodo.op, ast.Add) and _contiene_cadena(nodo):
            return (
                self._extraer_texto_sin_visitar(nodo.left)
                + self._extraer_texto_sin_visitar(nodo.right)
            )
        return ""

    def _extraer_texto_cadena(self, nodo: ast.AST) -> str:
        """Extrae texto de Constant/JoinedStr/BinOp(+) marcando subnodos como ya inspeccionados."""
        self._nodos_cadena_vistos.add(id(nodo))
        if isinstance(nodo, ast.Constant) and isinstance(nodo.value, str):
            return nodo.value
        if isinstance(nodo, ast.JoinedStr):
            partes: list[str] = []
            for valor in nodo.values:
                if isinstance(valor, ast.Constant) and isinstance(valor.value, str):
                    self._nodos_cadena_vistos.add(id(valor))
                    partes.append(valor.value)
                elif isinstance(valor, ast.FormattedValue):
                    self.visit(valor.value)
                    if valor.format_spec is not None:
                        self.visit(valor.format_spec)
                    partes.append("{}")
                else:
                    self.visit(valor)
                    partes.append("{}")
            return "".join(partes)
        if isinstance(nodo, ast.BinOp) and isinstance(nodo.op, ast.Add):
            izq = (
                self._extraer_texto_cadena(nodo.left)
                if _contiene_cadena(nodo.left)
                else (self.visit(nodo.left) or "{}")
            )
            der = (
                self._extraer_texto_cadena(nodo.right)
                if _contiene_cadena(nodo.right)
                else (self.visit(nodo.right) or "{}")
            )
            return f"{izq}{der}"
        self.visit(nodo)
        return "{}"

    def _extraer_join_sql(self, nodo: ast.Call) -> str | None:
        if not (
            isinstance(nodo.func, ast.Attribute)
            and nodo.func.attr == "join"
            and isinstance(nodo.func.value, ast.Constant)
            and isinstance(nodo.func.value.value, str)
            and len(nodo.args) == 1
            and isinstance(nodo.args[0], (ast.List, ast.Tuple))
        ):
            return None
        elementos = nodo.args[0].elts
        if not elementos or not any(_contiene_cadena(el) for el in elementos):
            return None
        self._nodos_cadena_vistos.add(id(nodo.func.value))
        partes = [
            self._extraer_texto_cadena(el) if _contiene_cadena(el) else (self.visit(el) or "{}")
            for el in elementos
        ]
        return nodo.func.value.value.join(partes)

    def visit_Import(self, node: ast.Import) -> None:
        scope = self._scope_actual()
        for alias in node.names:
            local = alias.asname or alias.name.split(".")[0]
            if alias.name in ("datetime", "time"):
                scope[local] = alias.name
            else:
                scope[local] = None

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        scope = self._scope_actual()
        if node.level == 0 and node.module == "datetime":
            for alias in node.names:
                if alias.name == "*":
                    scope["datetime"] = "datetime.datetime"
                    scope["date"] = "datetime.date"
                else:
                    local = alias.asname or alias.name
                    scope[local] = f"datetime.{alias.name}"
        elif node.level == 0 and node.module == "time":
            for alias in node.names:
                if alias.name == "*":
                    for fn in ("localtime", "strftime", "ctime"):
                        scope[fn] = f"time.{fn}"
                else:
                    local = alias.asname or alias.name
                    scope[local] = f"time.{alias.name}"
        else:
            for alias in node.names:
                if alias.name != "*":
                    local = alias.asname or alias.name
                    scope[local] = None

    def visit_Assign(self, node: ast.Assign) -> None:
        self.visit(node.value)
        resuelto = self._resolver_simbolo(node.value)
        texto_rhs = self._extraer_texto_sin_visitar(node.value)
        parece_sql = bool(texto_rhs and _RE_SQL_CONTEXTO.search(texto_rhs))
        scope = self._scope_actual()
        vars_sql = self._vars_sql[-1]
        for target in node.targets:
            if isinstance(target, ast.Name):
                scope[target.id] = resuelto
                if parece_sql:
                    vars_sql.add(target.id)
                else:
                    vars_sql.discard(target.id)
            else:
                self.visit(target)

    def visit_AugAssign(self, node: ast.AugAssign) -> None:
        if (
            isinstance(node.op, ast.Add)
            and isinstance(node.target, ast.Name)
            and self._es_var_sql(node.target.id)
        ):
            self._marcar_sql_directo(node.value)
        self.generic_visit(node)

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
        if node.annotation is not None:
            self.visit(node.annotation)
        resuelto: str | None = None
        parece_sql = False
        if node.value is not None:
            self.visit(node.value)
            resuelto = self._resolver_simbolo(node.value)
            texto_rhs = self._extraer_texto_sin_visitar(node.value)
            parece_sql = bool(texto_rhs and _RE_SQL_CONTEXTO.search(texto_rhs))
        if isinstance(node.target, ast.Name):
            self._scope_actual()[node.target.id] = resuelto
            if parece_sql:
                self._vars_sql[-1].add(node.target.id)
            else:
                self._vars_sql[-1].discard(node.target.id)
        else:
            self.visit(node.target)

    def _visitar_funcion(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        for dec in node.decorator_list:
            self.visit(dec)
        for default in node.args.defaults:
            self.visit(default)
        for kw_default in node.args.kw_defaults:
            if kw_default is not None:
                self.visit(kw_default)
        if node.returns is not None:
            self.visit(node.returns)

        nuevo_scope: dict[str, str | None] = {}
        todos_args = (
            list(node.args.posonlyargs)
            + list(node.args.args)
            + list(node.args.kwonlyargs)
            + ([node.args.vararg] if node.args.vararg else [])
            + ([node.args.kwarg] if node.args.kwarg else [])
        )
        for arg in todos_args:
            if arg.annotation is not None:
                self.visit(arg.annotation)
            nuevo_scope[arg.arg] = None

        self._scopes.append(nuevo_scope)
        self._vars_sql.append(set())
        try:
            for stmt in node.body:
                self.visit(stmt)
        finally:
            self._vars_sql.pop()
            self._scopes.pop()

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._visitar_funcion(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._visitar_funcion(node)

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        for dec in node.decorator_list:
            self.visit(dec)
        for base in node.bases:
            self.visit(base)
        for kw in node.keywords:
            self.visit(kw)
        self._scopes.append({})
        self._vars_sql.append(set())
        try:
            for stmt in node.body:
                self.visit(stmt)
        finally:
            self._vars_sql.pop()
            self._scopes.pop()

    def visit_Lambda(self, node: ast.Lambda) -> None:
        for default in node.args.defaults:
            self.visit(default)
        for kw_default in node.args.kw_defaults:
            if kw_default is not None:
                self.visit(kw_default)
        nuevo_scope: dict[str, str | None] = {}
        for arg in (
            list(node.args.posonlyargs)
            + list(node.args.args)
            + list(node.args.kwonlyargs)
            + ([node.args.vararg] if node.args.vararg else [])
            + ([node.args.kwarg] if node.args.kwarg else [])
        ):
            nuevo_scope[arg.arg] = None
        self._scopes.append(nuevo_scope)
        self._vars_sql.append(set())
        try:
            self.visit(node.body)
        finally:
            self._vars_sql.pop()
            self._scopes.pop()

    def visit_Call(self, node: ast.Call) -> None:
        simbolo = self._resolver_simbolo(node.func)
        attr = node.func.attr if isinstance(node.func, ast.Attribute) else None

        if attr in ("execute", "executemany", "executescript"):
            if node.args:
                self._marcar_sql_directo(node.args[0])
            for kw in node.keywords:
                if kw.arg == "sql":
                    self._marcar_sql_directo(kw.value)

        # 1. datetime.now() sin zona
        if simbolo == "datetime.datetime.now":
            if not (_tiene_arg_posicional_no_none(node, 0) or _tiene_kw_no_none(node, "tz")):
                self._registrar(node.lineno, "datetime.now", "datetime.now() sin zona horaria")

        # 2. datetime.today() sin zona
        elif simbolo == "datetime.datetime.today":
            if not (_tiene_arg_posicional_no_none(node, 0) or _tiene_kw_no_none(node, "tz")):
                self._registrar(node.lineno, "datetime.today", "datetime.today() sin zona horaria")

        # 3. date.today()
        elif simbolo == "datetime.date.today":
            self._registrar(node.lineno, "date.today", "date.today() usa fecha local del sistema")

        # 4. utcnow()
        elif simbolo == "datetime.datetime.utcnow" or attr == "utcnow":
            self._registrar(node.lineno, "utcnow", "utcnow() devuelve datetime naive en UTC")

        # 5. utcfromtimestamp()
        elif simbolo == "datetime.datetime.utcfromtimestamp" or attr == "utcfromtimestamp":
            self._registrar(
                node.lineno,
                "utcfromtimestamp",
                "utcfromtimestamp() devuelve datetime naive en UTC",
            )

        # 6. fromtimestamp() sin zona
        elif simbolo == "datetime.date.fromtimestamp":
            self._registrar(
                node.lineno,
                "date.fromtimestamp",
                "date.fromtimestamp() no admite zona horaria",
            )
        elif simbolo == "datetime.datetime.fromtimestamp" or attr == "fromtimestamp":
            if not (_tiene_arg_posicional_no_none(node, 1) or _tiene_kw_no_none(node, "tz")):
                self._registrar(
                    node.lineno,
                    "fromtimestamp",
                    "fromtimestamp() sin zona horaria",
                )

        # 7. .astimezone() sin argumentos
        elif attr == "astimezone":
            if not (_tiene_arg_posicional_no_none(node, 0) or _tiene_kw_no_none(node, "tz")):
                self._registrar(
                    node.lineno,
                    "astimezone",
                    ".astimezone() sin argumentos depende de la zona local",
                )

        # 8. time.localtime()
        elif simbolo == "time.localtime":
            self._registrar(
                node.lineno,
                "time.localtime",
                "time.localtime() depende de la zona local",
            )

        # 9. time.strftime()
        elif simbolo == "time.strftime":
            self._registrar(
                node.lineno,
                "time.strftime",
                "time.strftime() usa la zona local",
            )

        # 10. time.ctime()
        elif simbolo == "time.ctime":
            self._registrar(
                node.lineno,
                "time.ctime",
                "time.ctime() depende de la zona local",
            )

        # Cadenas SQL ensambladas con sep.join([...])
        texto_join = self._extraer_join_sql(node)
        if texto_join is not None:
            self._evaluar_cadena_sql(node, texto_join, id(node) in self._nodos_sql_directos)
            return

        self.generic_visit(node)

    def visit_BinOp(self, node: ast.BinOp) -> None:
        if id(node) in self._nodos_cadena_vistos:
            return
        if isinstance(node.op, ast.Add) and _contiene_cadena(node):
            texto = self._extraer_texto_cadena(node)
            self._evaluar_cadena_sql(node, texto, id(node) in self._nodos_sql_directos)
            return
        self.generic_visit(node)

    def visit_JoinedStr(self, node: ast.JoinedStr) -> None:
        if id(node) in self._nodos_cadena_vistos:
            return
        texto = self._extraer_texto_cadena(node)
        self._evaluar_cadena_sql(node, texto, id(node) in self._nodos_sql_directos)

    def visit_Constant(self, node: ast.Constant) -> None:
        if id(node) in self._nodos_cadena_vistos or id(node) in self._docstrings:
            return
        if isinstance(node.value, str):
            self._evaluar_cadena_sql(node, node.value, id(node) in self._nodos_sql_directos)


def analizar_codigo_python(codigo: str, archivo: str = "<memoria>") -> list[ViolacionTiempo]:
    """Analiza codigo fuente Python en memoria y devuelve las violaciones detectadas."""
    arbol = ast.parse(codigo, filename=archivo)
    analizador = _AnalizadorTiempoPython(archivo=archivo, arbol=arbol)
    analizador.visit(arbol)
    return analizador.violaciones


def _limpiar_comentarios_ps1(contenido: str) -> list[str]:
    """Elimina comentarios PowerShell (# y <# ... #>) preservando los numeros de linea."""
    resultado: list[str] = []
    i = 0
    n = len(contenido)
    en_bloque = False
    comilla: str | None = None

    while i < n:
        ch = contenido[i]
        nxt = contenido[i + 1] if i + 1 < n else ""

        if en_bloque:
            if ch == "#" and nxt == ">":
                resultado.append("  ")
                i += 2
                en_bloque = False
            elif ch == "\n":
                resultado.append("\n")
                i += 1
            else:
                resultado.append(" ")
                i += 1
            continue

        if comilla is not None:
            resultado.append(ch)
            if comilla == "'" and ch == "'" and nxt == "'":
                resultado.append(nxt)
                i += 2
                continue
            if comilla == '"' and ch == "`" and i + 1 < n:
                resultado.append(nxt)
                i += 2
                continue
            if ch == comilla:
                comilla = None
            i += 1
            continue

        if ch == "<" and nxt == "#":
            resultado.append("  ")
            i += 2
            en_bloque = True
            continue

        if ch == "#":
            while i < n and contenido[i] != "\n":
                resultado.append(" ")
                i += 1
            continue

        if ch in ("'", '"'):
            comilla = ch
            resultado.append(ch)
            i += 1
            continue

        resultado.append(ch)
        i += 1

    return "".join(resultado).splitlines()


def analizar_codigo_ps1(contenido: str, archivo: str = "<memoria.ps1>") -> list[ViolacionTiempo]:
    """Detecta usos de Get-Date fuera de tiempo_lima.ps1 para escribir o mostrar fechas."""
    violaciones: list[ViolacionTiempo] = []
    lineas_limpias = _limpiar_comentarios_ps1(contenido)
    for num_linea, linea in enumerate(lineas_limpias, start=1):
        if not _RE_PS1_GET_DATE.search(linea):
            continue
        if _RE_PS1_USO_SOLO_DURACION.search(linea):
            continue
        resumen = linea.strip()
        if len(resumen) > 90:
            resumen = resumen[:87] + "..."
        violaciones.append(
            ViolacionTiempo(
                archivo=archivo,
                linea=num_linea,
                regla="ps1.Get-Date",
                detalle=f"Get-Date fuera de scripts/tiempo_lima.ps1: {resumen}",
            )
        )
    return violaciones


def recolectar_archivos_python(raiz: Path = RAIZ_REPO) -> list[Path]:
    """Lista los .py en src/, .cline/ y la raiz (incluido conftest.py), salvo tiempo_lima.py."""
    rutas: dict[str, Path] = {}
    for carpeta in (raiz / "src", raiz / ".cline"):
        if not carpeta.exists():
            continue
        for ruta in carpeta.rglob("*.py"):
            if "__pycache__" in ruta.parts:
                continue
            rel = ruta.relative_to(raiz).as_posix()
            if rel not in EXCLUIDOS_PYTHON:
                rutas[rel] = ruta
    for ruta in raiz.glob("*.py"):
        rel = ruta.relative_to(raiz).as_posix()
        if rel not in EXCLUIDOS_PYTHON:
            rutas[rel] = ruta
    conftest = raiz / "conftest.py"
    if conftest.exists():
        rutas["conftest.py"] = conftest
    return [rutas[k] for k in sorted(rutas)]


def recolectar_archivos_ps1(raiz: Path = RAIZ_REPO) -> list[Path]:
    """Lista scripts/*.ps1 excluyendo scripts/tiempo_lima.ps1."""
    scripts_dir = raiz / "scripts"
    if not scripts_dir.exists():
        return []
    rutas: list[Path] = []
    for ruta in sorted(scripts_dir.glob("*.ps1")):
        rel = ruta.relative_to(raiz).as_posix()
        if rel not in EXCLUIDOS_PS1:
            rutas.append(ruta)
    return rutas


def _filtrar_allowlist(
    violaciones: list[ViolacionTiempo],
    allowlist: dict[tuple[str, int, str], str],
) -> list[ViolacionTiempo]:
    return [v for v in violaciones if (v.archivo, v.linea, v.regla) not in allowlist]


# ---------------------------------------------------------------------------
# Pruebas sobre el repositorio real
# ---------------------------------------------------------------------------


def test_codigo_python_sin_fechas_fuera_de_lima():
    """Todo codigo Python en src/, .cline/, raiz y conftest.py cumple la politica UTC-5."""
    archivos = recolectar_archivos_python(RAIZ_REPO)
    assert archivos, "No se encontraron archivos Python para analizar"
    assert all(r.relative_to(RAIZ_REPO).as_posix() != "src/core/tiempo_lima.py" for r in archivos)
    assert any(r.name == "conftest.py" for r in archivos)

    violaciones: list[ViolacionTiempo] = []
    for ruta in archivos:
        rel = ruta.relative_to(RAIZ_REPO).as_posix()
        codigo = ruta.read_text(encoding="utf-8")
        hallazgos = analizar_codigo_python(codigo, archivo=rel)
        violaciones.extend(_filtrar_allowlist(hallazgos, ALLOWLIST_PYTHON))

    assert not violaciones, (
        "Se detectaron usos prohibidos de fecha/hora fuera de America/Lima:\n"
        + "\n".join(f"  - {v.formatear()}" for v in violaciones)
    )


def test_scripts_powershell_sin_get_date_para_fechas():
    """Ningun scripts/*.ps1 (fuera de tiempo_lima.ps1) usa Get-Date para escribir/mostrar fechas."""
    archivos = recolectar_archivos_ps1(RAIZ_REPO)
    assert archivos, "No se encontraron scripts PowerShell en scripts/"
    assert all(r.relative_to(RAIZ_REPO).as_posix() != "scripts/tiempo_lima.ps1" for r in archivos)

    violaciones: list[ViolacionTiempo] = []
    for ruta in archivos:
        rel = ruta.relative_to(RAIZ_REPO).as_posix()
        contenido = ruta.read_text(encoding="utf-8")
        hallazgos = analizar_codigo_ps1(contenido, archivo=rel)
        violaciones.extend(_filtrar_allowlist(hallazgos, ALLOWLIST_PS1))

    assert not violaciones, (
        "Se detectaron usos prohibidos de Get-Date en scripts/*.ps1:\n"
        + "\n".join(f"  - {v.formatear()}" for v in violaciones)
    )


# ---------------------------------------------------------------------------
# Pruebas unitarias del analizador (codigo fuente en memoria y tmp_path)
# ---------------------------------------------------------------------------


def _unir(*partes: str) -> str:
    """Construye palabras clave SQL en tiempo de ejecucion para no disparar el propio AST."""
    return "".join(partes)


def test_detecta_patrones_prohibidos_python_y_alias():
    codigo = """
import datetime as dt
import time as t
from datetime import datetime as d, date as dd
from time import localtime as lt, strftime as sf, ctime as ct

a = dt.datetime.now()
b = d.now(None)
c = d.now(tz=None)
e = dt.datetime.today()
f = d.today()
g = dd.today()
h = dt.date.today()
i = d.utcnow()
j = dt.datetime.utcfromtimestamp(0)
k = d.fromtimestamp(1700000000)
l = d.fromtimestamp(1700000000, tz=None)
m = dd.fromtimestamp(1700000000)
n = x.astimezone()
o = x.astimezone(None)
p = t.localtime()
q = lt(0)
r = t.strftime("%Y-%m-%d")
s = sf("%Y-%m-%d")
u = t.ctime()
v = ct(0)
"""
    violaciones = analizar_codigo_python(codigo, archivo="ejemplo.py")
    reglas = {(v.linea, v.regla) for v in violaciones}

    esperadas = {
        (7, "datetime.now"),
        (8, "datetime.now"),
        (9, "datetime.now"),
        (10, "datetime.today"),
        (11, "datetime.today"),
        (12, "date.today"),
        (13, "date.today"),
        (14, "utcnow"),
        (15, "utcfromtimestamp"),
        (16, "fromtimestamp"),
        (17, "fromtimestamp"),
        (18, "date.fromtimestamp"),
        (19, "astimezone"),
        (20, "astimezone"),
        (21, "time.localtime"),
        (22, "time.localtime"),
        (23, "time.strftime"),
        (24, "time.strftime"),
        (25, "time.ctime"),
        (26, "time.ctime"),
    }
    assert reglas == esperadas
    assert all(v.formatear().startswith(f"ejemplo.py:{v.linea} ") for v in violaciones)


def test_detecta_alias_locales_reasignaciones_y_llamadas_encadenadas():
    codigo = """
def f():
    import datetime as dt_local
    ref = dt_local.datetime
    return ref.now().astimezone()
"""
    violaciones = analizar_codigo_python(codigo, archivo="local.py")
    assert {(v.archivo, v.linea, v.regla) for v in violaciones} == {
        ("local.py", 5, "datetime.now"),
        ("local.py", 5, "astimezone"),
    }


def test_detecta_patrones_sql_literales_fstrings_y_concatenaciones():
    ct_ts = _unir("CURRENT", "_", "TIMESTAMP")
    ct_dt = _unir("CURRENT", "_", "DATE")
    ct_tm = _unir("CURRENT", "_", "TIME")
    lit_now = _unir("'", "now", "'")
    lit_loc = _unir("'", "localtime", "'")

    codigo = (
        f'q1 = "CREATE TABLE t (ts TEXT DEFAULT {ct_ts})"\n'
        f'q2 = f"SELECT {{col}} FROM t WHERE d = {ct_dt}"\n'
        f'q3 = "INSERT INTO t (h) VALUES (" + "{ct_tm}" + ")"\n'
        f'q4 = "SELECT datetime({lit_now})"\n'
        f'q5 = f"SELECT date({lit_now}, {lit_loc}) FROM {{tabla}}"\n'
        f'conn.execute("SELECT " + "datetime(" + "{lit_loc}" + ")")\n'
        f'q6 = f"UPDATE {{tabla}} SET ts = {ct_ts}"\n'
        f'q7 = "SELECT * FROM t WHERE ts = "\n'
        f'q7 += "{ct_ts}"\n'
    )
    violaciones = analizar_codigo_python(codigo, archivo="sql_malo.py")
    por_linea = {(v.linea, v.regla) for v in violaciones}
    assert (1, "SQL CURRENT_TIMESTAMP") in por_linea
    assert (2, "SQL CURRENT_DATE") in por_linea
    assert (3, "SQL CURRENT_TIME") in por_linea
    assert (4, "SQL 'now'") in por_linea
    assert (5, "SQL 'now'") in por_linea
    assert (5, "SQL 'localtime'") in por_linea
    assert (6, "SQL 'localtime'") in por_linea
    assert (7, "SQL CURRENT_TIMESTAMP") in por_linea
    assert (9, "SQL CURRENT_TIMESTAMP") in por_linea


def test_acepta_patrones_permitidos_python():
    codigo = """
import datetime as dt
import time as t
from datetime import UTC, datetime as d, timezone
from zoneinfo import ZoneInfo

ZONA = ZoneInfo("America/Lima")

a = d.now(ZONA)
b = d.now(timezone.utc)
c = d.now(UTC)
e = dt.datetime.now(tz=ZONA)
f = d.fromtimestamp(1700000000, tz=ZONA)
g = d.fromtimestamp(1700000000, timezone.utc)
h = a.astimezone(ZONA)
i = a.astimezone(tz=UTC)
j = a.strftime("%Y-%m-%d")
k = t.time()
l = t.monotonic()
sql_ok = "INSERT INTO finops_log (timestamp_lima) VALUES (?)"
"""
    assert analizar_codigo_python(codigo, archivo="ok.py") == []

    codigo_no_sql = 'arg_git = "--prune=now"\ntexto_no_sql = "now"\n'
    assert analizar_codigo_python(codigo_no_sql, archivo="ok_no_sql.py") == []


def test_allowlist_filtra_solo_archivo_linea_y_regla_exactos():
    codigo = """
from datetime import datetime
a = datetime.now().astimezone()
b = datetime.today()
"""
    hallazgos = analizar_codigo_python(codigo, archivo="hook.py")
    allowlist = {
        ("hook.py", 3, "datetime.now"): "pendiente",
        ("hook.py", 3, "astimezone"): "pendiente",
    }
    restantes = _filtrar_allowlist(hallazgos, allowlist)
    assert [(v.archivo, v.linea, v.regla) for v in restantes] == [
        ("hook.py", 4, "datetime.today"),
    ]


def test_detecta_y_acepta_patrones_powershell():
    ps_malo = """
# Comentario con Get-Date ignorado
<#
  Bloque de ayuda con Get-Date -Format 's' ignorado
#>
$a = (Get-Date).ToString('o')
Write-Host (Get-Date -Format 'yyyy-MM-dd')
$b = "inicio=$(Get-Date -Format 's')"
Write-Output (Get-Date)
"""
    violaciones = analizar_codigo_ps1(ps_malo, archivo="scripts/malo.ps1")
    assert [(v.archivo, v.linea, v.regla) for v in violaciones] == [
        ("scripts/malo.ps1", 6, "ps1.Get-Date"),
        ("scripts/malo.ps1", 7, "ps1.Get-Date"),
        ("scripts/malo.ps1", 8, "ps1.Get-Date"),
        ("scripts/malo.ps1", 9, "ps1.Get-Date"),
    ]
    assert all(v.formatear().startswith(f"scripts/malo.ps1:{v.linea} ") for v in violaciones)

    ps_ok = """
# Antes se usaba Get-Date
. (Join-Path $PSScriptRoot 'tiempo_lima.ps1')
$ts = Get-AhoraLimaIso
$sw = [System.Diagnostics.Stopwatch]::StartNew()
$seg = ((Get-Date) - $inicio).TotalSeconds
"""
    assert analizar_codigo_ps1(ps_ok, archivo="scripts/ok.ps1") == []


def test_recolectores_excluyen_solo_modulos_tiempo_lima(tmp_path: Path):
    (tmp_path / "src" / "core").mkdir(parents=True)
    (tmp_path / ".cline" / "hooks").mkdir(parents=True)
    (tmp_path / "scripts").mkdir(parents=True)

    (tmp_path / "src" / "core" / "tiempo_lima.py").write_text("", encoding="utf-8")
    (tmp_path / "src" / "core" / "modulo.py").write_text("", encoding="utf-8")
    (tmp_path / ".cline" / "hooks" / "hook.py").write_text("", encoding="utf-8")
    (tmp_path / "conftest.py").write_text("", encoding="utf-8")
    (tmp_path / "raiz_extra.py").write_text("", encoding="utf-8")
    (tmp_path / "scripts" / "tiempo_lima.ps1").write_text("", encoding="utf-8")
    (tmp_path / "scripts" / "otro.ps1").write_text("", encoding="utf-8")

    py_rels = [p.relative_to(tmp_path).as_posix() for p in recolectar_archivos_python(tmp_path)]
    assert py_rels == [
        ".cline/hooks/hook.py",
        "conftest.py",
        "raiz_extra.py",
        "src/core/modulo.py",
    ]

    ps1_rels = [p.relative_to(tmp_path).as_posix() for p in recolectar_archivos_ps1(tmp_path)]
    assert ps1_rels == ["scripts/otro.ps1"]
