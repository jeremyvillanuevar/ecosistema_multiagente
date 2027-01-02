"""Orquestador determinista en Python: planificador de solo lectura + ejecucion por pasos.

Que resuelve (ADR-002, punto 7 del plan aprobado; `BACKLOG.md` `PLANIFICADOR`)
--------------------------------------------------------------------------------
Hoy el orquestador y los roles ejecutan en vez de repartir: un pedido compuesto (codigo +
investigacion + documentacion) acaba en un solo despacho que hace lo que puede. Este modulo
parte el pedido en un PLAN de pasos y lo ejecuta paso a paso por el despachador existente.

Reparto de responsabilidades (nada de esto es un agente nuevo):

    - PLANIFICADOR: se reutiliza un rol ENRUTABLE que ya existe
      (`arquitecto-ecosistema`, `ROL_PLANIFICADOR`) en MODO PLANIFICADOR de solo lectura. No se
      crea ningun rol en el SSOT (`config_roles_modelos.json` no se toca).
    - COMPUERTA DETERMINISTA (`compuerta`): Python valida el plan (roles enrutables, <= 5 pasos,
      DAG sin ciclos, frontera de escritura, topes) ANTES de gastar un solo despacho de paso.
    - EJECUCION: `ejecutar` despacha cada paso en orden con `runner.lanzar_agente_rol`, a
      profundidad 1 (`MAX_DEPTH` no cambia: el planificador nunca delega y este modulo es codigo
      Python, no un agente).
    - ESTADO: en memoria y como JSON (`EstadoFlujo.a_dict()`). NO se escriben checkpoints en
      `logs/flujos/`: eso es el punto 3 (`MICRO-FLOWS-CHECKPOINT`). El punto de extension ya esta
      aqui: `registrar_checkpoint` (callback opcional, por defecto no-op; cuando exista el punto 3
      escribira `logs/flujos/<flujo_id>.json` sin tocar la logica de ejecucion).

Topes duros por flujo (ADR-002, estandar aprobado por Jeremy el 31-dic-2026)
---------------------------------------------------------------------------
    5 pasos (`MAX_PASOS`), 8 despachos en total incluidos planificador, reintentos y recuperacion
    (`MAX_DESPACHOS`), US$0.10 acumulados para motores de pago (`TOPE_USD_FLUJO`; agy cuenta US$0
    pero SI cuenta despachos) y 1 intervencion de recuperacion del planificador
    (`MAX_RECUPERACIONES`). Al superar un tope el flujo se detiene con `tope_pasos`,
    `tope_despachos` o `tope_usd`.

Solo lectura del planificador (dos capas, ambas fail-closed)
-----------------------------------------------------------
1. **Denegacion en el hook de agy** (`guard_agy`): `flujo.py` fija
   `ECOSISTEMA_MODO_PLANIFICADOR=1` en el entorno SOLO durante el despacho del planificador (el
   hijo hereda el entorno en el `Popen`; se restaura al volver). Con esa marca, `guard_agy`
   deniega TODA herramienta de escritura y todo `run_command`. No se toca
   `barrera_comandos.py`, `cortacircuito.py` ni el SSOT, y la marca no debilita ninguna regla
   existente: solo agrega denegaciones.
2. **Verificacion posterior fail-closed** (`_estado_git`): se compara `git status --porcelain`
   mas la huella SHA-256 de cada archivo ya modificado o no rastreado ANTES y DESPUES del
   planificador, excluyendo UNICAMENTE `docs/archivo_despachos.md` y `shared/ESTADO_PROYECTO.md`
   (contabilidad automatica del despachador al archivar el cierre; `logs/` NO se ignora). Si
   cambio cualquier otra ruta o el contenido de un archivo previamente modificado, el plan se
   rechaza con estado `planificador_escribio` y no se despacha ningun paso. Si el estado de git o
   la huella no se pueden leer, el flujo se detiene con `error` (no se asume que no hubo
   escritura). Esta capa cubre el camino de Cline, cuyo hook (`barrera_comandos.py`) no se puede
   editar desde este encargo.

Garantias adicionales
---------------------
    - Contexto entre pasos con `contexto_despachos.construir_contexto` (topes 4000/8000, maximo 3
      fuentes, genealogia bloqueada hacia otros dominios y delimitadores con nonce). Si el
      contexto no se puede construir, el paso corre SIN contexto (nunca con datos sin delimitar).
    - Guardrails del punto 1 tras cada paso piloto (`codigo`, `investigacion`, `genealogia`); los
      tipos no piloto se registran como `sin guardrail de hechos` sin fingir verificacion.
    - Los pasos se ejecutan SIEMPRE en serie (`SERIE_SIEMPRE`), tambien los de genealogia.
    - Toda salida textual pasa por `src.core.redaccion.redactar_texto` (B9).
    - `despachar`, `esperar`, `construir_contexto_fn`, `validador`, `estado_git` y
      `registrar_checkpoint` son INYECTABLES: las pruebas no lanzan procesos ni gastan dinero.

Uso CLI
-------
    python -m src.core.flujo --pedido "implementa X y luego documenta Y" --dry-run
    python -m src.core.flujo --pedido "..." --json
    python -m src.core.flujo --pedido "..." --aprobar      # plan que requiere Nivel 2 o > 3 pasos

Codigos de salida: 0 `completado` / `dry_run` / `requiere_aprobacion`; 1 cualquier otro estado.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from src.core import enrutador, fronteras_roles, git_bin
from src.core.consola import habilitar_utf8
from src.core.contexto_despachos import ErrorContextoDespacho, construir_contexto
from src.core.guard_agy import ENV_MODO_PLANIFICADOR
from src.core.guardrails_contratos import (
    DELIMITADOR_FIN,
    DELIMITADOR_INICIO,
    TIPOS_NO_PILOTO,
    TIPOS_PILOTO,
    ErrorTipoDesconocido,
    ErrorTipoNoPiloto,
)
from src.core.guardrails_descomposicion import descomponer_pedido
from src.core.guardrails_hechos import Contexto, Hallazgo, md5_archivos
from src.core.guardrails_salida import (
    ResultadoValidacion,
    validar_salida,
)
from src.core.redaccion import redactar_texto

__all__ = [
    "CONTRATOS_SALIDA_PILOTO",
    "CONTRATO_PLAN",
    "CONTRATO_RECUPERACION",
    "ESTADO_COMPLETADO",
    "ESTADO_DETENIDO_RECUPERACION",
    "ESTADO_DRY_RUN",
    "ESTADO_ERROR",
    "ESTADO_PASO_FALLIDO",
    "ESTADO_PLANIFICADOR_ESCRIBIO",
    "ESTADO_PLAN_INVALIDO",
    "ESTADO_REQUIERE_APROBACION",
    "ESTADO_TOPE_DESPACHOS",
    "ESTADO_TOPE_PASOS",
    "ESTADO_TOPE_USD",
    "MAX_DESPACHOS",
    "MAX_PASOS",
    "MAX_RECUPERACIONES",
    "PASOS_SIN_APROBACION",
    "ROL_PLANIFICADOR",
    "RUTAS_CONTABILIDAD_IGNORADAS",
    "SERIE_SIEMPRE",
    "TOPE_USD_FLUJO",
    "EstadoFlujo",
    "PasoEjecutado",
    "PasoPlan",
    "PlanEjecucion",
    "VeredictoCompuerta",
    "compuerta",
    "contrato_salida_paso",
    "ejecutar",
    "ejecutar_consejo",
    "extraer_bloque_estructurado",
    "extraer_plan",
    "texto_informe",
]

#: Rol del SSOT que ejerce de PLANIFICADOR. Se reutiliza uno existente y enrutable: el plan del
#: punto 7 prohibe crear un rol nuevo en el SSOT.
ROL_PLANIFICADOR = "arquitecto-ecosistema"

#: Tope de pasos de un plan (ADR-002: maximo 5 pasos por flujo).
MAX_PASOS = 5
#: Tope de despachos del flujo ENTERO: planificador, pasos, reintentos y recuperacion.
MAX_DESPACHOS = 8
#: Tope de dinero acumulado del flujo para motores de pago (agy cuenta US$0 pero cuenta despachos).
TOPE_USD_FLUJO = 0.10
#: Intervenciones de recuperacion del planificador en TODO el flujo (ADR-002).
MAX_RECUPERACIONES = 1
#: Un plan con mas pasos que esto exige aprobacion explicita (`--aprobar`).
PASOS_SIN_APROBACION = 3
#: Maximo de fuentes de contexto por paso (tope de `contexto_despachos`).
MAX_FUENTES_CONTEXTO = 3
#: Los pasos se ejecutan SIEMPRE en serie, tambien los de genealogia (escritor unico).
SERIE_SIEMPRE = True

MAX_RESPUESTA = 1200
MAX_ESPERA_PASO_S = 900.0
INTERVALO_MONITOR_S = 2.0
MAX_INTENTOS_PLAN = 2

_RAIZ = Path(__file__).resolve().parents[2]

# --- Estados finales -----------------------------------------------------------------------
ESTADO_COMPLETADO = "completado"
ESTADO_PLAN_INVALIDO = "plan_invalido"
ESTADO_REQUIERE_APROBACION = "requiere_aprobacion"
ESTADO_PASO_FALLIDO = "paso_fallido"
ESTADO_TOPE_PASOS = "tope_pasos"
ESTADO_TOPE_DESPACHOS = "tope_despachos"
ESTADO_TOPE_USD = "tope_usd"
ESTADO_DETENIDO_RECUPERACION = "detenido_por_recuperacion"
ESTADO_PLANIFICADOR_ESCRIBIO = "planificador_escribio"
ESTADO_ERROR = "error"
#: Estado de la vista previa `--dry-run`: no es un flujo real (no se despacha nada).
ESTADO_DRY_RUN = "dry_run"

_ESTADOS_OK_CLI = (ESTADO_COMPLETADO, ESTADO_DRY_RUN, ESTADO_REQUIERE_APROBACION)

#: Marca de "no se verifico nada": los tipos no piloto NO fingen un veredicto.
SIN_GUARDRAIL = "sin guardrail de hechos"

Despachador = Callable[..., Mapping[str, Any]]
Esperador = Callable[..., Mapping[str, Any]]
ConstructorContexto = Callable[..., Any]
Validador = Callable[[str, str, str], ResultadoValidacion]
RegistradorCheckpoint = Callable[[dict], None]
ObservadorGit = Callable[[], "str | None"]


# --------------------------------------------------------------------------- contratos (Punto 1)


class _Esquema(BaseModel):
    """Base de los contratos del planificador: campos extra PROHIBIDOS (`extra="forbid"`)."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class PasoPlan(_Esquema):
    """Un paso del plan: quien hace que, con que tipo de tarea y de que pasos depende."""

    id: str = Field(min_length=1, max_length=32)
    #: Rol del SSOT (debe existir y ser enrutable; `despachador` no lo es).
    rol: str = Field(min_length=1, max_length=64)
    #: Tipo de tarea del Punto 1 (`codigo`, `investigacion`, `genealogia`, ...).
    tipo_tarea: str = Field(min_length=1, max_length=32)
    encargo: str = Field(min_length=1, max_length=4000)
    #: Ids de pasos que deben terminar antes (DAG sin ciclos).
    depende_de: list[str] = Field(default_factory=list, max_length=MAX_PASOS)
    #: Ids de pasos cuyo resultado se inyecta como contexto (maximo 3 fuentes).
    contexto_de: list[str] = Field(default_factory=list, max_length=MAX_FUENTES_CONTEXTO)
    #: True si el paso exige aprobacion explicita de Jeremy (Nivel 2).
    requiere_nivel_2: bool = False


