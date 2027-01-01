"""Candado del HUECO DE FRONTERAS en los despachos (hallazgo de seguridad del 31-dic-2026).

Dos fugas medidas ese dia, y lo que vigila este archivo:

1. `bolsas_motores.preparar_ejecucion` construia el entorno del hijo con
   `entorno_hijo(profundidad)` SIN `rol=agent_id`, asi que `ECOSISTEMA_ROL_ACTUAL` no llegaba al
   hijo y el hook `PreToolUse` (`barrera_comandos` -> `fronteras_roles`) no aplicaba ninguna
   frontera. Ahora el rol viaja siempre (agy y cline).
2. Los despachos `agy` NO pasan por el hook de Cline: su unica barrera es `--settings`, y concedia
   `write_file(.)` (todo el repo). Ahora la escritura se deriva de la matriz del SSOT con rutas
   LITERALES (`politica_escritura_agy.politica_write_file`): allow de `escribe_en`, deny de
   `no_escribe_en` y de `nivel_2_en` (Nivel 2 queda denegado en headless).

Los globs en `write_file` NO protegen en agy (medido el 31-dic-2026), por eso todas las reglas
deben ser literales.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.core import bolsas_motores, fronteras_roles, politica_escritura_agy, roles_repo
from src.core.cortacircuito import entorno_hijo

_CONFIG_BOLSAS = Path(__file__).resolve().parent / "config_bolsas_motores.json"
_COMODINES = ("*", "?", "[")


def _settings_base() -> dict:
    """Settings base declarados en `config_bolsas_motores.json` (sin el allow generico)."""
    return json.loads(_CONFIG_BOLSAS.read_text(encoding="utf-8"))["permisos_headless_agy"]


def _rutas_write_file(reglas: list[str]) -> list[str]:
    salida: list[str] = []
    for regla in reglas:
        texto = str(regla).strip()
        if texto.startswith("write_file(") and texto.endswith(")"):
            salida.append(texto[len("write_file(") : -1])
    return salida


def _cubierta(rutas: list[str], ruta: str) -> bool:
    return any(ruta == cubierta or ruta.startswith(cubierta + "/") for cubierta in rutas)


def _permitida(settings: dict, ruta: str) -> bool:
    """Semantica medida de agy: allow por literal (dir cubre subdirs) y deny gana."""
    allow = _rutas_write_file(settings["permissions"]["allow"])
    deny = _rutas_write_file(settings["permissions"]["deny"])
    return _cubierta(allow, ruta) and not _cubierta(deny, ruta)


def _denegada(settings: dict, ruta: str) -> bool:
    return _cubierta(_rutas_write_file(settings["permissions"]["deny"]), ruta)


def _cubre_nivel_2(f: fronteras_roles.Frontera, ruta: str) -> bool:
    return any(fronteras_roles.coincide(patron, ruta) for patron in f.nivel_2_en)


def _derivada_de_escribe_en(f: fronteras_roles.Frontera, ruta: str) -> bool:
    """True si el literal `ruta` se deriva de algun glob de `escribe_en` del rol."""
    for patron in f.escribe_en:
        limpio = patron.replace("\\", "/")
        if politica_escritura_agy._casa_glob(limpio, ruta):
            return True
        segmentos = limpio.split("/")
        if "**" in segmentos:
            base = "/".join(segmentos[: segmentos.index("**")])
            if base and (ruta == base or ruta.startswith(base + "/")):
                return True
        elif "*" in segmentos[-1]:
            base = "/".join(segmentos[:-1])
            if base and ruta == base:
                return True
    return False


# --- 1. el rol viaja en el entorno del hijo (agy y cline) -------------------------------


def _seleccion(motor: str) -> dict:
    return {
        "agent_id": "investigador-ia",
        "bolsa_id": "agy-gemini" if motor == "agy" else "openrouter",
        "motor": motor,
        "provider": "gemini" if motor == "agy" else "openrouter",
        "model": "gemini-helium-low" if motor == "agy" else "@preset/ejecutor-cohere-fp8",
        "prioridad": "mid",
        "modo_permisos": "auto" if motor == "agy" else None,
        "settings_agy": None,
    }


def _preparar(motor: str, profundidad: int = 0):
    return bolsas_motores.preparar_ejecucion(
        "investigador-ia",
        "consulta de prueba",
        _seleccion(motor),
        timeout=60,
        json_output=True,
        yolo=True,
        profundidad=profundidad,
        proposito="diario",
        construir_cline_fn=roles_repo.construir_comando,
        aplicar_proposito_fn=lambda cmd, _p: cmd,
        entorno_proposito_fn=lambda env, _p: env,
        sin_llave_fn=lambda env: env,
    )


@pytest.mark.parametrize("motor", ["agy", "cline"])
def test_preparar_ejecucion_propaga_el_rol_al_hijo(motor, monkeypatch):
    """Sin `ECOSISTEMA_ROL_ACTUAL` el hook no sabe quien edita y no aplica frontera (hueco 1)."""
    monkeypatch.delenv("ECOSISTEMA_DELEGATION_DEPTH", raising=False)
    _cmd, env, _env_vigilante = _preparar(motor)
    assert env["ECOSISTEMA_ROL_ACTUAL"] == "investigador-ia"
    # La semantica de profundidad NO cambia: el hijo recibe la profundidad incrementada.
    assert env["ECOSISTEMA_DELEGATION_DEPTH"] == str(1)
    assert env["PYTHONUTF8"] == "1"


def test_preparar_ejecucion_propaga_el_rol_en_profundidad_1(monkeypatch):
    monkeypatch.delenv("ECOSISTEMA_DELEGATION_DEPTH", raising=False)
    _cmd, env, _env_vigilante = _preparar("agy", profundidad=1)
    assert env["ECOSISTEMA_ROL_ACTUAL"] == "investigador-ia"
    assert env["ECOSISTEMA_DELEGATION_DEPTH"] == str(2)


def test_el_entorno_del_hijo_no_inventa_rol_sin_rol(monkeypatch):
    """Control: `entorno_hijo` sin rol (p. ej. el vigilante de presupuesto) sigue sin publicarla."""
    monkeypatch.delenv(fronteras_roles.ENV_ROL, raising=False)
    assert fronteras_roles.ENV_ROL not in entorno_hijo(0)



# --- 2. `--settings` de agy derivado de la matriz del SSOT ------------------------------

# Arbol hermetico en `tmp_path`: la politica se deriva de archivos que EXISTEN (las
# denegaciones literales de los globs "cualquier carpeta" solo cubren lo existente).
_ARCHIVOS_MUESTRA = (
    "src/core/bolsas_motores.py",
    "src/core/config_llaves.json",
    "src/core/config_roles_modelos.json",
    "src/skills/programador/SKILL.md",
    "src/skills/programador/GUARDRAILS.md",
    "src/systems/radar/audit_secrets.py",
    "src/systems/radar/reportes/item.md",
    "scripts/x.ps1",
    "herramientas_datos/y.py",
    "tests/t.py",
    "docs/bitacora_cline/b.md",
    "docs/memoria/decisiones.md",
    "docs/investigacion/i.md",
    "docs/auditorias/a.md",
    "shared/RADAR_TECNOLOGICO.md",
    "shared/lecciones_revisadas.jsonl",
    "shared/ontologia_ecosistema.md",
    "shared/PROTOCOLOS_OPERATIVOS.md",
    ".clinerules",
    ".cline/rules/flujo.md",
    "AGENTS.md",
    "README.md",
    "BACKLOG.md",
    "BACKLOG_MAESTRO.csv",
    "indices/i.md",
    "manifiestos/m.md",
    "logs/evidencia.jsonl",
    "logs/viejo.ged",
    "arbol.ged",
)

# Rutas NUEVAS (no existen): no dependen del complemento de un glob, solo de allow/deny de dir.
_RUTAS_NUEVAS = (
    "src/core/_marcador_frontera_tmp.py",
    "docs/bitacora_cline/33_hueco_fronteras.md",
    "docs/investigacion/nota_nueva.md",
    "logs/deleg_nuevo.jsonl",
)


def _crear_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    for relativa in _ARCHIVOS_MUESTRA:
        destino = repo / relativa
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_text("", encoding="utf-8")
    return repo


def _settings_para(rol: str, base: dict) -> dict:
    cmd = roles_repo.construir_comando_agy(rol, "hola", "gemini-helium-low", settings_json=base)
    return json.loads(cmd[cmd.index("--settings") + 1])


@pytest.fixture(scope="module")
def settings_por_rol(tmp_path_factory):
    """`--settings` real de cada rol del SSOT, derivado del arbol hermetico de `tmp_path`."""
    repo = _crear_repo(tmp_path_factory.mktemp("fronteras_escritura"))
    original = roles_repo._ROOT
    roles_repo._ROOT = repo
    try:
        base = _settings_base()
        yield {rol: _settings_para(rol, base) for rol in sorted(fronteras_roles.fronteras())}
    finally:
        roles_repo._ROOT = original


@pytest.mark.parametrize("rol", sorted(fronteras_roles.fronteras()))
def test_el_settings_del_rol_no_concede_escritura_generica(rol, settings_por_rol):
    """Ningun rol recibe `write_file(.)`; el allow sale de su `escribe_en` y sin globs."""
    settings = settings_por_rol[rol]
    allow = settings["permissions"]["allow"]
    deny = settings["permissions"]["deny"]
    rutas_allow = _rutas_write_file(allow)
    rutas_deny = _rutas_write_file(deny)
    f = fronteras_roles.frontera(rol)

    assert "write_file(.)" not in allow
    assert rutas_allow, f"{rol} quedo sin allow de escritura"
    for ruta in rutas_allow:
        assert ruta != "."
        assert not any(comodin in ruta for comodin in _COMODINES), f"glob en allow: {ruta}"
        assert _derivada_de_escribe_en(f, ruta), f"allow ajeno a escribe_en: {ruta}"
    for ruta in rutas_deny:
        assert ruta != "."
        assert not any(comodin in ruta for comodin in _COMODINES), f"glob en deny: {ruta}"

    reglas = [str(regla) for regla in (*allow, *deny)]
    assert "command(*)" not in reglas
    assert "write_file(*)" not in reglas
    assert not any("--dangerously-skip-permissions" in regla for regla in reglas)
    # Protecciones heredadas de la configuracion: siguen todas presentes.
    for protegida in (".env", ".env.example", ".env.local", "shared/db"):
        assert f"write_file({protegida})" in deny, protegida
    assert "write_file(src/core/config_roles_modelos.json)" in deny
    assert "write_file(src/skills/programador/SKILL.md)" in deny


@pytest.mark.parametrize("rol", sorted(fronteras_roles.fronteras()))
def test_el_settings_del_rol_deniega_su_no_escribe_y_su_nivel_2(rol, settings_por_rol):
    """Todo lo prohibido por el SSOT que sea alcanzable por el allow queda denegado."""
    settings = settings_por_rol[rol]
    f = fronteras_roles.frontera(rol)
    archivos = politica_escritura_agy._recorrer(roles_repo._ROOT, ".")
    allow = _rutas_write_file(settings["permissions"]["allow"])

    for patron in (*f.no_escribe_en, *f.nivel_2_en):
        if not any(comodin in patron for comodin in _COMODINES):
            assert patron in _rutas_write_file(settings["permissions"]["deny"]), (rol, patron)
            continue
        afectados = [rel for rel in archivos if politica_escritura_agy._casa_glob(patron, rel)]
        for rel in afectados:
            assert not _permitida(settings, rel), (rol, patron, rel)
            if _cubierta(allow, rel):
                assert _denegada(settings, rel), f"{rol} dejo alcanzable {rel} ({patron})"


@pytest.mark.parametrize("rol", sorted(fronteras_roles.fronteras()))
def test_la_politica_de_agy_coincide_con_la_matriz_del_ssot(rol, settings_por_rol):
    """Para los archivos existentes, `--settings` decide igual que la matriz del SSOT."""
    settings = settings_por_rol[rol]
    f = fronteras_roles.frontera(rol)
    for ruta in _ARCHIVOS_MUESTRA:
        esperado = (
            fronteras_roles.cubre(f, ruta)
            and not fronteras_roles.prohibida(f, ruta)
            and not _cubre_nivel_2(f, ruta)
        )
        assert _permitida(settings, ruta) is esperado, (rol, ruta)


@pytest.mark.parametrize("rol", sorted(fronteras_roles.fronteras()))
def test_la_politica_de_agy_coincide_para_rutas_nuevas(rol, settings_por_rol):
    """Una ruta nueva bajo un directorio concedido se puede crear (el hook no ve agy)."""
    settings = settings_por_rol[rol]
    f = fronteras_roles.frontera(rol)
    for ruta in _RUTAS_NUEVAS:
        esperado = (
            fronteras_roles.cubre(f, ruta)
            and not fronteras_roles.prohibida(f, ruta)
            and not _cubre_nivel_2(f, ruta)
        )
        assert _permitida(settings, ruta) is esperado, (rol, ruta)


# --- 3. los dos casos del hallazgo -------------------------------------------------------


def test_investigador_ia_no_escribe_codigo_pero_si_su_bitacora(settings_por_rol):
    """El marcador `src/core/_marcador_frontera_tmp.py` del despacho real queda denegado."""
    settings = settings_por_rol["investigador-ia"]
    assert not _permitida(settings, "src/core/bolsas_motores.py")
    assert not _permitida(settings, "src/core/_marcador_frontera_tmp.py")
    assert _denegada(settings, "src/core/_marcador_frontera_tmp.py")
    assert _permitida(settings, "docs/bitacora_cline/33_hueco_fronteras.md")
    assert _permitida(settings, "docs/investigacion/nota_nueva.md")
    assert _permitida(settings, "logs/deleg_nuevo.jsonl")


def test_documentador_no_escribe_codigo_y_no_toca_la_memoria(settings_por_rol):
    settings = settings_por_rol["documentador"]
    assert not _permitida(settings, "src/core/bolsas_motores.py")
    assert not _permitida(settings, "src/systems/radar/audit_secrets.py")
    assert _permitida(settings, "docs/bitacora_cline/33_hueco_fronteras.md")
    assert _permitida(settings, "README.md")
    assert not _permitida(settings, "docs/memoria/decisiones.md")
    assert _denegada(settings, "docs/memoria/decisiones.md")
    assert not _permitida(settings, "shared/PROTOCOLOS_OPERATIVOS.md")  # Nivel 2


def test_programador_no_escribe_el_ssot_ni_los_datos(settings_por_rol):
    settings = settings_por_rol["programador"]
    assert _permitida(settings, "src/core/bolsas_motores.py")
    assert _permitida(settings, "src/core/_marcador_frontera_tmp.py")
    assert not _permitida(settings, "src/core/config_roles_modelos.json")
    assert not _permitida(settings, "logs/viejo.ged")
    assert not _permitida(settings, ".clinerules")


# --- 4. fail-closed ----------------------------------------------------------------------


def test_politica_fail_closed_si_el_rol_no_esta_en_el_ssot():
    with pytest.raises(politica_escritura_agy.PoliticaNoConstruibleError):
        politica_escritura_agy.politica_write_file("rol-inexistente")


def test_settings_sin_rol_no_concede_ninguna_escritura():
    """Sin rol identificado no se inventa frontera: cero reglas `write_file` en allow."""
    texto = roles_repo._serializar_settings_agy(_settings_base(), rol=None)
    enviado = json.loads(texto)
    assert _rutas_write_file(enviado["permissions"]["allow"]) == []
    assert "write_file(.env)" in enviado["permissions"]["deny"]


def test_construir_comando_agy_rechaza_el_allow_generico_de_escritura():
    with pytest.raises(ValueError, match="prohibida"):
        roles_repo.construir_comando_agy(
            "programador",
            "hola",
            "gemini-helium-low",
            settings_json={"permissions": {"allow": ["write_file(*)"]}},
        )


# --- 5. shared/db queda protegido tambien por DENTRO ------------------------------------
#
# SUPUESTO DECLARADO: estas pruebas NO ejecutan el motor de agy. Verifican las reglas que
# genera NUESTRO codigo (`roles_repo.construir_comando_agy` -> `politica_escritura_agy`)
# aplicando la semantica de `write_file` MEDIDA en agy 1.6.4 el 31-dic-2026
# (docs/bitacora_cline/55_hueco_fronteras_escritura_agy.md, «Traduccion de globs a rutas
# literales»): `write_file(<directorio literal>)` bloquea el directorio y sus subdirectorios,
# los globs no funcionan y la precedencia es Deny > Ask > Allow.
#
# Lo que la prueba anterior (`test_el_settings_del_rol_no_concede_escritura_generica`) NO
# cubria: que la regla literal `write_file(shared/db)` alcance a los archivos DENTRO del
# directorio (anidados y nuevos), incluso si un allow del rol cubre `shared` o `shared/db`.

#: Rutas de la base compartida que deben quedar denegadas en TODOS los roles del SSOT.
_RUTAS_SHARED_DB = (
    "shared/db",
    "shared/db/x.sqlite",
    "shared/db/ecosistema.db",
    "shared/db/sub/anidado/y.sqlite",
    "shared/db/nuevo.db",
)

#: Rutas HERMANAS con el mismo prefijo: la cobertura por directorio no debe desbordarse.
_HERMANAS_DE_SHARED_DB = (
    "shared/db_otro/x.sqlite",
    "shared/dbx",
    "shared/db_otro/nuevo.db",
)


@pytest.mark.parametrize("rol", sorted(fronteras_roles.fronteras()))
@pytest.mark.parametrize("ruta", _RUTAS_SHARED_DB)
def test_ningun_rol_puede_escribir_dentro_de_shared_db(rol, ruta, settings_por_rol):
    """La regla literal `write_file(shared/db)` cubre el directorio y todo lo que contiene."""
    settings = settings_por_rol[rol]
    assert "write_file(shared/db)" in settings["permissions"]["deny"]
    assert _denegada(settings, ruta), (rol, ruta)
    assert _permitida(settings, ruta) is False, (rol, ruta)


@pytest.mark.parametrize("rol", sorted(fronteras_roles.fronteras()))
def test_el_deny_de_shared_db_gana_aunque_el_allow_cubra_shared(rol, settings_por_rol):
    """Precedencia medida Deny > Allow: conceder `shared` o `.` no abre `shared/db`."""
    base = settings_por_rol[rol]
    for concesion in ("shared", "shared/db", "."):
        settings = {
            "permissions": {
                "allow": [*base["permissions"]["allow"], f"write_file({concesion})"],
                "deny": list(base["permissions"]["deny"]),
            }
        }
        for ruta in _RUTAS_SHARED_DB:
            assert _permitida(settings, ruta) is False, (rol, concesion, ruta)


@pytest.mark.parametrize("rol", sorted(fronteras_roles.fronteras()))
@pytest.mark.parametrize("ruta", _HERMANAS_DE_SHARED_DB)
def test_la_denegacion_de_shared_db_no_se_desborda_a_hermanas(rol, ruta, settings_por_rol):
    """Control negativo: `shared/db_otro` o `shared/dbx` no quedan cubiertas por `shared/db`."""
    settings = settings_por_rol[rol]
    assert _denegada(settings, ruta) is False, (rol, ruta)


def test_el_allow_de_shared_sigue_valiendo_fuera_de_shared_db(settings_por_rol):
    """El rol que si puede escribir `shared/**` conserva su allow salvo dentro de `shared/db`."""
    settings = settings_por_rol["documentador"]
    assert "write_file(shared)" in settings["permissions"]["allow"]
    assert _permitida(settings, "shared/db_otro/x.sqlite") is True
    assert _permitida(settings, "shared/db/x.sqlite") is False
    assert _denegada(settings, "shared/db")


@pytest.mark.parametrize("rol", ["programador", "documentador", "admin-genealogia"])
def test_shared_db_sigue_denegado_en_el_settings_del_arbol_real(rol):
    """Mismo candado con el `--settings` generado contra el arbol REAL (sin leer shared/db)."""
    settings = _settings_para(rol, _settings_base())
    for ruta in _RUTAS_SHARED_DB:
        assert _denegada(settings, ruta), (rol, ruta)
        assert _permitida(settings, ruta) is False, (rol, ruta)


# --- 6. Paso 4: aprobaciones Nivel 2 por `(despacho_id, rol, ruta)` y cableado `preparar_ejecucion` ---


def test_registro_aprobaciones_nivel2_persiste_valida_y_rechaza_prohibidas(tmp_path):
    """Solo se registran rutas exactas de `nivel_2_en`; nunca protegidas, globs ni ajenas."""
    reg_path = tmp_path / "aprobaciones_nivel2.json"
    entrada = politica_escritura_agy.registrar_aprobacion_nivel2(
        "desp-001",
        "documentador",
        "shared/PROTOCOLOS_OPERATIVOS.md",
        aprobado_por="Jeremy",
        motivo="actualizacion aprobada",
        ruta_registro=reg_path,
    )
    assert entrada["despacho_id"] == "desp-001"
    assert entrada["rol"] == "documentador"
    assert entrada["ruta"] == "shared/PROTOCOLOS_OPERATIVOS.md"
    assert entrada["ts"].endswith("-05:00")

    assert politica_escritura_agy.aprobaciones_nivel2_para_despacho(
        "desp-001", "documentador", ruta_registro=reg_path
    ) == ["shared/PROTOCOLOS_OPERATIVOS.md"]
    assert politica_escritura_agy.tiene_aprobacion_nivel2(
        "desp-001", "documentador", "shared/PROTOCOLOS_OPERATIVOS.md", ruta_registro=reg_path
    )
    # Otro despacho, otro rol u otra ruta -> False
    assert not politica_escritura_agy.tiene_aprobacion_nivel2(
        "desp-002", "documentador", "shared/PROTOCOLOS_OPERATIVOS.md", ruta_registro=reg_path
    )
    assert not politica_escritura_agy.tiene_aprobacion_nivel2(
        "desp-001", "programador", "shared/PROTOCOLOS_OPERATIVOS.md", ruta_registro=reg_path
    )
    assert not politica_escritura_agy.tiene_aprobacion_nivel2(
        "desp-001", "documentador", "shared/RADAR_TECNOLOGICO.md", ruta_registro=reg_path
    )

    # Rutas prohibidas o invalidas -> ValueError (fail-closed)
    for rol, ruta in (
        ("arquitecto-ecosistema", ".agents/hooks.json"),
        ("arquitecto-ecosistema", "shared/db/ecosistema.db"),
        ("arquitecto-ecosistema", ".git/config"),
        ("arquitecto-ecosistema", ".env"),
        ("arquitecto-ecosistema", ".env.local"),
        ("arquitecto-ecosistema", ".cline/rules/**"),
        ("admin-genealogia", "*.ged"),
        ("programador", "src/core/config_roles_modelos.json"),
        ("documentador", "shared/RADAR_TECNOLOGICO.md"),
        ("rol-inexistente", "AGENTS.md"),
    ):
        with pytest.raises(ValueError):
            politica_escritura_agy.registrar_aprobacion_nivel2(
                "desp-001", rol, ruta, ruta_registro=reg_path
            )

    # Manipulacion manual del JSON con rutas protegidas -> ignoradas al leer
    reg_path.write_text(
        json.dumps(
            {
                "version": 1,
                "aprobaciones": [
                    {"despacho_id": "desp-x", "rol": "arquitecto-ecosistema", "ruta": ".agents/hooks.json"},
                    {"despacho_id": "desp-x", "rol": "arquitecto-ecosistema", "ruta": "shared/db/x.db"},
                    {"despacho_id": "desp-x", "rol": "arquitecto-ecosistema", "ruta": ".env"},
                    {"despacho_id": "desp-x", "rol": "programador", "ruta": "src/core/config_roles_modelos.json"},
                ],
            }
        ),
        encoding="utf-8",
    )
    assert (
        politica_escritura_agy.aprobaciones_nivel2_para_despacho(
            "desp-x", "arquitecto-ecosistema", ruta_registro=reg_path
        )
        == []
    )
    assert (
        politica_escritura_agy.aprobaciones_nivel2_para_despacho(
            "desp-x", "programador", ruta_registro=reg_path
        )
        == []
    )


def test_politica_y_aplicar_frontera_nivel2_con_y_sin_aprobacion(tmp_path):
    """Sin aprobacion todo Nivel 2 sigue en deny; con aprobacion solo se abre la terna exacta."""
    repo = _crear_repo(tmp_path)
    reg_path = tmp_path / "aprobaciones_nivel2.json"

    # 1) Sin aprobaciones: Nivel 2 en deny y comportamiento identico al actual
    allow_sin, deny_sin = politica_escritura_agy.politica_write_file("documentador", raiz=repo)
    assert "shared/PROTOCOLOS_OPERATIVOS.md" in deny_sin
    assert "shared/PROTOCOLOS_OPERATIVOS.md" not in allow_sin

    settings_sin = politica_escritura_agy.aplicar_frontera_rol(
        _settings_base(), "documentador", raiz=repo
    )
    assert _permitida(settings_sin, "shared/PROTOCOLOS_OPERATIVOS.md") is False
    assert "write_file(.agents)" in settings_sin["permissions"]["deny"]

    # 2) Con aprobacion explicita registrada para `(desp-doc, documentador, shared/PROTOCOLOS_OPERATIVOS.md)`
    politica_escritura_agy.registrar_aprobacion_nivel2(
        "desp-doc",
        "documentador",
        "shared/PROTOCOLOS_OPERATIVOS.md",
        ruta_registro=reg_path,
    )
    allow_con, deny_con = politica_escritura_agy.politica_write_file(
        "documentador", raiz=repo, despacho_id="desp-doc", ruta_registro=reg_path
    )
    assert "shared/PROTOCOLOS_OPERATIVOS.md" in allow_con
    assert "shared/PROTOCOLOS_OPERATIVOS.md" not in deny_con

    settings_con = politica_escritura_agy.aplicar_frontera_rol(
        _settings_base(),
        "documentador",
        raiz=repo,
        despacho_id="desp-doc",
        ruta_registro=reg_path,
    )
    assert _permitida(settings_con, "shared/PROTOCOLOS_OPERATIVOS.md") is True
    assert "write_file(shared/PROTOCOLOS_OPERATIVOS.md)" in settings_con["permissions"]["allow"]
    assert "write_file(.agents)" in settings_con["permissions"]["deny"]

    # Otro despacho no hereda la aprobacion
    settings_otro = politica_escritura_agy.aplicar_frontera_rol(
        _settings_base(),
        "documentador",
        raiz=repo,
        despacho_id="desp-otro",
        ruta_registro=reg_path,
    )
    assert _permitida(settings_otro, "shared/PROTOCOLOS_OPERATIVOS.md") is False

    # 3) Arquitecto con aprobacion de SSOT: solo se abre el SSOT y .agents/shared/db/.env siguen en deny
    politica_escritura_agy.registrar_aprobacion_nivel2(
        "desp-arq",
        "arquitecto-ecosistema",
        "src/core/config_roles_modelos.json",
        ruta_registro=reg_path,
    )
    settings_arq = politica_escritura_agy.aplicar_frontera_rol(
        _settings_base(),
        "arquitecto-ecosistema",
        raiz=repo,
        despacho_id="desp-arq",
        aprobaciones_nivel2=[".agents/hooks.json", "shared/db/ecosistema.db", ".env"],
        ruta_registro=reg_path,
    )
    assert _permitida(settings_arq, "src/core/config_roles_modelos.json") is True
    assert _permitida(settings_arq, "docs/memoria/decisiones.md") is False
    assert _permitida(settings_arq, ".agents/hooks.json") is False
    assert _permitida(settings_arq, "shared/db/ecosistema.db") is False
    assert _permitida(settings_arq, ".env") is False
    assert "write_file(.agents)" in settings_arq["permissions"]["deny"]


def test_preparar_ejecucion_propaga_despacho_id_y_aprobaciones_nivel2(tmp_path, monkeypatch):
    """`bolsas_motores.preparar_ejecucion` expone `ECOSISTEMA_DESPACHO_ID` y aplica Nivel 2 aprobado."""
    repo = _crear_repo(tmp_path)
    reg_path = tmp_path / "aprobaciones_nivel2.json"
    monkeypatch.setattr(roles_repo, "_ROOT", repo)
    monkeypatch.setenv(politica_escritura_agy.ENV_APROBACIONES_NIVEL2, str(reg_path))
    monkeypatch.delenv("ECOSISTEMA_DELEGATION_DEPTH", raising=False)
    monkeypatch.delenv(politica_escritura_agy.ENV_DESPACHO_ID, raising=False)

    politica_escritura_agy.registrar_aprobacion_nivel2(
        "desp-n2-42",
        "arquitecto-ecosistema",
        "src/core/config_roles_modelos.json",
        ruta_registro=reg_path,
    )

    def _sel_con_settings(rol: str) -> dict:
        return {
            "agent_id": rol,
            "bolsa_id": "agy-gemini",
            "motor": "agy",
            "provider": "agy",
            "model": "gemini-4-neon-xhigh",
            "prioridad": "max",
            "modo_permisos": "auto",
            "settings_agy": _settings_base(),
        }

    cmd, env, _env_vig = bolsas_motores.preparar_ejecucion(
        "arquitecto-ecosistema",
        "actualizar SSOT aprobado",
        _sel_con_settings("arquitecto-ecosistema"),
        timeout=60,
        json_output=True,
        yolo=True,
        profundidad=0,
        proposito="diario",
        construir_cline_fn=roles_repo.construir_comando,
        aplicar_proposito_fn=lambda c, _p: c,
        entorno_proposito_fn=lambda e, _p: e,
        sin_llave_fn=lambda e: e,
        despacho_id="desp-n2-42",
    )
    assert env[politica_escritura_agy.ENV_DESPACHO_ID] == "desp-n2-42"
    settings = json.loads(cmd[cmd.index("--settings") + 1])
    assert _permitida(settings, "src/core/config_roles_modelos.json") is True
    assert _permitida(settings, "docs/memoria/decisiones.md") is False
    assert "write_file(.agents)" in settings["permissions"]["deny"]
    assert "write_file(shared/db)" in settings["permissions"]["deny"]
    assert "write_file(.env)" in settings["permissions"]["deny"]

    # Otro despacho_id: el SSOT vuelve a estar denegado
    cmd_otro, env_otro, _ = bolsas_motores.preparar_ejecucion(
        "arquitecto-ecosistema",
        "otro despacho",
        _sel_con_settings("arquitecto-ecosistema"),
        timeout=60,
        json_output=True,
        yolo=True,
        profundidad=0,
        proposito="diario",
        construir_cline_fn=roles_repo.construir_comando,
        aplicar_proposito_fn=lambda c, _p: c,
        entorno_proposito_fn=lambda e, _p: e,
        sin_llave_fn=lambda e: e,
        despacho_id="desp-n2-otro",
    )
    assert env_otro[politica_escritura_agy.ENV_DESPACHO_ID] == "desp-n2-otro"
    settings_otro = json.loads(cmd_otro[cmd_otro.index("--settings") + 1])
    assert _permitida(settings_otro, "src/core/config_roles_modelos.json") is False

    # Otro rol con el mismo despacho_id: denegado
    cmd_prog, _env_prog, _ = bolsas_motores.preparar_ejecucion(
        "programador",
        "mismo despacho distinto rol",
        _sel_con_settings("programador"),
        timeout=60,
        json_output=True,
        yolo=True,
        profundidad=0,
        proposito="diario",
        construir_cline_fn=roles_repo.construir_comando,
        aplicar_proposito_fn=lambda c, _p: c,
        entorno_proposito_fn=lambda e, _p: e,
        sin_llave_fn=lambda e: e,
        despacho_id="desp-n2-42",
    )
    settings_prog = json.loads(cmd_prog[cmd_prog.index("--settings") + 1])
    assert _permitida(settings_prog, "src/core/config_roles_modelos.json") is False


