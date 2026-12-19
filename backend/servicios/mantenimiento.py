"""Limpieza de datos pesados y exportación a CSV.

No hay copias de seguridad propias: el historial vive en estado/ dentro del repositorio, así que
cada versión anterior está en el historial de git.
"""
import csv
import io
from datetime import timedelta

from .. import reloj
from ..db import filas, guardar_estado, leer_estado, tx

CACHE_DIAS = 7


def limpieza() -> None:
    """Borra solo datos que se pueden volver a descargar. Pronósticos y tickets nunca se tocan."""
    ahora = reloj.ahora()
    with tx() as c:
        c.execute("DELETE FROM cache_api WHERE guardado_en<?", (reloj.iso(ahora - timedelta(days=CACHE_DIAS)),))
        c.execute("DELETE FROM consumo_api WHERE fecha<?", ((ahora - timedelta(days=60)).strftime("%Y-%m-%d"),))


def tareas_diarias() -> None:
    with tx() as c:
        ultima = leer_estado(c, "ultima_limpieza")
    hoy = reloj.hoy_local().isoformat()
    if ultima != hoy:
        limpieza()
        with tx() as c:
            guardar_estado(c, "ultima_limpieza", hoy)


def _csv(datos: list[dict], vacio: str) -> str:
    salida = io.StringIO()
    if datos:
        escritor = csv.DictWriter(salida, fieldnames=list(datos[0].keys()))
        escritor.writeheader()
        escritor.writerows(datos)
    else:
        salida.write(vacio + "\n")
    return "﻿" + salida.getvalue()  # BOM: Excel lo abre con tildes correctas


def exportar_pronosticos() -> str:
    with tx() as c:
        datos = filas(c, """
            SELECT x.id, co.nombre AS competicion, p.fecha_utc AS inicio, p.local, p.visitante, p.goles_local,
                   p.goles_visitante, x.mercado, x.seleccion, x.linea, x.prob, x.base, x.lift, x.esperado, x.puntuacion,
                   x.estado, x.principal, x.resultado, x.version_filtros
            FROM pronosticos x JOIN partidos p ON p.id=x.partido_id LEFT JOIN competiciones co ON co.id=p.competicion_id
            WHERE x.estado IN ('pasa','casi') ORDER BY p.fecha_utc, x.id""")
    return _csv(datos, "sin pronósticos todavía")


def exportar_tickets() -> str:
    with tx() as c:
        datos = filas(c, """
            SELECT t.id AS ticket, t.estrategia, t.dia, t.prob AS prob_ticket, t.estado, t.version_filtros,
                   co.nombre AS competicion, p.fecha_utc AS inicio, p.local, p.visitante, p.goles_local, p.goles_visitante,
                   ti.mercado, ti.seleccion, ti.linea, ti.prob, ti.base, ti.resultado
            FROM tickets t JOIN ticket_items ti ON ti.ticket_id=t.id JOIN partidos p ON p.id=ti.partido_id
            LEFT JOIN competiciones co ON co.id=p.competicion_id ORDER BY t.id, ti.id""")
    return _csv(datos, "sin tickets todavía")
