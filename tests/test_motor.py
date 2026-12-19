"""Pruebas del motor. Se ejecutan con:  python -m pytest"""
import math
from datetime import datetime, timedelta, timezone

from backend import config
from backend.motor import conteo, mercados
from backend.motor.bases import frecuencias
from backend.motor.conteo import ModeloConteo
from backend.motor.filtros import capa3_estadistica, evaluar_partido
from backend.motor.fuerzas import Modelo
from backend.motor.modelo_poisson import probabilidades
from backend.motor.puntuacion import puntuar


def test_probabilidades_suman_uno():
    p = probabilidades(1.6, 1.1)
    assert math.isclose(sum(p[("1X2", s, 0.0)] for s in ("local", "empate", "visitante")), 1.0, abs_tol=1e-9)
    for linea in (1.5, 2.5, 3.5):
        assert math.isclose(p[("GOLES", "mas", linea)] + p[("GOLES", "menos", linea)], 1.0, abs_tol=1e-9)
    # doble oportunidad = suma de los dos resultados que cubre
    assert math.isclose(p[("DC", "1X", 0.0)], p[("1X2", "local", 0.0)] + p[("1X2", "empate", 0.0)], abs_tol=1e-9)
    assert math.isclose(p[("DC", "12", 0.0)], 1 - p[("1X2", "empate", 0.0)], abs_tol=1e-9)


def test_ejemplo_conocido():
    # Con 1,6 y 1,1 goles esperados: local ~49 %, empate ~25 %, más de 2.5 ~51 %.
    p = probabilidades(1.6, 1.1)
    assert abs(p[("1X2", "local", 0.0)] - 0.49) < 0.01
    assert abs(p[("1X2", "empate", 0.0)] - 0.25) < 0.01
    assert abs(p[("GOLES", "mas", 2.5)] - 0.506) < 0.01


def test_resultados_de_mercados():
    assert mercados.resultado("1X2", "local", 0, 2, 1) == "gana"
    assert mercados.resultado("1X2", "empate", 0, 1, 1) == "gana"
    assert mercados.resultado("DC", "1X", 0, 1, 1) == "gana"
    assert mercados.resultado("DC", "12", 0, 1, 1) == "pierde"
    assert mercados.resultado("GOLES", "mas", 2.5, 2, 1) == "gana"
    assert mercados.resultado("GOLES", "menos", 2.5, 2, 1) == "pierde"
    assert mercados.resultado("AMBOS", "si", 0, 1, 0) == "pierde"
    assert mercados.resultado("AMBOS", "no", 0, 0, 3) == "gana"


def test_resultados_de_estadisticas():
    stats = {"corners_l": 6, "corners_v": 5, "faltas_l": 10, "faltas_v": 9, "amarillas_l": 2, "amarillas_v": 1,
             "tiros_l": 14, "tiros_v": 9, "tiros_puerta_l": 5, "tiros_puerta_v": 3}
    assert mercados.resultado("CORNERS", "mas", 9.5, 1, 0, stats) == "gana"
    assert mercados.resultado("FALTAS", "menos", 20.5, 1, 0, stats) == "gana"
    assert mercados.resultado("TARJETAS", "mas", 3.5, 1, 0, stats) == "pierde"
    assert mercados.resultado("TIROS", "mas", 22.5, 1, 0, stats) == "gana"
    assert mercados.resultado("TIROS_PUERTA", "menos", 8.5, 1, 0, stats) == "gana"
    # sin estadísticas todavía: no se resuelve
    assert mercados.resultado("CORNERS", "mas", 9.5, 1, 0, None) is None
    assert mercados.resultado("CORNERS", "mas", 9.5, 1, 0, {"corners_l": None, "corners_v": None}) is None


def test_descripciones():
    assert mercados.descripcion("DC", "1X", 0, "Alianza", "Cristal") == "Alianza o empate"
    assert "córners" in mercados.descripcion("CORNERS", "mas", 9.5, "A", "B")
    assert "9.5" in mercados.descripcion("CORNERS", "mas", 9.5, "A", "B")


def test_binomial_negativa():
    # suma 1, media correcta y más dispersa que una Poisson
    d = conteo.distribucion(5.0, 4.0)
    assert math.isclose(sum(d), 1.0, abs_tol=1e-9)
    media = sum(k * p for k, p in enumerate(d))
    var = sum((k - media) ** 2 * p for k, p in enumerate(d))
    assert abs(media - 5.0) < 0.01
    assert abs(var - (5.0 + 25.0 / 4.0)) < 0.1
    poisson = conteo.distribucion(5.0, conteo.DISPERSION_POISSON)
    assert abs(sum((k - 5) ** 2 * p for k, p in enumerate(poisson)) - 5.0) < 0.05
    total = conteo.distribucion_total(5.0, 4.0, 1e9)
    assert abs(conteo.prob_mas(total, 8.5) - 0.5443) < 0.001  # P(Poisson(9) >= 9)


AHORA = datetime(2026, 3, 1, tzinfo=timezone.utc)


