"""Pruebas unitarias del registro de lecciones revisadas (S2.33, tmp_path, sin red)."""

from __future__ import annotations

import json

import pytest

from src.core import archivo_despachos
from src.systems.skillopt import lecciones as lec


def _archivo_despachos_falso(tmp_path, *, texto_mvp: str, texto_s230: str | None = None):
    ruta = tmp_path / "archivo_despachos.md"
    partes = [
        '<a id="mvp"></a>',
        "## MVP (etapa anterior a S2.11)",
        "",
        "### Lecciones (IA, revisar)",
        "",
        "<!-- lecciones claves=abc123 -->",
        (
            "_Inferencia de un modelo (`@preset/ejecutor-cohere-fp8`) a partir del extracto de las "
            "corridas; no esta verificada: revisala antes de confiar en ella._ " + texto_mvp
        ),
        "",
    ]
    if texto_s230 is not None:
        partes.extend(
            [
                '<a id="s2-30"></a>',
                "## S2.30 Buzon",
                "",
                "### Lecciones (IA, revisar)",
                "",
                "<!-- lecciones claves=def456 -->",
                texto_s230,
                "",
            ]
        )
    ruta.write_text("\n".join(partes), encoding="utf-8")
    return ruta


def test_importar_es_idempotente_y_filtra_genealogia(tmp_path):
    registro = tmp_path / "lecciones.jsonl"
    archivo = _archivo_despachos_falso(
        tmp_path,
        texto_mvp="Fallos de escapado en PowerShell al pasar rutas.",
        texto_s230="El bisabuelo Manuel Villanueva nacio en 1885 segun el GEDCOM.",
    )

    r1 = lec.importar_lecciones(archivo_despachos_ruta=archivo, registro=registro)
    assert r1["importadas"] == 2
    assert r1["omitidas_duplicadas"] == 0

    # Segunda importacion: no duplica aunque una ya se aprobara
    lec.revisar_leccion("L001", estado="aprobada", revisor="Jeremy", registro=registro)
    r2 = lec.importar_lecciones(archivo_despachos_ruta=archivo, registro=registro)
    assert r2["importadas"] == 0
    assert r2["omitidas_duplicadas"] == 2

    items = lec.cargar_lecciones(registro)
    assert len(items) == 2
    assert items[0]["fuente"] == "lecciones_purga:MVP"
    assert items[0]["estado"] == "aprobada"
    assert "Inferencia de un modelo" not in items[0]["texto"]
    # Genealogia filtrada con el marcador canonico y sin apellidos/fechas historicas
    assert items[1]["texto"] == archivo_despachos.OMITIDO
    contenido = registro.read_text(encoding="utf-8")
    assert "Villanueva" not in contenido
    assert "1885" not in contenido


def test_agregar_filtros_y_solo_aprobadas_para_rol(tmp_path):
    registro = tmp_path / "lecciones.jsonl"
    l1 = lec.agregar_leccion(
        "Citar lineas exactas de pytest.", rol="programador", fuente="manual", registro=registro
    )
    l2 = lec.agregar_leccion(
        "Siempre responder en espanol.", rol=None, fuente="evals:res_1.json", registro=registro
    )
    l3 = lec.agregar_leccion(
        "No inventar rutas en Windows.", rol="documentador", fuente="manual", registro=registro
    )
    l4 = lec.agregar_leccion(
        "Datos de mi abuelo Rivera en FamilySearch.", rol="programador", registro=registro
    )
    assert l4["texto"] == archivo_despachos.OMITIDO

    lec.revisar_leccion(l1["id"], estado="aprobada", revisor="Jeremy", registro=registro)
    lec.revisar_leccion(l2["id"], estado="aprobada", revisor="Nexo", nota="ok", registro=registro)
    lec.revisar_leccion(l3["id"], estado="aprobada", revisor="Jeremy", registro=registro)
    lec.revisar_leccion(l4["id"], estado="aprobada", revisor="Nexo", registro=registro)

    assert len(lec.listar_lecciones(estado="aprobada", registro=registro)) == 4
    assert len(lec.listar_lecciones(rol="programador", registro=registro)) == 2
    assert len(lec.listar_lecciones(rol="general", registro=registro)) == 1

    # Solo aprobadas del rol + generales (excluye otro rol y excluye marcador omitido)
    para_prog = lec.lecciones_aprobadas_para_rol("programador", registro=registro)
    assert [x["id"] for x in para_prog] == [l1["id"], l2["id"]]


