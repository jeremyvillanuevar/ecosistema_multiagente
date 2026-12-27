"""Fronteras de escritura por rol (matriz rol x puede/no puede escribir) y guard de escritura.

Una sola fuente de verdad: el SSOT sellado `src/core/config_roles_modelos.json` declara por rol
`dominio`, `solo_lectura`, `escribe_en` y `no_escribe_en`. `shared/REGISTRO_ROLES.md` es el
ARTEFACTO DERIVADO que muestra la matriz (lo genera `gen_registro_roles`); ningun SKILL.md
duplica la tabla: cada SKILL declara solo su propia frontera y apunta a la matriz.

Este modulo es la unica implementacion de la matriz y la consumen tres piezas:
    - `enrutador`: no despacha una orden de ESCRITURA a un rol que no escribe esa ruta
      (`requiere_validacion_usuario=True` + `propuesta` = rol capaz).
    - `barrera_comandos` (hook PreToolUse): BLOQUEA la edicion antes de aplicarla y **nombra el
      rol correcto**.
    - `gen_registro_roles`: renderiza la tabla para humanos.

Semantica de los globs: `fnmatch` sobre TODOS los sufijos de la ruta normalizada con `/`, de modo
que `herramientas_datos/**` vale para una ruta absoluta de cualquier unidad y `*.ged` vale para el
arbol este donde este. Sin dependencias fuera de la stdlib (`barrera_comandos` corre con `py -3`).

Fail-closed y sin falsos positivos:
    - `no_escribe_en` (prohibicion explicita) GANA siempre, incluso si `escribe_en` la cubriera.
    - Si la ruta la cubre el `escribe_en` de OTRO rol y no el del rol actual, se bloquea nombrando
      al propietario (frontera derivada: no hay una segunda lista que pueda derivar).
    - Una ruta que no es de nadie (p.ej. `logs/**`) no se bloquea: solo se bloquea lo que es de
      otro rol o lo que esta prohibido.
    - Sin rol identificado (`ECOSISTEMA_ROL_ACTUAL` ausente, p.ej. la sesion de Jeremy) no hay
      frontera que aplicar: el guard no inventa un rol.

Uso CLI:
    python -m src.core.fronteras_roles --check
    python -m src.core.fronteras_roles --rol admin-genealogia --ruta herramientas_datos/validar.py
"""

from __future__ import annotations

import fnmatch
import json
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path

REGLA_FRONTERA = "frontera_roles"

# Rol que esta escribiendo, inyectado por `cortacircuito.entorno_hijo` al despachar un hijo.
ENV_ROL = "ECOSISTEMA_ROL_ACTUAL"

_SSOT = Path(__file__).resolve().parent / "config_roles_modelos.json"

# Extensiones que identifican un ARCHIVO mencionado en una orden (regla del enrutador).
# No es una tabla palabra->agente: distingue "menciona un archivo" de "menciona una carpeta".
_EXTENSIONES = frozenset(
    {
        "py", "md", "json", "jsonl", "csv", "ged", "gedcom", "txt", "ps1", "yml", "yaml",
        "toml", "ini", "sql", "bat", "cmd", "cfg", "log", "html", "css", "js", "ts",
    }
)
_RE_MENCION = re.compile(
    r"[A-Za-z0-9_.\-]+(?:[/\\][A-Za-z0-9_.\-]+)+"  # con separador de ruta
    r"|\b[A-Za-z0-9_\-]+\.[A-Za-z0-9]{1,6}\b"  # archivo suelto con extension
)


@dataclass(frozen=True)
class Frontera:
    """Frontera declarada de un rol en el SSOT."""

    rol: str
    dominio: str | None
    solo_lectura: bool
    escribe_en: tuple[str, ...]
    no_escribe_en: tuple[str, ...]
    # ADR-011 (26-dic-2026): subconjunto de `escribe_en` cuya escritura exige aprobacion
    # explicita de Jeremy en el encargo. Vacio = todo lo suyo es Nivel 1.
    nivel_2_en: tuple[str, ...] = ()

    def a_dict(self) -> dict:
        return {
            "rol": self.rol,
            "dominio": self.dominio,
            "solo_lectura": self.solo_lectura,
            "escribe_en": list(self.escribe_en),
            "no_escribe_en": list(self.no_escribe_en),
            "nivel_2_en": list(self.nivel_2_en),
        }


# --------------------------------------------------------------------------- carga


def cargar_registro(ruta: Path | str | None = None) -> dict:
    """Lee el SSOT de roles/modelos (fuente unica de la matriz)."""
    with open(ruta or _SSOT, encoding="utf-8") as f:
        return json.load(f)


