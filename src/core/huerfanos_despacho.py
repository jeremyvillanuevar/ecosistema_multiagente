"""Deteccion y cierre de hijos de despacho HUERFANOS, sin tocar la infraestructura de Cline.

Motivacion (26-dic-2026, encargo `procesos_runbook_ubicacion`): tres hijos de despacho murieron
en silencio (`muerte_silenciosa_sin_done`) y el ledger los dejo en `lanzado`. El cierre de un
huerfano YA existia (`ledger._cerrar_muerte_silenciosa`, que usa
`lock_workspace.verificar_lock_workspace`), pero solo se disparaba **si habia lock**: un huerfano
sin lock se quedaba abierto. Ademas `ledger.recuperar_despacho_muerto` solo actua dentro de la
ventana de 90 s (`IDEMPOTENCIA_EN_VUELO_SEGUNDOS`), asi que pasado ese plazo nadie lo cerraba.

Que hace este modulo: recorrer `logs/deleg_<tag>.meta.json` y, para cada grupo **sin**
`deleg_<tag>.cierre.json` cuyo `pid` del meta ya esta MUERTO, cerrarlo como `fallido` con el
motivo canonico `muerte_silenciosa_sin_done` reutilizando `_cerrar_muerte_silenciosa` (no se
duplica el cierre).

Por que NUNCA puede tocar la infraestructura de Cline Desktop (hub + backend):

1. **No enumera procesos.** La identidad de un hijo de despacho es su `deleg_<tag>.meta.json`
   (con `pid`, `clave` y `salida`); el hub (`--cline-hub-daemon`) y el backend
   (`...\\bin\\desktop-backend\\index.js`) no tienen meta y no viven en `logs/`, asi que jamas
   entran como candidatos.
2. **No mata procesos.** "Cerrar" un huerfano aqui significa escribir su `.cierre.json` y anotar
   `fallido` en el ledger; el proceso ya esta muerto por definicion. Un `Stop-Process -Name
   cline-cli` mataria el hub y el backend de la app; este modulo no tiene ninguna ruta que envie
   senales.
3. **Veto explicito.** `clasificar_linea_comandos` marca como `infraestructura` toda linea con
   `--cline-hub-daemon`, `desktop-backend` o `--cline-hub`, y `cerrar` veta cualquier huerfano
   cuyo pid siga VIVO en el momento del cierre (carrera con un relanzamiento).

Solo lectura salvo en `cerrar` (opt-in de la CLI con `--cerrar`). Sin red, sin `.env` y sin
variables de entorno: el directorio de logs se inyecta.

Uso:
    python -m src.core.huerfanos_despacho             # diagnostico legible (no escribe)
    python -m src.core.huerfanos_despacho --json      # una linea JSON
    python -m src.core.huerfanos_despacho --check     # rc 0 sin huerfanos; rc 1 si hay alguno
    python -m src.core.huerfanos_despacho --cerrar    # OPT-IN: los cierra como fallidos
    python -m src.core.huerfanos_despacho --clasificar "<linea de comandos>"
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parents[2]
_LOGS_DEFAULT = _ROOT / "logs"

# Clasificacion de una linea de comandos observada en el sistema.
INFRAESTRUCTURA = "infraestructura"
DESPACHO = "despacho"
DESCONOCIDO = "desconocido"

# Subcadenas que SOLO aparecen en la infraestructura de Cline Desktop (hub y backend).
_PATRONES_INFRAESTRUCTURA = (
    "--cline-hub-daemon",
    "--cline-hub",
    "desktop-backend",
    "\\appdata\\local\\cline\\bin\\",
)
# Subcadenas propias de un hijo de despacho lanzado por `src.core.runner`.
_PATRONES_DESPACHO = ("--provider", "--model", "--cwd")

# Motivo canonico del cierre (el mismo que escribe `ledger._cerrar_muerte_silenciosa`).
MOTIVO_MUERTE_SILENCIOSA = "muerte_silenciosa_sin_done"
# Estado del ledger de idempotencia que significa "despacho lanzado y nunca cerrado".
ESTADO_LANZADO = "lanzado"

# Estados de un grupo `deleg_<tag>.*` vistos por `inventariar`.
GRUPO_CERRADO = "cerrado"
GRUPO_EN_CURSO = "en_curso"
GRUPO_HUERFANO = "huerfano"
GRUPO_SIN_PID = "sin_pid"
GRUPO_CON_DONE = "con_done_sin_cierre"
GRUPO_ILEGIBLE = "ilegible"


@dataclass(frozen=True)
class Grupo:
    """Un grupo `deleg_<tag>.*` con su estado, su `pid` y su motivo legible."""

    tag: str
    estado: str
    pid: int | None
    clave: str | None
    agent_id: str | None
    salida: Path
    motivo: str

    @property
    def es_huerfano(self) -> bool:
        """True solo si el grupo es un hijo de despacho muerto sin cierre."""
        return self.estado == GRUPO_HUERFANO

    def como_dict(self) -> dict[str, Any]:
        """Version serializable (JSON) del grupo."""
        return {
            "tag": self.tag,
            "estado": self.estado,
            "pid": self.pid,
            "clave": self.clave,
            "agent_id": self.agent_id,
            "salida": str(self.salida),
            "motivo": self.motivo,
        }


# --- Clasificacion de lineas de comandos (pura) -------------------------------------------


def clasificar_linea_comandos(linea: str | None) -> str:
    """`infraestructura` | `despacho` | `desconocido` para una linea de comandos observada.

    Es el criterio que distingue el hub/backend de Cline Desktop (que NO se debe cerrar) de un
    hijo de despacho (que si). Se aplica de forma conservadora: primero la infraestructura, porque
    un falso `despacho` sobre el hub romperia la app, y un falso `infraestructura` solo hace que un
    huerfano se reporte y no se cierre.
    """
    texto = (linea or "").strip().lower()
    if not texto:
        return DESCONOCIDO
    if any(patron in texto for patron in _PATRONES_INFRAESTRUCTURA):
        return INFRAESTRUCTURA
    if any(patron in texto for patron in _PATRONES_DESPACHO):
        return DESPACHO
    return DESCONOCIDO


def es_infraestructura_de_cline(linea: str | None) -> bool:
    """True si la linea pertenece al hub o al backend de Cline Desktop (nunca se cierra)."""
    return clasificar_linea_comandos(linea) == INFRAESTRUCTURA


# --- Deteccion (lectura pura) --------------------------------------------------------------


def _pid_vivo_por_defecto(pid: Any) -> bool:
    """`presupuesto.pid_vivo` (import diferido: el modulo se importa sin dependencias)."""
    from src.core.presupuesto import pid_vivo

    return pid_vivo(pid)


def _leer_json(ruta: Path) -> dict:
    """JSON de un archivo; dict vacio si falta, es ilegible o no es un objeto."""
    try:
        datos = json.loads(ruta.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return datos if isinstance(datos, dict) else {}


def _pid_valido(valor: Any) -> int | None:
    """`pid` como entero positivo; None si falta o no es un entero (bool excluido)."""
    if isinstance(valor, bool) or not isinstance(valor, int) or valor <= 0:
        return None
    return valor


def _hay_done(salida: Path) -> bool:
    """True si la salida ya contiene el evento de fin (`done`/`run_result`) del hijo."""
    from src.core.eventos import buscar_evento_done

    return buscar_evento_done(salida) is not None


def inventariar(
    directorio: Path | str | None = None,
    pid_vivo: Callable[[Any], bool] | None = None,
    con_done: Callable[[Path], bool] | None = None,
) -> dict[str, Any]:
    """Inventario de los grupos `deleg_<tag>.*` sin cierre, con su estado (no escribe nada).

    Devuelve `{directorio, grupos, resumen}`. `resumen` conserva las tres claves historicas que
    publica `salud.leer_grupos_deleg` (`con_meta`, `sin_cierre`, `muerte_silenciosa`) para que
    ambos chequeos hablen del mismo criterio.
    """
    base = Path(directorio) if directorio is not None else _LOGS_DEFAULT
    vivo = pid_vivo if pid_vivo is not None else _pid_vivo_por_defecto
    tiene_done = con_done if con_done is not None else _hay_done
    metas = sorted(base.glob("deleg_*.meta.json")) if base.is_dir() else []

    grupos: list[Grupo] = []
    for ruta_meta in metas:
        tag = ruta_meta.name[len("deleg_") : -len(".meta.json")]
        if (base / f"deleg_{tag}.cierre.json").exists():
            continue  # ya cerrado: no es asunto de este modulo
        salida = base / f"deleg_{tag}.out.json"
        meta = _leer_json(ruta_meta)
        pid = _pid_valido(meta.get("pid"))
        clave = meta.get("clave") if isinstance(meta.get("clave"), str) else None
        agent_id = meta.get("agent_id") if isinstance(meta.get("agent_id"), str) else None
        if not meta:
            grupos.append(
                Grupo(tag, GRUPO_ILEGIBLE, None, None, None, salida, "meta ilegible: se conserva")
            )
            continue
        if pid is None:
            grupos.append(
                Grupo(
                    tag,
                    GRUPO_SIN_PID,
                    None,
                    clave,
                    agent_id,
                    salida,
                    "meta sin pid: no hay proceso que juzgar",
                )
            )
            continue
        if vivo(pid):
            grupos.append(
                Grupo(
                    tag,
                    GRUPO_EN_CURSO,
                    pid,
                    clave,
                    agent_id,
                    salida,
                    f"despacho en curso (pid {pid} vivo)",
                )
            )
            continue
        if tiene_done(salida):
            grupos.append(
                Grupo(
                    tag,
                    GRUPO_CON_DONE,
                    pid,
                    clave,
                    agent_id,
                    salida,
                    "el hijo termino (evento done) pero nadie escribio el cierre",
                )
            )
            continue
        grupos.append(
            Grupo(
                tag,
                GRUPO_HUERFANO,
                pid,
                clave,
                agent_id,
                salida,
                f"pid {pid} muerto, sin evento done y sin cierre ({MOTIVO_MUERTE_SILENCIOSA})",
            )
        )

    resumen = {
        "con_meta": len(metas),
        "sin_cierre": len(grupos),
        "muerte_silenciosa": sum(1 for grupo in grupos if grupo.es_huerfano),
        "en_curso": sum(1 for grupo in grupos if grupo.estado == GRUPO_EN_CURSO),
        "con_done_sin_cierre": sum(1 for grupo in grupos if grupo.estado == GRUPO_CON_DONE),
        "sin_pid": sum(1 for grupo in grupos if grupo.estado == GRUPO_SIN_PID),
        "ilegible": sum(1 for grupo in grupos if grupo.estado == GRUPO_ILEGIBLE),
    }
    return {"directorio": str(base), "grupos": grupos, "resumen": resumen}


def detectar(
    directorio: Path | str | None = None,
    pid_vivo: Callable[[Any], bool] | None = None,
    con_done: Callable[[Path], bool] | None = None,
) -> list[Grupo]:
    """Solo los huerfanos: `deleg_*.meta.json` con `pid` muerto y sin `.cierre.json`."""
    return [
        grupo
        for grupo in inventariar(directorio, pid_vivo, con_done)["grupos"]
        if grupo.es_huerfano
    ]


# --- Ledger: claves que quedaron en `lanzado` ----------------------------------------------


def _ultimo_por_clave(registros: list[dict]) -> dict[str, dict]:
    """Ultimo registro de cada clave del ledger de idempotencia (orden de aparicion)."""
    ultimo: dict[str, dict] = {}
    for registro in registros:
        clave = registro.get("clave")
        if isinstance(clave, str) and clave:
            ultimo[clave] = registro
    return ultimo


def claves_sin_cerrar(panel: Path | str | None = None) -> list[dict]:
    """Registros del ledger cuyo ULTIMO estado por clave sigue siendo `lanzado`.

    Es la otra cara del mismo sintoma que los grupos huerfanos: un despacho que se lanzo y que
    nadie cerro. `salud` lo publica como `IDEM-SIN-CIERRE`.
    """
    from src.core.ledger import leer_ledger

    registros = leer_ledger(Path(panel) if panel is not None else None)
    return [
        registro
        for registro in _ultimo_por_clave(registros).values()
        if registro.get("estado") == ESTADO_LANZADO
    ]


def claves_conciliables(panel: Path | str | None = None) -> list[dict]:
    """Claves en `lanzado` cuyo grupo YA tiene `.cierre.json`: deriva real del ledger.

    Es la unica clase que `--check` marca como fallo de libro: una clave sin cierre en disco esta
    en vuelo (o es un huerfano, que detectan los grupos) y no se toca aqui.
    """
    from src.core.eventos import _ruta_hermana

    conciliables: list[dict] = []
    for registro in claves_sin_cerrar(panel):
        salida = Path(str(registro.get("salida") or ""))
        ruta_cierre = _ruta_hermana(salida, "cierre") if str(salida) else None
        if ruta_cierre is not None and ruta_cierre.exists():
            conciliables.append(registro)
    return conciliables


def reconciliar_ledger(panel: Path | str | None = None) -> dict[str, Any]:
    """Anota en el ledger el estado terminal de las claves que quedaron en `lanzado`.

    Caso real (`4d356329de90`, 26-dic-2026): un relanzamiento volvio a escribir `lanzado` y el
    cierre del hijo se guardo en su `.cierre.json`, pero el ledger nunca recibio el estado final;
    `IDEM-SIN-CIERRE` quedaba degradado para siempre aunque el despacho estuviera cerrado.

    Solo se concilia una clave cuyo grupo YA tiene `.cierre.json` (se copia su estado, no se
    inventa); las que no tienen cierre se informan como `pendiente`. No toca procesos ni borra.
    """
    from src.core.eventos import _ruta_hermana
    from src.core.ledger import anotar_despacho, ruta_ledger

    panel_real = Path(panel) if panel is not None else ruta_ledger()
    conciliadas: list[dict[str, Any]] = []
    pendientes: list[dict[str, Any]] = []
    conciliables = {str(registro.get("clave")) for registro in claves_conciliables(panel)}
    for registro in claves_sin_cerrar(panel):
        clave = str(registro.get("clave"))
        if clave not in conciliables:
            pendientes.append({"clave": clave, "motivo": "sin cierre en disco: sigue en vuelo"})
            continue
        salida = Path(str(registro.get("salida") or ""))
        ruta_cierre = _ruta_hermana(salida, "cierre")
        cierre = _leer_json(ruta_cierre)
        extra: dict[str, Any] = {"salida": str(salida), "reconciliado_desde": str(ruta_cierre)}
        for campo in ("motivo", "verificado", "agent_id", "pid"):
            if cierre.get(campo) is not None:
                extra[campo] = cierre[campo]
        estado = str(cierre.get("estado") or "fallido")
        anotar_despacho(clave, panel_real, estado=estado, extra=extra)
        conciliadas.append({"clave": clave, "estado": estado})
    return {"conciliadas": conciliadas, "pendientes": pendientes}


# --- Cierre (unico punto que escribe) ------------------------------------------------------


def cerrar(
    grupos: list[Grupo],
    panel: Path | str | None = None,
    pid_vivo: Callable[[Any], bool] | None = None,
) -> dict[str, Any]:
    """Cierra los huerfanos como `fallido` con `ledger._cerrar_muerte_silenciosa`.

    Reglas duras (fail-closed):
    - Solo se cierra un grupo en estado `huerfano`; cualquier otro estado se VETA.
    - Si el `pid` resulta estar vivo en este instante (relanzamiento en carrera), se VETA: no se
      toca un despacho en curso.
    - No se envia ninguna senal a ningun proceso: el huerfano ya esta muerto. "Cerrar" aqui es
      escribir su `.cierre.json` y anotar `fallido` en el ledger de idempotencia.
    """
    from src.core.ledger import _cerrar_muerte_silenciosa

    vivo = pid_vivo if pid_vivo is not None else _pid_vivo_por_defecto
    cerrados: list[dict[str, Any]] = []
    vetados: list[dict[str, Any]] = []
    for grupo in grupos:
        if not grupo.es_huerfano:
            vetados.append({**grupo.como_dict(), "veto": "no es un huerfano"})
            continue
        if grupo.pid is not None and vivo(grupo.pid):
            vetados.append({**grupo.como_dict(), "veto": f"el pid {grupo.pid} esta vivo"})
            continue
        cierre = _cerrar_muerte_silenciosa(
            grupo.salida,
            clave=grupo.clave,
            panel=Path(panel) if panel is not None else None,
            agent_id=grupo.agent_id,
            pid=grupo.pid,
        )
        cerrados.append(
            {
                "tag": grupo.tag,
                "pid": grupo.pid,
                "agent_id": grupo.agent_id,
                "estado": cierre.get("estado"),
                "motivo": cierre.get("motivo"),
            }
        )
    return {"cerrados": cerrados, "vetados": vetados}


# --- Presentacion y CLI --------------------------------------------------------------------


def formatear(
    inventario: dict[str, Any],
    aplicado: dict[str, Any] | None = None,
    ledger_en_lanzado: int = 0,
    conciliado: dict[str, Any] | None = None,
) -> str:
    """Texto legible del inventario (y del resultado del cierre si se aplico)."""
    resumen = inventario["resumen"]
    lineas = [
        f"Huerfanos de despacho - {inventario['directorio']}",
        (
            f"Grupos con meta: {resumen['con_meta']} | sin cierre: {resumen['sin_cierre']} | "
            f"huerfanos: {resumen['muerte_silenciosa']} | en curso: {resumen['en_curso']} | "
            f"con done sin cierre: {resumen['con_done_sin_cierre']}"
        ),
        f"Claves del ledger en 'lanzado' con cierre ya escrito (deriva): {ledger_en_lanzado}",
        "",
    ]
    for grupo in inventario["grupos"]:
        lineas.append(f"  {grupo.tag}  [{grupo.estado}]  pid={grupo.pid}  {grupo.motivo}")
    if not inventario["grupos"]:
        lineas.append("  (ningun grupo sin cierre)")
    lineas.append("")
    if aplicado is None:
        lineas.append("MODO SECO: no se escribio nada. Para cerrar los huerfanos: --cerrar")
    else:
        lineas.append(f"CERRADOS: {len(aplicado['cerrados'])} | vetados: {len(aplicado['vetados'])}")
        for cerrado in aplicado["cerrados"]:
            lineas.append(f"  cerrado {cerrado['tag']} (pid {cerrado['pid']}) -> {cerrado['estado']}")
        for veto in aplicado["vetados"]:
            lineas.append(f"  VETADO {veto['tag']}: {veto['veto']}")
        if conciliado is not None:
            lineas.append(f"LEDGER conciliado: {len(conciliado['conciliadas'])}")
            for linea in conciliado["conciliadas"]:
                lineas.append(f"  conciliada {linea['clave'][:12]} -> {linea['estado']}")
    return "\n".join(lineas)


def _main(argv: list[str] | None = None) -> int:
    """CLI: diagnostico en seco por defecto; `--cerrar` es el unico opt-in que escribe."""
    from src.core.consola import habilitar_utf8

    habilitar_utf8()  # consola cp1252 de Windows

    parser = argparse.ArgumentParser(
        prog="python -m src.core.huerfanos_despacho",
        description=(
            "Detecta hijos de despacho huerfanos (meta con pid muerto y sin cierre) y, con "
            "--cerrar, los cierra como fallidos. Nunca toca la infraestructura de Cline."
        ),
    )
    parser.add_argument("--dir", metavar="RUTA", default=None, help="Directorio de logs (./logs)")
    parser.add_argument("--json", action="store_true", help="Salida JSON de una linea")
    parser.add_argument(
        "--check", action="store_true", help="rc 0 si no hay huerfanos; rc 1 si hay alguno"
    )
    parser.add_argument(
        "--cerrar", action="store_true", help="OPT-IN: cierra los huerfanos como fallidos"
    )
    parser.add_argument(
        "--clasificar", metavar="LINEA", default=None, help="clasifica una linea de comandos"
    )
    args = parser.parse_args(argv)

    if args.clasificar is not None:
        clase = clasificar_linea_comandos(args.clasificar)
        if args.json:
            print(json.dumps({"clase": clase}, ensure_ascii=False))
        else:
            print(f"{clase}: {args.clasificar.strip()}")
        return 0

    inventario = inventariar(args.dir)
    conciliables = claves_conciliables()
    aplicado = None
    conciliado = None
    if args.cerrar:
        aplicado = cerrar(inventario["grupos"])
        conciliado = reconciliar_ledger()

    if args.json:
        datos = {
            "directorio": inventario["directorio"],
            "resumen": inventario["resumen"],
            "grupos": [grupo.como_dict() for grupo in inventario["grupos"]],
            "ledger_en_lanzado": len(conciliables),
            "aplicado": aplicado,
            "conciliado": conciliado,
        }
        print(json.dumps(datos, ensure_ascii=False))
    else:
        print(formatear(inventario, aplicado, len(conciliables), conciliado))

    if args.check:
        # El rc se mide sobre el estado FINAL (tras `--cerrar`), no sobre el que se mostro.
        quedan_huerfanos = bool(detectar(args.dir))
        quedan_claves = bool(claves_conciliables())
        return 1 if (quedan_huerfanos or quedan_claves) else 0
    return 0


if __name__ == "__main__":
    sys.exit(_main())
