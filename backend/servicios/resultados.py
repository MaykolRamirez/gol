"""Resuelve pronósticos y tickets con el resultado real.

Goles y resultado se resuelven en cuanto termina el partido. Córners, faltas, tarjetas y tiros
esperan a que football-data.co.uk publique las estadísticas (1 a 3 días). Si después de
DIAS_SIN_ESTADISTICAS siguen sin llegar, el pronóstico queda "nulo" y no cuenta en las métricas.
"""
from datetime import timedelta

from .. import reloj
from ..db import filas, tx
from ..motor import mercados
from . import eventos

DIAS_SIN_ESTADISTICAS = 10
DIAS_APLAZADO = 7


def resultado_de(fila: dict, ahora) -> str | None:
    """fila: mercado, seleccion, linea, estado_partido, gl, gv, fecha_utc y las columnas de estadisticas."""
    edad = ahora - reloj.leer(fila["fecha_utc"])
    if fila["estado_partido"] in mercados.ANULADOS:
        return "nula"
    if fila["estado_partido"] in mercados.APLAZADOS and edad > timedelta(days=DIAS_APLAZADO):
        return "nula"
    if fila["estado_partido"] in mercados.FINALES and fila["gl"] is not None and fila["gv"] is not None:
        r = mercados.resultado(fila["mercado"], fila["seleccion"], fila["linea"], fila["gl"], fila["gv"], fila)
        if r is None and edad > timedelta(days=DIAS_SIN_ESTADISTICAS):
            return "nula"
        return r
    return None


_CONSULTA = """SELECT x.id, x.mercado, x.seleccion, x.linea, p.estado AS estado_partido, p.goles_local AS gl,
                      p.goles_visitante AS gv, p.fecha_utc, e.*
               FROM {tabla} x JOIN partidos p ON p.id=x.partido_id LEFT JOIN estadisticas e ON e.partido_id=x.partido_id
               WHERE x.resultado IS NULL AND p.fecha_utc<=?"""


def _resolver_tabla(c, tabla: str, ahora) -> None:
    for f in filas(c, _CONSULTA.format(tabla=tabla), (reloj.iso(ahora),)):
        r = resultado_de(f, ahora)
        if r:
            c.execute(f"UPDATE {tabla} SET resultado=? WHERE id=?", (r, f["id"]))


def _cerrar_tickets(c) -> None:
    for t in filas(c, "SELECT * FROM tickets WHERE estado='abierto'"):
        items = filas(c, """SELECT ti.resultado, p.local, p.visitante, p.goles_local, p.goles_visitante
                            FROM ticket_items ti JOIN partidos p ON p.id=ti.partido_id WHERE ti.ticket_id=?""", (t["id"],))
        resultados = [it["resultado"] for it in items]
        if "pierde" in resultados:
            estado = "fallado"
        elif None in resultados:
            continue
        elif all(r == "nula" for r in resultados):
            estado = "nulo"
        else:
            estado = "acertado"
        c.execute("UPDATE tickets SET estado=?, resuelto_en=? WHERE id=?", (estado, reloj.iso(), t["id"]))
        marcadores = ", ".join(f"{it['local']} {it['goles_local'] if it['goles_local'] is not None else '-'}-"
                               f"{it['goles_visitante'] if it['goles_visitante'] is not None else '-'} {it['visitante']}"
                               for it in items)
        eventos.registrar(c, "ticket_resuelto", f"Ticket #{t['id']} ({t['estrategia']}) {estado}: {marcadores}")


def resolver() -> None:
    ahora = reloj.ahora()
    with tx() as c:
        _resolver_tabla(c, "pronosticos", ahora)
        _resolver_tabla(c, "ticket_items", ahora)
        _cerrar_tickets(c)
