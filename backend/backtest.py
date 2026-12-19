"""Prueba con temporadas pasadas (backtest) usando los CSV gratuitos de football-data.co.uk.

Cada partido se analiza solo con los partidos jugados ANTES de su fecha, con el mismo modelo
y los mismos filtros que usa la web. Así se ve qué habría recomendado la web y si habría ganado.

Limitaciones de los datos históricos:
- Solo hay cuotas de resultado (1X2) y de más/menos 2.5 goles: no hay empate no apuesta ni ambos marcan.
- Para goles solo hay 2 casas (Bet365 y Pinnacle), así que el mínimo de casas baja a 2.
- No hay alineaciones: se analiza como si siempre estuvieran pendientes.
- La cuota de cierre de referencia es la de Pinnacle (o el promedio del mercado si falta).
"""
import copy
import csv
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from . import config
from .motor import mercados
from .motor import stake as mstake
from .motor.filtros import evaluar_partido
from .motor.fuerzas import Modelo

# Código de football-data.co.uk -> id de la competición en config/competiciones.json
DIVISIONES = {"E0": 39, "SP1": 140, "I1": 135, "D1": 78, "F1": 61, "N1": 88, "P1": 94}
NOMBRE_DIVISION = {"E0": "Premier League", "SP1": "LaLiga", "I1": "Serie A", "D1": "Bundesliga",
                   "F1": "Ligue 1", "N1": "Eredivisie", "P1": "Primeira Liga"}
CASAS_1X2 = {"B365": "Bet365", "PS": "Pinnacle", "WH": "William Hill", "BW": "Bet&Win", "IW": "Interwetten", "VC": "VC Bet"}
CASAS_GOLES = {"B365": "Bet365", "P": "Pinnacle"}
DIR_HISTORICOS = config.DIR_DATOS / "historicos"
GRUPOS = ("pasa", "doble", "casi", "sospechosa", "descartada")


def _num(valor) -> float | None:
    try:
        x = float(valor)
    except (TypeError, ValueError):
        return None
    return x if x > 1.0 else None


def _fecha(fila: dict) -> datetime | None:
    texto = (fila.get("Date") or "").strip()
    for formato in ("%d/%m/%Y", "%d/%m/%y"):
        try:
            dia = datetime.strptime(texto, formato)
            break
        except ValueError:
            dia = None
    if not dia:
        return None
    try:
        hh, mm = [int(x) for x in ((fila.get("Time") or "15:00").strip() or "15:00").split(":")[:2]]
    except ValueError:
        hh, mm = 15, 0
    return dia.replace(hour=hh, minute=mm, tzinfo=timezone.utc)


def leer_csv(ruta: Path) -> list[dict]:
    texto = None
    for codificacion in ("utf-8-sig", "latin-1"):
        try:
            texto = Path(ruta).read_text(encoding=codificacion)
            break
        except UnicodeDecodeError:
            continue
    partidos = []
    for f in csv.DictReader((texto or "").splitlines()):
        local, visit = (f.get("HomeTeam") or "").strip(), (f.get("AwayTeam") or "").strip()
        fecha = _fecha(f)
        try:
            gl, gv = int(f["FTHG"]), int(f["FTAG"])
        except (KeyError, TypeError, ValueError):
            continue
        if local and visit and fecha:
            partidos.append({"fecha": fecha, "local": local, "visitante": visit, "gl": gl, "gv": gv, "fila": f})
    partidos.sort(key=lambda p: p["fecha"])
    return partidos


