"""Hechos verificables por Python para los guardrails: git, MD5 y fronteras de escritura.

Aqui vive TODO lo que contrasta lo que declara el agente con la realidad: los archivos realmente
cambiados (`git diff`, incluidos los no rastreados), el MD5 de los `.ged` (nunca su contenido), la
frontera de escritura del rol (`fronteras_roles`, solo lectura) y la ejecucion real de `ruff` y
`pytest`. Nada de este modulo cree lo que el agente declara: `pruebas_ok` y `md5_declarados` solo
se COMPARAN contra lo verificado.

`Contexto` hace todo inyectable para que las pruebas sean hermeticas y sin red ni modelos.
"""

from __future__ import annotations

import hashlib
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from src.core import fronteras_roles, git_bin
from src.core.guardrails_contratos import (
    SalidaCodigo,
    SalidaGenealogia,
    SalidaInvestigacion,
)
from src.core.redaccion import redactar_texto

__all__ = [
    "GUARDRAILS",
    "PERMITIDOS_INVESTIGACION",
    "RAIZ_REPO",
    "Contexto",
    "Hallazgo",
    "archivos_cambiados",
    "md5_archivos",
]

RAIZ_REPO = Path(__file__).resolve().parents[2]

#: Extensiones consideradas archivos GEDCOM (nunca se lee su contenido: solo MD5).
_EXTENSIONES_GED = (".ged", ".gedcom")

#: Cambios permitidos por defecto en una tarea de investigacion (notas y bitacoras).
PERMITIDOS_INVESTIGACION: tuple[str, ...] = (
    "logs/**",
    "docs/investigacion/**",
    "docs/bitacora_cline/**",
    "shared/RADAR_TECNOLOGICO.md",
)


# --------------------------------------------------------------------------- contexto y hechos


#: Firma de un ejecutor real de verificacion: recibe la raiz y devuelve (ok, detalle).
EjecutorPrueba = Callable[[Path], "tuple[bool, str]"]


@dataclass
class Contexto:
    """Datos que los guardrails necesitan para verificar HECHOS (nada de lo que declara el agente).

    Todo es inyectable para que las pruebas sean hermeticas y sin red: `cambiados` sustituye la
    consulta a git, `ejecutar_ruff`/`ejecutar_pytest` sustituyen la ejecucion real y `md5_antes`
    es la huella tomada ANTES de la tarea.
    """

    rol: str | None = None
    #: Referencia de git contra la que comparar (`HEAD`, un SHA o una rama). None = estado del arbol.
    ref: str | None = None
    raiz: Path = RAIZ_REPO
    #: Globs permitidos como cambio en una tarea de investigacion.
    permitidos: tuple[str, ...] = PERMITIDOS_INVESTIGACION
    #: `{ruta_ged: md5}` calculado ANTES de la tarea (obligatorio si `requiere_sin_cambios`).
    md5_antes: Mapping[str, str] | None = None
    #: True si la tarea exige que los `.ged` no cambien (lo normal: escritor unico).
    requiere_sin_cambios: bool = True
    #: Lista de archivos cambiados ya conocida; si se da, no se consulta git.
    cambiados: Sequence[str] | None = None
    ejecutar_ruff: EjecutorPrueba | None = None
    ejecutar_pytest: EjecutorPrueba | None = None
    #: False desactiva la comprobacion de frontera (solo para diagnostico; por defecto se aplica).
    verificar_frontera: bool = True
    #: False desactiva ruff/pytest (solo para diagnostico offline; por defecto se ejecutan).
    verificar_pruebas: bool = True


@dataclass(frozen=True)
class Hallazgo:
    """Resultado de UNA regla determinista."""

    regla: str
    ok: bool
    detalle: str = ""


def _lineas(salida: str) -> list[str]:
    """Lineas no vacias de una salida de git."""
    return [linea.strip() for linea in (salida or "").splitlines() if linea.strip()]


