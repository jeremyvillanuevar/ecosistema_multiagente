"""Pruebas hermeticas del archivo de despachos por version (encargo 35b, S2.29b).

Todas usan `tmp_path` para el archivo y para el changelog (nunca los reales; `conftest.py`
redirige `ECOSISTEMA_ARCHIVO_DESPACHOS` / `ECOSISTEMA_ESTADO_PROYECTO` a un temporal y falla la
sesion si una prueba escribe los de verdad). Fijan las garantias del modulo:

    1. una seccion por entrada de version del changelog, en su orden, con ancla estable;
    2. una linea por despacho con fecha de Lima, rol, modelo, costo/tokens y respuesta;
    3. idempotencia por clave de despacho (cerrar dos veces no duplica);
    4. la celda `Corridas: N · US$X · ver docs/archivo_despachos.md#<ancla>` del changelog;
    5. genealogia omitida, respuesta redactada y truncada;
    6. el cierre de `src.core.cierre` archiva la linea y el fallo del archivo no tumba el cierre;
    7. el backfill de grupos sin cierre (en seco y aplicado), con su version y su envoltorio legado.
"""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime, timedelta

import conftest as _c
from src.core import archivo_despachos, cierre
from src.core.archivo_despachos import (
    MAX_RESPUESTA,
    OMITIDO,
    ancla_de,
    backfill_purga,
    es_contenido_genealogico,
    redactar_respuesta,
    registrar_despacho,
    versiones_del_changelog,
)

# 2026-12-06 20:50 UTC = 15:50 en Lima (UTC-5).
AHORA = datetime(2026, 12, 6, 20, 50, tzinfo=UTC)

_CHANGELOG = """| Tarea | Estado | Evidencia | Corridas |
| :--- | :--- | :--- | :--- |
| S2.11 Alfa | Finalizado | x | |
| E3 Otra cosa | Finalizado | y | |
| S2.12 Beta | Finalizado | z | |
"""


def _changelog(tmp_path, texto=_CHANGELOG):
    ruta = tmp_path / "ESTADO_PROYECTO.md"
    ruta.write_text(texto, encoding="utf-8")
    return ruta


def _registrar(tmp_path, **kwargs):
    """Registra un despacho contra rutas temporales; devuelve (resultado, archivo, changelog)."""
    changelog = kwargs.pop("changelog", None) or _changelog(tmp_path)
    archivo = kwargs.pop("archivo", None) or (tmp_path / "archivo_despachos.md")
    datos = {
        "clave": "c1",
        "rol": "programador",
        "modelo": "deepseek/deepseek-v4.1-flash",
        "costo_usd": 0.0123,
        "tokens_in": 10,
        "tokens_out": 2,
        "respuesta": "listo",
        "version": "S2.11",
        "ahora": AHORA,
        "archivo": archivo,
        "changelog": changelog,
    }
    datos.update(kwargs)
    return registrar_despacho(**datos), archivo, changelog


def test_ancla_estable_por_version():
    assert ancla_de("S2.11") == "s2-11"
    assert ancla_de("S2.29") == "s2-29"
    assert ancla_de("S2.29b") == "s2-29b"


def test_versiones_del_changelog_solo_lee_entradas_s2(tmp_path):
    versiones = versiones_del_changelog(_changelog(tmp_path))

    assert [item["version"] for item in versiones] == ["S2.11", "S2.12"]
    assert versiones[0]["titulo"] == "S2.11 Alfa"
    assert versiones[1]["ancla"] == "s2-12"


