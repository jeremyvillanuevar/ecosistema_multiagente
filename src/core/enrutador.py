"""Enrutador dinamico intencion -> rol (sin disparadores de palabra clave).

Problema (incidente "el orquestador respondio en vez de despachar"): el enrutamiento vivia
en `.clinerules`/`despachador/SKILL.md` como una lista de palabras (`triggers`) solo de
genealogia; `investigador-ia` estaba registrado pero NINGUNA regla llevaba hacia el.
Agregar otra palabra por rol perpetua el antipatron palabra=agente.

Solucion: el SSOT (`config_roles_modelos.json`) describe cada rol por SIGNIFICADO
(`descripcion` + `ejemplos` de intencion, en lenguaje natural). Este modulo vectoriza
(TF-IDF local, stdlib pura, hermetico, determinista) esas descripciones y asigna la
consulta al rol cuyo perfil se le parece mas. Para cubrir una intencion nueva se AGREGA UNA
FRASE de ejemplo al SSOT; nunca una tabla palabra->agente ni codigo.

Contrato fail-closed (sin degradacion silenciosa):
    - Solo se enrutan roles registrados Y `enrutable != false` (despachador = orquestador, no).
    - Confianza insuficiente (nadie se parece: p.ej. un saludo) => `metodo="fallback"` hacia
      `rol_fallback` (arquitecto-ecosistema): el orquestador NUNCA responde por su cuenta.
    - Empate sin margen (el top-1 supera el umbral pero el segundo esta dentro del
      `ratio_margen`) => `metodo="fallback"` + `requiere_validacion_usuario=True`: NO se adivina
      el rol, se le pregunta al usuario (decision del 26-dic-2026, despacho 2b60d2dd).
    - Rol de solo lectura como top-1 (`solo_lectura: true` en el SSOT) con otro rol que SI
      escribe por encima del umbral => tampoco se despacha: se pregunta y se propone el rol con
      escritura (`Decision.propuesta`). Mandar una orden de escritura a un rol que solo lee es
      una muerte silenciosa: el dato no se inscribe en ningun lado.
    - Etapa 2 OPCIONAL (`clasificador`): un clasificador acotado (agy primero, con respaldo OpenRouter) solo
      puede ELEGIR entre los `top_k` candidatos de la etapa 1; cualquier salida fuera del
      conjunto cerrado se descarta (se mantiene el fallback).

Uso:
    python -m src.core.enrutador --query "revisa optimizaciones del sistema multiagente"
    python -m src.core.delegacion --auto --task "..." --detach   # enruta + despacha (via forzada)
"""

from __future__ import annotations

import json
import math
import re
import sys
import unicodedata
from collections import Counter
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path

from src.core.consola import habilitar_utf8
from src.core.fronteras_roles import (
    cubre_mencion,
    fronteras,
    roles_capaces,
    rutas_mencionadas,
)

_CONFIG_ROLES = Path(__file__).resolve().parent / "config_roles_modelos.json"

# Valores por defecto si el SSOT omite el bloque `_enrutamiento` (el SSOT manda).
_UMBRAL_DEFECTO = 0.12
_RATIO_MARGEN_DEFECTO = 1.15
_FALLBACK_DEFECTO = "arquitecto-ecosistema"
_TOP_K_DEFECTO = 3

METODO_SEMANTICO = "semantico"
METODO_CLASIFICADOR = "clasificador"
METODO_FALLBACK = "fallback"

# Palabras funcionales del espanol: no portan intencion. NO son disparadores de rol:
# es ruido generico que se IGNORA (independiente de los roles).
_STOPWORDS = frozenset(
    ["a", "al", "algo", "ante", "con", "contra", "cual", "cuales", "como", "cuando", "cuanto", "de", "del", "desde", "donde", "el", "ella", "ellos", "en", "entre", "era", "es", "esa", "esas", "ese", "eso", "esos", "esta", "estas", "este", "esto", "estos", "fue", "ha", "han", "hay", "la", "las", "le", "les", "lo", "los", "me", "mi", "mis", "mas", "muy", "no", "nos", "nuestro", "nuestra", "nuestros", "nuestras", "o", "para", "pero", "por", "porque", "que", "quien", "se", "sea", "ser", "si", "sin", "sobre", "son", "su", "sus", "te", "tu", "tus", "un", "una", "unas", "uno", "unos", "y", "ya", "yo"]
)

