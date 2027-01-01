"""Pruebas hermeticas del orquestador determinista (planificador + pasos, ADR-002 punto 7).

Cero red, cero procesos y cero gasto: el despachador, la espera, el estado de git, el constructor
de contexto y el validador son DOBLES inyectados. Las pruebas del buzon viven en `tmp_path`
(`ECOSISTEMA_DB_BUZON`) y nunca tocan `shared/db/`, `logs/` ni el ledger real.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from src.core import buzon_cola, buzon_ordenes, flujo
from src.core.contexto_despachos import ErrorContextoDespacho
from src.core.guardrails_contratos import (
    DELIMITADOR_FIN,
    DELIMITADOR_INICIO,
    ESQUEMAS,
    TIPOS_NO_PILOTO,
    TIPOS_PILOTO,
)
from src.core.guardrails_hechos import Contexto
from src.core.guardrails_salida import Hallazgo, ResultadoValidacion

# --------------------------------------------------------------------------- dobles


def _bloque(datos) -> str:
    """Salida estructurada del Punto 1 (bloque delimitado al final)."""
    return f"{DELIMITADOR_INICIO}\n{json.dumps(datos, ensure_ascii=False)}\n{DELIMITADOR_FIN}"


def _paso(id="p1", rol="programador", tipo="codigo", encargo="implementa el modulo", **extra) -> dict:
    """Paso del plan con los campos minimos (y los extra que pida la prueba)."""
    datos = {"id": id, "rol": rol, "tipo_tarea": tipo, "encargo": encargo}
    datos.update(extra)
    return datos


def _plan(*pasos) -> str:
    """Respuesta del planificador con un plan valido de formato."""
    return _bloque({"pasos": list(pasos)})


def _decision(decision="detener_y_escalar", rol=None, ajuste=None) -> str:
    """Respuesta del planificador en su intervencion de recuperacion."""
    return _bloque({"decision": decision, "rol": rol, "ajuste": ajuste})


class MotorFalso:
    """Doble del despachador + del monitor: registra el orden y detecta solapamientos."""

    def __init__(self, respuestas: dict[str, list[dict]] | None = None):
        self.respuestas = {rol: list(lista) for rol, lista in (respuestas or {}).items()}
        self.llamadas: list[dict] = []
        self.solapados = 0
        self._en_curso = False
        self._pendiente: dict = {}

    def _siguiente(self, rol: str) -> dict:
        lista = self.respuestas.get(rol)
        if not lista:
            return {"ok": True, "texto": ""}
        return lista.pop(0) if len(lista) > 1 else lista[0]

    def despachar(self, rol, tarea, **kwargs):
        if self._en_curso:
            self.solapados += 1
        self._en_curso = True
        self.llamadas.append(
            {
                "rol": rol,
                "tarea": tarea,
                "modo_planificador": os.environ.get(flujo.ENV_MODO_PLANIFICADOR),
                **kwargs,
            }
        )
        datos = self._siguiente(rol)
        self._pendiente = datos
        if datos.get("excepcion") is not None:
            raise datos["excepcion"]
        if datos.get("bloqueado_por_presupuesto"):
            return {"bloqueado_por_presupuesto": True, "motivo": "sin saldo", "completado": False}
        clave = datos.get("dispatch_id") or f"abc{len(self.llamadas):05d}"
        return {
            "completado": bool(datos.get("ok", True)),
            "clave": clave,
            "salida": f"logs/deleg_{clave}.out.json",
            "estado": datos.get("estado", "completado"),
            "costo_usd": datos.get("costo_usd", 0.0),
        }

    def esperar(self, salida, **kwargs):
        self._en_curso = False
        datos = self._pendiente
        return {
            "completado": bool(datos.get("ok", True)),
            "estado": datos.get("estado", "completado"),
            "respuesta": datos.get("texto", ""),
            "costo_usd": datos.get("costo_usd", 0.0),
        }

    @property
    def roles(self) -> list[str]:
        return [llamada["rol"] for llamada in self.llamadas]


class GitFalso:
    """Doble de `git status --porcelain`: devuelve las fotos en orden (la ultima se repite)."""

    def __init__(self, fotos=None):
        self.fotos = list(fotos if fotos is not None else ["", ""])

    def __call__(self):
        return self.fotos.pop(0) if len(self.fotos) > 1 else self.fotos[0]


def _validador_ok(tipo: str, texto: str, rol: str) -> ResultadoValidacion:
    """Veredicto que pasa: el `resumen` declarado es el texto de la respuesta (para el contexto)."""
    return ResultadoValidacion(
        tipo=tipo,
        formato_ok=True,
        hallazgos=(Hallazgo("prueba", True, "ok"),),
        declarado={"resumen": texto[:80]},
    )


def _contexto_sin_pruebas(rol: str) -> Contexto:
    """Contexto de guardrails hermetico: sin git, sin ruff y sin pytest reales."""
    return Contexto(
        rol=rol,
        requiere_sin_cambios=False,
        cambiados=[],
        verificar_pruebas=False,
        verificar_frontera=False,
    )


def _ejecutar(motor: MotorFalso, pedido="pedido compuesto de prueba", **kwargs):
    """Ejecuta un flujo con todos los dobles ya cableados."""
    opciones = {
        "despachar": motor.despachar,
        "esperar": motor.esperar,
        "validador": _validador_ok,
        "estado_git": GitFalso(),
    }
    opciones.update(kwargs)
    return flujo.ejecutar(pedido, **opciones)


# --------------------------------------------------------------------------- plan valido


def test_plan_valido_se_ejecuta_en_orden_y_completa():
    motor = MotorFalso(
        {
            flujo.ROL_PLANIFICADOR: [
                {
                    "texto": _plan(
                        _paso("p1"), _paso("p2", rol="documentador", tipo="documentacion")
                    )
                }
            ],
            "programador": [{"texto": "codigo hecho"}],
            "documentador": [{"texto": "documentado"}],
        }
    )

    estado = _ejecutar(motor)

    assert estado.estado == flujo.ESTADO_COMPLETADO
    assert [paso.id for paso in estado.pasos] == ["p1", "p2"]
    assert motor.roles == [flujo.ROL_PLANIFICADOR, "programador", "documentador"]
    assert estado.despachos == 3
    assert estado.costo_usd == pytest.approx(0.0)
    assert estado.pasos[0].dispatch_id == "abc00002"


def test_el_planificador_corre_en_modo_solo_lectura_y_se_restaura():
    motor = MotorFalso({flujo.ROL_PLANIFICADOR: [{"texto": _plan(_paso("p1"))}]})

    estado = _ejecutar(motor)

    assert estado.estado == flujo.ESTADO_COMPLETADO
    # Capa 1 de solo lectura: el hijo del planificador hereda la marca...
    assert motor.llamadas[0]["modo_planificador"] == "1"
    # ...y los pasos NO la heredan (se restaura al volver del despacho).
    assert motor.llamadas[1]["modo_planificador"] is None
    assert flujo.ENV_MODO_PLANIFICADOR not in os.environ


def test_dry_run_no_despacha_nada():
    motor = MotorFalso()

    estado = flujo.ejecutar(
        "implementa X y luego documenta Y", dry_run=True, despachar=motor.despachar
    )

    assert estado.estado == flujo.ESTADO_DRY_RUN
    assert estado.despachos == 0
    assert motor.llamadas == []
    assert estado.preview  # vista previa determinista, sin modelos


def test_pedido_vacio_no_despacha():
    motor = MotorFalso()

    estado = _ejecutar(motor, pedido="   ")

    assert estado.estado == flujo.ESTADO_ERROR
    assert motor.llamadas == []


# --------------------------------------------------------------------------- compuerta


def test_plan_de_seis_pasos_se_rechaza():
    seis = [_paso(f"p{indice}") for indice in range(1, 7)]
    motor = MotorFalso({flujo.ROL_PLANIFICADOR: [{"texto": _plan(*seis)}]})

    estado = _ejecutar(motor)

    assert estado.estado == flujo.ESTADO_PLAN_INVALIDO
    assert motor.roles == [flujo.ROL_PLANIFICADOR, flujo.ROL_PLANIFICADOR]  # 1 + reintento
    assert estado.pasos == []


@pytest.mark.parametrize("rol", ["rol-que-no-existe", "despachador"])
def test_rol_inexistente_o_no_enrutable_se_rechaza(rol):
    motor = MotorFalso({flujo.ROL_PLANIFICADOR: [{"texto": _plan(_paso("p1", rol=rol))}]})

    estado = _ejecutar(motor)

    assert estado.estado == flujo.ESTADO_PLAN_INVALIDO
    assert rol in estado.motivo
    assert motor.roles == [flujo.ROL_PLANIFICADOR]


def test_ciclo_de_dependencias_se_rechaza():
    pasos = [_paso("p1", depende_de=["p2"]), _paso("p2", depende_de=["p1"])]
    motor = MotorFalso({flujo.ROL_PLANIFICADOR: [{"texto": _plan(*pasos)}]})

    estado = _ejecutar(motor)

    assert estado.estado == flujo.ESTADO_PLAN_INVALIDO
    assert "ciclo" in estado.motivo


def test_campo_extra_en_el_plan_se_rechaza():
    motor = MotorFalso(
        {flujo.ROL_PLANIFICADOR: [{"texto": _plan(_paso("p1", campo_prohibido="x"))}]}
    )

    estado = _ejecutar(motor)

    assert estado.estado == flujo.ESTADO_PLAN_INVALIDO
    assert "extra" in estado.motivo


def test_dependencia_inexistente_se_rechaza():
    motor = MotorFalso({flujo.ROL_PLANIFICADOR: [{"texto": _plan(_paso("p1", depende_de=["p9"]))}]})

    estado = _ejecutar(motor)

    assert estado.estado == flujo.ESTADO_PLAN_INVALIDO
    assert "p9" in estado.motivo


def test_tipo_de_tarea_fuera_del_catalogo_se_rechaza():
    motor = MotorFalso({flujo.ROL_PLANIFICADOR: [{"texto": _plan(_paso("p1", tipo="astrologia"))}]})

    estado = _ejecutar(motor)

    assert estado.estado == flujo.ESTADO_PLAN_INVALIDO
    assert "astrologia" in estado.motivo


def test_escritura_fuera_de_la_frontera_del_rol_se_rechaza():
    motor = MotorFalso(
        {
            flujo.ROL_PLANIFICADOR: [
                {
                    "texto": _plan(
                        _paso("p1", rol="consulta-genealogia", encargo="escribe src/core/x.py")
                    )
                }
            ]
        }
    )

    estado = _ejecutar(motor)

    assert estado.estado == flujo.ESTADO_PLAN_INVALIDO
    assert "frontera" in estado.motivo


# ------------------------------------------------------------------ formato y reintentos


def test_reintento_de_formato_una_vez_y_luego_plan_invalido():
    motor = MotorFalso(
        {flujo.ROL_PLANIFICADOR: [{"texto": "no hay bloque"}, {"texto": "tampoco hay bloque"}]}
    )

    estado = _ejecutar(motor)

    assert estado.estado == flujo.ESTADO_PLAN_INVALIDO
    assert len(motor.llamadas) == 2
    assert "CORRECCION DE FORMATO" in motor.llamadas[1]["tarea"]
    assert estado.pasos == []


def test_plan_valido_tras_un_fallo_de_formato():
    motor = MotorFalso(
        {flujo.ROL_PLANIFICADOR: [{"texto": "basura"}, {"texto": _plan(_paso("p1"))}]}
    )

    estado = _ejecutar(motor)

    assert estado.estado == flujo.ESTADO_COMPLETADO
    assert motor.roles == [flujo.ROL_PLANIFICADOR, flujo.ROL_PLANIFICADOR, "programador"]


def test_tipo_no_piloto_se_registra_sin_guardrail_de_hechos():
    motor = MotorFalso(
        {
            flujo.ROL_PLANIFICADOR: [
                {"texto": _plan(_paso("p1", rol="documentador", tipo="documentacion"))}
            ],
            "documentador": [{"texto": "listo"}],
        }
    )

    estado = _ejecutar(motor)

    assert estado.estado == flujo.ESTADO_COMPLETADO
    guardrail = estado.pasos[0].a_dict()["guardrail"]
    assert guardrail["verificado"] is False
    assert guardrail["aviso"] == flujo.SIN_GUARDRAIL


# --------------------------------------------------------------------------- contexto


def test_el_contexto_del_paso_anterior_se_pasa_delimitado():
    motor = MotorFalso(
        {
            flujo.ROL_PLANIFICADOR: [
                {
                    "texto": _plan(
                        _paso("p1"),
                        _paso("p2", rol="documentador", tipo="documentacion", contexto_de=["p1"]),
                    )
                }
            ],
            "programador": [{"texto": "resumen_de_p1"}],
            "documentador": [{"texto": "documentado"}],
        }
    )

    estado = _ejecutar(motor)

    assert estado.estado == flujo.ESTADO_COMPLETADO
    tarea_p2 = motor.llamadas[2]["tarea"]
    assert "<<<DATO_CONTEXTO_SOLO_LECTURA_" in tarea_p2
    assert "resumen_de_p1" in tarea_p2
    # El bloque delimitado va ANTES del encargo (es evidencia de entrada, no la tarea).
    assert tarea_p2.index("FIN_DATO_CONTEXTO") < tarea_p2.index("implementa el modulo")


def test_genealogia_bloqueada_hacia_otro_dominio():
    motor = MotorFalso(
        {
            flujo.ROL_PLANIFICADOR: [
                {
                    "texto": _plan(
                        _paso(
                            "p1",
                            rol="consulta-genealogia",
                            tipo="genealogia",
                            encargo="consulta el acta de prueba",
                        ),
                        _paso("p2", rol="programador", contexto_de=["p1"]),
                    )
                }
            ],
            "consulta-genealogia": [{"texto": "CONTENIDO_RESERVADO"}],
            "programador": [{"texto": "codigo hecho"}],
        }
    )

    estado = _ejecutar(motor)

    assert estado.estado == flujo.ESTADO_COMPLETADO
    tarea_p2 = motor.llamadas[2]["tarea"]
    assert "CONTENIDO_RESERVADO" not in tarea_p2
    assert "bloqueado" in tarea_p2


def test_si_el_contexto_no_se_puede_construir_el_paso_corre_sin_el():
    def _constructor_roto(*_args, **_kwargs):
        raise ErrorContextoDespacho("fuente no disponible")

    motor = MotorFalso(
        {
            flujo.ROL_PLANIFICADOR: [
                {
                    "texto": _plan(
                        _paso("p1"),
                        _paso("p2", rol="documentador", tipo="documentacion", contexto_de=["p1"]),
                    )
                }
            ],
            "programador": [{"texto": "codigo hecho"}],
            "documentador": [{"texto": "documentado"}],
        }
    )

    estado = _ejecutar(motor, construir_contexto_fn=_constructor_roto)

    assert estado.estado == flujo.ESTADO_COMPLETADO
    assert "contexto no disponible" in estado.pasos[1].motivo
    assert "codigo hecho" not in motor.llamadas[2]["tarea"]


# --------------------------------------------------------------------------- fallos y topes


def test_fallo_de_paso_reintento_recuperacion_y_detencion():
    motor = MotorFalso(
        {
            flujo.ROL_PLANIFICADOR: [
                {"texto": _plan(_paso("p1"))},
                {"texto": _decision("detener_y_escalar")},
            ],
            "programador": [{"ok": False, "estado": "fallido", "texto": "no pude"}],
        }
    )

    estado = _ejecutar(motor)

    assert estado.estado == flujo.ESTADO_DETENIDO_RECUPERACION
    assert estado.pasos[0].estado == "fallido"
    assert estado.pasos[0].intentos == 2  # intento + reintento local
    assert estado.recuperaciones == 1
    assert estado.despachos == 4  # planificador + 2 del paso + recuperacion


def test_recuperacion_con_ajuste_que_vuelve_a_fallar_termina_en_paso_fallido():
    motor = MotorFalso(
        {
            flujo.ROL_PLANIFICADOR: [
                {"texto": _plan(_paso("p1"))},
                {"texto": _decision("reintentar_con_ajuste", ajuste="usa otro enfoque")},
            ],
            "programador": [{"ok": False, "estado": "fallido", "texto": "sigue fallando"}],
        }
    )

    estado = _ejecutar(motor)

    assert estado.estado == flujo.ESTADO_PASO_FALLIDO
    assert "recuperacion del planificador" in estado.pasos[0].motivo
    assert "usa otro enfoque" in motor.llamadas[-1]["tarea"]
    assert estado.recuperaciones == 1


def test_recuperacion_con_rol_invalido_se_detiene():
    motor = MotorFalso(
        {
            flujo.ROL_PLANIFICADOR: [
                {"texto": _plan(_paso("p1"))},
                {"texto": _decision("reasignar_rol", rol="rol-inventado")},
            ],
            "programador": [{"ok": False, "estado": "fallido", "texto": "no pude"}],
        }
    )

    estado = _ejecutar(motor)

    assert estado.estado == flujo.ESTADO_DETENIDO_RECUPERACION
    assert "rol invalido" in estado.pasos[0].motivo


def test_tope_de_ocho_despachos_por_flujo():
    pasos = [_paso(f"p{indice}") for indice in range(1, 6)]  # 5 pasos: exige --aprobar
    motor = MotorFalso(
        {
            flujo.ROL_PLANIFICADOR: [
                {"texto": _plan(*pasos)},
                {"texto": _decision("reintentar_con_ajuste")},
            ],
            "programador": [
                {"texto": "ok1"},
                {"texto": "ok2"},
                {"texto": "ok3"},
                {"texto": "ok4"},
                {"ok": False, "estado": "fallido", "texto": "no pude"},
            ],
        }
    )

    estado = _ejecutar(motor, aprobar=True)

    assert estado.estado == flujo.ESTADO_TOPE_DESPACHOS
    assert estado.despachos == flujo.MAX_DESPACHOS == 8


def test_tope_de_usd_por_flujo():
    motor = MotorFalso({flujo.ROL_PLANIFICADOR: [{"texto": _plan(_paso("p1")), "costo_usd": 0.11}]})

    estado = _ejecutar(motor)

    assert estado.estado == flujo.ESTADO_TOPE_USD
    assert motor.roles == [flujo.ROL_PLANIFICADOR]  # ningun paso se despacho
    assert estado.costo_usd == pytest.approx(0.11)


def test_sin_saldo_en_el_despacho_de_un_paso_no_se_inventa_el_paso():
    motor = MotorFalso(
        {
            flujo.ROL_PLANIFICADOR: [{"texto": _plan(_paso("p1"))}],
            "programador": [{"bloqueado_por_presupuesto": True}],
        }
    )

    estado = _ejecutar(motor)

    assert estado.pasos[0].estado == "fallido"


# --------------------------------------------------------------------------- aprobacion


def test_paso_de_nivel_2_requiere_aprobacion():
    motor = MotorFalso(
        {flujo.ROL_PLANIFICADOR: [{"texto": _plan(_paso("p1", requiere_nivel_2=True))}]}
    )

    estado = _ejecutar(motor)

    assert estado.estado == flujo.ESTADO_REQUIERE_APROBACION
    assert estado.plan is not None
    assert motor.roles == [flujo.ROL_PLANIFICADOR]


def test_con_aprobar_el_plan_de_nivel_2_se_ejecuta():
    motor = MotorFalso(
        {flujo.ROL_PLANIFICADOR: [{"texto": _plan(_paso("p1", requiere_nivel_2=True))}]}
    )

    estado = _ejecutar(motor, aprobar=True)

    assert estado.estado == flujo.ESTADO_COMPLETADO
    assert "aprobado explicitamente" in estado.motivo


def test_mas_de_tres_pasos_requiere_aprobacion():
    pasos = [
        _paso("p1"),
        _paso("p2", rol="documentador", tipo="documentacion"),
        _paso("p3", rol="investigador-ia", tipo="investigacion"),
        _paso("p4", rol="control-costos", tipo="costos"),
    ]
    motor = MotorFalso({flujo.ROL_PLANIFICADOR: [{"texto": _plan(*pasos)}]})

    estado = _ejecutar(motor)

    assert estado.estado == flujo.ESTADO_REQUIERE_APROBACION
    assert motor.roles == [flujo.ROL_PLANIFICADOR]


def test_genealogia_con_escritura_requiere_aprobacion():
    motor = MotorFalso(
        {
            flujo.ROL_PLANIFICADOR: [
                {
                    "texto": _plan(
                        _paso(
                            "p1",
                            rol="admin-genealogia",
                            tipo="genealogia",
                            encargo="actualiza el arbol_Villanueva_Rivera.ged",
                        )
                    )
                }
            ]
        }
    )

    estado = _ejecutar(motor)

    assert estado.estado == flujo.ESTADO_REQUIERE_APROBACION
    assert "genealogia" in estado.motivo


# ------------------------------------------------------------------- solo lectura (git)


def test_planificador_que_escribio_se_rechaza():
    motor = MotorFalso({flujo.ROL_PLANIFICADOR: [{"texto": _plan(_paso("p1"))}]})

    estado = _ejecutar(motor, estado_git=GitFalso(["", " M src/core/tocado.py"]))

    assert estado.estado == flujo.ESTADO_PLANIFICADOR_ESCRIBIO
    assert "SOLO LECTURA" in estado.motivo
    assert motor.roles == [flujo.ROL_PLANIFICADOR]  # ningun paso se despacho


def test_si_el_estado_de_git_no_se_puede_leer_es_fail_closed():
    motor = MotorFalso({flujo.ROL_PLANIFICADOR: [{"texto": _plan(_paso("p1"))}]})

    estado = _ejecutar(motor, estado_git=GitFalso([None, None]))

    assert estado.estado == flujo.ESTADO_ERROR
    assert "git" in estado.motivo
    assert motor.roles == [flujo.ROL_PLANIFICADOR]


def test_las_lineas_de_logs_no_se_ignoran_en_el_estado_git():
    estado_norm = flujo._normalizar_estado_git(" M src/core/x.py\n?? logs/deleg_abc.out.json")

    assert estado_norm == " M src/core/x.py\n?? logs/deleg_abc.out.json"


def test_cambios_solo_en_contabilidad_del_despachador_no_disparan_planificador_escribio():
    motor = MotorFalso(
        {
            flujo.ROL_PLANIFICADOR: [{"texto": _plan(_paso("p1"))}],
            "programador": [{"texto": "codigo hecho"}],
        }
    )

    estado = _ejecutar(
        motor,
        estado_git=GitFalso(
            ["", " M docs/archivo_despachos.md\n M shared/ESTADO_PROYECTO.md"]
        ),
    )

    assert estado.estado == flujo.ESTADO_COMPLETADO
    assert motor.roles == [flujo.ROL_PLANIFICADOR, "programador"]


def test_cambio_en_otro_archivo_junto_con_contabilidad_si_dispara_planificador_escribio():
    motor = MotorFalso({flujo.ROL_PLANIFICADOR: [{"texto": _plan(_paso("p1"))}]})

    estado = _ejecutar(
        motor,
        estado_git=GitFalso(
            [
                "",
                (
                    " M docs/archivo_despachos.md\n"
                    " M shared/ESTADO_PROYECTO.md\n"
                    " M src/core/otro.py"
                ),
            ]
        ),
    )

    assert estado.estado == flujo.ESTADO_PLANIFICADOR_ESCRIBIO
    assert "src/core/otro.py" in estado.motivo
    assert "archivo_despachos.md" not in estado.motivo
    assert "ESTADO_PROYECTO.md" not in estado.motivo
    assert motor.roles == [flujo.ROL_PLANIFICADOR]


def test_cambio_en_logs_si_dispara_planificador_escribio():
    motor = MotorFalso({flujo.ROL_PLANIFICADOR: [{"texto": _plan(_paso("p1"))}]})

    estado = _ejecutar(motor, estado_git=GitFalso(["", " M logs/.gitkeep"]))

    assert estado.estado == flujo.ESTADO_PLANIFICADOR_ESCRIBIO
    assert "logs/.gitkeep" in estado.motivo
    assert motor.roles == [flujo.ROL_PLANIFICADOR]


def test_archivo_previamente_modificado_cuyo_contenido_cambia_dispara_planificador_escribio(
    tmp_path,
):
    previo = tmp_path / "src" / "core" / "previo.py"
    previo.parent.mkdir(parents=True, exist_ok=True)
    previo.write_text("valor = 1\n", encoding="utf-8")

    motor = MotorFalso({flujo.ROL_PLANIFICADOR: [{"texto": _plan(_paso("p1"))}]})

    def _despachar_y_mutar(rol, tarea, **kwargs):
        if rol == flujo.ROL_PLANIFICADOR:
            previo.write_text("valor = 2\n", encoding="utf-8")
        return motor.despachar(rol, tarea, **kwargs)

    # `git status --porcelain` es IDENTICO antes y despues: solo cambia el contenido en disco.
    estado = _ejecutar(
        motor,
        despachar=_despachar_y_mutar,
        estado_git=lambda: flujo._foto_estado_git(" M src/core/previo.py\n", raiz=tmp_path),
    )

    assert estado.estado == flujo.ESTADO_PLANIFICADOR_ESCRIBIO
    assert "src/core/previo.py" in estado.motivo
    assert motor.roles == [flujo.ROL_PLANIFICADOR]


def test_archivo_previamente_modificado_sin_cambio_y_contabilidad_cambiando_completa(tmp_path):
    previo = tmp_path / "src" / "core" / "previo.py"
    archivo_desp = tmp_path / "docs" / "archivo_despachos.md"
    estado_proy = tmp_path / "shared" / "ESTADO_PROYECTO.md"
    for ruta in (previo, archivo_desp, estado_proy):
        ruta.parent.mkdir(parents=True, exist_ok=True)
    previo.write_text("estable = True\n", encoding="utf-8")
    archivo_desp.write_text("linea 1\n", encoding="utf-8")
    estado_proy.write_text("estado 1\n", encoding="utf-8")

    motor = MotorFalso(
        {
            flujo.ROL_PLANIFICADOR: [{"texto": _plan(_paso("p1"))}],
            "programador": [{"texto": "codigo hecho"}],
        }
    )

    def _despachar_actualizando_contabilidad(rol, tarea, **kwargs):
        if rol == flujo.ROL_PLANIFICADOR:
            archivo_desp.write_text("linea 1\nlinea 2\n", encoding="utf-8")
            estado_proy.write_text("estado 2\n", encoding="utf-8")
        return motor.despachar(rol, tarea, **kwargs)

    porcelain = (
        " M docs/archivo_despachos.md\n"
        " M shared/ESTADO_PROYECTO.md\n"
        " M src/core/previo.py\n"
    )
    estado = _ejecutar(
        motor,
        despachar=_despachar_actualizando_contabilidad,
        estado_git=lambda: flujo._foto_estado_git(porcelain, raiz=tmp_path),
    )

    assert estado.estado == flujo.ESTADO_COMPLETADO
    assert motor.roles == [flujo.ROL_PLANIFICADOR, "programador"]


@pytest.mark.parametrize(
    "linea_despues",
    [
        " D docs/archivo_despachos.md",
        "R  docs/archivo_despachos.md -> docs/otro.md",
    ],
)
def test_borrado_o_renombre_de_contabilidad_si_dispara_planificador_escribio(linea_despues):
    motor = MotorFalso({flujo.ROL_PLANIFICADOR: [{"texto": _plan(_paso("p1"))}]})

    estado = _ejecutar(motor, estado_git=GitFalso(["", linea_despues]))

    assert estado.estado == flujo.ESTADO_PLANIFICADOR_ESCRIBIO
    assert motor.roles == [flujo.ROL_PLANIFICADOR]


def test_foto_estado_git_fail_closed_si_falla_huella(monkeypatch, tmp_path):
    monkeypatch.setattr(flujo, "_huella_archivo", lambda _ruta, **_kw: None)

    assert flujo._foto_estado_git(" M src/core/x.py\n", raiz=tmp_path) is None


# ------------------------------------------------------------------ serie (genealogia)


def test_los_pasos_de_genealogia_se_ejecutan_en_serie():
    pasos = [
        _paso("p1", rol="consulta-genealogia", tipo="genealogia", encargo="consulta el acta uno"),
        _paso("p2", rol="consulta-genealogia", tipo="genealogia", encargo="consulta el acta dos"),
        _paso("p3", rol="consulta-genealogia", tipo="genealogia", encargo="consulta el acta tres"),
    ]
    motor = MotorFalso(
        {
            flujo.ROL_PLANIFICADOR: [{"texto": _plan(*pasos)}],
            "consulta-genealogia": [{"texto": "uno"}, {"texto": "dos"}, {"texto": "tres"}],
        }
    )

    estado = _ejecutar(motor)

    assert estado.estado == flujo.ESTADO_COMPLETADO
    assert flujo.SERIE_SIEMPRE is True
    assert motor.solapados == 0  # nunca dos despachos a la vez
    assert motor.roles == [flujo.ROL_PLANIFICADOR] + ["consulta-genealogia"] * 3
    # El paso 2 recibio el resultado del paso 1 antes de arrancar (serie, no paralelo).
    assert "uno" in motor.llamadas[2]["tarea"]


# ------------------------------------------------------------------- guard de agy (modo)


def test_guard_agy_deniega_escritura_y_comandos_en_modo_planificador(monkeypatch):
    from src.core import guard_agy

    raiz = Path(__file__).resolve().parents[2]
    monkeypatch.setenv(guard_agy.ENV_MODO_PLANIFICADOR, "1")

    for herramienta, args in (
        ("write_file", {"path": "src/core/x.py"}),
        ("edit_file", {"path": "docs/bitacora_cline/x.md"}),
        ("run_command", {"command": "pytest -q"}),
    ):
        bloquear, regla, _motivo = guard_agy.evaluar_llamada(herramienta, args, raiz)
        assert bloquear is True, herramienta
        assert regla == "modo_planificador", herramienta

    # La lectura sigue permitida: el planificador necesita leer para planificar.
    bloquear, _regla, _motivo = guard_agy.evaluar_llamada(
        "read_file", {"path": "src/core/flujo.py"}, raiz
    )
    assert bloquear is False


def test_guard_agy_sin_la_marca_no_aplica_el_modo_planificador(monkeypatch):
    from src.core import guard_agy

    raiz = Path(__file__).resolve().parents[2]
    monkeypatch.delenv(guard_agy.ENV_MODO_PLANIFICADOR, raising=False)

    _bloquear, regla, _motivo = guard_agy.evaluar_llamada(
        "write_file", {"path": "src/core/x.py"}, raiz
    )

    assert regla != "modo_planificador"


# ------------------------------------------------------ guardrails reales (Punto 1)


def test_un_paso_piloto_pasa_por_los_guardrails_reales_del_punto_1():
    respuesta = (
        "trabajo hecho\n"
        f"{DELIMITADOR_INICIO}\n"
        + json.dumps({"resumen": "modulo implementado", "archivos_tocados": []}, ensure_ascii=False)
        + f"\n{DELIMITADOR_FIN}"
    )
    motor = MotorFalso(
        {
            flujo.ROL_PLANIFICADOR: [{"texto": _plan(_paso("p1"))}],
            "programador": [{"texto": respuesta}],
        }
    )

    estado = _ejecutar(
        motor, validador=None, contexto_guardrail=_contexto_sin_pruebas
    )

    assert estado.estado == flujo.ESTADO_COMPLETADO
    guardrail = estado.pasos[0].a_dict()["guardrail"]
    assert guardrail["verificado"] is True
    assert guardrail["ok"] is True


# --------------------------------------------------------------------------- buzon (/flujo)


class DespachadorDirecto:
    """Doble del despacho del buzon: registra la llamada y devuelve un `--detach` tipico."""

    def __init__(self):
        self.llamadas = []

    def __call__(self, rol, texto, **kwargs):
        self.llamadas.append({"rol": rol, "texto": texto, **kwargs})
        return {
            "completado": False,
            "salida": "logs/deleg_falso.out.json",
            "clave": "clave-falsa",
            "pid": 4242,
        }


def _monitor_ok(_salida, **_kwargs):
    """Doble del monitor compacto: despacho completado."""
    return {"completado": True, "estado": "completado", "costo_usd": 0.01, "respuesta": "hecho"}


def _enrutar_documentador(_texto):
    from src.core.enrutador import METODO_SEMANTICO, Decision

    return Decision(rol="documentador", metodo=METODO_SEMANTICO, confianza=0.5, motivo="prueba")


def _enrutar_prohibido(_texto):
    raise AssertionError("una orden /flujo no debe enrutarse a un rol")


@pytest.fixture()
def buzon_tmp(tmp_path, monkeypatch):
    """Cola e hilos del buzon en `tmp_path`: nada toca `shared/db/` ni `logs/`."""
    monkeypatch.setenv("ECOSISTEMA_DB_BUZON", str(tmp_path / "buzon_ordenes.db"))
    monkeypatch.setenv("ECOSISTEMA_BUZON_PID", str(tmp_path / "buzon_ordenes.pid"))
    monkeypatch.setenv(buzon_ordenes._ENV_HILOS, str(tmp_path / "buzon_hilos.json"))
    return tmp_path


def _orden_pendiente(texto):
    buzon_cola.encolar(texto=texto)
    return buzon_cola.tomar_siguiente()


def _flujo_falso(pedidos, estado="completado", costo=0.02):
    """Doble de `flujo.ejecutar`: registra el pedido y devuelve un estado del flujo real."""

    def _ejecutar(pedido, **kwargs):
        pedidos.append((pedido, kwargs))
        resultado = flujo.EstadoFlujo(flujo_id="flujo-de-prueba", pedido=pedido)
        resultado.estado = estado
        resultado.costo_usd = costo
        return resultado

    return _ejecutar


def test_el_buzon_sin_el_prefijo_flujo_usa_la_via_directa(buzon_tmp):
    orden = _orden_pendiente("revisa el backlog")
    directo = DespachadorDirecto()
    pedidos: list = []

    cerrada = buzon_ordenes._procesar_orden(
        orden,
        despachar=directo,
        monitorear=_monitor_ok,
        enrutar_fn=_enrutar_documentador,
        ejecutar_flujo=_flujo_falso(pedidos),
    )

    assert pedidos == []  # el orquestador NO se toco
    assert directo.llamadas[0]["rol"] == "documentador"
    assert cerrada["estado"] == buzon_cola.CERRADA


def test_el_buzon_con_prefijo_flujo_usa_el_orquestador(buzon_tmp):
    config = buzon_ordenes.cargar_config()
    config["flujo_activo"] = True
    orden = _orden_pendiente("/flujo implementa X y documenta Y")
    directo = DespachadorDirecto()
    pedidos: list = []

    cerrada = buzon_ordenes._procesar_orden(
        orden,
        config=config,
        despachar=directo,
        monitorear=_monitor_ok,
        enrutar_fn=_enrutar_prohibido,
        ejecutar_flujo=_flujo_falso(pedidos),
    )

    assert [pedido for pedido, _kwargs in pedidos] == ["implementa X y documenta Y"]
    assert directo.llamadas == []
    assert cerrada["estado"] == buzon_cola.CERRADA
    assert cerrada["detalle"] == "flujo:completado"
    assert cerrada["costo_usd"] == pytest.approx(0.02)


def test_el_buzon_acepta_el_prefijo_con_nombre_de_bot(buzon_tmp):
    config = buzon_ordenes.cargar_config()
    config["flujo_activo"] = True
    orden = _orden_pendiente("/flujo@mi_bot revisa el backlog")
    pedidos: list = []

    cerrada = buzon_ordenes._procesar_orden(
        orden,
        config=config,
        despachar=DespachadorDirecto(),
        monitorear=_monitor_ok,
        enrutar_fn=_enrutar_prohibido,
        ejecutar_flujo=_flujo_falso(pedidos),
    )

    assert [pedido for pedido, _kwargs in pedidos] == ["revisa el backlog"]
    assert cerrada["estado"] == buzon_cola.CERRADA


def test_el_buzon_con_el_flujo_apagado_no_despacha(buzon_tmp):
    config = buzon_ordenes.cargar_config()
    assert config["flujo_activo"] is False  # apagado por defecto
    orden = _orden_pendiente("/flujo implementa X")
    directo = DespachadorDirecto()
    pedidos: list = []

    cerrada = buzon_ordenes._procesar_orden(
        orden,
        config=config,
        despachar=directo,
        monitorear=_monitor_ok,
        enrutar_fn=_enrutar_prohibido,
        ejecutar_flujo=_flujo_falso(pedidos),
    )

    assert cerrada["estado"] == buzon_cola.BLOQUEADA
    assert cerrada["detalle"] == buzon_ordenes.DETALLE_FLUJO_DESACTIVADO
    assert pedidos == []
    assert directo.llamadas == []


def test_el_flujo_no_se_activa_por_variable_de_entorno(buzon_tmp, monkeypatch):
    monkeypatch.setenv("ECOSISTEMA_FLUJO_ACTIVO", "1")
    monkeypatch.setenv("ECOSISTEMA_BUSCAR_FLUJO", "1")

    assert buzon_ordenes.cargar_config()["flujo_activo"] is False


# -------------------------------------------- texto completo (>1200 chars) y contexto real


def _escribir_cline_jsonl(ruta: Path, texto: str, *, finish: str = "completed") -> Path:
    """Escribe un `.out.json` en formato real JSONL de Cline (done + run_result)."""
    ruta.parent.mkdir(parents=True, exist_ok=True)
    eventos = [
        {"type": "agent_event", "event": {"type": "done", "reason": finish, "text": texto}},
        {
            "type": "run_result",
            "finishReason": finish,
            "text": texto,
            "usage": {"inputTokens": 50, "outputTokens": 20, "totalCost": 0.001},
        },
    ]
    ruta.write_text(
        "\n".join(json.dumps(ev, ensure_ascii=False) for ev in eventos) + "\n",
        encoding="utf-8",
    )
    return ruta


def _escribir_agy_json(ruta: Path, texto: str, *, status: str = "SUCCESS") -> Path:
    """Escribe un `.out.json` en formato real JSON de agy (`status` + `response`)."""
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text(
        json.dumps(
            {
                "status": status,
                "model": "gemini-helium-low",
                "response": texto,
                "usage": {"input_tokens": 50, "output_tokens": 20},
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    return ruta


class MotorConEvidencia:
    """Doble de despachador/monitor que devuelve rutas reales en disco y trunca el monitor."""

    def __init__(self, respuestas: dict[str, list[dict]]):
        self.respuestas = {rol: list(lista) for rol, lista in respuestas.items()}
        self.llamadas: list[dict] = []
        self._pendiente: dict = {}

    def _siguiente(self, rol: str) -> dict:
        lista = self.respuestas[rol]
        return lista.pop(0) if len(lista) > 1 else lista[0]

    def despachar(self, rol, tarea, **kwargs):
        self.llamadas.append({"rol": rol, "tarea": tarea, **kwargs})
        datos = self._siguiente(rol)
        self._pendiente = datos
        return {
            "completado": bool(datos.get("ok", True)),
            "clave": datos.get("clave") or datos.get("dispatch_id") or f"aa00{len(self.llamadas):04d}",
            "salida": str(datos["salida"]) if datos.get("salida") is not None else None,
            "estado": datos.get("estado", "completado"),
            "costo_usd": datos.get("costo_usd", 0.0),
        }

    def esperar(self, salida, **kwargs):
        datos = self._pendiente
        respuesta = datos.get("respuesta_monitor", "")
        return {
            "completado": bool(datos.get("ok", True)),
            "estado": datos.get("estado", "completado"),
            "respuesta": respuesta,
            "salida": str(salida) if salida is not None else None,
            "costo_usd": datos.get("costo_usd", 0.0),
        }


@pytest.mark.parametrize("formato", ["cline_jsonl", "agy_json"])
def test_respuesta_mayor_a_1200_chars_usa_texto_completo_sin_truncar(tmp_path, formato):
    """Un plan y una salida de paso > 1200 chars se leen completos via `monitor.texto_final`."""
    prosa_larga = ("Analisis detallado del plan y criterios de verificacion. " * 30).strip()
    assert len(prosa_larga) > 1200

    texto_plan = f"{prosa_larga}\n{_plan(_paso('p1'))}"
    texto_paso = (
        f"{prosa_larga}\n"
        f"{DELIMITADOR_INICIO}\n"
        + json.dumps(
            {"resumen": f"validacion_larga_{formato}", "archivos_tocados": []},
            ensure_ascii=False,
        )
        + f"\n{DELIMITADOR_FIN}"
    )

    ruta_plan = tmp_path / "deleg_aa110001.out.json"
    ruta_paso = tmp_path / "deleg_aa110002.out.json"
    escritor = _escribir_cline_jsonl if formato == "cline_jsonl" else _escribir_agy_json
    escritor(ruta_plan, texto_plan)
    escritor(ruta_paso, texto_paso)

    # El monitor compacto truncaria a 1200 chars y cortaria el bloque estructurado del final.
    motor = MotorConEvidencia(
        {
            flujo.ROL_PLANIFICADOR: [
                {
                    "salida": ruta_plan,
                    "respuesta_monitor": texto_plan[:1200] + "…[truncado]",
                }
            ],
            "programador": [
                {
                    "salida": ruta_paso,
                    "respuesta_monitor": texto_paso[:1200] + "…[truncado]",
                }
            ],
        }
    )

    estado = flujo.ejecutar(
        "implementa modulo con respuesta extensa",
        despachar=motor.despachar,
        esperar=motor.esperar,
        validador=None,
        contexto_guardrail=_contexto_sin_pruebas,
        estado_git=GitFalso(),
        dir_logs=tmp_path,
    )

    assert estado.estado == flujo.ESTADO_COMPLETADO
    assert len(estado.pasos) == 1
    guardrail = estado.pasos[0].a_dict()["guardrail"]
    assert guardrail["verificado"] is True
    assert guardrail["ok"] is True
    assert guardrail["declarado"]["resumen"] == f"validacion_larga_{formato}"


def test_procedencia_rechazada_no_lee_texto_en_disco(tmp_path):
    """Un despacho con procedencia rechazada nunca expone la salida en disco."""
    ruta = _escribir_agy_json(tmp_path / "deleg_bb220001.out.json", "TEXTO_NO_VERIFICADO")
    motor = MotorConEvidencia(
        {
            flujo.ROL_PLANIFICADOR: [
                {
                    "ok": False,
                    "estado": "procedencia_rechazada",
                    "salida": ruta,
                    "respuesta_monitor": "",
                }
            ]
        }
    )

    res = flujo._despachar_y_esperar(
        flujo.ROL_PLANIFICADOR,
        "planifica",
        despachar=motor.despachar,
        esperar=motor.esperar,
        flujo_id="flujo-test",
        tope_usd=0.10,
        max_espera=5.0,
        intervalo=0.1,
    )

    assert res["ok"] is False
    assert res["texto"] == ""
    assert "TEXTO_NO_VERIFICADO" not in res["texto"]


def test_contexto_entre_pasos_no_piloto_cline_usa_tag_de_evidencia(tmp_path):
    """Paso no piloto con clave SHA-256 (64 hex) y archivo `deleg_<12hex>.out.json` pasa contexto."""
    clave_larga = "a1b2c3d4e5f6" + "0" * 52
    tag = clave_larga[:12]
    ruta_p1 = _escribir_cline_jsonl(tmp_path / f"deleg_{tag}.out.json", "hallazgo_documentado_p1")
    (tmp_path / f"deleg_{tag}.cierre.json").write_text(
        json.dumps({"estado": "completado", "agent_id": "documentador"}),
        encoding="utf-8",
    )

    motor = MotorConEvidencia(
        {
            flujo.ROL_PLANIFICADOR: [
                {
                    "salida": None,
                    "respuesta_monitor": _plan(
                        _paso("p1", rol="documentador", tipo="documentacion", encargo="resume doc"),
                        _paso("p2", rol="programador", tipo="codigo", contexto_de=["p1"]),
                    ),
                }
            ],
            "documentador": [
                {
                    "clave": clave_larga,
                    "salida": ruta_p1,
                    "respuesta_monitor": "hallazgo_documentado_p1",
                }
            ],
            "programador": [
                {
                    "salida": None,
                    "respuesta_monitor": "codigo hecho",
                }
            ],
        }
    )

    estado = flujo.ejecutar(
        "documenta y luego implementa",
        despachar=motor.despachar,
        esperar=motor.esperar,
        validador=_validador_ok,
        estado_git=GitFalso(),
        dir_logs=tmp_path,
    )

    assert estado.estado == flujo.ESTADO_COMPLETADO
    tarea_p2 = motor.llamadas[2]["tarea"]
    assert "<<<DATO_CONTEXTO_SOLO_LECTURA_" in tarea_p2
    assert f"FUENTE={tag}" in tarea_p2
    assert "hallazgo_documentado_p1" in tarea_p2
    assert estado.pasos[1].motivo == ""


def test_contexto_entre_pasos_no_piloto_agy_respeta_agent_id_del_cierre_y_bloquea_genealogia(
    tmp_path,
):
    """Sin `validacion`, usar el tag permite leer `agent_id` del cierre y bloquear genealogia."""
    tag = "01e448f1abcd"
    ruta_p1 = _escribir_agy_json(
        tmp_path / f"deleg_{tag}.out.json", "RESUMEN_PRIVADO_GENEALOGIA_SIN_GEDCOM"
    )
    (tmp_path / f"deleg_{tag}.cierre.json").write_text(
        json.dumps({"estado": "completado", "agent_id": "consulta-genealogia"}),
        encoding="utf-8",
    )

    motor = MotorConEvidencia(
        {
            flujo.ROL_PLANIFICADOR: [
                {
                    "salida": None,
                    "respuesta_monitor": _plan(
                        _paso(
                            "p1",
                            rol="consulta-genealogia",
                            tipo="documentacion",
                            encargo="resume la fuente",
                        ),
                        _paso("p2", rol="programador", tipo="codigo", contexto_de=["p1"]),
                    ),
                }
            ],
            "consulta-genealogia": [
                {
                    "clave": tag + "f" * 52,
                    "salida": ruta_p1,
                    "respuesta_monitor": "RESUMEN_PRIVADO_GENEALOGIA_SIN_GEDCOM",
                }
            ],
            "programador": [{"salida": None, "respuesta_monitor": "codigo hecho"}],
        }
    )

    estado = flujo.ejecutar(
        "consulta y luego implementa",
        despachar=motor.despachar,
        esperar=motor.esperar,
        validador=_validador_ok,
        estado_git=GitFalso(),
        dir_logs=tmp_path,
    )

    assert estado.estado == flujo.ESTADO_COMPLETADO
    tarea_p2 = motor.llamadas[2]["tarea"]
    assert "RESUMEN_PRIVADO_GENEALOGIA_SIN_GEDCOM" not in tarea_p2
    assert "metadatos_bloqueados" in tarea_p2
    assert f"FUENTE={tag}" in tarea_p2


def test_contexto_entre_pasos_con_ruta_personalizada_y_con_solo_dispatch_id(tmp_path):
    """Soporta evidencia con nombre no estandar (ruta) y paso con solo `dispatch_id` (64 hex)."""
    ruta_custom = tmp_path / "evidencia_p1.json"
    ruta_custom.write_text(
        json.dumps({"estado": "ok", "respuesta": "dato_ruta_personalizada"}),
        encoding="utf-8",
    )
    clave_p2 = "cc33dd44ee55" + "9" * 52
    tag_p2 = clave_p2[:12]
    _escribir_agy_json(tmp_path / f"deleg_{tag_p2}.out.json", "dato_solo_dispatch_id")
    (tmp_path / f"deleg_{tag_p2}.cierre.json").write_text(
        json.dumps({"estado": "completado", "agent_id": "documentador"}),
        encoding="utf-8",
    )

    motor = MotorConEvidencia(
        {
            flujo.ROL_PLANIFICADOR: [
                {
                    "salida": None,
                    "respuesta_monitor": _plan(
                        _paso("p1", rol="documentador", tipo="documentacion", encargo="paso 1"),
                        _paso(
                            "p2",
                            rol="documentador",
                            tipo="documentacion",
                            encargo="paso 2",
                            contexto_de=["p1"],
                        ),
                        _paso(
                            "p3",
                            rol="programador",
                            tipo="codigo",
                            encargo="paso 3",
                            contexto_de=["p2"],
                        ),
                    ),
                }
            ],
            "documentador": [
                {"salida": ruta_custom, "respuesta_monitor": "dato_ruta_personalizada"},
                {"clave": clave_p2, "salida": None, "respuesta_monitor": "dato_solo_dispatch_id"},
            ],
            "programador": [{"salida": None, "respuesta_monitor": "listo"}],
        }
    )

    estado = flujo.ejecutar(
        "encadena tres pasos con evidencias distintas",
        despachar=motor.despachar,
        esperar=motor.esperar,
        validador=_validador_ok,
        estado_git=GitFalso(),
        dir_logs=tmp_path,
    )

    assert estado.estado == flujo.ESTADO_COMPLETADO
    assert "dato_ruta_personalizada" in motor.llamadas[2]["tarea"]
    assert "dato_solo_dispatch_id" in motor.llamadas[3]["tarea"]
    assert f"FUENTE={tag_p2}" in motor.llamadas[3]["tarea"]


# ------------------------------------ contrato de salida piloto y extraccion robusta (smoke real)

# Copias redactadas (sin rutas de disco locales) de las 3 respuestas reales del smoke 1e10c4ecf779:
# 1) Primer intento sin bloque estructurado (menciona los delimitadores en linea en la tabla).
_TEXTO_SMOKE_INTENTO_1 = (
    "**Veredicto:** Los guardrails de salida del Punto 1 (ADR-002) se implementan en "
    "**cuatro modulos** de `src/core/`, sin dependencias nuevas y sin integracion todavia en "
    "`delegacion.py`/`cierre.py` (expuestos para `src/core/flujo.py`).\n\n"
    "| Archivo | Funcion / componente principal | Responsabilidad |\n"
    "| :--- | :--- | :--- |\n"
    "| `src/core/guardrails_contratos.py` | `TIPOS_PILOTO`, `ESQUEMAS`, `SalidaCodigo`, "
    "`SalidaInvestigacion`, `SalidaGenealogia` | Define catalogo de tipos y esquemas Pydantic "
    "con `extra=\"forbid\"`. |\n"
    "| `src/core/guardrails_salida.py` | `extraer_salida_estructurada`, `validar_salida`, "
    "`validar_con_reintentos` | Extrae el bloque delimitado final "
    "(`<<<SALIDA_ESTRUCTURADA>>> ... <<<FIN_SALIDA_ESTRUCTURADA>>>`) o un JSON puro y valida "
    "esquema y guardrails del tipo. |\n\n"
    "**Referencia:** `docs/bitacora_cline/57_guardrails_salida.md`.\n"
)

# 2) Reintento local: JSON puro valido de SalidaInvestigacion cuyo resumen menciona delimitadores.
_TEXTO_SMOKE_REINTENTO = (
    "{\n"
    '  "resumen": "Los guardrails de salida del Punto 1 (ADR-002) se implementan en cuatro '
    "modulos de src/core sin dependencias nuevas: (1) src/core/guardrails_contratos.py — "
    "TIPOS_PILOTO, ESQUEMAS (SalidaCodigo, SalidaInvestigacion, SalidaGenealogia con "
    "extra='forbid') y delimitadores <<<SALIDA_ESTRUCTURADA>>>/<<<FIN_SALIDA_ESTRUCTURADA>>>; "
    "(2) src/core/guardrails_hechos.py — verificacion determinista en Python; "
    "(3) src/core/guardrails_descomposicion.py — descomposicion determinista; "
    '(4) src/core/guardrails_salida.py — extraccion, validacion y reintentos acotados.",\n'
    '  "fuentes": [\n'
    '    "src/core/guardrails_contratos.py",\n'
    '    "src/core/guardrails_hechos.py",\n'
    '    "src/core/guardrails_descomposicion.py",\n'
    '    "src/core/guardrails_salida.py",\n'
    '    "docs/bitacora_cline/57_guardrails_salida.md"\n'
    "  ],\n"
    '  "archivos_tocados": []\n'
    "}\n"
)

# 3) Recuperacion del planificador: bloque en lineas propias cuyo ajuste menciona delimitadores.
_TEXTO_SMOKE_RECUPERACION = (
    "<<<SALIDA_ESTRUCTURADA>>>\n"
    '{"decision": "reintentar_con_ajuste", "rol": "arquitecto-ecosistema", "ajuste": '
    '"Mantener el alcance en solo lectura y devolver unicamente JSON valido (sin markdown, '
    "comentarios ni texto adicional en la linea 1) dentro de <<<SALIDA_ESTRUCTURADA>>> ... "
    '<<<FIN_SALIDA_ESTRUCTURADA>>> con el resumen de modulos de src/core, funcion/componente y '
    'responsabilidad."}\n'
    "<<<FIN_SALIDA_ESTRUCTURADA>>>\n"
)


def test_extraccion_robusta_con_los_tres_textos_reales_del_smoke():
    # 1) Markdown con delimitadores en linea dentro de una tabla: NO hay bloque valido.
    assert flujo.extraer_bloque_estructurado(_TEXTO_SMOKE_INTENTO_1) is None

    # 2) JSON puro valido que menciona los delimitadores en `resumen`: se acepta integro.
    cuerpo_reintento = flujo.extraer_bloque_estructurado(_TEXTO_SMOKE_REINTENTO)
    assert cuerpo_reintento is not None
    datos_reintento = json.loads(cuerpo_reintento)
    assert f"{DELIMITADOR_INICIO}/{DELIMITADOR_FIN}" in datos_reintento["resumen"]
    assert datos_reintento["archivos_tocados"] == []
    assert len(datos_reintento["fuentes"]) == 5

    # 3) Recuperacion en lineas propias cuyo `ajuste` menciona los delimitadores: se extrae bien.
    cuerpo_rec = flujo.extraer_bloque_estructurado(_TEXTO_SMOKE_RECUPERACION)
    assert cuerpo_rec is not None
    datos_rec = json.loads(cuerpo_rec)
    assert datos_rec["decision"] == "reintentar_con_ajuste"
    assert datos_rec["rol"] == "arquitecto-ecosistema"
    assert DELIMITADOR_INICIO in datos_rec["ajuste"]
    assert DELIMITADOR_FIN in datos_rec["ajuste"]


def test_extraccion_robusta_ultimo_bloque_plan_y_casos_borde():
    # Varios bloques en lineas propias (incluyendo espacios alrededor del delimitador): usa ultimo.
    varios = (
        f"  {DELIMITADOR_INICIO}  \n"
        '{"resumen": "primero"}\n'
        f"  {DELIMITADOR_FIN}\t\n"
        "texto intermedio con <<<SALIDA_ESTRUCTURADA>>> en linea\n"
        f"{DELIMITADOR_INICIO}\n"
        '{"resumen": "ultimo con <<<SALIDA_ESTRUCTURADA>>>/<<<FIN_SALIDA_ESTRUCTURADA>>>"}\n'
        f"{DELIMITADOR_FIN}\n"
    )
    extraido = flujo.extraer_bloque_estructurado(varios)
    assert extraido is not None
    assert json.loads(extraido)["resumen"].startswith("ultimo")

    # No objeto JSON ni texto malformado sin bloque en lineas propias -> None.
    assert flujo.extraer_bloque_estructurado("[1, 2, 3]") is None
    assert flujo.extraer_bloque_estructurado("{no es json valido}") is None

    # Plan cuyo `encargo` menciona delimitadores literales: funciona en bloque y en JSON puro.
    datos_plan = {
        "pasos": [
            _paso(
                "p1",
                rol="arquitecto-ecosistema",
                tipo="investigacion",
                encargo=(
                    f"Resume modulos y evita confundir {DELIMITADOR_INICIO} ... {DELIMITADOR_FIN}"
                ),
            )
        ]
    }
    plan_bloque, motivo_bloque = flujo.extraer_plan(_bloque(datos_plan))
    assert plan_bloque is not None
    assert motivo_bloque == ""
    assert DELIMITADOR_INICIO in plan_bloque.pasos[0].encargo

    plan_puro, motivo_puro = flujo.extraer_plan(json.dumps(datos_plan, ensure_ascii=False))
    assert plan_puro is not None
    assert motivo_puro == ""


def test_smoke_real_reintento_json_puro_con_delimitadores_en_resumen_completa():
    """Intento 1 en markdown falla por falta de bloque; reintento 2 (JSON puro real) completa."""
    plan_smoke = _plan(
        _paso(
            "p1",
            rol="arquitecto-ecosistema",
            tipo="investigacion",
            encargo="Resume los modulos de guardrails de salida del Punto 1 en src/core/.",
        )
    )
    motor = MotorFalso(
        {
            flujo.ROL_PLANIFICADOR: [
                {"texto": plan_smoke},
                {"texto": _TEXTO_SMOKE_INTENTO_1},
                {"texto": _TEXTO_SMOKE_REINTENTO},
            ]
        }
    )

    estado = _ejecutar(
        motor,
        pedido="Resume los guardrails de salida del Punto 1",
        validador=None,
        contexto_guardrail=_contexto_sin_pruebas,
    )

    assert estado.estado == flujo.ESTADO_COMPLETADO
    assert estado.recuperaciones == 0
    assert estado.pasos[0].intentos == 2
    guardrail = estado.pasos[0].a_dict()["guardrail"]
    assert guardrail["verificado"] is True
    assert guardrail["ok"] is True
    assert f"{DELIMITADOR_INICIO}/{DELIMITADOR_FIN}" in guardrail["declarado"]["resumen"]
    # El reintento local recibio feedback de falta de bloque (no JSONDecodeError por "/") y contrato.
    tarea_reintento = motor.llamadas[2]["tarea"]
    assert "no se encontro la salida estructurada" in tarea_reintento
    assert "SalidaInvestigacion" in tarea_reintento


def test_smoke_real_recuperacion_con_delimitadores_en_ajuste_completa_el_flujo():
    """Tras dos fallos de formato, la recuperacion real del smoke se parsea y completa el paso."""
    plan_smoke = _plan(
        _paso(
            "p1",
            rol="arquitecto-ecosistema",
            tipo="investigacion",
            encargo="Resume los modulos de guardrails de salida del Punto 1 en src/core/.",
        )
    )
    motor = MotorFalso(
        {
            flujo.ROL_PLANIFICADOR: [
                {"texto": plan_smoke},
                {"texto": _TEXTO_SMOKE_INTENTO_1},
                {"texto": _TEXTO_SMOKE_INTENTO_1},
                {"texto": _TEXTO_SMOKE_RECUPERACION},
                {"texto": _TEXTO_SMOKE_REINTENTO},
            ]
        }
    )

    estado = _ejecutar(
        motor,
        pedido="Resume los guardrails de salida del Punto 1",
        validador=None,
        contexto_guardrail=_contexto_sin_pruebas,
    )

    assert estado.estado == flujo.ESTADO_COMPLETADO
    assert estado.recuperaciones == 1
    assert estado.pasos[0].intentos == 3
    tarea_recuperada = motor.llamadas[4]["tarea"]
    assert "[AJUSTE DEL PLANIFICADOR]" in tarea_recuperada
    assert "Mantener el alcance en solo lectura" in tarea_recuperada
    assert tarea_recuperada.endswith(flujo.CONTRATOS_SALIDA_PILOTO["investigacion"])


@pytest.mark.parametrize("tipo", TIPOS_PILOTO)
def test_paso_piloto_recibe_contrato_exacto_en_tarea_y_reintento(tipo):
    contrato = flujo.contrato_salida_paso(tipo)
    assert contrato is not None
    # Todos los campos del esquema Pydantic figuran en el contrato y extra esta prohibido.
    for campo in ESQUEMAS[tipo].model_fields:
        assert f"'{campo}'" in contrato
    assert "PROHIBIDOS" in contrato
    lineas_contrato = [linea.strip() for linea in contrato.splitlines()]
    assert DELIMITADOR_INICIO in lineas_contrato
    assert DELIMITADOR_FIN in lineas_contrato

    motor = MotorFalso(
        {
            flujo.ROL_PLANIFICADOR: [
                {"texto": _plan(_paso("p1", rol="programador", tipo=tipo, encargo="ejecuta tarea"))}
            ],
            "programador": [
                {"ok": False, "estado": "fallido", "texto": "fallo temporal"},
                {"texto": "ok"},
            ],
        }
    )

    estado = _ejecutar(motor)

    assert estado.estado == flujo.ESTADO_COMPLETADO
    tarea_inicial = motor.llamadas[1]["tarea"]
    tarea_reintento = motor.llamadas[2]["tarea"]
    assert tarea_inicial.startswith("ejecuta tarea")
    assert tarea_inicial.endswith(contrato)
    assert "[REINTENTO LOCAL]" in tarea_reintento
    assert tarea_reintento.endswith(contrato)


@pytest.mark.parametrize("tipo", TIPOS_NO_PILOTO)
def test_paso_no_piloto_no_recibe_contrato_de_salida(tipo):
    assert flujo.contrato_salida_paso(tipo) is None
    motor = MotorFalso(
        {
            flujo.ROL_PLANIFICADOR: [
                {
                    "texto": _plan(
                        _paso("p1", rol="documentador", tipo=tipo, encargo="redacta resumen")
                    )
                }
            ],
            "documentador": [{"texto": "resumen listo"}],
        }
    )

    estado = _ejecutar(motor)

    assert estado.estado == flujo.ESTADO_COMPLETADO
    tarea = motor.llamadas[1]["tarea"]
    assert tarea == "redacta resumen"
    assert DELIMITADOR_INICIO not in tarea


# ------------------------------- foto del arbol por paso y md5_antes (segundo smoke)


def _salida_investigacion_valida(fuentes: list[str] | None = None) -> str:
    """Salida estructurada valida de `SalidaInvestigacion` (solo lectura)."""
    return _bloque(
        {
            "resumen": "Resumen verificado de los modulos revisados en solo lectura.",
            "fuentes": fuentes or ["src/core/flujo.py"],
            "archivos_tocados": [],
        }
    )


def test_archivos_cambiados_entre_fotos_detecta_nuevos_mutados_limpios_y_excluye_contabilidad():
    antes = (
        " M docs/archivo_despachos.md [sha256:1111111111111111]\n"
        " M shared/ESTADO_PROYECTO.md [sha256:2222222222222222]\n"
        " M src/core/estable.py [sha256:aaaaaaaaaaaaaaaa]\n"
        " M src/core/mutado.py [sha256:bbbbbbbbbbbbbbbb]\n"
        " M src/core/limpiado.py [sha256:cccccccccccccccc]"
    )
    despues = (
        " M docs/archivo_despachos.md [sha256:9999999999999999]\n"
        " M shared/ESTADO_PROYECTO.md [sha256:8888888888888888]\n"
        " M src/core/estable.py [sha256:aaaaaaaaaaaaaaaa]\n"
        " M src/core/mutado.py [sha256:dddddddddddddddd]\n"
        "?? src/core/nuevo.py [sha256:eeeeeeeeeeeeeeee]"
    )

    cambiados = flujo._archivos_cambiados_entre_fotos(antes, despues)

    assert cambiados == [
        "src/core/limpiado.py",
        "src/core/mutado.py",
        "src/core/nuevo.py",
    ]


def test_investigacion_con_cambios_previos_en_el_arbol_y_sin_escrituras_pasa(tmp_path):
    """Replica el segundo smoke: varios archivos ya sucios antes del flujo no rompen p1."""
    previos = (
        "src/core/buzon_ordenes.py",
        "src/core/flujo.py",
        "src/core/guard_agy.py",
        "src/core/test_flujo.py",
    )
    for rel in previos:
        archivo = tmp_path / rel
        archivo.parent.mkdir(parents=True, exist_ok=True)
        archivo.write_text(f"# contenido previo de {rel}\n", encoding="utf-8")

    porcelain = "".join(f" M {rel}\n" for rel in previos)
    motor = MotorFalso(
        {
            flujo.ROL_PLANIFICADOR: [
                {
                    "texto": _plan(
                        _paso(
                            "p1",
                            rol="arquitecto-ecosistema",
                            tipo="investigacion",
                            encargo="Resume los modulos de guardrails en solo lectura.",
                        )
                    )
                },
                {"texto": _salida_investigacion_valida(["src/core/flujo.py"])},
            ]
        }
    )

    estado = _ejecutar(
        motor,
        validador=None,
        contexto_guardrail=None,
        estado_git=lambda: flujo._foto_estado_git(porcelain, raiz=tmp_path),
    )

    assert estado.estado == flujo.ESTADO_COMPLETADO
    guardrail = estado.pasos[0].a_dict()["guardrail"]
    assert guardrail["verificado"] is True
    assert guardrail["ok"] is True
    assert estado.pasos[0].intentos == 1


def test_investigacion_que_modifica_archivo_durante_el_paso_falla(tmp_path):
    """Un archivo previamente sucio cuya huella cambia DURANTE el paso dispara fallo."""
    previo = tmp_path / "src" / "core" / "flujo.py"
    previo.parent.mkdir(parents=True, exist_ok=True)
    previo.write_text("version = 1\n", encoding="utf-8")

    motor = MotorFalso(
        {
            flujo.ROL_PLANIFICADOR: [
                {
                    "texto": _plan(
                        _paso(
                            "p1",
                            rol="investigador-ia",
                            tipo="investigacion",
                            encargo="Investiga el flujo en solo lectura.",
                        )
                    )
                },
                {"texto": _decision("detener_y_escalar")},
            ],
            "investigador-ia": [{"texto": _salida_investigacion_valida(["src/core/flujo.py"])}],
        }
    )

    def _despachar_y_editar_en_paso(rol, tarea, **kwargs):
        if rol == "investigador-ia":
            previo.write_text("version = 2\n", encoding="utf-8")
        return motor.despachar(rol, tarea, **kwargs)

    estado = _ejecutar(
        motor,
        despachar=_despachar_y_editar_en_paso,
        validador=None,
        contexto_guardrail=None,
        estado_git=lambda: flujo._foto_estado_git(" M src/core/flujo.py\n", raiz=tmp_path),
    )

    assert estado.estado == flujo.ESTADO_DETENIDO_RECUPERACION
    guardrail = estado.pasos[0].a_dict()["guardrail"]
    assert guardrail["ok"] is False
    assert "cambios_fuera_de_permitido" in guardrail["motivo"]
    assert "src/core/flujo.py" in guardrail["motivo"]


def test_investigacion_con_nuevo_sucio_o_archivo_limpiado_durante_el_paso_falla():
    """Detecta tanto un archivo nuevo no permitido como un sucio previo que dejo de estarlo."""
    motor = MotorFalso(
        {
            flujo.ROL_PLANIFICADOR: [
                {
                    "texto": _plan(
                        _paso(
                            "p1",
                            rol="investigador-ia",
                            tipo="investigacion",
                            encargo="Investiga sin tocar codigo.",
                        )
                    )
                },
                {"texto": _decision("detener_y_escalar")},
            ],
            "investigador-ia": [{"texto": _salida_investigacion_valida(["src/core/flujo.py"])}],
        }
    )

    # Planificador (antes, despues) sin cambios; antes del paso hay previo.py;
    # tras intento 1 aparece nuevo.py; tras reintento 2 desaparece previo.py.
    estado = _ejecutar(
        motor,
        validador=None,
        contexto_guardrail=None,
        estado_git=GitFalso(
            [
                " M src/core/previo.py",
                " M src/core/previo.py",
                " M src/core/previo.py",
                " M src/core/previo.py\n?? src/core/nuevo.py",
                "",
            ]
        ),
    )

    assert estado.estado == flujo.ESTADO_DETENIDO_RECUPERACION
    guardrail = estado.pasos[0].a_dict()["guardrail"]
    assert guardrail["ok"] is False
    assert "src/core/previo.py" in guardrail["motivo"]


def test_contabilidad_automatica_durante_el_paso_no_falla_guardrail(tmp_path):
    """Escrituras del despachador en archivo_despachos.md y ESTADO_PROYECTO.md no fallan el paso."""
    previo = tmp_path / "src" / "core" / "flujo.py"
    archivo_desp = tmp_path / "docs" / "archivo_despachos.md"
    estado_proy = tmp_path / "shared" / "ESTADO_PROYECTO.md"
    for ruta in (previo, archivo_desp, estado_proy):
        ruta.parent.mkdir(parents=True, exist_ok=True)
    previo.write_text("estable = True\n", encoding="utf-8")
    archivo_desp.write_text("cierre 1\n", encoding="utf-8")
    estado_proy.write_text("estado 1\n", encoding="utf-8")

    porcelain_actual = [" M src/core/flujo.py\n"]
    motor = MotorFalso(
        {
            flujo.ROL_PLANIFICADOR: [
                {
                    "texto": _plan(
                        _paso(
                            "p1",
                            rol="investigador-ia",
                            tipo="investigacion",
                            encargo="Resume flujo.py en solo lectura.",
                        )
                    )
                }
            ],
            "investigador-ia": [{"texto": _salida_investigacion_valida(["src/core/flujo.py"])}],
        }
    )

    def _despachar_con_contabilidad(rol, tarea, **kwargs):
        if rol == "investigador-ia":
            archivo_desp.write_text("cierre 1\ncierre 2\n", encoding="utf-8")
            estado_proy.write_text("estado 2\n", encoding="utf-8")
            porcelain_actual[0] = (
                " M docs/archivo_despachos.md\n"
                " M shared/ESTADO_PROYECTO.md\n"
                " M src/core/flujo.py\n"
            )
        return motor.despachar(rol, tarea, **kwargs)

    estado = _ejecutar(
        motor,
        despachar=_despachar_con_contabilidad,
        validador=None,
        contexto_guardrail=None,
        estado_git=lambda: flujo._foto_estado_git(porcelain_actual[0], raiz=tmp_path),
    )

    assert estado.estado == flujo.ESTADO_COMPLETADO
    guardrail = estado.pasos[0].a_dict()["guardrail"]
    assert guardrail["verificado"] is True
    assert guardrail["ok"] is True


@pytest.mark.parametrize(
    ("fotos", "despachos_esperados"),
    [
        (["", "", None], 1),  # fallo al tomar foto ANTES del paso: ni siquiera despacha el paso
        (["", "", "", None], 2),  # fallo al tomar foto DESPUES del paso: fail-closed sin reintento
    ],
)
def test_si_falla_foto_del_arbol_en_el_paso_es_fail_closed(fotos, despachos_esperados):
    motor = MotorFalso(
        {
            flujo.ROL_PLANIFICADOR: [
                {
                    "texto": _plan(
                        _paso(
                            "p1",
                            rol="investigador-ia",
                            tipo="investigacion",
                            encargo="Investiga en solo lectura.",
                        )
                    )
                }
            ],
            "investigador-ia": [{"texto": _salida_investigacion_valida(["src/core/flujo.py"])}],
        }
    )

    estado = _ejecutar(
        motor,
        validador=None,
        contexto_guardrail=None,
        estado_git=GitFalso(fotos),
    )

    assert estado.estado == flujo.ESTADO_ERROR
    assert "fail-closed" in estado.motivo
    assert estado.despachos == despachos_esperados
    assert estado.pasos[0].estado == "fallido"


def test_genealogia_toma_md5_antes_del_paso_y_detecta_mutacion(tmp_path):
    """En genealogia de solo lectura, `md5_antes` se toma antes del paso y detecta cambios."""
    ged = tmp_path / "arbol.ged"
    ged.write_text("0 HEAD\n1 CHAR UTF-8\n0 TRLR\n", encoding="utf-8")
    salida_ged = _bloque({"resumen": "Consulta sin cambios.", "archivos_ged": ["arbol.ged"]})

    # Caso 1: el paso no modifica el .ged => pasa con md5_antes tomado automaticamente.
    motor_ok = MotorFalso(
        {
            flujo.ROL_PLANIFICADOR: [
                {
                    "texto": _plan(
                        _paso(
                            "p1",
                            rol="consulta-genealogia",
                            tipo="genealogia",
                            encargo="Consulta el archivo arbol.ged en solo lectura.",
                        )
                    )
                }
            ],
            "consulta-genealogia": [{"texto": salida_ged}],
        }
    )

    estado_ok = _ejecutar(
        motor_ok,
        aprobar=True,
        validador=None,
        contexto_guardrail=lambda rol: Contexto(rol=rol, raiz=tmp_path),
    )

    assert estado_ok.estado == flujo.ESTADO_COMPLETADO
    assert estado_ok.pasos[0].a_dict()["guardrail"]["ok"] is True

    # Caso 2: el paso modifica el .ged durante su ejecucion => falla md5_sin_cambios.
    motor_mut = MotorFalso(
        {
            flujo.ROL_PLANIFICADOR: [
                {
                    "texto": _plan(
                        _paso(
                            "p1",
                            rol="consulta-genealogia",
                            tipo="genealogia",
                            encargo="Consulta el archivo arbol.ged en solo lectura.",
                        )
                    )
                },
                {"texto": _decision("detener_y_escalar")},
            ],
            "consulta-genealogia": [{"texto": salida_ged}],
        }
    )

    def _despachar_y_mutar_ged(rol, tarea, **kwargs):
        if rol == "consulta-genealogia":
            ged.write_text("0 HEAD\n0 @I1@ INDI\n0 TRLR\n", encoding="utf-8")
        return motor_mut.despachar(rol, tarea, **kwargs)

    estado_mut = _ejecutar(
        motor_mut,
        aprobar=True,
        despachar=_despachar_y_mutar_ged,
        validador=None,
        contexto_guardrail=lambda rol: Contexto(rol=rol, raiz=tmp_path),
    )

    assert estado_mut.estado == flujo.ESTADO_DETENIDO_RECUPERACION
    guardrail_mut = estado_mut.pasos[0].a_dict()["guardrail"]
    assert guardrail_mut["ok"] is False
    assert "md5_sin_cambios" in guardrail_mut["motivo"]
