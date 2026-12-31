"""Salida estructurada + guardrails deterministas por tipo de tarea (GUARDRAILS-SALIDA, ADR-002 punto 1).

Que resuelve
------------
Hoy un despacho se da por bueno si el proceso hijo termino con `rc == 0` y devolvio texto no
vacio (`validar_resultado_bolsa`). Eso es tautologico: si el modelo declara "pytest ok" y "toque
solo src/core/x.py", nadie lo contrasta con la realidad. Este modulo separa las dos cosas:

    - DECLARADO: lo que el agente dice en una salida estructurada validada con Pydantic
      (`extra="forbid"`, `pydantic` 2.14.4 ya instalado).
    - VERIFICADO: lo que Python comprueba con hechos objetivos (`git diff`, `ruff`, `pytest`,
      MD5 de los `.ged`). Un campo declarado (`pruebas_ok`, `md5_declarados`) NUNCA decide el
      resultado: si existe, solo se compara contra lo verificado y una discrepancia es un fallo.

Tipos piloto: `codigo`, `investigacion`, `genealogia`. Los otros tres
(`documentacion`, `arquitectura_ssot`, `costos`) se reconocen con un mensaje claro de "no
piloto todavia" y no se validan aqui.

Transporte (por que no se exige JSON puro en stdout)
----------------------------------------------------
`agy` y `cline-cli` emiten eventos y prosa de herramientas: forzar todo el stdout a JSON rompe
salidas validas (riesgo #1 de `docs/bitacora_cline/54_opinion_experto_patrones.md` §2). Por eso
la salida estructurada se toma de un bloque delimitado FINAL de la respuesta

    <<<SALIDA_ESTRUCTURADA>>>
    {"resumen": "...", ...}
    <<<FIN_SALIDA_ESTRUCTURADA>>>

o de un archivo JSON (`logs/salidas/<dispatch_id>.json`, cuya ruta viaja en el encargo). JSON
invalido o campos extra => fallo de formato.

Alcance de este modulo
----------------------
No lanza despachos, no toca la idempotencia (`ledger.py`) y no se integra todavia en
`delegacion.py`/`cierre.py`: expone funciones publicas (`validar_salida`,
`validar_con_reintentos`, `descomponer_pedido`) para que el punto 3 del plan (`src/core/flujo.py`)
las use. El ejecutor del reintento es inyectable, asi que aqui no hay ni una llamada a un modelo.

Reparto en modulos (todos sin dependencias nuevas):
    - `src/core/guardrails_contratos.py`: tipos piloto/no piloto, errores y esquemas Pydantic.
    - `src/core/guardrails_hechos.py`: `Contexto`, `Hallazgo` y todo lo VERIFICABLE (git, MD5,
      frontera de escritura, `ruff`/`pytest` reales).
    - `src/core/guardrails_descomposicion.py`: division determinista del pedido en sub-tareas.
    - `src/core/guardrails_salida.py` (este): extraccion, validacion, reintentos, informe y CLI.

Uso CLI (offline, sin modelos: solo verifica hechos locales)
------------------------------------------------------------
    python -m src.core.guardrails_salida --tipo codigo --salida logs/salidas/d1.json --rol programador --ref HEAD
    python -m src.core.guardrails_salida --tipo genealogia --salida logs/salidas/d2.txt --md5-antes logs/salidas/antes.json
    python -m src.core.guardrails_salida --descomponer "Implementa X y luego investiga Y"

Toda salida textual que este modulo registra pasa por `src.core.redaccion.redactar_texto` (B9).
"""

from __future__ import annotations