def test_revisar_solo_permite_jeremy_o_nexo(tmp_path):
    registro = tmp_path / "lecciones.jsonl"
    item = lec.agregar_leccion("Usar rutas relativas.", rol="programador", registro=registro)

    with pytest.raises(lec.ErrorLecciones, match="Jeremy o Nexo"):
        lec.revisar_leccion(item["id"], estado="aprobada", revisor="Cline", registro=registro)

    with pytest.raises(lec.ErrorLecciones, match="Jeremy o Nexo"):
        lec.revisar_leccion(item["id"], estado="descartada", revisor="agy", registro=registro)

    assert lec.cargar_lecciones(registro)[0]["estado"] == "pendiente"


def test_cli_flujo_completo(tmp_path, capsys):
    registro = tmp_path / "lecciones.jsonl"
    archivo = _archivo_despachos_falso(tmp_path, texto_mvp="Evitar comillas simples rotas.")
    assert lec.main(["importar", "--archivo", str(archivo), "--registro", str(registro)]) == 0
    assert lec.main(["agregar", "--rol", "programador", "--texto", "Correr ruff.", "--registro", str(registro)]) == 0
    assert lec.main(["revisar", "--id", "L002", "--estado", "aprobada", "--revisor", "Nexo", "--registro", str(registro)]) == 0
    capsys.readouterr()
    assert lec.main(["listar", "--estado", "aprobada", "--json", "--registro", str(registro)]) == 0

    salida = json.loads(capsys.readouterr().out)
    assert [x["id"] for x in salida] == ["L002"]


def test_cli_rechaza_revisor_invalido_con_rc1(tmp_path):
    registro = tmp_path / "lecciones.jsonl"
    lec.agregar_leccion("Leccion de prueba.", registro=registro)
    rc = lec.main(
        ["revisar", "--id", "L001", "--estado", "aprobada", "--revisor", "otro", "--registro", str(registro)]
    )
    assert rc == 1


def _decisiones_falso(tmp_path):
    ruta = tmp_path / "docs" / "memoria" / "decisiones.md"
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text(
        "---\n"
        "tipo: referencia\n"
        "---\n\n"
        "## Decisiones vigentes (`[ADR]`)\n\n"
        "### [ADR] ADR-001 · No debe importarse como correccion\n"
        "- **Decision:** algo.\n\n"
        "## Correcciones (`[CORRECCION]`)\n\n"
        "### [CORRECCION] COR-001 · No preguntar si sigo\n"
        "- **Corrección:** ejecutar de corrido dentro del alcance acordado.\n\n"
        "### [CORRECCION] Regla sin codigo explicito\n"
        "- **Corrección:** responder directo en el chat en **espanol**.\n\n"
        "### [CORRECCION] COR-099 · Dato genealogico prohibido\n"
        "- **Corrección:** El bisabuelo Manuel Villanueva nacio en 1885 segun el GEDCOM.\n\n"
        "## Criterio de promocion\n"
        "- Texto final fuera de correcciones.\n",
        encoding="utf-8",
    )
    return ruta


def test_validar_fuente_acepta_memoria_y_extrae_correcciones_sin_genealogia(tmp_path):
    assert lec.validar_fuente("memoria:COR-001") == "memoria:COR-001"
    assert lec.validar_fuente("memoria:decisiones.md") == "memoria:decisiones.md"
    with pytest.raises(lec.ErrorLecciones):
        lec.validar_fuente("memoria:")

    decisiones = _decisiones_falso(tmp_path)
    extraidas = lec.extraer_correcciones_memoria(decisiones)
    assert len(extraidas) == 2
    assert extraidas[0]["fuente"] == "memoria:COR-001"
    assert extraidas[0]["rol"] is None
    assert "No preguntar si sigo" in extraidas[0]["texto"]
    assert "**Corrección:**" not in extraidas[0]["texto"]
    assert extraidas[1]["fuente"] == "memoria:decisiones.md"
    assert "**espanol**" not in extraidas[1]["texto"]
    assert "espanol" in extraidas[1]["texto"]
    assert all("Villanueva" not in item["texto"] for item in extraidas)
    assert all(item["texto"] != archivo_despachos.OMITIDO for item in extraidas)


