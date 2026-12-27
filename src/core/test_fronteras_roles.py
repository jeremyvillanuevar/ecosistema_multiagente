"""Candado de la MATRIZ DE COMPETENCIAS entre roles (quien escribe que) y de su cumplimiento duro.

Hecho que lo dispara (Jeremy, 26-dic-2026): el trabajo de PROGRAMACION de dos encargos lo hizo
`admin-genealogia` (commits `4773b46` y `61c3f3f` sobre `herramientas_datos/*.py` y sus pruebas)
porque ninguna regla impedia a un rol editar codigo de un repo que no es el suyo. La matriz vive
en el SSOT (`escribe_en`/`no_escribe_en` por rol) y este archivo la vigila en tres capas:

    1. Coherencia de la matriz (`fronteras_roles.problemas`).
    2. Guard del EJECUTOR: el hook `PreToolUse` bloquea la edicion fuera de frontera y NOMBRA el
       rol correcto (editor, `apply_patch` y escrituras de shell), sin falsos positivos.
    3. Regla del ENRUTADOR: una orden de ESCRITURA sobre rutas ajenas no se despacha; se pide
       validacion y se propone el rol capaz.
"""

from pathlib import Path

import pytest

from src.core import barrera_comandos, enrutador, fronteras_roles
from src.core.cortacircuito import entorno_hijo
from src.core.enrutador import METODO_FALLBACK, enrutar
from src.core.fronteras_roles import (
    ENV_ROL,
    REGLA_FRONTERA,
    evaluar_escritura,
    frontera,
    fronteras,
    propietarios,
    rutas_mencionadas,
)

_RAIZ = Path(__file__).resolve().parents[2]

# Ruta REAL del incidente (herramientas_datos es CODIGO, no datos): solo se usa como texto.
_CODIGO_GENEALOGIA = r"C:\Proyectos\genealogia-familiar\herramientas_datos\aplicar_parche_ged.py"
_DATOS_GENEALOGIA = r"C:\Proyectos\genealogia-familiar\arbol_Villanueva_Rivera.ged"


# --------------------------------------------------------------------- 1. matriz coherente


def test_la_matriz_del_ssot_es_coherente():
    assert fronteras_roles.problemas() == [], (
        "La matriz de fronteras del SSOT es incoherente: " + "; ".join(fronteras_roles.problemas())
    )


def test_todo_rol_del_ssot_declara_su_frontera():
    """Un rol nuevo sin `escribe_en`/`solo_lectura` es un hueco: nadie sabe que puede escribir."""
    sin_frontera = [rol for rol, f in fronteras().items() if not f.escribe_en and not f.solo_lectura]
    assert sin_frontera == []


def test_solo_el_arquitecto_escribe_el_ssot_y_su_sello():
    for ruta in ("src/core/config_roles_modelos.json", "src/core/ssot_gobernanza.json"):
        assert propietarios(ruta) == ["arquitecto-ecosistema"], ruta


def test_la_base_de_datos_no_la_escribe_ningun_rol():
    """Limite inmutable: `shared/db/` no se toca desde ningun rol."""
    for rol in fronteras():
        bloquear, _regla, _motivo = evaluar_escritura(rol, "shared/db/genealogia.sqlite3")
        assert bloquear, f"{rol} podria escribir en shared/db/"


# ------------------------------------------------------- 2. fronteras positivas (sin falso+)


@pytest.mark.parametrize(
    ("rol", "ruta"),
    [
        ("admin-genealogia", _DATOS_GENEALOGIA),
        ("admin-genealogia", r"C:\Proyectos\genealogia-familiar\BACKLOG_MAESTRO.csv"),
        ("programador", _CODIGO_GENEALOGIA),
        ("programador", "src/core/enrutador.py"),
        ("programador", "scripts/push_semana2.ps1"),
        ("programador", "docs/bitacora_cline/43_matriz_roles.md"),
        ("arquitecto-ecosistema", "src/core/config_roles_modelos.json"),
        ("arquitecto-ecosistema", ".clinerules"),
        ("arquitecto-ecosistema", "src/skills/programador/SKILL.md"),
        # Las NORMAS de un skill tambien son gobernanza: sin este caso, GUARDRAILS.md no tenia
        # dueno (`propietarios() == []`) y cualquier rol podia editarlo (26-dic-2026).
        ("arquitecto-ecosistema", "src/skills/consulta-genealogia/GUARDRAILS.md"),
        ("arquitecto-ecosistema", "docs/memoria/decisiones.md"),
        ("documentador", "docs/runbooks/02_aplicar_parche_ged.md"),
        ("documentador", "shared/GLOSARIO_MULTIAGENTE.md"),
        ("control-costos", "docs/auditorias/2026-12-26_matriz.md"),
        ("control-costos", "src/systems/radar/reportes/2026-12-26_x.md"),
        ("investigador-ia", "docs/investigacion/agentes.md"),
        ("despachador", "docs/archivo_despachos.md"),
        ("consulta-genealogia", "logs/consulta_genealogia.out.json"),
    ],
)
def test_rutas_legitimas_de_cada_rol_no_se_bloquean(rol, ruta):
    bloquear, regla, motivo = evaluar_escritura(rol, ruta)
    assert not bloquear, f"falso positivo: {rol} -> {ruta} ({regla}: {motivo})"


