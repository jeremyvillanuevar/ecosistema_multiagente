"""Constructor UNICO del contexto de workspace que recibe un agente del ecosistema.

Por que existe: `cline-cli` lee por su cuenta `.clinerules` y `.cline/rules/*.md`; `agy`
(Antigravity) NO los lee, asi que hasta hoy trabajaba sin las reglas del repo (solo con el
SKILL del rol y la tarea que viajan en `-p`). Este modulo es la fuente unica de esas reglas
para agy: las LEE del disco en orden determinista y las entrega al hook `SessionStart`
(`src/core/contexto_agy.py`), sin copiar su texto al codigo (una regla se edita en su archivo,
nunca aqui).

Tambien concentra el PRE-CHEQUEO fail-closed de la preparacion de agy: si falta `hooks.json`,
alguno de sus adaptadores o algun archivo de reglas, `verificar_hooks_agy` lanza
`HooksAgyError` y el despacho NO lanza agy. Compensa que los hooks de workspace de agy hacen
FAIL OPEN ante fallo de arranque, timeout o JSON invalido: sin hooks, agy correria sin barrera
F2 y sin contexto, en silencio. El pre-chequeo valida ademas la FORMA de cada evento
(`EVENTOS_CON_MATCHER` vs `EVENTOS_CON_HANDLERS_DIRECTOS`): agy descarta el archivo COMPLETO si
una sola entrada no tiene la forma que espera, asi que un `hooks.json` mal formado equivale a no
tener hooks.

Lo usan `contexto_agy` (hook SessionStart), `bolsas_motores.preparar_ejecucion` y
`memoria_consolidador.construir_comando_ejecutor` (pre-chequeo antes de lanzar agy).
"""

from __future__ import annotations

import json
from pathlib import Path

__all__ = [
    "ADAPTADORES_AGY",
    "ARCHIVOS_REGLAS_RAIZ",
    "DIRECTORIO_REGLAS",
    "EVENTOS_AGY",
    "EVENTOS_CON_HANDLERS_DIRECTOS",
    "EVENTOS_CON_MATCHER",
    "HOOKS_AGY",
    "ContextoWorkspaceError",
    "HooksAgyError",
    "construir_contexto",
    "errores_forma_hooks_agy",
    "faltantes_hooks_agy",
    "faltantes_reglas",
    "leer_reglas",
    "rutas_reglas",
    "verificar_hooks_agy",
]

#: Raiz del repo (este archivo vive en `src/core/`).
RAIZ_REPO = Path(__file__).resolve().parents[2]

#: Reglas de la raiz: SIEMPRE primero y en este orden (es el archivo de mayor jerarquia).
ARCHIVOS_REGLAS_RAIZ = (".clinerules",)
#: Directorio de reglas por tema: se leen TODOS sus `*.md` en orden alfabetico.
DIRECTORIO_REGLAS = ".cline/rules"
#: Reglas por tema que el contrato exige (si falta una, el pre-chequeo la nombra). Declarar el
#: NOMBRE no es copiar la regla: el texto siempre se lee de su archivo.
ARCHIVOS_REGLAS_OBLIGATORIOS = (
    ".cline/rules/00-memoria.md",
    ".cline/rules/flujo_autonomo.md",
)

#: Configuracion de los hooks nativos de agy (rutas relativas a la raiz del repo).
HOOKS_AGY = ".agents/hooks.json"
#: Adaptador obligatorio de cada evento: sin el, el evento no tiene barrera/contexto.
ADAPTADORES_AGY = {
    "PreToolUse": ".agents/hooks/guard_agy.cmd",
    "SessionStart": ".agents/hooks/contexto_agy.cmd",
}
#: Eventos que `hooks.json` DEBE declarar (fail-closed si falta uno).
EVENTOS_AGY = tuple(ADAPTADORES_AGY)
#: Eventos cuyo valor es una lista de GRUPOS `{"matcher": ..., "hooks": [...]}`.
EVENTOS_CON_MATCHER = ("PreToolUse", "PostToolUse")
#: Eventos cuyo valor es una lista DIRECTA de handlers `{"type": ..., "command": ...}`.
#: agy NO acepta en ellos el envoltorio `matcher`/`hooks` y, si una sola entrada tiene la forma
#: equivocada, descarta el archivo COMPLETO (log real de agy 1.6.7: `Failed to parse hooks file
#: .agents\hooks.json: invalid hook "contexto-workspace-agy": SessionStart[0]: command hook must
#: specify 'command'`): la sesion arranca entonces SIN ningun hook (fail-open silencioso).
EVENTOS_CON_HANDLERS_DIRECTOS = ("SessionStart", "PreInvocation", "PostInvocation", "Stop")


class ContextoWorkspaceError(RuntimeError):
    """No se pudo construir el contexto de workspace (archivo de reglas ausente o ilegible)."""


class HooksAgyError(ContextoWorkspaceError):
    """La preparacion de agy esta incompleta: no se lanza agy (fail-closed, sin fallback)."""


def _base(raiz: Path | str | None) -> Path:
    """Raiz del repo sobre la que se resuelven las rutas (por defecto la de este archivo)."""
    return Path(raiz) if raiz is not None else RAIZ_REPO


