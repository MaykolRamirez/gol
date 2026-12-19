"""Prueba con temporadas pasadas (backtest), solo estadística.

Uso desde la carpeta del proyecto:
    uv run python scripts/backtest.py --descargar     descarga los CSV (una sola vez)
    uv run python scripts/backtest.py                 backtest con tus filtros actuales
    uv run python scripts/backtest.py --variantes     compara las variantes de config/variantes.json

Opciones: --temporadas 2223,2324,2425,2526   --ligas E0,SP1,I1,D1,F1,N1,P1
Datos: https://www.football-data.co.uk (gratuitos). Se guardan en datos/historicos.
"""
import argparse
import csv
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import httpx  # noqa: E402

from backend import backtest as bt  # noqa: E402
from backend import config  # noqa: E402
from backend.fuentes.base import SSL_CONTEXTO  # noqa: E402
from backend.motor.mercados import NOMBRE_MERCADO  # noqa: E402

TEMPORADAS = ["2223", "2324", "2425", "2526"]


def p0(x):
    return "—" if x is None else f"{x * 100:.0f} %"


def pts(x):
    return "—" if x is None else f"{x * 100:+.1f}"


def b3(x):
    return "—" if x is None else f"{x:.3f}"


def descargar(divisiones, temporadas, forzar=False):
    bt.DIR_HISTORICOS.mkdir(parents=True, exist_ok=True)
    total = 0
    for div in divisiones:
        for temp in temporadas:
            destino = bt.DIR_HISTORICOS / f"{div}_{temp}.csv"
            if destino.exists() and not forzar:
                print(f"  ya existe {destino.name}")
                continue
            url = f"https://www.football-data.co.uk/mmz4281/{temp}/{div}.csv"
            try:
                r = httpx.get(url, timeout=60, verify=SSL_CONTEXTO, follow_redirects=True,
                              headers={"User-Agent": "laboratorio-pronosticos (proyecto personal sin fines de lucro)"})
            except httpx.HTTPError as e:
                print(f"  NO se pudo descargar {url}: {e}")
                continue
            if r.status_code != 200 or b"HomeTeam" not in r.content[:2000]:
                print(f"  NO disponible {url} (HTTP {r.status_code})")
                continue
            destino.write_bytes(r.content)
            total += len(r.content)
            print(f"  descargado {destino.name} ({len(r.content) / 1024:.0f} KB)")
    print(f"Total descargado: {total / 1024 / 1024:.1f} MB en {bt.DIR_HISTORICOS}\n")


def tabla(titulo, grupos):
    print(f"\n{titulo}")
    print(f"  {'':34} {'n':>6} {'prob.':>6} {'acierto':>8} {'liga':>6} {'real-liga':>9} {'Brier':>6} {'mejora':>7}")
    for nombre, r in grupos.items():
        dif = (r["acierto"] - r["base_media"]) if r["acierto"] is not None and r["base_media"] is not None else None
        print(f"  {str(nombre)[:34]:34} {r['n']:>6} {p0(r['prob_media']):>6} {p0(r['acierto']):>8} {p0(r['base_media']):>6} "
              f"{pts(dif):>9} {b3(r['brier']):>6} {pts(r['mejora']):>7}")