# Ruido CONVERSACIONAL (S2.32, orden 6 del buzon): la cortesia y el meta-lenguaje con el que se
# pide algo no describen la tarea, y ademas colisionan con vocabulario de rol por el truncado a 5
# letras («consulta» y «consumo» comparten la raiz `consu`, y eso dejo «disculpa una consulta
# puedes hacer un sistema» empatado a 0.3568/0.3564 entre arquitecto-ecosistema y control-costos).
# Quitarlas del vector de la consulta es lo que el indice ya hace con el resto del ruido: no es una
# tabla palabra->agente ni cambia ninguna descripcion del SSOT.
_RUIDO_CONVERSACIONAL = (
    "disculpa", "disculpe", "disculpen", "perdona", "perdon", "favor", "gracias", "saludos",
    "oye", "hola", "buenas", "consulta", "consultar", "consulto", "pregunta", "preguntar",
    "puedes", "podrias", "puede", "podria", "ayuda", "ayudame",
)
_STOPWORDS = _STOPWORDS | frozenset(_RUIDO_CONVERSACIONAL)
_PATRON_TOKEN = re.compile(r"[a-z0-9]+")
_LARGO_RAIZ = 5  # raiz por truncado: une flexiones ("investiga/investigar/investigacion")


class EnrutamientoError(RuntimeError):
    """Configuracion de enrutamiento invalida (fail-closed)."""


@dataclass(frozen=True)
class Decision:
    """Resultado del enrutamiento de una consulta."""

    rol: str
    metodo: str  # semantico | clasificador | fallback
    confianza: float
    motivo: str
    # Empate sin margen (26-dic-2026): hay dos roles igual de plausibles y el vector no alcanza
    # para desempatar. No es ruido: se pregunta a Jeremy en vez de adivinar (ver `enrutar`).
    requiere_validacion_usuario: bool = False
    # Rol que se recomienda despachar tras la confirmacion del usuario. `None` => el top-1 del
    # ranking. Existe porque en el caso de capacidad (ver `enrutar`) el top-1 es un rol de solo
    # lectura y la propuesta correcta es el rol con escritura.
    propuesta: str | None = None
    ranking: list[tuple[str, float]] = field(default_factory=list)

    def a_dict(self) -> dict:
        d = asdict(self)
        d["ranking"] = [[r, round(s, 4)] for r, s in self.ranking]
        d["confianza"] = round(self.confianza, 4)
        return d


# --------------------------------------------------------------------------- texto


def _sin_acentos(texto: str) -> str:
    norm = unicodedata.normalize("NFKD", texto.lower())
    return "".join(c for c in norm if not unicodedata.combining(c))


def tokenizar(texto: str) -> list[str]:
    """Texto -> raices normalizadas (minusculas, sin acentos, sin stopwords)."""
    tokens = []
    for t in _PATRON_TOKEN.findall(_sin_acentos(texto)):
        if t in _STOPWORDS or len(t) < 2:
            continue
        tokens.append(t[:_LARGO_RAIZ])
    return tokens


# ------------------------------------------------------------------------ registro


def cargar_registro(ruta: Path | None = None) -> dict:
    with open(ruta or _CONFIG_ROLES, encoding="utf-8") as f:
        return json.load(f)


def parametros(registro: dict) -> dict:
    """Parametros de enrutamiento del SSOT (con defaults conservadores)."""
    p = registro.get("_enrutamiento", {})
    return {
        "umbral": float(p.get("umbral_confianza", _UMBRAL_DEFECTO)),
        "ratio": float(p.get("ratio_margen", _RATIO_MARGEN_DEFECTO)),
        "fallback": str(p.get("rol_fallback", _FALLBACK_DEFECTO)),
        "top_k": int(p.get("top_k", _TOP_K_DEFECTO)),
    }


def roles_enrutables(registro: dict) -> dict[str, dict]:
    """Roles registrados y marcados enrutables (por defecto True; despachador => False)."""
    return {
        rol: meta
        for rol, meta in registro.get("roles", {}).items()
        if meta.get("enrutable", True)
    }


def roles_solo_lectura(registro: dict) -> frozenset[str]:
    """Roles que el SSOT declara `solo_lectura` (no escriben; p.ej. `consulta-genealogia`).

    Es una CAPACIDAD declarada en el SSOT, no una tabla palabra->agente: sirve para no mandar
    una orden de escritura a un rol que no puede escribir (ver `_alternativa_con_escritura`).
    """
    return frozenset(
        rol for rol, meta in roles_enrutables(registro).items() if meta.get("solo_lectura")
    )


