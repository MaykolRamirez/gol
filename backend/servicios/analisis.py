"""Analiza los partidos de las próximas 24 horas y guarda el veredicto y los pronósticos de cada uno."""
import json
from datetime import timedelta

from .. import config, reloj
from ..db import filas, tx
from ..motor.bases import frecuencias
from ..motor.conteo import ModeloConteo
from ..motor.filtros import evaluar_partido
from ..motor.fuerzas import Modelo, ModeloConjunto
from ..motor.mercados import ESTADISTICAS
from . import versiones

VENTANA_HORAS = 24
GRUPOS_COPA = ("clubes", "selecciones")
JUGADOS = "estado IN ('FT','AET','PEN') AND goles_local IS NOT NULL AND goles_visitante IS NOT NULL"


def _modelo_goles(c, comp: dict, cfg: dict):
    vida, suavizado = cfg["modelo"]["vida_media_dias"], cfg["modelo"]["suavizado"]
    if comp.get("grupo") in GRUPOS_COPA:
        # Copas: cada equipo juega pocos partidos, así que se suman todos sus partidos guardados (liga incluida).
        jugados = filas(c, f"""SELECT competicion_id, local_id, visitante_id, goles_local, goles_visitante, fecha_utc
                               FROM partidos WHERE {JUGADOS} AND fecha_utc<?""", (reloj.iso(),))
        return ModeloConjunto(jugados, reloj.ahora(), vida, suavizado, competicion_id=comp["id"],
                              peso_otras=cfg["modelo"].get("peso_otras_competiciones", 0.6))
    jugados = filas(c, f"""SELECT local_id, visitante_id, goles_local, goles_visitante, fecha_utc FROM partidos
                           WHERE competicion_id=? AND {JUGADOS} AND fecha_utc<?""", (comp["id"], reloj.iso()))
    return Modelo(jugados, reloj.ahora(), vida, suavizado)


def _medias_goles(modelo) -> tuple[float, float]:
    if isinstance(modelo, ModeloConjunto):
        return modelo.media * modelo.factor_local, modelo.media * modelo.factor_visit
    return modelo.media_local, modelo.media_visitante


def _datos_liga(c, comp: dict, cfg: dict):
    """Modelos de conteo y frecuencias de la liga (temporada actual)."""
    jugados = filas(c, """SELECT p.local_id, p.visitante_id, p.fecha_utc, p.goles_local, p.goles_visitante, e.*
                           FROM partidos p LEFT JOIN estadisticas e ON e.partido_id=p.id
                           WHERE p.competicion_id=? AND p.estado IN ('FT','AET','PEN') AND p.goles_local IS NOT NULL
                             AND p.goles_visitante IS NOT NULL AND p.fecha_utc<?""",
                       (comp["id"], reloj.iso()))
    modelos = {}
    totales = {}
    for mercado, (_, col_l, col_v) in ESTADISTICAS.items():
        datos = [{"local_id": p["local_id"], "visitante_id": p["visitante_id"], "fecha_utc": p["fecha_utc"],
                  "x": p[col_l], "y": p[col_v]} for p in jugados if p[col_l] is not None and p[col_v] is not None]
        totales[mercado] = [d["x"] + d["y"] for d in datos]
        if datos:
            modelos[mercado] = ModeloConteo(datos, reloj.ahora(), cfg["modelo"]["vida_media_dias"],
                                            cfg["modelo"].get("suavizado_estadisticas", 4))
    marcadores = [(p["goles_local"], p["goles_visitante"]) for p in jugados]
    return modelos, marcadores, totales


def _guardar(c, partido_id: int, veredicto: dict, pronosticos: list[dict], esperados: dict, version) -> None:
    momento = reloj.iso()
    lam = esperados.get("GOLES", [None, None])
    c.execute("""INSERT INTO analisis(partido_id, fecha, veredicto, capa, motivo, lambda_local, lambda_visitante, version_filtros, esperados)
                 VALUES(?,?,?,?,?,?,?,?,?)
                 ON CONFLICT(partido_id) DO UPDATE SET fecha=excluded.fecha, veredicto=excluded.veredicto, capa=excluded.capa,
                   motivo=excluded.motivo, lambda_local=excluded.lambda_local, lambda_visitante=excluded.lambda_visitante,
                   version_filtros=excluded.version_filtros, esperados=excluded.esperados""",
              (partido_id, momento, veredicto["veredicto"], veredicto["capa"], veredicto["motivo"], lam[0], lam[1], version,
               json.dumps(esperados, separators=(",", ":"))))
    # Un pronóstico de una evaluación anterior que ya no llega al mínimo se borra (salvo si está en un ticket).
    claves = {(p["mercado"], p["seleccion"], p["linea"]) for p in pronosticos}
    for viejo in filas(c, "SELECT id, mercado, seleccion, linea FROM pronosticos WHERE partido_id=?", (partido_id,)):
        if (viejo["mercado"], viejo["seleccion"], float(viejo["linea"])) not in claves:
            en_ticket = c.execute("SELECT 1 FROM ticket_items WHERE pronostico_id=?", (viejo["id"],)).fetchone()
            if en_ticket:
                c.execute("UPDATE pronosticos SET estado='no', principal=0, motivo=? WHERE id=?",
                          ("ya no llega a la probabilidad mínima", viejo["id"]))
            else:
                c.execute("DELETE FROM pronosticos WHERE id=?", (viejo["id"],))
    for p in pronosticos:
        c.execute("""INSERT INTO pronosticos(partido_id, mercado, seleccion, linea, prob, base, lift, esperado, puntuacion, ok3,
                       estado, capa, motivo, principal, version_filtros, actualizado_en)
                     VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                     ON CONFLICT(partido_id, mercado, seleccion, linea) DO UPDATE SET prob=excluded.prob, base=excluded.base,
                       lift=excluded.lift, esperado=excluded.esperado, puntuacion=excluded.puntuacion, ok3=excluded.ok3,
                       estado=excluded.estado, capa=excluded.capa, motivo=excluded.motivo, principal=excluded.principal,
                       version_filtros=excluded.version_filtros, actualizado_en=excluded.actualizado_en""",
                  (partido_id, p["mercado"], p["seleccion"], p["linea"], p["prob"], p["base"], p["lift"], p["esperado"],
                   p["puntuacion"], p["ok3"], p["estado"], p["capa"], p["motivo"], p["principal"], version, momento))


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
        por_liga = {}
        for p in proximos:
            cid = p["competicion_id"]
            if cid not in por_liga:
                modelo = _modelo_goles(c, comps[cid], cfg)
                modelos, marcadores, totales = _datos_liga(c, comps[cid], cfg)
                bases = frecuencias(marcadores, totales, cfg["lineas"], cfg["frecuencia_liga_min_partidos"],
                                    _medias_goles(modelo), modelos)
                por_liga[cid] = (modelo, modelos, bases)
            modelo, modelos, bases = por_liga[cid]
            veredicto, pronosticos, esperados = evaluar_partido(
                p, comps[cid], modelo, modelos, bases, bool(p["alineacion_confirmada"]), cfg)
            _guardar(c, p["id"], veredicto, pronosticos, esperados, version)
    return len(proximos)