import argparse
import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from src.core.consola import habilitar_utf8
from src.core.guardrails_contratos import (
    DELIMITADOR_FIN,
    DELIMITADOR_INICIO,
    ESQUEMAS,
    MAX_INTENTOS_CLI,
    MAX_MOTIVO,
    TIPOS_NO_PILOTO,
    TIPOS_PILOTO,
    ErrorTipoDesconocido,
    ErrorTipoNoPiloto,
    SalidaCodigo,
    SalidaGenealogia,
    SalidaInvestigacion,
    Subtarea,
    _validar_tipo,
)
from src.core.guardrails_descomposicion import descomponer_pedido
from src.core.guardrails_hechos import (
    GUARDRAILS,
    PERMITIDOS_INVESTIGACION,
    RAIZ_REPO,
    Contexto,
    Hallazgo,
    archivos_cambiados,
    md5_archivos,
)
from src.core.redaccion import redactar_texto

__all__ = [
    "MAX_INTENTOS_CLI",
    "PERMITIDOS_INVESTIGACION",
    "TIPOS_NO_PILOTO",
    "TIPOS_PILOTO",
    "Contexto",
    "ErrorTipoDesconocido",
    "ErrorTipoNoPiloto",
    "Hallazgo",
    "ResultadoReintentos",
    "ResultadoValidacion",
    "SalidaCodigo",
    "SalidaGenealogia",
    "SalidaInvestigacion",
    "Subtarea",
    "archivos_cambiados",
    "descomponer_pedido",
    "extraer_salida_estructurada",
    "md5_archivos",
    "texto_informe",
    "validar_con_reintentos",
    "validar_salida",
]


#: Firma del ejecutor de un reintento: (motivo, solo_formato) -> nueva respuesta del agente.
EjecutorReintento = Callable[..., str]


def _redactar_valor(valor: Any) -> Any:
    """Redacta recursivamente los strings de una estructura (B9)."""
    if isinstance(valor, str):
        return redactar_texto(valor)
    if isinstance(valor, (list, tuple)):
        return [_redactar_valor(v) for v in valor]
    if isinstance(valor, Mapping):
        return {str(k): _redactar_valor(v) for k, v in valor.items()}
    return valor


@dataclass(frozen=True)
class ResultadoValidacion:
    """Veredicto de un intento: formato + guardrails, con el declarado separado del verificado."""

    tipo: str
    intento: int = 1
    formato_ok: bool = False
    hallazgos: tuple[Hallazgo, ...] = ()
    salida: Any = None
    declarado: Mapping[str, Any] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        """True solo si el formato es valido y TODAS las reglas deterministas pasan."""
        return self.formato_ok and all(h.ok for h in self.hallazgos)

    @property
    def fallos(self) -> tuple[Hallazgo, ...]:
        """Hallazgos que fallaron (vacio si todo paso)."""
        return tuple(h for h in self.hallazgos if not h.ok)

    @property
    def fallo_solo_formato(self) -> bool:
        """True si lo unico que fallo fue el formato JSON/esquema (habilita reformateo corto)."""
        if self.formato_ok:
            return False
        return all(hallazgo.regla == "formato" for hallazgo in self.fallos)

    @property
    def motivo(self) -> str:
        """Motivo legible y REDACTADO del fallo; es el feedback exacto del reintento."""
        if self.ok:
            return ""
        partes = [f"- {h.regla}: {h.detalle}" for h in self.fallos]
        if not partes:
            partes = ["- formato: la salida estructurada no es valida"]
        return redactar_texto("\n".join(partes), max_len=MAX_MOTIVO)

    def a_dict(self) -> dict:
        """Version serializable (y redactada) del veredicto, apta para logs."""
        return {
            "tipo": self.tipo,
            "intento": self.intento,
            "ok": self.ok,
            "formato_ok": self.formato_ok,
            "motivo": self.motivo,
            "declarado": {k: _redactar_valor(v) for k, v in dict(self.declarado).items()},
            "hallazgos": [
                {"regla": h.regla, "ok": h.ok, "detalle": redactar_texto(h.detalle)}
                for h in self.hallazgos
            ],
        }