def test_sincronizar_lecciones_cierre_dry_run_idempotencia_e_invariantes(tmp_path):
    docs_dir = tmp_path / "docs"
    docs_dir.mkdir(parents=True, exist_ok=True)
    archivo = _archivo_despachos_falso(
        docs_dir,
        texto_mvp="Usar rutas relativas en pruebas.",
        texto_s230="Datos de mi abuelo Rivera en 1890.",
    )
    decisiones = _decisiones_falso(tmp_path)
    registro = tmp_path / "shared" / "lecciones_revisadas.jsonl"
    skill_md = tmp_path / "src" / "skills" / "programador" / "SKILL.md"
    skill_md.parent.mkdir(parents=True, exist_ok=True)
    skill_md.write_text("# Skill intacto\n", encoding="utf-8")

    # 1. dry_run=True no crea ni modifica el JSONL
    res_dry = lec.sincronizar_lecciones_cierre(raiz=tmp_path, dry_run=True)
    assert res_dry["dry_run"] is True
    assert res_dry["nuevas_detectadas"] == 3
    assert res_dry["importadas"] == 0
    assert res_dry["omitidas_duplicadas"] == 0
    assert res_dry["total"] == 0
    assert res_dry["por_fuente"] == {"archivo_despachos": 1, "memoria": 2}
    assert not registro.exists()

    # 2. dry_run=False escribe solo nuevas en estado pendiente y revisor None
    res_real = lec.sincronizar_lecciones_cierre(
        archivo_despachos_ruta=archivo,
        decisiones_ruta=decisiones,
        registro=registro,
        dry_run=False,
    )
    assert res_real["dry_run"] is False
    assert res_real["nuevas_detectadas"] == 3
    assert res_real["importadas"] == 3
    assert res_real["total"] == 3
    assert res_real["por_fuente"] == {"archivo_despachos": 1, "memoria": 2}
    assert registro.exists()

    cargadas = lec.cargar_lecciones(registro)
    assert len(cargadas) == 3
    assert all(item["estado"] == "pendiente" for item in cargadas)
    assert all(item["revisor"] is None for item in cargadas)
    assert all(item["fecha_revision"] is None for item in cargadas)
    assert all(item["texto"] != archivo_despachos.OMITIDO for item in cargadas)
    assert skill_md.read_text(encoding="utf-8") == "# Skill intacto\n"

    # 3. Segunda corrida es idempotente (aunque una leccion haya sido aprobada)
    lec.revisar_leccion("L001", estado="aprobada", revisor="Jeremy", registro=registro)
    res_dup = lec.sincronizar_lecciones_cierre(raiz=tmp_path, dry_run=False)
    assert res_dup["nuevas_detectadas"] == 0
    assert res_dup["importadas"] == 0
    assert res_dup["omitidas_duplicadas"] == 3
    assert res_dup["total"] == 3
    assert res_dup["por_fuente"] == {"archivo_despachos": 0, "memoria": 0}


def test_cli_importar_incluir_memoria_y_dry_run(tmp_path, capsys):
    archivo = _archivo_despachos_falso(tmp_path, texto_mvp="Evitar comillas rotas.")
    decisiones = _decisiones_falso(tmp_path)
    registro = tmp_path / "lecciones.jsonl"

    rc_dry = lec.main(
        [
            "importar",
            "--archivo",
            str(archivo),
            "--decisiones",
            str(decisiones),
            "--incluir-memoria",
            "--dry-run",
            "--registro",
            str(registro),
            "--json",
        ]
    )
    assert rc_dry == 0
    datos_dry = json.loads(capsys.readouterr().out)
    assert datos_dry["dry_run"] is True
    assert datos_dry["nuevas_detectadas"] == 3
    assert not registro.exists()

    rc_imp = lec.main(
        [
            "importar",
            "--archivo",
            str(archivo),
            "--decisiones",
            str(decisiones),
            "--incluir-memoria",
            "--registro",
            str(registro),
        ]
    )
    assert rc_imp == 0
    salida = capsys.readouterr().out
    assert "Importadas: 3" in salida
    assert len(lec.cargar_lecciones(registro)) == 3


