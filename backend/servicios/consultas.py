"""Lo que muestra cada pantalla de la web, armado desde la base de datos.

exportar.py guarda cada respuesta como un archivo JSON que publica GitHub Pages.
"""
import json
from datetime import datetime, timedelta, timezone

from .. import config, reloj
from ..db import fila, filas, leer_estado, tx
from ..motor import mercados
from . import analisis, versiones
from .panel import esperados

DIAS_NOVEDADES = 3
DIAS_FICHAS = 60


def estado() -> dict:
    hoy_utc = datetime.now(timezone.utc).date()
    with tx() as c:
        novedades = filas(c, "SELECT * FROM eventos WHERE fecha>? AND tipo IN ('ticket_creado','ticket_resuelto') "
                             "ORDER BY id DESC LIMIT 20",
                          (reloj.iso(reloj.ahora() - timedelta(days=DIAS_NOVEDADES)),))
        consumo = filas(c, "SELECT fuente, usadas FROM consumo_api WHERE fecha=?", (hoy_utc.isoformat(),))
        ultimo_ciclo = leer_estado(c, "ultimo_ciclo")
        avisos = json.loads(leer_estado(c, "ultimos_avisos", "[]") or "[]")
        version = versiones.actual(c)
        con_estadisticas = fila(c, "SELECT COUNT(*) AS n FROM estadisticas")["n"]
    return {
        "modo": config.MODO, "ahora": reloj.iso(), "zona_horaria": config.ZONA_HORARIA_UTC,
        "repositorio": config.REPOSITORIO, "fuente": config.FUENTE_PARTIDOS,
        "novedades": novedades, "ultimo_ciclo": ultimo_ciclo, "avisos": avisos, "consumo": consumo,
        "version_filtros": version, "version_nombre": config.filtros().get("version"),
        "partidos_con_estadisticas": con_estadisticas,
    }


def competiciones() -> list[dict]:
    ahora = reloj.ahora()
    desde = reloj.iso(reloj.inicio_dia_local())
    hasta = reloj.iso(ahora + timedelta(hours=analisis.VENTANA_HORAS))
    with tx() as c:
        comps = filas(c, "SELECT * FROM competiciones ORDER BY activa DESC, tipo DESC, grupo, nombre")
        partidos = filas(c, """SELECT p.id, p.competicion_id, p.local, p.visitante, p.fecha_utc, p.estado,
                                      p.goles_local, p.goles_visitante, a.veredicto, a.capa, a.motivo
                               FROM partidos p LEFT JOIN analisis a ON a.partido_id=p.id
                               WHERE p.fecha_utc>=? AND p.fecha_utc<=? ORDER BY p.fecha_utc""", (desde, hasta))
        con_stats = {r["competicion_id"]: r["n"] for r in filas(c, """
            SELECT p.competicion_id, COUNT(*) AS n FROM estadisticas e JOIN partidos p ON p.id=e.partido_id
            GROUP BY p.competicion_id""")}
    por_comp = {}
    for p in partidos:
        por_comp.setdefault(p["competicion_id"], []).append(p)
    for comp in comps:
        comp["partidos"] = por_comp.get(comp["id"], [])
        comp["partidos_con_estadisticas"] = con_stats.get(comp["id"], 0)
    return comps


def ids_con_ficha(dias: int = DIAS_FICHAS) -> list[int]:
    """Partidos que tienen ficha publicada: los analizados recientemente y los de algún ticket."""
    with tx() as c:
        return [r["id"] for r in filas(c, """
            SELECT id FROM partidos WHERE fecha_utc>=? AND id IN (SELECT partido_id FROM analisis)
            UNION SELECT partido_id FROM ticket_items""", (reloj.iso(reloj.ahora() - timedelta(days=dias)),))]


def partido(partido_id: int) -> dict | None:
    with tx() as c:
        p = fila(c, """SELECT p.*, co.nombre AS competicion, co.confianza, co.tipo FROM partidos p
                       LEFT JOIN competiciones co ON co.id=p.competicion_id WHERE p.id=?""", (partido_id,))
        if not p:
            return None
        a = fila(c, "SELECT * FROM analisis WHERE partido_id=?", (partido_id,))
        pron = filas(c, "SELECT * FROM pronosticos WHERE partido_id=? ORDER BY estado='pasa' DESC, puntuacion DESC", (partido_id,))
        stats = fila(c, "SELECT * FROM estadisticas WHERE partido_id=?", (partido_id,))
    for x in pron:
        x["descripcion"] = mercados.descripcion(x["mercado"], x["seleccion"], x["linea"], p["local"], p["visitante"])
        x["nombre_mercado"] = mercados.NOMBRE_MERCADO.get(x["mercado"], x["mercado"])
    if a:
        a["esperados"] = esperados(a.get("esperados"))
    reales = None
    if stats:
        reales = {m: [stats[col_l], stats[col_v]] for m, (_, col_l, col_v) in mercados.ESTADISTICAS.items()}
    return {"partido": p, "analisis": a, "pronosticos": pron, "estadisticas": reales,
            "nombres": {m: mercados.NOMBRE_MERCADO[m] for m in mercados.ESTADISTICAS}}


def configuracion() -> dict:
    with tx() as c:
        versiones_cfg = filas(c, "SELECT id, fecha, huella FROM config_historial ORDER BY id DESC LIMIT 20")
        consumo = filas(c, "SELECT * FROM consumo_api ORDER BY fecha DESC, fuente LIMIT 30")
        comps = filas(c, "SELECT * FROM competiciones ORDER BY activa DESC, tipo DESC, grupo, nombre")
    return {
        "modo": config.MODO, "repositorio": config.REPOSITORIO,
        "tiene_api_football": bool(config.API_FOOTBALL_KEY), "tiene_football_data": bool(config.FOOTBALL_DATA_KEY),
        "fuente": config.FUENTE_PARTIDOS,
        "filtros": config.texto_config("filtros.json"), "tickets": config.texto_config("tickets.json"),
        "variantes": config.texto_config("variantes.json"),
        "competiciones": comps, "versiones": versiones_cfg, "consumo": consumo,
    }
