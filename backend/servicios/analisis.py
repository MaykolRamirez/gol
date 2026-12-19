"""Analiza los partidos de las próximas 24 horas y guarda el veredicto de cada uno."""
from collections import defaultdict
from datetime import timedelta

from .. import config, reloj
from ..db import filas, tx
from ..motor.filtros import evaluar_partido
from ..motor.fuerzas import Modelo, ModeloConjunto
from . import versiones

VENTANA_HORAS = 24


def cuotas_actuales(c, partido_id: int) -> dict:
    """Última cuota de cada casa para cada selección: {clave: [(casa, cuota, fuente)]}."""
    salida = defaultdict(list)
    for r in filas(c, """SELECT mercado, seleccion, linea, casa, cuota, fuente FROM cuotas WHERE id IN (
                           SELECT MAX(id) FROM cuotas WHERE partido_id=? GROUP BY mercado, seleccion, linea, casa)""", (partido_id,)):
        salida[(r["mercado"], r["seleccion"], float(r["linea"]))].append((r["casa"], r["cuota"], r["fuente"]))
    return salida


def cuotas_apertura(c, partido_id: int) -> dict:
    """Primera cuota registrada (promedio de casas) para detectar caídas raras."""
    acumulado = defaultdict(list)
    for r in filas(c, """SELECT mercado, seleccion, linea, cuota FROM cuotas WHERE id IN (
                           SELECT MIN(id) FROM cuotas WHERE partido_id=? AND fuente!='manual'
                           GROUP BY mercado, seleccion, linea, casa)""", (partido_id,)):
        acumulado[(r["mercado"], r["seleccion"], float(r["linea"]))].append(r["cuota"])
    return {k: sum(v) / len(v) for k, v in acumulado.items()}


GRUPOS_COPA = ("clubes", "selecciones")


def _modelo(c, comp: dict, cfg: dict):
    vida, suavizado = cfg["modelo"]["vida_media_dias"], cfg["modelo"]["suavizado"]
    if comp.get("grupo") in GRUPOS_COPA:
        # Copas: cada equipo juega pocos partidos, así que se suman todos sus partidos guardados (liga incluida).
        # Solo partidos de la temporada actual: es lo único que se descarga de cada competición.
        jugados = filas(c, """SELECT competicion_id, local_id, visitante_id, goles_local, goles_visitante, fecha_utc
                              FROM partidos WHERE estado IN ('FT','AET','PEN') AND goles_local IS NOT NULL
                                AND goles_visitante IS NOT NULL AND fecha_utc<?""", (reloj.iso(),))
        return ModeloConjunto(jugados, reloj.ahora(), vida, suavizado, competicion_id=comp["id"],
                              peso_otras=cfg["modelo"].get("peso_otras_competiciones", 0.6))
    jugados = filas(c, """SELECT local_id, visitante_id, goles_local, goles_visitante, fecha_utc FROM partidos
                          WHERE competicion_id=? AND estado IN ('FT','AET','PEN') AND goles_local IS NOT NULL
                            AND goles_visitante IS NOT NULL AND fecha_utc<?""", (comp["id"], reloj.iso()))
    return Modelo(jugados, reloj.ahora(), vida, suavizado)


def _guardar(c, partido_id: int, veredicto: dict, selecciones: list[dict], lambdas, version) -> None:
    momento = reloj.iso()
    c.execute("""INSERT INTO analisis(partido_id, fecha, veredicto, capa, motivo, lambda_local, lambda_visitante, version_filtros)
                 VALUES(?,?,?,?,?,?,?,?)
                 ON CONFLICT(partido_id) DO UPDATE SET fecha=excluded.fecha, veredicto=excluded.veredicto, capa=excluded.capa,
                   motivo=excluded.motivo, lambda_local=excluded.lambda_local, lambda_visitante=excluded.lambda_visitante,
                   version_filtros=excluded.version_filtros""",
              (partido_id, momento, veredicto["veredicto"], veredicto["capa"], veredicto["motivo"], lambdas[0], lambdas[1], version))
    # Lo que ya no se evaluó (por ejemplo, el partido cayó en la capa 1) queda como "no pasa".
    c.execute("UPDATE selecciones SET estado='no', capa=?, motivo=?, actualizada_en=? WHERE partido_id=?",
              (veredicto["capa"], veredicto["motivo"], momento, partido_id))
    for s in selecciones:
        c.execute("""INSERT INTO selecciones(partido_id, mercado, seleccion, linea, prob, p_gana, p_devuelve, cuota, casa, n_casas,
                       cuota_justa, ventaja, puntuacion, estado, capa, motivo, combinable, version_filtros, actualizada_en,
                       prob_mercado)
                     VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                     ON CONFLICT(partido_id, mercado, seleccion, linea) DO UPDATE SET prob=excluded.prob, p_gana=excluded.p_gana,
                       p_devuelve=excluded.p_devuelve, cuota=excluded.cuota, casa=excluded.casa, n_casas=excluded.n_casas,
                       cuota_justa=excluded.cuota_justa, ventaja=excluded.ventaja, puntuacion=excluded.puntuacion,
                       estado=excluded.estado, capa=excluded.capa, motivo=excluded.motivo, combinable=excluded.combinable,
                       version_filtros=excluded.version_filtros, actualizada_en=excluded.actualizada_en,
                       prob_mercado=excluded.prob_mercado""",
                  (partido_id, s["mercado"], s["seleccion"], s["linea"], s["prob"], s["p_gana"], s["p_devuelve"], s["cuota"],
                   s["casa"], s["n_casas"], s["cuota_justa"], s["ventaja"], s["puntuacion"], s["estado"], s["capa"],
                   s["motivo"], s["combinable"], version, momento, s.get("prob_mercado")))


def analizar(partido_ids: list[int] | None = None) -> int:
    cfg = config.filtros()
    ahora = reloj.ahora()
    with tx() as c:
        version = versiones.actual(c)
        comps = {r["id"]: r for r in filas(c, "SELECT * FROM competiciones WHERE activa=1")}
        if partido_ids:
            marcas = ",".join("?" * len(partido_ids))
            proximos = filas(c, f"SELECT * FROM partidos WHERE id IN ({marcas}) AND estado='NS' AND fecha_utc>?",
                             (*partido_ids, reloj.iso(ahora)))
        else:
            proximos = filas(c, "SELECT * FROM partidos WHERE estado='NS' AND fecha_utc>? AND fecha_utc<=?",
                             (reloj.iso(ahora), reloj.iso(ahora + timedelta(hours=VENTANA_HORAS))))
        proximos = [p for p in proximos if p["competicion_id"] in comps]
        modelos = {}
        for p in proximos:
            cid = p["competicion_id"]
            if cid not in modelos:
                modelos[cid] = _modelo(c, comps[cid], cfg)
            veredicto, selecciones, lambdas = evaluar_partido(
                p, comps[cid], modelos[cid], cuotas_actuales(c, p["id"]), cuotas_apertura(c, p["id"]),
                bool(p["alineacion_confirmada"]), cfg)
            _guardar(c, p["id"], veredicto, selecciones, lambdas, version)
    return len(proximos)