def test_extraer_correcciones_prioriza_regla_y_mantiene_respaldo_sin_regla(tmp_path):
    decisiones = tmp_path / "decisiones.md"
    decisiones.write_text(
        "### [CORRECCION] COR-010 · Titulo largo historico\n"
        "- **Corrección:** contexto largo historico que no debe usarse si existe Regla.\n"
        "- **Regla:** Ejecutar pruebas y lint antes de cerrar.\n\n"
        "### [CORRECCION] COR-011 · Formato sin guion\n"
        "- **Corrección:** contexto historico.\n"
        "**Regla:** Verificar `git status` antes de subir.\n\n"
        "### [CORRECCION] COR-012 · Formato plano\n"
        "Regla: Usar rutas relativas en scripts.\n\n"
        "### [CORRECCION] COR-013 · Sin linea regla\n"
        "- **Corrección:** mantener titulo mas cuerpo cuando falta Regla.\n",
        encoding="utf-8",
    )

    extraidas = lec.extraer_correcciones_memoria(decisiones)
    assert len(extraidas) == 4
    assert extraidas[0]["fuente"] == "memoria:COR-010"
    assert extraidas[0]["tiene_regla"] is True
    assert extraidas[0]["texto"] == "Ejecutar pruebas y lint antes de cerrar."

    assert extraidas[1]["fuente"] == "memoria:COR-011"
    assert extraidas[1]["tiene_regla"] is True
    assert extraidas[1]["texto"] == "Verificar `git status` antes de subir."

    assert extraidas[2]["fuente"] == "memoria:COR-012"
    assert extraidas[2]["tiene_regla"] is True
    assert extraidas[2]["texto"] == "Usar rutas relativas en scripts."

    assert extraidas[3]["fuente"] == "memoria:COR-013"
    assert extraidas[3]["tiene_regla"] is False
    assert (
        extraidas[3]["texto"]
        == "COR-013 · Sin linea regla: mantener titulo mas cuerpo cuando falta Regla."
        or extraidas[3]["texto"]
        == "Sin linea regla: mantener titulo mas cuerpo cuando falta Regla."
    )


def test_regla_larga_y_respaldo_cortan_limpio_sin_partir_comandos(tmp_path):
    comando = "git diff --cached --name-only"
    texto_largo = ("Revisar cambios antes de confirmar. " * 16) + comando + " al final del flujo."
    assert len(texto_largo) > lec.MAX_TEXTO_LECCION

    decisiones = tmp_path / "decisiones.md"
    decisiones.write_text(
        f"### [CORRECCION] COR-020 · Regla excedida\n- **Regla:** {texto_largo}\n",
        encoding="utf-8",
    )
    extraidas = lec.extraer_correcciones_memoria(decisiones)
    assert len(extraidas) == 1
    assert len(extraidas[0]["texto"]) <= lec.MAX_TEXTO_LECCION
    assert extraidas[0]["texto"].endswith("…")

    # Respaldo directo en limite de palabra cuando el corte cae dentro de un comando (--cached)
    prefijo = "12345 " + ("palabra " * 74)  # 6 + 592 = 598 chars
    con_comando = prefijo + "--cached --name-only extra"
    assert len(con_comando) > lec.MAX_TEXTO_LECCION
    cortado = lec.sanitizar_sin_genealogia(con_comando)
    assert len(cortado) <= lec.MAX_TEXTO_LECCION
    assert cortado.endswith("…")
    assert "--cac" not in cortado

    # Sin cortar si cabe exacto en MAX_TEXTO_LECCION
    exacto = "a" * lec.MAX_TEXTO_LECCION
    assert lec.sanitizar_sin_genealogia(exacto) == exacto