def dominios(registro: dict) -> dict[str, str]:
    """Dominio de datos de cada rol (`dominio` en el SSOT), si lo declara.

    Dos roles con el mismo dominio compiten por la MISMA tarea (p.ej. `consulta-genealogia` lee y
    `admin-genealogia` escribe el árbol). Un rol de otro dominio no puede ser "la alternativa con
    escritura" de una consulta de este dominio.
    """
    return {
        rol: meta["dominio"]
        for rol, meta in roles_enrutables(registro).items()
        if meta.get("dominio")
    }


def _alternativa_con_escritura(
    ranking: list[tuple[str, float]],
    solo_lectura: frozenset[str],
    mapa_dominios: dict[str, str],
    top_rol: str,
    umbral: float,
    top_k: int,
) -> str | None:
    """Rol ESCRIBIDOR DEL MISMO DOMINIO mejor puntuado del top-k, si supera el umbral.

    Se compara contra el mejor candidato capaz del dominio, no contra el segundo del ranking: si
    el segundo es un tercer rol con puntaje ridiculo, el margen generico diria "hay margen" y la
    orden de escritura acabaria en silencio en un rol que solo lee.
    """
    dominio = mapa_dominios.get(top_rol)
    if not dominio:
        return None
    for rol, puntaje in ranking[1:top_k]:
        if puntaje >= umbral and rol not in solo_lectura and mapa_dominios.get(rol) == dominio:
            return rol
    return None


def _documentos_rol(meta: dict) -> list[str]:
    """Frases que describen la intencion del rol: descripcion + ejemplos del SSOT."""
    docs = []
    if meta.get("descripcion"):
        docs.append(meta["descripcion"])
    docs.extend(meta.get("ejemplos", []))
    return docs


# ------------------------------------------------------------------- modalidad de la orden

# Raices (truncadas a 5 letras por `tokenizar`) de los verbos que piden ESCRIBIR. NO es una tabla
# palabra->agente: describe la MODALIDAD de la orden (escritura vs lectura) y solo se usa para no
# mandar una escritura a un rol que no escribe esa ruta. Una consulta ("quien hizo X", "que hace
# este archivo") no cae aqui y se enruta igual que siempre.
_RAICES_ESCRITURA = frozenset(
    {
        "escri", "modif", "corri", "corre", "arreg", "aplic", "inscr", "graba", "refac",
        "imple", "crea", "crear", "agreg", "anade", "anadi", "actua", "cambi", "borra",
        "elimi", "reemp", "migra", "renom", "recal", "regen", "parch", "anota", "marca",
        "edita", "sella", "ajust", "depur", "soluc", "mueve", "mover", "gener", "expor",
        "impor", "copia", "inser", "incor", "integ", "quita",
    }
)


def intencion_escritura(consulta: str) -> bool:
    """True si la orden pide MODIFICAR algo (no una consulta ni una lectura)."""
    return any(token in _RAICES_ESCRITURA for token in tokenizar(consulta))


def _capacidad_de_escritura(
    consulta: str,
    top_rol: str,
    registro: dict,
    ranking: list[tuple[str, float]],
) -> tuple[str | None, str]:
    """Regla de FRONTERA: si la orden ESCRIBE sobre rutas declaradas, el rol debe ser su escritor.

    Devuelve `(rol_capaz, motivo)`; `(None, "")` si la regla no aplica. No es una tabla
    palabra->agente: compara las rutas mencionadas con el `escribe_en` del SSOT
    (`src/core/fronteras_roles.py`), la misma matriz que hace cumplir el hook del ejecutor.
    """
    if not intencion_escritura(consulta):
        return None, ""
    menciones = rutas_mencionadas(consulta)
    if not menciones:
        return None, ""
    # La modalidad se decide sobre la ORDEN, no sobre los nombres de archivo: un archivo que se
    # llama `aplicar_parche_ged.py` no convierte una pregunta ("quien es el dueno de ...") en una
    # orden de escritura. Se retira la mencion antes de mirar los verbos.
    orden_sin_rutas = consulta
    for mencion in menciones:
        orden_sin_rutas = orden_sin_rutas.replace(mencion, " ")
    if not intencion_escritura(orden_sin_rutas):
        return None, ""
    propia = fronteras(registro).get(top_rol)
    if (
        propia is not None
        and not propia.solo_lectura
        and all(cubre_mencion(propia, mencion) for mencion in menciones)
    ):
        return None, ""
    capaz = roles_capaces(menciones, registro, ranking=ranking, excluir=top_rol)
    if capaz is None or capaz == top_rol:
        return None, ""
    return capaz, (
        f"orden de ESCRITURA sobre {', '.join(menciones)}: '{top_rol}' no es el escritor de esas "
        f"rutas en la matriz del SSOT; no se despacha sin confirmar"
    )


