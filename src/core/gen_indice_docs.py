"""Generador/verificador del indice de documentos (INDICE.md).

Por que existe (anti-drift): un `.md` que nadie registra es, para los agentes,
como si no existiera. Aqui TODO `.md` rastreado por git debe llevar una FICHA
(cabecera YAML simple en la primera linea) o estar en `EXCLUSIONES` con motivo.
`INDICE.md` (raiz) se genera desde esas fichas y se verifica sin modelo ni red.

Uso:
    python -m src.core.gen_indice_docs           # genera/reescribe INDICE.md
    python -m src.core.gen_indice_docs --check    # verifica fichas e INDICE.md (exit 1 si algo falla)
"""

from __future__ import annotations

import argparse
import datetime
import re
import subprocess
import sys
from pathlib import Path

from src.core import git_bin

_RAIZ = Path(__file__).resolve().parents[2]
_NOMBRE_DESTINO = "INDICE.md"
_DESTINO = _RAIZ / _NOMBRE_DESTINO


class GitNoDisponibleError(RuntimeError):
    """No se pudo resolver `git`: sin el no se sabe que `.md` estan rastreados (fail-closed)."""

TIPOS = ("norma", "referencia", "bitacora", "auditoria", "encargo", "propuesta")
ESTADOS = ("vigente", "historico", "reemplazado")

# Exclusiones explicitas (ruta -> motivo). Un `.md` rastreado que no tenga ficha
# y no este aqui hace fallar `--check`: asi ningun archivo nuevo se pierde.
EXCLUSIONES: dict[str, str] = {
    # Frontmatter propio exigido por la herramienta Cline (test_reglas_duras valida name == carpeta).
    ".cline/skills/agy-antigravity/SKILL.md": "frontmatter propio de la herramienta Cline (name == carpeta)",
    ".cline/skills/auditoria-secretos/SKILL.md": "frontmatter propio de la herramienta Cline (name == carpeta)",
    ".cline/skills/bionic-local/SKILL.md": "frontmatter propio de la herramienta Cline (name == carpeta)",
    ".cline/skills/cline-cli/SKILL.md": "frontmatter propio de la herramienta Cline (name == carpeta)",
    ".cline/skills/openrouter/SKILL.md": "frontmatter propio de la herramienta Cline (name == carpeta)",
    ".cline/skills/python-pytest-ruff/SKILL.md": "frontmatter propio de la herramienta Cline (name == carpeta)",
    ".cline/skills/sqlite/SKILL.md": "frontmatter propio de la herramienta Cline (name == carpeta)",
    # Generado por otro proceso.
    "INDICE.md": "generado por src.core.gen_indice_docs; no se edita a mano",
    "shared/REGISTRO_ROLES.md": "generado por src.core.gen_registro_roles (paridad exacta en test_paridad_roles_modelos)",
    # Editado/leido por codigo del radar.
    "shared/RADAR_TECNOLOGICO.md": "tabla editada y leida por la etapa 4 del radar (artefacto derivado)",
    # Punto de entrada; el encargo de la tarea 20 indica no tocarlo.
    "README.md": "punto de entrada del repositorio; la tarea 20 indica no tocarlo",
    # Skills de rol: se cargan como system prompt (delegacion).
    "src/skills/arquitecto-ecosistema/SKILL.md": "system prompt del rol (src.core.delegacion)",
    "src/skills/admin-genealogia/SKILL.md": "system prompt del rol (src.core.delegacion)",
    "src/skills/consulta-genealogia/SKILL.md": "system prompt del rol; test_delegacion verifica su contenido embebido",
    "src/skills/control-costos/SKILL.md": "system prompt del rol (src.core.delegacion)",
    "src/skills/despachador/SKILL.md": "system prompt del rol (src.core.delegacion)",
    "src/skills/documentador/SKILL.md": "system prompt del rol (src.core.delegacion)",
    "src/skills/investigador-ia/SKILL.md": "system prompt del rol (src.core.delegacion)",
    "src/skills/investigador-genealogia/SKILL.md": "system prompt del rol (src.core.delegacion)",
    "src/skills/programador/SKILL.md": "system prompt del rol (src.core.delegacion)",
    # Documentos de genealogia leidos como texto por el candado de gobernanza.
    "src/skills/consulta-genealogia/ESPECIFICACION_DATOS.md": "leido como texto por test_config_ssot (candado genealogico)",
    "src/skills/consulta-genealogia/OPERACIONES.md": "leido como texto por test_config_ssot (candado genealogico)",
    "src/systems/genealogia/GUARDRAILS.md": "leido como texto por test_config_ssot (candado genealogico)",
    # Prompt que se envia al modelo.
    "src/systems/radar/SKILL_evaluar_herramienta_ia.md": "la etapa 1 del radar lo carga como prompt del modelo (cargar_skill)",
    # Reportes generados por el radar (etapa 2, save_report).
    "src/systems/radar/reportes/2026-11-22_clai2_bleeding.md": "reporte generado por la etapa 2 del radar",
    "src/systems/radar/reportes/2026-11-22_langgraph-prebuilt==1.1.3.md": "reporte generado por la etapa 2 del radar",
    "src/systems/radar/reportes/2026-11-22_langgraph==1.2.23.md": "reporte generado por la etapa 2 del radar",
    "src/systems/radar/reportes/2026-11-22_langgraph==1.2.24.md": "reporte generado por la etapa 2 del radar",
    "src/systems/radar/reportes/2026-11-22_test_item.md": "reporte generado por la etapa 2 del radar",
    "src/systems/radar/reportes/2026-11-22_v2.70.0_(2026-11-17).md": "reporte generado por la etapa 2 del radar",
    "src/systems/radar/reportes/2026-11-22_v2.71.0_(2026-11-18).md": "reporte generado por la etapa 2 del radar",
    "src/systems/radar/reportes/2026-11-23_test_item.md": "reporte generado por la etapa 2 del radar",
}