def _liga_conteo(genera: dict, n_jornadas=12):
    """Liga de 6 equipos donde el equipo 1 genera muchos córners y el 6 pocos."""
    partidos = []
    dia = AHORA - timedelta(days=n_jornadas * 7 + 1)
    for j in range(n_jornadas):
        for a in range(1, 7):
            for b in range(1, 7):
                if a != b and (a + b + j) % 5 == 0:
                    partidos.append({"local_id": a, "visitante_id": b, "fecha_utc": (dia + timedelta(days=j * 7)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                                     "x": genera[a] + 1, "y": genera[b]})
    return partidos


def test_modelo_conteo_distingue_equipos():
    genera = {1: 8, 2: 6, 3: 5, 4: 5, 5: 4, 6: 2}
    m = ModeloConteo(_liga_conteo(genera), AHORA, 90, 4)
    alto = sum(m.esperados(1, 2))
    bajo = sum(m.esperados(6, 5))
    assert alto > bajo + 3
    probs, total = m.probabilidades(1, 2, [9.5])
    assert math.isclose(probs[("mas", 9.5)] + probs[("menos", 9.5)], 1.0)
    assert total == sum(m.esperados(1, 2))
    assert m.n(1) > 0 and m.n(99) == 0
    assert len(m.ultimos(1, 5)) == 5


def test_frecuencias_de_liga():
    marcadores = [(2, 1)] * 20 + [(0, 0)] * 10
    bases = frecuencias(marcadores, {"CORNERS": [12] * 15 + [8] * 15}, {"GOLES": [2.5], "CORNERS": [9.5]}, 30, (1.4, 1.1), {})
    assert math.isclose(bases[("GOLES", "mas", 2.5)], 20 / 30)
    assert math.isclose(bases[("1X2", "local", 0.0)], 20 / 30)
    assert math.isclose(bases[("CORNERS", "mas", 9.5)], 0.5)
    # con pocos partidos se usa el modelo de un partido medio
    pocos = frecuencias(marcadores[:5], {}, {"GOLES": [2.5]}, 30, (1.4, 1.1), {})
    assert math.isclose(pocos[("GOLES", "mas", 2.5)], probabilidades(1.4, 1.1, [2.5])[("GOLES", "mas", 2.5)])


def test_capa3_estadistica():
    cfg = {"frecuencia_min": 0.6}
    ok, texto = capa3_estadistica("CORNERS", "mas", 9.5, 11.2, [12, 11, 10, 13, 8], [10, 12, 11, 9, 14], cfg)
    assert ok and "80%" in texto
    ok, _ = capa3_estadistica("CORNERS", "mas", 9.5, 11.2, [12, 11, 10, 13, 8], [8, 7, 11, 9, 14], cfg)
    assert not ok  # el visitante solo lo cumple en 2 de 5
    ok, texto = capa3_estadistica("CORNERS", "mas", 9.5, 11.2, [12, 11], [10, 12], cfg)
    assert not ok and "pocos" in texto


def test_puntuacion_rango():
    cfg = config.filtros()["puntuacion"]
    buena = puntuar(0.82, 0.12, "verde", 14, False, cfg)
    mala = puntuar(0.60, 0.01, "roja", 6, False, cfg)
    assert buena > 80
    assert mala < 40
    assert puntuar(0.82, 0.12, "verde", 14, True, cfg) > buena


def _modelo_goles():
    partidos = []
    for j in range(14):
        fecha = (AHORA - timedelta(days=100 - j * 7)).strftime("%Y-%m-%dT%H:%M:%SZ")
        for a, b, gl, gv in ((1, 2, 3, 0), (3, 4, 1, 1), (5, 6, 0, 2), (2, 3, 1, 2), (4, 5, 2, 2), (6, 1, 0, 3)):
            partidos.append({"local_id": a, "visitante_id": b, "goles_local": gl, "goles_visitante": gv, "fecha_utc": fecha})
    return Modelo(partidos, AHORA, 90, 3)


def test_evaluar_partido_sin_cuotas():
    cfg = config.filtros()
    modelo = _modelo_goles()
    genera = {1: 8, 2: 6, 3: 5, 4: 5, 5: 4, 6: 2}
    modelos = {"CORNERS": ModeloConteo(_liga_conteo(genera, 14), AHORA, 90, 4)}
    marcadores = [(1, 1)] * 40
    bases = frecuencias(marcadores, {"CORNERS": [9] * 40}, cfg["lineas"], 30, (1.3, 1.1), modelos)
    comp = {"tipo": "fija", "confianza": "verde"}
    veredicto, pron, esperados = evaluar_partido({"local_id": 1, "visitante_id": 2}, comp, modelo, modelos, bases, False, cfg)
    assert "GOLES" in esperados and "CORNERS" in esperados
    assert pron, "debería guardar pronósticos con probabilidad suficiente"
    assert all(p["prob"] >= cfg["guardar_desde"] for p in pron)
    assert all(p["estado"] in ("pasa", "casi", "no") for p in pron)
    assert not any(p["mercado"] == "1X2" and p["seleccion"] == "empate" and p["estado"] == "pasa" for p in pron)
    principales = [p for p in pron if p["principal"]]
    assert len(principales) <= cfg["capa5"]["max_por_partido"]
    assert len({p["mercado"] for p in principales}) == len(principales)
    assert veredicto["veredicto"] in ("pasa", "casi", "no")
    # el local (que gana siempre 3-0) debería pasar con victoria o doble oportunidad
    assert any(p["mercado"] in ("1X2", "DC") and p["seleccion"] in ("local", "1X") and p["estado"] == "pasa" for p in pron)


def test_pocos_datos_no_pasa():
    cfg = config.filtros()
    modelo = Modelo([], AHORA, 90, 3)
    veredicto, pron, _ = evaluar_partido({"local_id": 1, "visitante_id": 2}, {"tipo": "fija", "confianza": "verde"},
                                         modelo, {}, {}, False, cfg)
    assert veredicto["veredicto"] == "no" and veredicto["capa"] == 1 and pron == []
