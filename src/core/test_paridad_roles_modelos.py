"""Auditoria automatica de paridad de modelos por rol (candado de regresion).

Nombre del fallo del incidente session_1796575531144_tdfnn: el consulta-genealogia fue
despachado con un modelo HEREDADO (deepseek/deepseek-v4.1-flash) en vez del DECLARADO
(google/gemini-3.5-flash-lite), y nadie lo verifico de forma automatica.

Este archivo convierte esa verificacion manual en un candado permanente:
    1. Paridad  SKILL.md  <->  config_roles_modelos.json  (el espejo no puede derivar).
    2. Cobertura: todo modelo declarado por rol debe estar en la allowlist del guardrail LLM.
    3. Coherencia: ninguna SKILL.md puede ORDENAR despachar con `team_run_task`
       (el runtime de equipos hereda el modelo del padre y no puede fijar el del rol).

Patron de auditoria: candado de invariantes de configuracion (config-drift / SSOT
parity test). Es el paso que el arquitecto verifico a mano y ahora queda automatizado.
"""

import json
import re
from pathlib import Path

from src.core.gate_modelos import modelo_declarado

_RAIZ_REPO = Path(__file__).resolve().parents[2]
_SKILLS_DIR = _RAIZ_REPO / "src" / "skills"
_CONFIG_ROLES = _RAIZ_REPO / "src" / "core" / "config_roles_modelos.json"
_CONFIG_GUARDRAILS = _RAIZ_REPO / "src" / "core" / "config_guardrails_llm.json"
_REGISTRO_ROLES_MD = _RAIZ_REPO / "shared" / "REGISTRO_ROLES.md"

# Formato esperado en cada SKILL.md:  - **Modelo:** `openrouter/deepseek/deepseek-v4.1-flash`
_PATRON_MODELO = re.compile(r"-\s*\*\*Modelo:\*\*\s*`(?P<ref>[^`]+)`")
_PATRON_PRIORIDAD = re.compile(r"-\s*\*\*Prioridad:\*\*\s*`(?P<prio>[^`]+)`")
# ID de rol en la 1.ª columna de la tabla de REGISTRO_ROLES.md: | `consulta-genealogia` | ... |
_PATRON_ROL = re.compile(r"^\|\s*`(?P<rol>[a-z][a-z0-9-]+)`\s*\|", re.MULTILINE)


def _skills():
    """Mapa {rol: contenido de su SKILL.md} para cada skill descubierta."""
    return {
        p.parent.name: p.read_text(encoding="utf-8")
        for p in sorted(_SKILLS_DIR.glob("*/SKILL.md"))
    }


def _roles_registrados():
    with open(_CONFIG_ROLES, "r", encoding="utf-8") as f:
        return set(json.load(f)["roles"])


def _catalogo_guardrails():
    with open(_CONFIG_GUARDRAILS, "r", encoding="utf-8") as f:
        return json.load(f)["modelos"]


def test_skills_y_registro_estan_alineados():
    """No puede haber un SKILL.md sin entrada en el registro (ni al reves)."""
    con_skill = set(_skills())
    registrados = _roles_registrados()
    assert con_skill == registrados, (
        f"Solo en skills: {sorted(con_skill - registrados)} | "
        f"Solo en registro: {sorted(registrados - con_skill)}"
    )


def test_paridad_modelo_skill_vs_registro():
    """El modelo/prioridad declarado en cada SKILL.md debe coincidir con el registro."""
    fallos = []
    for rol, texto in _skills().items():
        declarado = modelo_declarado(rol)
        assert declarado is not None, f"'{rol}' sin entrada en config_roles_modelos.json"
        prov_dec, mod_dec, prio_dec = declarado

        coincide_modelo = _PATRON_MODELO.search(texto)
        assert coincide_modelo, f"SKILL.md de '{rol}' no declara '- **Modelo:** `...`'"
        prov_skill, _, mod_skill = coincide_modelo.group("ref").partition("/")

        coincide_prio = _PATRON_PRIORIDAD.search(texto)
        prio_skill = coincide_prio.group("prio") if coincide_prio else None

        if (prov_skill, mod_skill) != (prov_dec, mod_dec):
            fallos.append(f"{rol}: skill={prov_skill}/{mod_skill} registro={prov_dec}/{mod_dec}")
        if prio_skill != prio_dec:
            fallos.append(f"{rol}: prioridad skill={prio_skill} registro={prio_dec}")
    assert not fallos, "Paridad SKILL.md <-> config_roles_modelos.json rota:\n" + "\n".join(fallos)


def test_todo_modelo_de_rol_esta_en_la_allowlist_del_guardrail():
    """Todo modelo declarado por un rol debe ser invocable (allowlist fail-closed)."""
    catalogo = _catalogo_guardrails()
    faltantes = []
    for rol in _skills():
        declarado = modelo_declarado(rol)
        if declarado is None:
            continue
        _prov, mod, _prio = declarado
        if mod not in catalogo:
            faltantes.append(f"{rol} -> {mod}")
    assert not faltantes, (
        "Modelos declarados por rol ausentes de config_guardrails_llm.json "
        "(el guardrail los bloquearia fail-closed):\n" + "\n".join(faltantes)
    )