def test_crea_la_seccion_y_actualiza_la_celda_corridas(tmp_path):
    resultado, archivo, changelog = _registrar(tmp_path)

    texto = archivo.read_text(encoding="utf-8")
    assert '<a id="s2-11"></a>' in texto
    assert "## S2.11 Alfa" in texto
    assert (
        "- 2026-12-06 15:50 (Lima) · programador · deepseek/deepseek-v4.1-flash · "
        "US$0.012300 · tokens 10/2 · listo <!-- clave=c1 costo=0.012300000 -->"
    ) in texto
    assert resultado["corridas"] == 1
    fila = next(
        linea
        for linea in changelog.read_text(encoding="utf-8").splitlines()
        if linea.startswith("| S2.11 ")
    )
    assert "Corridas: 1 · US$0.0123 · ver docs/archivo_despachos.md#s2-11" in fila


def test_secciones_en_el_mismo_orden_que_el_changelog(tmp_path):
    _registrar(tmp_path, clave="b", version="S2.12")
    _, archivo, _ = _registrar(tmp_path, clave="a", version="S2.11")

    texto = archivo.read_text(encoding="utf-8")
    assert texto.index("## S2.11 Alfa") < texto.index("## S2.12 Beta")
    assert "## E3 Otra cosa" not in texto  # E3 no es una entrada de version S2.x


def test_idempotente_por_clave_de_despacho(tmp_path):
    primero, archivo, _ = _registrar(tmp_path)
    segundo, _, _ = _registrar(tmp_path, respuesta="otra respuesta")

    assert primero.get("duplicado") is not True
    assert segundo["duplicado"] is True
    texto = archivo.read_text(encoding="utf-8")
    assert texto.count("<!-- clave=c1 ") == 1
    assert texto.count("- 2026-12-06") == 1


def test_respuesta_redactada_y_truncada(tmp_path):
    largo = "token=secreto123 " + ("palabra " * 60)
    _, archivo, _ = _registrar(tmp_path, respuesta=largo)

    linea = next(
        fila
        for fila in archivo.read_text(encoding="utf-8").splitlines()
        if fila.startswith("- ")
    )
    respuesta = linea.split(" · ")[-1].split(" <!-- ")[0]
    assert "secreto123" not in respuesta
    assert "token=***" in respuesta
    assert respuesta.endswith("…")
    assert len(respuesta) <= MAX_RESPUESTA


def test_genealogia_se_omite(tmp_path):
    assert redactar_respuesta("Los padres de Jeremy son A y B") == OMITIDO
    assert redactar_respuesta("listo", rol="consulta-genealogia") == OMITIDO
    assert redactar_respuesta("Nacido en 1842 en Lima") == OMITIDO
    assert es_contenido_genealogico("arbol GEDCOM de la familia") is True
    assert es_contenido_genealogico("compilé y las pruebas pasan") is False

    _, archivo, _ = _registrar(tmp_path, rol="consulta-genealogia", respuesta="padre: X")
    assert OMITIDO in archivo.read_text(encoding="utf-8")


def test_campos_faltantes_dicen_no_registrado(tmp_path):
    _, archivo, _ = _registrar(
        tmp_path,
        rol=None,
        modelo=None,
        costo_usd=None,
        tokens_in=None,
        tokens_out=None,
        respuesta="",
    )

    linea = next(
        fila
        for fila in archivo.read_text(encoding="utf-8").splitlines()
        if fila.startswith("- ")
    )
    assert " · no registrado · no registrado · US$ no registrado · tokens no registrados · " in linea
    assert linea.endswith("no registrado <!-- clave=c1 costo=0.000000000 -->")


# --- Version vigente (JSON de configuracion) y guardia de conftest -------------------------


def _config(tmp_path, version="S2.11"):
    ruta = tmp_path / "config_archivo_despachos.json"
    ruta.write_text(
        json.dumps(
            {
                "version_vigente": version,
                "archivo": "docs/archivo_despachos.md",
                "changelog": "shared/ESTADO_PROYECTO.md",
            }
        ),
        encoding="utf-8",
    )
    return ruta


def test_la_version_vigente_sale_del_json_de_configuracion(tmp_path, monkeypatch):
    monkeypatch.setenv("ECOSISTEMA_ARCHIVO_DESPACHOS_CONFIG", str(_config(tmp_path, "S2.12")))

    resultado, archivo, _ = _registrar(tmp_path, version=None)

    assert resultado["version"] == "S2.12"
    assert "## S2.12 Beta" in archivo.read_text(encoding="utf-8")


