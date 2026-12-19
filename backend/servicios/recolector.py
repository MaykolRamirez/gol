"""Descarga partidos, resultados, cuotas y alineaciones, y los guarda en la base de datos."""
import re
import unicodedata
from datetime import date, timedelta
from difflib import SequenceMatcher

from .. import config, reloj
from ..db import fila, filas, leer_estado, tx
from ..fuentes.api_football import ApiFootball
from ..fuentes.base import ErrorFuente
from ..fuentes.demo import FuenteDemo
from ..fuentes.football_data import FootballData
from ..fuentes.odds_api import OddsApi
from ..motor import mercados

ESTADOS_CERRADOS = tuple(mercados.FINALES | mercados.ANULADOS)
# Menos que la hora entre ejecuciones de GitHub Actions: un partido con boleto se vuelve a consultar
# en cada ejecución de sus últimas 3 horas (unas 3 consultas, 6 créditos, por competición y día).
TTL_BOLETO_MINUTOS = 45


def fuente():
    if config.MODO == "demo":
        return FuenteDemo()
    if config.FUENTE_PARTIDOS == "football_data":
        if not config.FOOTBALL_DATA_KEY:
            raise ErrorFuente("falta FOOTBALL_DATA_KEY en el archivo .env (o usa MODO=demo)")
        return FootballData(config.FOOTBALL_DATA_KEY)
    if not config.API_FOOTBALL_KEY:
        raise ErrorFuente("falta API_FOOTBALL_KEY en el archivo .env (o usa MODO=demo)")
    return ApiFootball(config.API_FOOTBALL_KEY, config.API_FOOTBALL_LIMITE_DIARIO, config.API_FOOTBALL_RESERVA)


def temporada_para(calendario: str, dia: date) -> int:
    if calendario == "europeo":
        return dia.year if dia.month >= 7 else dia.year - 1
    return dia.year


