"""Métricas para saber si la estadística predice, sin cuotas ni dinero.

- Acierto real frente a la probabilidad anunciada (calibración).
- Acierto real frente a la frecuencia de la liga (base): lo que el modelo sabe de más.
- Brier: error cuadrático medio de las probabilidades (0 = perfecto). Se compara con el Brier de
  usar siempre la frecuencia de la liga: "mejora" > 0 significa que el modelo predice mejor que
  "lo de siempre".
- Variantes en sombra: otras configuraciones evaluadas sobre los mismos pronósticos guardados.
- Tickets por estrategia: acertados frente a la probabilidad que anunciaban.
"""
from collections import defaultdict
from datetime import date

from .. import config
from ..db import filas, tx
from ..motor import mercados
from . import tickets as stickets

TRAMOS = [0.55, 0.60, 0.65, 0.70, 0.75, 0.80, 0.85, 1.01]
MUESTRA_MINIMA = 200


def resumen(lista: list[dict]) -> dict:
    """lista: pronósticos resueltos (gana/pierde) con prob y base."""
    n = len(lista)
    if not n:
        return {"n": 0, "acierto": None, "prob_media": None, "base_media": None, "lift_medio": None,
                "brier": None, "brier_base": None, "mejora": None}
    acierto = sum(p["resultado"] == "gana" for p in lista) / n
    con_base = [p for p in lista if p["base"] is not None]
    brier = sum((p["prob"] - (p["resultado"] == "gana")) ** 2 for p in lista) / n
    brier_base = (sum((p["base"] - (p["resultado"] == "gana")) ** 2 for p in con_base) / len(con_base)) if con_base else None
    brier_mod_base = (sum((p["prob"] - (p["resultado"] == "gana")) ** 2 for p in con_base) / len(con_base)) if con_base else None
    return {
        "n": n,
        "acierto": acierto,
        "prob_media": sum(p["prob"] for p in lista) / n,
        "base_media": sum(p["base"] for p in con_base) / len(con_base) if con_base else None,
        "lift_medio": sum(p["lift"] for p in con_base) / len(con_base) if con_base else None,
        "brier": brier,
        "brier_base": brier_base,
        "mejora": (1 - brier_mod_base / brier_base) if brier_base else None,
    }


def _agrupar(lista: list[dict], clave) -> list[dict]:
    grupos = defaultdict(list)
    for p in lista:
        grupos[clave(p)].append(p)
    return [{"nombre": k, **resumen(v)} for k, v in sorted(grupos.items(), key=lambda kv: -len(kv[1]))]


def cumple_variante(p: dict, v: dict, base: dict) -> bool:
    """¿Este pronóstico guardado habría pasado con la variante v? Lo que falte se toma de base (filtros.json)."""
    c2, c4 = base["capa2"], base["capa4"]
    prob_min, prob_max = v.get("prob_min", c2["prob_min"]), v.get("prob_max", c2["prob_max"])
    lift_min, punt_min = v.get("lift_min", c2["lift_min"]), v.get("puntuacion_min", c4["puntuacion_min"])
    if not prob_min <= p["prob"] <= prob_max:
        return False
    if p["lift"] is None or p["lift"] < lift_min:
        return False
    if not v.get("ignorar_capa3") and not p["ok3"]:
        return False
    if (p["puntuacion"] or 0) < punt_min:
        return False
    return v.get("mercados") is None or p["mercado"] in v["mercados"]


def calibracion(lista: list[dict]) -> list[dict]:
    salida = []
    for desde, hasta in zip(TRAMOS, TRAMOS[1:]):
        tramo = [p for p in lista if desde <= p["prob"] < hasta]
        salida.append({
            "tramo": f"{desde:.0%}–{hasta:.0%}" if hasta <= 1 else f"{desde:.0%} o más",
            "n": len(tramo),
            "prob_media": sum(p["prob"] for p in tramo) / len(tramo) if tramo else None,
            "base_media": (sum(p["base"] for p in tramo if p["base"] is not None)
                           / max(1, sum(p["base"] is not None for p in tramo))) if tramo else None,
            "acierto": sum(p["resultado"] == "gana" for p in tramo) / len(tramo) if tramo else None,
        })
    return salida


def _semana(iso: str) -> str:
    a, s, _ = date.fromisoformat(iso[:10]).isocalendar()
    return f"{a}-S{s:02d}"


