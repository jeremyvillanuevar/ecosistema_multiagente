"""SkillOpt proponer (S2.33): genera y evalua con el banco una mejora de SKILL.md.

Uso:
    python -m src.systems.skillopt.proponer --rol programador
    python -m src.systems.skillopt.proponer --rol programador --casos 2 --tope-usd 0.10
    python -m src.systems.skillopt.proponer --rol programador --sin-evaluar
"""

from __future__ import annotations

import argparse
import difflib
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from src.core import archivo_despachos, roles_repo
from src.core.consola import habilitar_utf8
from src.systems.evals import clon as clon_mod
from src.systems.evals import ejecutar_evals as runner
from src.systems.evals.juez import (
    JUEZ_DEFAULT,
    MODELO_JUEZ_AGY_DEFAULT,
    ejecutar_agy,
    seleccionar_muestra_calibracion,
)
from src.systems.evals.juez import juzgar as juzgar_real
from src.systems.evals.ruteo import cargar_casos, casos_de
from src.systems.skillopt._validacion import (
    DIR_LOGS_EVALS,
    DIR_PROPUESTAS,
    DIR_SKILLS,
    RAIZ_REPO,
    ErrorPropuesta,
    extraer_bloque_modelo_requerido,
    limpiar_respuesta_skill,
    normalizar_lf,
    sha256_texto,
    validar_skill_propuesto,
)
from src.systems.skillopt.lecciones import (
    RUTA_REGISTRO,
    ahora_lima_iso,
    lecciones_aprobadas_para_rol,
    sanitizar_sin_genealogia,
)

MODELO_AGY_DEFAULT = "gemini-4-hydrogen-high"
TOPE_USD_DEFAULT = 0.10


def _ahora_lima(ahora: datetime | None = None) -> datetime:
    if ahora is None:
        return datetime.now(archivo_despachos.ZONA_LIMA)
    if ahora.tzinfo is None:
        return ahora.replace(tzinfo=archivo_despachos.ZONA_LIMA)
    return ahora.astimezone(archivo_despachos.ZONA_LIMA)


