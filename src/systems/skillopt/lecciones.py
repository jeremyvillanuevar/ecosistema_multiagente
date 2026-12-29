"""Registro de lecciones revisadas para SkillOpt (S2.33, puente memoria S2.45).

Archivo JSONL en `shared/lecciones_revisadas.jsonl` (una leccion por linea):
id, fecha (Lima ISO), fuente (lecciones_purga:<version> | evals:<archivo> | memoria:<id> | manual),
rol (o null = general), texto, estado (pendiente | aprobada | descartada),
revisor (Jeremy | Nexo | null), fecha_revision, nota.

Uso CLI:
    python -m src.systems.skillopt.lecciones importar [--incluir-memoria] [--decisiones <ruta>] [--dry-run]
    python -m src.systems.skillopt.lecciones agregar [--rol <rol>] --texto "..." [--fuente manual]
    python -m src.systems.skillopt.lecciones listar [--estado pendiente|aprobada|descartada] [--rol <rol>]
    python -m src.systems.skillopt.lecciones revisar --id L001 --estado aprobada|descartada --revisor Jeremy|Nexo [--nota "..."]
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path

from src.core import archivo_despachos, roles_repo
from src.core.consola import habilitar_utf8
from src.core.qa_verificador import redactar_linea

_RAIZ = Path(__file__).resolve().parents[3]
RUTA_REGISTRO = _RAIZ / "shared" / "lecciones_revisadas.jsonl"
RUTA_DECISIONES = _RAIZ / "docs" / "memoria" / "decisiones.md"

ESTADOS_VALIDOS = ("pendiente", "aprobada", "descartada")
ESTADOS_REVISION = ("aprobada", "descartada")
REVISORES_VALIDOS = ("Jeremy", "Nexo")
MAX_TEXTO_LECCION = 600

_PATRON_INFERENCIA = re.compile(r"^_Inferencia de un modelo[^_]*_\s*")
_PATRON_ID = re.compile(r"^L(\d+)$")
_PATRON_COR_ENCABEZADO = re.compile(r"^###\s+\[CORRECCION\]\s*(.*)$")
_PATRON_COR_ID = re.compile(r"^(COR-[A-Za-z0-9_-]+)(?:\s*(?:[·|:\-–—]+)\s*|\s+|$)(.*)$")
_PATRON_ETIQUETA_COR = re.compile(r"\*\*correcci[oó]n\s*:?\*\*\s*:?\s*", re.IGNORECASE)
_PATRON_ETIQUETA_REGLA = re.compile(
    r"^(?:[-*]\s+)?(?:\*\*Regla:\*\*|\*\*Regla\*\*:|Regla:)\s*(.*)$",
    re.IGNORECASE,
)
_PATRON_FIN_ORACION = re.compile(r"[.!?](?=\s)")
_PATRON_MARCADOR_MD = re.compile(r"(\*\*|__)")


class ErrorLecciones(ValueError):
    """Error de validacion o uso del registro de lecciones."""


def ahora_lima_iso(ahora: datetime | None = None) -> str:
    """Timestamp ISO-8601 en hora de Lima (UTC-5, sin horario de verano)."""
    if ahora is None:
        momento = datetime.now(archivo_despachos.ZONA_LIMA)
    elif ahora.tzinfo is None:
        momento = ahora.replace(tzinfo=archivo_despachos.ZONA_LIMA)
    else:
        momento = ahora.astimezone(archivo_despachos.ZONA_LIMA)
    return momento.isoformat(timespec="seconds")


def _recortar_limpio(texto: str, maximo: int) -> str:
    """Recorta texto por fin de oracion o limite de palabra sin partir comandos."""
    if len(texto) <= maximo:
        return texto
    if maximo <= 0:
        return ""
    if maximo == 1:
        return "…"
    limite = maximo - 1
    prefijo = texto[:limite]

    umbral_oracion = max(1, limite // 2)
    fin_oracion = None
    for casado in _PATRON_FIN_ORACION.finditer(texto[:maximo]):
        if casado.end() <= limite:
            fin_oracion = casado.end()
    if fin_oracion is not None and fin_oracion >= umbral_oracion:
        return prefijo[:fin_oracion].rstrip() + "…"

    if texto[limite].isspace():
        return prefijo.rstrip(" ,;:") + "…"
    ultimo_espacio = prefijo.rfind(" ")
    if ultimo_espacio > 0:
        recorte = prefijo[:ultimo_espacio].rstrip(" ,;:")
        if recorte:
            return recorte + "…"
    return prefijo.rstrip() + "…"


def sanitizar_sin_genealogia(texto: str, *, maximo: int = MAX_TEXTO_LECCION) -> str:
    """Colapsa espacios, redacta secretos/sesiones y omite cualquier indicio genealogico."""
    bruto = " ".join(str(texto or "").split()).strip()
    if not bruto:
        return ""
    if (
        archivo_despachos.OMITIDO.lower() in bruto.lower()
        or "genealogia_root" in bruto.lower()
        or archivo_despachos.es_contenido_genealogico(bruto, rol=None)
    ):
        return archivo_despachos.OMITIDO
    limpio = redactar_linea(bruto).strip()
    limpio = archivo_despachos._PATRON_URL_CLAVE.sub(r"\1***", limpio).strip()
    limpio = archivo_despachos._PATRON_SESION.sub("session_***", limpio).strip()
    if archivo_despachos.es_contenido_genealogico(limpio, rol=None):
        return archivo_despachos.OMITIDO
    return _recortar_limpio(limpio, maximo)


def normalizar_rol_opcional(rol: str | None) -> str | None:
    """Valida el rol contra el catalogo operativo o devuelve None (general)."""
    if rol is None:
        return None
    texto = str(rol).strip()
    if not texto or texto.lower() in ("general", "null", "none"):
        return None
    normalizado = roles_repo.normalizar_rol(texto)
    validos = roles_repo.cargar_roles_operativos()
    if normalizado not in validos:
        raise ErrorLecciones(
            f"Rol desconocido: {rol!r}. Validos: {', '.join(sorted(validos))} (o general/null)."
        )
    return normalizado


def validar_fuente(fuente: str) -> str:
    """Valida `lecciones_purga:<version>`, `evals:<archivo>`, `memoria:<id>` o `manual`."""
    valor = str(fuente or "").strip()
    if valor == "manual":
        return valor
    for prefijo in ("lecciones_purga:", "evals:", "memoria:"):
        if valor.startswith(prefijo) and len(valor) > len(prefijo):
            return valor
    raise ErrorLecciones(
        f"Fuente invalida: {fuente!r}. Usa 'manual', 'lecciones_purga:<version>', "
        "'evals:<archivo>' o 'memoria:<id>'."
    )


def cargar_lecciones(ruta: Path | None = None) -> list[dict]:
    """Lee todas las lecciones del JSONL (lista vacia si aun no existe)."""
    destino = Path(ruta or RUTA_REGISTRO)
    if not destino.exists():
        return []
    registros: list[dict] = []
    for numero, linea in enumerate(destino.read_text(encoding="utf-8").splitlines(), start=1):
        linea = linea.strip()
        if not linea:
            continue
        try:
            dato = json.loads(linea)
        except json.JSONDecodeError as exc:
            raise ErrorLecciones(f"Linea {numero} invalida en {destino}: {exc}") from exc
        if isinstance(dato, dict):
            registros.append(dato)
    return registros


def guardar_lecciones(registros: list[dict], ruta: Path | None = None) -> Path:
    """Escribe el JSONL completo en UTF-8 con fin de linea LF."""
    destino = Path(ruta or RUTA_REGISTRO)
    destino.parent.mkdir(parents=True, exist_ok=True)
    contenido = "\n".join(json.dumps(item, ensure_ascii=False) for item in registros)
    if contenido:
        contenido += "\n"
    destino.write_text(contenido, encoding="utf-8", newline="\n")
    return destino


def _siguiente_id(registros: list[dict]) -> str:
    mayor = 0
    for item in registros:
        casado = _PATRON_ID.match(str(item.get("id") or ""))
        if casado:
            mayor = max(mayor, int(casado.group(1)))
    return f"L{mayor + 1:03d}"


def _version_de_titulo_seccion(titulo: str) -> str:
    casado = archivo_despachos._PATRON_VERSION.match(titulo or "")
    if casado:
        return casado.group(1)
    if (titulo or "").startswith(archivo_despachos.VERSION_ANTERIOR):
        return archivo_despachos.VERSION_ANTERIOR
    return archivo_despachos.ancla_de(titulo)


def extraer_lecciones_archivo_despachos(ruta_archivo: Path | None = None) -> list[dict]:
    """Extrae bloques «### Lecciones (IA, revisar)» de `docs/archivo_despachos.md`."""
    archivo = Path(ruta_archivo) if ruta_archivo is not None else archivo_despachos.ruta_archivo()
    if not archivo.exists():
        return []
    texto = archivo.read_text(encoding="utf-8")
    _preambulo, secciones, orden = archivo_despachos._parsear_archivo(texto)
    extraidas: list[dict] = []
    for ancla in orden:
        datos = secciones[ancla]
        version = _version_de_titulo_seccion(datos["titulo"])
        en_lecciones = False
        partes: list[str] = []
        for linea in datos["lineas"]:
            limpia = linea.strip()
            if limpia == archivo_despachos.SUBTITULO_LECCIONES:
                en_lecciones = True
                continue
            if not en_lecciones:
                continue
            if limpia.startswith("### "):
                break
            if archivo_despachos._PATRON_LECCIONES.match(limpia):
                continue
            if limpia:
                partes.append(limpia)
        if not partes:
            continue
        crudo = _PATRON_INFERENCIA.sub("", " ".join(partes)).strip()
        limpio = sanitizar_sin_genealogia(crudo)
        if limpio:
            extraidas.append(
                {
                    "fuente": f"lecciones_purga:{version}",
                    "rol": None,
                    "texto": limpio,
                }
            )
    return extraidas