def sincronizar_competiciones() -> None:
    with tx() as c:
        for comp in config.competiciones():
            c.execute(
                """INSERT INTO competiciones(id, nombre, pais, tipo, grupo, confianza, calendario, activa, odds_api)
                   VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(id) DO UPDATE SET nombre=excluded.nombre, pais=excluded.pais, tipo=excluded.tipo,
                     grupo=excluded.grupo, calendario=excluded.calendario, activa=excluded.activa,
                     odds_api=excluded.odds_api""",
                (comp["id"], comp["nombre"], comp.get("pais"), comp.get("tipo", "abierta"), comp.get("grupo"),
                 comp.get("confianza_inicial", "amarilla"), comp.get("calendario", "europeo"),
                 1 if comp.get("activa") else 0, comp.get("odds_api")),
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
    """Pide el resultado de los partidos ya jugados que tienen boletos o selecciones pendientes."""
    limite = reloj.iso(reloj.ahora() - timedelta(minutes=110))
    marcas = ",".join("?" * len(ESTADOS_CERRADOS))
    with tx() as c:
        ids = [r["id"] for r in filas(c, f"""
            SELECT id FROM partidos WHERE fecha_utc<=? AND estado NOT IN ({marcas}) AND (
              id IN (SELECT partido_id FROM boleto_items WHERE resultado IS NULL) OR
              id IN (SELECT partido_id FROM selecciones WHERE resultado IS NULL
                     AND estado IN ('pasa','casi','sospechosa','sin_cuota','descartada')))""",
            (limite, *ESTADOS_CERRADOS))]
    if not ids:
        return
    lista = f.partidos_por_ids(ids)
    with tx() as c:
        for fx in lista:
            existente = fila(c, "SELECT competicion_id, temporada FROM partidos WHERE id=?", (fx["fixture"]["id"],))
            if existente:
                _guardar_partido(c, fx, existente["competicion_id"], existente["temporada"])


def _guardar_cuota(c, partido_id: int, clave: tuple, cuota: float, casa: str, fuente: str) -> None:
    mercado, seleccion, linea = clave
    ultima = fila(c, "SELECT cuota FROM cuotas WHERE partido_id=? AND mercado=? AND seleccion=? AND linea=? AND casa=? "
                     "ORDER BY id DESC LIMIT 1", (partido_id, mercado, seleccion, linea, casa))
    if ultima and abs(ultima["cuota"] - cuota) < 1e-9:
        return
    c.execute("INSERT INTO cuotas(partido_id, mercado, seleccion, linea, cuota, casa, fuente, tomada_en) VALUES(?,?,?,?,?,?,?,?)",
              (partido_id, mercado, seleccion, linea, cuota, casa, fuente, reloj.iso()))


def guardar_cuota_manual(c, partido_id: int, clave: tuple, cuota: float) -> None:
    mercado, seleccion, linea = clave
    c.execute("INSERT INTO cuotas(partido_id, mercado, seleccion, linea, cuota, casa, fuente, tomada_en) VALUES(?,?,?,?,?,?,?,?)",
              (partido_id, mercado, seleccion, linea, cuota, "Manual", "manual", reloj.iso()))


def _proximos(c, horas: int = 24) -> list[dict]:
    ahora = reloj.ahora()
    return filas(c, """SELECT p.* FROM partidos p JOIN competiciones co ON co.id=p.competicion_id
                       WHERE co.activa=1 AND p.estado='NS' AND p.fecha_utc>? AND p.fecha_utc<=?""",
                 (reloj.iso(ahora), reloj.iso(ahora + timedelta(hours=horas))))


def _con_boleto_abierto(c) -> set[int]:
    """Partidos de boletos que todavía no empezaron: necesitan cuotas recientes para la cuota de cierre (CLV)."""
    return {r["partido_id"] for r in filas(c, """
        SELECT DISTINCT bi.partido_id FROM boleto_items bi JOIN boletos b ON b.id=bi.boleto_id
        WHERE b.estado='abierto' AND bi.cierre_calculado=0""")}


def guardar_cuotas(f) -> list[str]:
    """Una consulta por competición y fecha trae las cuotas de todos sus partidos.

    Para ahorrar consultas, un grupo solo se pide si:
    - todavía no tiene ninguna cuota (primera lectura del día), o
    - tiene una candidata (pasa, casi pasa, sospechosa o sin cuota) o un boleto abierto que empieza en menos de 3 horas.
    """
    avisos = []
    ahora = reloj.ahora()
    pronto = reloj.iso(ahora + timedelta(hours=3))
    with tx() as c:
        proximos = _proximos(c)
        con_cuota = {r["partido_id"] for r in filas(c, """
            SELECT DISTINCT partido_id FROM cuotas WHERE fuente='api_football'
              AND partido_id IN (SELECT id FROM partidos WHERE estado='NS' AND fecha_utc>?)""", (reloj.iso(ahora),))}
        candidatos = {r["partido_id"] for r in filas(c, """
            SELECT DISTINCT partido_id FROM selecciones WHERE estado IN ('pasa','casi','sospechosa','sin_cuota')""")}
        candidatos |= _con_boleto_abierto(c)
    ids = {p["id"] for p in proximos}
    grupos = {}
    for p in proximos:
        grupos.setdefault((p["competicion_id"], p["temporada"], p["fecha_utc"][:10]), []).append(p)
    pendientes = []
    for clave, partidos in grupos.items():
        primera_vez = all(p["id"] not in con_cuota for p in partidos)
        candidata_cerca = any(p["id"] in candidatos and p["fecha_utc"] <= pronto for p in partidos)
        if primera_vez or candidata_cerca:
            pendientes.append(clave)
    for comp_id, temporada, fecha in sorted(pendientes):
        try:
            datos = f.cuotas(comp_id, temporada, fecha)
        except ErrorFuente as e:
            avisos.append(f"cuotas de la competición {comp_id}: {e}")
            continue
        with tx() as c:
            for item in datos:
                pid = item["fixture"]["id"]
                if pid not in ids:
                    continue
                for casa in item.get("bookmakers", []):
                    for apuesta in casa.get("bets", []):
                        for valor in apuesta.get("values", []):
                            clave = mercados.desde_api_football(apuesta.get("name", ""), str(valor.get("value")))
                            if clave:
                                try:
                                    cuota = float(valor["odd"])
                                except (TypeError, ValueError):
                                    continue
                                _guardar_cuota(c, pid, clave, cuota, casa.get("name", "?"), "api_football")
    return avisos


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


def guardar_cuotas_odds_api() -> list[str]:
    """Cuotas de The Odds API (resultado y goles), emparejando partidos por nombre y hora.

    Para que los créditos alcancen el mes, una competición solo se consulta si:
    - sus próximos partidos todavía no tienen cuotas de esta fuente, o
    - tiene una candidata que empieza en menos de 3 horas, o
    - tiene un boleto abierto que empieza en menos de 3 horas. Estas van primero (por si el cupo
      del día se acaba) y se piden en cada ejecución, para que la cuota de cierre sea de verdad
      la de cerca del inicio y el CLV se pueda medir.
    """
    if not config.ODDS_API_KEY or config.MODO == "demo":
        return []
    api = OddsApi(config.ODDS_API_KEY, config.ODDS_API_LIMITE_DIARIO)
    avisos = []
    with tx() as c:
        sabe_restantes = leer_estado(c, "odds_api_restantes") is not None
    if not sabe_restantes:
        try:
            api.deportes()  # no gasta créditos y nos dice cuántos quedan
        except ErrorFuente as e:
            avisos.append(f"The Odds API: {e}")
    ahora = reloj.ahora()
    pronto = reloj.iso(ahora + timedelta(hours=3))
    with tx() as c:
        proximos = _proximos(c)
        comps = {r["id"]: r for r in _activas(c) if r["odds_api"]}
        con_cuota = {r["partido_id"] for r in filas(c, """
            SELECT DISTINCT partido_id FROM cuotas WHERE fuente='odds_api'
              AND partido_id IN (SELECT id FROM partidos WHERE estado='NS' AND fecha_utc>?)""", (reloj.iso(ahora),))}
        en_juego = {r["partido_id"] for r in filas(c, """
            SELECT DISTINCT partido_id FROM selecciones WHERE estado IN ('pasa','casi','sospechosa','sin_cuota')""")}
        apostados = _con_boleto_abierto(c)

    def boleto_cerca(comp_id: int) -> bool:
        return any(p["competicion_id"] == comp_id and p["id"] in apostados and p["fecha_utc"] <= pronto for p in proximos)

    for comp_id, comp in sorted(comps.items(), key=lambda kv: not boleto_cerca(kv[0])):
        candidatos = [p for p in proximos if p["competicion_id"] == comp_id]
        if not candidatos:
            continue
        primera_vez = all(p["id"] not in con_cuota for p in candidatos)
        apostado = boleto_cerca(comp_id)
        candidata_cerca = apostado or any(p["id"] in en_juego and p["fecha_utc"] <= pronto for p in candidatos)
        if not (primera_vez or candidata_cerca):
            continue
        if apostado:
            ttl = TTL_BOLETO_MINUTOS
        else:
            ttl = 720 if primera_vez and not candidata_cerca else 90
        try:
            eventos = api.cuotas(comp["odds_api"], ttl_minutos=ttl)
        except ErrorFuente as e:
            avisos.append(f"{comp['nombre']} (The Odds API): {e}")
            continue
        with tx() as c:
            guardar_eventos_odds_api(c, eventos, candidatos)
    return avisos


def guardar_eventos_odds_api(c, eventos: list[dict], candidatos: list[dict]) -> int:
    """Empareja cada evento de The Odds API con un partido (nombres y hora) y guarda sus cuotas."""
    emparejados = 0
    for ev in eventos:
        inicio = reloj.leer(ev["commence_time"])
        mejor, puntaje = None, 0.0
        for p in candidatos:
            if abs((reloj.leer(p["fecha_utc"]) - inicio).total_seconds()) > 3 * 3600:
                continue
            s = min(_parecido(p["local"], ev.get("home_team", "")), _parecido(p["visitante"], ev.get("away_team", "")))
            if s > puntaje:
                mejor, puntaje = p, s
        if not mejor or puntaje < 0.6:
            continue
        emparejados += 1
        for casa in ev.get("bookmakers", []):
            for mk in casa.get("markets", []):
                for o in mk.get("outcomes", []):
                    clave = None
                    if mk["key"] == "h2h":
                        lado = {ev["home_team"]: "local", ev["away_team"]: "visitante", "Draw": "empate"}.get(o["name"])
                        clave = ("1X2", lado, 0.0) if lado else None
                    elif mk["key"] == "totals" and o.get("point") in (1.5, 2.5, 3.5):
                        clave = ("GOLES", "mas" if o["name"] == "Over" else "menos", float(o["point"]))
                    if clave:
                        _guardar_cuota(c, mejor["id"], clave, float(o["price"]), casa.get("title", "?"), "odds_api")
    return emparejados


def actualizar_alineaciones(f) -> None:
    """Solo se consulta la alineación de los partidos con candidatas, en la hora previa al inicio."""
    minutos = config.filtros()["capa4"]["minutos_alineacion"]
    ahora = reloj.ahora()
    with tx() as c:
        ids = [r["id"] for r in filas(c, """
            SELECT DISTINCT p.id FROM partidos p JOIN selecciones s ON s.partido_id=p.id
            WHERE p.estado='NS' AND p.alineacion_confirmada=0 AND p.fecha_utc>? AND p.fecha_utc<=?
              AND s.estado IN ('pasa','casi')""",
            (reloj.iso(ahora), reloj.iso(ahora + timedelta(minutes=minutos))))]
    for pid in ids:
        try:
            confirmada = f.alineacion(pid)
        except ErrorFuente:
            continue
        if confirmada:
            with tx() as c:
                c.execute("UPDATE partidos SET alineacion_confirmada=1 WHERE id=?", (pid,))