def fronteras(registro: dict | None = None) -> dict[str, Frontera]:
    """Mapa `{rol: Frontera}` derivado del SSOT."""
    reg = registro if registro is not None else cargar_registro()
    salida: dict[str, Frontera] = {}
    for rol, meta in reg.get("roles", {}).items():
        salida[rol] = Frontera(
            rol=rol,
            dominio=meta.get("dominio"),
            solo_lectura=bool(meta.get("solo_lectura", False)),
            escribe_en=tuple(meta.get("escribe_en", []) or ()),
            no_escribe_en=tuple(meta.get("no_escribe_en", []) or ()),
            nivel_2_en=tuple(meta.get("nivel_2_en", []) or ()),
        )
    return salida


def normalizar_rol(rol: str | None) -> str:
    """Normaliza el id de rol recibido (sin espacios, minusculas)."""
    return (rol or "").strip().lower()


def frontera(rol: str | None, registro: dict | None = None) -> Frontera | None:
    """Frontera de un rol concreto (`None` si el rol no esta en el SSOT)."""
    return fronteras(registro).get(normalizar_rol(rol))


# --------------------------------------------------------------------------- matching


def normalizar_ruta(ruta: str | os.PathLike | None) -> str:
    """Ruta -> texto comparable: barras `/`, minusculas, sin `.` inicial ni espacios."""
    texto = str(ruta or "").strip().replace("\\", "/")
    while texto.startswith("./"):
        texto = texto[2:]
    return texto.lower()


def _sufijos(ruta_norm: str) -> list[str]:
    """Todos los sufijos de la ruta (por segmento), del mas largo al mas corto."""
    partes = [p for p in ruta_norm.split("/") if p]
    return ["/".join(partes[i:]) for i in range(len(partes))]


def coincide(patron: str, ruta: str) -> bool:
    """True si el glob `patron` casa con la ruta o con cualquiera de sus sufijos."""
    patron_norm = normalizar_ruta(patron)
    ruta_norm = normalizar_ruta(ruta)
    if not patron_norm or not ruta_norm:
        return False
    return any(fnmatch.fnmatchcase(sufijo, patron_norm) for sufijo in _sufijos(ruta_norm))


def cubre(f: Frontera, ruta: str) -> bool:
    """True si la ruta esta dentro del `escribe_en` del rol."""
    return any(coincide(patron, ruta) for patron in f.escribe_en)


def prohibida(f: Frontera, ruta: str) -> bool:
    """True si la ruta cae en el `no_escribe_en` del rol (prohibicion explicita)."""
    return any(coincide(patron, ruta) for patron in f.no_escribe_en)


def cubre_mencion(f: Frontera, mencion: str) -> bool:
    """Como `cubre`, pero una mencion de CARPETA (`src/core`) cubre sus globs hijos."""
    if cubre(f, mencion):
        return True
    m = normalizar_ruta(mencion).rstrip("/")
    if not m:
        return False
    for patron in f.escribe_en:
        base = normalizar_ruta(patron).rstrip("/").removesuffix("/**")
        if base == m or base.startswith(m + "/"):
            return True
    return False


def propietarios(ruta: str, registro: dict | None = None) -> list[str]:
    """Roles ESCRITORES cuyo `escribe_en` cubre la ruta (orden estable)."""
    return [
        rol
        for rol, f in sorted(fronteras(registro).items())
        if not f.solo_lectura and cubre(f, ruta)
    ]


# --------------------------------------------------------------------------- ordenes


def rutas_mencionadas(texto: str) -> list[str]:
    """Archivos mencionados en una orden (con extension conocida), sin duplicados."""
    halladas: list[str] = []
    vistas: set[str] = set()
    for m in _RE_MENCION.finditer(texto or ""):
        token = m.group(0)
        extension = token.rsplit(".", 1)[-1].lower()
        if extension not in _EXTENSIONES:
            continue
        clave = normalizar_ruta(token)
        if clave and clave not in vistas:
            vistas.add(clave)
            halladas.append(token)
    return halladas


def roles_capaces(
    menciones: list[str],
    registro: dict | None = None,
    ranking: list[tuple[str, float]] | None = None,
    excluir: str | None = None,
) -> str | None:
    """Rol escritor que cubre MAS menciones (desempate: ranking semantico y orden alfabetico)."""
    if not menciones:
        return None
    orden = {rol: i for i, (rol, _p) in enumerate(ranking or [])}
    candidatos: dict[str, int] = {}
    for rol, f in fronteras(registro).items():
        if f.solo_lectura or rol == excluir:
            continue
        cubiertas = sum(1 for mencion in menciones if cubre_mencion(f, mencion))
        if cubiertas:
            candidatos[rol] = cubiertas
    if not candidatos:
        return None
    return min(candidatos, key=lambda r: (-candidatos[r], orden.get(r, 999), r))


# --------------------------------------------------------------------------- guard


def rol_actual(entorno: dict[str, str] | None = None) -> str | None:
    """Rol del proceso actual segun `ECOSISTEMA_ROL_ACTUAL` (None si no aplica)."""
    env = os.environ if entorno is None else entorno
    valor = normalizar_rol(env.get(ENV_ROL))
    return valor or None


