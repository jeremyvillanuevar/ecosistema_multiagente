"""Verificador de salud unificado del ecosistema (FASE 0 de autogestion y autodiagnostico).

Motivacion (BACKLOG.md `ROBUSTEZ-XQC-4`, `ROBUSTEZ-XQC-5` y el "health check manual heredado"):
    los chequeos de integridad YA existian (`memoria_check`, `gen_indice_docs`, `candado_ssot`,
    `gen_registro_roles`, `audit_secrets` y el candado de paridad de modelos) y la evidencia de
    los despachos YA estaba escrita en `logs/`, pero NADA los reunia: el diagnostico del
    ecosistema dependia de que una persona se acordara de correrlos a mano y de leer cuatro
    ledgers distintos. Este modulo produce UN SOLO veredicto (ok | degradado | critico).

Que agrega:
    1. Los chequeos existentes, invocados como SUBPROCESO con el MISMO interprete
       (`sys.executable -m ...`): `memoria_check --check`, `gen_indice_docs --check`,
       `candado_ssot --check`, `gen_registro_roles --check` y `src.systems.radar.audit_secrets`.
    2. La paridad del SSOT de modelos, reutilizando su misma fuente (el SSOT, las `SKILL.md` y la
       allowlist del guardrail) sin pytest; `src/core/test_paridad_roles_modelos.py` sigue siendo
       el candado de regresion de esa paridad.
    3. La evidencia de `logs/`, SOLO LECTURA: `model_provenance.jsonl` (MATCH, MISMATCH, UNKNOWN,
       no_verificado_por_corte, y la separacion entre evidencia VERIFICADA
       `origen=run_result`/`agent_event` y DECLARATIVA `origen=forzado`, cuyo MATCH es tautologico),
       `alertas_despachos.jsonl` (numero de alertas),
       `delegacion_idempotencia.jsonl` (ultimo estado por clave y despachos lanzados sin cierre) y
       los grupos `deleg_*` sin `.cierre.json` cuyo `pid` del `.meta.json` ya esta muerto (muerte
       silenciosa), mas la retencion vencida de esos grupos (`retencion_logs.planificar`, que es
       puro y no borra nada).
    4. La base FinOps (`shared/db/ecosistema.db`, P3 del encargo 26-dic-2026): si NO existe, el
       veredicto queda `degradado` con el hallazgo `FINOPS-DB-AUSENTE`. Es un chequeo de solo
       lectura: NO crea ni migra la base (decision aprobada: degradado visible, no fail-closed).

Solo lectura (regla dura): este modulo NO escribe, NO repara, NO purga, NO sella, NO usa red,
NO abre `.env` ni abre la base de datos (de la base solo comprueba si el archivo existe, P3).
No es un daemon: corre bajo demanda y termina.

Severidades: un chequeo de gobernanza roto (`candado_ssot`, `paridad_modelos`, `audit_secrets`)
es `critico`; el resto de chequeos y toda la evidencia historica de `logs/` es `degradado`.
El veredicto global es `critico` si hay algun hallazgo critico, `degradado` si hay cualquier
otro hallazgo y `ok` solo si no hay ninguno.

Uso:
    python -m src.core.salud              # veredicto legible (siempre exit 0)
    python -m src.core.salud --json       # UNA sola linea JSON parseable
    python -m src.core.salud --check      # exit 0 si todo ok; 1 si degradado o critico
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from src.core.consola import habilitar_utf8
from src.core.gate_modelos import (
    EVIDENCIA_DECLARATIVA,
    EVIDENCIA_SIN,
    EVIDENCIA_VERIFICADA,
    clasificar_evidencia,
)
from src.core.retencion_logs import planificar
from src.core.tiempo_lima import ahora_lima

_RAIZ = Path(__file__).resolve().parents[2]
_DIR_LOGS = "logs"

ESTADO_OK = "ok"
ESTADO_DEGRADADO = "degradado"
ESTADO_CRITICO = "critico"

# Veredictos que `gate_modelos` escribe en `logs/model_provenance.jsonl`.
VEREDICTOS_PROCEDENCIA = ("MATCH", "MISMATCH", "UNKNOWN", "no_verificado_por_corte")
# Estado del ledger de idempotencia que significa "despacho lanzado y nunca cerrado".
ESTADO_LANZADO = "lanzado"

_RANGO_SEVERIDAD = {ESTADO_CRITICO: 0, ESTADO_DEGRADADO: 1}
_MAX_DETALLE = 160
_TIEMPO_MAXIMO_CHEQUEO = 180.0

# Formato esperado en cada SKILL.md (mismo que el candado de paridad de modelos).
_PATRON_MODELO = re.compile(r"-\s*\*\*Modelo:\*\*\s*`(?P<ref>[^`]+)`")
_PATRON_PRIORIDAD = re.compile(r"-\s*\*\*Prioridad:\*\*\s*`(?P<prio>[^`]+)`")



@dataclass(frozen=True)
class DefinicionChequeo:
    """Un chequeo agregable: `modulo` vacio significa "lo implementa este modulo" (nativo)."""

    id: str
    descripcion: str
    modulo: tuple[str, ...] = ()
    argumentos: tuple[str, ...] = ()
    severidad: str = ESTADO_DEGRADADO

    @property
    def comando(self) -> tuple[str, ...]:
        """Argumentos de `python -m ...` para invocar el chequeo existente."""
        return ("-m", *self.modulo, *self.argumentos)


# Chequeos REALES que ya existian; se invocan con el mismo interprete (nada duplicado ni re-escrito).
CHEQUEOS: tuple[DefinicionChequeo, ...] = (
    DefinicionChequeo(
        "memoria",
        "memoria persistente (estructura, limites y seguridad)",
        ("src.core.memoria_check",),
        ("--check",),
    ),
    DefinicionChequeo(
        "indice_docs",
        "fichas de los .md e INDICE.md al dia",
        ("src.core.gen_indice_docs",),
        ("--check",),
    ),
    DefinicionChequeo(
        "candado_ssot",
        "sello de procedencia del SSOT de modelos",
        ("src.core.candado_ssot",),
        ("--check",),
        ESTADO_CRITICO,
    ),
    DefinicionChequeo(
        "registro_roles",
        "REGISTRO_ROLES.md derivado del SSOT",
        ("src.core.gen_registro_roles",),
        ("--check",),
    ),
    DefinicionChequeo(
        "secretos",
        "auditoria de secretos hardcodeados",
        ("src.systems.radar.audit_secrets",),
        (),
        ESTADO_CRITICO,
    ),
    DefinicionChequeo(
        "paridad_modelos",
        "paridad SKILL.md <-> SSOT y allowlist del guardrail",
        (),
        (),
        ESTADO_CRITICO,
    ),
)


@dataclass(frozen=True)
class Chequeo:
    """Resultado de un chequeo: estado aplicado (`ok`/`degradado`/`critico`), `rc` y detalle."""

    id: str
    descripcion: str
    estado: str
    rc: int
    detalle: str


@dataclass(frozen=True)
class Hallazgo:
    """Un problema concreto, con identificador estable y severidad (para priorizar)."""

    id: str
    severidad: str
    detalle: str


@dataclass(frozen=True)
class Veredicto:
    """Veredicto unico: estado global, tabla de chequeos, hallazgos priorizados y metricas."""

    estado: str
    chequeos: tuple[Chequeo, ...]
    hallazgos: tuple[Hallazgo, ...]
    metricas: dict[str, Any]

    def a_dict(self) -> dict[str, Any]:
        """Representacion serializable (una sola linea JSON via `json.dumps`)."""
        return {
            "estado": self.estado,
            "chequeos": [
                {
                    "id": chequeo.id,
                    "descripcion": chequeo.descripcion,
                    "estado": chequeo.estado,
                    "rc": chequeo.rc,
                    "detalle": chequeo.detalle,
                }
                for chequeo in self.chequeos
            ],
            "hallazgos": [
                {"id": hallazgo.id, "severidad": hallazgo.severidad, "detalle": hallazgo.detalle}
                for hallazgo in self.hallazgos
            ],
            "metricas": self.metricas,
        }


# --- Utilidades de lectura (nunca escriben) -----------------------------------------------


def _ultima_linea(texto: str) -> str:
    """Ultima linea informativa de una salida, recortada: el detalle del chequeo.

    Se descartan las lineas sin ningun caracter alfanumerico (llaves, separadores): un detalle
    que solo dice `}` no informa nada.
    """
    lineas = [
        " ".join(linea.split())
        for linea in (texto or "").splitlines()
        if any(caracter.isalnum() for caracter in linea)
    ]
    if not lineas:
        return ""
    return lineas[-1][:_MAX_DETALLE]


def _leer_json(ruta: Path) -> dict[str, Any]:
    """Contenido de un JSON de objeto; `{}` si falta, no se puede leer o no es un objeto."""
    try:
        # `errors="replace"`: un JSON con bytes no UTF-8 es ilegible, no un fallo del diagnostico.
        datos = json.loads(ruta.read_text(encoding="utf-8", errors="replace"))
    except (OSError, json.JSONDecodeError):
        return {}
    return datos if isinstance(datos, dict) else {}


def _leer_jsonl(ruta: Path) -> list[dict[str, Any]]:
    """Registros validos de un ledger JSONL; `[]` si no existe (SOLO LECTURA, sin crearlo)."""
    registros: list[dict[str, Any]] = []
    if not ruta.is_file():
        return registros
    try:
        with open(ruta, encoding="utf-8", errors="replace") as archivo:
            for linea in archivo:
                linea = linea.strip()
                if not linea:
                    continue
                try:
                    registro = json.loads(linea)
                except json.JSONDecodeError:
                    continue
                if isinstance(registro, dict):
                    registros.append(registro)
    except OSError:
        return []
    return registros


def _pid_vivo_por_defecto(pid: Any) -> bool:
    """`presupuesto.pid_vivo` (import diferido: este modulo no depende de el al importarse)."""
    from src.core.presupuesto import pid_vivo

    return pid_vivo(pid)


# --- Base FinOps (P3: degradado VISIBLE, nunca fail-closed) ---------------------------------

FINOPS_DB_RELATIVA = ("shared", "db", "ecosistema.db")
_ENV_DB_FINOPS = "ECOSISTEMA_DB_FINOPS"


def ruta_db_finops(raiz: Path | str | None = None) -> Path:
    """Ruta de la base FinOps: `ECOSISTEMA_DB_FINOPS` si esta definida; si no, `shared/db/`.

    Se deriva de `raiz` (y no de `init_db.DB_PATH`) para que el diagnostico de un arbol
    alternativo —las pruebas— mire SU base y no la del repositorio real.
    """
    override = os.environ.get(_ENV_DB_FINOPS)
    if override:
        return Path(override)
    base = Path(raiz) if raiz is not None else _RAIZ
    return base.joinpath(*FINOPS_DB_RELATIVA)


def leer_finops_db(ruta: Path | str) -> dict[str, Any]:
    """Estado de la base FinOps en SOLO LECTURA: existe o no, y por que (nunca la crea).

    No abre SQLite, no usa red y no escribe: solo comprueba la existencia del archivo. La
    decision aprobada (26-dic-2026) es **degradado con aviso visible**, no fail-closed: sin la
    base se pierden el espejo `finops_log sistema='agentes'`, las filas de otros sistemas y
    `radar_vistos`, pero los totales y topes por flujo NO se degradan (invariante C3).
    """
    destino = Path(ruta)
    existe = destino.is_file()
    return {
        "ruta": str(destino),
        "existe": existe,
        "motivo": None if existe else "la base no existe (sin espejo finops_log; totales intactos)",
    }


# --- Paridad del SSOT de modelos (nativa, solo lectura) ------------------------------------


def verificar_paridad_modelos(raiz: Path | str | None = None) -> tuple[int, str]:
    """Paridad `SKILL.md` <-> SSOT de modelos + allowlist del guardrail. Devuelve (rc, detalle).

    Espeja `src/core/test_paridad_roles_modelos.py::test_paridad_modelo_skill_vs_registro` y
    `::test_todo_modelo_del_ssot_esta_en_la_allowlist` (que siguen siendo el candado de
    regresion): aqui se leen las MISMAS fuentes sin depender de pytest ni de red.
    """
    base = Path(raiz) if raiz is not None else _RAIZ
    ssot = _leer_json(base / "src" / "core" / "config_roles_modelos.json").get("roles")
    allowlist = _leer_json(base / "src" / "core" / "config_guardrails_llm.json").get("modelos")
    if not isinstance(ssot, dict) or not ssot:
        return 1, "SSOT de modelos ilegible o vacio"
    if not isinstance(allowlist, dict) or not allowlist:
        return 1, "allowlist del guardrail LLM ilegible o vacia"
    skills = sorted((base / "src" / "skills").glob("*/SKILL.md"))
    if not skills:
        return 1, "no se encontro ninguna SKILL.md"

    problemas: list[str] = []
    roles_con_skill: set[str] = set()
    for ruta in skills:
        rol = ruta.parent.name
        roles_con_skill.add(rol)
        entrada = ssot.get(rol)
        if not isinstance(entrada, dict):
            problemas.append(f"{rol}: sin entrada en el SSOT")
            continue
        try:
            texto = ruta.read_text(encoding="utf-8", errors="replace")
        except OSError:
            problemas.append(f"{rol}: SKILL.md ilegible")
            continue
        modelo = _PATRON_MODELO.search(texto)
        if modelo is None:
            problemas.append(f"{rol}: SKILL.md no declara '- **Modelo:** `...`'")
        else:
            provider, _, nombre = modelo.group("ref").partition("/")
            if (provider, nombre) != (entrada.get("provider"), entrada.get("model")):
                problemas.append(
                    f"{rol}: skill={provider}/{nombre} "
                    f"ssot={entrada.get('provider')}/{entrada.get('model')}"
                )
        prioridad = _PATRON_PRIORIDAD.search(texto)
        prioridad_skill = prioridad.group("prio") if prioridad else None
        if prioridad_skill != entrada.get("prioridad"):
            problemas.append(
                f"{rol}: prioridad skill={prioridad_skill} ssot={entrada.get('prioridad')}"
            )
        if entrada.get("model") not in allowlist:
            problemas.append(f"{rol}: modelo {entrada.get('model')} fuera de la allowlist")

    for rol in sorted(set(ssot) - roles_con_skill):
        problemas.append(f"{rol}: registrado en el SSOT sin SKILL.md")
    if problemas:
        return 1, f"{len(problemas)} problema(s): " + "; ".join(problemas)
    return 0, f"paridad OK ({len(skills)} roles, {len(ssot)} entradas en el SSOT)"


def _chequeo_nativo(definicion: DefinicionChequeo, raiz: Path) -> Chequeo:
    """Chequeo implementado en este modulo (no hay subproceso que invocar)."""
    rc, detalle = verificar_paridad_modelos(raiz)
    estado = ESTADO_OK if rc == 0 else definicion.severidad
    return Chequeo(definicion.id, definicion.descripcion, estado, rc, detalle)


# --- Chequeos por subproceso --------------------------------------------------------------


def ejecutar_chequeo(
    definicion: DefinicionChequeo,
    raiz: Path | str | None = None,
    tiempo_maximo: float = _TIEMPO_MAXIMO_CHEQUEO,
) -> Chequeo:
    """Corre el chequeo existente con el MISMO interprete y traduce su `rc` a un estado."""
    base = Path(raiz) if raiz is not None else _RAIZ
    if not definicion.modulo:
        return _chequeo_nativo(definicion, base)
    comando = [sys.executable, *definicion.comando]
    try:
        proceso = subprocess.run(
            comando,
            cwd=str(base),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=tiempo_maximo,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return Chequeo(
            definicion.id,
            definicion.descripcion,
            definicion.severidad,
            -1,
            f"tiempo agotado tras {tiempo_maximo:g}s",
        )
    except OSError as exc:
        return Chequeo(
            definicion.id,
            definicion.descripcion,
            definicion.severidad,
            -1,
            f"no se pudo ejecutar: {exc}",
        )
    rc = int(proceso.returncode)
    estado = ESTADO_OK if rc == 0 else definicion.severidad
    detalle = _ultima_linea(proceso.stdout) or _ultima_linea(proceso.stderr)
    if rc != 0 and not detalle:
        detalle = "el chequeo fallo sin mensaje"
    return Chequeo(definicion.id, definicion.descripcion, estado, rc, detalle)


# --- Evidencia de logs/ (lectura pura) ----------------------------------------------------


def leer_procedencia(directorio: Path | str) -> dict[str, int]:
    """Conteo por veredicto y por CLASE DE EVIDENCIA de `logs/model_provenance.jsonl`.

    Ademas del conteo por veredicto (MATCH, MISMATCH, UNKNOWN, corte), separa las clases de
    evidencia con el MISMO criterio que `gate_modelos.clasificar_evidencia`:

    - `verificada`: `origen="run_result"`/`"agent_event"` con modelo informado; es la unica que
      dice algo del modelo que corrio.
    - `declarativa`: `origen="forzado"` (o sin campo `origen`, lineas antiguas); el modelo real lo
      aporta el propio despachador, asi que un MATCH ahi es tautologico y NO es prueba.
    - `sin_evidencia`: cortes y origenes no reconocidos (nada que comparar).

    Sin esa separacion, un `MATCH` tautologico se leia como si fuera una verificacion real.
    """
    conteo = {veredicto: 0 for veredicto in VEREDICTOS_PROCEDENCIA}
    evidencia = {EVIDENCIA_VERIFICADA: 0, EVIDENCIA_DECLARATIVA: 0, EVIDENCIA_SIN: 0}
    otros = 0
    registros = _leer_jsonl(Path(directorio) / "model_provenance.jsonl")
    for registro in registros:
        veredicto = str(registro.get("veredicto") or "").strip()
        if veredicto in conteo:
            conteo[veredicto] += 1
        else:
            otros += 1
        clase = clasificar_evidencia(registro.get("origen"), registro.get("modelo_real"))
        evidencia[clase] = evidencia.get(clase, 0) + 1
    conteo.update(evidencia)
    conteo["otros"] = otros
    conteo["total"] = len(registros)
    return conteo


def leer_alertas(directorio: Path | str) -> int:
    """Numero de alertas de procedencia registradas en `logs/alertas_despachos.jsonl`."""
    return len(_leer_jsonl(Path(directorio) / "alertas_despachos.jsonl"))


def leer_idempotencia(directorio: Path | str) -> dict[str, Any]:
    """Ultimo estado por clave en `logs/delegacion_idempotencia.jsonl` y despachos sin cierre.

    Una clave cuyo ULTIMO registro quedo en `lanzado` es un despacho que se lanzo y nunca
    cerro: ese es el dato que interesa, no los estados historicos intermedios.
    """
    ultimo: dict[str, str] = {}
    for registro in _leer_jsonl(Path(directorio) / "delegacion_idempotencia.jsonl"):
        clave = registro.get("clave")
        if not isinstance(clave, str) or not clave:
            continue
        ultimo[clave] = str(registro.get("estado") or "completado")
    estados: dict[str, int] = {}
    for estado in ultimo.values():
        estados[estado] = estados.get(estado, 0) + 1
    return {
        "claves": len(ultimo),
        "estados": estados,
        "sin_cierre": sum(1 for estado in ultimo.values() if estado == ESTADO_LANZADO),
    }


def _pid_de_meta(ruta: Path) -> int | None:
    """`pid` del `deleg_<tag>.meta.json`; None si falta o no es un entero."""
    pid = _leer_json(ruta).get("pid")
    if isinstance(pid, bool) or not isinstance(pid, int):
        return None
    return pid


def leer_grupos_deleg(directorio: Path | str, pid_vivo: Callable[[Any], bool]) -> dict[str, int]:
    """Grupos `deleg_<tag>.*` con su `meta.json`: sin cierre y con `pid` ya muerto.

    Un grupo sin `.cierre.json` cuyo `pid` del `.meta.json` ya no esta vivo y sin evento `done`
    (ni salida JSON valida de `agy`) es una **muerte silenciosa** (ROBUSTEZ-XQC-4).
    """
    from src.core.eventos import buscar_evento_done

    base = Path(directorio)
    metas = sorted(base.glob("deleg_*.meta.json")) if base.is_dir() else []
    sin_cierre = 0
    muerte_silenciosa = 0
    for ruta_meta in metas:
        tag = ruta_meta.name[len("deleg_") : -len(".meta.json")]
        if (base / f"deleg_{tag}.cierre.json").exists():
            continue
        sin_cierre += 1
        pid = _pid_de_meta(ruta_meta)
        if (
            pid is not None
            and not pid_vivo(pid)
            and buscar_evento_done(base / f"deleg_{tag}.out.json") is None
        ):
            muerte_silenciosa += 1
    return {
        "con_meta": len(metas),
        "sin_cierre": sin_cierre,
        "muerte_silenciosa": muerte_silenciosa,
    }


def leer_retencion(
    directorio: Path | str,
    pid_vivo: Callable[[Any], bool],
    ahora: float | None = None,
) -> dict[str, int]:
    """Grupos `deleg_` sin cierre que YA superan la retencion y no tienen proceso vivo.

    Reutiliza `retencion_logs.planificar` en modo `--solo-sin-cierre`, que es PURO: calcula el
    plan y no borra nada (aplicar es la unica funcion que borra y aqui no se llama nunca).
    """
    plan = planificar(
        directorio=directorio,
        ahora=ahora,
        solo_sin_cierre=True,
        pid_vivo=pid_vivo,
    )
    resumen = plan.get("resumen") or {}
    return {
        "grupos_sin_cierre": int(resumen.get("grupos_sin_cierre") or 0),
        "purgables_sin_cierre": int(resumen.get("purgables_sin_cierre") or 0),
    }


# --- Agregacion ---------------------------------------------------------------------------


def _hallazgos_de_chequeos(chequeos: tuple[Chequeo, ...]) -> list[Hallazgo]:
    """Un hallazgo por chequeo que no esta `ok` (id estable `CHK-<CHEQUEO>`)."""
    return [
        Hallazgo(
            f"CHK-{chequeo.id.upper()}",
            chequeo.estado,
            f"{chequeo.descripcion}: {chequeo.detalle or 'sin detalle'} (rc={chequeo.rc})",
        )
        for chequeo in chequeos
        if chequeo.estado != ESTADO_OK
    ]


def _hallazgos_de_evidencia(
    procedencia: dict[str, int],
    alertas: int,
    idempotencia: dict[str, Any],
    grupos: dict[str, int],
    retencion: dict[str, int],
) -> list[Hallazgo]:
    """Hallazgos derivados de los ledgers (evidencia historica: severidad `degradado`)."""
    hallazgos: list[Hallazgo] = []
    total = procedencia.get("total", 0)
    if procedencia.get("MISMATCH", 0) > 0:
        hallazgos.append(
            Hallazgo(
                "PROV-MISMATCH",
                ESTADO_DEGRADADO,
                f"{procedencia['MISMATCH']} de {total} verificaciones de modelo no coinciden "
                "con el declarado (ROBUSTEZ-XQC-5)",
            )
        )
    if procedencia.get("UNKNOWN", 0) > 0:
        hallazgos.append(
            Hallazgo(
                "PROV-UNKNOWN",
                ESTADO_DEGRADADO,
                f"{procedencia['UNKNOWN']} de {total} despachos terminaron sin poder verificar "
                "el modelo real",
            )
        )
    if procedencia.get("no_verificado_por_corte", 0) > 0:
        hallazgos.append(
            Hallazgo(
                "PROV-SIN-VERIFICAR",
                ESTADO_DEGRADADO,
                f"{procedencia['no_verificado_por_corte']} de {total} despachos se cortaron "
                "antes de informar su modelo",
            )
        )
    if procedencia.get("otros", 0) > 0:
        hallazgos.append(
            Hallazgo(
                "PROV-OTROS",
                ESTADO_DEGRADADO,
                f"{procedencia['otros']} de {total} registro(s) de procedencia con veredicto "
                "desconocido o vacio",
            )
        )
    if alertas > 0:
        hallazgos.append(
            Hallazgo(
                "ALERTAS-PROCEDENCIA",
                ESTADO_DEGRADADO,
                f"{alertas} alerta(s) de procedencia en logs/alertas_despachos.jsonl",
            )
        )
    if idempotencia.get("sin_cierre", 0) > 0:
        hallazgos.append(
            Hallazgo(
                "IDEM-SIN-CIERRE",
                ESTADO_DEGRADADO,
                f"{idempotencia['sin_cierre']} clave(s) con ultimo estado '{ESTADO_LANZADO}' "
                f"(de {idempotencia.get('claves', 0)} despachos registrados)",
            )
        )
    if grupos.get("muerte_silenciosa", 0) > 0:
        hallazgos.append(
            Hallazgo(
                "DELEG-MUERTE-SILENCIOSA",
                ESTADO_DEGRADADO,
                f"{grupos['muerte_silenciosa']} grupo(s) deleg_* sin cierre con pid ya muerto "
                "(ROBUSTEZ-XQC-4)",
            )
        )
    if retencion.get("purgables_sin_cierre", 0) > 0:
        hallazgos.append(
            Hallazgo(
                "RETENCION-SIN-CIERRE",
                ESTADO_DEGRADADO,
                f"{retencion['purgables_sin_cierre']} archivo(s) de grupos deleg_ sin cierre ya "
                "fuera de retencion (python -m src.core.retencion_logs --solo-sin-cierre)",
            )
        )
    return hallazgos


def _hallazgos_de_finops(finops: dict[str, Any]) -> list[Hallazgo]:
    """Hallazgo `degradado` (nunca `critico`) si la base FinOps no existe (P3)."""
    if finops.get("existe"):
        return []
    return [
        Hallazgo(
            "FINOPS-DB-AUSENTE",
            ESTADO_DEGRADADO,
            f"{finops.get('ruta')}: {finops.get('motivo') or 'la base no existe'} "
            "(python -m src.core.init_db la crea; no se crea sola en el despacho)",
        )
    ]


def _estado_global(hallazgos: list[Hallazgo]) -> str:
    """`critico` si hay algun hallazgo critico; `degradado` si hay alguno; `ok` si ninguno."""
    if any(hallazgo.severidad == ESTADO_CRITICO for hallazgo in hallazgos):
        return ESTADO_CRITICO
    return ESTADO_DEGRADADO if hallazgos else ESTADO_OK


def evaluar(
    raiz: Path | str | None = None,
    directorio_logs: Path | str | None = None,
    ejecutar: Callable[[DefinicionChequeo, Path], Chequeo] | None = None,
    pid_vivo: Callable[[Any], bool] | None = None,
    ahora: float | None = None,
    ruta_db: Path | str | None = None,
) -> Veredicto:
    """Agrega los chequeos y la evidencia de `logs/` en UN veredicto (nunca escribe nada).

    `ejecutar`, `pid_vivo`, `ahora` y `ruta_db` son inyectables: las pruebas son hermeticas
    (`tmp_path`, sin red, sin subprocesos reales y sin depender de procesos del sistema).
    `ruta_db` es la base FinOps: si no existe, el veredicto queda `degradado` (P3), nunca
    `critico` y nunca se crea.
    """
    base = Path(raiz) if raiz is not None else _RAIZ
    logs = Path(directorio_logs) if directorio_logs is not None else base / _DIR_LOGS
    correr = ejecutar if ejecutar is not None else ejecutar_chequeo
    vivo = pid_vivo if pid_vivo is not None else _pid_vivo_por_defecto

    chequeos = tuple(correr(definicion, base) for definicion in CHEQUEOS)
    procedencia = leer_procedencia(logs)
    alertas = leer_alertas(logs)
    idempotencia = leer_idempotencia(logs)
    grupos = leer_grupos_deleg(logs, vivo)
    retencion = leer_retencion(logs, vivo, ahora)
    finops = leer_finops_db(ruta_db if ruta_db is not None else ruta_db_finops(base))

    hallazgos = (
        _hallazgos_de_chequeos(chequeos)
        + _hallazgos_de_evidencia(procedencia, alertas, idempotencia, grupos, retencion)
        + _hallazgos_de_finops(finops)
    )
    hallazgos.sort(key=lambda hallazgo: (_RANGO_SEVERIDAD.get(hallazgo.severidad, 9), hallazgo.id))
    metricas: dict[str, Any] = {
        "procedencia": procedencia,
        "alertas": alertas,
        "idempotencia": idempotencia,
        "grupos_deleg": grupos,
        "retencion": retencion,
        "finops_db": finops,
    }
    return Veredicto(_estado_global(hallazgos), chequeos, tuple(hallazgos), metricas)


# --- Salida -------------------------------------------------------------------------------


def formatear(veredicto: Veredicto, ahora: datetime | None = None) -> str:
    """Veredicto legible: encabezado con estado global, tabla de chequeos y hallazgos."""
    marca = ahora_lima(ahora).strftime("%Y-%m-%d %H:%M")
    lineas = [
        f"SALUD DEL ECOSISTEMA — {marca} (America/Lima, UTC-5)",
        f"ESTADO GLOBAL: {veredicto.estado.upper()}",
        "",
        f"{'CHEQUEO':<18} {'RESULTADO':<11} {'RC':>3}  DETALLE",
        f"{'-' * 18} {'-' * 11} {'-' * 3}  {'-' * 40}",
    ]
    for chequeo in veredicto.chequeos:
        lineas.append(
            f"{chequeo.id:<18} {chequeo.estado:<11} {chequeo.rc:>3}  {chequeo.detalle}"
        )
    procedencia = veredicto.metricas.get("procedencia") or {}
    if procedencia:
        lineas.append("")
        lineas.append(
            "PROCEDENCIA (evidencia): "
            f"verificada {procedencia.get(EVIDENCIA_VERIFICADA, 0)}"
            f" · declarativa {procedencia.get(EVIDENCIA_DECLARATIVA, 0)} (MATCH tautologico, no es prueba)"
            f" · sin_evidencia {procedencia.get(EVIDENCIA_SIN, 0)}"
            f" · total {procedencia.get('total', 0)}"
        )
    lineas.append("")
    if veredicto.hallazgos:
        lineas.append(f"HALLAZGOS PRIORIZADOS ({len(veredicto.hallazgos)})")
        for indice, hallazgo in enumerate(veredicto.hallazgos, start=1):
            lineas.append(f"{indice}. [{hallazgo.severidad}] {hallazgo.id}: {hallazgo.detalle}")
    else:
        lineas.append("HALLAZGOS PRIORIZADOS: ninguno")
    return "\n".join(lineas)


def veredicto_json(veredicto: Veredicto) -> str:
    """UNA sola linea JSON parseable con estado, tabla de chequeos, hallazgos y metricas."""
    return json.dumps(veredicto.a_dict(), ensure_ascii=False)


def main(argv: list[str] | None = None) -> int:
    """CLI: veredicto legible (o `--json`), con `--check` para usarlo como compuerta."""
    habilitar_utf8()
    parser = argparse.ArgumentParser(
        description="Veredicto unico de salud del ecosistema (SOLO LECTURA, bajo demanda).",
    )
    parser.add_argument("--json", action="store_true", help="Imprime una sola linea JSON parseable.")
    parser.add_argument(
        "--check",
        action="store_true",
        help="Sale con 0 si todo esta ok y con 1 si el veredicto es degradado o critico.",
    )
    parser.add_argument("--raiz", default=None, help="Raiz alternativa del repositorio (pruebas).")
    parser.add_argument("--logs", default=None, help="Directorio de logs alternativo (pruebas).")
    parser.add_argument(
        "--db",
        default=None,
        help="Ruta alternativa de la base FinOps (por defecto <raiz>/shared/db/ecosistema.db).",
    )
    args = parser.parse_args(argv)

    veredicto = evaluar(raiz=args.raiz, directorio_logs=args.logs, ruta_db=args.db)
    print(veredicto_json(veredicto) if args.json else formatear(veredicto))
    if args.check:
        return 0 if veredicto.estado == ESTADO_OK else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