def test_conftest_redirige_y_vigila_los_documentos_reales():
    from pathlib import Path

    archivo_env = Path(os.environ["ECOSISTEMA_ARCHIVO_DESPACHOS"]).resolve()
    changelog_env = Path(os.environ["ECOSISTEMA_ESTADO_PROYECTO"]).resolve()

    assert archivo_env != _c.DIR_ARCHIVO_REAL
    assert changelog_env != _c.DIR_CHANGELOG_REAL
    assert _c.DIR_ARCHIVO_REAL.name == "archivo_despachos.md"
    assert _c.DIR_CHANGELOG_REAL.name == "ESTADO_PROYECTO.md"


# --- Cierre automatico: cierre.py archiva y es fail-soft -----------------------------------


def _salida(tmp_path, texto="Respuesta final del hijo"):
    """Salida y meta de un despacho cerrable (`deleg_abc123.*`) en `tmp_path`."""
    eventos = [
        {
            "ts": "2026-12-06T20:50:49.998Z",
            "type": "agent_event",
            "event": {"type": "iteration_start", "iteration": 1},
        },
        {
            "ts": "2026-12-06T20:51:00.000Z",
            "type": "agent_event",
            "event": {"type": "done", "reason": "completed", "text": texto, "iterations": 2},
        },
        {
            "ts": "2026-12-06T20:51:01.000Z",
            "type": "run_result",
            "finishReason": "completed",
            "iterations": 2,
            "usage": {"inputTokens": 100, "outputTokens": 10, "totalCost": 0.02},
            "text": texto,
            "model": {"id": "@preset/ejecutor-cohere-fp8", "provider": "openrouter"},
        },
    ]
    salida = tmp_path / "deleg_abc123.out.json"
    salida.write_text("\n".join(json.dumps(evento) for evento in eventos) + "\n", encoding="utf-8")
    meta = {
        "agent_id": "programador",
        "clave": "abc123",
        "panel": str(tmp_path / "ledger.jsonl"),
        "pid": 1,
    }
    (tmp_path / "deleg_abc123.meta.json").write_text(json.dumps(meta), encoding="utf-8")
    return salida


def test_el_cierre_archiva_el_despacho(tmp_path, monkeypatch):
    archivo = tmp_path / "archivo_despachos.md"
    changelog = _changelog(tmp_path)
    monkeypatch.setenv("ECOSISTEMA_ARCHIVO_DESPACHOS", str(archivo))
    monkeypatch.setenv("ECOSISTEMA_ESTADO_PROYECTO", str(changelog))
    monkeypatch.setenv("ECOSISTEMA_ARCHIVO_DESPACHOS_CONFIG", str(_config(tmp_path)))
    monkeypatch.setattr("src.core.cierre.registrar_procedencia", lambda *a, **k: None)

    resultado = cierre.cerrar_despacho(_salida(tmp_path), returncode=0)

    assert resultado["estado"] == "completado"
    texto = archivo.read_text(encoding="utf-8")
    assert "<!-- clave=abc123 costo=0.020000000 -->" in texto
    assert "programador" in texto
    assert "@preset/ejecutor-cohere-fp8" in texto
    assert "Respuesta final del hijo" in texto
    fila = next(
        linea
        for linea in changelog.read_text(encoding="utf-8").splitlines()
        if linea.startswith("| S2.11 ")
    )
    assert "Corridas: 1 · US$0.0200 · ver docs/archivo_despachos.md#s2-11" in fila


def test_el_fallo_del_archivo_no_tumba_el_cierre(monkeypatch):
    def _romper(*_args, **_kwargs):
        raise OSError("disco lleno")

    monkeypatch.setattr(archivo_despachos, "registrar_cierre", _romper)

    assert cierre._archivar_en_archivo({"clave": "x"}, None) is None