def _motivo(rol: str, ruta: str, capaz: str | None) -> str:
    if capaz:
        return f"'{rol}' no escribe en '{ruta}'; el rol correcto es '{capaz}'"
    return f"'{rol}' no escribe en '{ruta}'; ningun rol del SSOT es escritor de esa ruta"


def evaluar_escritura(
    rol: str | None,
    ruta: str | os.PathLike | None,
    registro: dict | None = None,
) -> tuple[bool, str | None, str | None]:
    """Evalua si `rol` puede escribir en `ruta` segun la matriz del SSOT.

    Devuelve `(bloquear, regla, motivo)`. Fail-closed en las prohibiciones y en la frontera
    derivada; no bloquea lo que no es de nadie ni inventa un rol cuando no hay rol.
    """
    f = frontera(rol, registro) if rol else None
    if f is None:
        return False, None, None
    ruta_norm = normalizar_ruta(ruta)
    if not ruta_norm:
        return False, None, None
    texto = str(ruta)
    if prohibida(f, ruta_norm):
        return True, REGLA_FRONTERA, _motivo(f.rol, texto, roles_capaces([texto], registro, excluir=f.rol))
    if cubre(f, ruta_norm):
        return False, None, None
    if f.solo_lectura:
        return True, REGLA_FRONTERA, _motivo(f.rol, texto, roles_capaces([texto], registro, excluir=f.rol))
    duenos = [r for r in propietarios(ruta_norm, registro) if r != f.rol]
    if duenos:
        return True, REGLA_FRONTERA, _motivo(f.rol, texto, roles_capaces([texto], registro, excluir=f.rol))
    return False, None, None


def evaluar_rutas(
    rol: str | None,
    rutas: list[str],
    registro: dict | None = None,
) -> tuple[bool, str | None, str | None]:
    """Aplica `evaluar_escritura` a varias rutas (se detiene en la primera bloqueada)."""
    for ruta in rutas:
        bloquear, regla, motivo = evaluar_escritura(rol, ruta, registro)
        if bloquear:
            return bloquear, regla, motivo
    return False, None, None


# --------------------------------------------------------------------------- verificacion


def problemas(registro: dict | None = None) -> list[str]:
    """Inconsistencias de la matriz (fail-closed): las vigila `test_fronteras_roles.py`.

    Un solapamiento entre `escribe_en` y `no_escribe_en` NO es un error por si mismo: la
    prohibicion explicita gana siempre (es como `documentador` puede cubrir `docs/**` y a la vez
    tener prohibido `docs/memoria/**`). Lo que si es un error es una frontera MUERTA: un rol al
    que se le prohibe TODO lo que se le concede.
    """
    reg = registro if registro is not None else cargar_registro()
    fallos: list[str] = []
    for rol, f in sorted(fronteras(reg).items()):
        if not f.escribe_en and not f.solo_lectura:
            fallos.append(f"{rol}: sin 'escribe_en' y sin 'solo_lectura' (frontera ambigua)")
        if f.escribe_en and all(
            any(coincide(prohibicion, concesion) for prohibicion in f.no_escribe_en)
            for concesion in f.escribe_en
        ):
            fallos.append(f"{rol}: 'no_escribe_en' prohibe TODO su 'escribe_en' (frontera muerta)")
        if any(coincide("shared/db/**", concesion) for concesion in f.escribe_en):
            fallos.append(f"{rol}: declara escritura en 'shared/db/**' (limite inmutable)")
    return fallos


def matriz(registro: dict | None = None) -> list[Frontera]:
    """Fronteras ordenadas por rol (para renderizar la tabla)."""
    return [f for _rol, f in sorted(fronteras(registro).items())]


def _main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="Fronteras de escritura por rol (matriz del SSOT).")
    grupo = parser.add_mutually_exclusive_group(required=True)
    grupo.add_argument("--check", action="store_true", help="Verifica la coherencia de la matriz.")
    grupo.add_argument("--rol", help="Rol a consultar.")
    parser.add_argument("--ruta", default="", help="Ruta a evaluar junto con --rol.")
    args = parser.parse_args(argv)

    if args.check:
        fallos = problemas()
        if fallos:
            print("MATRIZ DE FRONTERAS INCOHERENTE:")
            for fallo in fallos:
                print(f" - {fallo}")
            return 2
        print(f"Matriz de fronteras OK ({len(matriz())} roles).")
        return 0

    if not args.ruta:
        f = frontera(args.rol)
        if f is None:
            print(f"Rol desconocido: {args.rol}")
            return 2
        print(json.dumps(f.a_dict(), ensure_ascii=False, indent=2))
        return 0

    bloquear, regla, motivo = evaluar_escritura(args.rol, args.ruta)
    print(
        json.dumps(
            {
                "rol": args.rol,
                "ruta": args.ruta,
                "bloqueado": bloquear,
                "regla": regla,
                "motivo": motivo,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 2 if bloquear else 0


if __name__ == "__main__":
    sys.exit(_main())
