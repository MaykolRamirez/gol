"""Descarga partidos, resultados y alineaciones, y los guarda en la base de datos.

Las estadísticas de cada partido (córners, faltas...) se descargan aparte: ver estadisticas.py.
"""
import re
import unicodedata
from datetime import date, timedelta
from difflib import SequenceMatcher

from .. import config, reloj
from ..db import fila, filas, tx
from ..fuentes.api_football import ApiFootball
from ..fuentes.base import ErrorFuente
from ..fuentes.demo import FuenteDemo
from ..fuentes.football_data import FootballData
from ..motor import mercados

ESTADOS_CERRADOS = tuple(mercados.FINALES | mercados.ANULADOS)


def fuente():
    if config.MODO == "demo":
        return FuenteDemo()
    if config.FUENTE_PARTIDOS == "football_data":
        if not config.FOOTBALL_DATA_KEY:
            raise ErrorFuente("falta el secreto FOOTBALL_DATA_KEY (en local, en el archivo .env; o usa MODO=demo)")
        return FootballData(config.FOOTBALL_DATA_KEY)
    if not config.API_FOOTBALL_KEY:
        raise ErrorFuente("falta el secreto API_FOOTBALL_KEY (en local, en el archivo .env; o usa MODO=demo)")
    return ApiFootball(config.API_FOOTBALL_KEY, config.API_FOOTBALL_LIMITE_DIARIO, config.API_FOOTBALL_RESERVA)


def temporada_para(calendario: str, dia: date) -> int:
    if calendario == "europeo":
        return dia.year if dia.month >= 7 else dia.year - 1
    return dia.year


def sincronizar_competiciones() -> None:
    with tx() as c:
        for comp in config.competiciones():
            c.execute(
                """INSERT INTO competiciones(id, nombre, pais, tipo, grupo, confianza, calendario, activa, uk)
                   VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(id) DO UPDATE SET nombre=excluded.nombre, pais=excluded.pais, tipo=excluded.tipo,
                     grupo=excluded.grupo, calendario=excluded.calendario, activa=excluded.activa,
                     uk=excluded.uk""",
                (comp["id"], comp["nombre"], comp.get("pais"), comp.get("tipo", "abierta"), comp.get("grupo"),
                 comp.get("confianza_inicial", "amarilla"), comp.get("calendario", "europeo"),
                 1 if comp.get("activa") else 0, comp.get("uk")),
            )
        ids = [comp["id"] for comp in config.competiciones()]
        c.execute(f"UPDATE competiciones SET activa=0 WHERE id NOT IN ({','.join('?' * len(ids))})", ids)


def _activas(c) -> list[dict]:
    # Si las consultas se acaban, primero se cubren las fijas y las de confianza verde.
    return filas(c, "SELECT * FROM competiciones WHERE activa=1 "
                    "ORDER BY tipo='fija' DESC, confianza='verde' DESC, id")


def _guardar_partido(c, fx: dict, comp_id: int, temporada) -> None:
    f, equipos = fx["fixture"], fx["teams"]
    goles = fx.get("goals") or {}
    noventa = (fx.get("score") or {}).get("fulltime") or {}
    # Las apuestas se resuelven con el marcador de los 90 minutos.
    gl = noventa.get("home") if noventa.get("home") is not None else goles.get("home")
    gv = noventa.get("away") if noventa.get("away") is not None else goles.get("away")
    c.execute(
        """INSERT INTO partidos(id, competicion_id, temporada, fecha_utc, local_id, local, visitante_id, visitante,
                                estado, goles_local, goles_visitante, arbitro, actualizado)
           VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(id) DO UPDATE SET fecha_utc=excluded.fecha_utc,
             -- Un marcador escrito a mano solo se reemplaza cuando llega el marcador oficial.
             estado=CASE WHEN partidos.marcador_manual=1 AND excluded.estado NOT IN ('FT','AET','PEN')
                         THEN partidos.estado ELSE excluded.estado END,
             goles_local=CASE WHEN partidos.marcador_manual=1 AND excluded.estado NOT IN ('FT','AET','PEN')
                              THEN partidos.goles_local ELSE excluded.goles_local END,
             goles_visitante=CASE WHEN partidos.marcador_manual=1 AND excluded.estado NOT IN ('FT','AET','PEN')
                                  THEN partidos.goles_visitante ELSE excluded.goles_visitante END,
             arbitro=COALESCE(excluded.arbitro, partidos.arbitro), actualizado=excluded.actualizado""",
        (f["id"], comp_id, temporada, reloj.iso(reloj.leer(f["date"])), equipos["home"]["id"], equipos["home"]["name"],
         equipos["away"]["id"], equipos["away"]["name"], f["status"]["short"], gl, gv, f.get("referee"), reloj.iso()),
    )