# ------------------------------------------------------ 3. fronteras negativas (el incidente)


@pytest.mark.parametrize(
    ("rol", "ruta", "capaz"),
    [
        # El caso concreto del 26-dic-2026: el rol de DATOS editando CODIGO del repo de genealogia.
        ("admin-genealogia", _CODIGO_GENEALOGIA, "programador"),
        (
            "admin-genealogia",
            r"C:\Proyectos\genealogia-familiar\herramientas_datos\validar.py",
            "programador",
        ),
        (
            "admin-genealogia",
            r"C:\Proyectos\genealogia-familiar\tests\test_parche_ged.py",
            "programador",
        ),
        # Y el reves: el programador no escribe los DATOS ni la gobernanza.
        ("programador", _DATOS_GENEALOGIA, "admin-genealogia"),
        ("programador", "src/core/config_roles_modelos.json", "arquitecto-ecosistema"),
        ("programador", ".clinerules", "arquitecto-ecosistema"),
        ("programador", "docs/memoria/decisiones.md", "arquitecto-ecosistema"),
        # Una NORMA de skill (G1: sin FamilySearch) no la edita quien implementa codigo.
        ("programador", "src/skills/consulta-genealogia/GUARDRAILS.md", "arquitecto-ecosistema"),
        # Un rol de solo lectura no escribe NADA de su dominio.
        ("consulta-genealogia", _DATOS_GENEALOGIA, "admin-genealogia"),
        ("consulta-genealogia", "src/core/enrutador.py", "arquitecto-ecosistema"),
        # La documentacion tiene un solo escritor.
        ("documentador", "docs/memoria/decisiones.md", "arquitecto-ecosistema"),
        ("control-costos", "docs/runbooks/02_aplicar_parche_ged.md", "documentador"),
        ("investigador-ia", "src/systems/radar/radar.py", "programador"),
    ],
)
def test_edicion_fuera_de_frontera_se_bloquea_y_nombra_el_rol_correcto(rol, ruta, capaz):
    bloquear, regla, motivo = evaluar_escritura(rol, ruta)
    assert bloquear, f"{rol} pudo escribir en {ruta}"
    assert regla == REGLA_FRONTERA
    assert f"el rol correcto es '{capaz}'" in motivo, motivo


def test_la_prohibicion_explicita_gana_sobre_una_concesion_amplia():
    """`documentador` cubre `docs/**` pero tiene PROHIBIDO `docs/memoria/**`."""
    f = frontera("documentador")
    assert f is not None
    assert any(fronteras_roles.coincide("docs/**", patron) for patron in f.escribe_en)
    assert evaluar_escritura("documentador", "docs/memoria/INDICE.md")[0] is True


# ------------------------------------------------- 4. guard del EJECUTOR (hook PreToolUse)


def _payload_editor(ruta: str) -> dict:
    return {"tool_call": {"name": "editor", "input": {"command": "str_replace", "path": ruta}}}


def test_el_hook_bloquea_el_editor_fuera_de_frontera_y_nombra_el_rol(monkeypatch, tmp_path):
    monkeypatch.setenv(ENV_ROL, "admin-genealogia")
    ruta = tmp_path / "herramientas_datos" / "aplicar_parche_ged.py"
    bloquear, regla, motivo = barrera_comandos.evaluar(_payload_editor(str(ruta)), raiz_repo=_RAIZ)
    assert bloquear is True
    assert regla == REGLA_FRONTERA
    assert "el rol correcto es 'programador'" in motivo