@dataclass(frozen=True)
class ResultadoReintentos:
    """Resultado final del bucle acotado de intentos."""

    tipo: str
    intentos: int
    resultados: tuple[ResultadoValidacion, ...] = ()
    #: Motivos exactos enviados como feedback (en orden), redactados.
    feedback: tuple[str, ...] = ()
    #: True si el ultimo reintento fue solo de reformateo (no se re-ejecuto el trabajo).
    solo_formato: bool = False

    @property
    def ok(self) -> bool:
        """True si el ultimo intento paso todos los guardrails."""
        return bool(self.resultados) and self.resultados[-1].ok

    @property
    def ultimo(self) -> ResultadoValidacion | None:
        """Ultimo veredicto (None si no hubo intentos)."""
        return self.resultados[-1] if self.resultados else None

    def a_dict(self) -> dict:
        """Version serializable (y redactada) del bucle completo."""
        return {
            "tipo": self.tipo,
            "ok": self.ok,
            "intentos": self.intentos,
            "solo_formato": self.solo_formato,
            "feedback": list(self.feedback),
            "resultados": [r.a_dict() for r in self.resultados],
        }




# --------------------------------------------------------------------------- extraccion y esquema


def extraer_salida_estructurada(texto: str) -> str | None:
    """Extrae el cuerpo del bloque delimitado FINAL o, si no hay bloque, un JSON puro.

    Devuelve `None` si no hay bloque completo (`<<<SALIDA_ESTRUCTURADA>>>` sin su cierre) ni un
    objeto JSON de parte a parte. El bloque se busca desde el FINAL: si el CLI repite el
    delimitador, manda el ultimo (la salida estructurada va al final de la respuesta).
    """
    crudo = texto or ""
    inicio = crudo.rfind(DELIMITADOR_INICIO)
    if inicio != -1:
        desde = inicio + len(DELIMITADOR_INICIO)
        fin = crudo.find(DELIMITADOR_FIN, desde)
        if fin == -1:
            return None
        return crudo[desde:fin].strip()
    limpio = crudo.strip().lstrip("\ufeff")
    if limpio.startswith("{") and limpio.endswith("}"):
        return limpio
    return None


def _resumen_esquema(exc: ValidationError) -> str:
    """Resumen corto y legible de los errores de Pydantic (incluye los campos extra)."""
    partes: list[str] = []
    for error in exc.errors():
        ubicacion = ".".join(str(p) for p in error.get("loc", ())) or "(raiz)"
        if error.get("type") == "extra_forbidden":
            partes.append(f"campo extra no permitido: {ubicacion}")
        else:
            partes.append(f"{ubicacion}: {error.get('msg', 'invalido')}")
    return redactar_texto("; ".join(partes) or "esquema invalido", max_len=400)


def validar_salida(
    tipo: str,
    texto: str,
    *,
    contexto: Contexto | None = None,
    intento: int = 1,
) -> ResultadoValidacion:
    """Valida un intento completo: formato/esquema + guardrails deterministas del tipo.

    `texto` es la respuesta cruda del agente (con su bloque delimitado) o el contenido de un
    archivo JSON. Lanza `ErrorTipoDesconocido`/`ErrorTipoNoPiloto` si el tipo no es piloto.
    """
    tipo_norm = _validar_tipo(tipo)
    ctx = contexto if contexto is not None else Contexto()

    cuerpo = extraer_salida_estructurada(texto)
    if cuerpo is None:
        detalle = (
            f"no se encontro la salida estructurada: falta el bloque {DELIMITADOR_INICIO} ... "
            f"{DELIMITADOR_FIN} al final de la respuesta (o un JSON completo)"
        )
        return ResultadoValidacion(
            tipo=tipo_norm,
            intento=intento,
            formato_ok=False,
            hallazgos=(Hallazgo("formato", False, detalle),),
        )

    try:
        datos = json.loads(cuerpo)
    except json.JSONDecodeError as exc:
        detalle = f"JSON invalido en la salida estructurada: {exc.msg} (linea {exc.lineno})"
        return ResultadoValidacion(
            tipo=tipo_norm,
            intento=intento,
            formato_ok=False,
            hallazgos=(Hallazgo("formato", False, detalle),),
        )

    if not isinstance(datos, dict):
        return ResultadoValidacion(
            tipo=tipo_norm,
            intento=intento,
            formato_ok=False,
            hallazgos=(Hallazgo("formato", False, "la salida debe ser un objeto JSON"),),
        )

    try:
        modelo = ESQUEMAS[tipo_norm].model_validate(datos)
    except ValidationError as exc:
        return ResultadoValidacion(
            tipo=tipo_norm,
            intento=intento,
            formato_ok=False,
            hallazgos=(Hallazgo("formato", False, _resumen_esquema(exc)),),
        )

    declarado = dict(modelo.model_dump())
    hallazgos = GUARDRAILS[tipo_norm](modelo, ctx)
    return ResultadoValidacion(
        tipo=tipo_norm,
        intento=intento,
        formato_ok=True,
        hallazgos=tuple(hallazgos),
        salida=modelo,
        declarado=declarado,
    )