# --- Backfill unico de los grupos sin cierre -----------------------------------------------


def _salida_vieja(ruta, eventos):
    """Escribe un `out.json` con `eventos` y le pone un mtime de hace 10 dias (purgable)."""
    ruta.write_text("\n".join(json.dumps(evento) for evento in eventos) + "\n", encoding="utf-8")
    antiguo = (datetime.now(UTC) - timedelta(days=10)).timestamp()
    os.utime(ruta, (antiguo, antiguo))
    return ruta


_EVENTOS_VIEJOS = [
    {
        "ts": "2026-12-06T20:50:49.998Z",
        "type": "agent_event",
        "event": {"type": "iteration_start", "iteration": 1},
    },
    {
        "ts": "2026-12-06T20:51:00.000Z",
        "type": "agent_event",
        "event": {
            "type": "done",
            "reason": "completed",
            "text": "Entrega lista como rol-arquitecto",
        },
    },
    {
        "ts": "2026-12-06T20:51:01.000Z",
        "type": "run_result",
        "finishReason": "completed",
        "usage": {"inputTokens": 100, "outputTokens": 10, "totalCost": 0.02},
        "text": "Entrega lista como rol-arquitecto",
        "model": {"id": "deepseek/deepseek-v4.1-flash", "provider": "openrouter"},
    },
]


def test_backfill_en_seco_no_escribe_y_aplicar_escribe(tmp_path, monkeypatch):
    monkeypatch.setattr(archivo_despachos, "_commits_cercanos", lambda *a, **k: [])
    logs = tmp_path / "logs"
    logs.mkdir()
    _salida_vieja(logs / "deleg_viejo1.out.json", _EVENTOS_VIEJOS)
    archivo = tmp_path / "archivo_despachos.md"
    changelog = _changelog(tmp_path)
    fechas = {"S2.11": datetime(2026, 12, 13, tzinfo=UTC)}

    seco = backfill_purga(
        aplicar=False, directorio=logs, archivo=archivo, changelog=changelog, fechas=fechas
    )

    assert [grupo["tag"] for grupo in seco["grupos"]] == ["viejo1"]
    grupo = seco["grupos"][0]
    # 6-dic: ninguna version S2.x existia ese dia => etapa anterior (MVP), no S2.11.
    assert grupo["version"] == archivo_despachos.VERSION_ANTERIOR == "MVP"
    assert "etapa anterior" in grupo["motivo_version"]
    assert grupo["rol"] == "arquitecto-ecosistema"  # alias legado normalizado al SSOT
    assert grupo["modelo"] == "deepseek/deepseek-v4.1-flash"
    assert grupo["costo_usd"] == 0.02
    assert not archivo.exists(), "el backfill en seco no debe escribir"

    aplicado = backfill_purga(
        aplicar=True, directorio=logs, archivo=archivo, changelog=changelog, fechas=fechas
    )

    texto = archivo.read_text(encoding="utf-8")
    assert '<a id="mvp"></a>' in texto
    assert "## MVP (etapa anterior a S2.11)" in texto
    assert texto.index("## MVP (etapa anterior a S2.11)") < texto.index("## S2.11 Alfa")
    assert "clave=viejo1 costo=0.020000000" in texto
    assert aplicado["escritos"][0]["corridas"] == 1


def test_version_vigente_ese_dia_segun_los_commits(tmp_path):
    """Un despacho del 14-dic va a la version que ya existia (S2.11), no a la etapa anterior."""
    fechas = {
        "S2.11": datetime(2026, 12, 13, tzinfo=UTC),
        "S2.12": datetime(2026, 12, 14, tzinfo=UTC),
    }
    changelog = _changelog(tmp_path)

    version, motivo = archivo_despachos._version_para_fecha(
        datetime(2026, 12, 14, 12, tzinfo=UTC),
        fechas,
        versiones_del_changelog(changelog),
    )

    assert version == "S2.12"
    assert "vigente ese dia" in motivo