def _git(args: Sequence[str], raiz: Path) -> str:
    """Ejecuta `git <args>` en `raiz` (sin red) y devuelve stdout."""
    binario = git_bin.ruta_git()
    if not binario:
        raise RuntimeError("git no disponible: no se pueden verificar los archivos cambiados.")
    completado = subprocess.run(
        [binario, *args],
        cwd=str(raiz),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
        check=False,
    )
    if completado.returncode != 0:
        detalle = (completado.stderr or completado.stdout or "").strip()
        raise RuntimeError(f"git {' '.join(args)} fallo: {redactar_texto(detalle, max_len=200)}")
    return completado.stdout or ""


def archivos_cambiados(*, ref: str | None = None, raiz: Path = RAIZ_REPO) -> list[str]:
    """Archivos realmente cambiados segun git, incluidos los NO rastreados.

    Con `ref` (`HEAD`, un SHA o una rama) compara contra esa referencia; sin `ref` suma el diff
    del arbol de trabajo y el del indice. Siempre agrega los no rastreados
    (`git ls-files --others --exclude-standard`): un archivo nuevo sin `git add` es un cambio real.
    """
    rutas: set[str] = set()
    if ref:
        rutas.update(_lineas(_git(["diff", "--name-only", ref], raiz)))
    else:
        rutas.update(_lineas(_git(["diff", "--name-only"], raiz)))
        rutas.update(_lineas(_git(["diff", "--name-only", "--cached"], raiz)))
    rutas.update(_lineas(_git(["ls-files", "--others", "--exclude-standard"], raiz)))
    return sorted(fronteras_roles.normalizar_ruta(r) for r in rutas if r)


def _md5_archivo(ruta: Path) -> str:
    """MD5 de un archivo leido en bloques. Nunca devuelve contenido: solo el hash."""
    try:
        huella = hashlib.md5(usedforsecurity=False)
        with open(ruta, "rb") as manejador:
            for bloque in iter(lambda: manejador.read(65536), b""):
                huella.update(bloque)
        return huella.hexdigest()
    except OSError:
        return ""


def md5_archivos(rutas: Sequence[str], *, raiz: Path = RAIZ_REPO) -> dict[str, str]:
    """`{ruta: md5}` de los archivos indicados (`""` si no existe). Solo hashes, nunca contenido."""
    return {
        str(ruta): _md5_archivo(Path(ruta) if Path(ruta).is_absolute() else Path(raiz) / ruta)
        for ruta in rutas
    }


# --------------------------------------------------------------------------- guardrails por tipo

#: Archivos de REGISTRO (no de trabajo): no se exige declararlos como tocados.
RUTAS_DE_REGISTRO: tuple[str, ...] = ("logs/**",)


def _es_registro(ruta: str) -> bool:
    """True si la ruta es un archivo de registro (`logs/...`), no trabajo del encargo."""
    normalizada = fronteras_roles.normalizar_ruta(ruta)
    return any(fnmatchcase(normalizada, patron) for patron in RUTAS_DE_REGISTRO)


def _archivos_reales(ctx: Contexto) -> list[str]:
    """Archivos realmente cambiados (git o lista inyectada), sin los de registro."""
    if ctx.cambiados is not None:
        crudos = [str(p) for p in ctx.cambiados if str(p).strip()]
        return sorted({fronteras_roles.normalizar_ruta(p) for p in crudos if not _es_registro(p)})
    return [
        ruta for ruta in archivos_cambiados(ref=ctx.ref, raiz=ctx.raiz) if not _es_registro(ruta)
    ]


def _reales_seguro(ctx: Contexto) -> tuple[list[str], str]:
    """`(archivos_reales, error)`: nunca lanza; el error se convierte en hallazgo fallido."""
    try:
        return _archivos_reales(ctx), ""
    except (RuntimeError, OSError, subprocess.SubprocessError) as exc:
        detalle = redactar_texto(str(exc), max_len=300)
        return [], f"no se pudieron verificar los archivos cambiados: {detalle}"


def _normalizar_conjunto(rutas: Sequence[str]) -> set[str]:
    """Conjunto normalizado de rutas no vacias."""
    return {fronteras_roles.normalizar_ruta(r) for r in rutas if str(r).strip()}


