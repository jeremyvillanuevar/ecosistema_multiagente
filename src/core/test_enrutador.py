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
    Decision,
    IndiceSemantico,
    dominios,
    enrutar,
    roles_enrutables,
    roles_solo_lectura,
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
        raise TimeoutError("llm caido")

    assert enrutar("hola", registro=reg, clasificador=roto).metodo == METODO_FALLBACK


def test_clasificador_llm_usa_agy_primero_y_respeta_conjunto_cerrado(monkeypatch):
    """Etapa 2 migrada: llama a `llamar_llm_agy_primero` y descarta salidas fuera del top-k."""
    from src.core import guardrails_llm

    assert not hasattr(enrutador, "clasificador_bionic")

    llamadas = []

    def falso_agy_primero(mensajes, **kwargs):
        llamadas.append({"mensajes": mensajes, "kwargs": kwargs})
        return {"content": "investigador-ia", "provider": "agy", "fallback_usado": False}

    monkeypatch.setattr(guardrails_llm, "llamar_llm_agy_primero", falso_agy_primero)

    reg = json.loads(json.dumps(_REGISTRO))
    reg["_enrutamiento"]["umbral_confianza"] = 1.5  # fuerza etapa 2
    d = enrutar("investigar herramientas de IA", registro=reg, clasificador=enrutador.clasificador_llm)
    assert len(llamadas) == 1
    assert llamadas[0]["kwargs"].get("timeout") == 30
    assert d.metodo == METODO_CLASIFICADOR
    assert d.rol == "investigador-ia"

    # Salida libre fuera del conjunto cerrado -> None -> fail-closed a rol_fallback.
    for respuesta_invalida in ("despachador", "rol-inventado", "ninguno"):
        monkeypatch.setattr(
            guardrails_llm,
            "llamar_llm_agy_primero",
            lambda m, r=respuesta_invalida, **kw: {"content": r, "provider": "agy", "fallback_usado": False},
        )
        d_fb = enrutar("investigar herramientas de IA", registro=reg, clasificador=enrutador.clasificador_llm)
        assert d_fb.metodo == METODO_FALLBACK
        assert d_fb.rol == _REGISTRO["_enrutamiento"]["rol_fallback"]

    # Salida ambigua con dos candidatos presentes -> clasificador_llm devuelve None.
    monkeypatch.setattr(
        guardrails_llm,
        "llamar_llm_agy_primero",
        lambda m, **kw: {"content": "investigador-ia o programador", "provider": "agy", "fallback_usado": False},
    )
    assert (
        enrutador.clasificador_llm(
            "consulta",
            ["investigador-ia", "programador"],
            {"investigador-ia": "ia", "programador": "codigo"},
        )
        is None
    )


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


# --- 26-dic-2026 (despacho 2b60d2dd): el empate sin margen se PREGUNTA, no se adivina --------

# Consulta literal del incidente (dictado de Jeremy, 11:33 hora de Lima).
_CONSULTA_EMPATE = (
    "Para inscribir en genealogia: nueva tradicion Edgardo Villanueva, el hijo de nuestro "
    "tio abuelo Mauro, era carnicero y compraba de Ate La Victoria bastante; B-129 como "
    "pendiente; Mauricio y Bruno si son hijos (RSP Privacy)"
)


def _registro_con_ratio(ratio: float) -> dict:
    """Copia del SSOT con otro `ratio_margen` (no toca el archivo sellado)."""
    reg = json.loads(json.dumps(_REGISTRO))
    reg["_enrutamiento"]["ratio_margen"] = ratio
    return reg