def _exclusion_patron(ruta: str) -> str | None:
    """Exclusiones por patron para artefactos generados cuya ruta incluye fecha/rol."""
    if ruta.startswith("shared/skillopt/propuestas/") and ruta.endswith("/SKILL.propuesto.md"):
        return "propuesta SkillOpt de SKILL.md (system prompt propuesto, sin ficha YAML)"
    return None


def _normalizar(texto: str) -> str:
    """Normaliza fin de linea a LF para leer y comparar sin ruido de plataforma."""
    return texto.replace("\r\n", "\n")


def _fecha_valida(fecha: str) -> bool:
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", fecha or ""):
        return False
    try:
        datetime.date(int(fecha[:4]), int(fecha[5:7]), int(fecha[8:10]))
    except ValueError:
        return False
    return True


def _parsear_ficha(texto: str):
    """Devuelve (datos, error).

    - datos None y error None: el archivo no empieza con una ficha (`---`).
    - datos None y error str: el bloque de ficha esta malformado o no cierra.
    - datos dict: bloque leido (claves desconocidas incluidas; se ignoran al validar).
    """
    lineas = _normalizar(texto).split("\n")
    if not lineas or lineas[0].strip() != "---":
        return None, None
    datos: dict[str, str] = {}
    for i, linea in enumerate(lineas[1:], start=1):
        if linea.strip() == "---":
            return datos, None
        if not linea.strip():
            continue
        if ":" not in linea:
            return None, f"linea {i + 1} del bloque de ficha sin 'clave: valor': {linea!r}"
        clave, _, valor = linea.partition(":")
        datos[clave.strip()] = valor.strip()
    return None, "el bloque de ficha (---) no cierra"


