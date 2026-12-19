"""Pruebas del motor. Se ejecutan con:  python -m pytest"""
import math

from backend.motor import mercados, stake
from backend.motor.modelo_poisson import prob_condicional, probabilidades
from backend.motor.puntuacion import puntuar


def test_probabilidades_suman_uno():
    p = probabilidades(1.6, 1.1)
    total_1x2 = sum(p[("1X2", s, 0.0)][0] for s in ("local", "empate", "visitante"))
    assert math.isclose(total_1x2, 1.0, abs_tol=1e-9)
    for linea in (1.5, 2.5, 3.5):
        assert math.isclose(p[("GOLES", "mas", linea)][0] + p[("GOLES", "menos", linea)][0], 1.0, abs_tol=1e-9)


def test_ejemplo_conocido():
    # Con 1,6 y 1,1 goles esperados: local ~49 %, empate ~25 %, más de 2.5 ~51 %.
    p = probabilidades(1.6, 1.1)
    assert abs(p[("1X2", "local", 0.0)][0] - 0.49) < 0.01
    assert abs(p[("1X2", "empate", 0.0)][0] - 0.25) < 0.01
    assert abs(p[("GOLES", "mas", 2.5)][0] - 0.506) < 0.01


def test_empate_no_apuesta():
    p_gana, p_dev = probabilidades(1.6, 1.1)[("DNB", "local", 0.0)]
    assert p_dev > 0
    assert prob_condicional(p_gana, p_dev) > p_gana


def test_resultados_de_mercados():
    assert mercados.resultado("1X2", "local", 0, 2, 1) == "gana"
    assert mercados.resultado("1X2", "empate", 0, 1, 1) == "gana"
    assert mercados.resultado("DNB", "visitante", 0, 0, 0) == "devuelve"
    assert mercados.resultado("DNB", "visitante", 0, 0, 1) == "gana"
    assert mercados.resultado("GOLES", "mas", 2.5, 2, 1) == "gana"
    assert mercados.resultado("GOLES", "menos", 2.5, 2, 1) == "pierde"
    assert mercados.resultado("AMBOS", "si", 0, 1, 0) == "pierde"
    assert mercados.resultado("AMBOS", "no", 0, 0, 3) == "gana"


def test_lectura_api_football():
    assert mercados.desde_api_football("Match Winner", "Draw") == ("1X2", "empate", 0.0)
    assert mercados.desde_api_football("Goals Over/Under", "Over 2.5") == ("GOLES", "mas", 2.5)
    assert mercados.desde_api_football("Goals Over/Under", "Over 4.5") is None
    assert mercados.desde_api_football("Both Teams Score", "Yes") == ("AMBOS", "si", 0.0)


CFG = {"fraccion_kelly": 0.25, "max_simple": 0.02, "max_doble": 0.01}


def test_kelly_y_topes():
    # Ejemplo del plan: prob. 59 %, cuota 1.90 -> Kelly 13,4 % -> un cuarto 3,4 % -> tope 2 %.
    assert abs(stake.kelly(0.59, 0.0, 1.90) - 0.134) < 0.001
    assert stake.stake(0.59, 0.0, 1.90, 1000, CFG) == 20.0
    assert stake.stake(0.59, 0.0, 1.90, 1000, CFG, "doble") == 10.0
    assert stake.stake(0.59, 0.0, 1.90, 1000, CFG, reduccion=0.5) == 10.0


def test_sin_ventaja_no_se_apuesta():
    assert stake.stake(0.50, 0.0, 1.90, 1000, CFG) == 0.0


def test_combinar():
    pg, pd, cuota = stake.combinar([(0.7, 0.0, 1.5), (0.7, 0.0, 1.5)])
    assert math.isclose(pg, 0.49)
    assert math.isclose(cuota, 2.25)
    assert pd == 0.0


def test_puntuacion_rango():
    cfg = {"peso_prob": 0.4, "peso_ventaja": 0.35, "peso_confianza": 0.25, "prob_cero": 0.5, "prob_uno": 0.68,
           "ventaja_cero": 0.02, "ventaja_uno": 0.09, "ventaja_tope": 0.12, "partidos_confianza_total": 12}
    buena = puntuar(0.62, 0.08, "amarilla", 14, False, cfg)
    mala = puntuar(0.55, 0.03, "roja", 8, False, cfg)
    assert 70 <= buena <= 80
    assert mala < 50