def test_ninguna_skill_ordena_despachar_con_team_run_task():
    """El runtime de equipos HEREDA el modelo del padre: no puede fijar el del rol."""
    infractores = []
    for rol, texto in _skills().items():
        for linea in texto.splitlines():
            if "team_run_task" in linea and "PROHIBIDO" not in linea:
                infractores.append(f"{rol}: {linea.strip()}")
    assert not infractores, (
        "SKILL.md que ordenan despachar con team_run_task (hereda el modelo del padre); "
        "usar `python -m src.core.delegacion --agent <rol> --task ...`:\n"
        + "\n".join(infractores)
    )


def test_registro_roles_md_cubre_todos_los_roles():
    """shared/REGISTRO_ROLES.md no puede derivar (drift) del registro de modelos.

    Antes fallaba en silencio: el .md listaba 7 roles mientras existian 9 SKILL.md.
    Este candado cierra ese punto ciego (config-drift / SSOT parity).
    """
    contenido = _REGISTRO_ROLES_MD.read_text(encoding="utf-8")
    en_md = set(_PATRON_ROL.findall(contenido))
    registrados = _roles_registrados()
    assert en_md == registrados, (
        f"Solo en REGISTRO_ROLES.md: {sorted(en_md - registrados)} | "
        f"Solo en config_roles_modelos.json: {sorted(registrados - en_md)}"
    )


def test_registro_roles_md_coincide_con_el_ssot():
    """REGISTRO_ROLES.md debe ser EXACTAMENTE lo que genera el SSOT (artefacto derivado)."""
    from src.core.gen_registro_roles import _normalizar, render

    actual = _REGISTRO_ROLES_MD.read_text(encoding="utf-8")
    assert _normalizar(actual) == _normalizar(render()), (
        "shared/REGISTRO_ROLES.md esta desactualizado respecto a config_roles_modelos.json. "
        "Regenerar: python -m src.core.gen_registro_roles"
    )


def test_clinerules_marca_agentes_hoja_como_terminal():
    """La regla de enrutamiento vive en .clinerules (alcance workspace): debe ser SOLO nivel raiz.

    Si un hijo hereda la regla sin esta salvaguarda, puede re-delegar => spawn storm.
    """
    reglas = (_RAIZ_REPO / ".clinerules").read_text(encoding="utf-8")
    assert "TERMINAL" in reglas
    assert "PROHIBIDO re-delegar" in reglas


# ---------------------------------------------------------------------------------------------
# S2.26 (H-13, Bloque E2): el SSOT es el UNICO registro canonico de modelos.
#
# Los nombres muertos se arman por partes para que este archivo no se autodetecte como infractor
# (mismo patron que src/core/test_docs_vigentes.py).
# ---------------------------------------------------------------------------------------------

_NOMBRE_MUERTO = "config_" + "modelos.json"
_CLAVE_MUERTA = "_priori" + "dades"
_CONFIG_RADAR = _RAIZ_REPO / "src" / "systems" / "radar" / "config_radar.json"


def _registro() -> dict:
    """SSOT de modelos leido por su lector canonico (`roles_repo.cargar_config_roles`)."""
    from src.core.roles_repo import cargar_config_roles

    return cargar_config_roles()


def _lineas_de_codigo(texto: str) -> list:
    """Lineas de un `.py` que son CODIGO: sin comentarios ni docstrings.

    La documentacion SI puede explicar que el registro duplicado se elimino (es historica);
    lo que no puede volver es una referencia ejecutable al archivo muerto.
    """
    import ast

    lineas = texto.splitlines()
    try:
        arbol = ast.parse(texto)
    except SyntaxError:
        arbol = None
    if arbol is not None:
        for nodo in ast.walk(arbol):
            cuerpo = getattr(nodo, "body", None)
            if not isinstance(cuerpo, list) or not cuerpo:
                continue
            primero = cuerpo[0]
            valor = getattr(primero, "value", None)
            if isinstance(primero, ast.Expr) and isinstance(valor, ast.Constant) and isinstance(valor.value, str):
                for i in range(primero.lineno - 1, primero.end_lineno):
                    lineas[i] = ""
    return [
        (numero, linea)
        for numero, linea in enumerate(lineas, start=1)
        if linea.strip() and not linea.lstrip().startswith("#")
    ]