def _validar_ficha(datos: dict[str, str], existentes: set[str]) -> list[str]:
    errores: list[str] = []
    tipo = datos.get("tipo", "")
    if tipo not in TIPOS:
        errores.append(f"tipo invalido {tipo!r} (validos: {', '.join(TIPOS)})")
    estado = datos.get("estado", "")
    if estado not in ESTADOS:
        errores.append(f"estado invalido {estado!r} (validos: {', '.join(ESTADOS)})")
    if not _fecha_valida(datos.get("fecha", "")):
        errores.append(f"fecha invalida {datos.get('fecha', '')!r} (se espera YYYY-MM-DD)")
    tema = datos.get("tema", "")
    if not tema:
        errores.append("falta 'tema' o esta vacio")
    elif len(tema) > 60:
        errores.append(f"'tema' supera 60 caracteres ({len(tema)})")
    resumen = datos.get("resumen", "")
    if not resumen:
        errores.append("falta 'resumen' o esta vacio")
    elif len(resumen) > 200:
        errores.append(f"'resumen' supera 200 caracteres ({len(resumen)})")
    reemplazado = datos.get("reemplazado_por", "")
    if estado == "reemplazado" and not reemplazado:
        errores.append("estado 'reemplazado' exige 'reemplazado_por'")
    if reemplazado and reemplazado not in existentes:
        errores.append(f"'reemplazado_por' apunta a un .md no rastreado: {reemplazado}")
    return errores


def _cargar_documentos(raiz: Path, archivos: list[str], exclusiones: dict[str, str]):
    """Devuelve (fichas, excluidos, errores).

    fichas: {ruta: datos} de los documentos con ficha valida.
    excluidos: [(ruta, motivo)] de los excluidos que siguen existiendo.
    errores: mensajes por linea (ficha faltante/invalida, exclusion rota, ...).
    """
    existentes = set(archivos)
    fichas: dict[str, dict[str, str]] = {}
    excluidos: list[tuple[str, str]] = []
    errores: list[str] = []

    for ruta in exclusiones:
        if ruta not in existentes:
            errores.append(f"EXCLUSIONES: {ruta} ya no es un .md rastreado (quita la exclusion)")

    for ruta in archivos:
        if ruta in exclusiones:
            excluidos.append((ruta, exclusiones[ruta]))
            continue
        if exclusiones is EXCLUSIONES:
            motivo_patron = _exclusion_patron(ruta)
            if motivo_patron:
                excluidos.append((ruta, motivo_patron))
                continue
        texto = (raiz / ruta).read_text(encoding="utf-8")
        datos, error = _parsear_ficha(texto)
        if error:
            errores.append(f"{ruta}: ficha malformada: {error}")
            continue
        if datos is None:
            errores.append(f"{ruta}: falta la ficha (cabecera --- con tipo, estado, fecha, tema, resumen)")
            continue
        problemas = _validar_ficha(datos, existentes)
        errores.extend(f"{ruta}: {problema}" for problema in problemas)
        if not problemas:
            fichas[ruta] = datos
    return fichas, excluidos, errores


def _celda(texto: str) -> str:
    return texto.replace("|", "\\|").replace("\n", " ").strip()


def render(fichas: dict[str, dict[str, str]], excluidos: list[tuple[str, str]]) -> str:
    """Devuelve el contenido de INDICE.md. Determinista: sin fechas ni rutas absolutas."""
    lineas = [
        "# Indice de documentos del Ecosistema Multiagente",
        "",
        "> ARCHIVO GENERADO — NO EDITAR A MANO.",
        "> Generado por `python -m src.core.gen_indice_docs`; verificar con `--check`.",
        "> Regenerar tras cualquier cambio de documentos: `python -m src.core.gen_indice_docs`.",
        "",
        f"Total: {len(fichas)} documentos con ficha, {len(excluidos)} excluidos de la ficha.",
        "",
    ]
    for estado in ESTADOS:
        docs_estado = {r: d for r, d in fichas.items() if d["estado"] == estado}
        if not docs_estado:
            continue
        lineas.append(f"## {estado.capitalize()}")
        lineas.append("")
        for tipo in TIPOS:
            docs = {r: d for r, d in docs_estado.items() if d["tipo"] == tipo}
            if not docs:
                continue
            lineas.append(f"### {tipo}")
            lineas.append("")
            if estado == "reemplazado":
                lineas.append("| Documento | Tema | Resumen | Reemplazado por |")
                lineas.append("| :--- | :--- | :--- | :--- |")
            else:
                lineas.append("| Documento | Tema | Resumen |")
                lineas.append("| :--- | :--- | :--- |")
            for ruta in sorted(docs):
                d = docs[ruta]
                if estado == "reemplazado":
                    lineas.append(
                        f"| [{ruta}]({ruta}) | {_celda(d['tema'])} | {_celda(d['resumen'])} | "
                        f"{_celda(d.get('reemplazado_por', ''))} |"
                    )
                else:
                    lineas.append(f"| [{ruta}]({ruta}) | {_celda(d['tema'])} | {_celda(d['resumen'])} |")
            lineas.append("")
    lineas.append("## Excluidos de la ficha")
    lineas.append("")
    if excluidos:
        lineas.append("| Documento | Motivo |")
        lineas.append("| :--- | :--- |")
        for ruta, motivo in sorted(excluidos):
            lineas.append(f"| `{ruta}` | {_celda(motivo)} |")
    else:
        lineas.append("_(ninguno)_")
    lineas.append("")
    return "\n".join(lineas)