def _comparar_archivos(declarados: Sequence[str], reales: Sequence[str]) -> Hallazgo:
    """Contrasta lo declarado con lo realmente cambiado (en AMBOS sentidos)."""
    declarado = _normalizar_conjunto(declarados)
    real = set(reales)
    no_cambiaron = sorted(declarado - real)
    no_declarados = sorted(real - declarado)
    if not no_cambiaron and not no_declarados:
        return Hallazgo("archivos_declarados_vs_git", True, f"{len(real)} archivo(s) coinciden")
    partes: list[str] = []
    if no_cambiaron:
        partes.append(f"declarados que NO cambiaron: {', '.join(no_cambiaron)}")
    if no_declarados:
        partes.append(f"cambiados que NO declaro: {', '.join(no_declarados)}")
    return Hallazgo("archivos_declarados_vs_git", False, "; ".join(partes))


def _verificar_frontera(reales: Sequence[str], rol: str | None) -> Hallazgo:
    """Cada archivo cambiado debe estar dentro del `escribe_en` del rol (solo lectura del SSOT)."""
    if not rol:
        return Hallazgo(
            "frontera_rol",
            False,
            "sin rol identificado no se puede verificar la frontera de escritura",
        )
    registro = fronteras_roles.cargar_registro()
    frontera = fronteras_roles.frontera(rol, registro)
    if frontera is None:
        return Hallazgo("frontera_rol", False, f"el rol '{rol}' no esta declarado en el SSOT")
    infracciones: list[str] = []
    for ruta in reales:
        if fronteras_roles.prohibida(frontera, ruta) or not fronteras_roles.cubre(frontera, ruta):
            duenos = ", ".join(fronteras_roles.propietarios(ruta, registro)) or "ninguno"
            infracciones.append(f"{ruta} (rol correcto: {duenos})")
    if infracciones:
        return Hallazgo(
            "frontera_rol",
            False,
            f"fuera de la frontera de '{rol}': {'; '.join(infracciones)}",
        )
    return Hallazgo("frontera_rol", True, f"{len(reales)} archivo(s) dentro de la frontera")


def _ejecutar_verificacion(
    inyectado: EjecutorPrueba | None,
    por_defecto: EjecutorPrueba,
    raiz: Path,
) -> tuple[bool, str]:
    """Ejecuta la verificacion real (o la inyectada) y normaliza el resultado."""
    ejecutor = inyectado or por_defecto
    try:
        ok, detalle = ejecutor(raiz)
    except (OSError, subprocess.SubprocessError) as exc:
        return False, redactar_texto(f"no se pudo ejecutar la verificacion: {exc}", max_len=300)
    return bool(ok), redactar_texto(detalle, max_len=600)


def _ejecutar_modulo(raiz: Path, modulo: str, args: Sequence[str]) -> tuple[bool, str]:
    """Ejecuta `python -m <modulo> <args>` en `raiz` y devuelve (ok, ultimas lineas)."""
    completado = subprocess.run(
        [sys.executable, "-m", modulo, *args],
        cwd=str(raiz),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=1800,
        check=False,
    )
    texto = f"{completado.stdout or ''}{completado.stderr or ''}"
    ultimas = [linea for linea in texto.splitlines() if linea.strip()][-8:]
    return completado.returncode == 0, "\n".join(ultimas)


def _ruff_real(raiz: Path) -> tuple[bool, str]:
    """`ruff check .` de verdad (no lo que declare el agente)."""
    return _ejecutar_modulo(raiz, "ruff", ["check", "."])


def _pytest_real(raiz: Path) -> tuple[bool, str]:
    """`pytest -q` de verdad (no lo que declare el agente)."""
    return _ejecutar_modulo(raiz, "pytest", ["-q"])


