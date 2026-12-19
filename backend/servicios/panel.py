"""Contenido de la pantalla principal: lo que pasa los filtros, ordenado por probabilidad."""
from datetime import timedelta

from .. import config, reloj
from ..db import filas, tx
from ..motor import mercados
from ..motor import stake as mstake
from . import boletos
from .analisis import VENTANA_HORAS


def _tarjeta(s: dict, apostadas: dict) -> dict:
    return {
        "id": s["id"], "partido_id": s["partido_id"], "competicion": s["competicion"], "fecha_utc": s["fecha_utc"],
        "local": s["local"], "visitante": s["visitante"], "alineacion": bool(s["alineacion_confirmada"]),
        "mercado": s["mercado"],
        "descripcion": mercados.descripcion(s["mercado"], s["seleccion"], s["linea"], s["local"], s["visitante"]),
        "prob": s["prob"], "cuota": s["cuota"], "casa": s["casa"], "cuota_justa": s["cuota_justa"],
        "ventaja": s["ventaja"], "puntuacion": s["puntuacion"], "motivo": s["motivo"],
        "boleto_id": apostadas.get(s["id"]),
    }


def construir() -> dict:
    cfg = config.bankroll()
    ahora = reloj.ahora()
    desde, hasta = reloj.iso(ahora), reloj.iso(ahora + timedelta(hours=VENTANA_HORAS))
    with tx() as c:
        est = boletos.estado_apostador(c)
        filas_sel = filas(c, """
            SELECT s.*, p.local, p.visitante, p.fecha_utc, p.alineacion_confirmada, co.nombre AS competicion
            FROM selecciones s JOIN partidos p ON p.id=s.partido_id JOIN competiciones co ON co.id=p.competicion_id
            WHERE co.activa=1 AND p.estado='NS' AND p.fecha_utc>? AND p.fecha_utc<=?""", (desde, hasta))
        apostadas = {r["seleccion_id"]: r["boleto_id"] for r in filas(c, """
            SELECT bi.seleccion_id, bi.boleto_id FROM boleto_items bi JOIN boletos b ON b.id=bi.boleto_id
            WHERE b.estado!='anulado'""")}
        veredictos = filas(c, """SELECT a.veredicto, a.motivo FROM analisis a JOIN partidos p ON p.id=a.partido_id
                                 JOIN competiciones co ON co.id=p.competicion_id
                                 WHERE co.activa=1 AND p.estado='NS' AND p.fecha_utc>? AND p.fecha_utc<=?""", (desde, hasta))

    simples = []
    for s in sorted((s for s in filas_sel if s["estado"] == "pasa" and not s["combinable"]), key=lambda s: s["prob"], reverse=True):
        t = _tarjeta(s, apostadas)
        t["stake"] = mstake.stake(s["p_gana"], s["p_devuelve"], s["cuota"], est["capital"], cfg, "simple", est["reduccion"])
        simples.append(t)

    doble = None
    combinables = sorted((s for s in filas_sel if s["estado"] == "pasa" and s["combinable"] and s["id"] not in apostadas),
                         key=lambda s: s["prob"], reverse=True)
    for i, a in enumerate(combinables):
        b = next((x for x in combinables[i + 1:] if x["partido_id"] != a["partido_id"]), None)
        if b:
            pg, pd, cu = mstake.combinar([(a["p_gana"], a["p_devuelve"], a["cuota"]), (b["p_gana"], b["p_devuelve"], b["cuota"])])
            doble = {"selecciones": [_tarjeta(a, apostadas), _tarjeta(b, apostadas)], "prob": round(pg, 4),
                     "cuota": round(cu, 3), "stake": mstake.stake(pg, pd, cu, est["capital"], cfg, "doble", est["reduccion"])}
            break

    en_doble = {s["id"] for s in (doble["selecciones"] if doble else [])}
    esperando_pareja = [_tarjeta(s, apostadas) for s in combinables if s["id"] not in en_doble]
    sin_cuota = [_tarjeta(s, apostadas) for s in sorted((s for s in filas_sel if s["estado"] == "sin_cuota"),
                                                       key=lambda s: s["prob"], reverse=True)[:8]]
    resumen = {
        "partidos": len(veredictos),
        "pasan": sum(1 for v in veredictos if v["veredicto"] == "pasa"),
        "casi": sum(1 for v in veredictos if v["veredicto"] == "casi"),
        "no": sum(1 for v in veredictos if v["veredicto"] == "no"),
        "trampa": sum(1 for v in veredictos if "trampa" in (v["motivo"] or "")),
        "sospechosas": sum(1 for s in filas_sel if s["estado"] == "sospechosa"),
    }
    return {"simples": simples, "doble": doble, "esperando_pareja": esperando_pareja,
            "sin_cuota": sin_cuota, "resumen": resumen}