def _extraer_texto_correccion(titulo_corto: str, cuerpo_lineas: list[str]) -> tuple[str, bool]:
    """Extrae texto de una correccion priorizando `Regla:` sobre `titulo + cuerpo`."""
    for linea in cuerpo_lineas:
        casado_regla = _PATRON_ETIQUETA_REGLA.match(linea.strip())
        if not casado_regla:
            continue
        regla_cruda = _PATRON_MARCADOR_MD.sub("", casado_regla.group(1)).strip()
        if regla_cruda:
            return sanitizar_sin_genealogia(regla_cruda), True

    titulo = _PATRON_MARCADOR_MD.sub("", " ".join(titulo_corto.split())).strip()
    partes_cuerpo: list[str] = []
    for linea in cuerpo_lineas:
        limpia = linea.strip()
        if not limpia or limpia == "---":
            continue
        if limpia.startswith(("- ", "* ")):
            limpia = limpia[2:].strip()
        limpia = _PATRON_ETIQUETA_COR.sub("", limpia)
        limpia = _PATRON_MARCADOR_MD.sub("", limpia).strip()
        if limpia:
            partes_cuerpo.append(limpia)
    cuerpo = " ".join(partes_cuerpo).strip()
    if titulo and cuerpo:
        separador = " " if titulo.endswith((":", ".", "!", "?")) else ": "
        combinado = f"{titulo}{separador}{cuerpo}"
    else:
        combinado = titulo or cuerpo
    return sanitizar_sin_genealogia(combinado), False


