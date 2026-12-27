"""Gobierno de `SKILL.md` (SkillOpt) dentro de la compuerta: sello de procedencia + invariantes.

Problema medido (encargo `skillopt_ramas`, 26-dic-2026): SkillOpt tiene el unico camino
sancionado para cambiar un `SKILL.md` (`proponer` -> revision -> `aplicar`/`rechazar`), pero
nada impedia editar el `SKILL.md` a mano: la matriz de competencias (commit `a55b004`) cambio
los 8 `SKILL.md` sin propuesta y sin evidencia. `aplicar.py` valida el contrato del documento,
pero solo cuando se le llama; una edicion directa lo salta y no deja rastro.

Este modulo cierra ese hueco sin tabla de palabras ni candado criptografico nuevo:

1. **Invariantes de contrato.** Cada `src/skills/*/SKILL.md` pasa por el MISMO validador que
   usa `aplicar.py` (`validar_skill_propuesto`): una edicion manual ya no puede romper
   `## MODELO REQUERIDO (Directiva de Spawn)`, el frontmatter, ni meter secretos, letras de
   unidad escritas a mano o `team_run_task` sin `PROHIBIDO`.
2. **Sello de contenido.** `src/core/skills_gobernanza.json` guarda el sha256 del `SKILL.md`
   vigente por rol con su procedencia (`skillopt:<propuesta>` o `manual:<referencia>`). Un
   `SKILL.md` es legitimo si coincide con su sello **o** si coincide exactamente con el
   `SKILL.propuesto.md` de una propuesta `aprobada` del mismo rol: asi `aplicar.py` no
   necesita sellar (su propia evidencia lo cubre) y una edicion directa si lo necesita.
3. **Registro coherente.** Propuestas (nunca aprobada y rechazada a la vez; aprobacion con
   revisor valido y fecha; rechazo con motivo) y lecciones (`estado`/`revisor`/
   `fecha_revision` coherentes e ids unicos).

El sello vive en `src/core/` (junto a `ssot_gobernanza.json`) porque es un artefacto de
gobernanza que lee una compuerta de `src/core`, no un dato del banco de evaluacion.

Uso:
    python -m src.core.skillopt_gobierno --check
    python -m src.core.skillopt_gobierno --sellar --origen skillopt:<dir> --rol programador
    python -m src.core.skillopt_gobierno --sellar --origen manual:<referencia> --aprobado-por Jeremy --todos
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from src.core.consola import habilitar_utf8
from src.core.politica_ramas import resolver_git
from src.systems.skillopt._validacion import (
    DIR_PROPUESTAS,
    DIR_SKILLS,
    RAIZ_REPO,
    ErrorPropuesta,
    leer_aprobacion,
    leer_evaluacion,
    leer_rechazo,
    normalizar_lf,
    sha256_texto,
    validar_skill_propuesto,
)
from src.systems.skillopt.lecciones import (
    ESTADOS_VALIDOS,
    REVISORES_VALIDOS,
    ahora_lima_iso,
    cargar_lecciones,
)

RUTA_SELLO = RAIZ_REPO / "src" / "core" / "skills_gobernanza.json"
RUTA_LECCIONES = RAIZ_REPO / "shared" / "lecciones_revisadas.jsonl"

ORIGENES = ("skillopt", "manual")
_PATRON_ID_LECCION = re.compile(r"^L\d{3,}$")

_COMENTARIO_SELLO = (
    "Sello de procedencia de los SKILL.md (src/skills/*/SKILL.md). ARTEFACTO DERIVADO: lo "
    "escribe solo `python -m src.core.skillopt_gobierno --sellar` (origen skillopt:<propuesta> "
    "o manual:<referencia> con aprobacion Jeremy/Nexo). Candado: "
    "src/core/test_skillopt_gobierno.py + python -m src.core.skillopt_gobierno --check."
)


class ErrorSello(ValueError):
    """Intento de sellar sin procedencia valida (fail-closed)."""


# --------------------------------------------------------------------------- sello


def cargar_sello(ruta: Path | str | None = None) -> dict:
    """Lee el sello de skills; dict vacio si no existe o es ilegible (el check lo reporta)."""
    destino = Path(ruta or RUTA_SELLO)
    if not destino.exists():
        return {}
    try:
        datos = json.loads(destino.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return datos if isinstance(datos, dict) else {}


def sellos_por_rol(sello: dict | None) -> dict[str, dict]:
    """Submapa `{rol: sello}` de un sello cargado (tolerante a un archivo corrupto)."""
    roles = (sello or {}).get("roles")
    if not isinstance(roles, dict):
        return {}
    return {rol: datos for rol, datos in roles.items() if isinstance(datos, dict)}


def hash_skill(ruta: Path | str) -> str:
    """SHA-256 del contenido del `SKILL.md` normalizado a LF (mismo criterio que SkillOpt)."""
    return sha256_texto(normalizar_lf(Path(ruta).read_text(encoding="utf-8")))


def _contenido_en_ref(rol: str, ref: str, raiz: Path | str | None = None) -> str:
    """Contenido de `src/skills/<rol>/SKILL.md` en un ref de git (para sellar lo commiteado)."""
    binario = resolver_git()
    if not binario:
        raise ErrorSello(
            f"git no disponible para leer {ref!r}: define ECOSISTEMA_GIT_BIN o instala git."
        )
    relativo = f"src/skills/{rol}/SKILL.md"
    completado = subprocess.run(
        [binario, "show", f"{ref}:{relativo}"],
        cwd=str(raiz or RAIZ_REPO),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if completado.returncode != 0:
        detalle = (completado.stderr or completado.stdout or "").strip()[:120]
        raise ErrorSello(f"no se pudo leer {relativo} en {ref!r}: {detalle}")
    return normalizar_lf(completado.stdout)


def skills_presentes(dir_skills: Path | str | None = None) -> dict[str, Path]:
    """Mapa `{rol: ruta}` de los `SKILL.md` presentes en `src/skills/*/SKILL.md`."""
    base = Path(dir_skills or DIR_SKILLS)
    if not base.is_dir():
        return {}
    return {p.parent.name: p for p in sorted(base.glob("*/SKILL.md"))}


# --------------------------------------------------------------------------- propuestas


def _carpeta_propuesta(referencia: str, dir_propuestas: Path | str | None = None) -> Path:
    """Resuelve una referencia de propuesta: nombre de carpeta o ruta (absoluta/relativa)."""
    texto = str(referencia or "").strip().replace("\\", "/").rstrip("/")
    if not texto:
        raise ErrorSello("origen 'skillopt:' sin carpeta de propuesta.")
    candidata = Path(texto)
    if candidata.is_dir():
        return candidata
    base = Path(dir_propuestas or DIR_PROPUESTAS)
    candidata = base / Path(texto).name
    if candidata.is_dir():
        return candidata
    raise ErrorSello(f"no existe la carpeta de propuesta {texto!r}.")


def sha_propuesta(carpeta: Path | str) -> str | None:
    """SHA-256 del `SKILL.propuesto.md` de una propuesta, o None si no existe."""
    ruta = Path(carpeta) / "SKILL.propuesto.md"
    if not ruta.is_file():
        return None
    return sha256_texto(normalizar_lf(ruta.read_text(encoding="utf-8")))


def propuestas_aprobadas(dir_propuestas: Path | str | None = None) -> dict[str, list[dict]]:
    """Mapa `{rol: [{nombre, sha256, aprobado_por, fecha_aprobacion}]}` de propuestas aprobadas."""
    base = Path(dir_propuestas or DIR_PROPUESTAS)
    salida: dict[str, list[dict]] = {}
    if not base.is_dir():
        return salida
    for carpeta in sorted(p for p in base.iterdir() if p.is_dir()):
        aprobacion = leer_aprobacion(carpeta)
        if not aprobacion:
            continue
        evaluacion = leer_evaluacion(carpeta) or {}
        rol = evaluacion.get("rol") or aprobacion.get("rol")
        sha = sha_propuesta(carpeta)
        if not rol or not sha:
            continue
        salida.setdefault(str(rol), []).append(
            {
                "nombre": carpeta.name,
                "sha256": sha,
                "aprobado_por": aprobacion.get("aprobado_por"),
                "fecha_aprobacion": aprobacion.get("fecha_aprobacion"),
            }
        )
    return salida


def fallos_propuestas(dir_propuestas: Path | str | None = None) -> list[str]:
    """Incoherencias del registro de propuestas (fail-closed)."""
    base = Path(dir_propuestas or DIR_PROPUESTAS)
    fallos: list[str] = []
    if not base.is_dir():
        return fallos
    for carpeta in sorted(p for p in base.iterdir() if p.is_dir()):
        try:
            evaluacion = leer_evaluacion(carpeta) or {}
        except ErrorPropuesta as exc:
            fallos.append(f"propuesta {carpeta.name}: {exc}")
            evaluacion = {}
        aprobacion = leer_aprobacion(carpeta)
        rechazo = leer_rechazo(carpeta)
        if aprobacion and rechazo:
            fallos.append(
                f"propuesta {carpeta.name}: esta aprobada y rechazada a la vez (estado ambiguo)"
            )
        if aprobacion is not None:
            if aprobacion.get("aprobado_por") not in REVISORES_VALIDOS:
                fallos.append(
                    f"propuesta {carpeta.name}: aprobada sin revisor valido "
                    f"({'/'.join(REVISORES_VALIDOS)})"
                )
            if not aprobacion.get("fecha_aprobacion"):
                fallos.append(f"propuesta {carpeta.name}: aprobada sin fecha_aprobacion")
        if rechazo is not None:
            if rechazo.get("rechazado_por") not in REVISORES_VALIDOS:
                fallos.append(
                    f"propuesta {carpeta.name}: rechazada sin revisor valido "
                    f"({'/'.join(REVISORES_VALIDOS)})"
                )
            if not str(rechazo.get("motivo") or "").strip():
                fallos.append(f"propuesta {carpeta.name}: rechazada sin motivo")
        if not evaluacion and not (carpeta / "SKILL.propuesto.md").is_file():
            fallos.append(
                f"propuesta {carpeta.name}: sin evaluacion.json ni SKILL.propuesto.md"
            )
    return fallos


# --------------------------------------------------------------------------- lecciones


def fallos_lecciones(registro: Path | str | None = None) -> list[str]:
    """Incoherencias del registro de lecciones revisadas (ids, estados y revisores)."""
    destino = Path(registro or RUTA_LECCIONES)
    try:
        registros = cargar_lecciones(destino)
    except ValueError as exc:
        return [f"lecciones: {exc}"]
    fallos: list[str] = []
    vistos: set[str] = set()
    for posicion, item in enumerate(registros, start=1):
        id_lec = str(item.get("id") or "")
        etiqueta = id_lec or f"linea {posicion}"
        if not _PATRON_ID_LECCION.match(id_lec):
            fallos.append(f"leccion {etiqueta}: id invalido (se espera L<numero>)")
        elif id_lec in vistos:
            fallos.append(f"leccion {etiqueta}: id duplicado")
        vistos.add(id_lec)
        if not str(item.get("texto") or "").strip():
            fallos.append(f"leccion {etiqueta}: texto vacio")
        estado = item.get("estado")
        if estado not in ESTADOS_VALIDOS:
            fallos.append(
                f"leccion {etiqueta}: estado invalido {estado!r} ({'/'.join(ESTADOS_VALIDOS)})"
            )
            continue
        if estado == "pendiente":
            if item.get("revisor") is not None or item.get("fecha_revision") is not None:
                fallos.append(
                    f"leccion {etiqueta}: pendiente con revisor/fecha_revision (no fue revisada)"
                )
            continue
        if item.get("revisor") not in REVISORES_VALIDOS:
            fallos.append(
                f"leccion {etiqueta}: {estado} sin revisor valido "
                f"({'/'.join(REVISORES_VALIDOS)})"
            )
        if not str(item.get("fecha_revision") or "").strip():
            fallos.append(f"leccion {etiqueta}: {estado} sin fecha_revision")
    return fallos


# --------------------------------------------------------------------------- verificacion


def _evaluar_skill(
    rol: str,
    ruta: Path,
    sello_rol: dict | None,
    aprobadas: dict[str, list[dict]],
) -> tuple[str, list[str]]:
    """Devuelve `(estado, fallos)` de un `SKILL.md`: contrato + sello/procedencia."""
    fallos: list[str] = []
    texto = normalizar_lf(ruta.read_text(encoding="utf-8"))
    for error in validar_skill_propuesto(texto, texto, rol):
        fallos.append(f"skills/{rol}/SKILL.md: incumple el contrato de SkillOpt: {error}")
    sha = sha256_texto(texto)
    if sello_rol and sello_rol.get("sha256") == sha:
        return "sellado", fallos
    for propuesta in aprobadas.get(rol, []):
        if propuesta["sha256"] == sha:
            return f"propuesta_aprobada:{propuesta['nombre']}", fallos
    fallos.append(
        f"skills/{rol}/SKILL.md: editado fuera del flujo SkillOpt (no coincide con su sello ni "
        "con el SKILL.propuesto.md de una propuesta aprobada); sella la procedencia con "
        "--sellar --origen skillopt:<propuesta>|manual:<referencia>"
    )
    return "sin_procedencia", fallos


def verificar(
    *,
    dir_skills: Path | str | None = None,
    ruta_sello: Path | str | None = None,
    dir_propuestas: Path | str | None = None,
    registro: Path | str | None = None,
) -> dict:
    """Verifica el gobierno de los `SKILL.md`; devuelve `{ok, fallos, roles}` (nunca lanza)."""
    sellos = sellos_por_rol(cargar_sello(ruta_sello))
    aprobadas = propuestas_aprobadas(dir_propuestas)
    presentes = skills_presentes(dir_skills)

    fallos: list[str] = []
    roles: dict[str, dict] = {}
    for rol, ruta in presentes.items():
        estado, fallos_rol = _evaluar_skill(rol, ruta, sellos.get(rol), aprobadas)
        roles[rol] = {
            "estado": estado,
            "sha256": hash_skill(ruta),
            "sello": (sellos.get(rol) or {}).get("origen"),
        }
        fallos.extend(fallos_rol)
    for rol in sorted(set(sellos) - set(presentes)):
        fallos.append(f"sello de skills/{rol}/SKILL.md sin archivo (sello huerfano)")

    fallos.extend(fallos_propuestas(dir_propuestas))
    fallos.extend(fallos_lecciones(registro))
    return {"ok": not fallos, "fallos": fallos, "roles": roles}


# --------------------------------------------------------------------------- sellado


def sellar(
    roles: list[str] | None = None,
    *,
    origen: str,
    aprobado_por: str | None = None,
    nota: str | None = None,
    git_ref: str | None = None,
    dir_skills: Path | str | None = None,
    ruta_sello: Path | str | None = None,
    dir_propuestas: Path | str | None = None,
    ahora: datetime | None = None,
) -> dict:
    """Sella la procedencia de los `SKILL.md` indicados (`roles=None` = todos los presentes).

    Fail-closed: `origen` debe ser `skillopt:<propuesta aprobada>` (y el contenido debe ser el
    aprobado) o `manual:<referencia>` con `--aprobado-por Jeremy|Nexo`.

    Con `git_ref` el sello certifica el contenido COMMITEADO en ese ref (no el del arbol de
    trabajo): es lo que verifica el CI, y evita bendecir ediciones ajenas sin commitear.
    """
    tipo, _, referencia = str(origen or "").strip().partition(":")
    tipo = tipo.strip().lower()
    referencia = referencia.strip()
    if tipo not in ORIGENES or not referencia:
        raise ErrorSello(
            "origen invalido: usa 'skillopt:<carpeta-propuesta>' o 'manual:<referencia>'."
        )
    if tipo == "manual" and aprobado_por not in REVISORES_VALIDOS:
        raise ErrorSello(
            "una edicion manual de SKILL.md requiere --aprobado-por "
            f"{'|'.join(REVISORES_VALIDOS)} (Nivel 2: la aprueba el dueno, no el editor)."
        )

    presentes = skills_presentes(dir_skills)
    if not presentes:
        raise ErrorSello("no hay ningun src/skills/*/SKILL.md que sellar.")
    objetivo = sorted(presentes) if not roles else list(roles)
    desconocidos = [r for r in objetivo if r not in presentes]
    if desconocidos:
        raise ErrorSello(f"roles sin SKILL.md: {', '.join(desconocidos)}")

    sha_aprobado = None
    if tipo == "skillopt":
        carpeta = _carpeta_propuesta(referencia, dir_propuestas)
        if leer_aprobacion(carpeta) is None:
            raise ErrorSello(
                f"la propuesta {carpeta.name} no esta aprobada (falta aprobacion.json): "
                "no se sella como aplicada."
            )
        sha_aprobado = sha_propuesta(carpeta)
        if not sha_aprobado:
            raise ErrorSello(f"la propuesta {carpeta.name} no tiene SKILL.propuesto.md.")

    fecha = ahora_lima_iso(ahora)
    sello = cargar_sello(ruta_sello)
    entradas = sello.get("roles")
    entradas = dict(entradas) if isinstance(entradas, dict) else {}
    for rol in objetivo:
        if git_ref:
            texto = _contenido_en_ref(rol, git_ref)
            errores = validar_skill_propuesto(texto, texto, rol)
            if errores:
                raise ErrorSello(
                    f"skills/{rol}/SKILL.md en {git_ref!r} incumple el contrato de SkillOpt: "
                    + "; ".join(errores)
                )
            sha = sha256_texto(texto)
        else:
            sha = hash_skill(presentes[rol])
        if sha_aprobado is not None and sha != sha_aprobado:
            raise ErrorSello(
                f"skills/{rol}/SKILL.md no coincide con el SKILL.propuesto.md aprobado en "
                f"{referencia} (base {sha_aprobado[:12]}, actual {sha[:12]}): no se sella."
            )
        entradas[rol] = {
            "sha256": sha,
            "origen": f"{tipo}:{referencia}",
            "aprobado_por": aprobado_por,
            "fecha": fecha,
            "ref": git_ref,
            "nota": " ".join(str(nota or "").split()) or None,
        }

    destino = Path(ruta_sello or RUTA_SELLO)
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(
        json.dumps(
            {"_comentario": _COMENTARIO_SELLO, "roles": dict(sorted(entradas.items()))},
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return {"sellados": objetivo, "origen": f"{tipo}:{referencia}", "fecha": fecha}


# --------------------------------------------------------------------------- CLI


def main(argv=None) -> int:
    habilitar_utf8()
    parser = argparse.ArgumentParser(
        prog="python -m src.core.skillopt_gobierno",
        description="Gobierno de SKILL.md: sello de procedencia y compuerta de SkillOpt.",
    )
    grupo = parser.add_mutually_exclusive_group(required=True)
    grupo.add_argument("--check", action="store_true", help="Verifica (exit 2 si falla).")
    grupo.add_argument("--sellar", action="store_true", help="Sella la procedencia indicada.")
    parser.add_argument("--rol", action="append", default=None, help="Rol a sellar (repetible).")
    parser.add_argument("--todos", action="store_true", help="Sella todos los SKILL.md presentes.")
    parser.add_argument("--origen", default="", help="skillopt:<propuesta> | manual:<referencia>.")
    parser.add_argument(
        "--aprobado-por", default=None, help="Jeremy o Nexo (obligatorio en origen manual)."
    )
    parser.add_argument("--nota", default=None, help="Nota de la procedencia (traza).")
    parser.add_argument(
        "--ref",
        default=None,
        help="Ref de git cuyo contenido commiteado se sella (p. ej. HEAD); sin esto, el arbol.",
    )
    parser.add_argument("--json", action="store_true", help="Salida JSON.")
    args = parser.parse_args(argv)

    if args.check:
        resultado = verificar()
        if args.json:
            print(json.dumps(resultado, ensure_ascii=False, indent=2))
        elif resultado["ok"]:
            print(f"Gobierno de SKILL.md OK ({len(resultado['roles'])} roles con procedencia).")
        else:
            print("GOBIERNO DE SKILL.md INCOMPLETO:")
            for fallo in resultado["fallos"]:
                print(f" - {fallo}")
        return 0 if resultado["ok"] else 2

    if not args.todos and not args.rol:
        print("ERROR: indica --rol <rol> (repetible) o --todos.", file=sys.stderr)
        return 1
    try:
        resultado = sellar(
            None if args.todos else args.rol,
            origen=args.origen,
            aprobado_por=args.aprobado_por,
            nota=args.nota,
            git_ref=args.ref,
        )
    except (ErrorSello, OSError, ValueError) as exc:
        print(f"BLOQUEADO: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(resultado, ensure_ascii=False, indent=2))
    else:
        print(
            f"Sellados {len(resultado['sellados'])} SKILL.md con origen "
            f"{resultado['origen']} ({resultado['fecha']})."
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
