"""Modo consejo de `investigador-ia`: buscador multi-motor, consejo ciego en paralelo y sintetizador.

Implementa `BACKLOG.md` `CONSEJO-INVESTIGACION` sin crear rol nuevo ni subagentes (`MAX_DEPTH=1`
intacto). Toda llamada a modelos pasa por `src.core.guardrails_llm.llamar_llm_seguro` (cero
clientes HTTP nuevos).

Configuracion declarativa (NO hardcodeada en Python):
- Los 6 miembros de empresas distintas, el sintetizador (tier mid + respaldo), los motores del
  buscador y el tope se cargan desde `src/core/config_consejo_investigacion.json` (o una ruta
  explicita pasada a `cargar_config_consejo` / `ejecutar_consejo`).

Solo lectura y politica de cuotas:
- Todos los miembros y el sintetizador operan estrictamente en modo solo lectura (`agy` en modo
  `plan`/`sandbox` sin escritura; OpenRouter como chat puro sin herramientas de escritura).
- Ningun miembro instala, prueba ni se registra en herramientas ni modifica archivos del repo.
- Si la cuota de `agy-claude` esta agotada, ese miembro se OMITE y se registra en la sintesis,
  sin caer nunca a OpenRouter ni cambiar de esfuerzo.

Privacidad y FinOps:
- Tope duro US$0.10 por consulta, contado en el ledger (`logs/delegacion_idempotencia.jsonl`),
  estimado ANTES de cada llamada pagada; aborta llamadas pagadas restantes si se superaria y
  reporta resultado parcial.
- En el ledger y en `logs/consejo/*.meta.json` se escriben UNICAMENTE metadatos (nunca la
  pregunta, variantes, pool ni respuestas). El resultado completo se devuelve en memoria y en CLI
  se imprime por `stdout`.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import uuid
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from src.core import guardrails_llm, ledger, tiempo_lima
from src.core.consejo_buscador import (
    MODELO_AGY_BUSCADOR,
    MOTORES_BUSQUEDA_DEFECTO,
    ControlPresupuesto,
    LlamadorLLM,
    _parsear_json_suelto,
    ejecutar_busqueda,
    extraer_costo_real,
    normalizar_url,
)
from src.core.consola import habilitar_utf8

__all__ = [
    "MOTORES_GRATIS_AGY",
    "ROL_CONSEJO",
    "RUTA_CONFIG_CONSEJO",
    "TOPE_USD_CONSEJO",
    "cargar_config_consejo",
    "ejecutar_consejo",
    "formatear_informe",
]

ROL_CONSEJO = "investigador-ia"
MODO_CONSEJO = "consejo"
TOPE_USD_CONSEJO = 0.10

RUTA_CONFIG_CONSEJO = Path(__file__).parent / "config_consejo_investigacion.json"

MOTORES_GRATIS_AGY = frozenset({"agy", "agy-claude"})
_MOTORES_MIEMBRO_PERMITIDOS = frozenset({"agy", "agy-claude", "openrouter"})
_CLAVES_ESCRITURA_PROHIBIDAS = frozenset(
    {
        "tools",
        "tool_choice",
        "functions",
        "function_call",
        "write",
        "allow_write",
        "extra",
    }
)

_PATRON_CUOTA_AGOTADA = re.compile(
    r"quota|cuota|exhaust|rate.?limit|resource_exhausted|(?:^|\D)429(?:\D|$)|limit reached",
    re.IGNORECASE,
)

_ROOT = Path(__file__).resolve().parents[2]
_DIR_LOGS_CONSEJO_DEFECTO = _ROOT / "logs" / "consejo"

VerificadorCuotaBolsa = Callable[[str], bool]


def _es_error_cuota_agotada(exc: Exception) -> bool:
    """Detecta si una excepcion de `agy`/`agy-claude` corresponde a cuota agotada."""
    return bool(_PATRON_CUOTA_AGOTADA.search(str(exc)))


def _validar_invocacion_solo_lectura(kwargs: Mapping[str, Any]) -> None:
    """Impone que ninguna invocacion de miembro/sintetizador habilite herramientas o escritura."""
    prohibidas = _CLAVES_ESCRITURA_PROHIBIDAS.intersection(kwargs.keys())
    if prohibidas:
        raise ValueError(
            f"Invocacion de consejo viola modo solo lectura (claves prohibidas: {sorted(prohibidas)})"
        )


def _normalizar_config_consejo(cruda: Mapping[str, Any]) -> dict[str, Any]:
    """Valida y normaliza la configuracion declarativa del consejo (fail-closed)."""
    if not isinstance(cruda, Mapping):
        raise TypeError("La configuracion del consejo debe ser un objeto JSON.")

    miembros_crudos = cruda.get("miembros")
    if not isinstance(miembros_crudos, list) or not miembros_crudos:
        raise ValueError("La configuracion del consejo debe declarar una lista no vacia 'miembros'.")

    miembros: list[dict[str, Any]] = []
    for idx, item in enumerate(miembros_crudos):
        if not isinstance(item, Mapping):
            raise TypeError(f"Miembro #{idx + 1} invalido: debe ser un objeto JSON.")
        modelo = str(item.get("modelo") or "").strip()
        if not modelo:
            raise ValueError(f"Miembro #{idx + 1} sin campo 'modelo'.")
        motor = str(item.get("motor") or "").strip().lower()
        if motor not in _MOTORES_MIEMBRO_PERMITIDOS:
            raise ValueError(
                f"Miembro '{modelo}' con motor no permitido: {motor!r} "
                f"(permitidos: {sorted(_MOTORES_MIEMBRO_PERMITIDOS)})."
            )
        if item.get("solo_lectura") is False:
            raise ValueError(f"Miembro '{modelo}' no puede desactivar 'solo_lectura'.")

        es_gratis = motor in MOTORES_GRATIS_AGY
        if es_gratis and item.get("permitir_fallback_openrouter") is True:
            raise ValueError(
                f"Miembro '{modelo}' ({motor}) tiene prohibido el fallback a OpenRouter."
            )
        costo_defecto = 0.0 if es_gratis else 0.0015
        costo_estimado = float(item.get("costo_estimado", costo_defecto))
        if es_gratis:
            costo_estimado = 0.0

        bolsa_defecto = "agy-claude" if motor == "agy-claude" else ("agy-gemini" if motor == "agy" else "")
        miembros.append(
            {
                "empresa": str(item.get("empresa") or "").strip(),
                "familia": str(item.get("familia") or modelo.split("/")[0]).strip(),
                "modelo": modelo,
                "motor": motor,
                "bolsa": str(item.get("bolsa") or bolsa_defecto).strip(),
                "busqueda_google": bool(item.get("busqueda_google", False)),
                "solo_lectura": True,
                "costo_estimado": max(0.0, costo_estimado),
                "permitir_fallback_openrouter": False,
                "omitir_si_cuota_agotada": bool(
                    item.get("omitir_si_cuota_agotada", motor == "agy-claude")
                ),
            }
        )

    sint_crudo = cruda.get("sintetizador")
    if not isinstance(sint_crudo, Mapping):
        raise TypeError("La configuracion del consejo debe declarar el objeto 'sintetizador'.")
    if sint_crudo.get("solo_lectura") is False:
        raise ValueError("El sintetizador no puede desactivar 'solo_lectura'.")
    modelo_sint = str(sint_crudo.get("modelo") or "").strip()
    if not modelo_sint:
        raise ValueError("El sintetizador debe declarar 'modelo'.")
    motor_sint = str(sint_crudo.get("motor") or "agy").strip().lower()
    if motor_sint not in MOTORES_GRATIS_AGY:
        raise ValueError(f"El sintetizador debe usar motor agy solo lectura, no {motor_sint!r}.")

    respaldo_crudo = sint_crudo.get("respaldo")
    modelo_respaldo: str | None = None
    motor_respaldo = "agy"
    if isinstance(respaldo_crudo, str) and respaldo_crudo.strip():
        modelo_respaldo = respaldo_crudo.strip()
    elif isinstance(respaldo_crudo, Mapping):
        cand = str(respaldo_crudo.get("modelo") or "").strip()
        if cand:
            modelo_respaldo = cand
        motor_respaldo = str(respaldo_crudo.get("motor") or "agy").strip().lower()
        if motor_respaldo not in MOTORES_GRATIS_AGY:
            raise ValueError(
                f"El respaldo del sintetizador debe usar motor agy solo lectura, no {motor_respaldo!r}."
            )

    sintetizador = {
        "tier": str(sint_crudo.get("tier") or "mid").strip(),
        "motor": motor_sint,
        "modelo": modelo_sint,
        "respaldo": {"motor": motor_respaldo, "modelo": modelo_respaldo} if modelo_respaldo else None,
        "solo_lectura": True,
    }

    buscador_crudo = cruda.get("buscador") if isinstance(cruda.get("buscador"), Mapping) else {}
    motores_buscador_crudo = buscador_crudo.get("motores")
    motores_buscador = (
        tuple(str(m).strip() for m in motores_buscador_crudo if isinstance(m, str) and m.strip())
        if isinstance(motores_buscador_crudo, list) and motores_buscador_crudo
        else MOTORES_BUSQUEDA_DEFECTO
    )
    modelo_agy_buscador = str(buscador_crudo.get("modelo_agy") or "").strip()
    if not modelo_agy_buscador:
        for m in miembros:
            if m["motor"] == "agy":
                modelo_agy_buscador = m["modelo"]
                break
    if not modelo_agy_buscador:
        modelo_agy_buscador = MODELO_AGY_BUSCADOR

    tope_cfg = float(cruda.get("tope_usd", TOPE_USD_CONSEJO))
    if tope_cfg <= 0.0:
        raise ValueError("El campo 'tope_usd' de la configuracion debe ser positivo.")

    return {
        "tope_usd": min(tope_cfg, TOPE_USD_CONSEJO),
        "buscador": {
            "modelo_agy": modelo_agy_buscador,
            "motores": motores_buscador,
        },
        "miembros": tuple(miembros),
        "sintetizador": sintetizador,
    }


def cargar_config_consejo(ruta: Path | None = None) -> dict[str, Any]:
    """Carga y valida la configuracion del consejo desde JSON (sin hardcodear miembros en Python)."""
    destino = RUTA_CONFIG_CONSEJO if ruta is None else Path(ruta)
    if not destino.exists():
        raise FileNotFoundError(
            f"No existe el archivo de configuracion del consejo: {destino}. "
            "Crea 'src/core/config_consejo_investigacion.json' con miembros, sintetizador y tope_usd."
        )
    datos = json.loads(destino.read_text(encoding="utf-8"))
    return _normalizar_config_consejo(datos)


def _construir_registrador_ledger(
    consulta_id: str,
    ruta_ledger: Path | None,
) -> Callable[[dict[str, Any]], None]:
    """Devuelve un callback que registra SOLO metadatos en el ledger de idempotencia."""
    panel = ledger.ruta_ledger() if ruta_ledger is None else Path(ruta_ledger)

    def _registrar(evento: dict[str, Any]) -> None:
        # Lista blanca estricta de campos permitidos: prohibido prompt, respuesta o pregunta.
        extra: dict[str, Any] = {
            "rol": ROL_CONSEJO,
            "agent_id": ROL_CONSEJO,
            "modo": MODO_CONSEJO,
            "consulta_id": consulta_id,
            "etapa": str(evento.get("etapa") or ""),
            "motor": str(evento.get("motor") or ""),
            "modelo": str(evento.get("modelo") or ""),
            "costo_usd": round(float(evento.get("costo_usd") or 0.0), 6),
        }
        if evento.get("motivo"):
            extra["motivo"] = str(evento["motivo"])
        estado = str(evento.get("estado") or "completado")
        clave = f"consejo:{consulta_id}:{extra['etapa']}:{extra['motor']}:{extra['modelo']}"
        ledger.anotar_despacho(clave, panel, estado=estado, extra=extra)

    return _registrar


def _guardar_meta_consejo(
    dir_logs: Path,
    consulta_id: str,
    metadatos: dict[str, Any],
) -> Path | None:
    """Guarda SOLO metadatos en `logs/consejo/<consulta_id>.meta.json` (sin contenido familiar)."""
    try:
        dir_logs.mkdir(parents=True, exist_ok=True)
        ruta = dir_logs / f"{consulta_id}.meta.json"
        ruta.write_text(json.dumps(metadatos, ensure_ascii=False, indent=2), encoding="utf-8")
        return ruta
    except OSError:
        return None


def _serializar_pool_para_prompt(pool: Sequence[Mapping[str, Any]], max_entradas: int = 25) -> str:
    """Compacta el pool comun para entregarlo a cada miembro del consejo (solo lectura)."""
    entradas = []
    for idx, item in enumerate(pool[:max_entradas], start=1):
        entradas.append(
            {
                "id": idx,
                "url": item.get("url", ""),
                "titulo": item.get("titulo", ""),
                "extracto": str(item.get("extracto") or "")[:400],
                "motores": list(item.get("motores") or []),
            }
        )
    return json.dumps(entradas, ensure_ascii=False, indent=2)


def _normalizar_respuesta_consejero(
    modelo: str,
    familia: str,
    contenido: str,
    urls_pool_norm: set[str],
) -> dict[str, Any]:
    """Parsea y normaliza la respuesta JSON de un modelo del consejo."""
    parsed = _parsear_json_suelto(contenido)
    if not isinstance(parsed, dict):
        return {
            "modelo": modelo,
            "familia": familia,
            "criterios": [],
            "hechos": [],
            "conclusion": contenido.strip()[:800],
            "evidencia_insuficiente": True,
            "formato_valido": False,
        }

    criterios = [
        str(c).strip()
        for c in (parsed.get("criterios") or [])
        if isinstance(c, str) and c.strip()
    ]
    hechos_norm: list[dict[str, Any]] = []
    for h in parsed.get("hechos") or []:
        if isinstance(h, Mapping):
            afirmacion = str(h.get("hecho") or h.get("afirmacion") or h.get("texto") or "").strip()
            url = str(h.get("url") or h.get("fuente") or "").strip()
            en_pool = bool(url and normalizar_url(url) in urls_pool_norm)
            if afirmacion:
                hechos_norm.append({"hecho": afirmacion, "url": url, "en_pool": en_pool})
        elif isinstance(h, str) and h.strip():
            hechos_norm.append({"hecho": h.strip(), "url": "", "en_pool": False})

    conclusion = str(parsed.get("conclusion") or "").strip()
    evidencia_insuficiente = bool(parsed.get("evidencia_insuficiente", False))
    if not hechos_norm and not urls_pool_norm:
        evidencia_insuficiente = True

    return {
        "modelo": modelo,
        "familia": familia,
        "criterios": criterios,
        "hechos": hechos_norm,
        "conclusion": conclusion,
        "evidencia_insuficiente": evidencia_insuficiente,
        "formato_valido": True,
    }


def _ejecutar_consejo_paralelo(
    pregunta: str,
    pool: Sequence[Mapping[str, Any]],
    *,
    modelos_consejo: Sequence[Mapping[str, Any]],
    presupuesto: ControlPresupuesto,
    llamar_llm: LlamadorLLM,
    registrar_ledger: Callable[[dict[str, Any]], None],
    verificar_cuota_bolsa: VerificadorCuotaBolsa | None = None,
    timeout: int = 60,
) -> tuple[list[dict[str, Any]], list[dict[str, str]], list[dict[str, str]]]:
    """Ejecuta los miembros del consejo en paralelo, a ciegas y estrictamente en solo lectura."""
    pool_json = _serializar_pool_para_prompt(pool)
    urls_pool_norm = {
        normalizar_url(str(item.get("url") or ""))
        for item in pool
        if item.get("url")
    }
    # Cada consejero recibe exactamente el mismo prompt base (ciego respecto a otros modelos).
    mensajes_base = [
        {
            "role": "system",
            "content": (
                "Modo solo lectura estricto. Eres un miembro independiente de un consejo de "
                "investigacion. Responde usando UNICAMENTE la evidencia del POOL proporcionado. "
                "NO edites ni crees archivos, NO ejecutes comandos, NO instales, pruebes ni te "
                "registres en herramientas externas y NO inventes fuentes. Devuelve UNICAMENTE "
                "JSON valido con las claves exactas: "
                '{"criterios": ["..."], "hechos": [{"hecho": "...", "url": "<url exacta del pool>"}], '
                '"conclusion": "...", "evidencia_insuficiente": false}. '
                "Si el pool no alcanza para responder con certeza, marca evidencia_insuficiente en true."
            ),
        },
        {
            "role": "user",
            "content": f"Pregunta:\n{pregunta}\n\nPOOL DE EVIDENCIA (solo lectura):\n{pool_json}",
        },
    ]

    respuestas: list[dict[str, Any]] = []
    fallidos: list[dict[str, str]] = []
    omitidos: list[dict[str, str]] = []

    def _invocar_uno(
        spec: Mapping[str, Any],
    ) -> tuple[dict[str, Any] | None, dict[str, str] | None, dict[str, str] | None]:
        if spec.get("solo_lectura") is False:
            raise ValueError(f"Miembro '{spec.get('modelo')}' viola politica de solo lectura.")

        modelo = str(spec["modelo"])
        motor = str(spec.get("motor") or "openrouter").strip().lower()
        familia = str(spec.get("familia") or modelo.split("/")[0])
        bolsa = str(
            spec.get("bolsa")
            or ("agy-claude" if motor == "agy-claude" else ("agy-gemini" if motor == "agy" else ""))
        )
        es_gratis_agy = motor in MOTORES_GRATIS_AGY
        es_pagado = not es_gratis_agy
        estimado = 0.0 if es_gratis_agy else float(spec.get("costo_estimado") or 0.0015)

        # Verificacion previa de cuota para bolsas agy (en particular agy-claude):
        # si la cuota esta agotada, se OMITE sin fallback a OpenRouter ni otro esfuerzo.
        if es_gratis_agy and verificar_cuota_bolsa is not None and bolsa and not verificar_cuota_bolsa(bolsa):
            motivo = f"cuota_agotada_{bolsa}"
            registrar_ledger(
                {
                    "etapa": "consejo",
                    "motor": motor,
                    "modelo": modelo,
                    "costo_usd": 0.0,
                    "estado": "omitido_cuota",
                    "motivo": motivo,
                }
            )
            return None, None, {"modelo": modelo, "motor": motor, "bolsa": bolsa, "motivo": motivo}

        if es_pagado and not presupuesto.reservar(estimado):
            registrar_ledger(
                {
                    "etapa": "consejo",
                    "motor": motor,
                    "modelo": modelo,
                    "costo_usd": 0.0,
                    "estado": "omitido_tope_usd",
                    "motivo": "tope_usd",
                }
            )
            return None, {"modelo": modelo, "motor": motor, "motivo": "tope_usd"}, None

        # Copia defensiva de mensajes por hilo para garantizar aislamiento ciego.
        mensajes = [dict(m) for m in mensajes_base]
        try:
            kwargs: dict[str, Any] = {"model": modelo, "timeout": timeout, "temperature": 0.0}
            if es_pagado:
                kwargs["max_tokens"] = 700
            _validar_invocacion_solo_lectura(kwargs)
            resp = llamar_llm(mensajes, **kwargs)
            costo = presupuesto.confirmar(estimado, extraer_costo_real(resp)) if es_pagado else 0.0
            registrar_ledger(
                {
                    "etapa": "consejo",
                    "motor": motor,
                    "modelo": modelo,
                    "costo_usd": costo,
                    "estado": "completado",
                }
            )
            normalizada = _normalizar_respuesta_consejero(
                modelo,
                familia,
                str(resp.get("content") or ""),
                urls_pool_norm,
            )
            normalizada["motor"] = motor
            normalizada["costo_usd"] = round(costo, 6)
            return normalizada, None, None
        except ValueError as exc:
            if es_pagado:
                presupuesto.cancelar_reserva(estimado)
            motivo = (
                "modelo_no_en_allowlist"
                if "no permitido" in str(exc).lower()
                else "ValueError"
            )
            registrar_ledger(
                {
                    "etapa": "consejo",
                    "motor": motor,
                    "modelo": modelo,
                    "costo_usd": 0.0,
                    "estado": "fallido",
                    "motivo": motivo,
                }
            )
            return None, {"modelo": modelo, "motor": motor, "motivo": motivo}, None
        except Exception as exc:  # noqa: BLE001 - un miembro fallido o sin cuota no aborta el consejo
            if es_pagado:
                presupuesto.cancelar_reserva(estimado)
            if es_gratis_agy and _es_error_cuota_agotada(exc):
                motivo = f"cuota_agotada_{bolsa}" if bolsa else "cuota_agotada"
                registrar_ledger(
                    {
                        "etapa": "consejo",
                        "motor": motor,
                        "modelo": modelo,
                        "costo_usd": 0.0,
                        "estado": "omitido_cuota",
                        "motivo": motivo,
                    }
                )
                return None, None, {"modelo": modelo, "motor": motor, "bolsa": bolsa, "motivo": motivo}
            motivo = type(exc).__name__
            registrar_ledger(
                {
                    "etapa": "consejo",
                    "motor": motor,
                    "modelo": modelo,
                    "costo_usd": 0.0,
                    "estado": "fallido",
                    "motivo": motivo,
                }
            )
            return None, {"modelo": modelo, "motor": motor, "motivo": motivo}, None

    max_workers = max(1, len(modelos_consejo))
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futuros = {executor.submit(_invocar_uno, spec): idx for idx, spec in enumerate(modelos_consejo)}
        resultados_por_idx: dict[
            int, tuple[dict[str, Any] | None, dict[str, str] | None, dict[str, str] | None]
        ] = {}
        for futuro in as_completed(futuros):
            resultados_por_idx[futuros[futuro]] = futuro.result()

    for idx in sorted(resultados_por_idx):
        ok, err, omit = resultados_por_idx[idx]
        if ok is not None:
            respuestas.append(ok)
        if err is not None:
            fallidos.append(err)
        if omit is not None:
            omitidos.append(omit)
    return respuestas, fallidos, omitidos


def _formatear_nota_omitidos(modelos_omitidos: Sequence[Mapping[str, Any]]) -> str:
    """Construye nota explicita sobre miembros omitidos (p. ej. cuota agy-claude agotada)."""
    if not modelos_omitidos:
        return ""
    partes = []
    for item in modelos_omitidos:
        modelo = str(item.get("modelo") or "?")
        motor = str(item.get("motor") or "?")
        motivo = str(item.get("motivo") or "omitido")
        partes.append(f"{modelo} ({motor}: {motivo}, sin fallback a OpenRouter)")
    return "Miembros omitidos: " + "; ".join(partes) + "."


def _asegurar_mencion_omitidos(
    salida: dict[str, Any],
    modelos_omitidos: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """Garantiza que la sintesis mencione explicitamente cada miembro omitido."""
    if not modelos_omitidos:
        return salida
    sintesis_actual = str(salida.get("sintesis") or "").strip()
    faltantes = [
        item
        for item in modelos_omitidos
        if str(item.get("modelo") or "") and str(item.get("modelo") or "") not in sintesis_actual
    ]
    if faltantes:
        nota = _formatear_nota_omitidos(faltantes)
        salida["sintesis"] = f"{sintesis_actual} {nota}".strip() if sintesis_actual else nota
    return salida


def _sintesis_determinista_respaldo(
    respuestas_consejo: Sequence[Mapping[str, Any]],
    modelos_omitidos: Sequence[Mapping[str, Any]] = (),
) -> dict[str, Any]:
    """Construye una sintesis estructurada sin opinar si el sintetizador LLM falla o omite campos."""
    conclusiones_por_modelo: dict[str, dict[str, Any]] = {}
    hechos_por_texto: dict[str, set[str]] = {}
    hechos_con_fuente: list[dict[str, Any]] = []

    for r in respuestas_consejo:
        modelo = str(r.get("modelo") or "")
        conclusiones_por_modelo[modelo] = {
            "conclusion": str(r.get("conclusion") or ""),
            "criterios": list(r.get("criterios") or []),
            "evidencia_insuficiente": bool(r.get("evidencia_insuficiente", False)),
        }
        for h in r.get("hechos") or []:
            texto = str(h.get("hecho") or "").strip()
            if not texto:
                continue
            clave = texto.lower()
            hechos_por_texto.setdefault(clave, set()).add(modelo)
            if h.get("en_pool"):
                hechos_con_fuente.append({"hecho": texto, "url": h.get("url", ""), "modelo": modelo})

    acuerdos = [texto for texto, modelos in hechos_por_texto.items() if len(modelos) >= 2]
    afirmaciones_unicas = [
        {"modelo": next(iter(modelos)), "afirmacion": texto}
        for texto, modelos in hechos_por_texto.items()
        if len(modelos) == 1
    ]

    conclusiones_distintas = {
        str(r.get("conclusion") or "").strip().lower()
        for r in respuestas_consejo
        if str(r.get("conclusion") or "").strip()
    }
    desacuerdos: list[str] = []
    mejor_por_caso: list[dict[str, str]] = []
    if len(conclusiones_distintas) > 1:
        desacuerdos.append("Los modelos del consejo no alcanzaron consenso en su conclusion final.")
        for r in respuestas_consejo:
            criterios = list(r.get("criterios") or [])
            caso = criterios[0] if criterios else f"Escenario priorizado por {r.get('modelo', 'modelo')}"
            mejor_por_caso.append(
                {
                    "caso_de_uso": caso,
                    "opcion": str(r.get("conclusion") or "").strip(),
                    "respaldado_por": str(r.get("modelo") or ""),
                }
            )

    if not respuestas_consejo:
        sintesis = "No se obtuvieron respuestas validas de los modelos del consejo."
    elif len(conclusiones_distintas) <= 1:
        sintesis = (
            f"Consenso entre {len(respuestas_consejo)} modelo(s) basado en "
            f"{len(hechos_con_fuente)} hecho(s) citados del pool."
        )
    else:
        sintesis = (
            f"Sin consenso unico entre {len(respuestas_consejo)} modelos; "
            "se detallan acuerdos, desacuerdos y la mejor opcion por caso de uso."
        )

    salida = {
        "sintesis": sintesis,
        "acuerdos": acuerdos,
        "desacuerdos": desacuerdos,
        "afirmaciones_unicas": afirmaciones_unicas,
        "mejor_por_caso_de_uso": mejor_por_caso,
        "conclusiones_por_modelo": conclusiones_por_modelo,
    }
    return _asegurar_mencion_omitidos(salida, modelos_omitidos)


def _ejecutar_sintetizador(
    pregunta: str,
    pool: Sequence[Mapping[str, Any]],
    respuestas_consejo: Sequence[Mapping[str, Any]],
    *,
    llamar_llm: LlamadorLLM,
    registrar_ledger: Callable[[dict[str, Any]], None],
    modelo_sintetizador: str,
    modelo_sintetizador_respaldo: str | None = None,
    modelos_omitidos: Sequence[Mapping[str, Any]] = (),
    timeout: int = 90,
) -> tuple[dict[str, Any], str | None, dict[str, Any]]:
    """Ejecuta sintetizador `agy` (primario + respaldo configurable); si ambos fallan, determinista."""
    respaldo_det = _sintesis_determinista_respaldo(respuestas_consejo, modelos_omitidos=modelos_omitidos)
    meta_sint: dict[str, Any] = {
        "modelo_primario": modelo_sintetizador,
        "modelo_respaldo": modelo_sintetizador_respaldo,
        "modelo_usado": None,
        "respaldo_usado": False,
    }
    if not respuestas_consejo:
        return respaldo_det, "sin_respuestas_consejo", meta_sint

    mensajes = [
        {
            "role": "system",
            "content": (
                "Modo solo lectura estricto. Eres un sintetizador neutral. NO opines ni elijas un "
                "ganador arbitrario. NO edites archivos ni ejecutes comandos. Compara las respuestas "
                "del consejo, separa hechos con fuente del pool de opiniones, y muestra acuerdos, "
                "desacuerdos y afirmaciones de un solo modelo. Si hubo miembros omitidos (por ejemplo "
                "por cuota agotada), mencionalo explicitamente en 'sintesis'. "
                "Si no hay consenso sobre 'cual es el mejor', entrega la mejor opcion por caso de uso. "
                "Devuelve UNICAMENTE JSON valido con las claves exactas: "
                '{"sintesis": "...", "acuerdos": ["..."], "desacuerdos": ["..."], '
                '"afirmaciones_unicas": [{"modelo": "...", "afirmacion": "..."}], '
                '"mejor_por_caso_de_uso": [{"caso_de_uso": "...", "opcion": "...", "motivo": "..."}], '
                '"conclusiones_por_modelo": {"<modelo>": {"conclusion": "...", "evidencia_insuficiente": false}}}.'
            ),
        },
        {
            "role": "user",
            "content": json.dumps(
                {
                    "pregunta": pregunta,
                    "pool_urls": [item.get("url", "") for item in pool],
                    "respuestas_consejo": list(respuestas_consejo),
                    "modelos_omitidos": list(modelos_omitidos),
                },
                ensure_ascii=False,
                indent=2,
            ),
        },
    ]

    candidatos: list[tuple[str, bool]] = [(modelo_sintetizador, False)]
    if modelo_sintetizador_respaldo and modelo_sintetizador_respaldo != modelo_sintetizador:
        candidatos.append((modelo_sintetizador_respaldo, True))

    ultimo_motivo: str | None = None
    for modelo_actual, es_respaldo in candidatos:
        etapa = "sintetizador_respaldo" if es_respaldo else "sintetizador"
        try:
            kwargs: dict[str, Any] = {
                "model": modelo_actual,
                "timeout": timeout,
                "temperature": 0.0,
            }
            _validar_invocacion_solo_lectura(kwargs)
            resp = llamar_llm(mensajes, **kwargs)
            parsed = _parsear_json_suelto(str(resp.get("content") or ""))
            if not isinstance(parsed, dict):
                ultimo_motivo = "sintetizador_json_invalido"
                registrar_ledger(
                    {
                        "etapa": etapa,
                        "motor": "agy",
                        "modelo": modelo_actual,
                        "costo_usd": 0.0,
                        "estado": "fallido",
                        "motivo": ultimo_motivo,
                    }
                )
                continue

            registrar_ledger(
                {
                    "etapa": etapa,
                    "motor": "agy",
                    "modelo": modelo_actual,
                    "costo_usd": 0.0,
                    "estado": "completado",
                }
            )
            salida = {
                "sintesis": str(parsed.get("sintesis") or respaldo_det["sintesis"]).strip(),
                "acuerdos": list(parsed.get("acuerdos"))
                if isinstance(parsed.get("acuerdos"), list)
                else respaldo_det["acuerdos"],
                "desacuerdos": list(parsed.get("desacuerdos"))
                if isinstance(parsed.get("desacuerdos"), list)
                else respaldo_det["desacuerdos"],
                "afirmaciones_unicas": list(parsed.get("afirmaciones_unicas"))
                if isinstance(parsed.get("afirmaciones_unicas"), list)
                else respaldo_det["afirmaciones_unicas"],
                "mejor_por_caso_de_uso": list(parsed.get("mejor_por_caso_de_uso"))
                if isinstance(parsed.get("mejor_por_caso_de_uso"), list)
                else respaldo_det["mejor_por_caso_de_uso"],
                "conclusiones_por_modelo": dict(parsed.get("conclusiones_por_modelo"))
                if isinstance(parsed.get("conclusiones_por_modelo"), Mapping)
                else respaldo_det["conclusiones_por_modelo"],
            }
            if (
                salida["desacuerdos"]
                and not salida["mejor_por_caso_de_uso"]
                and respaldo_det["mejor_por_caso_de_uso"]
            ):
                salida["mejor_por_caso_de_uso"] = respaldo_det["mejor_por_caso_de_uso"]
            salida = _asegurar_mencion_omitidos(salida, modelos_omitidos)
            meta_sint["modelo_usado"] = modelo_actual
            meta_sint["respaldo_usado"] = es_respaldo
            return salida, None, meta_sint
        except Exception as exc:  # noqa: BLE001
            ultimo_motivo = type(exc).__name__
            registrar_ledger(
                {
                    "etapa": etapa,
                    "motor": "agy",
                    "modelo": modelo_actual,
                    "costo_usd": 0.0,
                    "estado": "fallido",
                    "motivo": ultimo_motivo,
                }
            )

    return respaldo_det, ultimo_motivo, meta_sint


def ejecutar_consejo(
    pregunta: str,
    *,
    tope_usd: float | None = None,
    motores_busqueda: Sequence[str] | None = None,
    modelos_consejo: Sequence[Mapping[str, Any]] | None = None,
    modelo_sintetizador: str | None = None,
    modelo_sintetizador_respaldo: str | None = None,
    config: Mapping[str, Any] | None = None,
    ruta_config: Path | None = None,
    verificar_cuota_bolsa: VerificadorCuotaBolsa | None = None,
    llamar_llm: LlamadorLLM | None = None,
    ruta_ledger: Path | None = None,
    dir_logs: Path | None = None,
    timeout: int = 60,
) -> dict[str, Any]:
    """Orquesta las 3 etapas del modo consejo de `investigador-ia` bajo tope duro US$0.10."""
    texto = (pregunta or "").strip()
    if not texto:
        raise ValueError("La pregunta para el consejo de investigacion no puede estar vacia.")

    necesita_cfg = (
        config is not None
        or ruta_config is not None
        or modelos_consejo is None
        or modelo_sintetizador is None
    )
    cfg = (
        _normalizar_config_consejo(config)
        if config is not None
        else (cargar_config_consejo(ruta_config) if necesita_cfg else None)
    )

    if modelos_consejo is None:
        assert cfg is not None
        miembros_efectivos: Sequence[Mapping[str, Any]] = cfg["miembros"]
    else:
        miembros_efectivos = tuple(modelos_consejo)

    if modelo_sintetizador is None:
        assert cfg is not None
        sint_primario = str(cfg["sintetizador"]["modelo"])
    else:
        sint_primario = str(modelo_sintetizador)

    if modelo_sintetizador_respaldo is None and cfg is not None:
        respaldo_cfg = cfg["sintetizador"].get("respaldo")
        sint_respaldo = str(respaldo_cfg["modelo"]) if isinstance(respaldo_cfg, Mapping) else None
    else:
        sint_respaldo = modelo_sintetizador_respaldo

    if motores_busqueda is None:
        motores_efectivos: Sequence[str] = (
            cfg["buscador"]["motores"] if cfg is not None else MOTORES_BUSQUEDA_DEFECTO
        )
    else:
        motores_efectivos = tuple(motores_busqueda)

    modelo_agy_buscador = (
        str(cfg["buscador"]["modelo_agy"]) if cfg is not None else MODELO_AGY_BUSCADOR
    )

    tope_base = (
        float(tope_usd)
        if tope_usd is not None
        else (float(cfg["tope_usd"]) if cfg is not None else TOPE_USD_CONSEJO)
    )
    tope_efectivo = max(0.0, min(tope_base, TOPE_USD_CONSEJO))

    consulta_id = uuid.uuid4().hex[:12]
    invocar = guardrails_llm.llamar_llm_seguro if llamar_llm is None else llamar_llm
    presupuesto = ControlPresupuesto(tope_usd=tope_efectivo)
    registrar = _construir_registrador_ledger(consulta_id, ruta_ledger)

    # Etapa 1: Buscador
    busqueda = ejecutar_busqueda(
        texto,
        presupuesto=presupuesto,
        motores=motores_efectivos,
        llamar_llm=invocar,
        registrar_ledger=registrar,
        modelo_agy=modelo_agy_buscador,
        timeout=timeout,
    )
    pool = busqueda["pool"]

    # Etapa 2: Consejo ciego en paralelo (solo lectura)
    respuestas_consejo, modelos_fallidos, modelos_omitidos = _ejecutar_consejo_paralelo(
        texto,
        pool,
        modelos_consejo=miembros_efectivos,
        presupuesto=presupuesto,
        llamar_llm=invocar,
        registrar_ledger=registrar,
        verificar_cuota_bolsa=verificar_cuota_bolsa,
        timeout=timeout,
    )

    # Etapa 3: Sintetizador (tier mid + respaldo configurable, agy gratis solo lectura)
    sintesis, fallo_sintetizador, meta_sint = _ejecutar_sintetizador(
        texto,
        pool,
        respuestas_consejo,
        llamar_llm=invocar,
        registrar_ledger=registrar,
        modelo_sintetizador=sint_primario,
        modelo_sintetizador_respaldo=sint_respaldo,
        modelos_omitidos=modelos_omitidos,
        timeout=max(timeout, 90),
    )

    parcial = bool(presupuesto.tope_alcanzado)
    estado = "parcial" if parcial else "completado"
    motivo = presupuesto.motivo_detencion if parcial else ""

    modelo_cierre = str(meta_sint.get("modelo_usado") or sint_primario)
    registrar(
        {
            "etapa": "cierre",
            "motor": "consejo",
            "modelo": modelo_cierre,
            "costo_usd": round(presupuesto.gastado_usd, 6),
            "estado": "parcial_tope_usd" if parcial else "completado",
            "motivo": motivo or None,
        }
    )

    # Metadatos puros para logs/consejo/ (sin pregunta, sin variantes, sin pool, sin respuestas).
    metadatos = {
        "consulta_id": consulta_id,
        "ts_lima": tiempo_lima.ahora_lima().isoformat(),
        "rol": ROL_CONSEJO,
        "modo": MODO_CONSEJO,
        "estado": estado,
        "motivo": motivo,
        "tope_usd": tope_efectivo,
        "costo_usd_total": round(presupuesto.gastado_usd, 6),
        "tope_alcanzado": parcial,
        "llamadas_pagadas": presupuesto.llamadas_pagadas,
        "motores_usados": list(busqueda["motores_usados"]),
        "motores_fallidos": list(busqueda["motores_fallidos"]),
        "modelos_consejo_ok": [r["modelo"] for r in respuestas_consejo],
        "modelos_fallidos": list(modelos_fallidos),
        "modelos_omitidos": list(modelos_omitidos),
        "modelo_sintetizador": sint_primario,
        "modelo_sintetizador_respaldo": sint_respaldo,
        "modelo_sintetizador_usado": meta_sint.get("modelo_usado"),
        "sintetizador_respaldo_usado": bool(meta_sint.get("respaldo_usado", False)),
        "fallo_sintetizador": fallo_sintetizador,
        "conteos": {
            "variantes": len(busqueda["variantes"]),
            "pool_urls": len(pool),
            "respuestas_consejo": len(respuestas_consejo),
            "motores_fallidos": len(busqueda["motores_fallidos"]),
            "modelos_fallidos": len(modelos_fallidos),
            "modelos_omitidos": len(modelos_omitidos),
        },
    }
    carpeta_logs = _DIR_LOGS_CONSEJO_DEFECTO if dir_logs is None else Path(dir_logs)
    _guardar_meta_consejo(carpeta_logs, consulta_id, metadatos)

    return {
        "consulta_id": consulta_id,
        "rol": ROL_CONSEJO,
        "modo": MODO_CONSEJO,
        "estado": estado,
        "motivo": motivo,
        "tope_usd": tope_efectivo,
        "costo_usd": round(presupuesto.gastado_usd, 6),
        "variantes": busqueda["variantes"],
        "pool": pool,
        "motores_usados": busqueda["motores_usados"],
        "motores_fallidos": busqueda["motores_fallidos"],
        "modelos_fallidos": modelos_fallidos,
        "modelos_omitidos": modelos_omitidos,
        "modelo_sintetizador_usado": meta_sint.get("modelo_usado"),
        "sintetizador_respaldo_usado": bool(meta_sint.get("respaldo_usado", False)),
        "sintesis": sintesis["sintesis"],
        "acuerdos": sintesis["acuerdos"],
        "desacuerdos": sintesis["desacuerdos"],
        "afirmaciones_unicas": sintesis["afirmaciones_unicas"],
        "mejor_por_caso_de_uso": sintesis["mejor_por_caso_de_uso"],
        "conclusiones_por_modelo": sintesis["conclusiones_por_modelo"],
    }


def formatear_informe(resultado: Mapping[str, Any]) -> str:
    """Resumen legible en texto plano para stdout o respuesta de Telegram."""
    lineas = [
        (
            f"Consejo ({resultado.get('consulta_id', '?')}) | estado={resultado.get('estado', '?')} "
            f"| costo=US$ {float(resultado.get('costo_usd') or 0.0):.4f} "
            f"/ US$ {float(resultado.get('tope_usd') or TOPE_USD_CONSEJO):.2f}"
        )
    ]
    if resultado.get("motivo"):
        lineas.append(f"Motivo: {resultado['motivo']}")
    if resultado.get("modelos_omitidos"):
        lineas.append(_formatear_nota_omitidos(resultado["modelos_omitidos"]))
    lineas.append(f"\nSintesis:\n{resultado.get('sintesis') or ''}")
    if resultado.get("acuerdos"):
        lineas.append("\nAcuerdos:")
        for item in resultado["acuerdos"]:
            lineas.append(f"- {item}")
    if resultado.get("desacuerdos"):
        lineas.append("\nDesacuerdos:")
        for item in resultado["desacuerdos"]:
            lineas.append(f"- {item}")
    if resultado.get("mejor_por_caso_de_uso"):
        lineas.append("\nMejor opcion por caso de uso:")
        for item in resultado["mejor_por_caso_de_uso"]:
            if isinstance(item, Mapping):
                caso = item.get("caso_de_uso", "")
                opcion = item.get("opcion", "")
                lineas.append(f"- {caso}: {opcion}")
            else:
                lineas.append(f"- {item}")
    if resultado.get("afirmaciones_unicas"):
        lineas.append("\nAfirmaciones de un solo modelo:")
        for item in resultado["afirmaciones_unicas"]:
            if isinstance(item, Mapping):
                lineas.append(f"- [{item.get('modelo', '?')}] {item.get('afirmacion', '')}")
            else:
                lineas.append(f"- {item}")
    return "\n".join(lineas)


def _main(argv: Sequence[str] | None = None) -> int:
    habilitar_utf8()
    parser = argparse.ArgumentParser(
        description="Modo consejo de investigador-ia (buscador multi-motor + consejo ciego + sintetizador)."
    )
    parser.add_argument("pregunta", help="Pregunta de investigacion a consultar en modo consejo")
    parser.add_argument(
        "--tope-usd",
        type=float,
        default=None,
        help=f"Tope duro en USD (maximo {TOPE_USD_CONSEJO:.2f})",
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=None,
        help="Ruta alternativa al JSON de configuracion del consejo",
    )
    parser.add_argument(
        "--texto",
        action="store_true",
        help="Imprimir resumen legible en lugar de JSON completo",
    )
    args = parser.parse_args(argv)

    resultado = ejecutar_consejo(args.pregunta, tope_usd=args.tope_usd, ruta_config=args.config)
    if args.texto:
        print(formatear_informe(resultado))
    else:
        print(json.dumps(resultado, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(_main())