def _limpiar_texto_correccion(titulo_corto: str, cuerpo_lineas: list[str]) -> str:
    """Combina titulo corto y cuerpo limpiando marcadores Markdown simples y sanitizando."""
    texto, _tiene_regla = _extraer_texto_correccion(titulo_corto, cuerpo_lineas)
    return texto


def extraer_correcciones_memoria(ruta_decisiones: Path | None = None) -> list[dict]:
    """Extrae secciones `### [CORRECCION] ...` de `docs/memoria/decisiones.md`."""
    archivo = Path(ruta_decisiones) if ruta_decisiones is not None else RUTA_DECISIONES
    if not archivo.exists():
        return []

    extraidas: list[dict] = []
    actual: dict | None = None

    def _cerrar_actual() -> None:
        if actual is None:
            return
        limpio, tiene_regla = _extraer_texto_correccion(actual["titulo"], actual["lineas"])
        if limpio and limpio != archivo_despachos.OMITIDO:
            extraidas.append(
                {
                    "fuente": actual["fuente"],
                    "rol": None,
                    "texto": limpio,
                    "tiene_regla": tiene_regla,
                }
            )

    for linea in archivo.read_text(encoding="utf-8").splitlines():
        limpia = linea.strip()
        casado = _PATRON_COR_ENCABEZADO.match(limpia)
        if casado:
            _cerrar_actual()
            resto = casado.group(1).strip()
            casado_id = _PATRON_COR_ID.match(resto)
            if casado_id:
                id_cor = casado_id.group(1).strip()
                titulo = casado_id.group(2).strip()
                fuente = f"memoria:{id_cor}"
            else:
                titulo = resto
                fuente = "memoria:decisiones.md"
            actual = {"fuente": fuente, "titulo": titulo, "lineas": []}
            continue

        if actual is not None:
            if limpia.startswith(("## ", "### ")):
                _cerrar_actual()
                actual = None
            else:
                actual["lineas"].append(linea)

    _cerrar_actual()
    return extraidas


