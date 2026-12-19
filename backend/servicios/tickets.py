"""Tickets sin dinero: combinaciones de pronósticos para comprobar si la estadística funciona.

Un ticket se arma ANTES de los partidos con pronósticos que pasan los filtros y queda guardado
en el historial. Si la estadística funciona, los tickets deberían acertarse con la frecuencia
que anunciaban (el producto de las probabilidades de sus jugadas).

Calidad antes que cantidad:
- Solo entran jugadas con probabilidad >= leg_min_prob (y lift >= min_lift).
- Un ticket lleva tantas jugadas como quepan sin que su probabilidad conjunta baje de
  ticket_min_prob, con un máximo de max_legs. Puede llevar una sola.
- Si no hay jugadas que lo merezcan, ese día no hay ticket.
- Cada jugada es de un partido distinto (si fueran del mismo partido la probabilidad conjunta
  no sería el producto) y una estrategia no repite partidos.
- Nunca dos tickets idénticos el mismo día, aunque los propongan estrategias distintas.
"""
from datetime import timedelta

from .. import config, reloj
from ..db import fila, filas, tx
from ..motor import mercados
from . import eventos, versiones
from .analisis import VENTANA_HORAS
from .errores import ErrorAccion

CLAVES_CALIDAD = ("leg_min_prob", "ticket_min_prob", "min_lift", "max_legs", "max_por_dia")


def estrategias() -> list[dict]:
    cfg = config.tickets()
    comunes = {k: cfg[k] for k in CLAVES_CALIDAD if k in cfg}
    return [{**comunes, "orden": "prob", "mercados": None, **e} for e in cfg["estrategias"]]


def armar(candidatos: list[dict], estrategia: dict, partidos_usados: set) -> list[dict]:
    """Elige las jugadas de UN ticket, o [] si no hay ninguno que lo merezca.

    candidatos: [{"id", "partido_id", "mercado", "prob", "lift", ...}]."""
    pool = []
    for p in candidatos:
        if p["partido_id"] in partidos_usados or p["prob"] < estrategia["leg_min_prob"]:
            continue
        if estrategia["mercados"] is not None and p["mercado"] not in estrategia["mercados"]:
            continue
        if estrategia["min_lift"] > 0 and (p["lift"] is None or p["lift"] < estrategia["min_lift"]):
            continue
        pool.append(p)
    orden = (lambda p: (p["lift"] or 0, p["prob"])) if estrategia["orden"] == "lift" else (lambda p: (p["prob"], p["lift"] or 0))
    pool.sort(key=orden, reverse=True)
    jugadas, en_ticket, prob = [], set(), 1.0
    for p in pool:
        if len(jugadas) == estrategia["max_legs"]:
            break
        if p["partido_id"] in en_ticket or prob * p["prob"] < estrategia["ticket_min_prob"]:
            continue
        jugadas.append(p)
        en_ticket.add(p["partido_id"])
        prob *= p["prob"]
    return jugadas


def _firma(jugadas) -> frozenset:
    return frozenset((j["partido_id"], j["mercado"], j["seleccion"], float(j["linea"])) for j in jugadas)