# --------------------------------------------------------------------------- reintentos acotados


def validar_con_reintentos(
    tipo: str,
    respuesta: str,
    *,
    contexto: Contexto | None = None,
    ejecutar_reintento: EjecutorReintento | None = None,
    max_intentos: int = MAX_INTENTOS_CLI,
) -> ResultadoReintentos:
    """Valida con un bucle ACOTADO de intentos (maximo `MAX_INTENTOS_CLI` = 2 en despachos CLI).

    `ejecutar_reintento(motivo, solo_formato=...)` es inyectable: este modulo NO despacha ni
    toca la idempotencia. El reintento recibe el motivo EXACTO del fallo; si lo unico que fallo
    fue el formato (`fallo_solo_formato`), `solo_formato=True` indica que basta reformatear sin
    re-ejecutar el trabajo (riesgo de costo x2-x3 de `54_opinion_experto_patrones.md` §2).

    Si no se inyecta ejecutor, hay un solo intento (no se inventa un reintento implicito).
    """
    tipo_norm = _validar_tipo(tipo)
    total = max(1, min(int(max_intentos), MAX_INTENTOS_CLI))
    resultados: list[ResultadoValidacion] = []
    feedback: list[str] = []
    solo_formato = False
    texto = respuesta or ""

    for intento in range(1, total + 1):
        resultado = validar_salida(tipo_norm, texto, contexto=contexto, intento=intento)
        resultados.append(resultado)
        if resultado.ok:
            break
        if intento >= total or ejecutar_reintento is None:
            break
        motivo = resultado.motivo
        feedback.append(motivo)
        solo_formato = resultado.fallo_solo_formato
        try:
            nueva = ejecutar_reintento(motivo, solo_formato=solo_formato)
        except Exception:  # noqa: BLE001 - el ejecutor es ajeno: su fallo no tumba el veredicto
            break
        if not (nueva or "").strip():
            break
        texto = nueva

    return ResultadoReintentos(
        tipo=tipo_norm,
        intentos=len(resultados),
        resultados=tuple(resultados),
        feedback=tuple(feedback),
        solo_formato=solo_formato,
    )


# --------------------------------------------------------------------------- informes y CLI


def _lineas_validacion(resultado: ResultadoValidacion) -> list[str]:
    """Lineas legibles de un veredicto (sin redactar: lo hace `texto_informe`)."""
    estado = "OK" if resultado.ok else "FALLO"
    formato = "ok" if resultado.formato_ok else "invalido"
    lineas = [
        f"tipo={resultado.tipo} intento={resultado.intento} formato={formato} veredicto={estado}"
    ]
    for hallazgo in resultado.hallazgos:
        marca = "ok" if hallazgo.ok else "FALLO"
        lineas.append(f"  [{marca}] {hallazgo.regla}: {hallazgo.detalle}")
    return lineas