class PlanEjecucion(_Esquema):
    """Plan completo: como mucho `MAX_PASOS` pasos (un sexto paso es un fallo de formato)."""

    pasos: list[PasoPlan] = Field(min_length=1, max_length=MAX_PASOS)


class DecisionRecuperacion(_Esquema):
    """Enum CERRADO que puede devolver el planificador en su unica intervencion de recuperacion."""

    decision: str = Field(min_length=1)
    rol: str | None = None
    ajuste: str | None = None


#: Decisiones validas de recuperacion (cualquier otra cosa se trata como `detener_y_escalar`).
DECISIONES_RECUPERACION = ("reintentar_con_ajuste", "reasignar_rol", "detener_y_escalar")

#: Contrato que recibe el planificador. Se arma por concatenacion (sin `format`) para no tener que
#: escapar las llaves del ejemplo JSON.
CONTRATO_PLAN = (
    "MODO PLANIFICADOR (solo lectura). Tu unica tarea es devolver un PLAN DE EJECUCION en JSON.\n"
    "PROHIBIDO en este despacho:\n"
    "- escribir o modificar cualquier archivo (nuevo o existente);\n"
    "- ejecutar comandos que escriban;\n"
    "- despachar a otros roles o crear subagentes.\n"
    "Si necesitas informacion, leela; no la produzcas.\n\n"
    "Contrato exacto (JSON sin campos extra, dentro del bloque "
    + DELIMITADOR_INICIO
    + " ... "
    + DELIMITADOR_FIN
    + " al final de la respuesta, cada delimitador solo en su propia linea):\n"
    '{"pasos": [{"id": "p1", "rol": "<id del SSOT>", "tipo_tarea": "<'
    + "|".join(TIPOS_PILOTO + TIPOS_NO_PILOTO)
    + '>", "encargo": "<que debe hacer ese rol>", "depende_de": [], "contexto_de": [], '
    '"requiere_nivel_2": false}]}\n\n'
    "Reglas duras:\n"
    f"- maximo {MAX_PASOS} pasos;\n"
    "- 'rol' debe existir en el SSOT y ser enrutable ('despachador' NO lo es);\n"
    "- 'depende_de' y 'contexto_de' solo pueden citar pasos ANTERIORES; 'depende_de' debe formar "
    "un DAG sin ciclos;\n"
    f"- 'contexto_de' admite como maximo {MAX_FUENTES_CONTEXTO} ids;\n"
    "- 'requiere_nivel_2' es true solo si el paso necesita aprobacion explicita de Jeremy "
    "(escritura de Nivel 2, genealogia con escritura);\n"
    "- no inventes pasos de mas: si el pedido es de una sola tarea, devuelve un solo paso.\n"
)

#: Contrato de la UNICA intervencion de recuperacion del planificador.
CONTRATO_RECUPERACION = (
    "MODO PLANIFICADOR (recuperacion acotada, solo lectura). Un paso del flujo fallo.\n"
    "PROHIBIDO escribir archivos, ejecutar comandos o despachar.\n"
    "Decide UNA accion y devuelvela en JSON, dentro del bloque "
    + DELIMITADOR_INICIO
    + " ... "
    + DELIMITADOR_FIN
    + " (cada delimitador solo en su propia linea):\n"
    '{"decision": "reintentar_con_ajuste|reasignar_rol|detener_y_escalar", '
    '"rol": "<id del SSOT o null>", "ajuste": "<instruccion corta o null>"}\n'
    "Usa 'reasignar_rol' solo con un rol valido y enrutable; si no estas seguro, usa "
    "'detener_y_escalar'.\n"
)


def _contrato_salida_piloto(
    tipo: str,
    esquema: str,
    ejemplo_json: str,
    campos: str,
) -> str:
    """Arma el contrato de salida estructurada del Punto 1 para un tipo piloto."""
    return (
        f"CONTRATO DE SALIDA OBLIGATORIO (tipo '{tipo}', esquema {esquema}; campos extra "
        "PROHIBIDOS):\n"
        "Al final de tu respuesta devuelve SOLO el objeto JSON valido dentro del siguiente "
        "bloque, con cada delimitador SOLO en su propia linea (sin texto antes ni despues en la "
        "linea del delimitador y sin cercas markdown ```):\n"
        f"{DELIMITADOR_INICIO}\n"
        f"{ejemplo_json}\n"
        f"{DELIMITADOR_FIN}\n"
        "Campos permitidos (cualquier otro campo hace fallar la validacion):\n"
        f"{campos}"
    )


#: Contratos exactos del Punto 1 agregados al final de pasos piloto y sus reintentos.
CONTRATOS_SALIDA_PILOTO: dict[str, str] = {
    "codigo": _contrato_salida_piloto(
        "codigo",
        "SalidaCodigo",
        '{"resumen": "<resumen corto de lo hecho>", "archivos_tocados": ["src/core/ejemplo.py"], '
        '"pruebas_ok": true, "notas": null}',
        "- 'resumen' (string no vacio, obligatorio);\n"
        "- 'archivos_tocados' (lista de rutas relativas realmente modificadas; [] si no se toco "
        "ningun archivo);\n"
        "- 'pruebas_ok' (booleano o null, opcional);\n"
        "- 'notas' (string o null, opcional).",
    ),
    "investigacion": _contrato_salida_piloto(
        "investigacion",
        "SalidaInvestigacion",
        '{"resumen": "<resumen sustantivo de hallazgos>", "fuentes": ["src/core/ejemplo.py"], '
        '"archivos_tocados": []}',
        "- 'resumen' (string no vacio de al menos 10 caracteres, obligatorio);\n"
        "- 'fuentes' (lista no vacia de rutas existentes del repo o URLs http(s) consultadas);\n"
        "- 'archivos_tocados' (lista de rutas realmente escritas; [] si fue solo lectura).",
    ),
    "genealogia": _contrato_salida_piloto(
        "genealogia",
        "SalidaGenealogia",
        '{"resumen": "<resumen de la consulta o cambio>", "archivos_ged": [], '
        '"md5_declarados": {}}',
        "- 'resumen' (string no vacio, obligatorio);\n"
        "- 'archivos_ged' (lista de rutas .ged/.gedcom involucradas; [] si no aplica);\n"
        "- 'md5_declarados' (objeto {ruta: md5}, opcional; {} si no aplica).",
    ),
}


def contrato_salida_paso(tipo: str) -> str | None:
    """Devuelve el contrato de salida del Punto 1 para tipos piloto, o `None` si no es piloto."""
    normalizado = _tipo_normalizado(tipo)
    if normalizado is None:
        return None
    return CONTRATOS_SALIDA_PILOTO.get(normalizado)


def _tarea_con_contrato_salida(tarea: str, tipo: str) -> str:
    """Agrega el contrato de salida al final de la tarea solo para pasos de tipo piloto."""
    contrato = contrato_salida_paso(tipo)
    if not contrato:
        return tarea
    return f"{tarea}\n\n{contrato}"


# --------------------------------------------------------------------------- estado del flujo


@dataclass
class PasoEjecutado:
    """Resultado de UN paso: estado, dispatch_id, costo y veredicto del guardrail."""

    id: str
    rol: str
    tipo_tarea: str
    estado: str = "pendiente"
    intentos: int = 0
    dispatch_id: str | None = None
    costo_usd: float = 0.0
    guardrail: dict[str, Any] = field(default_factory=dict)
    motivo: str = ""
    respuesta: str = ""
    #: Encargo del paso segun el plan (lo necesita la recuperacion del planificador).
    encargo: str = ""
    #: Salida validada del Punto 1 (solo en memoria: es la fuente de contexto del siguiente paso).
    validacion: ResultadoValidacion | None = None
    #: Ruta de la evidencia del despacho (fuente de contexto cuando no hay salida validada).
    salida: str | None = None

    def a_dict(self) -> dict[str, Any]:
        """Version serializable (y redactada) del paso, apta para JSON y logs."""
        return {
            "id": self.id,
            "rol": self.rol,
            "tipo_tarea": self.tipo_tarea,
            "estado": self.estado,
            "intentos": self.intentos,
            "dispatch_id": self.dispatch_id,
            "costo_usd": round(self.costo_usd, 6),
            "guardrail": _redactar_valor(self.guardrail),
            "motivo": redactar_texto(self.motivo, max_len=MAX_RESPUESTA),
            "respuesta": redactar_texto(self.respuesta, max_len=MAX_RESPUESTA),
        }


@dataclass
class EstadoFlujo:
    """Estado del flujo en memoria (y su version JSON). No se escribe a disco todavia (punto 3)."""

    flujo_id: str
    pedido: str
    estado: str = ESTADO_ERROR
    plan: PlanEjecucion | None = None
    pasos: list[PasoEjecutado] = field(default_factory=list)
    despachos: int = 0
    costo_usd: float = 0.0
    recuperaciones: int = 0
    motivo: str = ""
    #: Vista previa de `--dry-run` (sub-tareas deterministas, sin despachar nada).
    preview: list[str] = field(default_factory=list)

    def a_dict(self) -> dict[str, Any]:
        """Version serializable (y redactada) del flujo completo."""
        return {
            "flujo_id": self.flujo_id,
            "estado": self.estado,
            "motivo": redactar_texto(self.motivo, max_len=MAX_RESPUESTA),
            "pedido": redactar_texto(self.pedido, max_len=MAX_RESPUESTA),
            "despachos": self.despachos,
            "costo_usd": round(self.costo_usd, 6),
            "recuperaciones": self.recuperaciones,
            "plan": None
            if self.plan is None
            else {"pasos": [paso.model_dump() for paso in self.plan.pasos]},
            "pasos": [paso.a_dict() for paso in self.pasos],
            "preview": [redactar_texto(item, max_len=MAX_RESPUESTA) for item in self.preview],
        }


def _redactar_valor(valor: Any) -> Any:
    """Redacta recursivamente los strings de una estructura (B9)."""
    if isinstance(valor, str):
        return redactar_texto(valor)
    if isinstance(valor, (list, tuple)):
        return [_redactar_valor(item) for item in valor]
    if isinstance(valor, Mapping):
        return {str(clave): _redactar_valor(item) for clave, item in valor.items()}
    return valor


# --------------------------------------------------------------------------- plan: extraer/validar


def _resumen_esquema(exc: ValidationError) -> str:
    """Resumen corto y legible de los errores de Pydantic (incluye los campos extra)."""
    partes: list[str] = []
    for error in exc.errors():
        ubicacion = ".".join(str(pieza) for pieza in error.get("loc", ())) or "(raiz)"
        if error.get("type") == "extra_forbidden":
            partes.append(f"campo extra no permitido: {ubicacion}")
        else:
            partes.append(f"{ubicacion}: {error.get('msg', 'invalido')}")
    return redactar_texto("; ".join(partes) or "esquema invalido", max_len=600)


