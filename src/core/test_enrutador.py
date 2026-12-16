"""Candado de regresion del ENRUTAMIENTO DINAMICO intencion -> rol.

Incidente: `investigador-ia` estaba registrado pero ninguna gobernanza enruta hacia el, y
el router solo tenia `triggers` de palabra clave de genealogia => el orquestador respondio
por su cuenta. Estos tests cierran el hueco de forma estructural:
    1. Paridad SSOT: todo rol registrado es ALCANZABLE (enrutable con ejemplos) o esta
       excluido explicitamente (`enrutable: false`). Un rol nuevo sin ejemplos rompe el CI.
    2. Golden set por significado (frases NO copiadas de los ejemplos del SSOT).
    3. Leave-one-out: cada ejemplo, retirado del indice, se sigue enrutando a su rol.
    4. Fail-closed: ruido => rol_fallback; el clasificador solo elige dentro del top-k.
    5. Anti-antipatron: ni `.clinerules` ni despachador/SKILL.md reintroducen `triggers`.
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
    ("revisa optimizaciones del sistema multiagente", "arquitecto-ecosistema"),
    # Frase real del dictamen session_1796589024471_3iomt: la gobernanza de modelos es
    # arquitectura, NO documentación (antes caía en documentador por ruido léxico).
    ("disculpa cambia todos los modelos a que usen deep seek 4.1 flash por favor", "arquitecto-ecosistema"),
    ("cambia la configuración de modelos de todos los roles y su gobernanza", "arquitecto-ecosistema"),
    ("investigar herramientas de IA", "investigador-ia"),
    ("evalúa si LangGraph conviene como framework de agentes", "investigador-ia"),
    ("qué modelos LLM salieron este mes y cuál conviene", "investigador-ia"),
    ("busca nuevos frameworks de IA que podamos usar", "investigador-ia"),
    ("Hermes agent vale la pena para nosotros", "investigador-ia"),
    ("mejora el rendimiento de nuestro sistema de agentes", "arquitecto-ecosistema"),
    ("reduce la deuda técnica del repositorio", "arquitecto-ecosistema"),
    ("revisa el rol genealogía", "arquitecto-ecosistema"),  # meta-consulta: NO es dominio genealogico
    ("quién fue el padre de María Rivera", "consulta-genealogia"),
    ("quién fue la esposa de mi abuelo Villanueva", "consulta-genealogia"),
    ("audita la seguridad de las llaves", "arquitecto-ecosistema"),
    ("escribe un test pytest para esta función", "programador"),
    ("cuánto gastamos en tokens este mes", "control-costos"),
    ("el servidor se cayó, revisa los logs", "control-costos"),
    ("dame un resumen escrito de lo que hicimos", "documentador"),
]


def test_todo_rol_registrado_es_alcanzable_o_excluido_explicitamente():
    """Un rol registrado sin camino de enrutamiento es EL hueco del incidente."""
    huerfanos = []
    for rol, meta in _REGISTRO["roles"].items():
        if meta.get("enrutable", True):
            if not [e for e in meta.get("ejemplos", []) if tokenizar(e)]:
                huerfanos.append(f"{rol}: enrutable sin 'ejemplos' en el SSOT")
        elif rol != "despachador":
            huerfanos.append(f"{rol}: excluido del enrutamiento (solo despachador puede estarlo)")
    assert not huerfanos, "Roles sin camino de enrutamiento:\n" + "\n".join(huerfanos)


def test_rol_investigador_esta_cableado():
    assert "investigador-ia" in roles_enrutables(_REGISTRO)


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
        assert enrutar(consulta).rol != "despachador"
    assert "despachador" not in roles_enrutables(_REGISTRO)


def test_decision_siempre_apunta_a_rol_registrado():
    for consulta, _ in _GOLDEN:
        d = enrutar(consulta)
        assert d.rol in _REGISTRO["roles"]
        assert d.metodo in {METODO_SEMANTICO, METODO_FALLBACK, METODO_CLASIFICADOR}


def test_clasificador_solo_elige_dentro_del_top_k():
    """Etapa 2 acotada: una salida fuera del conjunto cerrado se descarta (fail-closed)."""
    reg = json.loads(json.dumps(_REGISTRO))
    reg["_enrutamiento"]["umbral_confianza"] = 1.5  # inalcanzable: fuerza la etapa 2
    d = enrutar("investigar herramientas de IA", registro=reg, clasificador=lambda q, c, desc: "despachador")
    assert d.metodo == METODO_FALLBACK
    d = enrutar("investigar herramientas de IA", registro=reg, clasificador=lambda q, c, desc: c[0])
    assert d.metodo == METODO_CLASIFICADOR
    assert d.rol == "investigador-ia"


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
    admin = (_RAIZ / "src" / "skills" / "despachador" / "SKILL.md").read_text(encoding="utf-8")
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
    assert capturado["agent_id"] == "investigador-ia"
    assert salida["enrutamiento"]["rol"] == "investigador-ia"


def test_delegacion_exige_agent_o_auto():
    with pytest.raises(SystemExit):
        delegacion._main(["--task", "x"])
    with pytest.raises(SystemExit):
        delegacion._main(["--agent", "programador", "--auto", "--task", "x"])


# --- B3 (hallazgo H-3): el fallback del `--auto` debe ser VISIBLE, no silencioso ----------


def _lanzar_falso(monkeypatch):
    def falso_lanzar(agent_id, task, **kw):
        return {"agent_id": agent_id, "dry_run": True}

    monkeypatch.setattr(delegacion, "lanzar_agente_rol", falso_lanzar)


def test_auto_con_fallback_avisa_en_stderr_y_en_el_json(monkeypatch, capsys):
    """Un saludo no tiene intencion: aviso explicito en stderr y `aviso_fallback` en el JSON."""
    _lanzar_falso(monkeypatch)
    rc = delegacion._main(["--auto", "--task", "hola", "--dry-run"])
    capturado = capsys.readouterr()
    salida = json.loads(capturado.out)
    assert rc == 0
    assert "AVISO: enrutamiento por fallback" in capturado.err
    assert salida["aviso_fallback"] is True
    assert salida["enrutamiento"]["metodo"] == METODO_FALLBACK
    assert salida["enrutamiento"]["rol"] == _REGISTRO["_enrutamiento"]["rol_fallback"]


def test_auto_con_intencion_clara_no_avisa(monkeypatch, capsys):
    """Sin fallback no aparece ni el aviso ni la clave: no se degrada el despacho normal."""
    _lanzar_falso(monkeypatch)
    rc = delegacion._main(["--auto", "--task", "arregla el bug del enrutador", "--dry-run"])
    capturado = capsys.readouterr()
    salida = json.loads(capturado.out)
    assert rc == 0
    assert "AVISO: enrutamiento por fallback" not in capturado.err
    assert "aviso_fallback" not in salida
    assert salida["enrutamiento"]["metodo"] == METODO_SEMANTICO


def test_la_gobernanza_exige_declarar_el_fallback_visible():
    admin = (_RAIZ / "src" / "skills" / "despachador" / "SKILL.md").read_text(encoding="utf-8")
    reglas = (_RAIZ / ".clinerules").read_text(encoding="utf-8")
    for texto in (admin, reglas):
        assert "aviso_fallback" in texto
        assert "Fallback visible" in texto


# --- S2.32: el ruido conversacional no puede decidir el rol -------------------------------

# Consultas abiertas reales (orden 6 del buzon: «disculpa una consulta puedes hacer un sistema»).
# La cortesia y el meta-lenguaje («disculpa», «consulta», «puedes») no son intencion de rol.
_CONVERSACIONAL = [
    "disculpa una consulta puedes hacer un sistema",
    "oye, una consulta sobre el sistema de despacho",
    "disculpa, me puedes revisar el sistema multiagente",
]


@pytest.mark.parametrize("consulta", _CONVERSACIONAL)
def test_el_ruido_conversacional_no_gana_el_ruteo(consulta):
    """Antes empataban «consulta»/«consumo» (raiz `consu`) y caia en fallback sin necesidad."""
    d = enrutar(consulta)
    assert d.rol == "arquitecto-ecosistema", f"{consulta!r} -> {d.rol} ({d.metodo})"
    assert d.metodo != METODO_FALLBACK, f"{consulta!r} cayo en fallback"


def test_el_meta_lenguaje_no_aporta_al_vector_de_la_consulta():
    """`disculpa`, `consulta` y `puedes` son ruido: no quedan raices de la consulta."""
    assert tokenizar("disculpa una consulta puedes hacer un sistema") == ["hacer", "siste"]


def test_la_cortesia_no_cambia_el_rol_de_una_consulta_con_intencion():
    """Con intencion clara, el ruido conversacional no altera el destino."""
    for consulta, esperado in (
        ("disculpa, revisa los costos de la API", "control-costos"),
        ("oye, arregla el bug del enrutador", "programador"),
        ("por favor, busca el acta de nacimiento de mi bisabuelo", "consulta-genealogia"),
    ):
        assert enrutar(consulta).rol == esperado, consulta


