"""Pruebas de `src/core/procedencia_openrouter.py` — SIN red (todo el transporte es simulado).

Reglas que estas pruebas protegen (F3 del roadmap de procedencia de modelos, US0):
    - Con un modelo real en la respuesta, la evidencia es `verificada`.
    - Con 401/402/408/429/502/503 (y cualquier otro error), la evidencia es `sin_evidencia` con
      motivo: NUNCA `verificado` por defecto (fail-closed).
    - JSON invalido, respuesta vacia, campo ausente o timeout no rompen: dan `sin_evidencia`.
    - La llave del proposito no aparece ni en la salida ni en los errores.
"""

from __future__ import annotations

import http.client
import io
import json
import urllib.error

import pytest

from src.core import procedencia_openrouter as po
from src.core.gate_modelos import EVIDENCIA_SIN, EVIDENCIA_VERIFICADA
from src.core.llaves_proposito import LlavePropositoError, PropositoDesconocidoError

# Llave FALSA: sirve para comprobar que el valor no se filtra (no es un secreto real).
CLAVE_FALSA = "sk-or-v1-clave-falsa-de-prueba-0000"

# Formas reales medidas el 20-dic-2026 contra la API (recortadas a lo que usa el modulo).
PRESET_OK = {
    "data": {
        "id": "46ae7429-ab61-4e11-8ae3-95946c1b8d86",
        "slug": "ejecutor-cohere-fp8",
        "designated_version": {
            "config": {
                "model": "deepseek/deepseek-v4.1-flash-1017",
                "provider": {
                    "only": ["Cohere"],
                    "quantizations": ["fp8"],
                    "allow_fallbacks": False,
                },
            }
        },
    }
}
GENERACION_OK = {
    "data": {
        "id": "gen-1797729777-lDewyVfaOjQc9UTPO30z",
        "model": "deepseek/deepseek-v4.1-flash-20261017",
        "provider_name": "Cohere",
        "total_cost": 1.71e-06,
        "preset_id": "46ae7429-ab61-4e11-8ae3-95946c1b8d86",
    }
}


def transporte_fijo(estado: int | None, cuerpo, visto: list | None = None):
    """Transporte simulado que devuelve siempre `(estado, cuerpo)` y anota las peticiones."""

    def transporte(url: str, cabeceras: dict[str, str], timeout: float):
        if visto is not None:
            visto.append({"url": url, "cabeceras": dict(cabeceras), "timeout": timeout})
        crudo = cuerpo if isinstance(cuerpo, bytes) else json.dumps(cuerpo).encode("utf-8")
        return estado, crudo

    return transporte


def transporte_que_falla(error: BaseException):
    """Transporte simulado que lanza `error` (timeout, DNS, conexion rechazada...)."""

    def transporte(url: str, cabeceras: dict[str, str], timeout: float):
        raise error

    return transporte


def cliente_con(transporte, clave: str = CLAVE_FALSA, proposito: str = "pruebas-juez"):
    """Cliente REAL con transporte y llave inyectados: no toca la red ni lee archivos de llaves."""
    return po.ClienteOpenRouter(
        proposito=proposito,
        obtener_clave=lambda _proposito: clave,
        transporte=transporte,
        timeout=1.0,
    )


def salidas(resolucion: po.Resolucion) -> str:
    """Todo lo que el modulo puede imprimir de una resolucion, junto (para buscar filtraciones)."""
    return "\n".join((po.formatear(resolucion), po.resolucion_json(resolucion)))


# --- Camino feliz ---------------------------------------------------------------------------