def test_el_hook_deja_pasar_la_edicion_legitima_del_rol(monkeypatch, tmp_path):
    monkeypatch.setenv(ENV_ROL, "programador")
    ruta = tmp_path / "herramientas_datos" / "aplicar_parche_ged.py"
    assert barrera_comandos.evaluar(_payload_editor(str(ruta)), raiz_repo=_RAIZ)[0] is False


def test_el_hook_bloquea_apply_patch_fuera_de_frontera(monkeypatch):
    monkeypatch.setenv(ENV_ROL, "programador")
    parche = "*** Begin Patch\n*** Update File: src/core/config_roles_modelos.json\n@@\n- x\n+ y\n*** End Patch"
    payload = {"tool_call": {"name": "apply_patch", "input": {"input": parche}}}
    bloquear, regla, motivo = barrera_comandos.evaluar(payload, raiz_repo=_RAIZ)
    assert bloquear is True
    assert regla == REGLA_FRONTERA
    assert "el rol correcto es 'arquitecto-ecosistema'" in motivo


def test_el_hook_bloquea_la_escritura_por_shell_que_esquiva_el_editor(monkeypatch):
    """Sin esto, un rol saltaria su frontera con `Set-Content` en vez del editor."""
    monkeypatch.setenv(ENV_ROL, "admin-genealogia")
    payload = {
        "tool_call": {
            "name": "run_commands",
            "input": {"commands": ["Set-Content -Path herramientas_datos/validar.py -Value 'x'"]},
        }
    }
    bloquear, regla, motivo = barrera_comandos.evaluar(payload, raiz_repo=_RAIZ)
    assert bloquear is True
    assert regla == REGLA_FRONTERA
    assert "programador" in motivo


def test_el_hook_no_bloquea_la_evidencia_en_logs(monkeypatch):
    monkeypatch.setenv(ENV_ROL, "admin-genealogia")
    payload = {
        "tool_call": {
            "name": "run_commands",
            "input": {"commands": ["& .venv\\Scripts\\python.exe -m pytest -q > logs\\pytest.out.txt"]},
        }
    }
    assert barrera_comandos.evaluar(payload, raiz_repo=_RAIZ)[0] is False


def test_el_rol_del_hijo_se_publica_en_el_entorno(monkeypatch):
    """Sin `ECOSISTEMA_ROL_ACTUAL` el hook no puede atribuir la edicion a ningun rol."""
    monkeypatch.delenv(ENV_ROL, raising=False)
    assert entorno_hijo(0, rol="admin-genealogia")[ENV_ROL] == "admin-genealogia"
    assert ENV_ROL not in entorno_hijo(0)


# ---------------------------------------------- 5. regla del ENRUTADOR (antes de despachar)


def test_rutas_mencionadas_solo_ve_archivos():
    assert rutas_mencionadas("modifica src/core/enrutador.py y pasa ruff") == ["src/core/enrutador.py"]
    # Una CARPETA no basta para decidir propiedad: es ambigua entre varios roles.
    assert rutas_mencionadas("trabaja en src/core y en GEDCOM 5.5.1") == []


def test_orden_de_escritura_sobre_codigo_ajeno_no_se_despacha_y_propone_el_rol_capaz():
    """El caso del 26-dic: un cambio de CODIGO de genealogia no va al rol de DATOS."""
    decision = enrutar(
        "modifica herramientas_datos/aplicar_parche_ged.py para que acepte el nuevo parche"
    )
    assert decision.metodo == METODO_FALLBACK
    assert decision.requiere_validacion_usuario is True
    assert decision.propuesta == "programador"


def test_orden_de_escritura_sobre_datos_propios_se_despacha_sin_preguntar():
    decision = enrutar("aplica al arbol el parche genealogico que ya aprobé")
    assert decision.rol == "admin-genealogia"
    assert decision.requiere_validacion_usuario is False


def test_consulta_de_lectura_sobre_un_archivo_ajeno_no_pide_validacion():
    """Preguntar por un archivo NO es una orden de escritura: no se pregunta nada."""
    decision = enrutar("quien es el dueño de herramientas_datos/aplicar_parche_ged.py")
    assert decision.requiere_validacion_usuario is False


def test_la_regla_de_frontera_usa_la_misma_matriz_que_el_guard():
    """Si el enrutador y el hook no comparten la matriz, la gobernanza se contradice."""
    assert enrutador.fronteras is fronteras_roles.fronteras
    assert enrutador.roles_capaces is fronteras_roles.roles_capaces