def _guardrails_codigo(salida: SalidaCodigo, ctx: Contexto) -> list[Hallazgo]:
    """Guardrails de CODIGO: archivos reales, frontera del rol y pruebas ejecutadas."""
    hallazgos: list[Hallazgo] = []
    reales, error = _reales_seguro(ctx)
    if error:
        hallazgos.append(Hallazgo("archivos_declarados_vs_git", False, error))
    else:
        hallazgos.append(_comparar_archivos(salida.archivos_tocados, reales))
        if ctx.verificar_frontera:
            hallazgos.append(_verificar_frontera(reales, ctx.rol))

    verificado: bool | None = None
    if ctx.verificar_pruebas:
        ruff_ok, ruff_detalle = _ejecutar_verificacion(ctx.ejecutar_ruff, _ruff_real, ctx.raiz)
        pytest_ok, pytest_detalle = _ejecutar_verificacion(
            ctx.ejecutar_pytest, _pytest_real, ctx.raiz
        )
        hallazgos.append(Hallazgo("ruff", ruff_ok, ruff_detalle or "sin salida"))
        hallazgos.append(Hallazgo("pytest", pytest_ok, pytest_detalle or "sin salida"))
        verificado = ruff_ok and pytest_ok

    if salida.pruebas_ok is not None and verificado is not None:
        coincide = salida.pruebas_ok == verificado
        detalle = (
            "lo declarado coincide con lo verificado"
            if coincide
            else (
                f"el agente declaro pruebas_ok={salida.pruebas_ok} pero la verificacion real "
                f"dio {verificado}"
            )
        )
        hallazgos.append(Hallazgo("declarado_pruebas_ok", coincide, detalle))
    return hallazgos


def _es_url(texto: str) -> bool:
    """True si el texto tiene forma de URL http(s) con dominio."""
    partes = urlparse(texto.strip())
    return partes.scheme in ("http", "https") and bool(partes.netloc) and "." in partes.netloc


def _fuentes_validas(fuentes: Sequence[str], raiz: Path) -> Hallazgo:
    """Cada fuente debe ser una ruta del repo que EXISTE o una URL con formato valido."""
    limpias = [str(f).strip() for f in fuentes if str(f).strip()]
    if not limpias:
        return Hallazgo("fuentes_declaradas", False, "no declaro ninguna fuente")
    invalidas: list[str] = []
    for fuente in limpias:
        if _es_url(fuente):
            continue
        ruta = Path(fuente) if Path(fuente).is_absolute() else Path(raiz) / fuente
        if not ruta.exists():
            invalidas.append(fuente)
    if invalidas:
        return Hallazgo(
            "fuentes_declaradas",
            False,
            f"fuentes inexistentes (ni ruta del repo ni URL valida): {', '.join(invalidas)}",
        )
    return Hallazgo("fuentes_declaradas", True, f"{len(limpias)} fuente(s) validas")


def _estructura_investigacion(salida: SalidaInvestigacion) -> Hallazgo:
    """Estructura minima: resumen sustantivo y fuentes con texto."""
    resumen = (salida.resumen or "").strip()
    vacias = [f for f in salida.fuentes if not str(f).strip()]
    if len(resumen) < 10:
        return Hallazgo("estructura", False, "el resumen es demasiado corto para ser util")
    if vacias:
        return Hallazgo("estructura", False, f"{len(vacias)} fuente(s) vacias en la lista")
    return Hallazgo("estructura", True, "estructura valida")


def _guardrails_investigacion(salida: SalidaInvestigacion, ctx: Contexto) -> list[Hallazgo]:
    """Guardrails de INVESTIGACION: fuentes reales y ningun cambio fuera de lo permitido."""
    hallazgos: list[Hallazgo] = [_estructura_investigacion(salida)]
    hallazgos.append(_fuentes_validas(salida.fuentes, ctx.raiz))

    reales, error = _reales_seguro(ctx)
    if error:
        hallazgos.append(Hallazgo("cambios_fuera_de_permitido", False, error))
        return hallazgos

    fuera = [
        ruta
        for ruta in reales
        if not any(fronteras_roles.coincide(patron, ruta) for patron in ctx.permitidos)
    ]
    if fuera:
        hallazgos.append(
            Hallazgo(
                "cambios_fuera_de_permitido",
                False,
                f"cambios no permitidos en una investigacion: {', '.join(fuera)}",
            )
        )
    else:
        hallazgos.append(Hallazgo("cambios_fuera_de_permitido", True, "sin cambios fuera de ruta"))

    declarados = _normalizar_conjunto(salida.archivos_tocados)
    inventados = sorted(declarados - set(reales))
    if inventados:
        hallazgos.append(
            Hallazgo(
                "archivos_declarados_reales",
                False,
                f"declaro archivos escritos que no cambiaron: {', '.join(inventados)}",
            )
        )
    else:
        hallazgos.append(Hallazgo("archivos_declarados_reales", True, "declarado consistente"))
    return hallazgos