def cuotas_de(fila: dict) -> tuple[dict, dict]:
    """(cuotas previas en el formato del motor, cuota de cierre de referencia por selección)."""
    cuotas, cierre = defaultdict(list), {}
    for codigo, casa in CASAS_1X2.items():
        for sufijo, sel in (("H", "local"), ("D", "empate"), ("A", "visitante")):
            q = _num(fila.get(codigo + sufijo))
            if q:
                cuotas[("1X2", sel, 0.0)].append((casa, q, "historico"))
    for codigo, casa in CASAS_GOLES.items():
        for signo, sel in ((">", "mas"), ("<", "menos")):
            q = _num(fila.get(f"{codigo}{signo}2.5"))
            if q:
                cuotas[("GOLES", sel, 2.5)].append((casa, q, "historico"))
    for sufijo, sel in (("H", "local"), ("D", "empate"), ("A", "visitante")):
        q = _num(fila.get("PSC" + sufijo)) or _num(fila.get("AvgC" + sufijo))
        if q:
            cierre[("1X2", sel, 0.0)] = q
    for signo, sel in ((">", "mas"), ("<", "menos")):
        q = _num(fila.get(f"PC{signo}2.5")) or _num(fila.get(f"AvgC{signo}2.5"))
        if q:
            cierre[("GOLES", sel, 2.5)] = q
    return dict(cuotas), cierre


def configuracion(cambios: dict | None = None, base: dict | None = None) -> dict:
    """Filtros de la web con los ajustes del backtest. cambios = {"capa2.ventaja_min": 0.06, ...}."""
    cfg = copy.deepcopy(base or config.filtros())
    cfg["capa1"]["min_casas"] = min(cfg["capa1"]["min_casas"], 2)
    for ruta, valor in (cambios or {}).items():
        seccion, clave = ruta.split(".")
        cfg[seccion][clave] = valor
    return cfg


def simular_temporada(partidos: list[dict], division: str, temporada: str, cfg: dict) -> list[dict]:
    comp_cfg = next((c for c in config.competiciones() if c["id"] == DIVISIONES.get(division)), {})
    comp = {"tipo": comp_cfg.get("tipo", "abierta"), "confianza": comp_cfg.get("confianza_inicial", "amarilla"),
            "grupo": "ligas"}
    ids: dict[str, int] = {}
    jugados, salida = [], []
    modelo, dia_modelo = None, None
    for p in partidos:
        if dia_modelo != p["fecha"].date():
            # El modelo solo conoce los partidos de días anteriores: nada del futuro.
            modelo = Modelo(jugados, p["fecha"], cfg["modelo"]["vida_media_dias"], cfg["modelo"]["suavizado"])
            dia_modelo = p["fecha"].date()
        id_l = ids.setdefault(p["local"], len(ids) + 1)
        id_v = ids.setdefault(p["visitante"], len(ids) + 1)
        cuotas, cierre = cuotas_de(p["fila"])
        partido = {"local_id": id_l, "visitante_id": id_v, "local": p["local"], "visitante": p["visitante"]}
        _, selecciones, _ = evaluar_partido(partido, comp, modelo, cuotas, {}, False, cfg)
        for s in selecciones:
            if s["estado"] not in ("pasa", "casi", "sospechosa", "descartada") or not s["cuota"]:
                continue
            clave = (s["mercado"], s["seleccion"], s["linea"])
            q_cierre = cierre.get(clave)
            salida.append({
                "fecha": p["fecha"].strftime("%Y-%m-%d"), "liga": NOMBRE_DIVISION.get(division, division),
                "temporada": temporada, "local": p["local"], "visitante": p["visitante"],
                "marcador": f"{p['gl']}-{p['gv']}", "mercado": s["mercado"],
                "apuesta": mercados.descripcion(*clave, p["local"], p["visitante"]),
                "grupo": ("doble" if s["combinable"] else "pasa") if s["estado"] == "pasa" else s["estado"],
                "prob": s["prob"], "prob_mercado": s.get("prob_mercado"), "p_gana": s["p_gana"],
                "p_devuelve": s["p_devuelve"], "cuota": s["cuota"], "cierre": q_cierre,
                "clv": (s["cuota"] / q_cierre - 1) if q_cierre else None, "ventaja": s["ventaja"],
                "puntuacion": s["puntuacion"], "resultado": mercados.resultado(*clave, p["gl"], p["gv"]),
            })
        jugados.append({"fecha_utc": p["fecha"].strftime("%Y-%m-%dT%H:%M:%SZ"), "local_id": id_l,
                        "visitante_id": id_v, "goles_local": p["gl"], "goles_visitante": p["gv"]})
    return salida