def test_las_lecciones_van_al_final_y_los_despachos_antes(tmp_path):
    """El bloque «### Lecciones (IA, revisar)» se conserva y un despacho nuevo va antes."""
    changelog = _changelog(tmp_path)
    archivo = tmp_path / "archivo_despachos.md"
    registrar_despacho(
        clave="uno",
        rol="programador",
        respuesta="primero",
        version="S2.11",
        ahora=AHORA,
        archivo=archivo,
        changelog=changelog,
    )

    archivo_despachos.escribir_lecciones(
        "S2.11", ["uno"], "En estas corridas se evidencio un error que tuvo que ver con X.",
        archivo=archivo, changelog=changelog,
    )
    assert archivo_despachos.claves_lecciones("S2.11", archivo=archivo, changelog=changelog) == [
        "uno"
    ]

    registrar_despacho(
        clave="dos",
        rol="programador",
        respuesta="segundo",
        version="S2.11",
        ahora=AHORA,
        archivo=archivo,
        changelog=changelog,
    )

    texto = archivo.read_text(encoding="utf-8")
    assert texto.count("\n### Lecciones (IA, revisar)\n") == 1
    assert texto.index("clave=dos") < texto.index("\n### Lecciones (IA, revisar)\n")
    assert texto.count("<!-- lecciones claves=uno -->") == 1


def test_backfill_lee_el_envoltorio_legado_y_omite_genealogia(tmp_path, monkeypatch):
    monkeypatch.setattr(archivo_despachos, "_commits_cercanos", lambda *a, **k: [])
    logs = tmp_path / "logs"
    logs.mkdir()
    eventos = [
        {
            "ts": "2026-12-06T19:57:46.286Z",
            "type": "agent_event",
            "event": {
                "type": "usage",
                "inputTokens": 3841,
                "outputTokens": 103,
                "totalCost": 0.00037867,
            },
        },
        {
            "ts": "2026-12-06T19:58:00.000Z",
            "type": "agent_event",
            "event": {
                "type": "done",
                "reason": "completed",
                "text": "El padre es Max y la madre Maria",
            },
        },
    ]
    envoltorio = {
        "agent_id": "rol-genealogia",
        "provider": "openrouter",
        "model": "google/gemini-3.5-flash-lite",
        "returncode": 0,
        "stdout": "\n".join(json.dumps(evento) for evento in eventos),
        "stderr": "",
    }
    ruta = logs / "deleg_jeremy.out.json"
    ruta.write_text(
        "2026-12-06 14:57:43,574 - Auditoria - INFO - EJECUCION INICIADA\n"
        + json.dumps(envoltorio, indent=2),
        encoding="utf-8",
    )
    antiguo = (datetime.now(UTC) - timedelta(days=10)).timestamp()
    os.utime(ruta, (antiguo, antiguo))
    archivo = tmp_path / "archivo_despachos.md"

    resultado = backfill_purga(
        aplicar=False,
        directorio=logs,
        archivo=archivo,
        changelog=_changelog(tmp_path),
        fechas={"S2.11": datetime(2026, 12, 13, tzinfo=UTC)},
    )

    grupo = resultado["grupos"][0]
    assert grupo["rol"] == "consulta-genealogia"
    assert grupo["modelo"] == "google/gemini-3.5-flash-lite"
    assert grupo["costo_usd"] == 0.00037867
    assert grupo["hora"].startswith("2026-12-06T14:57")  # hora de Lima, no UTC
    assert grupo["respuesta"] == OMITIDO


def test_rutas_cierre_relativas_conserva_puntos_de_dotfiles():
    rutas = archivo_despachos.rutas_cierre_relativas(
        config={
            "archivo": "./.oculto/despachos.md",
            "changelog": "././.estado.md",
        }
    )
    assert rutas == (".oculto/despachos.md", ".estado.md")
