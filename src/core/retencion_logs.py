"""Retencion minima de `logs/` (auditoria 14-dic, Bloque E3, hallazgo H-12).

Motivacion:
    `logs/` crecia sin cota (~39 MB, 77 archivos): `deleg_<tag>.out.json` de hasta 7 MB,
    `ecosistema.log` de 3,4 MB escrito por un `logging.FileHandler` SIN rotacion. Nadie
    borraba nada, nunca.

Diseno (dos capas, cada una con su propia garantia):
    1. Rotacion en el origen: `src.core.logging_config` usa `RotatingFileHandler`
       (`RotacionSegura`), asi el log de la aplicacion NO puede pasar de
       `maxBytes * (backupCount + 1)`.
    2. Retencion de artefactos de despacho (`deleg_*`) y de los backups `*.log.N`: este
       modulo. `planificar()` es PURO (no toca el disco) y `aplicar()` es la unica funcion
       que borra, y solo con el opt-in explicito de la CLI (`--aplicar`).

Reglas duras (fail-closed: ante la duda, CONSERVAR):
    - Nunca se toca `logs/evals/` (banco de evaluacion) ni ningun `.jsonl`
      (`delegacion_idempotencia.jsonl` = idempotencia + costo por flujo para `presupuesto`;
      `model_provenance.jsonl` = auditoria de modelos; `deleg_jeremy_retry_ledger.jsonl`).
      El reporte FinOps y el tope de costo leen SOLO el ledger JSONL, nunca `deleg_*`.
    - Nunca se toca un despacho EN CURSO: un grupo `deleg_<tag>.*` solo es purgable si tiene
      `deleg_<tag>.cierre.json` (lo escribe `delegacion.cerrar_despacho`).
    - Solo se purga lo que casa con la ALLOWLIST (`deleg_<tag>.<sufijo>` y `<nombre>.log.<N>`).
      Todo lo demas (radar_*, db, fixtures) se conserva y se informa como tal.
    - La antiguedad se mide con el archivo MAS NUEVO del grupo (conservador) y por `mtime`.

Solo stdlib. `ahora` es inyectable: las pruebas son hermeticas (`tmp_path`, sin red).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]
# Directorio gobernado por defecto (el mismo que escriben logging_config y delegacion).
_LOGS_DEFAULT = _ROOT / "logs"
# Valores de retencion (sin secretos); se pueden sobreescribir con un JSON propio.
_CONFIG = Path(__file__).resolve().parent / "config_retencion_logs.json"

# Ledgers append-only y datos de evaluacion: jamas se borran, truncan ni rotan.
_NOMBRES_PROTEGIDOS = frozenset(
    {
        "delegacion_idempotencia.jsonl",  # idempotencia + costo por flujo (presupuesto)
        "model_provenance.jsonl",  # procedencia real del modelo (gate_modelos)
        "deleg_jeremy_retry_ledger.jsonl",  # ledger de reintentos
    }
)
# Subdirectorios que ni se enumeran.
_DIRECTORIOS_PROTEGIDOS = frozenset({"evals"})

# Allowlist de artefactos purgables: nada fuera de aqui se puede borrar.
_PATRON_DELEG = re.compile(
    r"^deleg_(?P<tag>[A-Za-z0-9_-]+)\.(?P<resto>out\.json|err\.txt|meta\.json|cierre\.json|tope\.json)$"
)
_PATRON_LOG_ROTADO = re.compile(r"^(?P<base>[A-Za-z0-9_.-]+\.log)\.(?P<indice>\d+)$")

_DIAS_DELEG_DEFAULT = 7.0
_MAX_GRUPOS_DEFAULT = 25
_MAX_MB_DEFAULT = 10.0
_BACKUPS_LOG_DEFAULT = 4

_SEGUNDOS_POR_DIA = 86400.0

TIPO_PURGAR = "purgar"
TIPO_CONSERVAR = "conservar"


@dataclass(frozen=True)
class Accion:
    """Una decision del plan sobre un archivo: `purgar` (con motivo) o `conservar`."""

    ruta: Path
    tipo: str
    motivo: str
    bytes: int


# --- Configuracion ------------------------------------------------------------------------


def cargar_config(ruta=None) -> dict:
    """Config de retencion (`config_retencion_logs.json`); dict vacio si falta o esta corrupto."""
    archivo = _CONFIG if ruta is None else Path(ruta)
    try:
        datos = json.loads(archivo.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return datos if isinstance(datos, dict) else {}


def _numero(valor, defecto: float) -> float:
    """float(valor) si es numerico; `defecto` en otro caso (no se inventan topes)."""
    try:
        return float(valor)
    except (TypeError, ValueError):
        return defecto


def _entero(valor, defecto: int) -> int:
    """int(valor) si es numerico y no negativo; `defecto` en otro caso."""
    try:
        numero = int(valor)
    except (TypeError, ValueError):
        return defecto
    return numero if numero >= 0 else defecto


def _parametros(config=None) -> dict:
    """Parametros efectivos de la retencion (dias, topes y backups)."""
    cfg = cargar_config() if config is None else config
    return {
        "dias_deleg": max(0.0, _numero(cfg.get("dias_retencion_deleg"), _DIAS_DELEG_DEFAULT)),
        "max_grupos": _entero(cfg.get("max_grupos_deleg"), _MAX_GRUPOS_DEFAULT),
        "max_bytes": int(max(0.0, _numero(cfg.get("max_mb_deleg"), _MAX_MB_DEFAULT)) * 1024 * 1024),
        "backups_log": _entero(cfg.get("backups_ecosistema_log"), _BACKUPS_LOG_DEFAULT),
    }


# --- Inventario (solo lectura) ------------------------------------------------------------


def _datos_archivo(ruta: Path):
    """(tamano, mtime) del archivo; None si no se puede leer (=> conservar)."""
    try:
        estado = ruta.stat()
    except OSError:
        return None
    return estado.st_size, estado.st_mtime


def _inventariar(base: Path):
    """Clasifica el contenido de `base` en grupos `deleg_`, logs rotados y el resto.

    No sigue symlinks ni entra en `_DIRECTORIOS_PROTEGIDOS` (evals/): lo que no se enumera
    no se puede borrar por error. Devuelve (grupos, rotados, otros).
    """
    grupos: dict[str, dict[str, Path]] = {}
    rotados: dict[str, list[tuple[int, Path]]] = {}
    otros: list[Path] = []
    for entrada in sorted(base.iterdir(), key=lambda p: p.name):
        if entrada.name in _DIRECTORIOS_PROTEGIDOS:
            continue
        if entrada.is_symlink() or not entrada.is_file():
            continue
        casado = _PATRON_DELEG.match(entrada.name)
        if casado:
            grupos.setdefault(casado.group("tag"), {})[casado.group("resto")] = entrada
            continue
        rotado = _PATRON_LOG_ROTADO.match(entrada.name)
        if rotado:
            rotados.setdefault(rotado.group("base"), []).append((int(rotado.group("indice")), entrada))
            continue
        otros.append(entrada)
    return grupos, rotados, otros


def _motivo_conservar_siempre(ruta: Path) -> str | None:
    """Motivo por el que un archivo NUNCA se purga; None si es candidato legitimo."""
    if ruta.name in _NOMBRES_PROTEGIDOS or ruta.suffix.lower() == ".jsonl":
        return "ledger append-only (idempotencia / costo / procedencia): protegido"
    if _PATRON_DELEG.match(ruta.name) or _PATRON_LOG_ROTADO.match(ruta.name):
        return None
    return "fuera de la allowlist de retencion: no se toca"


# --- Planificacion (pura) -----------------------------------------------------------------


def _plan_grupos_deleg(grupos, ahora: float, params: dict) -> list[Accion]:
    """Acciones para los grupos `deleg_<tag>.*` (nunca un despacho en curso)."""
    acciones: list[Accion] = []
    cerrados: list[tuple[str, list[Path], float, int]] = []  # tag, rutas, antiguedad, bytes

    for tag in sorted(grupos):
        archivos = grupos[tag]
        rutas = sorted(archivos.values(), key=lambda p: p.name)
        medidas = {ruta: _datos_archivo(ruta) for ruta in rutas}
        if any(dato is None for dato in medidas.values()):
            for ruta in rutas:
                tam = medidas[ruta][0] if medidas[ruta] else 0
                acciones.append(
                    Accion(ruta, TIPO_CONSERVAR, "no se pudo leer el archivo: se conserva", tam)
                )
            continue
        total = sum(dato[0] for dato in medidas.values())
        if "cierre.json" not in archivos:
            motivo = f"despacho en curso o sin cierre (falta deleg_{tag}.cierre.json): no se toca"
            for ruta in rutas:
                acciones.append(Accion(ruta, TIPO_CONSERVAR, motivo, medidas[ruta][0]))
            continue
        # Conservador: la antiguedad del grupo es la del archivo MAS NUEVO.
        antiguedad = ahora - max(dato[1] for dato in medidas.values())
        cerrados.append((tag, rutas, antiguedad, total))

    purgas: dict[str, str] = {}
    for tag, _rutas, antiguedad, _total in cerrados:
        if antiguedad > params["dias_deleg"] * _SEGUNDOS_POR_DIA:
            purgas[tag] = (
                "grupo cerrado con {:.1f} dias de antiguedad (> {:g} dias de retencion)".format(antiguedad / _SEGUNDOS_POR_DIA, params["dias_deleg"])
            )

    # Tope por numero de grupos: se conservan los `max_grupos` mas RECIENTES.
    conservados = [item for item in cerrados if item[0] not in purgas]
    conservados.sort(key=lambda item: item[2], reverse=True)  # mas antiguos primero
    while len(conservados) > params["max_grupos"]:
        tag, _rutas, antiguedad, _total = conservados.pop(0)
        purgas[tag] = (
            f"excede el tope de {params['max_grupos']} grupos cerrados "
            f"({antiguedad / _SEGUNDOS_POR_DIA:.1f} dias de antiguedad)"
        )

    # Tope por tamano: se purgan los mas antiguos hasta bajar del presupuesto.
    usado = sum(item[3] for item in conservados)
    while conservados and usado > params["max_bytes"]:
        tag, _rutas, antiguedad, total = conservados.pop(0)
        usado -= total
        purgas[tag] = (
            "excede el tope de {:.1f} MB de salidas de despacho ({:.1f} dias de antiguedad)".format(params["max_bytes"] / (1024 * 1024), antiguedad / _SEGUNDOS_POR_DIA)
        )

    for tag, rutas, antiguedad, _total in cerrados:
        motivo = purgas.get(tag)
        for ruta in rutas:
            datos = _datos_archivo(ruta)
            tam = datos[0] if datos else 0
            if motivo:
                acciones.append(Accion(ruta, TIPO_PURGAR, motivo, tam))
            else:
                acciones.append(
                    Accion(
                        ruta,
                        TIPO_CONSERVAR,
                        "grupo cerrado dentro de la retencion (%.1f dias) y de los topes"
                        % (antiguedad / _SEGUNDOS_POR_DIA),
                        tam,
                    )
                )
    return acciones


def _plan_logs_rotados(rotados, params: dict) -> list[Accion]:
    """Acciones para `<nombre>.log.N`: se conservan los N backups MAS NUEVOS (indice menor)."""
    acciones: list[Accion] = []
    for base_name in sorted(rotados):
        lista = sorted(rotados[base_name])  # por indice: .1 es el mas reciente
        for posicion, (_indice, ruta) in enumerate(lista):
            datos = _datos_archivo(ruta)
            tam = datos[0] if datos else 0
            if posicion < params["backups_log"]:
                acciones.append(
                    Accion(
                        ruta,
                        TIPO_CONSERVAR,
                        f"backup de log dentro de los {params['backups_log']} conservados",
                        tam,
                    )
                )
            else:
                acciones.append(
                    Accion(
                        ruta,
                        TIPO_PURGAR,
                        f"backup de log por encima de los {params['backups_log']} conservados",
                        tam,
                    )
                )
    return acciones


def planificar(directorio=None, ahora=None, config=None) -> dict:
    """Plan de retencion SIN tocar el disco (dry-run por construccion).

    Devuelve `{directorio, ahora, parametros, acciones, resumen, error}`. `acciones` incluye
    tambien los archivos que se CONSERVAN y por que: el plan es auditable.
    """
    base = Path(directorio) if directorio is not None else _LOGS_DEFAULT
    params = _parametros(config)
    ahora = time.time() if ahora is None else float(ahora)
    acciones: list[Accion] = []

    if not base.is_dir():
        return {
            "directorio": str(base),
            "ahora": ahora,
            "parametros": params,
            "acciones": [],
            "resumen": {
                "archivos": 0,
                "purgables": 0,
                "bytes_purgables": 0,
                "conservados": 0,
                "bytes_conservados": 0,
                "grupos_sin_cierre": 0,
            },
            "error": "el directorio no existe",
        }

    grupos, rotados, otros = _inventariar(base)
    acciones += _plan_grupos_deleg(grupos, ahora, params)
    acciones += _plan_logs_rotados(rotados, params)
    # Grupos sin cierre: despachos en curso (o interrumpidos sin cerrar). NUNCA se tocan; se
    # informan aparte para que su tamano no se confunda con espacio recuperable.
    sin_cierre = sum(1 for archivos in grupos.values() if "cierre.json" not in archivos)

    for ruta in otros:
        datos = _datos_archivo(ruta)
        tam = datos[0] if datos else 0
        motivo = _motivo_conservar_siempre(ruta) or "no es un artefacto de despacho ni un backup .log.N"
        acciones.append(Accion(ruta, TIPO_CONSERVAR, motivo, tam))

    acciones.sort(key=lambda accion: (accion.tipo != TIPO_PURGAR, accion.ruta.name))
    purgables = [accion for accion in acciones if accion.tipo == TIPO_PURGAR]
    conservados = [accion for accion in acciones if accion.tipo == TIPO_CONSERVAR]
    return {
        "directorio": str(base),
        "ahora": ahora,
        "parametros": params,
        "acciones": acciones,
        "resumen": {
            "archivos": len(acciones),
            "purgables": len(purgables),
            "bytes_purgables": sum(accion.bytes for accion in purgables),
            "conservados": len(conservados),
            "bytes_conservados": sum(accion.bytes for accion in conservados),
            "grupos_sin_cierre": sin_cierre,
        },
        "error": None,
    }


# --- Aplicacion (unico punto que borra) ---------------------------------------------------


def _motivo_no_borrable(ruta: Path, base: Path) -> str | None:
    """Motivo por el que `aplicar` se NIEGA a borrar `ruta`; None si el borrado es legitimo.

    Segunda barrera, independiente del plan: aunque alguien construya un plan a mano, esta
    funcion impide borrar ledgers, `evals/`, symlinks, archivos fuera del directorio o
    cualquier nombre fuera de la allowlist.
    """
    if ruta.name in _NOMBRES_PROTEGIDOS or ruta.suffix.lower() == ".jsonl":
        return "ledger protegido"
    if not (_PATRON_DELEG.match(ruta.name) or _PATRON_LOG_ROTADO.match(ruta.name)):
        return "fuera de la allowlist de retencion"
    if _DIRECTORIOS_PROTEGIDOS.intersection(ruta.parts):
        return "dentro de un directorio protegido"
    if ruta.is_symlink():
        return "es un symlink"
    try:
        padre = ruta.parent.resolve()
    except OSError:
        return "no se pudo resolver el directorio"
    if padre != base.resolve():
        return "no esta en el directorio de logs gobernado"
    return None


def aplicar(plan, directorio=None) -> dict:
    """Ejecuta las purgas de un plan. OPT-IN: solo la CLI lo llama con `--aplicar`.

    Idempotente: un archivo ya borrado no es un error. Devuelve
    `{borrados, bytes_liberados, errores}` y nunca borra nada que `_motivo_no_borrable` vete.
    """
    base = Path(directorio) if directorio is not None else Path(plan.get("directorio") or _LOGS_DEFAULT)
    borrados: list[str] = []
    bytes_liberados = 0
    errores: list[dict] = []
    for accion in plan.get("acciones", []):
        if accion.tipo != TIPO_PURGAR:
            continue
        ruta = Path(accion.ruta)
        motivo = _motivo_no_borrable(ruta, base)
        if motivo is not None:
            errores.append({"ruta": str(ruta), "error": motivo})
            continue
        datos = _datos_archivo(ruta)
        try:
            ruta.unlink()
        except FileNotFoundError:
            continue  # ya no estaba: idempotente
        except OSError as exc:
            errores.append({"ruta": str(ruta), "error": str(exc)})
            continue
        borrados.append(str(ruta))
        bytes_liberados += datos[0] if datos else 0
    return {"borrados": borrados, "bytes_liberados": bytes_liberados, "errores": errores}


# --- CLI ----------------------------------------------------------------------------------


def _mb(numero_bytes: float) -> str:
    """Tamano legible en MB (dos decimales)."""
    return f"{numero_bytes / (1024 * 1024):.2f} MB"


def formatear_plan(plan, aplicado=None) -> str:
    """Texto del plan (y del resultado si se aplico): una linea por archivo purgable."""
    resumen = plan["resumen"]
    parametros = plan["parametros"]
    lineas = [
        "Retencion de logs (H-12) - {}".format(plan["directorio"]),
        (
            f"Parametros: {parametros['dias_deleg']:g} dias | "
            f"max {parametros['max_grupos']} grupos | "
            f"max {parametros['max_bytes'] / (1024 * 1024):.1f} MB | "
            f"{parametros['backups_log']} backups .log.N"
        ),
        (
            f"Archivos: {resumen['archivos']} | purgables: {resumen['purgables']} "
            f"({_mb(resumen['bytes_purgables'])}) | conservados: {resumen['conservados']} "
            f"({_mb(resumen['bytes_conservados'])})"
        ),
        (
            f"Grupos de despacho sin cierre (en curso o interrumpidos): "
            f"{resumen.get('grupos_sin_cierre', 0)} - no se tocan"
        ),
        "",
    ]
    if plan.get("error"):
        lineas.append("AVISO: {}".format(plan["error"]))
    purgables = [accion for accion in plan["acciones"] if accion.tipo == TIPO_PURGAR]
    if purgables:
        lineas.append("Se purgarian:")
        lineas += [
            f"  {accion.ruta.name}  ({_mb(accion.bytes)})  <- {accion.motivo}"
            for accion in purgables
        ]
    else:
        lineas.append("Nada que purgar.")
    lineas.append("")
    if aplicado is None:
        lineas.append("MODO SECO: no se borro nada. Para purgar de verdad: --aplicar")
    else:
        lineas.append(
            f"APLICADO: {len(aplicado['borrados'])} archivos borrados, "
            f"{_mb(aplicado['bytes_liberados'])} liberados, {len(aplicado['errores'])} errores"
        )
        for error in aplicado["errores"]:
            lineas.append("  NO borrado: {} ({})".format(Path(error["ruta"]).name, error["error"]))
    return "\n".join(lineas)


def _plan_json(plan, aplicado=None) -> str:
    """Version JSON del plan (para bitacora / reporte FinOps)."""
    datos = {
        "directorio": plan["directorio"],
        "ahora": plan["ahora"],
        "parametros": plan["parametros"],
        "resumen": plan["resumen"],
        "error": plan.get("error"),
        "acciones": [
            {
                "ruta": accion.ruta.name,
                "tipo": accion.tipo,
                "motivo": accion.motivo,
                "bytes": accion.bytes,
            }
            for accion in plan["acciones"]
        ],
        "aplicado": aplicado,
    }
    return json.dumps(datos, ensure_ascii=False, indent=2)


def _fecha_a_epoch(texto: str) -> float:
    """Epoch de un `AAAA-MM-DD` (UTC) o de un epoch numerico; ValueError si no es valido."""
    import datetime

    try:
        return float(texto)
    except ValueError:
        pass
    fecha = datetime.datetime.strptime(texto, "%Y-%m-%d").replace(tzinfo=datetime.UTC)
    return fecha.timestamp()


def _main(argv=None) -> int:
    """CLI: plan en seco por defecto; `--aplicar` es el unico opt-in que borra."""
    from src.core.consola import habilitar_utf8

    habilitar_utf8()  # consola cp1252 de Windows

    parser = argparse.ArgumentParser(
        prog="python -m src.core.retencion_logs",
        description="Retencion minima de logs/ (H-12). En seco por defecto; --aplicar para purgar.",
    )
    parser.add_argument("--dir", metavar="RUTA", default=None, help="Directorio de logs (por defecto ./logs)")
    parser.add_argument(
        "--aplicar",
        action="store_true",
        help="PURGA de verdad (opt-in). Sin esta bandera el comando solo muestra el plan.",
    )
    parser.add_argument("--ahora", metavar="AAAA-MM-DD", default=None, help="Fecha de referencia")
    parser.add_argument("--config", metavar="RUTA", default=None, help="JSON de parametros de retencion")
    parser.add_argument("--json", action="store_true", help="Salida JSON")
    args = parser.parse_args(argv)

    ahora = _fecha_a_epoch(args.ahora) if args.ahora else None
    plan = planificar(args.dir, ahora=ahora, config=cargar_config(args.config) if args.config else None)
    aplicado = aplicar(plan, args.dir) if args.aplicar else None
    print(_plan_json(plan, aplicado) if args.json else formatear_plan(plan, aplicado))
    return 1 if plan.get("error") else 0


if __name__ == "__main__":
    sys.exit(_main())