def _relativa(ruta: Path, base: Path) -> str:
    """Ruta relativa con `/` (y la absoluta si quedara fuera de la raiz)."""
    try:
        return ruta.relative_to(base).as_posix()
    except ValueError:
        return ruta.as_posix()


def rutas_reglas(raiz: Path | str | None = None) -> list[Path]:
    """Archivos de reglas del workspace, en orden determinista.

    Primero los de `ARCHIVOS_REGLAS_RAIZ` (`.clinerules`) y despues TODOS los
    `<DIRECTORIO_REGLAS>/*.md` ordenados alfabeticamente, incluidos los obligatorios aunque
    falten (asi el pre-chequeo puede nombrarlos). Dos corridas devuelven la misma lista.
    """
    base = _base(raiz)
    directorio = base / DIRECTORIO_REGLAS
    nombres = (
        {ruta.relative_to(base).as_posix() for ruta in directorio.glob("*.md") if ruta.is_file()}
        if directorio.is_dir()
        else set()
    )
    nombres.update(ARCHIVOS_REGLAS_OBLIGATORIOS)
    return [base / nombre for nombre in ARCHIVOS_REGLAS_RAIZ] + [
        base / nombre for nombre in sorted(nombres)
    ]


def faltantes_reglas(raiz: Path | str | None = None) -> list[str]:
    """Rutas de reglas ausentes (obligatorias incluidas) y el directorio vacio si no hay `.md`."""
    base = _base(raiz)
    faltan = [_relativa(ruta, base) for ruta in rutas_reglas(base) if not ruta.is_file()]
    directorio = base / DIRECTORIO_REGLAS
    if not any(directorio.glob("*.md")):
        faltan.append(f"{DIRECTORIO_REGLAS}/*.md")
    return faltan



def leer_reglas(raiz: Path | str | None = None) -> list[tuple[str, str]]:
    """Devuelve `[(ruta_relativa, texto), ...]` de las reglas del workspace.

    Fail-closed: si falta algun archivo de reglas (o el directorio queda vacio) lanza
    `ContextoWorkspaceError` nombrando lo que falta. Nunca se inventa ni se resume el texto.
    """
    base = _base(raiz)
    faltan = faltantes_reglas(base)
    if faltan:
        raise ContextoWorkspaceError(
            "faltan archivos de reglas del workspace: " + ", ".join(faltan)
        )
    piezas: list[tuple[str, str]] = []
    for ruta in rutas_reglas(base):
        try:
            texto = ruta.read_text(encoding="utf-8")
        except OSError as exc:
            raise ContextoWorkspaceError(f"no se pudo leer {_relativa(ruta, base)}: {exc}") from exc
        piezas.append((_relativa(ruta, base), texto))
    return piezas


def construir_contexto(raiz: Path | str | None = None) -> str:
    """Contexto de workspace completo (reglas literales, con su ruta como titulo).

    El texto NO se redacta aqui: el adaptador del hook pasa el resultado por
    `src.core.redaccion.redactar_texto` antes de entregarlo a agy.
    """
    piezas = leer_reglas(raiz)
    lineas = [
        "# CONTEXTO DE WORKSPACE (reglas del repo)",
        "> Inyectado por el hook SessionStart de agy: son las mismas reglas que lee Cline.",
        "> Fuente unica: los archivos citados abajo; su texto no se copia al codigo.",
        "",
    ]
    for ruta, texto in piezas:
        lineas.append(f"## {ruta}")
        lineas.append(texto.strip())
        lineas.append("")
    return "\n".join(lineas)