def test_el_dictado_del_26_dic_se_reconoce_como_trabajo_del_escritor():
    """Causa raiz corregida en el SSOT: el dictado de escritura ya no cae en el rol de lectura.

    Antes: `consulta-genealogia` 0.2693 vs `admin-genealogia` 0.1857 (margen 1.45) => semantico a
    un rol que NO escribe, sin pedir validacion. El defecto no era el umbral: era que el SSOT
    tenia el ejemplo de ESCRITURA ("agrega o corrige una persona en el arbol") colgado del rol de
    solo lectura, y ningun ejemplo de dictado en el rol escritor. Corregido el SSOT (ejemplos, no
    umbrales), el dictado va al escritor con margen y sin friccion.
    """
    d = enrutar(_CONSULTA_EMPATE)
    assert d.rol == "admin-genealogia"
    assert d.metodo == METODO_SEMANTICO
    assert d.requiere_validacion_usuario is False


def test_el_empate_sin_margen_se_marca_para_validacion():
    """Politica de empate intacta: sin margen suficiente se pregunta en vez de adivinar."""
    d = enrutar(_CONSULTA_EMPATE, registro=_registro_con_ratio(5.0))
    assert d.metodo == METODO_FALLBACK
    assert d.requiere_validacion_usuario is True
    assert d.propuesta is None  # sin propuesta alternativa: la propuesta es el top-1
    top, seg = d.ranking[0][1], d.ranking[1][1]
    assert top >= _REGISTRO["_enrutamiento"]["umbral_confianza"]  # NO es "confianza baja"
    assert top < 5.0 * seg  # es falta de MARGEN
    assert d.a_dict()["requiere_validacion_usuario"] is True


def test_el_ruido_no_pide_validacion_porque_no_hay_candidato():
    """Un saludo no tiene dos candidatos: no hay nada que preguntar, se mantiene fail-closed."""
    d = enrutar("hola")
    assert d.metodo == METODO_FALLBACK
    assert d.requiere_validacion_usuario is False


def test_intencion_clara_no_pide_validacion():
    d = enrutar("arregla el bug del enrutador")
    assert d.metodo == METODO_SEMANTICO
    assert d.requiere_validacion_usuario is False


def test_auto_con_empate_no_despacha_y_devuelve_la_pregunta(monkeypatch, capsys):
    """Ni `aviso_fallback` ni un despacho al rol de respaldo: se detiene y pregunta."""
    llamado = {"n": 0}

    def falso_lanzar(agent_id, task, **kw):
        llamado["n"] += 1
        return {"agent_id": agent_id, "dry_run": True}

    empate = Decision(
        "arquitecto-ecosistema",
        METODO_FALLBACK,
        0.2659,
        "empate sin margen; fail-closed a rol_fallback",
        requiere_validacion_usuario=True,
        ranking=[("admin-genealogia", 0.2659), ("consulta-genealogia", 0.2592)],
    )
    monkeypatch.setattr(enrutador, "enrutar", lambda consulta, **kw: empate)
    monkeypatch.setattr(delegacion, "lanzar_agente_rol", falso_lanzar)
    rc = delegacion._main(["--auto", "--task", _CONSULTA_EMPATE, "--dry-run"])
    capturado = capsys.readouterr()
    salida = json.loads(capturado.out)
    assert rc == delegacion.RC_REQUIERE_VALIDACION == 8
    assert llamado["n"] == 0, "un empate no debe gastar un despacho"
    assert salida["requiere_validacion_usuario"] is True
    assert salida["despacho"] == "omitido_por_validacion"
    assert salida["propuesta"] == "admin-genealogia"
    assert "admin-genealogia" in salida["pregunta"]
    assert "consulta-genealogia" in salida["pregunta"]
    assert "--agent" in salida["siguiente_paso"]
    assert "VALIDACION REQUERIDA" in capturado.err
    assert "AVISO: enrutamiento por fallback" not in capturado.err


def test_la_gobernanza_declara_la_validacion_del_usuario():
    """El orquestador debe saber que un empate se pregunta, no se reintenta."""
    admin = (_RAIZ / "src" / "skills" / "despachador" / "SKILL.md").read_text(encoding="utf-8")
    assert "requiere_validacion_usuario" in admin
    assert "Pregunta a Jeremy" in admin
    assert "omitido_por_validacion" in admin


