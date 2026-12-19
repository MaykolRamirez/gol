"""Contenido de la pantalla principal: los pronósticos que pasan los filtros y los tickets de hoy."""
import json
from datetime import timedelta

from .. import reloj
from ..db import filas, tx
from ..motor import mercados
from .analisis import VENTANA_HORAS
from .tickets import listar as listar_tickets


def tarjeta(p: dict) -> dict:
    return {
        "id": p["id"], "partido_id": p["partido_id"], "competicion": p["competicion"], "fecha_utc": p["fecha_utc"],
        "local": p["local"], "visitante": p["visitante"], "alineacion": bool(p["alineacion_confirmada"]),
        "mercado": p["mercado"], "nombre_mercado": mercados.NOMBRE_MERCADO.get(p["mercado"], p["mercado"]),
        "descripcion": mercados.descripcion(p["mercado"], p["seleccion"], p["linea"], p["local"], p["visitante"]),
        "prob": p["prob"], "base": p["base"], "lift": p["lift"], "esperado": p["esperado"],
        "puntuacion": p["puntuacion"], "motivo": p["motivo"], "principal": bool(p["principal"]),
    }


def construir() -> dict:
    ahora = reloj.ahora()
    desde, hasta = reloj.iso(ahora), reloj.iso(ahora + timedelta(hours=VENTANA_HORAS))
    with tx() as c:
        pasan = filas(c, """
            SELECT x.*, p.local, p.visitante, p.fecha_utc, p.alineacion_confirmada, co.nombre AS competicion
            FROM pronosticos x JOIN partidos p ON p.id=x.partido_id JOIN competiciones co ON co.id=p.competicion_id
            WHERE co.activa=1 AND p.estado='NS' AND p.fecha_utc>? AND p.fecha_utc<=? AND x.estado='pasa'""", (desde, hasta))
        veredictos = filas(c, """SELECT a.veredicto FROM analisis a JOIN partidos p ON p.id=a.partido_id
                                 JOIN competiciones co ON co.id=p.competicion_id
                                 WHERE co.activa=1 AND p.estado='NS' AND p.fecha_utc>? AND p.fecha_utc<=?""", (desde, hasta))
    orden = lambda p: (p["puntuacion"], p["prob"])  # noqa: E731
    principales = [tarjeta(p) for p in sorted((p for p in pasan if p["principal"]), key=orden, reverse=True)]
    otros = [tarjeta(p) for p in sorted((p for p in pasan if not p["principal"]), key=orden, reverse=True)]
    dia = reloj.hoy_local().isoformat()
    tickets = [t for t in listar_tickets(200) if t["dia"] == dia or t["estado"] == "abierto"]
    return {
        "principales": principales,
        "otros": otros,
        "tickets": tickets,
        "resumen": {
            "partidos": len(veredictos),
            "pasan": sum(v["veredicto"] == "pasa" for v in veredictos),
            "casi": sum(v["veredicto"] == "casi" for v in veredictos),
            "no": sum(v["veredicto"] == "no" for v in veredictos),
            "pronosticos": len(pasan),
        },
    }


def esperados(texto: str | None) -> dict:
    try:
        return json.loads(texto) if texto else {}
    except ValueError:
        return {}