def informe(filas, cfg):
    pasa = [f for f in filas if f["estado"] == "pasa"]
    print("=" * 96)
    print("BACKTEST · solo estadística (real-liga y mejora en puntos porcentuales)")
    print("=" * 96)
    tabla("Por grupo", {
        "Principales": bt.resumen([f for f in pasa if f["principal"]]),
        "Pasan": bt.resumen(pasa),
        "Casi pasan": bt.resumen([f for f in filas if f["estado"] == "casi"]),
        "No pasan (prob. >= 55 %)": bt.resumen([f for f in filas if f["estado"] == "no"]),
    })
    tabla("Pasan · por mercado", bt.agrupar(pasa, lambda f: NOMBRE_MERCADO.get(f["mercado"], f["mercado"])))
    tabla("Todos los guardados · por mercado", bt.agrupar(filas, lambda f: NOMBRE_MERCADO.get(f["mercado"], f["mercado"])))
    tabla("Pasan · por liga", bt.agrupar(pasa, lambda f: f["liga"]))
    tabla("Pasan · por temporada", bt.agrupar(pasa, lambda f: f["temporada"]))
    tabla("Variantes (sobre los mismos pronósticos)", bt.variantes(filas, cfg))
    print("\nCalibración (Pasan): si el modelo está bien, el acierto real se parece a la probabilidad media")
    for t in bt.calibracion(pasa):
        print(f"  {t['tramo']:>10}  {t['n']:>6}   prob. media {p0(t['prob_media']):>5}   liga {p0(t['base_media']):>5}   acierto real {p0(t['acierto']):>5}")
    m = bt.comparar_mercado(pasa)
    if m["n"]:
        print(f"\nModelo frente al mercado (resultado y 2.5 goles, {m['n']} pronósticos): Brier modelo {b3(m['brier_modelo'])}"
              f" · Brier cuotas de cierre {b3(m['brier_mercado'])} (menor es mejor)")
    print("\nTickets que se habrían armado")
    print(f"  {'':34} {'tickets':>7} {'acertados':>9} {'acierto':>8} {'prob. anunciada':>16} {'jugadas':>8}")
    for nombre, t in bt.simular_tickets(filas).items():
        jug = "—" if t["jugadas_media"] is None else f"{t['jugadas_media']:.1f}"
        print(f"  {nombre[:34]:34} {t['n']:>7} {t['acertados']:>9} {p0(t['acierto']):>8} {p0(t['prob_media']):>16} {jug:>8}")
    print()


def guardar_csv(filas):
    carpeta = config.DIR_DATOS / "backtest"
    carpeta.mkdir(parents=True, exist_ok=True)
    ruta = carpeta / f"pronosticos_{datetime.now():%Y%m%d_%H%M}.csv"
    if filas:
        with open(ruta, "w", newline="", encoding="utf-8-sig") as f:
            escritor = csv.DictWriter(f, fieldnames=list(filas[0].keys()))
            escritor.writeheader()
            escritor.writerows(filas)
        print(f"Detalle de cada pronóstico guardado en {ruta}\n")


def main():
    ap = argparse.ArgumentParser(description="Backtest con temporadas pasadas")
    ap.add_argument("--descargar", action="store_true", help="descarga los CSV de football-data.co.uk")
    ap.add_argument("--forzar", action="store_true", help="vuelve a descargar aunque ya existan")
    ap.add_argument("--variantes", action="store_true", help="solo compara las variantes de config/variantes.json")
    ap.add_argument("--temporadas", default=",".join(TEMPORADAS))
    ap.add_argument("--ligas", default=",".join(bt.DIVISIONES))
    ap.add_argument("--csv", action="store_true", help="guarda el detalle de cada pronóstico en datos/backtest")
    a = ap.parse_args()
    temporadas = [t.strip() for t in a.temporadas.split(",") if t.strip()]
    divisiones = [d.strip().upper() for d in a.ligas.split(",") if d.strip()]

    if a.descargar:
        descargar(divisiones, temporadas, a.forzar)
        return
    cfg = bt.configuracion()
    filas, faltan = bt.ejecutar(divisiones, temporadas, cfg)
    if faltan:
        print(f"Faltan {len(faltan)} archivos ({', '.join(faltan[:4])}...). Ejecuta primero con --descargar.\n")
    if not filas:
        print("No hay datos para analizar.")
        return
    if a.variantes:
        tabla("Variantes (sobre los mismos pronósticos)", bt.variantes(filas, cfg))
        return
    informe(filas, cfg)
    if a.csv:
        guardar_csv(filas)


if __name__ == "__main__":
    main()