def test_sincronizar_refresca_pendiente_con_regla_sin_tocar_aprobadas_ni_duplicar(tmp_path):
    docs_dir = tmp_path / "docs"
    docs_dir.mkdir(parents=True, exist_ok=True)
    _archivo_despachos_falso(docs_dir, texto_mvp="Leccion de despachos.")
    decisiones = tmp_path / "docs" / "memoria" / "decisiones.md"
    decisiones.parent.mkdir(parents=True, exist_ok=True)
    decisiones.write_text(
        "### [CORRECCION] COR-010 · Regla uno\n"
        "- **Corrección:** texto viejo largo.\n\n"
        "### [CORRECCION] COR-011 · Regla dos\n"
        "- **Corrección:** texto viejo aprobado.\n\n"
        "### [CORRECCION] COR-012 · Regla tres sin campo regla\n"
        "- **Corrección:** texto inicial sin regla.\n",
        encoding="utf-8",
    )
    registro = tmp_path / "shared" / "lecciones_revisadas.jsonl"

    r1 = lec.sincronizar_lecciones_cierre(raiz=tmp_path, dry_run=False)
    assert r1["importadas"] == 4
    assert r1["actualizadas"] == 0

    # Aprobar COR-011 (L003) antes del refresco
    lec.revisar_leccion("L003", estado="aprobada", revisor="Jeremy", nota="ok", registro=registro)
    antes = {item["id"]: dict(item) for item in lec.cargar_lecciones(registro)}

    # Agregar Regla: a COR-010 (pendiente) y COR-011 (aprobada), y cambiar cuerpo sin Regla en COR-012
    decisiones.write_text(
        "### [CORRECCION] COR-010 · Regla uno\n"
        "- **Corrección:** texto viejo largo.\n"
        "- **Regla:** Regla nueva concisa para COR-010.\n\n"
        "### [CORRECCION] COR-011 · Regla dos\n"
        "- **Corrección:** texto viejo aprobado.\n"
        "- **Regla:** Regla nueva que no debe tocar la aprobada.\n\n"
        "### [CORRECCION] COR-012 · Regla tres sin campo regla\n"
        "- **Corrección:** texto editado sin campo regla.\n",
        encoding="utf-8",
    )

    # dry_run detecta la actualizacion sin escribir
    r_dry = lec.sincronizar_lecciones_cierre(raiz=tmp_path, dry_run=True)
    assert r_dry["dry_run"] is True
    assert r_dry["actualizaciones_detectadas"] == 1
    assert r_dry["actualizadas"] == 0
    assert r_dry["nuevas_detectadas"] == 0
    assert lec.cargar_lecciones(registro)[1]["texto"] == antes["L002"]["texto"]

    # Ejecucion real actualiza solo COR-010 en sitio
    r2 = lec.sincronizar_lecciones_cierre(raiz=tmp_path, dry_run=False)
    assert r2["importadas"] == 0
    assert r2["actualizadas"] == 1
    assert r2["total"] == 4

    despues = {item["id"]: item for item in lec.cargar_lecciones(registro)}
    assert len(despues) == 4
    # L002 (COR-010) conserva metadatos y cambia solo texto
    assert despues["L002"]["texto"] == "Regla nueva concisa para COR-010."
    assert despues["L002"]["fecha"] == antes["L002"]["fecha"]
    assert despues["L002"]["fuente"] == "memoria:COR-010"
    assert despues["L002"]["estado"] == "pendiente"
    assert despues["L002"]["revisor"] is None
    assert despues["L002"]["fecha_revision"] is None
    assert despues["L002"]["nota"] is None
    # L003 (COR-011 aprobada) y L004 (COR-012 sin Regla:) quedan intactas
    assert despues["L003"] == antes["L003"]
    assert despues["L004"] == antes["L004"]

    # Segunda corrida es idempotente
    r3 = lec.sincronizar_lecciones_cierre(raiz=tmp_path, dry_run=False)
    assert r3["importadas"] == 0
    assert r3["actualizadas"] == 0
    assert r3["omitidas_duplicadas"] == 4
