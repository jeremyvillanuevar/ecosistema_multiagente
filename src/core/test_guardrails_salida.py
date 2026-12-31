"""Pruebas herméticas de la salida estructurada y los guardrails deterministas por tipo.

Sin red y sin modelos: los hechos se inyectan (`Contexto.cambiados`, `ejecutar_ruff`,
`ejecutar_pytest`) o se crean en `tmp_path` (repo git y `.ged` ficticios). Lo que se comprueba es
la propiedad central: el resultado NO depende de lo que declara el agente, solo de lo verificado.
"""

from __future__ import annotations

import json
import subprocess

import pytest

from src.core import git_bin
from src.core import guardrails_salida as gs

# --------------------------------------------------------------------------- utilidades


def _bloque(datos: dict, *, prosa: str = "eventos del CLI: tool_call write_file\n") -> str:
    """Respuesta cruda de un CLI agentico con su bloque estructurado al final."""
    cuerpo = json.dumps(datos, ensure_ascii=False)
    return f"{prosa}{gs.DELIMITADOR_INICIO}\n{cuerpo}\n{gs.DELIMITADOR_FIN}\n"


def _contexto(**cambios) -> gs.Contexto:
    """Contexto con hechos inyectados: git, ruff y pytest sin tocar el repo real."""
    base = {
        "rol": "programador",
        "cambiados": ["src/core/a.py"],
        "ejecutar_ruff": lambda _raiz: (True, "ruff ok"),
        "ejecutar_pytest": lambda _raiz: (True, "3 passed"),
    }
    base.update(cambios)
    return gs.Contexto(**base)


def _hallazgo(resultado: gs.ResultadoValidacion, regla: str) -> gs.Hallazgo:
    """Hallazgo concreto por nombre de regla (falla la prueba si no existe)."""
    for hallazgo in resultado.hallazgos:
        if hallazgo.regla == regla:
            return hallazgo
    raise AssertionError(f"no hay hallazgo '{regla}': {[h.regla for h in resultado.hallazgos]}")


def _repo_git(tmp_path):
    """Repo git minimo en `tmp_path` con un archivo ya confirmado."""
    binario = git_bin.ruta_git()
    if not binario:
        pytest.skip("git no disponible: no se puede probar el contraste con git diff")

    def ejecutar(*args: str) -> None:
        subprocess.run(
            [binario, "-c", "user.email=t@t", "-c", "user.name=t", *args],
            cwd=str(tmp_path),
            capture_output=True,
            check=True,
        )

    ejecutar("init", "-b", "main")
    (tmp_path / "src" / "core").mkdir(parents=True)
    (tmp_path / "src" / "core" / "a.py").write_text("x = 1\n", encoding="utf-8")
    ejecutar("add", "-A")
    ejecutar("commit", "-m", "base")
    return ejecutar


# --------------------------------------------------------------------------- formato


def test_bloque_delimitado_se_extrae_aunque_haya_prosa_alrededor():
    texto = _bloque({"resumen": "cambio hecho"}, prosa="paso 1: leer\npaso 2: editar\n")
    assert gs.extraer_salida_estructurada(texto) == '{"resumen": "cambio hecho"}'


def test_json_puro_sin_bloque_tambien_se_acepta():
    assert gs.extraer_salida_estructurada('{"resumen": "x"}') == '{"resumen": "x"}'


def test_sin_bloque_es_fallo_de_formato():
    resultado = gs.validar_salida("codigo", "solo prosa, sin bloque", contexto=_contexto())
    assert not resultado.ok
    assert resultado.fallo_solo_formato
    assert _hallazgo(resultado, "formato").ok is False


def test_json_invalido_es_fallo_de_formato():
    texto = f"{gs.DELIMITADOR_INICIO}\n{{no es json}}\n{gs.DELIMITADOR_FIN}"
    resultado = gs.validar_salida("codigo", texto, contexto=_contexto())
    assert not resultado.ok
    assert "JSON invalido" in _hallazgo(resultado, "formato").detalle


def test_campo_extra_es_fallo_de_formato_por_extra_forbid():
    texto = _bloque({"resumen": "ok", "archivos_tocados": ["src/core/a.py"], "inventado": 1})
    resultado = gs.validar_salida("codigo", texto, contexto=_contexto())
    assert not resultado.ok
    assert "campo extra no permitido: inventado" in _hallazgo(resultado, "formato").detalle


def test_esquema_valido_pasa_cuando_los_hechos_coinciden():
    texto = _bloque({"resumen": "toque a.py", "archivos_tocados": ["src/core/a.py"]})
    resultado = gs.validar_salida("codigo", texto, contexto=_contexto())
    assert resultado.ok
    assert resultado.formato_ok
    assert resultado.salida.archivos_tocados == ["src/core/a.py"]