def listar_md(raiz: Path | None = None) -> list[str]:
    """Rutas relativas (con /) de los `.md` rastreados por git. Incluye el destino generado.

    `git` se resuelve por RUTA (`src.core.git_bin`), no por PATH: en la sesion del 26-dic
    `Get-Command git` fallaba y `--check` salia con rc 1 aunque el binario existia.
    """
    raiz = raiz or _RAIZ
    try:
        comando = git_bin.comando_git("ls-files", "*.md")
    except FileNotFoundError as exc:
        raise GitNoDisponibleError(str(exc)) from exc
    proc = subprocess.run(
        comando,
        cwd=raiz,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    archivos = [linea for linea in _normalizar(proc.stdout).split("\n") if linea]
    if _NOMBRE_DESTINO not in archivos:
        archivos.append(_NOMBRE_DESTINO)
    return archivos


def generar(raiz: Path, archivos: list[str], exclusiones: dict[str, str] | None = None) -> int:
    exclusiones = EXCLUSIONES if exclusiones is None else exclusiones
    fichas, excluidos, errores = _cargar_documentos(raiz, archivos, exclusiones)
    if errores:
        for error in errores:
            print(error)
        print("No se genero INDICE.md: corrige las fichas primero.")
        return 1
    contenido = render(fichas, excluidos)
    (raiz / _NOMBRE_DESTINO).write_text(contenido, encoding="utf-8", newline="\n")
    print(f"Generado {_NOMBRE_DESTINO} ({len(fichas)} documentos con ficha, {len(excluidos)} excluidos).")
    return 0


def verificar(raiz: Path, archivos: list[str], exclusiones: dict[str, str] | None = None) -> int:
    exclusiones = EXCLUSIONES if exclusiones is None else exclusiones
    fichas, excluidos, errores = _cargar_documentos(raiz, archivos, exclusiones)
    if errores:
        for error in errores:
            print(error)
        print(f"{len(errores)} problema(s) en las fichas de documentos.")
        return 1
    contenido = render(fichas, excluidos)
    destino = raiz / _NOMBRE_DESTINO
    actual = _normalizar(destino.read_text(encoding="utf-8")) if destino.exists() else ""
    if actual != _normalizar(contenido):
        print(f"{_NOMBRE_DESTINO} DESACTUALIZADO: corre `python -m src.core.gen_indice_docs`.")
        return 1
    print(f"{_NOMBRE_DESTINO} OK ({len(fichas)} documentos con ficha, {len(excluidos)} excluidos).")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Genera/verifica INDICE.md a partir de las fichas de los .md.")
    parser.add_argument(
        "--check",
        action="store_true",
        help="No escribe; verifica fichas e INDICE.md (exit 1 si algo falla).",
    )
    args = parser.parse_args(argv)
    try:
        archivos = listar_md(_RAIZ)
    except GitNoDisponibleError as exc:
        print(f"No se puede verificar {_NOMBRE_DESTINO}: {exc}")
        return 1
    if args.check:
        return verificar(_RAIZ, archivos)
    return generar(_RAIZ, archivos)


if __name__ == "__main__":
    sys.exit(main())
