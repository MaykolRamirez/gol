"""Prueba con temporadas pasadas (backtest).

Uso desde la carpeta del proyecto:
    uv run python scripts/backtest.py --descargar     descarga los CSV (una sola vez)
    uv run python scripts/backtest.py                 backtest con tus filtros actuales
    uv run python scripts/backtest.py --variantes     compara varias configuraciones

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

TEMPORADAS = ["2223", "2324", "2425", "2526"]
VARIANTES = [
    ("Filtros actuales", {}),
    ("Mezcla 50 % modelo y 50 % mercado", {"modelo.peso_mercado": 0.5}),
    ("Mezcla 70 % modelo y 30 % mercado", {"modelo.peso_mercado": 0.3}),
    ("Ventaja mínima 2 %", {"capa2.ventaja_min": 0.02}),
    ("Ventaja mínima 6 %", {"capa2.ventaja_min": 0.06}),
    ("Sin filtro de acuerdo con el mercado", {"capa2.max_diferencia_mercado": 1.0}),
    ("Filtro de mercado más estricto (8 puntos)", {"capa2.max_diferencia_mercado": 0.08}),
    ("Puntuación mínima 60", {"capa4.puntuacion_min": 60}),
]


def p0(x):
    return "—" if x is None else f"{x * 100:.0f} %"


def s1(x):
    return "—" if x is None else f"{x * 100:+.1f} %"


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
                r = httpx.get(url, timeout=60, verify=SSL_CONTEXTO, follow_redirects=True)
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
    print(f"  {'':34} {'apuestas':>8} {'acierto':>8} {'prob.':>7} {'cuota':>6} {'ROI':>9} {'CLV':>8}")
    for nombre, r in grupos.items():
        cuota = "%.2f" % r["cuota_media"] if r["cuota_media"] else "—"
        print(f"  {str(nombre)[:34]:34} {r['n']:>8} {p0(r['acierto']):>8} {p0(r['prob_media']):>7} "
              f"{cuota:>6} {s1(r['roi']):>9} {s1(r['clv']):>8}")


def informe(filas, cfg_nombre="Filtros actuales"):
    pasa = [f for f in filas if f["grupo"] == "pasa"]
    print("=" * 92)
    print(f"BACKTEST · {cfg_nombre}")
    print("=" * 92)
    tabla("Por grupo (1 unidad por selección)", {
        {"pasa": "Pasan (simples)", "doble": "Solo dobles", "casi": "Casi pasan", "sospechosa": "Sospechosas",
         "descartada": "Descartadas por el mercado"}[g]: bt.resumen([f for f in filas if f["grupo"] == g])
        for g in bt.GRUPOS})
    tabla("Pasan · por liga", bt.agrupar(pasa, lambda f: f["liga"]))
    tabla("Pasan · por mercado", bt.agrupar(pasa, lambda f: f["apuesta"].split(" ")[0] if f["mercado"] == "GOLES" else "Resultado 1X2"))
    tabla("Pasan · por temporada", bt.agrupar(pasa, lambda f: f["temporada"]))
    print("\nCalibración (Pasan): si el modelo está bien, el acierto real se parece a la probabilidad media")
    for t in bt.calibracion(pasa):
        print(f"  {t['tramo']:>10}  {t['n']:>5} apuestas   prob. media {p0(t['prob_media']):>5}   acierto real {p0(t['acierto']):>5}")
    b = bt.simular_bankroll(filas)
    print(f"\nBankroll virtual con tus reglas (1/4 Kelly, topes): {b['inicial']:.0f} $ -> {b['final']:.2f} $ "
          f"({s1(b['rendimiento'])}) en {b['apuestas']} apuestas · peor caída {p0(b['peor_caida'])}")
    r = bt.resumen(pasa)
    print("\nLectura rápida:")
    if r["n"] < 100:
        print("  - Pocas apuestas: los resultados todavía dependen mucho de la suerte.")
    if r["clv"] is not None:
        print(f"  - CLV medio {s1(r['clv'])}: " + ("las cuotas tomadas suelen ser mejores que las de cierre (buena señal)."
              if r["clv"] > 0 else "las cuotas tomadas suelen ser peores que las de cierre: el mercado no confirma la ventaja."))
    if r["roi"] is not None:
        print(f"  - ROI {s1(r['roi'])} apostando 1 unidad a cada recomendación.")
    print()


def comparar_variantes(divisiones, temporadas):
    print("Comparando configuraciones (puede tardar unos minutos)...\n")
    print(f"  {'Configuración':44} {'apuestas':>8} {'acierto':>8} {'ROI':>9} {'CLV':>8} {'bankroll':>10}")
    for nombre, cambios in VARIANTES:
        filas, _ = bt.ejecutar(divisiones, temporadas, bt.configuracion(cambios))
        pasa = [f for f in filas if f["grupo"] == "pasa"]
        r, b = bt.resumen(pasa), bt.simular_bankroll(filas)
        print(f"  {nombre[:44]:44} {r['n']:>8} {p0(r['acierto']):>8} {s1(r['roi']):>9} {s1(r['clv']):>8} {s1(b['rendimiento']):>10}")
    print("\nPara usar una configuración, cambia ese valor en config/filtros.json. Fíjate sobre todo en el CLV y en que haya suficientes apuestas.\n")


def guardar_csv(filas):
    carpeta = config.DIR_DATOS / "backtest"
    carpeta.mkdir(parents=True, exist_ok=True)
    ruta = carpeta / f"selecciones_{datetime.now():%Y%m%d_%H%M}.csv"
    if filas:
        with open(ruta, "w", newline="", encoding="utf-8-sig") as f:
            escritor = csv.DictWriter(f, fieldnames=list(filas[0].keys()))
            escritor.writeheader()
            escritor.writerows(filas)
        print(f"Detalle de cada selección guardado en {ruta}\n")


def main():
    ap = argparse.ArgumentParser(description="Backtest con temporadas pasadas")
    ap.add_argument("--descargar", action="store_true", help="descarga los CSV de football-data.co.uk")
    ap.add_argument("--forzar", action="store_true", help="vuelve a descargar aunque ya existan")
    ap.add_argument("--variantes", action="store_true", help="compara varias configuraciones de filtros")
    ap.add_argument("--temporadas", default=",".join(TEMPORADAS))
    ap.add_argument("--ligas", default=",".join(bt.DIVISIONES))
    a = ap.parse_args()
    temporadas = [t.strip() for t in a.temporadas.split(",") if t.strip()]
    divisiones = [d.strip().upper() for d in a.ligas.split(",") if d.strip()]

    if a.descargar:
        descargar(divisiones, temporadas, a.forzar)
        return
    if a.variantes:
        comparar_variantes(divisiones, temporadas)
        return
    filas, faltan = bt.ejecutar(divisiones, temporadas, bt.configuracion())
    if faltan:
        print(f"Faltan {len(faltan)} archivos ({', '.join(faltan[:4])}...). Ejecuta primero con --descargar.\n")
    if not filas:
        print("No hay datos para analizar.")
        return
    informe(filas)
    guardar_csv(filas)


if __name__ == "__main__":
    main()
