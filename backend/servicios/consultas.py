"""Lo que muestra cada pantalla de la web, armado desde la base de datos.

Antes eran las rutas /api del servidor local. Ahora exportar.py guarda cada respuesta como un
archivo JSON que publica GitHub Pages.
"""
import json
from datetime import datetime, timedelta, timezone

from .. import config, reloj
from ..db import fila, filas, leer_estado, tx
from ..fuentes import odds_api
from ..motor import mercados
from . import analisis, boletos, versiones

DIAS_NOVEDADES = 3  # liquidaciones recientes que se muestran en la pantalla Hoy


def estado() -> dict:
    hoy_utc = datetime.now(timezone.utc).date()
    with tx() as c:
        est = boletos.estado_apostador(c)
        novedades = filas(c, "SELECT * FROM eventos WHERE fecha>? AND tipo IN ('liquidacion','boleto_creado') "
                             "ORDER BY id DESC LIMIT 20",
                          (reloj.iso(reloj.ahora() - timedelta(days=DIAS_NOVEDADES)),))
        consumo = filas(c, "SELECT fuente, usadas FROM consumo_api WHERE fecha=?", (hoy_utc.isoformat(),))
        ultimo_ciclo = leer_estado(c, "ultimo_ciclo")
        avisos = json.loads(leer_estado(c, "ultimos_avisos", "[]") or "[]")
        version = versiones.actual(c)
        odds_restantes = leer_estado(c, "odds_api_restantes")
    real_con_odds = bool(config.ODDS_API_KEY) and config.MODO == "real"
    return {
        "modo": config.MODO, "ahora": reloj.iso(), "zona_horaria": config.ZONA_HORARIA_UTC,
        "repositorio": config.REPOSITORIO,
        "boletos_automaticos": bool(config.bankroll().get("boletos_automaticos", True)),
        **{k: v for k, v in est.items() if k != "temporada"}, "temporada": est["temporada"]["nombre"],
        "tope_diario_pct": config.bankroll()["tope_diario"],
        "novedades": novedades, "ultimo_ciclo": ultimo_ciclo, "avisos": avisos,
        "consumo": consumo, "limite_api_football": config.API_FOOTBALL_LIMITE_DIARIO,
        "fuente": config.FUENTE_PARTIDOS, "tiene_odds_api": bool(config.ODDS_API_KEY),
        "odds_api_restantes": odds_restantes,
        "odds_api_cupo": odds_api.cupo_hoy(fijar=False) if real_con_odds else None,
        "odds_api_dias_renovacion": odds_api.dias_hasta_renovacion(hoy_utc, config.ODDS_API_DIA_RENOVACION),
        "version_filtros": version, "version_nombre": config.filtros().get("version"),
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
    por_comp = {}
    for p in partidos:
        por_comp.setdefault(p["competicion_id"], []).append(p)
    for comp in comps:
        comp["partidos"] = por_comp.get(comp["id"], [])
    return comps


def ids_con_ficha(dias: int = 90) -> list[int]:
    """Partidos que tienen ficha publicada: los analizados y los de algún boleto."""
    with tx() as c:
        return [r["id"] for r in filas(c, """
            SELECT id FROM partidos WHERE fecha_utc>=? AND (
              id IN (SELECT partido_id FROM analisis) OR id IN (SELECT partido_id FROM boleto_items))
            UNION SELECT partido_id FROM boleto_items""", (reloj.iso(reloj.ahora() - timedelta(days=dias)),))]


def partido(partido_id: int) -> dict | None:
    with tx() as c:
        p = fila(c, """SELECT p.*, co.nombre AS competicion, co.confianza, co.tipo FROM partidos p
                       LEFT JOIN competiciones co ON co.id=p.competicion_id WHERE p.id=?""", (partido_id,))
        if not p:
            return None
        a = fila(c, "SELECT * FROM analisis WHERE partido_id=?", (partido_id,))
        sels = filas(c, "SELECT * FROM selecciones WHERE partido_id=? ORDER BY mercado, linea, seleccion", (partido_id,))
        cuotas = analisis.cuotas_actuales(c, partido_id)
    for s in sels:
        s["descripcion"] = mercados.descripcion(s["mercado"], s["seleccion"], s["linea"], p["local"], p["visitante"])
        s["nombre_mercado"] = mercados.NOMBRE_MERCADO.get(s["mercado"], s["mercado"])
        s["casas"] = sorted(({"casa": x[0], "cuota": x[1]}
                             for x in cuotas.get((s["mercado"], s["seleccion"], float(s["linea"])), [])),
                            key=lambda x: -x["cuota"])
    return {"partido": p, "analisis": a, "selecciones": sels}


def configuracion() -> dict:
    with tx() as c:
        temporadas = filas(c, "SELECT * FROM temporadas ORDER BY id DESC")
        versiones_cfg = filas(c, "SELECT id, fecha, huella FROM config_historial ORDER BY id DESC LIMIT 20")
        consumo = filas(c, "SELECT * FROM consumo_api ORDER BY fecha DESC, fuente LIMIT 30")
        comps = filas(c, "SELECT * FROM competiciones ORDER BY activa DESC, tipo DESC, grupo, nombre")
    return {
        "modo": config.MODO, "repositorio": config.REPOSITORIO,
        "tiene_api_football": bool(config.API_FOOTBALL_KEY), "tiene_odds_api": bool(config.ODDS_API_KEY),
        "tiene_football_data": bool(config.FOOTBALL_DATA_KEY), "fuente": config.FUENTE_PARTIDOS,
        "filtros": config.texto_config("filtros.json"), "bankroll": config.texto_config("bankroll.json"),
        "competiciones": comps, "temporadas": temporadas, "versiones": versiones_cfg, "consumo": consumo,
    }
