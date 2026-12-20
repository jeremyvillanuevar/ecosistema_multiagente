"""Reporte de procedencia de modelos: separa la evidencia DECLARATIVA de la VERIFICADA.

Motivacion (F1 del roadmap de procedencia de modelos, US0):
    `logs/model_provenance.jsonl` mezcla dos cosas incomparables:

    - evidencia **declarativa** (`origen="forzado"`): la escribe `gate_modelos.verificar_procedencia`
      comparando el modelo DECLARADO del SSOT contra el modelo que el propio despachador PIDIO
      (`runner`, `sesion_raiz`). Un `MATCH` ahi es **tautologico**: no puede fallar y no prueba
      que Cline usara ese modelo.
    - evidencia **verificada** (`origen="run_result"` o `"agent_event"`): la escribe el cierre
      (`cierre.py`) comparando el declarado contra el `model` que cline-cli INFORMO en su salida.
      Es la unica que dice algo del modelo que corrio.

    Medido el 19-dic-2026 (hora de Lima): el ledger tiene 4597 lineas y el rol `despachador`
    aparece 315 veces, TODAS con `origen=forzado` (0 verificadas), mientras
    `logs/delegacion_idempotencia.jsonl` no tiene ni un despacho de ese rol. Su `MATCH` no era
    prueba de nada: es exactamente el agujero que este reporte hace visible.

Que hace:
    1. Lee `logs/model_provenance.jsonl` y agrega por ROL separando las tres clases de evidencia
       (`verificada`, `declarativa`, `sin_evidencia`) y contando los `MATCH` de cada clase, para
       que un `MATCH` tautologico no se pueda presentar como prueba.
    2. CLI `python -m src.core.procedencia_reporte` (tabla legible), `--json` (una sola linea
       JSON parseable) y `--check` (compuerta: rc 1 si algun rol solo tiene evidencia declarativa).
    3. Con `--modelo-real <ref>` (opt-in, F3) resuelve el modelo REAL detras de una referencia
       declarada (`@preset/<slug>`) preguntandole a OpenRouter, via
       `src/core/procedencia_openrouter.py`, y lo presenta como evidencia `verificada`. Es la
       UNICA ruta de este modulo que puede usar red, y solo cuando se pide explicitamente.

Reglas duras: SOLO LECTURA (no crea el ledger si falta, no lo modifica), **sin red por defecto**
(la unica excepcion es `--modelo-real`, que consulta la API de OpenRouter a proposito), sin
daemon, no abre `.env` ni la base de datos, y **redacta** cualquier texto que venga del ledger
antes de imprimirlo. El criterio de clasificacion es UNO solo: `gate_modelos.clasificar_evidencia`.

Uso:
    python -m src.core.procedencia_reporte
    python -m src.core.procedencia_reporte --json
    python -m src.core.procedencia_reporte --check
    python -m src.core.procedencia_reporte --ruta <otro.jsonl>   # pruebas
    python -m src.core.procedencia_reporte --modelo-real "@preset/ejecutor-cohere-fp8"
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from src.core.consola import habilitar_utf8
from src.core.gate_modelos import (
    EVIDENCIA_DECLARATIVA,
    EVIDENCIA_SIN,
    EVIDENCIA_VERIFICADA,
    VEREDICTO_MATCH,
    clasificar_evidencia,
)
from src.core.tiempo_lima import ahora_lima

_RAIZ = Path(__file__).resolve().parents[2]
# Ledger de procedencia (el mismo que escribe `gate_modelos.registrar_procedencia`).
_RUTA_PROCEDENCIA = _RAIZ / "logs" / "model_provenance.jsonl"

# Etiqueta para los registros sin `rol` legible (no se descartan: se agregan aparte).
ROL_SIN_NOMBRE = "(sin rol)"

# Patron de redaccion: `clave=valor`/`clave: valor` de cualquier credencial (mismo espiritu que
# `qa_verificador.redactar_linea`; aqui sin depender de ese modulo, que importa `requests`).
_PATRON_SECRETO = re.compile(
    r"(?i)\b(token|key|secret|password|passwd|apikey|api_key|authorization|bearer)\b"
    r"(\s*[=:]\s*|\s+)(\S+)"
)
_REDACTADO = "***"
_MAX_TEXTO = 200


def redactar(texto: Any) -> str:
    """Redacta credenciales de un texto que viene del ledger y lo acota (`_MAX_TEXTO`).

    Se aplica a TODO lo que este modulo imprime o serializa (rol, veredicto, ruta y motivo): el
    ledger lo escriben procesos distintos y no se asume que sus campos esten limpios.
    """
    limpio = _PATRON_SECRETO.sub(lambda m: f"{m.group(1)}{m.group(2)}{_REDACTADO}", str(texto or ""))
    return limpio[:_MAX_TEXTO]


def _redactar_conteo(conteo: dict[str, int]) -> dict[str, int]:
    """Conteo por veredicto con las claves redactadas, SUMANDO si dos claves colisionan.

    Redactar (o truncar a `_MAX_TEXTO`) puede hacer que dos etiquetas distintas terminen con el
    mismo texto: una comprension de diccionario perderia uno de los dos conteos y el detalle no
    cuadraria con `total`.
    """
    resultado: dict[str, int] = {}
    for clave, valor in conteo.items():
        etiqueta = redactar(clave)
        resultado[etiqueta] = resultado.get(etiqueta, 0) + int(valor)
    return dict(sorted(resultado.items()))


@dataclass(frozen=True)
class ResumenRol:
    """Conteo de evidencia de UN rol: total, clases y `MATCH` por clase."""

    rol: str
    total: int = 0
    verificada: int = 0
    declarativa: int = 0
    sin_evidencia: int = 0
    match_verificado: int = 0
    match_declarativo: int = 0
    veredictos: dict[str, int] = field(default_factory=dict)

    @property
    def tiene_verificada(self) -> bool:
        """True si el rol tiene al menos un registro con evidencia verificada."""
        return self.verificada > 0

    def a_dict(self) -> dict[str, Any]:
        """Representacion serializable del resumen del rol."""
        return {
            "rol": redactar(self.rol),
            "total": self.total,
            "verificada": self.verificada,
            "declarativa": self.declarativa,
            "sin_evidencia": self.sin_evidencia,
            "match_verificado": self.match_verificado,
            "match_declarativo": self.match_declarativo,
            "veredictos": _redactar_conteo(self.veredictos),
        }


@dataclass(frozen=True)
class Reporte:
    """Agregado del ledger de procedencia: totales, roles y la compuerta derivada."""

    ruta: str
    existe: bool
    registros: int
    ilegibles: int
    roles: tuple[ResumenRol, ...]
    totales: dict[str, int]

    @property
    def roles_sin_verificada(self) -> tuple[str, ...]:
        """Roles con evidencia registrada pero CERO verificada (solo declarativa o sin evidencia)."""
        return tuple(
            resumen.rol for resumen in self.roles if resumen.total and not resumen.tiene_verificada
        )

    def a_dict(self) -> dict[str, Any]:
        """Representacion serializable del reporte completo (una sola linea JSON)."""
        return {
            "ruta": redactar(self.ruta),
            "existe": self.existe,
            "registros": self.registros,
            "ilegibles": self.ilegibles,
            "totales": dict(self.totales),
            "roles": [resumen.a_dict() for resumen in self.roles],
            "roles_sin_verificada": [redactar(rol) for rol in self.roles_sin_verificada],
        }


def leer_jsonl(ruta: Path | str) -> tuple[list[dict[str, Any]], int]:
    """Registros validos del ledger y numero de lineas ilegibles (SOLO LECTURA).

    No crea el archivo si falta (`([], 0)`) y no aborta por bytes no UTF-8 ni por una linea con
    JSON roto: una linea ilegible se cuenta (`ilegibles`) y se sigue. Si la lectura falla a mitad
    (`OSError`), se devuelven los registros YA leidos en vez de descartarlos: lo leido es evidencia
    real y el fallo se ve en el conteo de `ilegibles`/`registros` del reporte.
    """
    destino = Path(ruta)
    registros: list[dict[str, Any]] = []
    ilegibles = 0
    if not destino.is_file():
        return registros, ilegibles
    try:
        with open(destino, encoding="utf-8", errors="replace") as archivo:
            for linea in archivo:
                linea = linea.strip()
                if not linea:
                    continue
                try:
                    registro = json.loads(linea)
                except json.JSONDecodeError:
                    ilegibles += 1
                    continue
                if isinstance(registro, dict):
                    registros.append(registro)
                else:
                    ilegibles += 1
    except OSError:
        return registros, ilegibles
    return registros, ilegibles


def agregar(registros: list[dict[str, Any]]) -> tuple[ResumenRol, ...]:
    """Agrega los registros POR ROL separando las clases de evidencia (orden: total desc, rol)."""
    acumulado: dict[str, dict[str, Any]] = {}
    for registro in registros:
        rol = str(registro.get("rol") or "").strip() or ROL_SIN_NOMBRE
        datos = acumulado.setdefault(
            rol,
            {
                "total": 0,
                EVIDENCIA_VERIFICADA: 0,
                EVIDENCIA_DECLARATIVA: 0,
                EVIDENCIA_SIN: 0,
                "match_verificado": 0,
                "match_declarativo": 0,
                "veredictos": {},
            },
        )
        clase = clasificar_evidencia(registro.get("origen"), registro.get("modelo_real"))
        veredicto = str(registro.get("veredicto") or "").strip() or "(sin veredicto)"
        datos["total"] += 1
        datos[clase] += 1
        datos["veredictos"][veredicto] = datos["veredictos"].get(veredicto, 0) + 1
        if veredicto == VEREDICTO_MATCH:
            if clase == EVIDENCIA_VERIFICADA:
                datos["match_verificado"] += 1
            elif clase == EVIDENCIA_DECLARATIVA:
                datos["match_declarativo"] += 1
    resumenes = [ResumenRol(rol=rol, **datos) for rol, datos in acumulado.items()]
    resumenes.sort(key=lambda resumen: (-resumen.total, resumen.rol))
    return tuple(resumenes)


def construir_reporte(
    registros: list[dict[str, Any]],
    ruta: Path | str,
    ilegibles: int = 0,
    existe: bool = True,
) -> Reporte:
    """Arma el `Reporte` (puro): totales globales, roles agregados y compuerta derivada."""
    roles = agregar(registros)
    totales = {
        "total": sum(resumen.total for resumen in roles),
        EVIDENCIA_VERIFICADA: sum(resumen.verificada for resumen in roles),
        EVIDENCIA_DECLARATIVA: sum(resumen.declarativa for resumen in roles),
        EVIDENCIA_SIN: sum(resumen.sin_evidencia for resumen in roles),
        "match_verificado": sum(resumen.match_verificado for resumen in roles),
        "match_declarativo": sum(resumen.match_declarativo for resumen in roles),
    }
    return Reporte(
        ruta=str(ruta),
        existe=existe,
        registros=len(registros),
        ilegibles=ilegibles,
        roles=roles,
        totales=totales,
    )


def leer_reporte(ruta: Path | str | None = None) -> Reporte:
    """Lee el ledger (por defecto `logs/model_provenance.jsonl`) y devuelve el `Reporte`."""
    destino = Path(ruta) if ruta is not None else _RUTA_PROCEDENCIA
    registros, ilegibles = leer_jsonl(destino)
    return construir_reporte(registros, destino, ilegibles=ilegibles, existe=destino.is_file())


def verificar(reporte: Reporte) -> tuple[int, str]:
    """Compuerta: (rc, motivo). rc 1 si algun rol solo tiene evidencia declarativa.

    Hoy devuelve 1 a proposito: es la MEDIDA del agujero de F1 (`despachador`, `rol-genealogia`
    y `rol-investigador` no tienen ni un registro verificado), no un fallo de la herramienta.
    Cuando esos roles empiecen a cerrarse con `run_result`/`agent_event`, pasara a 0.
    """
    if not reporte.existe:
        return 1, f"no hay ledger de procedencia en {redactar(reporte.ruta)}"
    if reporte.registros == 0:
        return 1, f"el ledger de procedencia no tiene registros legibles en {redactar(reporte.ruta)}"
    sin_verificada = reporte.roles_sin_verificada
    if sin_verificada:
        detalle = ", ".join(redactar(rol) for rol in sin_verificada)
        return 1, (
            f"{len(sin_verificada)} rol(es) sin evidencia verificada (solo declarativa): {detalle}"
        )
    return 0, (
        f"{len(reporte.roles)} rol(es) con evidencia verificada "
        f"({reporte.totales.get(EVIDENCIA_VERIFICADA, 0)} registro(s) de {reporte.registros})"
    )


def resolver_modelo_real(declarado: str, cliente=None):
    """Modelo REAL detras de una referencia declarada (`@preset/<slug>`), via OpenRouter (F3).

    Delega en `src/core/procedencia_openrouter.py`, que es la unica fuente del criterio y del
    fail-closed (sin evidencia devuelve `verificado=False` con motivo, nunca `verificado` por
    defecto). El import es diferido a proposito: sin `--modelo-real` este modulo no toca la red,
    ni la llave por proposito, ni el cliente HTTP.
    """
    from src.core.procedencia_openrouter import verificar

    return verificar(declarado, cliente=cliente)


def formatear(reporte: Reporte, ahora: datetime | None = None) -> str:
    """Reporte legible: cabecera con la fuente, totales, tabla por rol y roles sin verificar."""
    marca = ahora_lima(ahora).strftime("%Y-%m-%d %H:%M")
    if not reporte.existe:
        estado_fuente = "NO EXISTE (no se crea: este modulo es solo lectura)"
    else:
        estado_fuente = f"{reporte.registros} registro(s) legible(s), {reporte.ilegibles} ilegible(s)"
    totales = reporte.totales
    lineas = [
        f"PROCEDENCIA DE MODELOS — {marca} (America/Lima, UTC-5)",
        f"FUENTE: {redactar(reporte.ruta)} · {estado_fuente}",
        "",
        "EVIDENCIA VERIFICADA: origen run_result/agent_event (el modelo lo informa Cline).",
        "EVIDENCIA DECLARATIVA: origen forzado (lo que el despachador PIDIO: un MATCH ahi es",
        "  tautologico y NO prueba que modelo corrio).",
        "SIN EVIDENCIA: cortes y origenes no reconocidos.",
        "",
        (
            f"TOTAL: {totales.get('total', 0)} · verificada {totales.get(EVIDENCIA_VERIFICADA, 0)}"
            f" · declarativa {totales.get(EVIDENCIA_DECLARATIVA, 0)}"
            f" · sin_evidencia {totales.get(EVIDENCIA_SIN, 0)}"
        ),
        (
            f"MATCH: {totales.get('match_verificado', 0)} verificado(s)"
            f" · {totales.get('match_declarativo', 0)} declarativo(s) (tautologico(s))"
        ),
        "",
        f"{'ROL':<28} {'VERIF.':>7} {'DECLAR.':>8} {'SIN EV.':>8} {'TOTAL':>7}  {'MATCH V/D':>10}",
        f"{'-' * 28} {'-' * 7} {'-' * 8} {'-' * 8} {'-' * 7}  {'-' * 10}",
    ]
    for resumen in reporte.roles:
        match = f"{resumen.match_verificado}/{resumen.match_declarativo}"
        lineas.append(
            f"{redactar(resumen.rol):<28} {resumen.verificada:>7} {resumen.declarativa:>8}"
            f" {resumen.sin_evidencia:>8} {resumen.total:>7}  {match:>10}"
        )
    if not reporte.roles:
        lineas.append("(sin roles: el ledger no tiene registros legibles)")
    sin_verificada = reporte.roles_sin_verificada
    lineas.append("")
    if sin_verificada:
        lineas.append(
            f"ROLES SIN EVIDENCIA VERIFICADA ({len(sin_verificada)}): "
            + ", ".join(redactar(rol) for rol in sin_verificada)
        )
    else:
        lineas.append("ROLES SIN EVIDENCIA VERIFICADA: ninguno")
    return "\n".join(lineas)


def reporte_json(reporte: Reporte) -> str:
    """UNA sola linea JSON parseable con totales, roles y roles sin evidencia verificada."""
    return json.dumps(reporte.a_dict(), ensure_ascii=False)


def main(argv: list[str] | None = None) -> int:
    """CLI: reporte legible (o `--json`), con `--check` para usarlo como compuerta."""
    habilitar_utf8()
    parser = argparse.ArgumentParser(
        description=(
            "Procedencia de modelos: separa evidencia declarativa (origen=forzado) de "
            "verificada (origen=run_result/agent_event), por rol. SOLO LECTURA."
        ),
    )
    parser.add_argument("--json", action="store_true", help="Imprime una sola linea JSON parseable.")
    parser.add_argument(
        "--check",
        action="store_true",
        help=(
            "Sale con 0 si todos los roles tienen evidencia verificada y con 1 si alguno solo "
            "tiene declarativa (o si el ledger falta o no tiene registros)."
        ),
    )
    parser.add_argument("--ruta", default=None, help="Ledger alternativo (pruebas).")
    parser.add_argument(
        "--modelo-real",
        metavar="REF",
        default=None,
        help=(
            "Resuelve el modelo REAL detras de una referencia declarada (p.ej. @preset/<slug>) "
            "preguntando a OpenRouter. Es la unica opcion de este modulo que usa red."
        ),
    )
    args = parser.parse_args(argv)

    if args.modelo_real is not None:
        from src.core.procedencia_openrouter import formatear as formatear_resolucion
        from src.core.procedencia_openrouter import resolucion_json

        resolucion = resolver_modelo_real(args.modelo_real)
        print(resolucion_json(resolucion) if args.json else formatear_resolucion(resolucion))
        if args.check:
            return 0 if resolucion.verificado else 1
        return 0

    reporte = leer_reporte(args.ruta)
    print(reporte_json(reporte) if args.json else formatear(reporte))
    if args.check:
        return verificar(reporte)[0]
    return 0


if __name__ == "__main__":
    sys.exit(main())