def ejecutar(divisiones: list[str], temporadas: list[str], cfg: dict, carpeta: Path = DIR_HISTORICOS) -> tuple[list[dict], list[str]]:
    resultados, faltan = [], []
    for division in divisiones:
        for temporada in temporadas:
            ruta = carpeta / f"{division}_{temporada}.csv"
            if not ruta.exists():
                faltan.append(ruta.name)
                continue
            resultados += simular_temporada(leer_csv(ruta), division, temporada, cfg)
    return resultados, faltan


def resumen(filas: list[dict]) -> dict:
    """Rendimiento apostando 1 unidad a cada selección."""
    validas = [f for f in filas if f["resultado"] in ("gana", "pierde", "devuelve")]
    decididas = [f for f in validas if f["resultado"] != "devuelve"]
    beneficio = sum((f["cuota"] - 1) if f["resultado"] == "gana" else (-1 if f["resultado"] == "pierde" else 0) for f in validas)
    con_clv = [f["clv"] for f in validas if f["clv"] is not None]
    return {
        "n": len(validas),
        "acierto": sum(f["resultado"] == "gana" for f in decididas) / len(decididas) if decididas else None,
        "prob_media": sum(f["prob"] for f in decididas) / len(decididas) if decididas else None,
        "cuota_media": sum(f["cuota"] for f in validas) / len(validas) if validas else None,
        "roi": beneficio / len(validas) if validas else None,
        "beneficio": beneficio,
        "clv": sum(con_clv) / len(con_clv) if con_clv else None,
    }


def agrupar(filas: list[dict], clave) -> dict:
    grupos = defaultdict(list)
    for f in filas:
        grupos[clave(f)].append(f)
    return {k: resumen(v) for k, v in sorted(grupos.items())}


def calibracion(filas: list[dict]) -> list[dict]:
    tramos = [0.50, 0.55, 0.60, 0.65, 0.70, 0.75, 1.01]
    salida = []
    for desde, hasta in zip(tramos, tramos[1:]):
        t = [f for f in filas if desde <= f["prob"] < hasta and f["resultado"] in ("gana", "pierde")]
        salida.append({"tramo": f"{desde:.0%}–{min(hasta, 1):.0%}", "n": len(t),
                       "prob_media": sum(f["prob"] for f in t) / len(t) if t else None,
                       "acierto": sum(f["resultado"] == "gana" for f in t) / len(t) if t else None})
    return salida


def simular_bankroll(filas: list[dict], cfg_bank: dict | None = None) -> dict:
    """Bankroll virtual con las reglas reales: 1/4 de Kelly, topes, 3 boletos y 5 % por día."""
    cfg_bank = cfg_bank or config.bankroll()
    capital = maximo = float(cfg_bank["bankroll_inicial"])
    peor_caida, apuestas = 0.0, 0
    por_dia = defaultdict(list)
    for f in filas:
        if f["grupo"] == "pasa":
            por_dia[f["fecha"]].append(f)
    for dia in sorted(por_dia):
        tope_dia, gastado = capital * cfg_bank["tope_diario"], 0.0
        reduccion = 0.5 if capital <= maximo * (1 - cfg_bank["caida_reduccion"]) else 1.0
        elegidas = sorted(por_dia[dia], key=lambda f: f["puntuacion"] or 0, reverse=True)[: cfg_bank["max_boletos_dia"]]
        for f in elegidas:
            monto = mstake.stake(f["p_gana"], f["p_devuelve"], f["cuota"], capital, cfg_bank, "simple", reduccion)
            if monto <= 0 or gastado + monto > tope_dia:
                continue
            gastado += monto
            apuestas += 1
            if f["resultado"] == "gana":
                capital += monto * (f["cuota"] - 1)
            elif f["resultado"] == "pierde":
                capital -= monto
        maximo = max(maximo, capital)
        peor_caida = max(peor_caida, 1 - capital / maximo)
    inicial = float(cfg_bank["bankroll_inicial"])
    return {"inicial": inicial, "final": round(capital, 2), "rendimiento": capital / inicial - 1,
            "peor_caida": peor_caida, "apuestas": apuestas}