def test_todo_modelo_del_ssot_y_de_los_tiers_esta_en_la_allowlist():
    """Fail-closed: un modelo declarado fuera de la allowlist se bloquearia en runtime."""
    registro = _registro()
    catalogo = _catalogo_guardrails()

    declarados = {f"rol:{rol}": (dato["provider"], dato["model"]) for rol, dato in registro["roles"].items()}
    declarados.update({f"tier:{tier}": (dato["provider"], dato["model"]) for tier, dato in registro["_tiers"].items()})

    faltantes = [f"{origen} -> {model}" for origen, (_prov, model) in declarados.items() if model not in catalogo]
    assert not faltantes, (
        "Modelos del SSOT (roles y `_tiers`) ausentes de la allowlist config_guardrails_llm.json "
        "(el guardrail los bloquearia fail-closed):\n" + "\n".join(faltantes)
    )

    incoherentes = [
        f"{origen}: {model} declarado={prov} allowlist={catalogo[model]}"
        for origen, (prov, model) in declarados.items()
        if model in catalogo and catalogo[model] != prov
    ]
    assert not incoherentes, (
        "Provider del SSOT distinto del declarado en la allowlist:\n" + "\n".join(incoherentes)
    )


def test_modelo_del_radar_esta_en_la_allowlist_y_tiene_precio():
    """El radar declara su modelo y sus precios en su propio config: ambos deben ser validos."""
    with open(_CONFIG_RADAR, "r", encoding="utf-8") as f:
        radar = json.load(f)

    catalogo = _catalogo_guardrails()
    assert radar["modelo"] in catalogo, (
        f"El modelo del radar ({radar['modelo']}) no esta en config_guardrails_llm.json: "
        "el guardrail lo bloquearia fail-closed."
    )

    precios = radar["precios_usd_por_millon"]
    for clave in ("input", "output", "cache"):
        assert clave in precios, f"config_radar.json no declara el precio '{clave}'"
        assert precios[clave] > 0, f"Precio '{clave}' del radar no es positivo: {precios[clave]}"



def test_los_tiers_no_cambiaron_y_el_guardrail_deriva_del_ssot():
    """Candado de E2: los tiers son los mismos de antes y el guardrail los DERIVA del SSOT."""
    from src.core import guardrails_llm

    tiers = _registro()["_tiers"]
    assert {t: (c["provider"], c["model"]) for t, c in tiers.items()} == {
        "low": ("openrouter", "deepseek/deepseek-v4.1-flash"),
        "mid": ("openrouter", "deepseek/deepseek-v4.1-flash"),
        "max": ("openrouter", "deepseek/deepseek-v4.1-flash"),
    }, f"Los tiers de compatibilidad cambiaron (S2.26 no cambia ningun modelo): {tiers}"

    assert guardrails_llm.CONFIG_MODELOS == tiers, (
        "guardrails_llm.CONFIG_MODELOS dejo de derivar del SSOT: "
        f"{guardrails_llm.CONFIG_MODELOS} != {tiers}"
    )


def test_el_mapa_de_modelos_por_rol_no_cambio():
    """Candado de E2: los 8 roles conservan exactamente el provider/model de hoy."""
    esperado = {
        "despachador": ("openrouter", "@preset/ejecutor-cohere-fp8"),
        "arquitecto-ecosistema": ("openrouter", "@preset/ejecutor-cohere-fp8"),
        "programador": ("openrouter", "@preset/ejecutor-cohere-fp8"),
        "documentador": ("openrouter", "@preset/ejecutor-cohere-fp8"),
        "investigador-ia": ("openrouter", "@preset/ejecutor-cohere-fp8"),
        "control-costos": ("openrouter", "@preset/ejecutor-cohere-fp8"),
        "consulta-genealogia": ("openrouter", "deepseek/deepseek-v4.1-flash"),
        "asistente-escritorio": ("deepseek", "deepseek-flash"),
    }
    actual = {rol: (dato["provider"], dato["model"]) for rol, dato in _registro()["roles"].items()}
    assert actual == esperado, f"Cambio el modelo efectivo de algun rol: {actual}"


def test_el_registro_duplicado_ya_no_existe():
    """`config_modelos.json` se elimino en S2.26 y no puede volver (ni su clave muerta)."""
    assert not (_RAIZ_REPO / "src" / "core" / _NOMBRE_MUERTO).exists(), (
        f"El registro duplicado {_NOMBRE_MUERTO} reaparecio en src/core/"
    )

    infractores = []
    for carpeta in ("src", "tests"):
        for ruta in sorted((_RAIZ_REPO / carpeta).rglob("*.py")):
            texto = ruta.read_text(encoding="utf-8", errors="ignore")
            for numero, linea in _lineas_de_codigo(texto):
                if _NOMBRE_MUERTO in linea:
                    infractores.append(f"{ruta.relative_to(_RAIZ_REPO)}:{numero}")
    assert not infractores, (
        f"Modulos que vuelven a referenciar {_NOMBRE_MUERTO} (el SSOT es el unico registro):\n"
        + "\n".join(infractores)
    )

    assert _CLAVE_MUERTA not in _registro(), (
        f"El bloque muerto '{_CLAVE_MUERTA}' reaparecio en config_roles_modelos.json"
    )