def ultimos_resultados_rol(
    rol: str, *, dir_logs: Path | None = None
) -> tuple[str | None, list[dict]]:
    """Lee el ultimo `logs/evals/resultados_*.json` y extrae los casos del rol."""
    carpeta = Path(dir_logs or DIR_LOGS_EVALS)
    if not carpeta.exists():
        return None, []
    archivos = sorted(carpeta.glob("resultados_*.json"))
    for ruta in reversed(archivos):
        try:
            datos = json.loads(ruta.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        casos = (datos.get("tareas") or {}).get("casos") or []
        filtrados = [
            {
                "id": c.get("id"),
                "estado": c.get("estado"),
                "puntaje": c.get("puntaje"),
                "cumple_criterios": c.get("cumple_criterios"),
                "justificacion": sanitizar_sin_genealogia(c.get("justificacion") or "", maximo=220),
            }
            for c in casos
            if c.get("rol_esperado") == rol
        ]
        if filtrados:
            return ruta.name, filtrados
    return None, []


def construir_prompt_propuesta(
    rol: str,
    skill_actual: str,
    lecciones: list[dict],
    ultimos_evals: list[dict],
    archivo_evals: str | None = None,
) -> str:
    """Construye el prompt para que `agy` proponga el SKILL.md completo en solo lectura."""
    bloque_modelo = extraer_bloque_modelo_requerido(skill_actual)
    partes = [
        f"Eres un especialista en diseno de prompts y skills de agentes para el rol `{rol}`.",
        (
            "Reescribe y mejora el siguiente SKILL.md incorporando las lecciones aprobadas y las "
            "observaciones de evaluacion, sin alargarlo innecesariamente ni inventar herramientas."
        ),
        "REGLAS OBLIGATORIAS (el validador rechazara la propuesta si violas cualquiera):",
        (
            "1. Devuelve UNICAMENTE el contenido completo del nuevo SKILL.md (sin explicaciones fuera "
            "del documento ni bloques extra)."
        ),
        (
            "2. Conserva EXACTA, caracter por caracter, la seccion `## MODELO REQUERIDO (Directiva de Spawn)` "
            "y sus cuatro vinetas:\n" + bloque_modelo
        ),
        (
            "3. Si el SKILL.md actual empieza con frontmatter YAML (`--- ... ---`), conservalo con el mismo "
            "`name` y un `description` valido."
        ),
        (
            "4. Nunca elimines `PROHIBIDO` junto a `team_run_task`, no pongas letras de unidad (`C:\\`) ni "
            "incluyas secretos ni datos personales/genealogicos."
        ),
    ]
    if lecciones:
        lineas_lec = "\n".join(
            f"- [{item['id']}] ({item.get('rol') or 'general'}, {item.get('fuente')}): {item['texto']}"
            for item in lecciones
        )
        partes.append("Lecciones aprobadas para considerar:\n" + lineas_lec)
    else:
        partes.append("Lecciones aprobadas: ninguna registrada para este rol todavia.")

    if ultimos_evals:
        lineas_ev = "\n".join(
            f"- {c['id']}: estado={c['estado']}, puntaje={c['puntaje']}, "
            f"criterios={c['cumple_criterios']}, nota={c['justificacion']}"
            for c in ultimos_evals
        )
        origen = archivo_evals or "ultimo banco"
        partes.append(f"Ultimos resultados del banco ({origen}) para `{rol}`:\n" + lineas_ev)

    partes.append("SKILL.md ACTUAL:\n" + skill_actual)
    return "\n\n".join(partes)


def generar_skill_con_agy(
    prompt: str,
    *,
    modelo_agy: str = MODELO_AGY_DEFAULT,
    timeout_s: int = 660,
    ejecutar=subprocess.run,
    agy_bin: str | None = None,
) -> str:
    """Llama a `agy --model <modelo> --mode plan --sandbox --print-timeout 10m --output-format text -p`."""
    rc, stdout, stderr = ejecutar_agy(
        prompt,
        modelo=modelo_agy,
        print_timeout="10m",
        output_format="text",
        json_schema=None,
        timeout_s=timeout_s,
        ejecutar=ejecutar,
        agy_bin=agy_bin,
    )
    if rc != 0:
        detalle = (stderr or stdout or f"rc={rc}").strip()[:300]
        raise ErrorPropuesta(f"agy fallo al generar propuesta (rc={rc}): {detalle}")
    return stdout


def _resumen_caso_eval(caso_res: dict | None) -> dict:
    if not caso_res:
        return {
            "estado": "no_ejecutado",
            "puntaje": None,
            "cumple_criterios": None,
            "justificacion": "",
            "juez_usado": None,
            "modelo_juez_usado": None,
            "fallback_juez": False,
            "costo_agente_usd": 0.0,
            "costo_juez_usd": 0.0,
            "calibracion": None,
        }
    return {
        "estado": caso_res.get("estado"),
        "puntaje": caso_res.get("puntaje"),
        "cumple_criterios": caso_res.get("cumple_criterios"),
        "justificacion": sanitizar_sin_genealogia(caso_res.get("justificacion") or "", maximo=300),
        "juez_usado": caso_res.get("juez_usado"),
        "modelo_juez_usado": caso_res.get("modelo_juez_usado"),
        "fallback_juez": bool(caso_res.get("fallback_juez")),
        "costo_agente_usd": float(caso_res.get("costo_agente_usd") or 0.0),
        "costo_juez_usd": float(caso_res.get("costo_juez_usd") or 0.0),
        "calibracion": caso_res.get("calibracion"),
    }


def _contar_criterios_cumplidos(entrada: dict) -> tuple[int, int]:
    cumple = entrada.get("cumple_criterios")
    if not isinstance(cumple, list):
        return 0, 0
    return sum(1 for v in cumple if v is True), len(cumple)


def _etiqueta_juez(info: dict) -> str:
    juez = info.get("juez_usado")
    modelo = info.get("modelo_juez_usado")
    if juez and modelo:
        return f"{juez}:{modelo}"
    return str(juez or modelo or "-")


def _jueces_coinciden(antes: dict, despues: dict) -> bool:
    return (
        antes.get("juez_usado") == despues.get("juez_usado")
        and antes.get("modelo_juez_usado") == despues.get("modelo_juez_usado")
    )


def _es_par_valido(par: dict) -> bool:
    """True solo si ambas variantes terminaron ok, con puntaje y el mismo juez/modelo."""
    antes = par.get("antes") or {}
    despues = par.get("despues") or {}
    return (
        antes.get("estado") == "ok"
        and despues.get("estado") == "ok"
        and antes.get("puntaje") is not None
        and despues.get("puntaje") is not None
        and _jueces_coinciden(antes, despues)
    )


def _casos_no_concluyentes(pares: list[dict]) -> list[dict]:
    """Devuelve los casos sin par valido (estado != ok, sin puntaje o jueces distintos)."""
    problemas: list[dict] = []
    for par in pares:
        if _es_par_valido(par):
            continue
        antes = par.get("antes") or {}
        despues = par.get("despues") or {}
        detalles: list[str] = []
        for variante, info in (("antes", antes), ("despues", despues)):
            estado = info.get("estado")
            if estado != "ok":
                nota = " ".join(str(info.get("justificacion") or "").split())[:80]
                desc = f"{variante}={estado}"
                if nota:
                    desc += f" ({nota})"
                detalles.append(desc)
        if antes.get("estado") == "ok" and despues.get("estado") == "ok":
            if antes.get("puntaje") is None or despues.get("puntaje") is None:
                detalles.append("puntaje ausente")
            if not _jueces_coinciden(antes, despues):
                detalles.append(
                    f"jueces distintos ({_etiqueta_juez(antes)} vs {_etiqueta_juez(despues)})"
                )
        problemas.append(
            {
                "id": par.get("id"),
                "antes_estado": antes.get("estado"),
                "despues_estado": despues.get("estado"),
                "detalle": "; ".join(detalles) or "par invalido",
            }
        )
    return problemas


def _evaluar_antes_vs_despues(
    rol: str,
    skill_propuesto: str,
    *,
    casos_rol: list[dict],
    config: dict,
    tope_usd: float,
    api_key: str | None = None,
    ejecutar_tareas_fn=runner.ejecutar_tareas,
    despachar=runner.despachar_en_clon,
    juzgar=juzgar_real,
    juzgar_agy=None,
    preparar=clon_mod.preparar_clon,
    borrar=clon_mod.borrar_clon,
    git_status_fn=None,
    raiz: Path | None = None,
    dir_clones: Path | None = None,
    stamp: str = "skillopt",
    imprimir=print,
) -> dict:
    estimado = float(config["costo_estimado_caso_usd"])
    acumulado = 0.0
    detenido_por_tope = False
    muestra_cal = seleccionar_muestra_calibracion(
        [c["id"] for c in casos_rol],
        float(config.get("muestra_calibracion", 0.0)),
    )

    def _hook_propuesto(clon: Path, _caso: dict) -> None:
        destino = Path(clon) / "src" / "skills" / rol / "SKILL.md"
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_text(skill_propuesto, encoding="utf-8", newline="\n")

    pares: list[dict] = []
    resultados_planos: list[dict] = []

    for indice, caso in enumerate(casos_rol):
        cid = caso["id"]
        cal_ids = {cid} if cid in muestra_cal else set()

        if detenido_por_tope or acumulado + estimado > tope_usd:
            detenido_por_tope = True
            omitido = {
                "estado": "omitido_por_tope",
                "puntaje": None,
                "cumple_criterios": None,
                "justificacion": "No se corrio: tope de costo alcanzado.",
                "juez_usado": None,
                "modelo_juez_usado": None,
                "fallback_juez": False,
                "costo_agente_usd": 0.0,
                "costo_juez_usd": 0.0,
                "calibracion": None,
            }
            pares.append(
                {
                    "id": cid,
                    "consulta": sanitizar_sin_genealogia(caso.get("consulta") or "", maximo=220),
                    "antes": dict(omitido),
                    "despues": dict(omitido),
                    "delta_puntaje": None,
                }
            )
            continue

        cfg_antes = {**config, "tope_usd": round(max(0.0, tope_usd - acumulado), 6)}
        res_antes = ejecutar_tareas_fn(
            [caso],
            cfg_antes,
            api_key=api_key,
            despachar=despachar,
            juzgar=juzgar,
            juzgar_agy=juzgar_agy,
            preparar=preparar,
            borrar=borrar,
            hook_clon=None,
            muestra_calibracion_ids=cal_ids,
            git_status_fn=git_status_fn,
            raiz=raiz,
            dir_clones=dir_clones,
            stamp=f"{stamp}_a{indice}",
            imprimir=imprimir,
        )
        acumulado += float(res_antes.get("costo_total_usd") or 0.0)
        if res_antes.get("detenido_por_tope"):
            detenido_por_tope = True
        caso_antes_raw = (res_antes.get("casos") or [None])[0]
        if caso_antes_raw:
            resultados_planos.append(caso_antes_raw)

        if detenido_por_tope or acumulado + estimado > tope_usd:
            detenido_por_tope = True
            caso_despues_raw = {
                "estado": "omitido_por_tope",
                "puntaje": None,
                "cumple_criterios": None,
                "justificacion": "No se corrio: tope de costo alcanzado tras correr baseline.",
            }
        else:
            cfg_despues = {**config, "tope_usd": round(max(0.0, tope_usd - acumulado), 6)}
            res_despues = ejecutar_tareas_fn(
                [caso],
                cfg_despues,
                api_key=api_key,
                despachar=despachar,
                juzgar=juzgar,
                juzgar_agy=juzgar_agy,
                preparar=preparar,
                borrar=borrar,
                hook_clon=_hook_propuesto,
                muestra_calibracion_ids=cal_ids,
                git_status_fn=git_status_fn,
                raiz=raiz,
                dir_clones=dir_clones,
                stamp=f"{stamp}_p{indice}",
                imprimir=imprimir,
            )
            acumulado += float(res_despues.get("costo_total_usd") or 0.0)
            if res_despues.get("detenido_por_tope"):
                detenido_por_tope = True
            caso_despues_raw = (res_despues.get("casos") or [None])[0]
            if caso_despues_raw:
                resultados_planos.append(caso_despues_raw)

        antes = _resumen_caso_eval(caso_antes_raw)
        despues = _resumen_caso_eval(caso_despues_raw)
        par_provisional = {"antes": antes, "despues": despues}
        delta = (
            round(float(despues["puntaje"]) - float(antes["puntaje"]), 2)
            if _es_par_valido(par_provisional)
            else None
        )
        pares.append(
            {
                "id": cid,
                "consulta": sanitizar_sin_genealogia(caso.get("consulta") or "", maximo=220),
                "antes": antes,
                "despues": despues,
                "delta_puntaje": delta,
            }
        )

    pares_validos = [p for p in pares if _es_par_valido(p)]
    no_concluyentes = _casos_no_concluyentes(pares)
    puntajes_a = [float(p["antes"]["puntaje"]) for p in pares_validos]
    puntajes_d = [float(p["despues"]["puntaje"]) for p in pares_validos]
    medio_a = round(sum(puntajes_a) / len(puntajes_a), 2) if pares_validos else None
    medio_d = round(sum(puntajes_d) / len(puntajes_d), 2) if pares_validos else None
    delta_medio = (
        round(medio_d - medio_a, 2) if medio_a is not None and medio_d is not None else None
    )

    crit_ok_a = sum(_contar_criterios_cumplidos(p["antes"])[0] for p in pares_validos)
    crit_tot_a = sum(_contar_criterios_cumplidos(p["antes"])[1] for p in pares_validos)
    crit_ok_d = sum(_contar_criterios_cumplidos(p["despues"])[0] for p in pares_validos)
    crit_tot_d = sum(_contar_criterios_cumplidos(p["despues"])[1] for p in pares_validos)

    costo_agentes = sum(
        p["antes"]["costo_agente_usd"] + p["despues"]["costo_agente_usd"] for p in pares
    )
    costo_juez = sum(p["antes"]["costo_juez_usd"] + p["despues"]["costo_juez_usd"] for p in pares)

    calibrados = [
        {
            "id": r.get("id"),
            "puntaje_agy": r.get("puntaje"),
            "puntaje_openrouter": r["calibracion"]["puntaje_openrouter"],
            "diferencia": r["calibracion"]["diferencia"],
        }
        for r in resultados_planos
        if isinstance(r.get("calibracion"), dict)
        and r["calibracion"].get("estado") == "ok"
        and r.get("puntaje") is not None
    ]
    resumen_cal = None
    if calibrados:
        diffs = [abs(float(x["diferencia"])) for x in calibrados]
        resumen_cal = {
            "n": len(calibrados),
            "diferencia_media_abs": round(sum(diffs) / len(diffs), 2),
            "casos": calibrados,
        }

    return {
        "casos": pares,
        "resumen": {
            "casos_totales": len(casos_rol),
            "casos_evaluados": len(pares_validos),
            "casos_no_concluyentes": no_concluyentes,
            "puntaje_medio_antes": medio_a,
            "puntaje_medio_despues": medio_d,
            "delta_medio": delta_medio,
            "criterios_cumplidos_antes": f"{crit_ok_a}/{crit_tot_a}",
            "criterios_cumplidos_despues": f"{crit_ok_d}/{crit_tot_d}",
            "costo_agentes_usd": round(costo_agentes, 6),
            "costo_juez_usd": round(costo_juez, 6),
            "costo_total_usd": round(costo_agentes + costo_juez, 6),
            "detenido_por_tope": detenido_por_tope,
            "calibracion": resumen_cal,
        },
    }


def _recomendacion(evaluacion: dict, sin_evaluar: bool) -> str:
    if sin_evaluar:
        return "revisar_manual (sin evaluacion en banco)"
    resumen = evaluacion.get("resumen") or {}
    no_concluyentes = resumen.get("casos_no_concluyentes")
    if no_concluyentes is None:
        no_concluyentes = _casos_no_concluyentes(evaluacion.get("casos") or [])
    if no_concluyentes:
        motivos = "; ".join(f"{item['id']}: {item['detalle']}" for item in no_concluyentes)
        return f"no concluyente ({motivos})"
    delta = resumen.get("delta_medio")
    if resumen.get("casos_evaluados", 0) == 0 or delta is None:
        return "revisar_manual (sin casos evaluados)"
    if delta > 0:
        return f"aprobar (mejora +{delta:g} puntos)"
    if delta == 0:
        return "revisar_manual (puntaje medio sin cambio)"
    return f"descartar (regresion {delta:g} puntos)"


def _carpeta_unica(base: Path, nombre: str) -> Path:
    destino = base / nombre
    if not destino.exists():
        return destino
    indice = 2
    while (base / f"{nombre}_{indice}").exists():
        indice += 1
    return base / f"{nombre}_{indice}"


def _serializar_campo_yaml(texto: str, max_len: int) -> str:
    """Serializa un valor YAML entrecomillado con JSON garantizando largo <= max_len."""
    limpio = " ".join(str(texto or "").split())
    serializado = json.dumps(limpio, ensure_ascii=False)
    if len(serializado) <= max_len:
        return serializado
    t = limpio[: max(0, max_len - 2)]
    while len(json.dumps(t, ensure_ascii=False)) > max_len and t:
        t = t[:-1]
    return json.dumps(t, ensure_ascii=False)


def _render_resumen_md(
    *,
    rol: str,
    fecha_iso: str,
    stamp_dir: str,
    modelo_agy: str,
    lecciones: list[dict],
    evaluacion: dict,
    sin_evaluar: bool,
    recomendacion: str,
) -> str:
    fecha_corta = fecha_iso[:10]
    res = evaluacion["resumen"]
    tema = f"Propuesta SkillOpt {rol} ({stamp_dir[:13]})"
    if sin_evaluar or res["delta_medio"] is None or recomendacion.startswith("no concluyente"):
        resumen_ficha = f"Propuesta SkillOpt para {rol} ({recomendacion}). Pendiente de aprobacion."
    else:
        resumen_ficha = (
            f"SkillOpt {rol}: antes {res['puntaje_medio_antes']} -> despues "
            f"{res['puntaje_medio_despues']} (US$ {res['costo_total_usd']:.4f}). Pendiente."
        )
    tema_yaml = _serializar_campo_yaml(tema, 60)
    resumen_yaml = _serializar_campo_yaml(resumen_ficha, 200)
    no_concluyentes = res.get("casos_no_concluyentes") or []

    lineas = [
        "---",
        "tipo: propuesta",
        "estado: vigente",
        f"fecha: {fecha_corta}",
        f"tema: {tema_yaml}",
        f"resumen: {resumen_yaml}",
        "---",
        "",
        f"# Propuesta SkillOpt — `{rol}`",
        "",
        "- **Estado:** pendiente de aprobación",
        f"- **Fecha (Lima):** {fecha_iso}",
        f"- **Rol:** `{rol}`",
        f"- **Modelo generador (agy):** `{modelo_agy}`",
        f"- **Recomendación:** {recomendacion}",
        "",
        "## Lecciones aprobadas usadas",
        "",
    ]
    if lecciones:
        for item in lecciones:
            txt = sanitizar_sin_genealogia(item.get("texto") or "")
            lineas.append(f"- `{item['id']}` ({item.get('rol') or 'general'}, {item.get('fuente')}): {txt}")
    else:
        lineas.append("- _(ninguna lección aprobada para este rol)_")

    lineas.extend(
        [
            "",
            "## Evaluación en banco (antes vs después)",
            "",
            f"- **Casos evaluados (pares válidos):** {res['casos_evaluados']} / {res['casos_totales']} (promedios calculados solo con pares válidos)",
            f"- **Puntaje medio antes:** {res['puntaje_medio_antes']} _(solo pares válidos)_",
            f"- **Puntaje medio después:** {res['puntaje_medio_despues']} _(solo pares válidos)_",
            f"- **Delta medio:** {res['delta_medio']} _(solo pares válidos)_",
            f"- **Criterios cumplidos:** {res['criterios_cumplidos_antes']} -> {res['criterios_cumplidos_despues']}",
            (
                f"- **Costo total (US$):** {res['costo_total_usd']:.6f} "
                f"(agentes {res['costo_agentes_usd']:.6f} + juez {res['costo_juez_usd']:.6f})"
            ),
            f"- **Detenido por tope:** {res['detenido_por_tope']}",
            "",
        ]
    )
    if no_concluyentes:
        lineas.extend(
            [
                "### Casos no concluyentes",
                "",
                "La recomendación es **no concluyente** porque al menos un caso no tuvo un par válido comparable (`estado != ok` o jueces distintos; los promedios excluyen los pares inválidos):",
                "",
            ]
        )
        for item in no_concluyentes:
            lineas.append(f"- `{item['id']}`: {item['detalle']}")
        lineas.append("")
    if evaluacion["casos"]:
        lineas.extend(
            [
                "| Caso | Antes | Después | Delta | Juez |",
                "| :--- | :---: | :---: | :---: | :--- |",
            ]
        )
        for par in evaluacion["casos"]:
            a = par["antes"]
            d = par["despues"]
            if _jueces_coinciden(a, d):
                juez_txt = d.get("juez_usado") or a.get("juez_usado") or "-"
            else:
                juez_txt = f"{_etiqueta_juez(a)} / {_etiqueta_juez(d)}"
            delta_txt = par["delta_puntaje"] if par["delta_puntaje"] is not None else "-"
            lineas.append(
                f"| {par['id']} | {a['puntaje']} ({a['estado']}) | "
                f"{d['puntaje']} ({d['estado']}) | {delta_txt} | {juez_txt} |"
            )
        lineas.append("")

    lineas.extend(
        [
            "## Cómo aprobar y aplicar",
            "",
            "```powershell",
            f".venv\\Scripts\\python.exe -m src.systems.skillopt.aplicar --propuesta shared\\skillopt\\propuestas\\{stamp_dir} --aprobado-por Jeremy",
            "```",
            "",
        ]
    )
    return "\n".join(lineas)


def proponer_mejora(
    rol: str,
    *,
    modelo_agy: str = MODELO_AGY_DEFAULT,
    tope_usd: float = TOPE_USD_DEFAULT,
    n_casos: int | None = None,
    sin_evaluar: bool = False,
    dir_skills: Path | None = None,
    dir_propuestas: Path | None = None,
    dir_logs_evals: Path | None = None,
    ruta_registro: Path | None = None,
    casos: list[dict] | None = None,
    config_evals: dict | None = None,
    api_key: str | None = None,
    generar_fn=None,
    ejecutar_agy_fn=subprocess.run,
    ejecutar_tareas_fn=runner.ejecutar_tareas,
    despachar=runner.despachar_en_clon,
    juzgar=juzgar_real,
    juzgar_agy=None,
    preparar=clon_mod.preparar_clon,
    borrar=clon_mod.borrar_clon,
    git_status_fn=None,
    raiz: Path | None = None,
    dir_clones: Path | None = None,
    ahora: datetime | None = None,
    imprimir=print,
) -> dict:
    """Flujo completo de SkillOpt: junta contexto, propone con agy, evalua y guarda propuesta."""
    rol_norm = roles_repo.normalizar_rol(rol)
    if rol_norm not in roles_repo.cargar_roles_operativos():
        raise ErrorPropuesta(f"Rol desconocido: {rol!r}")
    if tope_usd < 0:
        raise ErrorPropuesta(f"tope_usd no puede ser negativo: {tope_usd}")
    if n_casos is not None and n_casos < 1:
        raise ErrorPropuesta("--casos debe ser >= 1")

    ruta_skill = Path(dir_skills or DIR_SKILLS) / rol_norm / "SKILL.md"
    if not ruta_skill.exists():
        raise ErrorPropuesta(f"No existe SKILL.md para {rol_norm!r}: {ruta_skill}")
    skill_actual = normalizar_lf(ruta_skill.read_text(encoding="utf-8"))
    if not extraer_bloque_modelo_requerido(skill_actual):
        raise ErrorPropuesta(
            f"El SKILL.md actual de {rol_norm!r} no tiene seccion MODELO REQUERIDO"
        )

    config = dict(config_evals if config_evals is not None else runner.cargar_config())
    todos_casos = casos if casos is not None else cargar_casos()
    casos_rol = [c for c in casos_de(todos_casos, "tarea") if c.get("rol_esperado") == rol_norm]
    if n_casos is not None:
        casos_rol = casos_rol[:n_casos]

    lecciones = lecciones_aprobadas_para_rol(rol_norm, registro=ruta_registro or RUTA_REGISTRO)
    archivo_evals, ultimos_evals = ultimos_resultados_rol(rol_norm, dir_logs=dir_logs_evals)
    prompt = construir_prompt_propuesta(
        rol_norm, skill_actual, lecciones, ultimos_evals, archivo_evals=archivo_evals
    )

    if generar_fn is not None:
        crudo = generar_fn(prompt, modelo_agy)
    else:
        crudo = generar_skill_con_agy(prompt, modelo_agy=modelo_agy, ejecutar=ejecutar_agy_fn)
    skill_propuesto = limpiar_respuesta_skill(crudo)
    errores = validar_skill_propuesto(skill_actual, skill_propuesto, rol_norm)
    if errores:
        raise ErrorPropuesta("Propuesta rechazada: " + "; ".join(errores))

    momento = _ahora_lima(ahora)
    fecha_iso = ahora_lima_iso(momento)
    stamp_base = f"{momento.strftime('%Y%m%d_%H%M')}_{rol_norm}"

    if sin_evaluar or not casos_rol:
        evaluacion = {
            "casos": [],
            "resumen": {
                "casos_totales": len(casos_rol),
                "casos_evaluados": 0,
                "casos_no_concluyentes": [],
                "puntaje_medio_antes": None,
                "puntaje_medio_despues": None,
                "delta_medio": None,
                "criterios_cumplidos_antes": "0/0",
                "criterios_cumplidos_despues": "0/0",
                "costo_agentes_usd": 0.0,
                "costo_juez_usd": 0.0,
                "costo_total_usd": 0.0,
                "detenido_por_tope": False,
                "calibracion": None,
            },
        }
    else:
        evaluacion = _evaluar_antes_vs_despues(
            rol_norm,
            skill_propuesto,
            casos_rol=casos_rol,
            config=config,
            tope_usd=float(tope_usd),
            api_key=api_key,
            ejecutar_tareas_fn=ejecutar_tareas_fn,
            despachar=despachar,
            juzgar=juzgar,
            juzgar_agy=juzgar_agy,
            preparar=preparar,
            borrar=borrar,
            git_status_fn=git_status_fn,
            raiz=raiz or RAIZ_REPO,
            dir_clones=dir_clones,
            stamp=stamp_base,
            imprimir=imprimir,
        )

    recomendacion = _recomendacion(evaluacion, sin_evaluar=sin_evaluar)
    evaluacion_json = {
        "rol": rol_norm,
        "fecha": fecha_iso,
        "modelo_agy": modelo_agy,
        "sha256_skill_base": sha256_texto(skill_actual),
        "sin_evaluar": bool(sin_evaluar),
        "tope_usd": float(tope_usd),
        "juez_configurado": str(config.get("juez") or JUEZ_DEFAULT).strip().lower(),
        "modelo_juez_agy": config.get("modelo_juez_agy", MODELO_JUEZ_AGY_DEFAULT),
        "modelo_juez_openrouter": config.get("modelo_juez"),
        "muestra_calibracion": config.get("muestra_calibracion", 0.0),
        "lecciones_usadas": [item["id"] for item in lecciones],
        "archivo_evals_previo": archivo_evals,
        "recomendacion": recomendacion,
        **evaluacion,
    }

    base_prop = Path(dir_propuestas or DIR_PROPUESTAS)
    base_prop.mkdir(parents=True, exist_ok=True)
    carpeta = _carpeta_unica(base_prop, stamp_base)
    carpeta.mkdir(parents=True, exist_ok=True)

    diff_txt = "".join(
        difflib.unified_diff(
            skill_actual.splitlines(keepends=True),
            skill_propuesto.splitlines(keepends=True),
            fromfile=f"a/src/skills/{rol_norm}/SKILL.md",
            tofile=f"b/src/skills/{rol_norm}/SKILL.md",
        )
    )
    resumen_md = _render_resumen_md(
        rol=rol_norm,
        fecha_iso=fecha_iso,
        stamp_dir=carpeta.name,
        modelo_agy=modelo_agy,
        lecciones=lecciones,
        evaluacion=evaluacion,
        sin_evaluar=sin_evaluar,
        recomendacion=recomendacion,
    )

    (carpeta / "SKILL.propuesto.md").write_text(skill_propuesto, encoding="utf-8", newline="\n")
    (carpeta / "cambios.diff").write_text(diff_txt, encoding="utf-8", newline="\n")
    (carpeta / "evaluacion.json").write_text(
        json.dumps(evaluacion_json, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    (carpeta / "resumen.md").write_text(resumen_md, encoding="utf-8", newline="\n")

    return {
        "rol": rol_norm,
        "propuesta_dir": str(carpeta),
        "estado": "pendiente de aprobación",
        "recomendacion": recomendacion,
        "lecciones_usadas": [item["id"] for item in lecciones],
        "resumen": evaluacion["resumen"],
    }


def main(argv=None) -> int:
    habilitar_utf8()
    parser = argparse.ArgumentParser(
        prog="python -m src.systems.skillopt.proponer",
        description="Genera y evalua con el banco una propuesta de mejora para un SKILL.md.",
    )
    parser.add_argument("--rol", required=True, help="Rol destino (p. ej. programador).")
    parser.add_argument(
        "--modelo-agy",
        default=MODELO_AGY_DEFAULT,
        help=f"Modelo de agy para proponer (default: {MODELO_AGY_DEFAULT}).",
    )
    parser.add_argument(
        "--tope-usd",
        type=float,
        default=TOPE_USD_DEFAULT,
        help=f"Tope de costo total en USD (default: {TOPE_USD_DEFAULT}).",
    )
    parser.add_argument("--casos", type=int, default=None, help="Primeros N casos de tarea del rol.")
    parser.add_argument(
        "--sin-evaluar",
        action="store_true",
        help="Genera la propuesta sin correr el banco de evaluacion.",
    )
    parser.add_argument("--registro", default=None, help="Ruta alternativa a lecciones_revisadas.jsonl.")
    parser.add_argument("--json", action="store_true", help="Salida JSON.")
    args = parser.parse_args(argv)

    try:
        resultado = proponer_mejora(
            args.rol,
            modelo_agy=args.modelo_agy,
            tope_usd=args.tope_usd,
            n_casos=args.casos,
            sin_evaluar=args.sin_evaluar,
            ruta_registro=Path(args.registro) if args.registro else None,
        )
    except (ErrorPropuesta, OSError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(resultado, ensure_ascii=False, indent=2))
    else:
        res = resultado["resumen"]
        print(
            f"Propuesta guardada en: {resultado['propuesta_dir']}\n"
            f"Estado: {resultado['estado']} | Recomendacion: {resultado['recomendacion']}\n"
            f"Casos evaluados: {res['casos_evaluados']}/{res['casos_totales']} | "
            f"Puntaje: {res['puntaje_medio_antes']} -> {res['puntaje_medio_despues']} | "
            f"Costo: US$ {res['costo_total_usd']:.4f}"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