def _construir_nuevas_lecciones(
    existentes: list[dict],
    candidatas: list[tuple[str, dict]],
    *,
    fecha: str,
) -> tuple[list[dict], dict[str, int]]:
    """Deduplica candidatas por (fuente, texto) y genera registros pendientes."""
    claves_vistas = {(item.get("fuente"), item.get("texto")) for item in existentes}
    trabajo = list(existentes)
    nuevas: list[dict] = []
    por_fuente: dict[str, int] = {}

    for origen, cand in candidatas:
        clave = (cand["fuente"], cand["texto"])
        if clave in claves_vistas:
            continue
        claves_vistas.add(clave)
        nueva = {
            "id": _siguiente_id(trabajo),
            "fecha": fecha,
            "fuente": cand["fuente"],
            "rol": cand["rol"],
            "texto": cand["texto"],
            "estado": "pendiente",
            "revisor": None,
            "fecha_revision": None,
            "nota": None,
        }
        trabajo.append(nueva)
        nuevas.append(nueva)
        por_fuente[origen] = por_fuente.get(origen, 0) + 1

    return nuevas, por_fuente


def importar_lecciones(
    *,
    archivo_despachos_ruta: Path | None = None,
    registro: Path | None = None,
    ahora: datetime | None = None,
) -> dict:
    """Importa lecciones de `docs/archivo_despachos.md` como pendiente (idempotente)."""
    destino = Path(registro or RUTA_REGISTRO)
    existentes = cargar_lecciones(destino)
    candidatas = extraer_lecciones_archivo_despachos(archivo_despachos_ruta)
    nuevas, _ = _construir_nuevas_lecciones(
        existentes,
        [("archivo_despachos", c) for c in candidatas],
        fecha=ahora_lima_iso(ahora),
    )
    if nuevas or not destino.exists():
        existentes.extend(nuevas)
        guardar_lecciones(existentes, destino)
    return {
        "registro": str(destino),
        "importadas": len(nuevas),
        "omitidas_duplicadas": len(candidatas) - len(nuevas),
        "total": len(existentes),
        "nuevas": nuevas,
    }


def _es_fuente_cor_unico(fuente: object) -> bool:
    return isinstance(fuente, str) and fuente.startswith("memoria:COR-")