# ------------------------------------------------------------------------- indice


class IndiceSemantico:
    """Indice TF-IDF (coseno) sobre las descripciones/ejemplos de cada rol.

    Puntaje de un rol = max coseno contra cualquiera de sus frases (k-NN con k=1 por rol):
    una frase de ejemplo muy cercana basta, y agregar ejemplos nunca degrada a los demas.
    """

    def __init__(self, registro: dict, excluir: tuple[str, str] | None = None):
        """`excluir=(rol, frase)` retira una frase (usado por la prueba leave-one-out)."""
        docs: list[tuple[str, Counter]] = []
        for rol, meta in sorted(roles_enrutables(registro).items()):
            for frase in _documentos_rol(meta):
                if excluir and excluir == (rol, frase):
                    continue
                tokens = tokenizar(frase)
                if tokens:
                    docs.append((rol, Counter(tokens)))
        if not docs:
            raise EnrutamientoError("Sin roles enrutables con descripcion/ejemplos en el SSOT.")
        n = len(docs)
        df: Counter = Counter()
        for _rol, tf in docs:
            df.update(tf.keys())
        self._idf = {t: math.log((n + 1) / (c + 1)) + 1.0 for t, c in df.items()}
        self._vectores = [(rol, self._normalizar(tf)) for rol, tf in docs]
        self._roles = sorted({rol for rol, _ in docs})

    def _normalizar(self, tf: Counter) -> dict[str, float]:
        vec = {t: (1.0 + math.log(c)) * self._idf[t] for t, c in tf.items() if t in self._idf}
        norma = math.sqrt(sum(v * v for v in vec.values()))
        return {t: v / norma for t, v in vec.items()} if norma else {}

    def puntuar(self, consulta: str) -> list[tuple[str, float]]:
        """Ranking [(rol, puntaje)] descendente (desempate estable por id de rol)."""
        q = self._normalizar(Counter(tokenizar(consulta)))
        mejor: dict[str, float] = dict.fromkeys(self._roles, 0.0)
        if q:
            for rol, vec in self._vectores:
                s = sum(w * vec.get(t, 0.0) for t, w in q.items())
                mejor[rol] = max(mejor[rol], s)
        return sorted(mejor.items(), key=lambda kv: (-kv[1], kv[0]))


# ----------------------------------------------------------------------- decision

Clasificador = Callable[[str, list[str], dict[str, str]], str | None]


