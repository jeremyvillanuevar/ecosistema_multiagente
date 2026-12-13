"""S2.4a: lectura/edicion de la tabla de shared/RADAR_TECNOLOGICO.md y su historial. Sin LLM ni red."""

import re
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, Field

COLUMNAS_NUEVAS = ["Fuente", "Fecha"]  # se agregan en la primera aprobacion si faltan
# Valores existentes en la tabla actual + 3 propuestos (marcados): Jeremy los confirma o los edita aqui.
ESTADOS_VALIDOS = {"En Evaluación", "Adoptado", "Validado", "Descartado"}  # 'Descartado': propuesto
IMPACTOS_VALIDOS = {"Muy Alto", "Alto", "Medio", "Bajo"}  # 'Medio' y 'Bajo': propuestos
_PIE = re.compile(r"^\*Última actualización[^\n]*\*\s*$", re.MULTILINE)


class Delta(BaseModel):
    tipo: Literal["nueva_fila", "cambio_estado", "nota"]
    tecnologia: str = Field(min_length=1)
    categoria: str | None = None
    estado: str | None = None
    impacto: str | None = None
    notas: str | None = None
    razon: str = Field(min_length=1)


@dataclass
class Tabla:
    antes: list[str]  # lineas previas a la tabla
    columnas: list[str]
    filas: list[dict[str, str]]
    despues: list[str]  # lineas posteriores (separador y pie)


def _celdas(linea: str) -> list[str]:
    return [c.strip() for c in linea.strip().strip("|").split("|")]


def leer_tabla(texto: str) -> Tabla:
    lineas = texto.splitlines()
    inicio = next((i for i, ln in enumerate(lineas) if ln.startswith("| Tecnolog")), None)
    if inicio is None:
        raise ValueError("No se encontro la tabla (cabecera '| Tecnología | ...')")
    columnas = _celdas(lineas[inicio])
    fin = inicio + 2  # salta cabecera y separador
    filas = []
    while fin < len(lineas) and lineas[fin].startswith("|"):
        celdas = _celdas(lineas[fin])
        celdas += [""] * (len(columnas) - len(celdas))
        filas.append(dict(zip(columnas, celdas, strict=False)))
        fin += 1
    return Tabla(lineas[:inicio], columnas, filas, lineas[fin:])


def _limpio(valor: str | None) -> str:
    return (valor or "").replace("|", "/").replace("\n", " ").strip()


def escribir_tabla(t: Tabla) -> str:
    cab = "| " + " | ".join(t.columnas) + " |"
    sep = "| " + " | ".join(":---" for _ in t.columnas) + " |"
    cuerpo = ["| " + " | ".join(_limpio(f.get(c)) for c in t.columnas) + " |" for f in t.filas]
    return "\n".join([*t.antes, cab, sep, *cuerpo, *t.despues]) + "\n"


def validar_delta(d: Delta, t: Tabla) -> None:
    """Lanza ValueError si el delta no se puede aplicar tal cual (nada se aplica a medias)."""
    existe = any(f["Tecnología"].lower() == d.tecnologia.lower() for f in t.filas)
    if d.tipo == "nueva_fila":
        if existe:
            raise ValueError(f"'{d.tecnologia}' ya existe: usa cambio_estado o nota")
        if not (d.categoria and d.notas):
            raise ValueError("nueva_fila exige categoria y notas")
    elif not existe:
        raise ValueError(f"'{d.tecnologia}' no existe en la tabla")
    if d.tipo in ("nueva_fila", "cambio_estado") and d.estado not in ESTADOS_VALIDOS:
        raise ValueError(f"estado invalido: {d.estado!r}")
    if d.impacto is not None and d.impacto not in IMPACTOS_VALIDOS:
        raise ValueError(f"impacto invalido: {d.impacto!r}")
    if d.tipo == "nueva_fila" and d.impacto is None:
        raise ValueError("nueva_fila exige impacto")
    if d.tipo == "nota" and not d.notas:
        raise ValueError("nota exige notas")


def aplicar_delta(texto: str, d: Delta, *, reporte: str, fecha: str) -> tuple[str, str | None]:
    """Devuelve (tabla nueva, linea de historial o None). La fila reemplazada va al historial."""
    t = leer_tabla(texto)
    validar_delta(d, t)
    for col in COLUMNAS_NUEVAS:
        if col not in t.columnas:
            t.columnas.append(col)
            for f in t.filas:
                f[col] = "—" if col == "Fuente" else ""
    anterior = None
    if d.tipo == "nueva_fila":
        fila = {"Tecnología": d.tecnologia, "Categoría": d.categoria, "Estado": d.estado,
                "Impacto": d.impacto, "Notas": d.notas}
        t.filas.append({**fila, "Fuente": reporte, "Fecha": fecha})
    else:
        fila = next(f for f in t.filas if f["Tecnología"].lower() == d.tecnologia.lower())
        anterior = "| " + " | ".join(_limpio(fila.get(c)) for c in t.columnas) + " |"
        if d.tipo == "cambio_estado":
            fila["Estado"] = d.estado
            if d.impacto:
                fila["Impacto"] = d.impacto
            if d.notas:
                fila["Notas"] = d.notas
        else:  # nota: se agrega al final de Notas, no se pisa
            fila["Notas"] = f"{fila['Notas']} {d.notas}".strip()
        fila["Fuente"], fila["Fecha"] = reporte, fecha
    salida = escribir_tabla(t)
    dd, mm, aaaa = fecha[8:10], fecha[5:7], fecha[0:4]
    pie = f"*Última actualización: {dd}/{mm}/{aaaa} (etapa 4, aprobada por Jeremy)*"
    salida = _PIE.sub(pie, salida) if _PIE.search(salida) else salida.rstrip("\n") + "\n\n" + pie + "\n"
    historial = None
    if anterior:
        historial = f"| {fecha} | {reporte} | {d.tipo} | {_limpio(d.razon)} | {anterior} |"
    return salida, historial