def sincronizar_lecciones_cierre(
    *,
    raiz: Path | None = None,
    archivo_despachos_ruta: Path | None = None,
    decisiones_ruta: Path | None = None,
    registro: Path | None = None,
    dry_run: bool = False,
    refrescar: bool = True,
    ahora: datetime | None = None,
) -> dict:
    """Sincroniza lecciones de archivo_despachos y correcciones de memoria en estado pendiente."""
    if raiz is not None:
        base = Path(raiz)
        if archivo_despachos_ruta is None:
            archivo_despachos_ruta = base / "docs" / "archivo_despachos.md"
        if decisiones_ruta is None:
            decisiones_ruta = base / "docs" / "memoria" / "decisiones.md"
        if registro is None:
            registro = base / "shared" / "lecciones_revisadas.jsonl"
    destino = Path(registro or RUTA_REGISTRO)

    cand_despachos = extraer_lecciones_archivo_despachos(archivo_despachos_ruta)
    cand_memoria = extraer_correcciones_memoria(decisiones_ruta)
    candidatas_validas: list[tuple[str, dict]] = [
        ("archivo_despachos", c)
        for c in cand_despachos
        if c.get("texto") and c.get("texto") != archivo_despachos.OMITIDO
    ] + [
        ("memoria", c)
        for c in cand_memoria
        if c.get("texto") and c.get("texto") != archivo_despachos.OMITIDO
    ]

    existentes = cargar_lecciones(destino)
    fuentes_cor_existentes = {
        item.get("fuente") for item in existentes if _es_fuente_cor_unico(item.get("fuente"))
    }
    candidatas_nuevas: list[tuple[str, dict]] = []
    actualizaciones_detectadas = 0

    for origen, cand in candidatas_validas:
        fuente = cand["fuente"]
        if _es_fuente_cor_unico(fuente) and fuente in fuentes_cor_existentes:
            if refrescar and cand.get("tiene_regla"):
                actualizo_esta = False
                for item in existentes:
                    if (
                        item.get("fuente") == fuente
                        and item.get("estado") == "pendiente"
                        and item.get("texto") != cand["texto"]
                    ):
                        if not dry_run:
                            item["texto"] = cand["texto"]
                        actualizo_esta = True
                if actualizo_esta:
                    actualizaciones_detectadas += 1
            continue
        candidatas_nuevas.append((origen, cand))

    nuevas, conteo_fuente = _construir_nuevas_lecciones(
        existentes,
        candidatas_nuevas,
        fecha=ahora_lima_iso(ahora),
    )
    por_fuente = {
        "archivo_despachos": conteo_fuente.get("archivo_despachos", 0),
        "memoria": conteo_fuente.get("memoria", 0),
    }
    omitidas_duplicadas = len(candidatas_validas) - len(nuevas) - actualizaciones_detectadas

    if not dry_run and (nuevas or actualizaciones_detectadas):
        existentes.extend(nuevas)
        guardar_lecciones(existentes, destino)

    return {
        "dry_run": bool(dry_run),
        "registro": str(destino),
        "nuevas_detectadas": len(nuevas),
        "importadas": 0 if dry_run else len(nuevas),
        "actualizaciones_detectadas": actualizaciones_detectadas,
        "actualizadas": 0 if dry_run else actualizaciones_detectadas,
        "omitidas_duplicadas": omitidas_duplicadas,
        "total": len(existentes),
        "por_fuente": por_fuente,
        "nuevas": nuevas,
    }


def agregar_leccion(
    texto: str,
    *,
    rol: str | None = None,
    fuente: str = "manual",
    registro: Path | None = None,
    ahora: datetime | None = None,
) -> dict:
    """Agrega una leccion manualmente (o desde evals) en estado `pendiente`."""
    destino = Path(registro or RUTA_REGISTRO)
    rol_norm = normalizar_rol_opcional(rol)
    fuente_val = validar_fuente(fuente)
    limpio = sanitizar_sin_genealogia(texto)
    if not limpio:
        raise ErrorLecciones("El texto de la leccion no puede estar vacio.")
    registros = cargar_lecciones(destino)
    nueva = {
        "id": _siguiente_id(registros),
        "fecha": ahora_lima_iso(ahora),
        "fuente": fuente_val,
        "rol": rol_norm,
        "texto": limpio,
        "estado": "pendiente",
        "revisor": None,
        "fecha_revision": None,
        "nota": None,
    }
    registros.append(nueva)
    guardar_lecciones(registros, destino)
    return nueva


def listar_lecciones(
    *,
    estado: str | None = None,
    rol: str | None = None,
    registro: Path | None = None,
) -> list[dict]:
    """Lista lecciones filtrando opcionalmente por estado y/o rol."""
    if estado is not None and estado not in ESTADOS_VALIDOS:
        raise ErrorLecciones(
            f"Estado invalido: {estado!r}. Validos: {', '.join(ESTADOS_VALIDOS)}."
        )
    filtrar_rol = rol is not None
    rol_norm = normalizar_rol_opcional(rol) if filtrar_rol else None
    registros = cargar_lecciones(registro)
    salida: list[dict] = []
    for item in registros:
        if estado is not None and item.get("estado") != estado:
            continue
        if filtrar_rol and item.get("rol") != rol_norm:
            continue
        salida.append(item)
    return salida


