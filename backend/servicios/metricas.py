"""Métricas para saber si la web funciona: ROI, acierto, CLV y calibración."""
from collections import defaultdict

from ..db import fila, filas, tx
from ..motor import mercados
from . import boletos

TRAMOS = [0.50, 0.55, 0.60, 0.65, 0.70, 0.75, 1.01]


def _agrupar_boletos(lista: list[dict], clave) -> list[dict]:
    grupos = defaultdict(lambda: {"n": 0, "ganados": 0, "perdidos": 0, "apostado": 0.0, "ganancia": 0.0})
    for b in lista:
        g = grupos[clave(b)]
        g["n"] += 1
        g["ganados"] += b["estado"] == "ganado"
        g["perdidos"] += b["estado"] == "perdido"
        g["apostado"] += b["stake"]
        g["ganancia"] += b["ganancia"]
    salida = []
    for nombre, g in sorted(grupos.items(), key=lambda kv: -kv[1]["n"]):
        decididos = g["ganados"] + g["perdidos"]
        salida.append({"nombre": nombre, **g, "apostado": round(g["apostado"], 2), "ganancia": round(g["ganancia"], 2),
                       "acierto": g["ganados"] / decididos if decididos else None,
                       "roi": g["ganancia"] / g["apostado"] if g["apostado"] else None})
    return salida


def _rendimiento_selecciones(lista: list[dict]) -> dict:
    """Rendimiento apostando 1 unidad a cada selección (aunque no la hayas jugado)."""
    validas = [s for s in lista if s["resultado"] in ("gana", "pierde", "devuelve") and s["cuota"]]
    beneficio = sum((s["cuota"] - 1) if s["resultado"] == "gana" else (-1 if s["resultado"] == "pierde" else 0) for s in validas)
    decididas = [s for s in validas if s["resultado"] != "devuelve"]
    return {
        "n": len(validas),
        "acierto": sum(s["resultado"] == "gana" for s in decididas) / len(decididas) if decididas else None,
        "prob_media": sum(s["prob"] for s in decididas) / len(decididas) if decididas else None,
        "roi": beneficio / len(validas) if validas else None,
    }


def calcular() -> dict:
    with tx() as c:
        est = boletos.estado_apostador(c)
        tid = est["temporada"]["id"]
        lista = filas(c, "SELECT * FROM boletos WHERE temporada_id=? AND estado!='anulado'", (tid,))
        liquidados = [b for b in lista if b["estado"] in boletos.LIQUIDADOS]
        items = filas(c, """SELECT bi.*, b.estado AS estado_boleto, b.tipo, b.stake, b.ganancia, co.nombre AS competicion
                            FROM boleto_items bi JOIN boletos b ON b.id=bi.boleto_id JOIN partidos p ON p.id=bi.partido_id
                            LEFT JOIN competiciones co ON co.id=p.competicion_id
                            WHERE b.temporada_id=? AND b.estado!='anulado'""", (tid,))
        sels = filas(c, """SELECT s.estado, s.prob, s.cuota, s.resultado, s.mercado FROM selecciones s
                           WHERE s.resultado IS NOT NULL AND s.estado IN ('pasa','casi','sospechosa')""")
        movimientos = filas(c, "SELECT fecha, saldo FROM bankroll_mov WHERE temporada_id=? ORDER BY id", (tid,))
        anulados = fila(c, "SELECT COUNT(*) AS n FROM boletos WHERE temporada_id=? AND estado='anulado'", (tid,))["n"]

    apostado = sum(b["stake"] for b in liquidados)
    ganancia = sum(b["ganancia"] for b in liquidados)
    ganados = sum(b["estado"] == "ganado" for b in liquidados)
    perdidos = sum(b["estado"] == "perdido" for b in liquidados)
    con_cierre = [it for it in items if it["cuota_cierre"]]
    clv = sum(it["cuota_tomada"] / it["cuota_cierre"] - 1 for it in con_cierre) / len(con_cierre) if con_cierre else None

    calibracion = []
    pasan = [s for s in sels if s["estado"] == "pasa" and s["resultado"] in ("gana", "pierde")]
    for desde, hasta in zip(TRAMOS, TRAMOS[1:]):
        tramo = [s for s in pasan if desde <= s["prob"] < hasta]
        calibracion.append({
            "tramo": f"{desde:.0%}–{min(hasta, 1):.0%}" if hasta <= 1 else f"{desde:.0%} o más",
            "n": len(tramo),
            "prob_media": sum(s["prob"] for s in tramo) / len(tramo) if tramo else None,
            "acierto": sum(s["resultado"] == "gana" for s in tramo) / len(tramo) if tramo else None,
        })

    simples_items = {it["boleto_id"]: it for it in items if it["tipo"] == "simple"}
    simples = [b for b in liquidados if b["id"] in simples_items]

    serie = {}
    for m in movimientos:
        serie[m["fecha"][:10]] = m["saldo"]

    return {
        "temporada": est["temporada"],
        "resumen": {
            "boletos": len(lista), "liquidados": len(liquidados), "abiertos": len(lista) - len(liquidados),
            "ganados": ganados, "perdidos": perdidos, "anulados": anulados,
            "apostado": round(apostado, 2), "ganancia": round(ganancia, 2),
            "roi": ganancia / apostado if apostado else None,
            "acierto": ganados / (ganados + perdidos) if ganados + perdidos else None,
            "clv": clv, "clv_n": len(con_cierre), "saldo": est["saldo"], "capital": est["capital"],
        },
        "calibracion": calibracion,
        "por_competicion": _agrupar_boletos(simples, lambda b: simples_items[b["id"]]["competicion"] or "?"),
        "por_mercado": _agrupar_boletos(simples, lambda b: mercados.NOMBRE_MERCADO.get(simples_items[b["id"]]["mercado"], "?")),
        "por_tipo": _agrupar_boletos(liquidados, lambda b: "Simple" if b["tipo"] == "simple" else "Doble"),
        "filtros": {
            "pasan": _rendimiento_selecciones([s for s in sels if s["estado"] == "pasa"]),
            "casi": _rendimiento_selecciones([s for s in sels if s["estado"] == "casi"]),
            "sospechosas": _rendimiento_selecciones([s for s in sels if s["estado"] == "sospechosa"]),
        },
        "serie": [{"fecha": k, "saldo": v} for k, v in serie.items()],
    }