def extraer_bloque_estructurado(texto: str) -> str | None:
    """Extrae el ultimo bloque delimitado en lineas propias o, si no hay, un objeto JSON puro.

    Solo reconoce `DELIMITADOR_INICIO` y `DELIMITADOR_FIN` cuando ocupan su propia linea (el
    contenido de la linea sin espacios es exactamente el delimitador). Asi, una mencion literal de
    los delimitadores dentro de prosa o dentro de un string JSON no rompe la extraccion. Si hay
    varios bloques validos en lineas propias, devuelve el ultimo. Si no hay ninguno y el texto
    completo (sin espacios ni BOM) es un objeto JSON valido, lo devuelve como JSON puro.
    """
    crudo = (texto or "").lstrip("\ufeff")
    lineas = crudo.splitlines()
    inicio_idx: int | None = None
    bloques: list[str] = []
    for idx, linea in enumerate(lineas):
        limpia = linea.strip()
        if limpia == DELIMITADOR_INICIO:
            inicio_idx = idx
        elif limpia == DELIMITADOR_FIN and inicio_idx is not None:
            bloques.append("\n".join(lineas[inicio_idx + 1 : idx]).strip())
            inicio_idx = None
    if bloques:
        return bloques[-1]
    limpio = crudo.strip()
    if limpio.startswith("{") and limpio.endswith("}"):
        try:
            datos = json.loads(limpio)
        except json.JSONDecodeError:
            return None
        if isinstance(datos, dict):
            return limpio
    return None


def extraer_plan(texto: str) -> tuple[PlanEjecucion | None, str]:
    """Extrae y valida el plan del bloque estructurado final. Devuelve `(plan, motivo)`.

    `motivo` es el feedback EXACTO del reintento (formato) y queda redactado (B9).
    """
    cuerpo = extraer_bloque_estructurado(texto)
    if cuerpo is None:
        return None, (
            f"no se encontro la salida estructurada: falta el bloque {DELIMITADOR_INICIO} ... "
            f"{DELIMITADOR_FIN} al final de la respuesta"
        )
    try:
        datos = json.loads(cuerpo)
    except json.JSONDecodeError as exc:
        return None, f"JSON invalido en la salida estructurada: {exc.msg} (linea {exc.lineno})"
    if not isinstance(datos, dict):
        return None, "la salida estructurada debe ser un objeto JSON con la clave 'pasos'"
    try:
        return PlanEjecucion.model_validate(datos), ""
    except ValidationError as exc:
        return None, _resumen_esquema(exc)


def _tipo_normalizado(tipo: str) -> str | None:
    """Normaliza el tipo de tarea del Punto 1; `None` si no pertenece al catalogo."""
    normalizado = (tipo or "").strip().lower().replace("-", "_").replace(" ", "_")
    return normalizado if normalizado in TIPOS_PILOTO + TIPOS_NO_PILOTO else None


# --------------------------------------------------------------------------- compuerta


@dataclass(frozen=True)
class VeredictoCompuerta:
    """Veredicto determinista sobre un plan: `estado=None` significa que se puede ejecutar."""

    estado: str | None = None
    motivo: str = ""
    requiere_aprobacion: bool = False


def _hay_ciclo(ids: Sequence[str], dependencias: Mapping[str, Sequence[str]]) -> bool:
    """True si el grafo de dependencias tiene un ciclo (Kahn)."""
    pendientes = {pid: set(dependencias.get(pid, ())) for pid in ids}
    while pendientes:
        sin_dependencias = [pid for pid, deps in pendientes.items() if not deps]
        if not sin_dependencias:
            return True
        for pid in sin_dependencias:
            del pendientes[pid]
        for deps in pendientes.values():
            deps.difference_update(sin_dependencias)
    return False


def _toca_genealogia_con_escritura(paso: PasoPlan, tipo: str | None) -> bool:
    """True si el paso es de genealogia y pide ESCRIBIR (eso exige aprobacion explicita)."""
    if tipo != "genealogia":
        return False
    if enrutador.intencion_escritura(paso.encargo):
        return True
    return any(
        ruta.lower().endswith((".ged", ".gedcom"))
        for ruta in fronteras_roles.rutas_mencionadas(paso.encargo)
    )


def _viola_frontera(paso: PasoPlan, mapa: Mapping[str, fronteras_roles.Frontera]) -> str | None:
    """Motivo si el paso pide escribir una ruta PROHIBIDA para su rol (matriz del SSOT)."""
    propia = mapa.get(paso.rol)
    if propia is None or not enrutador.intencion_escritura(paso.encargo):
        return None
    for ruta in fronteras_roles.rutas_mencionadas(paso.encargo):
        if fronteras_roles.prohibida(propia, ruta):
            return (
                f"el paso '{paso.id}' ({paso.rol}) pide escribir '{ruta}', que su frontera "
                "declara prohibida"
            )
    return None


def compuerta(
    plan: PlanEjecucion,
    *,
    registro: dict | None = None,
    gastado_usd: float = 0.0,
    tope_usd_total: float = TOPE_USD_FLUJO,
    aprobar: bool = False,
) -> VeredictoCompuerta:
    """Valida el plan de forma determinista ANTES de gastar un solo despacho de paso.

    Comprueba, en este orden: pasos dentro del tope, ids unicos, roles existentes y enrutables,
    tipos del catalogo del Punto 1, referencias existentes, DAG sin ciclos, frontera de escritura
    y presupuesto disponible. Despues decide si el plan necesita aprobacion explicita: cualquier
    paso `requiere_nivel_2`, genealogia con escritura, o un plan de mas de
    `PASOS_SIN_APROBACION` pasos.
    """
    reg = enrutador.cargar_registro() if registro is None else registro
    enrutables = enrutador.roles_enrutables(reg)
    mapa = fronteras_roles.fronteras(reg)

    pasos = list(plan.pasos)
    if not pasos:
        return VeredictoCompuerta(ESTADO_PLAN_INVALIDO, "el plan no tiene pasos")
    if len(pasos) > MAX_PASOS:
        return VeredictoCompuerta(
            ESTADO_PLAN_INVALIDO, f"el plan tiene {len(pasos)} pasos (maximo {MAX_PASOS})"
        )
    if gastado_usd >= tope_usd_total:
        return VeredictoCompuerta(
            ESTADO_TOPE_USD,
            f"el flujo ya gasto US$ {gastado_usd:.4f} (tope US$ {tope_usd_total:.2f})",
        )

    ids = [paso.id for paso in pasos]
    if len(set(ids)) != len(ids):
        return VeredictoCompuerta(ESTADO_PLAN_INVALIDO, "hay ids de paso repetidos")

    for paso in pasos:
        if paso.rol not in enrutables:
            registrado = paso.rol in (reg.get("roles") or {})
            detalle = "no es enrutable" if registrado else "no existe en el SSOT"
            return VeredictoCompuerta(
                ESTADO_PLAN_INVALIDO, f"el paso '{paso.id}' usa el rol '{paso.rol}': {detalle}"
            )
        tipo = _tipo_normalizado(paso.tipo_tarea)
        if tipo is None:
            return VeredictoCompuerta(
                ESTADO_PLAN_INVALIDO,
                f"el paso '{paso.id}' usa el tipo de tarea '{paso.tipo_tarea}', que no esta en el "
                f"catalogo ({', '.join(TIPOS_PILOTO + TIPOS_NO_PILOTO)})",
            )
        for referencia in list(paso.depende_de) + list(paso.contexto_de):
            if referencia == paso.id:
                return VeredictoCompuerta(
                    ESTADO_PLAN_INVALIDO, f"el paso '{paso.id}' se referencia a si mismo"
                )
            if referencia not in ids:
                return VeredictoCompuerta(
                    ESTADO_PLAN_INVALIDO,
                    f"el paso '{paso.id}' referencia el paso inexistente '{referencia}'",
                )
        violacion = _viola_frontera(paso, mapa)
        if violacion:
            return VeredictoCompuerta(ESTADO_PLAN_INVALIDO, violacion)

    dependencias = {paso.id: paso.depende_de for paso in pasos}
    if _hay_ciclo(ids, dependencias):
        return VeredictoCompuerta(ESTADO_PLAN_INVALIDO, "el grafo de dependencias tiene un ciclo")

    aprobaciones: list[str] = []
    for paso in pasos:
        tipo = _tipo_normalizado(paso.tipo_tarea)
        if paso.requiere_nivel_2:
            aprobaciones.append(f"'{paso.id}' requiere Nivel 2")
        elif _toca_genealogia_con_escritura(paso, tipo):
            aprobaciones.append(f"'{paso.id}' escribe genealogia")
    if len(pasos) > PASOS_SIN_APROBACION:
        aprobaciones.append(f"el plan tiene {len(pasos)} pasos (mas de {PASOS_SIN_APROBACION})")
    if aprobaciones and not aprobar:
        return VeredictoCompuerta(
            ESTADO_REQUIERE_APROBACION,
            "requiere aprobacion explicita de Jeremy (--aprobar): " + "; ".join(aprobaciones),
            requiere_aprobacion=True,
        )
    motivo = "aprobado explicitamente: " + "; ".join(aprobaciones) if aprobaciones else ""
    return VeredictoCompuerta(None, motivo)


# ------------------------------------------------------------------- despacho y espera reales


def _despachar_real(rol: str, tarea: str, **kwargs: Any) -> Mapping[str, Any]:
    """Despachador real (import perezoso: `--dry-run` y las pruebas no cargan el runner)."""
    from src.core.runner import lanzar_agente_rol

    return lanzar_agente_rol(rol, tarea, **kwargs)


def _esperar_real(
    salida: Any,
    *,
    clave: Any = None,
    max_espera: float = MAX_ESPERA_PASO_S,
    intervalo: float = INTERVALO_MONITOR_S,
    continuar_cascada: bool = False,
) -> Mapping[str, Any]:
    """Espera real: el monitor compacto del ecosistema (una linea JSON, espera acotada)."""
    from src.core.monitor import monitorizar_compacto

    return monitorizar_compacto(
        salida,
        max_espera=max_espera,
        intervalo=intervalo,
        clave=clave,
        continuar_cascada=continuar_cascada,
    )


def _id_de(resultado: Mapping[str, Any]) -> str | None:
    """`dispatch_id` del despacho: la clave del ledger o el id del nombre de la evidencia."""
    for clave in ("dispatch_id", "clave", "id"):
        valor = resultado.get(clave)
        if isinstance(valor, str) and valor.strip():
            return valor.strip()
    salida = resultado.get("salida")
    if isinstance(salida, str):
        coincidencia = re.search(r"deleg_([0-9a-fA-F]{4,64})\.", salida)
        if coincidencia:
            return coincidencia.group(1)
    return None


def _resolver_ruta_salida(salida: Any) -> Path | None:
    """Ruta de la evidencia si existe en disco (acepta relativa a la raiz del repo)."""
    if not isinstance(salida, (str, Path)):
        return None
    texto = str(salida).strip()
    if not texto:
        return None
    ruta = Path(texto)
    if ruta.is_file():
        return ruta
    if not ruta.is_absolute():
        relativa = _RAIZ / ruta
        if relativa.is_file():
            return relativa
    return None


def _texto_completo(salida: Any, monitor: Mapping[str, Any], *, completado: bool) -> str:
    """Texto final COMPLETO del hijo via `monitor.texto_final` (sin el recorte de 1200).

    Solo lee la evidencia completa en disco cuando `completado` es True (nunca expone el texto de
    un despacho `procedencia_rechazada` o cortado). Respalda en `monitor.get("respuesta")` si no
    existe el archivo o no trae texto (p. ej. dobles en pruebas).
    """
    if completado:
        ruta = _resolver_ruta_salida(salida)
        if ruta is not None:
            from src.core.monitor import texto_final

            completo = texto_final(ruta)
            if completo:
                return completo
    return str(monitor.get("respuesta") or "")