def test_preset_devuelve_el_modelo_configurado_y_usa_la_llave_en_la_cabecera():
    visto: list = []
    resolucion = po.resolver_preset(
        "@preset/ejecutor-cohere-fp8", cliente_con(transporte_fijo(200, PRESET_OK, visto))
    )
    assert resolucion.verificado is True
    assert resolucion.evidencia == EVIDENCIA_VERIFICADA
    assert resolucion.modelo_real == "deepseek/deepseek-v4.1-flash-1017"
    assert resolucion.fuente == po.FUENTE_PRESET
    assert resolucion.alcance == po.ALCANCE_CONFIGURADO
    assert resolucion.proveedores == ("Cohere",)
    assert resolucion.cuantizaciones == ("fp8",)
    assert resolucion.permite_fallbacks is False
    assert visto[0]["url"] == f"{po.URL_BASE}/presets/ejecutor-cohere-fp8"
    assert visto[0]["cabeceras"]["Authorization"] == f"Bearer {CLAVE_FALSA}"


def test_preset_admite_la_forma_modelo_arroba_preset():
    visto: list = []
    po.resolver_preset(
        "deepseek/deepseek-v4.1-flash@preset/ejecutor-cohere-fp8",
        cliente_con(transporte_fijo(200, PRESET_OK, visto)),
    )
    assert visto[0]["url"].endswith("/presets/ejecutor-cohere-fp8")


def test_generacion_devuelve_el_modelo_que_sirvio_con_costo_y_proveedor():
    visto: list = []
    resolucion = po.resolver_generacion(
        "gen-1797729777-lDewyVfaOjQc9UTPO30z", cliente_con(transporte_fijo(200, GENERACION_OK, visto))
    )
    assert resolucion.verificado is True
    assert resolucion.modelo_real == "deepseek/deepseek-v4.1-flash-20261017"
    assert resolucion.fuente == po.FUENTE_GENERACION
    assert resolucion.alcance == po.ALCANCE_SERVIDO
    assert resolucion.proveedor_real == "Cohere"
    assert resolucion.costo_usd == pytest.approx(1.71e-06)
    assert resolucion.generacion_id == "gen-1797729777-lDewyVfaOjQc9UTPO30z"
    assert visto[0]["url"].endswith("/generation?id=gen-1797729777-lDewyVfaOjQc9UTPO30z")


def test_verificar_prefiere_la_generacion_sobre_el_alias():
    resolucion = po.verificar(
        "@preset/ejecutor-cohere-fp8",
        generacion_id="gen-1797729777-lDewyVfaOjQc9UTPO30z",
        cliente=cliente_con(transporte_fijo(200, GENERACION_OK)),
    )
    assert resolucion.alcance == po.ALCANCE_SERVIDO
    assert resolucion.modelo_real == "deepseek/deepseek-v4.1-flash-20261017"


def test_verificar_resuelve_el_alias_sin_id_de_generacion():
    resolucion = po.verificar(
        "@preset/ejecutor-cohere-fp8", cliente=cliente_con(transporte_fijo(200, PRESET_OK))
    )
    assert resolucion.verificado is True
    assert resolucion.alcance == po.ALCANCE_CONFIGURADO


# --- Fail-closed: errores HTTP, JSON roto, campos ausentes y red caida -----------------------


@pytest.mark.parametrize("estado", [401, 402, 408, 429, 502, 503, 404, 500])
def test_http_de_error_da_sin_evidencia_con_motivo(estado):
    cliente = cliente_con(transporte_fijo(estado, {"error": {"message": "x", "code": estado}}))
    for resolucion in (
        po.resolver_preset("@preset/ejecutor-cohere-fp8", cliente),
        po.resolver_generacion("gen-1", cliente),
    ):
        assert resolucion.verificado is False
        assert resolucion.evidencia == EVIDENCIA_SIN
        assert resolucion.estado_http == estado
        assert str(estado) in resolucion.motivo


@pytest.mark.parametrize("estado", [401, 402, 408, 429, 502, 503])
def test_los_codigos_conocidos_tienen_motivo_propio(estado):
    assert estado in po.MOTIVOS_HTTP
    assert po.motivo_http(estado) == po.MOTIVOS_HTTP[estado]


