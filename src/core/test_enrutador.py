"""Candado de regresion del ENRUTAMIENTO DINAMICO intencion -> rol.

Incidente: `rol-investigador` estaba registrado pero ninguna gobernanza enruta hacia el, y
el router solo tenia `triggers` de palabra clave de genealogia => el orquestador respondio
por su cuenta. Estos tests cierran el hueco de forma estructural:
    1. Paridad SSOT: todo rol registrado es ALCANZABLE (enrutable con ejemplos) o esta
       excluido explicitamente (`enrutable: false`). Un rol nuevo sin ejemplos rompe el CI.
    2. Golden set por significado (frases NO copiadas de los ejemplos del SSOT).
    3. Leave-one-out: cada ejemplo, retirado del indice, se sigue enrutando a su rol.
    4. Fail-closed: ruido => rol_fallback; el clasificador solo elige dentro del top-k.
    5. Anti-antipatron: ni `.clinerules` ni rol-admin/SKILL.md reintroducen `triggers`.
    6. Cableado: `--auto` de delegacion usa el enrutador y la via forzada.
"""

import json
from pathlib import Path

import pytest

from src.core import delegacion, enrutador
from src.core.enrutador import (
    METODO_CLASIFICADOR,
    METODO_FALLBACK,
    METODO_SEMANTICO,
    IndiceSemantico,
    enrutar,
    roles_enrutables,
    tokenizar,
)

_RAIZ = Path(__file__).resolve().parents[2]
_REGISTRO = json.loads((_RAIZ / "src" / "core" / "config_roles_modelos.json").read_text(encoding="utf-8"))

# Intenciones reales del incidente + variantes con vocabulario DISTINTO al de los ejemplos.
_GOLDEN = [
    ("revisa optimizaciones del sistema multiagente", "rol-arquitecto"),
    # Frase real del dictamen session_1796589024471_3iomt: la gobernanza de modelos es
    # arquitectura, NO documentación (antes caía en rol-escriba por ruido léxico).
    ("disculpa cambia todos los modelos a que usen deep seek 4.1 flash por favor", "rol-arquitecto"),
    ("cambia la configuración de modelos de todos los roles y su gobernanza", "rol-arquitecto"),
    ("investigar herramientas de IA", "rol-investigador"),
    ("evalúa si LangGraph conviene como framework de agentes", "rol-investigador"),
    ("qué modelos LLM salieron este mes y cuál conviene", "rol-investigador"),
    ("busca nuevos frameworks de IA que podamos usar", "rol-investigador"),
    ("Hermes agent vale la pena para nosotros", "rol-investigador"),
    ("mejora el rendimiento de nuestro sistema de agentes", "rol-arquitecto"),
    ("reduce la deuda técnica del repositorio", "rol-arquitecto"),
    ("revisa el rol genealogía", "rol-arquitecto"),  # meta-consulta: NO es dominio genealogico
    ("quién fue el padre de María Rivera", "rol-genealogia"),
    ("quién fue la esposa de mi abuelo Villanueva", "rol-genealogia"),
    ("audita la seguridad de las llaves", "rol-auditor-max"),
    ("escribe un test pytest para esta función", "rol-aula"),
    ("cuánto gastamos en tokens este mes", "rol-vigia"),
    ("el servidor se cayó, revisa los logs", "rol-vigia"),
    ("dame un resumen escrito de lo que hicimos", "rol-escriba"),
]


def test_todo_rol_registrado_es_alcanzable_o_excluido_explicitamente():
    """Un rol registrado sin camino de enrutamiento es EL hueco del incidente."""
    huerfanos = []
    for rol, meta in _REGISTRO["roles"].items():
        if meta.get("enrutable", True):
            if not [e for e in meta.get("ejemplos", []) if tokenizar(e)]:
                huerfanos.append(f"{rol}: enrutable sin 'ejemplos' en el SSOT")
        elif rol != "rol-admin":
            huerfanos.append(f"{rol}: excluido del enrutamiento (solo rol-admin puede estarlo)")
    assert not huerfanos, "Roles sin camino de enrutamiento:\n" + "\n".join(huerfanos)


def test_rol_investigador_esta_cableado():
    assert "rol-investigador" in roles_enrutables(_REGISTRO)


def test_rol_fallback_es_enrutable_y_existe():
    fb = _REGISTRO["_enrutamiento"]["rol_fallback"]
    assert fb in roles_enrutables(_REGISTRO)


@pytest.mark.parametrize(("consulta", "esperado"), _GOLDEN)
def test_golden_enruta_por_significado(consulta, esperado):
    d = enrutar(consulta)
    assert d.rol == esperado, f"{consulta!r} -> {d.rol} ({d.metodo}, {d.confianza:.2f})"