def _continuar_cascada_en_flujo(
    salida_str: str | None,
    monitor: Mapping[str, Any],
    *,
    despachar: Despachador,
    modo_planificador: bool,
) -> dict[str, Any] | None:
    """Devuelve el nuevo despacho si la cascada detached continuo tras un fallo reintentable."""
    cascada_mon = monitor.get("cascada_continuada") or monitor.get("nuevo_despacho")
    if isinstance(cascada_mon, Mapping) and (
        cascada_mon.get("salida") or cascada_mon.get("completado")
    ):
        return dict(cascada_mon)
    ruta_s = _resolver_ruta_salida(salida_str)
    if ruta_s is None:
        return None
    from src.core.bolsas_motores import (
        cargar_contexto_cascada,
        continuar_cascada_detached,
    )

    if cargar_contexto_cascada(ruta_s) is None:
        return None
    lanzar_cont = None if despachar is _despachar_real else despachar
    cierre_arg = monitor.get("cierre") if isinstance(monitor.get("cierre"), dict) else None
    previo = os.environ.get(ENV_MODO_PLANIFICADOR)
    if modo_planificador:
        os.environ[ENV_MODO_PLANIFICADOR] = "1"
    try:
        cont = continuar_cascada_detached(
            ruta_s,
            cierre=cierre_arg,
            lanzar_fn=lanzar_cont,
        )
    except Exception:  # noqa: BLE001 - un error al continuar no debe tumbar el flujo
        return None
    finally:
        if modo_planificador:
            if previo is None:
                os.environ.pop(ENV_MODO_PLANIFICADOR, None)
            else:
                os.environ[ENV_MODO_PLANIFICADOR] = previo
    if cont.get("continuado") and isinstance(cont.get("nuevo_despacho"), Mapping):
        return dict(cont["nuevo_despacho"])
    return None


def _despachar_y_esperar(
    rol: str,
    tarea: str,
    *,
    despachar: Despachador,
    esperar: Esperador,
    flujo_id: str,
    tope_usd: float,
    max_espera: float,
    intervalo: float,
    modo_planificador: bool = False,
    max_despachos_restantes: int = MAX_DESPACHOS,
) -> dict[str, Any]:
    """Un despacho + su espera acotada (siguiendo continuaciones de cascada dentro del tope).

    `modo_planificador=True` publica `ECOSISTEMA_MODO_PLANIFICADOR=1` en el entorno SOLO mientras
    se crea el proceso (el hijo lo hereda en el `Popen`) y lo restaura al volver: el hook de agy
    deniega entonces toda escritura y todo comando. El valor previo (si existia) se respeta.
    """
    previo = os.environ.get(ENV_MODO_PLANIFICADOR)
    if modo_planificador:
        os.environ[ENV_MODO_PLANIFICADOR] = "1"
    try:
        resultado = despachar(
            rol,
            tarea,
            detach=True,
            espera=0,
            tope_usd=tope_usd,
            flujo=flujo_id,
            tope_flujo_usd=TOPE_USD_FLUJO,
        )
    except Exception as exc:  # noqa: BLE001 - un despacho roto no debe tumbar el flujo
        return {
            "ok": False,
            "texto": "",
            "dispatch_id": None,
            "estado": ESTADO_ERROR,
            "costo_usd": 0.0,
            "motivo": f"despacho_fallo:{type(exc).__name__}",
            "salida": None,
            "despachos_usados": 1,
        }
    finally:
        if modo_planificador:
            if previo is None:
                os.environ.pop(ENV_MODO_PLANIFICADOR, None)
            else:
                os.environ[ENV_MODO_PLANIFICADOR] = previo

    datos = resultado if isinstance(resultado, Mapping) else {}
    dispatch_id = _id_de(datos)
    if datos.get("bloqueado_por_presupuesto"):
        return {
            "ok": False,
            "texto": "",
            "dispatch_id": dispatch_id,
            "estado": ESTADO_TOPE_USD,
            "costo_usd": 0.0,
            "motivo": f"tope del flujo alcanzado: {datos.get('motivo') or 'sin detalle'}",
            "salida": None,
            "despachos_usados": 1,
        }
    if datos.get("omitido"):
        return {
            "ok": False,
            "texto": "",
            "dispatch_id": dispatch_id,
            "estado": "omitido",
            "costo_usd": 0.0,
            "motivo": "despacho omitido por idempotencia del ledger",
            "salida": None,
            "despachos_usados": 1,
        }

    despachos_usados = 1
    costo_acumulado = 0.0
    limite_despachos = max(1, int(max_despachos_restantes))
    salida_actual = datos.get("salida")
    clave_actual = datos.get("clave")
    salidas_vistas: set[str] = set()

    while True:
        if salida_actual is not None:
            salidas_vistas.add(str(salida_actual))
        try:
            if esperar is _esperar_real:
                monitor = _esperar_real(
                    salida_actual,
                    clave=clave_actual,
                    max_espera=max_espera,
                    intervalo=intervalo,
                    continuar_cascada=False,
                )
            else:
                monitor = esperar(
                    salida_actual,
                    clave=clave_actual,
                    max_espera=max_espera,
                    intervalo=intervalo,
                )
        except Exception as exc:  # noqa: BLE001 - la espera es ajena: su fallo no tumba el flujo
            return {
                "ok": False,
                "texto": "",
                "dispatch_id": dispatch_id,
                "estado": ESTADO_ERROR,
                "costo_usd": costo_acumulado + float(datos.get("costo_usd") or 0.0),
                "motivo": f"espera_fallo:{type(exc).__name__}",
                "salida": salida_actual if isinstance(salida_actual, str) else None,
                "despachos_usados": despachos_usados,
            }
        monitor = monitor if isinstance(monitor, Mapping) else {}
        estado = str(monitor.get("estado") or "")
        rechazada = estado in ("procedencia_rechazada", "detenido_por_barrera")
        completado = bool(monitor.get("completado")) and not rechazada
        costo = monitor.get("costo_usd")
        costo_acumulado += float(costo if costo is not None else (datos.get("costo_usd") or 0.0))
        salida_efectiva = (
            salida_actual
            if isinstance(salida_actual, (str, Path)) and str(salida_actual).strip()
            else monitor.get("salida")
        )
        salida_str = (
            str(salida_efectiva).strip()
            if isinstance(salida_efectiva, (str, Path)) and str(salida_efectiva).strip()
            else None
        )
        if completado:
            return {
                "ok": True,
                "texto": _texto_completo(salida_str, monitor, completado=True),
                "dispatch_id": dispatch_id,
                "estado": estado or "completado",
                "costo_usd": costo_acumulado,
                "motivo": "",
                "salida": salida_str,
                "despachos_usados": despachos_usados,
            }

        nuevo = None
        if not rechazada and estado not in ("en_curso", "sin_salida"):
            cascada_mon = monitor.get("cascada_continuada") or monitor.get("nuevo_despacho")
            if isinstance(cascada_mon, Mapping) and (
                cascada_mon.get("salida") or cascada_mon.get("completado")
            ):
                if despachos_usados >= limite_despachos:
                    return {
                        "ok": False,
                        "texto": "",
                        "dispatch_id": _id_de(cascada_mon) or dispatch_id,
                        "estado": ESTADO_TOPE_DESPACHOS,
                        "costo_usd": costo_acumulado,
                        "motivo": f"tope de {MAX_DESPACHOS} despachos por flujo alcanzado al continuar cascada",
                        "salida": salida_str,
                        "despachos_usados": despachos_usados,
                    }
                nuevo = dict(cascada_mon)
            elif despachos_usados < limite_despachos:
                nuevo = _continuar_cascada_en_flujo(
                    salida_str,
                    monitor,
                    despachar=despachar,
                    modo_planificador=modo_planificador,
                )

        if nuevo is None:
            return {
                "ok": False,
                "texto": _texto_completo(salida_str, monitor, completado=False),
                "dispatch_id": dispatch_id,
                "estado": estado or "sin_cierre_en_espera",
                "costo_usd": costo_acumulado,
                "motivo": estado or "sin cierre dentro de la espera",
                "salida": salida_str,
                "despachos_usados": despachos_usados,
            }

        nueva_salida = nuevo.get("salida")
        if nueva_salida is not None and str(nueva_salida) in salidas_vistas:
            return {
                "ok": False,
                "texto": "",
                "dispatch_id": dispatch_id,
                "estado": estado or "fallido",
                "costo_usd": costo_acumulado,
                "motivo": estado or "cascada_repetida",
                "salida": salida_str,
                "despachos_usados": despachos_usados,
            }

        despachos_usados += 1
        datos = nuevo
        salida_actual = nueva_salida
        clave_actual = nuevo.get("clave")
        dispatch_id = _id_de(nuevo) or dispatch_id

        if nuevo.get("completado") and str(nuevo.get("estado") or "") not in (
            "procedencia_rechazada",
            "detenido_por_barrera",
        ):
            costo_acumulado += float(nuevo.get("costo_usd") or 0.0)
            salida_fin = str(salida_actual).strip() if salida_actual else None
            return {
                "ok": True,
                "texto": _texto_completo(
                    salida_fin,
                    {"respuesta": nuevo.get("respuesta") or nuevo.get("stdout") or ""},
                    completado=True,
                ),
                "dispatch_id": dispatch_id,
                "estado": str(nuevo.get("estado") or "completado"),
                "costo_usd": costo_acumulado,
                "motivo": "",
                "salida": salida_fin,
                "despachos_usados": despachos_usados,
            }
        if not salida_actual:
            return {
                "ok": False,
                "texto": "",
                "dispatch_id": dispatch_id,
                "estado": str(nuevo.get("estado") or "fallido"),
                "costo_usd": costo_acumulado,
                "motivo": str(nuevo.get("motivo") or nuevo.get("estado") or "fallido"),
                "salida": None,
                "despachos_usados": despachos_usados,
            }


# ------------------------------------------------------------------------ estado de git

#: Rutas de contabilidad que el propio despachador actualiza automaticamente al cerrar un despacho
#: (`archivo_despachos.registrar_cierre`). Son las unicas excluidas de la verificacion posterior
#: del planificador (`logs/` NO se ignora).
RUTAS_CONTABILIDAD_IGNORADAS: tuple[str, ...] = (
    "docs/archivo_despachos.md",
    "shared/ESTADO_PROYECTO.md",
)

_RUTAS_CONTABILIDAD_LOWER: frozenset[str] = frozenset(
    ruta.lower() for ruta in RUTAS_CONTABILIDAD_IGNORADAS
)

_RE_SUFIJO_HUELLA = re.compile(
    r" \[(?:sha256:[0-9a-f]{16}|meta:\d+:\d+|symlink:[0-9a-f]{16}|ausente|dir)\]$"
)

_RE_RUTA_GED = re.compile(
    r"(?:[A-Za-z]:[/\\])?[A-Za-z0-9_.\-]+(?:[/\\][A-Za-z0-9_.\-]+)*\.(?:ged|gedcom)\b",
    re.IGNORECASE,
)


