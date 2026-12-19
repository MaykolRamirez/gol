"""Pruebas de las fuentes: football-data.org, los CSV de football-data.co.uk y el emparejamiento de nombres."""
from backend.fuentes.football_data import FootballData
from backend.fuentes.football_data_uk import codigo_temporada, leer_csv
from backend.servicios.estadisticas import emparejar_partidos
from backend.servicios.recolector import _parecido


def _partido(estado="FINISHED", duracion="REGULAR", completo=(2, 1), noventa=None):
    score = {"duration": duracion, "fullTime": {"home": completo[0], "away": completo[1]}}
    if noventa:
        score["regularTime"] = {"home": noventa[0], "away": noventa[1]}
    return {"id": 501, "utcDate": "2026-11-09T20:00:00Z", "status": estado,
            "homeTeam": {"id": 66, "name": "Manchester United FC"}, "awayTeam": {"id": 64, "name": "Liverpool FC"},
            "score": score, "referees": [{"name": "Árbitro Ejemplo", "type": "REFEREE"}]}


def test_convierte_partido_terminado():
    p = FootballData._convertir(_partido(), 39)
    assert p["fixture"]["status"]["short"] == "FT"
    assert p["league"]["id"] == 39
    assert p["score"]["fulltime"] == {"home": 2, "away": 1}
    assert p["fixture"]["referee"] == "Árbitro Ejemplo"


def test_prorroga_usa_los_90_minutos():
    p = FootballData._convertir(_partido(duracion="EXTRA_TIME", completo=(2, 1), noventa=(1, 1)), 2)
    assert p["score"]["fulltime"] == {"home": 1, "away": 1}


def test_programado_y_sin_equipos():
    assert FootballData._convertir(_partido(estado="TIMED"), 39)["fixture"]["status"]["short"] == "NS"
    sin_equipo = _partido()
    sin_equipo["homeTeam"] = {"id": None, "name": None}
    assert FootballData._convertir(sin_equipo, 2) is None


def test_nombres_de_equipos_se_emparejan():
    assert _parecido("Manchester United FC", "Manchester United") > 0.9
    assert _parecido("Club Atlético de Madrid", "Atletico Madrid") > 0.8
    assert _parecido("Brighton & Hove Albion FC", "Brighton and Hove Albion") > 0.9
    assert _parecido("Manchester United FC", "Manchester City") < 0.85
    assert _parecido("PSV", "PSV Eindhoven") > 0.9
    assert _parecido("Feyenoord Rotterdam", "Feyenoord") > 0.9
    assert _parecido("Real Madrid CF", "Real Betis") < 0.85


CSV_UK = """Div,Date,Time,HomeTeam,AwayTeam,FTHG,FTAG,HTHG,HTAG,HS,AS,HST,AST,HF,AF,HC,AC,HY,AY,HR,AR,AvgCH,AvgCD,AvgCA,PSCH
E0,15/08/2026,20:00,Man United,Nott'm Forest,2,1,1,0,15,8,6,2,10,12,7,3,2,3,0,0,1.6,4.0,5.5,1.62
E0,16/08/2026,15:00,Wolves,Man City,0,3,0,1,6,20,1,9,14,9,2,8,3,1,0,0,,,,6.1
E0,23/08/2026,15:00,Arsenal,Chelsea,,,,,,,,,,,,,,,,,,,,
"""


def test_lee_el_csv_de_estadisticas():
    filas = leer_csv("\ufeff" + CSV_UK)
    assert len(filas) == 2, "el partido sin jugar no se lee"
    f = filas[0]
    assert f["fecha"] == "2026-08-15" and f["local"] == "Man United" and (f["gl"], f["gv"]) == (2, 1)
    assert (f["corners_l"], f["corners_v"], f["faltas_l"], f["amarillas_v"], f["tiros_puerta_l"]) == (7, 3, 10, 3, 6)
    assert f["cierre_local"] == 1.6
    assert filas[1]["cierre_local"] == 6.1, "si falta el promedio se usa Pinnacle"
    assert codigo_temporada(2026) == "2627" and codigo_temporada(1999) == "9900"


def test_empareja_partidos_por_fecha_y_nombre():
    partidos = [
        {"id": 1, "local_id": 66, "local": "Manchester United FC", "visitante_id": 351, "visitante": "Nottingham Forest FC",
         "fecha_utc": "2026-08-15T19:00:00Z", "goles_local": 2, "goles_visitante": 1},
        {"id": 2, "local_id": 76, "local": "Wolverhampton Wanderers FC", "visitante_id": 65, "visitante": "Manchester City FC",
         "fecha_utc": "2026-08-16T14:00:00Z", "goles_local": 0, "goles_visitante": 3},
        # mismo cruce otro día con otro marcador: no debe mezclarse
        {"id": 3, "local_id": 66, "local": "Manchester United FC", "visitante_id": 351, "visitante": "Nottingham Forest FC",
         "fecha_utc": "2027-01-20T19:00:00Z", "goles_local": 0, "goles_visitante": 0},
    ]
    pares = emparejar_partidos(leer_csv(CSV_UK), partidos)
    assert sorted(pid for pid, _ in pares) == [1, 2]
    # un marcador distinto en la base no se empareja
    partidos[0]["goles_local"] = 3
    assert sorted(pid for pid, _ in emparejar_partidos(leer_csv(CSV_UK), partidos)) == [2]
