"""Archivo de la Temporada 1: los boletos con cuotas y bankroll virtual de la primera versión.

Ya no se generan ni cambian; solo se muestran.
"""
from ..db import filas, tx
from ..motor import mercados
from .metricas import _archivo as resumen


def listar() -> dict:
    with tx() as c:
        bs = filas(c, "SELECT * FROM boletos ORDER BY id DESC")
        temporadas = filas(c, "SELECT * FROM temporadas ORDER BY id")
        for b in bs:
            items = filas(c, """SELECT bi.*, p.local, p.visitante, p.fecha_utc, p.goles_local, p.goles_visitante,
                                       co.nombre AS competicion
                                FROM boleto_items bi JOIN partidos p ON p.id=bi.partido_id
                                LEFT JOIN competiciones co ON co.id=p.competicion_id WHERE bi.boleto_id=?""", (b["id"],))
            for it in items:
                it["descripcion"] = mercados.descripcion(it["mercado"], it["seleccion"], it["linea"], it["local"], it["visitante"])
            b["items"] = items
    return {"resumen": resumen(), "temporadas": temporadas, "boletos": bs}