def _normalizar_ruta_git(ruta: str) -> str:
    """Normaliza una ruta devuelta por `git status --porcelain` a formato POSIX relativo."""
    texto = ruta.strip().strip('"').replace("\\", "/")
    while texto.startswith("./"):
        texto = texto[2:]
    return texto


def _parsear_linea_git(linea: str) -> tuple[str, str, str] | None:
    """Extrae `(codigo, ruta_raw, linea_limpia)` de una linea de `git status --porcelain`."""
    limpia = linea.rstrip("\r\n")
    if not limpia.strip():
        return None
    sin_huella = _RE_SUFIJO_HUELLA.sub("", limpia)
    if len(sin_huella) >= 4 and sin_huella[2] == " ":
        return sin_huella[:2], sin_huella[3:].strip(), limpia
    if len(sin_huella) >= 3 and sin_huella[1] == " " and sin_huella[0] in "MADRCU?!":
        return sin_huella[0] + " ", sin_huella[2:].strip(), limpia
    return "", sin_huella.strip(), limpia


def _es_ruta_contabilidad_ignorada(codigo: str, ruta_raw: str) -> bool:
    """True solo para modificaciones/altas en las dos rutas de contabilidad del despachador.

    Borrados (`D`) y renombres/copias (` -> `) nunca son contabilidad automatica y se conservan.
    """
    if " -> " in ruta_raw or "D" in codigo:
        return False
    return _normalizar_ruta_git(ruta_raw).lower() in _RUTAS_CONTABILIDAD_LOWER


def _rutas_de_linea_git(ruta_raw: str) -> list[str]:
    """Rutas relativas POSIX afectadas por una entrada de `git status --porcelain`."""
    if " -> " in ruta_raw:
        origen, destino = ruta_raw.split(" -> ", 1)
        rutas = [_normalizar_ruta_git(origen), _normalizar_ruta_git(destino)]
        return [ruta for ruta in dict.fromkeys(rutas) if ruta]
    ruta = _normalizar_ruta_git(ruta_raw)
    return [ruta] if ruta else []


def _ruta_en_disco(ruta_raw: str) -> str:
    """Ruta relativa real en disco (en renombres `a -> b`, usa el destino `b`)."""
    destino = ruta_raw.split(" -> ", 1)[1] if " -> " in ruta_raw else ruta_raw
    return _normalizar_ruta_git(destino)


def _es_archivo_env_protegido(ruta_rel: str) -> bool:
    """True para `.env` o `.env.*` (salvo `.env.example`): nunca abrir su contenido."""
    nombre = Path(ruta_rel).name.lower()
    return nombre == ".env" or (nombre.startswith(".env.") and nombre != ".env.example")


def _huella_archivo(ruta_rel: str, *, raiz: Path = _RAIZ) -> str | None:
    """Huella SHA-256 corta del archivo en disco (`ausente`/`dir` si no es archivo; `None` si falla).

    Fail-closed: si el archivo existe pero no puede leerse, devuelve `None`. Nunca abre `.env` ni
    `.env.*` (salvo `.env.example`); en ese caso usa metadatos (`size:mtime_ns`).
    """
    objetivo = raiz / ruta_rel
    try:
        if objetivo.is_symlink():
            destino = os.readlink(objetivo)
            resumen = hashlib.sha256(destino.encode("utf-8", "replace")).hexdigest()[:16]
            return f"symlink:{resumen}"
        if not objetivo.exists():
            return "ausente"
        if objetivo.is_dir():
            return "dir"
        if _es_archivo_env_protegido(ruta_rel):
            st = objetivo.stat()
            return f"meta:{st.st_size}:{st.st_mtime_ns}"
        digest = hashlib.sha256()
        with objetivo.open("rb") as fh:
            for bloque in iter(lambda: fh.read(65536), b""):
                digest.update(bloque)
        return f"sha256:{digest.hexdigest()[:16]}"
    except OSError:
        return None


def _normalizar_estado_git(salida: str) -> str:
    """Normaliza `git status --porcelain` y excluye solo las dos rutas de contabilidad.

    No ignora `logs/`. Es idempotente sobre lineas que ya llevan sufijo de huella.
    """
    lineas: list[str] = []
    for linea in (salida or "").replace("\r\n", "\n").split("\n"):
        parseada = _parsear_linea_git(linea)
        if parseada is None:
            continue
        codigo, ruta_raw, limpia = parseada
        if _es_ruta_contabilidad_ignorada(codigo, ruta_raw):
            continue
        lineas.append(limpia)
    return "\n".join(sorted(lineas))


def _foto_estado_git(salida: str, *, raiz: Path = _RAIZ) -> str | None:
    """Foto normalizada de `git status --porcelain` con huella de contenido de archivos sucios.

    Permite detectar cuando un archivo que YA estaba modificado antes del planificador vuelve a
    cambiar su contenido, excluyendo `RUTAS_CONTABILIDAD_IGNORADAS`. Devuelve `None` (fail-closed)
    si algun archivo no excluido no se puede leer para calcular su huella.
    """
    normalizada = _normalizar_estado_git(salida)
    if not normalizada:
        return ""
    con_huella: list[str] = []
    for linea in normalizada.split("\n"):
        if _RE_SUFIJO_HUELLA.search(linea):
            con_huella.append(linea)
            continue
        parseada = _parsear_linea_git(linea)
        if parseada is None:
            continue
        _codigo, ruta_raw, limpia = parseada
        huella = _huella_archivo(_ruta_en_disco(ruta_raw), raiz=raiz)
        if huella is None:
            return None
        con_huella.append(f"{limpia} [{huella}]")
    return "\n".join(sorted(con_huella))


