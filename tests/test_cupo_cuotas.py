"""Pruebas del reparto mensual de créditos de The Odds API."""
from datetime import date

from backend.fuentes.odds_api import calcular_cupo, dias_hasta_renovacion


def test_inicio_de_mes_permite_dias_cargados():
    # 500 créditos = 250 consultas para 30 días: unas 14 en un día cargado.
    assert calcular_cupo(500, 30) == 14


def test_siempre_queda_minimo_para_los_dias_que_faltan():
    # 40 consultas para 15 días: hay que guardar 2 por cada uno de los 14 días siguientes.
    cupo = calcular_cupo(80, 15)
    assert cupo <= 40 - 14 * 2
    assert cupo >= 2


def test_pocos_creditos_y_sin_creditos():
    assert calcular_cupo(6, 10) == 2
    assert calcular_cupo(1, 10) == 0
    assert calcular_cupo(0, 3) == 0


def test_ultimo_dia_usa_todo():
    assert calcular_cupo(40, 1) == 20


def test_dias_hasta_renovacion():
    assert dias_hasta_renovacion(date(2026, 11, 9), 1) == 22
    assert dias_hasta_renovacion(date(2026, 11, 30), 1) == 1
    assert dias_hasta_renovacion(date(2026, 11, 9), 9) == 30
    assert dias_hasta_renovacion(date(2026, 12, 20), 15) == 26
    assert dias_hasta_renovacion(date(2027, 2, 10), 31) == 18