@pytest.mark.parametrize("cuerpo", [b"", b"<html>no es json</html>", b"[1, 2, 3]", b"null"])
def test_json_invalido_o_vacio_no_rompe(cuerpo):
    cliente = cliente_con(transporte_fijo(200, cuerpo))
    preset = po.resolver_preset("@preset/ejecutor-cohere-fp8", cliente)
    generacion = po.resolver_generacion("gen-1", cliente)
    assert preset.verificado is False
    assert "config.model" in preset.motivo
    assert generacion.verificado is False
    assert "sin datos interpretables" in generacion.motivo


@pytest.mark.parametrize(
    "cuerpo",
    [
        {"data": None},
        {"data": {"designated_version": None}},
        {"data": {"designated_version": {"config": {}}}},
        {"data": {"designated_version": {"config": {"model": "   "}}}},
    ],
)
def test_preset_sin_config_model_no_se_da_por_verificado(cuerpo):
    resolucion = po.resolver_preset("@preset/ejecutor-cohere-fp8", cliente_con(transporte_fijo(200, cuerpo)))
    assert resolucion.verificado is False
    assert resolucion.modelo_real == ""
    assert "config.model" in resolucion.motivo


@pytest.mark.parametrize("cuerpo", [{"data": {}}, {"data": {"model": ""}}, {"data": {"model": None}}])
def test_generacion_sin_model_no_se_da_por_verificado(cuerpo):
    resolucion = po.resolver_generacion("gen-1", cliente_con(transporte_fijo(200, cuerpo)))
    assert resolucion.verificado is False
    assert resolucion.modelo_real == ""


@pytest.mark.parametrize(
    "error",
    [
        TimeoutError("se agoto el tiempo"),
        urllib.error.URLError("sin ruta al host"),
        ConnectionResetError("conexion reiniciada"),
    ],
)
def test_timeout_y_red_caida_no_rompen(error):
    cliente = cliente_con(transporte_que_falla(error))
    for resolucion in (
        po.resolver_preset("@preset/ejecutor-cohere-fp8", cliente),
        po.resolver_generacion("gen-1", cliente),
    ):
        assert resolucion.verificado is False
        assert resolucion.evidencia == EVIDENCIA_SIN
        assert "sin respuesta del servicio" in resolucion.motivo
        assert type(error).__name__ in resolucion.motivo


def test_sin_llave_del_proposito_no_rompe():
    def sin_llave(_proposito):
        raise LlavePropositoError("Proposito 'pruebas-juez': falta el archivo de llaves <ruta>")

    cliente = po.ClienteOpenRouter(
        obtener_clave=sin_llave, transporte=transporte_fijo(200, PRESET_OK)
    )
    resolucion = po.resolver_preset("@preset/ejecutor-cohere-fp8", cliente)
    assert resolucion.verificado is False
    assert "sin llave del proposito" in resolucion.motivo


def test_proposito_desconocido_no_rompe():
    def desconocido(_proposito):
        raise PropositoDesconocidoError("Proposito de llave desconocido: 'otro'")

    cliente = po.ClienteOpenRouter(
        obtener_clave=desconocido, transporte=transporte_fijo(200, PRESET_OK)
    )
    assert po.resolver_preset("@preset/ejecutor-cohere-fp8", cliente).verificado is False


def test_sin_fuente_de_verificacion_es_sin_evidencia():
    resolucion = po.verificar("openai/gpt-4o-mini")
    assert resolucion.verificado is False
    assert resolucion.evidencia == EVIDENCIA_SIN
    assert "sin fuente de verificacion" in resolucion.motivo


def test_resolucion_por_defecto_es_fail_closed():
    resolucion = po.Resolucion()
    assert resolucion.verificado is False
    assert resolucion.evidencia == EVIDENCIA_SIN
    assert resolucion.modelo_real == ""


def test_generacion_sin_identificador_es_sin_evidencia():
    resolucion = po.resolver_generacion("   ")
    assert resolucion.verificado is False
    assert "falta el id de generacion" in resolucion.motivo