def cargar_partidos(f) -> list[str]:
    avisos = []
    hoy = reloj.hoy_local()
    with tx() as c:
        comps = _activas(c)
    for comp in comps:
        temporada = temporada_para(comp["calendario"], hoy)
        try:
            lista = f.partidos_temporada(comp["id"], temporada)
        except ErrorFuente as e:
            avisos.append(f"{comp['nombre']}: {e}")
            continue
        with tx() as c:
            for fx in lista:
                _guardar_partido(c, fx, comp["id"], temporada)
    return avisos


def actualizar_resultados(f) -> None:
    """Pide el resultado de los partidos ya jugados que tienen pronósticos o tickets pendientes."""
    limite = reloj.iso(reloj.ahora() - timedelta(minutes=110))
    marcas = ",".join("?" * len(ESTADOS_CERRADOS))
    with tx() as c:
        ids = [r["id"] for r in filas(c, f"""
            SELECT id FROM partidos WHERE fecha_utc<=? AND estado NOT IN ({marcas}) AND (
              id IN (SELECT partido_id FROM ticket_items WHERE resultado IS NULL) OR
              id IN (SELECT partido_id FROM pronosticos WHERE resultado IS NULL AND estado IN ('pasa','casi','no')))""",
            (limite, *ESTADOS_CERRADOS))]
    if not ids:
        return
    lista = f.partidos_por_ids(ids)
    with tx() as c:
        for fx in lista:
            existente = fila(c, "SELECT competicion_id, temporada FROM partidos WHERE id=?", (fx["fixture"]["id"],))
            if existente:
                _guardar_partido(c, fx, existente["competicion_id"], existente["temporada"])


def _normalizar(nombre: str) -> str:
    s = unicodedata.normalize("NFKD", nombre or "").encode("ascii", "ignore").decode().lower().replace("&", " and ")
    s = re.sub(r"[^a-z0-9 ]", " ", s)
    palabras = [p for p in s.split() if p not in ("fc", "cf", "sc", "ac", "afc", "club", "cd", "ca", "de", "the", "1")]
    return " ".join(palabras)


def _parecido(a: str, b: str) -> float:
    na, nb = _normalizar(a), _normalizar(b)
    if not na or not nb:
        return 0.0
    # "PSV" y "PSV Eindhoven", o "Feyenoord" y "Feyenoord Rotterdam": un nombre contiene al otro.
    ta, tb = set(na.split()), set(nb.split())
    if ta <= tb or tb <= ta:
        return 0.95
    return SequenceMatcher(None, na, nb).ratio()


def actualizar_alineaciones(f) -> None:
    """Solo se consulta la alineación de los partidos con pronósticos que pasan, en la hora previa al inicio."""
    minutos = config.filtros()["capa4"]["minutos_alineacion"]
    ahora = reloj.ahora()
    with tx() as c:
        ids = [r["id"] for r in filas(c, """
            SELECT DISTINCT p.id FROM partidos p JOIN pronosticos x ON x.partido_id=p.id
            WHERE p.estado='NS' AND p.alineacion_confirmada=0 AND p.fecha_utc>? AND p.fecha_utc<=?
              AND x.estado IN ('pasa','casi')""",
            (reloj.iso(ahora), reloj.iso(ahora + timedelta(minutes=minutos))))]
    for pid in ids:
        try:
            confirmada = f.alineacion(pid)
        except ErrorFuente:
            continue
        if confirmada:
            with tx() as c:
                c.execute("UPDATE partidos SET alineacion_confirmada=1 WHERE id=?", (pid,))
