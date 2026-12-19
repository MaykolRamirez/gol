"""El backtest debe usar solo datos del pasado y resolver bien los pronósticos."""
import csv
import random
from datetime import date, timedelta

from backend import backtest as bt

CAMPOS = ["Div", "Date", "Time", "HomeTeam", "AwayTeam", "FTHG", "FTAG", "HTHG", "HTAG", "HS", "AS", "HST", "AST",
          "HF", "AF", "HC", "AC", "HY", "AY", "HR", "AR", "AvgCH", "AvgCD", "AvgCA", "AvgC>2.5", "AvgC<2.5"]


def _csv_sintetico(ruta, vueltas=4, semilla=1):
    rng = random.Random(semilla)
    equipos = [f"Equipo {i}" for i in range(8)]
    fuerza = {e: 0.6 + i * 0.15 for i, e in enumerate(equipos)}
    filas, dia = [], date(2024, 8, 10)
    for _ in range(vueltas):
        for i, a in enumerate(equipos):
            for b in equipos[i + 1:]:
                for loc, vis in ((a, b), (b, a)):
                    gl = sum(rng.random() < 0.3 * fuerza[loc] for _ in range(5))
                    gv = sum(rng.random() < 0.22 * fuerza[vis] for _ in range(5))
                    filas.append({"Div": "E0", "Date": dia.strftime("%d/%m/%Y"), "Time": "15:00", "HomeTeam": loc, "AwayTeam": vis,
                                  "FTHG": gl, "FTAG": gv, "HTHG": 0, "HTAG": 0,
                                  "HS": int(8 + 6 * fuerza[loc] + rng.randint(-3, 3)), "AS": int(6 + 6 * fuerza[vis] + rng.randint(-3, 3)),
                                  "HST": 4, "AST": 3, "HF": rng.randint(7, 15), "AF": rng.randint(7, 15),
                                  "HC": int(3 + 3 * fuerza[loc] + rng.randint(-2, 2)), "AC": int(2 + 3 * fuerza[vis] + rng.randint(-2, 2)),
                                  "HY": rng.randint(0, 4), "AY": rng.randint(0, 4), "HR": 0, "AR": 0,
                                  "AvgCH": 2.0, "AvgCD": 3.4, "AvgCA": 3.8, "AvgC>2.5": 1.9, "AvgC<2.5": 1.95})
                    dia += timedelta(days=1)
    with open(ruta, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=CAMPOS)
        w.writeheader()
        w.writerows(filas)


def test_lectura(tmp_path):
    ruta = tmp_path / "E0_2425.csv"
    _csv_sintetico(ruta)
    partidos = bt.leer_csv(ruta)
    assert len(partidos) == 8 * 7 * 4
    p = partidos[0]
    assert p["corners_l"] is not None and p["faltas_v"] is not None and p["cierre_local"] == 2.0
    assert [x["fecha"] for x in partidos] == sorted(x["fecha"] for x in partidos)


def test_solo_usa_el_pasado_y_resuelve(tmp_path):
    ruta = tmp_path / "E0_2425.csv"
    _csv_sintetico(ruta)
    filas, faltan = bt.ejecutar(["E0"], ["2425"], bt.configuracion(), carpeta=tmp_path)
    assert not faltan
    assert filas, "debería haber pronósticos evaluados"
    primera_fecha = bt.leer_csv(ruta)[0]["fecha"]
    # Al principio nadie tiene 8 partidos: no puede haber pronósticos el primer día.
    assert all(f["fecha"] > primera_fecha for f in filas)
    assert {f["resultado"] for f in filas} <= {"gana", "pierde"}
    assert {f["mercado"] for f in filas} & {"CORNERS", "FALTAS", "TIROS"}, "faltan mercados de estadísticas"
    r = bt.resumen(filas)
    assert r["n"] == len(filas) and 0 <= r["acierto"] <= 1 and r["brier"] is not None
    assert "Oficial (filtros.json)" in bt.variantes(filas, bt.configuracion())
    tickets = bt.simular_tickets(filas)
    assert all(t["acertados"] <= t["n"] for t in tickets.values())


def test_prob_mercado_sin_margen():
    fila = {"cierre_local": 2.0, "cierre_empate": 4.0, "cierre_visitante": 4.0, "cierre_mas25": 1.9, "cierre_menos25": 1.9}
    assert abs(bt._prob_mercado(("1X2", "local", 0.0), fila) - 0.5) < 1e-9
    assert abs(bt._prob_mercado(("GOLES", "menos", 2.5), fila) - 0.5) < 1e-9
    assert bt._prob_mercado(("CORNERS", "mas", 9.5), fila) is None