@pytest.mark.parametrize(
    ("declarado", "esperado"),
    [
        ("@preset/ejecutor-cohere-fp8", "ejecutor-cohere-fp8"),
        ("deepseek/deepseek-v4.1-flash@preset/otro", "otro"),
        ("@preset/slug-con-barra/", "slug-con-barra"),
        ("openai/gpt-4o-mini", None),
        ("", None),
        ("@preset/", None),
    ],
)
def test_slug_de_preset(declarado, esperado):
    assert po.slug_de_preset(declarado) == esperado


# --- Correcciones de la revision de agy (F3) -------------------------------------------------


@pytest.mark.parametrize(
    "error",
    [
        http.client.IncompleteRead(b"resto"),
        http.client.BadStatusLine("basura"),
        http.client.HTTPException("fallo del protocolo"),
    ],
)
def test_http_exception_del_transporte_no_lanza_y_da_sin_evidencia(error):
    """`HTTPException` NO es `OSError`: sin capturarla se escapaba y rompia «nunca lanza por red»."""
    cliente = cliente_con(transporte_que_falla(error))
    for resolucion in (
        po.resolver_preset("@preset/ejecutor-cohere-fp8", cliente),
        po.resolver_generacion("gen-1", cliente),
        po.verificar("@preset/ejecutor-cohere-fp8", cliente=cliente),
    ):
        assert resolucion.verificado is False
        assert resolucion.evidencia == EVIDENCIA_SIN
        assert "sin respuesta del servicio" in resolucion.motivo
        assert type(error).__name__ in resolucion.motivo


class _CuerpoRastreado(io.BytesIO):
    """Cuerpo de respuesta que anota si alguien lo cerro."""

    def __init__(self, datos: bytes = b'{"data": {"model": "x"}}') -> None:
        super().__init__(datos)
        self.cerrado = False

    def close(self) -> None:
        self.cerrado = True
        super().close()


def test_el_http_error_se_cierra_despues_de_leer_su_cuerpo(monkeypatch):
    """Un `HTTPError` es una respuesta abierta: leerla sin cerrarla deja el socket colgado."""
    cuerpo = _CuerpoRastreado(b'{"error": {"code": 429}}')

    def urlopen(_peticion, timeout=None):
        raise urllib.error.HTTPError("https://x/y", 429, "Too Many Requests", {}, cuerpo)

    monkeypatch.setattr(po.urllib.request, "urlopen", urlopen)
    estado, crudo = po.transporte_urllib("https://x/y", {}, 1.0)
    assert estado == 429
    assert crudo == b'{"error": {"code": 429}}'
    assert cuerpo.cerrado is True


def test_el_http_error_se_cierra_aunque_falle_la_lectura(monkeypatch):
    """Si `read()` revienta, el `finally` igual cierra el cuerpo."""
    cuerpo = _CuerpoRastreado()

    def read_que_falla(*_args, **_kwargs):
        raise OSError("lectura rota")

    cuerpo.read = read_que_falla

    def urlopen(_peticion, timeout=None):
        raise urllib.error.HTTPError("https://x/y", 502, "Bad Gateway", {}, cuerpo)

    monkeypatch.setattr(po.urllib.request, "urlopen", urlopen)
    with pytest.raises(OSError):
        po.transporte_urllib("https://x/y", {}, 1.0)
    assert cuerpo.cerrado is True


@pytest.mark.parametrize(
    "declarado",
    [
        "@preset/../credits",
        "@preset/a/b",
        "@preset/..",
        "deepseek/x@preset/../../keys",
        "@preset/slug/../otro",
    ],
)
def test_slug_con_barra_o_puntos_suspendidos_se_rechaza_sin_peticion(declarado):
    """El slug va en la RUTA autenticada: `@preset/../credits` pediria otra ruta del host."""
    assert po.slug_de_preset(declarado) is None
    visto: list = []
    cliente = cliente_con(transporte_fijo(200, PRESET_OK, visto))
    resolucion = po.verificar(declarado, cliente=cliente)
    assert resolucion.verificado is False
    assert visto == []  # no se hizo NINGUNA peticion
    assert "sin fuente de verificacion" in resolucion.motivo


