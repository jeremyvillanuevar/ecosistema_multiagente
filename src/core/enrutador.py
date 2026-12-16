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
    - Confianza insuficiente o empate sin margen => `metodo="fallback"` hacia
      `rol_fallback` (arquitecto-ecosistema): el orquestador NUNCA responde por su cuenta.
    - Etapa 2 OPCIONAL (`clasificador`): un clasificador acotado (p.ej. LLM Bionic) solo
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


def _documentos_rol(meta: dict) -> list[str]:
    """Frases que describen la intencion del rol: descripcion + ejemplos del SSOT."""
    docs = []
    if meta.get("descripcion"):
        docs.append(meta["descripcion"])
    docs.extend(meta.get("ejemplos", []))
    return docs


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
    if suficiente and con_margen:
        return Decision(top_rol, METODO_SEMANTICO, top_s, "similitud suficiente con margen", ranking)

    motivo = "confianza baja" if not suficiente else "empate sin margen"
    if clasificador is not None:
        candidatos = [r for r, s in ranking[: p["top_k"]] if s > 0] or [p["fallback"]]
        descripciones = {r: habilitados[r].get("descripcion", "") for r in candidatos}
        try:
            elegido = clasificador(consulta, candidatos, descripciones)
        except Exception as exc:  # noqa: BLE001  fail-closed: un clasificador roto no rompe el ruteo
            elegido = None
            motivo += f"; clasificador fallo ({type(exc).__name__})"
        if elegido in candidatos:  # conjunto CERRADO: salida libre del LLM se descarta
            return Decision(elegido, METODO_CLASIFICADOR, top_s, f"{motivo}; desempate acotado", ranking)
        motivo += "; clasificador sin salida valida"
    return Decision(p["fallback"], METODO_FALLBACK, top_s, f"{motivo}; fail-closed a rol_fallback", ranking)



def clasificador_bionic(
    consulta: str, candidatos: list[str], descripciones: dict[str, str]
) -> str | None:
    """Etapa 2 acotada: pide al modelo local (Bionic, via guardrail) elegir UN candidato.

    Solo se invoca con `--llm`. Pasa por `llamar_llm_seguro` (allowlist fail-closed).
    Devuelve el rol si la respuesta contiene exactamente un candidato; si no, None.
    """
    from src.core.guardrails_llm import llamar_llm_seguro

    opciones = "\n".join(f"- {r}: {descripciones.get(r, '')}" for r in candidatos)
    mensajes = [
        {
            "role": "system",
            "content": "Eres un clasificador. Responde SOLO con el id de UNA opcion, sin texto adicional.",
        },
        {"role": "user", "content": f"Consulta: {consulta}\nOpciones:\n{opciones}\nRespuesta:"},
    ]
    contenido = llamar_llm_seguro(mensajes, model="qwen2.5-coder-7b-instruct", timeout=30)["content"]
    hallados = [r for r in candidatos if r in contenido]
    return hallados[0] if len(hallados) == 1 else None


# --------------------------------------------------------------------------- CLI


def _main(argv=None) -> int:
    import argparse

    habilitar_utf8()
    parser = argparse.ArgumentParser(description="Enrutamiento dinamico intencion -> rol (SSOT).")
    parser.add_argument("--query", required=True, help="Consulta del usuario")
    parser.add_argument("--llm", action="store_true", help="Etapa 2: desempate acotado con Bionic")
    args = parser.parse_args(argv)
    decision = enrutar(args.query, clasificador=clasificador_bionic if args.llm else None)
    print(json.dumps(decision.a_dict(), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(_main())

