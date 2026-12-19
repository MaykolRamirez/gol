"""Pruebas de la conversión de football-data.org y del emparejamiento de nombres."""
from backend.fuentes.football_data import FootballData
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