def test_leave_one_out_cada_ejemplo_se_enruta_a_su_rol():
    """Generalizacion: un ejemplo retirado del indice debe seguir cayendo en su rol (piso de regresion >=45%)."""
    total = aciertos = 0
    fallos = []
    for rol, meta in roles_enrutables(_REGISTRO).items():
        for frase in meta.get("ejemplos", []):
            indice = IndiceSemantico(_REGISTRO, excluir=(rol, frase))
            d = enrutar(frase, registro=_REGISTRO, indice=indice)
            total += 1
            if d.rol == rol:
                aciertos += 1
            else:
                fallos.append(f"{rol}: {frase!r} -> {d.rol}")
    assert total > 0
    assert aciertos / total >= 0.45, f"LOO {aciertos}/{total}:\n" + "\n".join(fallos)


@pytest.mark.parametrize("ruido", ["hola", "xyzzy qwerty", "", "   ", "¿?"])
def test_ruido_cae_en_fallback_fail_closed(ruido):
    d = enrutar(ruido)
    assert d.metodo == METODO_FALLBACK
    assert d.rol == _REGISTRO["_enrutamiento"]["rol_fallback"]


def test_rol_admin_nunca_es_destino():
    """El orquestador no se despacha a si mismo (evita bucle de delegacion)."""
    for consulta, _ in _GOLDEN:
        assert enrutar(consulta).rol != "rol-admin"
    assert "rol-admin" not in roles_enrutables(_REGISTRO)


def test_decision_siempre_apunta_a_rol_registrado():
    for consulta, _ in _GOLDEN:
        d = enrutar(consulta)
        assert d.rol in _REGISTRO["roles"]
        assert d.metodo in {METODO_SEMANTICO, METODO_FALLBACK, METODO_CLASIFICADOR}


def test_clasificador_solo_elige_dentro_del_top_k():
    """Etapa 2 acotada: una salida fuera del conjunto cerrado se descarta (fail-closed)."""
    reg = json.loads(json.dumps(_REGISTRO))
    reg["_enrutamiento"]["umbral_confianza"] = 1.5  # inalcanzable: fuerza la etapa 2
    d = enrutar("investigar herramientas de IA", registro=reg, clasificador=lambda q, c, desc: "rol-admin")
    assert d.metodo == METODO_FALLBACK
    d = enrutar("investigar herramientas de IA", registro=reg, clasificador=lambda q, c, desc: c[0])
    assert d.metodo == METODO_CLASIFICADOR
    assert d.rol == "rol-investigador"


def test_clasificador_que_falla_no_rompe_el_ruteo():
    reg = json.loads(json.dumps(_REGISTRO))
    reg["_enrutamiento"]["umbral_confianza"] = 1.5

    def roto(q, c, d):
        raise TimeoutError("bionic caido")

    assert enrutar("hola", registro=reg, clasificador=roto).metodo == METODO_FALLBACK


def test_fallback_invalido_falla_cerrado():
    reg = json.loads(json.dumps(_REGISTRO))
    reg["_enrutamiento"]["rol_fallback"] = "rol-inexistente"
    with pytest.raises(enrutador.EnrutamientoError):
        enrutar("hola", registro=reg)


def test_sin_disparadores_de_palabra_clave_en_la_gobernanza():
    """Antipatron palabra=agente: prohibido reintroducir `triggers` en el router."""
    admin = (_RAIZ / "src" / "skills" / "rol-admin" / "SKILL.md").read_text(encoding="utf-8")
    reglas = (_RAIZ / ".clinerules").read_text(encoding="utf-8")
    assert '"triggers"' not in admin
    assert "--auto" in admin
    assert "--auto" in reglas
    assert "SIGNIFICADO" in reglas


def test_delegacion_auto_usa_el_enrutador_y_la_via_forzada(monkeypatch, capsys):
    """`--auto` infiere el rol por significado y despacha con el modelo de ESE rol."""
    capturado = {}

    def falso_lanzar(agent_id, task, **kw):
        capturado["agent_id"] = agent_id
        return {"agent_id": agent_id, "dry_run": True}

    monkeypatch.setattr(delegacion, "lanzar_agente_rol", falso_lanzar)
    rc = delegacion._main(["--auto", "--task", "investigar herramientas de IA", "--dry-run"])
    salida = json.loads(capsys.readouterr().out)
    assert rc == 0
    assert capturado["agent_id"] == "rol-investigador"
    assert salida["enrutamiento"]["rol"] == "rol-investigador"


def test_delegacion_exige_agent_o_auto():
    with pytest.raises(SystemExit):
        delegacion._main(["--task", "x"])
    with pytest.raises(SystemExit):
        delegacion._main(["--agent", "rol-aula", "--auto", "--task", "x"])