def _leer_hooks(base: Path) -> object:
    """Contenido de `hooks.json` ya parseado, o `None` si falta o no es JSON valido."""
    try:
        return json.loads((base / HOOKS_AGY).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _comando(handler: object) -> str | None:
    """`command` no vacio de un handler de agy, o `None` si no lo declara."""
    if isinstance(handler, dict):
        comando = str(handler.get("command") or "").strip()
        return comando or None
    return None


def _comandos_de_entrada(
    nombre: str, evento: str, indice: int, entrada: object, errores: list[str]
) -> list[str]:
    """Comandos validos de UNA entrada de un evento; si la forma es invalida, la anota."""
    ubicacion = f"{HOOKS_AGY}: '{nombre}.{evento}[{indice}]'"
    if evento in EVENTOS_CON_HANDLERS_DIRECTOS:
        comando = _comando(entrada)
        if comando is None:
            errores.append(
                f"{ubicacion} debe declarar 'command' directamente (agy rechaza el envoltorio "
                "matcher/hooks en este evento y descarta TODO el archivo)"
            )
            return []
        return [comando]
    grupo = entrada.get("hooks") if isinstance(entrada, dict) else None
    if isinstance(grupo, list) and grupo:
        comandos: list[str] = []
        for subindice, handler in enumerate(grupo):
            comando = _comando(handler)
            if comando is None:
                errores.append(f"{ubicacion}.hooks[{subindice}] no declara 'command'")
            else:
                comandos.append(comando)
        return comandos
    comando = _comando(entrada)
    if evento in EVENTOS_CON_MATCHER or comando is None:
        errores.append(
            f"{ubicacion} debe ser un grupo {{\"matcher\", \"hooks\"}} (agy rechaza el handler "
            "directo en este evento)"
        )
        return []
    # Evento que este modulo no conoce: se acepta el handler directo, no se inventan reglas.
    return [comando]


def _analizar_hooks(datos: object) -> tuple[dict[str, list[str]], list[str]]:
    """Lee `hooks.json` aplicando la FORMA que agy acepta en cada evento.

    Devuelve `(comandos_por_evento, errores)`. `PreToolUse`/`PostToolUse` exigen grupos
    `{"matcher", "hooks"}`; `SessionStart`, `PreInvocation`, `PostInvocation` y `Stop` exigen los
    handlers DIRECTOS bajo la clave del evento. Una sola entrada con la forma equivocada hace que
    agy descarte el archivo COMPLETO (la sesion arranca sin ningun hook), asi que esos errores
    deben hacer fallar el pre-chequeo: aqui solo se reportan, quien decide es
    `faltantes_hooks_agy`.
    """
    eventos: dict[str, list[str]] = {}
    errores: list[str] = []
    if not isinstance(datos, dict):
        return eventos, [f"{HOOKS_AGY}: la raiz debe ser un objeto de hooks con nombre"]
    for nombre, configuracion in datos.items():
        if not isinstance(configuracion, dict):
            errores.append(f"{HOOKS_AGY}: '{nombre}' debe ser un objeto con eventos")
            continue
        for clave, entradas in configuracion.items():
            evento = str(clave)
            if not isinstance(entradas, list):
                errores.append(f"{HOOKS_AGY}: '{nombre}.{evento}' debe ser una lista de hooks")
                continue
            comandos = eventos.setdefault(evento, [])
            for indice, entrada in enumerate(entradas):
                comandos.extend(
                    _comandos_de_entrada(str(nombre), evento, indice, entrada, errores)
                )
    return eventos, errores


def _eventos_declarados(raiz: Path | str | None = None) -> dict[str, list[str]]:
    """Mapa `{evento: [comando, ...]}` con las declaraciones VALIDAS de `hooks.json`."""
    eventos, _errores = _analizar_hooks(_leer_hooks(_base(raiz)))
    return eventos


def errores_forma_hooks_agy(raiz: Path | str | None = None) -> list[str]:
    """Declaraciones de `hooks.json` que agy rechazaria (dejando la sesion SIN ningun hook)."""
    base = _base(raiz)
    if not (base / HOOKS_AGY).is_file():
        return [HOOKS_AGY]
    datos = _leer_hooks(base)
    if datos is None:
        return [f"{HOOKS_AGY}: no es JSON valido"]
    return _analizar_hooks(datos)[1]


def faltantes_hooks_agy(raiz: Path | str | None = None) -> list[str]:
    """Piezas ausentes o INVALIDAS de la preparacion de agy: `hooks.json`, eventos y adaptadores.

    Ademas de existir, cada comando declarado en `hooks.json` debe tener la forma que agy acepta
    para su evento y apuntar a un archivo real (las rutas relativas de un hook se resuelven contra
    el directorio que contiene `hooks.json`, es decir `.agents/`).
    """
    base = _base(raiz)
    configuracion = base / HOOKS_AGY
    if not configuracion.is_file():
        return [HOOKS_AGY]
    datos = _leer_hooks(base)
    if datos is None:
        return [f"{HOOKS_AGY}: no es JSON valido"]
    eventos, errores = _analizar_hooks(datos)
    faltan: list[str] = list(errores)
    for evento, adaptador in ADAPTADORES_AGY.items():
        if evento not in eventos:
            faltan.append(f"{HOOKS_AGY}: sin hook '{evento}'")
        elif not eventos[evento]:
            faltan.append(f"{HOOKS_AGY}: '{evento}' no declara ningun comando valido")
        if not (base / adaptador).is_file():
            faltan.append(adaptador)
        for comando in eventos.get(evento) or []:
            destino = (configuracion.parent / comando.replace("\\", "/")).resolve()
            if not destino.is_file():
                faltan.append(
                    f"{HOOKS_AGY}: '{evento}' apunta a un archivo inexistente ({comando})"
                )
    return faltan


def verificar_hooks_agy(raiz: Path | str | None = None) -> None:
    """Pre-chequeo fail-closed antes de lanzar agy (hooks + reglas del workspace).

    Lanza `HooksAgyError` con la lista exacta de lo que falta. Sin esta preparacion agy
    correria SIN barrera F2 y SIN contexto, porque sus hooks de workspace hacen fail-open.
    """
    base = _base(raiz)
    faltan = faltantes_hooks_agy(base) + faltantes_reglas(base)
    if faltan:
        raise HooksAgyError(
            "agy no se lanza: preparacion del workspace incompleta ("
            + "; ".join(faltan)
            + "). Sin hooks ni reglas agy correria sin barrera F2 y sin contexto: "
            "restaura los archivos o pide a 'arquitecto-ecosistema' que los repare."
        )