# --------------------------------------------------------------------------- codigo


def test_declarado_distinto_del_git_real_es_fallo(tmp_path):
    ejecutar = _repo_git(tmp_path)
    (tmp_path / "notas.txt").write_text("cambio real\n", encoding="utf-8")
    ejecutar("add", "-A")
    ejecutar("commit", "-m", "cambio")
    (tmp_path / "notas.txt").write_text("cambio real 2\n", encoding="utf-8")

    texto = _bloque({"resumen": "toque a.py", "archivos_tocados": ["src/core/a.py"]})
    contexto = gs.Contexto(raiz=tmp_path, ref="HEAD", rol="programador", verificar_pruebas=False)
    resultado = gs.validar_salida("codigo", texto, contexto=contexto)

    assert not resultado.ok
    detalle = _hallazgo(resultado, "archivos_declarados_vs_git").detalle
    assert "declarados que NO cambiaron: src/core/a.py" in detalle
    assert "cambiados que NO declaro: notas.txt" in detalle


def test_archivos_cambiados_incluye_los_no_rastreados(tmp_path):
    _repo_git(tmp_path)
    (tmp_path / "src" / "core" / "nuevo.py").write_text("y = 2\n", encoding="utf-8")
    assert gs.archivos_cambiados(ref="HEAD", raiz=tmp_path) == ["src/core/nuevo.py"]


def test_archivo_fuera_de_la_frontera_del_rol_es_fallo():
    contexto = _contexto(cambiados=["shared/db/ecosistema.db"])
    texto = _bloque({"resumen": "x", "archivos_tocados": ["shared/db/ecosistema.db"]})
    resultado = gs.validar_salida("codigo", texto, contexto=contexto)

    assert not resultado.ok
    detalle = _hallazgo(resultado, "frontera_rol").detalle
    assert "shared/db/ecosistema.db" in detalle
    assert "rol correcto" in detalle


def test_sin_rol_no_se_puede_verificar_la_frontera():
    resultado = gs.validar_salida(
        "codigo",
        _bloque({"resumen": "x", "archivos_tocados": ["src/core/a.py"]}),
        contexto=_contexto(rol=None),
    )
    assert not resultado.ok
    assert "sin rol identificado" in _hallazgo(resultado, "frontera_rol").detalle


def test_ruff_y_pytest_fallidos_son_fallo_aunque_el_agente_declare_ok():
    contexto = _contexto(
        ejecutar_ruff=lambda _raiz: (False, "E501 linea larga"),
        ejecutar_pytest=lambda _raiz: (False, "2 failed"),
    )
    texto = _bloque(
        {"resumen": "todo verde", "archivos_tocados": ["src/core/a.py"], "pruebas_ok": True}
    )
    resultado = gs.validar_salida("codigo", texto, contexto=contexto)

    assert not resultado.ok
    assert _hallazgo(resultado, "ruff").ok is False
    assert _hallazgo(resultado, "pytest").ok is False
    declarado = _hallazgo(resultado, "declarado_pruebas_ok")
    assert declarado.ok is False
    assert "declaro pruebas_ok=True" in declarado.detalle


def test_pruebas_ok_declarado_no_puede_aprobar_solo():
    contexto = _contexto(ejecutar_pytest=lambda _raiz: (False, "1 failed"))
    texto = _bloque({"resumen": "x", "archivos_tocados": ["src/core/a.py"], "pruebas_ok": False})
    resultado = gs.validar_salida("codigo", texto, contexto=contexto)
    assert not resultado.ok
    assert _hallazgo(resultado, "declarado_pruebas_ok").ok is True


# --------------------------------------------------------------------------- genealogia


def test_genealogia_md5_sin_cambios_pasa(tmp_path):
    (tmp_path / "arbol.ged").write_text("0 HEAD\n1 CHAR UTF-8\n0 TRLR\n", encoding="utf-8")
    antes = gs.md5_archivos(["arbol.ged"], raiz=tmp_path)
    contexto = gs.Contexto(raiz=tmp_path, md5_antes=antes)
    texto = _bloque({"resumen": "solo lectura", "archivos_ged": ["arbol.ged"]})

    resultado = gs.validar_salida("genealogia", texto, contexto=contexto)
    assert resultado.ok
    assert _hallazgo(resultado, "md5_sin_cambios").ok is True