def test_el_slug_valido_se_cita_sin_dejar_barras_libres():
    visto: list = []
    cliente = cliente_con(transporte_fijo(200, PRESET_OK, visto))
    po.resolver_preset("@preset/ejecutor-cohere-fp8", cliente)
    assert visto[0]["url"] == f"{po.URL_BASE}/presets/ejecutor-cohere-fp8"


@pytest.mark.parametrize("generacion_id", ["   ", "", "\t\n", None])
def test_generacion_id_vacio_o_de_solo_espacios_cae_a_la_via_del_preset(generacion_id):
    visto: list = []
    cliente = cliente_con(transporte_fijo(200, PRESET_OK, visto))
    resolucion = po.verificar(
        "@preset/ejecutor-cohere-fp8", generacion_id=generacion_id, cliente=cliente
    )
    assert resolucion.verificado is True
    assert resolucion.alcance == po.ALCANCE_CONFIGURADO
    assert resolucion.modelo_real == "deepseek/deepseek-v4.1-flash-1017"
    assert visto[0]["url"].endswith("/presets/ejecutor-cohere-fp8")


def test_modelo_mas_generacion_conserva_el_declarado_original():
    resolucion = po.verificar(
        "@preset/ejecutor-cohere-fp8",
        generacion_id="gen-1797729777-lDewyVfaOjQc9UTPO30z",
        cliente=cliente_con(transporte_fijo(200, GENERACION_OK)),
    )
    assert resolucion.declarado == "@preset/ejecutor-cohere-fp8"  # no lo pisa el id
    assert resolucion.generacion_id == "gen-1797729777-lDewyVfaOjQc9UTPO30z"
    assert resolucion.alcance == po.ALCANCE_SERVIDO


def test_sin_modelo_declarado_la_generacion_queda_como_declarado():
    resolucion = po.verificar(
        "", generacion_id="gen-1", cliente=cliente_con(transporte_fijo(200, GENERACION_OK))
    )
    assert resolucion.declarado == "gen-1"


def test_formatear_redacta_proveedores_y_cuantizaciones():
    resolucion = po.Resolucion(
        declarado="@preset/ejecutor-cohere-fp8",
        verificado=True,
        modelo_real="deepseek/deepseek-v4.1-flash-1017",
        fuente=po.FUENTE_PRESET,
        alcance=po.ALCANCE_CONFIGURADO,
        proveedores=("sk-or-v1-abc123", "Cohere"),
        cuantizaciones=("api_key=sk-or-v1-abc123", "fp8"),
        estado_http=200,
    )
    texto = po.formatear(resolucion)
    assert "sk-or-v1-abc123" not in texto
    assert po._REDACTADO in texto
    assert "Cohere" in texto
    assert "fp8" in texto


@pytest.mark.parametrize(
    ("valor", "esperado"),
    [
        (["Cohere", None, 3, "  ", "fp8"], ("Cohere", "fp8")),
        ([None], ()),
        ([1, 2.5, True], ()),
        ("Cohere", ()),
        (None, ()),
    ],
)
def test_textos_ignora_nulos_y_no_textos(valor, esperado):
    assert po._textos(valor) == esperado


def test_un_null_en_los_proveedores_no_se_cuela_como_texto():
    cuerpo = {
        "data": {
            "designated_version": {
                "config": {
                    "model": "deepseek/deepseek-v4.1-flash-1017",
                    "provider": {"only": [None, "Cohere"], "quantizations": [None, "fp8"]},
                }
            }
        }
    }
    cliente = cliente_con(transporte_fijo(200, cuerpo))
    resolucion = po.resolver_preset("@preset/ejecutor-cohere-fp8", cliente)
    assert resolucion.proveedores == ("Cohere",)
    assert resolucion.cuantizaciones == ("fp8",)
    assert "None" not in po.formatear(resolucion)


# --- La llave NUNCA aparece ---------------------------------------------------------------


def test_la_llave_no_aparece_en_la_salida_ni_en_el_json():
    resolucion = po.resolver_preset(
        "@preset/ejecutor-cohere-fp8", cliente_con(transporte_fijo(200, PRESET_OK))
    )
    texto = salidas(resolucion)
    assert CLAVE_FALSA not in texto
    assert "Bearer" not in texto
    assert resolucion.modelo_real in texto  # la salida si dice lo que importa