def enrutar(
    consulta: str,
    registro: dict | None = None,
    clasificador: Clasificador | None = None,
    indice: IndiceSemantico | None = None,
) -> Decision:
    """Decide el rol para `consulta` por significado (fail-closed).

    `clasificador(consulta, candidatos, descripciones) -> rol|None` (etapa 2, opcional).
    """
    registro = registro if registro is not None else cargar_registro()
    p = parametros(registro)
    habilitados = roles_enrutables(registro)
    if p["fallback"] not in habilitados:
        raise EnrutamientoError(
            f"rol_fallback '{p['fallback']}' no esta registrado/enrutable en el SSOT."
        )
    indice = indice or IndiceSemantico(registro)
    ranking = indice.puntuar(consulta)
    top_rol, top_s = ranking[0]
    seg_s = ranking[1][1] if len(ranking) > 1 else 0.0
    suficiente = top_s >= p["umbral"]
    con_margen = top_s >= p["ratio"] * seg_s
    # Regla de CAPACIDAD (26-dic-2026, despacho 2b60d2dd): el SSOT declara que `consulta-genealogia`
    # es de solo lectura. Un despacho automatico a un rol que no escribe es una muerte silenciosa
    # (el dictado se "inscribe" en ningun lado), asi que si el top-1 es de solo lectura y OTRO rol
    # ESCRIBIDOR DEL MISMO DOMINIO tambien supera el umbral, no se despacha: se pregunta y se
    # propone el capaz. No es una tabla palabra->agente: son capacidades declaradas del rol.
    capaz = (
        _alternativa_con_escritura(
            ranking,
            roles_solo_lectura(registro),
            dominios(registro),
            top_rol,
            p["umbral"],
            p["top_k"],
        )
        if suficiente and top_rol in roles_solo_lectura(registro)
        else None
    )
    if capaz is not None:
        return Decision(
            top_rol,
            METODO_FALLBACK,
            top_s,
            f"top-1 '{top_rol}' es de solo lectura y '{capaz}' (escritor del mismo dominio) "
            "tambien supera el umbral; no se despacha sin confirmar",
            requiere_validacion_usuario=True,
            propuesta=capaz,
            ranking=ranking,
        )
    # Regla de FRONTERA (26-dic-2026, matriz de roles): una orden de ESCRITURA que nombra archivos
    # solo puede ir a un rol que el SSOT declare escritor de esas rutas. Si el top-1 no lo es
    # (p.ej. el rol de DATOS de genealogia recibiendo un cambio en `herramientas_datos/*.py`, que
    # es codigo de `programador`), no se despacha: se pregunta y se propone el rol capaz. La misma
    # matriz la hace cumplir el hook del ejecutor, asi que esto no es solo una sugerencia.
    escritor, motivo_escritura = _capacidad_de_escritura(consulta, top_rol, registro, ranking)
    if escritor is not None:
        return Decision(
            top_rol,
            METODO_FALLBACK,
            top_s,
            motivo_escritura,
            requiere_validacion_usuario=True,
            propuesta=escritor,
            ranking=ranking,
        )
    if suficiente and con_margen:
        return Decision(
            top_rol,
            METODO_SEMANTICO,
            top_s,
            "similitud suficiente con margen",
            ranking=ranking,
        )

    motivo = "confianza baja" if not suficiente else "empate sin margen"
    # Empate sin margen (26-dic-2026, despacho 2b60d2dd): el top-1 SI supera el umbral, pero el
    # segundo candidato esta dentro del margen. Ahi no hay ruido: hay dos roles plausibles, y
    # elegir el top-1 seria una moneda al aire (0.2659 vs 0.2592 = 2.6% de diferencia). Ese caso
    # se PREGUNTA al usuario, no se resuelve adivinando. Solo "confianza baja" (sin ningun
    # candidato creible, p.ej. un saludo) sigue cayendo en silencio al rol de respaldo.
    pide_validacion = suficiente and not con_margen
    if clasificador is not None:
        candidatos = [r for r, s in ranking[: p["top_k"]] if s > 0] or [p["fallback"]]
        descripciones = {r: habilitados[r].get("descripcion", "") for r in candidatos}
        try:
            elegido = clasificador(consulta, candidatos, descripciones)
        except Exception as exc:  # noqa: BLE001  fail-closed: un clasificador roto no rompe el ruteo
            elegido = None
            motivo += f"; clasificador fallo ({type(exc).__name__})"
        if elegido in candidatos:  # conjunto CERRADO: salida libre del LLM se descarta
            return Decision(
                elegido,
                METODO_CLASIFICADOR,
                top_s,
                f"{motivo}; desempate acotado",
                ranking=ranking,
            )
        motivo += "; clasificador sin salida valida"
    return Decision(
        p["fallback"],
        METODO_FALLBACK,
        top_s,
        f"{motivo}; fail-closed a rol_fallback",
        requiere_validacion_usuario=pide_validacion,
        ranking=ranking,
    )



def clasificador_llm(
    consulta: str, candidatos: list[str], descripciones: dict[str, str]
) -> str | None:
    """Etapa 2 acotada: pide al LLM (agy solo-lectura primero, respaldo OpenRouter) elegir UN candidato.

    Solo se invoca con `--llm`. Pasa por `llamar_llm_agy_primero` (allowlist fail-closed).
    Devuelve el rol si la respuesta contiene exactamente un candidato; si no, None.
    """
    from src.core.guardrails_llm import llamar_llm_agy_primero

    opciones = "\n".join(f"- {r}: {descripciones.get(r, '')}" for r in candidatos)
    mensajes = [
        {
            "role": "system",
            "content": "Eres un clasificador. Responde SOLO con el id de UNA opcion, sin texto adicional.",
        },
        {"role": "user", "content": f"Consulta: {consulta}\nOpciones:\n{opciones}\nRespuesta:"},
    ]
    contenido = llamar_llm_agy_primero(mensajes, timeout=30)["content"]
    hallados = [r for r in candidatos if r in contenido]
    return hallados[0] if len(hallados) == 1 else None


# --------------------------------------------------------------------------- CLI


def _main(argv=None) -> int:
    import argparse

    habilitar_utf8()
    parser = argparse.ArgumentParser(description="Enrutamiento dinamico intencion -> rol (SSOT).")
    parser.add_argument("--query", required=True, help="Consulta del usuario")
    parser.add_argument(
        "--llm",
        action="store_true",
        help="Etapa 2: desempate acotado con LLM (agy primero, respaldo OpenRouter)",
    )
    args = parser.parse_args(argv)
    decision = enrutar(args.query, clasificador=clasificador_llm if args.llm else None)
    print(json.dumps(decision.a_dict(), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(_main())