def generar() -> list[int]:
    """Arma los tickets del día de cada estrategia que todavía no tenga los suyos."""
    cfg = config.tickets()
    ahora = reloj.ahora()
    dia = reloj.hoy_local().isoformat()
    creados = []
    with tx() as c:
        version = versiones.actual(c)
        candidatos = filas(c, """
            SELECT x.id, x.partido_id, x.mercado, x.seleccion, x.linea, x.prob, x.base, x.lift
            FROM pronosticos x JOIN partidos p ON p.id=x.partido_id
            WHERE x.estado='pasa' AND p.estado='NS' AND p.fecha_utc>? AND p.fecha_utc<=?""",
                           (reloj.iso(ahora + timedelta(minutes=cfg.get("minutos_antes", 15))),
                            reloj.iso(ahora + timedelta(hours=VENTANA_HORAS))))
        vistos = set()
        for t in filas(c, "SELECT id FROM tickets WHERE dia=? AND estado!='anulado'", (dia,)):
            vistos.add(_firma(filas(c, "SELECT * FROM ticket_items WHERE ticket_id=?", (t["id"],))))
        for e in estrategias():
            hechos = fila(c, "SELECT COUNT(*) AS n FROM tickets WHERE estrategia=? AND dia=? AND estado!='anulado'",
                          (e["id"], dia))["n"]
            usados = {r["partido_id"] for r in filas(c, """SELECT ti.partido_id FROM ticket_items ti
                                                          JOIN tickets t ON t.id=ti.ticket_id
                                                          WHERE t.estrategia=? AND t.estado!='anulado'""", (e["id"],))}
            while hechos < e["max_por_dia"]:
                jugadas = armar(candidatos, e, usados)
                if not jugadas:
                    break
                usados |= {j["partido_id"] for j in jugadas}
                if _firma(jugadas) in vistos:
                    continue  # otra estrategia ya armó exactamente este ticket hoy
                vistos.add(_firma(jugadas))
                prob = 1.0
                for j in jugadas:
                    prob *= j["prob"]
                tid = c.execute("INSERT INTO tickets(estrategia, dia, prob, estado, version_filtros, creado_en) VALUES(?,?,?,?,?,?)",
                                (e["id"], dia, round(prob, 4), "abierto", version, reloj.iso())).lastrowid
                for j in jugadas:
                    c.execute("""INSERT INTO ticket_items(ticket_id, pronostico_id, partido_id, mercado, seleccion, linea, prob, base)
                                 VALUES(?,?,?,?,?,?,?,?)""",
                              (tid, j["id"], j["partido_id"], j["mercado"], j["seleccion"], j["linea"], j["prob"], j["base"]))
                eventos.registrar(c, "ticket_creado",
                                  f"Ticket #{tid} ({e['nombre']}): {len(jugadas)} jugada{'s' if len(jugadas) > 1 else ''}, "
                                  f"probabilidad {prob:.0%}")
                creados.append(tid)
                hechos += 1
    return creados


def anular(ticket_id: int, motivo: str) -> None:
    motivo = (motivo or "").strip()
    if len(motivo) < 3:
        raise ErrorAccion("Escribe el motivo de la anulación.")
    with tx() as c:
        t = fila(c, "SELECT * FROM tickets WHERE id=?", (ticket_id,))
        if not t:
            raise ErrorAccion(f"El ticket #{ticket_id} no existe.")
        if t["estado"] == "anulado":
            raise ErrorAccion("Ese ticket ya está anulado.")
        c.execute("UPDATE tickets SET estado='anulado', anulado_motivo=? WHERE id=?", (motivo, ticket_id))
        eventos.registrar(c, "anulacion", f"Ticket #{ticket_id} anulado: {motivo}")


def listar(limite: int = 1000) -> list[dict]:
    nombres = {e["id"]: e["nombre"] for e in estrategias()}
    with tx() as c:
        ts = filas(c, "SELECT * FROM tickets ORDER BY id DESC LIMIT ?", (limite,))
        for t in ts:
            t["nombre_estrategia"] = nombres.get(t["estrategia"], t["estrategia"])
            items = filas(c, """SELECT ti.*, p.local, p.visitante, p.fecha_utc, p.estado AS estado_partido,
                                       p.goles_local, p.goles_visitante, co.nombre AS competicion
                                FROM ticket_items ti JOIN partidos p ON p.id=ti.partido_id
                                LEFT JOIN competiciones co ON co.id=p.competicion_id WHERE ti.ticket_id=? ORDER BY p.fecha_utc""",
                          (t["id"],))
            for it in items:
                it["descripcion"] = mercados.descripcion(it["mercado"], it["seleccion"], it["linea"], it["local"], it["visitante"])
            t["items"] = items
    return ts