def test_la_llave_no_aparece_ni_cuando_el_servicio_la_repite_en_el_error():
    cuerpo = {"error": {"message": f"Incorrect API key provided: {CLAVE_FALSA}", "code": 401}}
    resolucion = po.resolver_generacion("gen-1", cliente_con(transporte_fijo(401, cuerpo)))
    texto = salidas(resolucion)
    assert resolucion.verificado is False
    assert CLAVE_FALSA not in texto


def test_la_llave_no_aparece_cuando_falla_la_red():
    resolucion = po.resolver_preset(
        "@preset/ejecutor-cohere-fp8",
        cliente_con(transporte_que_falla(TimeoutError(f"timeout con {CLAVE_FALSA}"))),
    )
    texto = salidas(resolucion)
    assert resolucion.verificado is False
    assert CLAVE_FALSA not in texto


@pytest.mark.parametrize(
    "texto",
    [
        "Authorization: Bearer sk-or-v1-abc123",
        "api_key=sk-or-v1-abc123",
        "token: sk-or-v1-abc123",
    ],
)
def test_redactar_oculta_credenciales(texto):
    limpio = po.redactar(texto)
    assert "sk-or-v1-abc123" not in limpio
    assert po._REDACTADO in limpio


def test_redactar_acota_textos_largos():
    assert len(po.redactar("x" * 1000)) == po._MAX_TEXTO


# --- CLI -----------------------------------------------------------------------------------


def test_cli_json_y_check_en_verde(monkeypatch, capsys):
    cliente = cliente_con(transporte_fijo(200, PRESET_OK))
    monkeypatch.setattr(po, "ClienteOpenRouter", lambda **_kwargs: cliente)
    codigo = po.main(["--modelo", "@preset/ejecutor-cohere-fp8", "--json", "--check"])
    salida = capsys.readouterr().out.strip()
    assert codigo == 0
    datos = json.loads(salida)  # UNA sola linea JSON parseable
    assert datos["verificado"] is True
    assert datos["evidencia"] == EVIDENCIA_VERIFICADA
    assert datos["modelo_real"] == "deepseek/deepseek-v4.1-flash-1017"
    assert datos["alcance"] == po.ALCANCE_CONFIGURADO
    assert CLAVE_FALSA not in salida


def test_cli_check_falla_sin_evidencia(monkeypatch, capsys):
    cliente = cliente_con(transporte_fijo(429, {}))
    monkeypatch.setattr(po, "ClienteOpenRouter", lambda **_kwargs: cliente)
    codigo = po.main(["--modelo", "@preset/ejecutor-cohere-fp8", "--check"])
    salida = capsys.readouterr().out
    assert codigo == 1
    assert "sin_evidencia" in salida
    assert "limite de tasa (429)" in salida


def test_cli_sin_argumentos_es_error_de_uso(capsys):
    with pytest.raises(SystemExit) as fallo:
        po.main([])
    assert fallo.value.code == 2
    assert "--modelo" in capsys.readouterr().err


def test_cli_solo_con_generacion(monkeypatch, capsys):
    cliente = cliente_con(transporte_fijo(200, GENERACION_OK))
    monkeypatch.setattr(po, "ClienteOpenRouter", lambda **_kwargs: cliente)
    codigo = po.main(["--generacion", "gen-1797729777-lDewyVfaOjQc9UTPO30z", "--json", "--check"])
    datos = json.loads(capsys.readouterr().out.strip())
    assert codigo == 0
    assert datos["alcance"] == po.ALCANCE_SERVIDO
    assert datos["proveedor_real"] == "Cohere"
    assert datos["costo_usd"] == pytest.approx(1.71e-06)


def test_el_cliente_real_usa_el_transporte_de_la_biblioteca_estandar():
    assert po.ClienteOpenRouter()._transporte is po.transporte_urllib