def revisar_leccion(
    id_leccion: str,
    *,
    estado: str,
    revisor: str,
    nota: str | None = None,
    registro: Path | None = None,
    ahora: datetime | None = None,
) -> dict:
    """Aprueba o descarta una leccion; exige revisor Jeremy o Nexo."""
    if revisor not in REVISORES_VALIDOS:
        raise ErrorLecciones(
            f"Revisor invalido: {revisor!r}. Solo Jeremy o Nexo pueden revisar lecciones."
        )
    if estado not in ESTADOS_REVISION:
        raise ErrorLecciones(
            f"Estado de revision invalido: {estado!r}. Usa 'aprobada' o 'descartada'."
        )
    destino = Path(registro or RUTA_REGISTRO)
    registros = cargar_lecciones(destino)
    nota_limpia = sanitizar_sin_genealogia(nota) if nota is not None and str(nota).strip() else None
    actualizada = None
    for item in registros:
        if item.get("id") == id_leccion:
            item["estado"] = estado
            item["revisor"] = revisor
            item["fecha_revision"] = ahora_lima_iso(ahora)
            item["nota"] = nota_limpia
            actualizada = item
            break
    if actualizada is None:
        raise ErrorLecciones(f"No existe la leccion con id {id_leccion!r}.")
    guardar_lecciones(registros, destino)
    return actualizada


def lecciones_aprobadas_para_rol(rol: str, *, registro: Path | None = None) -> list[dict]:
    """Solo lecciones aprobadas del rol o generales (excluye marcadores omitidos)."""
    rol_norm = normalizar_rol_opcional(rol)
    aprobadas = listar_lecciones(estado="aprobada", registro=registro)
    return [
        item
        for item in aprobadas
        if item.get("rol") in (rol_norm, None)
        and item.get("texto")
        and item.get("texto") != archivo_despachos.OMITIDO
    ]


def _formatear_lista(items: list[dict]) -> str:
    if not items:
        return "(sin lecciones que coincidan)"
    lineas = []
    for item in items:
        rol_txt = item.get("rol") or "general"
        rev_txt = f" | rev={item['revisor']}" if item.get("revisor") else ""
        lineas.append(
            f"{item['id']} [{item['estado']}] ({rol_txt}, {item['fuente']}{rev_txt}): {item['texto']}"
        )
    return "\n".join(lineas)


