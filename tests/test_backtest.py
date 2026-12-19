"""El backtest debe usar solo datos del pasado y calcular bien los resultados."""
import csv
import random
from datetime import date, timedelta

from backend import backtest as bt

CAMPOS = ["Div", "Date", "Time", "HomeTeam", "AwayTeam", "FTHG", "FTAG", "B365H", "B365D", "B365A", "PSH", "PSD", "PSA",
          "WHH", "WHD", "WHA", "B365>2.5", "B365<2.5", "P>2.5", "P<2.5", "PSCH", "PSCD", "PSCA", "PC>2.5", "PC<2.5"]


def _csv_sintetico(ruta, temporadas_vueltas=4, semilla=1):
    rng = random.Random(semilla)
    equipos = [f"Equipo {i}" for i in range(8)]
    fuerza = {e: 0.6 + i * 0.15 for i, e in enumerate(equipos)}
    filas, dia = [], date(2024, 8, 10)
    for _ in range(temporadas_vueltas):
        for i, a in enumerate(equipos):
            for b in equipos[i + 1:]:
                for loc, vis in ((a, b), (b, a)):
                    gl = sum(rng.random() < 0.3 * fuerza[loc] for _ in range(5))
                    gv = sum(rng.random() < 0.22 * fuerza[vis] for _ in range(5))
                    favorito = fuerza[loc] * 1.2 > fuerza[vis]
                    h, d, a_ = (1.8, 3.6, 4.5) if favorito else (3.2, 3.4, 2.2)
                    fila = {"Div": "E0", "Date": dia.strftime("%d/%m/%Y"), "Time": "15:00", "HomeTeam": loc, "AwayTeam": vis,
                            "FTHG": gl, "FTAG": gv, "B365H": h, "B365D": d, "B365A": a_, "PSH": h + 0.05, "PSD": d, "PSA": a_ + 0.05,
                            "WHH": h - 0.05, "WHD": d, "WHA": a_ - 0.05, "B365>2.5": 1.9, "B365<2.5": 1.9, "P>2.5": 1.95,
                            "P<2.5": 1.92, "PSCH": h, "PSCD": d, "PSCA": a_, "PC>2.5": 1.9, "PC<2.5": 1.95}
                    filas.append(fila)
                    dia += timedelta(days=1)
    with open(ruta, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=CAMPOS)
        w.writeheader()
        w.writerows(filas)


def test_lectura_y_cuotas(tmp_path):
    ruta = tmp_path / "E0_2425.csv"
    _csv_sintetico(ruta)
    partidos = bt.leer_csv(ruta)
    assert len(partidos) == 8 * 7 * 4
    cuotas, cierre = bt.cuotas_de(partidos[0]["fila"])
    assert len(cuotas[("1X2", "local", 0.0)]) == 3
    assert len(cuotas[("GOLES", "mas", 2.5)]) == 2
    assert ("1X2", "local", 0.0) in cierre


def test_solo_usa_el_pasado_y_resuelve(tmp_path):
    ruta = tmp_path / "E0_2425.csv"
    _csv_sintetico(ruta)
    filas, faltan = bt.ejecutar(["E0"], ["2425"], bt.configuracion(), carpeta=tmp_path)
    assert not faltan
    assert filas, "debería haber selecciones evaluadas"
    primera_fecha = bt.leer_csv(ruta)[0]["fecha"].strftime("%Y-%m-%d")
    # Al principio nadie tiene 8 partidos: no puede haber selecciones el primer día.
    assert all(f["fecha"] > primera_fecha for f in filas)
    assert {f["resultado"] for f in filas} <= {"gana", "pierde", "devuelve"}
    r = bt.resumen(filas)
    assert r["n"] == len(filas)
    b = bt.simular_bankroll(filas)
    assert b["final"] > 0
