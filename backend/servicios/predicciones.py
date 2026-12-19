"""Predicciones: todo lo que pasó o casi pasó los filtros, y si se cumplió.

El resultado se pone solo con el marcador real (y las estadísticas, que llegan con 1 a 3 días
de retraso). Si la API no trae el marcador, puedes escribirlo tú (marcador manual).
"""
from datetime import timedelta

from .. import reloj
from ..db import fila, filas, tx
from ..motor import mercados
from . import eventos, resultados
from .errores import ErrorAccion
from .metricas import resumen

GRUPOS = {"principal": "Principales", "pasa": "Pasan (no principales)", "casi": "Casi pasan"}
MINUTOS_PARA_MARCADOR = 120  # desde el inicio, para poder escribir el marcador a mano


def _grupo(p: dict) -> str:
    if p["estado"] == "pasa":
        return "principal" if p["principal"] else "pasa"
    return p["estado"]


def listar(dias: int = 7) -> dict:
    ahora = reloj.ahora()
    with tx() as c:
        lista = filas(c, """
            SELECT x.id, x.partido_id, x.mercado, x.seleccion, x.linea, x.prob, x.base, x.lift, x.esperado, x.estado,
                   x.principal, x.motivo, x.resultado, p.local, p.visitante, p.fecha_utc, p.estado AS estado_partido,
                   p.goles_local, p.goles_visitante, co.nombre AS competicion
            FROM pronosticos x JOIN partidos p ON p.id=x.partido_id LEFT JOIN competiciones co ON co.id=p.competicion_id
            WHERE x.estado IN ('pasa','casi') AND p.fecha_utc>=? AND p.fecha_utc<=?
            ORDER BY p.fecha_utc DESC, x.puntuacion DESC""",
                      (reloj.iso(ahora - timedelta(days=dias)), reloj.iso(ahora + timedelta(hours=24))))
    limite_marcador = ahora - timedelta(minutes=MINUTOS_PARA_MARCADOR)
    for p in lista:
        p["grupo"] = _grupo(p)
        p["descripcion"] = mercados.descripcion(p["mercado"], p["seleccion"], p["linea"], p["local"], p["visitante"])
        p["nombre_mercado"] = mercados.NOMBRE_MERCADO.get(p["mercado"], p["mercado"])
        terminado = p["estado_partido"] in mercados.FINALES | mercados.ANULADOS
        p["falta_marcador"] = not terminado and reloj.leer(p["fecha_utc"]) <= limite_marcador
        p["espera_estadisticas"] = terminado and p["resultado"] is None and p["mercado"] in mercados.ESTADISTICAS
    grupos = {}
    for g, nombre in GRUPOS.items():
        del_grupo = [p for p in lista if p["grupo"] == g]
        resueltos = [p for p in del_grupo if p["resultado"] in ("gana", "pierde")]
        grupos[g] = {"nombre": nombre, "total": len(del_grupo), **resumen(resueltos)}
    return {"dias": dias, "resumen": grupos, "predicciones": lista}


def guardar_marcador(partido_id: int, goles_local: int, goles_visitante: int) -> None:
    """Marcador a los 90 minutos escrito a mano, solo si la API no lo trajo."""
    if not (0 <= goles_local <= 20 and 0 <= goles_visitante <= 20):
        raise ErrorAccion("Escribe un marcador válido (de 0 a 20 goles por equipo).")
    with tx() as c:
        p = fila(c, "SELECT * FROM partidos WHERE id=?", (partido_id,))
        if not p:
            raise ErrorAccion("Ese partido no existe.")
        if p["estado"] in mercados.FINALES:
            raise ErrorAccion("Ese partido ya tiene su marcador oficial.")
        if reloj.leer(p["fecha_utc"]) > reloj.ahora() - timedelta(minutes=MINUTOS_PARA_MARCADOR):
            raise ErrorAccion("Espera a que termine el partido (unas 2 horas después del inicio).")
        c.execute("UPDATE partidos SET estado='FT', goles_local=?, goles_visitante=?, marcador_manual=1, actualizado=? WHERE id=?",
                  (goles_local, goles_visitante, reloj.iso(), partido_id))
        eventos.registrar(c, "marcador_manual",
                          f"Marcador escrito a mano: {p['local']} {goles_local}-{goles_visitante} {p['visitante']}")
    resultados.resolver()