# --- Regla de CAPACIDAD (26-dic-2026, despacho 2b60d2dd): un rol de SOLO LECTURA no recibe una
# --- orden de escritura por la puerta de atras --------------------------------------------------

# SSOT sintetico (no toca el archivo sellado): dos roles del MISMO dominio, uno de solo lectura.
_REG_CAPACIDAD = {
    "_enrutamiento": {
        "umbral_confianza": 0.10,
        "ratio_margen": 1.15,
        "rol_fallback": "lector",
        "top_k": 3,
    },
    "roles": {
        "lector": {
            "enrutable": True,
            "dominio": "datos",
            "solo_lectura": True,
            "descripcion": "consulta el arbol familiar completo y responde sin modificar",
            "ejemplos": ["consulta el arbol familiar completo y responde sin modificar"],
        },
        "escritor": {
            "enrutable": True,
            "dominio": "datos",
            "descripcion": "inscribe en el arbol la tradicion aprobada",
            "ejemplos": ["inscribe en el arbol la tradicion aprobada"],
        },
        "ajeno": {
            "enrutable": True,
            "dominio": "otro",
            "descripcion": "audita la arquitectura del sistema",
            "ejemplos": ["audita la arquitectura del sistema"],
        },
    },
}

# Consulta que gana por poco en el rol de lectura pero que pide, ademas, escribir.
_CONSULTA_ESCRITURA = "arbol familiar completo responde sin modificar; inscribe tradicion"


def test_el_ssot_declara_la_capacidad_de_los_roles_genealogicos():
    """Candado: quitar `solo_lectura`/`dominio` del SSOT reabre el agujero del incidente."""
    assert "consulta-genealogia" in roles_solo_lectura(_REGISTRO)
    assert "admin-genealogia" not in roles_solo_lectura(_REGISTRO)
    mapa = dominios(_REGISTRO)
    assert mapa["consulta-genealogia"] == mapa["admin-genealogia"] == "genealogia"


def test_el_rol_de_solo_lectura_no_recibe_la_orden_de_escritura_en_silencio():
    """Top-1 = rol de lectura y escritor del mismo dominio sobre el umbral => se pregunta."""
    d = enrutar(_CONSULTA_ESCRITURA, registro=_REG_CAPACIDAD)
    assert d.ranking[0][0] == "lector"
    assert d.requiere_validacion_usuario is True
    assert d.propuesta == "escritor"  # la propuesta NO es el top-1 (que no escribe)
    assert d.metodo == METODO_FALLBACK
    assert "solo lectura" in d.motivo
    from src.core.validacion_ruteo import payload_pausa

    pausa = payload_pausa(d)
    assert pausa["propuesta"] == "escritor"
    assert "SOLO LECTURA" in pausa["pregunta"]
    assert "escritor" in pausa["pregunta"]


def test_sin_escritor_del_mismo_dominio_el_rol_de_lectura_si_despacha():
    """El escritor de OTRO dominio no cuenta: una consulta de lectura normal no se frena."""
    reg = json.loads(json.dumps(_REG_CAPACIDAD))
    reg["roles"]["escritor"]["dominio"] = "otro"
    d = enrutar(_CONSULTA_ESCRITURA, registro=reg)
    assert d.rol == "lector"
    assert d.metodo == METODO_SEMANTICO
    assert d.requiere_validacion_usuario is False


def test_una_lectura_real_no_se_frena_por_la_regla_de_capacidad():
    """Preguntas de lectura del banco real siguen siendo `semantico` sin pedir validacion."""
    for consulta in (
        "quién fue el padre de María Rivera",
        "cuántos hijos tuvo Manuel Villanueva",
        "busca el acta de nacimiento de mi bisabuelo",
    ):
        d = enrutar(consulta)
        assert d.rol == "consulta-genealogia", consulta
        assert d.metodo == METODO_SEMANTICO, consulta
        assert d.requiere_validacion_usuario is False, consulta