def test_genealogia_md5_cambiado_es_fallo_y_no_filtra_contenido(tmp_path):
    ged = tmp_path / "arbol.ged"
    ged.write_text("0 HEAD\n1 CHAR UTF-8\n0 TRLR\n", encoding="utf-8")
    antes = gs.md5_archivos(["arbol.ged"], raiz=tmp_path)
    ged.write_text("0 HEAD\n1 CHAR UTF-8\n0 @I1@ INDI\n0 TRLR\n", encoding="utf-8")

    contexto = gs.Contexto(raiz=tmp_path, md5_antes=antes)
    texto = _bloque({"resumen": "agregue una persona", "archivos_ged": ["arbol.ged"]})
    resultado = gs.validar_salida("genealogia", texto, contexto=contexto)

    assert not resultado.ok
    assert _hallazgo(resultado, "md5_sin_cambios").ok is False
    informe = gs.texto_informe(resultado)
    assert "@I1@ INDI" not in informe
    assert "arbol.ged" in informe


def test_genealogia_sin_huella_previa_falla_cerrado(tmp_path):
    (tmp_path / "arbol.ged").write_text("0 HEAD\n0 TRLR\n", encoding="utf-8")
    texto = _bloque({"resumen": "solo lectura", "archivos_ged": ["arbol.ged"]})
    resultado = gs.validar_salida("genealogia", texto, contexto=gs.Contexto(raiz=tmp_path))
    assert not resultado.ok
    assert "no se tomo la huella MD5" in _hallazgo(resultado, "md5_sin_cambios").detalle


def test_genealogia_md5_declarado_distinto_del_calculado_es_fallo(tmp_path):
    (tmp_path / "arbol.ged").write_text("0 HEAD\n0 TRLR\n", encoding="utf-8")
    antes = gs.md5_archivos(["arbol.ged"], raiz=tmp_path)
    contexto = gs.Contexto(raiz=tmp_path, md5_antes=antes)
    texto = _bloque(
        {
            "resumen": "lectura",
            "archivos_ged": ["arbol.ged"],
            "md5_declarados": {"arbol.ged": "0" * 32},
        }
    )
    resultado = gs.validar_salida("genealogia", texto, contexto=contexto)
    assert not resultado.ok
    assert _hallazgo(resultado, "md5_declarado").ok is False


def test_genealogia_que_no_es_ged_es_fallo():
    texto = _bloque({"resumen": "x", "archivos_ged": ["src/core/a.py"]})
    resultado = gs.validar_salida("genealogia", texto, contexto=gs.Contexto())
    assert not resultado.ok
    assert "no son archivos GEDCOM" in _hallazgo(resultado, "archivos_ged").detalle


# --------------------------------------------------------------------------- investigacion


def test_investigacion_con_fuente_inexistente_es_fallo():
    contexto = _contexto(cambiados=[], permitidos=("docs/**",))
    texto = _bloque(
        {"resumen": "compare las opciones disponibles", "fuentes": ["docs/no_existe_esto.md"]}
    )
    resultado = gs.validar_salida("investigacion", texto, contexto=contexto)

    assert not resultado.ok
    assert "docs/no_existe_esto.md" in _hallazgo(resultado, "fuentes_declaradas").detalle


def test_investigacion_con_fuente_real_y_url_valida_pasa():
    contexto = _contexto(cambiados=[])
    texto = _bloque(
        {
            "resumen": "revise la redaccion unica de secretos del repo",
            "fuentes": ["src/core/redaccion.py", "https://example.test/informe"],
        }
    )
    resultado = gs.validar_salida("investigacion", texto, contexto=contexto)
    assert resultado.ok


def test_investigacion_sin_fuentes_es_fallo():
    contexto = _contexto(cambiados=[])
    texto = _bloque({"resumen": "conclusiones sin respaldo", "fuentes": []})
    resultado = gs.validar_salida("investigacion", texto, contexto=contexto)
    assert not resultado.ok
    assert "no declaro ninguna fuente" in _hallazgo(resultado, "fuentes_declaradas").detalle


def test_investigacion_que_escribe_codigo_es_fallo():
    contexto = _contexto(cambiados=["src/core/a.py"])
    texto = _bloque({"resumen": "investigue y de paso toque codigo", "fuentes": ["README.md"]})
    resultado = gs.validar_salida("investigacion", texto, contexto=contexto)
    assert not resultado.ok
    assert "src/core/a.py" in _hallazgo(resultado, "cambios_fuera_de_permitido").detalle


# --------------------------------------------------------------------------- reintentos


def test_reintentos_tope_dos_y_feedback_con_el_motivo_exacto():
    llamadas: list[tuple[str, bool]] = []

    def ejecutar_reintento(motivo: str, *, solo_formato: bool) -> str:
        llamadas.append((motivo, solo_formato))
        return _bloque({"resumen": "corregido", "archivos_tocados": ["src/core/a.py"]})

    resultado = gs.validar_con_reintentos(
        "codigo",
        "respuesta sin bloque estructurado",
        contexto=_contexto(),
        ejecutar_reintento=ejecutar_reintento,
        max_intentos=5,
    )

    assert resultado.intentos == gs.MAX_INTENTOS_CLI == 2
    assert len(llamadas) == 1
    assert resultado.ok
    motivo, solo_formato = llamadas[0]
    assert gs.DELIMITADOR_INICIO in motivo
    assert solo_formato is True


