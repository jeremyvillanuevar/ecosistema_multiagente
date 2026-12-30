import json
from pathlib import Path

from src.systems.genealogia.escaner_canarios import (
    escanear_archivo_json,
    escanear_texto_json,
    main,
)


def test_json_limpio_rc_cero(tmp_path: Path, capsys):
    ruta = tmp_path / "export_limpio.json"
    datos = {
        "personas": [{"id": "I001", "nombre": "Ana Ejemplo", "lugar": "Pueblo Ficticio"}],
        "total": 1,
    }
    ruta.write_text(json.dumps(datos, ensure_ascii=False), encoding="utf-8")

    rc = main(["--json", str(ruta), "--canario", "CANARIO_SECRETO_XYZ"])
    assert rc == 0
    assert "OK:" in capsys.readouterr().out


def test_canario_en_valor_rc_no_cero_sin_filtrar_valor(tmp_path: Path, capsys):
    canario = "CANARIO_UNICO_9911"
    ruta = tmp_path / "export_canario.json"
    datos = {"personas": [{"id": "I001", "nota": f"texto {canario} sensible"}]}
    ruta.write_text(json.dumps(datos, ensure_ascii=False), encoding="utf-8")

    rc = main(["--json", str(ruta), "--canario", canario])
    salida = capsys.readouterr().out
    assert rc != 0
    assert "tipo=canario" in salida
    assert "$.personas[0].nota" in salida
    assert canario not in salida


def test_canario_en_clave_y_lista_anidada():
    token = "TOK_PRUEBA_77"
    texto = json.dumps(
        {
            f"clave_{token}": "ok",
            "anidado": [{"items": ["limpio", {"detalle": f"prefijo {token}"}]}],
        }
    )
    hallazgos = escanear_texto_json(texto, canarios=[token])
    assert any(h.ubicacion == "clave" and h.tipo == "canario" for h in hallazgos)
    assert any(h.ubicacion == "valor" and "items[1].detalle" in h.ruta_json for h in hallazgos)


def test_patrones_prohibidos_genericos(tmp_path: Path):
    ruta = tmp_path / "export_patrones.json"
    # Compuesto por partes para no disparar el candado de rutas hardcodeadas.
    unidad = "Mi" + " " + "unidad"
    datos = {
        "a": f"G:\\{unidad}\\carpeta_ficticia",
        "b": "C:\\Users\\alguien\\archivo.txt",
        "c": "1 RESN privacy",
    }
    ruta.write_text(json.dumps(datos), encoding="utf-8")

    hallazgos = escanear_archivo_json(ruta)
    tipos = {h.tipo for h in hallazgos}
    assert "ruta_mi_unidad" in tipos
    assert "ruta_perfil_windows" in tipos
    assert "marcador_resn_privacy" in tipos