def _tickets() -> list[dict]:
    nombres = {e["id"]: e for e in stickets.estrategias()}
    with tx() as c:
        ts = filas(c, "SELECT * FROM tickets WHERE estado!='anulado'")
        piernas = filas(c, "SELECT ticket_id, COUNT(*) AS n FROM ticket_items GROUP BY ticket_id")
    n_piernas = {r["ticket_id"]: r["n"] for r in piernas}
    salida = []
    for eid in list(nombres) + sorted({t["estrategia"] for t in ts} - set(nombres)):
        propios = [t for t in ts if t["estrategia"] == eid]
        resueltos = [t for t in propios if t["estado"] in ("acertado", "fallado")]
        salida.append({
            "id": eid, "nombre": nombres.get(eid, {}).get("nombre", eid),
            "descripcion": nombres.get(eid, {}).get("descripcion", ""),
            "total": len(propios), "abiertos": sum(t["estado"] == "abierto" for t in propios),
            "resueltos": len(resueltos), "acertados": sum(t["estado"] == "acertado" for t in resueltos),
            "acierto": sum(t["estado"] == "acertado" for t in resueltos) / len(resueltos) if resueltos else None,
            "prob_media": sum(t["prob"] for t in resueltos) / len(resueltos) if resueltos else None,
            "jugadas_media": sum(n_piernas.get(t["id"], 0) for t in propios) / len(propios) if propios else None,
        })
    return salida


def _archivo() -> dict:
    """Resumen de la Temporada 1 (con cuotas y bankroll virtual), que ya no cambia."""
    with tx() as c:
        bs = filas(c, "SELECT * FROM boletos WHERE estado!='anulado'")
    liquidados = [b for b in bs if b["estado"] in ("ganado", "perdido", "devuelto")]
    apostado = sum(b["stake"] for b in liquidados)
    ganancia = sum(b["ganancia"] for b in liquidados)
    ganados = sum(b["estado"] == "ganado" for b in liquidados)
    perdidos = sum(b["estado"] == "perdido" for b in liquidados)
    return {"boletos": len(bs), "ganados": ganados, "perdidos": perdidos, "apostado": round(apostado, 2),
            "ganancia": round(ganancia, 2), "roi": ganancia / apostado if apostado else None,
            "acierto": ganados / (ganados + perdidos) if ganados + perdidos else None}


def calcular() -> dict:
    cfg = config.filtros()
    with tx() as c:
        todos = filas(c, """SELECT x.*, p.fecha_utc, co.nombre AS competicion FROM pronosticos x
                            JOIN partidos p ON p.id=x.partido_id LEFT JOIN competiciones co ON co.id=p.competicion_id
                            WHERE x.resultado IN ('gana','pierde')""")
    pasan = [p for p in todos if p["estado"] == "pasa"]
    principales = [p for p in pasan if p["principal"]]
    nombre_mercado = lambda p: mercados.NOMBRE_MERCADO.get(p["mercado"], p["mercado"])  # noqa: E731

    variantes = [{"id": "oficial", "nombre": "Oficial (filtros.json)", "descripcion": "Lo que hoy pasa los filtros",
                  **resumen([p for p in todos if cumple_variante(p, {}, cfg)])}]
    for v in config.variantes():
        variantes.append({"id": v["id"], "nombre": v["nombre"], "descripcion": v.get("descripcion", ""),
                          **resumen([p for p in todos if cumple_variante(p, v, cfg)])})

    por_semana = _agrupar(pasan, lambda p: _semana(p["fecha_utc"]))
    por_semana.sort(key=lambda g: g["nombre"])
    return {
        "muestra_minima": MUESTRA_MINIMA,
        "resumen": resumen(pasan),
        "principales": resumen(principales),
        "grupos": [
            {"nombre": "Principales (Hoy)", **resumen(principales)},
            {"nombre": "Pasan todos los filtros", **resumen(pasan)},
            {"nombre": "Casi pasan", **resumen([p for p in todos if p["estado"] == "casi"])},
            {"nombre": "No pasan (guardados)", **resumen([p for p in todos if p["estado"] == "no"])},
        ],
        "por_mercado": _agrupar(pasan, nombre_mercado),
        "por_competicion": _agrupar(pasan, lambda p: p["competicion"] or "?"),
        "por_mercado_todos": _agrupar(todos, nombre_mercado),
        "calibracion": calibracion(pasan),
        "por_semana": por_semana,
        "variantes": variantes,
        "tickets": _tickets(),
        "archivo": _archivo(),
    }