def test_reintento_de_guardrail_no_es_solo_formato_y_lleva_el_motivo():
    llamadas: list[tuple[str, bool]] = []

    def ejecutar_reintento(motivo: str, *, solo_formato: bool) -> str:
        llamadas.append((motivo, solo_formato))
        return _bloque({"resumen": "sigo declarando mal", "archivos_tocados": ["src/core/a.py"]})

    contexto = _contexto(cambiados=["src/core/otro.py"])
    texto = _bloque({"resumen": "toque a.py", "archivos_tocados": ["src/core/a.py"]})
    resultado = gs.validar_con_reintentos(
        "codigo", texto, contexto=contexto, ejecutar_reintento=ejecutar_reintento
    )

    assert resultado.intentos == 2
    assert not resultado.ok
    motivo, solo_formato = llamadas[0]
    assert solo_formato is False
    assert "archivos_declarados_vs_git" in motivo
    assert "src/core/a.py" in motivo


def test_sin_ejecutor_de_reintento_hay_un_solo_intento():
    resultado = gs.validar_con_reintentos("codigo", "sin bloque", contexto=_contexto())
    assert resultado.intentos == 1
    assert not resultado.ok


def test_fallo_del_ejecutor_de_reintento_no_rompe_el_veredicto():
    def ejecutar_reintento(motivo: str, *, solo_formato: bool) -> str:
        raise RuntimeError("el despacho del reintento se cayo")

    resultado = gs.validar_con_reintentos(
        "codigo", "sin bloque", contexto=_contexto(), ejecutar_reintento=ejecutar_reintento
    )
    assert resultado.intentos == 1
    assert not resultado.ok


# --------------------------------------------------------------------------- descomposicion


def test_pedido_mixto_produce_subtareas_de_tipos_distintos():
    pedido = (
        "Implementa el modulo src/core/nuevo.py con tests de pytest. "
        "Investiga las alternativas de fuentes abiertas. "
        "Revisa el arbol genealogico del .ged."
    )
    subtareas = gs.descomponer_pedido(pedido)

    assert [s.tipo for s in subtareas] == ["codigo", "investigacion", "genealogia"]
    assert all(s.piloto for s in subtareas)
    assert subtareas[0].archivos == ["src/core/nuevo.py"]


def test_pedido_de_un_solo_tipo_produce_una_subtarea():
    subtareas = gs.descomponer_pedido("Implementa el modulo src/core/x.py con pytest y ruff.")
    assert len(subtareas) == 1
    assert subtareas[0].tipo == "codigo"


def test_subtareas_declaradas_se_validan_por_esquema():
    subtareas = gs.descomponer_pedido(
        "lo que sea", subtareas=[{"tipo": "codigo", "encargo": "haz x", "archivos": ["a.py"]}]
    )
    assert [s.tipo for s in subtareas] == ["codigo"]

    with pytest.raises(ValueError):
        gs.descomponer_pedido(
            "lo que sea", subtareas=[{"tipo": "codigo", "encargo": "x", "extra": 1}]
        )


def test_tipo_desconocido_es_error_claro():
    with pytest.raises(gs.ErrorTipoDesconocido):
        gs.validar_salida("astrologia", _bloque({"resumen": "x"}))
    with pytest.raises(gs.ErrorTipoDesconocido):
        gs.descomponer_pedido("lo que sea", subtareas=[{"tipo": "astrologia", "encargo": "x"}])


def test_tipo_no_piloto_se_reconoce_con_mensaje_claro():
    with pytest.raises(gs.ErrorTipoNoPiloto) as error:
        gs.validar_salida("documentacion", _bloque({"resumen": "x"}))
    assert "NO es piloto todavia" in str(error.value)

    subtareas = gs.descomponer_pedido(
        "lo que sea", subtareas=[{"tipo": "costos", "encargo": "mide el gasto"}]
    )
    assert subtareas[0].piloto is False
    assert "NO es piloto todavia" in (subtareas[0].aviso or "")


# --------------------------------------------------------------------------- redaccion


def test_lo_registrado_pasa_por_redactar_texto():
    secreto = "sk-or-v1-" + "a" * 32
    contexto = _contexto(cambiados=[])
    texto = _bloque({"resumen": f"la clave es {secreto}", "fuentes": ["README.md"]})
    resultado = gs.validar_salida("investigacion", texto, contexto=contexto)

    assert secreto not in json.dumps(resultado.a_dict())
    assert secreto not in gs.texto_informe(resultado)