def _guardrails_genealogia(salida: SalidaGenealogia, ctx: Contexto) -> list[Hallazgo]:
    """Guardrails de GENEALOGIA: MD5 calculado por Python antes/despues. Nunca se lee el `.ged`."""
    rutas = [str(p).strip() for p in salida.archivos_ged if str(p).strip()]
    invalidas = [r for r in rutas if not r.lower().endswith(_EXTENSIONES_GED)]
    if invalidas:
        return [
            Hallazgo(
                "archivos_ged",
                False,
                f"no son archivos GEDCOM (.ged/.gedcom): {', '.join(invalidas)}",
            )
        ]
    if not rutas:
        return [Hallazgo("archivos_ged", True, "sin .ged declarados: no hay hash que comparar")]

    declarados = {fronteras_roles.normalizar_ruta(k): v for k, v in salida.md5_declarados.items()}
    todas = list(dict.fromkeys([*rutas, *salida.md5_declarados]))
    actuales = md5_archivos(todas, raiz=ctx.raiz)
    por_ruta = {fronteras_roles.normalizar_ruta(k): v for k, v in actuales.items()}

    hallazgos: list[Hallazgo] = [Hallazgo("archivos_ged", True, f"{len(rutas)} .ged declarados")]
    ausentes = [r for r in rutas if not por_ruta.get(fronteras_roles.normalizar_ruta(r))]
    if ausentes:
        hallazgos.append(
            Hallazgo(
                "archivos_ged_presentes",
                False,
                f"archivos inexistentes: {', '.join(ausentes)}",
            )
        )
        return hallazgos

    if ctx.requiere_sin_cambios:
        if ctx.md5_antes is None:
            hallazgos.append(
                Hallazgo(
                    "md5_sin_cambios",
                    False,
                    "no se tomo la huella MD5 antes de la tarea: no se puede verificar que no "
                    "cambiara",
                )
            )
        else:
            antes = {fronteras_roles.normalizar_ruta(k): v for k, v in ctx.md5_antes.items()}
            cambiados = [
                ruta
                for ruta in rutas
                if antes.get(fronteras_roles.normalizar_ruta(ruta), "")
                != por_ruta[fronteras_roles.normalizar_ruta(ruta)]
            ]
            if cambiados:
                hallazgos.append(
                    Hallazgo(
                        "md5_sin_cambios",
                        False,
                        f"el .ged cambio y la tarea exigia no tocarlo: {', '.join(cambiados)}",
                    )
                )
            else:
                hallazgos.append(Hallazgo("md5_sin_cambios", True, "MD5 identico al de antes"))

    discrepancias = [
        clave
        for clave, valor in declarados.items()
        if clave in por_ruta and valor.strip().lower() != por_ruta[clave]
    ]
    if discrepancias:
        hallazgos.append(
            Hallazgo(
                "md5_declarado",
                False,
                f"MD5 declarado distinto del calculado: {', '.join(discrepancias)}",
            )
        )
    elif declarados:
        hallazgos.append(Hallazgo("md5_declarado", True, "MD5 declarado coincide con el calculado"))
    return hallazgos


#: Registro de guardrails por tipo (solo pilotos: los no-piloto no tienen verificacion).
GUARDRAILS: dict[str, Callable[[Any, Contexto], list[Hallazgo]]] = {
    "codigo": _guardrails_codigo,
    "investigacion": _guardrails_investigacion,
    "genealogia": _guardrails_genealogia,
}