def main(argv=None) -> int:
    habilitar_utf8()
    parser = argparse.ArgumentParser(
        prog="python -m src.systems.skillopt.lecciones",
        description="Registro de lecciones revisadas para SkillOpt.",
    )
    sub = parser.add_subparsers(dest="comando", required=True)

    p_imp = sub.add_parser("importar", help="Importa lecciones de docs/archivo_despachos.md.")
    p_imp.add_argument("--archivo", default=None, help="Ruta alternativa a archivo_despachos.md.")
    p_imp.add_argument("--registro", default=None, help="Ruta alternativa al JSONL.")
    p_imp.add_argument(
        "--incluir-memoria",
        action="store_true",
        help="Incluye secciones [CORRECCION] de docs/memoria/decisiones.md.",
    )
    p_imp.add_argument(
        "--decisiones",
        default=None,
        help="Ruta alternativa a docs/memoria/decisiones.md.",
    )
    p_imp.add_argument(
        "--dry-run",
        action="store_true",
        help="Detecta lecciones nuevas sin crear ni escribir el JSONL.",
    )
    p_imp.add_argument(
        "--refrescar",
        action="store_true",
        default=True,
        help="Refresca en sitio lecciones pendientes memoria:COR-* con Regla: (activo por defecto).",
    )
    p_imp.add_argument(
        "--sin-refrescar",
        action="store_false",
        dest="refrescar",
        help="Desactiva el refresco en sitio de lecciones pendientes memoria:COR-*.",
    )
    p_imp.add_argument("--json", action="store_true", help="Salida en JSON.")

    p_agr = sub.add_parser("agregar", help="Agrega una leccion pendiente.")
    p_agr.add_argument("--rol", default=None, help="Rol destino (omitir para general).")
    p_agr.add_argument("--texto", required=True, help="Texto corto de la leccion.")
    p_agr.add_argument(
        "--fuente",
        default="manual",
        help="manual | evals:<archivo> | lecciones_purga:<ver> | memoria:<id>.",
    )
    p_agr.add_argument("--registro", default=None, help="Ruta alternativa al JSONL.")
    p_agr.add_argument("--json", action="store_true", help="Salida en JSON.")

    p_lis = sub.add_parser("listar", help="Lista lecciones registradas.")
    p_lis.add_argument("--estado", default=None, choices=ESTADOS_VALIDOS, help="Filtrar por estado.")
    p_lis.add_argument("--rol", default=None, help="Filtrar por rol (o 'general').")
    p_lis.add_argument("--registro", default=None, help="Ruta alternativa al JSONL.")
    p_lis.add_argument("--json", action="store_true", help="Salida en JSON.")

    p_rev = sub.add_parser("revisar", help="Aprueba o descarta una leccion (Jeremy o Nexo).")
    p_rev.add_argument("--id", required=True, dest="id_leccion", help="ID de la leccion (p. ej. L001).")
    p_rev.add_argument("--estado", required=True, choices=ESTADOS_REVISION, help="aprobada o descartada.")
    p_rev.add_argument("--revisor", required=True, help="Jeremy o Nexo.")
    p_rev.add_argument("--nota", default=None, help="Nota opcional de la revision.")
    p_rev.add_argument("--registro", default=None, help="Ruta alternativa al JSONL.")
    p_rev.add_argument("--json", action="store_true", help="Salida en JSON.")

    args = parser.parse_args(argv)
    registro = Path(args.registro) if args.registro else None
    try:
        if args.comando == "importar":
            archivo = Path(args.archivo) if args.archivo else None
            if not args.incluir_memoria and not args.decisiones and not args.dry_run:
                res = importar_lecciones(archivo_despachos_ruta=archivo, registro=registro)
            elif args.incluir_memoria or args.decisiones:
                decisiones = Path(args.decisiones) if args.decisiones else None
                res = sincronizar_lecciones_cierre(
                    archivo_despachos_ruta=archivo,
                    decisiones_ruta=decisiones,
                    registro=registro,
                    dry_run=args.dry_run,
                    refrescar=args.refrescar,
                )
            else:
                destino = Path(registro or RUTA_REGISTRO)
                existentes = cargar_lecciones(destino)
                candidatas = extraer_lecciones_archivo_despachos(archivo)
                nuevas, _ = _construir_nuevas_lecciones(
                    existentes,
                    [("archivo_despachos", c) for c in candidatas],
                    fecha=ahora_lima_iso(),
                )
                res = {
                    "dry_run": True,
                    "registro": str(destino),
                    "nuevas_detectadas": len(nuevas),
                    "importadas": 0,
                    "omitidas_duplicadas": len(candidatas) - len(nuevas),
                    "total": len(existentes),
                    "nuevas": nuevas,
                }
            if args.json:
                print(json.dumps(res, ensure_ascii=False, indent=2))
            elif args.dry_run:
                extra_act = (
                    f" | actualizaciones detectadas: {res['actualizaciones_detectadas']}"
                    if "actualizaciones_detectadas" in res
                    else ""
                )
                print(
                    f"Dry-run: nuevas detectadas: {res['nuevas_detectadas']}{extra_act} | "
                    f"duplicadas omitidas: {res['omitidas_duplicadas']} | "
                    f"total actual: {res['total']}"
                )
            else:
                extra_act = (
                    f" | actualizadas: {res['actualizadas']}"
                    if "actualizadas" in res
                    else ""
                )
                print(
                    f"Importadas: {res['importadas']}{extra_act} | duplicadas omitidas: "
                    f"{res['omitidas_duplicadas']} | total: {res['total']}"
                )
        elif args.comando == "agregar":
            item = agregar_leccion(
                args.texto, rol=args.rol, fuente=args.fuente, registro=registro
            )
            if args.json:
                print(json.dumps(item, ensure_ascii=False, indent=2))
            else:
                print(f"Agregada {item['id']} [{item['estado']}] ({item['rol'] or 'general'})")
        elif args.comando == "listar":
            items = listar_lecciones(estado=args.estado, rol=args.rol, registro=registro)
            if args.json:
                print(json.dumps(items, ensure_ascii=False, indent=2))
            else:
                print(_formatear_lista(items))
        elif args.comando == "revisar":
            item = revisar_leccion(
                args.id_leccion,
                estado=args.estado,
                revisor=args.revisor,
                nota=args.nota,
                registro=registro,
            )
            if args.json:
                print(json.dumps(item, ensure_ascii=False, indent=2))
            else:
                print(f"Revisada {item['id']} -> {item['estado']} por {item['revisor']}")
    except ErrorLecciones as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
