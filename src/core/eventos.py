"""Lectura de la salida JSONL del hijo y de sus rutas hermanas.

Responsabilidad unica: interpretar lo que `cline-cli --json` dejo en `deleg_<tag>.out.json`.
Itera los eventos tolerando lineas vacias o corruptas (la salida se escribe de forma incremental),
localiza el evento `done` y el `run_result` del cierre, saca el modelo que Cline registro de verdad
(gobernanza de modelos: la fuente del veredicto de procedencia) y extrae las metricas de uso/costo
que alimentan el ledger, el tope de presupuesto y la cache.

Tambien resuelve las rutas HERMANAS de la salida (`deleg_<tag>.meta.json`, `.cierre.json`,
`.tope.json`, `.iteraciones.json`): son la convencion compartida entre el lanzamiento, el cierre y
el monitor, y por eso viven juntas y no repartidas.

Esta separado porque es lectura pura de un formato externo: no lanza procesos ni escribe estado, de
modo que `presupuesto` y el monitoreo pueden reutilizarla. Lo usan `delegacion` y sus tests.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from src.core.clasificacion_fallos import extraer_metricas_agy, parsear_agy_done
from src.core.gate_modelos import extraer_modelo_agent_event, extraer_modelo_run_result
from src.core.qa_verificador import redactar_linea

_TIPOS_EVENTO_DONE = ("done",)
MAX_TEXTO_PARCIAL = 600
_MARCA_TRUNCADO = "…[truncado]"
_HERRAMIENTAS_EDICION = frozenset({"editor", "replace_in_file", "write_to_file", "edit_file"})
_HERRAMIENTAS_COMANDO = frozenset({"run_commands", "execute_command"})
_PATRON_HIJO_SALIDA = re.compile(r"deleg_([A-Za-z0-9_-]+)\.out\.json")
_TAGS_PLANTILLA = frozenset({"tag", "hijo"})


def _iterar_eventos_jsonl(ruta):
    """Genera los objetos JSON ya parseados del archivo de salida JSONL del hijo (tolerante).

    Ignora lineas vacias o corruptas: la salida del hijo se escribe de forma incremental, por
    lo que la ultima linea puede estar a medias mientras el proceso sigue vivo.
    """
    try:
        with open(ruta, encoding="utf-8", errors="replace") as f:
            for linea in f:
                linea = linea.strip()
                if not linea:
                    continue
                try:
                    yield json.loads(linea)
                except json.JSONDecodeError:
                    continue
    except OSError:
        return


def buscar_evento_done(ruta_salida):
    """Devuelve el evento que marca el FIN del hijo si ya esta en la salida, o None.

    El hijo (`cline-cli --json`) emite eventos JSONL; el cierre llega como:
      - {"type": "agent_event", "event": {"type": "done", ...}}   (evento explicito del agente)
      - {"type": "run_result", "finishReason": "completed", ...}  (cierre del proceso, respaldo)
    Se prioriza el evento `done`; si solo esta el `run_result`, se usa como respaldo.
    """
    done = None
    run_result = None
    for obj in _iterar_eventos_jsonl(ruta_salida):
        if not isinstance(obj, dict):
            continue
        evento = obj.get("event")
        if isinstance(evento, dict) and evento.get("type") in _TIPOS_EVENTO_DONE:
            done = evento
        if obj.get("type") == "run_result":
            run_result = obj
    crudo = done if done is not None else run_result
    if crudo is None:
        obj = parsear_agy_done(ruta_salida)
        if obj is None:
            return None
        metricas = extraer_metricas_agy(obj)
        resp = obj.get("response")
        return {
            "type": "done",
            "tipo": "done",
            "motor": "agy",
            "reason": "completed",
            "texto": resp.strip() if isinstance(resp, str) else "",
            "iteraciones": metricas.get("iterations"),
            "uso": obj.get("usage") if isinstance(obj.get("usage"), dict) else obj.get("stats"),
            "metricas": metricas,
            "crudo": obj,
        }
    return {
        "tipo": "done" if done is not None else "run_result",
        "reason": crudo.get("reason") or crudo.get("finishReason"),
        "texto": crudo.get("text") or "",
        "iteraciones": crudo.get("iterations"),
        "uso": crudo.get("usage"),
        "crudo": crudo,
    }


def buscar_run_result(ruta_salida):
    """Ultimo evento `run_result` (cierre del proceso hijo) del JSONL, o None si aun no esta."""
    ultimo = None
    for obj in _iterar_eventos_jsonl(ruta_salida):
        if isinstance(obj, dict) and obj.get("type") == "run_result":
            ultimo = obj
    return ultimo


def buscar_modelo_despacho(ruta_salida):
    """Modelo que Cline registro en la salida del despacho: `((model.id, model.provider), origen)`.

    Orden de busqueda (el mas fiable primero):
      1. el ULTIMO `run_result` que traiga `model` (origen `"run_result"`; forma actual 14-dic);
      2. si no hay, el PRIMER `agent_event` con `model` (origen `"agent_event"`; salidas antiguas).

    None si ninguna fuente trae el modelo (=> procedencia UNKNOWN, nunca se asume MATCH).
    Tolerante a lineas corruptas del JSONL.
    """
    run_result = None
    for obj in _iterar_eventos_jsonl(ruta_salida):
        if isinstance(obj, dict) and obj.get("type") == "run_result" and obj.get("model") is not None:
            run_result = obj  # se queda con el ULTIMO run_result que traiga modelo
    hallado = extraer_modelo_run_result(run_result) if run_result is not None else None
    if hallado is not None:
        return hallado, "run_result"
    for obj in _iterar_eventos_jsonl(ruta_salida):
        hallado = extraer_modelo_agent_event(obj)
        if hallado is not None:
            return hallado, "agent_event"
    return None


def extraer_conversation_ids(ruta_salida) -> set[str]:
    """Conjunto de `conversationId` no vacios presentes en la salida JSONL del hijo."""
    ids: set[str] = set()
    for obj in _iterar_eventos_jsonl(ruta_salida):
        if not isinstance(obj, dict):
            continue
        cid = obj.get("conversationId")
        if isinstance(cid, str) and cid.strip():
            ids.add(cid.strip())
        ev = obj.get("event")
        if isinstance(ev, dict):
            ev_cid = ev.get("conversationId")
            if isinstance(ev_cid, str) and ev_cid.strip():
                ids.add(ev_cid.strip())
    return ids


def buscar_bloqueo_barrera(ruta_salida) -> dict | None:
    """Busca en `<carpeta de salida>/barrera_comandos.jsonl` un bloqueo cuyo `taskId` coincida.

    Devuelve `{"regla": ..., "comando": ...}` del ultimo registro coincidente, o None si no hay.
    """
    convs = extraer_conversation_ids(ruta_salida)
    if not convs:
        return None
    ruta_barrera = Path(ruta_salida).parent / "barrera_comandos.jsonl"
    if not ruta_barrera.is_file():
        return None
    coincidencia = None
    for obj in _iterar_eventos_jsonl(ruta_barrera):
        if not isinstance(obj, dict):
            continue
        task_id = obj.get("taskId")
        if isinstance(task_id, str) and task_id.strip() in convs:
            coincidencia = obj
    if coincidencia is None:
        return None
    return {
        "regla": str(coincidencia.get("regla") or "regla"),
        "comando": str(coincidencia.get("comando") or ""),
    }


def extraer_metricas(run_result) -> dict:
    """Metricas de uso/costo del `run_result` (o salida JSON de `agy`) para el ledger.

    Claves: inputTokens, cacheReadTokens, outputTokens, totalCost, iterations, durationMs,
    tasaCache (= cacheReadTokens / inputTokens, 4 decimales; None si no se puede calcular).
    Lo que no venga en el run_result queda en None (no se inventa).
    """
    rr = run_result if isinstance(run_result, dict) else {}
    if rr.get("motor") == "agy" or (
        rr.get("type") != "run_result" and ("stats" in rr or "response" in rr)
    ):
        fuente = rr["crudo"] if isinstance(rr.get("crudo"), dict) else rr
        return extraer_metricas_agy(fuente)
    uso = rr.get("usage") if isinstance(rr.get("usage"), dict) else {}
    entrada = uso.get("inputTokens")
    cache = uso.get("cacheReadTokens")
    tasa = None
    if isinstance(entrada, (int, float)) and isinstance(cache, (int, float)) and entrada > 0:
        tasa = round(cache / entrada, 4)
    return {
        "inputTokens": entrada,
        "cacheReadTokens": cache,
        "outputTokens": uso.get("outputTokens"),
        "totalCost": uso.get("totalCost"),
        "iterations": rr.get("iterations"),
        "durationMs": rr.get("durationMs"),
        "tasaCache": tasa,
    }


def _tag_desde_ruta(ruta):
    """Extrae el tag del nombre de salida de un despacho --detach (`deleg_<tag>.out.json`).

    Es el prefijo (12 hex) de la clave de idempotencia del despacho; permite reportar una
    `clave` identificable aunque el monitor solo reciba la RUTA_SALIDA.
    """
    nombre = Path(ruta).name
    prefijo, sufijo = "deleg_", ".out.json"
    if nombre.startswith(prefijo) and nombre.endswith(sufijo):
        return nombre[len(prefijo):-len(sufijo)] or None
    return None


def _ruta_hermana(ruta_salida, sufijo):
    """`deleg_<tag>.out.json` -> `deleg_<tag>.<sufijo>.json` (meta / cierre); None si no es de despacho."""
    tag = _tag_desde_ruta(ruta_salida)
    if tag is None:
        return None
    return Path(ruta_salida).with_name(f"deleg_{tag}.{sufijo}.json")


def _extras_de_tope(meta) -> dict:
    """Campos de tope/flujo/sesion que acompanan a las lineas del ledger y al cierre (si los hay)."""
    extra = {}
    if meta.get("flujo") is not None:
        extra["flujo"] = meta["flujo"]
    if meta.get("tope_usd") is not None:
        extra["tope_usd"] = meta["tope_usd"]
    if meta.get("sesion") is not None:
        extra["sesion"] = meta["sesion"]
    return extra


def _truncar_y_redactar(texto: str, maximo: int = MAX_TEXTO_PARCIAL) -> str:
    """Redacta posibles secretos y recorta `texto` a `maximo` caracteres (marca incluida)."""
    limpio = redactar_linea((texto or "").strip())
    if not limpio:
        return ""
    if maximo and len(limpio) > int(maximo):
        corte = max(0, int(maximo) - len(_MARCA_TRUNCADO))
        limpio = limpio[:corte] + _MARCA_TRUNCADO
    return redactar_linea(limpio)


def _extraer_tags_hijos(texto: str, self_tag: str | None, vistos: list[str]) -> None:
    """Agrega tags de `deleg_<hijo>.out.json` hallados en `texto`, preservando orden y sin repetir."""
    for tag in _PATRON_HIJO_SALIDA.findall(texto or ""):
        if tag in _TAGS_PLANTILLA or tag == self_tag or tag in vistos:
            continue
        vistos.append(tag)


def _registrar_hijos_de_comando(ev: dict, self_tag: str | None, vistos: list[str]) -> None:
    """Extrae `deleg_<hijo>.out.json` de `input` (`content_start`) o `output` (`content_end`)."""
    tipo_ev = ev.get("type")
    if tipo_ev == "content_start":
        inp = ev.get("input") or {}
        if isinstance(inp, dict):
            cmds = inp.get("commands")
            if isinstance(cmds, list):
                for item in cmds:
                    cmd = item.get("command") if isinstance(item, dict) else item
                    if isinstance(cmd, str):
                        _extraer_tags_hijos(cmd, self_tag, vistos)
            cmd_unico = inp.get("command")
            if isinstance(cmd_unico, str):
                _extraer_tags_hijos(cmd_unico, self_tag, vistos)
        return
    if tipo_ev == "content_end":
        salida = ev.get("output")
        if isinstance(salida, str):
            _extraer_tags_hijos(salida, self_tag, vistos)
        elif isinstance(salida, list):
            for item in salida:
                if not isinstance(item, dict):
                    continue
                query = str(item.get("query") or "")
                # Evita falsos positivos en lecturas/busquedas de logs o pruebas.
                if any(p in query.lower() for p in ("pytest", "git grep", "select-string")):
                    continue
                _extraer_tags_hijos(query, self_tag, vistos)
                res = item.get("result")
                if isinstance(res, str):
                    _extraer_tags_hijos(res, self_tag, vistos)


def _es_hijo_despachado(ruta_salida: Path, hijo_tag: str) -> bool:
    """True solo si existe `deleg_<hijo>.meta.json` o `.cierre.json` junto a `ruta_salida`."""
    return (
        ruta_salida.with_name(f"deleg_{hijo_tag}.meta.json").is_file()
        or ruta_salida.with_name(f"deleg_{hijo_tag}.cierre.json").is_file()
    )


def _estado_cierre_hijo(ruta_salida: Path, hijo_tag: str) -> str | None:
    """Estado en `deleg_<hijo>.cierre.json` junto a `ruta_salida`, o None si no existe/no es legible."""
    ruta_cierre = ruta_salida.with_name(f"deleg_{hijo_tag}.cierre.json")
    if not ruta_cierre.exists():
        return None
    try:
        datos = json.loads(ruta_cierre.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if isinstance(datos, dict):
        estado = datos.get("estado")
        return str(estado) if estado else None
    return None


def extraer_resumen_parcial(
    ruta_salida, *, iteraciones: int | None = None, incluir_texto: bool = True, max_texto: int = MAX_TEXTO_PARCIAL
) -> dict:
    """Resumen parcial util de un despacho cortado por iteraciones o tope.

    Extrae del JSONL: ultimo `contentType: "text"` del propio agente (sin `parentAgentId`),
    conteo de herramientas usadas, hijos detectados en comandos (`deleg_<hijo>.out.json`) con su
    estado de cierre si existe, y rutas editadas (`editor`). Con `incluir_texto=False` (p. ej.
    `consulta-genealogia`) jamas devuelve texto del hijo.
    """
    ruta = Path(ruta_salida)
    self_tag = _tag_desde_ruta(ruta)
    agente_raiz: str | None = None
    ultimo_texto = ""
    texto_en_curso = ""
    herramientas: dict[str, int] = {}
    calls_vistos: set[str] = set()
    tags_hijos: list[str] = []
    editados: list[str] = []
    iter_contadas = 0
    iter_run_result = 0

    for obj in _iterar_eventos_jsonl(ruta):
        if not isinstance(obj, dict):
            continue
        if obj.get("type") == "run_result":
            val = obj.get("iterations")
            if isinstance(val, int) and not isinstance(val, bool):
                iter_run_result = max(iter_run_result, val)
            continue
        ev = obj.get("event")
        if not isinstance(ev, dict):
            continue
        if ev.get("type") == "iteration_start":
            iter_contadas += 1
        if agente_raiz is None and not ev.get("parentAgentId") and ev.get("agentId"):
            agente_raiz = str(ev["agentId"])
        es_propio = not ev.get("parentAgentId") and (
            agente_raiz is None or ev.get("agentId") in (None, agente_raiz)
        )
        ct = ev.get("contentType")
        if incluir_texto and es_propio and ct == "text":
            if ev.get("type") == "content_end":
                txt = ev.get("text")
                if isinstance(txt, str) and txt.strip():
                    ultimo_texto = txt
                texto_en_curso = ""
            else:
                acc = ev.get("accumulated")
                txt = ev.get("text")
                if isinstance(acc, str):
                    texto_en_curso = acc
                elif isinstance(txt, str):
                    texto_en_curso += txt
                if texto_en_curso.strip():
                    ultimo_texto = texto_en_curso
        if ct in ("tool", "tool_use") and es_propio:
            nombre = ev.get("toolName") or ev.get("name")
            tipo_ev = ev.get("type")
            if tipo_ev in ("content_start", "tool_use") and isinstance(nombre, str) and nombre:
                call_id = ev.get("toolCallId")
                if not call_id or call_id not in calls_vistos:
                    if call_id:
                        calls_vistos.add(call_id)
                    herramientas[nombre] = herramientas.get(nombre, 0) + 1
                if nombre in _HERRAMIENTAS_EDICION:
                    inp = ev.get("input") or {}
                    if isinstance(inp, dict):
                        path = inp.get("path") or inp.get("file_path") or inp.get("target_file")
                        if isinstance(path, str) and path.strip() and path not in editados:
                            editados.append(path)
            if nombre in _HERRAMIENTAS_COMANDO:
                _registrar_hijos_de_comando(ev, self_tag, tags_hijos)

    total_iter = int(iteraciones) if iteraciones is not None else max(iter_contadas, iter_run_result)
    hijos = [
        {"tag": t, "salida": f"deleg_{t}.out.json", "estado": _estado_cierre_hijo(ruta, t)}
        for t in tags_hijos
        if _es_hijo_despachado(ruta, t)
    ]
    return {
        "incompleto": True,
        "iteraciones": total_iter,
        "ultimo_texto": _truncar_y_redactar(ultimo_texto, max_texto) if (incluir_texto and ultimo_texto) else None,
        "herramientas": herramientas,
        "hijos": hijos,
        "archivos_editados": editados,
    }


def formatear_parcial(
    estado: str, parcial: dict | None, *, incluir_texto: bool = True, max_largo: int = 1200
) -> str:
    """Resumen legible de un despacho cortado, encabezado por `INCOMPLETO: cortado por ...`."""
    if estado == "detenido_por_tiempo":
        motivo = "tiempo"
    elif estado == "detenido_por_iteraciones":
        motivo = "iteraciones"
    else:
        motivo = "tope"
    datos = parcial if isinstance(parcial, dict) else {}
    iters = datos.get("iteraciones")
    cabecera = f"INCOMPLETO: cortado por {motivo}" + (
        f" (iteraciones={iters})" if isinstance(iters, int) and not isinstance(iters, bool) else ""
    )
    partes = [cabecera]
    herr = datos.get("herramientas") or {}
    if isinstance(herr, dict) and herr:
        partes.append("herramientas: " + ", ".join(f"{k}={v}" for k, v in herr.items()))
    hijos = datos.get("hijos") or []
    if isinstance(hijos, list) and hijos:
        partes.append(
            "hijos: "
            + ", ".join(
                f"{h.get('salida') or h.get('tag')} ({h.get('estado') or 'sin_cierre'})"
                for h in hijos
                if isinstance(h, dict)
            )
        )
    editados = datos.get("archivos_editados") or []
    if isinstance(editados, list) and editados:
        partes.append("editados: " + ", ".join(str(p) for p in editados))
    ultimo = datos.get("ultimo_texto") if incluir_texto else None
    if isinstance(ultimo, str) and ultimo.strip():
        partes.append(f"ultimo_texto: {ultimo.strip()}")
    return _truncar_y_redactar("\n".join(partes), maximo=max_largo)
