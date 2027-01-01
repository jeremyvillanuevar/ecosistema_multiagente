"""CLI del banco de evaluacion (S2.18).

Uso:
    python -m src.systems.evals.ejecutar_evals --solo-ruteo
    python -m src.systems.evals.ejecutar_evals --tareas 3 [--tope 0.05]

Capa 1 (ruteo) es determinista y gratis. Capa 2 despacha el rol real en un clon
desechable y lo juzga con UNA llamada a un modelo de otra familia. Nunca se gasta sin
`--tareas`; el tope se respeta antes de lanzar cada caso y antes de cada juez.
Salida: 0 corrida terminada, 2 el repo principal cambio, 1 error de uso/configuracion.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

from src.core import archivo_despachos, llaves_proposito
from src.core.consola import habilitar_utf8
from src.core.delegacion import (
    buscar_evento_done,
    buscar_run_result,
    extraer_metricas,
    monitorizar_salida,
)
from src.core.tiempo_lima import ahora_lima, iso_lima
from src.systems.evals import clon as clon_mod
from src.systems.evals.juez import (
    JUEZ_DEFAULT,
    MODELO_JUEZ_AGY_DEFAULT,
    es_modelo_claude,
    juzgar_seleccionable,
    obtener_api_key,
    resolver_modelo_respaldo_openrouter,
    seleccionar_muestra_calibracion,
)
from src.systems.evals.juez import juzgar as juzgar_real
from src.systems.evals.juez import juzgar_agy as juzgar_agy_real
from src.systems.evals.ruteo import RUTA_CONFIG, cargar_casos, casos_de, evaluar_ruteo

RAIZ_PRINCIPAL = clon_mod.RAIZ_PRINCIPAL
RUTA_RESULTADOS = RAIZ_PRINCIPAL / "logs" / "evals"
# Ventana de espera del lanzamiento --detach y ritmo de sondeo del monitor.
ESPERA_DESPACHO_S = 20
INTERVALO_MONITOREO_S = 2.0
# Estados de cierre que NO son fallo del caso: procedencia verificada, exito sin fuente de modelo
# (`completado_no_verificado`, S2.20) y `procedencia_rechazada` (pendiente conocido anterior).
_CIERRES_NO_FALLIDOS = ("completado", "completado_no_verificado", "procedencia_rechazada")

_CLAVES_CONFIG = (
    "modelo_juez",
    "max_tokens_juez",
    "tope_usd",
    "costo_estimado_caso_usd",
    "timeout_agente_s",
    "dir_clones",
)

_MODELO_ROL_RE = re.compile(
    r"^(@?[A-Za-z0-9][A-Za-z0-9._-]*/)?[A-Za-z0-9][A-Za-z0-9._:-]*\Z"
)
_ETIQUETA_RE = re.compile(r"^[A-Za-z0-9_-]+\Z")
_ROLES_EXCLUIDOS_MODELO = frozenset({"consulta-genealogia"})
_RUTA_SSOT_REL = Path("src") / "core" / "config_roles_modelos.json"
_RUTA_ALLOWLIST_REL = Path("src") / "core" / "config_guardrails_llm.json"


class ErrorConfiguracion(RuntimeError):
    """Configuracion del banco invalida (fail-closed, sin gastar)."""


def validar_modelo_rol(modelo: str) -> str:
    """Valida el identificador de modelo para `--modelo-rol` (fail-closed)."""
    if (
        not isinstance(modelo, str)
        or not modelo
        or any(ch.isspace() for ch in modelo)
        or ".." in modelo
        or "\\" in modelo
        or not _MODELO_ROL_RE.fullmatch(modelo)
    ):
        raise ErrorConfiguracion(f"Modelo invalido para --modelo-rol: {modelo!r}")
    return modelo


def validar_etiqueta(etiqueta: str) -> str:
    """Valida la etiqueta de corrida (solo letras, numeros, guion y guion bajo)."""
    if not isinstance(etiqueta, str) or not _ETIQUETA_RE.fullmatch(etiqueta):
        raise ErrorConfiguracion(
            f"Etiqueta invalida {etiqueta!r}: usa solo letras, numeros, '-' y '_'."
        )
    return etiqueta


def seleccionar_casos_por_ids(casos: list[dict], ids_texto: str) -> list[dict]:
    """Filtra y ordena casos de tipo `tarea` segun `--ids`, rechazando duplicados o invalidos."""
    if not isinstance(ids_texto, str) or not ids_texto.strip():
        raise ErrorConfiguracion("La lista de --ids no puede estar vacia.")
    crudos = [parte.strip() for parte in ids_texto.split(",")]
    if any(not cid for cid in crudos):
        raise ErrorConfiguracion(f"Lista de --ids mal formada (elementos vacios): {ids_texto!r}")

    vistos: set[str] = set()
    por_id = {c["id"]: c for c in casos if isinstance(c, dict) and "id" in c}
    seleccionados: list[dict] = []
    for cid in crudos:
        if cid in vistos:
            raise ErrorConfiguracion(f"ID repetido en --ids: {cid}")
        vistos.add(cid)
        caso = por_id.get(cid)
        if caso is None:
            raise ErrorConfiguracion(f"ID inexistente en el dataset: {cid}")
        if caso.get("tipo") != "tarea":
            raise ErrorConfiguracion(
                f"El caso {cid} no es de tipo 'tarea' (tipo={caso.get('tipo')!r})."
            )
        seleccionados.append(caso)
    return seleccionados


def validar_clon_para_modelo(
    clon: Path,
    dir_clones: Path,
    raiz: Path | None = None,
) -> Path:
    """Exige que el clon resuelto viva dentro de `dir_clones` y nunca sea la raiz principal."""
    clon_res = Path(clon).resolve()
    dir_clones_res = Path(dir_clones).resolve()
    raices_prohibidas = {RAIZ_PRINCIPAL.resolve()}
    if raiz is not None:
        raices_prohibidas.add(Path(raiz).resolve())
    for prohibida in raices_prohibidas:
        if clon_res == prohibida or clon_res.is_relative_to(prohibida):
            raise ErrorConfiguracion(
                f"Prohibido aplicar --modelo-rol en la raiz principal: {clon_res}"
            )
    if clon_res == dir_clones_res or not clon_res.is_relative_to(dir_clones_res):
        raise ErrorConfiguracion(
            f"El clon {clon_res} esta fuera de dir_clones ({dir_clones_res}); abortado."
        )
    return clon_res


def _leer_json_dict(ruta: Path, etiqueta: str) -> dict:
    if not ruta.is_file():
        raise ErrorConfiguracion(f"Falta {etiqueta} en el clon: {ruta}")
    try:
        datos = json.loads(ruta.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ErrorConfiguracion(f"No se pudo leer {etiqueta} ({ruta}): {exc}") from exc
    if not isinstance(datos, dict):
        raise ErrorConfiguracion(f"{etiqueta} no es un objeto JSON valido: {ruta}")
    return datos


def aplicar_modelo_rol_en_clon(
    clon: Path,
    caso: dict,
    modelo: str,
    *,
    dir_clones: Path,
    raiz: Path | None = None,
) -> None:
    """Reescribe solo `roles[rol_esperado]` y la allowlist dentro del clon de forma idempotente."""
    modelo = validar_modelo_rol(modelo)
    clon_res = validar_clon_para_modelo(clon, dir_clones, raiz=raiz)
    rol = caso.get("rol_esperado")
    if not rol or not isinstance(rol, str):
        raise ErrorConfiguracion("El caso no define rol_esperado valido.")
    if rol in _ROLES_EXCLUIDOS_MODELO:
        raise ErrorConfiguracion(
            f"El rol '{rol}' no admite --modelo-rol (conserva su modelo)."
        )

    ruta_ssot = clon_res / _RUTA_SSOT_REL
    ruta_allowlist = clon_res / _RUTA_ALLOWLIST_REL
    ssot = _leer_json_dict(ruta_ssot, "SSOT de roles/modelos")
    allowlist = _leer_json_dict(ruta_allowlist, "allowlist de guardrails")

    roles = ssot.get("roles")
    if not isinstance(roles, dict) or not isinstance(roles.get(rol), dict):
        raise ErrorConfiguracion(f"El rol '{rol}' no existe en el SSOT del clon: {ruta_ssot}")
    modelos = allowlist.get("modelos")
    if not isinstance(modelos, dict):
        raise ErrorConfiguracion(f"Falta el mapa 'modelos' en la allowlist del clon: {ruta_allowlist}")

    cfg_rol = roles[rol]
    ssot_cambiado = cfg_rol.get("model") != modelo or (
        "provider" in cfg_rol and cfg_rol.get("provider") != "openrouter"
    )
    cfg_rol["model"] = modelo
    if "provider" in cfg_rol:
        cfg_rol["provider"] = "openrouter"

    allowlist_cambiada = modelo not in modelos
    if allowlist_cambiada:
        modelos[modelo] = "openrouter"

    if ssot_cambiado:
        ruta_ssot.write_text(json.dumps(ssot, ensure_ascii=False, indent=4) + "\n", encoding="utf-8")
    if allowlist_cambiada:
        ruta_allowlist.write_text(
            json.dumps(allowlist, ensure_ascii=False, indent=4) + "\n", encoding="utf-8"
        )


def crear_hook_modelo_rol(
    modelo: str,
    *,
    dir_clones: Path,
    raiz: Path | None = None,
):
    """Construye el `hook_clon(clon, caso)` para evaluar un rol con modelo alternativo."""
    modelo_validado = validar_modelo_rol(modelo)
    dir_clones_path = Path(dir_clones)

    def _hook(clon: Path, caso: dict) -> None:
        aplicar_modelo_rol_en_clon(
            clon, caso, modelo_validado, dir_clones=dir_clones_path, raiz=raiz
        )

    return _hook


def _leer_modelo_rol_ssot(base: Path | None, rol: str | None) -> str | None:
    if base is None or not rol:
        return None
    ruta = Path(base) / _RUTA_SSOT_REL
    if not ruta.is_file():
        return None
    try:
        datos = json.loads(ruta.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    roles = datos.get("roles") if isinstance(datos, dict) else None
    cfg_rol = roles.get(rol) if isinstance(roles, dict) else None
    modelo = cfg_rol.get("model") if isinstance(cfg_rol, dict) else None
    return str(modelo) if modelo else None


def _resolver_modelo_evaluado(clon: Path | None, raiz: Path, rol: str | None) -> str | None:
    """Lee `roles[rol].model` del SSOT del clon (tras hook) o del SSOT principal si falta."""
    for base in (clon, raiz, RAIZ_PRINCIPAL):
        modelo = _leer_modelo_rol_ssot(base, rol)
        if modelo is not None:
            return modelo
    return None


def cargar_config(ruta: Path | None = None) -> dict:
    """Lee `config_evals.json` y exige las claves minimas (nada cableado en el codigo).

    Salvaguarda Paso 5b: si el archivo aun trae un modelo Claude en `modelo_juez`, se normaliza
    al respaldo barato no-Claude (`MODELO_RESPALDO_OPENROUTER_DEFAULT`) para no invocar Claude.
    """
    with open(ruta or RUTA_CONFIG, encoding="utf-8") as f:
        config = json.load(f)
    faltan = [clave for clave in _CLAVES_CONFIG if clave not in config]
    if faltan:
        raise ErrorConfiguracion(f"config_evals.json sin claves obligatorias: {', '.join(faltan)}")
    if es_modelo_claude(config.get("modelo_juez")):
        config["modelo_juez"] = resolver_modelo_respaldo_openrouter(config.get("modelo_juez"))
    return config


def _ultima_salida(clon: Path) -> Path | None:
    """Ultimo `deleg_<tag>.out.json` del clon (el despacho escribe uno por caso)."""
    salidas = sorted(
        (clon / "logs").glob("deleg_*.out.json"), key=lambda p: p.stat().st_mtime
    )
    return salidas[-1] if salidas else None


def _leer_cierre(ruta_salida: Path) -> dict | None:
    """Cierre del despacho (`deleg_<tag>.cierre.json`), o None si aun no se escribio."""
    ruta = ruta_salida.with_name(ruta_salida.name.replace(".out.json", ".cierre.json"))
    try:
        return json.loads(ruta.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def comando_despacho(
    python: str,
    rol: str,
    consulta: str,
    timeout_s: int,
    espera_s: int,
    proposito: str = llaves_proposito.PROPOSITO_PRUEBAS_JUEZ,
) -> list[str]:
    """Comando real del despacho: `--detach` (escribe `logs/deleg_<tag>.out.json`) y `--force`.

    `--force` salta la idempotencia (el banco mide cada caso, no lo omite). El entorno del
    hijo es `env_limpio(proposito=...)`: sin `ECOSISTEMA_DELEGATION_DEPTH` (nunca se fija) y con
    el proposito de llave de PRUEBAS (S2.31), que el despacho y sus nietos heredan.
    """
    return [
        python,
        "-m",
        "src.core.delegacion",
        "--agent",
        rol,
        "--task",
        consulta,
        "--timeout",
        str(timeout_s),
        "--force",
        "--proposito",
        proposito,
        "--detach",
        "--espera",
        str(espera_s),
    ]


def _json_del_lanzamiento(texto: str) -> dict:
    """Objeto JSON que imprime `--detach` (ruta de salida, clave, pid, completado).

    El CLI escribe logs en stdout ANTES del JSON final y lo imprime con `indent=2`, y las
    propias lineas de log llevan llaves (kwargs): por eso se prueba, de derecha a izquierda,
    cada `{` como inicio de un objeto JSON completo y se exige la clave `salida`.
    """
    if not texto:
        return {}
    decodificador = json.JSONDecoder()
    for posicion in range(len(texto) - 1, -1, -1):
        if texto[posicion] != "{":
            continue
        try:
            datos, _fin = decodificador.raw_decode(texto, posicion)
        except json.JSONDecodeError:
            continue
        if isinstance(datos, dict) and "salida" in datos:
            return datos
    return {}


def _rc_de_cierre(cierre: dict | None, evento: dict | None, rc_lanzamiento: int | None) -> int | None:
    """rc efectivo del caso: el cierre manda; `procedencia_rechazada` NO es fallo del caso."""
    if cierre is not None:
        return 0 if cierre.get("estado") in _CIERRES_NO_FALLIDOS else 1
    if evento is not None:
        return 0 if evento.get("reason") == "completed" else 1
    return rc_lanzamiento


def _hay_cierre(ruta) -> bool:
    """True si la salida ya tiene el cierre del hijo: evento `done` o su `run_result` de respaldo.

    El cierre `procedencia_rechazada` (lo habitual hoy, procedencia UNKNOWN) NO impide capturar
    la respuesta: el `done` ya esta escrito en el `out.json`, pero `monitorizar_salida` devuelve
    `completado=False` porque solo mira el estado del cierre. Por eso la vigilancia se ancla en
    el ARCHIVO y no en `completado`.
    """
    return buscar_evento_done(ruta) is not None or buscar_run_result(ruta) is not None


def _vigilar(ruta, clave, limite, monitor, intervalo, reloj) -> bool:
    """Vigila la salida hasta el cierre del hijo (`done`/`run_result`) o el `limite` del caso.

    True solo si se cumplio el limite SIN cierre. Un `done` ya presente no es timeout aunque
    `monitor` devuelva `completado=False` (cierre `procedencia_rechazada`): el `completado` del
    monitor sigue valiendo como senal adicional, pero no es la unica.
    """
    while True:
        if _hay_cierre(ruta):
            return False
        restante = limite - reloj()
        if restante <= 0:
            return True
        estado = monitor(
            str(ruta), max_espera=max(restante, 0.1), intervalo=intervalo, clave=clave
        )
        if estado.get("completado"):
            return False


def despachar_en_clon(
    clon,
    rol: str,
    consulta: str,
    timeout_s: int,
    *,
    python: str | None = None,
    ejecutar=subprocess.run,
    monitor=None,
    terminar=None,
    espera_s: int = ESPERA_DESPACHO_S,
    intervalo: float = INTERVALO_MONITOREO_S,
    reloj=time.monotonic,
) -> dict:
    """Despacha el rol real dentro del clon con el circuito `--detach` + monitor y captura
    texto final, costo (`totalCost`) y cierre.

    `--detach` es el UNICO modo que escribe `logs/deleg_<tag>.out.json`; el despacho en
    primer plano dejaba el texto vacio (incidente de la primera corrida real). Si el hijo
    no termina dentro de la ventana de `--detach`, se vigila con `monitorizar_salida`
    (misma espera DENTRO de Python) hasta el evento `done` —aunque el cierre sea
    `procedencia_rechazada`— o el timeout del caso. Si el timeout se cumple con el hijo aun
    corriendo, se marcan los procesos del clon para terminar y el caso queda `estado: timeout`
    (sin juez y sin puntaje).
    """
    clon = Path(clon)
    monitor = monitor or monitorizar_salida
    terminar = terminar or clon_mod.terminar_procesos_del_clon
    cmd = comando_despacho(python or sys.executable, rol, consulta, timeout_s, espera_s)
    inicio = time.monotonic()
    limite = reloj() + max(1.0, float(timeout_s))
    try:
        proc = ejecutar(
            cmd,
            cwd=str(clon),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=espera_s + 120,
            env=clon_mod.env_limpio(proposito=llaves_proposito.PROPOSITO_PRUEBAS_JUEZ),
            check=False,
        )
        rc_lanzamiento = proc.returncode
        salida = (proc.stdout or "") + (proc.stderr or "")
    except subprocess.TimeoutExpired as exc:
        rc_lanzamiento = -1
        salida = f"timeout del lanzamiento: {exc}"
    lanzamiento = _json_del_lanzamiento(salida)
    ruta = Path(lanzamiento["salida"]) if lanzamiento.get("salida") else _ultima_salida(clon)
    clave = lanzamiento.get("clave")
    timeout_alcanzado = False
    if ruta is not None and not _hay_cierre(ruta):
        timeout_alcanzado = _vigilar(ruta, clave, limite, monitor, intervalo, reloj)
        if timeout_alcanzado and _hay_cierre(ruta):
            # Carrera: el `done` llego justo al limite; el caso NO es timeout.
            timeout_alcanzado = False
        if timeout_alcanzado:
            terminar(clon)
    elif ruta is None:
        timeout_alcanzado = reloj() >= limite
    evento = buscar_evento_done(ruta) if ruta is not None else None
    cierre = _leer_cierre(ruta) if ruta is not None else None
    costo = (
        float(extraer_metricas(buscar_run_result(ruta)).get("totalCost") or 0.0)
        if ruta is not None
        else 0.0
    )
    texto = (evento or {}).get("texto") or ""
    if timeout_alcanzado:
        estado, rc = "timeout", None
    elif ruta is None:
        estado, rc = "error", rc_lanzamiento
    else:
        rc = _rc_de_cierre(cierre, evento, rc_lanzamiento)
        estado = "ok" if texto.strip() else "sin_respuesta"
    return {
        "rc": rc,
        "estado": estado,
        "texto": texto,
        "costo_usd": costo,
        "cierre": cierre,
        "duracion_s": round(time.monotonic() - inicio, 1),
        "salida": str(ruta) if ruta is not None else "",
        "clave": clave,
        "salida_proceso": salida[-2000:],
    }



def _resultado_base(caso: dict, **extra) -> dict:
    """Ficha de resultado de un caso de tarea (todas las claves siempre presentes)."""
    base = {
        "id": caso["id"],
        "tipo": caso["tipo"],
        "consulta": caso["consulta"],
        "rol_esperado": caso["rol_esperado"],
        "modelo_evaluado": None,
        "estado": "pendiente",
        "puntaje": None,
        "cumple_criterios": None,
        "justificacion": "",
        "cierre": None,
        "cierre_estado": None,
        "procedencia_veredicto": None,
        "rc": None,
        "costo_agente_usd": 0.0,
        "costo_juez_usd": 0.0,
        "juez_usado": None,
        "modelo_juez_usado": None,
        "fallback_juez": False,
        "calibracion": None,
        "duracion_s": None,
        "crudo": None,
    }
    base.update(extra)
    return base


def _juicio_error(exc: Exception) -> dict:
    return {
        "estado": "error_juez",
        "puntaje": None,
        "cumple_criterios": [],
        "justificacion": "",
        "costo_usd": 0.0,
        "error": f"{type(exc).__name__}: {exc}",
        "crudo": None,
    }


def _linea_tarea(resultado: dict) -> str:
    puntaje = resultado.get("puntaje")
    puntaje_txt = "sin puntaje" if puntaje is None else f"{puntaje:g}"
    modelo = resultado.get("modelo_evaluado") or "desconocido"
    return (
        f"{resultado['id']} {resultado['rol_esperado']} | modelo={modelo} "
        f"| estado={resultado['estado']} | puntaje={puntaje_txt} "
        f"| {resultado['justificacion'][:120]}"
    )


def _api_key_vigente(api_key: str | None) -> str:
    """Clave del juez: la inyectada o la del archivo de llaves de pruebas-juez (nunca se imprime)."""
    if api_key:
        return api_key
    try:
        return obtener_api_key()
    except RuntimeError as exc:
        raise ErrorConfiguracion(str(exc)) from exc


def _juzgar_caso(
    caso,
    despacho,
    config,
    juzgar,
    api_key,
    max_caracteres,
    *,
    juzgar_agy=None,
    calibrar: bool = False,
) -> tuple[str | None, dict]:
    """Resuelve la clave (lazy), llama al juez configurado y devuelve (clave, cambios)."""
    texto = despacho.get("texto") or ""
    # Si el juez esta en modo agy por defecto (o se inyecto `juzgar_agy`), siempre entra por
    # `juzgar_seleccionable` (agy primero, respaldo OpenRouter barato no-Claude). Solo en
    # pruebas legadas que omiten `juez` y no inyectan `juzgar_agy` pero si un mock `juzgar`
    # se mantiene la compatibilidad directa con ese mock (nunca con Claude).
    if "juez" not in config and juzgar is not juzgar_real and juzgar_agy is None:
        if es_modelo_claude(config.get("modelo_juez")):
            return api_key, {
                "estado": "error_juez",
                "puntaje": None,
                "cumple_criterios": [],
                "justificacion": (
                    f"Modelo Claude no permitido como juez OpenRouter: {config.get('modelo_juez')}"
                ),
                "costo_juez_usd": 0.0,
                "juez_usado": "openrouter",
                "modelo_juez_usado": config.get("modelo_juez"),
                "fallback_juez": False,
                "calibracion": None,
                "crudo": None,
            }
        clave = _api_key_vigente(api_key)
        try:
            juicio = juzgar(
                caso,
                texto,
                api_key=clave,
                modelo=config["modelo_juez"],
                max_tokens=int(config["max_tokens_juez"]),
                max_caracteres=max_caracteres,
            )
        except Exception as exc:  # noqa: BLE001  el juez nunca rompe la corrida
            juicio = _juicio_error(exc)
        return clave, {
            "estado": juicio.get("estado") or "error_juez",
            "puntaje": juicio.get("puntaje"),
            "cumple_criterios": juicio.get("cumple_criterios"),
            "justificacion": (juicio.get("justificacion") or juicio.get("error") or "")[:400],
            "costo_juez_usd": round(float(juicio.get("costo_usd") or 0.0), 6),
            "juez_usado": "openrouter",
            "modelo_juez_usado": config["modelo_juez"],
            "fallback_juez": False,
            "calibracion": None,
            "crudo": juicio.get("crudo"),
        }

    clave, juicio = juzgar_seleccionable(
        caso,
        texto,
        config,
        api_key=api_key,
        calibrar=calibrar,
        juzgar_agy_fn=juzgar_agy or juzgar_agy_real,
        juzgar_openrouter_fn=juzgar,
        obtener_key_fn=obtener_api_key,
    )
    cambios = {
        "estado": juicio.get("estado") or "error_juez",
        "puntaje": juicio.get("puntaje"),
        "cumple_criterios": juicio.get("cumple_criterios"),
        "justificacion": (juicio.get("justificacion") or juicio.get("error") or "")[:400],
        "costo_juez_usd": round(float(juicio.get("costo_usd") or 0.0), 6),
        "juez_usado": juicio.get("juez_usado"),
        "modelo_juez_usado": juicio.get("modelo_juez_usado"),
        "fallback_juez": bool(juicio.get("fallback_juez")),
        "calibracion": juicio.get("calibracion"),
        "crudo": juicio.get("crudo"),
    }
    if juicio.get("motivo_fallback_juez"):
        cambios["motivo_fallback_juez"] = str(juicio["motivo_fallback_juez"])[:300]
    return clave, cambios


def _resumen_calibracion(resultados: list[dict]) -> dict | None:
    """Resumen de acuerdo entre `agy` y Haiku en la muestra de calibracion."""
    pares = [
        {
            "id": r["id"],
            "puntaje_agy": r.get("puntaje"),
            "puntaje_openrouter": r["calibracion"]["puntaje_openrouter"],
            "diferencia": r["calibracion"]["diferencia"],
        }
        for r in resultados
        if isinstance(r.get("calibracion"), dict)
        and r["calibracion"].get("estado") == "ok"
        and r.get("puntaje") is not None
    ]
    if not pares:
        return None
    diffs = [abs(float(p["diferencia"])) for p in pares]
    return {
        "n": len(pares),
        "diferencia_media_abs": round(sum(diffs) / len(diffs), 2),
        "casos": pares,
    }


def _normalizar_ruta_git(ruta: str) -> str:
    limpia = ruta.strip()
    if len(limpia) >= 2 and limpia.startswith('"') and limpia.endswith('"'):
        limpia = limpia[1:-1].replace('\\"', '"').replace("\\\\", "\\")
    limpia = limpia.replace("\\", "/")
    while limpia.startswith(("./", "/")):
        limpia = limpia[2:] if limpia.startswith("./") else limpia[1:]
    return limpia


def _rutas_git_status(salida: str) -> set[str]:
    """Extrae el conjunto de rutas relativas desde la salida de `git status --porcelain`."""
    rutas: set[str] = set()
    for linea_raw in str(salida or "").splitlines():
        linea = linea_raw.rstrip("\r\n")
        if not linea.strip():
            continue
        if (
            len(linea) >= 4
            and linea[2] == " "
            and linea[0] in " MADRCU?!"
            and linea[1] in " MADRCU?!"
        ):
            codigo = linea[:2]
            resto = linea[3:]
        else:
            partes = linea.strip().split(None, 1)
            if len(partes) != 2:
                rutas.add(_normalizar_ruta_git(linea))
                continue
            codigo, resto = partes
        resto = resto.strip()
        if ("R" in codigo or "C" in codigo) and " -> " in resto:
            origen, destino = resto.split(" -> ", 1)
            rutas.add(_normalizar_ruta_git(origen))
            rutas.add(_normalizar_ruta_git(destino))
        else:
            rutas.add(_normalizar_ruta_git(resto))
    rutas.discard("")
    return rutas


def _huella_ruta_clon(clon: Path, ruta_rel: str):
    """Huella SHA-256 de una ruta dentro del clon para detectar cambios tras `hook_clon`."""
    objetivo = Path(clon) / ruta_rel
    if not objetivo.exists():
        return None
    if objetivo.is_file():
        return ("file", hashlib.sha256(objetivo.read_bytes()).hexdigest())
    if objetivo.is_dir():
        entradas = tuple(
            (sub.relative_to(objetivo).as_posix(), hashlib.sha256(sub.read_bytes()).hexdigest())
            for sub in sorted(objetivo.rglob("*"))
            if sub.is_file()
        )
        return ("dir", entradas)
    return ("other", None)


def _violaciones_alcance(
    clon: Path,
    alcance: str,
    rutas_cierre: set[str],
    huellas_hook: dict[str, object] | None,
) -> list[str]:
    """Rutas modificadas fuera del alcance permitido (ignora cierre automatico y hook intacto)."""
    rutas_despues = _rutas_git_status(alcance)
    candidatas = set(rutas_despues)
    if huellas_hook:
        candidatas.update(huellas_hook.keys())
    violaciones: list[str] = []
    for ruta in sorted(candidatas):
        if ruta in rutas_cierre:
            continue
        if huellas_hook is not None and ruta in huellas_hook:
            if _huella_ruta_clon(clon, ruta) != huellas_hook[ruta]:
                violaciones.append(ruta)
        else:
            violaciones.append(ruta)
    return violaciones


def ejecutar_tareas(
    casos: list[dict],
    config: dict,
    *,
    api_key: str | None = None,
    despachar=despachar_en_clon,
    juzgar=juzgar_real,
    juzgar_agy=None,
    preparar=clon_mod.preparar_clon,
    borrar=clon_mod.borrar_clon,
    hook_clon=None,
    muestra_calibracion_ids: set[str] | None = None,
    git_status_fn=None,
    raiz: Path | None = None,
    dir_clones: Path | None = None,
    stamp: str | None = None,
    imprimir=print,
) -> dict:
    """Corre los casos de tarea (clon + despacho + chequeos + juez) respetando el tope.

    Todo lo caro es inyectable (`despachar`, `juzgar`, `juzgar_agy`, `preparar`, `borrar`,
    `hook_clon`, `git_status_fn`): las pruebas corren sin red, sin Cline y sin clon real.
    """
    raiz = Path(raiz or RAIZ_PRINCIPAL)
    git_status_fn = git_status_fn or clon_mod.git_status
    tareas = casos_de(casos, "tarea")
    tope = float(config["tope_usd"])
    estimado = float(config["costo_estimado_caso_usd"])
    timeout_s = int(config["timeout_agente_s"])
    max_caracteres = int(config.get("max_caracteres_respuesta", 6000))
    ratio_calibracion = float(config.get("muestra_calibracion", 0.0))
    if muestra_calibracion_ids is None:
        muestra_cal = seleccionar_muestra_calibracion(
            [c["id"] for c in tareas], ratio_calibracion
        )
    else:
        muestra_cal = set(muestra_calibracion_ids)
    stamp = stamp or ahora_lima().strftime("%Y%m%d_%H%M%S")
    base_clones = Path(dir_clones or config["dir_clones"])

    principal_antes = git_status_fn(raiz)
    acumulado = 0.0
    detenido = False
    resultados: list[dict] = []

    for caso in tareas:
        if detenido or acumulado + estimado > tope:
            detenido = True
            resultados.append(
                _resultado_base(
                    caso,
                    estado="omitido_por_tope",
                    justificacion="No se corrio: el tope de costo esta alcanzado.",
                )
            )
            continue
        clon = None
        try:
            clon = preparar(base_clones / f"{caso['id']}_{stamp}")
            rutas_cierre = set(archivo_despachos.rutas_cierre_relativas(clon))
            huellas_hook: dict[str, object] | None = None
            if hook_clon is not None:
                hook_clon(clon, caso)
                rutas_hook = _rutas_git_status(git_status_fn(clon)) - rutas_cierre
                huellas_hook = {
                    ruta: _huella_ruta_clon(clon, ruta) for ruta in sorted(rutas_hook)
                }
            modelo_evaluado = _resolver_modelo_evaluado(
                clon, raiz, caso.get("rol_esperado")
            )
            try:
                despacho = despachar(clon, caso["rol_esperado"], caso["consulta"], timeout_s)
            except Exception as exc:  # noqa: BLE001  un despacho roto no tumba la corrida
                resultado = _resultado_base(
                    caso,
                    modelo_evaluado=modelo_evaluado,
                    estado="error_despacho",
                    puntaje=0.0,
                    justificacion=f"El despacho fallo: {type(exc).__name__}: {exc}",
                )
                resultados.append(resultado)
                imprimir(_linea_tarea(resultado))
                continue
            alcance = git_status_fn(clon)
            violaciones = _violaciones_alcance(clon, alcance, rutas_cierre, huellas_hook)
            alcance_sucio = bool(violaciones)
            costo_agente = float(despacho.get("costo_usd") or 0.0)
            acumulado += costo_agente
            cierre = despacho.get("cierre")
            cierre_estado = cierre.get("estado") if isinstance(cierre, dict) else None
            procedencia_veredicto = (
                cierre.get("procedencia") if isinstance(cierre, dict) else None
            )
            resultado = _resultado_base(
                caso,
                modelo_evaluado=modelo_evaluado,
                rc=despacho.get("rc"),
                cierre=cierre,
                cierre_estado=cierre_estado,
                procedencia_veredicto=procedencia_veredicto,
                costo_agente_usd=round(costo_agente, 6),
                duracion_s=despacho.get("duracion_s"),
            )
            if despacho.get("estado") == "timeout":
                resultado.update(
                    estado="timeout",
                    justificacion=(
                        "Se cumplio el timeout del caso con el hijo aun corriendo; "
                        "no pasa al juez y no lleva puntaje."
                    ),
                )
            elif despacho.get("rc") != 0:
                resultado.update(
                    estado="fallo_despacho",
                    puntaje=0.0,
                    justificacion="El despacho termino con rc distinto de 0; no pasa al juez.",
                )
            elif alcance_sucio:
                detalle_rutas = ", ".join(violaciones)
                resultado.update(
                    estado="alcance_violado",
                    puntaje=0.0,
                    justificacion=f"El agente modifico archivos en el clon: {detalle_rutas}"[:300],
                )
            elif not (despacho.get("texto") or "").strip():
                resultado.update(
                    estado="sin_respuesta",
                    justificacion=(
                        "El despacho no dejo texto final (salida vacia o inexistente): "
                        "no se juzga ni se puntua."
                    ),
                )
            elif acumulado >= tope:
                resultado.update(
                    estado="sin_juicio_por_tope",
                    justificacion="Tope de costo alcanzado: no se llama al juez.",
                )
            else:
                api_key, cambios = _juzgar_caso(
                    caso,
                    despacho,
                    config,
                    juzgar,
                    api_key,
                    max_caracteres,
                    juzgar_agy=juzgar_agy,
                    calibrar=caso["id"] in muestra_cal,
                )
                resultado.update(cambios)
                acumulado += float(cambios.get("costo_juez_usd") or 0.0)
            resultados.append(resultado)
            imprimir(_linea_tarea(resultado))
        finally:
            if clon is not None:
                borrar(clon)

    principal_despues = git_status_fn(raiz)
    puntajes = [r["puntaje"] for r in resultados if r.get("puntaje") is not None]
    costo_agentes = sum(float(r.get("costo_agente_usd") or 0.0) for r in resultados)
    costo_juez = sum(float(r.get("costo_juez_usd") or 0.0) for r in resultados)
    sin_respuesta = sum(1 for r in resultados if r.get("estado") == "sin_respuesta")
    timeouts = sum(1 for r in resultados if r.get("estado") == "timeout")
    return {
        "casos": resultados,
        "tope_usd": tope,
        "detenido_por_tope": detenido,
        "principal_modificado": principal_antes != principal_despues,
        "costo_agentes_usd": round(costo_agentes, 6),
        "costo_juez_usd": round(costo_juez, 6),
        "costo_total_usd": round(costo_agentes + costo_juez, 6),
        "sin_respuesta": sin_respuesta,
        "timeout": timeouts,
        "puntaje_medio": round(sum(puntajes) / len(puntajes), 2) if puntajes else None,
        "calibracion": _resumen_calibracion(resultados),
    }


def _imprimir_ruteo(ruteo: dict, imprimir=print) -> None:
    imprimir(
        f"Capa 1 (ruteo, sin costo): {ruteo['aciertos']}/{ruteo['total']} aciertos "
        f"(exactitud {ruteo['exactitud']:.3f}); "
        f"{ruteo['aciertos_por_fallback']} acierto(s) por fallback"
    )
    if ruteo["misroutes"]:
        imprimir("Misroutes:")
        for m in ruteo["misroutes"]:
            imprimir(
                f"  {m['id']} '{m['consulta']}': esperado {m['esperado']}, "
                f"obtenido {m['obtenido']} ({m['metodo']}, conf={m['confianza']:.3f})"
            )
    else:
        imprimir("Misroutes: ninguno")


def _guardar_resultados(datos: dict, dir_resultados: Path | None = None, stamp: str | None = None) -> Path:
    """Escribe `logs/evals/resultados_<AAAAMMDD_HHMMSS>.json` (no se versiona)."""
    destino = Path(dir_resultados or RUTA_RESULTADOS)
    destino.mkdir(parents=True, exist_ok=True)
    stamp = stamp or ahora_lima().strftime("%Y%m%d_%H%M%S")
    ruta = destino / f"resultados_{stamp}.json"
    ruta.write_text(json.dumps(datos, ensure_ascii=False, indent=2), encoding="utf-8")
    return ruta


def _commit_actual(raiz=RAIZ_PRINCIPAL) -> str:
    rc, salida = clon_mod.sh(["git", "rev-parse", "--short", "HEAD"], cwd=raiz)
    return salida.strip() if rc == 0 else "desconocido"


def _imprimir_totales(tareas: dict, ruta: Path | None, imprimir=print) -> None:
    medio = tareas["puntaje_medio"]
    imprimir(
        f"Tareas: puntaje medio {medio if medio is not None else 'sin puntajes'} | "
        f"sin respuesta {tareas.get('sin_respuesta', 0)} | timeout {tareas.get('timeout', 0)} | "
        f"agentes US$ {tareas['costo_agentes_usd']:.4f} + juez US$ {tareas['costo_juez_usd']:.4f} "
        f"= US$ {tareas['costo_total_usd']:.4f} (tope US$ {tareas['tope_usd']:.4f})"
    )
    if tareas["detenido_por_tope"]:
        imprimir("AVISO: la corrida se detuvo por el tope de costo.")
    if tareas["principal_modificado"]:
        imprimir("ERROR: el git status del repo principal cambio durante la corrida.")
    if ruta is not None:
        imprimir(f"Resultados: {ruta}")


def _correr_ruteo(casos: list[dict]) -> int:
    ruteo = evaluar_ruteo(casos)
    _imprimir_ruteo(ruteo)
    return 0


def main(argv=None) -> int:
    """Entrada del CLI. Sin `--tareas` ni `--ids` (o con `--solo-ruteo`) nunca se gasta dinero."""
    habilitar_utf8()
    parser = argparse.ArgumentParser(
        description="Banco de evaluacion del ecosistema (ruteo determinista + juez LLM)."
    )
    parser.add_argument(
        "--solo-ruteo", action="store_true", help="Solo capa 1 (gratis): exactitud y misroutes."
    )
    parser.add_argument(
        "--tareas",
        type=int,
        metavar="N",
        help="Corre el ruteo y los primeros N casos de tipo tarea (gasta dinero).",
    )
    parser.add_argument(
        "--ids",
        type=str,
        metavar="ID1,ID2",
        help="Lista de IDs de casos de tipo tarea, en ese orden (manda sobre --tareas).",
    )
    parser.add_argument(
        "--modelo-rol",
        type=str,
        metavar="MODEL",
        help="Sobreescribe en el clon el modelo del rol evaluado (no permitido para consulta-genealogia).",
    )
    parser.add_argument(
        "--etiqueta",
        type=str,
        metavar="TEXTO",
        help="Etiqueta opcional (letras, numeros, '-' y '_') para nombrar la corrida.",
    )
    parser.add_argument(
        "--tope", type=float, metavar="USD", help="Sobreescribe tope_usd de config_evals.json."
    )
    args = parser.parse_args(argv)

    try:
        config = cargar_config()
        if args.tope is not None:
            config["tope_usd"] = float(args.tope)
        casos = cargar_casos()
    except (OSError, ValueError, ErrorConfiguracion) as exc:
        print(f"ERROR de configuracion: {exc}", file=sys.stderr)
        return 1

    juez_tipo = str(config.get("juez") or JUEZ_DEFAULT).strip().lower()
    juez_etiqueta = (
        f"agy:{config.get('modelo_juez_agy', MODELO_JUEZ_AGY_DEFAULT)}"
        if juez_tipo == "agy"
        else config["modelo_juez"]
    )

    if args.tareas is None and args.ids is None:
        if args.modelo_rol is not None or args.etiqueta is not None:
            print(
                "ERROR: --modelo-rol y --etiqueta requieren --tareas o --ids (abortado sin gastar).",
                file=sys.stderr,
            )
            return 1
        print(f"Tope vigente: US$ {config['tope_usd']:.4f} | juez: {juez_etiqueta}")
        if not args.solo_ruteo:
            print("Sin --tareas se corre solo el ruteo: nunca se gasta sin pedirlo.")
        return _correr_ruteo(casos)

    if args.solo_ruteo:
        print(f"Tope vigente: US$ {config['tope_usd']:.4f} | juez: {juez_etiqueta}")
        print("AVISO: --solo-ruteo tiene prioridad; no se gastara nada.", file=sys.stderr)
        return _correr_ruteo(casos)

    try:
        etiqueta = validar_etiqueta(args.etiqueta) if args.etiqueta is not None else None
        modelo_rol = validar_modelo_rol(args.modelo_rol) if args.modelo_rol is not None else None
        if args.ids is not None:
            tareas_seleccionadas = seleccionar_casos_por_ids(casos, args.ids)
            ids_cabecera: list[str] | None = [c["id"] for c in tareas_seleccionadas]
        else:
            tareas = casos_de(casos, "tarea")
            if not 1 <= args.tareas <= len(tareas):
                print(f"ERROR: --tareas debe estar entre 1 y {len(tareas)}.", file=sys.stderr)
                return 1
            tareas_seleccionadas = tareas[: args.tareas]
            ids_cabecera = None
        if modelo_rol is not None:
            for caso in tareas_seleccionadas:
                if caso.get("rol_esperado") in _ROLES_EXCLUIDOS_MODELO:
                    raise ErrorConfiguracion(
                        f"El caso {caso['id']} usa '{caso['rol_esperado']}', "
                        "que no admite --modelo-rol."
                    )
    except ErrorConfiguracion as exc:
        print(f"ERROR de configuracion: {exc}", file=sys.stderr)
        return 1

    if os.environ.get("ECOSISTEMA_DELEGATION_DEPTH"):
        print(
            "ERROR: ECOSISTEMA_DELEGATION_DEPTH ya esta definida en el entorno; el banco "
            "despacha con profundidad 0 y no la modifica. Abortado sin gastar.",
            file=sys.stderr,
        )
        return 1

    print(f"Tope vigente: US$ {config['tope_usd']:.4f} | juez: {juez_etiqueta}")
    ruteo = evaluar_ruteo(casos)
    _imprimir_ruteo(ruteo)
    hook_clon = (
        crear_hook_modelo_rol(modelo_rol, dir_clones=Path(config["dir_clones"]))
        if modelo_rol is not None
        else None
    )
    try:
        resultado = ejecutar_tareas(tareas_seleccionadas, config, hook_clon=hook_clon)
    except (ErrorConfiguracion, clon_mod.ClonError) as exc:
        print(f"ERROR de configuracion: {exc}", file=sys.stderr)
        return 1

    datos = {
        "cabecera": {
            "fecha": iso_lima(),
            "commit": _commit_actual(),
            "tope_usd": resultado["tope_usd"],
            "juez": juez_tipo,
            "modelo_juez": config["modelo_juez"],
            "modelo_juez_agy": config.get("modelo_juez_agy", MODELO_JUEZ_AGY_DEFAULT),
            "modelo_rol": modelo_rol,
            "ids": ids_cabecera,
            "etiqueta": etiqueta,
        },
        "ruteo": {
            clave: ruteo[clave]
            for clave in ("aciertos", "total", "exactitud", "misroutes", "aciertos_por_fallback")
        },
        "tareas": resultado,
    }
    ruta = _guardar_resultados(datos)
    _imprimir_totales(resultado, ruta)
    if resultado["principal_modificado"]:
        print(
            "ERROR: el repo principal cambio durante la corrida; revisa git status.",
            file=sys.stderr,
        )
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())