def texto_informe(resultado: ResultadoValidacion | ResultadoReintentos) -> str:
    """Informe legible de un veredicto o de un bucle de reintentos, siempre REDACTADO (B9)."""
    if isinstance(resultado, ResultadoReintentos):
        estado = "OK" if resultado.ok else "FALLO"
        sufijo = " (ultimo reintento solo de formato)" if resultado.solo_formato else ""
        lineas = [f"tipo={resultado.tipo} intentos={resultado.intentos} veredicto={estado}{sufijo}"]
        for indice, motivo in enumerate(resultado.feedback, start=1):
            lineas.append(f"feedback {indice}:\n{motivo}")
        if resultado.ultimo is not None:
            lineas.extend(_lineas_validacion(resultado.ultimo))
    else:
        lineas = _lineas_validacion(resultado)
    return redactar_texto("\n".join(lineas))


def _texto_de_entrada(args: argparse.Namespace) -> str:
    """Texto a validar: el archivo `--salida` o el `--texto` en linea."""
    if args.salida:
        return Path(args.salida).read_text(encoding="utf-8-sig", errors="replace")
    return args.texto or ""


def _main(argv: Sequence[str] | None = None) -> int:
    """CLI offline de verificacion (no llama a ningun modelo)."""
    habilitar_utf8()
    parser = argparse.ArgumentParser(
        description="Verifica una salida estructurada contra hechos locales (sin modelos)."
    )
    parser.add_argument("--tipo", help=f"tipo de tarea: {', '.join(TIPOS_PILOTO)}")
    parser.add_argument("--salida", help="archivo con la respuesta del agente o el JSON")
    parser.add_argument("--texto", help="respuesta del agente en linea")
    parser.add_argument("--rol", help="rol que ejecuto la tarea (para la frontera de escritura)")
    parser.add_argument("--ref", help="referencia de git para comparar (p.ej. HEAD)")
    parser.add_argument("--raiz", help="raiz del repo a verificar (por defecto, este repo)")
    parser.add_argument("--md5-antes", dest="md5_antes", help="JSON {ruta_ged: md5} previo")
    parser.add_argument("--permite-cambios", action="store_true", help="el .ged puede cambiar")
    parser.add_argument("--sin-pruebas", action="store_true", help="no ejecutar ruff/pytest")
    parser.add_argument("--descomponer", metavar="PEDIDO", help="divide el pedido en subtareas")
    parser.add_argument("--json", action="store_true", help="salida JSON")
    args = parser.parse_args(argv)

    if args.descomponer is not None:
        try:
            subtareas = descomponer_pedido(args.descomponer)
        except (ErrorTipoDesconocido, ErrorTipoNoPiloto) as exc:
            print(redactar_texto(f"ERROR: {exc}"))
            return 2
        if args.json:
            print(json.dumps([s.model_dump() for s in subtareas], ensure_ascii=False, indent=2))
        else:
            for subtarea in subtareas:
                estado = "piloto" if subtarea.piloto else "NO piloto"
                print(f"- [{subtarea.tipo}] ({estado}) {subtarea.encargo}")
        return 0

    if not args.tipo:
        parser.error("--tipo es obligatorio (o usa --descomponer)")

    md5_antes = None
    if args.md5_antes:
        md5_antes = json.loads(Path(args.md5_antes).read_text(encoding="utf-8"))
    contexto = Contexto(
        rol=args.rol,
        ref=args.ref,
        raiz=Path(args.raiz) if args.raiz else RAIZ_REPO,
        md5_antes=md5_antes,
        requiere_sin_cambios=not args.permite_cambios,
        verificar_pruebas=not args.sin_pruebas,
    )
    try:
        resultado = validar_salida(args.tipo, _texto_de_entrada(args), contexto=contexto)
    except (ErrorTipoDesconocido, ErrorTipoNoPiloto) as exc:
        print(redactar_texto(f"ERROR: {exc}"))
        return 2
    if args.json:
        print(json.dumps(resultado.a_dict(), ensure_ascii=False, indent=2))
    else:
        print(texto_informe(resultado))
    return 0 if resultado.ok else 1


if __name__ == "__main__":
    raise SystemExit(_main())