def _estado_git(raiz: Path = _RAIZ) -> str | None:
    """Estado del arbol (`git status --porcelain -uall` + huella de archivos sucios) o `None`.

    `None` es FAIL-CLOSED: sin esta foto no se puede demostrar que el planificador no escribio.
    """
    git = git_bin.ruta_git()
    if not git:
        return None
    try:
        proceso = subprocess.run(
            [git, "-c", "core.quotepath=false", "status", "--porcelain", "-uall"],
            cwd=str(raiz),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proceso.returncode != 0:
        return None
    return _foto_estado_git(proceso.stdout, raiz=raiz)


def _diferencia_estado(antes: str, despues: str) -> str:
    """Lineas que cambiaron entre las dos fotos de git (para el motivo del rechazo)."""
    previas = set(antes.splitlines())
    nuevas = set(despues.splitlines())
    cambios = sorted(nuevas - previas) or sorted(previas - nuevas)
    return ", ".join(cambios[:5]) or "cambio el arbol de trabajo"


def _archivos_cambiados_entre_fotos(antes: str, despues: str) -> list[str]:
    """Rutas que cambiaron DURANTE el paso entre dos fotos de git.

    Detecta nuevos archivos sucios, archivos previamente sucios cuya huella o estado git cambio,
    y archivos que dejaron de estar sucios. Excluye `RUTAS_CONTABILIDAD_IGNORADAS` (excepto
    borrados/renombres) igual que la verificacion del planificador.
    """
    antes_norm = _normalizar_estado_git(antes)
    despues_norm = _normalizar_estado_git(despues)
    lineas_antes = set(antes_norm.splitlines()) if antes_norm else set()
    lineas_despues = set(despues_norm.splitlines()) if despues_norm else set()
    rutas: set[str] = set()
    for linea in lineas_antes ^ lineas_despues:
        parseada = _parsear_linea_git(linea)
        if parseada is None:
            continue
        _codigo, ruta_raw, _limpia = parseada
        rutas.update(_rutas_de_linea_git(ruta_raw))
    return sorted(rutas)


def _requiere_sin_cambios_genealogia(paso: PasoPlan, rol_efectivo: str) -> bool:
    """True si el paso de genealogia exige no modificar ningun `.ged`."""
    if rol_efectivo == "consulta-genealogia":
        return True
    if paso.requiere_nivel_2:
        return False
    return not enrutador.intencion_escritura(paso.encargo)


def _rutas_ged_previas(paso: PasoPlan, *, raiz: Path) -> list[str]:
    """Rutas `.ged`/`.gedcom` existentes conocidas antes del paso (encargo + SSOT si aplica)."""
    candidatas: list[str] = [
        ruta
        for ruta in fronteras_roles.rutas_mencionadas(paso.encargo)
        if ruta.lower().endswith((".ged", ".gedcom"))
    ]
    candidatas.extend(coincidencia.group(0) for coincidencia in _RE_RUTA_GED.finditer(paso.encargo))
    rutas: list[str] = []
    vistas: set[str] = set()
    for ruta in candidatas:
        clave = fronteras_roles.normalizar_ruta(ruta)
        if not clave or clave in vistas:
            continue
        objetivo = Path(ruta) if Path(ruta).is_absolute() else raiz / ruta
        if objetivo.is_file():
            vistas.add(clave)
            rutas.append(ruta)
    if raiz.resolve() == _RAIZ.resolve():
        try:
            from src.systems.genealogia.config import NOMBRE_GEDCOM, root_actual

            root_ged = root_actual()
        except (ImportError, OSError, RuntimeError):
            root_ged = None
        if root_ged is not None:
            ged_ssot = root_ged / NOMBRE_GEDCOM
            if ged_ssot.is_file():
                clave_ssot = fronteras_roles.normalizar_ruta(str(ged_ssot))
                if clave_ssot not in vistas:
                    vistas.add(clave_ssot)
                    rutas.append(str(ged_ssot))
    return rutas


def _tomar_md5_antes_genealogia(paso: PasoPlan, *, raiz: Path) -> dict[str, str] | None:
    """Calcula `{ruta: md5}` antes del paso para los `.ged` conocidos (`None` si no hay o falla)."""
    rutas = _rutas_ged_previas(paso, raiz=raiz)
    if not rutas:
        return None
    huellas = md5_archivos(rutas, raiz=raiz)
    if any(not valor for valor in huellas.values()):
        return None
    return huellas


def _preparar_md5_antes_paso(
    paso: PasoPlan,
    tipo: str,
    *,
    validador: Validador | None,
    contexto_guardrail: Callable[[str], Contexto] | None,
) -> Mapping[str, str] | None:
    """Toma `md5_antes` antes de un paso de genealogia si aplica (solo hashes, nunca contenido)."""
    if tipo != "genealogia" or validador is not None:
        return None
    ctx_base = contexto_guardrail(paso.rol) if contexto_guardrail is not None else None
    if ctx_base is not None:
        if ctx_base.md5_antes is not None:
            return ctx_base.md5_antes
        if not ctx_base.requiere_sin_cambios:
            return None
        return _tomar_md5_antes_genealogia(paso, raiz=ctx_base.raiz)
    if not _requiere_sin_cambios_genealogia(paso, paso.rol):
        return None
    return _tomar_md5_antes_genealogia(paso, raiz=_RAIZ)


# --------------------------------------------------------------- planificador y recuperacion


@dataclass(frozen=True)
class _ResultadoPlan:
    """Lo que devuelve pedir el plan: el plan, el motivo del fallo y el estado a reportar."""

    plan: PlanEjecucion | None
    motivo: str = ""
    estado: str | None = None


def _encargo_planificador(pedido: str) -> str:
    """Encargo del planificador: contrato del plan + el pedido, sin nada mas."""
    return f"{CONTRATO_PLAN}\nPEDIDO DE JEREMY (no lo ejecutes, solo planificalo):\n{pedido}\n"


def _pedir_plan(
    flujo: EstadoFlujo,
    pedido: str,
    *,
    despachar: Despachador,
    esperar: Esperador,
    tope_usd: float,
    max_espera: float,
    intervalo: float,
) -> _ResultadoPlan:
    """Pide el plan al planificador (maximo 2 intentos: reintento SOLO si falla el formato)."""
    encargo = _encargo_planificador(pedido)
    motivo = ""
    for intento in range(1, MAX_INTENTOS_PLAN + 1):
        if flujo.despachos >= MAX_DESPACHOS:
            return _ResultadoPlan(
                None,
                f"tope_despachos: no queda cupo para el planificador ({MAX_DESPACHOS})",
                ESTADO_TOPE_DESPACHOS,
            )
        if flujo.costo_usd >= tope_usd:
            return _ResultadoPlan(
                None, f"tope_usd: el flujo ya gasto US$ {flujo.costo_usd:.4f}", ESTADO_TOPE_USD
            )
        resultado = _despachar_y_esperar(
            ROL_PLANIFICADOR,
            encargo,
            despachar=despachar,
            esperar=esperar,
            flujo_id=flujo.flujo_id,
            tope_usd=tope_usd,
            max_espera=max_espera,
            intervalo=intervalo,
            modo_planificador=True,
            max_despachos_restantes=max(1, MAX_DESPACHOS - flujo.despachos),
        )
        flujo.despachos += int(resultado.get("despachos_usados") or 1)
        flujo.costo_usd += resultado["costo_usd"]
        if not resultado["ok"]:
            estado_err = (
                ESTADO_TOPE_DESPACHOS
                if resultado.get("estado") == ESTADO_TOPE_DESPACHOS
                else ESTADO_ERROR
            )
            return _ResultadoPlan(
                None, f"el planificador no termino: {resultado['motivo']}", estado_err
            )
        plan, motivo = extraer_plan(resultado["texto"])
        if plan is not None:
            return _ResultadoPlan(plan)
        if intento < MAX_INTENTOS_PLAN:
            encargo = (
                _encargo_planificador(pedido)
                + "\n[CORRECCION DE FORMATO] La salida anterior no cumplio el contrato:\n"
                + motivo
                + "\nDevuelve SOLO el bloque con el JSON corregido.\n"
            )
    return _ResultadoPlan(None, motivo, ESTADO_PLAN_INVALIDO)


def _pedir_recuperacion(
    flujo: EstadoFlujo,
    paso: PasoEjecutado,
    motivo_fallo: str,
    *,
    despachar: Despachador,
    esperar: Esperador,
    tope_usd: float,
    max_espera: float,
    intervalo: float,
) -> tuple[DecisionRecuperacion | None, str]:
    """UNICA intervencion de recuperacion del planificador (enum cerrado).

    Devuelve `(decision, motivo)`. Cualquier salida fuera del contrato (o un despacho fallido) se
    interpreta como `detener_y_escalar` (fail-closed): nunca se inventa una accion.
    """
    encargo = (
        CONTRATO_RECUPERACION
        + f"\nPASO QUE FALLO: {paso.id} (rol {paso.rol}, tipo {paso.tipo_tarea})\n"
        + f"ENCARGO: {paso.encargo}\n"
        + f"MOTIVO DEL FALLO:\n{motivo_fallo}\n"
        + "Recuerda: no escribas archivos, no ejecutes comandos y no despaches.\n"
    )
    resultado = _despachar_y_esperar(
        ROL_PLANIFICADOR,
        encargo,
        despachar=despachar,
        esperar=esperar,
        flujo_id=flujo.flujo_id,
        tope_usd=tope_usd,
        max_espera=max_espera,
        intervalo=intervalo,
        modo_planificador=True,
        max_despachos_restantes=max(1, MAX_DESPACHOS - flujo.despachos),
    )
    flujo.despachos += int(resultado.get("despachos_usados") or 1)
    flujo.costo_usd += resultado["costo_usd"]
    if not resultado["ok"]:
        return None, f"la recuperacion del planificador no termino: {resultado['motivo']}"
    cuerpo = extraer_bloque_estructurado(resultado["texto"])
    if cuerpo is None:
        return None, "la recuperacion no trajo el bloque estructurado"
    try:
        datos = json.loads(cuerpo)
        decision = DecisionRecuperacion.model_validate(datos)
    except (json.JSONDecodeError, ValidationError) as exc:
        return None, f"la recuperacion no cumplio el contrato ({type(exc).__name__})"
    if decision.decision not in DECISIONES_RECUPERACION:
        return None, f"decision de recuperacion fuera del enum: '{decision.decision}'"
    return decision, ""


# --------------------------------------------------------------- contexto, guardrails, topes


_RE_TAG_SALIDA = re.compile(r"^deleg_([0-9a-fA-F]{4,64})\.out\.json$")
_RE_HEX_ID = re.compile(r"^[0-9a-fA-F]{4,64}$")


def _base_logs(dir_logs: Path | None) -> Path:
    """Directorio efectivo de logs donde viven `deleg_<tag>.*` y `salidas/<tag>.json`."""
    if dir_logs is not None:
        return Path(dir_logs)
    env_dir = (os.environ.get("ECOSISTEMA_DELEGATION_LOGS_DIR") or "").strip()
    return Path(env_dir) if env_dir else (_RAIZ / "logs")


def _tag_de_salida(salida: str | Path | None) -> str | None:
    """Tag hexadecimal de `deleg_<tag>.out.json`, o `None` si no sigue esa convencion."""
    if not salida:
        return None
    coincidencia = _RE_TAG_SALIDA.fullmatch(Path(str(salida)).name)
    return coincidencia.group(1).lower() if coincidencia else None


def _existe_en_logs(tag: str, base_logs: Path) -> bool:
    """True si `tag` tiene evidencia, cierre o salida validada dentro de `base_logs`."""
    return (
        (base_logs / "salidas" / f"{tag}.json").is_file()
        or (base_logs / f"deleg_{tag}.cierre.json").is_file()
        or (base_logs / f"deleg_{tag}.out.json").is_file()
    )


def _referencia_contexto(previo: PasoEjecutado, base_logs: Path) -> Any | None:
    """Elige la fuente de contexto adecuada para `contexto_despachos.construir_contexto`.

    Orden (fail-closed):
    1. `ResultadoValidacion` ya verificado en memoria (Punto 1).
    2. Tag hexadecimal (`dispatch_id` de `deleg_<tag>.out.json`) para que `construir_contexto`
       lea `salidas/<tag>.json`, `.cierre.json` (`estado` y `agent_id`) y `.meta.json`.
    3. Ruta `previo.salida` si no sigue la convencion `deleg_<hex>.out.json` o vive en otra
       subcarpeta permitida.
    4. `previo.dispatch_id` hexadecimal (o su prefijo de 12 chars si las evidencias usan el tag).
    """
    if previo.validacion is not None:
        return previo.validacion
    if previo.salida:
        tag = _tag_de_salida(previo.salida)
        if tag is not None:
            ruta_salida = Path(previo.salida)
            misma_carpeta = False
            try:
                padre = (
                    ruta_salida.parent
                    if ruta_salida.is_absolute()
                    else (_RAIZ / ruta_salida.parent)
                )
                misma_carpeta = padre.resolve() == base_logs.resolve()
            except OSError:
                misma_carpeta = False
            if misma_carpeta or _existe_en_logs(tag, base_logs) or not ruta_salida.is_file():
                return tag
        return previo.salida
    did = (previo.dispatch_id or "").strip().lower()
    if did and _RE_HEX_ID.fullmatch(did):
        if (
            len(did) > 12
            and not _existe_en_logs(did, base_logs)
            and _existe_en_logs(did[:12], base_logs)
        ):
            return did[:12]
        return did
    return None


def _fuentes_de_contexto(
    paso: PasoPlan,
    ejecutados: Mapping[str, PasoEjecutado],
    orden: Sequence[str],
    *,
    base_logs: Path | None = None,
) -> list[Any]:
    """Fuentes de contexto del paso: las de `contexto_de` o, si no las declara, el paso anterior."""
    ids = list(paso.contexto_de)
    if not ids:
        anteriores = [pid for pid in orden if pid in ejecutados and pid != paso.id]
        ids = anteriores[-1:] if anteriores else []
    directorio = _base_logs(base_logs)
    fuentes: list[Any] = []
    for pid in ids:
        previo = ejecutados.get(pid)
        if previo is None:
            continue
        ref = _referencia_contexto(previo, directorio)
        if ref is not None:
            fuentes.append(ref)
    return fuentes[:MAX_FUENTES_CONTEXTO]


def _tarea_con_contexto(
    paso: PasoPlan,
    ejecutados: Mapping[str, PasoEjecutado],
    orden: Sequence[str],
    constructor: ConstructorContexto,
    dir_logs: Path | None,
    ejecutado: PasoEjecutado,
) -> str:
    """Antepone el contexto delimitado de los pasos indicados al encargo del paso."""
    base_logs = _base_logs(dir_logs)
    fuentes = _fuentes_de_contexto(paso, ejecutados, orden, base_logs=base_logs)
    if not fuentes:
        return paso.encargo
    dir_efectivo = (
        dir_logs
        if dir_logs is not None
        else (base_logs if (os.environ.get("ECOSISTEMA_DELEGATION_LOGS_DIR") or "").strip() else None)
    )
    try:
        contexto = constructor(fuentes, rol_destino=paso.rol, dir_logs=dir_efectivo)
    except (ErrorContextoDespacho, TypeError, ValueError) as exc:
        # Fail-closed de datos: sin bloque delimitado no se pasa NADA (nunca texto crudo).
        ejecutado.motivo = f"contexto no disponible ({type(exc).__name__}): el paso corre sin el"
        return paso.encargo
    bloque = getattr(contexto, "bloque_texto", "") or ""
    return f"{bloque}\n\n{paso.encargo}" if bloque else paso.encargo


def _validar_salida_paso(
    tipo: str,
    texto: str,
    *,
    contexto: Contexto,
) -> ResultadoValidacion:
    """Valida un paso piloto con extraccion por lineas propias + `guardrails_salida.validar_salida`.

    Evita que una mencion literal de los delimitadores dentro de un string JSON rompa la
    extraccion por `rfind` de `guardrails_salida.py` (modulo no editable en este alcance): escapa
    `<`/`>` como `\\u003c`/`\\u003e` al delegar el objeto JSON a `validar_salida`, que al parsearlo
    restaura el texto original exacto.
    """
    cuerpo = extraer_bloque_estructurado(texto)
    if cuerpo is None:
        detalle = (
            f"no se encontro la salida estructurada: falta el bloque {DELIMITADOR_INICIO} ... "
            f"{DELIMITADOR_FIN} al final de la respuesta (o un JSON completo)"
        )
        return ResultadoValidacion(
            tipo=tipo,
            intento=1,
            formato_ok=False,
            hallazgos=(Hallazgo("formato", False, detalle),),
        )
    try:
        datos = json.loads(cuerpo)
    except json.JSONDecodeError as exc:
        detalle = f"JSON invalido en la salida estructurada: {exc.msg} (linea {exc.lineno})"
        return ResultadoValidacion(
            tipo=tipo,
            intento=1,
            formato_ok=False,
            hallazgos=(Hallazgo("formato", False, detalle),),
        )
    if not isinstance(datos, dict):
        return ResultadoValidacion(
            tipo=tipo,
            intento=1,
            formato_ok=False,
            hallazgos=(Hallazgo("formato", False, "la salida debe ser un objeto JSON"),),
        )
    json_seguro = (
        json.dumps(datos, ensure_ascii=False)
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
    )
    return validar_salida(tipo, json_seguro, contexto=contexto)


def _construir_contexto_paso(
    paso: PasoPlan,
    rol_efectivo: str,
    *,
    contexto_guardrail: Callable[[str], Contexto] | None,
    cambiados: Sequence[str],
    md5_antes: Mapping[str, str] | None,
) -> Contexto:
    """Construye el `Contexto` del Punto 1 con solo los archivos cambiados durante el paso."""
    if contexto_guardrail is not None:
        ctx = contexto_guardrail(rol_efectivo)
        ajustes: dict[str, Any] = {}
        if ctx.cambiados is None:
            ajustes["cambiados"] = list(cambiados)
        if ctx.md5_antes is None and md5_antes is not None:
            ajustes["md5_antes"] = dict(md5_antes)
        return replace(ctx, **ajustes) if ajustes else ctx
    return Contexto(
        rol=rol_efectivo,
        raiz=_RAIZ,
        cambiados=list(cambiados),
        md5_antes=dict(md5_antes) if md5_antes is not None else None,
        requiere_sin_cambios=_requiere_sin_cambios_genealogia(paso, rol_efectivo),
    )


def _verificar_paso(
    resultado: Mapping[str, Any],
    paso: PasoPlan,
    tipo: str,
    *,
    rol_efectivo: str | None = None,
    cambiados: Sequence[str] = (),
    md5_antes: Mapping[str, str] | None = None,
    validador: Validador | None,
    contexto_guardrail: Callable[[str], Contexto] | None,
) -> tuple[bool, str, dict[str, Any], ResultadoValidacion | None]:
    """Veredicto del paso: despacho completado + guardrails del Punto 1 (solo tipos piloto).

    Devuelve `(ok, motivo, guardrail, salida_validada)`. Un tipo NO piloto se registra como
    `sin guardrail de hechos`: no se finge una verificacion que no existe.
    """
    if not resultado["ok"]:
        motivo = f"despacho no completado ({resultado['estado']}): {resultado['motivo']}"
        return False, motivo, {"tipo": tipo, "verificado": False, "aviso": SIN_GUARDRAIL}, None
    if tipo not in TIPOS_PILOTO:
        aviso = {"tipo": tipo, "verificado": False, "aviso": SIN_GUARDRAIL}
        return True, "", aviso, None
    texto = str(resultado.get("texto") or "")
    rol_final = rol_efectivo or paso.rol
    if validador is not None:
        salida = validador(tipo, texto, rol_final)
    else:
        ctx = _construir_contexto_paso(
            paso,
            rol_final,
            contexto_guardrail=contexto_guardrail,
            cambiados=cambiados,
            md5_antes=md5_antes,
        )
        salida = _validar_salida_paso(tipo, texto, contexto=ctx)
    guardrail = {**salida.a_dict(), "verificado": True}
    if salida.ok:
        return True, "", guardrail, salida
    return False, salida.motivo, guardrail, salida


def _tope_alcanzado(flujo: EstadoFlujo, tope_usd: float) -> str | None:
    """Estado terminal si el flujo ya no puede despachar mas (pasos, despachos o dinero)."""
    if flujo.despachos >= MAX_DESPACHOS:
        return ESTADO_TOPE_DESPACHOS
    if flujo.costo_usd >= tope_usd:
        return ESTADO_TOPE_USD
    return None


def _motivo_tope(estado: str, flujo: EstadoFlujo, tope_usd: float) -> str:
    """Motivo legible del tope que detuvo el flujo."""
    if estado == ESTADO_TOPE_DESPACHOS:
        return f"tope de {MAX_DESPACHOS} despachos por flujo alcanzado"
    if estado == ESTADO_TOPE_USD:
        return f"tope de US$ {tope_usd:.2f} por flujo alcanzado (gastado {flujo.costo_usd:.4f})"
    if estado == ESTADO_TOPE_PASOS:
        return f"tope de {MAX_PASOS} pasos por flujo alcanzado"
    return estado


def _despachar_paso(
    rol: str,
    tarea: str,
    flujo: EstadoFlujo,
    ejecutado: PasoEjecutado,
    *,
    despachar: Despachador,
    esperar: Esperador,
    tope_usd: float,
    max_espera: float,
    intervalo: float,
) -> dict[str, Any]:
    """Despacha un intento de paso y contabiliza el despacho en el flujo y en el paso."""
    resultado = _despachar_y_esperar(
        rol,
        tarea,
        despachar=despachar,
        esperar=esperar,
        flujo_id=flujo.flujo_id,
        tope_usd=tope_usd,
        max_espera=max_espera,
        intervalo=intervalo,
        max_despachos_restantes=max(1, MAX_DESPACHOS - flujo.despachos),
    )
    flujo.despachos += int(resultado.get("despachos_usados") or 1)
    flujo.costo_usd += resultado["costo_usd"]
    ejecutado.intentos += 1
    ejecutado.costo_usd += resultado["costo_usd"]
    ejecutado.dispatch_id = resultado["dispatch_id"] or ejecutado.dispatch_id
    ejecutado.respuesta = redactar_texto(resultado["texto"], max_len=MAX_RESPUESTA)
    if resultado["salida"]:
        ejecutado.salida = resultado["salida"]
    return resultado


#: Feedback del reintento LOCAL de un paso (no gasta una intervencion del planificador).
FEEDBACK_REINTENTO = (
    "\n\n[REINTENTO LOCAL] El intento anterior no paso la validacion:\n{motivo}\n"
    "Corrige exactamente eso y repite la salida estructurada."
)


def _intentar_paso(
    rol: str,
    tarea: str,
    paso: PasoPlan,
    tipo: str,
    *,
    flujo: EstadoFlujo,
    ejecutado: PasoEjecutado,
    observador: ObservadorGit,
    foto_antes: str,
    md5_antes: Mapping[str, str] | None,
    validador: Validador | None,
    contexto_guardrail: Callable[[str], Contexto] | None,
    comun: Mapping[str, Any],
) -> tuple[bool, str, bool]:
    """Despacha un intento del paso, toma la foto posterior y aplica el guardrail del Punto 1.

    Devuelve `(ok, motivo, error_foto)`. Si `error_foto` es True, falla en cerrado (`ESTADO_ERROR`).
    """
    resultado = _despachar_paso(rol, tarea, flujo, ejecutado, **comun)
    foto_despues = observador()
    if foto_despues is None:
        motivo = "no se pudo tomar la foto del arbol de trabajo despues del paso (fail-closed)"
        ejecutado.estado = "fallido"
        ejecutado.motivo = motivo
        ejecutado.guardrail = {
            "tipo": tipo,
            "verificado": tipo in TIPOS_PILOTO,
            "ok": False,
            "motivo": motivo,
        }
        ejecutado.validacion = None
        return False, motivo, True
    cambiados = _archivos_cambiados_entre_fotos(foto_antes, foto_despues)
    ok, motivo, guardrail, validacion = _verificar_paso(
        resultado,
        paso,
        tipo,
        rol_efectivo=rol,
        cambiados=cambiados,
        md5_antes=md5_antes,
        validador=validador,
        contexto_guardrail=contexto_guardrail,
    )
    ejecutado.guardrail = guardrail
    ejecutado.validacion = validacion if ok else None
    return ok, motivo, False


def _ejecutar_paso(
    paso: PasoPlan,
    *,
    flujo: EstadoFlujo,
    orden: Sequence[str],
    ejecutados: Mapping[str, PasoEjecutado],
    despachar: Despachador,
    esperar: Esperador,
    constructor: ConstructorContexto,
    observador: ObservadorGit,
    validador: Validador | None,
    contexto_guardrail: Callable[[str], Contexto] | None,
    dir_logs: Path | None,
    tope_usd: float,
    max_espera: float,
    intervalo: float,
) -> tuple[PasoEjecutado, str | None]:
    """Ejecuta UN paso: contexto, foto previa, despacho, guardrail, 1 reintento y 1 recuperacion.

    Devuelve `(paso_ejecutado, estado_terminal)`. `estado_terminal` es `None` si el paso salio
    bien; si no, el estado con el que debe detenerse el flujo.
    """
    tipo = _tipo_normalizado(paso.tipo_tarea) or paso.tipo_tarea
    ejecutado = PasoEjecutado(id=paso.id, rol=paso.rol, tipo_tarea=tipo, encargo=paso.encargo)
    tarea_base = _tarea_con_contexto(paso, ejecutados, orden, constructor, dir_logs, ejecutado)
    tarea = _tarea_con_contrato_salida(tarea_base, tipo)
    comun: dict[str, Any] = {
        "despachar": despachar,
        "esperar": esperar,
        "tope_usd": tope_usd,
        "max_espera": max_espera,
        "intervalo": intervalo,
    }

    tope = _tope_alcanzado(flujo, tope_usd)
    if tope is not None:
        ejecutado.motivo = f"no se despacho: {_motivo_tope(tope, flujo, tope_usd)}"
        return ejecutado, tope

    foto_antes = observador()
    if foto_antes is None:
        motivo = "no se pudo tomar la foto del arbol de trabajo antes del paso (fail-closed)"
        ejecutado.estado = "fallido"
        ejecutado.motivo = motivo
        ejecutado.guardrail = {
            "tipo": tipo,
            "verificado": tipo in TIPOS_PILOTO,
            "ok": False,
            "motivo": motivo,
        }
        return ejecutado, ESTADO_ERROR

    md5_antes = _preparar_md5_antes_paso(
        paso,
        tipo,
        validador=validador,
        contexto_guardrail=contexto_guardrail,
    )
    datos_intento: dict[str, Any] = {
        "flujo": flujo,
        "ejecutado": ejecutado,
        "observador": observador,
        "foto_antes": foto_antes,
        "md5_antes": md5_antes,
        "validador": validador,
        "contexto_guardrail": contexto_guardrail,
        "comun": comun,
    }

    ok, motivo, error_foto = _intentar_paso(paso.rol, tarea, paso, tipo, **datos_intento)
    if error_foto:
        return ejecutado, ESTADO_ERROR
    if ok:
        ejecutado.estado = "completado"
        return ejecutado, None

    # --- reintento LOCAL (maximo 1, sin gastar la recuperacion del planificador) -----------
    tope = _tope_alcanzado(flujo, tope_usd)
    if tope is not None:
        ejecutado.motivo = f"{motivo} | sin reintento: {_motivo_tope(tope, flujo, tope_usd)}"
        return ejecutado, tope
    tarea_reintento = _tarea_con_contrato_salida(
        tarea_base + FEEDBACK_REINTENTO.format(motivo=motivo),
        tipo,
    )
    ok, motivo, error_foto = _intentar_paso(paso.rol, tarea_reintento, paso, tipo, **datos_intento)
    if error_foto:
        return ejecutado, ESTADO_ERROR
    if ok:
        ejecutado.estado = "completado"
        return ejecutado, None

    # --- recuperacion del planificador (maximo 1 en TODO el flujo) ------------------------
    if flujo.recuperaciones >= MAX_RECUPERACIONES:
        ejecutado.estado = "fallido"
        ejecutado.motivo = f"{motivo} | sin recuperacion disponible (ya se uso la unica)"
        return ejecutado, ESTADO_PASO_FALLIDO
    tope = _tope_alcanzado(flujo, tope_usd)
    if tope is not None:
        ejecutado.motivo = f"{motivo} | sin recuperacion: {_motivo_tope(tope, flujo, tope_usd)}"
        return ejecutado, tope
    decision, motivo_recuperacion = _pedir_recuperacion(flujo, ejecutado, motivo, **comun)
    flujo.recuperaciones += 1
    if decision is None:
        ejecutado.estado = "fallido"
        ejecutado.motivo = f"{motivo} | recuperacion no aplicable: {motivo_recuperacion}"
        return ejecutado, ESTADO_DETENIDO_RECUPERACION
    if decision.decision == "detener_y_escalar":
        ejecutado.estado = "fallido"
        ejecutado.motivo = f"{motivo} | el planificador pidio detener y escalar"
        return ejecutado, ESTADO_DETENIDO_RECUPERACION

    rol = paso.rol
    if decision.decision == "reasignar_rol":
        rol = (decision.rol or "").strip()
        if rol not in enrutador.roles_enrutables(enrutador.cargar_registro()):
            ejecutado.estado = "fallido"
            ejecutado.motivo = (
                f"{motivo} | reasignacion a un rol invalido ('{rol}'): se detiene y se escala"
            )
            return ejecutado, ESTADO_DETENIDO_RECUPERACION
    tope = _tope_alcanzado(flujo, tope_usd)
    if tope is not None:
        ejecutado.motivo = (
            f"{motivo} | sin despacho de recuperacion: {_motivo_tope(tope, flujo, tope_usd)}"
        )
        return ejecutado, tope
    ajuste = (decision.ajuste or "").strip()
    tarea_recuperada_base = tarea_base + FEEDBACK_REINTENTO.format(motivo=motivo)
    if ajuste:
        tarea_recuperada_base += f"\n\n[AJUSTE DEL PLANIFICADOR] {ajuste}"
    tarea_recuperada = _tarea_con_contrato_salida(tarea_recuperada_base, tipo)
    ejecutado.rol = rol
    ok, motivo, error_foto = _intentar_paso(rol, tarea_recuperada, paso, tipo, **datos_intento)
    if error_foto:
        return ejecutado, ESTADO_ERROR
    if ok:
        ejecutado.estado = "completado"
        return ejecutado, None
    ejecutado.estado = "fallido"
    ejecutado.motivo = f"{motivo} | fallo tras la recuperacion del planificador"
    return ejecutado, ESTADO_PASO_FALLIDO


# --------------------------------------------------------------------------- ejecucion


def _sin_checkpoint(_estado: dict) -> None:
    """Punto de extension del punto 3 (`MICRO-FLOWS-CHECKPOINT`): hoy no escribe nada.

    El punto 3 sustituira este no-op por un escritor de `logs/flujos/<flujo_id>.json` sin tocar
    `ejecutar`: por eso el callback recibe ya el estado serializado y redactado.
    """


def _preview(pedido: str) -> list[str]:
    """Vista previa determinista (sin modelos) de las sub-tareas del pedido, para `--dry-run`."""
    try:
        subtareas = descomponer_pedido(pedido)
    except (ErrorTipoDesconocido, ErrorTipoNoPiloto):
        return []
    return [
        f"[{subtarea.tipo}]"
        + ("" if subtarea.piloto else " (sin guardrail de hechos)")
        + f" {subtarea.encargo}"
        for subtarea in subtareas
    ]


def ejecutar(
    pedido: str,
    *,
    aprobar: bool = False,
    dry_run: bool = False,
    despachar: Despachador | None = None,
    esperar: Esperador | None = None,
    construir_contexto_fn: ConstructorContexto | None = None,
    validador: Validador | None = None,
    contexto_guardrail: Callable[[str], Contexto] | None = None,
    estado_git: ObservadorGit | None = None,
    registrar_checkpoint: RegistradorCheckpoint | None = None,
    tope_usd_total: float = TOPE_USD_FLUJO,
    max_espera_s: float = MAX_ESPERA_PASO_S,
    intervalo_s: float = INTERVALO_MONITOR_S,
    dir_logs: Path | None = None,
    registro: dict | None = None,
) -> EstadoFlujo:
    """Planifica el pedido y ejecuta el plan paso a paso. Todo inyectable: sin red en pruebas.

    Orden: snapshot de git -> planificador (solo lectura, maximo 2 intentos) -> verificacion
    posterior de git -> compuerta determinista -> aprobacion si toca -> pasos en serie.
    """
    texto_pedido = (pedido or "").strip()
    flujo = EstadoFlujo(flujo_id=uuid.uuid4().hex[:12], pedido=texto_pedido)
    tope_usd = max(0.0, min(float(tope_usd_total), TOPE_USD_FLUJO))
    if not texto_pedido:
        flujo.estado = ESTADO_ERROR
        flujo.motivo = "pedido vacio: no hay nada que planificar"
        return flujo
    if dry_run:
        # La vista previa NO despacha: ni planificador ni pasos, cero gasto.
        flujo.estado = ESTADO_DRY_RUN
        flujo.preview = _preview(texto_pedido)
        flujo.motivo = "dry-run: no se despacho nada (ni planificador ni pasos)"
        return flujo

    despachar = _despachar_real if despachar is None else despachar
    esperar = _esperar_real if esperar is None else esperar
    constructor = construir_contexto if construir_contexto_fn is None else construir_contexto_fn
    observador = _estado_git if estado_git is None else estado_git
    checkpoint = _sin_checkpoint if registrar_checkpoint is None else registrar_checkpoint
    comun: dict[str, Any] = {
        "despachar": despachar,
        "esperar": esperar,
        "tope_usd": tope_usd,
        "max_espera": max_espera_s,
        "intervalo": intervalo_s,
    }

    antes = observador()
    resultado_plan = _pedir_plan(flujo, texto_pedido, **comun)
    despues = observador()
    checkpoint(flujo.a_dict())
    if antes is None or despues is None:
        flujo.estado = ESTADO_ERROR
        flujo.motivo = (
            "no se pudo verificar el estado de git antes/despues del planificador (fail-closed)"
        )
        return flujo
    antes_norm = _normalizar_estado_git(antes)
    despues_norm = _normalizar_estado_git(despues)
    if antes_norm != despues_norm:
        flujo.estado = ESTADO_PLANIFICADOR_ESCRIBIO
        flujo.motivo = (
            "el planificador modifico el arbol de trabajo y su modo es de SOLO LECTURA: "
            + _diferencia_estado(antes_norm, despues_norm)
        )
        return flujo
    if resultado_plan.plan is None:
        flujo.estado = resultado_plan.estado or ESTADO_PLAN_INVALIDO
        flujo.motivo = resultado_plan.motivo
        return flujo

    plan = resultado_plan.plan
    flujo.plan = plan
    veredicto = compuerta(
        plan,
        registro=registro,
        gastado_usd=flujo.costo_usd,
        tope_usd_total=tope_usd,
        aprobar=aprobar,
    )
    if veredicto.estado is not None:
        flujo.estado = veredicto.estado
        flujo.motivo = veredicto.motivo
        return flujo
    if veredicto.motivo:
        flujo.motivo = veredicto.motivo

    orden = [paso.id for paso in plan.pasos]
    ejecutados: dict[str, PasoEjecutado] = {}
    # Ejecucion SIEMPRE secuencial (`SERIE_SIEMPRE`): genealogia nunca en paralelo y el
    # workspace lock del despacho no admite dos hijos a la vez en este repo.
    for indice, paso in enumerate(plan.pasos, start=1):
        if indice > MAX_PASOS:
            flujo.estado = ESTADO_TOPE_PASOS
            flujo.motivo = _motivo_tope(ESTADO_TOPE_PASOS, flujo, tope_usd)
            return flujo
        ejecutado, terminal = _ejecutar_paso(
            paso,
            flujo=flujo,
            orden=orden,
            ejecutados=ejecutados,
            constructor=constructor,
            observador=observador,
            validador=validador,
            contexto_guardrail=contexto_guardrail,
            dir_logs=dir_logs,
            **comun,
        )
        flujo.pasos.append(ejecutado)
        ejecutados[paso.id] = ejecutado
        checkpoint(flujo.a_dict())
        if terminal is not None:
            flujo.estado = terminal
            flujo.motivo = ejecutado.motivo or _motivo_tope(terminal, flujo, tope_usd)
            return flujo

    flujo.estado = ESTADO_COMPLETADO
    if not flujo.motivo:
        flujo.motivo = f"{len(flujo.pasos)} pasos completados en serie"
    return flujo


def ejecutar_consejo(pregunta: str, **kwargs: Any) -> dict[str, Any]:
    """Delegacion delgada al modo consejo de `investigador-ia` (`src/core/consejo_investigacion.py`)."""
    from src.core.consejo_investigacion import ejecutar_consejo as _ejecutar_consejo

    return _ejecutar_consejo(pregunta, **kwargs)


# --------------------------------------------------------------------------- informe y CLI


def texto_informe(estado: EstadoFlujo) -> str:
    """Informe legible y REDACTADO del flujo (una linea por paso)."""
    lineas = [
        (
            f"flujo={estado.flujo_id} estado={estado.estado} pasos={len(estado.pasos)} "
            f"despachos={estado.despachos} costo=US$ {estado.costo_usd:.4f} "
            f"recuperaciones={estado.recuperaciones}"
        )
    ]
    if estado.motivo:
        lineas.append(f"motivo: {estado.motivo}")
    for paso in estado.pasos:
        verificado = "verificado" if paso.guardrail.get("verificado") else SIN_GUARDRAIL
        lineas.append(
            f"- [{paso.id}] {paso.rol} ({paso.tipo_tarea}) {paso.estado} "
            f"intentos={paso.intentos} US$ {paso.costo_usd:.4f} guardrail={verificado}"
        )
        if paso.motivo:
            lineas.append(f"    motivo: {paso.motivo}")
    for item in estado.preview:
        lineas.append(f"  preview: {item}")
    return redactar_texto("\n".join(lineas))


def _main(argv: Sequence[str] | None = None) -> int:
    """CLI del orquestador determinista (`--dry-run` no despacha nada)."""
    habilitar_utf8()
    parser = argparse.ArgumentParser(
        description="Orquestador determinista: planificador de solo lectura + pasos en serie."
    )
    parser.add_argument("--pedido", required=True, help="pedido compuesto a planificar y ejecutar")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="vista previa sin despachar (ni planificador ni pasos)",
    )
    parser.add_argument("--json", action="store_true", help="salida JSON del estado del flujo")
    parser.add_argument(
        "--aprobar",
        action="store_true",
        help="aprueba explicitamente un plan de Nivel 2, genealogia con escritura o > 3 pasos",
    )
    args = parser.parse_args(argv)

    estado = ejecutar(args.pedido, aprobar=args.aprobar, dry_run=args.dry_run)
    if args.json:
        print(json.dumps(estado.a_dict(), ensure_ascii=False, indent=2))
    else:
        print(texto_informe(estado))
    return 0 if estado.estado in _ESTADOS_OK_CLI else 1


if __name__ == "__main__":
    sys.exit(_main())
